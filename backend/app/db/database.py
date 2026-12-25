"""数据库初始化与轻量级无损列迁移"""
from __future__ import annotations

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

_sqlite_connect_args = {"timeout": 15} if settings.DATABASE_URL.startswith("sqlite") else {}
engine = create_async_engine(settings.DATABASE_URL, echo=False, connect_args=_sqlite_connect_args)
async_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

if settings.DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_wal_pragma(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.execute("PRAGMA busy_timeout=15000;")
        finally:
            cursor.close()


class Base(DeclarativeBase):
    pass


async def _ensure_board_columns(conn) -> None:
    """对既有 SQLite boards 表执行幂等补列，确保升级不丢失已有数据"""
    if not settings.DATABASE_URL.startswith("sqlite"):
        return
    res = await conn.execute(text("PRAGMA table_info(boards)"))
    existing_cols = {row[1] for row in res.fetchall()}

    migrations = [
        ("ssh_alias", "VARCHAR(100)"),
        ("discovery_source", "VARCHAR(30) DEFAULT 'manual'"),
        ("auto_maintain", "BOOLEAN DEFAULT 1"),
        ("hw_info", "TEXT DEFAULT '{}'"),
    ]
    for col_name, col_def in migrations:
        if col_name not in existing_cols:
            await conn.execute(text(f"ALTER TABLE boards ADD COLUMN {col_name} {col_def}"))


async def _ensure_c_program_columns(conn) -> None:
    """对既有 SQLite custom_c_programs 表执行幂等补列，保留所有已有自定义受测程序"""
    if not settings.DATABASE_URL.startswith("sqlite"):
        return
    res = await conn.execute(text("PRAGMA table_info(custom_c_programs)"))
    existing_cols = {row[1] for row in res.fetchall()}
    if not existing_cols:
        return
    migrations = [
        ("author", "VARCHAR(100) DEFAULT ''"),
        ("prog_type", "VARCHAR(60) DEFAULT ''"),
        ("shared_resources", "VARCHAR(240) DEFAULT ''"),
        ("extra_tags", "VARCHAR(240) DEFAULT ''"),
    ]
    for col_name, col_def in migrations:
        if col_name not in existing_cols:
            await conn.execute(text(f"ALTER TABLE custom_c_programs ADD COLUMN {col_name} {col_def}"))


async def init_db() -> None:
    """创建所有表并自动补齐新增列"""
    async with engine.begin() as conn:
        from app.models.user import User  # noqa: F401
        from app.models.board import Board  # noqa: F401
        from app.models.experiment import Experiment  # noqa: F401
        from app.models.booking import Booking  # noqa: F401
        from app.models.permission import PermissionRequest  # noqa: F401
        from app.models.user_permission import UserPermissionOverride  # noqa: F401
        from app.models.audit_log import BoardAuditLog  # noqa: F401
        from app.models.llm_config import LLMProviderConfig  # noqa: F401
        from app.models.contention_run import ContentionRun  # noqa: F401
        from app.models.c_program import (  # noqa: F401
            CustomCProgram,
            UserFavoriteCProgram,
            AutoTuneJob,
            BatchContentionJob,
            ExperimentCuration,
            ContentionScheme,
            ProgramBoardVerification,
        )

        await conn.run_sync(Base.metadata.create_all)
        await _ensure_board_columns(conn)
        await _ensure_c_program_columns(conn)


async def get_db():
    """获取数据库会话"""
    async with async_session_factory() as session:
        try:
            yield session
        finally:
            await session.close()
