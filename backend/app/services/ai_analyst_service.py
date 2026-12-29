"""AI 只读分析子用户 (ai_analyst) 数据查询、实测诊断与界面操作导引服务
核心原则：
1. 纯只读访问（0 数据库写操作、0 开发板 SSH/串口命令下发、0 任务启停）。
2. 同时服务于：
   - 外部 AI 模型 / Agent 脚本（通过 ai_analyst 子用户 Bearer Token 调用 /api/ai-analyst/* REST 接口）
   - 平台内置快捷键 (Alt+A) 悬浮 AI 助手（通过 Function Calling 或本地只读规则引擎即时分析数据与提示按钮配置）
"""
from __future__ import annotations

import json
from typing import Any, Callable
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.board import Board
from app.models.booking import Booking
from app.models.contention_run import ContentionRun
from app.models.c_program import AutoTuneJob, BatchContentionJob
from app.models.user import User
from app.services.board_discovery import parse_hw_info_json
from app.services.c_library_service import get_c_library_with_board_compat
from app.services.multiboard_orchestrator import PUBLIC_MULTIBOARD_SCENARIOS
from app.services.scheduler import format_utc_iso, utc_now_naive
from app.ai_agent.tools import TOOLS


# ================================================================
#  1. 全站界面按钮、配置规则与操作向导地图（只读导引，不越权代点）
# ================================================================

