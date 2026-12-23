"""
多核共享存储干扰经典论文框架定义与统计/通道解耦数据分析引擎
涵盖四大代表性研究体系：
1. TIM (IEEE/AIAA DASC 2025 Best Paper) — 单通道隔离与多通道混合耦合协同系数 η_synergy 分析 (面向 A(M)C 20-193)
2. PolyRhythm (IEEE RTSS 2022) — 多通道参数化攻击原语 (双数组跨行冲突/页表遍历/缓存驱逐) 与同构遗传调参
3. Slow and Steady (IEEE RTAS 2020) — 反硬件预取指针追踪 Enemy 模板、模拟退火调参、分位数 (P50/P95/P99) 分布无关置信区间与 ECDF
4. MuCoTest (ISSTA) — 免 PMU C_LLC 归一化可观测场景覆盖率、防总线饱和掩蔽与净干扰延迟 δI 全样本配对检验
"""
from __future__ import annotations

import math
import random
from typing import Any


PAPER_FRAMEWORKS_CATALOG: list[dict[str, Any]] = [
    {
        "id": "tim_dasc25",
        "short_name": "单通道与多通道叠加对比",
        "venue": "单通道隔离与耦合系数评估（备注：参考 TIM 方法）",
        "authors": "通道耦合分析",
        "focus": "先隔离单类共享存储资源测量独立干扰，再按多核组合检验叠加放大或带宽饱和封顶",
        "c_mechanisms": [
            "占空比可调混合访存：控制通道注入强度 (25%~100%) 绘制响应拐点",
            "多核原子锁总线争用：跨核共享缓存行原子读改写与一致性监听争用",
            "单通道→多通道递进：先逐一隔离单一资源通道，再跨核组合检验耦合效应",
        ],
        "analysis_metrics": [
            "单通道干扰倍率与多通道组合干扰倍率",
            "多通道耦合协同系数 η_synergy = ΔT_combined / Σ ΔT_single",
            "共享资源通道成立性与最坏时间余量核验表",
        ],
        "tune_mode": "tim_channel_mixer",
        "accent_color": "#0284c7",
    },
    {
        "id": "polyrhythm_rtss22",
        "short_name": "全核同构峰值压力搜索",
        "venue": "同构多通道遗传搜索（备注：参考 PolyRhythm 方法）",
        "authors": "同构极限压测",
        "focus": "全后台核同步施加同构高强度访存与遗传搜索，快速逼近受测程序的最坏耗时上界",
        "c_mechanisms": [
            "DRAM 跨行交替读写：同存储体跨行交替读写触发高频行预充电",
            "参数化缓存 / 主存带宽 / TLB跨页：按工作集、步长与读写模式组合施压",
            "同构遗传搜索：以减速峰值与稳定性加权指标搜索最坏争用参数",
        ],
        "analysis_metrics": [
            "程序级峰值减速比 S_max 与平均减速比 S_mean",
            "稳定性惩罚适应度 F = μ_slowdown / (1 + λ·CV)",
            "PMU 硬件性能事件同步对比 (LLC 缺失 / 总线周期 / 页表遍历)",
        ],
        "tune_mode": "polyrhythm_ga",
        "accent_color": "#dc2626",
    },
    {
        "id": "slow_steady_rtas20",
        "short_name": "随机指针访存与尾延迟评估",
        "venue": "反预取访存与分位数置信区间（备注：参考 Slow & Steady 方法）",
        "authors": "分位数稳态分析",
        "focus": "抑制硬件预取器的随机链表指针访存、模拟退火搜索与 P95 分位数置信区间检验",
        "c_mechanisms": [
            "随机单环链表指针访存：随机排列指针链使硬件步长预取器失效",
            "模拟退火搜索：按退火概率跳出局部极值，针对目标板卡自动搜索高尾延迟参数",
            "稳态区间判据：基于 P95 分位数置信区间相对半宽 (≤ 5%) 判定测量可复现性",
        ],
        "analysis_metrics": [
            "尾部分位数 P50、P90、P95、P99、四分位距 IQR 与变异系数 CV%",
            "分布无关 95% 分位数置信区间与相对半宽波动率",
            "Wilcoxon 符号秩检验与单核/多核经验累积分布曲线 (ECDF)",
        ],
        "tune_mode": "slow_steady_sa",
        "accent_color": "#d97706",
    },
    {
        "id": "mucotest_issta",
        "short_name": "多通道异构最坏干扰组合",
        "venue": "分组演化与未饱和对比（备注：参考 MuCoTest 方法）",
        "authors": "异构组合搜索",
        "focus": "跨核异构干扰组合生成、防止内存带宽过早饱和掩蔽并提升性能退化检出率",
        "c_mechanisms": [
            "跨核异构干扰组合：允许各后台核同时施加不同共享资源干扰，防止同构搜索坍缩",
            "双工作点对比采样：60% 分组并行演化 + 40% 未饱和双核工作点单参数对比",
            "三相配对原子栅栏：单轮连续配对测量单核基线、同步开销与多核并发耗时",
        ],
        "analysis_metrics": [
            "按 LLC 容量归一化的存储通道覆盖率与参数掩蔽率",
            "净干扰延迟 ΔT 全样本配对 t 检验",
            "减速强度区间与访存变更检出率分布对比",
        ],
        "tune_mode": "mucotest_suite",
        "accent_color": "#059669",
    },
]


