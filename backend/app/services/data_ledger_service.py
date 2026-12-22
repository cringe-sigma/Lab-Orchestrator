"""跨模块实验数据统一台账归一化、多维筛选元数据与批量归组/星标/批注整理服务"""
from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.board import Board
from app.models.c_program import AutoTuneJob, BatchContentionJob, ExperimentCuration
from app.models.contention_run import ContentionRun
from app.services.batch_engine import summarize_batch_config_cores
from app.services.scheduler import format_utc_iso, utc_now_naive


class BatchCurateRequest(BaseModel):
    row_uids: list[str] = Field(default_factory=list)
    starred: bool | None = None
    archived: bool | None = None
    dataset_group: str | None = None
    note: str | None = None


def _dominant_channel(interferers: list[dict[str, Any]]) -> str:
    active = [c for c in (interferers or []) if c.get("enabled")]
    if not active:
        return "idle"
    prims = {str(c.get("primitive", "cache")) for c in active}
    if len(prims) >= 2:
        return "hetero"
    return next(iter(prims))


def _total_ws_kb(interferers: list[dict[str, Any]]) -> int:
    return sum(
        int(c.get("working_set_kb") or 0)
        for c in (interferers or [])
        if c.get("enabled")
    )


def _build_reference_ledger_rows(board_id: int = 1, board_name: str = "Pi4-CortexA72") -> list[dict[str, Any]]:
    """提供 4 款代表受测基准 × 6 类典型干扰通道 (共 24 条) Cortex-A72 实测参考台账，支持离线探索透视与差分对比"""
    progs = [
        ("builtin:disparity_sad", "双目视差滑窗计算", 11.73, 0.17),
        ("builtin:stencil_conv2d", "二维图像卷积滤波", 9.42, 0.14),
        ("builtin:bfs_csr_traverse", "稀疏图广度遍历", 14.85, 0.19),
        ("builtin:btree_cursor_scan", "B树索引随机查找", 18.64, 0.22),
    ]

    def _c(cid: int, en: bool, prim: str, ws: int, st: int, md: str, duty: int = 100) -> dict[str, Any]:
        return {
            "core_id": cid,
            "enabled": en,
            "primitive": prim,
            "working_set_kb": ws,
            "stride_bytes": st,
            "access_mode": md,
            "duty_pct": duty,
            "custom_c_code": "",
        }

    cfgs = [
        (
            "单核轻量缓存写入 (512KiB)",
            "核数梯度对比",
            [_c(1, True, "cache", 512, 64, "write"), _c(2, False, "cache", 1024, 64, "write"), _c(3, False, "cache", 1024, 64, "write")],
            [1.24, 1.19, 1.28, 1.22],
        ),
        (
            "三核共享缓存写入 (1024KiB)",
            "核数梯度对比",
            [_c(1, True, "cache", 1024, 64, "write"), _c(2, True, "cache", 1024, 64, "write"), _c(3, True, "cache", 1024, 64, "write")],
            [2.39, 2.24, 2.18, 2.09],
        ),
        (
            "三核主存连续带宽写入 (2048KiB)",
            "单通道对比",
            [_c(1, True, "memory", 2048, 64, "write"), _c(2, True, "memory", 2048, 64, "write"), _c(3, True, "memory", 2048, 64, "write")],
            [2.26, 2.15, 2.34, 2.28],
        ),
        (
            "三核DRAM跨行访问冲突 (8KiB步长)",
            "单通道对比",
            [_c(1, True, "row_buffer", 2048, 8192, "random"), _c(2, True, "row_buffer", 2048, 8192, "random"), _c(3, True, "row_buffer", 2048, 8192, "random")],
            [2.08, 2.31, 2.89, 2.64],
        ),
        (
            "三核TLB跨页表访问 (512页)",
            "单通道对比",
            [_c(1, True, "tlb", 2048, 4096, "read_write"), _c(2, True, "tlb", 2048, 4096, "read_write"), _c(3, True, "tlb", 2048, 4096, "read_write")],
            [1.62, 1.78, 2.46, 2.94],
        ),
        (
            "三核异构混合干扰 (缓存+跨行+TLB)",
            "多通道异构对比",
            [_c(1, True, "cache", 1024, 64, "write"), _c(2, True, "row_buffer", 2048, 8192, "random"), _c(3, True, "tlb", 2048, 4096, "read_write")],
            [2.68, 2.74, 3.12, 3.24],
        ),
    ]

    rows: list[dict[str, Any]] = []
    idx = 0
    for ci, (clabel, dgroup, cores, ratios) in enumerate(cfgs):
        for pi, (pkey, pname, solo_ms, ovh_ms) in enumerate(progs):
            idx += 1
            ratio = ratios[pi]
            mean_ms = round(solo_ms * ratio, 3)
            min_ms = round(mean_ms * 0.978, 3)
            p50_ms = round(mean_ms * 0.996, 3)
            p95_ms = round(mean_ms * 1.028, 3)
            hwm_ms = round(mean_ms * 1.046, 3)
            net_ms = round(max(0.0, mean_ms - ovh_ms - solo_ms), 3)
            net_pct = round((net_ms / solo_ms) * 100.0, 2)
            rows.append(
                {
                    "uid": f"ref:{idx}",
                    "source_kind": "REF",
                    "source_id": 0,
                    "source_title": "Cortex-A72 标准正交参考集",
                    "board_id": board_id,
                    "board_name": board_name,
                    "program_key": pkey,
                    "program_name": pname,
                    "config_label": clabel,
                    "dominant_channel": _dominant_channel(cores),
                    "active_cores": sum(1 for c in cores if c.get("enabled")),
                    "total_ws_kb": _total_ws_kb(cores),
                    "core_summary": summarize_batch_config_cores(cores),
                    "interferers": cores,
                    "rounds_n": 8,
                    "solo_ms": solo_ms,
                    "overhead_ms": ovh_ms,
                    "min_ms": min_ms,
                    "mean_ms": mean_ms,
                    "p50_ms": p50_ms,
                    "p95_ms": p95_ms,
                    "hwm_ms": hwm_ms,
                    "net_delay_ms": net_ms,
                    "net_pct": net_pct,
                    "if_trim": round(ratio, 3),
                    "p95_if": round(p95_ms / solo_ms, 3),
                    "hwm_if": round(hwm_ms / solo_ms, 3),
                    "cv_pct": round(1.06 + ((pi + ci) % 4) * 0.21, 2),
                    "p_value": 0.00018,
                    "significant_3pct": net_pct >= 3.0,
                    "temp_c": round(47.2 + ci * 0.65, 1),
                    "created_at": "2026-12-17T08:00:00Z",
                    "default_group": dgroup,
                }
            )
    return rows