UI_OPERATION_MAP: list[dict[str, Any]] = [
    {
        "key": "studio_hub",
        "match_keywords": ["studio", "实验台", "多核干扰实验台", "单核基线", "开始测试", "自由测试"],
        "route": "/contention",
        "page_title": "多核干扰实验台（主工作台）",
        "summary": "配置单块开发板上『★被测核』与『后台干扰核』的配对实测。无需必选方案模板即可直接开测。",
        "recommended_configs": [
            "想先测无干扰基准：点击右上『单核基线』切换为 0 后台干扰核，再点右下『▶ 开始测试』。",
            "想同时采集硬件性能计数器：在『▶ 开始测试』左侧勾选『☑ PMU』（会在主计时结束后独立追加 perf 采样，不污染计时）。",
            "推荐轮次：6 ~ 8 轮（保留 100% 全样本计算均值、P50、P95、最大值与配对 t 检验）。",
        ],
        "key_buttons": [
            {"label": "切换被测程序", "button_text": "选程序 →", "route": "/contention", "tip": "选择真实 C 基准程序或合成访存探针作为被测核负载"},
            {"label": "配置后台干扰核", "button_text": "配干扰 →", "route": "/contention", "tip": "逐核设定工作集大小、访存步长、读写模式与占空比"},
            {"label": "选用可选方案模板", "button_text": "选方案 →", "route": "/contention", "tip": "按需套用单通道隔离或多通道异构测试顺序模板"},
            {"label": "采集硬件计数器开关", "button_text": "PMU", "route": "/contention", "tip": "勾选后追加采集 cycles / instructions / LLC-misses / dTLB-misses"},
            {"label": "下发实板配对测量", "button_text": "开始测试", "route": "/contention", "tip": "在目标开发板 /dev/shm 内存盘编译并执行配对测量"},
            {"label": "查看最近实测图表", "button_text": "实测结果", "route": "/contention", "tip": "查看直方图、逐轮折线、累积 CDF 与逐轮采样明细"},
        ],
    },
    {
        "key": "interferer_config",
        "match_keywords": ["配干扰", "步长", "工作集", "占空比", "干扰配置", "tlb", "cache", "dram", "跨行"],
        "route": "/contention",
        "page_title": "并发干扰原语参数配置指南",
        "summary": "配置后台干扰原语（如指针链原语、缓存写原语、跨行/跨页步长原语等）的工作集、访存步长与占空比（注：干扰原语名称仅代表软件访存模式，实际硬件事件需勾选 ☑ PMU 由实板 perf 计数器核实）。",
        "recommended_configs": [
            "缓存写原语 (WS ≤ C_LLC)：总工作集控制在 ≤ 1× C_LLC（树莓派 4B 为 512~1024 KiB；若三核各设 1024 KiB 则总工作集 3072 KiB 已溢出至主存），步长 64B。",
            "跨页步长原语 (4KiB 步长)：工作集 ≥ 2048 KiB（跨越 512+ 个 4KiB 页），步长设为 4096B，建议勾选 ☑ PMU 核实 dTLB-load-misses。",
            "跨行步长原语 (大步长)：工作集 ≥ 2× C_LLC（如 2048~4096 KiB），步长设为 8192B 或更大。",
            "横向对比提示：对比不同干扰原语的致慢幅度时，务必固定『同一被测程序』与『相同激活干扰核数 (1C/2C/3C)』。",
        ],
        "key_buttons": [
            {"label": "打开干扰核配置", "button_text": "配干扰", "route": "/contention", "tip": "进入逐核干扰类型、工作集、步长与占空比设置面板"},
            {"label": "查看共享存储拓扑", "button_text": "存储拓扑", "route": "/contention?view=topology", "tip": "对照四核 L1 / Shared LLC / 总线 / DRAM 拓扑查看各核施压路径"},
            {"label": "保存为自定义方案", "button_text": "保存方案", "route": "/contention", "tip": "将当前调好的多核干扰组合保存到方案库或分享给队友"},
        ],
    },
    {
        "key": "timing_analytics",
        "match_keywords": ["analytics", "wcet_timing", "耗时分布", "直方图", "箱线图", "ecdf", "游标"],
        "route": "/contention?tab=analytics&layer=wcet_timing",
        "page_title": "执行耗时分布（测试结果与数据）",
        "summary": "查看实板单核基线 T_solo、同步开销 O_sync、并发均值 T_corun、中位数 P50、高分位 P95 与实测最大耗时 T_max。",
        "recommended_configs": [
            "顶栏右侧下拉框可随时切换任意一条历史实测记录进行分布对比。",
            "在直方图上先后点击两次可放置 A/B 双游标，精确量出单核峰与多核争用峰的毫秒偏移量。",
            "各图表右侧点击『⊕ / 📌』可将多张图表固定在同屏上下对照。",
        ],
        "key_buttons": [
            {"label": "单多核耗时分布直方图", "button_text": "耗时分布直方图", "route": "/contention?tab=analytics&layer=wcet_timing", "tip": "查看单核与多核并发耗时双峰分布"},
            {"label": "多场景分位箱线图", "button_text": "多场景分位箱线图", "route": "/contention?tab=analytics&layer=wcet_timing", "tip": "对比多组实验的最小值、Q1、P50、Q3 与最大耗时"},
            {"label": "导出学术表格", "button_text": "复制 LaTeX 三线表", "route": "/contention?tab=analytics&layer=wcet_timing", "tip": "一键复制标准 booktabs 三线表源码"},
        ],
    },
    {
        "key": "pmu_analytics",
        "match_keywords": ["pmu_attribution", "pmu", "性能计数", "mpki", "ipc", "雷达图"],
        "route": "/contention?tab=analytics&layer=pmu_attribution",
        "page_title": "PMU 硬件性能计数（多图表切换）",
        "summary": "对比被测线程在单核与多核共运行下的硬件事件计数（cycles、instructions、LLC-load-misses、dTLB-load-misses、bus-cycles）。",
        "recommended_configs": [
            "支持切换 5 种视图：并发/单核倍率柱状图、Log10 原始计数值对比、派生指标双柱图（IPC / LLC MPKI / dTLB MPKI）、六维轮廓雷达图、三线明细表。",
            "若某次运行未显示 PMU 数据，请回到『多核干扰实验台』勾选『☑ PMU』后重新跑一次实测。",
        ],
        "key_buttons": [
            {"label": "并发/单核倍率柱状图", "button_text": "倍率对比柱状图", "route": "/contention?tab=analytics&layer=pmu_attribution", "tip": "直观看出哪类硬件缺失事件在并发时膨胀倍数最高"},
            {"label": "派生效率与缺失率图", "button_text": "派生比率对比图", "route": "/contention?tab=analytics&layer=pmu_attribution", "tip": "对比 IPC 下降幅度与每千条指令缺失率 MPKI"},
            {"label": "多维归一化雷达图", "button_text": "多维归一化雷达图", "route": "/contention?tab=analytics&layer=pmu_attribution", "tip": "观察干扰偏向缓存、页表还是总线周期"},
        ],
    },
    {
        "key": "param_charts",
        "match_keywords": ["view=charts", "参数影响", "主效应", "插值"],
        "route": "/contention?view=charts",
        "page_title": "参数影响分析（测试结果与数据）",
        "summary": "在『测试结果与数据』下分层查看工作集、访存步长、读写模式、占空比、干扰核数五个维度的实测耗时响应曲线与主效应分位箱线图。",
        "recommended_configs": [
            "图中实心菱形 ◆ 表示实板实测点，两点之间的细虚线表示区间插值估算（悬停十字准星会自动标明）。",
            "点击各子图标签旁的『📌』按钮可将感兴趣的维度曲线与五维箱线图同屏固定。",
        ],
        "key_buttons": [
            {"label": "打开参数影响分析", "button_text": "参数影响分析", "route": "/contention?view=charts", "tip": "分析五维干扰参数对受测程序减速比的实测响应规律"},
        ],
    },
    {
        "key": "code_cfg",
        "match_keywords": ["code_cfg", "cfg", "控制流图", "gcc", "汇编", "编译优化"],
        "route": "/contention?view=code_cfg",
        "page_title": "代码与控制流图（程序库与干扰原语静态结构）",
        "summary": "独立于具体 CPU 核心：纯静态检视『真实 C 程序库』与『合成干扰原语库』的源码、@param 宏参数、控制流图（CFG）及不同 GCC 编译等级下的汇编 CFG 对比（不掺杂运行结果）。",
        "recommended_configs": [
            "可在顶部页签自由切换『真实 C 程序库』『合成干扰原语库』与『编译优化与汇编 CFG』，任意程序本身不固定绑定某个 CPU 核心。",
            "在 C 代码注释中写 `// @param [min..max] step=... label=\"...\"` 即可为库程序动态生成调参滑块并联动更新循环次数标尺。",
        ],
        "key_buttons": [
            {"label": "浏览真实基准程序库", "button_text": "真实 C 程序库", "route": "/contention?view=code_cfg", "tip": "按分类与标签选择任意真实 C 程序查看其源码与控制流图"},
            {"label": "浏览合成干扰原语库", "button_text": "合成干扰原语库", "route": "/contention?view=code_cfg", "tip": "查看 7 类合成访存干扰原语的参数化代码与控制流图"},
            {"label": "静态编译与汇编 CFG 对比", "button_text": "编译优化与汇编 CFG", "route": "/contention?view=code_cfg", "tip": "对比不同 GCC 优化等级 (-O0 ~ -O3) 的汇编指令与基本块控制流"},
        ],
    },
    {
        "key": "batch_runner",
        "match_keywords": ["tab=batch", "批量", "矩阵"],
        "route": "/contention?tab=batch",
        "page_title": "批量干扰测试（多程序 × 多配置矩阵）",
        "summary": "自动在单次批跑中遍历 M 款受测 C 基准程序 × N 组干扰配置，输出全样本减速比热力矩阵。",
        "recommended_configs": [
            "可点击快捷扫掠生成器一键压入『核数扩展』『工作集跨越 LLC』『步长扫掠』『正交单通道』配置组。",
        ],
        "key_buttons": [
            {"label": "前往批量干扰测试", "button_text": "批量干扰测试", "route": "/contention?tab=batch", "tip": "批量运行多程序与多干扰组合配对矩阵"},
        ],
    },
    {
        "key": "autotune",
        "match_keywords": ["tab=autotune", "最坏干扰搜索", "自动搜索", "调参"],
        "route": "/contention?tab=autotune",
        "page_title": "最坏干扰搜索（AutoTune 最坏组合搜索与程序库管理）",
        "summary": "管理受测 C 程序库（含板卡适配性预检与标签过滤），并自动演化搜索使受测程序产生最大延时的多核干扰参数组合。",
        "recommended_configs": [
            "选程序前可先点『一键检测本板适配性』，提前排查 malloc 容量、大页或编译选项风险。",
            "搜出的 Top 最坏干扰配置会自动同步到『多板协同测试』供节点一键套用。",
        ],
        "key_buttons": [
            {"label": "前往最坏干扰搜索", "button_text": "最坏干扰搜索", "route": "/contention?tab=autotune", "tip": "自动搜索目标开发板上的最坏多核干扰参数组合"},
        ],
    },
    {
        "key": "multiboard",
        "match_keywords": ["tab=multiboard", "多板", "协同", "流水线", "舱驾"],
        "route": "/contention?tab=multiboard",
        "page_title": "多板协同测试（系统级跨板 DAG / 流水线时限验证）",
        "summary": "最高层分布式测试：每个板卡节点的后台核均可在『固定真实应用组（实际部署工况）』与『最坏干扰搜索结果（安全上界包络）』之间自由切换。",
        "recommended_configs": [
            "推荐先选『按安全等级混搭（推荐）』：让 ASIL-D 控制板保持真实轻载/隔离，让共享感知/座舱板套用『最坏干扰搜索』搜出的 Top-1 配置。",
            "点击顶栏『⇄ 双模式对比』可同屏并排查看真实应用工况与最坏搜索上界的端到端耗时及安全余量差距。",
        ],
        "key_buttons": [
            {"label": "切换固定真实应用组", "button_text": "固定真实应用组", "route": "/contention?tab=multiboard", "tip": "为 CPU 1~3 分别指定程序库中的真实共存业务应用"},
            {"label": "切换最坏干扰搜索结果", "button_text": "最坏干扰搜索结果", "route": "/contention?tab=multiboard", "tip": "一键导入本平台搜出的 Top-1 最坏干扰配置"},
            {"label": "端到端双模式同屏对照", "button_text": "双模式对比", "route": "/contention?tab=multiboard", "tip": "并排对比真实应用链路与最坏搜索上界链路的端到端时延"},
            {"label": "执行多板实测", "button_text": "执行多板协同实测", "route": "/contention?tab=multiboard", "tip": "多块在线板并行实测，单板自动分时硬件在环实测"},
        ],
    },
    {
        "key": "boards",
        "match_keywords": ["/boards", "开发板", "单条命令", "自动搜索", "ssh"],
        "route": "/boards",
        "page_title": "开发板管理与快捷诊断",
        "summary": "自动搜索本机直连/局域网开发板，提供一键分类诊断按键、在线 Web SSH 终端及排他互斥锁。",
        "recommended_configs": [
            "开展实板实时压测前，建议先给目标板卡点『加锁』独占，并检查是否存在外部高负载后台进程（LoadAvg 应接近 0）以及调频器是否为 performance。",
        ],
        "key_buttons": [
            {"label": "前往开发板管理", "button_text": "开发板管理", "route": "/boards", "tip": "查看板卡状态、自动搜索本机开发板或点击单条快捷诊断按钮"},
            {"label": "前往板卡预约日历", "button_text": "板卡预约日历", "route": "/calendar", "tip": "查看横向当天全时段排期并预约独占实测窗口"},
        ],
    },
]


