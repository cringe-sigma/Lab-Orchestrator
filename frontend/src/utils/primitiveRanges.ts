/**
 * 各多核共享存储干扰原语库与受测 C 基准程序库的参数有效取值范围、★推荐取值与微架构对齐定义
 * - 完整覆盖缓存行内元素级步进（1B char / 2B short / 4B int·float / 8B int64·double / 16B·32B 结构体，含行内局部复用与写合并）、
 *   缓存行边界步进（64B）、跨预取步进（128~1024B）、页表粒度（4KiB）与 LPDDR4/DDR4 Bank/Row 跨度（8~32KiB）。
 * - 所有数值参数均开放 1 步进自由连续输入，同时提供 ★ 推荐默认值与常用微架构锚点。
 */

export interface ParamOptionItem {
  value: string
  label: string
  recommended?: boolean
}

export interface ParamSpecRow {
  paramKey: string
  paramLabel: string
  cSymbol: string
  currentText: string
  modifiableRange: string
  recommendedValue: string
  recommendedRange: string
  constraintNote: string
  inBounds: boolean
  isRecommended: boolean
}

export interface PrimitiveParamSpec {
  key: string
  title: string
  wsMin: number
  wsMax: number
  wsStep: number
  wsDefault: number
  wsDefaultLabel: string
  wsRangeText: string
  wsRecText: string
  wsPresets: Array<{ kb: number; label: string; recommended?: boolean }>
  strideMin: number
  strideMax: number
  strideStep: number
  strideFixed: boolean
  strideDefault: number
  strideDefaultLabel: string
  strideRangeText: string
  strideRecText: string
  stridePresets: number[]
  modeFixed: boolean
  modeDefault: string
  modeDefaultLabel: string
  modeRangeText: string
  modeOptions: ParamOptionItem[]
  dutyMin: number
  dutyMax: number
  dutyStep: number
  dutyDefault: number
  dutyDefaultLabel: string
  dutyRangeText: string
  dutyRecText: string
  summaryLine: string
  recSummaryLine: string
  recMultilineTip: string
  wsHoverTip: string
  strideHoverTip: string
  modeHoverTip: string
  dutyHoverTip: string
  rows: ParamSpecRow[]
}

