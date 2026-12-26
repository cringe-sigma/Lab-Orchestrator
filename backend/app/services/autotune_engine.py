"""基于 C 程序基准库的多核干扰自动调参引擎
支持两种自动调参模式：
1. mucotest_suite: 按原语分组并行遗传搜索 (60%) + 未饱和双工作点单参数对比补全 (40%) + 带并发配额的 Top-K 最大覆盖优选
2. peak_slowdown:  面向所选 C 程序极限减速比的异构多核遗传自动寻优
通过在板端 /dev/shm 一次性编译参数化 C11 评估器并分微批流式评估，大幅压缩 SSH 往返与编译开销。
"""
from __future__ import annotations

import asyncio
import copy
import json
import math
import random
import shlex
from typing import Any
from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import async_session_factory
from app.models.board import Board, BoardStatus
from app.models.user import User
from app.models.c_program import AutoTuneJob
from app.models.audit_log import record_audit_log
from app.services.board_manager import board_manager
from app.services.board_discovery import parse_hw_info_json
from app.services.c_library_service import list_all_c_programs
from app.services.code_param_tags import inject_tag_params_into_c_body
from app.services.paper_analytics import analyze_tim_channel_coupling
from app.services.remote_compiler import compile_and_deploy_on_board, probe_board_compiler_and_arch
from app.services.scheduler import utc_now_naive, verify_board_exclusive_access

PRIMITIVES = ["cache", "memory", "row_buffer", "tlb"]
EXTENDED_PRIMITIVES = ["cache", "memory", "row_buffer", "tlb", "ss_ptr_chase", "bus_coherency", "tim_duty_mixer", "asm_micro"]
PRIM_TO_ID = {
    "cache": 0,
    "memory": 1,
    "row_buffer": 2,
    "tlb": 3,
    "ss_ptr_chase": 4,
    "bus_coherency": 5,
    "tim_duty_mixer": 6,
    "asm_micro": 7,
}
MODES = ["write", "read", "random", "read_write"]
MODE_TO_ID = {"write": 0, "read": 1, "random": 2, "read_write": 3}


class AutoTuneLaunchRequest(BaseModel):
    name: str = "C程序库多核干扰自动调参"
    board_id: int
    program_keys: list[str] = Field(default_factory=list)
    # mucotest_suite | polyrhythm_ga | slow_steady_sa | tim_channel_mixer | peak_slowdown
    mode: str = "mucotest_suite"
    budget: int = Field(default=12, ge=6, le=80)
    suite_size_k: int = Field(default=6, ge=2, le=20)
    rounds_per_eval: int = Field(default=2, ge=1, le=6)
    seed: int = 42
    program_tag_overrides: dict[str, dict[str, Any]] = Field(default_factory=dict)


def _config_signature(cores: list[dict[str, Any]]) -> str:
    parts = []
    for c in sorted(cores, key=lambda x: x["core_id"]):
        if not c.get("enabled"):
            parts.append(f"C{c['core_id']}:idle")
        else:
            parts.append(
                f"C{c['core_id']}:{c['primitive']}:{c['working_set_kb']}K:{c['stride_bytes']}B:{c['access_mode']}"
            )
    return "|".join(parts)


PRIM_DISPLAY_SHORT = {
    "cache": "缓存写入",
    "memory": "内存带宽",
    "row_buffer": "DRAM跨行",
    "tlb": "TLB跨页",
    "ss_ptr_chase": "随机指针",
    "bus_coherency": "原子锁争用",
    "tim_duty_mixer": "占空比访存",
    "asm_micro": "缓存行刷回",
}


def _summarize_config_label(cores: list[dict[str, Any]]) -> str:
    active = [c for c in sorted(cores, key=lambda x: x["core_id"]) if c.get("enabled")]
    if not active:
        return "无后台干扰 (0核)"
    tags = [
        f"C{c['core_id']}:{PRIM_DISPLAY_SHORT.get(c['primitive'], c['primitive'])}({c['working_set_kb']}K/{c['stride_bytes']}B/{c['access_mode']})"
        for c in active
    ]
    return f"[{len(active)}核] " + " + ".join(tags)


# ================================================================
#  20 项 C_LLC 归一化场景覆盖与防掩蔽评估器
# ================================================================


