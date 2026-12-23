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
from app.services.code_param_tags import inject_tag_params_into_c_body
from app.services.gcc_opt_inspector import gcc_flags_to_pragma_tokens, sanitize_gcc_flags
from app.services.paper_analytics import compute_pmu_resource_topology, compute_slow_and_steady_stats
from app.services.scheduler import utc_now_naive, verify_board_exclusive_access


class CoreInterfererConfig(BaseModel):
    core_id: int = Field(ge=0, le=31)
    enabled: bool = True
    # synthetic | real
    source_mode: str = "synthetic"
    # cache | memory | row_buffer | tlb | ss_ptr_chase | bus_coherency | tim_duty_mixer | asm_micro | custom_c | real_prog | shell_cmd
    primitive: str = "cache"
    working_set_kb: int = Field(default=1024, ge=4, le=65536)
    stride_bytes: int = Field(default=64, ge=1, le=65536)
    access_mode: str = "write"        # write | read | random | read_write
    duty_pct: int = Field(default=100, ge=1, le=100)  # 占空比强度控制 (1%~100%)
    custom_c_code: str = ""           # 当 primitive in ('custom_c', 'real_prog') 时的循环体内 C 代码
    real_prog_key: str = ""           # 当加载程序库真实程序作为干扰源时的标识键
    real_prog_label: str = ""         # 真实干扰程序显示名
    shell_command: str = ""           # 当 primitive == 'shell_cmd' 时在该核并发执行的板端可执行命令
    tag_params: dict[str, Any] = Field(default_factory=dict)  # C 源码 @param 标签动态参数覆盖值


class VictimWorkloadConfig(BaseModel):
    core_id: int = Field(default=0, ge=0, le=31)       # 任意物理核均可作为被测计时核 (默认 CPU 0)
    source_mode: str = "real"                          # real (真实基准/板端命令) | synthetic (合成原语作为被测探针)
    # sliding_window_2d | pointer_chase_lat | stream_triad | page_table_walk | custom_c | shell_cmd
    # 或全部合成原语: cache | memory | row_buffer | tlb | ss_ptr_chase | bus_coherency | tim_duty_mixer | asm_micro
    kind: str = "sliding_window_2d"
    prog_key: str = ""                # 程序库来源键 (如 builtin:disparity_sad)
    prog_label: str = ""              # 被测程序显示名
    working_set_kb: int = Field(default=1024, ge=4, le=65536)
    iterations: int = Field(default=4, ge=1, le=500)
    stride_bytes: int = Field(default=64, ge=1, le=65536)
    access_mode: str = "write"        # 合成原语作为被测探针时的访问模式
    duty_pct: int = Field(default=100, ge=1, le=100)
    custom_c_code: str = ""           # 当 kind == 'custom_c' 时的被测 C 循环体
    shell_command: str = ""           # 当 kind == 'shell_cmd' 时在被测核执行的外部命令
    compile_flags: str = "-O2"        # 被测核程序独立 GCC 优化参数 (-O0/-O1/-O2/-O3/-Os/-Ofast 等)
    tag_params: dict[str, Any] = Field(default_factory=dict)  # 被测 C 源码 @param 标签动态参数覆盖值


class ContentionExperimentSpec(BaseModel):
    name: str = "多核异构争用实测"
    board_id: int
    rounds: int = Field(default=6, ge=3, le=20)
    framework_profile: str = "mucotest"  # mucotest | tim | polyrhythm | slow_steady
    collect_pmu: bool = False            # 可选：若板端支持 Linux perf stat 则同步采集硬件事件佐证
    victim: VictimWorkloadConfig = Field(default_factory=VictimWorkloadConfig)
    interferers: list[CoreInterfererConfig] = Field(default_factory=list)
    override_full_c_source: str = ""


# 内置被测核 (CPU 0) 代表性基准程序模板与预设干扰场景
VICTIM_TEMPLATES: list[dict[str, Any]] = [
    {
        "key": "sliding_window_2d",
        "label": "二维滑窗图像规约 (共享缓存敏感)",
        "default_kb": 1024,
        "default_iters": 4,
        "channels": ["共享末级缓存容量", "脏缓存行写回"],
    },
    {
        "key": "pointer_chase_lat",
        "label": "随机链表指针访存 (行缓冲与延迟敏感)",
        "default_kb": 2048,
        "default_iters": 12,
        "channels": ["DRAM 行缓冲", "缓存缺失延迟"],
    },
    {
        "key": "stream_triad",
        "label": "连续数组流式读写 (主存带宽敏感)",
        "default_kb": 4096,
        "default_iters": 16,
        "channels": ["片上内存总线带宽", "DRAM 读写队列"],
    },
    {
        "key": "page_table_walk",
        "label": "跨页稀疏内存访问 (TLB页表敏感)",
        "default_kb": 4096,
        "default_iters": 45,
        "channels": ["TLB 页表缓存", "硬件页表遍历"],
    },
    {
        "key": "custom_c",
        "label": "自定义被测 C 程序",
        "default_kb": 1024,
        "default_iters": 15,
        "channels": ["用户自定义访存循环"],
    },
    {
        "key": "shell_cmd",
        "label": "板端可执行程序",
        "default_kb": 1024,
        "default_iters": 1,
        "channels": ["外部应用程序端到端耗时"],
    },
]