export function getPrimitiveParamSpec(
  primitive: string,
  llcKb = 1024,
  current?: {
    workingSetKb?: number
    strideBytes?: number
    accessMode?: string
    dutyPct?: number
    iterations?: number
  },
): PrimitiveParamSpec {
  const llc = Math.max(128, llcKb || 1024)
  const qLlc = Math.max(64, Math.round(llc * 0.25))
  const hLlc = Math.max(128, Math.round(llc * 0.5))
  const dLlc = Math.min(16384, llc * 2)
  const q4Llc = Math.min(16384, llc * 4)

  const curWs = current?.workingSetKb ?? llc
  const curSt = current?.strideBytes ?? 64
  const curMode = current?.accessMode ?? 'write'
  const curDuty = current?.dutyPct ?? 100
  const curIters = current?.iterations ?? 4

  // 受测核 CPU 0 / C 基准程序库条目规格
  if (primitive === 'victim_c') {
    const wsPresets = [
      { kb: hLlc, label: '0.5×LLC' },
      { kb: llc, label: '★1×LLC', recommended: true },
      { kb: dLlc, label: '2×LLC' },
    ]
    const rows: ParamSpecRow[] = [
      {
        paramKey: 'working_set_kb',
        paramLabel: '被测工作集大小',
        cSymbol: 'vlen (Bytes)',
        currentText: `${curWs} KiB (${(curWs / llc).toFixed(2)}×LLC)`,
        modifiableRange: '32 ~ 32,768 KiB',
        recommendedValue: `${llc} KiB (1×C_LLC)`,
        recommendedRange: `缓存敏感: ${hLlc}~${llc} KiB | 主存敏感: ${dLlc}~${q4Llc} KiB`,
        constraintNote: '4096B 页对齐分配；与单测及批量驻留池上限严格一致',
        inBounds: curWs >= 32 && curWs <= 32768,
        isRecommended: curWs >= hLlc && curWs <= q4Llc,
      },
      {
        paramKey: 'iterations',
        paramLabel: '单轮内层迭代次数',
        cSymbol: 'iters / rep',
        currentText: `${curIters} 次`,
        modifiableRange: '1 ~ 100 次 (单测上限 500)',
        recommendedValue: '4 ~ 8 次 (单轮 5~50 ms)',
        recommendedRange: '建议单轮基准耗时落在 5 ~ 80 ms 区间',
        constraintNote: '过短 (<1 ms) 易受系统时钟与管道同步抖动影响',
        inBounds: curIters >= 1 && curIters <= 500,
        isRecommended: curIters >= 2 && curIters <= 20,
      },
      {
        paramKey: 'rounds',
        paramLabel: '配对重复测量轮次',
        cSymbol: 'rounds (N)',
        currentText: '默认 6 ~ 8 轮',
        modifiableRange: '单测 3~20 轮 | 批量 2~20 轮 | 调参 1~6 轮',
        recommendedValue: 'N = 6 或 8 轮',
        recommendedRange: '保留全部实测轮次并计算均值、P50、P95、最大值与配对 t 检验',
        constraintNote: '每轮依次测量：单核运行 → 线程同步开销 → 多核共运行',
        inBounds: true,
        isRecommended: true,
      },
    ]
    return {
      key: 'victim_c',
      title: '被测 C 基准程序参数取值范围',
      wsMin: 32,
      wsMax: 32768,
      wsStep: 64,
      wsDefault: llc,
      wsDefaultLabel: `${llc} KiB (1×LLC)`,
      wsRangeText: '32 ~ 32,768 KiB',
      wsRecText: `推荐 ${llc} KiB (0.5×~2×LLC: ${hLlc}~${dLlc} KiB)`,
      wsPresets,
      strideMin: 64,
      strideMax: 8192,
      strideStep: 64,
      strideFixed: true,
      strideDefault: 64,
      strideDefaultLabel: '算法内部步长',
      strideRangeText: '由基准算法内部步长决定',
      strideRecText: '64 B ~ 4,096 B',
      stridePresets: [64, 256, 4096],
      modeFixed: true,
      modeDefault: 'write',
      modeDefaultLabel: '基准内置访存逻辑',
      modeRangeText: '基准固定访存模式',
      modeOptions: [{ value: 'write', label: '基准内置读写逻辑', recommended: true }],
      dutyMin: 100,
      dutyMax: 100,
      dutyStep: 5,
      dutyDefault: 100,
      dutyDefaultLabel: '100%',
      dutyRangeText: '固定 100%',
      dutyRecText: '100% (CPU 0 全速执行)',
      summaryLine: `有效范围：工作集 [32~32,768 KiB] · 单轮迭代 [1~500 次] · 配对轮次 [3~20 轮]`,
      recSummaryLine: `推荐取值：工作集 ${llc} KiB (1×LLC) · 迭代 4~8 次 · 配对 N = 6~8 轮`,
      recMultilineTip: [
        `【被测程序 · 推荐参数】`,
        `• 工作集：${llc} KiB (1×LLC)`,
        `• 单轮迭代：4 ~ 8 次 (单轮约 5~50 ms)`,
        `• 配对轮次：6 ~ 8 轮`,
      ].join('\n'),
      wsHoverTip: [
        `★ 推荐取值：${llc} KiB (1×LLC)`,
        `可调范围：32 ~ 32,768 KiB`,
        `选取建议：测缓存争用选 ${hLlc}~${llc} KiB；测主存争用选 ${dLlc}~${q4Llc} KiB`,
      ].join('\n'),
      strideHoverTip: [
        `★ 内部步长：64 B ~ 4,096 B`,
        `说明：由所选被测程序算法内部访存模式决定`,
      ].join('\n'),
      modeHoverTip: [
        `★ 访存模式：由被测程序算法决定`,
      ].join('\n'),
      dutyHoverTip: [
        `★ 占空比：固定 100%`,
        `说明：CPU 0 被测核全程连续运行计时`,
      ].join('\n'),
      rows,
    }
  }

  // 默认配置（以 cache 为基准，开放任意自由输入）
  let title = 'Cache 共享缓存写替换'
  let wsMin = 4
  let wsMax = 65536
  let wsStep = 1
  let wsDefault = llc
  let wsDefaultLabel = `${llc} KiB (1×LLC)`
  let wsRecText = `推荐 ${llc} KiB (有效甜点 ${hLlc}~${dLlc} KiB)`
  let wsNote = '支持 4 ~ 65,536 KiB 任意整数容量自由输入（如 16K L1、512K、1024K LLC、4096K 主存）'

  let strideMin = 1
  let strideMax = 65536
  let strideStep = 1
  let strideFixed = false
  let strideDefault = 64
  let strideDefaultLabel = '64 B (1条缓存行)'
  let strideRecText = '元素级 1/4/8/16/32 B (行内复用) · ★缓存行 64 B · 跨页 4096 B'
  let strideNote = '<64B 为缓存行内元素级顺序访存（如 4B int、8B double，同一行内含 64/stride 次命中）；64B 为逐缓存行边界步进'
  let stridePresets = [1, 4, 8, 16, 32, 64, 128, 256, 1024, 4096]

  let modeFixed = false
  let modeDefault = 'write'
  let modeDefaultLabel = 'WRITE (脏行回写)'
  let modeRangeText = 'write / read / read_write / random'
  let modeOptions: ParamOptionItem[] = [
    { value: 'write', label: '★ WRITE (连续/跨步脏写触发回写)', recommended: true },
    { value: 'read_write', label: 'RMW (读改写双重占用缓存端口)' },
    { value: 'read', label: 'READ (纯只读流测试容量替换)' },
    { value: 'random', label: 'RANDOM (伪随机缓存行驱逐)' },
  ]
  let modeNote = 'WRITE/RMW 置 Dirty=1 迫使被驱逐行回写总线，干扰显著强于纯 READ'

  let dutyMin = 1
  let dutyMax = 100
  let dutyStep = 1
  let dutyDefault = 100
  let dutyDefaultLabel = '100% (持续满载)'
  let dutyRecText = '★推荐 100% (压测峰值) 或 25%~80% 任意比例连续调节'
  let dutyNote = '支持 1%~100% 任意比例自由输入，控制访存突发后的空转窗口'

  switch (primitive) {
    case 'cache':
      title = '共享缓存写入干扰'
      wsDefault = llc
      wsDefaultLabel = `${llc} KiB (1×LLC)`
      wsRecText = `★推荐 ${llc} KiB (0.5×~2×LLC: ${hLlc}~${dLlc} KiB)`
      strideMin = 1
      strideMax = 65536
      strideStep = 1
      strideDefault = 64
      strideDefaultLabel = '64 B (逐缓存行)'
      strideRecText = '元素级 1/4/8/16/32 B · ★缓存行 64 B · 防预取 256 B · 同Set 4096 B'
      stridePresets = [1, 4, 8, 16, 32, 64, 128, 256, 1024, 4096]
      break

    case 'memory':
      title = '主存连续带宽干扰'
      wsDefault = dLlc
      wsDefaultLabel = `${dLlc} KiB (2×LLC)`
      wsRecText = `★推荐 ${dLlc}~${q4Llc} KiB (≥2×LLC 穿透末级缓存)`
      wsNote = `工作集 > ${llc} KiB (1×LLC) 可穿透缓存打满 DRAM 内存控制器队列`
      strideMin = 1
      strideMax = 65536
      strideStep = 1
      strideDefault = 64
      strideDefaultLabel = '64 B (连续突发流)'
      strideRecText = '元素顺序流 4/8/16/32 B 或 ★逐缓存行 64 B (备选 128/256 B)'
      strideNote = '4B/8B 模拟连续数组遍历（触发写合并与硬件流预取），64B 为纯缓存行级突发流'
      stridePresets = [1, 4, 8, 16, 32, 64, 128, 256, 512]
      modeDefault = 'write'
      modeDefaultLabel = 'WRITE (写队列+t_WTR惩罚)'
      modeOptions = [
        { value: 'write', label: '★ WRITE (写队列满载 + t_WTR 读写切换惩罚)', recommended: true },
        { value: 'read', label: 'READ (连续只读突发占满 MC 读队列)' },
        { value: 'read_write', label: 'RMW (读写混合主存带宽流)' },
        { value: 'random', label: 'RANDOM (非连续主存队列请求)' },
      ]
      break

    case 'row_buffer':
      title = 'DRAM 跨行访问冲突'
      wsMin = 4
      wsDefault = dLlc
      wsDefaultLabel = `${dLlc} KiB (2×LLC 双半区)`
      wsRecText = `★推荐 ${dLlc}~${q4Llc} KiB (2×~4×LLC 确保落入 DRAM 主存行)`
      strideMin = 1
      strideMax = 65536
      strideStep = 1
      strideDefault = 8192
      strideDefaultLabel = '8,192 B (8KiB 跨行)'
      strideRecText = '★推荐 8,192 B 或 16,384 B (支持从 4B 元素级到 32KiB 跨行全范围对比)'
      strideNote = '8KiB/16KiB 跨越 DRAM Row 边界触发同 Bank 行冲突；亦可自由输入 <64B 对照行内连续访存'
      stridePresets = [8, 64, 4096, 8192, 16384, 32768]
      modeDefault = 'random'
      modeDefaultLabel = 'RANDOM (随机跨行乒乓)'
      modeRangeText = 'random / write (双模式)'
      modeOptions = [
        { value: 'random', label: '★ RANDOM (同 Bank 伪随机跨行乒乓交换)', recommended: true },
        { value: 'write', label: 'WRITE (同 Bank 顺序跨行乒乓写交换)' },
      ]
      modeNote = '执行 arr_a[idx] <-> arr_b[idx]+1 双区跨行交换，RANDOM 规避内存控制器行重排'
      break

    case 'tlb':
      title = 'TLB 跨页表访问'
      wsMin = 4
      wsDefault = Math.max(2048, dLlc)
      wsDefaultLabel = `${Math.max(2048, dLlc)} KiB (${Math.round(Math.max(2048, dLlc) / 4)}页)`
      wsRecText = `★推荐 2,048 ~ 4,096 KiB (跨越 512 ~ 1,024 张 4KiB 物理页击穿 L2 dTLB)`
      wsNote = `触达页数 ≈ 工作集 / 4KiB；2048 KiB @ 4096B 步长每轮遍历 512 张页表项`
      strideMin = 1
      strideMax = 65536
      strideStep = 1
      strideDefault = 4096
      strideDefaultLabel = '4,096 B (每张4K页1次)'
      strideRecText = '★推荐 4,096 B (每张 4KiB 页触碰首行；亦可输入 4B~64B 对照页内命中)'
      strideNote = '4096 B 单位内存触发 PTW 页表遍历密度最高；支持 1~65,536 B 自由设定'
      stridePresets = [8, 64, 1024, 4096, 8192, 16384]
      modeDefault = 'read_write'
      modeDefaultLabel = 'RMW (置页脏位+PTW)'
      modeRangeText = 'read_write / write / read'
      modeOptions = [
        { value: 'read_write', label: '★ RMW (异或改写置页表 Dirty 位 + PTW 遍历)', recommended: true },
        { value: 'write', label: 'WRITE (跨页写入触发页表遍历)' },
        { value: 'read', label: 'READ (跨页只读触发 dTLB 加载缺失)' },
      ]
      break

    case 'ss_ptr_chase':
      title = '随机链表指针访存'
      wsDefault = llc
      wsDefaultLabel = `${llc} KiB (${Math.round((llc * 1024) / 64)}节点)`
      wsRecText = `★推荐 ${llc}~${dLlc} KiB (1×LLC 测缓存延迟，2×LLC 测主存串行缺失)`
      wsNote = '按槽位步长切分节点并通过 Sattolo 洗牌构造唯一满周期哈密顿单环'
      strideMin = 4
      strideMax = 4096
      strideStep = 4
      strideFixed = false
      strideDefault = 64
      strideDefaultLabel = '64 B (每缓存行1指针)'
      strideRecText = '行内指针槽位 4/8/16/32 B · ★每缓存行1节点 64 B · 跨行槽位 128/256 B'
      strideNote = '指针索引为 uint32_t (4B)；<64B 时同一缓存行可驻留多个链表节点，≥64B 每跳必跨缓存行'
      stridePresets = [4, 8, 16, 32, 64, 128, 256]
      modeDefault = 'random'
      modeDefaultLabel = 'RANDOM (随机追踪+脏写)'
      modeRangeText = 'random / read_write / write / read'
      modeOptions = [
        { value: 'random', label: '★ RANDOM (单环随机访存 + 邻字脏写回)', recommended: true },
        { value: 'read_write', label: 'RMW (单环解引用 + 缓存行读改写)' },
        { value: 'write', label: 'WRITE (单环解引用 + 写回)' },
        { value: 'read', label: 'READ (纯串行只读链表解引用)' },
      ]
      break

    case 'bus_coherency':
      title = '多核原子锁总线争用'
      wsDefault = hLlc
      wsDefaultLabel = `${hLlc} KiB (0.5×LLC + 共享环)`
      wsRecText = `★推荐 ${hLlc}~${llc} KiB (保留在 LLC 内高频触发跨核 CCI/DSU 窥探广播)`
      strideMin = 1
      strideMax = 65536
      strideStep = 1
      strideDefault = 64
      strideDefaultLabel = '64 B (逐缓存行)'
      strideRecText = '支持元素级 1/4/8/16/32 B · ★64 B · 128 / 256 B'
      strideNote = '核心争用来自跨核共享 64B 对齐环 g_shared_coherency[64] 的 ACQ_REL 原子加及伴随访存'
      stridePresets = [4, 8, 16, 32, 64, 128, 256, 1024]
      modeFixed = true
      modeDefault = 'read_write'
      modeDefaultLabel = 'RMW (ACQ_REL 原子锁)'
      modeRangeText = '固定 read_write (原子读改写)'
      modeOptions = [
        { value: 'read_write', label: '★ RMW: __atomic_fetch_add (ACQ_REL 锁窥探总线)', recommended: true },
      ]
      modeNote = '固定对跨核共享缓存行广播 Invalidate 窥探事务'
      break

    case 'tim_duty_mixer':
      title = '占空比可调混合访存'
      wsDefault = dLlc
      wsDefaultLabel = `${dLlc} KiB (2×LLC 复合区)`
      wsRecText = `★推荐 ${dLlc} KiB (同时覆盖 LLC 容量 + DRAM 跨行 + 4KiB 跨页)`
      strideMin = 1
      strideMax = 65536
      strideStep = 1
      strideDefault = 64
      strideDefaultLabel = '64 B (基础流步长)'
      strideRecText = '支持 1~32 B 元素步长 · ★64 B 缓存行步长 · 256~4096 B'
      stridePresets = [4, 8, 16, 32, 64, 256, 1024, 4096]
      modeDefault = 'write'
      modeDefaultLabel = 'WRITE (三通道复合写)'
      modeRangeText = 'write / read_write'
      modeOptions = [
        { value: 'write', label: '★ WRITE (LLC 脏写 + 同 Bank 跨行 + 4KiB 跨页复合)', recommended: true },
        { value: 'read_write', label: 'RMW (三通道时分交织读改写)' },
      ]
      dutyDefault = 75
      dutyDefaultLabel = '75% (高耦合未饱和)'
      dutyRecText = '★推荐 75% (支持 1%~100% 任意连续比例输入)'
      dutyNote = '核心调控参数：active_burst = duty×24，pause_burst = (100−duty)×60'
      break

    case 'asm_micro':
      title = '缓存行强制刷回 (ARM64)'
      wsDefault = llc
      wsDefaultLabel = `${llc} KiB (1×LLC 缓存刷新)`
      wsRecText = `★推荐 ${hLlc}~${dLlc} KiB (dc civac 指令直接将缓存行写回并失效至主存)`
      strideMin = 8
      strideMax = 65536
      strideStep = 8
      strideDefault = 64
      strideDefaultLabel = '64 B (缓存行边界)'
      strideRecText = '64位字步长 8/16/32 B · ★逐缓存行 64 B · 防预取 256 B · 跨页 4096 B'
      strideNote = '64位寄存器读写按 8B 对齐；<64B 测试同一缓存行多次刷回，64B 为逐缓存行 PoC 刷回'
      stridePresets = [8, 16, 32, 64, 128, 256, 1024, 4096]
      modeDefault = 'write'
      modeDefaultLabel = 'WRITE (str+dc civac+dsb)'
      modeRangeText = '4 类 ARMv8-A 微架构指令序列'
      modeOptions = [
        { value: 'write', label: '★ WRITE: str + dc civac + dsb ish (PoC 脏刷)', recommended: true },
        { value: 'read_write', label: 'RMW: ldaxr / stlxr (LL/SC 独占监视器总线锁)' },
        { value: 'random', label: 'RANDOM: stnp + dc civac + dsb ish (非临时流写)' },
        { value: 'read', label: 'READ: ldr + dsb ishld (加载屏障抑制乱序重叠)' },
      ]
      modeNote = '支持 __aarch64__ 原生汇编、__x86_64__ (lock/clflush) 与 C11 原子回退'
      break

    case 'custom_c':
    default:
      title = '自定义 C 干扰程序'
      wsMin = 4
      wsMax = 65536
      wsStep = 1
      wsDefault = llc
      wsDefaultLabel = `${llc} KiB (len=${llc}×1024)`
      wsRecText = `★推荐 ${llc} KiB (映射循环变量 len = KiB × 1024 Bytes)`
      wsNote = '调整工作集可直接改变自定义 C 循环的缓冲区字节长度 len'
      strideMin = 1
      strideMax = 65536
      strideStep = 1
      strideDefault = 64
      strideDefaultLabel = '任意步长 1~65536 B'
      strideRecText = '支持元素级 1/4/8/16/32 B、缓存行 64 B 或跨页 4096 B'
      strideNote = '可直接访问 uint8_t *buf [0..len-1]、size_t len 与 uint64_t sink'
      stridePresets = [1, 4, 8, 16, 32, 64, 256, 4096, 8192]
      modeFixed = true
      modeDefault = 'write'
      modeDefaultLabel = '由自定义代码控制'
      modeRangeText = '由自定义 C / __asm__ 代码决定'
      modeOptions = [
        { value: 'write', label: '★ CUSTOM (由右栏自定义 C11 / 内联汇编代码控制)', recommended: true },
      ]
      dutyDefault = 100
      dutyDefaultLabel = '100%'
      dutyRecText = '★推荐 100% (或 25%~75% 外层占空比节流)'
      break
  }

  const wsPresets = [
    { kb: hLlc, label: wsDefault === hLlc ? '★0.5×LLC' : '0.5×LLC', recommended: wsDefault === hLlc },
    { kb: llc, label: wsDefault === llc ? '★1×LLC' : '1×LLC', recommended: wsDefault === llc },
    { kb: dLlc, label: wsDefault === dLlc ? '★2×LLC' : '2×LLC', recommended: wsDefault === dLlc },
    { kb: q4Llc, label: wsDefault === q4Llc ? '★4×LLC' : '4×LLC', recommended: wsDefault === q4Llc },
  ]

  const wsRangeText = `${wsMin} ~ ${wsMax.toLocaleString()} KiB`
  const strideRangeText = strideFixed
    ? `固定 ${strideMin} B`
    : primitive === 'custom_c'
      ? '代码中指定 (建议 64~8,192 B)'
      : `${strideMin.toLocaleString()} ~ ${strideMax.toLocaleString()} B`
  const dutyRangeText = `${dutyMin}% ~ ${dutyMax}%`

  const rows: ParamSpecRow[] = [
    {
      paramKey: 'working_set_kb',
      paramLabel: '工作集容量',
      cSymbol: 'len (KiB×1024)',
      currentText: `${curWs} KiB (${(curWs / llc).toFixed(2)}×LLC)`,
      modifiableRange: wsRangeText,
      recommendedValue: wsDefaultLabel,
      recommendedRange: wsRecText,
      constraintNote: wsNote,
      inBounds: curWs >= wsMin && curWs <= wsMax,
      isRecommended: Math.abs(curWs - wsDefault) <= Math.max(128, wsDefault * 0.5),
    },
    {
      paramKey: 'stride_bytes',
      paramLabel: '访问步长 Stride',
      cSymbol: 'stride / step_b',
      currentText: strideFixed
        ? '64 B (单环槽位)'
        : primitive === 'custom_c'
          ? '由代码控制'
          : `${curSt} B`,
      modifiableRange: strideRangeText,
      recommendedValue: strideDefaultLabel,
      recommendedRange: strideRecText,
      constraintNote: strideNote,
      inBounds:
        strideFixed ||
        primitive === 'custom_c' ||
        (curSt >= strideMin && curSt <= strideMax),
      isRecommended: strideFixed || primitive === 'custom_c' || curSt === strideDefault,
    },
    {
      paramKey: 'access_mode',
      paramLabel: primitive === 'asm_micro' ? '汇编指令序列' : '访存读写模式',
      cSymbol: 'access_mode',
      currentText: primitive === 'custom_c' ? 'custom_c' : curMode,
      modifiableRange: modeRangeText,
      recommendedValue: modeDefaultLabel,
      recommendedRange: modeDefaultLabel,
      constraintNote: modeNote,
      inBounds: true,
      isRecommended: primitive === 'custom_c' || curMode === modeDefault,
    },
    {
      paramKey: 'duty_pct',
      paramLabel: '注入占空比',
      cSymbol: 'duty_pct (%)',
      currentText: `${curDuty}%`,
      modifiableRange: dutyRangeText,
      recommendedValue: dutyDefaultLabel,
      recommendedRange: dutyRecText,
      constraintNote: dutyNote,
      inBounds: curDuty >= dutyMin && curDuty <= dutyMax,
      isRecommended: curDuty === dutyDefault,
    },
  ]

  const summaryLine = `有效范围：工作集 [${wsRangeText}] · 步长 [${strideRangeText}] · 模式 [${modeRangeText}] · 占空比 [${dutyRangeText}]`
  const recSummaryLine = `★ 推荐取值：工作集 ${wsDefaultLabel} · 步长 ${strideDefaultLabel} · 模式 ${modeDefaultLabel} · 占空比 ${dutyDefaultLabel}`
  const recMultilineTip = [
    `【${title} · 推荐参数】`,
    `• 工作集：${wsDefaultLabel}`,
    `• 访问步长：${strideDefaultLabel}`,
    `• 读写模式：${modeDefaultLabel}`,
    `• 占空比：${dutyDefaultLabel}`,
    `（点击一键填入以上全部推荐值）`,
  ].join('\n')
  const wsHoverTip = [
    `★ 推荐工作集：${wsDefaultLabel}`,
    `推荐区间：${wsRecText.replace(/^★?推荐\s*/, '')}`,
    `可调范围：${wsRangeText}`,
    `说明：${wsNote}`,
  ].join('\n')
  const strideHoverTip = [
    `★ 推荐步长：${strideDefaultLabel}`,
    `备选建议：${strideRecText.replace(/^★?推荐\s*/, '')}`,
    `可调范围：${strideRangeText}`,
    `说明：${strideNote}`,
  ].join('\n')
  const modeHoverTip = [
    `★ 推荐模式：${modeDefaultLabel}`,
    `可选模式：${modeRangeText}`,
    `说明：${modeNote}`,
  ].join('\n')
  const dutyHoverTip = [
    `★ 推荐占空比：${dutyDefaultLabel}`,
    `设置建议：${dutyRecText.replace(/^★?推荐\s*/, '')}`,
    `可调范围：${dutyRangeText}`,
    `说明：${dutyNote}`,
  ].join('\n')

  return {
    key: primitive,
    title,
    wsMin,
    wsMax,
    wsStep,
    wsDefault,
    wsDefaultLabel,
    wsRangeText,
    wsRecText,
    wsPresets,
    strideMin,
    strideMax,
    strideStep,
    strideFixed,
    strideDefault,
    strideDefaultLabel,
    strideRangeText,
    strideRecText,
    stridePresets,
    modeFixed,
    modeDefault,
    modeDefaultLabel,
    modeRangeText,
    modeOptions,
    dutyMin,
    dutyMax,
    dutyStep,
    dutyDefault,
    dutyDefaultLabel,
    dutyRangeText,
    dutyRecText,
    summaryLine,
    recSummaryLine,
    recMultilineTip,
    wsHoverTip,
    strideHoverTip,
    modeHoverTip,
    dutyHoverTip,
    rows,
  }
}
