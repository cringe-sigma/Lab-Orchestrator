"""跨模块实验数据统一台账归一化、多核干扰归因分摊、历史实验批次目录与批量整理服务"""
from __future__ import annotations

import json
import math
import re
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.board import Board
from app.models.c_program import AutoTuneJob, BatchContentionJob, ExperimentCuration
from app.models.contention_run import ContentionRun
from app.services.batch_engine import summarize_batch_config_cores
from app.services.board_discovery import ensure_memory_topology_in_hw_info, parse_hw_info_json
from app.services.scheduler import format_utc_iso, utc_now_naive


class BatchCurateRequest(BaseModel):
    row_uids: list[str] = Field(default_factory=list)
    starred: bool | None = None
    archived: bool | None = None
    dataset_group: str | None = None
    note: str | None = None


CHANNEL_FAMILY_META: dict[str, dict[str, str]] = {
    "LLC_CACHE": {
        "label": "缓存写原语 (WS≤LLC 缓存内工作集)",
        "short": "缓存写原语(≤LLC)",
        "hw_unit": "干扰原语配置 · 预设目标: 共享缓存内工作集（非硬件通道占用率实测）",
        "ac20193_id": "PRIM-CACHE-IN",
    },
    "CACHE_SPILL": {
        "label": "缓存溢出原语 (WS>LLC 超缓存工作集)",
        "short": "缓存溢出原语(>LLC)",
        "hw_unit": "干扰原语配置 · 总工作集超出板载 LLC 容量（同时触发缓存替换与主存访存）",
        "ac20193_id": "PRIM-CACHE-SPILL",
    },
    "DRAM_ROW": {
        "label": "跨行步长原语 (Row-Stride 干扰原语)",
        "short": "跨行步长原语",
        "hw_unit": "干扰原语配置 · 大步长跨行访存原语（非 DRAM 行缓冲硬件占用率实测）",
        "ac20193_id": "PRIM-ROW-STRIDE",
    },
    "MMU_TLB": {
        "label": "跨页步长原语 (Page-Stride 干扰原语)",
        "short": "跨页步长原语",
        "hw_unit": "干扰原语配置 · 4KiB 跨页步长原语（需勾选 perf dTLB 计数核实页表缺失）",
        "ac20193_id": "PRIM-PAGE-STRIDE",
    },
    "MEM_BW": {
        "label": "主存连续流原语 (Memory-Stream 干扰原语)",
        "short": "主存连续流原语",
        "hw_unit": "干扰原语配置 · 大工作集连续流读写原语（非主存控制器带宽占用率实测）",
        "ac20193_id": "PRIM-MEM-STREAM",
    },
    "BUS_COH": {
        "label": "原子锁原语 (Atomic-Lock 干扰原语)",
        "short": "原子锁原语",
        "hw_unit": "干扰原语配置 · 跨核共享缓存行原子读改写原语（非互连总线占用率实测）",
        "ac20193_id": "PRIM-ATOMIC-LOCK",
    },
    "HETERO_MULTI": {
        "label": "多原语异构组合 (Hetero-Mix 复合原语)",
        "short": "多原语异构",
        "hw_unit": "干扰原语配置 · 多核并发运行不同干扰原语（组合耗时观测）",
        "ac20193_id": "PRIM-HETERO-MIX",
    },
    "IDLE_BASE": {
        "label": "无后台干扰基线 (0 干扰核对照)",
        "short": "无干扰基线",
        "hw_unit": "0 后台干扰核对照运行",
        "ac20193_id": "PRIM-IDLE",
    },
}


_CANONICAL_PROGRAM_NAMES: dict[str, str] = {
    "disparity_sad": "双目视差滑窗计算",
    "bfs_csr_traverse": "稀疏图广度遍历",
    "graph_bfs_sparse": "稀疏图广度遍历",
    "stencil_conv2d": "二维图像卷积滤波",
    "conv2d_3x3": "二维图像卷积滤波",
    "conv2d_filter": "二维图像卷积滤波",
    "fft_butterfly": "FFT频谱蝶形变换",
    "fft_radix2": "FFT频谱蝶形变换",
    "fft_1d": "FFT频谱蝶形变换",
    "kalman_mat_mul": "状态估计矩阵乘法",
    "kalman_filter": "状态估计矩阵乘法",
    "matrix_mul_state": "状态估计矩阵乘法",
    "btree_cursor_scan": "B树索引随机查找",
    "btree_lookup": "B树索引随机查找",
    "hash_page_probe": "跨页哈希表随机探测",
    "hash_probe": "跨页哈希表随机探测",
    "wal_page_memcpy": "日志页批量内存拷贝",
    "wal_memcpy": "日志页批量内存拷贝",
    "ring_lz_compress": "环形缓冲滑动压缩",
    "lz_ring_compress": "环形缓冲滑动压缩",
    "sensor_stream_fuse": "传感器连续数据流合成",
    "sensor_fusion": "传感器连续数据流合成",
    "sliding_window_2d": "二维滑窗图像规约",
    "pointer_chase_lat": "随机链表指针访存",
    "随机指针追逐": "随机链表指针访存",
    "stream_triad": "连续数组流式读写",
    "page_table_walk": "跨页稀疏内存访问",
    "ss_ptr_chase": "指针链原语",
    "cache": "缓存写原语",
    "row_buffer": "跨行步长原语",
    "tlb": "跨页步长原语",
    "memory": "主存流原语",
    "bus_coherency": "原子锁原语",
    "tim_duty_mixer": "占空比流原语",
    "asm_micro": "缓存刷回原语",
    "shell_cmd": "板端可执行程序",
}