def query_ui_operation_guide(route_hint: str = "") -> dict[str, Any]:
    """根据当前页面 URL 或功能关键词返回精准的按钮操作与参数配置指南"""
    hint = (route_hint or "").strip().lower()
    matched: dict[str, Any] | None = None

    if "tab=multiboard" in hint or "multiboard" in hint or "多板" in hint:
        matched = next(x for x in UI_OPERATION_MAP if x["key"] == "multiboard")
    elif "tab=autotune" in hint or "autotune" in hint or "最坏" in hint:
        matched = next(x for x in UI_OPERATION_MAP if x["key"] == "autotune")
    elif "tab=batch" in hint or "batch" in hint or "批量" in hint:
        matched = next(x for x in UI_OPERATION_MAP if x["key"] == "batch_runner")
    elif "pmu_attribution" in hint or "pmu" in hint or "性能计数" in hint:
        matched = next(x for x in UI_OPERATION_MAP if x["key"] == "pmu_analytics")
    elif "tab=analytics" in hint or "耗时分布" in hint:
        matched = next(x for x in UI_OPERATION_MAP if x["key"] == "timing_analytics")
    elif "view=charts" in hint or "参数影响" in hint:
        matched = next(x for x in UI_OPERATION_MAP if x["key"] == "param_charts")
    elif "view=code_cfg" in hint or "cfg" in hint or "gcc" in hint:
        matched = next(x for x in UI_OPERATION_MAP if x["key"] == "code_cfg")
    elif "/boards" in hint or "/calendar" in hint or "开发板" in hint:
        matched = next(x for x in UI_OPERATION_MAP if x["key"] == "boards")
    else:
        for item in UI_OPERATION_MAP:
            if any(kw.lower() in hint for kw in item["match_keywords"]):
                matched = item
                break

    primary = matched or UI_OPERATION_MAP[0]
    interferer_guide = next(x for x in UI_OPERATION_MAP if x["key"] == "interferer_config")
    return {
        "current_page": primary,
        "parameter_cheat_sheet": interferer_guide["recommended_configs"],
        "all_modules_index": [
            {"key": m["key"], "page_title": m["page_title"], "route": m["route"], "summary": m["summary"]}
            for m in UI_OPERATION_MAP
        ],
    }