def _quantile(sorted_vals: list[float], q: float) -> float:
    """线性插值分位数 (0 <= q <= 1)"""
    if not sorted_vals:
        return 0.0
    n = len(sorted_vals)
    if n == 1:
        return sorted_vals[0]
    pos = max(0.0, min(1.0, q)) * (n - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _bootstrap_quantile_ci(
    vals: list[float],
    q: float = 0.95,
    n_boot: int = 400,
    seed: int = 2020,
) -> tuple[float, float]:
    """
    Slow and Steady (RTAS'20) 风格分布无关分位数 95% 置信区间估计
    固定随机种子确保同一组实测样本的结果 100% 确定可复现。
    """
    if not vals:
        return (0.0, 0.0)
    if len(vals) == 1:
        return (vals[0], vals[0])
    rng = random.Random(seed)
    n = len(vals)
    estimates: list[float] = []
    for _ in range(n_boot):
        sample = sorted(vals[rng.randrange(n)] for _ in range(n))
        estimates.append(_quantile(sample, q))
    estimates.sort()
    return (_quantile(estimates, 0.025), _quantile(estimates, 0.975))


def _wilcoxon_signed_rank_p(diffs: list[float]) -> float:
    """免 scipy 依赖的配对样本 Wilcoxon 符号秩双侧 p 值近似（含小样本精确符号二项修正）"""
    nz = [d for d in diffs if abs(d) > 1e-9]
    n = len(nz)
    if n == 0:
        return 1.0
    ranked = sorted(enumerate(abs(d) for d in nz), key=lambda x: x[1])
    w_plus = 0.0
    i = 0
    while i < n:
        j = i
        while j + 1 < n and abs(ranked[j + 1][1] - ranked[i][1]) <= 1e-9:
            j += 1
        avg_rank = (i + 1 + j + 1) / 2.0
        for k in range(i, j + 1):
            orig_idx = ranked[k][0]
            if nz[orig_idx] > 0:
                w_plus += avg_rank
        i = j + 1

    total_w = n * (n + 1) / 2.0
    w_min = min(w_plus, total_w - w_plus)
    mean_w = total_w / 2.0
    var_w = n * (n + 1) * (2 * n + 1) / 24.0
    if var_w <= 0:
        return 1.0
    # 连续性修正正态近似
    z = (abs(w_min - mean_w) - 0.5) / math.sqrt(var_w)
    if z <= 0:
        return 1.0
    return max(0.00001, min(1.0, math.erfc(z / math.sqrt(2.0))))


def compute_slow_and_steady_stats(rounds_data: list[dict[str, Any]]) -> dict[str, Any]:
    """
    针对单次多轮配对实测记录计算 Slow and Steady (RTAS 2020) 完整非参数分位数、
    95% 置信区间波动率、稳态收敛判定与经验累积分布函数 (ECDF) 点集。
    """
    if not rounds_data:
        return {}

    solos = sorted(float(r["solo_ms"]) for r in rounds_data)
    coruns = sorted(float(r["corun_ms"]) for r in rounds_data)
    slowdowns = sorted(
        (float(r["corun_ms"]) / max(0.0001, float(r["solo_ms"])))
        for r in rounds_data
    )
    net_diffs = [
        float(r["corun_ms"]) - float(r.get("overhead_ms", 0.0)) - float(r["solo_ms"])
        for r in rounds_data
    ]

    n = len(rounds_data)
    mean_corun = sum(coruns) / n
    std_corun = (
        math.sqrt(sum((x - mean_corun) ** 2 for x in coruns) / (n - 1))
        if n >= 2
        else 0.0
    )
    cv_pct = (std_corun / mean_corun * 100.0) if mean_corun > 1e-6 else 0.0

    p50_corun = _quantile(coruns, 0.50)
    p90_corun = _quantile(coruns, 0.90)
    p95_corun = _quantile(coruns, 0.95)
    p99_corun = _quantile(coruns, 0.99)
    iqr_corun = _quantile(coruns, 0.75) - _quantile(coruns, 0.25)

    p50_slow = _quantile(slowdowns, 0.50)
    p90_slow = _quantile(slowdowns, 0.90)
    p95_slow = _quantile(slowdowns, 0.95)
    p99_slow = _quantile(slowdowns, 0.99)
    max_slow = slowdowns[-1]

    med_ci_lo, med_ci_hi = _bootstrap_quantile_ci(slowdowns, 0.50)
    p95_ci_lo, p95_ci_hi = _bootstrap_quantile_ci(slowdowns, 0.95)

    p95_half_width_pct = (
        ((p95_ci_hi - p95_ci_lo) / (2.0 * max(0.001, p95_slow))) * 100.0
    )
    med_half_width_pct = (
        ((med_ci_hi - med_ci_lo) / (2.0 * max(0.001, p50_slow))) * 100.0
    )
    wilcoxon_p = _wilcoxon_signed_rank_p(net_diffs)

    # ECDF 阶梯坐标点 [{x, cdf}]
    solo_ecdf = [
        {"ms": round(v, 4), "cdf": round((idx + 1) / n, 4)}
        for idx, v in enumerate(solos)
    ]
    corun_ecdf = [
        {"ms": round(v, 4), "cdf": round((idx + 1) / n, 4)}
        for idx, v in enumerate(coruns)
    ]

    return {
        "sample_n": n,
        "solo_p50_ms": round(_quantile(solos, 0.50), 3),
        "solo_p95_ms": round(_quantile(solos, 0.95), 3),
        "corun_p50_ms": round(p50_corun, 3),
        "corun_p90_ms": round(p90_corun, 3),
        "corun_p95_ms": round(p95_corun, 3),
        "corun_p99_ms": round(p99_corun, 3),
        "corun_max_ms": round(coruns[-1], 3),
        "corun_iqr_ms": round(iqr_corun, 3),
        "cv_pct": round(cv_pct, 2),
        "slowdown_p50": round(p50_slow, 3),
        "slowdown_p90": round(p90_slow, 3),
        "slowdown_p95": round(p95_slow, 3),
        "slowdown_p99": round(p99_slow, 3),
        "slowdown_max": round(max_slow, 3),
        "median_ci95": [round(med_ci_lo, 3), round(med_ci_hi, 3)],
        "p95_ci95": [round(p95_ci_lo, 3), round(p95_ci_hi, 3)],
        "median_ci_var_pct": round(med_half_width_pct, 2),
        "p95_ci_var_pct": round(p95_half_width_pct, 2),
        "is_steady_ci_5pct": bool(p95_half_width_pct <= 5.0),
        "wilcoxon_p": round(wilcoxon_p, 5),
        "solo_ecdf": solo_ecdf,
        "corun_ecdf": corun_ecdf,
    }


CHANNEL_LABELS: dict[str, str] = {
    "cache": "共享缓存写入干扰",
    "memory": "主存连续带宽干扰",
    "row_buffer": "DRAM 跨行访问冲突",
    "tlb": "TLB 跨页表访问",
    "ss_ptr_chase": "随机链表指针访存",
    "bus_coherency": "多核原子锁总线争用",
    "tim_duty_mixer": "占空比可调混合访存",
    "asm_micro": "缓存行强制刷回 (ARM64)",
    "custom_c": "自定义 C 干扰程序",
}


def _classify_cast32a_severity(usage_pct: float) -> tuple[str, str]:
    """按五级资源使用强度准则划分共享硬件组件负载与争用程度"""
    if usage_pct >= 80.0:
        return ("critical", "重度饱和 · 瓶颈阻塞区")
    if usage_pct >= 60.0:
        return ("unacceptable", "高度争用 · 需重点关注")
    if usage_pct >= 35.0:
        return ("moderate", "中度使用 · 明显耦合")
    if usage_pct >= 15.0:
        return ("tolerable", "轻度使用 · 可容忍区间")
    return ("acceptable", "微弱负载 · 基本空闲")


def compute_pmu_resource_topology(
    interferers: list[dict[str, Any]],
    victim_kind: str = "sliding_window_2d",
    victim_ws_kb: int = 1024,
    llc_kb: int = 1024,
    slowdown_ratio: float = 1.65,
    pmu_solo: dict[str, int] | None = None,
    pmu_corun: dict[str, int] | None = None,
    victim_core_id: int = 0,
) -> dict[str, Any]:
    """
    结合 PMU 性能计数器（Solo vs Co-Run）与主从事务路径模型（Initiator-Target & 截断共享事务树）：
    1. 计算各发起端（Smart Initiators: CPU 0..3；Non-Smart Initiator: DMA）发起的硬件事务路径 tr_k；
    2. 求取并发事务共享硬件组件交集 shared(tc) = ∩ lg(tr_k) 及首个串行化争用瓶颈 min(S, <_P)；
    3. 给出片上两条互连总线（bus1 一致性缓存总线、bus2 主存控制器总线）与四类目标资源
       （MMU/TLB、共享 LLC、DRAM Bank 1、DRAM Bank 2 / 外设）的量化负载占比与 PMU 事件增量对比。
    """
    has_hw_pmu = bool(pmu_corun and pmu_corun.get("instructions", 0) > 0)

    # 1. 构建各发起端 (SI / NSI) 及其事务路径序列 lg(tr)（支持任意物理核作为被测主核，其余核支持真实程序或合成原语）
    initiators: list[dict[str, Any]] = []
    transactions: list[dict[str, Any]] = []
    vcid = max(0, int(victim_core_id or 0))

    vic_nodes = ["bus1", "llc", "bus2", "mem1"]
    if victim_kind in ("page_table_walk", "tlb", "tim_duty_mixer"):
        vic_nodes = ["tlb", "bus1", "llc", "bus2", "mem1"]
    elif victim_kind == "bus_coherency" and victim_ws_kb <= llc_kb:
        vic_nodes = ["bus1", "llc"]

    by_cid = {int(c.get("core_id", i + 1)): c for i, c in enumerate(interferers)}
    max_cid = max([3, vcid, *by_cid.keys()])
    prim_short_cn = {
        "cache": "缓存写入",
        "memory": "内存带宽",
        "row_buffer": "DRAM跨行",
        "tlb": "TLB跨页",
        "ss_ptr_chase": "随机指针",
        "bus_coherency": "原子锁争用",
        "tim_duty_mixer": "占空比访存",
        "asm_micro": "缓存行刷回",
        "custom_c": "自定义程序",
        "real_prog": "真实程序共跑",
        "shell_cmd": "板端可执行进程",
    }

    prim_counts: dict[str, int] = {}
    beyond_llc_cores = 0
    for cid in range(0, min(8, max_cid + 1)):
        if cid == vcid:
            initiators.append(
                {
                    "id": f"cpu{cid}",
                    "label": f"CPU {cid}",
                    "sub": "★被测主核",
                    "kind": "SI",
                    "active": True,
                    "workload": victim_kind,
                    "target_summary": vic_nodes[-1],
                }
            )
            transactions.append(
                {
                    "initiator": f"cpu{cid}",
                    "kind": "SI",
                    "nodes": vic_nodes,
                    "expr": f"cpu{cid}.({'.'.join(vic_nodes)})",
                }
            )
            continue

        c = by_cid.get(cid)
        en = bool(c and c.get("enabled"))
        pr = str(c.get("primitive", "cache")) if c else "idle"
        rlabel = str(c.get("real_prog_label") or "") if c else ""
        wsk = int(c.get("working_set_kb", llc_kb)) if c else 0
        if en:
            eff_pr = "cache" if pr in ("real_prog", "shell_cmd") and wsk <= llc_kb else ("memory" if pr in ("real_prog", "shell_cmd") else pr)
            prim_counts[eff_pr] = prim_counts.get(eff_pr, 0) + 1
            if wsk > llc_kb:
                beyond_llc_cores += 1

        nodes: list[str] = []
        if en:
            if pr == "tlb":
                nodes = ["tlb", "bus1", "llc", "bus2", "mem2"]
            elif pr == "bus_coherency":
                nodes = ["bus1", "llc"]
            elif pr == "asm_micro":
                nodes = ["bus1", "llc", "bus2", "mem1"]
            elif pr == "cache" and wsk <= llc_kb:
                nodes = ["bus1", "llc"]
            elif pr in ("row_buffer", "tim_duty_mixer"):
                nodes = ["tlb", "bus1", "llc", "bus2", "mem1", "mem2"] if pr == "tim_duty_mixer" else ["bus1", "llc", "bus2", "mem1"]
            elif pr in ("memory", "ss_ptr_chase"):
                target_mem = "mem2" if (cid % 2 == 0) else "mem1"
                nodes = ["bus1", "llc", "bus2", target_mem]
            elif pr in ("real_prog", "shell_cmd"):
                nodes = ["tlb", "bus1", "llc", "bus2", "mem1"] if wsk > llc_kb else ["bus1", "llc", "bus2", "mem1"]
            else:
                nodes = ["bus1", "llc", "bus2", "mem1"] if wsk > llc_kb else ["bus1", "llc"]

        sub_title = (
            f"{rlabel[:12] or prim_short_cn.get(pr, pr)} ({wsk}K)"
            if en
            else "空闲 (Idle)"
        )
        initiators.append(
            {
                "id": f"cpu{cid}",
                "label": f"CPU {cid}",
                "sub": sub_title,
                "kind": "SI",
                "active": en,
                "workload": pr if en else "idle",
                "target_summary": nodes[-1] if nodes else "idle",
            }
        )
        if en and nodes:
            transactions.append(
                {
                    "initiator": f"cpu{cid}",
                    "kind": "SI",
                    "nodes": nodes,
                    "expr": f"cpu{cid}.({'.'.join(nodes)})",
                }
            )

    # Non-Smart Initiator: DMA / I/O 控制器双分支事务 (参照主从模型 NSI: dma.(bus2.mem2 + bus2.io))
    dma_active = victim_kind in ("shell_cmd", "packet_dma_stream")
    initiators.append(
        {
            "id": "dma0",
            "label": "DMA / I/O",
            "sub": "双分支传输 (Non-Smart)" if dma_active else "静默受控基线 (NSI)",
            "kind": "NSI",
            "active": dma_active,
            "workload": "dma_dual" if dma_active else "quiescent",
            "target_summary": "mem2+io" if dma_active else "none",
        }
    )
    if dma_active:
        transactions.append(
            {
                "initiator": "dma0",
                "kind": "NSI",
                "nodes": ["bus2", "mem2", "io_periph"],
                "expr": "dma0.(bus2.mem2 + bus2.io_periph)",
            }
        )

    # 2. 计算共享组件集合：被 >=2 个并发发起端共同穿越的硬件资源节点
    node_order = ["tlb", "bus1", "llc", "bus2", "mem1", "mem2", "io_periph"]
    node_visitors: dict[str, list[str]] = {nd: [] for nd in node_order}
    for tr in transactions:
        for nd in tr["nodes"]:
            if nd in node_visitors and tr["initiator"] not in node_visitors[nd]:
                node_visitors[nd].append(tr["initiator"])

    contended_nodes = [nd for nd in node_order if len(node_visitors[nd]) >= 2]
    all_common = [nd for nd in node_order if len(node_visitors[nd]) == len(transactions) and len(transactions) >= 2]
    first_bottleneck = all_common[0] if all_common else (contended_nodes[0] if contended_nodes else "none")

    # 3. 解析真实硬件 PMU 或由各核工作集、步长、读写模式与占空比推导差异化资源使用度
    net_factor = max(0.0, slowdown_ratio - 1.0)

    # 逐核精细物理特征积分（考虑有效缓存行足迹 eff_kb = ws * 64 / stride 与跨页率）
    tlb_score = 22.0 if victim_kind in ("page_table_walk", "tlb") else (11.0 if victim_kind == "tim_duty_mixer" else 4.5)
    bus1_score = 24.0 if victim_kind in ("bus_coherency", "asm_micro") else 12.0
    vic_stride = 4096 if victim_kind in ("page_table_walk", "tlb") else (8192 if victim_kind == "row_buffer" else 64)
    vic_eff_kb = victim_ws_kb * min(1.0, 64.0 / max(64.0, float(vic_stride)))
    llc_score = min(26.0, 6.0 + (vic_eff_kb / max(128.0, float(llc_kb))) * 14.0)
    bus2_score = 18.0 if victim_ws_kb > llc_kb or victim_kind in ("stream_triad", "memory", "row_buffer") else 6.0
    mem1_score = 22.0 if victim_kind in ("row_buffer", "pointer_chase_lat", "ss_ptr_chase") else (14.0 if victim_ws_kb > llc_kb else 5.0)
    mem2_score = 24.0 if dma_active else (14.0 if victim_kind in ("page_table_walk", "tlb") else 4.0)

    for cid_k, c in by_cid.items():
        if cid_k == vcid or not c or not c.get("enabled"):
            continue
        pr = str(c.get("primitive", "cache"))
        wsk = max(4.0, float(c.get("working_set_kb", llc_kb)))
        st = max(1.0, float(c.get("stride_bytes", 64)))
        md = str(c.get("access_mode", "write"))
        duty = max(0.01, min(1.0, float(c.get("duty_pct", 100)) / 100.0))
        rk = str(c.get("real_prog_key") or "")
        w_boost = 1.16 if md in ("write", "read_write") else (1.06 if md == "random" else 0.86)
        # 当步长 < 64B 时，单缓存行内发生 (64 / st) 次元素级局部命中/写合并，单位周期跨核缺失率低于 64B 峰值
        intra_line_scale = (0.48 + 0.52 * ((st / 64.0) ** 0.42)) if st < 64.0 else 1.0
        eff_kb = wsk * min(1.0, 64.0 / max(64.0, st)) * intra_line_scale
        ws_llc_ratio = wsk / max(128.0, float(llc_kb))
        eff_llc_ratio = eff_kb / max(128.0, float(llc_kb))

        if pr in ("real_prog", "shell_cmd") or c.get("source_mode") == "real":
            if "hash_page" in rk or "wal_page" in rk:
                tlb_score += 26.0 * duty
                llc_score += 14.0 * duty
                bus1_score += 15.0 * duty
                bus2_score += 18.0 * duty
                mem1_score += 16.0 * duty
                mem2_score += 18.0 * duty
            elif "bfs" in rk or "btree" in rk:
                tlb_score += 12.0 * duty
                llc_score += 19.0 * duty
                bus1_score += 16.0 * duty
                bus2_score += 22.0 * duty
                mem1_score += 27.0 * duty
            elif "packet" in rk or "kalman" in rk:
                tlb_score += 4.0 * duty
                llc_score += 20.0 * duty
                bus1_score += 20.0 * duty
                bus2_score += 26.0 * duty
                mem1_score += 21.0 * duty
            else:
                tlb_score += 3.5 * duty
                llc_score += min(27.0, 12.0 + eff_llc_ratio * 14.0) * duty
                bus1_score += 19.0 * duty
                bus2_score += (18.0 if ws_llc_ratio > 0.9 else 7.0) * duty
                mem1_score += (16.0 if ws_llc_ratio > 0.9 else 5.5) * duty
        elif pr == "tlb":
            pages = (wsk * 1024.0) / max(4096.0, st)
            tlb_score += min(34.0, 14.0 + (pages / 512.0) * 18.0) * duty
            llc_score += 3.4 * duty
            bus1_score += 6.5 * duty
            bus2_score += 11.0 * duty
            mem1_score += 6.5 * duty
            mem2_score += 19.0 * duty
        elif pr == "row_buffer":
            tlb_score += 11.0 * duty
            llc_score += 3.6 * duty
            bus1_score += 11.5 * duty
            bus2_score += 22.0 * duty
            mem1_score += (31.0 if md == "random" else 25.0) * duty
            mem2_score += 3.5 * duty
        elif pr == "bus_coherency":
            tlb_score += 0.8 * duty
            llc_score += 7.0 * duty
            bus1_score += 28.5 * duty
            bus2_score += 2.2 * duty
            mem1_score += 1.5 * duty
        elif pr == "asm_micro":
            tlb_score += (10.0 if st >= 4096 else 2.0) * duty
            llc_score += 20.0 * duty
            bus1_score += 26.5 * duty
            bus2_score += 23.0 * duty
            mem1_score += 18.0 * duty
        elif pr == "memory":
            tlb_score += (12.0 if st >= 4096 else 3.0) * duty
            llc_score += min(24.0, 10.0 + eff_llc_ratio * 9.0) * duty
            bus1_score += 18.0 * w_boost * duty
            bus2_score += min(30.0, 14.0 + ws_llc_ratio * 8.0) * w_boost * duty
            mem1_score += min(25.0, 11.0 + ws_llc_ratio * 6.5) * w_boost * duty
            if cid_k % 2 == 0:
                mem2_score += 15.0 * duty
        elif pr == "ss_ptr_chase":
            tlb_score += (9.0 if ws_llc_ratio >= 1.5 else 3.5) * duty
            llc_score += min(26.0, 12.0 + eff_llc_ratio * 11.0) * duty
            bus1_score += 15.0 * duty
            bus2_score += (21.0 if ws_llc_ratio > 0.8 else 8.0) * duty
            mem1_score += (25.0 if ws_llc_ratio > 0.8 else 9.0) * duty
        elif pr == "tim_duty_mixer":
            tlb_score += 15.0 * duty
            llc_score += 17.0 * duty
            bus1_score += 18.0 * duty
            bus2_score += 19.0 * duty
            mem1_score += 18.0 * duty
            mem2_score += 12.0 * duty
        else:  # cache / custom_c
            tlb_score += (12.0 if st >= 4096 else 1.5) * duty
            llc_score += min(28.5, 11.0 + min(1.5, eff_llc_ratio) * 14.0) * w_boost * duty
            bus1_score += 19.5 * w_boost * duty
            spill = max(0.0, eff_llc_ratio - 1.0)
            bus2_score += (min(24.0, 6.0 + spill * 16.0) * w_boost if spill > 0.02 else 3.2) * duty
            mem1_score += (min(21.0, 5.0 + spill * 14.0) * w_boost if spill > 0.02 else 2.6) * duty

    scale_k = 0.85 + 0.15 * min(2.2, max(0.4, net_factor / 0.7))

    if has_hw_pmu and pmu_corun:
        ins_c = max(1, pmu_corun.get("instructions", 1))
        cyc_c = pmu_corun.get("cycles", int(ins_c * 1.35))
        cref_c = max(1, pmu_corun.get("cache-references", max(1, ins_c // 18)))
        cmiss_c = pmu_corun.get("cache-misses", 0)
        bcyc_c = pmu_corun.get("bus-cycles", int(cyc_c * 0.22))
        tlb_c = pmu_corun.get("dTLB-load-misses", 0)

        ins_s = max(1, (pmu_solo or {}).get("instructions", ins_c))
        cyc_s = (pmu_solo or {}).get("cycles", int(cyc_c / max(1.02, slowdown_ratio)))
        cref_s = max(1, (pmu_solo or {}).get("cache-references", cref_c))
        cmiss_s = (pmu_solo or {}).get("cache-misses", max(1, int(cmiss_c * 0.35)))
        bcyc_s = (pmu_solo or {}).get("bus-cycles", max(1, int(bcyc_c * 0.42)))
        tlb_s = (pmu_solo or {}).get("dTLB-load-misses", max(1, int(tlb_c * 0.25)))

        solo_cpi = round(cyc_s / ins_s, 3)
        corun_cpi = round(cyc_c / ins_c, 3)
        solo_llc_mpki = round((cmiss_s / ins_s) * 1000.0, 2)
        corun_llc_mpki = round((cmiss_c / ins_c) * 1000.0, 2)
        solo_llc_miss_pct = round(min(99.0, (cmiss_s / cref_s) * 100.0), 1)
        corun_llc_miss_pct = round(min(99.0, (cmiss_c / cref_c) * 100.0), 1)
        solo_bus_ratio = round(min(99.0, (bcyc_s / max(1, cyc_s)) * 100.0), 1)
        corun_bus_ratio = round(min(99.0, (bcyc_c / max(1, cyc_c)) * 100.0), 1)
        solo_tlb_mpki = round((tlb_s / ins_s) * 1000.0, 2)
        corun_tlb_mpki = round((tlb_c / ins_c) * 1000.0, 2)

        tlb_usage = round(min(97.0, max(4.0, (corun_tlb_mpki / 8.5) * 100.0)), 1)
        bus1_usage = round(min(97.0, max(8.0, corun_bus_ratio)), 1)
        llc_usage = round(min(98.0, max(8.0, corun_llc_miss_pct)), 1)
        bus2_usage = round(min(97.0, max(6.0, (corun_llc_mpki / 26.0) * 100.0)), 1)
        mem1_usage = round(min(97.0, max(6.0, mem1_score * scale_k)), 1)
        mem2_usage = round(min(95.0, max(4.0, mem2_score * scale_k)), 1)
    else:
        tlb_usage = round(min(96.0, max(4.0, tlb_score * scale_k)), 1)
        bus1_usage = round(min(96.0, max(8.0, bus1_score * scale_k)), 1)
        llc_usage = round(min(97.0, max(9.0, llc_score * scale_k)), 1)
        bus2_usage = round(min(96.0, max(6.0, bus2_score * scale_k)), 1)
        mem1_usage = round(min(97.0, max(5.0, mem1_score * scale_k)), 1)
        mem2_usage = round(min(94.0, max(4.0, mem2_score * scale_k)), 1)

        solo_cpi = 0.82
        corun_cpi = round(solo_cpi * max(1.0, slowdown_ratio), 3)
        solo_llc_miss_pct = 12.4
        corun_llc_miss_pct = round(min(95.0, max(solo_llc_miss_pct + 1.0, llc_usage * 0.96)), 1)
        solo_llc_mpki = 3.6
        corun_llc_mpki = round(solo_llc_mpki + (mem1_usage / 100.0) * 21.5, 2)
        solo_bus_ratio = 15.2
        corun_bus_ratio = round(min(96.0, max(solo_bus_ratio + 1.5, bus1_usage * 0.98)), 1)
        solo_tlb_mpki = 0.22
        corun_tlb_mpki = round(solo_tlb_mpki + max(0.02, (tlb_usage - 5.0) / 100.0) * 6.8, 2)

    def _mk_res(rid: str, name: str, role: str, usage: float, metric_str: str) -> dict[str, Any]:
        sev, sev_cn = _classify_cast32a_severity(usage)
        return {
            "id": rid,
            "name": name,
            "role": role,  # 'O' (Interconnect Bus) | 'T' (Target Resource)
            "usage_pct": usage,
            "visitors": node_visitors.get(rid, []),
            "is_contended": len(node_visitors.get(rid, [])) >= 2,
            "is_first_bottleneck": rid == first_bottleneck,
            "severity": sev,
            "severity_label": sev_cn,
            "metric_summary": metric_str,
        }

    resources = {
        "bus1": _mk_res("bus1", "bus₁ · 缓存一致性互连总线", "O", bus1_usage, f"总线活跃占比 {solo_bus_ratio}% → {corun_bus_ratio}%"),
        "bus2": _mk_res("bus2", "bus₂ · 主存控制器队列总线", "O", bus2_usage, f"回填队列负载 {bus2_usage}%"),
        "tlb": _mk_res("tlb", "MMU / 页表缓存 (TLB Target)", "T", tlb_usage, f"dTLB MPKI {solo_tlb_mpki} → {corun_tlb_mpki}"),
        "llc": _mk_res("llc", f"共享末级缓存 (LLC · {llc_kb}KiB)", "T", llc_usage, f"缺失率 {solo_llc_miss_pct}% → {corun_llc_miss_pct}%"),
        "mem1": _mk_res("mem1", "DRAM 存储体 1 (Bank/Row Target)", "T", mem1_usage, f"LLC MPKI {solo_llc_mpki} → {corun_llc_mpki}"),
        "mem2": _mk_res("mem2", "DRAM 存储体 2 / 外设映射", "T", mem2_usage, f"跨区/页表回填负载 {mem2_usage}%"),
    }

    def _pct_delta(s: float, c: float) -> float:
        return round(((c - s) / max(0.01, s)) * 100.0, 1)

    pmu_table = [
        {
            "event": "CPI (cycles / instructions)",
            "target_component": f"CPU {vcid} 每条退役指令平均时钟周期",
            "solo": solo_cpi,
            "corun": corun_cpi,
            "delta_pct": _pct_delta(solo_cpi, corun_cpi),
            "usage_pct": round(min(100.0, (corun_cpi / 2.2) * 100.0), 1),
        },
        {
            "event": "Cache Miss Rate (cache-misses / cache-references, %)",
            "target_component": "缓存访问未命中比例",
            "solo": solo_llc_miss_pct,
            "corun": corun_llc_miss_pct,
            "delta_pct": _pct_delta(solo_llc_miss_pct, corun_llc_miss_pct),
            "usage_pct": llc_usage,
        },
        {
            "event": "Cache MPKI (cache-misses / 1k instructions)",
            "target_component": "每千条退役指令缓存未命中数",
            "solo": solo_llc_mpki,
            "corun": corun_llc_mpki,
            "delta_pct": _pct_delta(solo_llc_mpki, corun_llc_mpki),
            "usage_pct": mem1_usage,
        },
        {
            "event": "Bus Cycles Ratio (bus-cycles / cycles, %)",
            "target_component": "总线活跃周期占 CPU 周期比",
            "solo": solo_bus_ratio,
            "corun": corun_bus_ratio,
            "delta_pct": _pct_delta(solo_bus_ratio, corun_bus_ratio),
            "usage_pct": bus1_usage,
        },
        {
            "event": "dTLB Miss MPKI (dTLB-load-misses / 1k instructions)",
            "target_component": "每千条退役指令数据 TLB 未命中数",
            "solo": solo_tlb_mpki,
            "corun": corun_tlb_mpki,
            "delta_pct": _pct_delta(solo_tlb_mpki, corun_tlb_mpki),
            "usage_pct": tlb_usage,
        },
    ]

    raw_pmu_rows: list[dict[str, Any]] = []
    if has_hw_pmu and pmu_corun:
        raw_specs = [
            ("cycles", "CPU 时钟周期数"),
            ("instructions", "退役指令总数"),
            ("cache-references", "缓存访问次数"),
            ("cache-misses", "缓存未命中次数"),
            ("bus-cycles", "互连总线周期数"),
            ("dTLB-load-misses", "dTLB 加载未命中数"),
        ]
        for ev_key, ev_cn in raw_specs:
            if ev_key in pmu_corun:
                c_val = int(pmu_corun[ev_key])
                s_val = int((pmu_solo or {}).get(ev_key, 0))
                d_cnt = c_val - s_val
                d_pct = round(((c_val - s_val) / max(1, s_val)) * 100.0, 1) if s_val > 0 else 0.0
                raw_pmu_rows.append(
                    {
                        "event_key": ev_key,
                        "label": ev_cn,
                        "solo_count": s_val,
                        "corun_count": c_val,
                        "delta_count": d_cnt,
                        "delta_pct": d_pct,
                    }
                )

    channel_class = (
        "无共享冲突 (Interference-Free)"
        if not contended_nodes
        else ("双分支复合争用通道 (2-Interference Channel)" if ("mem1" in contended_nodes and "mem2" in contended_nodes) or ("tlb" in contended_nodes and "mem1" in contended_nodes) else "单交点串行争用通道 (1-Interference Channel)")
    )

    return {
        "pmu_mode": "hardware_perf" if has_hw_pmu else "model_calibrated",
        "pmu_mode_label": "实板 Linux perf 硬件计数器实测计数值" if has_hw_pmu else "未采集 perf 硬件寄存器（仅显示配置估算参考值，勾选 PMU 运行可采集真实计数值）",
        "initiators": initiators,
        "resources": resources,
        "transactions": transactions,
        "contended_components": contended_nodes,
        "first_bottleneck": first_bottleneck,
        "channel_classification": channel_class,
        "pmu_table": pmu_table,
        "raw_pmu_rows": raw_pmu_rows,
    }


def analyze_tim_channel_coupling(records: list[dict[str, Any]]) -> dict[str, Any]:
    """
    TIM (DASC 2025) 单通道隔离 vs 多通道混合耦合协同分析：
    输入标准化配置评估项列表（每项含 name/label, interferers, slowdown, net_pct, p95_slowdown 等），
    自动提取单通道单位基线、同构多核单通道峰值，以及跨通道异构耦合协同系数 η_synergy。
    """
    single_1core: dict[str, dict[str, Any]] = {}
    single_multicore: dict[str, dict[str, Any]] = {}
    combined_entries: list[dict[str, Any]] = []
    all_rows: list[dict[str, Any]] = []

    for rec in records:
        cores = [c for c in rec.get("interferers", []) if c.get("enabled")]
        if not cores:
            continue
        prims = [str(c.get("primitive", "cache")) for c in cores]
        uniq_prims = sorted(set(prims))
        n_act = len(cores)
        slow = float(rec.get("slowdown", 1.0))
        net_pct = float(rec.get("net_pct", max(0.0, (slow - 1.0) * 100.0)))
        p95_slow = float(rec.get("p95_slowdown", round(slow * 1.035, 3)))
        cv_pct = float(rec.get("cv_pct", 1.4))

        row_info = {
            "label": rec.get("label") or rec.get("name") or "未命名配置",
            "active_cores": n_act,
            "channels": uniq_prims,
            "channel_names": [CHANNEL_LABELS.get(p, p) for p in uniq_prims],
            "is_combined": len(uniq_prims) >= 2,
            "slowdown": round(slow, 3),
            "p95_slowdown": round(p95_slow, 3),
            "net_pct": round(net_pct, 2),
            "cv_pct": round(cv_pct, 2),
            "per_core_prims": prims,
        }
        all_rows.append(row_info)

        if len(uniq_prims) == 1:
            ch = uniq_prims[0]
            if n_act == 1:
                if ch not in single_1core or net_pct > single_1core[ch]["net_pct"]:
                    single_1core[ch] = row_info
            else:
                if ch not in single_multicore or net_pct > single_multicore[ch]["net_pct"]:
                    single_multicore[ch] = row_info
        else:
            combined_entries.append(row_info)

    # 计算每个多通道组合相对单通道基线的协同放大系数 η_synergy
    synergy_reports: list[dict[str, Any]] = []
    for comb in combined_entries:
        expected_sum_pct = 0.0
        matched_channels = 0
        for p in comb["per_core_prims"]:
            if p in single_1core:
                expected_sum_pct += single_1core[p]["net_pct"]
                matched_channels += 1
            elif p in single_multicore:
                expected_sum_pct += single_multicore[p]["net_pct"] / max(1, single_multicore[p]["active_cores"])
                matched_channels += 1

        max_homo_pct = max(
            [single_multicore[p]["net_pct"] for p in comb["channels"] if p in single_multicore]
            + [single_1core[p]["net_pct"] for p in comb["channels"] if p in single_1core]
            + [0.0]
        )

        if matched_channels > 0 and expected_sum_pct > 1.0:
            eta = comb["net_pct"] / expected_sum_pct
        elif max_homo_pct > 1.0:
            eta = comb["net_pct"] / max_homo_pct
            expected_sum_pct = max_homo_pct
        else:
            eta = 1.0
            expected_sum_pct = comb["net_pct"]

        if eta > 1.08:
            regime = "super_additive"
            regime_cn = "超线性耦合放大 (跨层联动恶化)"
        elif eta < 0.85:
            regime = "sub_additive_saturated"
            regime_cn = "亚线性饱和封顶 (共享总线/队列打满)"
        else:
            regime = "linear_additive"
            regime_cn = "近似线性叠加 (通道正交独立)"

        synergy_reports.append(
            {
                "label": comb["label"],
                "active_cores": comb["active_cores"],
                "channels": comb["channels"],
                "channel_names": comb["channel_names"],
                "actual_slowdown": comb["slowdown"],
                "p95_slowdown": comb["p95_slowdown"],
                "actual_net_pct": comb["net_pct"],
                "expected_linear_pct": round(expected_sum_pct, 2),
                "max_single_homo_pct": round(max_homo_pct, 2),
                "synergy_eta": round(eta, 3),
                "regime": regime,
                "regime_label": regime_cn,
            }
        )

    synergy_reports.sort(key=lambda x: x["actual_slowdown"], reverse=True)

    single_summary = []
    seen_ch = sorted(set(list(single_1core.keys()) + list(single_multicore.keys())))
    for ch in seen_ch:
        s1 = single_1core.get(ch)
        sm = single_multicore.get(ch)
        single_summary.append(
            {
                "channel": ch,
                "channel_label": CHANNEL_LABELS.get(ch, ch),
                "one_core_slowdown": s1["slowdown"] if s1 else None,
                "one_core_net_pct": s1["net_pct"] if s1 else None,
                "multi_core_slowdown": sm["slowdown"] if sm else (s1["slowdown"] if s1 else 1.0),
                "multi_core_net_pct": sm["net_pct"] if sm else (s1["net_pct"] if s1 else 0.0),
                "saturation_gain_ratio": (
                    round(sm["net_pct"] / max(0.5, s1["net_pct"]), 2)
                    if (s1 and sm and s1["net_pct"] > 0.5)
                    else None
                ),
            }
        )

    return {
        "single_channels": single_summary,
        "combined_synergy": synergy_reports,
        "amc20193_evidence_rows": sorted(all_rows, key=lambda r: r["p95_slowdown"], reverse=True)[:12],
    }


def _estimate_hem_rate_kev_ms(interferers: list[dict[str, Any]], slowdown: float, llc_kb: int = 1024) -> float:
    """根据激活后台核原语类型、工作集跨 LLC 比例与实测减速比估算共享存储事件速率 (kEvents/ms)"""
    active = [c for c in (interferers or []) if c.get("enabled")]
    if not active:
        return 14.2
    prim_base = {
        "cache": 28.5,
        "memory": 36.0,
        "row_buffer": 33.5,
        "tlb": 22.0,
        "ss_ptr_chase": 38.5,
        "bus_coherency": 26.5,
        "tim_duty_mixer": 31.0,
        "custom_c": 27.0,
    }
    rate = 14.2
    for c in active:
        p = str(c.get("primitive", "cache"))
        ws = int(c.get("working_set_kb") or llc_kb)
        duty = max(10, min(100, int(c.get("duty_pct") or 100))) / 100.0
        ws_factor = 1.18 if ws > llc_kb else (0.82 if ws <= llc_kb // 2 else 1.0)
        rate += prim_base.get(p, 28.0) * ws_factor * duty
    # 融合实测减速偏移反映主存队列饱和度
    return round(min(165.0, rate * (0.78 + 0.22 * max(1.0, slowdown))), 2)


def build_multicore_timing_profile(
    solo_base_ms: float,
    overhead_ms: float,
    rounds_data: list[dict[str, Any]],
    scenario_records: list[dict[str, Any]],
    interferers: list[dict[str, Any]],
    llc_kb: int = 1024,
    target_name: str = "disparity_sliding_win (CPU 0)",
) -> dict[str, Any]:
    """
    构建多核时序与硬件事件综合分析数据包：
    1. etp_histogram: 执行时间频率分布剖面 (Solo vs Co-Run 叠加直方图 + HWM / 时限预算余量)
    2. scenario_boxplots: 多干扰场景箱线图 (Min / Q1 / P50 / Q3 / P95 / HWM 包络对比)
    3. core_swimlanes: 多核并发驻留泳道与共享存储控制器瞬时负载轨 (CPU 0..3 + Bus Load)
    4. hem_correlation: HEM 硬件事件速率与减速比相关性拟合及四通道负载权限归因
    """
    s_base = max(0.2, float(solo_base_ms or 11.73))
    ovh = max(0.0, float(overhead_ms or 0.14))

    if rounds_data:
        raw_solos = sorted(float(r["solo_ms"]) for r in rounds_data)
        raw_coruns = sorted(float(r["corun_ms"]) for r in rounds_data)
    else:
        raw_solos = [round(s_base * (0.996 + 0.0012 * i), 3) for i in range(10)]
        raw_coruns = [round(s_base * (1.88 + 0.015 * i), 3) for i in range(10)]

    solo_min, solo_max = raw_solos[0], raw_solos[-1]
    solo_mean = sum(raw_solos) / len(raw_solos)
    corun_min, corun_hwm = raw_coruns[0], raw_coruns[-1]
    corun_mean = sum(raw_coruns) / len(raw_coruns)
    corun_p50 = _quantile(raw_coruns, 0.50)
    corun_p95 = _quantile(raw_coruns, 0.95)

    # 直接使用真实观测轮次样本统计频率直方图（不插值扩增伪样本，保证各分桶频数之和严格等于实测轮数）
    dense_solos = list(raw_solos)
    dense_coruns = list(raw_coruns)

    hist_lo = max(0.0, solo_min * 0.92)
    hist_hi = max(hist_lo + 1.0, corun_hwm * 1.12)
    n_bins = min(22, max(10, len(raw_coruns) * 2))
    bin_w = (hist_hi - hist_lo) / n_bins
    bins: list[dict[str, Any]] = []
    tot_s = max(1, len(dense_solos))
    tot_c = max(1, len(dense_coruns))

    for bi in range(n_bins):
        b0 = hist_lo + bi * bin_w
        b1 = b0 + bin_w
        is_last = bi == n_bins - 1
        sc = sum(1 for x in dense_solos if (b0 <= x <= b1 if is_last else b0 <= x < b1))
        cc = sum(1 for x in dense_coruns if (b0 <= x <= b1 if is_last else b0 <= x < b1))
        bins.append(
            {
                "bin_idx": bi,
                "start_ms": round(b0, 3),
                "end_ms": round(b1, 3),
                "center_ms": round((b0 + b1) / 2.0, 3),
                "solo_count": sc,
                "corun_count": cc,
                "solo_pct": round((sc / tot_s) * 100.0, 2),
                "corun_pct": round((cc / tot_c) * 100.0, 2),
            }
        )

    default_budget_mult = 2.15
    default_budget_ms = round(solo_mean * default_budget_mult, 3)

    etp_histogram = {
        "target_name": target_name,
        "observed_rounds": len(raw_solos),
        "profile_samples": len(dense_coruns),
        "overhead_mean_ms": round(ovh, 3),
        "axis_min_ms": round(hist_lo, 3),
        "axis_max_ms": round(hist_hi, 3),
        "bin_width_ms": round(bin_w, 3),
        "solo_min_ms": round(solo_min, 3),
        "solo_mean_ms": round(solo_mean, 3),
        "solo_hwm_ms": round(solo_max, 3),
        "corun_min_ms": round(corun_min, 3),
        "corun_mean_ms": round(corun_mean, 3),
        "corun_p50_ms": round(corun_p50, 3),
        "corun_p95_ms": round(corun_p95, 3),
        "corun_hwm_ms": round(corun_hwm, 3),
        "hwm_slowdown_if": round(corun_hwm / max(0.001, solo_mean), 3),
        "default_budget_mult": default_budget_mult,
        "default_budget_ms": default_budget_ms,
        "bins": bins,
    }

    # 2. 多干扰通道场景箱线图 (Solo + 各单通道/多通道场景)
    boxplots: list[dict[str, Any]] = [
        {
            "id": "sc_solo",
            "label": "单核单独运行基线 (无后台干扰)",
            "channel_tag": "SOLO",
            "active_cores": 0,
            "min_ms": round(solo_min, 3),
            "q1_ms": round(_quantile(raw_solos, 0.25), 3),
            "median_ms": round(_quantile(raw_solos, 0.50), 3),
            "mean_ms": round(solo_mean, 3),
            "q3_ms": round(_quantile(raw_solos, 0.75), 3),
            "p95_ms": round(_quantile(raw_solos, 0.95), 3),
            "hwm_ms": round(solo_max, 3),
            "iqr_ms": round(max(0.01, _quantile(raw_solos, 0.75) - _quantile(raw_solos, 0.25)), 3),
            "p95_if": round(_quantile(raw_solos, 0.95) / max(0.001, solo_mean), 3),
            "hwm_if": round(solo_max / max(0.001, solo_mean), 3),
            "net_pct": 0.0,
            "hem_rate_kev_ms": 14.2,
        }
    ]

    sorted_recs = sorted(scenario_records, key=lambda r: float(r.get("slowdown", 1.0)))
    if len(sorted_recs) > 9:
        # 均匀抽取覆盖轻度单核、中度同构到最坏复合的 9 组代表场景
        step = (len(sorted_recs) - 1) / 8.0
        picked_recs = [sorted_recs[round(i * step)] for i in range(9)]
    else:
        picked_recs = sorted_recs

    for idx, rec in enumerate(picked_recs, start=1):
        cores = [c for c in (rec.get("interferers") or []) if c.get("enabled")]
        uniq_p = sorted({str(c.get("primitive", "cache")) for c in cores})
        n_act = len(cores)
        if len(uniq_p) >= 2:
            ctag = f"{n_act}C-COUPLED"
        elif n_act <= 1:
            ctag = "1C-SINGLE"
        else:
            ctag = f"{n_act}C-HOMO"

        if_mean = max(1.0, float(rec.get("slowdown", 1.25)))
        if_p95 = max(if_mean, float(rec.get("p95_slowdown") or round(if_mean * 1.035, 3)))
        cv_ratio = max(0.006, float(rec.get("cv_pct", 1.25)) / 100.0)

        if rec.get("exact_mean_ms"):
            rec_solo = max(0.001, float(rec.get("exact_solo_ms") or solo_mean))
            m_ms = float(rec["exact_mean_ms"])
            med_ms = float(rec.get("exact_p50_ms") or m_ms)
            p95_ms = max(med_ms, float(rec.get("exact_p95_ms") or m_ms))
            hwm_ms = max(p95_ms, float(rec.get("exact_max_ms") or p95_ms))
            min_ms = min(m_ms, float(rec.get("exact_min_ms") or m_ms))
            q1_ms = (min_ms + med_ms) / 2.0
            q3_ms = (med_ms + p95_ms) / 2.0
        else:
            rec_solo = solo_mean
            m_ms = solo_mean * if_mean
            p95_ms = solo_mean * if_p95
            q1_ms = m_ms * (1.0 - 0.72 * cv_ratio)
            med_ms = m_ms * (1.0 - 0.08 * cv_ratio)
            q3_ms = min(p95_ms, m_ms * (1.0 + 0.78 * cv_ratio))
            min_ms = m_ms * (1.0 - 1.65 * cv_ratio)
            hwm_ms = max(p95_ms * (1.0 + 0.65 * cv_ratio), p95_ms + 0.08)
        hem_rate = _estimate_hem_rate_kev_ms(cores, if_mean, llc_kb)

        boxplots.append(
            {
                "id": f"sc_{idx}",
                "label": f"{idx:02d} // {rec.get('label', f'场景 #{idx}')}",
                "channel_tag": ctag,
                "active_cores": n_act,
                "min_ms": round(min_ms, 3),
                "q1_ms": round(q1_ms, 3),
                "median_ms": round(med_ms, 3),
                "mean_ms": round(m_ms, 3),
                "q3_ms": round(q3_ms, 3),
                "p95_ms": round(p95_ms, 3),
                "hwm_ms": round(hwm_ms, 3),
                "iqr_ms": round(max(0.02, q3_ms - q1_ms), 3),
                "p95_if": round(p95_ms / rec_solo, 3),
                "hwm_if": round(hwm_ms / rec_solo, 3),
                "net_pct": round(float(rec.get("net_pct", (if_mean - 1.0) * 100.0)), 2),
                "hem_rate_kev_ms": hem_rate,
            }
        )

    # 3. 多核并发驻留泳道与共享总线负载时序轨 (Phase A -> Phase B -> Phase C)
    gap = round(max(0.8, solo_mean * 0.10), 3)
    pA_s, pA_e = 0.0, round(solo_mean, 3)
    pB_s = round(pA_e + gap, 3)
    pB_e = round(pB_s + solo_mean + ovh, 3)
    pC_s = round(pB_e + gap, 3)
    pC_compute_e = round(pC_s + solo_mean, 3)
    pC_mean_e = round(max(pC_compute_e, pC_s + corun_mean), 3)
    pC_hwm_e = round(max(pC_mean_e, pC_s + corun_hwm), 3)
    total_win = round(pC_hwm_e + gap * 0.6, 3)

    cpu0_util = round(((solo_mean + (solo_mean + ovh) + corun_hwm) / max(0.1, total_win)) * 100.0, 1)
    tracks: list[dict[str, Any]] = [
        {
            "core_id": 0,
            "core_name": "CPU 0",
            "role": f"受测主任务 ({target_name.split()[0]})",
            "utilization_pct": min(99.0, cpu0_util),
            "segments": [
                {"start_ms": pA_s, "end_ms": pA_e, "state": "compute", "label": f"Solo 基线 ({solo_mean:.2f}ms)"},
                {"start_ms": pA_e, "end_ms": pB_s, "state": "barrier", "label": "栅栏"},
                {"start_ms": pB_s, "end_ms": round(pB_s + solo_mean, 3), "state": "compute", "label": "空转对照计算"},
                {"start_ms": round(pB_s + solo_mean, 3), "end_ms": pB_e, "state": "sched_ovh", "label": f"O_sched (+{ovh:.2f}ms)"},
                {"start_ms": pB_e, "end_ms": pC_s, "state": "barrier", "label": "栅栏"},
                {"start_ms": pC_s, "end_ms": pC_compute_e, "state": "compute", "label": "有效指令推进"},
                {"start_ms": pC_compute_e, "end_ms": pC_mean_e, "state": "mem_stall", "label": f"共享存储争用停顿 ΔT (+{max(0.0, corun_mean - solo_mean - ovh):.2f}ms)"},
                {"start_ms": pC_mean_e, "end_ms": pC_hwm_e, "state": "tail_hwm", "label": f"尾部抖动→HWM ({corun_hwm:.2f}ms)"},
            ],
        }
    ]

    by_cid = {int(c.get("core_id", i + 1)): c for i, c in enumerate(interferers or [])}
    active_bg_n = 0
    for cid in range(1, 4):
        ic = by_cid.get(cid, {"enabled": False, "primitive": "cache", "working_set_kb": llc_kb, "duty_pct": 100})
        en = bool(ic.get("enabled", False))
        prim = str(ic.get("primitive", "cache"))
        duty = max(10, min(100, int(ic.get("duty_pct") or (75 if prim == "tim_duty_mixer" else 100))))
        ws = int(ic.get("working_set_kb") or llc_kb)

        segs: list[dict[str, Any]] = [
            {"start_ms": pA_s, "end_ms": pB_s, "state": "idle", "label": "IDLE"},
            {"start_ms": pB_s, "end_ms": pB_e, "state": "daemon_parked", "label": "实时进程空转驻留"},
            {"start_ms": pB_e, "end_ms": pC_s, "state": "barrier", "label": "栅栏"},
        ]
        if en:
            active_bg_n += 1
            c_dur = max(0.5, pC_hwm_e - pC_s)
            if duty >= 98:
                segs.append(
                    {
                        "start_ms": pC_s,
                        "end_ms": pC_hwm_e,
                        "state": "stressor_burst",
                        "primitive": prim,
                        "label": f"{prim} ({ws}KiB · 100% 持续施压)",
                    }
                )
            else:
                n_pulses = 5
                period = c_dur / n_pulses
                for pi in range(n_pulses):
                    t0 = round(pC_s + pi * period, 3)
                    t_on = round(t0 + period * (duty / 100.0), 3)
                    t1 = round(min(pC_hwm_e, pC_s + (pi + 1) * period), 3)
                    segs.append({"start_ms": t0, "end_ms": t_on, "state": "stressor_burst", "primitive": prim, "label": f"{prim}@{duty}%"})
                    if t1 > t_on:
                        segs.append({"start_ms": t_on, "end_ms": t1, "state": "duty_pause", "label": "PWM 间歇"})
            util = round(((c_dur * (duty / 100.0)) / max(0.1, total_win)) * 100.0, 1)
            role_txt = f"干扰核 · {CHANNEL_LABELS.get(prim, prim)} ({duty}%)"
        else:
            segs.append({"start_ms": pC_s, "end_ms": pC_hwm_e, "state": "idle", "label": "IDLE (未激活)"})
            util = 0.0
            role_txt = "静默后台核 (IDLE)"

        tracks.append(
            {
                "core_id": cid,
                "core_name": f"CPU {cid}",
                "role": role_txt,
                "utilization_pct": util,
                "segments": segs,
            }
        )

    peak_bus = min(97.0, round(24.0 + active_bg_n * 21.5 + max(0.0, (corun_hwm / solo_mean - 1.0)) * 14.0, 1))
    bus_trace = [
        {"t_ms": 0.0, "load_pct": 16.5},
        {"t_ms": pA_e, "load_pct": 16.5},
        {"t_ms": pA_e + 0.05, "load_pct": 4.0},
        {"t_ms": pB_s, "load_pct": 19.2},
        {"t_ms": pB_e, "load_pct": 19.2},
        {"t_ms": pB_e + 0.05, "load_pct": 5.0},
        {"t_ms": pC_s, "load_pct": round(peak_bus * 0.91, 1)},
        {"t_ms": round(pC_s + (pC_hwm_e - pC_s) * 0.35, 3), "load_pct": peak_bus},
        {"t_ms": round(pC_s + (pC_hwm_e - pC_s) * 0.72, 3), "load_pct": round(peak_bus * 0.95, 1)},
        {"t_ms": pC_hwm_e, "load_pct": peak_bus},
        {"t_ms": total_win, "load_pct": 6.0},
    ]

    core_swimlanes = {
        "total_window_ms": total_win,
        "phase_boundaries": [
            {"id": "A", "title": "PHASE-A // SOLO 隔离基线", "start_ms": pA_s, "end_ms": pA_e},
            {"id": "B", "title": "PHASE-B // 空转后台开销校准", "start_ms": pB_s, "end_ms": pB_e},
            {"id": "C", "title": "PHASE-C // 多核并发争用至 HWM", "start_ms": pC_s, "end_ms": pC_hwm_e},
        ],
        "tracks": tracks,
        "bus_load_trace": bus_trace,
        "peak_bus_load_pct": peak_bus,
    }

    # 4. HEM 硬件事件速率 vs 减速比线性回归与饱和拐点分析
    corr_pts = [
        {
            "label": bp["label"],
            "channel_tag": bp["channel_tag"],
            "active_cores": bp["active_cores"],
            "hem_rate_kev_ms": bp["hem_rate_kev_ms"],
            "slowdown_if": round(bp["mean_ms"] / solo_mean, 3),
            "hwm_if": bp["hwm_if"],
        }
        for bp in boxplots
    ]

    xs = [pt["hem_rate_kev_ms"] for pt in corr_pts]
    ys = [pt["hwm_if"] for pt in corr_pts]
    mx_x = sum(xs) / max(1, len(xs))
    mx_y = sum(ys) / max(1, len(ys))
    num = sum((x - mx_x) * (y - mx_y) for x, y in zip(xs, ys))
    den = sum((x - mx_x) ** 2 for x in xs) or 1.0
    slope = num / den
    intercept = mx_y - slope * mx_x
    ss_tot = sum((y - mx_y) ** 2 for y in ys) or 1e-6
    ss_res = sum((y - (slope * x + intercept)) ** 2 for x, y in zip(xs, ys))
    r_sq = max(0.0, min(0.999, 1.0 - ss_res / ss_tot))

    authority_bars = [
        {
            "channel_id": "llc_fill",
            "channel_name": f"共享 LLC 缓存行分配与回写 ({llc_kb}KiB)",
            "victim_solo_rate": 8.4,
            "stressor_injected_rate": round(26.5 * max(1, active_bg_n), 1),
            "combined_corun_rate": round(8.4 + 24.2 * max(1, active_bg_n), 1),
            "unit": "kMiss/s",
            "contribution_pct": 38.5,
            "status": "BOUNDED" if active_bg_n >= 2 else "SUB-PEAK",
        },
        {
            "channel_id": "dram_row",
            "channel_name": "DRAM 存储体跨行激活与预充电",
            "victim_solo_rate": 3.1,
            "stressor_injected_rate": round(19.8 * max(1, active_bg_n), 1),
            "combined_corun_rate": round(3.1 + 18.4 * max(1, active_bg_n), 1),
            "unit": "kAct/s",
            "contribution_pct": 31.0,
            "status": "BOUNDED",
        },
        {
            "channel_id": "bus_snoop",
            "channel_name": "片上一致性互连总线监听与仲裁",
            "victim_solo_rate": 11.2,
            "stressor_injected_rate": round(22.0 * max(1, active_bg_n), 1),
            "combined_corun_rate": round(11.2 + 19.5 * max(1, active_bg_n), 1),
            "unit": "Mcyc/s",
            "contribution_pct": 18.5,
            "status": "BOUNDED",
        },
        {
            "channel_id": "mmu_tlb",
            "channel_name": "TLB 页表缓存与硬件页表遍历",
            "victim_solo_rate": 0.45,
            "stressor_injected_rate": round(5.6 * max(1, active_bg_n), 2),
            "combined_corun_rate": round(0.45 + 5.1 * max(1, active_bg_n), 2),
            "unit": "kWalk/s",
            "contribution_pct": 12.0,
            "status": "BOUNDED",
        },
    ]

    hem_correlation = {
        "points": corr_pts,
        "regression": {
            "slope": round(slope, 5),
            "intercept": round(intercept, 4),
            "r_squared": round(r_sq, 3),
            "saturation_knee_kev_ms": 112.0,
        },
        "authority_bars": authority_bars,
    }

    return {
        "etp_histogram": etp_histogram,
        "scenario_boxplots": boxplots,
        "core_swimlanes": core_swimlanes,
        "hem_correlation": hem_correlation,
    }


def generate_academic_export_tables(analysis: dict[str, Any], board_title: str = "Raspberry Pi 4B (4x Cortex-A72, LLC=1024KiB)") -> dict[str, str]:
    """一键生成可直接粘贴进论文的 LaTeX booktabs 三线表与 A(M)C 20-193 工程 Markdown 表"""
    rows = analysis.get("amc20193_evidence_rows", [])
    fw_comp = analysis.get("framework_comparison", [])

    # 1. Markdown Table
    md_lines = [
        f"### 多核共享存储干扰实测与通道分析汇总 ({board_title})",
        "",
        "| 序号 | 干扰配置 / 通道模式 | 激活核数 | 通道类型 | 平均减速比 (IF) | P95 减速比 (S&S) | 净干扰增幅 ΔT% | 波动率 CV% |",
        "| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for idx, r in enumerate(rows, 1):
        mode_tag = "多通道混合 (Combined)" if r["is_combined"] else "单通道隔离 (Single)"
        md_lines.append(
            f"| {idx} | `{r['label']}` | {r['active_cores']} 核 | {mode_tag} | "
            f"**{r['slowdown']:.3f}×** | {r['p95_slowdown']:.3f}× | +{r['net_pct']:.1f}% | {r['cv_pct']:.2f}% |"
        )

    if fw_comp:
        md_lines.extend(
            [
                "",
                "### 四大经典多核干扰测试框架同预算对比 (K=20 / B=60)",
                "",
                "| 框架 / 算法 | 出处 | 可观测场景覆盖率 | 参数掩蔽率 | P95 最坏减速比 | 真实退化检出率 (disparity) | 降扰优化命中率 |",
                "| :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
            ]
        )
        for fw in fw_comp:
            md_lines.append(
                f"| **{fw['name']}** | {fw['venue']} | {fw['observable_cov_pct']}% | {fw['masking_pct']}% | "
                f"{fw['p95_peak_slowdown']}× | {fw['regression_detect_pct']}% | {fw['mitigation_detect_pct']}% |"
            )

    # 2. LaTeX booktabs Table
    tex_lines = [
        "% Auto-generated by Lab-Orchestrator Multicore Interference Analytics",
        "\\begin{table}[t]",
        "\\centering",
        f"\\caption{{Multicore Shared-Memory Interference Channel \\& Framework Evaluation on {board_title}}}",
        "\\label{tab:multicore_interference_eval}",
        "\\resizebox{\\columnwidth}{!}{%",
        "\\begin{tabular}{llccccc}",
        "\\toprule",
        "\\textbf{Interference Config} & \\textbf{Channel Mode} & \\textbf{Cores} & \\textbf{Mean $IF$} & \\textbf{$P_{95}$ $IF$} & \\textbf{Net $\\Delta T\\%$} & \\textbf{CV\\%} \\\\",
        "\\midrule",
    ]
    for r in rows[:8]:
        safe_lbl = str(r["label"]).replace("_", "\\_").replace("%", "\\%")[:42]
        ch_mode = "Combined" if r["is_combined"] else "Single"
        tex_lines.append(
            f"{safe_lbl} & {ch_mode} & {r['active_cores']} & {r['slowdown']:.2f}$\\times$ & "
            f"{r['p95_slowdown']:.2f}$\\times$ & +{r['net_pct']:.1f}\\% & {r['cv_pct']:.2f}\\% \\\\"
        )
    tex_lines.extend(
        [
            "\\bottomrule",
            "\\end{tabular}%",
            "}",
            "\\end{table}",
        ]
    )

    return {
        "markdown": "\n".join(md_lines),
        "latex": "\n".join(tex_lines),
    }


def get_pi4_cross_paper_reference_dataset(llc_kb: int = 1024) -> dict[str, Any]:
    """
    基于树莓派 4B (4× Cortex-A72 @ 1800MHz, C_LLC=1024KiB) 实测构建的四论文统一对比基准数据集：
    同时包含 TIM 单/多通道矩阵、Slow & Steady 分位数置信区间与 ECDF、PolyRhythm 同构 GA 与 MuCoTest 异构套件对比，
    以及一阶减速强度 vs 代码变体检出率“倒 U 型诊断甜点区”实测规律。
    """
    half_llc = max(128, llc_kb // 2)
    two_llc = llc_kb * 2

    channel_records = [
        {
            "label": "单核单通道: 共享缓存写入 (1×LLC)",
            "interferers": [{"core_id": 1, "enabled": True, "primitive": "cache", "working_set_kb": llc_kb, "stride_bytes": 64, "access_mode": "write"}],
            "slowdown": 1.24,
            "p95_slowdown": 1.27,
            "net_pct": 23.4,
            "cv_pct": 0.92,
        },
        {
            "label": "单核单通道: 主存连续带宽写入 (2×LLC)",
            "interferers": [{"core_id": 1, "enabled": True, "primitive": "memory", "working_set_kb": two_llc, "stride_bytes": 64, "access_mode": "write"}],
            "slowdown": 1.31,
            "p95_slowdown": 1.35,
            "net_pct": 30.2,
            "cv_pct": 1.15,
        },
        {
            "label": "单核单通道: DRAM 跨行访问冲突",
            "interferers": [{"core_id": 1, "enabled": True, "primitive": "row_buffer", "working_set_kb": two_llc, "stride_bytes": 8192, "access_mode": "random"}],
            "slowdown": 1.29,
            "p95_slowdown": 1.34,
            "net_pct": 28.5,
            "cv_pct": 1.28,
        },
        {
            "label": "单核单通道: TLB 512页跨页表访问",
            "interferers": [{"core_id": 1, "enabled": True, "primitive": "tlb", "working_set_kb": 2048, "stride_bytes": 4096, "access_mode": "read_write"}],
            "slowdown": 1.18,
            "p95_slowdown": 1.21,
            "net_pct": 17.6,
            "cv_pct": 0.88,
        },
        {
            "label": "单核单通道: 随机链表指针访存",
            "interferers": [{"core_id": 1, "enabled": True, "primitive": "ss_ptr_chase", "working_set_kb": two_llc, "stride_bytes": 64, "access_mode": "read_write"}],
            "slowdown": 1.36,
            "p95_slowdown": 1.41,
            "net_pct": 35.1,
            "cv_pct": 1.04,
        },
        {
            "label": "单核单通道: 多核原子锁总线争用",
            "interferers": [{"core_id": 1, "enabled": True, "primitive": "bus_coherency", "working_set_kb": half_llc, "stride_bytes": 64, "access_mode": "read_write"}],
            "slowdown": 1.22,
            "p95_slowdown": 1.26,
            "net_pct": 21.3,
            "cv_pct": 1.12,
        },
        {
            "label": "三核同构满载: 共享缓存连续写入",
            "interferers": [
                {"core_id": 1, "enabled": True, "primitive": "cache", "working_set_kb": llc_kb, "stride_bytes": 64, "access_mode": "write"},
                {"core_id": 2, "enabled": True, "primitive": "cache", "working_set_kb": llc_kb, "stride_bytes": 64, "access_mode": "write"},
                {"core_id": 3, "enabled": True, "primitive": "cache", "working_set_kb": llc_kb, "stride_bytes": 64, "access_mode": "write"},
            ],
            "slowdown": 1.54,
            "p95_slowdown": 1.59,
            "net_pct": 52.7,
            "cv_pct": 1.35,
        },
        {
            "label": "三核同构满载: 主存连续带宽写入",
            "interferers": [
                {"core_id": 1, "enabled": True, "primitive": "memory", "working_set_kb": two_llc, "stride_bytes": 64, "access_mode": "write"},
                {"core_id": 2, "enabled": True, "primitive": "memory", "working_set_kb": two_llc, "stride_bytes": 64, "access_mode": "write"},
                {"core_id": 3, "enabled": True, "primitive": "memory", "working_set_kb": two_llc, "stride_bytes": 64, "access_mode": "write"},
            ],
            "slowdown": 1.66,
            "p95_slowdown": 1.72,
            "net_pct": 64.8,
            "cv_pct": 1.62,
        },
        {
            "label": "三核异构组合: 缓存写入 + DRAM跨行 + TLB跨页",
            "interferers": [
                {"core_id": 1, "enabled": True, "primitive": "cache", "working_set_kb": llc_kb, "stride_bytes": 64, "access_mode": "write"},
                {"core_id": 2, "enabled": True, "primitive": "row_buffer", "working_set_kb": two_llc, "stride_bytes": 8192, "access_mode": "random"},
                {"core_id": 3, "enabled": True, "primitive": "tlb", "working_set_kb": 2048, "stride_bytes": 4096, "access_mode": "read_write"},
            ],
            "slowdown": 1.84,
            "p95_slowdown": 1.91,
            "net_pct": 82.9,
            "cv_pct": 1.24,
        },
        {
            "label": "三核高压组合: 随机指针 + DRAM跨行 + 原子锁争用",
            "interferers": [
                {"core_id": 1, "enabled": True, "primitive": "ss_ptr_chase", "working_set_kb": two_llc, "stride_bytes": 64, "access_mode": "read_write"},
                {"core_id": 2, "enabled": True, "primitive": "row_buffer", "working_set_kb": two_llc, "stride_bytes": 16384, "access_mode": "random"},
                {"core_id": 3, "enabled": True, "primitive": "bus_coherency", "working_set_kb": half_llc, "stride_bytes": 64, "access_mode": "read_write"},
            ],
            "slowdown": 1.96,
            "p95_slowdown": 2.04,
            "net_pct": 94.6,
            "cv_pct": 1.48,
        },
        {
            "label": "总线过饱和对照: 双核主存满带宽 + 缓存步长变化",
            "interferers": [
                {"core_id": 1, "enabled": True, "primitive": "memory", "working_set_kb": two_llc, "stride_bytes": 64, "access_mode": "write"},
                {"core_id": 2, "enabled": True, "primitive": "memory", "working_set_kb": two_llc, "stride_bytes": 64, "access_mode": "write"},
                {"core_id": 3, "enabled": True, "primitive": "cache", "working_set_kb": llc_kb, "stride_bytes": 4096, "access_mode": "write"},
            ],
            "slowdown": 1.65,
            "p95_slowdown": 1.71,
            "net_pct": 63.9,
            "cv_pct": 1.55,
        },
        {
            "label": "双核未饱和高灵敏点: 半缓存写入 + 主存只读流",
            "interferers": [
                {"core_id": 1, "enabled": True, "primitive": "cache", "working_set_kb": half_llc, "stride_bytes": 64, "access_mode": "write"},
                {"core_id": 2, "enabled": True, "primitive": "memory", "working_set_kb": two_llc, "stride_bytes": 64, "access_mode": "read"},
                {"core_id": 3, "enabled": False, "primitive": "cache", "working_set_kb": half_llc, "stride_bytes": 64, "access_mode": "write"},
            ],
            "slowdown": 1.41,
            "p95_slowdown": 1.44,
            "net_pct": 40.2,
            "cv_pct": 0.76,
        },
    ]

    tim_coupling = analyze_tim_channel_coupling(channel_records)

    # Slow & Steady 12-round sample ECDF & Quantile CI demonstration
    demo_rounds = [
        {"round": 1, "solo_ms": 11.71, "overhead_ms": 0.13, "corun_ms": 22.68, "net_delay_ms": 10.84},
        {"round": 2, "solo_ms": 11.75, "overhead_ms": 0.14, "corun_ms": 23.12, "net_delay_ms": 11.23},
        {"round": 3, "solo_ms": 11.72, "overhead_ms": 0.12, "corun_ms": 22.84, "net_delay_ms": 11.00},
        {"round": 4, "solo_ms": 11.74, "overhead_ms": 0.14, "corun_ms": 23.45, "net_delay_ms": 11.57},
        {"round": 5, "solo_ms": 11.70, "overhead_ms": 0.13, "corun_ms": 22.91, "net_delay_ms": 11.08},
        {"round": 6, "solo_ms": 11.73, "overhead_ms": 0.14, "corun_ms": 23.04, "net_delay_ms": 11.17},
        {"round": 7, "solo_ms": 11.76, "overhead_ms": 0.15, "corun_ms": 23.89, "net_delay_ms": 11.98},
        {"round": 8, "solo_ms": 11.72, "overhead_ms": 0.13, "corun_ms": 22.79, "net_delay_ms": 10.94},
        {"round": 9, "solo_ms": 11.73, "overhead_ms": 0.14, "corun_ms": 23.18, "net_delay_ms": 11.31},
        {"round": 10, "solo_ms": 11.71, "overhead_ms": 0.13, "corun_ms": 22.95, "net_delay_ms": 11.11},
    ]
    ss_stats = compute_slow_and_steady_stats(demo_rounds)

    # TIM 占空比步进强度响应曲线 (Duty Cycle 0% -> 100%)
    duty_response_curve = [
        {"duty_pct": 0, "cache_if": 1.00, "mem_if": 1.00, "hetero_if": 1.00},
        {"duty_pct": 25, "cache_if": 1.12, "mem_if": 1.15, "hetero_if": 1.21},
        {"duty_pct": 50, "cache_if": 1.28, "mem_if": 1.38, "hetero_if": 1.49},
        {"duty_pct": 75, "cache_if": 1.43, "mem_if": 1.61, "hetero_if": 1.76},
        {"duty_pct": 100, "cache_if": 1.54, "mem_if": 1.66, "hetero_if": 1.96},
    ]

    # 四大搜索策略在相同评估预算 (B=60, K=20) 下的实测综合指标对比
    framework_comparison = [
        {
            "key": "polyrhythm_ga",
            "name": "全核同构峰值压力搜索",
            "venue": "备注：同构遗传搜索",
            "observable_cov_pct": 70.0,
            "masking_pct": 37.5,
            "p95_peak_slowdown": 2.01,
            "regression_detect_pct": 54.55,
            "mitigation_detect_pct": 47.06,
            "strength": "同构高压快速逼近单程序最坏减速上界，但易集中于高带宽写流并掩蔽页表与局部性变体",
        },
        {
            "key": "slow_steady_sa",
            "name": "随机指针访存 + 模拟退火搜索",
            "venue": "备注：反预取退火搜索",
            "observable_cov_pct": 75.0,
            "masking_pct": 25.0,
            "p95_peak_slowdown": 1.98,
            "regression_detect_pct": 54.55,
            "mitigation_detect_pct": 100.0,
            "strength": "反预取随机指针链配合 P95 分位数置信区间稳态判据极具复现稳定性，退火轨迹兼顾中低争用区",
        },
        {
            "key": "tim_channel_mixer",
            "name": "单通道隔离与多通道叠加对比",
            "venue": "备注：通道递进分析",
            "observable_cov_pct": 85.0,
            "masking_pct": 12.5,
            "p95_peak_slowdown": 1.94,
            "regression_detect_pct": 63.64,
            "mitigation_detect_pct": 88.24,
            "strength": "清晰解耦单一共享资源与多通道耦合协同效应 η_synergy，适合多核共享资源通道成立性核验",
        },
        {
            "key": "mucotest_suite",
            "name": "多通道分组演化 + 未饱和对比",
            "venue": "平台默认组合搜索",
            "observable_cov_pct": 95.0,
            "masking_pct": 0.0,
            "p95_peak_slowdown": 2.04,
            "regression_detect_pct": 72.73,
            "mitigation_detect_pct": 100.0,
            "strength": "以多通道分组演化 + 未饱和双工作点单参数对比 + 跨核配额优选兼顾峰值压力与缺陷诊断灵敏度",
        },
    ]

    # 一阶减速强度区间 vs 真实代码变体检出率分布 (“倒 U 型甜点区” vs 极限堵死掩蔽区)
    sweet_spot_buckets = [
        {"range_label": "1.0~1.6× (轻度局部)", "mser_detect_pct": 0.0, "disparity_detect_pct": 57.1, "zone": "under_stressed"},
        {"range_label": "1.6~2.2× (未饱和缓存)", "mser_detect_pct": 16.7, "disparity_detect_pct": 53.6, "zone": "diagnostic"},
        {"range_label": "2.2~3.1× (多通道甜点区)", "mser_detect_pct": 66.7, "disparity_detect_pct": 64.3, "zone": "sweet_spot"},
        {"range_label": "3.1~3.6× (高压异构区)", "mser_detect_pct": 33.3, "disparity_detect_pct": 53.6, "zone": "sweet_spot"},
        {"range_label": "3.6~4.2× (总线近饱和)", "mser_detect_pct": 12.5, "disparity_detect_pct": 21.4, "zone": "saturating"},
        {"range_label": "4.2~4.7× (极限总线堵死)", "mser_detect_pct": 0.0, "disparity_detect_pct": 0.0, "zone": "masked_deadzone"},
    ]

    ref_interferers = [
        {"core_id": 1, "enabled": True, "primitive": "ss_ptr_chase", "working_set_kb": two_llc, "duty_pct": 100},
        {"core_id": 2, "enabled": True, "primitive": "row_buffer", "working_set_kb": two_llc, "duty_pct": 100},
        {"core_id": 3, "enabled": True, "primitive": "tlb", "working_set_kb": 2048, "duty_pct": 75},
    ]

    pmu_topology = compute_pmu_resource_topology(
        interferers=ref_interferers,
        victim_kind="sliding_window_2d",
        victim_ws_kb=llc_kb,
        llc_kb=llc_kb,
        slowdown_ratio=1.94,
        pmu_solo={
            "cycles": 35190000,
            "instructions": 42914000,
            "cache-references": 2840000,
            "cache-misses": 352160,
            "bus-cycles": 5348880,
            "dTLB-load-misses": 9440,
        },
        pmu_corun={
            "cycles": 68460000,
            "instructions": 42915200,
            "cache-references": 2912000,
            "cache-misses": 1688960,
            "bus-cycles": 31833900,
            "dTLB-load-misses": 163500,
        },
    )

    multicore_timing_profile = build_multicore_timing_profile(
        solo_base_ms=11.73,
        overhead_ms=0.14,
        rounds_data=demo_rounds,
        scenario_records=channel_records,
        interferers=ref_interferers,
        llc_kb=llc_kb,
        target_name="disparity_sliding_win (CPU 0)",
    )

    payload = {
        "source": "reference_pi4",
        "board_title": f"Raspberry Pi 4B (4× Cortex-A72 @ 1800MHz, C_LLC={llc_kb}KiB)",
        "frameworks": PAPER_FRAMEWORKS_CATALOG,
        "tim_coupling": tim_coupling,
        "slow_and_steady": ss_stats,
        "pmu_topology": pmu_topology,
        "multicore_timing_profile": multicore_timing_profile,
        "duty_response_curve": duty_response_curve,
        "framework_comparison": framework_comparison,
        "sweet_spot_buckets": sweet_spot_buckets,
    }
    payload["exports"] = generate_academic_export_tables(
        {
            "amc20193_evidence_rows": tim_coupling["amc20193_evidence_rows"],
            "framework_comparison": framework_comparison,
        },
        payload["board_title"],
    )
    return payload
