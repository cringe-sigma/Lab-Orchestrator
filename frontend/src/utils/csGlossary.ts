import { matchesSemanticSearch } from './semanticSearch'

/**
 * 嵌入式实时系统与计算机体系结构专业术语词典
 * 聚焦本平台两大核心研究领域：
 * 1) 嵌入式实时性（WCET 最坏执行时间、截止时限 Deadline、时序抖动 Jitter、实时抢占调度、时间可预测性）
 * 2) 计算机体系结构（ARM多核流水线、组相联缓存 LLC、MSHR、MMU/TLB 页表遍历、一致性互连总线、DRAM 存储体行缓冲）
 */

export type GlossaryCategory =
  | '嵌入式实时性'
  | '计算机体系结构'
  | '多核访存与争用原语'
  | '实时度量与统计分析'
  | '实验平台与设备调度'

export interface GlossaryEntry {
  id: string
  term: string
  en: string
  category: GlossaryCategory
  aliases: string[]
  plainDef: string
  labNote: string
}

export interface PageGlossaryHit {
  entry: GlossaryEntry
  matchedTokens: string[]
  count: number
}

export const GLOSSARY_CATEGORIES: Array<'全部' | GlossaryCategory> = [
  '全部',
  '嵌入式实时性',
  '计算机体系结构',
  '多核访存与争用原语',
  '实时度量与统计分析',
  '实验平台与设备调度',
]