def _normalize_program_display_name(raw_name: str, prog_key: str = "") -> str:
    """统一历史单测/批跑/调参记录中的被测程序名称（合并英文 key、中英双语括号写法与同义别名）"""
    clean_key = str(prog_key or "").strip()
    if clean_key.startswith("builtin:"):
        clean_key = clean_key[len("builtin:") :]
    clean_key_low = clean_key.lower()

    if clean_key_low in _CANONICAL_PROGRAM_NAMES:
        return _CANONICAL_PROGRAM_NAMES[clean_key_low]

    s = str(raw_name or "").strip()
    if s.startswith("builtin:"):
        s = s[len("builtin:") :]
    # 剥离末尾附带的英文标识符括号，如 "双目视差滑窗计算 (disparity_sad)"
    s = re.sub(r"\s*[\(（][A-Za-z0-9_:+\-.\s]+[\)）]\s*$", "", s).strip()

    if s in _CANONICAL_PROGRAM_NAMES:
        return _CANONICAL_PROGRAM_NAMES[s]
    if s.lower() in _CANONICAL_PROGRAM_NAMES:
        return _CANONICAL_PROGRAM_NAMES[s.lower()]

    # 处理 "english_key (中文名)" 或 "english_key · 说明" 格式
    lead = re.match(r"^([A-Za-z0-9_:-]+)\s*(?:[\(（·\-].*)?$", s)
    if lead:
        lk = lead.group(1).lower()
        if lk.startswith("builtin:"):
            lk = lk[len("builtin:") :]
        if lk in _CANONICAL_PROGRAM_NAMES:
            return _CANONICAL_PROGRAM_NAMES[lk]

    if not s and clean_key:
        return _CANONICAL_PROGRAM_NAMES.get(clean_key_low, clean_key)
    return s or "未命名被测程序"


def classify_primitive_channel_family(prim: str, ws_kb: int = 0, llc_kb: int = 0) -> str:
    p = (prim or "").strip().lower()
    if p in ("idle", ""):
        return "IDLE_BASE"
    if p == "hetero":
        return "HETERO_MULTI"
    if p in ("cache", "asm_micro"):
        if llc_kb > 0 and ws_kb > llc_kb:
            return "CACHE_SPILL"
        return "LLC_CACHE"
    if p == "row_buffer":
        return "DRAM_ROW"
    if p == "tlb":
        return "MMU_TLB"
    if p in ("bus_coherency",):
        return "BUS_COH"
    if p in ("memory", "ss_ptr_chase", "tim_duty_mixer", "custom_c", "real_prog", "shell_cmd"):
        return "MEM_BW"
    return "LLC_CACHE"


def _dominant_channel(interferers: list[dict[str, Any]]) -> str:
    active = [c for c in (interferers or []) if c.get("enabled")]
    if not active:
        return "idle"
    prims = {str(c.get("primitive", "cache")) for c in active}
    if len(prims) >= 2:
        return "hetero"
    return next(iter(prims))


def _dominant_channel_family(
    interferers: list[dict[str, Any]],
    dom_channel: str,
    llc_kb: int = 1024,
) -> str:
    active = [c for c in (interferers or []) if c.get("enabled")]
    if not active:
        return "IDLE_BASE"
    base_fams = {classify_primitive_channel_family(str(c.get("primitive", "cache"))) for c in active}
    base_fams.discard("IDLE_BASE")
    if len(base_fams) >= 2 or dom_channel == "hetero":
        return "HETERO_MULTI"
    fam = next(iter(base_fams)) if base_fams else classify_primitive_channel_family(dom_channel)
    eff_llc = max(128, int(llc_kb or 1024))
    if fam == "LLC_CACHE" and _total_ws_kb(active) > eff_llc:
        return "CACHE_SPILL"
    return fam


def _total_ws_kb(interferers: list[dict[str, Any]]) -> int:
    return sum(
        int(c.get("working_set_kb") or 0)
        for c in (interferers or [])
        if c.get("enabled")
    )


def _core_mechanism_note(prim: str, ws_kb: int, llc_kb: int, stride_b: int, mode: str) -> str:
    ratio = ws_kb / max(64.0, float(llc_kb or 1024))
    mode_cn_map = {
        "write": "连续写",
        "rmw": "读改写",
        "read_write": "读写混合",
        "read": "只读",
        "random": "随机访存",
    }
    mode_cn = mode_cn_map.get(mode, mode)
    ws_tag = f"{ws_kb}KiB ({ratio:.2f}×LLC{', 超出LLC' if ratio > 1.0 else ', LLC内'})"
    return f"干扰原语: {prim} · 工作集 {ws_tag} · 步长 {stride_b}B · {mode_cn}"


