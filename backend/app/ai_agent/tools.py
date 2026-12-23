"""AI 只读分析子用户 (ai_analyst) 可调用的纯只读分析工具集
严格安全红线：
- AI 模型作为比普通用户 (user) 权限更低的受限子角色 (ai_analyst)，仅拥有只读数据查询与界面操作指引能力。
- 严禁包含任何板端命令执行 (exec_command)、编译、固件烧录、实验创建/启动/修改/删除工具。
"""
from __future__ import annotations

from typing import Any
from pydantic import BaseModel


class ToolDefinition(BaseModel):
    name: str
    description: str
    parameters: dict[str, Any]


# ========== 只读分析工具定义（兼容 OpenAI / Gemini Interactions / Anthropic Tool Use） ==========

TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_ui_operation_guide",
        "description": "查询平台当前页面（或目标功能模块）的按钮位置、操作步骤、干扰参数推荐范围及导航入口，用于指导用户点击哪个按钮或如何配置参数。",
        "input_schema": {
            "type": "object",
            "properties": {
                "route_hint": {
                    "type": "string",
                    "description": "页面路径或功能关键词，如 '/contention', 'pmu', 'multiboard', 'autotune', 'batch', 'boards', 'code_cfg', 'charts'",
                },
            },
        },
    },
    {
        "name": "get_boards_readonly_snapshot",
        "description": "只读查询平台已纳管开发板的在线状态、CPU核数、LLC缓存容量、调频器(governor)、结温、缓存的外部负载 LoadAvg 及排他锁/预约状态（不向开发板发送任何SSH命令）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "board_id": {
                    "type": "integer",
                    "description": "可选：指定开发板 ID；不填则返回全部活跃开发板快照",
                },
            },
        },
    },
    {
        "name": "get_contention_runs_analysis",
        "description": "只读查询单次多核干扰实测记录列表及统计摘要，包含单核基线 T_solo、同步开销 O_sync、多核并发均值 T_corun、净争用延迟 ΔT、分位数 P50/P95、实测最大耗时 T_max 及显著性判定。",
        "input_schema": {
            "type": "object",
            "properties": {
                "board_id": {"type": "integer", "description": "可选：按开发板 ID 过滤"},
                "limit": {"type": "integer", "description": "返回最近记录条数（默认 8，最大 20）"},
            },
        },
    },
    {
        "name": "get_run_pmu_and_rounds_detail",
        "description": "只读查询某一次具体多核实测记录的逐轮采样明细（R1..Rn）及硬件 PMU 性能计数器数据（cycles、instructions、IPC、LLC-load-misses、LLC MPKI、dTLB-load-misses、bus-cycles 的单核与并发对比倍率）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "run_id": {
                    "type": "integer",
                    "description": "实测记录 ID；若传 0 则自动读取最新一条完成的实测记录（优先含 PMU 数据的记录）",
                },
            },
        },
    },
    {
        "name": "get_worst_search_and_batch_summary",
        "description": "只读查询『最坏干扰搜索 (AutoTune)』搜出的 Top 最坏干扰配置候选及『批量干扰测试』矩阵中的峰值减速程序对。",
        "input_schema": {
            "type": "object",
            "properties": {
                "board_id": {"type": "integer", "description": "可选：按开发板 ID 过滤"},
            },
        },
    },
    {
        "name": "get_c_program_library_analysis",
        "description": "只读查询受测 C 程序库（内置与自定义基准）的共享硬件资源特征标签（Shared LLC / DRAM 行缓冲 / dTLB 页表 / 主存带宽）、@param 可调宏参数及目标开发板适配性预检状态。",
        "input_schema": {
            "type": "object",
            "properties": {
                "board_id": {"type": "integer", "description": "可选：目标开发板 ID"},
                "keyword": {"type": "string", "description": "可选：按程序名或资源通道关键词过滤"},
            },
        },
    },
    {
        "name": "get_multiboard_pipeline_analysis",
        "description": "只读查询多板协同测试（SLAM 流水线、车载舱驾一体、双机视觉惯导）的跨板 DAG 拓扑、阶段时限预算，以及『固定真实应用组』与『最坏干扰搜索结果』双模式配置方法。",
        "input_schema": {
            "type": "object",
            "properties": {
                "scenario_key": {
                    "type": "string",
                    "description": "可选：场景键，如 'autoware_slam_pipeline'、'cockpit_adas_consolidation'、'euroc_multi_vio_swarm'",
                },
            },
        },
    },
]
