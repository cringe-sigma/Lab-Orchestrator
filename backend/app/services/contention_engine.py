"""多核共享存储干扰 C11 代码生成器、异步实板配对测量引擎与去极值统计分析器（免 PMU）"""
from __future__ import annotations

import asyncio
import json
import math
import shlex
from typing import Any
from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import async_session_factory
from app.models.board import Board, BoardStatus
from app.models.user import User
from app.models.contention_run import ContentionRun
from app.models.audit_log import record_audit_log
from app.services.board_manager import board_manager
from app.services.board_discovery import parse_hw_info_json
from app.services.scheduler import utc_now_naive, verify_board_exclusive_access


class CoreInterfererConfig(BaseModel):
    core_id: int = Field(ge=1, le=31)
    enabled: bool = True
    primitive: str = "cache"          # cache | memory | row_buffer | tlb | custom_c
    working_set_kb: int = Field(default=1024, ge=16, le=65536)
    stride_bytes: int = Field(default=64, ge=8, le=65536)
    access_mode: str = "write"        # write | read | random | read_write
    custom_c_code: str = ""           # 当 primitive == 'custom_c' 时的循环体内 C 代码


class VictimWorkloadConfig(BaseModel):
    kind: str = "sliding_window_2d"   # sliding_window_2d | pointer_chase_lat | stream_triad | page_table_walk | custom_c | shell_cmd
    working_set_kb: int = Field(default=1024, ge=32, le=65536)
    iterations: int = Field(default=4, ge=1, le=500)
    custom_c_code: str = ""           # 当 kind == 'custom_c' 时的 Core 0 被测 C 循环体
    shell_command: str = ""           # 当 kind == 'shell_cmd' 时在 Core 0 执行的外部命令


class ContentionExperimentSpec(BaseModel):
    name: str = "多核异构争用实测"
    board_id: int
    rounds: int = Field(default=6, ge=3, le=16)
    victim: VictimWorkloadConfig = Field(default_factory=VictimWorkloadConfig)
    interferers: list[CoreInterfererConfig] = Field(default_factory=list)
    override_full_c_source: str = ""


# 内置被测核 (Core 0) 代表性基准程序模板与预设干扰场景
VICTIM_TEMPLATES: list[dict[str, Any]] = [
    {
        "key": "sliding_window_2d",
        "label": "2D 滑动窗口视差规约 (类 disparity · LLC 容量与脏行回写敏感)",
        "default_kb": 1024,
        "default_iters": 4,
        "channels": ["LLC 容量复用", "缓存行写回"],
    },
    {
        "key": "pointer_chase_lat",
        "label": "跨行随机指针追踪 (类图遍历 BFS/B-Tree · 行缓冲与访存延迟敏感)",
        "default_kb": 2048,
        "default_iters": 12,
        "channels": ["DRAM 行缓冲", "LLC 缺失延迟"],
    },
    {
        "key": "stream_triad",
        "label": "连续访存带宽流 Stream Triad (内存控制器队列与总线带宽敏感)",
        "default_kb": 4096,
        "default_iters": 16,
        "channels": ["片上总线带宽", "DRAM 读写队列"],
    },
    {
        "key": "page_table_walk",
        "label": "跨百页稀疏页表扫描 (类 SQLite/LMDB 页寻址 · TLB 页表遍历敏感)",
        "default_kb": 4096,
        "default_iters": 45,
        "channels": ["L1/L2 dTLB", "页表遍历访存"],
    },
    {
        "key": "custom_c",
        "label": "✍️ 自定义编写 Core 0 被测 C 内核代码",
        "default_kb": 1024,
        "default_iters": 15,
        "channels": ["用户自定义访存路径"],
    },
    {
        "key": "shell_cmd",
        "label": "🖥️ 运行板端已有二进制程序命令 (taskset -c 0)",
        "default_kb": 1024,
        "default_iters": 1,
        "channels": ["真实应用程序端到端耗时"],
    },
]

PRIMITIVE_CATALOG: list[dict[str, Any]] = [
    {
        "key": "cache",
        "label": "Cache 缓存写驱逐",
        "color": "#e53935",
        "target_hw": "Shared LLC (L2/L3)",
        "desc": "以缓存行或跨页步长持续改写工作集，驱逐共享末级缓存并触发脏行回写",
    },
    {
        "key": "memory",
        "label": "Memory 主存带宽流",
        "color": "#1e88e5",
        "target_hw": "Interconnect Bus & MC",
        "desc": "以 ≥2×C_LLC 大工作集顺序只读或只写流占满内存控制器请求队列",
    },
    {
        "key": "row_buffer",
        "label": "Row-Buffer 行缓冲冲突",
        "color": "#fb8c00",
        "target_hw": "DRAM Bank Row Buffer",
        "desc": "按大步长或伪随机跨行访问同一 DRAM Bank 不同行，诱发高频预充电与激活延迟",
    },
    {
        "key": "tlb",
        "label": "TLB 页表驱逐",
        "color": "#8e24aa",
        "target_hw": "MMU / Shared TLB Walk",
        "desc": "以 4KiB 跨页步长高频跳跃数百个虚拟页，迫使硬件页表遍历器争抢共享缓存带宽",
    },
    {
        "key": "custom_c",
        "label": "✍️ 自定义 C 干扰函数",
        "color": "#00897b",
        "target_hw": "Custom Memory Pattern",
        "desc": "直接为该核心编写要植入执行的 C 语言并发干扰循环体",
    },
]


