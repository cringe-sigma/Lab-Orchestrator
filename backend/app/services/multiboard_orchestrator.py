"""多板协同分布式 DAG 与混合关键级场景编排引擎（支持「固定真实应用共跑」与「最坏干扰搜索上界」双模式自由切换）"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any
from pydantic import BaseModel, Field

from app.models.board import Board
from app.services.board_manager import board_manager
from app.services.c_library_service import BUILTIN_C_LIBRARY
from app.services.contention_engine import CoreInterfererConfig, _generate_core_interferer_fn
from app.services.gcc_opt_inspector import sanitize_gcc_flags
from app.services.remote_compiler import compile_and_deploy_on_board

_BUILTIN_META_MAP: dict[str, dict[str, Any]] = {b["key"]: b for b in BUILTIN_C_LIBRARY}

_BUILTIN_CODE_MAP: dict[str, str] = {
    b["key"]: "\n".join(ln[8:] if ln.startswith("        ") else ln for ln in b["c_body"].strip("\n").splitlines())
    for b in BUILTIN_C_LIBRARY
}

_PROG_SHORT_TITLE: dict[str, str] = {
    "idle": "空闲隔离",
    "builtin:disparity_sad": "视差滑窗",
    "builtin:stencil_conv2d": "图像卷积",
    "builtin:kalman_gemm": "矩阵滤波",
    "builtin:fft_butterfly": "FFT变换",
    "builtin:bfs_csr_traverse": "图广度遍历",
    "builtin:btree_cursor_scan": "B树索引",
    "builtin:hash_page_probe": "跨页哈希",
    "builtin:wal_page_commit": "日志拷贝",
    "builtin:lz_ring_compress": "环形压缩",
    "builtin:packet_dma_stream": "数据流合成",
}

# 各真实 C 应用作为后台共跑核时的共享存储争用强度权重（用于无物理板时的基准孪生推演）
_REAL_PROG_CONTENTION_WEIGHT: dict[str, float] = {
    "idle": 0.0,
    "builtin:kalman_gemm": 0.14,
    "builtin:fft_butterfly": 0.16,
    "builtin:disparity_sad": 0.23,
    "builtin:stencil_conv2d": 0.24,
    "builtin:lz_ring_compress": 0.25,
    "builtin:btree_cursor_scan": 0.30,
    "builtin:wal_page_commit": 0.33,
    "builtin:packet_dma_stream": 0.35,
    "builtin:bfs_csr_traverse": 0.36,
    "builtin:hash_page_probe": 0.37,
}

_PRIM_SHORT_CN: dict[str, str] = {
    "cache": "缓存写",
    "memory": "主存流",
    "row_buffer": "跨行冲突",
    "tlb": "TLB跨页",
    "ss_ptr_chase": "随机指针",
    "bus_coherency": "原子总线",
    "asm_micro": "微架构指令",
}


def _default_worst_interferers(profile_hint: str = "hetero") -> list[dict[str, Any]]:
    """当某块板尚未运行过最坏干扰搜索时，提供与架构通道对齐的默认三核最坏争用包络"""
    if profile_hint == "bandwidth":
        return [
            {"core_id": 1, "enabled": True, "primitive": "memory", "working_set_kb": 4096, "stride_bytes": 64, "access_mode": "write", "duty_pct": 100},
            {"core_id": 2, "enabled": True, "primitive": "row_buffer", "working_set_kb": 4096, "stride_bytes": 8192, "access_mode": "write", "duty_pct": 100},
            {"core_id": 3, "enabled": True, "primitive": "cache", "working_set_kb": 1024, "stride_bytes": 64, "access_mode": "rmw", "duty_pct": 100},
        ]
    return [
        {"core_id": 1, "enabled": True, "primitive": "row_buffer", "working_set_kb": 2048, "stride_bytes": 8192, "access_mode": "write", "duty_pct": 100},
        {"core_id": 2, "enabled": True, "primitive": "tlb", "working_set_kb": 2048, "stride_bytes": 4096, "access_mode": "rmw", "duty_pct": 100},
        {"core_id": 3, "enabled": True, "primitive": "cache", "working_set_kb": 1024, "stride_bytes": 64, "access_mode": "write", "duty_pct": 100},
    ]


PUBLIC_MULTIBOARD_SCENARIOS: list[dict[str, Any]] = [
    {
        "key": "autoware_slam_pipeline",
        "name": "激光-视觉 SLAM 感知规划流水线",
        "domain_tag": "机器人与自动驾驶感知规划",
        "topology_kind": "pipeline",  # S1 -> S2 -> S3
        "dataset_source": "ROS 2 实时感知参考系统 (Autoware) + KITTI 里程计 (10/30Hz)",
        "dataset_url": "https://github.com/ros-realtime/reference-system",
        "e2e_deadline_ms": 50.0,
        "stages": [
            {
                "stage_id": "S1",
                "title": "视觉/激光前端滤波节点",
                "role_code": "前端感知滤波",
                "criticality": "ASIL-B",
                "rate_hz": 30,
                "prog_key": "builtin:disparity_sad",
                "compile_flags": "-O2",
                "working_set_kb": 1024,
                "iterations": 2,
                "bg_mode": "real_apps",
                "bg_real_progs": ["builtin:stencil_conv2d", "builtin:packet_dma_stream", "builtin:lz_ring_compress"],
                "bg_interferers": _default_worst_interferers("bandwidth"),
                "bg_search_label": "默认三核最坏包络",
                "bg_profile": "dma_stream",
                "bg_intensity_pct": 85,
                "stage_budget_ms": 16.0,
                "ref_solo_ms": 8.40,
                "ref_corun_ms": 13.85,
                "ref_hwm_ms": 15.10,
            },
            {
                "stage_id": "S2",
                "title": "点云配准与位姿图优化节点",
                "role_code": "点云配准定位",
                "criticality": "ASIL-B",
                "rate_hz": 20,
                "prog_key": "builtin:bfs_csr_traverse",
                "compile_flags": "-O2",
                "working_set_kb": 2048,
                "iterations": 3,
                "bg_mode": "real_apps",
                "bg_real_progs": ["builtin:hash_page_probe", "builtin:btree_cursor_scan", "builtin:wal_page_commit"],
                "bg_interferers": _default_worst_interferers("hetero"),
                "bg_search_label": "默认三核最坏包络",
                "bg_profile": "map_tlb_row",
                "bg_intensity_pct": 90,
                "stage_budget_ms": 22.0,
                "ref_solo_ms": 12.10,
                "ref_corun_ms": 21.60,
                "ref_hwm_ms": 23.40,
            },
            {
                "stage_id": "S3",
                "title": "轨迹规划与运动控制节点",
                "role_code": "轨迹规划控制",
                "criticality": "ASIL-D",
                "rate_hz": 50,
                "prog_key": "builtin:kalman_gemm",
                "compile_flags": "-O3",
                "working_set_kb": 768,
                "iterations": 2,
                "bg_mode": "real_apps",
                "bg_real_progs": ["builtin:btree_cursor_scan", "idle", "idle"],
                "bg_interferers": _default_worst_interferers("hetero"),
                "bg_search_label": "默认三核最坏包络",
                "bg_profile": "light_cache",
                "bg_intensity_pct": 50,
                "stage_budget_ms": 8.5,
                "ref_solo_ms": 4.20,
                "ref_corun_ms": 6.15,
                "ref_hwm_ms": 6.80,
            },
        ],
        "links": [
            {"from_stage": "S1", "to_stage": "S2", "protocol": "CycloneDDS / GbE", "payload_kb": 384, "ipc_ms": 1.65},
            {"from_stage": "S2", "to_stage": "S3", "protocol": "DDS PoseStamped", "payload_kb": 8, "ipc_ms": 0.55},
        ],
    },
    {
        "key": "cockpit_adas_consolidation",
        "name": "车载舱驾一体混合关键级计算",
        "domain_tag": "智能座舱 + 辅助驾驶跨域汇聚",
        "topology_kind": "fork_join",  # (D1, D2) -> D3
        "dataset_source": "车载实时系统工业挑战数据集 + Eclipse APP4MC 混合关键级模型",
        "dataset_url": "https://projects.eclipse.org/projects/automotive.app4mc",
        "e2e_deadline_ms": 45.0,
        "stages": [
            {
                "stage_id": "D1",
                "title": "智驾环视感知域",
                "role_code": "智驾环视感知",
                "criticality": "ASIL-D",
                "rate_hz": 33,
                "prog_key": "builtin:stencil_conv2d",
                "compile_flags": "-O3",
                "working_set_kb": 1536,
                "iterations": 2,
                "bg_mode": "real_apps",
                "bg_real_progs": ["builtin:disparity_sad", "builtin:packet_dma_stream", "idle"],
                "bg_interferers": _default_worst_interferers("bandwidth"),
                "bg_search_label": "默认三核最坏包络",
                "bg_profile": "dma_stream",
                "bg_intensity_pct": 90,
                "stage_budget_ms": 16.5,
                "ref_solo_ms": 7.80,
                "ref_corun_ms": 14.90,
                "ref_hwm_ms": 16.20,
            },
            {
                "stage_id": "D2",
                "title": "智能座舱交互导航域",
                "role_code": "座舱交互导航",
                "criticality": "QM",
                "rate_hz": 60,
                "prog_key": "builtin:hash_page_probe",
                "compile_flags": "-O2",
                "working_set_kb": 2048,
                "iterations": 2,
                "bg_mode": "worst_search",
                "bg_real_progs": ["builtin:lz_ring_compress", "builtin:wal_page_commit", "builtin:fft_butterfly"],
                "bg_interferers": _default_worst_interferers("hetero"),
                "bg_search_label": "默认三核最坏包络",
                "bg_profile": "cockpit_heavy",
                "bg_intensity_pct": 100,
                "stage_budget_ms": 21.0,
                "ref_solo_ms": 9.50,
                "ref_corun_ms": 19.40,
                "ref_hwm_ms": 21.80,
            },
            {
                "stage_id": "D3",
                "title": "车控网关与制动仲裁安全岛",
                "role_code": "安全仲裁网关",
                "criticality": "ASIL-D",
                "rate_hz": 100,
                "prog_key": "builtin:btree_cursor_scan",
                "compile_flags": "-O2",
                "working_set_kb": 512,
                "iterations": 3,
                "bg_mode": "real_apps",
                "bg_real_progs": ["builtin:wal_page_commit", "idle", "idle"],
                "bg_interferers": _default_worst_interferers("hetero"),
                "bg_search_label": "默认三核最坏包络",
                "bg_profile": "coherency_lock",
                "bg_intensity_pct": 60,
                "stage_budget_ms": 7.5,
                "ref_solo_ms": 3.10,
                "ref_corun_ms": 4.75,
                "ref_hwm_ms": 5.30,
            },
        ],
        "links": [
            {"from_stage": "D1", "to_stage": "D3", "protocol": "TSN / PCIe-Shm", "payload_kb": 64, "ipc_ms": 0.95},
            {"from_stage": "D2", "to_stage": "D3", "protocol": "VirtIO / SOME-IP", "payload_kb": 128, "ipc_ms": 1.35},
        ],
    },
    {
        "key": "euroc_multi_vio_swarm",
        "name": "双机视觉惯性导航与边缘回环",
        "domain_tag": "多机协同定位与回环优化",
        "topology_kind": "fork_join",  # (N1, N2) -> N3
        "dataset_source": "ETH EuRoC 双目视觉惯导数据集 (20Hz 双目 + 200Hz 惯导)",
        "dataset_url": "https://projects.asl.ethz.ch/datasets/doku.php?id=kmavvisualinertialdatasets",
        "e2e_deadline_ms": 55.0,
        "stages": [
            {
                "stage_id": "N1",
                "title": "机载双目特征跟踪节点",
                "role_code": "双目特征跟踪",
                "criticality": "RT-Soft",
                "rate_hz": 20,
                "prog_key": "builtin:disparity_sad",
                "compile_flags": "-O3",
                "working_set_kb": 1024,
                "iterations": 2,
                "bg_mode": "real_apps",
                "bg_real_progs": ["builtin:stencil_conv2d", "builtin:packet_dma_stream", "idle"],
                "bg_interferers": _default_worst_interferers("bandwidth"),
                "bg_search_label": "默认三核最坏包络",
                "bg_profile": "dma_stream",
                "bg_intensity_pct": 80,
                "stage_budget_ms": 18.0,
                "ref_solo_ms": 6.90,
                "ref_corun_ms": 12.40,
                "ref_hwm_ms": 13.80,
            },
            {
                "stage_id": "N2",
                "title": "惯导预积分与状态滤波节点",
                "role_code": "惯导状态滤波",
                "criticality": "ASIL-B",
                "rate_hz": 200,
                "prog_key": "builtin:kalman_gemm",
                "compile_flags": "-O2",
                "working_set_kb": 512,
                "iterations": 2,
                "bg_mode": "real_apps",
                "bg_real_progs": ["builtin:fft_butterfly", "idle", "idle"],
                "bg_interferers": _default_worst_interferers("hetero"),
                "bg_search_label": "默认三核最坏包络",
                "bg_profile": "light_cache",
                "bg_intensity_pct": 45,
                "stage_budget_ms": 10.0,
                "ref_solo_ms": 3.80,
                "ref_corun_ms": 5.20,
                "ref_hwm_ms": 5.75,
            },
            {
                "stage_id": "N3",
                "title": "边缘词袋检索与全局图优化",
                "role_code": "边缘回环优化",
                "criticality": "RT-Soft",
                "rate_hz": 10,
                "prog_key": "builtin:bfs_csr_traverse",
                "compile_flags": "-O2",
                "working_set_kb": 2048,
                "iterations": 3,
                "bg_mode": "real_apps",
                "bg_real_progs": ["builtin:hash_page_probe", "builtin:btree_cursor_scan", "builtin:lz_ring_compress"],
                "bg_interferers": _default_worst_interferers("hetero"),
                "bg_search_label": "默认三核最坏包络",
                "bg_profile": "map_tlb_row",
                "bg_intensity_pct": 95,
                "stage_budget_ms": 28.0,
                "ref_solo_ms": 13.20,
                "ref_corun_ms": 24.50,
                "ref_hwm_ms": 26.90,
            },
        ],
        "links": [
            {"from_stage": "N1", "to_stage": "N3", "protocol": "Wi-Fi 6 / DDS Keyframe", "payload_kb": 256, "ipc_ms": 2.40},
            {"from_stage": "N2", "to_stage": "N3", "protocol": "UDP State Sync", "payload_kb": 4, "ipc_ms": 0.80},
        ],
    },
]

PUBLIC_DATASETS_META: list[dict[str, str]] = [
    {
        "id": "autoware_ref",
        "name": "ROS 2 实时感知规划参考系统 (autoware_reference_system)",
        "org": "ROS 2 Real-Time 工作组",
        "domain": "自动驾驶与激光/视觉 SLAM 流水线",
        "metrics": "端到端链路延迟、抖动、回调最坏执行时间、丢帧率",
        "url": "https://github.com/ros-realtime/reference-system",
    },
    {
        "id": "bosch_waters",
        "name": "车载混合关键级因果链模型 (Eclipse APP4MC)",
        "org": "Robert Bosch GmbH / Eclipse 汽车工作组",
        "domain": "智能座舱与智驾跨域共享存储争用",
        "metrics": "跨域因果链耗时、共享 LLC 与 DRAM 争用上界",
        "url": "https://projects.eclipse.org/projects/automotive.app4mc",
    },
    {
        "id": "slambench_euroc",
        "name": "嵌入式视觉惯性定位数据集 (ETH EuRoC / KITTI)",
        "org": "ETH Zurich / 嵌入式 SLAM 评测组",
        "domain": "多核嵌入式双目视觉与激光定位",
        "metrics": "单帧内核耗时 (ms)、帧率超时率、板级功耗",
        "url": "https://github.com/pamela-project/slambench2",
    },
]


class MultiBoardStageInput(BaseModel):
    stage_id: str
    title: str
    role_code: str = ""
    criticality: str = "ASIL-B"
    rate_hz: int = 20
    board_id: int | None = None  # None = 使用公开基准数据集数字孪生节点；非 None = 物理开发板实测
    prog_key: str = "builtin:disparity_sad"
    compile_flags: str = "-O2"
    working_set_kb: int = Field(default=1024, ge=64, le=8192)
    iterations: int = Field(default=2, ge=1, le=500)
    bg_mode: str = "real_apps"  # "real_apps" (固定真实应用组共跑) | "worst_search" (最坏干扰搜索出的最坏情况)
    bg_real_progs: list[str] = Field(default_factory=list)
    bg_interferers: list[dict[str, Any]] = Field(default_factory=list)
    bg_search_label: str = ""
    bg_profile: str = "dma_stream"
    bg_intensity_pct: int = Field(default=85, ge=0, le=100)
    stage_budget_ms: float = Field(default=18.0, ge=0.1, le=5000.0)
    ref_solo_ms: float = 8.0
    ref_corun_ms: float = 14.0
    ref_hwm_ms: float = 15.5


class MultiBoardLinkInput(BaseModel):
    from_stage: str
    to_stage: str
    protocol: str = "DDS / GbE"
    payload_kb: int = 64
    ipc_ms: float = 1.2


class MultiBoardRunRequest(BaseModel):
    scenario_key: str = "autoware_slam_pipeline"
    scenario_name: str = ""
    topology_kind: str = "pipeline"  # "pipeline" | "fork_join"
    e2e_deadline_ms: float = Field(default=50.0, ge=0.5, le=5000.0)
    rounds: int = Field(default=4, ge=2, le=10)
    stages: list[MultiBoardStageInput]
    links: list[MultiBoardLinkInput]


_TPL_DEFAULT_STAGE_ITERS: dict[str, int] = {
    st["stage_id"]: max(1, int(st.get("iterations") or 2))
    for sc in PUBLIC_MULTIBOARD_SCENARIOS
    for st in sc.get("stages", [])
}


def _resolve_c_snippet_and_ws(
    prog_key: str,
    custom_progs_map: dict[str, dict[str, Any]] | None = None,
) -> tuple[str, int, str]:
    """根据程序键 (builtin:* 或 custom:*) 返回 (可嵌入函数体的 C 代码片段, 工作集 KiB, 简短中文名)"""
    pk = (prog_key or "").strip()
    if not pk or pk == "idle":
        return "", 0, "空闲隔离"
    if pk in _BUILTIN_CODE_MAP:
        meta = _BUILTIN_META_MAP.get(pk, {})
        ws = int(meta.get("working_set_kb") or 1024)
        short = _PROG_SHORT_TITLE.get(pk, pk.replace("builtin:", ""))
        return _BUILTIN_CODE_MAP[pk], ws, short
    if custom_progs_map and pk in custom_progs_map:
        cmeta = custom_progs_map[pk]
        raw_code = (cmeta.get("c_code") or "").strip()
        ws = max(64, min(8192, int(cmeta.get("working_set_kb") or 1024)))
        short = (cmeta.get("name") or pk).split(" ")[0][:8]
        # 若用户自定义代码是完整 main 程序而非使用 vbuf/vlen 的内嵌片段，回退为同等工作集缓存/内存读写核
        if "int main" in raw_code and "vbuf" not in raw_code:
            fallback = "for (size_t i = 0; i < vlen; i += 64) { vbuf[i] = (uint8_t)(vbuf[i] + 3u); checksum += vbuf[i]; }"
            return fallback, ws, short
        if raw_code:
            return raw_code, ws, short
    fallback = "for (size_t i = 0; i < vlen; i += 64) { vbuf[i] += 1; checksum += vbuf[i]; }"
    return fallback, 1024, pk.replace("builtin:", "")[:8]


def _wrap_isolated_c_body(fn_name: str, c_body: str) -> str:
    """将含 #define @param 宏标签的 C 基准片段封装为独立静态函数，并在末尾自动 #undef 局部宏防止多核共编冲突"""
    macro_names = re.findall(r"^\s*#\s*define\s+([A-Za-z_][A-Za-z0-9_]*)", c_body, flags=re.MULTILINE)
    undefs = "\n".join(f"#undef {m}" for m in dict.fromkeys(macro_names))
    return f"""
static __attribute__((noinline)) uint64_t {fn_name}(uint8_t *vbuf, size_t vlen, int rep) {{
    uint8_t *buf = vbuf;
    size_t len = vlen;
    uint64_t sink = 0;
    uint64_t checksum = 0;
    (void)vbuf; (void)vlen; (void)buf; (void)len; (void)rep; (void)sink;
{c_body}
    return checksum + sink;
}}
{undefs}
"""