export const CS_GLOSSARY: GlossaryEntry[] = [
  // ==================== 1. 嵌入式实时性 ====================
  {
    id: 'wcet',
    term: 'WCET（最坏情况执行时间 / 实测高水位 HWM）',
    en: 'Worst-Case Execution Time / Observed WCET',
    category: '嵌入式实时性',
    aliases: ['wcet', 'wcet_obs', 'hwm', '最坏情况执行时间', '最坏执行时间', '最坏耗时', '高水位', '最大耗时'],
    plainDef: '实时任务在目标硬件与多核共运行环境下可能出现的最大端到端执行时间上界；实板测量中记录到的单轮最大耗时记作实测最坏执行时间（WCET_obs 或 HWM）。',
    labNote: '在自动驾驶、飞控与工业控制等实时嵌入式系统中，决定系统安全性的不是平均耗时，而是 WCET 是否严格小于任务截止时限。',
  },
  {
    id: 'deadline_slack',
    term: '截止时限与时限余量（Deadline D_max & Slack）',
    en: 'Real-Time Deadline & Safety Slack',
    category: '嵌入式实时性',
    aliases: ['deadline', 'd_max', 'slack', '截止时限', '实时时限', '时限余量', '安全余量', '时限违约', 'deadline miss'],
    plainDef: '实时任务必须完成计算并输出控制结果的时间上限称为截止时限（D_max）；截止时限减去实测最坏执行时间即为时限安全余量（`Slack = D_max - WCET_obs`）。',
    labNote: '当 `Slack >= 0` 时任务满足实时性约束（DEADLINE MET）；当多核共享存储争用导致 `Slack < 0` 时即发生实时时限违约（DEADLINE MISS）。',
  },
  {
    id: 'jitter',
    term: '执行时间抖动（Execution Timing Jitter）',
    en: 'Execution Time Jitter',
    category: '嵌入式实时性',
    aliases: ['jitter', '执行抖动', '时序抖动', '时间抖动', '延迟抖动', '峰峰值抖动'],
    plainDef: '同一实时任务在周期性调用中执行耗时的波动范围（常以峰峰值 `WCET_obs - BCET_obs` 或长尾展宽 `WCET_obs - P50` 度量）。',
    labNote: '跨核缓存驱逐与 DRAM 行缓冲冲突会显著放大控制回路的时序抖动，破坏闭环采样周期确定性。',
  },
  {
    id: 'timing_predictability',
    term: '多核时间可预测性（Timing Predictability）',
    en: 'Multicore Timing Predictability',
    category: '嵌入式实时性',
    aliases: ['时间可预测性', '时序确定性', 'predictability', 'determinism', 'cast-32a', 'amc-20-193'],
    plainDef: '嵌入式多核处理器在多任务共运行时，关键任务执行时间上界可被严格界定且不受其他核心负载失控恶化的能力（如航空电子 AMC 20-193 / CAST-32A 多核干扰评估规范所关注的核心属性）。',
    labNote: '商用乱序多核处理器为追求平均吞吐量共享 LLC、总线与内存控制器，需通过多核干扰压测定量刻画各共享硬件通道引发的 WCET 恶化上界。',
  },
  {
    id: 'rt_scheduling',
    term: 'POSIX 实时调度与抢占内核（SCHED_FIFO / SCHED_RR / PREEMPT_RT）',
    en: 'Real-Time Scheduling & Preemptible Kernel',
    category: '嵌入式实时性',
    aliases: ['sched_fifo', 'sched_rr', 'preempt_rt', '实时调度', '实时优先级', 'rt内核'],
    plainDef: 'Linux 提供的固定优先级实时调度策略（优先级 1~99，高于一切普通 CFS 分时进程），配合 PREEMPT_RT 实时补丁可将内核不可抢占临界区延迟降至微秒级。',
    labNote: '本平台启动器采用高优先级实时线程同步拉起被测核与干扰核，避免操作系统普通进程时间片轮转混入硬件争用测量结果。',
  },
  {
    id: 'cpu_affinity',
    term: 'CPU 亲和性隔离绑核（CPU Affinity / Core Pinning）',
    en: 'CPU Core Affinity & Isolation',
    category: '嵌入式实时性',
    aliases: ['affinity', 'taskset', 'cpu_set', 'sched_setaffinity', '绑核', '亲和性', '核心隔离'],
    plainDef: '通过 `sched_setaffinity` 或 `taskset` 将实时被测任务独占固定于指定核心（如 `CPU 0..N-1` 中的任意核），将各并发负载线程分别固定于其余物理核，禁止操作系统跨核迁移任务。',
    labNote: '消除同核上下文切换抢占后，被测核测得的耗时增长即 100% 源自片上共享存储层次（TLB/LLC/总线/DRAM）上的干扰通道争用。',
  },
  {
    id: 'interference_channel',
    term: '多核干扰通道（Interference Channel）',
    en: 'Shared-Resource Interference Channel',
    category: '计算机体系结构',
    aliases: ['interference channel', '干扰通道', '争用通道', '共享硬件通道', '存储通道', '通道特性'],
    plainDef: '多个 CPU 核心上的并发任务同时访问同一片上或片外共享硬件部件（如 MMU/dTLB、Shared LLC、一致性互连总线、内存控制器队列、DRAM Bank 行缓冲）时所形成的时序阻塞与延迟传播路径特性（源自 CAST-32A / AMC 20-193 多核干扰分析概念）。',
    labNote: '注意「干扰通道」与「CPU 核心 / 核上应用」并不等价：核心与核上程序是流量发起端，干扰通道则是跨核汇聚产生的硬件争用特性——单个核上应用可同时触及多条干扰通道，多个核心的不同应用也会在同一干扰通道上叠加争用。',
  },
  {
    id: 'governor',
    term: 'DVFS 锁频与热节流控制（CPUFreq performance）',
    en: 'DVFS Frequency Locking & Thermal Guard',
    category: '嵌入式实时性',
    aliases: ['governor', 'cpufreq', 'dvfs', 'performance', 'ondemand', 'schedutil', '调频', '定频', '热节流'],
    plainDef: '禁用动态电压频率调节（DVFS），通过 `performance` 调频器将各核时钟频率恒定锁死在额定高频，并监测 SoC 结温低于热降频阈值（如 65°C）。',
    labNote: '保证每个时钟周期时长恒定，从而使毫秒级执行时间变化准确映射到底层处理器停顿周期（Stall Cycles）变化。',
  },
  {
    id: 'dev_shm',
    term: '/dev/shm 内存驻留执行（零存储 I/O 抖动）',
    en: 'RAM-Backed tmpfs Execution (/dev/shm)',
    category: '嵌入式实时性',
    aliases: ['/dev/shm', 'shm', 'tmpfs', '内存盘'],
    plainDef: 'Linux 直接映射在物理 DRAM 中的内存文件系统，读写全程不经过 Flash / SD 卡块设备驱动。',
    labNote: '嵌入式开发板的 SD 卡偶发写放大延迟可达数十毫秒；在 `/dev/shm` 内编译运行可彻底剥离外存 I/O 抖动。',
  },

  // ==================== 2. 计算机体系结构 ====================
  {
    id: 'pipeline_mlp',
    term: '乱序超标量流水线与访存级并行（OoO Pipeline & MLP）',
    en: 'Out-of-Order Superscalar & Memory-Level Parallelism',
    category: '计算机体系结构',
    aliases: ['ooo', 'in-order', '乱序执行', '顺序核', '超标量', '流水线', 'mlp', 'rob', 'cortex-a72', 'cortex-a53', 'cortex-a76'],
    plainDef: '顺序核（如 Cortex-A53）遇到缓存缺失即停顿流水线；乱序超标量核（如 Cortex-A72/A76）借助重排序缓冲（ROB）可在一次缓存缺失未返回时继续发射多条独立访存指令（即访存级并行 MLP）。',
    labNote: '乱序核拥有更高的 MLP，单核可同时向共享 LLC 与总线灌入更多未决访存请求，因而在多核并发时更容易迅速打满共享缺失队列与内存控制器。',
  },
  {
    id: 'llc',
    term: '组相联共享末级缓存（Set-Associative Shared LLC）',
    en: 'Shared Last-Level Cache (L2/L3)',
    category: '计算机体系结构',
    aliases: ['llc', 'c_llc', 'cache', '缓存', '末级缓存', '共享缓存', '组相联', 'set-associative', 'l2缓存', 'l3缓存', 'shared llc'],
    plainDef: '多核 SoC 上所有核心共享的最后一级片上高速缓存（如树莓派 4B Cortex-A72 为 1024 KiB、16 路组相联统一 L2 缓存；每核私有 L1I 48KiB / L1D 32KiB）。',
    labNote: '不同核心访问映射到同一缓存组（Cache Set）的数据时会发生组相联冲突驱逐（Eviction），迫使被测核热数据被踢出片上缓存。',
  },
  {
    id: 'cache_line',
    term: '缓存行（Cache Line, 64B）',
    en: '64-Byte Cache Line',
    category: '计算机体系结构',
    aliases: ['cache line', '缓存行', '64b', '64字节'],
    plainDef: '各级缓存、片上互连总线与主存控制器之间传输和标记一致性的最小空间粒度，在 ARMv8-A 与 x86-64 架构中均为 64 字节。',
    labNote: '以 64B 步长扫掠数组意味着每一次访存指令都精准触发一次全新的缓存行缺失（100% Cache-Line Miss Density），无任何行内空间复用。',
  },
  {
    id: 'mshr',
    term: 'MSHR（非阻塞缓存缺失状态保持寄存器）',
    en: 'Miss Status Holding Registers (MSHR)',
    category: '计算机体系结构',
    aliases: ['mshr', '缺失队列', '非阻塞缓存', '未决缺失'],
    plainDef: '非阻塞缓存中用于跟踪“已发生缺失、正在向下一级存储请求数据”的硬件表项。当所有 MSHR 表项被后台核心的密集缺失占满时，共享缓存将发生结构冒险并拒绝接收 CPU 0 的新访存请求。',
    labNote: '即便被测任务自身工作集极小（原本全部命中缓存），后台多核耗尽共享 LLC 的 MSHR 或写回队列同样会阻塞被测核流水线。',
  },
  {
    id: 'tlb_page_walk',
    term: 'MMU / dTLB 与硬件页表遍历（Page-Table Walk）',
    en: 'MMU, dTLB & Hardware Page-Table Walker',
    category: '计算机体系结构',
    aliases: ['tlb', 'dtlb', 'mmu', 'page walk', '页表缓存', '地址转换缓存', '页表遍历', '跨页访问'],
    plainDef: 'dTLB 缓存虚拟页号到物理页框号的映射（4KiB 页）；当跨大量内存页访问引发 TLB 未命中时，MMU 硬件页表遍历器（Page-Table Walker）必须发起多级页表内存读取，与普通数据请求争抢共享 LLC 和主存带宽。',
    labNote: '按 4096B（1 页）步长跨越 512~1024 页访问可最大化 dTLB 缺失率与硬件页表遍历开销。',
  },
  {
    id: 'cache_coherency',
    term: '缓存一致性协议与片上嗅探互连（MOESI / AXI Snoop）',
    en: 'Cache Coherency & Snoop Interconnect',
    category: '计算机体系结构',
    aliases: ['coherency', 'bus_coherency', 'moesi', 'mesi', 'axi', 'ace', '缓存一致性', '一致性总线', '嗅探', 'snoop'],
    plainDef: '多核处理器通过硬件一致性协议（如 ARM Cortex-A72 采用的 MOESI 协议与 ACE/AXI 互连）在各核私有 L1 缓存间广播失效（Invalidate）与状态迁移事务，维护多核内存视图一致。',
    labNote: '高频原子读改写与跨核缓存行状态翻转会持续占用一致性嗅探通道（Snoop Filter / Interconnect）仲裁周期。',
  },
  {
    id: 'mc_twtr',
    term: '内存控制器队列与读写切换惩罚（MC Queue & t_WTR）',
    en: 'Memory Controller Arbitration & Read/Write Turnaround',
    category: '计算机体系结构',
    aliases: ['内存控制器', 'mc queue', 't_wtr', '读写切换', '写回队列', '仲裁'],
    plainDef: '片上内存控制器（Memory Controller）维护读写请求队列并按 FR-FCFS 等策略调度 DRAM 命令；在物理数据总线上从写突发切换到读突发必须等待硬件时序间隔 `t_WTR`（Write-to-Read Turnaround）。',
    labNote: '后台核持续注入脏行写流会频繁触发写排空批次与读写方向切换惩罚，显著抬高 CPU 0 关键读请求的排队等待延迟。',
  },
  {
    id: 'row_buffer',
    term: 'DRAM 存储体与行缓冲冲突（DRAM Bank & Row-Buffer Thrashing）',
    en: 'DRAM Bank & Row-Buffer Conflict (t_RP + t_RCD)',
    category: '计算机体系结构',
    aliases: ['row buffer', 'row_buffer', '行缓冲', '跨行冲突', 'dram bank', '存储体', 't_rp', 't_rcd', '行冲突'],
    plainDef: '每个 DRAM Bank 仅有一行高速感测放大器（Row Buffer，通常 4~8KiB）。命中当前打开行（Row Hit）仅需列选延迟 `t_CL`；若同 Bank 内并发访问不同行（Row Conflict），必须先执行预充电写回（`t_RP`）再激活新行（`t_RCD`），延迟激增 2~3 倍。',
    labNote: '步长设为 8192B~16384B 或跨大内存区随机寻址极易在同一 DRAM Bank 内制造持续的行缓冲抖动（Row-Buffer Thrashing）。',
  },
  {
    id: 'prefetcher',
    term: '硬件预取器（Hardware Stride Prefetcher）',
    en: 'Hardware Cache Prefetcher',
    category: '计算机体系结构',
    aliases: ['prefetcher', '预取', '硬件预取', '反预取'],
    plainDef: '处理器监测到规律的顺序或固定步长访存流时，自动提前向共享缓存与 DRAM 发出后续地址预取请求以掩盖访存延迟的微架构单元。',
    labNote: '顺序流借助预取器可压满内存带宽；而随机指针追逐（`p = *p`）专门用于击败硬件预取器，测量纯串行访存延迟。',
  },
  {
    id: 'pmu_ipc_mpki',
    term: 'PMU 硬件计数器、IPC 与 MPKI',
    en: 'Performance Monitoring Unit, IPC & MPKI',
    category: '计算机体系结构',
    aliases: ['pmu', 'perf', 'hem', 'ipc', 'mpki', '硬件性能计数器', '性能计数器', '每周期指令数', '每千指令缺失'],
    plainDef: '通过处理器硬件事件寄存器（Linux `perf`）采集的微架构效率指标：`IPC`（Instructions Per Cycle）反映流水线每周期退休指令吞吐率，`MPKI`（Misses Per Kilo-Instructions）反映每千条指令引发的 LLC 或 TLB 缺失次数。',
    labNote: '本平台主计时阶段保持 PMU-free 纯净计时；勾选“采集 PMU”后独立采样 LLC Miss、Bus Cycles、dTLB Walk 等硬件事件做体系结构瓶颈印证。',
  },

  // ==================== 3. 多核访存与争用原语 ====================
  {
    id: 'working_set',
    term: '工作集容量与缓存尺度比（Working Set / C_LLC）',
    en: 'Working-Set Size Normalized by C_LLC',
    category: '多核访存与争用原语',
    aliases: ['working set', 'working_set', '工作集', '缓冲区大小'],
    plainDef: '任务或干扰原语在核心循环中活跃寻址的内存总容量，在体系结构分析中常按共享末级缓存容量 `C_LLC` 归一化度量。',
    labNote: '`<= 0.5 * C_LLC` 驻留于片上缓存内施压组相联带宽；`>= 2 * C_LLC` 彻底溢出片上缓存，将争用流量直接穿透至内存控制器与 DRAM。',
  },
  {
    id: 'stride',
    term: '访存步长（Access Stride）',
    en: 'Memory Access Stride',
    category: '多核访存与争用原语',
    aliases: ['stride', '步长', '访问步长'],
    plainDef: '相邻两次访存指令之间的字节地址跨度，直接决定访存请求命中的硬件层次（缓存行、操作系统页或 DRAM 存储体行）。',
    labNote: '体系结构特征步长：`64B` 对齐缓存行、`4096B (4KiB)` 对齐虚拟内存页（压测 dTLB）、`8192B (8KiB)` 跨越同 Bank DRAM 行缓冲。',
  },
  {
    id: 'write_back',
    term: '脏缓存行回写（Dirty Cache-Line Write-Back）',
    en: 'Dirty Eviction & Write-Back Traffic',
    category: '多核访存与争用原语',
    aliases: ['write-back', '回写', '脏行', '脏写'],
    plainDef: '处于 Modified/Dirty 状态的缓存行被逐出 LLC 时，硬件必须向内存控制器写回缓冲区发起 64B 主存写事务；而干净（Clean）只读行可直接丢弃。',
    labNote: '解释了为何多核 `WRITE / RMW` 干扰造成的实时任务 WCET 膨胀远高于同等工作集的 `READ` 只读流。',
  },
  {
    id: 'pointer_chasing',
    term: '随机指针追逐（Random Pointer Chasing）',
    en: 'Serialized Random Pointer Chasing',
    category: '多核访存与争用原语',
    aliases: ['pointer chase', 'ptr_chase', 'ss_ptr_chase', '指针追逐', '指针追踪'],
    plainDef: '基于 Sattolo 随机单环置换构造数据依赖链 `p = *p`：下一条 Load 地址严格依赖上一条 Load 返回值，封死乱序核 MLP 与硬件预取器。',
    labNote: '体系结构评估缓存/DRAM 真实访问延迟及构造不可预取随机行冲突的黄金基准原语。',
  },
  {
    id: 'cache_flush',
    term: '显式缓存清理与失效指令（ARM64 dc civac）',
    en: 'Explicit Cache Clean and Invalidate by VA',
    category: '多核访存与争用原语',
    aliases: ['dc civac', 'cache flush', 'asm_micro', '缓存刷新', '内联汇编'],
    plainDef: 'ARMv8-A 体系结构底层缓存维护指令 `dc civac`（Data Cache Clean and Invalidate by Virtual Address to Point of Coherency），强制将指定脏缓存行即时刷向一致性点并作废。',
    labNote: '无需大于 LLC 的工作集即可直接向片上一致性总线与内存写回队列倾泻高密度事务。',
  },
  {
    id: 'duty_cycle',
    term: '访存注入占空比（Memory Injection Duty Cycle）',
    en: 'Interference Duty Cycle',
    category: '多核访存与争用原语',
    aliases: ['duty', 'duty_pct', '占空比', '注入比例'],
    plainDef: '实时微周期内干扰核“密集访存突发时长”占“微周期总时长（突发 + NOP 空转）”的百分比（10%~100%）。',
    labNote: '用于扫描实时任务在不同后台带宽占用率下的 WCET 增长斜率，识别从线性退化到总线队列饱和的架构拐点（Knee Point）。',
  },
  {
    id: 'bus_saturation',
    term: '内存控制器带宽饱和（Bandwidth Saturation Knee）',
    en: 'Memory Controller Queue Saturation',
    category: '多核访存与争用原语',
    aliases: ['饱和', '带宽饱和', '参数掩蔽', '饱和掩蔽', 'saturation', 'knee'],
    plainDef: '当多核并发访存注入率达到内存控制器或互连总线的物理带宽上限后，请求队列长期满载，继续调节单核局部参数已无法产生额外延迟区分的非线性平台区。',
    labNote: '开展体系结构单参数敏感度对比应在未饱和工作点（如双核或 50%~75% 占空比）附近采样，避免总线饱和掩盖微架构效应。',
  },

  // ==================== 4. 实时度量与统计分析 ====================
  {
    id: 'solo_corun',
    term: '单核隔离基线（T_solo）与多核共运行耗时（T_corun）',
    en: 'Solo Baseline vs. Co-running Execution Time',
    category: '实时度量与统计分析',
    aliases: ['solo', 't_solo', 'corun', 'co-run', 't_corun', '单核基线', '单核隔离', '多核并发', '共运行'],
    plainDef: '`T_solo` 为其余核心静默时 `CPU 0` 独占执行受测任务的耗时；`T_corun` 为后台核心同步运行干扰原语时 `CPU 0` 完成同一任务的端到端耗时。',
    labNote: '每轮实验在相同输入与锁频条件下配对采集 `T_solo`、空转屏障同步开销 `O_sync` 与 `T_corun`。',
  },
  {
    id: 'net_delay',
    term: '净共享存储争用阻塞（Net Contention Stall, ΔT_net）',
    en: 'Net Shared-Memory Contention Delay',
    category: '实时度量与统计分析',
    aliases: ['净争用延迟', '净争用阻塞', '净延迟', 'delta t', 'Δt', 'Δt_net'],
    plainDef: '从多核并发耗时中剥离单核有效计算耗时 `T_solo` 与多线程屏障同步固有开销 `O_sync` 后，纯粹由跨核硬件资源争用引起的处理器停顿时间：`ΔT_net = max(0, T_corun - O_sync - T_solo)`。',
    labNote: '直接对应处理器流水线在 LLC 缺失、MSHR 排队、页表遍历与 DRAM 行冲突上的额外阻塞毫秒数。',
  },
  {
    id: 'slowdown',
    term: '并发减速比与最坏减速比（Slowdown & WCET Slowdown）',
    en: 'Mean Slowdown & Worst-Case Observed Slowdown',
    category: '实时度量与统计分析',
    aliases: ['slowdown', 'if', '减速比', '最坏减速比', '平均减速比'],
    plainDef: '多核并发耗时与单核隔离基线耗时之比（`T_corun / T_solo`）；其中以实测最坏耗时计算的 `WCET_obs / T_solo` 称为最坏观测减速比。',
    labNote: '`1.00×` 代表完全时间隔离无干扰；在四核 ARM Cortex-A72 上密集 DRAM 行冲突与异构争用常导致 `2.0× ~ 3.5×` 以上的最坏减速。',
  },
  {
    id: 'ecdf_quantiles',
    term: '经验累积分布（ECDF）与长尾分位数（P50 / P95 / P99）',
    en: 'Empirical CDF & Tail Latency Quantiles',
    category: '实时度量与统计分析',
    aliases: ['cdf', 'ecdf', 'etp', 'p50', 'p95', 'p99', '累积分布', '分位数', '长尾延迟'],
    plainDef: '将多轮实测耗时构造为累积概率阶梯曲线 `F(t) = P(T <= t)`，联合表征中位数典型值（P50）、高分位长尾延迟（P95/P99）与实测最坏上界（WCET_obs）。',
    labNote: '对比 `T_solo` 与 `T_corun` 的 ECDF 右移幅度与尾部斜率，可直观诊断争用究竟是造成均匀带宽减速还是偶发剧烈抖动。',
  },
  {
    id: 'trimmed_cv',
    term: '算术均值、中位数与变异系数（Mean, Median & CV%）',
    en: 'Sample Mean, Median (P50) & Coefficient of Variation',
    category: '实时度量与统计分析',
    aliases: ['cv%', '变异系数', '波动率', '中位数', '全样本均值'],
    plainDef: '嵌入式实时与体系结构实测保留全部观测轮次（不做静默极值剔除），以算术均值（Mean）与中位数（P50）共同刻画典型耗时，以 `P95` 和实测最大值（`Max`）保留尾部上界；`CV = SD / Mean * 100%` 度量多轮计时离散度。',
    labNote: '避免小样本（如 6~8 轮）人为丢弃有效极值观测，同时通过中位数 `P50` 与分位数兼顾抗毛刺稳健性与最坏耗时包络完整性。',
  },

  // ==================== 5. 实验平台与设备调度 ====================
  {
    id: 'rbac_override',
    term: '基于角色的访问控制与权限覆写（RBAC & Grant/Revoke）',
    en: 'Role-Based Access Control & Per-User Permission Override',
    category: '实验平台与设备调度',
    aliases: ['rbac', '有效权限', '角色默认', '额外授予', '已被收回', '权限审批', '单项权限', '角色升级', 'boards:exec', 'boards:create'],
    plainDef: '将平台操作拆分为细粒度原子权限键（如 `boards:exec`、`experiments:run`），用户最终有效权限由“角色默认集 + 管理员额外授予（Grant） - 单独收回（Revoke）”动态合成。',
    labNote: '允许普通成员在不升级为全权管理员的前提下，按需申请并获批特定开发板或管理权限。',
  },
  {
    id: 'board_mutex_lock',
    term: '开发板独占互斥锁与预约租约（Board Mutex & Lease）',
    en: 'Exclusive Hardware Mutex Lock & Time-Window Booking',
    category: '实验平台与设备调度',
    aliases: ['加锁', '解锁', '独占锁', '互斥锁', '板卡锁定', '时段预约', '排期日历', '共享成员'],
    plainDef: '多人共享同一物理嵌入式开发板时，通过软硬件联动的独占锁与预约时间窗隔离实测任务，防止两名成员同时下发负载互相污染微架构计时结果。',
    labNote: '板卡处于锁定压测期间，后台硬件遥测轮询会自动静默让路，杜绝 SSH 心跳干扰实时测量。',
  },
  {
    id: 'ssh_jump_probe',
    term: 'SSH 免密公钥探活与跳板隧道（SSH Key Auth & Jump Host）',
    en: 'SSH Public-Key Authentication & ProxyJump',
    category: '实验平台与设备调度',
    aliases: ['ssh', '公钥', '免密', '跳板机', 'proxyjump', '局域网扫描', '板卡管理'],
    plainDef: '利用 ED25519/RSA 密钥对实现宿主机到嵌入式 Linux 开发板的无交互命令下发与 WebSocket 伪终端（PTY），支持跨网段跳板机（Jump Host）中继连接。',
    labNote: '自动维护协程基于 SSH 轻量探活同步开发板在线状态、内核版本（含 RT 内核识别）、锁频状态与 SoC 温度。',
  },
  {
    id: 'uart_serial',
    term: 'UART 串口终端与波特率（Serial Console & Baudrate）',
    en: 'UART Serial Debug Console (115200 8N1)',
    category: '实验平台与设备调度',
    aliases: ['串口', 'uart', 'baudrate', '波特率', '115200', 'ttyusb', 'com口'],
    plainDef: '通过通用异步收发器（UART，典型配置 `115200 8N1`）直连开发板底层调试引脚，即使开发板网卡失联或内核崩溃（Kernel Panic）仍可观测启动日志与交互。',
    labNote: '适合裸机实时程序（Bare-metal / RTOS）输出计时帧与系统启动阶段故障排查。',
  },
  {
    id: 'audit_trail',
    term: '设备操作审计日志（Hardware Operation Audit Log）',
    en: 'Board & Experiment Audit Trail',
    category: '实验平台与设备调度',
    aliases: ['审计日志', '操作审计', '历史记录', '溯源'],
    plainDef: '按时间序不可篡改地记录开发板加锁、解锁、锁频变更、实测下发与权限变更的操作人、目标板卡及上下文摘要。',
    labNote: '便于实验室多人协作时回溯硬件配置变动与复现实测环境。',
  },
]