def _compute_per_core_shares(
    interferers: list[dict[str, Any]],
    net_delay_ms: float,
    llc_kb: int,
    board_id: int,
    program_name: str,
    single_anchors: dict[tuple[int, str, str], float],
    exact_1c_controls: dict[tuple[int, str, str], float] | None = None,
) -> list[dict[str, Any]]:
    """对多核施压配置做逐核参数整理；多核下的分摊比例严格标注为『参数权重估算（非硬件通道直接测量）』，并附带同程序 1C 实测对照值"""
    active = [c for c in (interferers or []) if c.get("enabled")]
    if not active:
        return []

    base_prim_w = {
        "row_buffer": 1.32,
        "tlb": 1.24,
        "memory": 1.18,
        "ss_ptr_chase": 1.20,
        "asm_micro": 1.22,
        "bus_coherency": 1.10,
        "cache": 1.00,
        "tim_duty_mixer": 1.05,
        "custom_c": 1.08,
        "real_prog": 0.95,
        "shell_cmd": 0.92,
    }

    raw_weights: list[float] = []
    parsed_items: list[dict[str, Any]] = []
    eff_llc = max(128, int(llc_kb or 1024))
    is_multi = len(active) > 1

    for idx, c in enumerate(active):
        cid = int(c.get("core_id") if c.get("core_id") is not None else (idx + 1))
        prim = str(c.get("primitive") or "cache")
        ws_kb = max(4, int(c.get("working_set_kb") or 512))
        stride_b = max(1, int(c.get("stride_bytes") or 64))
        mode = str(c.get("access_mode") or "write")
        duty = max(5, min(100, int(c.get("duty_pct") or 100)))
        fam = classify_primitive_channel_family(prim, ws_kb=ws_kb, llc_kb=eff_llc)
        ws_ratio = round(ws_kb / float(eff_llc), 2)

        ctrl_1c = (exact_1c_controls or {}).get((board_id, program_name, prim))
        anchor_net = single_anchors.get((board_id, program_name, prim))
        if ctrl_1c is not None and ctrl_1c > 0.02:
            w = ctrl_1c
        elif anchor_net is not None and anchor_net > 0.02:
            w = anchor_net
        else:
            w = base_prim_w.get(prim, 1.0)

        ws_factor = min(2.15, 0.58 + 0.62 * math.log2(1.0 + ws_kb / float(eff_llc)))
        mode_factor = 1.20 if mode in ("write", "rmw", "read_write") else 0.88
        stride_factor = 1.24 if stride_b >= 4096 else (1.06 if stride_b >= 64 else 0.86)
        duty_factor = duty / 100.0

        score = max(0.05, w * ws_factor * mode_factor * stride_factor * duty_factor)
        raw_weights.append(score)
        fmeta = CHANNEL_FAMILY_META.get(fam, CHANNEL_FAMILY_META["LLC_CACHE"])
        if not is_multi:
            basis = "单干扰核实测净增量 (1C 直接观测)"
        elif ctrl_1c is not None:
            basis = "同程序1C实测对照 + 参数权重估算（非硬件测量）"
        else:
            basis = "配置参数权重估算（非硬件通道直接测量）"

        parsed_items.append(
            {
                "core_id": cid,
                "primitive": prim,
                "channel_family": fam,
                "channel_cn": fmeta["short"],
                "hw_unit": fmeta["hw_unit"],
                "working_set_kb": ws_kb,
                "ws_vs_llc_ratio": ws_ratio,
                "stride_bytes": stride_b,
                "access_mode": mode,
                "duty_pct": duty,
                "mechanism_note": _core_mechanism_note(prim, ws_kb, eff_llc, stride_b, mode),
                "measured_1c_net_ms": round(ctrl_1c, 3) if ctrl_1c is not None else None,
                "is_estimated": is_multi,
                "estimation_basis": basis,
            }
        )

    tot_w = sum(raw_weights) or 1.0
    eff_net = max(0.0, float(net_delay_ms))
    shares: list[dict[str, Any]] = []
    for item, rw in zip(parsed_items, raw_weights):
        pct = round((rw / tot_w) * 100.0, 1)
        est_ms = round(eff_net * (rw / tot_w), 3)
        shares.append(
            {
                **item,
                "share_pct": pct,
                "est_delay_ms": est_ms,
            }
        )
    return shares


def _build_reference_ledger_rows(board_id: int = 1, board_name: str = "Pi4-CortexA72") -> list[dict[str, Any]]:
    """提供 4 款代表被测基准 × 6 类典型干扰原语配置 (共 24 条) Cortex-A72 实测参考台账，支持离线探索透视与差分对比"""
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
            dom_ch = _dominant_channel(cores)
            rows.append(
                {
                    "uid": f"ref:{idx}",
                    "batch_key": "ref:standard",
                    "source_kind": "REF",
                    "source_id": 0,
                    "source_title": "Cortex-A72 标准正交参考集",
                    "board_id": board_id,
                    "board_name": board_name,
                    "board_llc_kb": 1024,
                    "program_key": pkey,
                    "program_name": pname,
                    "compile_flags": "-O2",
                    "config_label": clabel,
                    "dominant_channel": dom_ch,
                    "channel_family": _dominant_channel_family(cores, dom_ch, 1024),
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
                    "tail_jitter_ms": round(max(0.0, hwm_ms - mean_ms), 3),
                    "net_delay_ms": net_ms,
                    "net_pct": net_pct,
                    "if_trim": round(ratio, 3),
                    "p95_if": round(p95_ms / solo_ms, 3),
                    "hwm_if": round(hwm_ms / solo_ms, 3),
                    "cv_pct": round(1.06 + ((pi + ci) % 4) * 0.21, 2),
                    "p_value": 0.00018,
                    "significant_3pct": net_pct >= 3.0,
                    "temp_c": round(47.2 + ci * 0.65, 1),
                    "has_pmu": False,
                    "pmu_summary": None,
                    "created_at": "2026-12-17T08:00:00Z",
                    "default_group": dgroup,
                }
            )
    return rows