# ================================================================
#  2. 纯只读数据库与实验分析查询函数（零副作用）
# ================================================================


async def query_boards_readonly_snapshot(
    db: AsyncSession,
    board_id: int | None = None,
) -> dict[str, Any]:
    stmt = select(Board).where(Board.is_active == True).order_by(Board.id.asc())
    if board_id:
        stmt = stmt.where(Board.id == board_id)
    boards = (await db.execute(stmt)).scalars().all()

    now = utc_now_naive()
    bk_res = await db.execute(
        select(Booking).where(
            Booking.status == "active",
            Booking.end_time >= now,
        )
    )
    bookings_by_board: dict[int, list[dict[str, Any]]] = {}
    for bk in bk_res.scalars().all():
        bookings_by_board.setdefault(bk.board_id, []).append(
            {
                "booking_id": bk.id,
                "user_id": bk.user_id,
                "purpose": bk.purpose,
                "start_time": format_utc_iso(bk.start_time),
                "end_time": format_utc_iso(bk.end_time),
            }
        )

    items: list[dict[str, Any]] = []
    for b in boards:
        hw = parse_hw_info_json(b.hw_info)
        load_1m = hw.get("load_1m") or hw.get("load_avg")
        warnings: list[str] = []
        if b.status != "online" and b.status != "busy":
            warnings.append("开发板当前处于离线状态，需在『开发板管理』检查网线/SSH连通性")
        gov = str(hw.get("governor") or "")
        if gov and gov != "performance":
            warnings.append(f"当前调频策略为 {gov}（建议锁频为 performance 以消除动态调频抖动）")
        try:
            if load_1m is not None and float(str(load_1m).split()[0]) >= 0.8:
                warnings.append(f"检测到板端存在较高外部后台负载 (LoadAvg={load_1m})，可能放大单核与并发计时抖动")
        except ValueError:
            pass

        items.append(
            {
                "id": b.id,
                "name": b.name,
                "board_type": b.board_type,
                "status": b.status,
                "host": b.host,
                "locked_by_user_id": b.locked_by,
                "hw_telemetry_cache": {
                    "model": hw.get("model"),
                    "arch": hw.get("arch"),
                    "cores": hw.get("cores"),
                    "llc_kb": hw.get("llc_kb"),
                    "governor": gov or None,
                    "freq_mhz": hw.get("freq_mhz"),
                    "temp_c": hw.get("temp_c"),
                    "load_avg": load_1m,
                },
                "active_or_upcoming_bookings": bookings_by_board.get(b.id, []),
                "analysis_warnings": warnings,
            }
        )
    return {"readonly": True, "board_count": len(items), "boards": items}


