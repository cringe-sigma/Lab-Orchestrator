"""预约管理 API"""
from __future__ import annotations

import json
from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.models.booking import Booking
from app.models.user import User
from app.api.auth import require_permission
from app.services.scheduler import (
    Scheduler,
    utc_now_naive,
    parse_to_utc_naive,
    format_utc_iso,
)

router = APIRouter(prefix="/api/bookings", tags=["预约管理"])


class BookingCreate(BaseModel):
    board_id: int
    title: str = ""
    start_time: str  # ISO 格式
    end_time: str


class BookingSharePayload(BaseModel):
    user_ids: list[int] = Field(default_factory=list)


class BookingResponse(BaseModel):
    id: int
    user_id: int
    board_id: int
    title: str
    start_time: str
    end_time: str
    status: str
    shared_with: list[int]
    created_at: str


def _parse_shared(raw: str | None) -> list[int]:
    try:
        parsed = json.loads(raw or "[]")
        return [int(x) for x in parsed] if isinstance(parsed, list) else []
    except (ValueError, TypeError):
        return []


@router.get("/", response_model=list[BookingResponse])
async def list_bookings(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("bookings:read")),
):
    """获取当前用户相关的预约（含被他人共享的预约，自动同步最新状态）"""
    scheduler = Scheduler(db)
    bookings = await scheduler.get_user_bookings(user.id)
    return [
        BookingResponse(
            id=b.id,
            user_id=b.user_id,
            board_id=b.board_id,
            title=b.title or "",
            start_time=format_utc_iso(b.start_time) or "",
            end_time=format_utc_iso(b.end_time) or "",
            status=b.status,
            shared_with=_parse_shared(b.shared_with),
            created_at=format_utc_iso(b.created_at) or "",
        )
        for b in bookings
    ]


@router.post("/")
async def create_booking(
    data: BookingCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("bookings:create")),
):
    """创建预约（若开始时间在当前时刻附近则立即进入 active 状态）"""
    try:
        start = parse_to_utc_naive(data.start_time)
        end = parse_to_utc_naive(data.end_time)
    except ValueError:
        raise HTTPException(status_code=400, detail="时间格式无效，请使用 ISO 时间格式")

    if start >= end:
        raise HTTPException(status_code=400, detail="开始时间必须早于结束时间")

    # 允许 5 分钟容差，方便团队成员选择“现在立即开始”
    if start < utc_now_naive() - timedelta(minutes=5):
        raise HTTPException(status_code=400, detail="不能预约过去的时间")

    scheduler = Scheduler(db)
    result = await scheduler.create_booking(
        user.id,
        data.board_id,
        data.title,
        start,
        end,
        is_admin=(user.role == "admin"),
    )

    if not result["success"]:
        raise HTTPException(status_code=409, detail=result["message"])
    return result


@router.post("/{booking_id}/cancel")
async def cancel_booking(
    booking_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("bookings:cancel")),
):
    """取消预约（创建者本人或管理员可取消）"""
    booking = await db.get(Booking, booking_id)
    if not booking or (booking.user_id != user.id and user.role != "admin"):
        raise HTTPException(status_code=404, detail="预约不存在或无权取消")
    if booking.status in ("completed", "cancelled", "expired"):
        raise HTTPException(status_code=400, detail="预约已结束或已取消")

    scheduler = Scheduler(db)
    await scheduler.cancel_booking(booking_id)
    return {"success": True}


@router.post("/{booking_id}/share")
async def share_booking(
    booking_id: int,
    data: BookingSharePayload,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("bookings:create")),
):
    """共享预约给团队其他成员"""
    booking = await db.get(Booking, booking_id)
    if not booking or (booking.user_id != user.id and user.role != "admin"):
        raise HTTPException(status_code=404, detail="预约不存在或无权共享")
    if booking.status in ("cancelled", "completed", "expired"):
        raise HTTPException(status_code=400, detail="预约已结束或已取消")

    shared = _parse_shared(booking.shared_with)
    for uid in data.user_ids:
        if uid != booking.user_id and uid not in shared:
            target_user = await db.get(User, uid)
            if target_user and target_user.is_active:
                shared.append(uid)
    booking.shared_with = json.dumps(shared)
    await db.commit()
    return {"success": True, "shared_with": shared}


@router.get("/schedule")
async def get_schedule(
    date: str = "",
    days: int = Query(default=7, ge=1, le=31),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("bookings:read")),
):
    """获取指定起始日期起 N 天内的所有板子预约时间表（默认 7 天供周日历视图使用）"""
    scheduler = Scheduler(db)
    await scheduler.sync_booking_statuses()

    if not date:
        base = utc_now_naive().replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        try:
            # 前端传入本地周一起始日期 YYYY-MM-DD，前后各扩 1 天缓冲避免跨时区截断
            parsed = parse_to_utc_naive(date)
            base = parsed.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
            days = days + 2
        except ValueError:
            raise HTTPException(status_code=400, detail="日期格式无效")

    range_end = base + timedelta(days=days)

    result = await db.execute(
        select(Booking).where(
            Booking.start_time < range_end,
            Booking.end_time > base,
            Booking.status.in_(["pending", "active"]),
        )
    )
    bookings = list(result.scalars().all())

    user_ids = {b.user_id for b in bookings}
    users_map: dict[int, str] = {}
    if user_ids:
        u_res = await db.execute(select(User).where(User.id.in_(user_ids)))
        for u in u_res.scalars().all():
            users_map[u.id] = u.display_name or u.username

    slots = [
        {
            "id": b.id,
            "board_id": b.board_id,
            "title": b.title or "预约",
            "start": format_utc_iso(b.start_time) or "",
            "end": format_utc_iso(b.end_time) or "",
            "status": b.status,
            "user_id": b.user_id,
            "user_name": users_map.get(b.user_id, f"用户#{b.user_id}"),
            "shared_with": _parse_shared(b.shared_with),
        }
        for b in bookings
    ]
    return {"slots": slots}
