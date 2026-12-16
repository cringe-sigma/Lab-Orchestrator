"""Lab Orchestrator — FastAPI 入口（含预约生命周期同步与 SSH 板卡自动发现/遥测维护守护协程）"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.db.database import init_db, async_session_factory
from app.api import auth, boards, experiments, bookings, llm, contention, ws_boards, ws_terminal, ws_ssh_terminal, ws_bridge_terminal


async def _booking_sync_loop() -> None:
    """后台定时同步预约生命周期（pending -> active -> completed/expired）与过期锁释放"""
    from app.services.scheduler import Scheduler

    while True:
        try:
            async with async_session_factory() as session:
                scheduler = Scheduler(session)
                await scheduler.sync_booking_statuses()
        except asyncio.CancelledError:
            break
        except Exception as exc:
            print(f"[Scheduler] 后台同步异常: {exc}")
        await asyncio.sleep(30)


async def _board_maintenance_loop() -> None:
    """后台定时同步服务器 ~/.ssh/config 并自动刷新所有未锁定 SSH 板卡的在线状态与硬件/温控/定频遥测"""
    from app.services.board_discovery import maintain_all_ssh_boards

    while True:
        try:
            async with async_session_factory() as session:
                await maintain_all_ssh_boards(session)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            print(f"[BoardMaintenance] 自动巡检异常: {exc}")
        await asyncio.sleep(20)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用启动/关闭生命周期"""
    await init_db()
    print(f"[{settings.APP_NAME}] 数据库初始化与无损迁移完成")
    print(f"[{settings.APP_NAME}] AI Agent: {'已配置' if settings.ANTHROPIC_API_KEY else '未配置(请在.env中设置ANTHROPIC_API_KEY)'}")

    booking_task = asyncio.create_task(_booking_sync_loop())
    maint_task = asyncio.create_task(_board_maintenance_loop())
    try:
        yield
    finally:
        for t in (booking_task, maint_task):
            t.cancel()
        for t in (booking_task, maint_task):
            try:
                await t
            except asyncio.CancelledError:
                pass
        from app.services.board_manager import board_manager
        await board_manager.disconnect_all()
        print(f"[{settings.APP_NAME}] 已关闭")


app = FastAPI(
    title=settings.APP_NAME,
    version="0.3.0",
    lifespan=lifespan,
)

# CORS — 允许前端 dev server 跨域访问
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5174",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册路由
app.include_router(auth.router)
app.include_router(boards.router)
app.include_router(experiments.router)
app.include_router(bookings.router)
app.include_router(llm.router)
app.include_router(contention.router)
app.include_router(ws_terminal.router)
app.include_router(ws_ssh_terminal.router)
app.include_router(ws_boards.router)
app.include_router(ws_bridge_terminal.router)

# 静态文件 — 远程计算机可直接下载脚本
static_dir = os.path.join(os.path.dirname(__file__), "..", "static")
if os.path.isdir(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.get("/api/health")
async def health():
    return {"status": "ok", "app": settings.APP_NAME}
