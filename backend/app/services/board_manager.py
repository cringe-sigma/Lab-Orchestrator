"""板子连接池管理（统一支持 SSH 直连 / SSH 跳板机 / 串口 / 远程轮询队列）"""
from __future__ import annotations

import asyncio
import os
import subprocess
import uuid
import asyncssh
import serial
from datetime import timedelta
from typing import Optional

from app.config import settings
from app.models.board import Board, BoardStatus, ConnType
from app.services.scheduler import utc_now_naive


def _resolve_openssh_params(host: str, username: str | None, port: int | None) -> tuple[str, str, int, list[str]]:
    """通过本机 `ssh -G` 解析 ~/.ssh/config (含 Include / Match 规则)，自动获取真实 HostName、User、Port 与 IdentityFile"""
    resolved_host = host
    resolved_user = username or ""
    resolved_port = port or 22
    client_keys: list[str] = []

    cmd = ["ssh", "-G"]
    if username:
        cmd.extend(["-l", username])
    if port and port != 22:
        cmd.extend(["-p", str(port)])
    cmd.append(host)

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3, check=False)
        if proc.returncode == 0 and proc.stdout:
            for raw_line in proc.stdout.splitlines():
                parts = raw_line.strip().split(" ", 1)
                if len(parts) != 2:
                    continue
                key, val = parts[0].lower(), parts[1].strip()
                if key == "hostname" and val:
                    resolved_host = val
                elif key == "user" and val and not username:
                    resolved_user = val
                elif key == "port" and val.isdigit() and (not port or port == 22):
                    resolved_port = int(val)
                elif key == "identityfile" and val:
                    expanded = os.path.expanduser(val)
                    if os.path.isfile(expanded) and expanded not in client_keys:
                        client_keys.append(expanded)
    except Exception:
        pass

    return resolved_host, (resolved_user or "root"), resolved_port, client_keys


async def open_ssh_with_optional_jump(
    board: Board,
    password: str = "",
) -> tuple[asyncssh.SSHClientConnection, Optional[asyncssh.SSHClientConnection]]:
    """建立到目标开发板的 asyncssh 连接（自动兼容 ~/.ssh/config 别名/密钥及 jump_host 跳板隧道）
    返回 (target_conn, jump_tunnel_conn) 以便关闭时一并清理。
    """
    eff_password = password or board.ssh_password or ""
    r_host, r_user, r_port, r_keys = await asyncio.to_thread(
        _resolve_openssh_params,
        board.host or "",
        board.username,
        board.port,
    )

    kwargs: dict[str, object] = {
        "host": r_host,
        "port": r_port,
        "username": r_user,
        "known_hosts": None,
        "connect_timeout": min(settings.BOARD_SSH_TIMEOUT, 15),
    }
    if eff_password:
        kwargs["password"] = eff_password
    if r_keys:
        kwargs["client_keys"] = r_keys

    tunnel_conn: Optional[asyncssh.SSHClientConnection] = None
    if board.jump_host:
        j_host, j_user, j_port, j_keys = await asyncio.to_thread(
            _resolve_openssh_params,
            board.jump_host,
            board.jump_username,
            board.jump_port,
        )
        jump_kwargs: dict[str, object] = {
            "host": j_host,
            "port": j_port,
            "username": j_user,
            "known_hosts": None,
            "connect_timeout": min(settings.BOARD_SSH_TIMEOUT, 15),
        }
        if board.jump_password:
            jump_kwargs["password"] = board.jump_password
        if j_keys:
            jump_kwargs["client_keys"] = j_keys
        tunnel_conn = await asyncssh.connect(**jump_kwargs)
        kwargs["tunnel"] = tunnel_conn

    try:
        target_conn = await asyncssh.connect(**kwargs)
        return target_conn, tunnel_conn
    except Exception:
        if tunnel_conn is not None:
            tunnel_conn.close()
        raise


