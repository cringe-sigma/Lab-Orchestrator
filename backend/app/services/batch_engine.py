"""多核共享存储争用批量矩阵注入、参数扫描生成与板端单次编译无人值守批跑引擎"""
from __future__ import annotations

import asyncio
import json
import math
import shlex
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import async_session_factory
from app.models.audit_log import record_audit_log
from app.models.board import Board, BoardStatus
from app.models.c_program import BatchContentionJob
from app.models.user import User
from app.services.autotune_engine import MODE_TO_ID, PRIM_TO_ID
from app.services.board_discovery import parse_hw_info_json
from app.services.board_manager import board_manager
from app.services.c_library_service import list_all_c_programs
from app.services.code_param_tags import inject_tag_params_into_c_body
from app.services.contention_engine import get_scenario_presets
from app.services.gcc_opt_inspector import gcc_flags_to_pragma_tokens, sanitize_gcc_flags
from app.services.remote_compiler import compile_and_deploy_on_board, probe_board_compiler_and_arch
from app.services.scheduler import utc_now_naive, verify_board_exclusive_access


PRIM_LABELS: dict[str, str] = {
    "cache": "共享缓存写入",
    "memory": "主存连续带宽",
    "row_buffer": "DRAM跨行冲突",
    "tlb": "TLB跨页访问",
    "ss_ptr_chase": "随机指针访存",
    "bus_coherency": "原子锁总线争用",
    "tim_duty_mixer": "占空比混合访存",
    "asm_micro": "缓存行强制刷回",
    "custom_c": "自定义C程序",
}

DEFAULT_STRIDE_BY_PRIM: dict[str, int] = {
    "cache": 64,
    "memory": 64,
    "row_buffer": 8192,
    "tlb": 4096,
    "ss_ptr_chase": 64,
    "bus_coherency": 64,
    "tim_duty_mixer": 64,
    "asm_micro": 64,
}

DEFAULT_MODE_BY_PRIM: dict[str, str] = {
    "cache": "write",
    "memory": "write",
    "row_buffer": "random",
    "tlb": "read_write",
    "ss_ptr_chase": "random",
    "bus_coherency": "read_write",
    "tim_duty_mixer": "write",
    "asm_micro": "write",
}


class BatchSweepRequest(BaseModel):
    sweep_type: Literal[
        "preset_pack",
        "core_scaling",
        "ws_llc_sweep",
        "duty_sweep",
        "stride_sweep",
        "mode_sweep",
        "orthogonal_channels",
    ] = "preset_pack"
    llc_kb: int = Field(default=1024, ge=64, le=65536)
    total_cores: int = Field(default=4, ge=2, le=32)
    base_primitive: str = "cache"  # 单一原语 key，或 core_scaling 下可传 "all_basic"
    active_cores: int = Field(default=3, ge=1, le=7)


class AdhocBoardTarget(BaseModel):
    name: str
    command: str
    working_set_kb: int = Field(default=1024, ge=16, le=65536)


class QueuedInterferenceConfig(BaseModel):
    id: str = ""
    label: str
    source_tag: str = "MANUAL"
    interferers: list[dict[str, Any]] = Field(default_factory=list)


class BatchLaunchRequest(BaseModel):
    name: str = "板端多核争用矩阵批量批跑"
    board_id: int
    program_keys: list[str] = Field(default_factory=list)
    adhoc_targets: list[AdhocBoardTarget] = Field(default_factory=list)
    configs: list[QueuedInterferenceConfig] = Field(default_factory=list)
    rounds_per_pair: int = Field(default=6, ge=2, le=20)
    cooldown_ms: int = Field(default=200, ge=0, le=5000)
    stop_on_error: bool = False
    program_tag_overrides: dict[str, dict[str, Any]] = Field(default_factory=dict)


def _mk_core_spec(
    core_id: int,
    enabled: bool,
    primitive: str = "cache",
    ws_kb: int = 1024,
    stride_bytes: int | None = None,
    access_mode: str | None = None,
    duty_pct: int = 100,
    custom_c_code: str = "",
) -> dict[str, Any]:
    st = stride_bytes if stride_bytes is not None else DEFAULT_STRIDE_BY_PRIM.get(primitive, 64)
    md = access_mode if access_mode is not None else DEFAULT_MODE_BY_PRIM.get(primitive, "write")
    return {
        "core_id": core_id,
        "enabled": bool(enabled),
        "primitive": primitive,
        "working_set_kb": max(16, int(ws_kb)),
        "stride_bytes": max(8, int(st)),
        "access_mode": md,
        "duty_pct": max(10, min(100, int(duty_pct))),
        "custom_c_code": custom_c_code,
    }


def _build_homogeneous_cores(
    bg_cores: int,
    active_n: int,
    primitive: str,
    ws_kb: int,
    stride_bytes: int | None = None,
    access_mode: str | None = None,
    duty_pct: int = 100,
) -> list[dict[str, Any]]:
    act = max(1, min(bg_cores, active_n))
    return [
        _mk_core_spec(
            cid,
            cid <= act,
            primitive=primitive,
            ws_kb=ws_kb,
            stride_bytes=stride_bytes,
            access_mode=access_mode,
            duty_pct=duty_pct,
        )
        for cid in range(1, bg_cores + 1)
    ]


def summarize_batch_config_cores(cores: list[dict[str, Any]]) -> str:
    active = [c for c in cores if c.get("enabled")]
    if not active:
        return "0C (无后台干扰)"
    parts = []
    for c in active:
        p = c.get("primitive", "cache")
        ws = c.get("working_set_kb", 1024)
        st = c.get("stride_bytes", 64)
        duty = int(c.get("duty_pct", 100) or 100)
        d_str = f"@{duty}%" if duty < 100 else ""
        parts.append(f"C{c.get('core_id')}:{p}({ws}K/{st}B{d_str})")
    return f"{len(active)}C · " + " + ".join(parts)