const AMBIGUOUS_SHORT_ASCII = new Set(['if', 'cv', 'in', 'on', 'or', 'to', 'at', 'id'])

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function countTokenInCorpus(corpusRaw: string, corpusLower: string, token: string): number {
  const clean = token.trim()
  if (!clean) return 0
  const hasCjk = /[\u4e00-\u9fff]/.test(clean)
  if (hasCjk) {
    const needle = clean.toLowerCase()
    if (needle.length < 2) return 0
    let idx = 0
    let cnt = 0
    while (true) {
      const found = corpusLower.indexOf(needle, idx)
      if (found === -1) break
      cnt++
      idx = found + needle.length
    }
    return cnt
  }

  // 纯英文/数字/符号缩写：采用词边界匹配，避免在普通英文单词内部误命中
  const low = clean.toLowerCase()
  if (low.length < 2) return 0
  if (AMBIGUOUS_SHORT_ASCII.has(low)) {
    // 像 IF (Interference Factor) / CV 仅匹配全大写独立词，避免匹配 C 代码中的 if (...)
    const upperRe = new RegExp(`(?<![A-Za-z0-9_])${escapeRegExp(clean.toUpperCase())}(?![A-Za-z0-9_])`, 'g')
    return (corpusRaw.match(upperRe) || []).length
  }

  const wordRe = new RegExp(`(?<![a-z0-9_])${escapeRegExp(low)}(?![a-z0-9_])`, 'gi')
  return (corpusLower.match(wordRe) || []).length
}