def get_scenario_presets(llc_kb: int = 1024, total_cores: int = 4) -> list[dict[str, Any]]:
    """根据当前板卡自动识别的 C_LLC 容量与核数，生成自适应多核争用预设方案"""
    bg_count = max(1, min(total_cores - 1, 7))
    half_llc = max(64, llc_kb // 2)
    full_llc = max(128, llc_kb)
    two_llc = max(512, llc_kb * 2)

    def _pad_cores(specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for cid in range(1, bg_count + 1):
            found = next((x for x in specs if x["core_id"] == cid), None)
            if found:
                out.append(found)
            else:
                out.append(
                    {
                        "core_id": cid,
                        "enabled": False,
                        "primitive": "cache",
                        "working_set_kb": full_llc,
                        "stride_bytes": 64,
                        "access_mode": "write",
                        "custom_c_code": "",
                    }
                )
        return out

    return [
        {
            "key": "hetero_triad",
            "name": "🔥 三维异构复合争用 (Cache + Row-Buffer + TLB)",
            "desc": f"以 C_LLC={llc_kb}KiB 归一化：Core 1 缓存脏行驱逐 + Core 2 随机跨行冲突 + Core 3 512页 TLB 遍历",
            "interferers": _pad_cores(
                [
                    {
                        "core_id": 1,
                        "enabled": True,
                        "primitive": "cache",
                        "working_set_kb": full_llc,
                        "stride_bytes": 64,
                        "access_mode": "write",
                        "custom_c_code": "",
                    },
                    {
                        "core_id": 2,
                        "enabled": bg_count >= 2,
                        "primitive": "row_buffer",
                        "working_set_kb": two_llc,
                        "stride_bytes": 8192,
                        "access_mode": "random",
                        "custom_c_code": "",
                    },
                    {
                        "core_id": 3,
                        "enabled": bg_count >= 3,
                        "primitive": "tlb",
                        "working_set_kb": 2048,
                        "stride_bytes": 4096,
                        "access_mode": "read_write",
                        "custom_c_code": "",
                    },
                ]
            ),
        },
        {
            "key": "homo_cache_storm",
            "name": "⚡ 三核同构共享缓存写风暴 (3× Cache Write)",
            "desc": f"全部后台核同时对 {full_llc}KiB 共享末级缓存执行 64B 缓存行连续改写，探测峰值回写压力",
            "interferers": _pad_cores(
                [
                    {
                        "core_id": cid,
                        "enabled": cid <= 3,
                        "primitive": "cache",
                        "working_set_kb": full_llc,
                        "stride_bytes": 64,
                        "access_mode": "write",
                        "custom_c_code": "",
                    }
                    for cid in range(1, bg_count + 1)
                ]
            ),
        },
        {
            "key": "single_core_unsat",
            "name": "🎯 单核未饱和局部争用 (1-Core In-LLC)",
            "desc": f"仅激活 Core 1 运行 {half_llc}KiB (0.5×C_LLC) 缓存内争用，避开内存控制器带宽饱和区",
            "interferers": _pad_cores(
                [
                    {
                        "core_id": 1,
                        "enabled": True,
                        "primitive": "cache",
                        "working_set_kb": half_llc,
                        "stride_bytes": 64,
                        "access_mode": "write",
                        "custom_c_code": "",
                    }
                ]
            ),
        },
        {
            "key": "dram_bus_saturation",
            "name": "🌊 主存控制器带宽饱和压测 (Beyond-LLC Write Stream)",
            "desc": f"多核并发 {two_llc}KiB (2×C_LLC) 超缓存写流 + 随机行缓冲跳跃，复现总线队列打满场景",
            "interferers": _pad_cores(
                [
                    {
                        "core_id": 1,
                        "enabled": True,
                        "primitive": "memory",
                        "working_set_kb": two_llc,
                        "stride_bytes": 64,
                        "access_mode": "write",
                        "custom_c_code": "",
                    },
                    {
                        "core_id": 2,
                        "enabled": bg_count >= 2,
                        "primitive": "memory",
                        "working_set_kb": two_llc,
                        "stride_bytes": 64,
                        "access_mode": "write",
                        "custom_c_code": "",
                    },
                    {
                        "core_id": 3,
                        "enabled": bg_count >= 3,
                        "primitive": "row_buffer",
                        "working_set_kb": two_llc,
                        "stride_bytes": 16384,
                        "access_mode": "random",
                        "custom_c_code": "",
                    },
                ]
            ),
        },
    ]


# ================================================================
#  C11 逐核绑定 + 栅栏同步 + 三相配对计时源码生成器
# ================================================================


def _generate_core_interferer_fn(cfg: CoreInterfererConfig) -> str:
    cid = cfg.core_id
    if not cfg.enabled:
        return f"""
static void interferer_core_{cid}(uint8_t *buf, size_t len, volatile int *phase_flag) {{
    (void)buf; (void)len;
    while (*phase_flag == 2) {{
        struct timespec ts = {{0, 2000000}};
        nanosleep(&ts, NULL);
    }}
}}
"""

    if cfg.primitive == "custom_c" and cfg.custom_c_code.strip():
        user_body = cfg.custom_c_code.strip()
        return f"""
/* Core {cid}: 用户自定义植入的干扰程序 */
static void interferer_core_{cid}(uint8_t *buf, size_t len, volatile int *phase_flag) {{
    uint64_t sink = 0;
    while (*phase_flag == 2) {{
        {user_body}
    }}
    g_prevent_opt += sink;
}}
"""

    stride = max(8, cfg.stride_bytes)
    mode = cfg.access_mode

    if cfg.primitive == "row_buffer" and mode == "random":
        return f"""
/* Core {cid}: Row-Buffer 同 Bank 伪随机跨行冲突 (working_set={cfg.working_set_kb}KiB, stride={stride}B) */
static void interferer_core_{cid}(uint8_t *buf, size_t len, volatile int *phase_flag) {{
    size_t slots = len / {stride};
    if (slots < 2) slots = 2;
    uint32_t rng = {0x9E3779B9 ^ (cid * 1315423911) & 0xFFFFFFFF}u;
    uint64_t acc = 0;
    while (*phase_flag == 2) {{
        for (size_t step = 0; step < 4096; ++step) {{
            rng ^= rng << 13;
            rng ^= rng >> 17;
            rng ^= rng << 5;
            size_t idx = ((size_t)(rng % slots)) * {stride};
            buf[idx] = (uint8_t)(buf[idx] + 1);
            acc += buf[idx];
        }}
    }}
    g_prevent_opt += acc;
}}
"""

    if cfg.primitive == "tlb":
        page_stride = max(4096, stride)
        return f"""
/* Core {cid}: TLB 页表驱逐原语 (working_set={cfg.working_set_kb}KiB, page_stride={page_stride}B) */
static void interferer_core_{cid}(uint8_t *buf, size_t len, volatile int *phase_flag) {{
    uint64_t acc = 0;
    size_t step_sz = {page_stride};
    while (*phase_flag == 2) {{
        for (size_t off = 0; off < len; off += step_sz) {{
            buf[off] ^= 0x5Au;
            acc += buf[off];
        }}
    }}
    g_prevent_opt += acc;
}}
"""

    if mode == "read":
        return f"""
/* Core {cid}: {cfg.primitive} 顺序只读带宽流 (working_set={cfg.working_set_kb}KiB, stride={stride}B) */
static void interferer_core_{cid}(uint8_t *buf, size_t len, volatile int *phase_flag) {{
    uint64_t acc = 0;
    while (*phase_flag == 2) {{
        for (size_t i = 0; i < len; i += {stride}) {{
            acc += buf[i];
        }}
    }}
    g_prevent_opt += acc;
}}
"""

    if mode == "read_write":
        return f"""
/* Core {cid}: {cfg.primitive} 读改写混合流 (working_set={cfg.working_set_kb}KiB, stride={stride}B) */
static void interferer_core_{cid}(uint8_t *buf, size_t len, volatile int *phase_flag) {{
    uint64_t acc = 0;
    while (*phase_flag == 2) {{
        for (size_t i = 0; i < len; i += {stride}) {{
            uint8_t v = buf[i] + 3u;
            buf[i] = v;
            acc += v;
        }}
    }}
    g_prevent_opt += acc;
}}
"""

    return f"""
/* Core {cid}: {cfg.primitive} 高压连续/跨步写驱逐 (working_set={cfg.working_set_kb}KiB, stride={stride}B) */
static void interferer_core_{cid}(uint8_t *buf, size_t len, volatile int *phase_flag) {{
    uint8_t tick = 1;
    while (*phase_flag == 2) {{
        for (size_t i = 0; i < len; i += {stride}) {{
            buf[i] = (uint8_t)(buf[i] + tick);
        }}
        tick++;
    }}
    g_prevent_opt += tick;
}}
"""


def _generate_victim_fn(victim: VictimWorkloadConfig) -> str:
    iters = max(1, victim.iterations)
    if victim.kind == "shell_cmd" and victim.shell_command.strip():
        escaped_cmd = json.dumps(f"taskset -c 0 {victim.shell_command.strip()}")
        return f"""
static uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    (void)vbuf; (void)vlen;
    int rc = system({escaped_cmd});
    return (uint64_t)(rc == 0 ? 1 : rc);
}}
"""

    if victim.kind == "custom_c" and victim.custom_c_code.strip():
        return f"""
/* Core 0: 用户自定义被测任务内核 */
static uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    uint64_t checksum = 0;
    int iters = {iters};
    for (int rep = 0; rep < iters; ++rep) {{
        {victim.custom_c_code.strip()}
    }}
    return checksum;
}}
"""

    if victim.kind == "pointer_chase_lat":
        return f"""
/* Core 0: 跨缓存行随机指针追踪 (探测 LLC 缺失与 DRAM 行缓冲延迟) */
static uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    size_t n_nodes = vlen / 64;
    if (n_nodes < 16) n_nodes = 16;
    uint32_t *next_idx = (uint32_t *)vbuf;
    static int initialized = 0;
    if (!initialized) {{
        for (size_t i = 0; i < n_nodes; ++i) {{
            next_idx[i * 16] = (uint32_t)((i * 7919u + 104729u) % n_nodes);
        }}
        initialized = 1;
    }}
    uint32_t cur = 0;
    uint64_t sum = 0;
    for (int rep = 0; rep < {iters}; ++rep) {{
        for (size_t step = 0; step < n_nodes; ++step) {{
            cur = next_idx[cur * 16];
            sum += cur;
        }}
    }}
    return sum;
}}
"""

    if victim.kind == "stream_triad":
        return f"""
/* Core 0: 连续访存带宽流 Stream Triad (A[i] = B[i] + 3 * C[i]) */
static uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    size_t n = (vlen / sizeof(uint64_t)) / 3;
    if (n < 64) n = 64;
    uint64_t *a = (uint64_t *)vbuf;
    uint64_t *b = a + n;
    uint64_t *c = b + n;
    uint64_t sum = 0;
    for (int rep = 0; rep < {iters}; ++rep) {{
        for (size_t i = 0; i < n; ++i) {{
            a[i] = b[i] + 3ULL * c[i] + (uint64_t)rep;
        }}
        sum += a[n / 2];
    }}
    return sum;
}}
"""

    if victim.kind == "page_table_walk":
        return f"""
/* Core 0: 跨百页稀疏页表探测 (探测 dTLB 容量与页表遍历阻塞) */
static uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    uint64_t sum = 0;
    for (int rep = 0; rep < {iters * 12}; ++rep) {{
        for (size_t off = 0; off < vlen; off += 4096) {{
            uint8_t val = vbuf[off + ((rep * 64) & 511)];
            vbuf[off + ((rep * 64) & 511)] = (uint8_t)(val + 1);
            sum += val;
        }}
    }}
    return sum;
}}
"""

    # Default: sliding_window_2d (disparity-like 2D window reduction)
    return f"""
/* Core 0: 2D 滑动窗口视差规约基准 (类 disparity 局部性复用与缓存容量敏感内核) */
static uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    size_t half = vlen / 2;
    uint8_t *left = vbuf;
    uint8_t *right = vbuf + half;
    size_t width = 256;
    size_t rows = half / width;
    if (rows < 8) rows = 8;
    uint64_t sad_acc = 0;
    for (int rep = 0; rep < {iters}; ++rep) {{
        for (size_t r = 2; r + 2 < rows; ++r) {{
            for (size_t c = 2; c + 18 < width; ++c) {{
                uint32_t win = 0;
                for (int dy = -1; dy <= 1; ++dy) {{
                    size_t base = (r + dy) * width + c;
                    for (int dx = 0; dx < 8; ++dx) {{
                        int diff = (int)left[base + dx] - (int)right[base + dx + (rep & 7)];
                        win += (uint32_t)(diff < 0 ? -diff : diff);
                    }}
                }}
                left[r * width + c] = (uint8_t)((win & 0xFF) ^ left[r * width + c]);
                sad_acc += win;
            }}
        }}
    }}
    return sad_acc;
}}
"""


def generate_contention_c_source(spec: ContentionExperimentSpec) -> str:
    """生成完整、自包含、免 PMU 的 C11 逐核亲和性绑定与配对争用测量程序"""
    if spec.override_full_c_source.strip():
        return spec.override_full_c_source

    sorted_cores = sorted(spec.interferers, key=lambda c: c.core_id)
    if not sorted_cores:
        sorted_cores = [
            CoreInterfererConfig(core_id=1, enabled=True, primitive="cache", working_set_kb=1024, stride_bytes=64, access_mode="write")
        ]

    per_core_fns = "\n".join(_generate_core_interferer_fn(c) for c in sorted_cores)
    victim_fn = _generate_victim_fn(spec.victim)

    dispatch_cases = "\n".join(
        f"        case {c.core_id}: interferer_core_{c.core_id}(w->buf, w->buf_len, &g_phase); break;"
        for c in sorted_cores
    )
    worker_init_entries = "\n".join(
        f"    workers[{idx}].core_id = {c.core_id}; workers[{idx}].enabled = {1 if c.enabled else 0}; "
        f"workers[{idx}].buf_len = (size_t){c.working_set_kb} * 1024ULL;"
        for idx, c in enumerate(sorted_cores)
    )
    num_workers = len(sorted_cores)

    return f"""/*
 * Lab-Orchestrator Auto-Generated Multicore Contention Runner (C11, PMU-Free)
 * 实验名称: {spec.name}
 * 配对轮数: {spec.rounds} 轮 (每轮依次配对测量 Solo -> Idle-BG 调度开销 O -> Co-Run 争用耗时)
 * 被测核心: Core 0 ({spec.victim.kind}, working_set={spec.victim.working_set_kb}KiB, iters={spec.victim.iterations})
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

static volatile uint64_t g_prevent_opt = 0;
/* g_phase: 0 = 休眠等待(Solo), 1 = 后台空转基线(Idle-BG), 2 = 并发内存争用(Co-Run), -1 = 退出 */
static volatile int g_phase = 0;
static volatile int g_ready_workers = 0;
static volatile int g_active_corun = 0;

typedef struct {{
    int core_id;
    int enabled;
    size_t buf_len;
    uint8_t *buf;
    pthread_t tid;
}} worker_ctx_t;

static void pin_current_thread(int core_id) {{
    long nprocs = sysconf(_SC_NPROCESSORS_ONLN);
    if (nprocs > 0 && core_id >= nprocs) {{
        core_id = (int)(core_id % nprocs);
    }}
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

static double read_chip_temp_c(void) {{
    FILE *fp = fopen("/sys/class/thermal/thermal_zone0/temp", "r");
    if (!fp) return -1.0;
    long raw = 0;
    if (fscanf(fp, "%ld", &raw) != 1) {{
        fclose(fp);
        return -1.0;
    }}
    fclose(fp);
    return (double)raw / 1000.0;
}}

{per_core_fns}

{victim_fn}

static void *worker_entry(void *arg) {{
    worker_ctx_t *w = (worker_ctx_t *)arg;
    pin_current_thread(w->core_id);
    __atomic_fetch_add(&g_ready_workers, 1, __ATOMIC_SEQ_CST);

    while (1) {{
        int ph = __atomic_load_n(&g_phase, __ATOMIC_SEQ_CST);
        if (ph == -1) break;
        if (ph == 0 || !w->enabled) {{
            struct timespec ts = {{0, 1000000}}; /* 1ms 静默休眠 */
            nanosleep(&ts, NULL);
            continue;
        }}
        if (ph == 1) {{
            /* 后台线程存活但不访问共享缓存与内存层次，剥离多进程存在本身的固定调度开销 O */
            struct timespec ts = {{0, 500000}};
            nanosleep(&ts, NULL);
            continue;
        }}
        if (ph == 2) {{
            __atomic_fetch_add(&g_active_corun, 1, __ATOMIC_SEQ_CST);
            switch (w->core_id) {{
{dispatch_cases}
                default: break;
            }}
            __atomic_fetch_sub(&g_active_corun, 1, __ATOMIC_SEQ_CST);
        }}
    }}
    return NULL;
}}

int main(void) {{
    pin_current_thread(0);

    size_t vlen = (size_t){spec.victim.working_set_kb} * 1024ULL;
    uint8_t *vbuf = (uint8_t *)aligned_alloc(4096, ((vlen + 4095ULL) / 4096ULL) * 4096ULL);
    if (!vbuf) {{
        fprintf(stderr, "无法分配 Core 0 被测缓冲区 (%zu bytes)\\n", vlen);
        return 2;
    }}
    for (size_t i = 0; i < vlen; i += 64) vbuf[i] = (uint8_t)(i * 13u + 7u);

    worker_ctx_t workers[{num_workers}];
    memset(workers, 0, sizeof(workers));
{worker_init_entries}

    for (int i = 0; i < {num_workers}; ++i) {{
        size_t alloc_sz = ((workers[i].buf_len + 4095ULL) / 4096ULL) * 4096ULL;
        workers[i].buf = (uint8_t *)aligned_alloc(4096, alloc_sz);
        if (!workers[i].buf) {{
            fprintf(stderr, "无法分配 Core %d 干扰缓冲区\\n", workers[i].core_id);
            return 2;
        }}
        memset(workers[i].buf, 0xA5 + i, alloc_sz);
        pthread_create(&workers[i].tid, NULL, worker_entry, &workers[i]);
    }}

    while (g_ready_workers < {num_workers}) {{
        struct timespec ts = {{0, 1000000}};
        nanosleep(&ts, NULL);
    }}

    /* 预热 Core 0 被测缓冲区页映射，消除首次缺页异常干扰 */
    g_prevent_opt += run_victim_core0(vbuf, vlen);

    for (int r = 1; r <= {spec.rounds}; ++r) {{
        /* 1. Solo 单核隔离基线（先确保上一轮后台干扰核已全部退出内存循环） */
        __atomic_store_n(&g_phase, 0, __ATOMIC_SEQ_CST);
        while (__atomic_load_n(&g_active_corun, __ATOMIC_SEQ_CST) > 0) {{
            struct timespec wait_drain = {{0, 500000}};
            nanosleep(&wait_drain, NULL);
        }}
        struct timespec settle = {{0, 6000000}}; /* 6ms 静默稳定 */
        nanosleep(&settle, NULL);
        double t0 = now_ms();
        g_prevent_opt += run_victim_core0(vbuf, vlen);
        double solo_ms = now_ms() - t0;

        /* 2. Idle-Background 后台空转开销基线 */
        __atomic_store_n(&g_phase, 1, __ATOMIC_SEQ_CST);
        nanosleep(&settle, NULL);
        double t1 = now_ms();
        g_prevent_opt += run_victim_core0(vbuf, vlen);
        double idle_bg_ms = now_ms() - t1;
        double overhead_ms = idle_bg_ms > solo_ms ? (idle_bg_ms - solo_ms) : 0.0;

        /* 3. Co-Run 并发共享存储争用实测 */
        __atomic_store_n(&g_phase, 2, __ATOMIC_SEQ_CST);
        struct timespec warmup = {{0, 8000000}}; /* 8ms 让后台核打满各自访存通道 */
        nanosleep(&warmup, NULL);
        double t2 = now_ms();
        g_prevent_opt += run_victim_core0(vbuf, vlen);
        double corun_ms = now_ms() - t2;

        __atomic_store_n(&g_phase, 0, __ATOMIC_SEQ_CST);
        while (__atomic_load_n(&g_active_corun, __ATOMIC_SEQ_CST) > 0) {{
            struct timespec wait_drain = {{0, 500000}};
            nanosleep(&wait_drain, NULL);
        }}
        double net_delay_ms = corun_ms - overhead_ms - solo_ms;
        if (net_delay_ms < 0.0) net_delay_ms = 0.0;
        double slowdown = solo_ms > 0.0001 ? (corun_ms / solo_ms) : 1.0;
        double temp_c = read_chip_temp_c();

        printf("__MUCO_ROUND__ {{\\"round\\":%d,\\"solo_ms\\":%.4f,\\"idle_bg_ms\\":%.4f,\\"overhead_ms\\":%.4f,\\"corun_ms\\":%.4f,\\"net_delay_ms\\":%.4f,\\"slowdown\\":%.4f,\\"temp_c\\":%.1f}}\\n",
               r, solo_ms, idle_bg_ms, overhead_ms, corun_ms, net_delay_ms, slowdown, temp_c);
        fflush(stdout);
    }}

    __atomic_store_n(&g_phase, -1, __ATOMIC_SEQ_CST);
    for (int i = 0; i < {num_workers}; ++i) {{
        pthread_join(workers[i].tid, NULL);
        free(workers[i].buf);
    }}
    free(vbuf);
    return 0;
}}
"""


# ================================================================
#  去极值配对统计计算（无需外部重型科学计算库）
# ================================================================


def _trimmed_slice(vals: list[float]) -> tuple[list[float], list[int]]:
    """当样本轮数 >= 5 时，剔除最高与最低各 1 次极值，返回 (保留序列, 被剔除的原始下标列表)"""
    n = len(vals)
    if n < 5:
        return list(vals), []
    indexed = sorted(enumerate(vals), key=lambda x: x[1])
    trimmed_indices = [indexed[0][0], indexed[-1][0]]
    kept = [v for idx, v in enumerate(vals) if idx not in trimmed_indices]
    return kept, trimmed_indices


def _normal_two_sided_p(t_abs: float, df: int) -> float:
    """基于正态/Student-t 尾概率近似计算双侧 p 值（免 scipy 依赖）"""
    if df <= 0 or t_abs <= 0:
        return 1.0
    # Peizer-Pratt t -> z 近似，对 df >= 2 精度优于 1e-3
    z = math.sqrt(df * math.log(1.0 + (t_abs * t_abs) / df)) * (1.0 - 1.0 / (4.0 * df + 1.0))
    return max(0.0, min(1.0, math.erfc(z / math.sqrt(2.0))))


def compute_contention_summary(rounds_data: list[dict[str, Any]]) -> dict[str, Any]:
    if not rounds_data:
        return {}

    solos = [float(r["solo_ms"]) for r in rounds_data]
    overheads = [float(r["overhead_ms"]) for r in rounds_data]
    coruns = [float(r["corun_ms"]) for r in rounds_data]
    net_delays = [float(r["net_delay_ms"]) for r in rounds_data]
    temps = [float(r["temp_c"]) for r in rounds_data if float(r.get("temp_c", -1)) > 0]

    # 按净干扰延迟排序做配对去极值（确保同一轮配对关系不拆散）
    _, dropped_idx = _trimmed_slice(net_delays)
    kept_indices = [i for i in range(len(rounds_data)) if i not in dropped_idx]

    k_solo = [solos[i] for i in kept_indices]
    k_ovh = [overheads[i] for i in kept_indices]
    k_corun = [coruns[i] for i in kept_indices]
    k_net = [net_delays[i] for i in kept_indices]

    def _mean(arr: list[float]) -> float:
        return sum(arr) / len(arr) if arr else 0.0

    def _std(arr: list[float]) -> float:
        if len(arr) < 2:
            return 0.0
        m = _mean(arr)
        return math.sqrt(sum((x - m) ** 2 for x in arr) / (len(arr) - 1))

    m_solo = _mean(k_solo)
    m_ovh = _mean(k_ovh)
    m_corun = _mean(k_corun)
    m_net = _mean(k_net)
    sd_net = _std(k_net)

    n_k = len(k_net)
    if n_k >= 2 and sd_net > 1e-9:
        t_stat = m_net / (sd_net / math.sqrt(n_k))
        p_val = _normal_two_sided_p(abs(t_stat), n_k - 1)
    elif n_k >= 2 and m_net > 0:
        t_stat = 99.0
        p_val = 0.0001
    else:
        t_stat = 0.0
        p_val = 1.0

    slowdown = (m_corun / m_solo) if m_solo > 1e-6 else 1.0
    rel_net_pct = ((m_net / m_solo) * 100.0) if m_solo > 1e-6 else 0.0

    return {
        "total_rounds": len(rounds_data),
        "trimmed_rounds": n_k,
        "dropped_round_numbers": [rounds_data[i]["round"] for i in dropped_idx],
        "solo_mean_ms": round(m_solo, 3),
        "overhead_mean_ms": round(m_ovh, 3),
        "corun_mean_ms": round(m_corun, 3),
        "net_delay_mean_ms": round(m_net, 3),
        "net_delay_std_ms": round(sd_net, 3),
        "slowdown_ratio": round(slowdown, 3),
        "net_delay_pct": round(rel_net_pct, 2),
        "t_stat": round(t_stat, 3),
        "p_value": round(p_val, 5),
        "significant_3pct": bool(p_val < 0.05 and abs(rel_net_pct) >= 3.0),
        "max_temp_c": round(max(temps), 1) if temps else None,
        "thermal_safe": (max(temps) < 65.0) if temps else True,
    }


# ================================================================
#  异步实板部署、编译与配对执行调度
# ================================================================

_active_contention_tasks: dict[int, asyncio.Task] = {}


def is_contention_running(run_id: int) -> bool:
    t = _active_contention_tasks.get(run_id)
    return t is not None and not t.done()


async def stop_contention_run(run_id: int) -> bool:
    t = _active_contention_tasks.get(run_id)
    if t is None or t.done():
        return False
    t.cancel()
    try:
        await asyncio.wait_for(asyncio.shield(t), timeout=4.0)
    except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
        pass
    return True


async def launch_contention_measurement(
    db: AsyncSession,
    spec: ContentionExperimentSpec,
    user: User,
) -> ContentionRun:
    """前置校验排他锁并创建后台多核争用实测任务（零盲目重试，编译/连接报错直接回传）"""
    board = await db.get(Board, spec.board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="目标开发板不存在或已停用")

    await verify_board_exclusive_access(db, board, user, require_booking=True)

    auto_locked = False
    if board.locked_by is None:
        board.locked_by = user.id
        board.locked_at = utc_now_naive()
        if board.status == BoardStatus.ONLINE.value:
            board.status = BoardStatus.BUSY.value
        hw = parse_hw_info_json(board.hw_info)
        hw["polling_paused_for_lock"] = True
        board.hw_info = json.dumps(hw, ensure_ascii=False)
        auto_locked = True

    c_source = generate_contention_c_source(spec)
    run_row = ContentionRun(
        user_id=user.id,
        board_id=board.id,
        name=spec.name.strip() or "多核争用测量",
        status="running",
        config_json=spec.model_dump_json(),
        generated_code=c_source,
        metrics_json=json.dumps({"rounds": [], "summary": {}, "phase": "正在向开发板 /dev/shm 部署并编译 C11 多核程序..."}, ensure_ascii=False),
        log="",
        error_reason="",
        created_at=utc_now_naive(),
    )
    db.add(run_row)
    await db.commit()
    await db.refresh(run_row)

    run_id = run_row.id
    board_id = board.id
    board_name = board.name
    user_id = user.id
    username = user.username

    async def _release_lock() -> None:
        if not auto_locked:
            return
        try:
            async with async_session_factory() as clean_db:
                b = await clean_db.get(Board, board_id)
                if b and b.locked_by == user_id:
                    b.locked_by = None
                    b.locked_at = None
                    if b.status == BoardStatus.BUSY.value:
                        b.status = BoardStatus.ONLINE.value
                    hw = parse_hw_info_json(b.hw_info)
                    hw["polling_paused_for_lock"] = False
                    b.hw_info = json.dumps(hw, ensure_ascii=False)
                    await clean_db.commit()
        except Exception:
            pass

    async def _bg_measure() -> None:
        work_dir = f"/dev/shm/lab_muco_{run_id}"
        try:
            async with async_session_factory() as bg_db:
                bg_run = await bg_db.get(ContentionRun, run_id)
                bg_board = await bg_db.get(Board, board_id)
                if not bg_run or not bg_board:
                    return

                # 1. 在 /dev/shm 创建内存工作目录、写入 C11 源码并用 gcc -O2 -pthread 编译（失败立即报错不重试）
                heredoc_delim = f"__EOF_MUCO_{run_id}__"
                deploy_and_compile_cmd = (
                    f"mkdir -p {shlex.quote(work_dir)} && "
                    f"cat <<'{heredoc_delim}' > {shlex.quote(work_dir)}/runner.c\n"
                    f"{c_source}\n"
                    f"{heredoc_delim}\n"
                    f"gcc -O2 -std=c11 -pthread {shlex.quote(work_dir)}/runner.c -o {shlex.quote(work_dir)}/runner 2>&1 && "
                    f"echo '__COMPILE_OK__'"
                )
                compile_out = await board_manager.exec_on_board(bg_board, deploy_and_compile_cmd, timeout=30)
                bg_run.log = (bg_run.log or "") + f"[1. 部署与编译 /dev/shm]\n{compile_out}\n"

                if "__COMPILE_OK__" not in compile_out:
                    reason = compile_out.strip()[:500] or "板端 gcc 编译失败（请检查自定义 C 代码语法或板端是否安装 gcc）"
                    bg_run.status = "failed"
                    bg_run.error_reason = reason
                    bg_run.completed_at = utc_now_naive()
                    bg_run.metrics_json = json.dumps({"rounds": [], "summary": {}, "phase": "编译或连接失败"}, ensure_ascii=False)
                    await bg_db.commit()
                    await board_manager.exec_on_board(bg_board, f"rm -rf {shlex.quote(work_dir)}", timeout=5)
                    return

                bg_run.metrics_json = json.dumps(
                    {"rounds": [], "summary": {}, "phase": f"编译成功，正在执行 {spec.rounds} 轮配对测量 (Solo / 空转基线 / 多核并发)..."},
                    ensure_ascii=False,
                )
                await bg_db.commit()

                # 2. 执行多轮配对测量并采集结构化结果
                exec_cmd = f"{shlex.quote(work_dir)}/runner 2>&1; RC=$?; rm -rf {shlex.quote(work_dir)}; exit $RC"
                run_out = await board_manager.exec_on_board(bg_board, exec_cmd, timeout=600)
                bg_run.log = (bg_run.log or "") + f"\n[2. 实板配对运行输出]\n{run_out}\n"

                if run_out.startswith("错误:"):
                    bg_run.status = "failed"
                    bg_run.error_reason = run_out
                    bg_run.completed_at = utc_now_naive()
                    await bg_db.commit()
                    return

                rounds_parsed: list[dict[str, Any]] = []
                for line in run_out.splitlines():
                    if line.startswith("__MUCO_ROUND__"):
                        raw_json = line[len("__MUCO_ROUND__"):].strip()
                        try:
                            rounds_parsed.append(json.loads(raw_json))
                        except ValueError:
                            pass

                if not rounds_parsed:
                    bg_run.status = "failed"
                    bg_run.error_reason = f"未解析到有效测量轮次输出: {run_out.strip()[:300]}"
                    bg_run.completed_at = utc_now_naive()
                    await bg_db.commit()
                    return

                summary = compute_contention_summary(rounds_parsed)
                bg_run.metrics_json = json.dumps(
                    {
                        "rounds": rounds_parsed,
                        "summary": summary,
                        "phase": f"已完成全部 {len(rounds_parsed)} 轮配对实测",
                    },
                    ensure_ascii=False,
                )
                bg_run.status = "completed"
                bg_run.completed_at = utc_now_naive()
                await bg_db.commit()

                await record_audit_log(
                    bg_db,
                    user_id,
                    username,
                    "contention:run",
                    board_id=board_id,
                    board_name=board_name,
                    details=(
                        f"run_id={run_id} '{bg_run.name}' rounds={len(rounds_parsed)} "
                        f"slowdown={summary.get('slowdown_ratio')}x net_delay={summary.get('net_delay_mean_ms')}ms"
                    ),
                )
        except asyncio.CancelledError:
            await board_manager.disconnect(board_id)
            async with async_session_factory() as c_db:
                c_run = await c_db.get(ContentionRun, run_id)
                if c_run:
                    c_run.status = "failed"
                    c_run.error_reason = "已由用户手动中止测量"
                    c_run.completed_at = utc_now_naive()
                    await c_db.commit()
            raise
        except Exception as exc:
            async with async_session_factory() as e_db:
                e_run = await e_db.get(ContentionRun, run_id)
                if e_run:
                    e_run.status = "failed"
                    e_run.error_reason = f"测量异常: {exc}"
                    e_run.completed_at = utc_now_naive()
                    await e_db.commit()
        finally:
            _active_contention_tasks.pop(run_id, None)
            await _release_lock()

    _active_contention_tasks[run_id] = asyncio.create_task(_bg_measure())
    return run_row