async def query_contention_runs_analysis(
    db: AsyncSession,
    board_id: int | None = None,
    limit: int = 8,
) -> dict[str, Any]:
    lim = max(1, min(20, int(limit or 8)))
    stmt = (
        select(ContentionRun)
        .where(ContentionRun.status == "completed")
        .order_by(ContentionRun.id.desc())
        .limit(lim)
    )
    if board_id:
        stmt = stmt.where(ContentionRun.board_id == board_id)
    rows = (await db.execute(stmt)).scalars().all()

    items: list[dict[str, Any]] = []
    for r in rows:
        try:
            cfg = json.loads(r.config_json or "{}")
            met = json.loads(r.metrics_json or "{}")
        except ValueError:
            continue
        summ = met.get("summary") or {}
        ss = summ.get("slow_and_steady") or {}
        vic = cfg.get("victim") or {}
        rds = met.get("rounds") or []
        corun_vals = [float(pt.get("corun_ms") or 0) for pt in rds if pt.get("corun_ms") is not None]
        computed_cv: float | None = ss.get("corun_cv_pct") or ss.get("cv_corun_pct")
        if computed_cv is None and len(corun_vals) >= 2:
            m_c = sum(corun_vals) / len(corun_vals)
            if m_c > 1e-6:
                import math
                sd_c = math.sqrt(sum((x - m_c) ** 2 for x in corun_vals) / (len(corun_vals) - 1))
                computed_cv = round((sd_c / m_c) * 100.0, 2)
        active_ifs = [
            f"C{c.get('core_id')}:{c.get('real_prog_key') if c.get('source_mode') == 'real' else c.get('primitive')}({c.get('working_set_kb')}K/{c.get('stride_bytes')}B/{c.get('access_mode')})"
            for c in (cfg.get("interferers") or [])
            if c.get("enabled")
        ]
        items.append(
            {
                "run_id": r.id,
                "name": r.name,
                "board_id": r.board_id,
                "created_at": format_utc_iso(r.created_at),
                "victim": f"C{vic.get('core_id', 0)} {vic.get('prog_label') or vic.get('kind')} ({vic.get('working_set_kb')}KiB)",
                "active_interferers": active_ifs,
                "rounds_count": summ.get("total_rounds", len(met.get("rounds") or [])),
                "solo_mean_ms": summ.get("solo_mean_ms"),
                "sync_overhead_ms": summ.get("overhead_mean_ms"),
                "corun_mean_ms": summ.get("corun_mean_ms"),
                "net_delay_mean_ms": summ.get("net_delay_mean_ms"),
                "net_delay_pct": summ.get("net_delay_pct"),
                "slowdown_ratio": summ.get("slowdown_ratio"),
                "corun_p50_ms": ss.get("corun_p50_ms"),
                "corun_p95_ms": ss.get("corun_p95_ms"),
                "corun_max_ms": ss.get("corun_max_ms"),
                "corun_cv_pct": computed_cv,
                "p_value": summ.get("p_value"),
                "significant_3pct": summ.get("significant_3pct"),
                "has_pmu_counters": bool(summ.get("pmu_events")),
            }
        )
    return {"readonly": True, "count": len(items), "runs": items}


async def query_run_pmu_and_rounds_detail(
    db: AsyncSession,
    run_id: int = 0,
    board_id: int | None = None,
) -> dict[str, Any]:
    target: ContentionRun | None = None
    if run_id and int(run_id) > 0:
        target = await db.get(ContentionRun, int(run_id))
    else:
        stmt = select(ContentionRun).where(ContentionRun.status == "completed").order_by(ContentionRun.id.desc()).limit(15)
        if board_id:
            stmt = stmt.where(ContentionRun.board_id == board_id)
        cands = (await db.execute(stmt)).scalars().all()
        for c in cands:
            try:
                m = json.loads(c.metrics_json or "{}")
                if (m.get("summary") or {}).get("pmu_events"):
                    target = c
                    break
            except ValueError:
                pass
        if not target and cands:
            target = cands[0]

    if not target:
        return {"readonly": True, "found": False, "message": "暂无已完成的实测记录"}

    cfg = json.loads(target.config_json or "{}")
    met = json.loads(target.metrics_json or "{}")
    summ = met.get("summary") or {}
    pmu_corun: dict[str, Any] = summ.get("pmu_events") or {}
    pmu_solo: dict[str, Any] = summ.get("pmu_solo_events") or {}

    pmu_comparison: list[dict[str, Any]] = []
    for ev_key, corun_val in pmu_corun.items():
        solo_val = pmu_solo.get(ev_key)
        c_num = float(corun_val or 0)
        s_num = float(solo_val or 0) if solo_val is not None else None
        ratio = round(c_num / s_num, 3) if (s_num and s_num > 0) else None
        pmu_comparison.append(
            {
                "event": ev_key,
                "solo_count": int(s_num) if s_num is not None else None,
                "corun_count": int(c_num),
                "corun_vs_solo_ratio": ratio,
            }
        )

    def _calc_derived(ev_map: dict[str, Any]) -> dict[str, float | None]:
        cyc = float(ev_map.get("cycles") or 0)
        ins = float(ev_map.get("instructions") or 0)
        llc_m = float(ev_map.get("LLC-load-misses") or ev_map.get("cache-misses") or 0)
        tlb_m = float(ev_map.get("dTLB-load-misses") or 0)
        return {
            "ipc": round(ins / cyc, 3) if cyc > 0 else None,
            "llc_mpki": round((llc_m / ins) * 1000.0, 3) if ins > 0 else None,
            "dtlb_mpki": round((tlb_m / ins) * 1000.0, 3) if ins > 0 else None,
        }

    return {
        "readonly": True,
        "found": True,
        "run_id": target.id,
        "name": target.name,
        "board_id": target.board_id,
        "victim": cfg.get("victim"),
        "interferers": cfg.get("interferers"),
        "summary_stats": {
            k: v
            for k, v in summ.items()
            if k not in ("pmu_events", "pmu_solo_events", "pmu_topology")
        },
        "rounds": met.get("rounds") or [],
        "has_pmu": bool(pmu_corun),
        "pmu_events_comparison": pmu_comparison,
        "pmu_derived_solo": _calc_derived(pmu_solo) if pmu_solo else None,
        "pmu_derived_corun": _calc_derived(pmu_corun) if pmu_corun else None,
    }