class BoardConnection:
    """单块板子的持久连接封装"""

    def __init__(self, board: Board):
        self.board_id = board.id
        self.conn_type = board.conn_type
        self._board_snapshot = board
        self._ssh: Optional[asyncssh.SSHClientConnection] = None
        self._tunnel: Optional[asyncssh.SSHClientConnection] = None
        self._serial: Optional[serial.Serial] = None
        self._lock = asyncio.Lock()

    async def connect(self, password: str = "") -> bool:
        """建立连接（支持 SSH 直连、SSH 跳板与本地串口）"""
        try:
            if self.conn_type == ConnType.SSH.value and self._board_snapshot.host:
                self._ssh, self._tunnel = await open_ssh_with_optional_jump(
                    self._board_snapshot,
                    password=password,
                )
                return True
            if self.conn_type == ConnType.SERIAL.value and self._board_snapshot.serial_port:
                self._serial = serial.Serial(
                    port=self._board_snapshot.serial_port,
                    baudrate=self._board_snapshot.serial_baud or 115200,
                    timeout=settings.BOARD_SERIAL_TIMEOUT,
                )
                return True
        except Exception as exc:
            print(f"[BoardConnection] 连接失败 board={self.board_id}: {exc}")
        return False

    async def disconnect(self) -> None:
        async with self._lock:
            if self._ssh:
                self._ssh.close()
                self._ssh = None
            if self._tunnel:
                self._tunnel.close()
                self._tunnel = None
            if self._serial and self._serial.is_open:
                self._serial.close()
                self._serial = None

    async def exec_ssh(self, command: str, timeout: int = 120) -> str:
        """通过 SSH 执行单条或多条命令（默认超时提升至 120s 适配编译与基础测试）"""
        async with self._lock:
            if not self._ssh:
                return "错误: SSH 未连接"
            result = await self._ssh.run(command, timeout=timeout)
            out = (result.stdout or "") + (result.stderr or "")
            return out

    async def write_serial(self, data: str) -> str:
        """写串口并读取返回"""
        async with self._lock:
            if not self._serial or not self._serial.is_open:
                return "错误: 串口未连接"
            payload = data if data.endswith("\n") else data + "\r\n"
            self._serial.write(payload.encode("utf-8"))
            await asyncio.sleep(0.2)
            response = self._serial.read_all().decode("utf-8", errors="replace")
            return response or ""

    @property
    def is_connected(self) -> bool:
        try:
            if self._ssh is not None:
                if hasattr(self._ssh, "is_closed"):
                    return not self._ssh.is_closed()
                return not getattr(self._ssh, "_closed", True)
        except Exception:
            pass
        if self._serial and self._serial.is_open:
            return True
        return False


