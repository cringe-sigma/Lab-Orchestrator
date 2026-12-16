"""多核共享存储干扰编排、C11 逐核源码预览与实板配对测量 API"""
from __future__ import annotations

import json
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.models.board import Board
from app.models.user import User
from app.models.contention_run import ContentionRun
from app.models.c_program import CustomCProgram, AutoTuneJob
from app.api.auth import require_permission
from app.services.scheduler import format_utc_iso, utc_now_naive
from app.services.c_library_service import list_all_c_programs, scan_board_c_directory
from app.services.autotune_engine import (
    AutoTuneLaunchRequest,
    start_autotune_job,
    stop_autotune_job,
    is_autotune_running,
)
from app.services.contention_engine import (
    VICTIM_TEMPLATES,
    PRIMITIVE_CATALOG,
    ContentionExperimentSpec,
    get_scenario_presets,
    generate_contention_c_source,
    launch_contention_measurement,
    is_contention_running,
    stop_contention_run,
)

router = APIRouter(prefix="/api/contention", tags=["多核干扰工作台"])


class ContentionRunResponse(BaseModel):
    id: int
    user_id: int
    board_id: int
    name: str
    status: str
    config: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    generated_code: str = ""
    log: str = ""
    error_reason: str = ""
    created_at: str
    completed_at: str | None = None


def _to_run_resp(row: ContentionRun, include_code: bool = False) -> ContentionRunResponse:
    try:
        cfg = json.loads(row.config_json or "{}")
    except ValueError:
        cfg = {}
    try:
        metrics = json.loads(row.metrics_json or "{}")
    except ValueError:
        metrics = {}

    return ContentionRunResponse(
        id=row.id,
        user_id=row.user_id,
        board_id=row.board_id,
        name=row.name,
        status=row.status,
        config=cfg if isinstance(cfg, dict) else {},
        metrics=metrics if isinstance(metrics, dict) else {},
        generated_code=(row.generated_code or "") if include_code else "",
        log=(row.log or "") if include_code else "",
        error_reason=row.error_reason or "",
        created_at=format_utc_iso(row.created_at) or "",
        completed_at=format_utc_iso(row.completed_at),
    )


@router.get("/catalog")
async def get_contention_catalog(
    llc_kb: int = Query(default=1024, ge=64, le=65536),
    total_cores: int = Query(default=4, ge=2, le=32),
    user: User = Depends(require_permission("experiments:read")),
):
    """获取多核干扰原语目录、被测程序模板及按板卡 C_LLC 自适应的预设争用场景"""
    return {
        "primitives": PRIMITIVE_CATALOG,
        "victim_templates": VICTIM_TEMPLATES,
        "presets": get_scenario_presets(llc_kb=llc_kb, total_cores=total_cores),
    }


@router.post("/preview-code")
async def preview_generated_c_code(
    spec: ContentionExperimentSpec,
    user: User = Depends(require_permission("experiments:read")),
):
    """实时生成将植入开发板各核心执行的完整 C11 同步测量源码供用户检视或二次修改"""
    return {"c_source": generate_contention_c_source(spec)}


@router.get("/runs", response_model=list[ContentionRunResponse])
async def list_contention_runs(
    board_id: int | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    stmt = select(ContentionRun).order_by(ContentionRun.created_at.desc()).limit(limit)
    if board_id:
        stmt = stmt.where(ContentionRun.board_id == board_id)
    res = await db.execute(stmt)
    return [_to_run_resp(r, include_code=False) for r in res.scalars().all()]


@router.get("/runs/{run_id}", response_model=ContentionRunResponse)
async def get_contention_run(
    run_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    row = await db.get(ContentionRun, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="多核测量记录不存在")
    return _to_run_resp(row, include_code=True)


@router.post("/runs", response_model=ContentionRunResponse)
async def start_contention_run(
    spec: ContentionExperimentSpec,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:run")),
):
    """一键向目标开发板植入逐核干扰程序并启动后台多轮配对测量"""
    row = await launch_contention_measurement(db, spec, user)
    return _to_run_resp(row, include_code=True)


@router.post("/runs/{run_id}/stop", response_model=ContentionRunResponse)
async def cancel_contention_measurement(
    run_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:run")),
):
    row = await db.get(ContentionRun, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="多核测量记录不存在")
    if row.user_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail="仅创建者或管理员可停止测量")

    stopped = await stop_contention_run(run_id)
    await db.refresh(row)
    if not stopped and row.status == "running":
        row.status = "failed"
        row.error_reason = "已手动重置运行状态"
        row.completed_at = utc_now_naive()
        await db.commit()
        await db.refresh(row)
    return _to_run_resp(row, include_code=True)


@router.delete("/runs/{run_id}")
async def delete_contention_run(
    run_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:create")),
):
    row = await db.get(ContentionRun, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="多核测量记录不存在")
    if row.user_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail="仅创建者或管理员可删除该记录")
    if is_contention_running(run_id):
        raise HTTPException(status_code=409, detail="测量正在进行中，请先点击停止再删除")

    await db.delete(row)
    await db.commit()
    return {"success": True}


# ================================================================
#  C 程序基准库管理 & 板端目录扫描 & 多核自动调参 API
# ================================================================


class CustomCProgramCreate(BaseModel):
    name: str
    category: str = "自定义基准"
    source_type: str = "c_snippet"  # c_snippet | full_c_file | board_binary
    c_code: str = ""
    board_path: str = ""
    compile_flags: str = "-O2"
    run_args: str = ""
    working_set_kb: int = 1024
    default_iters: int = 4
    sensitivity_tags: str = "自定义访存程序"
    description: str = ""


class BoardDirScanRequest(BaseModel):
    board_id: int
    directory: str = "~"