def generate_sweep_configs(req: BatchSweepRequest) -> list[dict[str, Any]]:
    """按板卡 C_LLC 与后台核数一键生成结构化参数扫描或正交耦合批量干扰队列"""
    llc = max(128, int(req.llc_kb))
    bg_cores = max(1, min(7, int(req.total_cores) - 1))
    act = max(1, min(bg_cores, int(req.active_cores)))
    prim = req.base_primitive if req.base_primitive in PRIM_LABELS else "cache"
    prim_cn = PRIM_LABELS.get(prim, prim)

    default_ws = llc * 2 if prim in ("memory", "row_buffer", "tlb") else llc
    out: list[dict[str, Any]] = []

    if req.sweep_type == "preset_pack":
        for idx, p in enumerate(get_scenario_presets(llc_kb=llc, total_cores=req.total_cores), start=1):
            cores = [
                _mk_core_spec(
                    int(ic.get("core_id", i + 1)),
                    bool(ic.get("enabled", False)),
                    primitive=str(ic.get("primitive", "cache")),
                    ws_kb=int(ic.get("working_set_kb", llc)),
                    stride_bytes=int(ic.get("stride_bytes", 64)),
                    access_mode=str(ic.get("access_mode", "write")),
                    duty_pct=int(ic.get("duty_pct", 100) or 100),
                    custom_c_code=str(ic.get("custom_c_code", "")),
                )
                for i, ic in enumerate(p["interferers"])
            ]
            out.append(
                {
                    "id": f"preset_{p['key']}_{idx}",
                    "label": p["name"],
                    "source_tag": "PRESET",
                    "summary": summarize_batch_config_cores(cores),
                    "interferers": cores,
                }
            )
        return out

    if req.sweep_type == "core_scaling":
        prims_to_scan = (
            ["cache", "memory", "row_buffer", "tlb"]
            if req.base_primitive == "all_basic"
            else [prim]
        )
        for pr in prims_to_scan:
            ws = llc * 2 if pr in ("memory", "row_buffer", "tlb") else llc
            pr_cn = PRIM_LABELS.get(pr, pr)
            for n_c in range(1, bg_cores + 1):
                cores = _build_homogeneous_cores(bg_cores, n_c, pr, ws)
                out.append(
                    {
                        "id": f"cores_{pr}_{n_c}c",
                        "label": f"核数梯度 {n_c}C · {pr_cn} ({ws}KiB)",
                        "source_tag": "SWEEP-CORES",
                        "summary": summarize_batch_config_cores(cores),
                        "interferers": cores,
                    }
                )
        return out

    if req.sweep_type == "ws_llc_sweep":
        mults = [
            (0.25, max(32, llc // 4), "0.25×C_LLC 缓存内"),
            (0.5, max(64, llc // 2), "0.50×C_LLC 半缓存"),
            (1.0, llc, "1.00×C_LLC 满缓存边界"),
            (2.0, llc * 2, "2.00×C_LLC 跨缓存溢出"),
            (4.0, min(16384, llc * 4), "4.00×C_LLC 主存流饱和"),
        ]
        for mult_val, ws_kb, tag_desc in mults:
            cores = _build_homogeneous_cores(bg_cores, act, prim, ws_kb)
            out.append(
                {
                    "id": f"ws_{prim}_{act}c_{ws_kb}k",
                    "label": f"工作集扫描 {ws_kb}KiB ({tag_desc}) · {act}C {prim_cn}",
                    "source_tag": "SWEEP-LLC",
                    "summary": summarize_batch_config_cores(cores),
                    "interferers": cores,
                }
            )
        return out

    if req.sweep_type == "duty_sweep":
        for duty in (25, 50, 75, 100):
            cores = _build_homogeneous_cores(
                bg_cores, act, prim, default_ws, duty_pct=duty
            )
            out.append(
                {
                    "id": f"duty_{prim}_{act}c_{duty}pct",
                    "label": f"占空比步进 {duty}% · {act}C {prim_cn} ({default_ws}KiB)",
                    "source_tag": "SWEEP-DUTY",
                    "summary": summarize_batch_config_cores(cores),
                    "interferers": cores,
                }
            )
        return out

    if req.sweep_type == "stride_sweep":
        stride_map: dict[str, list[tuple[int, str]]] = {
            "memory": [
                (64, "64B ★推荐 连续突发流"),
                (128, "128B 双缓存行步进"),
                (256, "256B 四缓存行步进"),
                (512, "512B 八缓存行步进"),
            ],
            "row_buffer": [
                (4096, "4KiB 单页边界"),
                (8192, "8KiB ★推荐 同Bank跨行"),
                (16384, "16KiB 同Bank双倍行距"),
                (32768, "32KiB 跨存储体边界"),
            ],
            "tlb": [
                (4096, "4KiB ★推荐 逐物理页触达"),
                (8192, "8KiB 隔页跳跃"),
                (12288, "12KiB 跨三页"),
                (16384, "16KiB 跨四页粒度"),
            ],
            "ss_ptr_chase": [
                (64, "64B ★固定 单环缓存行槽位"),
            ],
            "bus_coherency": [
                (64, "64B ★推荐 逐行伴随扫掠"),
                (128, "128B 双行扫掠"),
                (256, "256B 四行扫掠"),
                (512, "512B 八行扫掠"),
                (1024, "1KiB 稀疏扫掠"),
            ],
        }
        strides = stride_map.get(
            prim,
            [
                (64, "64B ★推荐 缓存行连续"),
                (128, "128B 双缓存行"),
                (256, "256B 防相邻行预取"),
                (1024, "1KiB 跨16行"),
                (4096, "4KiB 同Set组冲突/跨页"),
            ],
        )
        ws_for_stride = max(default_ws, llc * 2 if prim in ("memory", "row_buffer", "tlb") else llc)
        for st_b, st_desc in strides:
            cores = _build_homogeneous_cores(
                bg_cores, act, prim, ws_for_stride, stride_bytes=st_b
            )
            out.append(
                {
                    "id": f"stride_{prim}_{act}c_{st_b}b",
                    "label": f"步长扫描 {st_desc} · {act}C {prim_cn}",
                    "source_tag": "SWEEP-STRIDE",
                    "summary": summarize_batch_config_cores(cores),
                    "interferers": cores,
                }
            )
        return out

    if req.sweep_type == "mode_sweep":
        mode_map: dict[str, list[tuple[str, str]]] = {
            "row_buffer": [("random", "随机跨行 ★推荐"), ("write", "顺序跨行写入")],
            "tlb": [("read_write", "跨页读改写 ★推荐"), ("write", "跨页写入"), ("read", "跨页只读")],
            "bus_coherency": [("read_write", "原子读改写 ★固定")],
            "tim_duty_mixer": [("write", "混合写入 ★推荐"), ("read_write", "混合读改写")],
        }
        modes = mode_map.get(
            prim,
            [
                ("write", "连续写入 ★推荐"),
                ("read_write", "读改写混合"),
                ("read", "顺序只读"),
                ("random", "伪随机访存"),
            ],
        )
        for md_key, md_desc in modes:
            cores = _build_homogeneous_cores(
                bg_cores, act, prim, default_ws, access_mode=md_key
            )
            out.append(
                {
                    "id": f"mode_{prim}_{act}c_{md_key}",
                    "label": f"模式对比 {md_desc} · {act}C {prim_cn}",
                    "source_tag": "SWEEP-MODE",
                    "summary": summarize_batch_config_cores(cores),
                    "interferers": cores,
                }
            )
        return out

    # orthogonal_channels: 4 类单通道 (1C 与满核) + 2 组异构多通道正交耦合
    for pr in ("cache", "memory", "row_buffer", "tlb"):
        ws = llc * 2 if pr in ("memory", "row_buffer", "tlb") else llc
        pr_cn = PRIM_LABELS[pr]
        c1 = _build_homogeneous_cores(bg_cores, 1, pr, ws)
        out.append(
            {
                "id": f"orth_{pr}_1c",
                "label": f"单通道隔离 1C · {pr_cn} ({ws}KiB)",
                "source_tag": "ORTHOGONAL",
                "summary": summarize_batch_config_cores(c1),
                "interferers": c1,
            }
        )
        if bg_cores >= 2:
            cn = _build_homogeneous_cores(bg_cores, bg_cores, pr, ws)
            out.append(
                {
                    "id": f"orth_{pr}_{bg_cores}c",
                    "label": f"单通道满载 {bg_cores}C · {pr_cn} ({ws}KiB)",
                    "source_tag": "ORTHOGONAL",
                    "summary": summarize_batch_config_cores(cn),
                    "interferers": cn,
                }
            )

    if bg_cores >= 2:
        dual = [
            _mk_core_spec(1, True, "cache", llc, 64, "write"),
            _mk_core_spec(2, True, "row_buffer", llc * 2, 8192, "random"),
        ] + [_mk_core_spec(cid, False, "cache", llc) for cid in range(3, bg_cores + 1)]
        out.append(
            {
                "id": "orth_dual_cache_row",
                "label": "双通道异构组合 2核 · 共享缓存写入 + DRAM跨行冲突",
                "source_tag": "ORTHOGONAL",
                "summary": summarize_batch_config_cores(dual),
                "interferers": dual,
            }
        )

    if bg_cores >= 3:
        triad = [
            _mk_core_spec(1, True, "cache", llc, 64, "write"),
            _mk_core_spec(2, True, "row_buffer", llc * 2, 8192, "random"),
            _mk_core_spec(3, True, "tlb", llc * 2, 4096, "read_write"),
        ] + [_mk_core_spec(cid, False, "cache", llc) for cid in range(4, bg_cores + 1)]
        out.append(
            {
                "id": "orth_triad_cache_row_tlb",
                "label": "三通道异构组合 3核 · 缓存写入 + DRAM跨行 + TLB跨页",
                "source_tag": "ORTHOGONAL",
                "summary": summarize_batch_config_cores(triad),
                "interferers": triad,
            }
        )
    return out


# ================================================================
#  单次编译 /dev/shm 参数化 C11 批量矩阵测时引擎（含 HWM/P95/Duty/CustomC）
# ================================================================


def _build_batch_runner_c(
    programs: list[dict[str, Any]],
    work_dir: str,
    max_bg_cores: int,
    custom_interferer_snippets: list[str],
) -> str:
    """将 M 款受测程序、7 类标准原语及任意自定义 C 干扰函数合并为单一 C11 批量同步测时二进制"""
    prog_funcs: list[str] = []
    prog_cases: list[str] = []
    prog_ws_init: list[str] = []

    for idx, p in enumerate(programs):
        stype = p.get("source_type", "c_snippet")
        ws_kb = max(64, min(32768, int(p.get("working_set_kb") or 1024)))
        iters = max(1, min(100, int(p.get("default_iters") or 4)))

        if stype in ("c_snippet", "builtin") and p.get("c_code"):
            injected_c = inject_tag_params_into_c_body(p["c_code"], p.get("tag_overrides"))
            p_opt = sanitize_gcc_flags(p.get("compile_flags") or "-O2", "-O2")
            p_prag = gcc_flags_to_pragma_tokens(p_opt)
            prog_funcs.append(
                f"""
/* Batch Prog #{idx} ({p.get('name', idx)}): 独立优化域 gcc {p_opt} */
#pragma GCC push_options
#pragma GCC optimize({p_prag})
static __attribute__((noinline)) uint64_t run_batch_prog_{idx}(uint8_t *vbuf, size_t vlen) {{
    uint64_t checksum = 0;
    for (int iter = 0; iter < {iters}; ++iter) {{
        int rep = iter; (void)rep;
        {injected_c}
    }}
    return checksum;
}}
#pragma GCC pop_options"""
            )
        elif stype == "full_c_file":
            bin_cmd = f"taskset -c 0 {shlex.quote(work_dir + f'/ext_prog_{idx}')} {p.get('run_args', '')}".strip()
            prog_funcs.append(
                f"""
static uint64_t run_batch_prog_{idx}(uint8_t *vbuf, size_t vlen) {{
    (void)vbuf; (void)vlen;
    int rc = system({json.dumps(bin_cmd)});
    return (uint64_t)(rc == 0 ? 1 : rc);
}}"""
            )
        else:
            raw_cmd = (f"{p.get('board_path', '')} {p.get('run_args', '')}").strip()
            bin_cmd = raw_cmd if raw_cmd.startswith("taskset") else f"taskset -c 0 {raw_cmd}"
            prog_funcs.append(
                f"""
static uint64_t run_batch_prog_{idx}(uint8_t *vbuf, size_t vlen) {{
    (void)vbuf; (void)vlen;
    int rc = system({json.dumps(bin_cmd)});
    return (uint64_t)(rc == 0 ? 1 : rc);
}}"""
            )

        prog_cases.append(f"        case {idx}: return run_batch_prog_{idx}(vbuf, vlen);")
        prog_ws_init.append(f"    prog_ws_kb[{idx}] = {ws_kb};")

    custom_if_cases: list[str] = []
    for c_idx, snippet in enumerate(custom_interferer_snippets):
        prim_code = 100 + c_idx
        custom_if_cases.append(
            f"""
    if (prim == {prim_code}) {{
        uint64_t sink = 0;
        while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
            {snippet}
            duty_pace_pause(duty);
        }}
        g_prevent_opt += sink;
        return;
    }}"""
        )

    max_victim_kb = max([max(64, int(p.get("working_set_kb") or 1024)) for p in programs] + [1024])
    num_progs = len(programs)

    return f"""/*
 * Lab-Orchestrator Unattended Batch Matrix Contention Evaluator (C11)
 * 单次编译支持 M 款受测程序 × N 组逐核参数与自定义 C 干扰，输出 Mean / P50 / P95 / HWM 与温度
 */
#define _GNU_SOURCE
#include <math.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define MAX_BG_CORES {max_bg_cores}
#define NUM_PROGS {num_progs}
#define MAX_ROUNDS 32
#define MAX_WORKER_BUF_BYTES (16ULL * 1024ULL * 1024ULL)

static volatile uint64_t g_prevent_opt = 0;
static volatile uint64_t g_shared_coherency[512] __attribute__((aligned(64)));
static volatile int g_phase = 0; /* 0: sleep, 1: idle_bg, 2: corun, -1: exit */
static volatile int g_ready = 0;
static volatile int g_active_corun = 0;

typedef struct {{
    int core_id;
    volatile int enabled;
    volatile int prim_id;
    volatile size_t ws_bytes;
    volatile size_t stride;
    volatile int mode_id;
    volatile int duty_pct;
    uint8_t *buf;
    pthread_t tid;
}} dyn_worker_t;

static dyn_worker_t g_workers[MAX_BG_CORES];

static void pin_thread(int core_id) {{
    long nprocs = sysconf(_SC_NPROCESSORS_ONLN);
    if (nprocs > 0 && core_id >= nprocs) core_id = (int)(core_id % nprocs);
    cpu_set_t mask;
    CPU_ZERO(&mask);
    CPU_SET(core_id, &mask);
    pthread_setaffinity_np(pthread_self(), sizeof(mask), &mask);
}}

static double now_ms(void) {{
    struct timespec ts;
#ifdef CLOCK_THREAD_CPUTIME_ID
    if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts) == 0) {{
        return (double)ts.tv_sec * 1000.0 + (double)ts.tv_nsec / 1000000.0;
    }}
#endif
    clock_gettime(CLOCK_MONOTONIC_RAW, &ts);
    return (double)ts.tv_sec * 1000.0 + (double)ts.tv_nsec / 1000000.0;
}}

static double read_temp_c(void) {{
    FILE *fp = fopen("/sys/class/thermal/thermal_zone0/temp", "r");
    if (!fp) return -1.0;
    long raw = 0;
    if (fscanf(fp, "%ld", &raw) != 1) {{ fclose(fp); return -1.0; }}
    fclose(fp);
    return (double)raw / 1000.0;
}}

static inline void duty_pace_pause(int duty_pct) {{
    if (duty_pct >= 100) return;
    if (duty_pct < 10) duty_pct = 10;
    int pause_spins = ((100 - duty_pct) * 2600) / duty_pct;
    for (volatile int p = 0; p < pause_spins; ++p) {{
        __asm__ volatile("" ::: "memory");
    }}
}}

static int cmp_dbl(const void *a, const void *b) {{
    double da = *(const double *)a;
    double db = *(const double *)b;
    return (da > db) - (da < db);
}}

static void exec_dynamic_primitive(dyn_worker_t *w) {{
    uint8_t *buf = w->buf;
    size_t len = w->ws_bytes;
    if (len > MAX_WORKER_BUF_BYTES) len = MAX_WORKER_BUF_BYTES;
    if (len < 16384) len = 16384;
    size_t stride = w->stride >= 8 ? w->stride : 64;
    int prim = w->prim_id;
    int mode = w->mode_id;
    int duty = w->duty_pct;

{"".join(custom_if_cases)}

    if (prim == 4) {{ /* ss_ptr_chase: Sattolo single-cycle anti-prefetcher ring */
        size_t n_lines = len / 64;
        if (n_lines < 16) n_lines = 16;
        uint32_t *ring = (uint32_t *)buf;
        uint32_t *perm = (uint32_t *)malloc(n_lines * sizeof(uint32_t));
        if (perm) {{
            for (size_t i = 0; i < n_lines; ++i) perm[i] = (uint32_t)i;
            uint32_t seed = 0x6C078965u ^ ((uint32_t)w->core_id * 2654435761u);
            for (size_t i = n_lines - 1; i > 0; --i) {{
                seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5;
                size_t j = (size_t)(seed % i);
                uint32_t tmp = perm[i]; perm[i] = perm[j]; perm[j] = tmp;
            }}
            for (size_t i = 0; i + 1 < n_lines; ++i) ring[(size_t)perm[i] * 16ULL] = perm[i + 1];
            ring[(size_t)perm[n_lines - 1] * 16ULL] = perm[0];
            free(perm);
        }} else {{
            for (size_t i = 0; i < n_lines; ++i) ring[i * 16ULL] = (uint32_t)((i + 1ULL) % n_lines);
        }}
        uint32_t cur = 0;
        uint64_t acc = 0;
        while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
            for (size_t s = 0; s < 2048; ++s) {{
                cur = ring[(size_t)cur * 16ULL];
                if (mode != 1) ring[(size_t)cur * 16ULL + 1ULL] += 1u;
                acc += cur;
            }}
            duty_pace_pause(duty);
        }}
        g_prevent_opt += acc;
        return;
    }}

    if (prim == 5) {{ /* bus_coherency */
        uint64_t acc = 0;
        size_t off = 0;
        while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
            for (size_t s = 0; s < 512; ++s) {{
                size_t cl = (s + (size_t)w->core_id) & 63;
                acc += __atomic_fetch_add(&g_shared_coherency[cl * 8], 1ULL, __ATOMIC_ACQ_REL);
                off = (off + stride) % len;
                buf[off] ^= (uint8_t)acc;
            }}
            duty_pace_pause(duty);
        }}
        g_prevent_opt += acc;
        return;
    }}

    if (prim == 6) {{ /* tim_duty_mixer */
        size_t half = len / 2;
        uint8_t *ba = buf;
        uint8_t *bb = buf + half;
        uint32_t rng = 0x85EBCA6Bu ^ (uint32_t)(w->core_id * 2246822519u);
        uint64_t acc = 0;
        int eff_duty = duty < 100 ? duty : 75;
        while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
            for (int b = 0; b < 1600; ++b) {{
                rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
                size_t ro = ((size_t)rng % (half / 64)) * 64;
                uint8_t t = ba[ro]; ba[ro] = (uint8_t)(bb[ro] + 1u); bb[ro] = t;
                size_t po = ((size_t)(b * 4096)) % len;
                buf[po] ^= 0x3Cu;
                acc += t + buf[po];
            }}
            duty_pace_pause(eff_duty);
        }}
        g_prevent_opt += acc;
        return;
    }}

    if (prim == 7) {{ /* asm_micro: 4-mode ARMv8-A / x86-64 microarchitectural direct stressor */
        uint64_t acc = 0;
        size_t step_b = stride >= 64 ? stride : 64;
        while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
            for (size_t off = 0; off + 64 <= len; off += step_b) {{
                uint8_t *ptr = buf + off;
#if defined(__aarch64__)
                if (mode == 3) {{
                    uint64_t tv = 0; uint32_t ok = 0;
                    __asm__ volatile("1:\\n\\tldaxr %0, [%2]\\n\\tadd %0, %0, #1\\n\\tstlxr %w1, %0, [%2]\\n\\tcbnz %w1, 1b" : "=&r"(tv), "=&r"(ok) : "r"(&g_shared_coherency[(off >> 6) & 63]) : "memory");
                    acc += tv;
                }} else if (mode == 1) {{
                    uint64_t ldv = 0;
                    __asm__ volatile("ldr %0, [%1]\\n\\tdsb ishld" : "=r"(ldv) : "r"(ptr) : "memory");
                    acc += ldv;
                }} else if (mode == 2) {{
                    uint64_t v0 = acc + off + 1ULL, v1 = acc ^ 0x5A5A5A5AULL;
                    __asm__ volatile("stnp %0, %1, [%2]\\n\\tdc civac, %2\\n\\tdsb ish" :: "r"(v0), "r"(v1), "r"(ptr) : "memory");
                    acc += 1ULL;
                }} else {{
                    uint64_t wv = acc + 1ULL;
                    __asm__ volatile("str %0, [%1]\\n\\tdc civac, %1\\n\\tdsb ish" :: "r"(wv), "r"(ptr) : "memory");
                    acc = wv;
                }}
#elif defined(__x86_64__)
                uint64_t xv = 1ULL;
                __asm__ volatile("lock xaddq %0, (%1)\\n\\tclflush (%1)\\n\\tmfence" : "+r"(xv) : "r"(ptr) : "memory");
                acc += xv;
#else
                __atomic_fetch_add((uint64_t *)ptr, 1ULL, __ATOMIC_SEQ_CST);
                acc += ptr[0];
#endif
            }}
            duty_pace_pause(duty);
        }}
        g_prevent_opt += acc;
        return;
    }}

    if (prim == 3 && stride < 4096) stride = 4096; /* TLB */

    if (prim == 2) {{ /* dual-array row_buffer */
        size_t row_step = stride >= 4096 ? stride : 8192;
        size_t half = len / 2;
        if (half < row_step * 2) half = len;
        uint8_t *arr_a = buf;
        uint8_t *arr_b = buf + (len - half);
        size_t slots = half / row_step;
        if (slots < 1) slots = 1;
        uint32_t rng = 0x9E3779B9u ^ (uint32_t)(w->core_id * 2654435761u);
        uint64_t acc = 0;
        while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
            if (mode == 2) {{
                for (size_t s = 0; s < 1536; ++s) {{
                    rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
                    size_t idx = ((size_t)(rng % slots)) * row_step;
                    if (idx >= half) idx = 0;
                    uint8_t tmp = arr_a[idx]; arr_a[idx] = (uint8_t)(arr_b[idx] + 1u); arr_b[idx] = tmp;
                    acc += arr_a[idx];
                }}
            }} else {{
                for (size_t idx = 0; idx < half; idx += row_step) {{
                    uint8_t tmp = arr_a[idx]; arr_a[idx] = (uint8_t)(arr_b[idx] + 1u); arr_b[idx] = tmp;
                    acc += tmp;
                }}
            }}
            duty_pace_pause(duty);
        }}
        g_prevent_opt += acc;
        return;
    }}

    if (mode == 2) {{
        size_t slots = len / stride;
        if (slots < 1) slots = 1;
        uint32_t rng = 0x9E3779B9u ^ (uint32_t)(w->core_id * 2654435761u);
        uint64_t acc = 0;
        while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
            for (size_t s = 0; s < 1536; ++s) {{
                rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
                size_t idx = ((size_t)(rng % slots)) * stride;
                if (idx >= len) idx = 0;
                buf[idx] = (uint8_t)(buf[idx] + 1u);
                acc += buf[idx];
            }}
            duty_pace_pause(duty);
        }}
        g_prevent_opt += acc;
        return;
    }}

    if (mode == 1) {{
        uint64_t acc = 0;
        while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
            for (size_t i = 0; i < len; i += stride) acc += buf[i];
            duty_pace_pause(duty);
        }}
        g_prevent_opt += acc;
        return;
    }}

    if (mode == 3) {{
        uint64_t acc = 0;
        while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
            for (size_t i = 0; i < len; i += stride) {{
                uint8_t v = (uint8_t)(buf[i] ^ 0x5Au);
                buf[i] = v;
                acc += v;
            }}
            duty_pace_pause(duty);
        }}
        g_prevent_opt += acc;
        return;
    }}

    uint8_t tick = 1;
    while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
        for (size_t i = 0; i < len; i += stride) buf[i] = (uint8_t)(buf[i] + tick);
        tick++;
        duty_pace_pause(duty);
    }}
    g_prevent_opt += tick;
}}

static void *dyn_worker_loop(void *arg) {{
    dyn_worker_t *w = (dyn_worker_t *)arg;
    pin_thread(w->core_id);
    __atomic_fetch_add(&g_ready, 1, __ATOMIC_SEQ_CST);

    while (1) {{
        int ph = __atomic_load_n(&g_phase, __ATOMIC_SEQ_CST);
        if (ph == -1) break;
        if (ph == 0 || !w->enabled) {{
            struct timespec ts = {{0, 800000}};
            nanosleep(&ts, NULL);
            continue;
        }}
        if (ph == 1) {{
            struct timespec ts = {{0, 500000}};
            nanosleep(&ts, NULL);
            continue;
        }}
        if (ph == 2) {{
            __atomic_fetch_add(&g_active_corun, 1, __ATOMIC_SEQ_CST);
            exec_dynamic_primitive(w);
            __atomic_fetch_sub(&g_active_corun, 1, __ATOMIC_SEQ_CST);
        }}
    }}
    return NULL;
}}

{"".join(prog_funcs)}

static uint64_t dispatch_prog(int pidx, uint8_t *vbuf, size_t vlen) {{
    switch (pidx) {{
{chr(10).join(prog_cases)}
        default: return 0;
    }}
}}

static void drain_workers(void) {{
    __atomic_store_n(&g_phase, 0, __ATOMIC_SEQ_CST);
    while (__atomic_load_n(&g_active_corun, __ATOMIC_SEQ_CST) > 0) {{
        struct timespec ts = {{0, 400000}};
        nanosleep(&ts, NULL);
    }}
}}

static double calc_full_mean(const double *sorted, int n) {{
    if (n <= 0) return 0.0;
    double s = 0.0;
    for (int i = 0; i < n; ++i) s += sorted[i];
    return s / (double)n;
}}

static double calc_full_std(const double *sorted, int n, double mean_v) {{
    if (n <= 1) return 0.0;
    double var_sum = 0.0;
    for (int i = 0; i < n; ++i) {{
        double d = sorted[i] - mean_v;
        var_sum += d * d;
    }}
    return sqrt(var_sum / (double)(n - 1));
}}

static double calc_percentile(const double *sorted, int n, double q) {{
    if (n <= 0) return 0.0;
    if (n == 1) return sorted[0];
    double pos = q * (double)(n - 1);
    int lo = (int)pos;
    int hi = lo + 1 < n ? lo + 1 : lo;
    double frac = pos - (double)lo;
    return sorted[lo] * (1.0 - frac) + sorted[hi] * frac;
}}

int main(int argc, char **argv) {{
    if (argc < 3) {{
        fprintf(stderr, "Usage: batch_runner <--solo|--eval> <rounds> [core_spec]\\n");
        return 1;
    }}
    pin_thread(0);

    size_t prog_ws_kb[NUM_PROGS];
{chr(10).join(prog_ws_init)}

    size_t max_vlen = (size_t){max_victim_kb} * 1024ULL;
    uint8_t *vbuf = (uint8_t *)aligned_alloc(4096, ((max_vlen + 4095ULL) / 4096ULL) * 4096ULL);
    if (!vbuf) return 2;
    memset(vbuf, 0x3B, max_vlen);

    for (int i = 0; i < MAX_BG_CORES; ++i) {{
        g_workers[i].core_id = i + 1;
        g_workers[i].enabled = 0;
        g_workers[i].ws_bytes = 1024 * 1024ULL;
        g_workers[i].stride = 64;
        g_workers[i].duty_pct = 100;
        g_workers[i].buf = (uint8_t *)aligned_alloc(4096, MAX_WORKER_BUF_BYTES);
        if (!g_workers[i].buf) return 2;
        for (size_t off = 0; off < MAX_WORKER_BUF_BYTES; off += 4096) g_workers[i].buf[off] = (uint8_t)i;
        pthread_create(&g_workers[i].tid, NULL, dyn_worker_loop, &g_workers[i]);
    }}
    while (__atomic_load_n(&g_ready, __ATOMIC_SEQ_CST) < MAX_BG_CORES) {{
        struct timespec ts = {{0, 500000}};
        nanosleep(&ts, NULL);
    }}

    int rounds = atoi(argv[2]);
    if (rounds < 2) rounds = 2;
    if (rounds > MAX_ROUNDS) rounds = MAX_ROUNDS;

    if (strcmp(argv[1], "--solo") == 0) {{
        for (int p = 0; p < NUM_PROGS; ++p) {{
            size_t plen = prog_ws_kb[p] * 1024ULL;
            g_prevent_opt += dispatch_prog(p, vbuf, plen);
            double s_arr[MAX_ROUNDS], ibg_arr[MAX_ROUNDS];
            for (int r = 0; r < rounds; ++r) {{
                drain_workers();
                struct timespec st = {{0, 4000000}};
                nanosleep(&st, NULL);
                double t0 = now_ms();
                g_prevent_opt += dispatch_prog(p, vbuf, plen);
                double s_ms = now_ms() - t0;

                for (int i = 0; i < MAX_BG_CORES; ++i) g_workers[i].enabled = 1;
                __atomic_store_n(&g_phase, 1, __ATOMIC_SEQ_CST);
                nanosleep(&st, NULL);
                double t1 = now_ms();
                g_prevent_opt += dispatch_prog(p, vbuf, plen);
                double ibg_ms = now_ms() - t1;
                drain_workers();

                s_arr[r] = s_ms;
                ibg_arr[r] = ibg_ms;
            }}
            qsort(s_arr, rounds, sizeof(double), cmp_dbl);
            qsort(ibg_arr, rounds, sizeof(double), cmp_dbl);
            double s_mean = calc_full_mean(s_arr, rounds);
            double ibg_mean = calc_full_mean(ibg_arr, rounds);
            double ovh_mean = ibg_mean > s_mean ? (ibg_mean - s_mean) : 0.0;
            printf("__BATCH_SOLO__ {{\\"prog_idx\\":%d,\\"solo_ms\\":%.4f,\\"solo_p95_ms\\":%.4f,\\"overhead_ms\\":%.4f,\\"temp_c\\":%.1f}}\\n",
                   p, s_mean, calc_percentile(s_arr, rounds, 0.95),
                   ovh_mean, read_temp_c());
            fflush(stdout);
        }}
    }} else if (strcmp(argv[1], "--eval") == 0 && argc >= 4) {{
        drain_workers();
        for (int i = 0; i < MAX_BG_CORES; ++i) g_workers[i].enabled = 0;

        char *cand_copy = strdup(argv[3]);
        char *save_ptr = NULL;
        char *tok = strtok_r(cand_copy, "|", &save_ptr);
        int slot = 0;
        while (tok && slot < MAX_BG_CORES) {{
            int en = 0, pr = 0, md = 0, duty = 100;
            unsigned long wsk = 1024, st_b = 64;
            int parsed = sscanf(tok, "%d,%d,%lu,%lu,%d,%d", &en, &pr, &wsk, &st_b, &md, &duty);
            if (parsed >= 5) {{
                g_workers[slot].enabled = en;
                g_workers[slot].prim_id = pr;
                g_workers[slot].ws_bytes = (size_t)wsk * 1024ULL;
                g_workers[slot].stride = (size_t)st_b;
                g_workers[slot].mode_id = md;
                g_workers[slot].duty_pct = (parsed >= 6) ? duty : 100;
            }}
            slot++;
            tok = strtok_r(NULL, "|", &save_ptr);
        }}
        free(cand_copy);

        for (int p = 0; p < NUM_PROGS; ++p) {{
            size_t plen = prog_ws_kb[p] * 1024ULL;
            double c_arr[MAX_ROUNDS];
            char samples_json[1024];
            size_t sj_len = 0;
            samples_json[sj_len++] = '[';
            for (int r = 0; r < rounds; ++r) {{
                __atomic_store_n(&g_phase, 2, __ATOMIC_SEQ_CST);
                struct timespec wu = {{0, 5000000}};
                nanosleep(&wu, NULL);
                double t0 = now_ms();
                g_prevent_opt += dispatch_prog(p, vbuf, plen);
                c_arr[r] = now_ms() - t0;
                drain_workers();
                if (sj_len + 24 < sizeof(samples_json)) {{
                    sj_len += (size_t)snprintf(samples_json + sj_len, sizeof(samples_json) - sj_len, "%s%.4f", (r == 0 ? "" : ","), c_arr[r]);
                }}
            }}
            samples_json[sj_len++] = ']';
            samples_json[sj_len] = '\0';
            qsort(c_arr, rounds, sizeof(double), cmp_dbl);
            double mean_v = calc_full_mean(c_arr, rounds);
            double std_v = calc_full_std(c_arr, rounds, mean_v);
            double cv_v = mean_v > 0.001 ? (std_v / mean_v) * 100.0 : 0.0;
            /* 全样本统计：同时输出逐轮原始序列 samples_ms、全样本均值、分位数与最坏高水位上界 (HWM) */
            printf("__BATCH_EVAL__ {{\\"prog_idx\\":%d,\\"mean_ms\\":%.4f,\\"min_ms\\":%.4f,\\"p50_ms\\":%.4f,\\"p95_ms\\":%.4f,\\"hwm_ms\\":%.4f,\\"cv_pct\\":%.2f,\\"temp_c\\":%.1f,\\"samples_ms\\":%s}}\\n",
                   p, mean_v, c_arr[0], calc_percentile(c_arr, rounds, 0.50),
                   calc_percentile(c_arr, rounds, 0.95), c_arr[rounds - 1], cv_v, read_temp_c(), samples_json);
            fflush(stdout);
        }}
    }}

    __atomic_store_n(&g_phase, -1, __ATOMIC_SEQ_CST);
    for (int i = 0; i < MAX_BG_CORES; ++i) {{
        pthread_join(g_workers[i].tid, NULL);
        free(g_workers[i].buf);
    }}
    free(vbuf);
    return 0;
}}
"""


def _encode_batch_cli_spec(
    cores: list[dict[str, Any]],
    max_bg_cores: int,
    custom_snippet_to_id: dict[str, int],
) -> str:
    by_id = {int(c.get("core_id", i + 1)): c for i, c in enumerate(cores)}
    segs: list[str] = []
    for cid in range(1, max_bg_cores + 1):
        c = by_id.get(cid)
        if not c or not c.get("enabled"):
            segs.append("0,0,512,64,0,100")
            continue
        prim_key = str(c.get("primitive", "cache"))
        if prim_key == "custom_c":
            raw_code = str(c.get("custom_c_code") or "").strip()
            code = inject_tag_params_into_c_body(raw_code, c.get("tag_params"))
            pr = custom_snippet_to_id.get(code, 0)
        else:
            pr = PRIM_TO_ID.get(prim_key, 0)
        wsk = max(16, min(16384, int(c.get("working_set_kb") or 1024)))
        stb = max(8, int(c.get("stride_bytes") or 64))
        md = MODE_TO_ID.get(str(c.get("access_mode") or "write"), 0)
        duty = max(10, min(100, int(c.get("duty_pct") or 100)))
        segs.append(f"1,{pr},{wsk},{stb},{md},{duty}")
    return "|".join(segs)


# ================================================================
#  批量批跑后台任务状态管理与执行协程
# ================================================================

_active_batch_tasks: dict[int, asyncio.Task] = {}


def is_batch_job_running(job_id: int) -> bool:
    t = _active_batch_tasks.get(job_id)
    return t is not None and not t.done()


async def stop_batch_job(job_id: int) -> bool:
    t = _active_batch_tasks.get(job_id)
    if t is None or t.done():
        return False
    t.cancel()
    try:
        await asyncio.wait_for(asyncio.shield(t), timeout=4.0)
    except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
        pass
    return True


async def start_batch_job(
    db: AsyncSession,
    req: BatchLaunchRequest,
    user: User,
) -> BatchContentionJob:
    board = await db.get(Board, req.board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="目标开发板不存在或已停用")

    if not req.configs:
        raise HTTPException(status_code=400, detail="待批跑干扰队列为空，请先注入至少 1 组干扰配置")
    if len(req.configs) > 60:
        raise HTTPException(status_code=400, detail="单次批量队列上限为 60 组干扰配置，请分批执行")

    all_progs = await list_all_c_programs(db)
    by_key = {p["key"]: p for p in all_progs}
    selected_progs: list[dict[str, Any]] = []
    for k in req.program_keys:
        if k in by_key:
            p_copy = dict(by_key[k])
            if req.program_tag_overrides and k in req.program_tag_overrides:
                p_copy["tag_overrides"] = req.program_tag_overrides[k]
            selected_progs.append(p_copy)

    for idx, adhoc in enumerate(req.adhoc_targets, start=1):
        cmd_clean = adhoc.command.strip()
        if not cmd_clean:
            continue
        selected_progs.append(
            {
                "key": f"adhoc_bin_{idx}",
                "name": adhoc.name.strip() or f"板端命令 #{idx}",
                "category": "板端命令",
                "source_type": "board_binary",
                "board_path": cmd_clean,
                "run_args": "",
                "working_set_kb": adhoc.working_set_kb,
                "default_iters": 1,
            }
        )

    if not selected_progs:
        raise HTTPException(
            status_code=400,
            detail="请至少勾选 1 款受测 C 基准程序或添加 1 条板端被测命令",
        )

    await verify_board_exclusive_access(db, board, user, require_booking=True)

    hw = parse_hw_info_json(board.hw_info)
    total_cores = max(2, min(8, int(hw.get("cpu_cores") or 4)))
    bg_cores = max(1, total_cores - 1)
    llc_kb = max(128, int(hw.get("llc_kb") or 1024))

    auto_locked = False
    if board.locked_by is None:
        board.locked_by = user.id
        board.locked_at = utc_now_naive()
        if board.status == BoardStatus.ONLINE.value:
            board.status = BoardStatus.BUSY.value
        hw["polling_paused_for_lock"] = True
        board.hw_info = json.dumps(hw, ensure_ascii=False)
        auto_locked = True

    prog_meta = [
        {
            "idx": idx,
            "key": p["key"],
            "name": p["name"],
            "category": p.get("category", "基准程序"),
            "working_set_kb": int(p.get("working_set_kb") or 1024),
            "solo_ms": None,
            "solo_p95_ms": None,
            "overhead_ms": None,
        }
        for idx, p in enumerate(selected_progs)
    ]

    cfg_meta = [
        {
            "idx": idx,
            "id": cfg.id or f"cfg_{idx + 1}",
            "label": cfg.label.strip() or f"干扰配置 #{idx + 1}",
            "source_tag": cfg.source_tag or "MANUAL",
            "summary": summarize_batch_config_cores(cfg.interferers),
            "active_cores": sum(1 for c in cfg.interferers if c.get("enabled")),
            "interferers": cfg.interferers,
        }
        for idx, cfg in enumerate(req.configs)
    ]

    m_cnt = len(prog_meta)
    n_cnt = len(cfg_meta)
    total_pairs = m_cnt * n_cnt
    matrix: list[list[dict[str, Any] | None]] = [
        [None for _ in range(n_cnt)] for _ in range(m_cnt)
    ]

    init_result: dict[str, Any] = {
        "phase": f"正在开发板 /dev/shm 单次编译 {m_cnt} 款受测程序与 {n_cnt} 组批量干扰测时引擎...",
        "llc_kb": llc_kb,
        "bg_cores": bg_cores,
        "completed_pairs": 0,
        "total_pairs": total_pairs,
        "completed_configs": 0,
        "total_configs": n_cnt,
        "max_temp_c": None,
        "peak_if": 1.0,
        "peak_hwm_if": 1.0,
        "peak_pair_label": "",
        "programs": prog_meta,
        "config_summaries": [],
        "matrix": matrix,
        "flat_rows": [],
    }

    job = BatchContentionJob(
        user_id=user.id,
        board_id=board.id,
        name=req.name.strip() or f"批量争用矩阵 ({m_cnt}×{n_cnt})",
        status="running",
        rounds_per_pair=req.rounds_per_pair,
        cooldown_ms=req.cooldown_ms,
        stop_on_error=req.stop_on_error,
        programs_json=json.dumps(prog_meta, ensure_ascii=False),
        configs_json=json.dumps(cfg_meta, ensure_ascii=False),
        result_json=json.dumps(init_result, ensure_ascii=False),
        created_at=utc_now_naive(),
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    job_id = job.id
    board_id = board.id
    board_name = board.name
    user_id = user.id
    username = user.username

    async def _release_lock() -> None:
        if not auto_locked:
            return
        try:
            async with async_session_factory() as cdb:
                b = await cdb.get(Board, board_id)
                if b and b.locked_by == user_id:
                    b.locked_by = None
                    b.locked_at = None
                    if b.status == BoardStatus.BUSY.value:
                        b.status = BoardStatus.ONLINE.value
                    bhw = parse_hw_info_json(b.hw_info)
                    bhw["polling_paused_for_lock"] = False
                    b.hw_info = json.dumps(bhw, ensure_ascii=False)
                    await cdb.commit()
        except Exception:
            pass

    async def _batch_worker() -> None:
        work_dir = f"/dev/shm/lab_batch_{job_id}"
        try:
            async with async_session_factory() as bg_db:
                bg_job = await bg_db.get(BatchContentionJob, job_id)
                bg_board = await bg_db.get(Board, board_id)
                if not bg_job or not bg_board:
                    return

                # 收集所有自定义 C 干扰代码片段进行编号编译
                custom_snippets: list[str] = []
                snippet_to_id: dict[str, int] = {}
                for cm in cfg_meta:
                    for ic in cm["interferers"]:
                        if ic.get("enabled") and ic.get("primitive") == "custom_c":
                            raw_code = str(ic.get("custom_c_code") or "").strip()
                            code = inject_tag_params_into_c_body(raw_code, ic.get("tag_params"))
                            if code and code not in snippet_to_id:
                                snippet_to_id[code] = 100 + len(custom_snippets)
                                custom_snippets.append(code)

                runner_c = _build_batch_runner_c(
                    selected_progs, work_dir, bg_cores, custom_snippets
                )

                ext_compile_cmds: list[str] = []
                board_cc_for_ext = ""
                if any(p.get("source_type") == "full_c_file" and p.get("board_path") for p in selected_progs):
                    board_cc_for_ext, _ = await probe_board_compiler_and_arch(bg_board)
                for idx, p in enumerate(selected_progs):
                    if p.get("source_type") == "full_c_file" and p.get("board_path"):
                        if not board_cc_for_ext:
                            bg_job.status = "failed"
                            bg_job.error_reason = f"程序 {p.get('name')} 为板端本地 .c 源文件 ({p['board_path']})，需先在板卡上安装原生 gcc"
                            bg_job.completed_at = utc_now_naive()
                            await bg_db.commit()
                            return
                        flags = p.get("compile_flags") or "-O2"
                        ext_compile_cmds.append(
                            f"{board_cc_for_ext} {flags} {shlex.quote(p['board_path'])} -lm -pthread -o {shlex.quote(work_dir + f'/ext_prog_{idx}')} 2>&1"
                        )

                if ext_compile_cmds:
                    ext_out = await board_manager.exec_on_board(
                        bg_board,
                        f"mkdir -p {shlex.quote(work_dir)} && " + " && ".join(ext_compile_cmds) + " && echo '__EXT_OK__'",
                        timeout=35,
                    )
                    if "__EXT_OK__" not in ext_out:
                        bg_job.status = "failed"
                        bg_job.error_reason = ext_out.strip()[:600] or "板端外部 .c 文件编译失败"
                        bg_job.completed_at = utc_now_naive()
                        await bg_db.commit()
                        return

                build_res = await compile_and_deploy_on_board(
                    board=bg_board,
                    remote_bin_path=f"{work_dir}/batch_runner",
                    main_c_source=runner_c,
                    main_flags="-O2 -std=c11 -pthread",
                    extra_libs=["-lm"],
                    timeout=45,
                )
                bg_job.log = (bg_job.log or "") + f"[STEP 1 // 单次编译 M={m_cnt} 受测程序与批量测时引擎 ({build_res.get('compiler') or 'gcc'})]\n{build_res.get('log', '')}\n"

                if not build_res["ok"]:
                    bg_job.status = "failed"
                    bg_job.error_reason = (build_res.get("error") or "").strip()[:600] or "批量测时器编译失败"
                    bg_job.completed_at = utc_now_naive()
                    await bg_db.commit()
                    await board_manager.exec_on_board(bg_board, f"rm -rf {shlex.quote(work_dir)}", timeout=5)
                    return

                # STEP 2: Solo 单核与空转同步开销基线采集
                init_result["phase"] = f"正在测量 {m_cnt} 款受测程序的单核 Solo 基线与空转调度开销 O_sched..."
                bg_job.result_json = json.dumps(init_result, ensure_ascii=False)
                await bg_db.commit()

                solo_out = await board_manager.exec_on_board(
                    bg_board,
                    f"{shlex.quote(work_dir)}/batch_runner --solo {req.rounds_per_pair} 2>&1",
                    timeout=240,
                )
                bg_job.log += f"\n[STEP 2 // 单核基线与调度开销采集 (R={req.rounds_per_pair})]\n{solo_out}\n"
                if solo_out.startswith("错误:"):
                    bg_job.status = "failed"
                    bg_job.error_reason = solo_out
                    bg_job.completed_at = utc_now_naive()
                    await bg_db.commit()
                    return

                solo_map: dict[int, dict[str, float]] = {}
                max_temp = -1.0
                for line in solo_out.splitlines():
                    if line.startswith("__BATCH_SOLO__"):
                        obj = json.loads(line[len("__BATCH_SOLO__") :].strip())
                        pidx = int(obj["prog_idx"])
                        tc = float(obj.get("temp_c", -1.0))
                        if tc > max_temp:
                            max_temp = tc
                        solo_map[pidx] = {
                            "solo_ms": max(0.01, float(obj["solo_ms"])),
                            "solo_p95_ms": max(0.01, float(obj.get("solo_p95_ms", obj["solo_ms"]))),
                            "overhead_ms": max(0.0, float(obj["overhead_ms"])),
                        }

                if len(solo_map) < m_cnt:
                    bg_job.status = "failed"
                    bg_job.error_reason = f"部分受测程序单核基线运行异常: {solo_out[:360]}"
                    bg_job.completed_at = utc_now_naive()
                    await bg_db.commit()
                    await board_manager.exec_on_board(bg_board, f"rm -rf {shlex.quote(work_dir)}", timeout=5)
                    return

                for pidx, pm in enumerate(prog_meta):
                    pm["solo_ms"] = round(solo_map[pidx]["solo_ms"], 3)
                    pm["solo_p95_ms"] = round(solo_map[pidx]["solo_p95_ms"], 3)
                    pm["overhead_ms"] = round(solo_map[pidx]["overhead_ms"], 3)

                bg_job.programs_json = json.dumps(prog_meta, ensure_ascii=False)

                # STEP 3: 逐配置执行 M 款程序配对共运行测量，每完成 1 组实时落库刷新前端矩阵
                flat_rows: list[dict[str, Any]] = []
                cfg_summaries: list[dict[str, Any]] = []
                completed_pairs = 0
                peak_if = 1.0
                peak_hwm_if = 1.0
                peak_pair_label = ""

                for c_idx, cm in enumerate(cfg_meta):
                    if c_idx > 0 and req.cooldown_ms > 0:
                        await asyncio.sleep(req.cooldown_ms / 1000.0)

                    init_result["phase"] = (
                        f"正在批跑第 {c_idx + 1}/{n_cnt} 组干扰负载 [{cm['label']}] "
                        f"（已完成 {completed_pairs}/{total_pairs} 组配对）..."
                    )
                    init_result["programs"] = prog_meta
                    bg_job.result_json = json.dumps(init_result, ensure_ascii=False)
                    await bg_db.commit()

                    cli_spec = _encode_batch_cli_spec(
                        cm["interferers"], bg_cores, snippet_to_id
                    )
                    ev_cmd = (
                        f"{shlex.quote(work_dir)}/batch_runner --eval "
                        f"{req.rounds_per_pair} {shlex.quote(cli_spec)} 2>&1"
                    )
                    ev_out = await board_manager.exec_on_board(bg_board, ev_cmd, timeout=300)
                    bg_job.log += f"\n[CFG #{c_idx + 1}/{n_cnt}: {cm['label']}]\n{ev_out}\n"

                    if ev_out.startswith("错误:"):
                        if req.stop_on_error:
                            raise RuntimeError(ev_out)
                        continue

                    parsed_by_prog: dict[int, dict[str, Any]] = {}
                    for line in ev_out.splitlines():
                        if line.startswith("__BATCH_EVAL__"):
                            obj = json.loads(line[len("__BATCH_EVAL__") :].strip())
                            parsed_by_prog[int(obj["prog_idx"])] = obj

                    if len(parsed_by_prog) < m_cnt and req.stop_on_error:
                        raise RuntimeError(f"配置 #{c_idx + 1} 输出不完整: {ev_out[:240]}")

                    log_if_sum = 0.0
                    valid_p_cnt = 0
                    cfg_max_hwm_if = 1.0

                    for p_idx, pm in enumerate(prog_meta):
                        s_ms = solo_map[p_idx]["solo_ms"]
                        o_ms = solo_map[p_idx]["overhead_ms"]
                        raw = parsed_by_prog.get(p_idx)
                        if not raw:
                            continue

                        mean_ms = max(0.01, float(raw["mean_ms"]))
                        min_ms = max(0.01, float(raw.get("min_ms", mean_ms)))
                        p50_ms = max(0.01, float(raw.get("p50_ms", mean_ms)))
                        p95_ms = max(0.01, float(raw.get("p95_ms", mean_ms)))
                        hwm_ms = max(p95_ms, float(raw.get("hwm_ms", p95_ms)))
                        cv_pct = float(raw.get("cv_pct", 0.0))
                        tc = float(raw.get("temp_c", -1.0))
                        if tc > max_temp:
                            max_temp = tc

                        net_ms = max(0.0, mean_ms - o_ms - s_ms)
                        net_pct = (net_ms / s_ms) * 100.0
                        if_trim = max(0.5, mean_ms / s_ms)
                        p95_if = max(0.5, p95_ms / s_ms)
                        hwm_if = max(0.5, hwm_ms / s_ms)

                        if if_trim > peak_if:
                            peak_if = round(if_trim, 3)
                            peak_pair_label = f"{pm['name']} × {cm['label']}"
                        if hwm_if > peak_hwm_if:
                            peak_hwm_if = round(hwm_if, 3)
                        if hwm_if > cfg_max_hwm_if:
                            cfg_max_hwm_if = hwm_if

                        log_if_sum += math.log(max(1.0, if_trim))
                        valid_p_cnt += 1
                        completed_pairs += 1

                        cell = {
                            "pair_seq": completed_pairs,
                            "prog_idx": p_idx,
                            "prog_key": pm["key"],
                            "prog_name": pm["name"],
                            "cfg_idx": c_idx,
                            "cfg_label": cm["label"],
                            "cfg_tag": cm["source_tag"],
                            "active_cores": cm["active_cores"],
                            "solo_ms": round(s_ms, 3),
                            "overhead_ms": round(o_ms, 3),
                            "min_ms": round(min_ms, 3),
                            "mean_ms": round(mean_ms, 3),
                            "p50_ms": round(p50_ms, 3),
                            "p95_ms": round(p95_ms, 3),
                            "hwm_ms": round(hwm_ms, 3),
                            "net_delay_ms": round(net_ms, 3),
                            "net_pct": round(net_pct, 2),
                            "if_trim": round(if_trim, 3),
                            "p95_if": round(p95_if, 3),
                            "hwm_if": round(hwm_if, 3),
                            "cv_pct": round(cv_pct, 2),
                            "significant_3pct": net_pct >= 3.0,
                            "temp_c": round(tc, 1) if tc > 0 else None,
                            "samples_ms": [
                                round(float(sv), 3)
                                for sv in (raw.get("samples_ms") or [])
                                if isinstance(sv, (int, float))
                            ],
                        }
                        matrix[p_idx][c_idx] = cell
                        flat_rows.append(cell)

                    geo_if = (
                        round(math.exp(log_if_sum / valid_p_cnt), 3)
                        if valid_p_cnt > 0
                        else 1.0
                    )
                    cfg_summaries.append(
                        {
                            "cfg_idx": c_idx,
                            "label": cm["label"],
                            "source_tag": cm["source_tag"],
                            "summary": cm["summary"],
                            "active_cores": cm["active_cores"],
                            "geo_if": geo_if,
                            "max_hwm_if": round(cfg_max_hwm_if, 3),
                        }
                    )

                    init_result.update(
                        {
                            "completed_pairs": completed_pairs,
                            "completed_configs": c_idx + 1,
                            "max_temp_c": round(max_temp, 1) if max_temp > 0 else None,
                            "peak_if": peak_if,
                            "peak_hwm_if": peak_hwm_if,
                            "peak_pair_label": peak_pair_label,
                            "programs": prog_meta,
                            "config_summaries": cfg_summaries,
                            "matrix": matrix,
                            "flat_rows": flat_rows,
                        }
                    )
                    bg_job.result_json = json.dumps(init_result, ensure_ascii=False)
                    await bg_db.commit()

                await board_manager.exec_on_board(
                    bg_board, f"rm -rf {shlex.quote(work_dir)}", timeout=5
                )

                init_result["phase"] = (
                    f"批量批跑完成：{m_cnt} 款受测程序 × {n_cnt} 组干扰配置 = "
                    f"共 {completed_pairs} 组配对实测完成 · 峰值 IF={peak_if}× (HWM={peak_hwm_if}×)"
                )
                bg_job.result_json = json.dumps(init_result, ensure_ascii=False)
                bg_job.status = "completed"
                bg_job.completed_at = utc_now_naive()
                await bg_db.commit()

                await record_audit_log(
                    bg_db,
                    user_id,
                    username,
                    "contention:batch",
                    board_id=board_id,
                    board_name=board_name,
                    details=f"job_id={job_id} name={bg_job.name} matrix={m_cnt}x{n_cnt} pairs={completed_pairs} peak_if={peak_if}x",
                )

        except asyncio.CancelledError:
            await board_manager.disconnect(board_id)
            async with async_session_factory() as err_db:
                ej = await err_db.get(BatchContentionJob, job_id)
                eb = await err_db.get(Board, board_id)
                if eb:
                    await board_manager.exec_on_board(
                        eb, f"rm -rf {shlex.quote(work_dir)}", timeout=5
                    )
                if ej:
                    ej.status = "stopped"
                    ej.error_reason = "已由研究员手动中止批量批跑（已完成单元格数据已完整保留）"
                    try:
                        cur_res = json.loads(ej.result_json or "{}")
                        cur_res["phase"] = f"已中止：保留已完成 {cur_res.get('completed_pairs', 0)}/{total_pairs} 组实测结果"
                        ej.result_json = json.dumps(cur_res, ensure_ascii=False)
                    except Exception:
                        pass
                    ej.completed_at = utc_now_naive()
                    await err_db.commit()
        except Exception as exc:
            async with async_session_factory() as err_db:
                ej = await err_db.get(BatchContentionJob, job_id)
                eb = await err_db.get(Board, board_id)
                if eb:
                    await board_manager.exec_on_board(
                        eb, f"rm -rf {shlex.quote(work_dir)}", timeout=5
                    )
                if ej:
                    ej.status = "failed"
                    ej.error_reason = str(exc)
                    ej.completed_at = utc_now_naive()
                    await err_db.commit()
        finally:
            _active_batch_tasks.pop(job_id, None)
            await _release_lock()

    _active_batch_tasks[job_id] = asyncio.create_task(_batch_worker())
    return job