PRIMITIVE_CATALOG: list[dict[str, Any]] = [
    {
        "key": "cache",
        "label": "共享缓存写入干扰",
        "color": "#b91c1c",
        "target_hw": "共享末级缓存 (LLC)",
        "desc": "按缓存行步长持续写入工作集，替换共享末级缓存并触发脏缓存行写回主存",
        "param_ranges": {
            "working_set_kb": {"min": 4, "max": 65536, "step": 1, "default": 1024, "unit": "KiB", "recommended": "1×C_LLC (0.5×~2×C_LLC)"},
            "stride_bytes": {"min": 1, "max": 65536, "step": 1, "default": 64, "unit": "B", "recommended": "元素级 1/4/8/16/32 B · 缓存行 ★64 B · 跨页 4096 B"},
            "access_mode": {"options": ["write", "read_write", "read", "random"], "default": "write"},
            "duty_pct": {"min": 1, "max": 100, "step": 1, "default": 100, "unit": "%", "recommended": "★100% (或 50%~75%)"},
        },
    },
    {
        "key": "memory",
        "label": "主存连续带宽干扰",
        "color": "#1d4ed8",
        "target_hw": "片上内存总线与内存控制器",
        "desc": "以 ≥2×C_LLC 大工作集顺序连续读写，穿透末级缓存并占满内存控制器请求队列",
        "param_ranges": {
            "working_set_kb": {"min": 4, "max": 65536, "step": 1, "default": 2048, "unit": "KiB", "recommended": "★2×C_LLC (2×~4×C_LLC 穿透缓存)"},
            "stride_bytes": {"min": 1, "max": 65536, "step": 1, "default": 64, "unit": "B", "recommended": "元素级 4/8/16/32 B 或缓存行 ★64 B"},
            "access_mode": {"options": ["write", "read", "read_write", "random"], "default": "write"},
            "duty_pct": {"min": 1, "max": 100, "step": 1, "default": 100, "unit": "%", "recommended": "★100% (满载压测)"},
        },
    },
    {
        "key": "row_buffer",
        "label": "DRAM 跨行访问冲突",
        "color": "#b45309",
        "target_hw": "DRAM 存储体与行缓冲",
        "desc": "跨越 DRAM 行边界交替读写同一存储体不同行，引发高频行预充电与行激活延迟",
        "param_ranges": {
            "working_set_kb": {"min": 4, "max": 65536, "step": 1, "default": 2048, "unit": "KiB", "recommended": "★2×C_LLC (2×~4×C_LLC)"},
            "stride_bytes": {"min": 1, "max": 65536, "step": 1, "default": 8192, "unit": "B", "recommended": "★8192 B (备选 16384 B 跨 DRAM 行)"},
            "access_mode": {"options": ["random", "write"], "default": "random"},
            "duty_pct": {"min": 1, "max": 100, "step": 1, "default": 100, "unit": "%", "recommended": "★100%"},
        },
    },
    {
        "key": "tlb",
        "label": "TLB 跨页表访问",
        "color": "#6d28d9",
        "target_hw": "MMU / TLB 页表缓存",
        "desc": "以 4KiB 页面步长跨越数百个内存页，制造大量 TLB 缺失与硬件页表遍历",
        "param_ranges": {
            "working_set_kb": {"min": 4, "max": 65536, "step": 1, "default": 2048, "unit": "KiB", "recommended": "★2048~4096 KiB (512~1024 张 4K页)"},
            "stride_bytes": {"min": 1, "max": 65536, "step": 1, "default": 4096, "unit": "B", "recommended": "★4096 B (每张 4KiB 页访问 1 次)"},
            "access_mode": {"options": ["read_write", "write", "read"], "default": "read_write"},
            "duty_pct": {"min": 1, "max": 100, "step": 1, "default": 100, "unit": "%", "recommended": "★100%"},
        },
    },
    {
        "key": "ss_ptr_chase",
        "label": "随机链表指针访存",
        "color": "#92400e",
        "target_hw": "共享缓存缺失队列",
        "desc": "构造随机单环链表依序解引用，使下一次访存地址依赖当前读取结果，抑制硬件预取器",
        "param_ranges": {
            "working_set_kb": {"min": 4, "max": 65536, "step": 1, "default": 1024, "unit": "KiB", "recommended": "★1×~2×C_LLC"},
            "stride_bytes": {"min": 4, "max": 4096, "step": 4, "default": 64, "unit": "B", "recommended": "★64 B (行内槽位可设 4/8/16/32 B)"},
            "access_mode": {"options": ["random", "read_write", "write", "read"], "default": "random"},
            "duty_pct": {"min": 1, "max": 100, "step": 1, "default": 100, "unit": "%", "recommended": "★100%"},
        },
    },
    {
        "key": "bus_coherency",
        "label": "多核原子锁总线争用",
        "color": "#0369a1",
        "target_hw": "多核缓存一致性互连总线",
        "desc": "多核对共享缓存行并发执行原子读改写，触发跨核缓存一致性监听与失效广播",
        "param_ranges": {
            "working_set_kb": {"min": 4, "max": 65536, "step": 1, "default": 512, "unit": "KiB", "recommended": "★0.5×~1×C_LLC (+共享缓存行)"},
            "stride_bytes": {"min": 1, "max": 65536, "step": 1, "default": 64, "unit": "B", "recommended": "★64 B (可调 1~4096 B)"},
            "access_mode": {"options": ["read_write"], "default": "read_write"},
            "duty_pct": {"min": 1, "max": 100, "step": 1, "default": 100, "unit": "%", "recommended": "★100%"},
        },
    },
    {
        "key": "tim_duty_mixer",
        "label": "占空比可调混合访存",
        "color": "#0f766e",
        "target_hw": "共享缓存与内存带宽",
        "desc": "交替执行访存突发与空转暂停，通过占空比调节后台核对共享内存带宽的占用比例",
        "param_ranges": {
            "working_set_kb": {"min": 4, "max": 65536, "step": 1, "default": 2048, "unit": "KiB", "recommended": "★2×C_LLC"},
            "stride_bytes": {"min": 1, "max": 65536, "step": 1, "default": 64, "unit": "B", "recommended": "★64 B (可调 1~4096 B)"},
            "access_mode": {"options": ["write", "read_write"], "default": "write"},
            "duty_pct": {"min": 1, "max": 100, "step": 1, "default": 75, "unit": "%", "recommended": "★75% (避开带宽完全饱和)"},
        },
    },
    {
        "key": "asm_micro",
        "label": "缓存行强制刷回 (ARM64)",
        "color": "#be185d",
        "target_hw": "缓存刷新与内存屏障队列",
        "desc": "通过 ARM64 dc civac 缓存清理失效指令与 dsb ish 内存屏障直接向一致性总线发送刷回请求",
        "param_ranges": {
            "working_set_kb": {"min": 4, "max": 65536, "step": 1, "default": 1024, "unit": "KiB", "recommended": "★1×C_LLC (512~2048 KiB)"},
            "stride_bytes": {"min": 8, "max": 65536, "step": 8, "default": 64, "unit": "B", "recommended": "★64 B (支持 8/16/32/64~4096 B)"},
            "access_mode": {"options": ["write", "read_write", "random", "read"], "default": "write"},
            "duty_pct": {"min": 1, "max": 100, "step": 1, "default": 100, "unit": "%", "recommended": "★100%"},
        },
    },
    {
        "key": "custom_c",
        "label": "自定义 C 干扰程序",
        "color": "#334155",
        "target_hw": "自定义访存与汇编循环",
        "desc": "直接为该后台核心编写 C11 或内联汇编循环体",
        "param_ranges": {
            "working_set_kb": {"min": 4, "max": 65536, "step": 1, "default": 1024, "unit": "KiB", "recommended": "★1×C_LLC (len = KiB × 1024)"},
            "stride_bytes": {"min": 1, "max": 65536, "step": 1, "default": 64, "unit": "B", "recommended": "★任意字节步长 1~65536 B"},
            "access_mode": {"options": ["custom_code"], "default": "custom_code"},
            "duty_pct": {"min": 1, "max": 100, "step": 1, "default": 100, "unit": "%", "recommended": "★100%"},
        },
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
            "name": "三核异构混合干扰 (缓存 + 跨行 + TLB)",
            "desc": f"按 C_LLC={llc_kb}KiB 配置：CPU 1 共享缓存写入 + CPU 2 DRAM 跨行冲突 + CPU 3 512页 TLB 跨页表访问",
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
            "name": "三核共享缓存写入干扰",
            "desc": f"全部后台核同时对 {full_llc}KiB 共享末级缓存执行 64B 步长连续写入，测试缓存写回带宽压力",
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
            "name": "单核轻量缓存写入 (半缓存)",
            "desc": f"仅启用 CPU 1 运行 {half_llc}KiB (0.5×C_LLC) 缓存内写入，避免内存带宽饱和",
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
            "name": "多核主存带宽与跨行满载压测",
            "desc": f"多核并发 {two_llc}KiB (2×C_LLC) 主存连续带宽写入 + DRAM 跨行访问冲突，测试内存控制器满队列延迟",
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
                        "duty_pct": 100,
                        "custom_c_code": "",
                    },
                ]
            ),
        },
        {
            "key": "ss_anti_prefetch_enemy",
            "name": "三核随机链表指针访存",
            "desc": f"以 {two_llc}KiB 随机单环链表解引用抑制硬件预取器，制造持续的缓存缺失请求",
            "interferers": _pad_cores(
                [
                    {
                        "core_id": cid,
                        "enabled": cid <= 3,
                        "primitive": "ss_ptr_chase",
                        "working_set_kb": two_llc,
                        "stride_bytes": 64,
                        "access_mode": "read_write",
                        "duty_pct": 100,
                        "custom_c_code": "",
                    }
                    for cid in range(1, bg_count + 1)
                ]
            ),
        },
        {
            "key": "polyrhythm_dual_row_tlb",
            "name": "DRAM 跨行冲突与 TLB 跨页并发",
            "desc": "双核跨 DRAM 行交替读写叠加单核 512 页 TLB 跨页表访问",
            "interferers": _pad_cores(
                [
                    {
                        "core_id": 1,
                        "enabled": True,
                        "primitive": "row_buffer",
                        "working_set_kb": two_llc,
                        "stride_bytes": 8192,
                        "access_mode": "random",
                        "duty_pct": 100,
                        "custom_c_code": "",
                    },
                    {
                        "core_id": 2,
                        "enabled": bg_count >= 2,
                        "primitive": "row_buffer",
                        "working_set_kb": two_llc,
                        "stride_bytes": 16384,
                        "access_mode": "random",
                        "duty_pct": 100,
                        "custom_c_code": "",
                    },
                    {
                        "core_id": 3,
                        "enabled": bg_count >= 3,
                        "primitive": "tlb",
                        "working_set_kb": 2048,
                        "stride_bytes": 4096,
                        "access_mode": "read_write",
                        "duty_pct": 100,
                        "custom_c_code": "",
                    },
                ]
            ),
        },
        {
            "key": "tim_coherency_mixer",
            "name": "原子锁总线争用与 75% 占空比混合访存",
            "desc": "组合多核共享缓存行原子锁争用与 75% 占空比可调混合访存",
            "interferers": _pad_cores(
                [
                    {
                        "core_id": 1,
                        "enabled": True,
                        "primitive": "bus_coherency",
                        "working_set_kb": half_llc,
                        "stride_bytes": 64,
                        "access_mode": "read_write",
                        "duty_pct": 100,
                        "custom_c_code": "",
                    },
                    {
                        "core_id": 2,
                        "enabled": bg_count >= 2,
                        "primitive": "tim_duty_mixer",
                        "working_set_kb": two_llc,
                        "stride_bytes": 4096,
                        "access_mode": "read_write",
                        "duty_pct": 75,
                        "custom_c_code": "",
                    },
                    {
                        "core_id": 3,
                        "enabled": bg_count >= 3,
                        "primitive": "cache",
                        "working_set_kb": full_llc,
                        "stride_bytes": 64,
                        "access_mode": "write",
                        "duty_pct": 100,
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

    if cfg.primitive == "shell_cmd" and cfg.shell_command.strip():
        escaped_cmd = json.dumps(f"taskset -c {cid} {cfg.shell_command.strip()} >/dev/null 2>&1")
        return f"""
/* Core {cid}: 真实外部可执行程序并发共运行干扰源 (taskset -c {cid}) */
static void interferer_core_{cid}(uint8_t *buf, size_t len, volatile int *phase_flag) {{
    (void)buf; (void)len;
    uint64_t runs = 0;
    while (*phase_flag == 2) {{
        int rc = system({escaped_cmd});
        runs += (rc == 0 ? 1ULL : 2ULL);
    }}
    g_prevent_opt += runs;
}}
"""

    if (cfg.primitive in ("custom_c", "real_prog") or getattr(cfg, "source_mode", "synthetic") == "real") and cfg.custom_c_code.strip():
        user_body = inject_tag_params_into_c_body(cfg.custom_c_code.strip(), cfg.tag_params)
        is_real_lib = getattr(cfg, "source_mode", "synthetic") == "real" or cfg.primitive == "real_prog"
        role_desc = (
            f"真实基准程序并发共运行 [{cfg.real_prog_label or cfg.real_prog_key or 'Real Benchmark'}]"
            if is_real_lib
            else "用户自定义植入的干扰程序（支持 @param 标签宏参数动态注入）"
        )
        return f"""
/* Core {cid}: {role_desc} (working_set={cfg.working_set_kb}KiB) */
static void interferer_core_{cid}(uint8_t *buf, size_t len, volatile int *phase_flag) {{
    uint8_t *vbuf = buf;
    size_t vlen = len;
    uint64_t sink = 0;
    uint64_t checksum = 0;
    int rep = 0;
    (void)vbuf; (void)vlen; (void)rep;
    while (*phase_flag == 2) {{
        {user_body}
        rep = (rep + 1) & 1023;
    }}
    g_prevent_opt += sink + checksum;
}}
"""

    stride = max(1, cfg.stride_bytes)
    mode = cfg.access_mode
    duty = max(1, min(100, getattr(cfg, "duty_pct", 100)))

    if cfg.primitive == "asm_micro":
        asm_step = max(8, (stride // 8) * 8)
        return f"""
/* Core {cid}: [ASM Micro-Arch] 跨架构内联汇编微架构直驱原语 (working_set={cfg.working_set_kb}KiB, stride={asm_step}B, mode="{mode}", duty={duty}%) */
static void interferer_core_{cid}(uint8_t *buf, size_t len, volatile int *phase_flag) {{
    uint64_t acc = 0;
    size_t step_b = {asm_step};
    int pause_spins = ((100 - {duty}) * 2200) / ({duty} > 0 ? {duty} : 100);
    while (*phase_flag == 2) {{
        for (size_t off = 0; off + 64 <= len; off += step_b) {{
            uint8_t *ptr = buf + off;
#if defined(__aarch64__)
            if ({1 if mode == "read_write" else 0}) {{
                /* ARMv8 LL/SC 独占监视器争用 + DSB ISH 内部共享域屏障 */
                uint64_t tmp_v = 0;
                uint32_t st_ok = 0;
                __asm__ volatile(
                    "1:\\n\\t"
                    "ldaxr %0, [%2]\\n\\t"
                    "add   %0, %0, #1\\n\\t"
                    "stlxr %w1, %0, [%2]\\n\\t"
                    "cbnz  %w1, 1b\\n\\t"
                    : "=&r"(tmp_v), "=&r"(st_ok)
                    : "r"(&g_shared_coherency[(off >> 6) & 63])
                    : "memory"
                );
                acc += tmp_v;
            }} else if ({1 if mode == "read" else 0}) {{
                /* ARMv8 强数据依赖加载 + ISHLD 加载屏障，抑制乱序重叠 */
                uint64_t ld_v = 0;
                __asm__ volatile(
                    "ldr %0, [%1]\\n\\t"
                    "dsb ishld\\n\\t"
                    : "=r"(ld_v)
                    : "r"(ptr)
                    : "memory"
                );
                acc += ld_v;
            }} else if ({1 if mode == "random" else 0}) {{
                /* ARMv8 STNP 非临时双字流写 + DC CIVAC 强制刷出至 PoC 主存 */
                uint64_t v0 = acc + off + 1ULL, v1 = (acc ^ 0x5A5A5A5AULL);
                __asm__ volatile(
                    "stnp %0, %1, [%2]\\n\\t"
                    "dc   civac, %2\\n\\t"
                    "dsb  ish\\n\\t"
                    :
                    : "r"(v0), "r"(v1), "r"(ptr)
                    : "memory"
                );
                acc += 1ULL;
            }} else {{
                /* ARMv8 STR 脏写 + DC CIVAC 清理并失效缓存行至一致性点 (PoC) */
                uint64_t w_val = acc + 1ULL;
                __asm__ volatile(
                    "str %0, [%1]\\n\\t"
                    "dc  civac, %1\\n\\t"
                    "dsb ish\\n\\t"
                    :
                    : "r"(w_val), "r"(ptr)
                    : "memory"
                );
                acc = w_val;
            }}
#elif defined(__x86_64__)
            uint64_t x_val = 1ULL;
            __asm__ volatile(
                "lock xaddq %0, (%1)\\n\\t"
                "clflush (%1)\\n\\t"
                "mfence\\n\\t"
                : "+r"(x_val)
                : "r"(ptr)
                : "memory"
            );
            acc += x_val;
#else
            __atomic_fetch_add((uint64_t *)ptr, 1ULL, __ATOMIC_SEQ_CST);
            acc += ptr[0];
#endif
        }}
        for (volatile int p = 0; p < pause_spins; ++p) {{
            __asm__ volatile("" ::: "memory");
        }}
    }}
    g_prevent_opt += acc;
}}
"""

    if cfg.primitive == "ss_ptr_chase":
        slot_b = max(4, (stride // 4) * 4)
        slot_u32 = max(1, slot_b // 4)
        write_stmt = f"if ({slot_u32} > 1) ring[cur * {slot_u32} + 1] += 1u;" if mode in ("write", "read_write") else ""
        return f"""
/* Core {cid}: [Slow & Steady RTAS'20] 单环 Fisher-Yates 反硬件预取随机指针追踪 (working_set={cfg.working_set_kb}KiB, slot_stride={slot_b}B) */
static void interferer_core_{cid}(uint8_t *buf, size_t len, volatile int *phase_flag) {{
    size_t n_lines = len / {slot_b};
    if (n_lines < 16) n_lines = 16;
    uint32_t *ring = (uint32_t *)buf;
    static int ring_init_{cid} = 0;
    if (!ring_init_{cid}) {{
        uint32_t *perm = (uint32_t *)malloc(n_lines * sizeof(uint32_t));
        if (perm) {{
            for (size_t i = 0; i < n_lines; ++i) perm[i] = (uint32_t)i;
            uint32_t seed = {0x6C078965 ^ (cid * 2654435761) & 0xFFFFFFFF}u;
            for (size_t i = n_lines - 1; i > 0; --i) {{
                seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5;
                size_t j = (size_t)(seed % (i + 1));
                uint32_t tmp = perm[i]; perm[i] = perm[j]; perm[j] = tmp;
            }}
            for (size_t i = 0; i + 1 < n_lines; ++i) ring[perm[i] * {slot_u32}] = perm[i + 1];
            ring[perm[n_lines - 1] * {slot_u32}] = perm[0];
            free(perm);
        }} else {{
            for (size_t i = 0; i < n_lines; ++i) ring[i * {slot_u32}] = (uint32_t)((i * 7919u + 1u) % n_lines);
        }}
        ring_init_{cid} = 1;
    }}
    uint32_t cur = 0;
    uint64_t acc = 0;
    while (*phase_flag == 2) {{
        for (size_t step = 0; step < 4096; ++step) {{
            cur = ring[cur * {slot_u32}];
            {write_stmt}
            acc += cur;
        }}
    }}
    g_prevent_opt += acc;
}}
"""

    if cfg.primitive == "bus_coherency":
        return f"""
/* Core {cid}: [TIM DASC'25 / S&S] 跨核共享缓存行原子锁与一致性窥探总线压力 (working_set={cfg.working_set_kb}KiB) */
static void interferer_core_{cid}(uint8_t *buf, size_t len, volatile int *phase_flag) {{
    uint64_t acc = 0;
    size_t off = 0;
    while (*phase_flag == 2) {{
        for (size_t s = 0; s < 512; ++s) {{
            size_t cl = (s + {cid}) & 63;
            acc += __atomic_fetch_add(&g_shared_coherency[cl * 8], 1ULL, __ATOMIC_ACQ_REL);
            off = (off + {stride}) % len;
            buf[off] ^= (uint8_t)acc;
        }}
    }}
    g_prevent_opt += acc;
}}
"""

    if cfg.primitive == "tim_duty_mixer":
        active_burst = duty * 24
        pause_burst = (100 - duty) * 60
        return f"""
/* Core {cid}: [TIM DASC'25] 占空比步进多通道混合器 (duty={duty}%, working_set={cfg.working_set_kb}KiB, stride={stride}B) */
static void interferer_core_{cid}(uint8_t *buf, size_t len, volatile int *phase_flag) {{
    size_t half = len / 2;
    if (half < 4096) half = len;
    uint8_t *bank_a = buf;
    uint8_t *bank_b = buf + (len - half);
    uint32_t rng = {0x85EBCA6B ^ (cid * 2246822519) & 0xFFFFFFFF}u;
    uint64_t acc = 0;
    while (*phase_flag == 2) {{
        for (int b = 0; b < {active_burst}; ++b) {{
            rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
            size_t row_off = ((size_t)rng % (half / 64)) * 64;
            uint8_t tmp = bank_a[row_off];
            bank_a[row_off] = (uint8_t)(bank_b[row_off] + 1u);
            bank_b[row_off] = tmp;
            size_t pg_off = ((size_t)(b * 4096)) % len;
            buf[pg_off] ^= 0x3Cu;
            acc += tmp + buf[pg_off];
        }}
        for (volatile int p = 0; p < {pause_burst}; ++p) {{
            __asm__ volatile("" ::: "memory");
        }}
    }}
    g_prevent_opt += acc;
}}
"""

    if cfg.primitive == "row_buffer":
        row_step = max(1, stride)
        if mode == "random":
            return f"""
/* Core {cid}: [PolyRhythm RTSS'22] 双数组同 Bank 伪随机跨行交换冲突 (working_set={cfg.working_set_kb}KiB, row_stride={row_step}B) */
static void interferer_core_{cid}(uint8_t *buf, size_t len, volatile int *phase_flag) {{
    size_t half = len / 2;
    if (half < (size_t){row_step} * 2ULL) half = len;
    uint8_t *arr_a = buf;
    uint8_t *arr_b = buf + (len - half);
    size_t slots = half / (size_t){row_step};
    if (slots < 1) slots = 1;
    uint32_t rng = {0x9E3779B9 ^ (cid * 1315423911) & 0xFFFFFFFF}u;
    uint64_t acc = 0;
    while (*phase_flag == 2) {{
        for (size_t step = 0; step < 4096; ++step) {{
            rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
            size_t idx = ((size_t)(rng % slots)) * (size_t){row_step};
            if (idx >= half) idx = 0;
            uint8_t tmp = arr_a[idx];
            arr_a[idx] = (uint8_t)(arr_b[idx] + 1u);
            arr_b[idx] = tmp;
            acc += arr_a[idx];
        }}
    }}
    g_prevent_opt += acc;
}}
"""
        return f"""
/* Core {cid}: [PolyRhythm RTSS'22] 双数组顺序跨行交换冲突 (working_set={cfg.working_set_kb}KiB, row_stride={row_step}B) */
static void interferer_core_{cid}(uint8_t *buf, size_t len, volatile int *phase_flag) {{
    size_t half = len / 2;
    if (half < {row_step} * 2) half = len;
    uint8_t *arr_a = buf;
    uint8_t *arr_b = buf + (len - half);
    uint64_t acc = 0;
    while (*phase_flag == 2) {{
        for (size_t idx = 0; idx < half; idx += {row_step}) {{
            uint8_t tmp = arr_a[idx];
            arr_a[idx] = (uint8_t)(arr_b[idx] + 1u);
            arr_b[idx] = tmp;
            acc += tmp;
        }}
    }}
    g_prevent_opt += acc;
}}
"""

    if cfg.primitive == "tlb":
        page_stride = max(1, stride)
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
    vcid = max(0, int(getattr(victim, "core_id", 0)))
    iters = max(1, victim.iterations)
    stride = max(1, int(getattr(victim, "stride_bytes", 64) or 64))
    mode = getattr(victim, "access_mode", "write") or "write"
    duty = max(1, min(100, int(getattr(victim, "duty_pct", 100) or 100)))
    clean_opt = sanitize_gcc_flags(getattr(victim, "compile_flags", "-O2"), "-O2")
    pragma_toks = gcc_flags_to_pragma_tokens(clean_opt)

    def _wrap_opt(comment: str, body_fn: str) -> str:
        return (
            f"\n{comment}\n"
            f"/* Core {vcid} Victim 独立编译优化域: gcc {clean_opt} (后台并发核保持恒定 -O2 压力) */\n"
            f"#pragma GCC push_options\n"
            f"#pragma GCC optimize({pragma_toks})\n"
            f"{body_fn.strip()}\n"
            f"#pragma GCC pop_options\n"
        )

    if victim.kind == "shell_cmd" and victim.shell_command.strip():
        escaped_cmd = json.dumps(f"taskset -c {vcid} {victim.shell_command.strip()}")
        return f"""
static uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    (void)vbuf; (void)vlen;
    int rc = system({escaped_cmd});
    return (uint64_t)(rc == 0 ? 1 : rc);
}}
"""

    if victim.kind in ("custom_c", "real_prog") and victim.custom_c_code.strip():
        injected_body = inject_tag_params_into_c_body(victim.custom_c_code.strip(), victim.tag_params)
        return _wrap_opt(
            f"/* Core {vcid}: 用户自定义或程序库导入的被测任务内核（支持 @param 标签宏参数动态绑定） */",
            f"""
static __attribute__((noinline)) uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    uint8_t *buf = vbuf;
    size_t len = vlen;
    uint64_t checksum = 0;
    uint64_t sink = 0;
    (void)buf; (void)len;
    int iters = {iters};
    for (int rep = 0; rep < iters; ++rep) {{
        {injected_body}
    }}
    return checksum + sink;
}}
""",
        )

    # 支持将任意合成原语作为被测计时探针 (Synthetic Probe as Timed Victim)
    if victim.kind == "tlb":
        page_stride = max(1, stride)
        touch_stmt = (
            "sum += vbuf[off];"
            if mode == "read"
            else "vbuf[off] ^= (uint8_t)(rep + 0x5Au); sum += vbuf[off];"
        )
        return _wrap_opt(
            f"/* Core {vcid}: [合成原语被测探针] TLB 页表驱逐延迟探针 (ws={victim.working_set_kb}KiB, page_stride={page_stride}B, mode={mode}) */",
            f"""
static __attribute__((noinline)) uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    uint64_t sum = 0;
    for (int rep = 0; rep < {iters * 12}; ++rep) {{
        for (size_t off = 0; off < vlen; off += {page_stride}) {{
            {touch_stmt}
        }}
    }}
    return sum;
}}
""",
        )

    if victim.kind == "row_buffer":
        row_step = max(1, stride)
        if mode == "random":
            return _wrap_opt(
                f"/* Core {vcid}: [合成原语被测探针] 双数组同 Bank 伪随机跨行冲突探针 (ws={victim.working_set_kb}KiB, row_stride={row_step}B) */",
                f"""
static __attribute__((noinline)) uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    size_t half = vlen / 2;
    if (half < (size_t){row_step} * 2ULL) half = vlen;
    uint8_t *arr_a = vbuf;
    uint8_t *arr_b = vbuf + (vlen - half);
    size_t slots = half / (size_t){row_step};
    if (slots < 1) slots = 1;
    uint32_t rng = 0x9E3779B9u;
    uint64_t acc = 0;
    for (int rep = 0; rep < {iters}; ++rep) {{
        for (size_t step = 0; step < 4096; ++step) {{
            rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
            size_t idx = ((size_t)(rng % slots)) * (size_t){row_step};
            if (idx >= half) idx = 0;
            uint8_t tmp = arr_a[idx];
            arr_a[idx] = (uint8_t)(arr_b[idx] + 1u);
            arr_b[idx] = tmp;
            acc += arr_a[idx];
        }}
    }}
    return acc;
}}
""",
            )
        return _wrap_opt(
            f"/* Core {vcid}: [合成原语被测探针] 双数组顺序跨行交换冲突探针 (ws={victim.working_set_kb}KiB, row_stride={row_step}B) */",
            f"""
static __attribute__((noinline)) uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    size_t half = vlen / 2;
    if (half < (size_t){row_step} * 2ULL) half = vlen;
    uint8_t *arr_a = vbuf;
    uint8_t *arr_b = vbuf + (vlen - half);
    uint64_t acc = 0;
    for (int rep = 0; rep < {iters * 16}; ++rep) {{
        for (size_t idx = 0; idx < half; idx += {row_step}) {{
            uint8_t tmp = arr_a[idx];
            arr_a[idx] = (uint8_t)(arr_b[idx] + 1u);
            arr_b[idx] = tmp;
            acc += tmp;
        }}
    }}
    return acc;
}}
""",
        )

    if victim.kind == "ss_ptr_chase":
        write_stmt = "next_idx[(size_t)cur * 16ULL + 1ULL] += 1u;" if mode in ("write", "read_write") else ""
        return _wrap_opt(
            f"/* Core {vcid}: [合成原语被测探针] 反硬件预取单环随机指针追踪探针 (ws={victim.working_set_kb}KiB, mode={mode}) */",
            f"""
static __attribute__((noinline)) uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    size_t n_nodes = vlen / 64;
    if (n_nodes < 16) n_nodes = 16;
    uint32_t *next_idx = (uint32_t *)vbuf;
    static size_t initialized_ss_nodes = 0;
    if (initialized_ss_nodes != n_nodes) {{
        uint32_t *perm = (uint32_t *)malloc(n_nodes * sizeof(uint32_t));
        if (perm) {{
            for (size_t i = 0; i < n_nodes; ++i) perm[i] = (uint32_t)i;
            uint32_t seed = 0x6C078965u;
            for (size_t i = n_nodes - 1; i > 0; --i) {{
                seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5;
                size_t j = (size_t)(seed % i);
                uint32_t tmp = perm[i]; perm[i] = perm[j]; perm[j] = tmp;
            }}
            for (size_t i = 0; i + 1 < n_nodes; ++i) next_idx[(size_t)perm[i] * 16ULL] = perm[i + 1];
            next_idx[(size_t)perm[n_nodes - 1] * 16ULL] = perm[0];
            free(perm);
        }} else {{
            for (size_t i = 0; i < n_nodes; ++i) next_idx[i * 16ULL] = (uint32_t)((i + 1ULL) % n_nodes);
        }}
        initialized_ss_nodes = n_nodes;
    }}
    uint32_t cur = 0;
    uint64_t sum = 0;
    for (int rep = 0; rep < {iters}; ++rep) {{
        for (size_t step = 0; step < n_nodes; ++step) {{
            cur = next_idx[(size_t)cur * 16ULL];
            {write_stmt}
            sum += cur;
        }}
    }}
    return sum;
}}
""",
        )

    if victim.kind == "bus_coherency":
        return _wrap_opt(
            f"/* Core {vcid}: [合成原语被测探针] 跨核共享缓存行原子一致性总线探针 (ws={victim.working_set_kb}KiB, stride={stride}B) */",
            f"""
static __attribute__((noinline)) uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    uint64_t acc = 0;
    size_t off = 0;
    for (int rep = 0; rep < {iters * 12}; ++rep) {{
        for (size_t s = 0; s < 512; ++s) {{
            size_t cl = (s + {vcid}) & 63;
            acc += __atomic_fetch_add(&g_shared_coherency[cl * 8], 1ULL, __ATOMIC_ACQ_REL);
            off = (off + {stride}) % vlen;
            vbuf[off] ^= (uint8_t)acc;
        }}
    }}
    return acc;
}}
""",
        )

    if victim.kind == "tim_duty_mixer":
        active_burst = duty * 24
        pause_burst = (100 - duty) * 60
        return _wrap_opt(
            f"/* Core {vcid}: [合成原语被测探针] TIM 占空比步进多通道混合探针 (duty={duty}%, ws={victim.working_set_kb}KiB) */",
            f"""
static __attribute__((noinline)) uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    size_t half = vlen / 2;
    if (half < 4096) half = vlen;
    uint8_t *bank_a = vbuf;
    uint8_t *bank_b = vbuf + (vlen - half);
    uint32_t rng = 0x85EBCA6Bu;
    uint64_t acc = 0;
    for (int rep = 0; rep < {iters * 4}; ++rep) {{
        for (int b = 0; b < {active_burst}; ++b) {{
            rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
            size_t row_off = ((size_t)rng % (half / 64)) * 64;
            uint8_t tmp = bank_a[row_off];
            bank_a[row_off] = (uint8_t)(bank_b[row_off] + 1u);
            bank_b[row_off] = tmp;
            size_t pg_off = ((size_t)(b * 4096)) % vlen;
            vbuf[pg_off] ^= 0x3Cu;
            acc += tmp + vbuf[pg_off];
        }}
        for (volatile int p = 0; p < {pause_burst}; ++p) {{
            __asm__ volatile("" ::: "memory");
        }}
    }}
    return acc;
}}
""",
        )

    if victim.kind == "asm_micro":
        asm_step = max(8, (stride // 8) * 8)
        return _wrap_opt(
            f"/* Core {vcid}: [合成原语被测探针] ARM64 微架构直驱汇编探针 (ws={victim.working_set_kb}KiB, stride={asm_step}B, mode={mode}) */",
            f"""
static __attribute__((noinline)) uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    uint64_t acc = 0;
    size_t step_b = {asm_step};
    for (int rep = 0; rep < {iters}; ++rep) {{
        for (size_t off = 0; off + 64 <= vlen; off += step_b) {{
            uint8_t *ptr = vbuf + off;
#if defined(__aarch64__)
            if ({1 if mode == "read" else 0}) {{
                uint64_t ld_v = 0;
                __asm__ volatile("ldr %0, [%1]\\n\\tdsb ishld\\n\\t" : "=r"(ld_v) : "r"(ptr) : "memory");
                acc += ld_v;
            }} else {{
                uint64_t w_val = acc + 1ULL;
                __asm__ volatile("str %0, [%1]\\n\\tdc civac, %1\\n\\tdsb ish\\n\\t" : : "r"(w_val), "r"(ptr) : "memory");
                acc = w_val;
            }}
#else
            __atomic_fetch_add((uint64_t *)ptr, 1ULL, __ATOMIC_SEQ_CST);
            acc += ptr[0];
#endif
        }}
    }}
    return acc;
}}
""",
        )

    if victim.kind in ("cache", "memory"):
        loop_body = (
            "acc += vbuf[i];"
            if mode == "read"
            else (
                "uint8_t v = vbuf[i] + 3u; vbuf[i] = v; acc += v;"
                if mode == "read_write"
                else "vbuf[i] = (uint8_t)(vbuf[i] + rep + 1); acc += vbuf[i];"
            )
        )
        return _wrap_opt(
            f"/* Core {vcid}: [合成原语被测探针] {victim.kind} 步进流探针 (ws={victim.working_set_kb}KiB, stride={stride}B, mode={mode}) */",
            f"""
static __attribute__((noinline)) uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    uint64_t acc = 0;
    for (int rep = 0; rep < {iters * 4}; ++rep) {{
        for (size_t i = 0; i < vlen; i += {stride}) {{
            {loop_body}
        }}
    }}
    return acc;
}}
""",
        )

    if victim.kind == "pointer_chase_lat":
        return _wrap_opt(
            "/* Core 0: 跨缓存行单环随机指针追踪 (Sattolo 满周期单环，100% 覆盖工作集缓存行，MLP=1) */",
            f"""
static __attribute__((noinline)) uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    size_t n_nodes = vlen / 64;
    if (n_nodes < 16) n_nodes = 16;
    uint32_t *next_idx = (uint32_t *)vbuf;
    static size_t initialized_nodes = 0;
    if (initialized_nodes != n_nodes) {{
        uint32_t *perm = (uint32_t *)malloc(n_nodes * sizeof(uint32_t));
        if (perm) {{
            for (size_t i = 0; i < n_nodes; ++i) perm[i] = (uint32_t)i;
            uint32_t seed = 0x9E3779B9u;
            for (size_t i = n_nodes - 1; i > 0; --i) {{
                seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5;
                size_t j = (size_t)(seed % i); /* Sattolo: j in [0, i-1] guarantees single Hamiltonian cycle */
                uint32_t tmp = perm[i]; perm[i] = perm[j]; perm[j] = tmp;
            }}
            for (size_t i = 0; i + 1 < n_nodes; ++i) next_idx[(size_t)perm[i] * 16ULL] = perm[i + 1];
            next_idx[(size_t)perm[n_nodes - 1] * 16ULL] = perm[0];
            free(perm);
        }} else {{
            for (size_t i = 0; i < n_nodes; ++i) next_idx[i * 16ULL] = (uint32_t)((i + 1ULL) % n_nodes);
        }}
        initialized_nodes = n_nodes;
    }}
    uint32_t cur = 0;
    uint64_t sum = 0;
    for (int rep = 0; rep < {iters}; ++rep) {{
        for (size_t step = 0; step < n_nodes; ++step) {{
            cur = next_idx[(size_t)cur * 16ULL];
            sum += cur;
        }}
    }}
    return sum;
}}
""",
        )

    if victim.kind == "stream_triad":
        return _wrap_opt(
            "/* Core 0: 连续访存带宽流 Stream Triad (A[i] = B[i] + 3 * C[i]) */",
            f"""
static __attribute__((noinline)) uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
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
""",
        )

    if victim.kind == "page_table_walk":
        return _wrap_opt(
            "/* Core 0: 跨百页稀疏页表探测 (探测 dTLB 容量与页表遍历阻塞) */",
            f"""
static __attribute__((noinline)) uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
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
""",
        )

    # Default: sliding_window_2d (disparity-like 2D window reduction)
    return _wrap_opt(
        "/* Core 0: 2D 滑动窗口视差规约基准 (类 disparity 局部性复用与缓存容量敏感内核) */",
        f"""
static __attribute__((noinline)) uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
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
""",
    )


def generate_contention_c_source(spec: ContentionExperimentSpec) -> str:
    """生成完整、自包含、免 PMU 的 C11 逐核亲和性绑定与配对争用测量程序"""
    if spec.override_full_c_source.strip():
        return spec.override_full_c_source

    victim_cid = max(0, int(getattr(spec.victim, "core_id", 0)))
    dedup_by_cid: dict[int, CoreInterfererConfig] = {}
    for c in spec.interferers:
        if c.core_id != victim_cid:
            dedup_by_cid[c.core_id] = c
    sorted_cores = [dedup_by_cid[k] for k in sorted(dedup_by_cid.keys())]
    if not sorted_cores:
        fallback_cid = 1 if victim_cid != 1 else 0
        sorted_cores = [
            CoreInterfererConfig(core_id=fallback_cid, enabled=True, primitive="cache", working_set_kb=1024, stride_bytes=64, access_mode="write")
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
    use_thread_cputime = 0 if getattr(spec.victim, "kind", "") == "shell_cmd" else 1

    return f"""/*
 * Lab-Orchestrator Auto-Generated Multicore Contention Runner (C11, PMU-Free)
 * 实验名称: {spec.name}
 * 配对轮数: {spec.rounds} 轮 (每轮依次配对测量 Solo -> Idle-BG 调度开销 O -> Co-Run 争用耗时)
 * 被测核心: Core {victim_cid} ({spec.victim.kind}, source={getattr(spec.victim, 'source_mode', 'real')}, working_set={spec.victim.working_set_kb}KiB, iters={spec.victim.iterations}, gcc_opt={sanitize_gcc_flags(spec.victim.compile_flags, '-O2')})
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
/* 跨核共享一致性缓存行池 (64 lines × 64B = 4KiB)，供 TIM/S&S 一致性窥探总线原语争用 */
static volatile uint64_t g_shared_coherency[512] __attribute__((aligned(64)));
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
#if {use_thread_cputime}
    /* 用户态 C 被测函数无阻塞系统调用：使用线程在核执行时钟，完整计入全部缓存/总线/DRAM 停顿周期，同时排除外部无关进程分时抢占离核时间 */
    clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts);
#else
    clock_gettime(CLOCK_MONOTONIC_RAW, &ts);
#endif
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
    size_t alloc_sz = ((w->buf_len + 4095ULL) / 4096ULL) * 4096ULL;
    w->buf = (uint8_t *)aligned_alloc(4096, alloc_sz);
    if (!w->buf) {{
        fprintf(stderr, "无法分配 Core %d 干扰缓冲区\\n", w->core_id);
        __atomic_fetch_add(&g_ready_workers, 1, __ATOMIC_SEQ_CST);
        return NULL;
    }}
    memset(w->buf, (int)(0xA5 + w->core_id), alloc_sz);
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

int main(int argc, char **argv) {{
    pin_current_thread({victim_cid});
    int pmu_mode = 0; /* 0: normal paired rounds, 1: pmu-solo probe, 2: pmu-corun probe */
    if (argc >= 2 && strcmp(argv[1], "--pmu-solo") == 0) pmu_mode = 1;
    if (argc >= 2 && strcmp(argv[1], "--pmu-corun") == 0) pmu_mode = 2;

    size_t vlen = (size_t){spec.victim.working_set_kb} * 1024ULL;
    uint8_t *vbuf = (uint8_t *)aligned_alloc(4096, ((vlen + 4095ULL) / 4096ULL) * 4096ULL);
    if (!vbuf) {{
        fprintf(stderr, "无法分配 Core {victim_cid} 被测缓冲区 (%zu bytes)\\n", vlen);
        return 2;
    }}
    for (size_t i = 0; i < vlen; i += 64) vbuf[i] = (uint8_t)(i * 13u + 7u);

    if (pmu_mode == 1) {{
        g_prevent_opt += run_victim_core0(vbuf, vlen);
        for (int k = 0; k < 2; ++k) g_prevent_opt += run_victim_core0(vbuf, vlen);
        free(vbuf);
        return 0;
    }}

    worker_ctx_t workers[{num_workers}];
    memset(workers, 0, sizeof(workers));
{worker_init_entries}

    int active_worker_cnt = 0;
    for (int i = 0; i < {num_workers}; ++i) {{
        if (workers[i].enabled) {{
            active_worker_cnt++;
            pthread_create(&workers[i].tid, NULL, worker_entry, &workers[i]);
        }}
    }}

    while (g_ready_workers < active_worker_cnt) {{
        struct timespec ts = {{0, 1000000}};
        nanosleep(&ts, NULL);
    }}
    for (int i = 0; i < {num_workers}; ++i) {{
        if (workers[i].enabled && !workers[i].buf) return 2;
    }}

    /* 预热 Core 0 被测缓冲区页映射，消除首次缺页异常干扰 */
    g_prevent_opt += run_victim_core0(vbuf, vlen);

    if (pmu_mode == 2) {{
        if (active_worker_cnt > 0) {{
            __atomic_store_n(&g_phase, 2, __ATOMIC_SEQ_CST);
            struct timespec wu = {{0, 8000000}};
            nanosleep(&wu, NULL);
        }}
        for (int k = 0; k < 2; ++k) g_prevent_opt += run_victim_core0(vbuf, vlen);
        __atomic_store_n(&g_phase, -1, __ATOMIC_SEQ_CST);
        for (int i = 0; i < {num_workers}; ++i) {{
            if (workers[i].enabled) {{ pthread_join(workers[i].tid, NULL); free(workers[i].buf); }}
        }}
        free(vbuf);
        return 0;
    }}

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

        double idle_bg_ms = solo_ms;
        double overhead_ms = 0.0;
        double corun_ms = solo_ms;
        double net_delay_ms = 0.0;
        double slowdown = 1.0;

        /* 仅当至少有 1 个后台干扰核启用时，才测量多线程空转阶段与并发争用阶段（纯单核独立基线无同步开销） */
        if (active_worker_cnt > 0) {{
            /* 2. Idle-Background 后台空转开销基线（保留带符号原始差值供后端无偏均值估计，避免单侧截断把随机抖动放大为正开销） */
            __atomic_store_n(&g_phase, 1, __ATOMIC_SEQ_CST);
            nanosleep(&settle, NULL);
            double t1 = now_ms();
            g_prevent_opt += run_victim_core0(vbuf, vlen);
            idle_bg_ms = now_ms() - t1;
            overhead_ms = idle_bg_ms - solo_ms;

            /* 3. Co-Run 并发共享存储争用实测 */
            __atomic_store_n(&g_phase, 2, __ATOMIC_SEQ_CST);
            struct timespec warmup = {{0, 8000000}}; /* 8ms 让后台核打满各自访存通道 */
            nanosleep(&warmup, NULL);
            double t2 = now_ms();
            g_prevent_opt += run_victim_core0(vbuf, vlen);
            corun_ms = now_ms() - t2;

            __atomic_store_n(&g_phase, 0, __ATOMIC_SEQ_CST);
            while (__atomic_load_n(&g_active_corun, __ATOMIC_SEQ_CST) > 0) {{
                struct timespec wait_drain = {{0, 500000}};
                nanosleep(&wait_drain, NULL);
            }}
            double baseline_ms = idle_bg_ms > solo_ms ? idle_bg_ms : solo_ms;
            net_delay_ms = corun_ms > baseline_ms ? (corun_ms - baseline_ms) : 0.0;
            if (overhead_ms < 0.0) overhead_ms = 0.0;
            slowdown = solo_ms > 0.0001 ? (corun_ms / solo_ms) : 1.0;
        }}
        double temp_c = read_chip_temp_c();

        printf("__MUCO_ROUND__ {{\\"round\\":%d,\\"solo_ms\\":%.4f,\\"idle_bg_ms\\":%.4f,\\"overhead_ms\\":%.4f,\\"corun_ms\\":%.4f,\\"net_delay_ms\\":%.4f,\\"slowdown\\":%.4f,\\"temp_c\\":%.1f}}\\n",
               r, solo_ms, idle_bg_ms, overhead_ms, corun_ms, net_delay_ms, slowdown, temp_c);
        fflush(stdout);
    }}

    __atomic_store_n(&g_phase, -1, __ATOMIC_SEQ_CST);
    for (int i = 0; i < {num_workers}; ++i) {{
        if (workers[i].enabled) {{
            pthread_join(workers[i].tid, NULL);
            free(workers[i].buf);
        }}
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


def compute_contention_summary(
    rounds_data: list[dict[str, Any]],
    has_active_interferers: bool = True,
) -> dict[str, Any]:
    if not rounds_data:
        return {}

    solos = [float(r["solo_ms"]) for r in rounds_data]
    idle_bgs = [float(r.get("idle_bg_ms", r["solo_ms"])) for r in rounds_data]
    coruns = [float(r["corun_ms"]) for r in rounds_data]
    raw_pair_diffs = [coruns[i] - solos[i] for i in range(len(rounds_data))]
    temps = [float(r["temp_c"]) for r in rounds_data if float(r.get("temp_c", -1)) > 0]

    # 按配对并发差值排序做配对去极值（确保同一轮 Solo / Idle-BG / Co-Run 配对关系不拆散）
    _, dropped_idx = _trimmed_slice(raw_pair_diffs)
    kept_indices = [i for i in range(len(rounds_data)) if i not in dropped_idx]

    k_solo = [solos[i] for i in kept_indices]
    k_idle_bg = [idle_bgs[i] for i in kept_indices]
    k_corun = [coruns[i] for i in kept_indices]

    def _mean(arr: list[float]) -> float:
        return sum(arr) / len(arr) if arr else 0.0

    def _std(arr: list[float]) -> float:
        if len(arr) < 2:
            return 0.0
        m = _mean(arr)
        return math.sqrt(sum((x - m) ** 2 for x in arr) / (len(arr) - 1))

    m_solo = _mean(k_solo)
    m_idle_bg = _mean(k_idle_bg)
    m_corun = _mean(k_corun)
    # 无偏估计同步开销：先求去极值均值再相减（避免逐轮 max(0, X-Y) 单侧截断把随机抖动放大为假同步开销）；0 干扰核独立基线严格为 0
    if not has_active_interferers:
        m_ovh = 0.0
        m_net = 0.0
        k_net = [0.0 for _ in kept_indices]
    else:
        m_ovh = max(0.0, m_idle_bg - m_solo)
        m_net = max(0.0, m_corun - m_solo - m_ovh)
        k_net = [max(0.0, k_corun[j] - max(k_solo[j], k_idle_bg[j])) for j in range(len(kept_indices))]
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
    ss_stats = compute_slow_and_steady_stats(rounds_data)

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
        "slow_and_steady": ss_stats,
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

                # 2. 先执行纯时基配对测量，再可选执行独立 Solo vs Co-Run PMU 硬件计数器采样（-i 仅统计被测主线程，不继承干扰子线程且免受外部进程污染）
                if spec.collect_pmu:
                    pmu_ev_list = "cycles,instructions,cache-references,cache-misses,bus-cycles,dTLB-load-misses"
                    exec_cmd = (
                        f"{shlex.quote(work_dir)}/runner 2>&1; RC=$?; "
                        f"if [ $RC -eq 0 ] && command -v perf >/dev/null 2>&1; then "
                        f"perf stat -i -x, -e {pmu_ev_list} {shlex.quote(work_dir)}/runner --pmu-solo 2> {shlex.quote(work_dir)}/pmu_solo.csv || true; "
                        f"perf stat -i -x, -e {pmu_ev_list} {shlex.quote(work_dir)}/runner --pmu-corun 2> {shlex.quote(work_dir)}/pmu_corun.csv || true; "
                        f"echo '__PMU_SOLO_START__'; cat {shlex.quote(work_dir)}/pmu_solo.csv 2>/dev/null || true; echo '__PMU_SOLO_END__'; "
                        f"echo '__PMU_CORUN_START__'; cat {shlex.quote(work_dir)}/pmu_corun.csv 2>/dev/null || true; echo '__PMU_CORUN_END__'; "
                        f"fi; "
                        f"rm -rf {shlex.quote(work_dir)}; exit $RC"
                    )
                else:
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
                pmu_solo: dict[str, int] = {}
                pmu_corun: dict[str, int] = {}
                pmu_sec = ""
                for line in run_out.splitlines():
                    st = line.strip()
                    if st in ("__PMU_SOLO_START__", "__PMU_CORUN_START__"):
                        pmu_sec = st
                        continue
                    if st in ("__PMU_SOLO_END__", "__PMU_CORUN_END__"):
                        pmu_sec = ""
                        continue
                    if pmu_sec:
                        parts = [p.strip() for p in line.split(",")]
                        if len(parts) >= 3 and parts[0].isdigit():
                            ev_name = parts[2].split(":")[0]
                            if pmu_sec == "__PMU_SOLO_START__":
                                pmu_solo[ev_name] = int(parts[0])
                            else:
                                pmu_corun[ev_name] = int(parts[0])
                        continue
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

                vcid_eff = max(0, int(getattr(spec.victim, "core_id", 0)))
                has_active_bg = any(c.enabled and c.core_id != vcid_eff for c in spec.interferers)
                summary = compute_contention_summary(rounds_parsed, has_active_interferers=has_active_bg)
                if pmu_corun:
                    summary["pmu_events"] = pmu_corun
                    summary["pmu_solo_events"] = pmu_solo
                board_hw = parse_hw_info_json(bg_board.hw_info)
                board_llc = max(128, int(board_hw.get("llc_kb") or 1024))
                summary["pmu_topology"] = compute_pmu_resource_topology(
                    interferers=[c.model_dump() for c in spec.interferers],
                    victim_kind=spec.victim.kind,
                    victim_ws_kb=spec.victim.working_set_kb,
                    llc_kb=board_llc,
                    slowdown_ratio=float(summary.get("slowdown_ratio") or 1.0),
                    pmu_solo=pmu_solo or None,
                    pmu_corun=pmu_corun or None,
                    victim_core_id=max(0, int(getattr(spec.victim, "core_id", 0))),
                )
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


async def generate_arm64_asm_listing(
    spec: ContentionExperimentSpec,
    board: Board | None = None,
    compile_on_board: bool = False,
) -> dict[str, Any]:
    """
    生成当前逐核争用实验配置的 ARM64 (AArch64) 汇编指令清单供 C11 <-> ASM 左右对照检视：
    - 若 compile_on_board=True 且板卡在线空闲，在板端 /dev/shm 调用真实 gcc -O2 -S 提取硬件编译器汇编输出；
    - 默认离线快速模式生成与当前参数 (working_set_kb, stride_bytes, duty_pct, access_mode) 1:1 对应的 ARMv8-A Cortex-A72 核心循环汇编及寄存器映射注解。
    """
    c_source = generate_contention_c_source(spec)

    if compile_on_board and board is not None:
        probe_dir = "/dev/shm/lab_asm_probe"
        delim = "__EOF_ASM_PROBE__"
        cmd = (
            f"mkdir -p {probe_dir} && "
            f"cat <<'{delim}' > {probe_dir}/probe.c\n{c_source}\n{delim}\n"
            f"gcc -O2 -std=c11 -pthread -S -fno-asynchronous-unwind-tables -fno-unwind-tables "
            f"{probe_dir}/probe.c -o {probe_dir}/probe.s 2>&1 && "
            f"cat {probe_dir}/probe.s && rm -rf {probe_dir}"
        )
        out = await board_manager.exec_on_board(board, cmd, timeout=15)
        if not out.startswith("错误:") and (".text" in out or "interferer_core_" in out or "main:" in out):
            return {
                "mode": "board_gcc_live",
                "arch": "target-gcc -O2 -S",
                "c_source": c_source,
                "asm_source": out,
            }
        # 单次快速返回失败原因而非静默死循环重试
        raise RuntimeError(f"实板 gcc -S 汇编提取失败: {out[:420]}")

    v = spec.victim
    vcid_asm = max(0, int(getattr(v, "core_id", 0)))
    v_bytes = max(16384, v.working_set_kb * 1024)
    lines: list[str] = [
        "// ==========================================================================",
        "// Target ISA : ARMv8-A AArch64 (Cortex-A53 / Cortex-A72 / Cortex-A76)",
        "// Toolchain  : aarch64-linux-gnu-gcc -O2 -std=c11 -mcpu=cortex-a72 -pthread",
        f"// Victim     : [CPU {vcid_asm}] {v.kind} (working_set_kb={v.working_set_kb} KiB = {v_bytes} B, iters={v.iterations})",
        "// ABI Regs   : x0=buf/vbuf, x1=len/vlen, x2=phase_flag, x3=offset, x4=stride",
        "// ==========================================================================",
        "    .arch armv8-a",
        "    .cpu  cortex-a72",
        "    .text",
        "",
        "// --------------------------------------------------------------------------",
        f"// [CPU {vcid_asm}] run_victim_once: vlen={v_bytes} ({v.working_set_kb} KiB), iterations={v.iterations}",
        "// --------------------------------------------------------------------------",
        "    .align 2",
        "    .type  run_victim_once, %function",
        "run_victim_once:",
        "    // x0 = vbuf (4KiB-aligned), x1 = vlen, w5 = iter_counter, x6 = checksum",
        f"    mov     w5, #{max(1, v.iterations)}              // [PARAM] iterations = {v.iterations}",
        "    mov     x6, #0                      // checksum = 0",
    ]

    if v.kind == "pointer_chase_lat":
        lines.extend(
            [
                ".L_victim_iter:",
                "    mov     x3, x0                      // p = (void **)ring_head",
                f"    mov     x4, #{max(16, v_bytes // 64)}               // [PARAM] slots = vlen / 64",
                ".L_victim_chase_loop:",
                "    ldr     x3, [x3]                    // 串行地址数据依赖加载 (无法被乱序流水线隐藏)",
                "    add     x6, x6, x3                  // checksum += (uintptr_t)p",
                "    subs    x4, x4, #1",
                "    b.ne    .L_victim_chase_loop",
                "    subs    w5, w5, #1",
                "    b.ne    .L_victim_iter",
            ]
        )
    elif v.kind == "page_table_walk":
        lines.extend(
            [
                ".L_victim_iter:",
                "    mov     x3, #0                      // off = 0",
                ".L_victim_ptw_loop:",
                "    ldrb    w7, [x0, x3]                // 跨 4096B 页边界加载 -> 触发 L2 dTLB Miss & PTW",
                "    add     w7, w7, #1",
                "    strb    w7, [x0, x3]                // 置页脏位",
                "    add     x6, x6, x7, uxtw",
                "    add     x3, x3, #4096               // [PARAM] PAGE_STRIDE = 4096 B",
                "    cmp     x3, x1",
                "    b.lo    .L_victim_ptw_loop",
                "    subs    w5, w5, #1",
                "    b.ne    .L_victim_iter",
            ]
        )
    else:
        lines.extend(
            [
                ".L_victim_iter:",
                "    mov     x3, #0                      // i = 0",
                ".L_victim_win_loop:",
                "    ldrb    w7, [x0, x3]                // vbuf[i] 共享 LLC 缓存行命中/缺失探测点",
                "    add     x8, x0, x3",
                "    ldrb    w9, [x8, #32]               // 邻域窗口复用 vbuf[i + 32]",
                "    add     w7, w7, w9",
                "    add     w7, w7, #1",
                "    strb    w7, [x0, x3]",
                "    add     x6, x6, x7, uxtw            // checksum += vbuf[i]",
                "    add     x3, x3, #64                 // [PARAM] CACHE_LINE_STEP = 64 B",
                "    cmp     x3, x1",
                "    b.lo    .L_victim_win_loop",
                "    subs    w5, w5, #1",
                "    b.ne    .L_victim_iter",
            ]
        )

    lines.extend(
        [
            "    mov     x0, x6                      // return checksum -> g_prevent_opt",
            "    ret",
            "",
        ]
    )

    for ic in sorted(spec.interferers, key=lambda x: x.core_id):
        cid = ic.core_id
        if not ic.enabled:
            lines.extend(
                [
                    f"// [CPU {cid}] IDLE (未激活干扰核，驻留 nanosleep 静默屏障)",
                    "",
                ]
            )
            continue

        ws_b = max(4096, ic.working_set_kb * 1024)
        st = max(1, ic.stride_bytes)
        duty = max(1, min(100, ic.duty_pct))
        lines.extend(
            [
                "// --------------------------------------------------------------------------",
                f"// [CPU {cid}] interferer_core_{cid}: primitive={ic.primitive}, working_set={ic.working_set_kb}KiB ({ws_b}B), stride={st}B, mode={ic.access_mode}, duty={duty}%",
                "// --------------------------------------------------------------------------",
                "    .align 2",
                f"    .type  interferer_core_{cid}, %function",
                f"interferer_core_{cid}:",
                f"    // x0 = buf ({ic.working_set_kb} KiB), x1 = len ({ws_b}), x2 = &g_phase",
                f"    mov     x4, #{st}                   // [PARAM] stride_bytes = {st}",
                "    mov     x6, #0                      // sink/acc = 0",
                f".L_c{cid}_phase_check:",
                "    ldar    w5, [x2]                    // atomic load-acquire *phase_flag",
                "    cmp     w5, #2                      // phase == 2 (CO-RUN CONTENTION)?",
                f"    b.ne    .L_c{cid}_exit",
                "    mov     x3, #0                      // off = 0",
            ]
        )

        if ic.primitive == "asm_micro":
            if ic.access_mode == "read_write":
                lines.extend(
                    [
                        f".L_c{cid}_inner:",
                        "    adrp    x8, g_shared_coherency",
                        "    add     x8, x8, :lo12:g_shared_coherency",
                        f"1:  ldaxr   x7, [x8]                    // LL/SC 独占加载，锁一致性互连窥探过滤器",
                        "    add     x7, x7, #1",
                        "    stlxr   w9, x7, [x8]                // 独占写释放 -> 广播跨核缓存行失效事务",
                        "    cbnz    w9, 1b",
                        "    add     x6, x6, x7",
                        "    add     x3, x3, x4                  // off += stride",
                        "    cmp     x3, x1",
                        f"    b.lo    .L_c{cid}_inner",
                    ]
                )
            elif ic.access_mode == "random":
                lines.extend(
                    [
                        f".L_c{cid}_inner:",
                        "    add     x8, x0, x3",
                        "    stnp    x6, x3, [x8]                // 非临时流对写 (绕过缓存分配直推主存写队列)",
                        "    dc      civac, x8                   // 强制刷出并失效缓存行至一致性点 (PoC)",
                        "    dsb     ish                         // 内部共享域数据同步屏障",
                        "    add     x3, x3, x4",
                        "    cmp     x3, x1",
                        f"    b.lo    .L_c{cid}_inner",
                    ]
                )
            else:
                lines.extend(
                    [
                        f".L_c{cid}_inner:",
                        "    add     x8, x0, x3                  // ptr = buf + off",
                        "    add     x6, x6, #1",
                        "    str     x6, [x8]                    // 改写缓存行置 Dirty=1",
                        "    dc      civac, x8                   // 清理并失效至 PoC，强制产生总线回写事务",
                        "    dsb     ish                         // 等待缓存维护事务在共享域完结",
                        "    add     x3, x3, x4                  // off += stride",
                        "    cmp     x3, x1",
                        f"    b.lo    .L_c{cid}_inner",
                    ]
                )
        elif ic.primitive == "row_buffer":
            rstep = max(1, st)
            lines.extend(
                [
                    "    lsr     x9, x1, #1                  // half = len / 2 (同 Bank 跨行双半区)",
                    "    add     x10, x0, x9                 // arr_b = buf + half",
                    f"    mov     x4, #{rstep}                // [PARAM] row_stride = {rstep} B (>= DRAM Row)",
                    f".L_c{cid}_inner:",
                    "    ldrb    w7, [x0, x3]                // 激活 Bank k · Row r1",
                    "    ldrb    w8, [x10, x3]               // 同 Bank 切换至 Row r2 -> 强制 PRE + ACT!",
                    "    add     w8, w8, #1",
                    "    strb    w8, [x0, x3]",
                    "    strb    w7, [x10, x3]",
                    "    add     x6, x6, x7, uxtw",
                    "    add     x3, x3, x4",
                    "    cmp     x3, x9",
                    f"    b.lo    .L_c{cid}_inner",
                ]
            )
        elif ic.primitive == "ss_ptr_chase":
            lines.extend(
                [
                    "    mov     w7, #0                      // cur = 0 (Fisher-Yates 随机单环索引)",
                    "    mov     w8, #4096                   // inner chase steps = 4096",
                    f".L_c{cid}_inner:",
                    "    lsl     x9, x7, #6                  // byte_off = cur * 64",
                    "    ldr     w7, [x0, x9]                // cur = ring[cur * 16] (打穿硬件步长预取器)",
                    "    add     x6, x6, x7, uxtw",
                    "    subs    w8, w8, #1",
                    f"    b.ne    .L_c{cid}_inner",
                ]
            )
        elif ic.primitive == "bus_coherency":
            lines.extend(
                [
                    "    adrp    x8, g_shared_coherency",
                    "    add     x8, x8, :lo12:g_shared_coherency",
                    f".L_c{cid}_inner:",
                    "    mov     x9, #1",
                    "    ldaddal x9, x7, [x8]                // ARMv8.1 LSE 原子读改写 -> 跨核窥探总线锁定",
                    "    ldrb    w10, [x0, x3]",
                    "    eor     w10, w10, w7",
                    "    strb    w10, [x0, x3]",
                    "    add     x3, x3, x4",
                    "    cmp     x3, x1",
                    f"    b.lo    .L_c{cid}_inner",
                ]
            )
        elif ic.primitive == "tlb":
            lines.extend(
                [
                    "    mov     x4, #4096                   // [PARAM] PAGE_SIZE = 4096 B (跨页驱逐 dTLB)",
                    f".L_c{cid}_inner:",
                    "    ldrb    w7, [x0, x3]                // 每步跨一张物理页，制造高频页表遍历",
                    "    eor     w7, w7, #0x5a",
                    "    strb    w7, [x0, x3]",
                    "    add     x6, x6, x7, uxtw",
                    "    add     x3, x3, x4",
                    "    cmp     x3, x1",
                    f"    b.lo    .L_c{cid}_inner",
                ]
            )
        else:
            # cache / memory / tim_duty_mixer / custom_c
            if ic.access_mode == "read":
                lines.extend(
                    [
                        f".L_c{cid}_inner:",
                        "    ldrb    w7, [x0, x3]                // 顺序流加载，填充 LLC / 主存控制器读队列",
                        "    add     x6, x6, x7, uxtw",
                        "    add     x3, x3, x4                  // off += stride",
                        "    cmp     x3, x1",
                        f"    b.lo    .L_c{cid}_inner",
                    ]
                )
            else:
                lines.extend(
                    [
                        f".L_c{cid}_inner:",
                        "    ldrb    w7, [x0, x3]",
                        "    add     w7, w7, #1",
                        "    strb    w7, [x0, x3]                // 连续改写缓存行置 Dirty=1，触发 WBQ 回写",
                        "    add     x6, x6, x7, uxtw",
                        "    add     x3, x3, x4                  // off += stride",
                        "    cmp     x3, x1",
                        f"    b.lo    .L_c{cid}_inner",
                    ]
                )

        if duty < 100:
            spins = ((100 - duty) * 2200) // max(10, duty)
            lines.extend(
                [
                    f"    mov     w11, #{spins}               // [PARAM] duty_pct={duty}% -> PWM 间歇空转周期",
                    f".L_c{cid}_duty_pause:",
                    "    isb                                 // 流水线冲刷间歇，调控总线注入占空比",
                    "    subs    w11, w11, #1",
                    f"    b.ne    .L_c{cid}_duty_pause",
                ]
            )

        lines.extend(
            [
                f"    b       .L_c{cid}_phase_check",
                f".L_c{cid}_exit:",
                "    adrp    x8, g_prevent_opt",
                "    ldr     x9, [x8, :lo12:g_prevent_opt]",
                "    add     x9, x9, x6",
                "    str     x9, [x8, :lo12:g_prevent_opt]",
                "    ret",
                "",
            ]
        )

    return {
        "mode": "arm64_annotated",
        "arch": "ARMv8-A AArch64 (Cortex-A72 -O2)",
        "c_source": c_source,
        "asm_source": "\n".join(lines),
    }