async def query_worst_search_and_batch_summary(
    db: AsyncSession,
    board_id: int | None = None,
) -> dict[str, Any]:
    at_stmt = select(AutoTuneJob).where(AutoTuneJob.status.in_(["completed", "stopped"])).order_by(AutoTuneJob.id.desc()).limit(5)
    bt_stmt = select(BatchContentionJob).where(BatchContentionJob.status.in_(["completed", "stopped"])).order_by(BatchContentionJob.id.desc()).limit(5)
    if board_id:
        at_stmt = at_stmt.where(AutoTuneJob.board_id == board_id)
        bt_stmt = bt_stmt.where(BatchContentionJob.board_id == board_id)

    at_rows = (await db.execute(at_stmt)).scalars().all()
    bt_rows = (await db.execute(bt_stmt)).scalars().all()

    autotune_list: list[dict[str, Any]] = []
    for j in at_rows:
        try:
            res = json.loads(j.result_json or "{}")
        except ValueError:
            continue
        top = res.get("top_suite") or []
        autotune_list.append(
            {
                "job_id": j.id,
                "name": j.name,
                "board_id": j.board_id,
                "mode": j.mode,
                "evaluated": res.get("evaluated"),
                "top_worst_candidates": [
                    {
                        "rank": idx + 1,
                        "label": c.get("label"),
                        "geo_slowdown": c.get("geo_slowdown"),
                        "dominant_primitive": c.get("dominant_primitive"),
                        "interferers": c.get("interferers"),
                        "per_program": c.get("per_program"),
                    }
                    for idx, c in enumerate(top[:5])
                ],
            }
        )

    batch_list: list[dict[str, Any]] = []
    for b in bt_rows:
        try:
            res = json.loads(b.result_json or "{}")
        except ValueError:
            continue
        flat = sorted(
            (res.get("flat_rows") or []),
            key=lambda x: float(x.get("hwm_if") or x.get("if_trim") or 0),
            reverse=True,
        )
        batch_list.append(
            {
                "batch_id": b.id,
                "name": b.name,
                "board_id": b.board_id,
                "completed_pairs": res.get("completed_pairs"),
                "peak_if": res.get("peak_if"),
                "peak_hwm_if": res.get("peak_hwm_if"),
                "peak_pair_label": res.get("peak_pair_label"),
                "top_5_contended_pairs": flat[:5],
            }
        )

    return {
        "readonly": True,
        "autotune_jobs": autotune_list,
        "batch_jobs": batch_list,
    }


async def query_c_program_library_analysis(
    db: AsyncSession,
    user: User,
    board_id: int | None = None,
    keyword: str = "",
) -> dict[str, Any]:
    bundle = await get_c_library_with_board_compat(db=db, current_user_id=user.id, board_id=board_id)
    kw = (keyword or "").strip().lower()
    progs: list[dict[str, Any]] = []
    for p in bundle.get("programs") or []:
        hay = f"{p.get('name', '')} {p.get('category', '')} {' '.join(p.get('shared_resources') or [])} {p.get('sensitivity_tags', '')}".lower()
        if kw and kw not in hay:
            continue
        compat = p.get("compat") or {}
        progs.append(
            {
                "key": p.get("key"),
                "name": p.get("name"),
                "category": p.get("category"),
                "working_set_kb": p.get("working_set_kb"),
                "shared_resources": p.get("shared_resources"),
                "param_tags": [t.get("name") for t in (p.get("param_tags") or [])],
                "board_compat_tier": compat.get("tier_label"),
                "board_run_badge": compat.get("run_badge"),
                "compat_issues": compat.get("issues") or [],
            }
        )
    return {
        "readonly": True,
        "board_env": bundle.get("board_env"),
        "compat_summary": bundle.get("compat_summary"),
        "program_count": len(progs),
        "programs": progs,
    }


def query_multiboard_pipeline_analysis(scenario_key: str = "") -> dict[str, Any]:
    sk = (scenario_key or "").strip()
    items = [s for s in PUBLIC_MULTIBOARD_SCENARIOS if not sk or s["key"] == sk]
    if not items:
        items = PUBLIC_MULTIBOARD_SCENARIOS
    return {
        "readonly": True,
        "methodology_note": (
            "多板协同支持每个节点独立切换『固定真实应用组 (real_apps)』与『最坏干扰搜索结果 (worst_search)』："
            "前者测常态业务部署下的实际端到端耗时，后者将单板搜出的 Top 最坏争用注入混合关键级节点以检验端到端安全余量边界。"
        ),
        "scenarios": items,
    }


def build_readonly_tool_handlers(
    db: AsyncSession,
    user: User,
    default_board_id: int | None = None,
    current_route: str = "",
) -> dict[str, Callable[..., Any]]:
    """为大模型构建 100% 纯只读的 Function Calling 工具集（无任何写库或板端执行入口）"""

    async def _h_ui_guide(route_hint: str = "") -> dict[str, Any]:
        return query_ui_operation_guide(route_hint or current_route)

    async def _h_boards(board_id: int | None = None) -> dict[str, Any]:
        return await query_boards_readonly_snapshot(db, board_id or default_board_id)

    async def _h_runs(board_id: int | None = None, limit: int = 8) -> dict[str, Any]:
        return await query_contention_runs_analysis(db, board_id or default_board_id, limit)

    async def _h_pmu_detail(run_id: int = 0) -> dict[str, Any]:
        return await query_run_pmu_and_rounds_detail(db, run_id=run_id, board_id=default_board_id)

    async def _h_worst_and_batch(board_id: int | None = None) -> dict[str, Any]:
        return await query_worst_search_and_batch_summary(db, board_id or default_board_id)

    async def _h_c_lib(board_id: int | None = None, keyword: str = "") -> dict[str, Any]:
        return await query_c_program_library_analysis(db, user, board_id or default_board_id, keyword)

    async def _h_multiboard(scenario_key: str = "") -> dict[str, Any]:
        return query_multiboard_pipeline_analysis(scenario_key)

    return {
        "get_ui_operation_guide": _h_ui_guide,
        "get_boards_readonly_snapshot": _h_boards,
        "get_contention_runs_analysis": _h_runs,
        "get_run_pmu_and_rounds_detail": _h_pmu_detail,
        "get_worst_search_and_batch_summary": _h_worst_and_batch,
        "get_c_program_library_analysis": _h_c_lib,
        "get_multiboard_pipeline_analysis": _h_multiboard,
    }