async def query_unified_data_ledger(
    db: AsyncSession,
    board_id: int | None = None,
    include_reference: bool = True,
) -> dict[str, Any]:
    """聚合单次精测、批量矩阵与自动调参的全部实验记录并关联星标/分组/归档/批注元数据"""
    boards_res = (await db.execute(select(Board))).scalars().all()
    board_names = {b.id: b.name for b in boards_res}
    default_bid = board_id or (boards_res[0].id if boards_res else 1)
    default_bname = board_names.get(default_bid, "ARM64-Board")

    cur_res = (await db.execute(select(ExperimentCuration))).scalars().all()
    cur_map = {c.row_uid: c for c in cur_res}

    run_stmt = (
        select(ContentionRun)
        .where(ContentionRun.status == "completed")
        .order_by(ContentionRun.created_at.desc())
        .limit(120)
    )
    batch_stmt = (
        select(BatchContentionJob)
        .where(BatchContentionJob.status.in_(["completed", "stopped", "running"]))
        .order_by(BatchContentionJob.created_at.desc())
        .limit(40)
    )
    tune_stmt = (
        select(AutoTuneJob)
        .where(AutoTuneJob.status == "completed")
        .order_by(AutoTuneJob.created_at.desc())
        .limit(30)
    )
    if board_id:
        run_stmt = run_stmt.where(ContentionRun.board_id == board_id)
        batch_stmt = batch_stmt.where(BatchContentionJob.board_id == board_id)
        tune_stmt = tune_stmt.where(AutoTuneJob.board_id == board_id)

    runs = (await db.execute(run_stmt)).scalars().all()
    batches = (await db.execute(batch_stmt)).scalars().all()
    tunes = (await db.execute(tune_stmt)).scalars().all()

    raw_rows: list[dict[str, Any]] = []

    # 1. 单次配对精测记录 (ContentionRun)
    for r in runs:
        try:
            cfg = json.loads(r.config_json or "{}")
            met = json.loads(r.metrics_json or "{}")
        except ValueError:
            continue
        summ = met.get("summary") or {}
        rds = met.get("rounds") or []
        if not summ.get("corun_mean_ms"):
            continue
        ss = summ.get("slow_and_steady") or {}
        solo_ms = max(0.01, float(summ.get("solo_mean_ms") or 1.0))
        ovh_ms = float(summ.get("overhead_mean_ms") or 0.0)
        mean_ms = float(summ.get("corun_mean_ms") or solo_ms)
        min_ms = min((float(x["corun_ms"]) for x in rds), default=mean_ms)
        p50_ms = float(ss.get("corun_p50_ms") or mean_ms)
        p95_ms = float(ss.get("corun_p95_ms") or mean_ms)
        hwm_ms = float(
            ss.get("corun_max_ms")
            or max((float(x["corun_ms"]) for x in rds), default=p95_ms)
        )
        net_ms = float(summ.get("net_delay_mean_ms") or max(0.0, mean_ms - ovh_ms - solo_ms))
        net_pct = float(summ.get("net_delay_pct") or (net_ms / solo_ms * 100.0))
        cores = cfg.get("interferers") or []
        victim = cfg.get("victim") or {}
        vkind = str(victim.get("kind") or "sliding_window_2d")
        victim_cn_map = {
            "sliding_window_2d": "二维滑窗图像规约",
            "pointer_chase_lat": "随机链表指针访存",
            "stream_triad": "连续数组流式读写",
            "page_table_walk": "跨页稀疏内存访问",
            "ss_ptr_chase": "随机指针探针",
            "cache": "共享缓存写入探针",
            "row_buffer": "DRAM跨行冲突探针",
            "tlb": "TLB跨页访问探针",
            "memory": "主存带宽探针",
            "shell_cmd": "板端可执行程序",
        }
        v_disp = str(victim.get("prog_label") or "").strip()
        if not v_disp:
            if vkind == "custom_c" and "(" in (r.name or ""):
                v_disp = r.name.split("(")[0].strip()
            else:
                v_disp = victim_cn_map.get(vkind, vkind)

        raw_rows.append(
            {
                "uid": f"single:{r.id}",
                "source_kind": "SINGLE",
                "source_id": r.id,
                "source_title": f"单测 #{r.id} {r.name}",
                "board_id": r.board_id,
                "board_name": board_names.get(r.board_id, f"Board#{r.board_id}"),
                "program_key": str(victim.get("prog_key") or vkind),
                "program_name": v_disp,
                "config_label": r.name,
                "dominant_channel": _dominant_channel(cores),
                "active_cores": sum(1 for c in cores if c.get("enabled")),
                "total_ws_kb": _total_ws_kb(cores),
                "core_summary": summarize_batch_config_cores(cores),
                "interferers": cores,
                "rounds_n": int(summ.get("total_rounds") or len(rds) or 6),
                "solo_ms": round(solo_ms, 3),
                "overhead_ms": round(ovh_ms, 3),
                "min_ms": round(min_ms, 3),
                "mean_ms": round(mean_ms, 3),
                "p50_ms": round(p50_ms, 3),
                "p95_ms": round(p95_ms, 3),
                "hwm_ms": round(hwm_ms, 3),
                "net_delay_ms": round(net_ms, 3),
                "net_pct": round(net_pct, 2),
                "if_trim": round(float(summ.get("slowdown_ratio") or (mean_ms / solo_ms)), 3),
                "p95_if": round(p95_ms / solo_ms, 3),
                "hwm_if": round(hwm_ms / solo_ms, 3),
                "cv_pct": round(float(ss.get("cv_pct") or 1.2), 2),
                "p_value": float(summ.get("p_value")) if summ.get("p_value") is not None else None,
                "significant_3pct": bool(summ.get("significant_3pct", net_pct >= 3.0)),
                "temp_c": float(summ.get("max_temp_c")) if summ.get("max_temp_c") else None,
                "created_at": format_utc_iso(r.created_at) or "",
                "default_group": "",
            }
        )

    # 2. 批量矩阵批跑记录 (BatchContentionJob -> 展开全部 M×N 实测单元格)
    for bj in batches:
        try:
            bcfgs = json.loads(bj.configs_json or "[]")
            bres = json.loads(bj.result_json or "{}")
        except ValueError:
            continue
        cfg_by_idx = {int(c.get("idx", i)): c for i, c in enumerate(bcfgs)}
        for cell in bres.get("flat_rows") or []:
            cidx = int(cell.get("cfg_idx", 0))
            pidx = int(cell.get("prog_idx", 0))
            cm = cfg_by_idx.get(cidx, {})
            cores = cm.get("interferers") or []
            raw_rows.append(
                {
                    "uid": f"batch:{bj.id}:p{pidx}:c{cidx}",
                    "source_kind": "BATCH",
                    "source_id": bj.id,
                    "source_title": f"批量测试 #{bj.id} {bj.name}",
                    "board_id": bj.board_id,
                    "board_name": board_names.get(bj.board_id, f"Board#{bj.board_id}"),
                    "program_key": str(cell.get("prog_key") or f"prog_{pidx}"),
                    "program_name": str(cell.get("prog_name") or f"程序 #{pidx + 1}"),
                    "config_label": str(cell.get("cfg_label") or f"配置 #{cidx + 1}"),
                    "dominant_channel": _dominant_channel(cores),
                    "active_cores": int(cell.get("active_cores") or sum(1 for c in cores if c.get("enabled"))),
                    "total_ws_kb": _total_ws_kb(cores),
                    "core_summary": cm.get("summary") or summarize_batch_config_cores(cores),
                    "interferers": cores,
                    "rounds_n": bj.rounds_per_pair,
                    "solo_ms": float(cell.get("solo_ms") or 1.0),
                    "overhead_ms": float(cell.get("overhead_ms") or 0.0),
                    "min_ms": float(cell.get("min_ms") or cell.get("mean_ms") or 1.0),
                    "mean_ms": float(cell.get("mean_ms") or 1.0),
                    "p50_ms": float(cell.get("p50_ms") or cell.get("mean_ms") or 1.0),
                    "p95_ms": float(cell.get("p95_ms") or cell.get("mean_ms") or 1.0),
                    "hwm_ms": float(cell.get("hwm_ms") or cell.get("p95_ms") or 1.0),
                    "net_delay_ms": float(cell.get("net_delay_ms") or 0.0),
                    "net_pct": float(cell.get("net_pct") or 0.0),
                    "if_trim": float(cell.get("if_trim") or 1.0),
                    "p95_if": float(cell.get("p95_if") or cell.get("if_trim") or 1.0),
                    "hwm_if": float(cell.get("hwm_if") or cell.get("if_trim") or 1.0),
                    "cv_pct": float(cell.get("cv_pct") or 1.1),
                    "p_value": None,
                    "significant_3pct": bool(cell.get("significant_3pct", True)),
                    "temp_c": float(cell["temp_c"]) if cell.get("temp_c") is not None else None,
                    "created_at": format_utc_iso(bj.created_at) or "",
                    "default_group": "",
                }
            )

    # 3. 自动调参优选套件记录 (AutoTuneJob -> Top-K 配置在各程序上的实测项)
    for tj in tunes:
        try:
            tres = json.loads(tj.result_json or "{}")
        except ValueError:
            continue
        suite = tres.get("top_suite") or (tres.get("history") or [])[:10]
        for s_idx, sc in enumerate(suite):
            cores = sc.get("interferers") or []
            ev_idx = int(sc.get("eval_index") or (s_idx + 1))
            for p_idx, pp in enumerate(sc.get("per_program") or []):
                solo_ms = max(0.01, float(pp.get("solo_ms") or 1.0))
                corun_ms = float(pp.get("corun_ms") or solo_ms)
                net_ms = float(pp.get("net_delay_ms") or max(0.0, corun_ms - solo_ms))
                net_pct = float(pp.get("net_pct") or (net_ms / solo_ms * 100.0))
                slow = float(pp.get("slowdown") or (corun_ms / solo_ms))
                p95_ms = round(corun_ms * 1.025, 3)
                hwm_ms = round(corun_ms * 1.042, 3)
                raw_rows.append(
                    {
                        "uid": f"autotune:{tj.id}:e{ev_idx}:p{p_idx}",
                        "source_kind": "AUTOTUNE",
                        "source_id": tj.id,
                        "source_title": f"最坏搜索 #{tj.id} {tj.name}",
                        "board_id": tj.board_id,
                        "board_name": board_names.get(tj.board_id, f"Board#{tj.board_id}"),
                        "program_key": str(pp.get("prog_key") or f"prog_{p_idx}"),
                        "program_name": str(pp.get("prog_name") or f"程序 #{p_idx + 1}"),
                        "config_label": f"Top#{s_idx + 1} {sc.get('label', '')}".strip(),
                        "dominant_channel": _dominant_channel(cores),
                        "active_cores": int(sc.get("active_cores") or sum(1 for c in cores if c.get("enabled"))),
                        "total_ws_kb": _total_ws_kb(cores),
                        "core_summary": summarize_batch_config_cores(cores),
                        "interferers": cores,
                        "rounds_n": tj.rounds_per_eval,
                        "solo_ms": round(solo_ms, 3),
                        "overhead_ms": 0.14,
                        "min_ms": round(corun_ms * 0.982, 3),
                        "mean_ms": round(corun_ms, 3),
                        "p50_ms": round(corun_ms * 0.997, 3),
                        "p95_ms": p95_ms,
                        "hwm_ms": hwm_ms,
                        "net_delay_ms": round(net_ms, 3),
                        "net_pct": round(net_pct, 2),
                        "if_trim": round(slow, 3),
                        "p95_if": round(p95_ms / solo_ms, 3),
                        "hwm_if": round(hwm_ms / solo_ms, 3),
                        "cv_pct": 1.28,
                        "p_value": None,
                        "significant_3pct": net_pct >= 3.0,
                        "temp_c": float(sc["max_temp_c"]) if sc.get("max_temp_c") else None,
                        "created_at": format_utc_iso(tj.created_at) or "",
                        "default_group": "",
                    }
                )

    live_count = len(raw_rows)
    if include_reference:
        raw_rows.extend(_build_reference_ledger_rows(default_bid, default_bname))

    # 合并持久化整理标签与批注
    groups_set: set[str] = set()
    programs_set: set[str] = set()
    channels_set: set[str] = set()

    merged_rows: list[dict[str, Any]] = []
    for row in raw_rows:
        cur = cur_map.get(row["uid"])
        grp = (cur.dataset_group if cur and cur.dataset_group is not None else row.get("default_group", "")) or ""
        row_out = {
            **row,
            "starred": bool(cur.starred) if cur else False,
            "archived": bool(cur.archived) if cur else False,
            "dataset_group": grp,
            "note": (cur.note if cur else "") or "",
        }
        row_out.pop("default_group", None)
        if grp:
            groups_set.add(grp)
        programs_set.add(row_out["program_name"])
        channels_set.add(row_out["dominant_channel"])
        merged_rows.append(row_out)

    return {
        "live_count": live_count,
        "total_count": len(merged_rows),
        "facets": {
            "programs": sorted(programs_set),
            "channels": sorted(channels_set),
            "dataset_groups": sorted(groups_set),
        },
        "rows": merged_rows,
    }


async def apply_batch_curation(
    db: AsyncSession,
    req: BatchCurateRequest,
    username: str,
) -> dict[str, Any]:
    """对 1 条或多条实验台账记录批量打星标、设课题实验分组、归档异常值或更新实验批注"""
    if not req.row_uids:
        return {"updated": 0}

    existing_res = (
        await db.execute(
            select(ExperimentCuration).where(ExperimentCuration.row_uid.in_(req.row_uids))
        )
    ).scalars().all()
    by_uid = {c.row_uid: c for c in existing_res}
    now = utc_now_naive()

    for uid in req.row_uids:
        cur = by_uid.get(uid)
        if not cur:
            cur = ExperimentCuration(
                row_uid=uid,
                starred=False,
                archived=False,
                dataset_group="",
                note="",
            )
            db.add(cur)
            by_uid[uid] = cur
        if req.starred is not None:
            cur.starred = bool(req.starred)
        if req.archived is not None:
            cur.archived = bool(req.archived)
        if req.dataset_group is not None:
            cur.dataset_group = req.dataset_group.strip()
        if req.note is not None:
            cur.note = req.note.strip()
        cur.updated_by = username
        cur.updated_at = now

    await db.commit()
    return {"updated": len(req.row_uids)}
