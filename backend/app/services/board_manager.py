"""板子连接池管理（统一支持 SSH 直连 / SSH 跳板机 / 串口 / 远程轮询队列，内置快速失败与明确错误诊断）"""
from __future__ import annotations

import asyncio
import gzip
import os
import shlex
import subprocess
import uuid
import asyncssh
import serial
from datetime import timedelta
from typing import Optional

from app.config import settings
from app.models.board import Board, BoardStatus, ConnType
from app.services.scheduler import utc_now_naive


def format_board_conn_error(exc: BaseException, host: str = "", port: int = 22) -> str:
    """将底层 SSH / Socket / 串口异常转换为直观中文错误原因，直接暴露根因而不隐瞒"""
    endpoint = f"{host}:{port}" if host else "目标设备"
    if isinstance(exc, asyncssh.PermissionDenied):
        return f"SSH 认证失败（密钥未获授权或用户名/密码错误，目标 {endpoint}）: {exc}"
    if isinstance(exc, asyncssh.HostKeyNotVerifiable):
        return f"SSH 主机密钥校验失败 ({endpoint}): {exc}"
    if isinstance(exc, asyncssh.ConnectionLost):
        return (
            f"SSH 握手期间连接被断开 ({endpoint}: Connection lost，"
            "通常因设备离线、网段不通或被本机代理/TUN 虚拟网卡拦截)"
        )
    if isinstance(exc, asyncssh.DisconnectError):
        return f"SSH 服务端拒绝或主动断开 ({endpoint}): {exc}"
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return f"连接超时（{endpoint} 在限定时间内无响应，请检查设备电源与网线连接）"
    if isinstance(exc, ConnectionRefusedError):
        return f"连接被拒绝（{endpoint} 未开放端口或板端 sshd 服务未启动）"
    if isinstance(exc, serial.SerialException):
        return f"串口打开或读写失败: {exc}"
    if isinstance(exc, OSError):
        return f"网络或系统 I/O 不可达 ({endpoint}): {exc}"
    return f"{type(exc).__name__}: {exc}"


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
    connect_timeout: float | None = None,
) -> tuple[asyncssh.SSHClientConnection, Optional[asyncssh.SSHClientConnection]]:
    """建立到目标开发板的 asyncssh 连接（单次尝试、快速失败，不盲目循环重试）"""
    eff_password = password or board.ssh_password or ""
    eff_timeout = connect_timeout if connect_timeout is not None else min(float(settings.BOARD_SSH_TIMEOUT), 6.0)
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
        "connect_timeout": eff_timeout,
        "login_timeout": eff_timeout,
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
            "connect_timeout": eff_timeout,
            "login_timeout": eff_timeout,
        }
        if board.jump_password:
            jump_kwargs["password"] = board.jump_password
        if j_keys:
            jump_kwargs["client_keys"] = j_keys
        try:
            tunnel_conn = await asyncssh.connect(**jump_kwargs)
        except Exception as exc:
            raise RuntimeError(f"跳板机 ({j_host}:{j_port}) 连接失败: {format_board_conn_error(exc, j_host, j_port)}") from exc
        kwargs["tunnel"] = tunnel_conn

    try:
        target_conn = await asyncssh.connect(**kwargs)
        return target_conn, tunnel_conn
    except Exception:
        if tunnel_conn is not None:
            tunnel_conn.close()
        raise