# ================================================================
#  3. 免外部 API Key 时的内置本地只读分析与按钮导引引擎
# ================================================================


async def run_local_readonly_fallback_analysis(
    db: AsyncSession,
    user: User,
    message: str,
    board_id: int | None = None,
    current_route: str = "",
) -> tuple[str, list[dict[str, str]]]:
    """当尚未配置外部云端/本地大模型密钥时，基于 7 类只读分析接口即时生成精准数据解读与界面按钮指引"""
    q = (message or "").strip().lower()
    guide_bundle = query_ui_operation_guide(q if any(k in q for k in ("多板", "pmu", "最坏", "批量", "cfg", "开发板", "参数影响")) else current_route)
    cur_page = guide_bundle["current_page"]
    suggested_buttons: list[dict[str, str]] = list(cur_page.get("key_buttons") or [])[:4]

    lines: list[str] = []

    # 1) 若询问按钮、配置、操作步骤、步长或当前页怎么用
    is_ui_q = any(k in q for k in ("按钮", "怎么", "如何", "在哪", "配置", "操作", "提示", "步长", "工作集", "向导", "本页"))
    # 2) 若询问 PMU / 硬件计数器 / MPKI / IPC
    is_pmu_q = any(k in q for k in ("pmu", "性能计数", "计数器", "mpki", "ipc", "缺失", "cache", "llc", "tlb"))
    # 3) 若询问最坏干扰搜索 / AutoTune / 批量 / 多板
    is_search_q = any(k in q for k in ("最坏", "搜索", "autotune", "批量", "多板", "协同"))
    # 4) 若询问开发板状态 / 温度 / 锁频 / 负载
    is_board_q = any(k in q for k in ("开发板", "板卡", "温度", "负载", "governor", "定频", "锁频", "占用"))

    if is_ui_q:
        lines.append(f"### 📍 当前界面导引：{cur_page['page_title']}")
        lines.append(cur_page["summary"])
        lines.append("\n**推荐配置与操作步骤：**")
        for idx, cfg_tip in enumerate(cur_page["recommended_configs"], 1):
            lines.append(f"{idx}. {cfg_tip}")
        lines.append("\n**可点击的界面按钮（点击下方快捷标签可在页面上直接高亮定位该按钮）：**")
        for btn in cur_page["key_buttons"]:
            lines.append(f"- **「{btn['button_text']}」**（{btn['label']}）：{btn['tip']}")

    if is_board_q:
        b_snap = await query_boards_readonly_snapshot(db, board_id)
        lines.append("### 🖥️ 开发板只读遥测快照")
        if not b_snap["boards"]:
            lines.append("- 当前暂无活跃开发板记录，请前往『开发板管理』点击「自动搜索本机开发板」。")
        for b in b_snap["boards"]:
            hw = b["hw_telemetry_cache"]
            lines.append(
                f"- **{b['name']}** (`{b['status']}`)：{hw.get('cores') or '?'} 核 · LLC `{hw.get('llc_kb') or '?'} KiB` · "
                f"调频 `{hw.get('governor') or '未知'}` · 结温 `{hw.get('temp_c') or '—'}°C` · 外部负载 `{hw.get('load_avg') or '—'}`"
            )
            for w in b["analysis_warnings"]:
                lines.append(f"  - ⚠️ {w}")

    if is_pmu_q:
        pmu_det = await query_run_pmu_and_rounds_detail(db, run_id=0, board_id=board_id)
        lines.append("### 📊 PMU 硬件性能计数器只读分析")
        if not pmu_det.get("found") or not pmu_det.get("has_pmu"):
            lines.append("- 当前尚未找到携带 PMU 计数器的实测记录。请在『多核干扰实验台』右下角勾选 **「☑ PMU」** 后点击 **「▶ 开始测试」**。")
        else:
            lines.append(f"- 分析记录：**#{pmu_det['run_id']} {pmu_det['name']}**")
            ds = pmu_det.get("pmu_derived_solo") or {}
            dc = pmu_det.get("pmu_derived_corun") or {}
            if ds.get("ipc") is not None and dc.get("ipc") is not None:
                lines.append(
                    f"- 流水线指令吞吐 `IPC`：单核 `{ds['ipc']}` → 并发 `{dc['ipc']}`；"
                    f"`LLC MPKI`：单核 `{ds.get('llc_mpki')}` → 并发 `{dc.get('llc_mpki')}`；"
                    f"`dTLB MPKI`：单核 `{ds.get('dtlb_mpki')}` → 并发 `{dc.get('dtlb_mpki')}`。"
                )
            for ev in pmu_det.get("pmu_events_comparison") or []:
                ratio_str = f"（并发/单核 `{ev['corun_vs_solo_ratio']}×`）" if ev["corun_vs_solo_ratio"] else ""
                lines.append(f"  - `{ev['event']}`：单核 `{ev['solo_count']}` → 并发 `{ev['corun_count']}` {ratio_str}")

    if is_search_q:
        wb = await query_worst_search_and_batch_summary(db, board_id)
        lines.append("### 🔍 最坏干扰搜索与多板协同分析")
        if wb["autotune_jobs"]:
            j0 = wb["autotune_jobs"][0]
            lines.append(f"- 最近搜索任务：**#{j0['job_id']} {j0['name']}**（已评估 `{j0['evaluated']}` 组候选）")
            for cand in j0["top_worst_candidates"][:3]:
                lines.append(f"  - Top-{cand['rank']}（几何平均减速 `{cand['geo_slowdown']}×`）：`{cand['label']}`")
            lines.append("- 在『多板协同测试』中点击任意节点，将后台核模式切为 **「最坏干扰搜索结果」** 即可直接套用上述配置。")
        else:
            lines.append("- 当前板卡暂无已完成的『最坏干扰搜索』记录，可前往左侧菜单「最坏干扰搜索」自动搜索峰值争用组合。")

    # 默认（或用户直接问“分析实验数据/耗时/为什么慢”）补充最近实测时序统计解读
    if not lines or any(k in q for k in ("分析", "实验", "数据", "耗时", "结果", "抖动", "同步开销", "减速")):
        runs_data = await query_contention_runs_analysis(db, board_id, limit=4)
        lines.append("### ⏱️ 最近多核实测耗时只读诊断")
        if not runs_data["runs"]:
            lines.append("- 当前暂无已完成的单次实测记录。可在『多核干扰实验台』点击 **「▶ 开始测试」** 获取实板配对数据。")
        else:
            latest = runs_data["runs"][0]
            lines.append(
                f"- 最新记录：**#{latest['run_id']} {latest['name']}**（全样本 `{latest['rounds_count']}` 轮，受测 `{latest['victim']}`）"
            )
            lines.append(
                f"  - 单核基线 `T_solo = {latest['solo_mean_ms']} ms` · 同步开销 `O_sync = {latest['sync_overhead_ms']} ms` · "
                f"并发均值 `T_corun = {latest['corun_mean_ms']} ms`（`{latest['slowdown_ratio']}×`）"
            )
            lines.append(
                f"  - 中位数 `P50 = {latest['corun_p50_ms']} ms` · `P95 = {latest['corun_p95_ms']} ms` · "
                f"实测最大耗时 `T_max = {latest['corun_max_ms']} ms` · 波动变异系数 `CV = {latest['corun_cv_pct']}%`"
            )
            if not latest["active_interferers"] and float(latest.get("corun_cv_pct") or 0) > 20.0:
                lines.append(
                    "  - 💡 **诊断提示**：该记录为 0 后台干扰核的独立基线，但轮间波动较大（`CV > 20%`），通常由板卡上同时运行的外部后台进程抢占或共享总线引起，建议先在『开发板管理』核查板端外部负载。"
                )
            elif latest["active_interferers"]:
                lines.append(
                    f"  - 激活干扰核：`{' + '.join(latest['active_interferers'])}`，净争用增量 `+{latest['net_delay_mean_ms']} ms (+{latest['net_delay_pct']}%)`。"
                )

    lines.append(
        "\n🔒 **权限声明**：当前以 **AI 只读分析子用户 (`ai_analyst`)** 身份运行（无修改与板卡执行权限）。如需自由多轮深度推理，可在「⚙️ 模型」中接入 DeepSeek / Gemini / Qwen / 本地 Ollama。"
    )
    return "\n".join(lines), suggested_buttons


