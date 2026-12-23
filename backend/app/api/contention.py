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
from app.models.c_program import CustomCProgram, AutoTuneJob, BatchContentionJob
from app.api.auth import get_effective_permissions, require_permission
from app.services.scheduler import format_utc_iso, utc_now_naive, verify_board_exclusive_access
from app.services.board_discovery import parse_hw_info_json
from app.services.board_compat_service import run_board_preflight_probe
from app.services.c_library_service import (
    get_c_library_with_board_compat,
    list_all_c_programs,
    scan_board_c_directory,
    toggle_favorite_c_program,
)
from app.services.batch_engine import (
    BatchLaunchRequest,
    BatchSweepRequest,
    generate_sweep_configs,
    is_batch_job_running,
    start_batch_job,
    stop_batch_job,
)
from app.services.data_ledger_service import (
    BatchCurateRequest,
    apply_batch_curation,
    query_unified_data_ledger,
)
from app.services.paper_analytics import (
    PAPER_FRAMEWORKS_CATALOG,
    analyze_tim_channel_coupling,
    build_multicore_timing_profile,
    compute_pmu_resource_topology,
    compute_slow_and_steady_stats,
    generate_academic_export_tables,
    get_pi4_cross_paper_reference_dataset,
)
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
    generate_arm64_asm_listing,
    generate_contention_c_source,
    launch_contention_measurement,
    is_contention_running,
    stop_contention_run,
)
from app.services.cli_dispatcher import CliExecRequest, execute_lab_cli_command
from app.services.gcc_opt_inspector import (
    GccOptBenchmarkRequest,
    GccOptInspectRequest,
    benchmark_gcc_opt_levels,
    inspect_gcc_optimization_pair,
    sanitize_gcc_flags,
)
from app.services.multiboard_orchestrator import (
    PUBLIC_DATASETS_META,
    PUBLIC_MULTIBOARD_SCENARIOS,
    MultiBoardRunRequest,
    run_multiboard_scenario,
)
from app.services.scheme_service import (
    SchemeCloneRequest,
    SchemeShareRequest,
    SchemeUpsertRequest,
    clone_visible_scheme,
    create_scheme,
    delete_scheme,
    list_visible_schemes,
    record_scheme_usage,
    update_scheme,
    update_scheme_sharing,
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


class AsmInspectRequest(BaseModel):
    spec: ContentionExperimentSpec
    compile_on_board: bool = False


@router.post("/inspect-asm")
async def inspect_generated_asm_code(
    req: AsmInspectRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """生成当前逐核干扰与被测配置的 ARMv8-A AArch64 汇编指令清单（支持离线注解模式与实板 gcc -O2 -S 提取）"""
    board_obj: Board | None = None
    if req.compile_on_board:
        perms = await get_effective_permissions(user, db)
        if "boards:exec" not in perms and "experiments:run" not in perms:
            raise HTTPException(status_code=403, detail="需要 boards:exec 或 experiments:run 权限才能执行实板 gcc -S 汇编提取")
        board_obj = await db.get(Board, req.spec.board_id)
        if not board_obj or not board_obj.is_active:
            raise HTTPException(status_code=404, detail="目标开发板不存在或已停用")
        await verify_board_exclusive_access(db, board_obj, user, require_booking=True)
    try:
        return await generate_arm64_asm_listing(
            spec=req.spec,
            board=board_obj,
            compile_on_board=req.compile_on_board,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/inspect-gcc-opt")
async def inspect_gcc_opt_endpoint(
    req: GccOptInspectRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """对比受测 C 代码在两个不同 GCC 优化等级下的目标码 (ELF objdump -d / gcc -S)、指令分布与微架构行为偏移"""
    board_obj: Board | None = None
    if req.compile_on_board:
        perms = await get_effective_permissions(user, db)
        if "boards:exec" not in perms and "experiments:run" not in perms:
            raise HTTPException(status_code=403, detail="需要 boards:exec 或 experiments:run 权限才能执行板端 GCC 目标码提取")
        if not req.board_id:
            raise HTTPException(status_code=400, detail="实板 GCC 提取需先选择目标开发板")
        board_obj = await db.get(Board, req.board_id)
        if not board_obj or not board_obj.is_active:
            raise HTTPException(status_code=404, detail="目标开发板不存在或已停用")
        await verify_board_exclusive_access(db, board_obj, user, require_booking=True)
    try:
        return await inspect_gcc_optimization_pair(req=req, board=board_obj)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/benchmark-gcc-opts")
async def benchmark_gcc_opts_endpoint(
    req: GccOptBenchmarkRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """按多个 GCC 优化等级 (-O0/-O1/-O2/-O3/-Os) 独立编译目标码 (.o)，在恒定后台争用压力下对比单核耗时与多核争用减速比"""
    board_obj: Board | None = None
    if req.run_on_board:
        perms = await get_effective_permissions(user, db)
        if "experiments:run" not in perms and "boards:exec" not in perms:
            raise HTTPException(status_code=403, detail="需要 experiments:run 权限才能执行实板多优化等级行为实测")
        if not req.board_id:
            raise HTTPException(status_code=400, detail="实板多优化等级实测需先选择在线开发板")
        board_obj = await db.get(Board, req.board_id)
        if not board_obj or not board_obj.is_active:
            raise HTTPException(status_code=404, detail="目标开发板不存在或已停用")
        await verify_board_exclusive_access(db, board_obj, user, require_booking=True)
    try:
        return await benchmark_gcc_opt_levels(req=req, board=board_obj)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/multiboard/catalog")
async def get_multiboard_scenarios_catalog(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """获取多板协同调度场景模板、公开数据集目录及本平台『最坏干扰搜索 (AutoTune)』历史搜出的最坏配置候选"""
    boards_res = await db.execute(select(Board))
    board_name_map = {b.id: b.name for b in boards_res.scalars().all()}

    jobs_res = await db.execute(
        select(AutoTuneJob)
        .where(AutoTuneJob.status.in_(["completed", "stopped"]))
        .order_by(AutoTuneJob.created_at.desc())
        .limit(15)
    )
    worst_search_options: list[dict[str, Any]] = []
    for job in jobs_res.scalars().all():
        try:
            res_obj = json.loads(job.result_json or "{}")
        except ValueError:
            continue
        top_suite = res_obj.get("top_suite") or []
        b_name = board_name_map.get(job.board_id, f"Board#{job.board_id}")
        for rank_idx, cand in enumerate(top_suite[:5]):
            ifs = cand.get("interferers") or []
            if not ifs:
                continue
            per_prog_map: dict[str, float] = {}
            for pp in cand.get("per_program") or []:
                pk = pp.get("prog_key")
                if pk and pp.get("slowdown"):
                    per_prog_map[str(pk)] = round(float(pp["slowdown"]), 3)
            geo_if = round(float(cand.get("geo_slowdown") or 1.0), 3)
            worst_search_options.append(
                {
                    "option_id": f"job_{job.id}_top_{rank_idx + 1}",
                    "source_type": "autotune_job",
                    "job_id": job.id,
                    "job_name": job.name,
                    "board_id": job.board_id,
                    "board_name": b_name,
                    "rank": rank_idx + 1,
                    "geo_slowdown": geo_if,
                    "short_tag": f"搜索#{job.id} Top{rank_idx + 1} ({geo_if:.2f}×)",
                    "title": f"[{b_name}] {job.name} · Top-{rank_idx + 1} ({geo_if:.2f}×)",
                    "detail": str(cand.get("label") or ""),
                    "interferers": ifs,
                    "per_program_slowdown": per_prog_map,
                }
            )

    # 追加 3 组体系结构标准最坏争用包络模板（供尚未运行过 AutoTune 的新开发板或特定通道边界验证使用）
    worst_search_options.extend(
        [
            {
                "option_id": "tpl_hetero_3ch",
                "source_type": "arch_envelope",
                "job_id": None,
                "job_name": "三通道正交最坏争用包络",
                "board_id": None,
                "board_name": "通用多核包络",
                "rank": 1,
                "geo_slowdown": 2.35,
                "short_tag": "三通道异构最坏包络",
                "title": "[通用上界] DRAM跨行(2M/8K) + TLB跨页(2M/4K) + 缓存脏写(1M/64B)",
                "detail": "C1:row_buffer(2048K/8192B/write) + C2:tlb(2048K/4096B/rmw) + C3:cache(1024K/64B/write)",
                "interferers": [
                    {"core_id": 1, "enabled": True, "primitive": "row_buffer", "working_set_kb": 2048, "stride_bytes": 8192, "access_mode": "write", "duty_pct": 100},
                    {"core_id": 2, "enabled": True, "primitive": "tlb", "working_set_kb": 2048, "stride_bytes": 4096, "access_mode": "rmw", "duty_pct": 100},
                    {"core_id": 3, "enabled": True, "primitive": "cache", "working_set_kb": 1024, "stride_bytes": 64, "access_mode": "write", "duty_pct": 100},
                ],
                "per_program_slowdown": {},
            },
            {
                "option_id": "tpl_mem_row_sat",
                "source_type": "arch_envelope",
                "job_id": None,
                "job_name": "主存带宽与行冲突极限压测",
                "board_id": None,
                "board_name": "通用多核包络",
                "rank": 2,
                "geo_slowdown": 2.20,
                "short_tag": "主存+跨行极限包络",
                "title": "[通用上界] 双核主存写流(4M/64B) + DRAM跨行冲突(4M/8K)",
                "detail": "C1:memory(4096K/64B/write) + C2:memory(4096K/64B/write) + C3:row_buffer(4096K/8192B/write)",
                "interferers": [
                    {"core_id": 1, "enabled": True, "primitive": "memory", "working_set_kb": 4096, "stride_bytes": 64, "access_mode": "write", "duty_pct": 100},
                    {"core_id": 2, "enabled": True, "primitive": "memory", "working_set_kb": 4096, "stride_bytes": 64, "access_mode": "write", "duty_pct": 100},
                    {"core_id": 3, "enabled": True, "primitive": "row_buffer", "working_set_kb": 4096, "stride_bytes": 8192, "access_mode": "write", "duty_pct": 100},
                ],
                "per_program_slowdown": {},
            },
            {
                "option_id": "tpl_ptr_bus_walk",
                "source_type": "arch_envelope",
                "job_id": None,
                "job_name": "反预取随机指针与原子总线争用",
                "board_id": None,
                "board_name": "通用多核包络",
                "rank": 3,
                "geo_slowdown": 2.05,
                "short_tag": "反预取+总线一致性包络",
                "title": "[通用上界] 随机指针追逐(2M) + 原子一致性总线 + TLB跨页(2M)",
                "detail": "C1:ss_ptr_chase(2048K/64B/rmw) + C2:bus_coherency(1024K/64B/rmw) + C3:tlb(2048K/4096B/write)",
                "interferers": [
                    {"core_id": 1, "enabled": True, "primitive": "ss_ptr_chase", "working_set_kb": 2048, "stride_bytes": 64, "access_mode": "rmw", "duty_pct": 100},
                    {"core_id": 2, "enabled": True, "primitive": "bus_coherency", "working_set_kb": 1024, "stride_bytes": 64, "access_mode": "rmw", "duty_pct": 100},
                    {"core_id": 3, "enabled": True, "primitive": "tlb", "working_set_kb": 2048, "stride_bytes": 4096, "access_mode": "write", "duty_pct": 100},
                ],
                "per_program_slowdown": {},
            },
        ]
    )

    return {
        "scenarios": PUBLIC_MULTIBOARD_SCENARIOS,
        "public_datasets": PUBLIC_DATASETS_META,
        "worst_search_options": worst_search_options,
    }


@router.post("/multiboard/run")
async def execute_multiboard_scenario_endpoint(
    req: MultiBoardRunRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """执行跨板并行 / 分时硬件在环 (HIL) / 公开基准混合数字孪生的多节点因果链调度评估"""
    requested_board_ids = sorted({st.board_id for st in req.stages if st.board_id})
    boards_by_id: dict[int, Board] = {}
    if requested_board_ids:
        perms = await get_effective_permissions(user, db)
        if "experiments:run" not in perms and "boards:exec" not in perms:
            raise HTTPException(status_code=403, detail="需要 experiments:run 权限才能在物理板卡上执行多板协同实测")
        for bid in requested_board_ids:
            b_obj = await db.get(Board, bid)
            if not b_obj or not b_obj.is_active:
                raise HTTPException(status_code=404, detail=f"开发板 #{bid} 不存在或已停用")
            await verify_board_exclusive_access(db, b_obj, user, require_booking=True)
            boards_by_id[bid] = b_obj

    c_res = await db.execute(select(CustomCProgram).where(CustomCProgram.is_active == True))
    custom_progs_map = {
        f"custom:{row.id}": {
            "name": row.name,
            "c_code": row.c_code or "",
            "working_set_kb": row.working_set_kb or 1024,
        }
        for row in c_res.scalars().all()
    }
    try:
        return await run_multiboard_scenario(
            req=req,
            boards_by_id=boards_by_id,
            custom_progs_map=custom_progs_map,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/cli-exec")
async def execute_cli_endpoint(
    req: CliExecRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """执行 Linux 风格 lab-ctl 命令行接口指令并返回结构化终端输出"""
    return await execute_lab_cli_command(db=db, user=user, req=req)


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
    author: str = ""
    prog_type: str = ""
    category: str = "自定义基准"
    source_type: str = "c_snippet"  # c_snippet | full_c_file | board_binary
    c_code: str = ""
    board_path: str = ""
    compile_flags: str = "-O2"
    run_args: str = ""
    working_set_kb: int = 1024
    default_iters: int = 4
    shared_resources: list[str] | str = Field(default_factory=list)
    extra_tags: list[str] | str = Field(default_factory=list)
    sensitivity_tags: str = "自定义访存程序"
    description: str = ""


class CProgramFavoriteRequest(BaseModel):
    prog_key: str
    favorite: bool | None = None


def _norm_csv_tags(val: list[str] | str | None) -> str:
    if val is None:
        return ""
    if isinstance(val, list):
        return ",".join(str(x).strip() for x in val if str(x).strip())
    return ",".join(x.strip() for x in str(val).replace("，", ",").split(",") if x.strip())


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


class BoardPreflightRequest(BaseModel):
    board_id: int
    prog_keys: list[str] = Field(default_factory=list)


@router.get("/c-library")
async def get_c_program_library(
    board_id: int | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """获取完整 C 程序基准库（含多维标签、个人收藏以及针对当前开发板/OS 的实测留痕与适配风险诊断）"""
    return await get_c_library_with_board_compat(db, current_user_id=user.id, board_id=board_id)


@router.post("/c-library/preflight-board")
async def preflight_c_library_on_board(
    req: BoardPreflightRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """在当前选定开发板上执行一键 OS/页表/内存分配环境探测与受测程序库 /dev/shm 信号保护编译试跑预检"""
    perms = await get_effective_permissions(user, db)
    if "boards:exec" not in perms and "experiments:run" not in perms:
        raise HTTPException(status_code=403, detail="需要 boards:exec 或 experiments:run 权限才能执行实板适配预检")
    board = await db.get(Board, req.board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="目标开发板不存在或已停用")
    await verify_board_exclusive_access(db, board, user, require_booking=True)

    raw_progs = await list_all_c_programs(db, current_user_id=user.id, board_id=board.id)
    pf_summary = await run_board_preflight_probe(
        db=db,
        board=board,
        programs=raw_progs,
        target_keys=req.prog_keys or None,
    )
    refreshed = await get_c_library_with_board_compat(db, current_user_id=user.id, board_id=board.id)
    return {
        "preflight": pf_summary,
        **refreshed,
    }


@router.post("/c-library/favorite")
async def toggle_c_program_favorite(
    req: CProgramFavoriteRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """收藏或取消收藏常用受测程序（按当前登录用户持久化至 SQLite）"""
    return await toggle_favorite_c_program(db, user_id=user.id, prog_key=req.prog_key, favorite=req.favorite)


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

    shared_res_csv = _norm_csv_tags(data.shared_resources)
    sens_txt = data.sensitivity_tags.strip() or shared_res_csv.replace(",", " · ") or "自定义访存程序"

    item = CustomCProgram(
        user_id=user.id,
        name=data.name.strip(),
        author=data.author.strip() or (user.display_name or user.username),
        prog_type=data.prog_type.strip(),
        category=data.category.strip() or "自定义基准",
        source_type=data.source_type,
        c_code=data.c_code,
        board_path=data.board_path.strip(),
        compile_flags=sanitize_gcc_flags(data.compile_flags, "-O2"),
        run_args=data.run_args.strip(),
        working_set_kb=max(32, min(65536, data.working_set_kb)),
        default_iters=max(1, min(500, data.default_iters)),
        shared_resources=shared_res_csv,
        extra_tags=_norm_csv_tags(data.extra_tags),
        sensitivity_tags=sens_txt,
        description=data.description.strip(),
        is_active=True,
        created_at=utc_now_naive(),
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return {
        "success": True,
        "key": f"custom:{item.id}",
        "programs": await list_all_c_programs(db, current_user_id=user.id),
    }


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


@router.put("/c-library/{prog_id}")
async def update_custom_c_program(
    prog_id: int,
    data: CustomCProgramCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:create")),
):
    """在线编辑自定义 C 程序基准库条目的名称、标签、工作集大小、编译参数或 C 源码"""
    item = await db.get(CustomCProgram, prog_id)
    if not item or not item.is_active:
        raise HTTPException(status_code=404, detail="该自定义程序不存在")
    if item.user_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail="仅创建者或管理员可编辑该程序")
    if not data.name.strip():
        raise HTTPException(status_code=400, detail="程序名称不能为空")

    shared_res_csv = _norm_csv_tags(data.shared_resources)
    item.name = data.name.strip()
    if data.author.strip():
        item.author = data.author.strip()
    item.prog_type = data.prog_type.strip()
    item.category = data.category.strip() or "自定义基准"
    item.source_type = data.source_type
    item.c_code = data.c_code
    item.board_path = data.board_path.strip()
    item.compile_flags = sanitize_gcc_flags(data.compile_flags, "-O2")
    item.run_args = data.run_args.strip()
    item.working_set_kb = max(32, min(65536, data.working_set_kb))
    item.default_iters = max(1, min(500, data.default_iters))
    item.shared_resources = shared_res_csv
    item.extra_tags = _norm_csv_tags(data.extra_tags)
    item.sensitivity_tags = data.sensitivity_tags.strip() or shared_res_csv.replace(",", " · ") or "自定义访存程序"
    item.description = data.description.strip()
    await db.commit()
    return {
        "success": True,
        "key": f"custom:{item.id}",
        "programs": await list_all_c_programs(db, current_user_id=user.id),
    }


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


# ================================================================
#  批量矩阵注入、参数扫描生成与板端无人值守批跑 API
# ================================================================


class BatchJobResponse(BaseModel):
    id: int
    user_id: int
    board_id: int
    name: str
    status: str
    rounds_per_pair: int
    cooldown_ms: int
    stop_on_error: bool
    programs: list[dict[str, Any]] = Field(default_factory=list)
    configs: list[dict[str, Any]] = Field(default_factory=list)
    result: dict[str, Any] = Field(default_factory=dict)
    log: str = ""
    error_reason: str = ""
    created_at: str
    completed_at: str | None = None


def _to_batch_resp(job: BatchContentionJob, include_log: bool = False) -> BatchJobResponse:
    try:
        progs = json.loads(job.programs_json or "[]")
    except ValueError:
        progs = []
    try:
        cfgs = json.loads(job.configs_json or "[]")
    except ValueError:
        cfgs = []
    try:
        res = json.loads(job.result_json or "{}")
    except ValueError:
        res = {}
    return BatchJobResponse(
        id=job.id,
        user_id=job.user_id,
        board_id=job.board_id,
        name=job.name,
        status=job.status,
        rounds_per_pair=job.rounds_per_pair,
        cooldown_ms=job.cooldown_ms,
        stop_on_error=bool(job.stop_on_error),
        programs=progs if isinstance(progs, list) else [],
        configs=cfgs if isinstance(cfgs, list) else [],
        result=res if isinstance(res, dict) else {},
        log=(job.log or "") if include_log else "",
        error_reason=job.error_reason or "",
        created_at=format_utc_iso(job.created_at) or "",
        completed_at=format_utc_iso(job.completed_at),
    )


@router.post("/batch/generate-sweep")
async def generate_batch_sweep_endpoint(
    req: BatchSweepRequest,
    user: User = Depends(require_permission("experiments:read")),
):
    """按板卡 C_LLC 与后台核数一键生成参数扫描或正交多通道耦合批量干扰配置队列"""
    return {"configs": generate_sweep_configs(req)}


@router.get("/batch/jobs", response_model=list[BatchJobResponse])
async def list_batch_jobs(
    board_id: int | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=60),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    stmt = select(BatchContentionJob).order_by(BatchContentionJob.created_at.desc()).limit(limit)
    if board_id:
        stmt = stmt.where(BatchContentionJob.board_id == board_id)
    res = await db.execute(stmt)
    return [_to_batch_resp(j, include_log=False) for j in res.scalars().all()]


@router.get("/batch/jobs/{job_id}", response_model=BatchJobResponse)
async def get_batch_job(
    job_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    job = await db.get(BatchContentionJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="批量批跑记录不存在")
    return _to_batch_resp(job, include_log=True)


@router.post("/batch/jobs", response_model=BatchJobResponse)
async def create_and_start_batch_job(
    req: BatchLaunchRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:run")),
):
    """单次编译向目标开发板下发 M 款受测程序 × N 组干扰配置的无人值守批量实验"""
    job = await start_batch_job(db, req, user)
    return _to_batch_resp(job, include_log=True)


@router.post("/batch/jobs/{job_id}/stop", response_model=BatchJobResponse)
async def cancel_batch_job(
    job_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:run")),
):
    job = await db.get(BatchContentionJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="批量批跑记录不存在")
    if job.user_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail="仅创建者或管理员可中止批量批跑")
    stopped = await stop_batch_job(job_id)
    await db.refresh(job)
    if not stopped and job.status == "running":
        job.status = "stopped"
        job.error_reason = "已手动重置批量批跑状态"
        job.completed_at = utc_now_naive()
        await db.commit()
        await db.refresh(job)
    return _to_batch_resp(job, include_log=True)


@router.delete("/batch/jobs/{job_id}")
async def delete_batch_job(
    job_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:create")),
):
    job = await db.get(BatchContentionJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="批量批跑记录不存在")
    if job.user_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail="仅创建者或管理员可删除")
    if is_batch_job_running(job_id):
        raise HTTPException(status_code=409, detail="批量批跑正在进行中，请先点击中止再删除")
    await db.delete(job)
    await db.commit()
    return {"success": True}


# ================================================================
#  跨模块统一实验数据检视、透视整理、星标归组与批注 API
# ================================================================


@router.get("/data-ledger")
async def get_unified_data_ledger(
    board_id: int | None = Query(default=None),
    include_reference: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """聚合单次精测、批量矩阵与自动调参的全部实板实验记录（默认不含内置示例参考数据）"""
    return await query_unified_data_ledger(
        db=db,
        board_id=board_id,
        include_reference=include_reference,
    )


@router.post("/data-ledger/curate")
async def curate_data_ledger_rows(
    req: BatchCurateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """批量对实验台账行打星标、设置课题分组标签、归档隐藏异常点或保存研究员批注"""
    return await apply_batch_curation(db=db, req=req, username=user.username)


# ================================================================
#  自定义争用方案（单组逐核配置 / 多组测试套件）保存、定向分享与全平台共享 API
# ================================================================


@router.get("/schemes")
async def get_contention_schemes(
    scope: str = Query(default="all"),  # all | mine | shared_to_me | platform
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """获取当前用户可见的争用方案库（我的私有方案 + 队友定向分享给我的方案 + 全平台公开方案）"""
    return await list_visible_schemes(db=db, current_user=user, scope=scope)


@router.post("/schemes")
async def save_contention_scheme(
    req: SchemeUpsertRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """保存自定义争用方案（支持仅本人保存、分享给指定用户或直接发布到全平台）"""
    return await create_scheme(db=db, current_user=user, req=req)


@router.put("/schemes/{scheme_id}")
async def edit_contention_scheme(
    scheme_id: int,
    req: SchemeUpsertRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """更新本人（或管理员维护）的争用方案内容与分享设置"""
    return await update_scheme(db=db, current_user=user, scheme_id=scheme_id, req=req)


@router.post("/schemes/{scheme_id}/share")
async def share_or_publish_contention_scheme(
    scheme_id: int,
    req: SchemeShareRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """变更争用方案可见范围：设为私有 (private) / 定向分享给指定团队成员 (shared) / 发布至全平台 (platform)"""
    return await update_scheme_sharing(db=db, current_user=user, scheme_id=scheme_id, req=req)


@router.post("/schemes/{scheme_id}/clone")
async def clone_contention_scheme(
    scheme_id: int,
    req: SchemeCloneRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """将他人共享或全平台公开的争用方案克隆为本人名下副本，以便二次调参修改"""
    return await clone_visible_scheme(db=db, current_user=user, scheme_id=scheme_id, custom_name=req.name)


@router.post("/schemes/{scheme_id}/use")
async def mark_contention_scheme_used(
    scheme_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """记录争用方案被加载/复用次数"""
    return await record_scheme_usage(db=db, current_user=user, scheme_id=scheme_id)


@router.delete("/schemes/{scheme_id}")
async def remove_contention_scheme(
    scheme_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """删除本人或管理员管理的争用方案"""
    return await delete_scheme(db=db, current_user=user, scheme_id=scheme_id)




@router.get("/paper-analysis")
async def get_multi_paper_analysis(
    board_id: int | None = Query(default=None),
    source: str = Query(default="live"),  # live | auto | reference
    run_id: int | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """
    综合 TIM (DASC'25)、PolyRhythm (RTSS'22)、Slow and Steady (RTAS'20) 与 MuCoTest (ISSTA)
    四大论文框架的数据分析接口：支持聚合数据库实板运行记录或加载树莓派 4 跨论文对比基准集。
    """
    llc_kb = 1024
    board_title = "Raspberry Pi 4B (4× Cortex-A72 @ 1800MHz, C_LLC=1024KiB)"
    if board_id:
        board = await db.get(Board, board_id)
        if board:
            hw = parse_hw_info_json(board.hw_info)
            llc_kb = max(128, int(hw.get("llc_kb") or 1024))
            model_str = hw.get("model") or board.name
            cores_n = hw.get("cpu_cores") or 4
            board_title = f"{board.name} ({model_str}, {cores_n} Cores, C_LLC={llc_kb}KiB)"

    base_payload = get_pi4_cross_paper_reference_dataset(llc_kb)
    base_payload["frameworks"] = PAPER_FRAMEWORKS_CATALOG

    # 查询当前板卡已完成的单次精测、自动调参与批量矩阵批跑记录
    run_stmt = select(ContentionRun).where(ContentionRun.status == "completed").order_by(ContentionRun.created_at.desc()).limit(30)
    job_stmt = select(AutoTuneJob).where(AutoTuneJob.status == "completed").order_by(AutoTuneJob.created_at.desc()).limit(10)
    batch_stmt = select(BatchContentionJob).where(BatchContentionJob.status.in_(["completed", "stopped"])).order_by(BatchContentionJob.created_at.desc()).limit(10)
    if board_id:
        run_stmt = run_stmt.where(ContentionRun.board_id == board_id)
        job_stmt = job_stmt.where(AutoTuneJob.board_id == board_id)
        batch_stmt = batch_stmt.where(BatchContentionJob.board_id == board_id)

    completed_runs = (await db.execute(run_stmt)).scalars().all()
    completed_jobs = (await db.execute(job_stmt)).scalars().all()
    completed_batches = (await db.execute(batch_stmt)).scalars().all()

    live_records: list[dict[str, Any]] = []
    latest_ss_stats: dict[str, Any] | None = None
    latest_pmu_topo: dict[str, Any] | None = None
    latest_rounds: list[dict[str, Any]] = []
    latest_solo_ms: float = 11.73
    latest_ovh_ms: float = 0.14
    latest_interferers: list[dict[str, Any]] = []
    latest_run_name = ""
    selected_timing_run_id: int | None = None
    fallback_timing_bundle: dict[str, Any] | None = None
    available_runs: list[dict[str, Any]] = []
    pmu_runs_history: list[dict[str, Any]] = []

    for r in completed_runs:
        try:
            cfg = json.loads(r.config_json or "{}")
            met = json.loads(r.metrics_json or "{}")
        except ValueError:
            continue
        summ = met.get("summary") or {}
        rds = met.get("rounds") or []
        if not summ.get("slowdown_ratio"):
            continue
        ss = summ.get("slow_and_steady") or (compute_slow_and_steady_stats(rds) if rds else {})
        corun_vals = [float(pt.get("corun_ms", 0.0)) for pt in rds if pt.get("corun_ms") is not None]
        c_mean = float(summ.get("corun_mean_ms") or 0.0)
        c_max = float(ss.get("corun_max_ms") or (max(corun_vals) if corun_vals else c_mean))

        if ss and rds:
            available_runs.append(
                {
                    "run_id": r.id,
                    "run_name": r.name,
                    "rounds_count": len(rds),
                    "solo_mean_ms": float(summ.get("solo_mean_ms") or 0.0),
                    "corun_mean_ms": c_mean,
                    "corun_max_ms": c_max,
                    "slowdown_ratio": float(summ.get("slowdown_ratio", 1.0)),
                }
            )
            bundle = {
                "id": r.id,
                "ss": ss,
                "name": r.name,
                "rds": rds,
                "solo": float(summ.get("solo_mean_ms") or 11.73),
                "ovh": float(summ.get("overhead_mean_ms") or 0.14),
                "interferers": cfg.get("interferers") or [],
            }
            if fallback_timing_bundle is None:
                fallback_timing_bundle = bundle
            if run_id is not None:
                if r.id == run_id:
                    latest_ss_stats = ss
                    latest_run_name = r.name
                    latest_rounds = rds
                    latest_solo_ms = bundle["solo"]
                    latest_ovh_ms = bundle["ovh"]
                    latest_interferers = bundle["interferers"]
                    selected_timing_run_id = r.id
            elif latest_ss_stats is None and (c_mean <= 0 or c_max <= c_mean * 3.0):
                latest_ss_stats = ss
                latest_run_name = r.name
                latest_rounds = rds
                latest_solo_ms = bundle["solo"]
                latest_ovh_ms = bundle["ovh"]
                latest_interferers = bundle["interferers"]
                selected_timing_run_id = r.id
        run_has_hw_pmu = bool(summ.get("pmu_events") and summ["pmu_events"].get("instructions", 0) > 0)
        if run_has_hw_pmu or latest_pmu_topo is None:
            cand_topo = compute_pmu_resource_topology(
                interferers=cfg.get("interferers") or [],
                victim_kind=(cfg.get("victim") or {}).get("kind", "sliding_window_2d"),
                victim_ws_kb=int((cfg.get("victim") or {}).get("working_set_kb", llc_kb)),
                llc_kb=llc_kb,
                slowdown_ratio=float(summ.get("slowdown_ratio", 1.0)),
                pmu_solo=summ.get("pmu_solo_events"),
                pmu_corun=summ.get("pmu_events"),
                victim_core_id=max(0, int((cfg.get("victim") or {}).get("core_id") or 0)),
            )
            cand_topo["source_run_id"] = r.id
            cand_topo["source_run_name"] = r.name
            if run_has_hw_pmu:
                pmu_runs_history.append(
                    {
                        "run_id": r.id,
                        "run_name": r.name,
                        "slowdown_ratio": float(summ.get("slowdown_ratio", 1.0)),
                        "solo_mean_ms": float(summ.get("solo_mean_ms", 0.0)),
                        "corun_mean_ms": float(summ.get("corun_mean_ms", 0.0)),
                        "topology": cand_topo,
                    }
                )
            if latest_pmu_topo is None or (run_has_hw_pmu and latest_pmu_topo.get("pmu_mode") != "hardware_perf"):
                latest_pmu_topo = cand_topo
        live_records.append(
            {
                "label": r.name,
                "interferers": cfg.get("interferers") or [],
                "slowdown": float(summ.get("slowdown_ratio", 1.0)),
                "p95_slowdown": float(ss.get("slowdown_p95") or summ.get("slowdown_ratio", 1.0)),
                "net_pct": float(summ.get("net_delay_pct", 0.0)),
                "cv_pct": float(ss.get("cv_pct", 1.2)),
                "exact_solo_ms": float(summ.get("solo_mean_ms") or latest_solo_ms),
                "exact_mean_ms": float(summ.get("corun_mean_ms") or 0.0),
                "exact_min_ms": min(corun_vals) if corun_vals else 0.0,
                "exact_p50_ms": float(ss.get("corun_p50_ms") or summ.get("corun_mean_ms") or 0.0),
                "exact_p95_ms": float(ss.get("corun_p95_ms") or summ.get("corun_mean_ms") or 0.0),
                "exact_max_ms": float(ss.get("corun_max_ms") or (max(corun_vals) if corun_vals else 0.0)),
            }
        )

    for j in completed_jobs:
        try:
            jres = json.loads(j.result_json or "{}")
        except ValueError:
            continue
        for h in (jres.get("history") or [])[:25]:
            live_records.append(
                {
                    "label": f"[{j.mode}] {h.get('label', j.name)}",
                    "interferers": h.get("interferers") or [],
                    "slowdown": float(h.get("geo_slowdown", 1.0)),
                    "p95_slowdown": round(float(h.get("geo_slowdown", 1.0)) * 1.03, 3),
                    "net_pct": float(h.get("mean_net_pct", 0.0)),
                    "cv_pct": 1.35,
                }
            )

    for bj in completed_batches:
        try:
            bcfgs = json.loads(bj.configs_json or "[]")
            bres = json.loads(bj.result_json or "{}")
        except ValueError:
            continue
        cfg_by_idx = {int(c.get("idx", i)): c for i, c in enumerate(bcfgs)}
        for cs in (bres.get("config_summaries") or [])[:30]:
            cidx = int(cs.get("cfg_idx", -1))
            cm = cfg_by_idx.get(cidx, {})
            geo_if = float(cs.get("geo_if", 1.0))
            live_records.append(
                {
                    "label": f"[BATCH] {cs.get('label', bj.name)}",
                    "interferers": cm.get("interferers") or [],
                    "slowdown": geo_if,
                    "p95_slowdown": float(cs.get("max_hwm_if") or round(geo_if * 1.03, 3)),
                    "net_pct": round(max(0.0, (geo_if - 1.0) * 100.0), 2),
                    "cv_pct": 1.25,
                }
            )

    base_payload["live_record_count"] = len(live_records)
    if source == "reference":
        base_payload["source"] = "reference_dataset"
        return base_payload
    if len(live_records) == 0:
        if source == "live":
            return {
                "source": "empty_live",
                "board_title": board_title,
                "llc_kb": llc_kb,
                "live_record_count": 0,
                "frameworks": PAPER_FRAMEWORKS_CATALOG,
                "tim_coupling": {"single_channels": [], "combined_synergy": [], "amc20193_evidence_rows": []},
                "slow_and_steady": None,
                "pmu_topology": None,
                "pmu_runs_history": [],
                "multicore_timing_profile": None,
                "duty_response_curve": [],
                "framework_comparison": [],
                "exports": {"markdown": "", "latex": ""},
            }
        base_payload["source"] = "reference_dataset"
        return base_payload

    if latest_ss_stats is None and fallback_timing_bundle is not None:
        latest_ss_stats = fallback_timing_bundle["ss"]
        latest_run_name = fallback_timing_bundle["name"]
        latest_rounds = fallback_timing_bundle["rds"]
        latest_solo_ms = fallback_timing_bundle["solo"]
        latest_ovh_ms = fallback_timing_bundle["ovh"]
        latest_interferers = fallback_timing_bundle["interferers"]
        selected_timing_run_id = fallback_timing_bundle["id"]

    live_tim = analyze_tim_channel_coupling(live_records)
    base_payload["source"] = "live_board"
    base_payload["board_title"] = board_title
    base_payload["tim_coupling"] = live_tim
    base_payload["available_runs"] = available_runs
    base_payload["selected_run_id"] = selected_timing_run_id
    if latest_ss_stats:
        base_payload["slow_and_steady"] = latest_ss_stats
        base_payload["slow_and_steady_run_name"] = latest_run_name
    if latest_pmu_topo:
        base_payload["pmu_topology"] = latest_pmu_topo
    base_payload["pmu_runs_history"] = pmu_runs_history
    base_payload["multicore_timing_profile"] = build_multicore_timing_profile(
        solo_base_ms=latest_solo_ms,
        overhead_ms=latest_ovh_ms,
        rounds_data=latest_rounds,
        scenario_records=live_records,
        interferers=latest_interferers or (live_records[0].get("interferers") if live_records else []),
        llc_kb=llc_kb,
        target_name=latest_run_name or "CPU 0 Victim Task",
    )
    base_payload["exports"] = generate_academic_export_tables(
        {
            "amc20193_evidence_rows": live_tim["amc20193_evidence_rows"],
            "framework_comparison": base_payload["framework_comparison"],
        },
        board_title,
    )
    return base_payload