class BoardConnection:
    """单块板子的持久连接封装（保存最近一次失败原因供前端与 API 直接展示）"""

    def __init__(self, board: Board):
        self.board_id = board.id
        self.conn_type = board.conn_type
        self._board_snapshot = board
        self._ssh: Optional[asyncssh.SSHClientConnection] = None
        self._tunnel: Optional[asyncssh.SSHClientConnection] = None
        self._serial: Optional[serial.Serial] = None
        self._lock = asyncio.Lock()
        self.last_error: str = ""

    async def connect(self, password: str = "", connect_timeout: float | None = None) -> bool:
        """单次建立连接，失败时记录精确原因并立即返回 False（不做内部循环重试）"""
        host = self._board_snapshot.host or ""
        port = self._board_snapshot.port or 22
        try:
            if self.conn_type == ConnType.SSH.value:
                if not host:
                    self.last_error = "未配置板卡 SSH 主机 IP 或别名"
                    return False
                self._ssh, self._tunnel = await open_ssh_with_optional_jump(
                    self._board_snapshot,
                    password=password,
                    connect_timeout=connect_timeout,
                )
                self.last_error = ""
                return True

            if self.conn_type == ConnType.SERIAL.value:
                if not self._board_snapshot.serial_port:
                    self.last_error = "未配置串口设备号 (如 COM3 / /dev/ttyUSB0)"
                    return False
                self._serial = serial.Serial(
                    port=self._board_snapshot.serial_port,
                    baudrate=self._board_snapshot.serial_baud or 115200,
                    timeout=settings.BOARD_SERIAL_TIMEOUT,
                )
                self.last_error = ""
                return True

            self.last_error = f"不支持的直连协议类型: {self.conn_type}"
            return False
        except Exception as exc:
            self.last_error = (
                str(exc)
                if isinstance(exc, RuntimeError) and "跳板机" in str(exc)
                else format_board_conn_error(exc, host=host, port=port)
            )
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
        """通过已连接的 SSH 会话执行命令"""
        async with self._lock:
            if not self._ssh:
                return "错误: SSH 未连接"
            result = await self._ssh.run(command, timeout=timeout)
            out = (result.stdout or "") + (result.stderr or "")
            return out

    async def upload_gzipped_ssh(
        self,
        remote_path: str,
        gz_payload: bytes,
        mode: str = "0755",
        timeout: int = 30,
    ) -> tuple[bool, str]:
        """通过已连接的 SSH 会话流式上传 gzip 压缩后的二进制/文件并设置权限"""
        async with self._lock:
            if not self._ssh:
                return False, "错误: SSH 未连接"
            q_path = shlex.quote(remote_path)
            r_dir = os.path.dirname(remote_path.replace("\\", "/")) or "/tmp"
            q_dir = shlex.quote(r_dir)
            cmd = f"mkdir -p {q_dir} && gzip -dc > {q_path} && chmod {shlex.quote(mode)} {q_path}"
            result = await self._ssh.run(cmd, input=gz_payload, encoding=None, check=False, timeout=timeout)
            rc = result.exit_status if result.exit_status is not None else -1
            err_b = (result.stderr or b"") + (result.stdout or b"")
            msg = err_b.decode("utf-8", errors="replace").strip()
            return (rc == 0), msg

    async def write_serial(self, data: str) -> str:
        """写串口并读取返回"""
        async with self._lock:
            if not self._serial or not self._serial.is_open:
                return f"错误: 串口未连接 ({self.last_error or '端口未打开'})"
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
    """板子连接与远程队列统一管理器 — 全局单例（每板独立锁 + 快速失败返回错误根因）"""

    def __init__(self):
        self._connections: dict[int, BoardConnection] = {}
        self._last_errors: dict[int, str] = {}
        self._dict_lock = asyncio.Lock()
        self._board_locks: dict[int, asyncio.Lock] = {}
        # 远程 HTTP Agent 命令队列与结果事件
        self._pending_commands: dict[int, list[dict]] = {}
        self._command_results: dict[str, dict] = {}
        self._command_events: dict[str, asyncio.Event] = {}

    def get_last_error(self, board_id: int) -> str:
        return self._last_errors.get(board_id, "")

    async def _get_board_lock(self, board_id: int) -> asyncio.Lock:
        async with self._dict_lock:
            lock = self._board_locks.get(board_id)
            if lock is None:
                lock = asyncio.Lock()
                self._board_locks[board_id] = lock
            return lock

    async def _get_or_open(
        self,
        board: Board,
        password: str = "",
        connect_timeout: float | None = None,
    ) -> tuple[BoardConnection, bool]:
        """获取活跃连接或尝试单次新建，返回 (conn, was_cached_reuse)"""
        eff_password = password or board.ssh_password or ""
        b_lock = await self._get_board_lock(board.id)
        async with b_lock:
            conn = self._connections.get(board.id)
            if conn and conn.is_connected:
                return conn, True
            conn = BoardConnection(board)
            ok = await conn.connect(eff_password, connect_timeout=connect_timeout)
            if ok:
                self._connections[board.id] = conn
                self._last_errors.pop(board.id, None)
            else:
                self._last_errors[board.id] = conn.last_error or "未知连接失败"
            return conn, False

    async def get_or_create(self, board: Board, password: str = "") -> BoardConnection:
        conn, _ = await self._get_or_open(board, password=password)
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

    async def exec_remote_http(self, board_id: int, command: str, timeout: int = 30) -> str:
        cmd_id = str(uuid.uuid4())[:8]
        ev = asyncio.Event()
        self._command_events[cmd_id] = ev
        self._pending_commands.setdefault(board_id, []).append({"id": cmd_id, "command": command})
        try:
            await asyncio.wait_for(ev.wait(), timeout=timeout)
            res = self._command_results.pop(cmd_id, {})
            if res.get("error"):
                return f"错误: 远程桥接执行失败 — {res['error']}"
            return res.get("output") or ""
        except asyncio.TimeoutError:
            return "错误: 远程命令执行超时（请检查远程桥接脚本 bridge.ps1 是否在线运行）"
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
        connect_timeout: float | None = None,
    ) -> str:
        """在板卡上执行命令：首次连接失败直接报错返回原因，绝不重复重试"""
        if board.conn_type == ConnType.REMOTE.value:
            return await self.exec_remote_http(board.id, command, timeout=min(timeout, 30))

        eff_password = password or board.ssh_password or ""
        conn, was_reused = await self._get_or_open(board, eff_password, connect_timeout=connect_timeout)

        if board.conn_type == ConnType.SERIAL.value:
            if not conn.is_connected:
                reason = conn.last_error or self._last_errors.get(board.id, "串口不可用")
                return f"错误: 板卡 {board.name} ({board.serial_port}) 连接失败 — {reason}"
            return await conn.write_serial(command)

        endpoint = f"{board.host}:{board.port or 22}"
        if not conn.is_connected:
            reason = conn.last_error or self._last_errors.get(board.id, "SSH 连接建立失败")
            return f"错误: 板卡 {board.name} ({endpoint}) 连接失败 — {reason}"

        try:
            return await conn.exec_ssh(command, timeout=timeout)
        except Exception as exc:
            await self.disconnect(board.id)
            reason = format_board_conn_error(exc, host=board.host or "", port=board.port or 22)
            # 仅当旧缓存长连接因空闲过期断开时尝试重连一次；若本身已是新建连接失败则直接返回错误，杜绝循环重试
            if not was_reused:
                self._last_errors[board.id] = reason
                return f"错误: 板卡 {board.name} ({endpoint}) 命令执行失败 — {reason}"

            conn2, _ = await self._get_or_open(board, eff_password, connect_timeout=connect_timeout)
            if not conn2.is_connected:
                r2 = conn2.last_error or reason
                self._last_errors[board.id] = r2
                return f"错误: 板卡 {board.name} ({endpoint}) 重连失败 — {r2}"
            try:
                return await conn2.exec_ssh(command, timeout=timeout)
            except Exception as exc2:
                await self.disconnect(board.id)
                r2 = format_board_conn_error(exc2, host=board.host or "", port=board.port or 22)
                self._last_errors[board.id] = r2
                return f"错误: 板卡 {board.name} ({endpoint}) 命令执行失败 — {r2}"

    async def upload_gzipped_bytes_to_board(
        self,
        board: Board,
        remote_path: str,
        raw_bytes: bytes,
        mode: str = "0755",
        password: str = "",
        timeout: int = 30,
    ) -> tuple[bool, str]:
        """将宿主机交叉编译生成的 ELF 二进制进行 gzip 压缩后直传至开发板指定路径"""
        if board.conn_type != ConnType.SSH.value:
            return False, f"板卡 {board.name} 当前协议 ({board.conn_type}) 不支持二进制直传"

        gz_payload = await asyncio.to_thread(gzip.compress, raw_bytes, 6)
        eff_password = password or board.ssh_password or ""
        conn, was_reused = await self._get_or_open(board, eff_password)
        endpoint = f"{board.host}:{board.port or 22}"
        if not conn.is_connected:
            reason = conn.last_error or self._last_errors.get(board.id, "SSH 连接建立失败")
            return False, f"板卡 {board.name} ({endpoint}) 连接失败 — {reason}"

        try:
            return await conn.upload_gzipped_ssh(remote_path, gz_payload, mode=mode, timeout=timeout)
        except Exception as exc:
            await self.disconnect(board.id)
            reason = format_board_conn_error(exc, host=board.host or "", port=board.port or 22)
            if not was_reused:
                self._last_errors[board.id] = reason
                return False, f"板卡 {board.name} ({endpoint}) 上传失败 — {reason}"
            conn2, _ = await self._get_or_open(board, eff_password)
            if not conn2.is_connected:
                return False, f"板卡 {board.name} ({endpoint}) 重连失败 — {conn2.last_error or reason}"
            try:
                return await conn2.upload_gzipped_ssh(remote_path, gz_payload, mode=mode, timeout=timeout)
            except Exception as exc2:
                await self.disconnect(board.id)
                r2 = format_board_conn_error(exc2, host=board.host or "", port=board.port or 22)
                self._last_errors[board.id] = r2
                return False, f"板卡 {board.name} ({endpoint}) 上传失败 — {r2}"

    async def check_health_detail(self, board: Board, password: str = "") -> tuple[BoardStatus, str]:
        """探测板子连通性并返回 (状态, 失败原因字符串)"""
        try:
            if board.conn_type == ConnType.REMOTE.value:
                from app.api.ws_boards import get_remote_ws

                if get_remote_ws(board.id) is not None:
                    return (BoardStatus.BUSY if board.locked_by else BoardStatus.ONLINE), ""
                if board.last_heartbeat and (utc_now_naive() - board.last_heartbeat) <= timedelta(seconds=60):
                    return (BoardStatus.BUSY if board.locked_by else BoardStatus.ONLINE), ""
                return BoardStatus.OFFLINE, "未收到远端 bridge.ps1 心跳（超过 60 秒未响应）"

            if board.conn_type == ConnType.SERIAL.value:
                from app.api.ws_terminal import is_serial_terminal_active

                if is_serial_terminal_active(board.id):
                    return (BoardStatus.BUSY if board.locked_by else BoardStatus.ONLINE), ""
                conn, _ = await self._get_or_open(board, password)
                if conn.is_connected:
                    return (BoardStatus.BUSY if board.locked_by else BoardStatus.ONLINE), ""
                return BoardStatus.OFFLINE, (conn.last_error or "串口无法打开")

            eff_password = password or board.ssh_password or ""
            out = await self.exec_on_board(board, "echo __lab_ping__", eff_password, timeout=6, connect_timeout=5.0)
            if "__lab_ping__" in out:
                return (BoardStatus.BUSY if board.locked_by else BoardStatus.ONLINE), ""
            reason = out[len("错误:"):].strip() if out.startswith("错误:") else (out.strip()[:200] or "SSH 心跳无响应")
            return BoardStatus.OFFLINE, reason
        except Exception as exc:
            return BoardStatus.OFFLINE, format_board_conn_error(exc, host=board.host or "", port=board.port or 22)

    async def check_health(self, board: Board, password: str = "") -> BoardStatus:
        st, _ = await self.check_health_detail(board, password=password)
        return st


# 全局单例
board_manager = BoardManager()