def _normalize_stage_bg_meta(
    st: MultiBoardStageInput,
    custom_progs_map: dict[str, dict[str, Any]] | None = None,
) -> tuple[str, list[str], list[CoreInterfererConfig], list[str], str]:
    """统一解析节点当前的背景负载模式，输出 (mode, real_keys_3, interferer_cfgs_3, core_labels_3, summary_str)"""
    mode = "worst_search" if st.bg_mode == "worst_search" else "real_apps"

    raw_reals = list(st.bg_real_progs or [])
    if not raw_reals:
        raw_reals = ["builtin:stencil_conv2d", "builtin:packet_dma_stream", "idle"]
    while len(raw_reals) < 3:
        raw_reals.append("idle")
    real_keys = [raw_reals[i] or "idle" for i in range(3)]

    raw_ifs = list(st.bg_interferers or [])
    if not raw_ifs:
        raw_ifs = _default_worst_interferers("hetero")
    by_cid: dict[int, CoreInterfererConfig] = {}
    for idx, item in enumerate(raw_ifs):
        cid = int(item.get("core_id") or (idx + 1))
        if 1 <= cid <= 3:
            by_cid[cid] = CoreInterfererConfig(
                core_id=cid,
                enabled=bool(item.get("enabled", True)),
                primitive=str(item.get("primitive") or "cache"),
                working_set_kb=max(32, min(16384, int(item.get("working_set_kb") or 1024))),
                stride_bytes=max(8, min(65536, int(item.get("stride_bytes") or 64))),
                access_mode=str(item.get("access_mode") or "write"),
                duty_pct=max(10, min(100, int(item.get("duty_pct") or 100))),
                custom_c_code=str(item.get("custom_c_code") or ""),
            )
    if_cfgs: list[CoreInterfererConfig] = [
        by_cid.get(cid, CoreInterfererConfig(core_id=cid, enabled=False, primitive="cache", working_set_kb=1024, stride_bytes=64))
        for cid in (1, 2, 3)
    ]

    if mode == "real_apps":
        core_labels: list[str] = []
        active_names: list[str] = []
        for pk in real_keys:
            _, _, short = _resolve_c_snippet_and_ws(pk, custom_progs_map)
            core_labels.append(short)
            if pk != "idle":
                active_names.append(short)
        summary = (
            f"真实应用 ({len(active_names)}核): " + " + ".join(active_names)
            if active_names
            else "真实应用: 后台核全部空闲隔离"
        )
    else:
        core_labels = []
        active_parts: list[str] = []
        for cfg in if_cfgs:
            if not cfg.enabled:
                core_labels.append("空闲隔离")
            else:
                p_cn = _PRIM_SHORT_CN.get(cfg.primitive, cfg.primitive)
                ws_lbl = f"{cfg.working_set_kb // 1024}M" if cfg.working_set_kb >= 1024 and cfg.working_set_kb % 1024 == 0 else f"{cfg.working_set_kb}K"
                lbl = f"{p_cn}{ws_lbl}"
                core_labels.append(lbl)
                active_parts.append(f"C{cfg.core_id}{lbl}")
        prefix = st.bg_search_label.strip() or "最坏搜索"
        summary = f"{prefix}: " + (" + ".join(active_parts) if active_parts else "无干扰")

    return mode, real_keys, if_cfgs, core_labels, summary


