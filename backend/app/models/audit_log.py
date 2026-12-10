"""板子操作与实验全量审计日志"""
from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, DateTime, Text
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.database import Base


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class BoardAuditLog(Base):
    __tablename__ = "board_audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    username = Column(String(50), default="")
    action = Column(String(40), nullable=False)  # board:create / board:lock / board:exec / experiment:run / ai:tool ...
    board_id = Column(Integer, nullable=True, index=True)
    board_name = Column(String(100), default="")
    details = Column(Text, default="")
    created_at = Column(DateTime, default=_utc_now_naive)


async def record_audit_log(
    db: AsyncSession,
    user_id: int,
    username: str,
    action: str,
    board_id: int | None = None,
    board_name: str = "",
    details: str = "",
    commit: bool = True,
) -> None:
    """统一写入操作审计日志（满足 CLAUDE.md 全操作可审计要求）"""
    log = BoardAuditLog(
        user_id=user_id,
        username=username,
        action=action,
        board_id=board_id,
        board_name=board_name,
        details=details[:2000] if details else "",
    )
    db.add(log)
    if commit:
        await db.commit()
