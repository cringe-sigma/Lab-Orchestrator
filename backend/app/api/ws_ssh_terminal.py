"""
WebSocket — 交互式 SSH 终端（支持 SSH 跳板机、硬排他锁自动保护、共享预约与终端窗口自适应）
浏览器中打开 SSH 终端 → WebSocket → 后端 asyncssh (可选 Jump Host) → 板子
"""
from __future__ import annotations

import asyncio
import json
import asyncssh
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, Query, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from jose import jwt, JWTError

from app.db.database import get_db
from app.models.board import Board, BoardStatus, ConnType
from app.models.user import User
from app.models.audit_log import record_audit_log
from app.api.auth import get_effective_permissions
from app.services.board_manager import open_ssh_with_optional_jump, format_board_conn_error
from app.services.scheduler import verify_board_exclusive_access, utc_now_naive
from app.config import settings

router = APIRouter(tags=["WS-SSH终端"])


@router.websocket("/ws/ssh-terminal/{board_id}")
async def ssh_terminal(
    ws: WebSocket,
    board_id: int,
    token: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    # 1. JWT 认证
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        user_id = int(payload["sub"])
    except (JWTError, ValueError):
        await ws.close(code=4001, reason="无效的认证令牌")
        return

    user = await db.get(User, user_id)
    if not user or not user.is_active:
        await ws.close(code=4001, reason="用户不存在或已禁用")
        return

    # 2. RBAC 权限检查
    effective_perms = await get_effective_permissions(user, db)
    if "boards:exec" not in effective_perms:
        await ws.close(code=4003, reason="权限不足: 需要操作板子权限")
        return

    board = await db.get(Board, board_id)
    if not board or not board.is_active or board.conn_type != ConnType.SSH.value:
        await ws.close(code=4002, reason="板子不存在或不是SSH类型")
        return

    # 3. 硬排他锁 + 活跃预约门控（含共享预约）
    try:
        await verify_board_exclusive_access(db, board, user, require_booking=True)
    except HTTPException as exc:
        await ws.close(code=4003, reason=str(exc.detail)[:120])
        return

    await ws.accept()

    # 若当前未手动上锁，则在交互终端存活期间自动加会话排他锁，断开时自动释放
    auto_locked = False
    if board.locked_by is None:
        board.locked_by = user.id
        board.locked_at = utc_now_naive()
        board.status = BoardStatus.BUSY.value
        auto_locked = True
        await db.commit()

    await record_audit_log(
        db,
        user.id,
        user.username,
        "terminal:ssh_open",
        board_id=board.id,
        board_name=board.name,
        details=f"打开交互式 SSH 终端 ({board.username or 'root'}@{board.host}:{board.port or 22})",
    )

    ssh_conn = None
    tunnel_conn = None
    ssh_session = None

    try:
        ssh_conn, tunnel_conn = await open_ssh_with_optional_jump(board)
        ws_passthrough_queue: asyncio.Queue[tuple[str, bytes | str]] = asyncio.Queue()

        class ShellSession(asyncssh.SSHClientSession):
            def __init__(self):
                self.chan = None

            def connection_made(self, chan):
                self.chan = chan

            def shell_requested(self):
                return True

            def session_started(self):
                pass

            def data_received(self, data, datatype):
                ws_passthrough_queue.put_nowait(("data", data))

            def connection_lost(self, exc):
                ws_passthrough_queue.put_nowait(("closed", str(exc) if exc else ""))

        session_holder = ShellSession()
        _, ssh_session = await ssh_conn.create_session(
            lambda: session_holder,
            term_type="xterm-256color",
            term_size=(100, 30),
            encoding=None,
        )

        jump_note = f" (via {board.jump_host})" if board.jump_host else ""
        await ws.send_text(
            json.dumps(
                {
                    "type": "connected",
                    "host": board.host,
                    "board_name": board.name,
                    "message": f"SSH {board.username or 'root'}@{board.host}:{board.port or 22}{jump_note}",
                },
                ensure_ascii=False,
            )
        )

        async def ssh_to_ws() -> None:
            while True:
                typ, data_payload = await ws_passthrough_queue.get()
                if typ == "closed":
                    try:
                        await ws.close()
                    except Exception:
                        pass
                    break
                if typ == "data":
                    text = (
                        data_payload.decode("utf-8", errors="replace")
                        if isinstance(data_payload, (bytes, bytearray))
                        else str(data_payload)
                    )
                    await ws.send_text(json.dumps({"type": "data", "text": text}, ensure_ascii=False))

        async def ws_to_ssh() -> None:
            while True:
                try:
                    raw = await ws.receive_text()
                except WebSocketDisconnect:
                    break
                try:
                    msg = json.loads(raw)
                    mtype = msg.get("type")
                    if mtype == "input" and session_holder.chan:
                        session_holder.chan.write(msg.get("text", "").encode("utf-8"))
                    elif mtype == "resize" and session_holder.chan:
                        cols = max(20, int(msg.get("cols", 100)))
                        rows = max(5, int(msg.get("rows", 30)))
                        session_holder.chan.change_terminal_size(cols, rows)
                except json.JSONDecodeError:
                    if session_holder.chan:
                        session_holder.chan.write(raw.encode("utf-8"))

        read_task = asyncio.create_task(ssh_to_ws())
        write_task = asyncio.create_task(ws_to_ssh())

        _, pending = await asyncio.wait(
            [read_task, write_task],
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()

    except WebSocketDisconnect:
        pass
    except Exception as exc:
        reason = format_board_conn_error(exc, host=board.host or "", port=board.port or 22)
        try:
            await ws.send_text(
                json.dumps(
                    {"type": "error", "text": f"SSH 连接失败（已终止，未自动重试）: {reason}"},
                    ensure_ascii=False,
                )
            )
            await ws.close(code=4004, reason=reason[:110])
        except Exception:
            pass
    finally:
        if session_holder := locals().get("session_holder"):
            if getattr(session_holder, "chan", None):
                session_holder.chan.close()
        if ssh_conn:
            ssh_conn.close()
        if tunnel_conn:
            tunnel_conn.close()

        if auto_locked:
            try:
                refreshed = await db.get(Board, board_id)
                if refreshed and refreshed.locked_by == user.id:
                    refreshed.locked_by = None
                    refreshed.locked_at = None
                    if refreshed.status == BoardStatus.BUSY.value:
                        refreshed.status = BoardStatus.ONLINE.value
                    await db.commit()
            except Exception:
                pass