def _basic_equivalence_tags(cores: list[dict[str, Any]], llc_kb: int) -> set[str]:
    """计算单个配置命中的 12 项基础状态等价类"""
    hits: set[str] = set()
    active = [c for c in cores if c.get("enabled")]
    n_act = len(active)
    if n_act == 1:
        hits.add("eq_1core")
    elif n_act == 2:
        hits.add("eq_2core")
    elif n_act >= 3:
        hits.add("eq_3core")

    prims = {c["primitive"] for c in active}
    for p in ("cache", "memory", "row_buffer", "tlb"):
        if p in prims:
            hits.add(f"eq_prim_{p}")
    if len(prims) >= 2:
        hits.add("eq_hetero_mix")

    if any(c["working_set_kb"] <= max(64, llc_kb // 2) for c in active):
        hits.add("eq_ws_in_llc")
    if any(c["working_set_kb"] >= llc_kb * 2 for c in active):
        hits.add("eq_ws_beyond_llc")
    if any(c["access_mode"] == "read" for c in active):
        hits.add("eq_seq_readonly")
    if any(c["primitive"] == "row_buffer" and c["access_mode"] == "random" for c in active):
        hits.add("eq_row_random")
    return hits


def _compute_primitive_entropy(candidates: list[dict[str, Any]]) -> float:
    counts = {p: 0 for p in PRIMITIVES}
    total = 0
    for item in candidates:
        for c in item.get("interferers", []):
            if c.get("enabled") and c.get("primitive") in counts:
                counts[c["primitive"]] += 1
                total += 1
    if total == 0:
        return 0.0
    ent = 0.0
    for cnt in counts.values():
        if cnt > 0:
            prob = cnt / total
            ent -= prob * math.log2(prob)
    return round(ent, 3)


# ================================================================
#  进化算子与双工作点单参数对比构造器
# ================================================================


def _make_core(cid: int, enabled: bool, prim: str, ws_kb: int, stride: int, mode: str) -> dict[str, Any]:
    return {
        "core_id": cid,
        "enabled": enabled,
        "primitive": prim,
        "working_set_kb": ws_kb,
        "stride_bytes": stride,
        "access_mode": mode,
        "custom_c_code": "",
    }


def _random_core_for_prim(rng: random.Random, cid: int, prim: str, llc_kb: int, enabled: bool = True) -> dict[str, Any]:
    q_llc = max(64, llc_kb // 4)
    h_llc = max(128, llc_kb // 2)
    f_llc = max(256, llc_kb)
    d_llc = max(512, llc_kb * 2)

    if prim == "cache":
        ws = rng.choice([q_llc, h_llc, f_llc, d_llc])
        stride = rng.choice([64, 256, 4096])
        mode = rng.choice(["write", "read_write"])
    elif prim == "memory":
        ws = rng.choice([d_llc, d_llc * 2])
        stride = 64
        mode = rng.choice(["write", "read"])
    elif prim == "row_buffer":
        ws = rng.choice([f_llc, d_llc])
        stride = rng.choice([8192, 16384])
        mode = rng.choice(["random", "write"])
    elif prim == "ss_ptr_chase":
        ws = rng.choice([h_llc, f_llc, d_llc, d_llc * 2])
        stride = 64
        mode = rng.choice(["read_write", "read", "write"])
    elif prim == "bus_coherency":
        ws = rng.choice([q_llc, h_llc, f_llc])
        stride = rng.choice([64, 256])
        mode = "read_write"
    elif prim == "tim_duty_mixer":
        ws = rng.choice([f_llc, d_llc])
        stride = rng.choice([64, 4096, 8192])
        mode = "read_write"
    else:  # tlb
        ws = rng.choice([64, 2048, 4096])  # 16 pages vs 512~1024 pages
        stride = 4096
        mode = rng.choice(["read_write", "write"])
    return _make_core(cid, enabled, prim, ws, stride, mode)


def _seed_grouped_populations(rng: random.Random, bg_cores: int, llc_kb: int) -> dict[str, list[list[dict[str, Any]]]]:
    """为四类原语初始化分组种群（同时包含同构全核高压与跨原语异构组合）"""
    groups: dict[str, list[list[dict[str, Any]]]] = {p: [] for p in PRIMITIVES}
    for idx, prim in enumerate(PRIMITIVES):
        # 种子 1：全核同构高压
        homo = [_random_core_for_prim(rng, cid, prim, llc_kb, True) for cid in range(1, bg_cores + 1)]
        groups[prim].append(homo)

        # 种子 2：跨原语异构全核高压
        neighbor_p = PRIMITIVES[(idx + 1) % len(PRIMITIVES)]
        third_p = PRIMITIVES[(idx + 2) % len(PRIMITIVES)]
        hetero = []
        for cid in range(1, bg_cores + 1):
            p_pick = prim if cid == 1 else (neighbor_p if cid == 2 else third_p)
            hetero.append(_random_core_for_prim(rng, cid, p_pick, llc_kb, True))
        groups[prim].append(hetero)
    return groups


def _mutate_and_crossover(
    rng: random.Random,
    parent_a: list[dict[str, Any]],
    parent_b: list[dict[str, Any]],
    focus_prim: str,
    llc_kb: int,
    force_all_cores: bool,
) -> list[dict[str, Any]]:
    child: list[dict[str, Any]] = []
    bg_cores = len(parent_a)
    for i in range(bg_cores):
        cid = i + 1
        src = copy.deepcopy(parent_a[i] if rng.random() < 0.5 else parent_b[i])
        if rng.random() < 0.35:
            p_choice = focus_prim if rng.random() < 0.65 else rng.choice(PRIMITIVES)
            src = _random_core_for_prim(rng, cid, p_choice, llc_kb, True)
        if force_all_cores:
            src["enabled"] = True
        elif rng.random() < 0.2:
            src["enabled"] = rng.random() < 0.75
        child.append(src)

    if not any(c["enabled"] for c in child):
        child[0]["enabled"] = True
    return child


def _build_contrastive_pairs(
    unsat_base: list[dict[str, Any]],
    high_base: list[dict[str, Any]],
    llc_kb: int,
) -> list[tuple[str, list[dict[str, Any]], list[dict[str, Any]]]]:
    """围绕未饱和基准点与高争用基准点构造 8 项单参数对比用例对 (pair_tag, cfg_a, cfg_b)"""
    bg = len(unsat_base)
    q_llc = max(64, llc_kb // 4)
    d_llc = max(512, llc_kb * 2)
    pairs: list[tuple[str, list[dict[str, Any]], list[dict[str, Any]]]] = []

    # Pair 1: 激活核数 1 -> 2
    p1_a = [_make_core(cid, cid == 1, "cache", llc_kb, 64, "write") for cid in range(1, bg + 1)]
    p1_b = copy.deepcopy(p1_a)
    if bg >= 2:
        p1_b[1] = _make_core(2, True, "cache", llc_kb, 64, "write")
    pairs.append(("pair_cores_1_to_2", p1_a, p1_b))

    # Pair 2: 激活核数 2 -> 3
    if bg >= 3:
        p2_a = copy.deepcopy(p1_b)
        p2_b = copy.deepcopy(p2_a)
        p2_b[2] = _make_core(3, True, "row_buffer", d_llc, 8192, "random")
        pairs.append(("pair_cores_2_to_3", p2_a, p2_b))

    # Pair 3: 工作集跨越 C_LLC (<=0.25 C_LLC -> >=2 C_LLC)，依托未饱和基准
    p3_a = copy.deepcopy(unsat_base)
    p3_a[0] = _make_core(1, True, "cache", q_llc, 64, "write")
    p3_b = copy.deepcopy(p3_a)
    p3_b[0]["working_set_kb"] = d_llc
    pairs.append(("pair_ws_cross_llc", p3_a, p3_b))

    # Pair 4: 主存流 read -> write
    p4_a = copy.deepcopy(unsat_base)
    p4_a[0] = _make_core(1, True, "memory", d_llc, 64, "read")
    p4_b = copy.deepcopy(p4_a)
    p4_b[0]["access_mode"] = "write"
    pairs.append(("pair_mem_ro_to_wo", p4_a, p4_b))

    # Pair 5: 缓存步长 64B -> 4096B
    p5_a = copy.deepcopy(unsat_base)
    p5_a[0] = _make_core(1, True, "cache", llc_kb, 64, "write")
    p5_b = copy.deepcopy(p5_a)
    p5_b[0]["stride_bytes"] = 4096
    pairs.append(("pair_cache_stride", p5_a, p5_b))

    # Pair 6: 行缓冲 sequential (write) -> random
    p6_a = copy.deepcopy(unsat_base)
    p6_a[0] = _make_core(1, True, "row_buffer", d_llc, 8192, "write")
    p6_b = copy.deepcopy(p6_a)
    p6_b[0]["access_mode"] = "random"
    pairs.append(("pair_row_seq_to_rand", p6_a, p6_b))

    # Pair 7: TLB 映射 <=16 页 (64KiB) -> >=512 页 (2048KiB)
    p7_a = copy.deepcopy(unsat_base)
    p7_a[0] = _make_core(1, True, "tlb", 64, 4096, "read_write")
    p7_b = copy.deepcopy(p7_a)
    p7_b[0]["working_set_kb"] = 2048
    pairs.append(("pair_tlb_pages", p7_a, p7_b))

    # Pair 8: 高争用下原语切换 cache -> row_buffer/tlb
    p8_a = copy.deepcopy(high_base)
    p8_a[0] = _make_core(1, True, "cache", llc_kb, 64, "write")
    p8_b = copy.deepcopy(p8_a)
    p8_b[0] = _make_core(1, True, "row_buffer", d_llc, 16384, "random")
    pairs.append(("pair_prim_switch", p8_a, p8_b))

    return pairs


# ================================================================
#  参数化 C11 批量评估器源码生成（单次编译，全程复用）
# ================================================================


def _build_parameterized_tuner_c(programs: list[dict[str, Any]], work_dir: str, max_bg_cores: int) -> str:
    """生成支持任意动态核参数组合与多被测 C 程序的参数化 C11 测量二进制源码"""
    prog_funcs: list[str] = []
    prog_cases: list[str] = []
    prog_ws_init: list[str] = []

    for idx, p in enumerate(programs):
        ws_kb = max(32, int(p.get("working_set_kb") or 1024))
        iters = max(1, int(p.get("default_iters") or 4))
        stype = p.get("source_type", "builtin")

        if stype in ("builtin", "c_snippet"):
            body = inject_tag_params_into_c_body(p.get("c_code", "").strip(), p.get("tag_overrides"))
            prog_funcs.append(
                f"""
static uint64_t run_lib_prog_{idx}(uint8_t *vbuf, size_t vlen) {{
    uint64_t checksum = 0;
    for (int rep = 0; rep < {iters}; ++rep) {{
        {body}
    }}
    return checksum;
}}"""
            )
        elif stype == "full_c_file":
            bin_cmd = f"taskset -c 0 {shlex.quote(work_dir + f'/ext_prog_{idx}')} {p.get('run_args', '')}".strip()
            prog_funcs.append(
                f"""
static uint64_t run_lib_prog_{idx}(uint8_t *vbuf, size_t vlen) {{
    (void)vbuf; (void)vlen;
    int rc = system({json.dumps(bin_cmd)});
    return (uint64_t)(rc == 0 ? 1 : rc);
}}"""
            )
        else:  # board_binary
            bin_cmd = f"taskset -c 0 {p.get('board_path', '')} {p.get('run_args', '')}".strip()
            prog_funcs.append(
                f"""
static uint64_t run_lib_prog_{idx}(uint8_t *vbuf, size_t vlen) {{
    (void)vbuf; (void)vlen;
    int rc = system({json.dumps(bin_cmd)});
    return (uint64_t)(rc == 0 ? 1 : rc);
}}"""
            )

        prog_cases.append(f"        case {idx}: return run_lib_prog_{idx}(vbuf, vlen);")
        prog_ws_init.append(f"    prog_ws_kb[{idx}] = {ws_kb};")

    max_victim_kb = max([max(64, int(p.get("working_set_kb") or 1024)) for p in programs] + [1024])
    num_progs = len(programs)

    return f"""/*
 * Lab-Orchestrator Parameterized Multi-Program Contention Auto-Tuner Evaluator (C11)
 * 单次编译后通过命令行接收任意核配置向量: enabled,prim_id,ws_kb,stride,mode_id
 */
#define _GNU_SOURCE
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
#define MAX_WORKER_BUF_BYTES (16ULL * 1024ULL * 1024ULL)

static volatile uint64_t g_prevent_opt = 0;
static volatile uint64_t g_shared_coherency[512] __attribute__((aligned(64)));
static volatile int g_phase = 0; /* 0: sleep, 1: idle_bg, 2: corun, -1: exit */
static volatile int g_ready = 0;
static volatile int g_active_corun = 0;

typedef struct {{
    int core_id;
    volatile int enabled;
    volatile int prim_id;     /* 0:cache, 1:memory, 2:row_buffer, 3:tlb, 4:ss_ptr_chase, 5:bus_coherency, 6:tim_duty_mixer */
    volatile size_t ws_bytes;
    volatile size_t stride;
    volatile int mode_id;     /* 0:write, 1:read, 2:random, 3:read_write */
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

static void exec_dynamic_primitive(dyn_worker_t *w) {{
    uint8_t *buf = w->buf;
    size_t len = w->ws_bytes;
    if (len > MAX_WORKER_BUF_BYTES) len = MAX_WORKER_BUF_BYTES;
    if (len < 16384) len = 16384;
    size_t stride = w->stride >= 8 ? w->stride : 64;
    int prim = w->prim_id;
    int mode = w->mode_id;

    /* 4: Slow & Steady (RTAS'20) Anti-Prefetcher Pointer-Chasing Enemy (Sattolo full-cycle ring) */
    if (prim == 4) {{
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
            for (size_t s = 0; s < 4096; ++s) {{
                cur = ring[(size_t)cur * 16ULL];
                if (mode != 1) ring[(size_t)cur * 16ULL + 1ULL] += 1u;
                acc += cur;
            }}
        }}
        g_prevent_opt += acc;
        return;
    }}

    /* 5: TIM (DASC'25) / S&S Cache-Coherency Atomic Snoop Bus Stressor */
    if (prim == 5) {{
        uint64_t acc = 0;
        size_t off = 0;
        while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
            for (size_t s = 0; s < 512; ++s) {{
                size_t cl = (s + (size_t)w->core_id) & 63;
                acc += __atomic_fetch_add(&g_shared_coherency[cl * 8], 1ULL, __ATOMIC_ACQ_REL);
                off = (off + stride) % len;
                buf[off] ^= (uint8_t)acc;
            }}
        }}
        g_prevent_opt += acc;
        return;
    }}

    /* 6: TIM (DASC'25) Duty-Cycle Paced Multi-Channel Mixer (75% burst + 25% pause) */
    if (prim == 6) {{
        size_t half = len / 2;
        uint8_t *ba = buf;
        uint8_t *bb = buf + half;
        uint32_t rng = 0x85EBCA6Bu ^ (uint32_t)(w->core_id * 2246822519u);
        uint64_t acc = 0;
        while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
            for (int b = 0; b < 1800; ++b) {{
                rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
                size_t ro = ((size_t)rng % (half / 64)) * 64;
                uint8_t t = ba[ro]; ba[ro] = (uint8_t)(bb[ro] + 1u); bb[ro] = t;
                size_t po = ((size_t)(b * 4096)) % len;
                buf[po] ^= 0x3Cu;
                acc += t + buf[po];
            }}
            for (volatile int p = 0; p < 1500; ++p) __asm__ volatile("" ::: "memory");
        }}
        g_prevent_opt += acc;
        return;
    }}

    /* 7: ASM Micro-Arch Inline Assembly Direct PoC Cache-Clean / Bus-Lock */
    if (prim == 7) {{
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
        }}
        g_prevent_opt += acc;
        return;
    }}

    if (prim == 3 && stride < 4096) stride = 4096; /* TLB */

    /* 2: PolyRhythm (RTSS'22) Dual-Array Cross-Row Swap Row-Buffer Conflict */
    if (prim == 2) {{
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
                for (size_t s = 0; s < 2048; ++s) {{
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
        }}
        g_prevent_opt += acc;
        return;
    }}

    if (mode == 2) {{ /* random row-buffer jump */
        size_t slots = len / stride;
        if (slots < 1) slots = 1;
        uint32_t rng = 0x9E3779B9u ^ (uint32_t)(w->core_id * 2654435761u);
        uint64_t acc = 0;
        while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
            for (size_t s = 0; s < 2048; ++s) {{
                rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
                size_t idx = ((size_t)(rng % slots)) * stride;
                if (idx >= len) idx = 0;
                buf[idx] = (uint8_t)(buf[idx] + 1u);
                acc += buf[idx];
            }}
        }}
        g_prevent_opt += acc;
        return;
    }}

    if (mode == 1) {{ /* sequential read */
        uint64_t acc = 0;
        while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
            for (size_t i = 0; i < len; i += stride) acc += buf[i];
        }}
        g_prevent_opt += acc;
        return;
    }}

    if (mode == 3) {{ /* read_write */
        uint64_t acc = 0;
        while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
            for (size_t i = 0; i < len; i += stride) {{
                uint8_t v = (uint8_t)(buf[i] ^ 0x5Au);
                buf[i] = v;
                acc += v;
            }}
        }}
        g_prevent_opt += acc;
        return;
    }}

    /* default mode 0: write */
    uint8_t tick = 1;
    while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
        for (size_t i = 0; i < len; i += stride) buf[i] = (uint8_t)(buf[i] + tick);
        tick++;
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

static double tuner_full_mean(const double *arr, int n) {{
    if (n <= 0) return 0.0;
    double s = 0.0;
    for (int i = 0; i < n; ++i) s += arr[i];
    return s / (double)n;
}}

static double tuner_max_val(const double *arr, int n) {{
    if (n <= 0) return 0.0;
    double m = arr[0];
    for (int i = 1; i < n; ++i) {{
        if (arr[i] > m) m = arr[i];
    }}
    return m;
}}

static void drain_workers(void) {{
    __atomic_store_n(&g_phase, 0, __ATOMIC_SEQ_CST);
    while (__atomic_load_n(&g_active_corun, __ATOMIC_SEQ_CST) > 0) {{
        struct timespec ts = {{0, 400000}};
        nanosleep(&ts, NULL);
    }}
}}

int main(int argc, char **argv) {{
    if (argc < 3) {{
        fprintf(stderr, "Usage: tuner <--solo|--eval> <rounds> [core_specs...]\\n");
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
    if (rounds < 1) rounds = 1;
    if (rounds > 32) rounds = 32;

    if (strcmp(argv[1], "--solo") == 0) {{
        for (int p = 0; p < NUM_PROGS; ++p) {{
            size_t plen = prog_ws_kb[p] * 1024ULL;
            g_prevent_opt += dispatch_prog(p, vbuf, plen); /* warmup */
            double s_arr[32], ibg_arr[32];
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
            double s_mean = tuner_full_mean(s_arr, rounds);
            double ibg_mean = tuner_full_mean(ibg_arr, rounds);
            double ovh_mean = (ibg_mean > s_mean) ? (ibg_mean - s_mean) : 0.0;
            printf("__SOLO__ {{\\"prog_idx\\":%d,\\"solo_ms\\":%.4f,\\"overhead_ms\\":%.4f}}\\n",
                   p, s_mean, ovh_mean);
            fflush(stdout);
        }}
    }} else if (strcmp(argv[1], "--eval") == 0) {{
        /* argv[3..] 为按分号分隔的多组候选配置，每个候选包含以 | 分隔的各核五元组 */
        for (int argi = 3; argi < argc; ++argi) {{
            drain_workers();
            for (int i = 0; i < MAX_BG_CORES; ++i) g_workers[i].enabled = 0;

            char *cand_copy = strdup(argv[argi]);
            char *save_ptr = NULL;
            char *tok = strtok_r(cand_copy, "|", &save_ptr);
            int slot = 0;
            while (tok && slot < MAX_BG_CORES) {{
                int en = 0, pr = 0, md = 0;
                unsigned long wsk = 1024, st_b = 64;
                if (sscanf(tok, "%d,%d,%lu,%lu,%d", &en, &pr, &wsk, &st_b, &md) == 5) {{
                    g_workers[slot].enabled = en;
                    g_workers[slot].prim_id = pr;
                    g_workers[slot].ws_bytes = (size_t)wsk * 1024ULL;
                    g_workers[slot].stride = (size_t)st_b;
                    g_workers[slot].mode_id = md;
                }}
                slot++;
                tok = strtok_r(NULL, "|", &save_ptr);
            }}
            free(cand_copy);

            for (int p = 0; p < NUM_PROGS; ++p) {{
                size_t plen = prog_ws_kb[p] * 1024ULL;
                double c_arr[32];
                for (int r = 0; r < rounds; ++r) {{
                    __atomic_store_n(&g_phase, 2, __ATOMIC_SEQ_CST);
                    struct timespec wu = {{0, 6000000}};
                    nanosleep(&wu, NULL);
                    double t0 = now_ms();
                    g_prevent_opt += dispatch_prog(p, vbuf, plen);
                    c_arr[r] = (now_ms() - t0);
                    drain_workers();
                }}
                printf("__EVAL__ {{\\"batch_idx\\":%d,\\"prog_idx\\":%d,\\"corun_ms\\":%.4f,\\"corun_max_ms\\":%.4f,\\"temp_c\\":%.1f}}\\n",
                       argi - 3, p, tuner_full_mean(c_arr, rounds), tuner_max_val(c_arr, rounds), read_temp_c());
                fflush(stdout);
            }}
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


def _encode_candidate_cli_arg(cores: list[dict[str, Any]], max_bg_cores: int) -> str:
    by_id = {c["core_id"]: c for c in cores}
    segs: list[str] = []
    for cid in range(1, max_bg_cores + 1):
        c = by_id.get(cid)
        if not c or not c.get("enabled"):
            segs.append("0,0,512,64,0")
        else:
            en = 1
            pr = PRIM_TO_ID.get(c["primitive"], 0)
            wsk = max(4, min(65536, int(c["working_set_kb"])))
            stb = max(1, int(c["stride_bytes"]))
            md = MODE_TO_ID.get(c["access_mode"], 0)
            segs.append(f"{en},{pr},{wsk},{stb},{md}")
    return "|".join(segs)


# ================================================================
#  带并发配额约束的 Top-K 最大覆盖贪心优选器
# ================================================================


def _select_top_k_suite(
    archive: list[dict[str, Any]],
    pair_records: list[dict[str, Any]],
    k: int,
    llc_kb: int,
    mode: str,
) -> list[dict[str, Any]]:
    if not archive:
        return []
    if mode in ("peak_slowdown", "polyrhythm_ga", "slow_steady_sa") or len(archive) <= k:
        ranked = sorted(archive, key=lambda x: x["geo_slowdown"], reverse=True)
        return ranked[:k]

    max_1core = max(1, int(math.floor(0.2 * k)))
    min_3core = int(math.ceil(0.4 * k))

    selected: list[dict[str, Any]] = []
    sel_sigs: set[str] = set()
    covered_tags: set[str] = set()

    def _add(cand: dict[str, Any] | None) -> None:
        if not cand or cand["sig"] in sel_sigs or len(selected) >= k:
            return
        n_act = cand["active_cores"]
        cur_1c = sum(1 for s in selected if s["active_cores"] == 1)
        if n_act == 1 and cur_1c >= max_1core:
            return
        selected.append(cand)
        sel_sigs.add(cand["sig"])
        covered_tags.update(cand["eq_tags"])

    # 锁定 5 类代表峰值锚点 (1核峰值、2核峰值、3核全局峰值、行缓冲冲突峰值、跨原语异构峰值)
    c_1c = [c for c in archive if c["active_cores"] == 1]
    c_2c = [c for c in archive if c["active_cores"] == 2]
    c_3c = [c for c in archive if c["active_cores"] >= 3]
    c_row = [c for c in archive if "eq_prim_row_buffer" in c["eq_tags"]]
    c_het = [c for c in archive if "eq_hetero_mix" in c["eq_tags"] and c["active_cores"] >= 2]

    for pool in (c_3c, c_het, c_row, c_2c, c_1c):
        if pool:
            _add(max(pool, key=lambda x: x["geo_slowdown"]))

    # 映射已通过可观测性检验的单参数对比对
    obs_pairs = [pr for pr in pair_records if pr.get("observable")]

    while len(selected) < k:
        rem_slots = k - len(selected)
        cur_3c = sum(1 for s in selected if s["active_cores"] >= 3)
        cur_1c = sum(1 for s in selected if s["active_cores"] == 1)
        need_3c = (cur_3c < min_3core) and (min_3core - cur_3c >= rem_slots)

        best_cand = None
        best_gain = -1.0
        for cand in archive:
            if cand["sig"] in sel_sigs:
                continue
            if need_3c and cand["active_cores"] < 3:
                continue
            if cand["active_cores"] == 1 and cur_1c >= max_1core:
                continue

            new_eq = len(cand["eq_tags"] - covered_tags)
            # 若选入该配置能与已选配置凑成新的可观测对比对，给予高增益奖励
            pair_bonus = 0
            for pr in obs_pairs:
                if pr["tag"] in covered_tags:
                    continue
                if (cand["sig"] == pr["sig_a"] and pr["sig_b"] in sel_sigs) or (
                    cand["sig"] == pr["sig_b"] and pr["sig_a"] in sel_sigs
                ):
                    pair_bonus += 2
                elif cand["sig"] in (pr["sig_a"], pr["sig_b"]):
                    pair_bonus += 0.6

            gain = new_eq * 2.0 + pair_bonus + cand["geo_slowdown"]
            if gain > best_gain:
                best_gain = gain
                best_cand = cand

        if best_cand is None:
            # 放宽配额兜底填满
            fallback = [c for c in archive if c["sig"] not in sel_sigs]
            if not fallback:
                break
            best_cand = max(fallback, key=lambda x: x["geo_slowdown"])

        selected.append(best_cand)
        sel_sigs.add(best_cand["sig"])
        covered_tags.update(best_cand["eq_tags"])
        for pr in obs_pairs:
            if pr["sig_a"] in sel_sigs and pr["sig_b"] in sel_sigs:
                covered_tags.add(pr["tag"])

    return selected


# ================================================================
#  后台自动调参任务执行管理
# ================================================================

_active_autotune_tasks: dict[int, asyncio.Task] = {}


def is_autotune_running(job_id: int) -> bool:
    t = _active_autotune_tasks.get(job_id)
    return t is not None and not t.done()


async def stop_autotune_job(job_id: int) -> bool:
    t = _active_autotune_tasks.get(job_id)
    if t is None or t.done():
        return False
    t.cancel()
    try:
        await asyncio.wait_for(asyncio.shield(t), timeout=4.0)
    except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
        pass
    return True


async def start_autotune_job(
    db: AsyncSession,
    req: AutoTuneLaunchRequest,
    user: User,
) -> AutoTuneJob:
    board = await db.get(Board, req.board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="目标开发板不存在或已停用")

    await verify_board_exclusive_access(db, board, user, require_booking=True)

    all_progs = await list_all_c_programs(db)
    by_key = {p["key"]: p for p in all_progs}
    selected_progs = []
    for k in req.program_keys:
        if k in by_key:
            p_copy = copy.deepcopy(by_key[k])
            if req.program_tag_overrides and k in req.program_tag_overrides:
                p_copy["tag_overrides"] = req.program_tag_overrides[k]
            selected_progs.append(p_copy)
    if not selected_progs:
        raise HTTPException(status_code=400, detail="请至少在 C 程序基准库中勾选 1 个目标 C 程序")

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
            "key": p["key"],
            "name": p["name"],
            "category": p["category"],
            "working_set_kb": p["working_set_kb"],
        }
        for p in selected_progs
    ]
    init_result = {
        "phase": f"正在开发板 /dev/shm 编译 {len(selected_progs)} 款 C 基准程序与参数化多核调参引擎...",
        "evaluated": 0,
        "budget": req.budget,
        "llc_kb": llc_kb,
        "bg_cores": bg_cores,
        "programs": prog_meta,
        "history": [],
        "top_suite": [],
        "coverage": {},
    }

    job = AutoTuneJob(
        user_id=user.id,
        board_id=board.id,
        name=req.name.strip() or "C程序库自动调参",
        mode=req.mode,
        status="running",
        budget=req.budget,
        suite_size_k=min(req.suite_size_k, req.budget),
        rounds_per_eval=req.rounds_per_eval,
        programs_json=json.dumps(prog_meta, ensure_ascii=False),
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

    async def _tuner_worker() -> None:
        work_dir = f"/dev/shm/lab_autotune_{job_id}"
        rng = random.Random(req.seed)
        try:
            async with async_session_factory() as bg_db:
                bg_job = await bg_db.get(AutoTuneJob, job_id)
                bg_board = await bg_db.get(Board, board_id)
                if not bg_job or not bg_board:
                    return

                # 1. 编译外部板端 .c 文件（如有）及参数化多核批量评估器（板端无 gcc 自动降级宿主机同架构交叉编译）
                tuner_c = _build_parameterized_tuner_c(selected_progs, work_dir, bg_cores)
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
                        bg_job.error_reason = ext_out.strip()[:500] or "板端外部 .c 文件编译失败"
                        bg_job.completed_at = utc_now_naive()
                        await bg_db.commit()
                        return

                build_res = await compile_and_deploy_on_board(
                    board=bg_board,
                    remote_bin_path=f"{work_dir}/tuner",
                    main_c_source=tuner_c,
                    main_flags="-O2 -std=c11 -pthread",
                    extra_libs=["-lm"],
                    timeout=45,
                )
                bg_job.log = (bg_job.log or "") + f"[1. 编译 C 程序库与调参器 ({build_res.get('compiler') or 'gcc'})]\n{build_res.get('log', '')}\n"

                if not build_res["ok"]:
                    bg_job.status = "failed"
                    bg_job.error_reason = (build_res.get("error") or "").strip()[:500] or "自动调参器编译失败"
                    bg_job.completed_at = utc_now_naive()
                    await bg_db.commit()
                    await board_manager.exec_on_board(bg_board, f"rm -rf {shlex.quote(work_dir)}", timeout=5)
                    return

                # 2. 测量全部所选 C 程序的 Solo 单核基线与空转调度开销 O
                init_result["phase"] = f"正在采集 {len(selected_progs)} 款 C 程序的单核 Solo 与空转开销基线..."
                bg_job.result_json = json.dumps(init_result, ensure_ascii=False)
                await bg_db.commit()

                solo_rounds = max(2, req.rounds_per_eval)
                solo_out = await board_manager.exec_on_board(
                    bg_board,
                    f"{shlex.quote(work_dir)}/tuner --solo {solo_rounds} 2>&1",
                    timeout=180,
                )
                bg_job.log += f"\n[2. 单核基线测量]\n{solo_out}\n"
                if solo_out.startswith("错误:"):
                    bg_job.status = "failed"
                    bg_job.error_reason = solo_out
                    bg_job.completed_at = utc_now_naive()
                    await bg_db.commit()
                    return

                solo_baselines: dict[int, dict[str, float]] = {}
                for line in solo_out.splitlines():
                    if line.startswith("__SOLO__"):
                        obj = json.loads(line[len("__SOLO__"):].strip())
                        solo_baselines[int(obj["prog_idx"])] = {
                            "solo_ms": max(0.01, float(obj["solo_ms"])),
                            "overhead_ms": max(0.0, float(obj["overhead_ms"])),
                        }

                if len(solo_baselines) < len(selected_progs):
                    bg_job.status = "failed"
                    bg_job.error_reason = f"部分被测 C 程序未能完成基线运行: {solo_out[:300]}"
                    bg_job.completed_at = utc_now_naive()
                    await bg_db.commit()
                    await board_manager.exec_on_board(bg_board, f"rm -rf {shlex.quote(work_dir)}", timeout=5)
                    return

                for idx, pm in enumerate(prog_meta):
                    pm["solo_ms"] = round(solo_baselines[idx]["solo_ms"], 3)
                    pm["overhead_ms"] = round(solo_baselines[idx]["overhead_ms"], 3)

                archive_by_sig: dict[str, dict[str, Any]] = {}
                eval_history: list[dict[str, Any]] = []
                best_so_far = 1.0

                async def _evaluate_batch(batch_cores: list[list[dict[str, Any]]], stage_tag: str) -> list[dict[str, Any]]:
                    nonlocal best_so_far
                    fresh: list[list[dict[str, Any]]] = []
                    results_out: list[dict[str, Any]] = []
                    for cores in batch_cores:
                        sig = _config_signature(cores)
                        if sig in archive_by_sig:
                            results_out.append(archive_by_sig[sig])
                        elif len(eval_history) + len(fresh) < req.budget:
                            fresh.append(cores)

                    if fresh:
                        cli_args = " ".join(shlex.quote(_encode_candidate_cli_arg(c, bg_cores)) for c in fresh)
                        ev_cmd = f"{shlex.quote(work_dir)}/tuner --eval {req.rounds_per_eval} {cli_args} 2>&1"
                        ev_out = await board_manager.exec_on_board(bg_board, ev_cmd, timeout=300)
                        if ev_out.startswith("错误:"):
                            raise RuntimeError(ev_out)

                        raw_map: dict[tuple[int, int], tuple[float, float]] = {}
                        for line in ev_out.splitlines():
                            if line.startswith("__EVAL__"):
                                obj = json.loads(line[len("__EVAL__"):].strip())
                                raw_map[(int(obj["batch_idx"]), int(obj["prog_idx"]))] = (
                                    float(obj["corun_ms"]),
                                    float(obj.get("temp_c", -1)),
                                )

                        for b_idx, cores in enumerate(fresh):
                            sig = _config_signature(cores)
                            per_prog: list[dict[str, Any]] = []
                            log_slow_sum = 0.0
                            net_pct_sum = 0.0
                            max_temp = -1.0

                            for p_idx in range(len(selected_progs)):
                                corun_ms, tc = raw_map.get((b_idx, p_idx), (solo_baselines[p_idx]["solo_ms"], -1.0))
                                s_ms = solo_baselines[p_idx]["solo_ms"]
                                o_ms = solo_baselines[p_idx]["overhead_ms"]
                                net_ms = max(0.0, corun_ms - o_ms - s_ms)
                                slow = max(0.5, corun_ms / s_ms)
                                net_pct = (net_ms / s_ms) * 100.0
                                log_slow_sum += math.log(max(1.0, slow))
                                net_pct_sum += net_pct
                                if tc > max_temp:
                                    max_temp = tc
                                per_prog.append(
                                    {
                                        "prog_key": selected_progs[p_idx]["key"],
                                        "prog_name": selected_progs[p_idx]["name"],
                                        "solo_ms": round(s_ms, 3),
                                        "corun_ms": round(corun_ms, 3),
                                        "net_delay_ms": round(net_ms, 3),
                                        "slowdown": round(slow, 3),
                                        "net_pct": round(net_pct, 2),
                                    }
                                )

                            geo_slow = round(math.exp(log_slow_sum / len(selected_progs)), 3)
                            mean_net_pct = round(net_pct_sum / len(selected_progs), 2)
                            if geo_slow > best_so_far:
                                best_so_far = geo_slow

                            active_list = [c for c in cores if c.get("enabled")]
                            prims_active = {c["primitive"] for c in active_list}
                            dom_prim = (
                                "hetero"
                                if len(prims_active) >= 2
                                else (next(iter(prims_active)) if prims_active else "idle")
                            )

                            entry = {
                                "eval_index": len(eval_history) + 1,
                                "stage": stage_tag,
                                "sig": sig,
                                "label": _summarize_config_label(cores),
                                "active_cores": len(active_list),
                                "dominant_primitive": dom_prim,
                                "interferers": cores,
                                "geo_slowdown": geo_slow,
                                "best_so_far": best_so_far,
                                "mean_net_pct": mean_net_pct,
                                "max_temp_c": round(max_temp, 1) if max_temp > 0 else None,
                                "per_program": per_prog,
                                "eq_tags": _basic_equivalence_tags(cores, llc_kb),
                            }
                            archive_by_sig[sig] = entry
                            eval_history.append(entry)
                            results_out.append(entry)

                        # 实时持久化最新演化轨迹供前端折线图动态刷新
                        live_snap = {
                            "phase": f"[{stage_tag}] 已评估 {len(eval_history)}/{req.budget} 组多核参数 · 当前最佳平均减速比 {best_so_far}×",
                            "evaluated": len(eval_history),
                            "budget": req.budget,
                            "llc_kb": llc_kb,
                            "bg_cores": bg_cores,
                            "programs": prog_meta,
                            "history": [
                                {k: v for k, v in e.items() if k != "eq_tags"}
                                for e in eval_history
                            ],
                            "top_suite": [],
                            "coverage": {},
                        }
                        bg_job.result_json = json.dumps(live_snap, ensure_ascii=False)
                        await bg_db.commit()

                    return [archive_by_sig[_config_signature(c)] for c in batch_cores if _config_signature(c) in archive_by_sig]

                # ========================================================
                #  按所选论文框架执行自动调参 / 通道矩阵搜索循环
                # ========================================================
                pair_records: list[dict[str, Any]] = []

                if req.mode == "polyrhythm_ga":
                    # [PolyRhythm RTSS 2022] 同构多通道原语独立遗传算法调参
                    homo_seeds: list[list[dict[str, Any]]] = []
                    for prim in PRIMITIVES:
                        proto = _random_core_for_prim(rng, 1, prim, llc_kb, True)
                        homo_seeds.append(
                            [_make_core(cid, True, prim, proto["working_set_kb"], proto["stride_bytes"], proto["access_mode"]) for cid in range(1, bg_cores + 1)]
                        )
                    for i in range(0, len(homo_seeds), 4):
                        if len(eval_history) >= req.budget:
                            break
                        await _evaluate_batch(homo_seeds[i : i + min(4, req.budget - len(eval_history))], "阶段1: 全核同构初始采样")

                    gen = 0
                    ws_choices = [max(64, llc_kb // 4), max(128, llc_kb // 2), llc_kb, llc_kb * 2, llc_kb * 4]
                    stride_choices = [64, 256, 4096, 8192, 16384]
                    while len(eval_history) < req.budget:
                        gen += 1
                        ranked_pool = sorted(archive_by_sig.values(), key=lambda x: x["geo_slowdown"], reverse=True)
                        offspring: list[list[dict[str, Any]]] = []
                        for _ in range(4):
                            pa = ranked_pool[min(len(ranked_pool) - 1, rng.randint(0, max(0, min(3, len(ranked_pool) - 1))))]["interferers"][0]
                            pb = ranked_pool[rng.randrange(len(ranked_pool))]["interferers"][0]
                            prim = pa["primitive"] if rng.random() < 0.7 else rng.choice(PRIMITIVES)
                            ws = pa["working_set_kb"] if rng.random() < 0.5 else pb["working_set_kb"]
                            st = pa["stride_bytes"] if rng.random() < 0.5 else pb["stride_bytes"]
                            md = pa["access_mode"] if rng.random() < 0.5 else pb["access_mode"]
                            if rng.random() < 0.45:
                                ws = rng.choice(ws_choices)
                            if rng.random() < 0.45:
                                st = 4096 if prim == "tlb" else rng.choice(stride_choices)
                            if rng.random() < 0.35:
                                md = rng.choice(MODES)
                            offspring.append([_make_core(cid, True, prim, ws, st, md) for cid in range(1, bg_cores + 1)])
                        prev_cnt = len(eval_history)
                        rem = req.budget - prev_cnt
                        await _evaluate_batch(offspring[: min(4, rem)], f"同构遗传搜索: 第 {gen} 代")
                        if len(eval_history) == prev_cnt:
                            p_rnd = rng.choice(PRIMITIVES)
                            rnd_c = _random_core_for_prim(rng, 1, p_rnd, llc_kb, True)
                            await _evaluate_batch(
                                [[_make_core(cid, True, p_rnd, rnd_c["working_set_kb"], rnd_c["stride_bytes"], rnd_c["access_mode"]) for cid in range(1, bg_cores + 1)]],
                                "同构遗传搜索: 变异跳出",
                            )
                            if len(eval_history) == prev_cnt:
                                break

                elif req.mode == "slow_steady_sa":
                    # [Slow and Steady RTAS 2020] 反预取指针追踪 Enemy + 模拟退火 (Simulated Annealing)
                    ss_prims = ["ss_ptr_chase", "cache", "row_buffer", "bus_coherency"]
                    cur_cores = [_random_core_for_prim(rng, cid, "ss_ptr_chase", llc_kb, True) for cid in range(1, bg_cores + 1)]
                    init_res = await _evaluate_batch([cur_cores], "随机访存退火搜索: 初始采样")
                    cur_score = init_res[0]["geo_slowdown"] if init_res else 1.0
                    temp_sa = 0.28
                    step_idx = 0
                    while len(eval_history) < req.budget:
                        step_idx += 1
                        neighbors: list[list[dict[str, Any]]] = []
                        for _ in range(min(3, req.budget - len(eval_history))):
                            cand = copy.deepcopy(cur_cores)
                            slot = rng.randrange(bg_cores)
                            cand[slot] = _random_core_for_prim(rng, slot + 1, rng.choice(ss_prims), llc_kb, rng.random() < 0.88)
                            if not any(c["enabled"] for c in cand):
                                cand[0]["enabled"] = True
                            neighbors.append(cand)
                        prev_cnt = len(eval_history)
                        evaled = await _evaluate_batch(neighbors, f"随机访存退火搜索: 第 {step_idx} 步 (T={temp_sa:.3f})")
                        if len(eval_history) == prev_cnt or not evaled:
                            break
                        best_nb = max(evaled, key=lambda x: x["geo_slowdown"])
                        delta = best_nb["geo_slowdown"] - cur_score
                        if delta >= 0 or rng.random() < math.exp(delta / max(0.015, temp_sa)):
                            cur_cores = copy.deepcopy(best_nb["interferers"])
                            cur_score = best_nb["geo_slowdown"]
                        temp_sa *= 0.84

                elif req.mode == "tim_channel_mixer":
                    # [TIM DASC 2025] 单通道隔离基线 + 多通道混合耦合协同扫描 (A(M)C 20-193)
                    tim_channels = ["cache", "memory", "row_buffer", "tlb", "ss_ptr_chase", "bus_coherency"]
                    single_matrix: list[list[dict[str, Any]]] = []
                    # 1. 单核单通道单位基线
                    for ch in tim_channels:
                        proto = _random_core_for_prim(rng, 1, ch, llc_kb, True)
                        single_matrix.append(
                            [_make_core(cid, cid == 1, ch, proto["working_set_kb"], proto["stride_bytes"], proto["access_mode"]) for cid in range(1, bg_cores + 1)]
                        )
                    # 2. 全核同构单通道饱和基线
                    for ch in tim_channels[:4]:
                        proto = _random_core_for_prim(rng, 1, ch, llc_kb, True)
                        single_matrix.append(
                            [_make_core(cid, True, ch, proto["working_set_kb"], proto["stride_bytes"], proto["access_mode"]) for cid in range(1, bg_cores + 1)]
                        )
                    half_b = max(4, int(round(req.budget * 0.55)))
                    for i in range(0, len(single_matrix), 4):
                        if len(eval_history) >= half_b:
                            break
                        rem = half_b - len(eval_history)
                        await _evaluate_batch(single_matrix[i : i + min(4, rem)], "阶段1: 单通道独立基线采样")

                    # 3. 多通道跨核正交组合与占空比混合耦合
                    combo_recipes = [
                        ["cache", "row_buffer", "tlb"],
                        ["ss_ptr_chase", "row_buffer", "bus_coherency"],
                        ["memory", "row_buffer", "tlb"],
                        ["tim_duty_mixer", "bus_coherency", "cache"],
                        ["memory", "memory", "cache"],
                        ["ss_ptr_chase", "tlb", "cache"],
                    ]
                    combo_matrix: list[list[dict[str, Any]]] = []
                    for rec_prims in combo_recipes:
                        cores = [
                            _random_core_for_prim(rng, cid, rec_prims[(cid - 1) % len(rec_prims)], llc_kb, True)
                            for cid in range(1, bg_cores + 1)
                        ]
                        combo_matrix.append(cores)
                    while len(combo_matrix) < max(0, req.budget - len(eval_history)):
                        picks = rng.sample(EXTENDED_PRIMITIVES, k=min(bg_cores, 3))
                        combo_matrix.append(
                            [_random_core_for_prim(rng, cid, picks[(cid - 1) % len(picks)], llc_kb, True) for cid in range(1, bg_cores + 1)]
                        )
                    for i in range(0, len(combo_matrix), 4):
                        if len(eval_history) >= req.budget:
                            break
                        rem = req.budget - len(eval_history)
                        await _evaluate_batch(combo_matrix[i : i + min(4, rem)], "阶段2: 多通道混合组合采样")

                else:
                    # [MuCoTest ISSTA / Peak Slowdown] 原语分组并行演化 + 未饱和双工作点单参数对比补全
                    stage1_budget = req.budget if req.mode == "peak_slowdown" else max(4, int(round(req.budget * 0.6)))
                    groups = _seed_grouped_populations(rng, bg_cores, llc_kb)

                    seed_batch: list[list[dict[str, Any]]] = []
                    for p in PRIMITIVES:
                        seed_batch.extend(groups[p])
                    for i in range(0, len(seed_batch), 4):
                        if len(eval_history) >= stage1_budget:
                            break
                        await _evaluate_batch(seed_batch[i : i + 4], "阶段1: 多通道分组演化")

                    gen = 0
                    while len(eval_history) < stage1_budget:
                        gen += 1
                        offspring_batch: list[list[dict[str, Any]]] = []
                        all_archived = sorted(archive_by_sig.values(), key=lambda x: x["geo_slowdown"], reverse=True)
                        for idx_p, prim in enumerate(PRIMITIVES):
                            grp_pool = [
                                c for c in all_archived if any(ic["enabled"] and ic["primitive"] == prim for ic in c["interferers"])
                            ] or all_archived
                            pa = grp_pool[0]["interferers"]
                            neighbor_prim = PRIMITIVES[(idx_p + 1) % len(PRIMITIVES)]
                            nb_pool = [
                                c
                                for c in all_archived
                                if any(ic["enabled"] and ic["primitive"] == neighbor_prim for ic in c["interferers"])
                            ] or all_archived
                            pb = nb_pool[min(len(nb_pool) - 1, rng.randint(0, 1))]["interferers"]

                            force_3c = (idx_p % 2 == 0)
                            child = _mutate_and_crossover(rng, pa, pb, prim, llc_kb, force_all_cores=force_3c)
                            offspring_batch.append(child)

                        rem = stage1_budget - len(eval_history)
                        await _evaluate_batch(offspring_batch[: min(4, rem)], f"阶段1: 第 {gen} 代交叉演化")
                        if rem == stage1_budget - len(eval_history):
                            rand_extra = [
                                [_random_core_for_prim(rng, cid, rng.choice(EXTENDED_PRIMITIVES), llc_kb, True) for cid in range(1, bg_cores + 1)]
                            ]
                            await _evaluate_batch(rand_extra, "阶段1: 随机探索")
                            if rem == stage1_budget - len(eval_history):
                                break

                    # Stage 2: 双工作点单参数对比补全 (仅 mucotest_suite 模式)
                    if req.mode == "mucotest_suite" and len(eval_history) < req.budget:
                        archived_list = list(archive_by_sig.values())
                        unsat_cands = [
                            c for c in archived_list if c["active_cores"] <= min(2, bg_cores) and 1.03 <= c["geo_slowdown"] <= 1.65
                        ]
                        if unsat_cands:
                            unsat_base = copy.deepcopy(unsat_cands[0]["interferers"])
                        else:
                            unsat_base = [
                                _make_core(cid, cid <= min(2, bg_cores), "cache", max(128, llc_kb // 2), 64, "write")
                                for cid in range(1, bg_cores + 1)
                            ]
                        high_base = copy.deepcopy(max(archived_list, key=lambda x: x["geo_slowdown"])["interferers"])

                        contrast_defs = _build_contrastive_pairs(unsat_base, high_base, llc_kb)
                        to_eval_Stage2: list[list[dict[str, Any]]] = []
                        for _, ca, cb in contrast_defs:
                            to_eval_Stage2.extend([ca, cb])

                        for i in range(0, len(to_eval_Stage2), 4):
                            if len(eval_history) >= req.budget:
                                break
                            rem = req.budget - len(eval_history)
                            await _evaluate_batch(to_eval_Stage2[i : i + min(4, rem)], "阶段2: 未饱和单参数对比采样")

                        for p_tag, ca, cb in contrast_defs:
                            sa, sb = _config_signature(ca), _config_signature(cb)
                            ea, eb = archive_by_sig.get(sa), archive_by_sig.get(sb)
                            if ea and eb:
                                max_rel_diff = 0.0
                                for idx_prog in range(len(selected_progs)):
                                    ta = ea["per_program"][idx_prog]["corun_ms"]
                                    tb = eb["per_program"][idx_prog]["corun_ms"]
                                    denom = max(0.01, min(ta, tb))
                                    rel = abs(tb - ta) / denom * 100.0
                                    if rel > max_rel_diff:
                                        max_rel_diff = rel
                                pair_records.append(
                                    {
                                        "tag": p_tag,
                                        "sig_a": sa,
                                        "sig_b": sb,
                                        "syntactic": True,
                                        "observable": max_rel_diff >= 3.0,
                                        "max_rel_diff_pct": round(max_rel_diff, 2),
                                    }
                                )

                # 清理板端 /dev/shm 临时二进制
                await board_manager.exec_on_board(bg_board, f"rm -rf {shlex.quote(work_dir)}", timeout=8)

                # Stage 3: 优选 Top-K 配置并计算完整充分性指标
                all_cands = list(archive_by_sig.values())
                top_k = _select_top_k_suite(all_cands, pair_records, min(req.suite_size_k, len(all_cands)), llc_kb, req.mode)

                union_eq: set[str] = set()
                for c in all_cands:
                    union_eq.update(c["eq_tags"])

                syn_pairs = len(pair_records)
                obs_pairs = sum(1 for pr in pair_records if pr["observable"])
                syn_total = len(union_eq) + syn_pairs
                obs_total = len(union_eq) + obs_pairs
                masking_pct = round(((syn_pairs - obs_pairs) / syn_pairs) * 100.0, 1) if syn_pairs > 0 else 0.0

                clean_top_k = [{k: v for k, v in item.items() if k != "eq_tags"} for item in top_k]
                clean_hist = [{k: v for k, v in item.items() if k != "eq_tags"} for item in eval_history]
                tim_coupling = analyze_tim_channel_coupling(
                    [
                        {
                            "label": item["label"],
                            "interferers": item["interferers"],
                            "slowdown": item["geo_slowdown"],
                            "net_pct": item["mean_net_pct"],
                        }
                        for item in clean_hist
                    ]
                )

                final_payload = {
                    "phase": f"自动调参完成！共评估 {len(eval_history)} 组配置，优选出 Top-{len(clean_top_k)} 干扰配置，峰值减速 {best_so_far}×",
                    "evaluated": len(eval_history),
                    "budget": req.budget,
                    "llc_kb": llc_kb,
                    "bg_cores": bg_cores,
                    "programs": prog_meta,
                    "history": clean_hist,
                    "top_suite": clean_top_k,
                    "tim_coupling": tim_coupling,
                    "coverage": {
                        "basic_eq_covered": len(union_eq),
                        "basic_eq_total": 12,
                        "syntactic_pairs": syn_pairs,
                        "observable_pairs": obs_pairs,
                        "syntactic_total_pct": round((syn_total / 20.0) * 100.0, 1),
                        "observable_total_pct": round((obs_total / 20.0) * 100.0, 1),
                        "masking_rate_pct": masking_pct,
                        "primitive_entropy": _compute_primitive_entropy(clean_top_k),
                        "peak_geo_slowdown": best_so_far,
                    },
                }

                bg_job.result_json = json.dumps(final_payload, ensure_ascii=False)
                bg_job.status = "completed"
                bg_job.completed_at = utc_now_naive()
                await bg_db.commit()

                await record_audit_log(
                    bg_db,
                    user_id,
                    username,
                    "contention:autotune",
                    board_id=board_id,
                    board_name=board_name,
                    details=f"job_id={job_id} mode={req.mode} progs={len(selected_progs)} evals={len(eval_history)} peak={best_so_far}x",
                )
        except asyncio.CancelledError:
            await board_manager.disconnect(board_id)
            async with async_session_factory() as c_db:
                cj = await c_db.get(AutoTuneJob, job_id)
                if cj:
                    cj.status = "failed"
                    cj.error_reason = "已由用户手动中止自动调参"
                    cj.completed_at = utc_now_naive()
                    await c_db.commit()
            raise
        except Exception as exc:
            async with async_session_factory() as e_db:
                ej = await e_db.get(AutoTuneJob, job_id)
                if ej:
                    ej.status = "failed"
                    ej.error_reason = str(exc)
                    ej.completed_at = utc_now_naive()
                    await e_db.commit()
        finally:
            _active_autotune_tasks.pop(job_id, None)
            await _release_lock()

    _active_autotune_tasks[job_id] = asyncio.create_task(_tuner_worker())
    return job