/**
 * 扫描当前界面可见文本（工作区 DOM + 当前打开的弹窗），提取本页出现的所有专业术语及命中词
 */
export function scanCurrentPageGlossary(rootEl?: HTMLElement | null): PageGlossaryHit[] {
  const roots: HTMLElement[] = []
  if (rootEl) {
    roots.push(rootEl)
  } else if (typeof document !== 'undefined') {
    const ws = document.querySelector('.rvs-workspace') as HTMLElement | null
    if (ws) roots.push(ws)
    // 若页面上有打开的业务弹窗（排除词典自身），一并纳入扫描
    document
      .querySelectorAll('.pam-modal, .modal-card, .modal-content, [role="dialog"]')
      .forEach((el) => {
        const h = el as HTMLElement
        if (!h.closest('.glossary-drawer-wrap') && h.offsetParent !== null) {
          roots.push(h)
        }
      })
  }

  if (roots.length === 0 && typeof document !== 'undefined' && document.body) {
    roots.push(document.body)
  }

  const chunks: string[] = []
  for (const r of roots) {
    if (r.innerText) chunks.push(r.innerText)
    r.querySelectorAll('[data-hover-tip], [title], input[placeholder], textarea[placeholder]').forEach((node) => {
      const tip = node.getAttribute('data-hover-tip')
      const ttl = node.getAttribute('title')
      const ph = node.getAttribute('placeholder')
      if (tip) chunks.push(tip)
      if (ttl) chunks.push(ttl)
      if (ph) chunks.push(ph)
    })
  }

  const corpusRaw = chunks.join('\n')
  if (!corpusRaw.trim()) return []
  const corpusLower = corpusRaw.toLowerCase()

  const hits: PageGlossaryHit[] = []
  for (const entry of CS_GLOSSARY) {
    const headName = entry.term.split('（')[0].trim()
    const candidates = Array.from(new Set([headName, ...entry.aliases]))
    const matchedTokens: string[] = []
    let totalCount = 0

    for (const tok of candidates) {
      const c = countTokenInCorpus(corpusRaw, corpusLower, tok)
      if (c > 0) {
        matchedTokens.push(tok)
        totalCount += c
      }
    }

    if (matchedTokens.length > 0) {
      hits.push({
        entry,
        matchedTokens: matchedTokens.slice(0, 4),
        count: totalCount,
      })
    }
  }

  // 按命中频次与关键词丰富度排序，让当前页面最核心的术语排在最前面
  hits.sort((a, b) => b.matchedTokens.length * 3 + Math.min(b.count, 12) - (a.matchedTokens.length * 3 + Math.min(a.count, 12)))
  return hits
}

/**
 * 根据用户选中的文本或搜索词快速匹配最相关的术语词条
 */
export function matchGlossaryEntry(rawText: string): GlossaryEntry | null {
  const q = rawText.trim().toLowerCase()
  if (!q || q.length > 28) return null
  for (const item of CS_GLOSSARY) {
    if (item.id === q || item.term.toLowerCase() === q || item.en.toLowerCase() === q) {
      return item
    }
    if (item.aliases.some((al) => al.toLowerCase() === q)) {
      return item
    }
  }
  if (q.length >= 2) {
    for (const item of CS_GLOSSARY) {
      if (
        item.aliases.some((al) => al.toLowerCase().includes(q) || q.includes(al.toLowerCase())) ||
        item.term.toLowerCase().includes(q)
      ) {
        return item
      }
    }
    for (const item of CS_GLOSSARY) {
      const hay = `${item.term} ${item.en} ${item.aliases.join(' ')}`
      if (matchesSemanticSearch(hay, q)) return item
    }
  }
  return null
}