class BoardManager:
    """板子连接与远程队列统一管理器 - 全局单例（采用每板独立锁，离线板超时绝不阻塞在线板）"""

    def __init__(self):
        self._connections: dict[int, BoardConnection] = {}
        self._dict_lock = asyncio.Lock()
        self._board_locks: dict[int, asyncio.Lock] = {}
        # 远程 HTTP Agent 命令队列与结果事件
        self._pending_commands: dict[int, list[dict]] = {}
        self._command_results: dict[str, dict] = {}
        self._command_events: dict[str, asyncio.Event] = {}

    async def _get_board_lock(self, board_id: int) -> asyncio.Lock:
        async with self._dict_lock:
            lock = self._board_locks.get(board_id)
            if lock is None:
                lock = asyncio.Lock()
                self._board_locks[board_id] = lock
            return lock

    async def get_or_create(self, board: Board, password: str = "") -> BoardConnection:
        eff_password = password or board.ssh_password or ""
        b_lock = await self._get_board_lock(board.id)
        async with b_lock:
            conn = self._connections.get(board.id)
            if conn and conn.is_connected:
                return conn
            conn = BoardConnection(board)
            ok = await conn.connect(eff_password)
            if ok:
                self._connections[board.id] = conn
            return conn

    async def disconnect(self, board_id: int) -> None:
        b_lock = await self._get_board_lock(board_id)
        async with b_lock:
            conn = self._connections.pop(board_id, None)
        if conn:
            await conn.disconnect()

    async def disconnect_all(self) -> None:
        async with self._dict_lock:
            conns = list(self._connections.values())
            self._connections.clear()
        for conn in conns:
            await conn.disconnect()

    # ===== 远程 HTTP 轮询队列 =====

    def pop_pending_commands(self, board_id: int) -> list[dict]:
        return self._pending_commands.pop(board_id, [])

    def submit_command_result(self, cmd_id: str, output: str, error: str = "") -> None:
        self._command_results[cmd_id] = {"output": output, "error": error}
        ev = self._command_events.get(cmd_id)
        if ev:
            ev.set()

    async def exec_remote_http(self, board_id: int, command: str, timeout: int = 60) -> str:
        cmd_id = str(uuid.uuid4())[:8]
        ev = asyncio.Event()
        self._command_events[cmd_id] = ev
        self._pending_commands.setdefault(board_id, []).append({"id": cmd_id, "command": command})
        try:
            await asyncio.wait_for(ev.wait(), timeout=timeout)
            res = self._command_results.pop(cmd_id, {})
            return res.get("output") or res.get("error") or ""
        except asyncio.TimeoutError:
            return "命令执行超时（请检查远程桥接脚本 bridge.ps1 是否正在运行）"
        finally:
            self._command_events.pop(cmd_id, None)
            self._command_results.pop(cmd_id, None)

    # ===== 统一命令执行与健康探测 =====

    async def exec_on_board(
        self,
        board: Board,
        command: str,
        password: str = "",
        timeout: int = 120,
    ) -> str:
        """在任意连接类型的板卡上执行命令（SSH 断线时自动重连一次）"""
        if board.conn_type == ConnType.REMOTE.value:
            return await self.exec_remote_http(board.id, command, timeout=timeout)

        eff_password = password or board.ssh_password or ""
        conn = await self.get_or_create(board, eff_password)

        if board.conn_type == ConnType.SERIAL.value:
            return await conn.write_serial(command)

        # SSH 执行：若刚建立连接即失败则直接返回错误，避免对离线板重复等待两次超时
        if not conn.is_connected:
            return f"错误: 无法建立到板子 {board.name} ({board.host}) 的 SSH 连接"

        try:
            return await conn.exec_ssh(command, timeout=timeout)
        except (asyncssh.Error, OSError):
            await self.disconnect(board.id)
            conn = await self.get_or_create(board, eff_password)
            if not conn.is_connected:
                return f"错误: 无法建立到板子 {board.name} ({board.host}) 的 SSH 连接"
            return await conn.exec_ssh(command, timeout=timeout)

    async def check_health(self, board: Board, password: str = "") -> BoardStatus:
        """真实探测板子连通性"""
        try:
            if board.conn_type == ConnType.REMOTE.value:
                from app.api.ws_boards import get_remote_ws

                if get_remote_ws(board.id) is not None:
                    return BoardStatus.ONLINE
                if board.last_heartbeat and (utc_now_naive() - board.last_heartbeat) <= timedelta(seconds=60):
                    return BoardStatus.ONLINE
                return BoardStatus.OFFLINE

            if board.conn_type == ConnType.SERIAL.value:
                from app.api.ws_terminal import is_serial_terminal_active

                if is_serial_terminal_active(board.id):
                    return BoardStatus.BUSY if board.locked_by else BoardStatus.ONLINE
                conn = await self.get_or_create(board, password)
                return (BoardStatus.BUSY if board.locked_by else BoardStatus.ONLINE) if conn.is_connected else BoardStatus.OFFLINE

            # SSH: 发送轻量心跳命令确保链路存活
            eff_password = password or board.ssh_password or ""
            out = await self.exec_on_board(board, "echo __lab_ping__", eff_password, timeout=10)
            if "__lab_ping__" in out:
                return BoardStatus.BUSY if board.locked_by else BoardStatus.ONLINE
            return BoardStatus.OFFLINE
        except Exception:
            return BoardStatus.OFFLINE


# 全局单例
board_manager = BoardManager()
