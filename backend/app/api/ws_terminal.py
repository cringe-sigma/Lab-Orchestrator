"""
WebSocket — 交互式串口终端（含硬排他锁、共享预约与操作审计）
"""
from __future__ import annotations

import asyncio
import json
import serial
import serial.tools.list_ports
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, Query, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from jose import jwt, JWTError

from app.config import settings
from app.db.database import get_db
from app.models.board import Board, BoardStatus, ConnType
from app.models.user import User
from app.models.audit_log import record_audit_log
from app.api.auth import require_permission, get_effective_permissions
from app.services.scheduler import verify_board_exclusive_access, utc_now_naive

router = APIRouter(tags=["WS-串口终端"])

# 活跃的串口终端连接 {board_id: {ws, serial, task, ...}}
_active_terminals: dict[int, dict] = {}


def is_serial_terminal_active(board_id: int) -> bool:
    return board_id in _active_terminals


@router.websocket("/ws/terminal/{board_id}")
async def serial_terminal(
    ws: WebSocket,
    board_id: int,
    token: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    """交互式串口终端 WebSocket 端点"""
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

    effective_perms = await get_effective_permissions(user, db)
    if "boards:exec" not in effective_perms:
        await ws.close(code=4003, reason="权限不足: 需要操作板子权限")
        return

    board = await db.get(Board, board_id)
    if not board or not board.is_active or board.conn_type != ConnType.SERIAL.value:
        await ws.close(code=4002, reason="板子不存在或不是串口类型")
        return

    if board_id in _active_terminals:
        await ws.close(code=4003, reason="该串口正被另一个终端窗口占用")
        return

    try:
        await verify_board_exclusive_access(db, board, user, require_booking=True)
    except HTTPException as exc:
        await ws.close(code=4003, reason=str(exc.detail)[:120])
        return

    await ws.accept()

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
        "terminal:serial_open",
        board_id=board.id,
        board_name=board.name,
        details=f"打开交互式串口终端 ({board.serial_port} @ {board.serial_baud}bps)",
    )

    ser = None
    read_task = None

    try:
        port = board.serial_port or "COM1"
        baud = board.serial_baud or 115200

        ser = serial.Serial(
            port=port,
            baudrate=baud,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=0.05,
        )

        await ws.send_text(
            json.dumps(
                {
                    "type": "connected",
                    "port": port,
                    "baud": baud,
                    "board_name": board.name,
                    "message": f"串口 {port} @ {baud}bps 已连接",
                },
                ensure_ascii=False,
            )
        )

        _active_terminals[board_id] = {"ws": ws, "serial": ser, "task": None}

        async def read_serial_loop() -> None:
            try:
                while True:
                    if ser and ser.is_open:
                        data = ser.read(1024)
                        if data:
                            try:
                                text = data.decode("utf-8", errors="replace")
                                await ws.send_text(json.dumps({"type": "data", "text": text}, ensure_ascii=False))
                            except Exception:
                                await ws.send_text(json.dumps({"type": "data", "hex": data.hex()}))
                    await asyncio.sleep(0.02)
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                try:
                    await ws.send_text(json.dumps({"type": "error", "text": f"读取错误: {exc}"}, ensure_ascii=False))
                except Exception:
                    pass

        read_task = asyncio.create_task(read_serial_loop())
        _active_terminals[board_id]["task"] = read_task

        while True:
            try:
                raw = await ws.receive_text()
                msg = json.loads(raw)
                msg_type = msg.get("type", "")

                if msg_type == "input":
                    text = msg.get("text", "")
                    if ser and ser.is_open:
                        if msg.get("mode") == "hex":
                            ser.write(bytes.fromhex(text.replace(" ", "")))
                        else:
                            ser.write(text.encode("utf-8"))
                elif msg_type == "ctrl":
                    signal = msg.get("signal", "")
                    if signal == "dtr" and ser:
                        ser.dtr = not ser.dtr
                    elif signal == "rts" and ser:
                        ser.rts = not ser.rts
                elif msg_type == "baud":
                    new_baud = int(msg.get("value", 115200))
                    if ser and ser.is_open:
                        ser.baudrate = new_baud
                        await ws.send_text(json.dumps({"type": "info", "text": f"波特率已改为 {new_baud}"}))
                elif msg_type == "flush":
                    if ser and ser.is_open:
                        ser.reset_input_buffer()
                        ser.reset_output_buffer()
                        await ws.send_text(json.dumps({"type": "info", "text": "缓冲区已清空"}))
            except json.JSONDecodeError:
                if ser and ser.is_open:
                    ser.write(raw.encode("utf-8"))

    except WebSocketDisconnect:
        pass
    except serial.SerialException as exc:
        try:
            await ws.send_text(json.dumps({"type": "error", "text": f"串口错误: {exc}"}, ensure_ascii=False))
        except Exception:
            pass
    except Exception as exc:
        try:
            await ws.send_text(json.dumps({"type": "error", "text": f"终端错误: {exc}"}, ensure_ascii=False))
        except Exception:
            pass
    finally:
        if read_task:
            read_task.cancel()
            try:
                await read_task
            except asyncio.CancelledError:
                pass
        if ser and ser.is_open:
            ser.close()
        _active_terminals.pop(board_id, None)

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


@router.get("/api/terminal/ports")
async def list_serial_ports(user: User = Depends(require_permission("boards:read"))):
    """列出服务器上的所有可用串口"""
    ports = [
        {
            "device": p.device,
            "name": p.name,
            "description": p.description,
            "hwid": p.hwid,
        }
        for p in serial.tools.list_ports.comports()
    ]
    return {"ports": ports}