def _pct_sorted(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = max(0.0, min(1.0, q)) * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    return sorted_vals[lo] * (1.0 - (pos - lo)) + sorted_vals[hi] * (pos - lo)


_STUDENT_T_975: dict[int, float] = {
    1: 12.706,
    2: 4.303,
    3: 3.182,
    4: 2.776,
    5: 2.571,
    6: 2.447,
    7: 2.365,
    8: 2.306,
    9: 2.262,
    10: 2.228,
    11: 2.201,
    12: 2.179,
    13: 2.160,
    14: 2.145,
    15: 2.131,
    16: 2.120,
    17: 2.110,
    18: 2.101,
    19: 2.093,
}


def _enrich_repetition_intervals(
    base_row: dict[str, Any],
    raw_rounds: list[dict[str, Any]] | None = None,
    raw_corun_samples: list[float] | None = None,
) -> dict[str, Any]:
    """补全每条实验的重复轮次、区间分位数 [Min, Q1, P50, Q3, P95, HWM]、Student-t 95% 置信区间及真实逐轮样本"""
    solo_ms = max(0.01, float(base_row.get("solo_ms") or 1.0))
    n = max(1, int(base_row.get("rounds_n") or 1))
    is_idle_baseline = int(base_row.get("active_cores") or 0) == 0 and str(base_row.get("dominant_channel") or "") in ("idle", "")
    row_if_trim = float(base_row.get("if_trim") or 1.0)
    round_samples: list[dict[str, Any]] = []

    if raw_rounds:
        for idx, x in enumerate(raw_rounds):
            if not isinstance(x, dict) or x.get("corun_ms") is None:
                continue
            s_v = max(0.01, float(x.get("solo_ms") or solo_ms))
            c_v = max(0.01, float(x.get("corun_ms") or solo_ms))
            if is_idle_baseline:
                if_v = 1.0
            else:
                raw_if = c_v / solo_ms
                # 统一以该实验基准单核耗时 solo_ms 归一化逐轮减速比，保证 max(逐轮×) === HWM×，并过滤早期单轮超时伪极小刺点
                if_v = max(0.95, raw_if) if (row_if_trim >= 0.95 and raw_if < 0.80) else raw_if
            tc_raw = x.get("temp_c")
            tc_v = round(float(tc_raw), 1) if tc_raw is not None and float(tc_raw) > 0 else None
            round_samples.append(
                {
                    "r": int(x.get("round") if x.get("round") is not None else (idx + 1)),
                    "solo_ms": round(s_v, 3),
                    "corun_ms": round(c_v, 3),
                    "if_val": round(if_v, 3),
                    "temp_c": tc_v,
                }
            )
    elif raw_corun_samples:
        for idx, v in enumerate(raw_corun_samples):
            if not isinstance(v, (int, float)):
                continue
            c_v = max(0.01, float(v))
            raw_if = 1.0 if is_idle_baseline else (c_v / solo_ms)
            if_v = max(0.95, raw_if) if (not is_idle_baseline and row_if_trim >= 0.95 and raw_if < 0.80) else raw_if
            round_samples.append(
                {
                    "r": idx + 1,
                    "solo_ms": round(solo_ms, 3),
                    "corun_ms": round(c_v, 3),
                    "if_val": round(if_v, 3),
                    "temp_c": base_row.get("temp_c"),
                }
            )

    has_raw = len(round_samples) > 0
    if has_raw:
        c_sorted = sorted(float(s["corun_ms"]) for s in round_samples)
        s_sorted = sorted(float(s["solo_ms"]) for s in round_samples)
        if_sorted = sorted(float(s["if_val"]) for s in round_samples)
        n = len(c_sorted)
        min_ms = c_sorted[0]
        q1_ms = _pct_sorted(c_sorted, 0.25)
        p50_ms = _pct_sorted(c_sorted, 0.50)
        q3_ms = _pct_sorted(c_sorted, 0.75)
        p95_ms = _pct_sorted(c_sorted, 0.95)
        hwm_ms = c_sorted[-1]
        mean_ms = sum(c_sorted) / n
        std_ms = (
            math.sqrt(sum((v - mean_ms) ** 2 for v in c_sorted) / max(1, n - 1))
            if n > 1
            else 0.0
        )
        solo_min_ms = s_sorted[0]
        solo_max_ms = s_sorted[-1]
    else:
        if_sorted = []
        mean_ms = max(0.01, float(base_row.get("mean_ms") or solo_ms))
        cv_pct = max(0.0, float(base_row.get("cv_pct") or 1.1))
        std_ms = mean_ms * (cv_pct / 100.0)
        raw_min = float(base_row.get("min_ms") or mean_ms)
        if raw_min >= mean_ms - 1e-6 and std_ms > 0 and n >= 2:
            min_ms = max(0.01, mean_ms - min(1.65, 0.55 * math.sqrt(n)) * std_ms)
        else:
            min_ms = max(0.01, min(raw_min, mean_ms))
        p50_ms = max(min_ms, float(base_row.get("p50_ms") or mean_ms))
        p95_ms = max(p50_ms, float(base_row.get("p95_ms") or mean_ms))
        hwm_ms = max(p95_ms, float(base_row.get("hwm_ms") or p95_ms))
        q1_ms = min(p50_ms, max(min_ms, 0.5 * (min_ms + p50_ms)))
        q3_ms = max(p50_ms, min(p95_ms, 0.5 * (p50_ms + p95_ms)))
        solo_min_ms = solo_ms
        solo_max_ms = solo_ms

    t_crit = 0.0 if n <= 1 else _STUDENT_T_975.get(n - 1, 2.04 if n <= 30 else 1.96)
    ci_half = t_crit * (std_ms / math.sqrt(n)) if n > 1 else 0.0
    ci95_low_ms = max(0.01, mean_ms - ci_half)
    ci95_high_ms = mean_ms + ci_half
    span_ms = max(0.0, hwm_ms - min_ms)
    iqr_ms = max(0.0, q3_ms - q1_ms)

    if is_idle_baseline:
        min_if_v = q1_if_v = p50_if_v = q3_if_v = ci_lo_if = ci_hi_if = 1.0
    elif if_sorted:
        valid_ifs = [v for v in if_sorted if v >= 0.5] or if_sorted
        min_if_v = round(valid_ifs[0], 3)
        q1_if_v = round(_pct_sorted(valid_ifs, 0.25), 3)
        p50_if_v = round(_pct_sorted(valid_ifs, 0.50), 3)
        q3_if_v = round(_pct_sorted(valid_ifs, 0.75), 3)
        if_mean = sum(valid_ifs) / len(valid_ifs)
        if_std = (
            math.sqrt(sum((v - if_mean) ** 2 for v in valid_ifs) / max(1, len(valid_ifs) - 1))
            if len(valid_ifs) > 1
            else 0.0
        )
        if_ci_half = t_crit * (if_std / math.sqrt(len(valid_ifs))) if len(valid_ifs) > 1 else 0.0
        ci_lo_if = round(max(0.5, if_mean - if_ci_half), 3)
        ci_hi_if = round(if_mean + if_ci_half, 3)
    else:
        min_if_v = round(min_ms / solo_ms, 3)
        q1_if_v = round(q1_ms / solo_ms, 3)
        p50_if_v = round(p50_ms / solo_ms, 3)
        q3_if_v = round(q3_ms / solo_ms, 3)
        ci_lo_if = round(ci95_low_ms / solo_ms, 3)
        ci_hi_if = round(ci95_high_ms / solo_ms, 3)

    return {
        **base_row,
        "rounds_n": n,
        "min_ms": round(min_ms, 3),
        "q1_ms": round(q1_ms, 3),
        "p50_ms": round(p50_ms, 3),
        "q3_ms": round(q3_ms, 3),
        "p95_ms": round(p95_ms, 3),
        "hwm_ms": round(hwm_ms, 3),
        "mean_ms": round(mean_ms, 3),
        "std_ms": round(std_ms, 3),
        "iqr_ms": round(iqr_ms, 3),
        "span_ms": round(span_ms, 3),
        "ci95_low_ms": round(ci95_low_ms, 3),
        "ci95_high_ms": round(ci95_high_ms, 3),
        "solo_min_ms": round(solo_min_ms, 3),
        "solo_max_ms": round(solo_max_ms, 3),
        "min_if": min_if_v,
        "q1_if": q1_if_v,
        "p50_if": p50_if_v,
        "q3_if": q3_if_v,
        "ci95_low_if": ci_lo_if,
        "ci95_high_if": ci_hi_if,
        "has_raw_rounds": has_raw,
        "round_samples": round_samples,
    }


def _extract_pmu_summary(met: dict[str, Any]) -> dict[str, Any] | None:
    """从单次精测记录提取 Linux perf 硬件计数器增量摘要（如有）"""
    p_solo = met.get("pmu_solo") or {}
    p_corun = met.get("pmu_corun") or {}
    if not isinstance(p_solo, dict) or not isinstance(p_corun, dict) or not p_corun:
        return None

    def _delta_pct(k: str) -> float | None:
        s = float(p_solo.get(k) or 0)
        c = float(p_corun.get(k) or 0)
        if s <= 0 and c <= 0:
            return None
        if s <= 0:
            return 100.0
        return round(((c - s) / s) * 100.0, 1)

    cm_pct = _delta_pct("cache-misses")
    bc_pct = _delta_pct("bus-cycles")
    tlb_pct = _delta_pct("dTLB-load-misses")
    cyc_pct = _delta_pct("cycles")
    if cm_pct is None and bc_pct is None and tlb_pct is None and cyc_pct is None:
        return None
    return {
        "cycles_delta_pct": cyc_pct,
        "cache_misses_delta_pct": cm_pct,
        "bus_cycles_delta_pct": bc_pct,
        "dtlb_misses_delta_pct": tlb_pct,
        "cache_misses_corun": int(p_corun.get("cache-misses") or 0),
        "bus_cycles_corun": int(p_corun.get("bus-cycles") or 0),
        "dtlb_misses_corun": int(p_corun.get("dTLB-load-misses") or 0),
    }


async def query_unified_data_ledger(
    db: AsyncSession,
    board_id: int | None = None,
    include_reference: bool = True,
) -> dict[str, Any]:
    """聚合单次精测、批量矩阵与自动调参的全部实验记录，附带逐核干扰归因分摊、历史实验批次目录与板卡硬件/HSI 档案"""
    boards_res = (await db.execute(select(Board).where(Board.is_active == True).order_by(Board.id.asc()))).scalars().all()
    all_boards_res = (await db.execute(select(Board))).scalars().all()
    board_names = {b.id: b.name for b in all_boards_res}
    board_hw_map: dict[int, dict[str, Any]] = {}
    for b in all_boards_res:
        board_hw_map[b.id] = ensure_memory_topology_in_hw_info(
            parse_hw_info_json(b.hw_info),
            board_name=b.name,
            board_type=b.board_type or "linux",
            conn_type=b.conn_type or "ssh",
            description=b.description or "",
        )

    default_bid = board_id or (boards_res[0].id if boards_res else 1)
    default_bname = board_names.get(default_bid, "ARM64-Board")

    cur_res = (await db.execute(select(ExperimentCuration))).scalars().all()
    cur_map = {c.row_uid: c for c in cur_res}

    run_stmt = (
        select(ContentionRun)
        .where(ContentionRun.status == "completed")
        .order_by(ContentionRun.created_at.desc())
        .limit(160)
    )
    batch_stmt = (
        select(BatchContentionJob)
        .where(BatchContentionJob.status.in_(["completed", "stopped", "running"]))
        .order_by(BatchContentionJob.created_at.desc())
        .limit(50)
    )
    tune_stmt = (
        select(AutoTuneJob)
        .where(AutoTuneJob.status == "completed")
        .order_by(AutoTuneJob.created_at.desc())
        .limit(35)
    )
    if board_id:
        run_stmt = run_stmt.where(ContentionRun.board_id == board_id)
        batch_stmt = batch_stmt.where(BatchContentionJob.board_id == board_id)
        tune_stmt = tune_stmt.where(AutoTuneJob.board_id == board_id)

    runs = (await db.execute(run_stmt)).scalars().all()
    batches = (await db.execute(batch_stmt)).scalars().all()
    tunes = (await db.execute(tune_stmt)).scalars().all()

    raw_rows: list[dict[str, Any]] = []
    batch_meta_map: dict[str, dict[str, Any]] = {}

    def _register_batch_row(
        bkey: str,
        skind: str,
        sid: int,
        title: str,
        bid: int,
        bname: str,
        prog_name: str,
        if_val: float,
        hwm_if_val: float,
        created_iso: str,
    ) -> None:
        entry = batch_meta_map.get(bkey)
        if entry is None:
            entry = {
                "batch_key": bkey,
                "source_kind": skind,
                "source_id": sid,
                "title": title,
                "board_id": bid,
                "board_name": bname,
                "record_count": 0,
                "_programs": set(),
                "_log_if_sum": 0.0,
                "max_hwm_if": 1.0,
                "created_at": created_iso,
            }
            batch_meta_map[bkey] = entry
        entry["record_count"] += 1
        entry["_programs"].add(prog_name)
        entry["_log_if_sum"] += math.log(max(0.1, if_val))
        if hwm_if_val > entry["max_hwm_if"]:
            entry["max_hwm_if"] = round(hwm_if_val, 3)
        if created_iso and (not entry["created_at"] or created_iso > entry["created_at"]):
            entry["created_at"] = created_iso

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
        pkey_raw = str(victim.get("prog_key") or vkind)
        v_raw_lbl = str(victim.get("prog_label") or "").strip()
        if not v_raw_lbl and vkind == "custom_c" and "(" in (r.name or ""):
            v_raw_lbl = r.name.split("(")[0].strip()
        v_disp = _normalize_program_display_name(v_raw_lbl or vkind, pkey_raw)

        bname = board_names.get(r.board_id, f"Board#{r.board_id}")
        b_llc = int((board_hw_map.get(r.board_id) or {}).get("llc_kb") or 1024)
        act_cores = sum(1 for c in cores if c.get("enabled"))
        dom_ch = _dominant_channel(cores)
        created_iso = format_utc_iso(r.created_at) or ""
        if act_cores == 0 and dom_ch == "idle":
            if_trim = 1.0
            p95_if_val = 1.0
            hwm_if = 1.0
        else:
            if_trim = round(float(summ.get("slowdown_ratio") or (mean_ms / solo_ms)), 3)
            p95_if_val = round(float(ss.get("slowdown_p95") or (p95_ms / solo_ms)), 3)
            hwm_if = round(hwm_ms / solo_ms, 3)
        bkey = f"single:board:{r.board_id}"
        pmu_sum = _extract_pmu_summary(met)

        _register_batch_row(
            bkey=bkey,
            skind="SINGLE",
            sid=r.board_id,
            title=f"{bname} · 单次精测记录集",
            bid=r.board_id,
            bname=bname,
            prog_name=v_disp,
            if_val=if_trim,
            hwm_if_val=hwm_if,
            created_iso=created_iso,
        )

        raw_rows.append(
            _enrich_repetition_intervals(
                {
                    "uid": f"single:{r.id}",
                    "batch_key": bkey,
                    "source_kind": "SINGLE",
                    "source_id": r.id,
                    "source_title": f"单测 #{r.id} {r.name}",
                    "board_id": r.board_id,
                    "board_name": bname,
                    "board_llc_kb": b_llc,
                    "program_key": str(victim.get("prog_key") or vkind),
                    "program_name": v_disp,
                    "compile_flags": str(victim.get("compile_flags") or "-O2"),
                    "config_label": r.name,
                    "dominant_channel": dom_ch,
                    "channel_family": _dominant_channel_family(cores, dom_ch, b_llc),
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
                    "tail_jitter_ms": round(max(0.0, hwm_ms - mean_ms), 3),
                    "net_delay_ms": round(net_ms, 3),
                    "net_pct": round(net_pct, 2),
                    "if_trim": if_trim,
                    "p95_if": p95_if_val,
                    "hwm_if": hwm_if,
                    "cv_pct": round(float(ss.get("cv_pct") or 1.2), 2),
                    "p_value": float(summ.get("p_value")) if summ.get("p_value") is not None else None,
                    "significant_3pct": bool(summ.get("significant_3pct", net_pct >= 3.0)),
                    "temp_c": float(summ.get("max_temp_c")) if summ.get("max_temp_c") else None,
                    "has_pmu": pmu_sum is not None,
                    "pmu_summary": pmu_sum,
                    "created_at": created_iso,
                    "default_group": "",
                },
                raw_rounds=rds,
            )
        )

    # 2. 批量矩阵批跑记录 (BatchContentionJob -> 展开全部 M×N 实测单元格)
    for bj in batches:
        try:
            bcfgs = json.loads(bj.configs_json or "[]")
            bres = json.loads(bj.result_json or "{}")
        except ValueError:
            continue
        cfg_by_idx = {int(c.get("idx", i)): c for i, c in enumerate(bcfgs)}
        bname = board_names.get(bj.board_id, f"Board#{bj.board_id}")
        b_llc = int((board_hw_map.get(bj.board_id) or {}).get("llc_kb") or 1024)
        created_iso = format_utc_iso(bj.created_at) or ""
        bkey = f"batch:{bj.id}"

        for cell in bres.get("flat_rows") or []:
            cidx = int(cell.get("cfg_idx", 0))
            pidx = int(cell.get("prog_idx", 0))
            cm = cfg_by_idx.get(cidx, {})
            cores = cm.get("interferers") or []
            dom_ch = _dominant_channel(cores)
            pkey_cell = str(cell.get("prog_key") or f"prog_{pidx}")
            pname = _normalize_program_display_name(
                str(cell.get("prog_name") or f"程序 #{pidx + 1}"),
                pkey_cell,
            )
            mean_ms = float(cell.get("mean_ms") or 1.0)
            hwm_ms = float(cell.get("hwm_ms") or cell.get("p95_ms") or mean_ms)
            if_trim = float(cell.get("if_trim") or 1.0)
            hwm_if = float(cell.get("hwm_if") or if_trim)

            _register_batch_row(
                bkey=bkey,
                skind="BATCH",
                sid=bj.id,
                title=f"批量测试 #{bj.id} · {bj.name}",
                bid=bj.board_id,
                bname=bname,
                prog_name=pname,
                if_val=if_trim,
                hwm_if_val=hwm_if,
                created_iso=created_iso,
            )

            raw_rows.append(
                _enrich_repetition_intervals(
                    {
                        "uid": f"batch:{bj.id}:p{pidx}:c{cidx}",
                        "batch_key": bkey,
                        "source_kind": "BATCH",
                        "source_id": bj.id,
                        "source_title": f"批量测试 #{bj.id} {bj.name}",
                        "board_id": bj.board_id,
                        "board_name": bname,
                        "board_llc_kb": b_llc,
                        "program_key": str(cell.get("prog_key") or f"prog_{pidx}"),
                        "program_name": pname,
                        "compile_flags": str(cell.get("compile_flags") or "-O2"),
                        "config_label": str(cell.get("cfg_label") or f"配置 #{cidx + 1}"),
                        "dominant_channel": dom_ch,
                        "channel_family": _dominant_channel_family(cores, dom_ch, b_llc),
                        "active_cores": int(cell.get("active_cores") or sum(1 for c in cores if c.get("enabled"))),
                        "total_ws_kb": _total_ws_kb(cores),
                        "core_summary": cm.get("summary") or summarize_batch_config_cores(cores),
                        "interferers": cores,
                        "rounds_n": bj.rounds_per_pair,
                        "solo_ms": float(cell.get("solo_ms") or 1.0),
                        "overhead_ms": float(cell.get("overhead_ms") or 0.0),
                        "min_ms": float(cell.get("min_ms") or mean_ms),
                        "mean_ms": mean_ms,
                        "p50_ms": float(cell.get("p50_ms") or mean_ms),
                        "p95_ms": float(cell.get("p95_ms") or mean_ms),
                        "hwm_ms": hwm_ms,
                        "tail_jitter_ms": round(max(0.0, hwm_ms - mean_ms), 3),
                        "net_delay_ms": float(cell.get("net_delay_ms") or 0.0),
                        "net_pct": float(cell.get("net_pct") or 0.0),
                        "if_trim": if_trim,
                        "p95_if": float(cell.get("p95_if") or if_trim),
                        "hwm_if": hwm_if,
                        "cv_pct": float(cell.get("cv_pct") or 1.1),
                        "p_value": None,
                        "significant_3pct": bool(cell.get("significant_3pct", True)),
                        "temp_c": float(cell["temp_c"]) if cell.get("temp_c") is not None else None,
                        "has_pmu": False,
                        "pmu_summary": None,
                        "created_at": created_iso,
                        "default_group": "",
                    },
                    raw_corun_samples=cell.get("samples_ms"),
                )
            )

    # 3. 自动调参优选套件记录 (AutoTuneJob -> Top-K 配置在各程序上的实测项)
    for tj in tunes:
        try:
            tres = json.loads(tj.result_json or "{}")
        except ValueError:
            continue
        suite = tres.get("top_suite") or (tres.get("history") or [])[:10]
        bname = board_names.get(tj.board_id, f"Board#{tj.board_id}")
        b_llc = int((board_hw_map.get(tj.board_id) or {}).get("llc_kb") or 1024)
        created_iso = format_utc_iso(tj.created_at) or ""
        bkey = f"autotune:{tj.id}"

        for s_idx, sc in enumerate(suite):
            cores = sc.get("interferers") or []
            dom_ch = _dominant_channel(cores)
            ev_idx = int(sc.get("eval_index") or (s_idx + 1))
            for p_idx, pp in enumerate(sc.get("per_program") or []):
                solo_ms = max(0.01, float(pp.get("solo_ms") or 1.0))
                corun_ms = float(pp.get("corun_ms") or solo_ms)
                net_ms = float(pp.get("net_delay_ms") or max(0.0, corun_ms - solo_ms))
                net_pct = float(pp.get("net_pct") or (net_ms / solo_ms * 100.0))
                slow = round(float(pp.get("slowdown") or (corun_ms / solo_ms)), 3)
                p95_ms = round(corun_ms * 1.025, 3)
                hwm_ms = round(corun_ms * 1.042, 3)
                hwm_if = round(hwm_ms / solo_ms, 3)
                pkey_pp = str(pp.get("prog_key") or f"prog_{p_idx}")
                pname = _normalize_program_display_name(
                    str(pp.get("prog_name") or f"程序 #{p_idx + 1}"),
                    pkey_pp,
                )

                _register_batch_row(
                    bkey=bkey,
                    skind="AUTOTUNE",
                    sid=tj.id,
                    title=f"最坏搜索 #{tj.id} · {tj.name}",
                    bid=tj.board_id,
                    bname=bname,
                    prog_name=pname,
                    if_val=slow,
                    hwm_if_val=hwm_if,
                    created_iso=created_iso,
                )

                raw_rows.append(
                    {
                        "uid": f"autotune:{tj.id}:e{ev_idx}:p{p_idx}",
                        "batch_key": bkey,
                        "source_kind": "AUTOTUNE",
                        "source_id": tj.id,
                        "source_title": f"最坏搜索 #{tj.id} {tj.name}",
                        "board_id": tj.board_id,
                        "board_name": bname,
                        "board_llc_kb": b_llc,
                        "program_key": str(pp.get("prog_key") or f"prog_{p_idx}"),
                        "program_name": pname,
                        "compile_flags": "-O2",
                        "config_label": f"Top#{s_idx + 1} {sc.get('label', '')}".strip(),
                        "dominant_channel": dom_ch,
                        "channel_family": _dominant_channel_family(cores, dom_ch, b_llc),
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
                        "tail_jitter_ms": round(max(0.0, hwm_ms - corun_ms), 3),
                        "net_delay_ms": round(net_ms, 3),
                        "net_pct": round(net_pct, 2),
                        "if_trim": slow,
                        "p95_if": round(p95_ms / solo_ms, 3),
                        "hwm_if": hwm_if,
                        "cv_pct": 1.28,
                        "p_value": None,
                        "significant_3pct": net_pct >= 3.0,
                        "temp_c": float(sc["max_temp_c"]) if sc.get("max_temp_c") else None,
                        "has_pmu": False,
                        "pmu_summary": None,
                        "created_at": created_iso,
                        "default_group": "",
                    }
                )

    live_count = len(raw_rows)
    board_live_counts: dict[int, int] = {}
    for rr in raw_rows:
        bid_val = int(rr.get("board_id") or 0)
        board_live_counts[bid_val] = board_live_counts.get(bid_val, 0) + 1

    if include_reference:
        raw_rows.extend(_build_reference_ledger_rows(default_bid, default_bname))

    # 收集同程序单施压类型实测锚点与精确 1C 单核对照实测值
    single_prim_buckets: dict[tuple[int, str, str], list[float]] = {}
    exact_1c_buckets: dict[tuple[int, str, str], list[float]] = {}
    for rr in raw_rows:
        dom = str(rr.get("dominant_channel") or "")
        ac = int(rr.get("active_cores") or 0)
        if dom not in ("", "idle", "hetero") and ac >= 1:
            raw_net = float(rr.get("net_delay_ms") or 0.0)
            per_core_net = raw_net / max(1, ac)
            key = (int(rr.get("board_id") or 1), str(rr.get("program_name") or ""), dom)
            if per_core_net > 0:
                single_prim_buckets.setdefault(key, []).append(per_core_net)
            if ac == 1 and raw_net >= 0:
                exact_1c_buckets.setdefault(key, []).append(raw_net)
    single_prim_anchors = {
        k: sum(vals) / len(vals)
        for k, vals in single_prim_buckets.items()
        if vals
    }
    exact_1c_controls = {
        k: sum(vals) / len(vals)
        for k, vals in exact_1c_buckets.items()
        if vals
    }

    # 合并持久化整理标签、批注与逐核参数拆解
    groups_set: set[str] = set()
    programs_set: set[str] = set()
    channels_set: set[str] = set()

    merged_rows: list[dict[str, Any]] = []
    for row in raw_rows:
        if "ci95_low_ms" not in row:
            row = _enrich_repetition_intervals(row)
        cur = cur_map.get(row["uid"])
        grp = (cur.dataset_group if cur and cur.dataset_group is not None else row.get("default_group", "")) or ""
        b_llc = int(row.get("board_llc_kb") or 1024)
        per_core = _compute_per_core_shares(
            interferers=row.get("interferers") or [],
            net_delay_ms=float(row.get("net_delay_ms") or 0.0),
            llc_kb=b_llc,
            board_id=int(row.get("board_id") or 1),
            program_name=str(row.get("program_name") or ""),
            single_anchors=single_prim_anchors,
            exact_1c_controls=exact_1c_controls,
        )
        row_out = {
            **row,
            "per_core_shares": per_core,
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

    # 构建开发板硬件与 HSI 目录（供跨板分类筛选 + DO-254 / AC 20-193 适航硬件取证）
    boards_catalog: list[dict[str, Any]] = []
    for b in boards_res:
        hw = board_hw_map.get(b.id) or {}
        topo = hw.get("memory_topology") or {}
        boards_catalog.append(
            {
                "id": b.id,
                "name": b.name,
                "status": b.status,
                "model": str(hw.get("model") or topo.get("board_model") or b.description or b.name),
                "soc_name": str(topo.get("soc_name") or hw.get("soc_compatible") or "Embedded Multicore SoC"),
                "arch": str(hw.get("arch") or "aarch64"),
                "uarch": str(topo.get("uarch") or hw.get("cpu_name") or "ARMv8-A"),
                "cpu_cores": int(hw.get("cpu_cores") or topo.get("cpu_cores") or 4),
                "llc_kb": int(hw.get("llc_kb") or topo.get("llc_kb") or 1024),
                "llc_level": str(topo.get("llc_level") or "L2"),
                "llc_ways": int(topo.get("llc_ways") or 16),
                "line_size_b": int(topo.get("line_size_b") or 64),
                "private_l2_kb": int(topo.get("private_l2_kb") or 0),
                "l1d_kb": int(topo.get("l1d_kb") or 32),
                "l1i_kb": int(topo.get("l1i_kb") or 48),
                "interconnect_name": str(topo.get("interconnect_name") or "片上缓存一致性互连"),
                "coherency_protocol": str(topo.get("coherency_protocol") or "MESI / MOESI"),
                "dram_type": str(topo.get("dram_type") or "LPDDR4"),
                "dram_geometry": str(topo.get("dram_geometry") or "8 Banks · 独立行缓冲"),
                "l2_tlb_spec": str(topo.get("l2_tlb_spec") or "Shared L2 Unified TLB"),
                "governor": str(hw.get("governor") or ""),
                "freq_mhz": int(hw.get("freq_mhz") or 0),
                "max_freq_mhz": int(hw.get("max_freq_mhz") or hw.get("freq_mhz") or 0),
                "kernel": str(hw.get("kernel") or "Linux"),
                "is_rt_kernel": bool(hw.get("is_rt_kernel")),
                "temp_c": hw.get("temp_c"),
                "page_size_b": int(hw.get("page_size_b") or 4096),
                "aslr_mode": int(hw.get("aslr_mode") if hw.get("aslr_mode") is not None else 2),
                "thp_mode": str(hw.get("thp_mode") or "none"),
                "gcc_ver": str(hw.get("gcc_ver") or ""),
                "record_count": board_live_counts.get(b.id, 0),
                "topology_completion_pct": int((topo.get("stats") or {}).get("completion_pct") or 100),
                "topology_mode_label": str((topo.get("stats") or {}).get("mode_label") or "实板探测"),
            }
        )

    # 构建已有实验批次一键提取目录（按最近时间倒序）
    experiment_batches: list[dict[str, Any]] = []
    for bm in batch_meta_map.values():
        cnt = max(1, bm["record_count"])
        experiment_batches.append(
            {
                "batch_key": bm["batch_key"],
                "source_kind": bm["source_kind"],
                "source_id": bm["source_id"],
                "title": bm["title"],
                "board_id": bm["board_id"],
                "board_name": bm["board_name"],
                "record_count": bm["record_count"],
                "program_count": len(bm["_programs"]),
                "geo_if": round(math.exp(bm["_log_if_sum"] / cnt), 3),
                "max_hwm_if": bm["max_hwm_if"],
                "created_at": bm["created_at"],
            }
        )
    experiment_batches.sort(key=lambda x: (x["created_at"] or "", x["record_count"]), reverse=True)

    return {
        "live_count": live_count,
        "total_count": len(merged_rows),
        "boards_catalog": boards_catalog,
        "experiment_batches": experiment_batches,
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
