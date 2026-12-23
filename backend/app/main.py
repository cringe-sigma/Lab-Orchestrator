"""Lab Orchestrator — FastAPI 入口（含预约生命周期同步与 SSH 板卡自动发现/遥测维护守护协程）"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import os
from fastapi import Depends, FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.config import settings
from app.db.database import init_db, async_session_factory
from app.api import ai_analyst, auth, boards, experiments, bookings, llm, contention, ws_boards, ws_terminal, ws_ssh_terminal, ws_bridge_terminal
from app.services.network_access import build_public_access_info
from app.services.tunnel_manager import tunnel_manager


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
    tunnel_manager.start_background_watchdog(local_port=8088)
    try:
        yield
    finally:
        tunnel_manager.shutdown()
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
    version="0.1.0",
    lifespan=lifespan,
)

# GZip 压缩 — 公网 4G/5G 或内网穿透访问时将前端静态包与实验 JSON 体积压缩约 70%
app.add_middleware(GZipMiddleware, minimum_size=500)


@app.middleware("http")
async def cache_static_assets_for_mobile(request, call_next):
    """对带哈希指纹的前端静态 chunk 启用长效缓存，加速手机 4G/5G 与公网隧道二次与并发加载"""
    response = await call_next(request)
    path = request.url.path
    if response.status_code == 200:
        if path.startswith("/assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif path.startswith("/manual/") or path.startswith("/demo/"):
            response.headers.setdefault("Cache-Control", "public, max-age=3600")
    return response

# CORS — 支持本机、实验室局域网、公网 IPv6 及反向代理跨端访问
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://.*",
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
app.include_router(ai_analyst.router)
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


class PublicTunnelConfigureBody(BaseModel):
    enabled: bool | None = None
    mode: str | None = None
    cf_token: str | None = None
    custom_domain_url: str | None = None
    vps_host: str | None = None
    vps_user: str | None = None
    vps_ssh_port: int | None = None
    vps_remote_port: int | None = None


@app.get("/api/access-endpoints")
async def get_access_endpoints(
    port: int = Query(default=8088, ge=1, le=65535),
    _user=Depends(auth.get_current_user),
):
    """返回当前主机的内置公网隧道状态、公网 IPv6、局域网 IPv4、mDNS 主机名及穿透配置指南"""
    return build_public_access_info(
        server_port=port,
        tunnel_status=tunnel_manager.get_status(),
    )


@app.get("/api/public-tunnel")
async def get_public_tunnel_status(_user=Depends(auth.get_current_user)):
    return tunnel_manager.get_status()


@app.post("/api/public-tunnel/configure")
async def configure_public_tunnel(
    body: PublicTunnelConfigureBody,
    _user=Depends(auth.get_current_user),
):
    payload = body.model_dump(exclude_none=True)
    return await asyncio.to_thread(tunnel_manager.configure, payload, 9.5)


@app.post("/api/public-tunnel/restart")
async def restart_public_tunnel(_user=Depends(auth.get_current_user)):
    return await asyncio.to_thread(tunnel_manager.restart, 9.5)


# 若已执行 npm run build 生成 frontend/dist，支持直接通过后端单端口 (8088) 托管生产级 SPA 页面
_frontend_dist = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist"))
if os.path.isdir(_frontend_dist) and os.path.isfile(os.path.join(_frontend_dist, "index.html")):
    _assets_dir = os.path.join(_frontend_dist, "assets")
    if os.path.isdir(_assets_dir):
        app.mount("/assets", StaticFiles(directory=_assets_dir), name="frontend_assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa_fallback(full_path: str):
        if full_path == "api" or full_path.startswith("api/") or full_path.startswith("assets/"):
            from fastapi import HTTPException
            raise HTTPException(status_code=404, detail="Resource not found")
        candidate = os.path.abspath(os.path.join(_frontend_dist, full_path))
        if full_path and candidate.startswith(_frontend_dist) and os.path.isfile(candidate):
            resp = FileResponse(candidate)
            if full_path.endswith(".html"):
                resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            return resp
        index_resp = FileResponse(os.path.join(_frontend_dist, "index.html"))
        index_resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return index_resp