async def _measure_stage_on_physical_board(
    board: Board,
    st: MultiBoardStageInput,
    rounds: int,
    slot_idx: int,
    custom_progs_map: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """在绑定的真实开发板上按选定的背景模式（固定真实 C 应用共跑 vs 最坏干扰搜索配置）编译并执行配对实测"""
    v_body, _, _ = _resolve_c_snippet_and_ws(st.prog_key, custom_progs_map)
    if not v_body:
        v_body = "for (size_t i = 0; i < vlen; i += 64) { vbuf[i] += 1; checksum += vbuf[i]; }"
    opt = sanitize_gcc_flags(st.compile_flags, "-O2")
    ws_kb = max(64, min(8192, int(st.working_set_kb)))
    iters = max(1, min(500, int(st.iterations)))

    mode, real_keys, if_cfgs, core_labels, bg_summary = _normalize_stage_bg_meta(st, custom_progs_map)

    wdir = f"/dev/shm/lab_mb_stage_{st.stage_id}_{slot_idx}"
    v_macros = re.findall(r"^\s*#\s*define\s+([A-Za-z_][A-Za-z0-9_]*)", v_body, flags=re.MULTILINE)
    v_undefs = "\n".join(f"#undef {m}" for m in dict.fromkeys(v_macros))
    v_src = f"""#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
uint64_t run_stage_victim(uint8_t *vbuf, size_t vlen) {{
    uint8_t *buf = vbuf;
    size_t len = vlen;
    uint64_t sink = 0;
    uint64_t checksum = 0;
    (void)buf; (void)len; (void)sink;
    for (int rep = 0; rep < {iters}; ++rep) {{
{v_body}
    }}
    return checksum + sink;
}}
{v_undefs}
"""

    bg_fns_code: list[str] = []
    bg_dispatch_cases: list[str] = []
    bg_ws_kb_list: list[int] = []
    bg_enabled_list: list[int] = []

    if mode == "real_apps":
        for idx, pk in enumerate(real_keys):
            cid = idx + 1
            c_body, c_ws, _ = _resolve_c_snippet_and_ws(pk, custom_progs_map)
            if not c_body or pk == "idle":
                bg_ws_kb_list.append(64)
                bg_enabled_list.append(0)
            else:
                fn_name = f"bg_real_kernel_{cid}"
                bg_fns_code.append(_wrap_isolated_c_body(fn_name, c_body))
                bg_ws_kb_list.append(max(64, min(8192, c_ws)))
                bg_enabled_list.append(1)
                bg_dispatch_cases.append(
                    f"        case {cid}: {{ int bg_rep = 0; while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{ acc += {fn_name}(buf, blen, bg_rep); bg_rep = (bg_rep + 1) & 1023; }} }} break;"
                )
    else:
        for cfg in if_cfgs:
            if not cfg.enabled:
                bg_ws_kb_list.append(64)
                bg_enabled_list.append(0)
            else:
                bg_fns_code.append(_generate_core_interferer_fn(cfg))
                bg_ws_kb_list.append(max(64, min(16384, cfg.working_set_kb)))
                bg_enabled_list.append(1)
                bg_dispatch_cases.append(
                    f"        case {cfg.core_id}: interferer_core_{cfg.core_id}(buf, blen, &g_phase); break;"
                )

    has_any_bg = 1 if any(x == 1 for x in bg_enabled_list) else 0
    dispatch_switch = (
        "        switch (cid) {\n" + "\n".join(bg_dispatch_cases) + "\n        default: break;\n        }"
        if bg_dispatch_cases
        else "        (void)buf; (void)blen;"
    )

    h_src = f"""#define _GNU_SOURCE
#include <math.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

extern uint64_t run_stage_victim(uint8_t *vbuf, size_t vlen);
static volatile int g_phase = 0;
static volatile int g_active = 0;
static volatile uint64_t g_prevent_opt = 0;
static volatile uint64_t g_shared_coherency[512] __attribute__((aligned(64)));
static int g_bg_enabled[3] = {{{bg_enabled_list[0]}, {bg_enabled_list[1]}, {bg_enabled_list[2]}}};
static size_t g_bg_ws_kb[3] = {{{bg_ws_kb_list[0]}ULL, {bg_ws_kb_list[1]}ULL, {bg_ws_kb_list[2]}ULL}};

static void pin_c(int cid) {{
    long np = sysconf(_SC_NPROCESSORS_ONLN);
    if (np > 0) cid = (int)(cid % np);
    cpu_set_t m; CPU_ZERO(&m); CPU_SET(cid, &m);
    pthread_setaffinity_np(pthread_self(), sizeof(cpu_set_t), &m);
}}

static double now_ms(void) {{
    struct timespec ts;
#ifdef CLOCK_THREAD_CPUTIME_ID
    if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts) == 0) {{
        return (double)ts.tv_sec * 1000.0 + (double)ts.tv_nsec / 1e6;
    }}
#endif
    clock_gettime(CLOCK_MONOTONIC_RAW, &ts);
    return (double)ts.tv_sec * 1000.0 + (double)ts.tv_nsec / 1e6;
}}

{"".join(bg_fns_code)}

static void *bg_fn(void *arg) {{
    int idx = (int)(intptr_t)arg;
    int cid = idx + 1;
    pin_c(cid);
    if (!g_bg_enabled[idx]) return NULL;
    size_t blen = g_bg_ws_kb[idx] * 1024ULL;
    size_t alloc_sz = ((blen + 4095ULL) / 4096ULL) * 4096ULL;
    uint8_t *buf = (uint8_t *)aligned_alloc(4096, alloc_sz);
    if (!buf) return NULL;
    memset(buf, idx + 3, alloc_sz);
    uint64_t acc = 0;
    while (1) {{
        int ph = __atomic_load_n(&g_phase, __ATOMIC_SEQ_CST);
        if (ph < 0) break;
        if (ph != 2) {{ struct timespec ts = {{0, 350000}}; nanosleep(&ts, NULL); continue; }}
        __atomic_fetch_add(&g_active, 1, __ATOMIC_SEQ_CST);
{dispatch_switch}
        __atomic_fetch_sub(&g_active, 1, __ATOMIC_SEQ_CST);
    }}
    g_prevent_opt += acc;
    free(buf);
    return NULL;
}}

int main(void) {{
    pin_c(0);
    size_t vlen = (size_t){ws_kb} * 1024ULL;
    size_t valloc = ((vlen + 4095ULL) / 4096ULL) * 4096ULL;
    uint8_t *vbuf = (uint8_t *)aligned_alloc(4096, valloc);
    if (!vbuf) return 2;
    memset(vbuf, 0x3A, valloc);

    pthread_t tids[3];
    for (int i = 0; i < 3; ++i) pthread_create(&tids[i], NULL, bg_fn, (void *)(intptr_t)i);

    double solos[16], coruns[16];
    struct timespec settle = {{0, 3000000}}, drain = {{0, 250000}};
    g_prevent_opt += run_stage_victim(vbuf, vlen);

    for (int r = 0; r < {rounds}; ++r) {{
        __atomic_store_n(&g_phase, 0, __ATOMIC_SEQ_CST);
        while (__atomic_load_n(&g_active, __ATOMIC_SEQ_CST) > 0) nanosleep(&drain, NULL);
        nanosleep(&settle, NULL);
        double t0 = now_ms();
        g_prevent_opt += run_stage_victim(vbuf, vlen);
        solos[r] = now_ms() - t0;

        if ({has_any_bg}) {{
            __atomic_store_n(&g_phase, 2, __ATOMIC_SEQ_CST);
            nanosleep(&settle, NULL);
            double t1 = now_ms();
            g_prevent_opt += run_stage_victim(vbuf, vlen);
            coruns[r] = now_ms() - t1;
            __atomic_store_n(&g_phase, 0, __ATOMIC_SEQ_CST);
            while (__atomic_load_n(&g_active, __ATOMIC_SEQ_CST) > 0) nanosleep(&drain, NULL);
        }} else {{
            coruns[r] = solos[r];
        }}
    }}
    __atomic_store_n(&g_phase, -1, __ATOMIC_SEQ_CST);
    for (int i = 0; i < 3; ++i) pthread_join(tids[i], NULL);
    free(vbuf);

    double s_sum = 0.0, c_sum = 0.0, c_hwm = 0.0;
    for (int r = 0; r < {rounds}; ++r) {{
        s_sum += solos[r];
        c_sum += coruns[r];
        if (coruns[r] > c_hwm) c_hwm = coruns[r];
    }}
    double s_mean = s_sum / (double){rounds};
    double c_mean = c_sum / (double){rounds};
    if (c_mean < s_mean) c_mean = s_mean;
    if (c_hwm < c_mean) c_hwm = c_mean;
    printf("__MB_RES__ {{\\"solo_ms\\":%.3f,\\"corun_ms\\":%.3f,\\"hwm_ms\\":%.3f}}\\n", s_mean, c_mean, c_hwm);
    return 0;
}}"""

    build_res = await compile_and_deploy_on_board(
        board=board,
        remote_bin_path=f"{wdir}/run",
        main_c_source=h_src,
        main_flags="-O2 -std=c11 -pthread",
        units=[{"source": v_src, "flags": opt}],
        extra_libs=["-lm"],
        timeout=45,
    )
    if not build_res["ok"]:
        await board_manager.exec_on_board(board, f"rm -rf {wdir} 2>/dev/null || true", timeout=5)
        raise RuntimeError(f"节点 {st.stage_id} 在板卡 {board.name} 上编译失败: {build_res['error'][:360]}")

    out = await board_manager.exec_on_board(
        board,
        f"{wdir}/run 2>&1; RC=$?; rm -rf {wdir}; exit $RC",
        timeout=45,
    )
    if out.startswith("错误:") or "__MB_RES__" not in out:
        raise RuntimeError(f"节点 {st.stage_id} 在板卡 {board.name} 上执行失败: {out.strip()[:360]}")

    for ln in out.splitlines():
        if ln.strip().startswith("__MB_RES__"):
            data = json.loads(ln.strip()[len("__MB_RES__"):].strip())
            solo = float(data["solo_ms"])
            corun = float(data["corun_ms"])
            hwm = float(data["hwm_ms"])
            return {
                "exec_source": "live_board",
                "board_id": board.id,
                "board_name": board.name,
                "bg_mode": mode,
                "bg_summary": bg_summary,
                "bg_core_labels": core_labels,
                "solo_ms": round(solo, 3),
                "corun_ms": round(corun, 3),
                "hwm_ms": round(hwm, 3),
                "net_delay_ms": round(max(0.0, corun - solo), 3),
                "if_ratio": round(corun / max(0.001, solo), 2),
                "jitter_ms": round(max(0.0, hwm - corun), 3),
            }
    raise RuntimeError(f"节点 {st.stage_id} 未返回有效时序结果")


def _estimate_stage_from_public_dataset(
    st: MultiBoardStageInput,
    custom_progs_map: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """公开基准数字孪生推演：严格区分『固定真实应用组共跑』与『最坏干扰搜索上界』的共享资源争用幅度"""
    mode, real_keys, if_cfgs, core_labels, bg_summary = _normalize_stage_bg_meta(st, custom_progs_map)
    opt_mul = 0.84 if "-O3" in st.compile_flags or "-Ofast" in st.compile_flags else (1.42 if "-O0" in st.compile_flags else 1.0)
    tpl_base_iters = _TPL_DEFAULT_STAGE_ITERS.get(st.stage_id, 2)
    iter_scale = max(1, int(st.iterations or tpl_base_iters)) / max(1, tpl_base_iters)
    solo = round(st.ref_solo_ms * opt_mul * iter_scale, 3)
    base_ref_net = max(0.3, st.ref_corun_ms - st.ref_solo_ms) * iter_scale

    # 被测程序对共享存储的敏感系数
    victim_w = _REAL_PROG_CONTENTION_WEIGHT.get(st.prog_key, 0.28)
    victim_sens = 0.72 + victim_w * 1.35

    if mode == "real_apps":
        total_w = 0.0
        for pk in real_keys:
            if pk == "idle":
                continue
            total_w += _REAL_PROG_CONTENTION_WEIGHT.get(pk, 0.26)
        if total_w <= 1e-6:
            net = 0.0
            tail = round(max(0.05, solo * 0.02), 3)
        else:
            # 真实应用访存具有计算间隙，常态争用低于全占空比合成最坏包络
            pressure_ratio = total_w / 0.88
            net = round(base_ref_net * 0.74 * pressure_ratio * victim_sens, 3)
            tail = round(max(0.18, (st.ref_hwm_ms - st.ref_corun_ms) * 0.75 * pressure_ratio), 3)
    else:
        # 最坏干扰搜索模式：根据各核搜索出的原语类型、工作集大小、写模式与占空比计算极限争用包络
        prim_weights = {
            "row_buffer": 0.48,
            "tlb": 0.42,
            "memory": 0.40,
            "ss_ptr_chase": 0.41,
            "bus_coherency": 0.36,
            "asm_micro": 0.44,
            "cache": 0.33,
        }
        total_w = 0.0
        seen_prims: set[str] = set()
        for cfg in if_cfgs:
            if not cfg.enabled:
                continue
            pw = prim_weights.get(cfg.primitive, 0.35)
            ws_boost = 1.15 if cfg.working_set_kb >= 2048 else (1.0 if cfg.working_set_kb >= 1024 else 0.82)
            mode_boost = 1.12 if cfg.access_mode in ("write", "rmw") else 0.86
            duty_boost = max(0.15, (cfg.duty_pct or 100) / 100.0)
            total_w += pw * ws_boost * mode_boost * duty_boost
            seen_prims.add(cfg.primitive)
        if total_w <= 1e-6:
            net = 0.0
            tail = round(max(0.05, solo * 0.02), 3)
        else:
            # 多通道异构组合相比同构饱和具有跨通道协同放大效应
            hetero_bonus = 1.14 if len(seen_prims) >= 2 else 1.0
            pressure_ratio = (total_w / 1.05) * hetero_bonus
            net = round(base_ref_net * 1.24 * pressure_ratio * victim_sens, 3)
            tail = round(max(0.32, (st.ref_hwm_ms - st.ref_corun_ms) * 1.28 * pressure_ratio), 3)

    corun = round(solo + net, 3)
    hwm = round(corun + tail, 3)
    return {
        "exec_source": "public_dataset_twin",
        "board_id": None,
        "board_name": "公开数据集孪生节点",
        "bg_mode": mode,
        "bg_summary": bg_summary,
        "bg_core_labels": core_labels,
        "solo_ms": solo,
        "corun_ms": corun,
        "hwm_ms": hwm,
        "net_delay_ms": net,
        "if_ratio": round(corun / max(0.001, solo), 2),
        "jitter_ms": round(max(0.0, hwm - corun), 3),
    }


async def run_multiboard_scenario(
    req: MultiBoardRunRequest,
    boards_by_id: dict[int, Board],
    custom_progs_map: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    跨多板调度执行完整场景 DAG：
    - 支持任意节点独立选择『固定真实应用共跑 (real_apps)』或『最坏干扰搜索配置 (worst_search)』
    - 若各节点绑定在不同物理开发板上，通过 asyncio.gather 真机多板并发执行
    - 若多个节点复用同一块物理开发板，在该板卡队列内自动按拓扑分时串行实测，避免自干扰冲突
    """
    rounds = max(2, min(10, int(req.rounds)))
    stage_results: dict[str, dict[str, Any]] = {}

    by_board: dict[int, list[tuple[int, MultiBoardStageInput]]] = {}
    for idx, st in enumerate(req.stages):
        if st.board_id and st.board_id in boards_by_id:
            by_board.setdefault(st.board_id, []).append((idx, st))
        else:
            stage_results[st.stage_id] = _estimate_stage_from_public_dataset(st, custom_progs_map)

    async def _run_board_queue(b_id: int, items: list[tuple[int, MultiBoardStageInput]]) -> None:
        b_obj = boards_by_id[b_id]
        for slot_i, st_item in items:
            res = await _measure_stage_on_physical_board(b_obj, st_item, rounds, slot_i, custom_progs_map)
            stage_results[st_item.stage_id] = res

    if by_board:
        await asyncio.gather(*(_run_board_queue(bid, q) for bid, q in by_board.items()))

    incoming: dict[str, list[MultiBoardLinkInput]] = {st.stage_id: [] for st in req.stages}
    for lk in req.links:
        if lk.to_stage in incoming:
            incoming[lk.to_stage].append(lk)

    gantt_nodes: list[dict[str, Any]] = []
    finish_solo: dict[str, float] = {}
    finish_corun: dict[str, float] = {}
    finish_hwm: dict[str, float] = {}

    for st in req.stages:
        sid = st.stage_id
        m = stage_results[sid]
        inc = incoming.get(sid, [])
        if not inc:
            start_s, start_c, start_h = 0.0, 0.0, 0.0
            max_ipc = 0.0
        else:
            start_s = max(finish_solo.get(lk.from_stage, 0.0) + lk.ipc_ms for lk in inc)
            start_c = max(finish_corun.get(lk.from_stage, 0.0) + lk.ipc_ms for lk in inc)
            start_h = max(finish_hwm.get(lk.from_stage, 0.0) + lk.ipc_ms for lk in inc)
            max_ipc = max(lk.ipc_ms for lk in inc)

        end_s = round(start_s + m["solo_ms"], 3)
        end_c = round(start_c + m["corun_ms"], 3)
        end_h = round(start_h + m["hwm_ms"], 3)
        finish_solo[sid] = end_s
        finish_corun[sid] = end_c
        finish_hwm[sid] = end_h

        budget_ok = m["hwm_ms"] <= st.stage_budget_ms
        gantt_nodes.append(
            {
                "stage_id": sid,
                "title": st.title,
                "role_code": st.role_code,
                "criticality": st.criticality,
                "rate_hz": st.rate_hz,
                "prog_key": st.prog_key,
                "compile_flags": st.compile_flags,
                "bg_intensity_pct": st.bg_intensity_pct,
                "stage_budget_ms": st.stage_budget_ms,
                "budget_met": budget_ok,
                **m,
                "ipc_in_ms": round(max_ipc, 3),
                "start_solo_ms": round(start_s, 3),
                "end_solo_ms": end_s,
                "start_corun_ms": round(start_c, 3),
                "end_corun_ms": end_c,
                "start_hwm_ms": round(start_h, 3),
                "end_hwm_ms": end_h,
            }
        )

    e2e_solo = round(max(finish_solo.values()) if finish_solo else 0.0, 3)
    e2e_corun = round(max(finish_corun.values()) if finish_corun else 0.0, 3)
    e2e_hwm = round(max(finish_hwm.values()) if finish_hwm else 0.0, 3)
    e2e_net_inflation = round(max(0.0, e2e_corun - e2e_solo), 3)
    slack_ms = round(req.e2e_deadline_ms - e2e_hwm, 3)

    bottleneck = max(gantt_nodes, key=lambda x: x["net_delay_ms"]) if gantt_nodes else None
    distinct_live_boards = len(by_board)
    total_live_stages = sum(len(v) for v in by_board.values())
    if distinct_live_boards >= 2:
        exec_mode_label = f"多板真机并行实测 ({distinct_live_boards} 块开发板并发)"
    elif distinct_live_boards == 1 and total_live_stages == len(req.stages):
        exec_mode_label = f"单板分时硬件在环实测 ({list(boards_by_id[b].name for b in by_board)[0]})"
    elif distinct_live_boards == 1:
        exec_mode_label = "混合硬件在环 HIL (实板 + 公开基准孪生)"
    else:
        exec_mode_label = "公开基准数据集数字孪生推演"

    return {
        "scenario_key": req.scenario_key,
        "topology_kind": req.topology_kind,
        "exec_mode_label": exec_mode_label,
        "e2e_deadline_ms": req.e2e_deadline_ms,
        "e2e_solo_ms": e2e_solo,
        "e2e_corun_ms": e2e_corun,
        "e2e_hwm_ms": e2e_hwm,
        "e2e_net_inflation_ms": e2e_net_inflation,
        "e2e_if_ratio": round(e2e_corun / max(0.001, e2e_solo), 2),
        "e2e_slack_ms": slack_ms,
        "deadline_met": slack_ms >= 0,
        "bottleneck_stage_id": bottleneck["stage_id"] if bottleneck else "",
        "stages": gantt_nodes,
        "links": [lk.model_dump() for lk in req.links],
    }
