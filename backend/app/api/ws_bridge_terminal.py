"""WebSocket 中继 — bridge 终端（已补齐双向鉴权与排他锁检查）"""
from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, Query, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from jose import jwt, JWTError

from app.config import settings
from app.db.database import get_db
from app.models.board import Board
from app.models.user import User
from app.api.auth import get_effective_permissions
from app.services.scheduler import verify_board_exclusive_access

router = APIRouter(tags=["WS-Bridge终端"])

_bridge_sockets: dict[int, WebSocket] = {}
_client_sockets: dict[int, WebSocket] = {}


@router.websocket("/ws/bridge-terminal/{board_id}")
async def bridge_terminal(
    ws: WebSocket,
    board_id: int,
    token: str = Query(default=""),
    db: AsyncSession = Depends(get_db),
):
    """网桥端或前端终端连接此端点，带强制身份校验"""
    board = await db.get(Board, board_id)
    if not board or not board.is_active:
        await ws.close(code=4002, reason="板子不存在")
        return

    headers_map = {k.lower(): v for k, v in ws.headers.items()}
    is_bridge = "x-bridge-register" in headers_map

    if is_bridge:
        bridge_token = headers_map.get("x-board-token") or token
        if not board.board_token or bridge_token != board.board_token:
            await ws.close(code=4001, reason="无效的网桥 Token")
            return

        await ws.accept()
        _bridge_sockets[board_id] = ws
        try:
            while True:
                data = await ws.receive_text()
                client = _client_sockets.get(board_id)
                if client:
                    await client.send_text(data)
        except WebSocketDisconnect:
            pass
        finally:
            _bridge_sockets.pop(board_id, None)
    else:
        try:
            payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
            user_id = int(payload["sub"])
        except (JWTError, ValueError):
            await ws.close(code=4001, reason="无效的认证令牌")
            return

        user = await db.get(User, user_id)
        if not user or not user.is_active:
            await ws.close(code=4001, reason="用户不存在")
            return

        perms = await get_effective_permissions(user, db)
        if "boards:exec" not in perms:
            await ws.close(code=4003, reason="权限不足")
            return

        try:
            await verify_board_exclusive_access(db, board, user, require_booking=True)
        except HTTPException as exc:
            await ws.close(code=4003, reason=str(exc.detail)[:120])
            return

        await ws.accept()
        _client_sockets[board_id] = ws
        try:
            while True:
                data = await ws.receive_text()
                bridge = _bridge_sockets.get(board_id)
                if bridge:
                    await bridge.send_text(data)
        except WebSocketDisconnect:
            pass
        finally:
            _client_sockets.pop(board_id, None)