def get_ai_subuser_capabilities_manifest() -> dict[str, Any]:
    """返回 AI 只读分析子用户的完整接口契约清单与权限边界说明"""
    return {
        "role": "ai_analyst",
        "role_hierarchy": "admin (管理员) > user (普通用户) > viewer (观察者) > ai_analyst (AI 只读分析子用户)",
        "security_guarantee": "严格只读：仅开放 GET 分析查询接口与只读对话接口，协议层硬性拦截一切 POST/PUT/DELETE 修改及板端 SSH/串口执行。",
        "readonly_endpoints": [
            {"method": "GET", "path": "/api/ai-analyst/capabilities", "desc": "获取 AI 子用户权限边界与可调用的只读工具 Schema"},
            {"method": "GET", "path": "/api/ai-analyst/ui-guide?route_hint=/contention", "desc": "查询指定页面的按钮说明、参数配置范围与操作指引"},
            {"method": "GET", "path": "/api/ai-analyst/boards-overview", "desc": "只读获取开发板核数、LLC容量、调频器、温度与外部负载快照"},
            {"method": "GET", "path": "/api/ai-analyst/contention-runs?limit=10", "desc": "只读获取多核干扰实测汇总统计（T_solo/O_sync/T_corun/P50/P95/T_max）"},
            {"method": "GET", "path": "/api/ai-analyst/contention-runs/0", "desc": "只读获取单次实测的逐轮采样明细与 PMU 硬件计数器对比倍率"},
            {"method": "GET", "path": "/api/ai-analyst/worst-search-and-batch", "desc": "只读获取『最坏干扰搜索』Top 候选与『批量干扰测试』峰值对"},
            {"method": "GET", "path": "/api/ai-analyst/program-library", "desc": "只读获取受测 C 程序库的共享硬件资源标签与板卡适配性预检状态"},
            {"method": "GET", "path": "/api/ai-analyst/multiboard-scenarios", "desc": "只读获取多板协同流水线拓扑、预算与双模式配置定义"},
        ],
        "function_calling_tools": TOOLS,
    }