class AutoTuneJobResponse(BaseModel):
    id: int
    user_id: int
    board_id: int
    name: str
    mode: str
    status: str
    budget: int
    suite_size_k: int
    rounds_per_eval: int
    programs: list[dict[str, Any]] = Field(default_factory=list)
    result: dict[str, Any] = Field(default_factory=dict)
    log: str = ""
    error_reason: str = ""
    created_at: str
    completed_at: str | None = None


def _to_autotune_resp(job: AutoTuneJob, include_log: bool = False) -> AutoTuneJobResponse:
    try:
        progs = json.loads(job.programs_json or "[]")
    except ValueError:
        progs = []
    try:
        res = json.loads(job.result_json or "{}")
    except ValueError:
        res = {}
    return AutoTuneJobResponse(
        id=job.id,
        user_id=job.user_id,
        board_id=job.board_id,
        name=job.name,
        mode=job.mode,
        status=job.status,
        budget=job.budget,
        suite_size_k=job.suite_size_k,
        rounds_per_eval=job.rounds_per_eval,
        programs=progs if isinstance(progs, list) else [],
        result=res if isinstance(res, dict) else {},
        log=(job.log or "") if include_log else "",
        error_reason=job.error_reason or "",
        created_at=format_utc_iso(job.created_at) or "",
        completed_at=format_utc_iso(job.completed_at),
    )


@router.get("/c-library")
async def get_c_program_library(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """获取完整 C 程序基准库（内置 10 款跨领域嵌入式 C 基准 + 团队自定义/扫描导入程序）"""
    return {"programs": await list_all_c_programs(db)}


@router.post("/c-library")
async def add_custom_c_program(
    data: CustomCProgramCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:create")),
):
    """新增自定义 C 函数片段、板端 .c 源文件或可执行程序进入共享基准库"""
    if not data.name.strip():
        raise HTTPException(status_code=400, detail="程序名称不能为空")
    if data.source_type == "c_snippet" and not data.c_code.strip():
        raise HTTPException(status_code=400, detail="请填写 C 语言核心函数体代码")
    if data.source_type in ("full_c_file", "board_binary") and not data.board_path.strip():
        raise HTTPException(status_code=400, detail="请填写板端文件路径")

    item = CustomCProgram(
        user_id=user.id,
        name=data.name.strip(),
        category=data.category.strip() or "自定义基准",
        source_type=data.source_type,
        c_code=data.c_code,
        board_path=data.board_path.strip(),
        compile_flags=data.compile_flags.strip() or "-O2",
        run_args=data.run_args.strip(),
        working_set_kb=max(32, min(65536, data.working_set_kb)),
        default_iters=max(1, min(500, data.default_iters)),
        sensitivity_tags=data.sensitivity_tags.strip(),
        description=data.description.strip(),
        is_active=True,
        created_at=utc_now_naive(),
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return {"success": True, "key": f"custom:{item.id}", "programs": await list_all_c_programs(db)}


@router.post("/c-library/scan-board")
async def scan_board_programs(
    data: BoardDirScanRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """通过 SSH 快速扫描目标开发板指定目录下的 .c 文件与可执行程序"""
    board = await db.get(Board, data.board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="目标板卡不存在")
    files = await scan_board_c_directory(board, data.directory)
    return {"files": files}


@router.delete("/c-library/{prog_id}")
async def delete_custom_c_program(
    prog_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:create")),
):
    item = await db.get(CustomCProgram, prog_id)
    if not item or not item.is_active:
        raise HTTPException(status_code=404, detail="该自定义程序不存在")
    if item.user_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail="仅创建者或管理员可移除该程序")
    item.is_active = False
    await db.commit()
    return {"success": True}


@router.get("/autotune", response_model=list[AutoTuneJobResponse])
async def list_autotune_jobs(
    board_id: int | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=60),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    stmt = select(AutoTuneJob).order_by(AutoTuneJob.created_at.desc()).limit(limit)
    if board_id:
        stmt = stmt.where(AutoTuneJob.board_id == board_id)
    res = await db.execute(stmt)
    return [_to_autotune_resp(j, include_log=False) for j in res.scalars().all()]


@router.get("/autotune/{job_id}", response_model=AutoTuneJobResponse)
async def get_autotune_job(
    job_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    job = await db.get(AutoTuneJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="自动调参任务不存在")
    return _to_autotune_resp(job, include_log=True)


@router.post("/autotune", response_model=AutoTuneJobResponse)
async def launch_autotune(
    req: AutoTuneLaunchRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:run")),
):
    """基于勾选的一组 C 程序基准启动多核干扰自动调参与 Top-K 套件合成"""
    job = await start_autotune_job(db, req, user)
    return _to_autotune_resp(job, include_log=True)


@router.post("/autotune/{job_id}/stop", response_model=AutoTuneJobResponse)
async def cancel_autotune(
    job_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:run")),
):
    job = await db.get(AutoTuneJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="自动调参任务不存在")
    if job.user_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail="仅创建者或管理员可停止调参")
    stopped = await stop_autotune_job(job_id)
    await db.refresh(job)
    if not stopped and job.status == "running":
        job.status = "failed"
        job.error_reason = "已手动重置运行状态"
        job.completed_at = utc_now_naive()
        await db.commit()
        await db.refresh(job)
    return _to_autotune_resp(job, include_log=True)


@router.delete("/autotune/{job_id}")
async def delete_autotune(
    job_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:create")),
):
    job = await db.get(AutoTuneJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="自动调参任务不存在")
    if job.user_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail="仅创建者或管理员可删除")
    if is_autotune_running(job_id):
        raise HTTPException(status_code=409, detail="调参任务正在运行中，请先停止再删除")
    await db.delete(job)
    await db.commit()
    return {"success": True}
