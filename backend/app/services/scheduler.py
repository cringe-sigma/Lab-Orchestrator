"""预约调度与板卡排他访问控制引擎"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.booking import Booking
from app.models.board import Board, BoardStatus
from app.models.user import User


def utc_now_naive() -> datetime:
    """返回无时区信息的标准 UTC 时间（适配 SQLite DateTime 存储与比较）"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def parse_to_utc_naive(iso_str: str) -> datetime:
    """将 ISO 时间字符串统一转换为无时区 UTC datetime"""
    cleaned = iso_str.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def format_utc_iso(dt: datetime | None) -> str | None:
    """输出带 Z 后缀的标准 UTC ISO 字符串，避免前端时区解析偏移"""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None).isoformat() + "Z"
    return dt.isoformat() + "Z"


class Scheduler:
    """预约调度 & 板子排他控制"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def sync_booking_statuses(self) -> int:
        """根据当前 UTC 时间自动推进预约状态:
        - pending 且 start_time <= now < end_time  -> active
        - pending 且 end_time <= now               -> expired
        - active  且 end_time <= now               -> completed (同时清理到期用户的板卡锁)
        返回发生状态变更的记录数。
        """
        now = utc_now_naive()
        stmt = select(Booking).where(Booking.status.in_(["pending", "active"]))
        result = await self.db.execute(stmt)
        bookings = list(result.scalars().all())

        changed = 0
        completed_pairs: list[tuple[int, int]] = []

        for bk in bookings:
            if bk.status == "pending":
                if bk.end_time <= now:
                    bk.status = "expired"
                    changed += 1
                elif bk.start_time <= now < bk.end_time:
                    bk.status = "active"
                    changed += 1
            elif bk.status == "active":
                if bk.end_time <= now:
                    bk.status = "completed"
                    changed += 1
                    completed_pairs.append((bk.board_id, bk.user_id))

        # 若预约到期结束，自动释放对应板卡上已过期的非管理员占用锁
        for board_id, user_id in completed_pairs:
            board = await self.db.get(Board, board_id)
            if board and board.locked_by == user_id:
                user = await self.db.get(User, user_id)
                if not user or user.role != "admin":
                    still_active = await self.has_user_active_booking(user_id, board_id, sync=False)
                    if not still_active:
                        board.locked_by = None
                        board.locked_at = None
                        if board.status == BoardStatus.BUSY.value:
                            board.status = BoardStatus.ONLINE.value

        if changed > 0:
            await self.db.commit()
        return changed

    async def has_user_active_booking(self, user_id: int, board_id: int, sync: bool = True) -> bool:
        """判断指定用户是否拥有该板卡当前生效的预约（含被他人共享的预约）"""
        if sync:
            await self.sync_booking_statuses()

        stmt = select(Booking).where(
            and_(
                Booking.board_id == board_id,
                Booking.status == "active",
            )
        )
        result = await self.db.execute(stmt)
        for bk in result.scalars().all():
            if bk.user_id == user_id:
                return True
            try:
                shared_ids = json.loads(bk.shared_with or "[]")
                if user_id in shared_ids:
                    return True
            except (ValueError, TypeError):
                continue
        return False

    async def is_board_available(self, board_id: int, start: datetime, end: datetime) -> bool:
        """检查板子在时间段内是否可用"""
        await self.sync_booking_statuses()
        stmt = select(Booking).where(
            and_(
                Booking.board_id == board_id,
                Booking.status.in_(["pending", "active"]),
                Booking.start_time < end,
                Booking.end_time > start,
            )
        )
        result = await self.db.execute(stmt)
        return result.scalars().first() is None

    async def create_booking(
        self,
        user_id: int,
        board_id: int,
        title: str,
        start: datetime,
        end: datetime,
        is_admin: bool = False,
    ) -> dict:
        """创建预约（若开始时间已到则立即置为 active）"""
        board = await self.db.get(Board, board_id)
        if not board or not board.is_active:
            return {"success": False, "message": "目标板子不存在或已停用"}

        max_hours = settings.BOOKING_MAX_DURATION_HOURS
        if not is_admin and (end - start) > timedelta(hours=max_hours):
            return {"success": False, "message": f"单次预约时长不能超过 {max_hours} 小时"}

        available = await self.is_board_available(board_id, start, end)
        if not available:
            return {"success": False, "message": "该时段板子已被预约"}

        now = utc_now_naive()
        initial_status = "active" if start <= now < end else "pending"

        booking = Booking(
            user_id=user_id,
            board_id=board_id,
            title=title or "实验预约",
            start_time=start,
            end_time=end,
            status=initial_status,
        )
        self.db.add(booking)
        await self.db.commit()
        await self.db.refresh(booking)
        return {"success": True, "booking_id": booking.id, "status": booking.status}

    async def activate_booking(self, booking_id: int) -> bool:
        """激活预约"""
        booking = await self.db.get(Booking, booking_id)
        if not booking or booking.status != "pending":
            return False
        booking.status = "active"
        await self.db.commit()
        return True

    async def complete_booking(self, booking_id: int) -> None:
        """完成预约"""
        booking = await self.db.get(Booking, booking_id)
        if booking:
            booking.status = "completed"
            await self.db.commit()

    async def cancel_booking(self, booking_id: int) -> None:
        """取消预约，若该用户锁定了对应板卡且无其他生效预约则一并解锁"""
        booking = await self.db.get(Booking, booking_id)
        if booking:
            booking.status = "cancelled"
            board = await self.db.get(Board, booking.board_id)
            if board and board.locked_by == booking.user_id:
                board.locked_by = None
                board.locked_at = None
                if board.status == BoardStatus.BUSY.value:
                    board.status = BoardStatus.ONLINE.value
            await self.db.commit()

    async def get_user_bookings(self, user_id: int) -> list[Booking]:
        """获取与用户相关的所有预约（本人创建 + 被共享）"""
        await self.sync_booking_statuses()
        stmt = select(Booking).order_by(Booking.start_time.desc())
        result = await self.db.execute(stmt)
        all_bookings = list(result.scalars().all())

        visible: list[Booking] = []
        for bk in all_bookings:
            if bk.user_id == user_id:
                visible.append(bk)
                continue
            try:
                shared_ids = json.loads(bk.shared_with or "[]")
                if user_id in shared_ids:
                    visible.append(bk)
            except (ValueError, TypeError):
                continue
        return visible


async def verify_board_exclusive_access(
    db: AsyncSession,
    board: Board,
    user: User,
    require_booking: bool = True,
) -> None:
    """统一校验板卡操作准入（硬排他锁 + 活跃预约门控）

    规则:
    1. 硬排他锁最高优先级：只要 board.locked_by 不为空且不是当前 user.id，
       即便是另一个管理员也拒绝直接执行命令/开终端，防止并发污染正在运行的争用实验！
       （管理员若需接管，必须显式调用强制解锁接口。）
    2. 预约门控：非 admin 用户必须拥有该板卡当前状态为 active 的预约（含共享预约）。
    """
    scheduler = Scheduler(db)
    await scheduler.sync_booking_statuses()

    if board.locked_by and board.locked_by != user.id:
        locker = await db.get(User, board.locked_by)
        locker_name = (locker.display_name or locker.username) if locker else f"用户#{board.locked_by}"
        raise HTTPException(
            status_code=403,
            detail=f"板子正被 {locker_name} 独占锁定中（防实验干扰）。请等待对方释放锁，或由管理员显式强制解锁。",
        )

    if require_booking and user.role != "admin":
        has_active = await scheduler.has_user_active_booking(user.id, board.id, sync=False)
        if not has_active:
            raise HTTPException(
                status_code=403,
                detail="需要先预约该板子且处于生效时段内才能操作。请先在日历或预约页创建预约。",
            )
