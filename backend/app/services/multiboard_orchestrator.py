"""多板协同分布式 DAG 与混合关键级场景编排引擎（涵盖 Autoware SLAM、Bosch WATERS/APP4MC 车载舱驾一体与 EuRoC VIO 公开基准）"""
from __future__ import annotations

import asyncio
import json
from typing import Any
from pydantic import BaseModel, Field

from app.models.board import Board
from app.services.board_manager import board_manager
from app.services.c_library_service import BUILTIN_C_LIBRARY
from app.services.gcc_opt_inspector import sanitize_gcc_flags

_BUILTIN_CODE_MAP: dict[str, str] = {
    b["key"]: "\n".join(ln[8:] if ln.startswith("        ") else ln for ln in b["c_body"].strip("\n").splitlines())
    for b in BUILTIN_C_LIBRARY
}


PUBLIC_MULTIBOARD_SCENARIOS: list[dict[str, Any]] = [
    {
        "key": "autoware_slam_pipeline",
        "name": "Autoware 激光-视觉 SLAM 感知规划链",
        "domain_tag": "Robotics / Autonomous Driving",
        "topology_kind": "pipeline",  # S1 -> S2 -> S3
        "dataset_source": "ROS 2 Real-Time WG (autoware_reference_system) + KITTI Odometry (10/30Hz) + SD-VBS",
        "dataset_url": "https://github.com/ros-realtime/reference-system",
        "e2e_deadline_ms": 50.0,
        "stages": [
            {
                "stage_id": "S1",
                "title": "视觉/激光前端滤波节点",
                "role_code": "Front-End Perception",
                "criticality": "ASIL-B",
                "rate_hz": 30,
                "prog_key": "builtin:disparity_sad",
                "compile_flags": "-O2",
                "working_set_kb": 1024,
                "iterations": 2,
                "bg_profile": "dma_stream",  # 2x memory write + 1x cache
                "bg_intensity_pct": 85,
                "stage_budget_ms": 16.0,
                "ref_solo_ms": 8.40,
                "ref_corun_ms": 13.85,
                "ref_hwm_ms": 15.10,
            },
            {
                "stage_id": "S2",
                "title": "NDT 点云配准与位姿图节点",
                "role_code": "SLAM Pose-Graph",
                "criticality": "ASIL-B",
                "rate_hz": 20,
                "prog_key": "builtin:bfs_csr_traverse",
                "compile_flags": "-O2",
                "working_set_kb": 2048,
                "iterations": 3,
                "bg_profile": "map_tlb_row",  # row_buffer + tlb + cache
                "bg_intensity_pct": 90,
                "stage_budget_ms": 22.0,
                "ref_solo_ms": 12.10,
                "ref_corun_ms": 21.60,
                "ref_hwm_ms": 23.40,
            },
            {
                "stage_id": "S3",
                "title": "MPC 轨迹规划与控制节点",
                "role_code": "MPC Motion Control",
                "criticality": "ASIL-D",
                "rate_hz": 50,
                "prog_key": "builtin:kalman_gemm",
                "compile_flags": "-O3",
                "working_set_kb": 768,
                "iterations": 2,
                "bg_profile": "light_cache",  # 1x cache, 2 idle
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
        "name": "车载「舱驾一体」混合关键级中央计算",
        "domain_tag": "Automotive Cockpit + ADAS (Mixed-Criticality)",
        "topology_kind": "fork_join",  # (D1, D2) -> D3
        "dataset_source": "Bosch WATERS Industrial Challenge (ECRTS'19) + Eclipse APP4MC (AMALTHEA)",
        "dataset_url": "https://projects.eclipse.org/projects/automotive.app4mc",
        "e2e_deadline_ms": 45.0,
        "stages": [
            {
                "stage_id": "D1",
                "title": "智驾环视感知域 (ADAS)",
                "role_code": "ADAS Perception",
                "criticality": "ASIL-D",
                "rate_hz": 33,
                "prog_key": "builtin:stencil_conv2d",
                "compile_flags": "-O3",
                "working_set_kb": 1536,
                "iterations": 2,
                "bg_profile": "dma_stream",
                "bg_intensity_pct": 90,
                "stage_budget_ms": 16.5,
                "ref_solo_ms": 7.80,
                "ref_corun_ms": 14.90,
                "ref_hwm_ms": 16.20,
            },
            {
                "stage_id": "D2",
                "title": "智能座舱信息娱乐域 (IVI)",
                "role_code": "Cockpit HMI & Nav",
                "criticality": "QM",
                "rate_hz": 60,
                "prog_key": "builtin:hash_page_probe",
                "compile_flags": "-O2",
                "working_set_kb": 2048,
                "iterations": 2,
                "bg_profile": "cockpit_heavy",  # memory + tlb + row_buffer
                "bg_intensity_pct": 100,
                "stage_budget_ms": 21.0,
                "ref_solo_ms": 9.50,
                "ref_corun_ms": 19.40,
                "ref_hwm_ms": 21.80,
            },
            {
                "stage_id": "D3",
                "title": "车控网关与 AEB 仲裁安全岛",
                "role_code": "Safety Island & AEB",
                "criticality": "ASIL-D",
                "rate_hz": 100,
                "prog_key": "builtin:btree_cursor_scan",
                "compile_flags": "-O2",
                "working_set_kb": 512,
                "iterations": 3,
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
        "name": "EuRoC 双机视觉惯性 VIO 与边缘回环",
        "domain_tag": "Multi-Robot Collaborative SLAM",
        "topology_kind": "fork_join",  # (N1, N2) -> N3
        "dataset_source": "ETH EuRoC MAV Dataset (20Hz Stereo + 200Hz IMU) + SLAMBench2",
        "dataset_url": "https://projects.asl.ethz.ch/datasets/doku.php?id=kmavvisualinertialdatasets",
        "e2e_deadline_ms": 55.0,
        "stages": [
            {
                "stage_id": "N1",
                "title": "机载双目特征跟踪节点",
                "role_code": "Stereo Feature Track",
                "criticality": "RT-Soft",
                "rate_hz": 20,
                "prog_key": "builtin:disparity_sad",
                "compile_flags": "-O3",
                "working_set_kb": 1024,
                "iterations": 2,
                "bg_profile": "dma_stream",
                "bg_intensity_pct": 80,
                "stage_budget_ms": 18.0,
                "ref_solo_ms": 6.90,
                "ref_corun_ms": 12.40,
                "ref_hwm_ms": 13.80,
            },
            {
                "stage_id": "N2",
                "title": "IMU 预积分与状态滤波节点",
                "role_code": "IMU EKF / Pre-Int",
                "criticality": "ASIL-B",
                "rate_hz": 200,
                "prog_key": "builtin:kalman_gemm",
                "compile_flags": "-O2",
                "working_set_kb": 512,
                "iterations": 2,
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
                "role_code": "Loop Closure & BA",
                "criticality": "RT-Soft",
                "rate_hz": 10,
                "prog_key": "builtin:bfs_csr_traverse",
                "compile_flags": "-O2",
                "working_set_kb": 2048,
                "iterations": 3,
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
        "name": "ROS 2 autoware_reference_system",
        "org": "ROS 2 Real-Time WG / Apex.AI",
        "domain": "Autonomous Driving & LiDAR SLAM",
        "metrics": "Hot-path E2E latency, jitter, callback WCET, drop rate",
        "url": "https://github.com/ros-realtime/reference-system",
    },
    {
        "id": "bosch_waters",
        "name": "Bosch WATERS & Eclipse APP4MC (AMALTHEA)",
        "org": "Robert Bosch GmbH / ECRTS WATERS",
        "domain": "Automotive Cockpit-ADAS & Mixed-Criticality SoC",
        "metrics": "Cause-effect chain latency, shared DRAM/LLC contention bounds",
        "url": "https://projects.eclipse.org/projects/automotive.app4mc",
    },
    {
        "id": "slambench_euroc",
        "name": "SLAMBench2 & ETH EuRoC MAV / KITTI",
        "org": "Imperial / Univ. of Edinburgh / ETH Zurich",
        "domain": "Embedded Multi-Core Visual-Inertial & Laser SLAM",
        "metrics": "Per-frame kernel latency (ms), FPS deadline miss, power",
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
    iterations: int = Field(default=2, ge=1, le=50)
    bg_profile: str = "dma_stream"
    bg_intensity_pct: int = Field(default=85, ge=0, le=100)
    stage_budget_ms: float = 18.0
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
    e2e_deadline_ms: float = Field(default=50.0, ge=5.0, le=1000.0)
    rounds: int = Field(default=4, ge=2, le=10)
    stages: list[MultiBoardStageInput]
    links: list[MultiBoardLinkInput]


async def _measure_stage_on_physical_board(
    board: Board,
    st: MultiBoardStageInput,
    rounds: int,
    slot_idx: int,
) -> dict[str, Any]:
    """在绑定的真实开发板上编译该节点受测任务并按场景干扰特征与占空比执行配对实测"""
    body = _BUILTIN_CODE_MAP.get(
        st.prog_key,
        "for (size_t i = 0; i < vlen; i += 64) { vbuf[i] += 1; checksum += vbuf[i]; }",
    )
    opt = sanitize_gcc_flags(st.compile_flags, "-O2")
    ws_kb = max(64, min(8192, int(st.working_set_kb)))
    iters = max(1, min(40, int(st.iterations)))
    duty = max(0, min(100, int(st.bg_intensity_pct)))

    # 按场景微架构特征映射后台三核干扰模式: 0=idle, 1=cache_64B, 2=mem_stream, 3=row_8K, 4=tlb_4K
    if duty == 0:
        c_modes = (0, 0, 0)
    elif st.bg_profile == "map_tlb_row":
        c_modes = (3, 4, 1)
    elif st.bg_profile == "cockpit_heavy":
        c_modes = (2, 4, 3)
    elif st.bg_profile == "light_cache":
        c_modes = (1, 0, 0)
    elif st.bg_profile == "coherency_lock":
        c_modes = (1, 1, 0)
    else:  # dma_stream
        c_modes = (2, 2, 1)

    wdir = f"/dev/shm/lab_mb_stage_{st.stage_id}_{slot_idx}"
    v_src = f"""#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
uint64_t run_stage_victim(uint8_t *vbuf, size_t vlen) {{
    uint64_t checksum = 0;
    for (int rep = 0; rep < {iters}; ++rep) {{
        {body}
    }}
    return checksum;
}}"""

    pause_loops = max(0, int((100 - duty) * 28))
    h_src = f"""#define _GNU_SOURCE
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
static volatile uint64_t g_sink = 0;
static int g_modes[3] = {{{c_modes[0]}, {c_modes[1]}, {c_modes[2]}}};

static void pin_c(int cid) {{
    long np = sysconf(_SC_NPROCESSORS_ONLN);
    if (np > 0) cid = (int)(cid % np);
    cpu_set_t m; CPU_ZERO(&m); CPU_SET(cid, &m);
    pthread_setaffinity_np(pthread_self(), sizeof(cpu_set_t), &m);
}}

static double now_ms(void) {{
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1000.0 + (double)ts.tv_nsec / 1e6;
}}

static void warmup_alu(double ms) {{
    double te = now_ms() + ms;
    uint64_t a = 0x9E3779B97F4A7C15ULL, b = 0xBF58476D1CE4E5B9ULL;
    while (now_ms() < te) {{
        for (int k = 0; k < 2048; ++k) {{ a ^= (a << 13) + b; b = (b >> 7) ^ a; }}
    }}
    g_sink ^= a + b;
}}

static void *bg_fn(void *arg) {{
    int idx = (int)(intptr_t)arg;
    int mode = g_modes[idx];
    pin_c(idx + 1);
    if (mode == 0) return NULL;
    size_t blen = (mode == 1 ? 1024ULL : 2560ULL) * 1024ULL;
    uint8_t *buf = (uint8_t *)aligned_alloc(4096, blen);
    if (!buf) return NULL;
    memset(buf, idx + 3, blen);
    size_t step = (mode == 3) ? 8192 : ((mode == 4) ? 4096 : 64);
    size_t off = 0;
    uint64_t acc = 0;
    while (1) {{
        int ph = __atomic_load_n(&g_phase, __ATOMIC_SEQ_CST);
        if (ph < 0) break;
        if (ph == 0) {{ struct timespec ts = {{0, 350000}}; nanosleep(&ts, NULL); continue; }}
        __atomic_fetch_add(&g_active, 1, __ATOMIC_SEQ_CST);
        while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
            for (int k = 0; k < 1024; ++k) {{
                off += step; if (off >= blen) off = 0;
                buf[off] = (uint8_t)(buf[off] + 5u);
                acc += buf[off];
            }}
            for (volatile int p = 0; p < {pause_loops}; ++p) {{}}
        }}
        __atomic_fetch_sub(&g_active, 1, __ATOMIC_SEQ_CST);
    }}
    g_sink += acc;
    free(buf);
    return NULL;
}}

int main(void) {{
    pin_c(0);
    size_t vlen = (size_t){ws_kb} * 1024ULL;
    uint8_t *vbuf = (uint8_t *)aligned_alloc(4096, vlen);
    if (!vbuf) return 2;
    memset(vbuf, 0x3A, vlen);

    pthread_t tids[3];
    for (int i = 0; i < 3; ++i) pthread_create(&tids[i], NULL, bg_fn, (void *)(intptr_t)i);

    double solos[16], coruns[16];
    struct timespec settle = {{0, 2800000}}, drain = {{0, 250000}};
    warmup_alu(6.0);

    for (int r = 0; r < {rounds}; ++r) {{
        __atomic_store_n(&g_phase, 0, __ATOMIC_SEQ_CST);
        while (__atomic_load_n(&g_active, __ATOMIC_SEQ_CST) > 0) nanosleep(&drain, NULL);
        warmup_alu(3.0);
        double t0 = now_ms();
        g_sink += run_stage_victim(vbuf, vlen);
        solos[r] = now_ms() - t0;

        __atomic_store_n(&g_phase, 2, __ATOMIC_SEQ_CST);
        nanosleep(&settle, NULL);
        double t1 = now_ms();
        g_sink += run_stage_victim(vbuf, vlen);
        coruns[r] = now_ms() - t1;
    }}
    __atomic_store_n(&g_phase, -1, __ATOMIC_SEQ_CST);
    for (int i = 0; i < 3; ++i) pthread_join(tids[i], NULL);
    free(vbuf);

    for (int a = 0; a < {rounds}; ++a)
        for (int b = a + 1; b < {rounds}; ++b) {{
            if (solos[b] < solos[a]) {{ double t = solos[a]; solos[a] = solos[b]; solos[b] = t; }}
            if (coruns[b] < coruns[a]) {{ double t = coruns[a]; coruns[a] = coruns[b]; coruns[b] = t; }}
        }}
    double s_med = solos[{rounds} >= 3 ? 1 : 0];
    double c_med = coruns[{rounds} / 2];
    double c_hwm = coruns[{rounds} - 1];
    if (c_med < s_med) c_med = s_med;
    if (c_hwm < c_med) c_hwm = c_med;
    printf("__MB_RES__ {{\\"solo_ms\\":%.3f,\\"corun_ms\\":%.3f,\\"hwm_ms\\":%.3f}}\\n", s_med, c_med, c_hwm);
    return 0;
}}"""

    cmd = (
        f"set -e\n"
        f"mkdir -p {wdir}\n"
        f"cat <<'__EOF_MBV__' > {wdir}/v.c\n{v_src}\n__EOF_MBV__\n"
        f"cat <<'__EOF_MBH__' > {wdir}/h.c\n{h_src}\n__EOF_MBH__\n"
        f"gcc {opt} -std=c11 -c {wdir}/v.c -o {wdir}/v.o 2>&1\n"
        f"gcc -O2 -std=c11 -pthread {wdir}/h.c {wdir}/v.o -o {wdir}/run 2>&1\n"
        f"set +e\n"
        f"{wdir}/run 2>&1; RC=$?; rm -rf {wdir}; exit $RC"
    )
    out = await board_manager.exec_on_board(board, cmd, timeout=45)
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
                "solo_ms": round(solo, 3),
                "corun_ms": round(corun, 3),
                "hwm_ms": round(hwm, 3),
                "net_delay_ms": round(max(0.0, corun - solo), 3),
                "if_ratio": round(corun / max(0.001, solo), 2),
                "jitter_ms": round(max(0.0, hwm - corun), 3),
            }
    raise RuntimeError(f"节点 {st.stage_id} 未返回有效时序结果")


def _estimate_stage_from_public_dataset(st: MultiBoardStageInput) -> dict[str, Any]:
    """当节点设为公开基准数字孪生模式时，基于公开基准参数与当前干扰强度占比计算时序"""
    duty_scale = max(0.0, min(1.2, st.bg_intensity_pct / 85.0))
    opt_mul = 0.82 if "-O3" in st.compile_flags or "-Ofast" in st.compile_flags else (1.45 if "-O0" in st.compile_flags else 1.0)
    solo = round(st.ref_solo_ms * opt_mul, 3)
    base_net = max(0.2, st.ref_corun_ms - st.ref_solo_ms)
    net = round(base_net * duty_scale * (1.08 if opt_mul < 1.0 else 1.0), 3)
    corun = round(solo + net, 3)
    hwm = round(corun + max(0.25, (st.ref_hwm_ms - st.ref_corun_ms) * max(0.4, duty_scale)), 3)
    return {
        "exec_source": "public_dataset_twin",
        "board_id": None,
        "board_name": "公开数据集孪生节点",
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
) -> dict[str, Any]:
    """
    跨多板调度执行完整场景 DAG：
    - 若各节点绑定在【不同物理开发板】上，通过 asyncio.gather 真机多板并发执行！
    - 若多个节点复用【同一块物理开发板】，在该板卡队列内自动按拓扑分时串行实测，避免自干扰冲突！
    - 未绑定物理板卡的节点采用公开数据集数字孪生基线，实现混合硬件在环 (Hybrid HIL) 端到端评估。
    """
    rounds = max(2, min(10, int(req.rounds)))
    stage_results: dict[str, dict[str, Any]] = {}

    # 按 board_id 分组：不同 board_id 之间完全并行；同一 board_id 内部顺序分时执行
    by_board: dict[int, list[tuple[int, MultiBoardStageInput]]] = {}
    for idx, st in enumerate(req.stages):
        if st.board_id and st.board_id in boards_by_id:
            by_board.setdefault(st.board_id, []).append((idx, st))
        else:
            stage_results[st.stage_id] = _estimate_stage_from_public_dataset(st)

    async def _run_board_queue(b_id: int, items: list[tuple[int, MultiBoardStageInput]]) -> None:
        b_obj = boards_by_id[b_id]
        for slot_i, st_item in items:
            res = await _measure_stage_on_physical_board(b_obj, st_item, rounds, slot_i)
            stage_results[st_item.stage_id] = res

    if by_board:
        await asyncio.gather(*(_run_board_queue(bid, q) for bid, q in by_board.items()))

    # 计算 DAG 端到端因果链时序 (支持串行 Pipeline 与 Fork-Join 汇聚拓扑)
    link_map: dict[tuple[str, str], MultiBoardLinkInput] = {
        (lk.from_stage, lk.to_stage): lk for lk in req.links
    }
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

    # 找出端到端争用膨胀贡献最大的瓶颈节点
    bottleneck = max(gantt_nodes, key=lambda x: x["net_delay_ms"]) if gantt_nodes else None
    distinct_live_boards = len(by_board)
    total_live_stages = sum(len(v) for v in by_board.values())
    if distinct_live_boards >= 2:
        exec_mode_label = f"多板真机并行实测 ({distinct_live_boards} 块开发板并发)"
    elif distinct_live_boards == 1 and total_live_stages == len(req.stages):
        exec_mode_label = f"单板分时硬件在环实测 ({list(boards_by_id[b].name for b in by_board)[0]})"
    elif distinct_live_boards == 1:
        exec_mode_label = f"混合硬件在环 HIL (实板 + 公开基准孪生)"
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
