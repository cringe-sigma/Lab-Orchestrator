<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import type { DataLedgerRow } from '../api/client'

export type GalleryChartKind =
  | 'quad_overview'
  | 'pie_donut'
  | 'hotspot_map'
  | 'ccdf_tail'
  | 'dumbbell_span'
  | 'jitter_quadrant'
  | 'sched_headroom'
  | 'violin_raincloud'
  | 'lollipop_rank'
  | 'contour_surface'
  | 'parallel_coords'
  | 'param_impact'
  | 'grouped_bar'
  | 'scaling_line'
  | 'boxplot_strip'
  | 'heatmap_2d'
  | 'radar_spider'
  | 'stacked_decomp'
  | 'ecdf_multi'
  | 'bubble_pareto'

const props = defineProps<{
  rows: DataLedgerRow[]
  allCandidateRows?: DataLedgerRow[]
  customUids?: string[]
  forceCustomScope?: boolean
  title?: string
  compact?: boolean
  initialChart?: GalleryChartKind
}>()

const emit = defineEmits<{
  (e: 'update:customUids', uids: string[]): void
  (e: 'update:forceCustomScope', val: boolean): void
}>()

type ChartKind = GalleryChartKind

type MetricKey = 'if_trim' | 'hwm_if' | 'p95_ms' | 'net_pct' | 'mean_ms' | 'cv_pct'
type GroupDimKey = 'dominant_channel' | 'program_name' | 'active_cores' | 'dataset_group'
type LineXAxisKey =
  | 'selected_items'
  | 'active_cores'
  | 'per_core_ws_kb'
  | 'stride_bytes'
  | 'duty_pct'
  | 'access_mode'
  | 'total_ws_kb'
  | 'rank'

const activeChart = ref<ChartKind>(props.initialChart || 'scaling_line')
watch(
  () => props.initialChart,
  (v) => {
    if (v) activeChart.value = v
  },
)
const layoutMode = ref<'split' | 'canvas'>('canvas')
const quadPack = ref<'classic' | 'realtime'>('classic')
const showMoreExpertCharts = ref<boolean>(false)
const empParamFocus = ref<'ranking' | 'stride' | 'ws' | 'duty' | 'cores' | 'mode' | 'quad'>('ranking')
const pinnedGalleryCharts = ref<ChartKind[]>([])

// ===== 自定义添加到图示中的数据篮 + 手动录入对比数据点 =====
const dataScope = ref<'all' | 'custom'>(props.forceCustomScope ? 'custom' : 'all')
const basketUids = ref<string[]>(props.customUids ? [...props.customUids] : [])
const manualCustomRows = ref<DataLedgerRow[]>([])
const showDataPicker = ref<boolean>(false)
const showManualForm = ref<boolean>(false)
const pickerSearch = ref<string>('')
const pickerProg = ref<string>('ALL')
const pickerChan = ref<string>('ALL')

const manualDraft = ref({
  program_name: '自定义对比程序',
  config_label: '对照方案 A',
  dominant_channel: 'cache',
  active_cores: 3,
  total_ws_kb: 2048,
  solo_ms: 10.0,
  mean_ms: 16.4,
  hwm_ms: 19.2,
})
const manualPasteText = ref<string>('')
const showPasteBox = ref<boolean>(false)

watch(
  () => props.customUids,
  (v) => {
    if (v) basketUids.value = [...v]
  },
  { deep: true },
)
watch(
  () => props.forceCustomScope,
  (v) => {
    if (v !== undefined) dataScope.value = v ? 'custom' : 'all'
  },
)

function syncBasketEmit() {
  emit('update:customUids', [...basketUids.value])
}
function setDataScope(sc: 'all' | 'custom') {
  dataScope.value = sc
  emit('update:forceCustomScope', sc === 'custom')
  if (sc === 'custom' && activeChart.value === 'scaling_line') {
    lineXMode.value = 'selected_items'
  }
}

// 饼图 / 热点图 / 小提琴图 / 热力图 专属交互参数
type PieModeKey = 'channel_delay' | 'channel_count' | 'severity_band' | 'program_share' | 'time_4stage'
const pieMode = ref<PieModeKey>('channel_delay')
const pieDonutRing = ref<boolean>(true)
const pieHoverIdx = ref<number | null>(null)

type HotspotPlaneKey = 'ws_stride' | 'cores_ws' | 'if_jitter' | 'solo_hwm'
const hotspotPlane = ref<HotspotPlaneKey>('ws_stride')

const violinStyle = ref<'symmetric' | 'raincloud'>('symmetric')

type HeatmapAxisKey = 'program_name' | 'dominant_channel' | 'active_cores' | 'ws_tier' | 'stride_tier' | 'dataset_group'
const heatmapRowAxis = ref<HeatmapAxisKey>('program_name')
const heatmapColAxis = ref<HeatmapAxisKey>('dominant_channel')
const heatmapCellAgg = ref<'mean' | 'peak'>('peak')

// 嵌入式实时性专家图表专属交互参数
const deadlineMult = ref<number>(2.0)
const dumbbellAgg = ref<'rows' | 'grouped'>('rows')
const dumbbellScale = ref<'ratio' | 'ms'>('ratio')
const jitterYMode = ref<'tail_pct' | 'cv_pct'>('tail_pct')
const schedSubMode = ref<'pass_curve' | 'util_bars'>('pass_curve')
const baseUtilPct = ref<number>(30)
const lollipopOrder = ref<'worst' | 'mildest'>('worst')
type ContourFactorKey = 'stride' | 'ws' | 'cores' | 'duty' | 'mode'
const contourXFactor = ref<ContourFactorKey>('stride')
const contourYFactor = ref<ContourFactorKey>('ws')
const contourAgg = ref<'peak' | 'mean'>('peak')
const parCoordFocus = ref<'top25' | 'hwm2x' | 'all'>('top25')

function isGalleryChartPinned(k: ChartKind): boolean {
  return pinnedGalleryCharts.value.includes(k)
}

function togglePinGalleryChart(k: ChartKind) {
  const idx = pinnedGalleryCharts.value.indexOf(k)
  if (idx >= 0) pinnedGalleryCharts.value.splice(idx, 1)
  else pinnedGalleryCharts.value.push(k)
}
const metricKey = ref<MetricKey>('hwm_if')
const groupDim = ref<GroupDimKey>('dominant_channel')
const lineXMode = ref<LineXAxisKey>('selected_items')
const stackedNormalized = ref<boolean>(false)
const bubbleXKey = ref<'total_ws_kb' | 'if_trim' | 'solo_ms' | 'cv_pct'>('total_ws_kb')
const showValueLabels = ref<boolean>(true)
const showMeanRefLine = ref<boolean>(true)
const showGridLines = ref<boolean>(true)
const yZeroBase = ref<boolean>(false)
const fullscreenOpen = ref<boolean>(false)
const hiddenSeriesKeys = ref<string[]>([])
const focusedSeriesKey = ref<string | null>(null)
const hoveredTip = ref<string>('')

const svgContainerRef = ref<HTMLElement | null>(null)

watch(groupDim, () => {
  hiddenSeriesKeys.value = []
  focusedSeriesKey.value = null
})

// 一级直达常用核心图示（热力图 / 热点图 / 折线图 / 饼图 / 小提琴图 / 柱状图 / 箱线图 / 雷达图，带微缩图标）
const coreVisualCharts: Array<{ key: ChartKind; label: string; icon: string; tip: string }> = [
  { key: 'scaling_line', label: '折线图', icon: 'line', tip: '支持按所选数据逐条对比（单核/均值/P95/最坏同图折线）或按参数梯度观察变化趋势' },
  { key: 'pie_donut', label: '饼图 / 环形图', icon: 'pie', tip: '直观展示各干扰通道延迟贡献占比、样本分布占比、严重度分级占比或四段物理耗时构成占比' },
  { key: 'violin_raincloud', label: '小提琴图', icon: 'violin', tip: '支持标准垂直对称核密度小提琴图与横向云雨半小提琴图一键切换，识别单峰/双峰分布形态' },
  { key: 'heatmap_2d', label: '热力图', icon: 'heatmap', tip: '任意双维度（程序/通道/核数/工作集/步长）交叉色阶矩阵热力图' },
  { key: 'hotspot_map', label: '热点图', icon: 'hotspot', tip: '二维连续高斯核密度热力场与极值热点定位图（自动标注 Top 1~3 🔥 高争用热点坐标）' },
  { key: 'grouped_bar', label: '柱状图', icon: 'bar', tip: '分组簇状柱形图（柱顶附带单轮最坏高水位 HWM 误差须线）' },
  { key: 'boxplot_strip', label: '箱线图', icon: 'box', tip: '四分位箱线与离散样本抖动散点分布图' },
  { key: 'radar_spider', label: '雷达图', icon: 'radar', tip: '多通道/多维敏感度蜘蛛雷达包络图' },
]

// 二级专业实时性与高维分析图示（点击「更多专业图示」展开，或选中时自动保持展开）
const expertExtraCharts: Array<{ key: ChartKind; label: string; badge: string; tip: string }> = [
  { key: 'ccdf_tail', label: '尾部超越 pWCET', badge: '实时', tip: '对数坐标互补超越概率 P(Y > x) = 1 - F(x) 与目标时限超限率' },
  { key: 'dumbbell_span', label: '单核→最坏哑铃图', badge: '实时', tip: '单核基线 ● → 并发均值 ■ → P95 ▲ → 单轮最坏 ◆ 区间连杆与时限裕度' },
  { key: 'jitter_quadrant', label: '减速-抖动四象限', badge: '实时', tip: '稳态平均减速 × 尾部抖动确定性四象限工程诊断分区' },
  { key: 'sched_headroom', label: '时限达标与利用率', badge: '实时', tip: '时限预算倍率达标率曲线及 RM(69.3%)/EDF(100%) CPU 利用率膨胀图' },
  { key: 'parallel_coords', label: '七维平行坐标图', badge: '高维', tip: '4维干扰参数 → 3维时序响应贯穿轨迹图（支持高亮 Top 25% 最坏轨迹）' },
  { key: 'contour_surface', label: '双参耦合热力面', badge: '参数', tip: '双施压参数（如 步长 × 工作集）二维耦合悬崖响应矩阵' },
  { key: 'param_impact', label: '五维参数敏感度', badge: '参数', tip: '实测五维干扰参数主效应箱线排行与单因子剖面' },
  { key: 'lollipop_rank', label: '棒棒糖排序图', badge: '排序', tip: 'Top 15 最严重或最轻微实验配置偏离棒棒糖排行' },
  { key: 'stacked_decomp', label: '四段耗时堆叠图', badge: '构成', tip: '单核计算 + 同步开销 + 稳态争用 + 最坏尾部波动水平堆叠分解' },
  { key: 'ecdf_multi', label: '累积分布 CDF', badge: '分布', tip: '多分组经验累积分布阶梯曲线对比' },
  { key: 'bubble_pareto', label: '帕累托气泡图', badge: '前沿', tip: '多维气泡散点与最坏减速帕累托上包络前沿' },
  { key: 'quad_overview', label: '四图并排总览', badge: '总览', tip: '2×2 四宫格联排总览（支持经典统计套组与实时确定性套组切换）' },
]

const isExpertChartActive = computed(() =>
  expertExtraCharts.some((c) => c.key === activeChart.value),
)

type ChartGroupKey = 'core' | 'expert'
const chartGroups: Array<{
  key: ChartGroupKey
  label: string
  items: Array<{ key: ChartKind; label: string }>
}> = [
  { key: 'core', label: '常用核心图示', items: coreVisualCharts.map((c) => ({ key: c.key, label: c.label })) },
  { key: 'expert', label: '专业实时与高维图示', items: expertExtraCharts.map((c) => ({ key: c.key, label: c.label })) },
]

function chartTitleOf(k: ChartKind): string {
  return (
    coreVisualCharts.find((c) => c.key === k)?.label ||
    expertExtraCharts.find((c) => c.key === k)?.label ||
    k
  )
}

const metricMeta: Record<MetricKey, { label: string; unit: string }> = {
  hwm_if: { label: '最大减速比 (Max Slowdown)', unit: '×' },
  if_trim: { label: '平均减速比 (Mean)', unit: '×' },
  net_pct: { label: '净争用延迟增幅 ΔT%', unit: '%' },
  p95_ms: { label: 'P95 分位耗时', unit: 'ms' },
  mean_ms: { label: '多核共运行平均耗时', unit: 'ms' },
  cv_pct: { label: '耗时变异系数 (CV)', unit: '%' },
}

const channelShort: Record<string, string> = {
  hetero: '多核异构',
  cache: 'Cache缓存写',
  memory: 'Memory带宽流',
  row_buffer: 'DRAM行缓冲',
  tlb: 'TLB跨页',
  ss_ptr_chase: '指针追逐',
  bus_coherency: '一致性原子锁',
  tim_duty_mixer: '占空比混合',
  asm_micro: 'ARM64汇编',
  custom_c: '自定义C',
  idle: '无干扰',
}

// 低饱和工业科研配色板 (Muted Scientific Steel-Slate Palette)
const PALETTE = [
  '#2b4c7e',
  '#3d6b66',
  '#876240',
  '#5e5c84',
  '#4a738c',
  '#7a4b47',
  '#526071',
  '#6b6f4c',
]

function dimValOf(r: DataLedgerRow, dim: GroupDimKey): string {
  if (dim === 'dominant_channel') return channelShort[r.dominant_channel] || r.dominant_channel
  if (dim === 'active_cores') return `${r.active_cores}C`
  if (dim === 'dataset_group') return r.dataset_group || '未分组'
  return r.program_name.slice(0, 16)
}

function companionDimMode(): GroupDimKey {
  if (activeChart.value === 'scaling_line' || activeChart.value === 'radar_spider') {
    return 'program_name'
  }
  return groupDim.value
}

// ===== 候选实验池与自定义数据篮操作方法 =====
const candidatePool = computed<DataLedgerRow[]>(() => {
  const base = props.allCandidateRows && props.allCandidateRows.length > 0 ? props.allCandidateRows : props.rows
  const seen = new Set<string>()
  const out: DataLedgerRow[] = []
  for (const r of [...manualCustomRows.value, ...base]) {
    if (!seen.has(r.uid)) {
      seen.add(r.uid)
      out.push(r)
    }
  }
  return out
})

const baseAvailableRows = computed<DataLedgerRow[]>(() => {
  const seen = new Set<string>()
  const out: DataLedgerRow[] = []
  for (const r of [...manualCustomRows.value, ...props.rows]) {
    if (!seen.has(r.uid)) {
      seen.add(r.uid)
      out.push(r)
    }
  }
  return out
})

const customBasketRows = computed<DataLedgerRow[]>(() => {
  const byUid = new Map(candidatePool.value.map((r) => [r.uid, r]))
  return basketUids.value.map((u) => byUid.get(u)).filter((x): x is DataLedgerRow => Boolean(x))
})

const scopedSourceRows = computed<DataLedgerRow[]>(() => {
  if (dataScope.value === 'custom') {
    return customBasketRows.value
  }
  return baseAvailableRows.value
})

const pickerProgramOptions = computed(() =>
  Array.from(new Set(candidatePool.value.map((r) => r.program_name))).sort(),
)
const pickerChannelOptions = computed(() =>
  Array.from(new Set(candidatePool.value.map((r) => r.dominant_channel))).sort(),
)

const pickerFilteredCandidates = computed<DataLedgerRow[]>(() => {
  const kw = pickerSearch.value.trim().toLowerCase()
  return candidatePool.value.filter((r) => {
    if (pickerProg.value !== 'ALL' && r.program_name !== pickerProg.value) return false
    if (pickerChan.value !== 'ALL' && r.dominant_channel !== pickerChan.value) return false
    if (kw) {
      const hay = `${r.program_name} ${r.config_label} ${r.board_name} ${r.dominant_channel} ${r.core_summary || ''}`.toLowerCase()
      if (!hay.includes(kw)) return false
    }
    return true
  })
})

function isRowInBasket(uid: string): boolean {
  return basketUids.value.includes(uid)
}

function toggleBasketRow(uid: string) {
  const idx = basketUids.value.indexOf(uid)
  if (idx >= 0) {
    basketUids.value.splice(idx, 1)
  } else {
    basketUids.value.push(uid)
    setDataScope('custom')
  }
  syncBasketEmit()
}

function addBatchToBasket(mode: 'top6' | 'gradient6' | 'filtered_all') {
  const pool = pickerFilteredCandidates.value
  if (!pool.length) return
  let pick: DataLedgerRow[] = []
  if (mode === 'top6') {
    pick = [...pool].sort((a, b) => b.hwm_if - a.hwm_if).slice(0, 6)
  } else if (mode === 'gradient6') {
    const sorted = [...pool].sort((a, b) => a.hwm_if - b.hwm_if)
    const k = Math.min(6, sorted.length)
    for (let i = 0; i < k; i++) {
      const idx = Math.min(sorted.length - 1, Math.round((i / Math.max(1, k - 1)) * (sorted.length - 1)))
      pick.push(sorted[idx])
    }
  } else {
    pick = pool.slice(0, 40)
  }
  const set = new Set(basketUids.value)
  for (const r of pick) set.add(r.uid)
  basketUids.value = Array.from(set)
  setDataScope('custom')
  syncBasketEmit()
}

function moveBasketItem(idx: number, dir: -1 | 1) {
  const target = idx + dir
  if (target < 0 || target >= basketUids.value.length) return
  const arr = [...basketUids.value]
  const tmp = arr[idx]
  arr[idx] = arr[target]
  arr[target] = tmp
  basketUids.value = arr
  syncBasketEmit()
}

function clearBasket() {
  basketUids.value = []
  syncBasketEmit()
}

function addManualDataPoint() {
  const d = manualDraft.value
  const solo = Math.max(0.01, Number(d.solo_ms) || 10)
  const mean = Math.max(0.01, Number(d.mean_ms) || solo)
  const hwm = Math.max(mean, Number(d.hwm_ms) || mean * 1.05)
  const p95 = Number(((mean + hwm) / 2).toFixed(3))
  const net = Math.max(0, mean - solo)
  const uid = `manual:${Date.now()}:${manualCustomRows.value.length + 1}`
  const newRow: DataLedgerRow = {
    uid,
    source_kind: 'IMPORT',
    source_id: 0,
    source_title: '手动自定义添加',
    board_id: 0,
    board_name: '自定义数据',
    program_key: `manual_prog_${manualCustomRows.value.length + 1}`,
    program_name: (d.program_name || '自定义程序').trim(),
    config_label: (d.config_label || `自定义点 #${manualCustomRows.value.length + 1}`).trim(),
    dominant_channel: d.dominant_channel || 'cache',
    active_cores: Math.max(0, Math.min(16, Number(d.active_cores) || 1)),
    total_ws_kb: Math.max(16, Number(d.total_ws_kb) || 1024),
    core_summary: `手动录入 (${d.active_cores}C · ${d.total_ws_kb}KiB)`,
    interferers: [],
    rounds_n: 1,
    solo_ms: Number(solo.toFixed(3)),
    overhead_ms: 0,
    min_ms: Number((mean * 0.98).toFixed(3)),
    mean_ms: Number(mean.toFixed(3)),
    p50_ms: Number(mean.toFixed(3)),
    p95_ms: p95,
    hwm_ms: Number(hwm.toFixed(3)),
    net_delay_ms: Number(net.toFixed(3)),
    net_pct: Number(((net / solo) * 100).toFixed(2)),
    if_trim: Number((mean / solo).toFixed(3)),
    p95_if: Number((p95 / solo).toFixed(3)),
    hwm_if: Number((hwm / solo).toFixed(3)),
    cv_pct: Number((((hwm - mean) / Math.max(0.01, mean)) * 45).toFixed(2)),
    p_value: null,
    significant_3pct: (net / solo) * 100 >= 3,
    temp_c: null,
    created_at: new Date().toISOString(),
    starred: true,
    archived: false,
    dataset_group: '手动添加对比集',
    note: '用户手动录入图示数据点',
  }
  manualCustomRows.value = [newRow, ...manualCustomRows.value]
  if (dataScope.value === 'custom' || basketUids.value.length > 0) {
    basketUids.value.push(uid)
    setDataScope('custom')
    syncBasketEmit()
  }
  hoveredTip.value = `已添加自定义数据「${newRow.program_name} · ${newRow.config_label}」(Mean=${newRow.if_trim.toFixed(2)}×, Max=${newRow.hwm_if.toFixed(2)}×)`
}

function importPastedManualLines() {
  const lines = manualPasteText.value
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean)
  if (!lines.length) return
  let addedCnt = 0
  for (const ln of lines) {
    const parts = ln.split(/[,\t;]+/).map((s) => s.trim())
    if (parts.length < 3) continue
    // 格式: 程序名, 配置名, 单核ms, 并发均值ms, [最坏ms], [通道], [核数]
    const prog = parts[0] || '自定义程序'
    const cfg = parts[1] || `粘贴项 #${addedCnt + 1}`
    const solo = Math.max(0.01, parseFloat(parts[2]) || 10)
    const mean = Math.max(0.01, parseFloat(parts[3] ?? String(solo)) || solo)
    const hwm = Math.max(mean, parseFloat(parts[4] ?? String(mean * 1.05)) || mean * 1.05)
    const chan = parts[5] || 'hetero'
    const cores = Math.max(0, parseInt(parts[6] || '3', 10) || 3)
    const p95 = Number(((mean + hwm) / 2).toFixed(3))
    const net = Math.max(0, mean - solo)
    const uid = `manual:paste:${Date.now()}:${addedCnt}`
    manualCustomRows.value.push({
      uid,
      source_kind: 'IMPORT',
      source_id: 0,
      source_title: '批量粘贴添加',
      board_id: 0,
      board_name: '自定义粘贴',
      program_key: `paste_${addedCnt}`,
      program_name: prog,
      config_label: cfg,
      dominant_channel: chan,
      active_cores: cores,
      total_ws_kb: 2048,
      core_summary: `粘贴录入 (${cores}C)`,
      interferers: [],
      rounds_n: 1,
      solo_ms: Number(solo.toFixed(3)),
      overhead_ms: 0,
      min_ms: 0,
      mean_ms: Number(mean.toFixed(3)),
      p50_ms: Number(mean.toFixed(3)),
      p95_ms: p95,
      hwm_ms: Number(hwm.toFixed(3)),
      net_delay_ms: Number(net.toFixed(3)),
      net_pct: Number(((net / solo) * 100).toFixed(2)),
      if_trim: Number((mean / solo).toFixed(3)),
      p95_if: Number((p95 / solo).toFixed(3)),
      hwm_if: Number((hwm / solo).toFixed(3)),
      cv_pct: 1.5,
      p_value: null,
      significant_3pct: (net / solo) * 100 >= 3,
      temp_c: null,
      created_at: new Date().toISOString(),
      starred: true,
      archived: false,
      dataset_group: '手动添加对比集',
      note: '批量粘贴录入',
    })
    basketUids.value.push(uid)
    addedCnt++
  }
  if (addedCnt > 0) {
    manualPasteText.value = ''
    showPasteBox.value = false
    setDataScope('custom')
    syncBasketEmit()
    hoveredTip.value = `已批量粘贴并添加 ${addedCnt} 条自定义数据到当前图示`
  }
}

const companionSeriesRows = computed(() => {
  const mode = companionDimMode()
  const map = new Map<string, DataLedgerRow[]>()
  for (const r of scopedSourceRows.value) {
    const k = dimValOf(r, mode)
    const arr = map.get(k) || []
    arr.push(r)
    map.set(k, arr)
  }
  const entries = Array.from(map.entries())
  let globalPeak = 0.01
  const raw = entries.map(([key, list], idx) => {
    const vals = list.map((x) => metricValOf(x))
    const meanV = vals.reduce((s, v) => s + v, 0) / Math.max(1, vals.length)
    const peakV =
      metricKey.value === 'if_trim'
        ? Math.max(...list.map((x) => x.hwm_if))
        : metricKey.value === 'mean_ms'
          ? Math.max(...list.map((x) => x.hwm_ms))
          : Math.max(...vals)
    const minV = Math.min(...vals)
    if (peakV > globalPeak) globalPeak = peakV
    return {
      key,
      color: PALETTE[idx % PALETTE.length],
      count: list.length,
      minV,
      meanV,
      peakV,
      visible: !hiddenSeriesKeys.value.includes(key),
    }
  })
  return raw.map((item) => ({
    ...item,
    barPct: Number(Math.min(100, Math.max(4, (item.peakV / globalPeak) * 100)).toFixed(1)),
    meanPct: Number(Math.min(100, Math.max(3, (item.meanV / globalPeak) * 100)).toFixed(1)),
  }))
})

function toggleSeriesVisible(key: string) {
  const idx = hiddenSeriesKeys.value.indexOf(key)
  if (idx >= 0) {
    hiddenSeriesKeys.value = hiddenSeriesKeys.value.filter((k) => k !== key)
  } else {
    // 至少保留 1 个可见序列以免画布全空
    const visibleCount = companionSeriesRows.value.filter((r) => r.visible).length
    if (visibleCount <= 1) return
    hiddenSeriesKeys.value = [...hiddenSeriesKeys.value, key]
  }
}

function showAllSeries() {
  hiddenSeriesKeys.value = []
  focusedSeriesKey.value = null
}

function isolateSingleSeries(key: string) {
  const allKeys = companionSeriesRows.value.map((r) => r.key)
  if (hiddenSeriesKeys.value.length === allKeys.length - 1 && !hiddenSeriesKeys.value.includes(key)) {
    hiddenSeriesKeys.value = []
    focusedSeriesKey.value = null
  } else {
    hiddenSeriesKeys.value = allKeys.filter((k) => k !== key)
    focusedSeriesKey.value = key
  }
}

const effectiveRows = computed(() => {
  const src = scopedSourceRows.value
  if (!hiddenSeriesKeys.value.length) return src
  const mode = companionDimMode()
  const filtered = src.filter((r) => !hiddenSeriesKeys.value.includes(dimValOf(r, mode)))
  return filtered.length > 0 ? filtered : src
})

const globalMeanValue = computed(() => {
  const list = effectiveRows.value
  if (!list.length) return 0
  return list.reduce((s, r) => s + metricValOf(r), 0) / list.length
})

function metricValOf(r: DataLedgerRow, mk: MetricKey = metricKey.value): number {
  return Number(r[mk] ?? 0)
}

function fmtMetric(val: number, mk: MetricKey = metricKey.value): string {
  const u = metricMeta[mk].unit
  if (u === '×') return `${val.toFixed(2)}×`
  if (u === '%') return `${val.toFixed(1)}%`
  return `${val.toFixed(2)}ms`
}

function quantile(sorted: number[], q: number): number {
  if (!sorted.length) return 0
  if (sorted.length === 1) return sorted[0]
  const pos = q * (sorted.length - 1)
  const lo = Math.floor(pos)
  const hi = Math.min(sorted.length - 1, lo + 1)
  return sorted[lo] * (1 - (pos - lo)) + sorted[hi] * (pos - lo)
}

interface ExtractedRowParams {
  perCoreWsKb: number
  strideBytes: number
  dutyPct: number
  accessMode: string
  activeCores: number
}

function extractRowParams(r: DataLedgerRow): ExtractedRowParams {
  const act = (r.interferers || []).filter((c) => c.enabled)
  if (act.length > 0) {
    const ws = Math.round(act.reduce((s, c) => s + (c.working_set_kb || 1024), 0) / act.length)
    const st = act[0].stride_bytes || (act[0].primitive === 'row_buffer' ? 8192 : act[0].primitive === 'tlb' ? 4096 : 64)
    const dt = Math.round(act.reduce((s, c) => s + (c.duty_pct || 100), 0) / act.length)
    const md = act[0].access_mode || 'write'
    return { perCoreWsKb: ws, strideBytes: st, dutyPct: dt, accessMode: md, activeCores: act.length }
  }
  // 从配置摘要字符串回退解析 (适配演示/参考样本行)
  const txt = `${r.core_summary || ''} ${r.config_label || ''}`
  const wsMatch = txt.match(/(\d+)\s*K(?:iB)?/i)
  const stMatch = txt.match(/(\d+)\s*B\b/)
  const kStMatch = txt.match(/(4|8|16|32)\s*KiB\s*(?:跨|页|行)/i)
  const dtMatch = txt.match(/(\d+)\s*%/)
  const mdMatch = txt.match(/\b(read_write|random|write|read|RMW)\b/i)
  const defSt =
    r.dominant_channel === 'row_buffer'
      ? 8192
      : r.dominant_channel === 'tlb'
        ? 4096
        : 64
  const perCoreWsKb = wsMatch
    ? Number(wsMatch[1])
    : r.active_cores > 0 && r.total_ws_kb > 0
      ? Math.round(r.total_ws_kb / r.active_cores)
      : 1024
  const strideBytes = stMatch
    ? Number(stMatch[1])
    : kStMatch
      ? Number(kStMatch[1]) * 1024
      : defSt
  const dutyPct = dtMatch ? Math.min(100, Math.max(10, Number(dtMatch[1]))) : 100
  const rawMd = (mdMatch?.[1] || '').toLowerCase()
  const accessMode =
    rawMd === 'rmw'
      ? 'read_write'
      : rawMd || (r.dominant_channel === 'row_buffer' ? 'random' : r.dominant_channel === 'tlb' ? 'read_write' : 'write')
  return {
    perCoreWsKb,
    strideBytes,
    dutyPct,
    accessMode,
    activeCores: Math.max(0, r.active_cores || 0),
  }
}

// ================================================================
//  1. 簇状柱形图 + HWM 误差须线 (Grouped Bar + HWM Whisker)
// ================================================================
const groupedBarData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null
  const progs = Array.from(new Set(data.map((r) => r.program_name))).slice(0, 7)
  const seriesKeys = Array.from(new Set(data.map((r) => dimValOf(r, groupDim.value)))).slice(0, 6)

  const W = 720
  const H = 265
  const padL = 52
  const padR = 18
  const padT = 26
  const padB = 46
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  let maxVal = 1.5
  const clusters = progs.map((pn) => {
    const bars = seriesKeys.map((sk, si) => {
      const matched = data.filter((r) => r.program_name === pn && dimValOf(r, groupDim.value) === sk)
      if (!matched.length) return null
      const meanV = matched.reduce((s, x) => s + metricValOf(x), 0) / matched.length
      const peakV =
        metricKey.value === 'if_trim'
          ? Math.max(...matched.map((x) => x.hwm_if))
          : metricKey.value === 'mean_ms'
            ? Math.max(...matched.map((x) => x.hwm_ms))
            : Math.max(...matched.map((x) => metricValOf(x)))
      maxVal = Math.max(maxVal, peakV, meanV)
      return { sk, color: PALETTE[si % PALETTE.length], meanV, peakV, count: matched.length }
    })
    return { progName: pn, shortProg: pn.slice(0, 14), bars }
  })

  const yMax = maxVal * 1.14
  const yMin = yZeroBase.value ? 0 : metricMeta[metricKey.value].unit === '×' ? 0.8 : 0
  const yOf = (v: number) => padT + innerH - ((Math.max(yMin, v) - yMin) / Math.max(0.1, yMax - yMin)) * innerH

  const groupW = innerW / Math.max(1, clusters.length)
  const barSlotW = Math.min(22, (groupW * 0.78) / Math.max(1, seriesKeys.length))

  const positioned = clusters.map((cl, ci) => {
    const gx = padL + ci * groupW + (groupW - barSlotW * seriesKeys.length) / 2
    return {
      ...cl,
      labelX: padL + ci * groupW + groupW / 2,
      rects: cl.bars.map((b, bi) => {
        if (!b) return null
        const x = gx + bi * barSlotW
        const y = yOf(b.meanV)
        const yPeak = yOf(b.peakV)
        return {
          ...b,
          x,
          w: Math.max(3, barSlotW - 2),
          y,
          h: Math.max(1, padT + innerH - y),
          yPeak,
        }
      }),
    }
  })

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((r) => {
    const v = yMin + r * (yMax - yMin)
    return { y: yOf(v), label: fmtMetric(v) }
  })

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    innerH,
    seriesLegend: seriesKeys.map((sk, i) => ({ label: sk, color: PALETTE[i % PALETTE.length] })),
    positioned,
    yTicks,
    meanY: yOf(globalMeanValue.value),
    meanLabel: fmtMetric(globalMeanValue.value),
  }
})

// ================================================================
//  2. 多序列参数梯度响应折线图 (Multi-Series Scaling Line Chart)
// ================================================================
const scalingLineData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null

  const W = 720
  const H = 268
  const padL = 54
  const padR = 22
  const padT = 26
  const padB = 46
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  // 模式 0: 按当前所选实验数据逐条绘制多指标折线图 (最适合自定义挑选的 N 条数据直观对比)
  if (lineXMode.value === 'selected_items') {
    const items = data.slice(0, 18)
    const xLabels = items.map(
      (r, idx) => `#${idx + 1} ${r.program_name.slice(0, 5)}·${r.config_label.slice(0, 6)}`,
    )
    const unit = metricMeta[metricKey.value].unit
    let rawLines: Array<{
      progName: string
      shortName: string
      color: string
      shapeIdx: number
      pts: Array<{ xi: number; xLabel: string; val: number; fullTip: string }>
    }> = []

    if (unit === 'ms') {
      rawLines = [
        {
          progName: '最坏单轮耗时 HWM (ms)',
          shortName: '最坏耗时 HWM',
          color: '#8c3f39',
          shapeIdx: 3,
          pts: items.map((r, i) => ({
            xi: i,
            xLabel: `${r.program_name} · ${r.config_label}`,
            val: r.hwm_ms,
            fullTip: `#${i + 1} ${r.program_name} · ${r.config_label}: 最坏耗时=${r.hwm_ms.toFixed(2)}ms`,
          })),
        },
        {
          progName: 'P95 分位耗时 (ms)',
          shortName: 'P95 分位耗时',
          color: '#b07d3b',
          shapeIdx: 2,
          pts: items.map((r, i) => ({
            xi: i,
            xLabel: `${r.program_name} · ${r.config_label}`,
            val: r.p95_ms,
            fullTip: `#${i + 1} ${r.program_name} · ${r.config_label}: P95=${r.p95_ms.toFixed(2)}ms`,
          })),
        },
        {
          progName: '多核并发均值 Mean (ms)',
          shortName: '并发均值 Mean',
          color: '#2b4c7e',
          shapeIdx: 1,
          pts: items.map((r, i) => ({
            xi: i,
            xLabel: `${r.program_name} · ${r.config_label}`,
            val: r.mean_ms,
            fullTip: `#${i + 1} ${r.program_name} · ${r.config_label}: 并发均值=${r.mean_ms.toFixed(2)}ms`,
          })),
        },
        {
          progName: '单核隔离基线 T_solo (ms)',
          shortName: '单核基线 Solo',
          color: '#3d6b66',
          shapeIdx: 0,
          pts: items.map((r, i) => ({
            xi: i,
            xLabel: `${r.program_name} · ${r.config_label}`,
            val: r.solo_ms,
            fullTip: `#${i + 1} ${r.program_name} · ${r.config_label}: 单核基线=${r.solo_ms.toFixed(2)}ms`,
          })),
        },
      ]
    } else if (unit === '×') {
      rawLines = [
        {
          progName: '单轮最坏减速比 HWM_IF (×)',
          shortName: '最坏减速 HWM×',
          color: '#8c3f39',
          shapeIdx: 3,
          pts: items.map((r, i) => ({
            xi: i,
            xLabel: `${r.program_name} · ${r.config_label}`,
            val: r.hwm_if,
            fullTip: `#${i + 1} ${r.program_name} · ${r.config_label}: 最坏减速=${r.hwm_if.toFixed(2)}×`,
          })),
        },
        {
          progName: 'P95 分位减速比 (×)',
          shortName: 'P95 减速比×',
          color: '#b07d3b',
          shapeIdx: 2,
          pts: items.map((r, i) => ({
            xi: i,
            xLabel: `${r.program_name} · ${r.config_label}`,
            val: r.p95_if,
            fullTip: `#${i + 1} ${r.program_name} · ${r.config_label}: P95减速=${r.p95_if.toFixed(2)}×`,
          })),
        },
        {
          progName: '平均减速比 Mean IF (×)',
          shortName: '平均减速 IF×',
          color: '#2b4c7e',
          shapeIdx: 0,
          pts: items.map((r, i) => ({
            xi: i,
            xLabel: `${r.program_name} · ${r.config_label}`,
            val: r.if_trim,
            fullTip: `#${i + 1} ${r.program_name} · ${r.config_label}: 平均减速=${r.if_trim.toFixed(2)}×`,
          })),
        },
      ]
    } else {
      rawLines = [
        {
          progName: metricMeta[metricKey.value].label,
          shortName: metricMeta[metricKey.value].label.slice(0, 14),
          color: '#2b4c7e',
          shapeIdx: 0,
          pts: items.map((r, i) => ({
            xi: i,
            xLabel: `${r.program_name} · ${r.config_label}`,
            val: metricValOf(r),
            fullTip: `#${i + 1} ${r.program_name} · ${r.config_label}: ${fmtMetric(metricValOf(r))}`,
          })),
        },
      ]
    }

    const allVals = rawLines.flatMap((s) => s.pts.map((p) => p.val))
    const loY = yZeroBase.value ? 0 : unit === '×' ? Math.min(0.95, Math.min(...allVals) * 0.92) : Math.max(0, Math.min(...allVals) * 0.88)
    const hiY = Math.max(loY + 0.35, Math.max(...allVals) * 1.12)
    const xOf = (xi: number) =>
      xLabels.length <= 1 ? padL + innerW / 2 : padL + 22 + (xi / (xLabels.length - 1)) * (innerW - 44)
    const yOf = (v: number) => padT + innerH - ((v - loY) / (hiY - loY)) * innerH

    const mappedSeries = rawLines.map((s) => {
      const coords = s.pts.map((p) => ({ ...p, cx: xOf(p.xi), cy: yOf(p.val) }))
      const path = coords.map((c, i) => `${i === 0 ? 'M' : 'L'}${c.cx.toFixed(1)},${c.cy.toFixed(1)}`).join(' ')
      return { ...s, coords, path }
    })

    const yTicks = [0, 0.25, 0.5, 0.75, 1].map((r) => {
      const v = loY + r * (hiY - loY)
      return { y: yOf(v), label: fmtMetric(v) }
    })
    const xTicks = xLabels.map((lbl, idx) => ({
      x: xOf(idx),
      label: items.length > 10 ? `#${idx + 1}` : lbl.slice(0, 11),
      fullLabel: `#${idx + 1} ${items[idx].program_name} · ${items[idx].config_label}`,
      idx,
    }))

    let crosshair: null | {
      cx: number
      cy: number
      color: string
      xHeader: string
      xShort: string
      yShort: string
      xPillX: number
      yPillY: number
      boxX: number
      boxY: number
      boxW: number
      boxH: number
      points: Array<{ id: string; label: string; yFmt: string; cy: number; color: string; isPrimary: boolean }>
    } = null

    if (mcgHover.value?.chart === 'scaling_line' && xTicks.length > 0) {
      const { vx, vy } = mcgHover.value
      if (vx >= padL && vx <= W - padR) {
        let bestTick = xTicks[0]
        for (const tk of xTicks) {
          if (Math.abs(vx - tk.x) < Math.abs(vx - bestTick.x)) bestTick = tk
        }
        const rawPts = mappedSeries.map((s) => {
          const hit = s.coords[bestTick.idx]
          return {
            id: s.progName,
            label: s.shortName.slice(0, 11),
            yFmt: fmtMetric(hit.val),
            cy: hit.cy,
            color: s.color,
          }
        })
        let best = rawPts[0]
        for (const p of rawPts) {
          if (Math.abs(p.cy - vy) < Math.abs(best.cy - vy)) best = p
        }
        const points = rawPts.map((p) => ({ ...p, isPrimary: p.id === best.id }))
        const boxW = 192
        const boxH = 22 + points.length * 13.5
        const boxX = bestTick.x + 10 + boxW > W - padR ? Math.max(padL + 4, bestTick.x - boxW - 10) : bestTick.x + 10
        const boxY = Math.min(padT + innerH - boxH - 3, Math.max(padT + 3, best.cy - boxH / 2))
        crosshair = {
          cx: bestTick.x,
          cy: best.cy,
          color: best.color,
          xHeader: bestTick.fullLabel.slice(0, 24),
          xShort: `#${bestTick.idx + 1}`,
          yShort: best.yFmt,
          xPillX: Math.min(W - padR - 72, Math.max(padL, bestTick.x - 36)),
          yPillY: Math.min(padT + innerH - 14, Math.max(padT, best.cy - 7)),
          boxX,
          boxY,
          boxW,
          boxH,
          points,
        }
      }
    }

    return {
      W,
      H,
      padL,
      padR,
      padT,
      padB,
      innerW,
      innerH,
      mappedSeries,
      xTicks,
      yTicks,
      meanY: yOf(globalMeanValue.value),
      meanLabel: fmtMetric(globalMeanValue.value),
      crosshair,
    }
  }

  const progs = Array.from(new Set(data.map((r) => r.program_name))).slice(0, 6)

  let xBuckets: Array<{ key: string | number; label: string }> = []
  if (lineXMode.value === 'active_cores') {
    const cores = Array.from(new Set(data.map((r) => r.active_cores))).sort((a, b) => a - b)
    xBuckets = cores.map((c) => ({ key: c, label: `${c}C (${c}核)` }))
  } else if (lineXMode.value === 'per_core_ws_kb') {
    const wss = Array.from(new Set(data.map((r) => extractRowParams(r).perCoreWsKb)))
      .sort((a, b) => a - b)
      .slice(0, 9)
    xBuckets = wss.map((w) => ({ key: w, label: `${w}KiB` }))
  } else if (lineXMode.value === 'stride_bytes') {
    const sts = Array.from(new Set(data.map((r) => extractRowParams(r).strideBytes)))
      .sort((a, b) => a - b)
      .slice(0, 9)
    xBuckets = sts.map((st) => ({ key: st, label: st >= 1024 ? `${st / 1024}KiB` : `${st}B` }))
  } else if (lineXMode.value === 'duty_pct') {
    const dts = Array.from(new Set(data.map((r) => extractRowParams(r).dutyPct))).sort((a, b) => a - b)
    xBuckets = dts.map((d) => ({ key: d, label: `${d}%` }))
  } else if (lineXMode.value === 'access_mode') {
    const order = ['read', 'write', 'read_write', 'random']
    const present = Array.from(new Set(data.map((r) => extractRowParams(r).accessMode)))
    present.sort((a, b) => (order.indexOf(a) === -1 ? 99 : order.indexOf(a)) - (order.indexOf(b) === -1 ? 99 : order.indexOf(b)))
    xBuckets = present.map((m) => ({ key: m, label: m === 'read_write' ? 'RMW' : m.toUpperCase() }))
  } else if (lineXMode.value === 'total_ws_kb') {
    const wss = Array.from(new Set(data.map((r) => r.total_ws_kb))).sort((a, b) => a - b).slice(0, 8)
    xBuckets = wss.map((w) => ({ key: w, label: `${w}KiB` }))
  } else {
    xBuckets = ['P1(最轻)', 'P2', 'P3', 'P4', 'P5', 'P6(最重)'].map((l, i) => ({ key: i, label: l }))
  }
  let xLabels = xBuckets.map((b) => b.label)

  let minY = Infinity
  let maxY = -Infinity

  const matchBucket = (r: DataLedgerRow, key: string | number): boolean => {
    const ep = extractRowParams(r)
    if (lineXMode.value === 'active_cores') return r.active_cores === key
    if (lineXMode.value === 'per_core_ws_kb') return ep.perCoreWsKb === key
    if (lineXMode.value === 'stride_bytes') return ep.strideBytes === key
    if (lineXMode.value === 'duty_pct') return ep.dutyPct === key
    if (lineXMode.value === 'access_mode') return ep.accessMode === key
    if (lineXMode.value === 'total_ws_kb') return r.total_ws_kb === key
    return false
  }

  const series = progs.map((pn, pi) => {
    const pRows = data.filter((r) => r.program_name === pn)
    const pts: Array<{ xi: number; xLabel: string; val: number }> = []
    if (lineXMode.value !== 'rank') {
      xBuckets.forEach((bk, bi) => {
        const sub = pRows.filter((r) => matchBucket(r, bk.key))
        if (sub.length) {
          const v = sub.reduce((s, x) => s + metricValOf(x), 0) / sub.length
          pts.push({ xi: bi, xLabel: bk.label, val: v })
        }
      })
    } else {
      const sorted = [...pRows].sort((a, b) => metricValOf(a) - metricValOf(b))
      const k = Math.min(6, sorted.length)
      xLabels = Array.from({ length: k }, (_, i) => `Rank #${i + 1}`)
      for (let i = 0; i < k; i++) {
        const idx = Math.min(sorted.length - 1, Math.round((i / Math.max(1, k - 1)) * (sorted.length - 1)))
        pts.push({ xi: i, xLabel: `Rank #${i + 1}`, val: metricValOf(sorted[idx]) })
      }
    }
    pts.forEach((p) => {
      minY = Math.min(minY, p.val)
      maxY = Math.max(maxY, p.val)
    })
    return { progName: pn, shortName: pn.slice(0, 16), color: PALETTE[pi % PALETTE.length], shapeIdx: pi % 4, pts }
  })

  if (!isFinite(minY)) {
    minY = 1
    maxY = 2
  }
  const loY = yZeroBase.value ? 0 : Math.max(0, minY * 0.9)
  const hiY = Math.max(loY + 0.3, maxY * 1.1)

  const xOf = (xi: number) =>
    xLabels.length <= 1
      ? padL + innerW / 2
      : padL + 24 + (xi / (xLabels.length - 1)) * (innerW - 48)
  const yOf = (v: number) => padT + innerH - ((v - loY) / (hiY - loY)) * innerH

  const mappedSeries = series.map((s) => {
    const coords = s.pts.map((p) => ({ ...p, cx: xOf(p.xi), cy: yOf(p.val) }))
    const path = coords.map((c, i) => `${i === 0 ? 'M' : 'L'}${c.cx.toFixed(1)},${c.cy.toFixed(1)}`).join(' ')
    return { ...s, coords, path }
  })

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((r) => {
    const v = loY + r * (hiY - loY)
    return { y: yOf(v), label: fmtMetric(v) }
  })

  const xTicks = xLabels.map((lbl, idx) => ({ x: xOf(idx), label: lbl, idx }))

  let crosshair: null | {
    cx: number
    cy: number
    color: string
    xHeader: string
    xShort: string
    yShort: string
    xPillX: number
    yPillY: number
    boxX: number
    boxY: number
    boxW: number
    boxH: number
    points: Array<{ id: string; label: string; yFmt: string; cy: number; color: string; isPrimary: boolean }>
  } = null

  if (mcgHover.value?.chart === 'scaling_line' && xTicks.length > 0) {
    const { vx, vy } = mcgHover.value
    if (vx >= padL && vx <= W - padR) {
      let bestTick = xTicks[0]
      for (const tk of xTicks) {
        if (Math.abs(vx - tk.x) < Math.abs(vx - bestTick.x)) bestTick = tk
      }
      const rawPts: Array<{ id: string; label: string; yFmt: string; cy: number; color: string }> = []
      for (const s of mappedSeries.slice(0, 5)) {
        const hit = s.coords.find((c) => c.xi === bestTick.idx)
        if (hit) {
          rawPts.push({
            id: s.progName,
            label: s.shortName.slice(0, 11),
            yFmt: fmtMetric(hit.val),
            cy: hit.cy,
            color: s.color,
          })
        }
      }
      if (rawPts.length > 0) {
        let best = rawPts[0]
        for (const p of rawPts) {
          if (Math.abs(p.cy - vy) < Math.abs(best.cy - vy)) best = p
        }
        const points = rawPts.map((p) => ({ ...p, isPrimary: p.id === best.id }))
        const boxW = 172
        const boxH = 22 + points.length * 13.5
        const boxX = bestTick.x + 10 + boxW > W - padR ? Math.max(padL + 4, bestTick.x - boxW - 10) : bestTick.x + 10
        const boxY = Math.min(padT + innerH - boxH - 3, Math.max(padT + 3, best.cy - boxH / 2))
        crosshair = {
          cx: bestTick.x,
          cy: best.cy,
          color: best.color,
          xHeader: `X = ${bestTick.label}`,
          xShort: bestTick.label.slice(0, 9),
          yShort: best.yFmt,
          xPillX: Math.min(W - padR - 72, Math.max(padL, bestTick.x - 36)),
          yPillY: Math.min(padT + innerH - 14, Math.max(padT, best.cy - 7)),
          boxX,
          boxY,
          boxW,
          boxH,
          points,
        }
      }
    }
  }

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    innerH,
    mappedSeries,
    xTicks,
    yTicks,
    meanY: yOf(globalMeanValue.value),
    meanLabel: fmtMetric(globalMeanValue.value),
    crosshair,
  }
})

// ================================================================
//  3. 垂直箱线图 + 样本散点分布 (Box-and-Whisker + Jitter Strip)
// ================================================================
const boxplotStripData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null
  const buckets = new Map<string, number[]>()
  for (const r of data) {
    const gk = dimValOf(r, groupDim.value)
    const arr = buckets.get(gk) || []
    arr.push(metricValOf(r))
    buckets.set(gk, arr)
  }

  const keys = Array.from(buckets.keys()).slice(0, 9)
  const W = 720
  const H = 265
  const padL = 54
  const padR = 18
  const padT = 24
  const padB = 46
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const allVals = data.map((r) => metricValOf(r))
  const loY = yZeroBase.value ? 0 : Math.max(0, Math.min(...allVals) * 0.9)
  const hiY = Math.max(loY + 0.4, Math.max(...allVals) * 1.1)
  const yOf = (v: number) => padT + innerH - ((v - loY) / (hiY - loY)) * innerH

  const slotW = innerW / Math.max(1, keys.length)
  const boxW = Math.min(38, slotW * 0.48)

  const groups = keys.map((k, ki) => {
    const vals = (buckets.get(k) || []).slice().sort((a, b) => a - b)
    const cx = padL + ki * slotW + slotW / 2
    const minV = vals[0]
    const q1 = quantile(vals, 0.25)
    const med = quantile(vals, 0.5)
    const q3 = quantile(vals, 0.75)
    const maxV = vals[vals.length - 1]
    const meanV = vals.reduce((s, v) => s + v, 0) / vals.length
    const dots = vals.map((v, vi) => {
      const jitter = (((vi * 37 + ki * 13) % 19) / 18 - 0.5) * (boxW * 0.68)
      return { x: cx + jitter, y: yOf(v), val: v }
    })
    return {
      key: k,
      color: PALETTE[ki % PALETTE.length],
      cx,
      boxW,
      n: vals.length,
      minV,
      q1,
      med,
      q3,
      maxV,
      meanV,
      yMin: yOf(minV),
      yQ1: yOf(q1),
      yMed: yOf(med),
      yQ3: yOf(q3),
      yMax: yOf(maxV),
      yMean: yOf(meanV),
      dots,
    }
  })

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((r) => {
    const v = loY + r * (hiY - loY)
    return { y: yOf(v), label: fmtMetric(v) }
  })

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    innerH,
    groups,
    yTicks,
    meanY: yOf(globalMeanValue.value),
    meanLabel: fmtMetric(globalMeanValue.value),
  }
})

// ================================================================
//  4. 二维色阶热力图 SVG (2D Color-Scale Heatmap with Colorbar)
// ================================================================
function heatmapDimValOf(r: DataLedgerRow, ax: HeatmapAxisKey): string {
  if (ax === 'program_name') return r.program_name
  if (ax === 'dominant_channel') return channelShort[r.dominant_channel] || r.dominant_channel
  if (ax === 'active_cores') return `${r.active_cores}C (${r.active_cores}核)`
  if (ax === 'dataset_group') return r.dataset_group || '未分组'
  const ep = extractRowParams(r)
  if (ax === 'ws_tier') {
    return ep.perCoreWsKb >= 1024 ? `${(ep.perCoreWsKb / 1024).toFixed(0)}MiB` : `${ep.perCoreWsKb}KiB`
  }
  return ep.strideBytes >= 1024 ? `${ep.strideBytes / 1024}KiB步长` : `${ep.strideBytes}B步长`
}

const heatmapSvgData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null
  const rAxis = heatmapRowAxis.value
  const cAxis: HeatmapAxisKey =
    heatmapColAxis.value === rAxis
      ? rAxis === 'program_name'
        ? 'dominant_channel'
        : 'program_name'
      : heatmapColAxis.value

  const rowNames = Array.from(new Set(data.map((r) => heatmapDimValOf(r, rAxis)))).slice(0, 10)
  const colNames = Array.from(new Set(data.map((r) => heatmapDimValOf(r, cAxis)))).slice(0, 10)

  const padL = 152
  const padR = 58
  const padT = 46
  const padB = 24
  const cellW = Math.max(48, Math.min(82, Math.floor(500 / Math.max(1, colNames.length))))
  const cellH = 29
  const W = padL + colNames.length * cellW + padR
  const H = padT + rowNames.length * cellH + padB

  let minV = Infinity
  let maxV = -Infinity
  const grid: Array<Array<{ val: number | null; text: string; count: number }>> = rowNames.map((rn) =>
    colNames.map((cn) => {
      const sub = data.filter(
        (r) => heatmapDimValOf(r, rAxis) === rn && heatmapDimValOf(r, cAxis) === cn,
      )
      if (!sub.length) return { val: null, text: '—', count: 0 }
      const v =
        heatmapCellAgg.value === 'peak'
          ? Math.max(...sub.map((x) => metricValOf(x)))
          : sub.reduce((s, x) => s + metricValOf(x), 0) / sub.length
      minV = Math.min(minV, v)
      maxV = Math.max(maxV, v)
      return { val: v, text: fmtMetric(v), count: sub.length }
    }),
  )

  if (!isFinite(minV)) {
    minV = 1
    maxV = 2
  }
  const span = Math.max(0.1, maxV - minV)

  const colorOf = (v: number | null) => {
    if (v === null) return { fill: '#f3f5f8', fg: '#94a3b8' }
    const t = Math.min(1, Math.max(0, (v - minV) / span))
    // 青灰 -> 松墨绿 -> 深赭红高对比热力色阶
    const r = t < 0.5 ? Math.round(240 - (t / 0.5) * 182) : Math.round(58 + ((t - 0.5) / 0.5) * 98)
    const g = t < 0.5 ? Math.round(246 - (t / 0.5) * 138) : Math.round(108 - ((t - 0.5) / 0.5) * 52)
    const b = t < 0.5 ? Math.round(244 - (t / 0.5) * 142) : Math.round(102 - ((t - 0.5) / 0.5) * 48)
    return {
      fill: `rgb(${r},${g},${b})`,
      fg: t > 0.38 ? '#ffffff' : '#1f2937',
    }
  }

  const cells = grid.flatMap((rowArr, ri) =>
    rowArr.map((c, ci) => {
      const st = colorOf(c.val)
      return {
        key: `${ri}_${ci}`,
        rowLabel: rowNames[ri],
        colLabel: colNames[ci],
        count: c.count,
        x: padL + ci * cellW,
        y: padT + ri * cellH,
        fill: st.fill,
        fg: st.fg,
        text: c.text,
      }
    }),
  )

  const legendStops = Array.from({ length: 10 }, (_, i) => {
    const t = i / 9
    const v = minV + (1 - t) * span
    return {
      y: padT + (i / 10) * (rowNames.length * cellH),
      h: (rowNames.length * cellH) / 10 + 0.5,
      fill: colorOf(v).fill,
    }
  })

  return {
    W,
    H,
    padL,
    padT,
    cellW,
    cellH,
    rowNames: rowNames.map((n) => (n.length > 19 ? n.slice(0, 18) + '…' : n)),
    colNames: colNames.map((n) => (n.length > 10 ? n.slice(0, 9) + '…' : n)),
    cells,
    legendX: padL + colNames.length * cellW + 12,
    legendH: rowNames.length * cellH,
    legendStops,
    minLabel: fmtMetric(minV),
    maxLabel: fmtMetric(maxV),
  }
})

// ================================================================
//  5. 多通道敏感度雷达图 / 蜘蛛图 (Multi-Axis Radar / Spider Chart)
// ================================================================
const radarSvgData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null
  const axesRaw = Array.from(new Set(data.map((r) => channelShort[r.dominant_channel] || r.dominant_channel)))
  const axes = axesRaw.length >= 3 ? axesRaw.slice(0, 7) : ['Cache写', 'Memory流', 'DRAM跨行', 'TLB页表', '异构复合']
  const progs = Array.from(new Set(data.map((r) => r.program_name))).slice(0, 5)

  const W = 540
  const H = 265
  const cx = 215
  const cy = 136
  const R = 96
  const N = axes.length

  let maxVal = 1.6
  const rawSeries = progs.map((pn, pi) => {
    const vals = axes.map((ax) => {
      const sub = data.filter(
        (r) => r.program_name === pn && (channelShort[r.dominant_channel] || r.dominant_channel) === ax,
      )
      if (!sub.length) {
        const allP = data.filter((r) => r.program_name === pn)
        return allP.length ? allP.reduce((s, x) => s + metricValOf(x), 0) / allP.length : 1.0
      }
      const v = sub.reduce((s, x) => s + metricValOf(x), 0) / sub.length
      if (v > maxVal) maxVal = v
      return v
    })
    vals.forEach((v) => {
      if (v > maxVal) maxVal = v
    })
    return { progName: pn, shortName: pn.slice(0, 17), color: PALETTE[pi % PALETTE.length], vals }
  })

  const scaleMax = maxVal * 1.1
  const angleOf = (i: number) => -Math.PI / 2 + (i * 2 * Math.PI) / N
  const ptAt = (i: number, radiusRatio: number) => {
    const a = angleOf(i)
    return {
      x: cx + Math.cos(a) * R * radiusRatio,
      y: cy + Math.sin(a) * R * radiusRatio,
    }
  }

  const rings = [0.25, 0.5, 0.75, 1.0].map((rr) => ({
    ratio: rr,
    valLabel: fmtMetric(scaleMax * rr),
    points: axes.map((_, i) => {
      const p = ptAt(i, rr)
      return `${p.x.toFixed(1)},${p.y.toFixed(1)}`
    }).join(' '),
  }))

  const spokes = axes.map((lbl, i) => {
    const end = ptAt(i, 1.0)
    const lblPt = ptAt(i, 1.2)
    return { label: lbl, x2: end.x, y2: end.y, lx: lblPt.x, ly: lblPt.y }
  })

  const polygons = rawSeries.map((s) => {
    const nodes = s.vals.map((v, i) => {
      const rr = Math.min(1, Math.max(0.05, v / scaleMax))
      const p = ptAt(i, rr)
      return { x: p.x, y: p.y, val: v, axis: axes[i] }
    })
    return {
      ...s,
      points: nodes.map((n) => `${n.x.toFixed(1)},${n.y.toFixed(1)}`).join(' '),
      nodes,
    }
  })

  return { W, H, cx, cy, rings, spokes, polygons }
})

// ================================================================
//  6. 时序构成分解堆叠图 (T_solo + O_sched + ΔT_net + HWM Tail)
// ================================================================
const stackedDecompData = computed(() => {
  const data = effectiveRows.value.slice(0, 14)
  if (!data.length) return null
  const W = 720
  const rowH = 22
  const padL = 205
  const padR = 68
  const padT = 26
  const padB = 26
  const H = padT + padB + data.length * rowH
  const innerW = W - padL - padR

  const maxHwm = Math.max(1, ...data.map((r) => r.hwm_ms)) * 1.06

  const bars = data.map((r, i) => {
    const y = padT + i * rowH + 3
    const tailMs = Math.max(0, r.hwm_ms - r.solo_ms - r.overhead_ms - r.net_delay_ms)
    const tot = Math.max(0.01, r.solo_ms + r.overhead_ms + r.net_delay_ms + tailMs)
    const denom = stackedNormalized.value ? tot : maxHwm

    const wSolo = (r.solo_ms / denom) * innerW
    const wOvh = (r.overhead_ms / denom) * innerW
    const wNet = (r.net_delay_ms / denom) * innerW
    const wTail = (tailMs / denom) * innerW

    return {
      uid: r.uid,
      label: `${r.program_name.slice(0, 11)} · ${r.config_label.slice(0, 16)}`,
      y,
      h: rowH - 6,
      wSolo,
      wOvh,
      wNet,
      wTail,
      soloMs: r.solo_ms,
      ovhMs: r.overhead_ms,
      netMs: r.net_delay_ms,
      tailMs: Number(tailMs.toFixed(3)),
      hwmMs: r.hwm_ms,
      netSharePct: Number(((r.net_delay_ms / tot) * 100).toFixed(1)),
    }
  })

  const xTicks = [0, 0.25, 0.5, 0.75, 1.0].map((t) => ({
    x: padL + t * innerW,
    label: stackedNormalized.value ? `${Math.round(t * 100)}%` : `${(t * maxHwm).toFixed(1)}ms`,
  }))

  return { W, H, padL, padR, padT, padB, innerW, bars, xTicks }
})

// ================================================================
// ================================================================
//  通用二维十字准星交互状态
// ================================================================
const mcgHover = ref<{ chart: string; vx: number; vy: number } | null>(null)

function onMcgSvgMove(chart: string, ev: MouseEvent, W: number, H: number) {
  const svg = ev.currentTarget as SVGSVGElement
  const rect = svg.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  const vx = ((ev.clientX - rect.left) / rect.width) * W
  const vy = ((ev.clientY - rect.top) / rect.height) * H
  mcgHover.value = { chart, vx, vy }
}

function onMcgSvgLeave(chart: string) {
  if (mcgHover.value?.chart === chart) {
    mcgHover.value = null
  }
}

//  7. 多分组经验累积分布阶梯曲线 (Multi-Group Overlaid ECDF)
// ================================================================
const ecdfMultiData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null
  const buckets = new Map<string, number[]>()
  for (const r of data) {
    const k = dimValOf(r, groupDim.value)
    const arr = buckets.get(k) || []
    arr.push(metricValOf(r))
    buckets.set(k, arr)
  }

  const W = 540
  const H = 250
  const padL = 48
  const padR = 18
  const padT = 22
  const padB = 36
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const allV = data.map((r) => metricValOf(r))
  const loX = Math.min(...allV) * 0.94
  const hiX = Math.max(loX + 0.3, Math.max(...allV) * 1.05)
  const xOf = (v: number) => padL + ((v - loX) / (hiX - loX)) * innerW
  const yOf = (cdf: number) => padT + innerH - cdf * innerH

  const curves = Array.from(buckets.entries())
    .slice(0, 6)
    .map(([k, vals], idx) => {
      const sorted = vals.slice().sort((a, b) => a - b)
      const n = sorted.length
      const cmds: string[] = [`M${xOf(sorted[0]).toFixed(1)},${yOf(0).toFixed(1)}`]
      sorted.forEach((v, i) => {
        const cx = xOf(v).toFixed(1)
        const cy = yOf((i + 1) / n).toFixed(1)
        cmds.push(`L${cx},${cy}`)
        if (i + 1 < n) {
          cmds.push(`L${xOf(sorted[i + 1]).toFixed(1)},${cy}`)
        }
      })
      return {
        keyName: k,
        label: `${k} (n=${n})`,
        sorted,
        color: PALETTE[idx % PALETTE.length],
        path: cmds.join(' '),
      }
    })

  const xTicks = [0, 0.25, 0.5, 0.75, 1.0].map((r) => {
    const v = loX + r * (hiX - loX)
    return { x: xOf(v), label: fmtMetric(v) }
  })
  const yTicks = [0, 0.5, 0.9, 0.95, 1.0].map((q) => ({
    y: yOf(q),
    label: q === 0.95 ? 'P95' : q === 0.9 ? 'P90' : q === 0.5 ? 'P50' : `${Math.round(q * 100)}%`,
  }))

  let crosshair: null | {
    cx: number
    cy: number
    color: string
    xHeader: string
    boxX: number
    boxY: number
    boxW: number
    boxH: number
    points: Array<{ id: string; label: string; yFmt: string; cy: number; color: string; isPrimary: boolean }>
  } = null

  if (mcgHover.value?.chart === 'ecdf_multi' && curves.length > 0) {
    const { vx, vy } = mcgHover.value
    if (vx >= padL && vx <= W - padR) {
      const xVal = loX + ((vx - padL) / innerW) * (hiX - loX)
      const rawPts = curves.slice(0, 5).map((cv) => {
        let cnt = 0
        for (const v of cv.sorted) {
          if (v <= xVal) cnt++
          else break
        }
        const pct = (cnt / Math.max(1, cv.sorted.length)) * 100
        return {
          id: cv.keyName,
          label: cv.keyName.slice(0, 11),
          yFmt: `${pct.toFixed(0)}%`,
          cy: yOf(pct / 100),
          color: cv.color,
        }
      })
      let best = rawPts[0]
      for (const p of rawPts) {
        if (Math.abs(p.cy - vy) < Math.abs(best.cy - vy)) best = p
      }
      const points = rawPts.map((p) => ({ ...p, isPrimary: p.id === best.id }))
      const boxW = 166
      const boxH = 22 + points.length * 13.5
      const boxX = vx + 10 + boxW > W - padR ? Math.max(padL + 4, vx - boxW - 10) : vx + 10
      const boxY = Math.min(padT + innerH - boxH - 3, Math.max(padT + 3, best.cy - boxH / 2))
      crosshair = {
        cx: vx,
        cy: best.cy,
        color: best.color,
        xHeader: `X = ${fmtMetric(xVal)}`,
        boxX,
        boxY,
        boxW,
        boxH,
        points,
      }
    }
  }

  return { W, H, padL, padR, padT, padB, innerW, innerH, curves, xTicks, yTicks, yP50: yOf(0.5), yP95: yOf(0.95), crosshair }
})

// ================================================================
//  8. 多维气泡散点与帕累托上界前沿图 (Bubble Scatter & Pareto Frontier)
// ================================================================
const bubbleParetoData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null
  const W = 720
  const H = 265
  const padL = 54
  const padR = 22
  const padT = 24
  const padB = 38
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const xs = data.map((r) => Number(r[bubbleXKey.value] || 0))
  const ys = data.map((r) => metricValOf(r))
  const loX = Math.min(...xs) * 0.9
  const hiX = Math.max(loX + 1, Math.max(...xs) * 1.08)
  const loY = yZeroBase.value ? 0 : Math.min(...ys) * 0.9
  const hiY = Math.max(loY + 0.3, Math.max(...ys) * 1.08)

  const xOf = (v: number) => padL + ((v - loX) / (hiX - loX)) * innerW
  const yOf = (v: number) => padT + innerH - ((v - loY) / (hiY - loY)) * innerH

  const dimKeys = Array.from(new Set(data.map((r) => dimValOf(r, groupDim.value))))
  const colorByKey = new Map(dimKeys.map((k, i) => [k, PALETTE[i % PALETTE.length]]))

  const pts = data.map((r, i) => ({
    row: r,
    xv: xs[i],
    yv: ys[i],
    cx: xOf(xs[i]),
    cy: yOf(ys[i]),
    rad: Math.max(4, Math.min(11, 3.2 + r.active_cores * 1.9)),
    color: colorByKey.get(dimValOf(r, groupDim.value)) || '#1e3a8a',
  }))

  // 计算上包络帕累托前沿 (按 X 升序保留单调递增 Y 上界点)
  const sortedPts = [...pts].sort((a, b) => a.xv - b.xv || b.yv - a.yv)
  const pareto: typeof pts = []
  let bestY = -Infinity
  for (const p of sortedPts) {
    if (p.yv > bestY) {
      pareto.push(p)
      bestY = p.yv
    }
  }
  const paretoPath = pareto
    .map((p, i) => `${i === 0 ? 'M' : 'L'}${p.cx.toFixed(1)},${p.cy.toFixed(1)}`)
    .join(' ')

  const xTicks = [0, 0.25, 0.5, 0.75, 1.0].map((t) => {
    const v = loX + t * (hiX - loX)
    return { x: xOf(v), label: v >= 80 ? v.toFixed(0) : v.toFixed(2) }
  })
  const yTicks = [0, 0.25, 0.5, 0.75, 1.0].map((t) => {
    const v = loY + t * (hiY - loY)
    return { y: yOf(v), label: fmtMetric(v) }
  })

  let crosshair: null | {
    cx: number
    cy: number
    color: string
    xLabel: string
    yLabel: string
    subLabel: string
    boxX: number
    boxY: number
    boxW: number
    boxH: number
  } = null

  if (mcgHover.value?.chart === 'bubble_pareto' && pts.length > 0) {
    const { vx, vy } = mcgHover.value
    if (vx >= padL && vx <= W - padR) {
      let snapped: (typeof pts)[number] | null = null
      let bestD = 20
      for (const p of pts) {
        const d = Math.hypot(p.cx - vx, p.cy - vy)
        if (d < bestD) {
          bestD = d
          snapped = p
        }
      }
      const xVal = snapped ? snapped.xv : loX + ((vx - padL) / innerW) * (hiX - loX)
      let yVal = globalMeanValue.value
      if (snapped) {
        yVal = snapped.yv
      } else if (pareto.length > 0) {
        if (xVal <= pareto[0].xv) yVal = pareto[0].yv
        else if (xVal >= pareto[pareto.length - 1].xv) yVal = pareto[pareto.length - 1].yv
        else {
          for (let i = 0; i < pareto.length - 1; i++) {
            if (xVal >= pareto[i].xv && xVal <= pareto[i + 1].xv) {
              const dt = Math.max(1e-6, pareto[i + 1].xv - pareto[i].xv)
              yVal = pareto[i].yv + ((xVal - pareto[i].xv) / dt) * (pareto[i + 1].yv - pareto[i].yv)
              break
            }
          }
        }
      }
      const cx = xOf(xVal)
      const cy = yOf(yVal)
      const boxW = 174
      const boxH = 44
      const boxX = cx + 10 + boxW > W - padR ? Math.max(padL + 4, cx - boxW - 10) : cx + 10
      const boxY = Math.min(padT + innerH - boxH - 3, Math.max(padT + 3, cy - boxH / 2))
      crosshair = {
        cx,
        cy,
        color: snapped ? snapped.color : '#7a4b47',
        xLabel: xVal >= 80 ? xVal.toFixed(0) : xVal.toFixed(2),
        yLabel: fmtMetric(yVal),
        subLabel: snapped ? `${snapped.row.program_name.slice(0, 14)} (${snapped.row.active_cores}C)` : '帕累托上包络前沿 Y(X)',
        boxX,
        boxY,
        boxW,
        boxH,
      }
    }
  }

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    innerH,
    pts,
    paretoPath,
    xTicks,
    yTicks,
    meanY: yOf(globalMeanValue.value),
    meanLabel: fmtMetric(globalMeanValue.value),
    crosshair,
  }
})

// ================================================================
//  9. 实测数据集五维参数影响敏感度与单因子响应剖面 (Empirical Param Impact)
// ================================================================
const paramImpactData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null

  const enriched = data.map((r) => ({ row: r, p: extractRowParams(r), val: metricValOf(r) }))

  const buildFactor = (
    key: string,
    title: string,
    xCode: LineXAxisKey,
    keyFn: (e: (typeof enriched)[number]) => string | number,
    sortFn: (a: string | number, b: string | number) => number,
    fmtBucket: (k: string | number) => string,
  ) => {
    const map = new Map<string | number, number[]>()
    for (const e of enriched) {
      const k = keyFn(e)
      const arr = map.get(k) || []
      arr.push(e.val)
      map.set(k, arr)
    }
    const keys = Array.from(map.keys()).sort(sortFn).slice(0, 9)
    const buckets = keys.map((k) => {
      const vals = map.get(k) || [0]
      const meanV = vals.reduce((a, b) => a + b, 0) / vals.length
      const peakV = Math.max(...vals)
      return { k, label: fmtBucket(k), meanV, peakV, count: vals.length }
    })
    const means = buckets.map((b) => b.meanV)
    const span = means.length >= 2 ? Math.max(...means) - Math.min(...means) : 0
    const best = buckets.reduce((acc, cur) => (cur.meanV > acc.meanV ? cur : acc), buckets[0])

    // 为该参数构建迷你 SVG 响应图坐标
    const W = 480
    const H = 192
    const padL = 48
    const padR = 16
    const padT = 20
    const padB = 32
    const innerW = W - padL - padR
    const innerH = H - padT - padB
    const lo = metricMeta[metricKey.value].unit === '×' ? Math.min(1.0, ...means) * 0.96 : 0
    const hi = Math.max(lo + 0.25, ...buckets.map((b) => b.peakV * 1.08))
    const xOf = (idx: number) =>
      buckets.length <= 1 ? padL + innerW / 2 : padL + 22 + (idx / (buckets.length - 1)) * (innerW - 44)
    const yOf = (v: number) => padT + innerH - ((v - lo) / Math.max(0.05, hi - lo)) * innerH

    const pts = buckets.map((b, bi) => ({
      ...b,
      cx: xOf(bi),
      cyMean: yOf(b.meanV),
      cyPeak: yOf(b.peakV),
      isBest: best && b.k === best.k,
    }))
    const meanPath = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${p.cx.toFixed(1)},${p.cyMean.toFixed(1)}`).join(' ')
    const peakPath = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${p.cx.toFixed(1)},${p.cyPeak.toFixed(1)}`).join(' ')
    const yTicks = [0, 0.5, 1].map((r) => {
      const v = lo + r * (hi - lo)
      return { y: yOf(v), label: fmtMetric(v) }
    })

    let crosshair: null | {
      cx: number
      cy: number
      color: string
      xHeader: string
      boxX: number
      boxY: number
      boxW: number
      boxH: number
      points: Array<{ id: string; label: string; yFmt: string; cy: number; color: string; isPrimary: boolean }>
    } = null

    if (mcgHover.value?.chart === `param_${key}` && pts.length > 0) {
      const { vx, vy } = mcgHover.value
      if (vx >= padL && vx <= W - padR) {
        let bestPt = pts[0]
        for (const p of pts) {
          if (Math.abs(vx - p.cx) < Math.abs(vx - bestPt.cx)) bestPt = p
        }
        const rawPts = [
          { id: 'mean', label: '均值', yFmt: fmtMetric(bestPt.meanV), cy: bestPt.cyMean, color: '#2b4c7e' },
          { id: 'peak', label: '峰值', yFmt: fmtMetric(bestPt.peakV), cy: bestPt.cyPeak, color: '#7a4b47' },
        ]
        const best = Math.abs(rawPts[1].cy - vy) < Math.abs(rawPts[0].cy - vy) ? rawPts[1] : rawPts[0]
        const points = rawPts.map((p) => ({ ...p, isPrimary: p.id === best.id }))
        const boxW = 158
        const boxH = 50
        const boxX = bestPt.cx + 10 + boxW > W - padR ? Math.max(padL + 4, bestPt.cx - boxW - 10) : bestPt.cx + 10
        const boxY = Math.min(padT + innerH - boxH - 3, Math.max(padT + 3, best.cy - boxH / 2))
        crosshair = {
          cx: bestPt.cx,
          cy: best.cy,
          color: best.color,
          xHeader: `X = ${bestPt.label} (n=${bestPt.count})`,
          boxX,
          boxY,
          boxW,
          boxH,
          points,
        }
      }
    }

    return {
      key,
      title,
      xCode,
      bucketCount: buckets.length,
      span,
      bestLabel: best ? `${best.label} (均值 ${fmtMetric(best.meanV)} / 峰值 ${fmtMetric(best.peakV)})` : '—',
      W,
      H,
      padL,
      padR,
      padT,
      padB,
      innerW,
      innerH,
      pts,
      meanPath,
      peakPath,
      yTicks,
      crosshair,
    }
  }

  const fStride = buildFactor(
    'stride',
    '[A] 访问步长 Stride 对干扰指标影响',
    'stride_bytes',
    (e) => e.p.strideBytes,
    (a, b) => Number(a) - Number(b),
    (k) => (Number(k) >= 1024 ? `${Number(k) / 1024}KiB` : `${k}B`),
  )
  const fWs = buildFactor(
    'ws',
    '[B] 单核工作集容量 Working Set 对干扰影响',
    'per_core_ws_kb',
    (e) => e.p.perCoreWsKb,
    (a, b) => Number(a) - Number(b),
    (k) => `${k}K`,
  )
  const fDuty = buildFactor(
    'duty',
    '[C] 注入占空比 Duty (%) 对干扰影响',
    'duty_pct',
    (e) => e.p.dutyPct,
    (a, b) => Number(a) - Number(b),
    (k) => `${k}%`,
  )
  const modeOrder = ['read', 'random', 'read_write', 'write']
  const fMode = buildFactor(
    'mode',
    '[D] 访存读写模式 Access Mode 对干扰影响',
    'access_mode',
    (e) => e.p.accessMode,
    (a, b) => modeOrder.indexOf(String(a)) - modeOrder.indexOf(String(b)),
    (k) => (k === 'read_write' ? 'RMW' : String(k).toUpperCase()),
  )
  const fCores = buildFactor(
    'cores',
    '[E] 并发干扰核数 Active Cores 对干扰影响',
    'active_cores',
    (e) => e.p.activeCores,
    (a, b) => Number(a) - Number(b),
    (k) => `${k}C`,
  )

  const quantileEmp = (sorted: number[], q: number) => {
    if (!sorted.length) return 0
    if (sorted.length === 1) return sorted[0]
    const pos = (sorted.length - 1) * q
    const b = Math.floor(pos)
    const r = pos - b
    return sorted[b] + r * (sorted[Math.min(sorted.length - 1, b + 1)] - sorted[b])
  }

  const ranked = [fStride, fWs, fCores, fDuty, fMode]
    .map((f) => {
      const bMeans = f.pts.map((p) => p.meanV).sort((a, b) => a - b)
      const bPeaks = f.pts.map((p) => p.peakV)
      const minV = quantileEmp(bMeans, 0)
      const q1V = quantileEmp(bMeans, 0.25)
      const medV = quantileEmp(bMeans, 0.5)
      const q3V = quantileEmp(bMeans, 0.75)
      const maxV = bPeaks.length ? Math.max(...bPeaks) : minV
      return { ...f, minV, q1V, medV, q3V, maxV }
    })
    .sort((a, b) => b.maxV - a.maxV || b.span - a.span)

  const bpW = 740
  const bpH = 228
  const bpPadL = 166
  const bpPadR = 176
  const bpPadT = 22
  const bpPadB = 30
  const bpInnerW = bpW - bpPadL - bpPadR
  const bpInnerH = bpH - bpPadT - bpPadB
  const bpLo = metricMeta[metricKey.value].unit === '×' ? Math.min(1.0, ...ranked.map((r) => r.minV)) : 0
  const bpHi = Math.max(bpLo + 0.4, ...ranked.map((r) => r.maxV * 1.08))
  const bpXOf = (v: number) => bpPadL + ((Math.max(bpLo, Math.min(bpHi, v)) - bpLo) / Math.max(0.05, bpHi - bpLo)) * bpInnerW
  const bpSlot = bpInnerH / Math.max(1, ranked.length)

  return {
    overviewBoxplot: {
      W: bpW,
      H: bpH,
      padL: bpPadL,
      padR: bpPadR,
      padT: bpPadT,
      padB: bpPadB,
      innerW: bpInnerW,
      innerH: bpInnerH,
      baseX: bpXOf(bpLo),
      xTicks: [0, 0.25, 0.5, 0.75, 1].map((t) => {
        const v = bpLo + t * (bpHi - bpLo)
        return { x: bpXOf(v), label: fmtMetric(v) }
      }),
      rows: ranked.map((r, i) => {
        const cy = bpPadT + i * bpSlot + bpSlot / 2
        return {
          ...r,
          rank: i + 1,
          shortTitle: r.title.replace(/^\[[A-Z]\]\s*/, '').split(/\s+/)[0],
          cy,
          xMin: bpXOf(r.minV),
          xQ1: bpXOf(r.q1V),
          xMed: bpXOf(r.medV),
          xQ3: bpXOf(r.q3V),
          xMax: bpXOf(r.maxV),
          dotXs: r.pts.map((p) => bpXOf(p.meanV)),
          summaryText: `P50 ${fmtMetric(r.medV)} · 上界 ${fmtMetric(r.maxV)}`,
        }
      }),
    },
    ranked,
    allPanels: [fStride, fWs, fDuty, fCores, fMode],
    panels: [fStride, fWs, fDuty, fCores.bucketCount >= fMode.bucketCount ? fCores : fMode],
  }
})

// ================================================================
//  10. 对数互补超越概率图 (Log₁₀ CCDF / pWCET Tail Exceedance)
// ================================================================
const ccdfTailData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null
  const buckets = new Map<string, number[]>()
  for (const r of data) {
    const k = dimValOf(r, groupDim.value)
    const arr = buckets.get(k) || []
    arr.push(metricValOf(r))
    buckets.set(k, arr)
  }

  const W = 720
  const H = 272
  const padL = 62
  const padR = 24
  const padT = 24
  const padB = 38
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const allV = data.map((r) => metricValOf(r))
  const loX = Math.min(...allV) * 0.94
  const unit = metricMeta[metricKey.value].unit
  const soloMed = quantile(
    data.map((r) => r.solo_ms).sort((a, b) => a - b),
    0.5,
  )
  const thresholdX =
    unit === '×'
      ? deadlineMult.value
      : unit === '%'
        ? Math.max(5, (deadlineMult.value - 1) * 100)
        : Math.max(0.5, deadlineMult.value * Math.max(0.5, soloMed))
  const hiX = Math.max(loX + 0.3, Math.max(...allV, thresholdX) * 1.06)

  const maxN = Math.max(10, data.length)
  const pMin = Math.min(0.01, 0.45 / maxN)
  const logMin = Math.log10(pMin) // e.g. -2.0 ~ -2.4
  const logMax = 0 // 10^0 = 100%

  const xOf = (v: number) => padL + ((Math.min(hiX, Math.max(loX, v)) - loX) / Math.max(1e-6, hiX - loX)) * innerW
  const yOfProb = (p: number) => {
    const clamped = Math.min(1, Math.max(pMin, p))
    const lg = Math.log10(clamped)
    return padT + innerH - ((lg - logMin) / Math.max(1e-6, logMax - logMin)) * innerH
  }

  const exceedProbAt = (sorted: number[], xVal: number): number => {
    if (!sorted.length) return pMin
    let exceedCnt = 0
    for (let i = sorted.length - 1; i >= 0; i--) {
      if (sorted[i] > xVal) exceedCnt++
      else break
    }
    return Math.max(pMin, exceedCnt / sorted.length)
  }

  const curves = Array.from(buckets.entries())
    .slice(0, 6)
    .map(([k, vals], idx) => {
      const sorted = vals.slice().sort((a, b) => a - b)
      const n = sorted.length
      const cmds: string[] = [`M${xOf(loX).toFixed(1)},${yOfProb(1.0).toFixed(1)}`]
      sorted.forEach((v, i) => {
        const prevSurv = i === 0 ? 1.0 : Math.max(pMin, (n - i) / n)
        const nextSurv = Math.max(pMin, (n - i - 0.5) / n)
        const cx = xOf(v).toFixed(1)
        cmds.push(`L${cx},${yOfProb(prevSurv).toFixed(1)}`)
        cmds.push(`L${cx},${yOfProb(nextSurv).toFixed(1)}`)
      })
      const exCnt = sorted.filter((v) => v > thresholdX).length
      const exPct = Number(((exCnt / Math.max(1, n)) * 100).toFixed(1))
      return {
        keyName: k,
        label: `${k} (n=${n}, 超限${exPct}%)`,
        sorted,
        exCnt,
        exPct,
        color: PALETTE[idx % PALETTE.length],
        path: cmds.join(' '),
        dots: sorted.map((v, i) => ({
          cx: xOf(v),
          cy: yOfProb(Math.max(pMin, (n - i - 0.5) / n)),
          val: v,
          probPct: (((n - i - 0.5) / n) * 100).toFixed(1),
        })),
      }
    })

  const totalExceed = allV.filter((v) => v > thresholdX).length
  const totalExceedPct = Number(((totalExceed / Math.max(1, allV.length)) * 100).toFixed(1))

  const xTicks = [0, 0.25, 0.5, 0.75, 1.0].map((r) => {
    const v = loX + r * (hiX - loX)
    return { x: xOf(v), label: fmtMetric(v) }
  })

  const yProbStops = [
    { p: 1.0, label: '100% (10⁰)', major: false },
    { p: 0.5, label: '50% (P50)', major: false },
    { p: 0.1, label: '10% (P90)', major: true },
    { p: 0.05, label: '5% (P95)', major: true },
    { p: 0.01, label: '1% (P99)', major: true },
  ].filter((s) => s.p >= pMin * 0.98)

  const yTicks = yProbStops.map((s) => ({
    y: yOfProb(s.p),
    label: s.label,
    major: s.major,
  }))

  let crosshair: null | {
    cx: number
    cy: number
    color: string
    xHeader: string
    boxX: number
    boxY: number
    boxW: number
    boxH: number
    points: Array<{ id: string; label: string; yFmt: string; cy: number; color: string; isPrimary: boolean }>
  } = null

  if (mcgHover.value?.chart === 'ccdf_tail' && curves.length > 0) {
    const { vx, vy } = mcgHover.value
    if (vx >= padL && vx <= W - padR) {
      const xVal = loX + ((vx - padL) / innerW) * (hiX - loX)
      const rawPts = curves.slice(0, 5).map((cv) => {
        const rawCnt = cv.sorted.filter((v) => v > xVal).length
        const rawPct = (rawCnt / Math.max(1, cv.sorted.length)) * 100
        const plotP = exceedProbAt(cv.sorted, xVal)
        return {
          id: cv.keyName,
          label: cv.keyName.slice(0, 10),
          yFmt: `${rawPct.toFixed(1)}%`,
          cy: yOfProb(plotP),
          color: cv.color,
        }
      })
      let best = rawPts[0]
      for (const p of rawPts) {
        if (Math.abs(p.cy - vy) < Math.abs(best.cy - vy)) best = p
      }
      const points = rawPts.map((p) => ({ ...p, isPrimary: p.id === best.id }))
      const boxW = 178
      const boxH = 22 + points.length * 13.5
      const boxX = vx + 10 + boxW > W - padR ? Math.max(padL + 4, vx - boxW - 10) : vx + 10
      const boxY = Math.min(padT + innerH - boxH - 3, Math.max(padT + 3, best.cy - boxH / 2))
      crosshair = {
        cx: vx,
        cy: best.cy,
        color: best.color,
        xHeader: `P(Y > ${fmtMetric(xVal)})`,
        boxX,
        boxY,
        boxW,
        boxH,
        points,
      }
    }
  }

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    innerH,
    curves,
    xTicks,
    yTicks,
    thresholdX,
    thresholdSvgX: xOf(thresholdX),
    thresholdLabel: fmtMetric(thresholdX),
    totalExceed,
    totalExceedPct,
    crosshair,
  }
})

// ================================================================
//  11. 单核→并发→P95→最坏上界哑铃区间图 (Dumbbell Span & Deadline Margin)
// ================================================================
const dumbbellSpanData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null

  const isRatio = dumbbellScale.value === 'ratio'
  interface SpanItem {
    id: string
    label: string
    color: string
    soloV: number
    meanV: number
    p95V: number
    hwmV: number
    budgetV: number
  }

  let items: SpanItem[] = []
  if (dumbbellAgg.value === 'grouped') {
    const map = new Map<string, DataLedgerRow[]>()
    for (const r of data) {
      const k = dimValOf(r, groupDim.value)
      const arr = map.get(k) || []
      arr.push(r)
      map.set(k, arr)
    }
    items = Array.from(map.entries())
      .map(([k, list], idx) => {
        const n = list.length
        const soloMs = list.reduce((s, r) => s + r.solo_ms, 0) / n
        const meanMs = list.reduce((s, r) => s + r.mean_ms, 0) / n
        const p95Ms = list.reduce((s, r) => s + r.p95_ms, 0) / n
        const hwmMs = Math.max(...list.map((r) => r.hwm_ms))
        const meanIf = list.reduce((s, r) => s + r.if_trim, 0) / n
        const p95If = list.reduce((s, r) => s + r.p95_if, 0) / n
        const hwmIf = Math.max(...list.map((r) => r.hwm_if))
        return {
          id: `grp_${k}`,
          label: `${k} (n=${n})`,
          color: PALETTE[idx % PALETTE.length],
          soloV: isRatio ? 1.0 : soloMs,
          meanV: isRatio ? Math.max(1.0, meanIf) : Math.max(soloMs, meanMs),
          p95V: isRatio ? Math.max(meanIf, p95If) : Math.max(meanMs, p95Ms),
          hwmV: isRatio ? Math.max(p95If, hwmIf) : Math.max(p95Ms, hwmMs),
          budgetV: isRatio ? deadlineMult.value : soloMs * deadlineMult.value,
        }
      })
      .sort((a, b) => b.hwmV - a.hwmV)
      .slice(0, 12)
  } else {
    const dimKeys = Array.from(new Set(data.map((r) => dimValOf(r, groupDim.value))))
    const colorMap = new Map(dimKeys.map((k, i) => [k, PALETTE[i % PALETTE.length]]))
    items = [...data]
      .sort((a, b) => (isRatio ? b.hwm_if - a.hwm_if : b.hwm_ms - a.hwm_ms))
      .slice(0, 14)
      .map((r) => ({
        id: r.uid,
        label: `${r.program_name.slice(0, 11)} · ${r.config_label.slice(0, 15)} (${r.active_cores}C)`,
        color: colorMap.get(dimValOf(r, groupDim.value)) || '#2b4c7e',
        soloV: isRatio ? 1.0 : r.solo_ms,
        meanV: isRatio ? Math.max(1.0, r.if_trim) : Math.max(r.solo_ms, r.mean_ms),
        p95V: isRatio ? Math.max(r.if_trim, r.p95_if) : Math.max(r.mean_ms, r.p95_ms),
        hwmV: isRatio ? Math.max(r.p95_if, r.hwm_if) : Math.max(r.p95_ms, r.hwm_ms),
        budgetV: isRatio ? deadlineMult.value : r.solo_ms * deadlineMult.value,
      }))
  }

  const W = 740
  const rowH = 23
  const padL = 216
  const padR = 96
  const padT = 26
  const padB = 28
  const H = padT + padB + items.length * rowH
  const innerW = W - padL - padR

  const minV = isRatio ? 0.88 : Math.max(0, Math.min(...items.map((x) => x.soloV)) * 0.85)
  const maxV = Math.max(
    minV + 0.5,
    Math.max(...items.map((x) => Math.max(x.hwmV, isRatio ? x.budgetV : 0))) * 1.08,
  )
  const xOf = (v: number) => padL + ((Math.min(maxV, Math.max(minV, v)) - minV) / Math.max(1e-6, maxV - minV)) * innerW
  const fmtSpan = (v: number) => (isRatio ? `${v.toFixed(2)}×` : `${v.toFixed(1)}ms`)

  const rowsMapped = items.map((it, idx) => {
    const cy = padT + idx * rowH + rowH / 2
    const margin = it.budgetV - it.hwmV
    const overrun = margin < 0
    return {
      ...it,
      cy,
      xSolo: xOf(it.soloV),
      xMean: xOf(it.meanV),
      xP95: xOf(it.p95V),
      xHwm: xOf(it.hwmV),
      xBudget: xOf(it.budgetV),
      overrun,
      marginText: overrun
        ? `超 +${Math.abs(margin).toFixed(isRatio ? 2 : 1)}${isRatio ? '×' : 'ms'}`
        : `余 ${margin.toFixed(isRatio ? 2 : 1)}${isRatio ? '×' : 'ms'}`,
      tip: `${it.label}: Solo=${fmtSpan(it.soloV)} → Mean=${fmtSpan(it.meanV)} → P95=${fmtSpan(it.p95V)} → HWM=${fmtSpan(it.hwmV)} | 时限=${fmtSpan(it.budgetV)}`,
    }
  })

  const xTicks = [0, 0.25, 0.5, 0.75, 1.0].map((t) => {
    const v = minV + t * (maxV - minV)
    return { x: xOf(v), label: fmtSpan(v) }
  })

  const passCount = rowsMapped.filter((r) => !r.overrun).length

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    isRatio,
    budgetLineX: isRatio ? xOf(deadlineMult.value) : null,
    budgetLineLabel: `时限 ${deadlineMult.value.toFixed(1)}×`,
    rows: rowsMapped,
    xTicks,
    passCount,
    totalCount: rowsMapped.length,
  }
})

// ================================================================
//  12. 减速-抖动确定性四象限图 (Mean Slowdown × Tail Jitter 4-Quadrant)
// ================================================================
const jitterQuadrantData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null

  const W = 720
  const H = 278
  const padL = 56
  const padR = 22
  const padT = 26
  const padB = 38
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const yValOf = (r: DataLedgerRow) => {
    if (jitterYMode.value === 'cv_pct') return Math.max(0, r.cv_pct)
    const tailMs = Math.max(0, r.hwm_ms - r.mean_ms)
    return Number(((tailMs / Math.max(0.01, r.solo_ms)) * 100).toFixed(2))
  }

  const xs = data.map((r) => r.if_trim)
  const ys = data.map((r) => yValOf(r))

  const sortedX = [...xs].sort((a, b) => a - b)
  const sortedY = [...ys].sort((a, b) => a - b)
  const xSplit = Math.min(2.6, Math.max(1.3, quantile(sortedX, 0.5) || 1.75))
  const ySplit = Math.max(jitterYMode.value === 'cv_pct' ? 1.8 : 4.5, quantile(sortedY, 0.5) || 5.0)

  const loX = Math.min(0.95, Math.min(...xs) * 0.94)
  const hiX = Math.max(xSplit * 1.35, Math.max(...xs) * 1.08)
  const loY = 0
  const hiY = Math.max(ySplit * 1.65, Math.max(...ys) * 1.12)

  const xOf = (v: number) => padL + ((v - loX) / Math.max(0.1, hiX - loX)) * innerW
  const yOf = (v: number) => padT + innerH - ((v - loY) / Math.max(0.5, hiY - loY)) * innerH

  const dimKeys = Array.from(new Set(data.map((r) => dimValOf(r, groupDim.value))))
  const colorByKey = new Map(dimKeys.map((k, i) => [k, PALETTE[i % PALETTE.length]]))

  let q1 = 0 // 低减速·低抖动
  let q2 = 0 // 高减速·低抖动
  let q3 = 0 // 低减速·高抖动
  let q4 = 0 // 高减速·高抖动

  const pts = data.map((r, i) => {
    const xv = xs[i]
    const yv = ys[i]
    if (xv < xSplit && yv < ySplit) q1++
    else if (xv >= xSplit && yv < ySplit) q2++
    else if (xv < xSplit && yv >= ySplit) q3++
    else q4++
    return {
      row: r,
      xv,
      yv,
      cx: xOf(xv),
      cy: yOf(yv),
      rad: Math.max(4.2, Math.min(10, 3.2 + r.active_cores * 1.8)),
      color: colorByKey.get(dimValOf(r, groupDim.value)) || '#2b4c7e',
    }
  })

  const xTicks = [0, 0.25, 0.5, 0.75, 1.0].map((t) => {
    const v = loX + t * (hiX - loX)
    return { x: xOf(v), label: `${v.toFixed(2)}×` }
  })
  const yTicks = [0, 0.25, 0.5, 0.75, 1.0].map((t) => {
    const v = loY + t * (hiY - loY)
    return { y: yOf(v), label: `${v.toFixed(1)}%` }
  })

  let crosshair: null | {
    cx: number
    cy: number
    color: string
    title: string
    line1: string
    line2: string
    boxX: number
    boxY: number
    boxW: number
    boxH: number
  } = null

  if (mcgHover.value?.chart === 'jitter_quadrant' && pts.length > 0) {
    const { vx, vy } = mcgHover.value
    if (vx >= padL && vx <= W - padR && vy >= padT && vy <= padT + innerH) {
      let snapped = pts[0]
      let bestD = Infinity
      for (const p of pts) {
        const d = Math.hypot(p.cx - vx, p.cy - vy)
        if (d < bestD) {
          bestD = d
          snapped = p
        }
      }
      const boxW = 192
      const boxH = 48
      const boxX = snapped.cx + 10 + boxW > W - padR ? Math.max(padL + 4, snapped.cx - boxW - 10) : snapped.cx + 10
      const boxY = Math.min(padT + innerH - boxH - 3, Math.max(padT + 3, snapped.cy - boxH / 2))
      const qName =
        snapped.xv < xSplit && snapped.yv < ySplit
          ? 'Ⅰ 高确定性理想区'
          : snapped.xv >= xSplit && snapped.yv < ySplit
            ? 'Ⅱ 稳态慢速可预算区'
            : snapped.xv < xSplit && snapped.yv >= ySplit
              ? 'Ⅲ 偶发长尾毛刺区'
              : 'Ⅳ 失控争用禁区'
      crosshair = {
        cx: snapped.cx,
        cy: snapped.cy,
        color: snapped.color,
        title: `${snapped.row.program_name.slice(0, 13)} · ${snapped.row.active_cores}C`,
        line1: `平均减速 = ${snapped.xv.toFixed(2)}× | 尾抖 = ${snapped.yv.toFixed(1)}%`,
        line2: qName,
        boxX,
        boxY,
        boxW,
        boxH,
      }
    }
  }

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    innerH,
    xSplit,
    ySplit,
    sx: xOf(xSplit),
    sy: yOf(ySplit),
    qCounts: { q1, q2, q3, q4 },
    pts,
    xTicks,
    yTicks,
    yAxisName: jitterYMode.value === 'cv_pct' ? '耗时变异系数 CV%' : '尾部突刺膨胀 (HWM-Mean)/Solo%',
    crosshair,
  }
})

// ================================================================
//  13. 时限达标率曲线与周期任务 CPU 利用率膨胀图 (Schedulability & Utilization)
// ================================================================
const schedHeadroomData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null

  const W = 720
  const H = 272
  const padL = 56
  const padR = 26
  const padT = 26
  const padB = 38
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  // 子模式 A: 时限容忍倍率 α ∈ [1.0, maxAlpha] 达标率扫描曲线
  const maxHwmAll = Math.max(2.2, ...data.map((r) => r.hwm_if))
  const minAlpha = 1.0
  const maxAlpha = Math.max(3.5, Math.min(6.0, Math.ceil(maxHwmAll * 1.08 * 2) / 2))
  const steps = 32
  const alphas = Array.from({ length: steps + 1 }, (_, i) => minAlpha + (i / steps) * (maxAlpha - minAlpha))

  const xOfA = (a: number) => padL + ((a - minAlpha) / Math.max(0.1, maxAlpha - minAlpha)) * innerW
  const yOfPct = (pct: number) => padT + innerH - (Math.min(100, Math.max(0, pct)) / 100) * innerH

  const hwmKnots = alphas.map((a) => ({
    a,
    pct: (data.filter((r) => r.hwm_if <= a).length / data.length) * 100,
  }))
  const meanKnots = alphas.map((a) => ({
    a,
    pct: (data.filter((r) => r.if_trim <= a).length / data.length) * 100,
  }))

  const hwmPath = hwmKnots.map((k, i) => `${i === 0 ? 'M' : 'L'}${xOfA(k.a).toFixed(1)},${yOfPct(k.pct).toFixed(1)}`).join(' ')
  const meanPath = meanKnots.map((k, i) => `${i === 0 ? 'M' : 'L'}${xOfA(k.a).toFixed(1)},${yOfPct(k.pct).toFixed(1)}`).join(' ')
  const blindBandPolygon = [
    ...meanKnots.map((k) => `${xOfA(k.a).toFixed(1)},${yOfPct(k.pct).toFixed(1)}`),
    ...[...hwmKnots].reverse().map((k) => `${xOfA(k.a).toFixed(1)},${yOfPct(k.pct).toFixed(1)}`),
  ].join(' ')

  const sortedHwms = data.map((r) => r.hwm_if).sort((a, b) => a - b)
  const alpha95 = Number(quantile(sortedHwms, 0.95).toFixed(2))
  const alpha100 = Number(sortedHwms[sortedHwms.length - 1].toFixed(2))

  // 分组子曲线
  const grpMap = new Map<string, DataLedgerRow[]>()
  for (const r of data) {
    const k = dimValOf(r, groupDim.value)
    const arr = grpMap.get(k) || []
    arr.push(r)
    grpMap.set(k, arr)
  }
  const groupCurves = Array.from(grpMap.entries())
    .slice(0, 5)
    .map(([k, list], idx) => ({
      key: k,
      color: PALETTE[idx % PALETTE.length],
      path: alphas
        .map((a, i) => {
          const pct = (list.filter((r) => r.hwm_if <= a).length / list.length) * 100
          return `${i === 0 ? 'M' : 'L'}${xOfA(a).toFixed(1)},${yOfPct(pct).toFixed(1)}`
        })
        .join(' '),
    }))

  const passXTicks = [0, 0.25, 0.5, 0.75, 1.0].map((t) => {
    const a = minAlpha + t * (maxAlpha - minAlpha)
    return { x: xOfA(a), label: `${a.toFixed(2)}×` }
  })
  const passYTicks = [0, 25, 50, 75, 95, 100].map((p) => ({
    y: yOfPct(p),
    label: `${p}%`,
    major: p === 95 || p === 100,
  }))

  let passCrosshair: null | {
    cx: number
    alphaFmt: string
    hwmPctFmt: string
    meanPctFmt: string
    gapPctFmt: string
    boxX: number
    boxY: number
  } = null

  if (mcgHover.value?.chart === 'sched_pass') {
    const { vx } = mcgHover.value
    if (vx >= padL && vx <= W - padR) {
      const a = minAlpha + ((vx - padL) / innerW) * (maxAlpha - minAlpha)
      const hp = (data.filter((r) => r.hwm_if <= a).length / data.length) * 100
      const mp = (data.filter((r) => r.if_trim <= a).length / data.length) * 100
      const boxW = 190
      const boxX = vx + 12 + boxW > W - padR ? Math.max(padL + 4, vx - boxW - 12) : vx + 12
      passCrosshair = {
        cx: vx,
        alphaFmt: `${a.toFixed(2)}× T_solo`,
        hwmPctFmt: `${hp.toFixed(1)}%`,
        meanPctFmt: `${mp.toFixed(1)}%`,
        gapPctFmt: `${Math.max(0, mp - hp).toFixed(1)}%`,
        boxX,
        boxY: padT + 14,
      }
    }
  }

  // 子模式 B: 周期实时任务 CPU 利用率膨胀图 (RM 69.3% & EDF 100% 边界)
  const uBase = baseUtilPct.value
  const utilGroups = Array.from(grpMap.entries())
    .slice(0, 8)
    .map(([k, list]) => {
      const meanIf = list.reduce((s, r) => s + r.if_trim, 0) / list.length
      const maxHwm = Math.max(...list.map((r) => r.hwm_if))
      const uSteady = Math.max(uBase, meanIf * uBase)
      const uWcet = Math.max(uSteady, maxHwm * uBase)
      return {
        key: k,
        count: list.length,
        uBase,
        uSteadyDelta: Number((uSteady - uBase).toFixed(1)),
        uTailDelta: Number((uWcet - uSteady).toFixed(1)),
        uWcet: Number(uWcet.toFixed(1)),
        status: uWcet <= 69.3 ? 'RM安全' : uWcet <= 100 ? 'EDF可调' : '超载失步',
      }
    })
    .sort((a, b) => b.uWcet - a.uWcet)

  const uPadL = 136
  const uPadR = 112
  const uInnerW = W - uPadL - uPadR
  const uMaxAxis = Math.max(118, ...utilGroups.map((g) => g.uWcet * 1.1))
  const xOfU = (u: number) => uPadL + (Math.min(uMaxAxis, Math.max(0, u)) / uMaxAxis) * uInnerW
  const uRowH = Math.min(28, Math.max(20, Math.floor(innerH / Math.max(1, utilGroups.length))))
  const utilH = padT + padB + utilGroups.length * uRowH

  const utilBars = utilGroups.map((g, idx) => {
    const y = padT + idx * uRowH + 3
    return {
      ...g,
      y,
      h: uRowH - 6,
      wBase: xOfU(g.uBase) - uPadL,
      wSteady: xOfU(g.uBase + g.uSteadyDelta) - xOfU(g.uBase),
      wTail: xOfU(g.uWcet) - xOfU(g.uBase + g.uSteadyDelta),
    }
  })

  const utilXTicks = [0, 30, 69.3, 100, Math.round(uMaxAxis)]
    .filter((v, i, arr) => v <= uMaxAxis && arr.indexOf(v) === i)
    .map((v) => ({ x: xOfU(v), label: `${v}%` }))

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    innerH,
    hwmPath,
    meanPath,
    blindBandPolygon,
    groupCurves,
    alpha95,
    alpha100,
    xAlpha95: xOfA(Math.min(maxAlpha, alpha95)),
    xAlpha100: xOfA(Math.min(maxAlpha, alpha100)),
    passXTicks,
    passYTicks,
    passCrosshair,
    utilChart: {
      W,
      H: utilH,
      padL: uPadL,
      padR: uPadR,
      padT,
      padB,
      innerW: uInnerW,
      rmX: xOfU(69.3),
      edfX: xOfU(100),
      bars: utilBars,
      xTicks: utilXTicks,
    },
  }
})

// ================================================================
//  14. 云雨小提琴密度图 (Raincloud Plot: Half-Violin KDE + Box + Raindrops)
// ================================================================
const violinRaincloudData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null
  const buckets = new Map<string, number[]>()
  for (const r of data) {
    const gk = dimValOf(r, groupDim.value)
    const arr = buckets.get(gk) || []
    arr.push(metricValOf(r))
    buckets.set(gk, arr)
  }

  const keys = Array.from(buckets.keys()).slice(0, 8)
  const laneH = 40
  const W = 730
  const padL = 136
  const padR = 92
  const padT = 24
  const padB = 30
  const H = padT + padB + keys.length * laneH
  const innerW = W - padL - padR

  const allVals = data.map((r) => metricValOf(r))
  const loX = yZeroBase.value ? 0 : Math.max(0, Math.min(...allVals) * 0.9)
  const hiX = Math.max(loX + 0.35, Math.max(...allVals) * 1.08)
  const spanX = Math.max(0.2, hiX - loX)
  const xOf = (v: number) => padL + ((Math.min(hiX, Math.max(loX, v)) - loX) / spanX) * innerW

  const kdeSteps = 32
  const gridXs = Array.from({ length: kdeSteps + 1 }, (_, i) => loX + (i / kdeSteps) * spanX)

  const lanes = keys.map((k, ki) => {
    const vals = (buckets.get(k) || []).slice().sort((a, b) => a - b)
    const n = vals.length
    const baseY = padT + ki * laneH + 22
    const minV = vals[0]
    const q1 = quantile(vals, 0.25)
    const med = quantile(vals, 0.5)
    const q3 = quantile(vals, 0.75)
    const maxV = vals[n - 1]
    const meanV = vals.reduce((s, v) => s + v, 0) / n
    const variance = vals.reduce((s, v) => s + (v - meanV) ** 2, 0) / Math.max(1, n)
    const std = Math.max(spanX * 0.035, Math.sqrt(variance))
    const bw = Math.max(spanX * 0.04, 1.06 * std * Math.pow(Math.max(2, n), -0.2))

    const densities = gridXs.map((gx) => {
      let sum = 0
      for (const v of vals) {
        const u = (gx - v) / bw
        sum += Math.exp(-0.5 * u * u)
      }
      return sum / (n * bw)
    })
    const peakD = Math.max(1e-9, ...densities)
    const maxCloudH = 16.5

    const cloudTopPts = gridXs.map((gx, gi) => {
      const h = (densities[gi] / peakD) * maxCloudH
      return `${xOf(gx).toFixed(1)},${(baseY - 2 - h).toFixed(1)}`
    })
    const cloudPolygon = [
      `${xOf(gridXs[0]).toFixed(1)},${(baseY - 2).toFixed(1)}`,
      ...cloudTopPts,
      `${xOf(gridXs[gridXs.length - 1]).toFixed(1)},${(baseY - 2).toFixed(1)}`,
    ].join(' ')
    const cloudStroke = `M${cloudTopPts.join(' L')}`

    const drops = vals.map((v, vi) => {
      const jy = ((vi * 29 + ki * 11) % 11) * 0.72
      return { cx: xOf(v), cy: baseY + 9 + jy, val: v }
    })

    return {
      key: k,
      color: PALETTE[ki % PALETTE.length],
      n,
      baseY,
      minV,
      q1,
      med,
      q3,
      maxV,
      meanV,
      xMin: xOf(minV),
      xQ1: xOf(q1),
      xMed: xOf(med),
      xQ3: xOf(q3),
      xMax: xOf(maxV),
      cloudPolygon,
      cloudStroke,
      drops,
      summary: `P50 ${fmtMetric(med)} · Max ${fmtMetric(maxV)}`,
    }
  })

  const xTicks = [0, 0.25, 0.5, 0.75, 1.0].map((t) => {
    const v = loX + t * spanX
    return { x: xOf(v), label: fmtMetric(v) }
  })

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    lanes,
    xTicks,
    meanX: xOf(globalMeanValue.value),
    meanLabel: fmtMetric(globalMeanValue.value),
  }
})

// ================================================================
//  15. Top 致慢实验棒棒糖排序图 (Sorted Lollipop & Baseline Deviation)
// ================================================================
const lollipopRankData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null

  const sorted = [...data].sort((a, b) =>
    lollipopOrder.value === 'worst' ? metricValOf(b) - metricValOf(a) : metricValOf(a) - metricValOf(b),
  )
  const items = sorted.slice(0, 15)

  const W = 740
  const rowH = 22
  const padL = 228
  const padR = 82
  const padT = 24
  const padB = 28
  const H = padT + padB + items.length * rowH
  const innerW = W - padL - padR

  const dimKeys = Array.from(new Set(data.map((r) => dimValOf(r, groupDim.value))))
  const colorMap = new Map(dimKeys.map((k, i) => [k, PALETTE[i % PALETTE.length]]))

  const unit = metricMeta[metricKey.value].unit
  const vals = items.map((r) => metricValOf(r))
  const companionPeaks = items.map((r) =>
    metricKey.value === 'if_trim' ? r.hwm_if : metricKey.value === 'mean_ms' ? r.hwm_ms : metricValOf(r),
  )
  const baseVal = unit === '×' && !yZeroBase.value ? Math.min(1.0, Math.min(...vals) * 0.94) : 0
  const maxVal = Math.max(baseVal + 0.4, Math.max(...vals, ...companionPeaks) * 1.09)

  const xOf = (v: number) => padL + ((Math.min(maxVal, Math.max(baseVal, v)) - baseVal) / Math.max(1e-6, maxVal - baseVal)) * innerW

  const rows = items.map((r, idx) => {
    const v = metricValOf(r)
    const pk = companionPeaks[idx]
    const cy = padT + idx * rowH + rowH / 2
    const grp = dimValOf(r, groupDim.value)
    return {
      uid: r.uid,
      rank: idx + 1,
      label: `#${idx + 1} ${r.program_name.slice(0, 11)} · ${r.config_label.slice(0, 14)}`,
      color: colorMap.get(grp) || '#2b4c7e',
      cy,
      val: v,
      peakVal: pk,
      xBase: xOf(unit === '×' ? 1.0 : baseVal),
      xVal: xOf(v),
      xPeak: xOf(pk),
      hasCompanionPeak: pk > v + 0.01,
      valText: fmtMetric(v),
      tip: `${r.program_name} × ${r.config_label} (${r.active_cores}C): 当前指标=${fmtMetric(v)} | HWM=${r.hwm_if.toFixed(2)}× (${r.hwm_ms.toFixed(2)}ms)`,
    }
  })

  const xTicks = [0, 0.25, 0.5, 0.75, 1.0].map((t) => {
    const v = baseVal + t * (maxVal - baseVal)
    return { x: xOf(v), label: fmtMetric(v) }
  })

  return { W, H, padL, padR, padT, padB, innerW, rows, xTicks, baseLineX: xOf(unit === '×' ? 1.0 : baseVal) }
})

// ================================================================
//  16. 双因子参数交互响应热力面 (2-Factor Parameter Coupling Surface)
// ================================================================
const contourSurfaceData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null

  const factorMeta: Record<
    ContourFactorKey,
    {
      name: string
      getKey: (p: ExtractedRowParams) => string | number
      sortFn: (a: string | number, b: string | number) => number
      fmt: (k: string | number) => string
    }
  > = {
    stride: {
      name: '访问步长 Stride',
      getKey: (p) => p.strideBytes,
      sortFn: (a, b) => Number(a) - Number(b),
      fmt: (k) => (Number(k) >= 1024 ? `${Number(k) / 1024}KiB` : `${k}B`),
    },
    ws: {
      name: '单核工作集 WS',
      getKey: (p) => p.perCoreWsKb,
      sortFn: (a, b) => Number(a) - Number(b),
      fmt: (k) => (Number(k) >= 1024 ? `${(Number(k) / 1024).toFixed(Number(k) % 1024 === 0 ? 0 : 1)}MiB` : `${k}KiB`),
    },
    cores: {
      name: '并发干扰核数',
      getKey: (p) => p.activeCores,
      sortFn: (a, b) => Number(a) - Number(b),
      fmt: (k) => `${k}C (${k}核)`,
    },
    duty: {
      name: '注入占空比 Duty',
      getKey: (p) => p.dutyPct,
      sortFn: (a, b) => Number(a) - Number(b),
      fmt: (k) => `${k}%`,
    },
    mode: {
      name: '访存读写模式',
      getKey: (p) => p.accessMode,
      sortFn: (a, b) => ['read', 'random', 'read_write', 'write'].indexOf(String(a)) - ['read', 'random', 'read_write', 'write'].indexOf(String(b)),
      fmt: (k) => (k === 'read_write' ? 'RMW' : String(k).toUpperCase()),
    },
  }

  const xKey = contourXFactor.value
  const yKey: ContourFactorKey =
    contourYFactor.value === xKey ? (xKey === 'ws' ? 'stride' : 'ws') : contourYFactor.value

  const fx = factorMeta[xKey]
  const fy = factorMeta[yKey]

  const enriched = data.map((r) => ({ row: r, p: extractRowParams(r), v: metricValOf(r) }))
  const xVals = Array.from(new Set(enriched.map((e) => fx.getKey(e.p)))).sort(fx.sortFn).slice(0, 9)
  // Y 轴从上到下按高值到低值排布，符合笛卡尔平面第一象限习惯
  const yVals = Array.from(new Set(enriched.map((e) => fy.getKey(e.p)))).sort(fy.sortFn).slice(0, 8).reverse()

  const padL = 112
  const padR = 64
  const padT = 36
  const padB = 42
  const cellW = Math.max(54, Math.min(86, Math.floor(510 / Math.max(1, xVals.length))))
  const cellH = 32
  const W = padL + xVals.length * cellW + padR
  const H = padT + yVals.length * cellH + padB

  let minV = Infinity
  let maxV = -Infinity
  let bestCellKey = ''

  const rawCells = yVals.flatMap((yv, yi) =>
    xVals.map((xv, xi) => {
      const sub = enriched.filter((e) => fx.getKey(e.p) === xv && fy.getKey(e.p) === yv)
      if (!sub.length) {
        return {
          key: `${yi}_${xi}`,
          yi,
          xi,
          xLabel: fx.fmt(xv),
          yLabel: fy.fmt(yv),
          val: null as number | null,
          count: 0,
        }
      }
      const val =
        contourAgg.value === 'peak'
          ? Math.max(...sub.map((s) => s.v))
          : sub.reduce((acc, s) => acc + s.v, 0) / sub.length
      if (val < minV) minV = val
      if (val > maxV) {
        maxV = val
        bestCellKey = `${yi}_${xi}`
      }
      return {
        key: `${yi}_${xi}`,
        yi,
        xi,
        xLabel: fx.fmt(xv),
        yLabel: fy.fmt(yv),
        val,
        count: sub.length,
      }
    }),
  )

  if (!isFinite(minV)) {
    minV = 1
    maxV = 2
  }
  const span = Math.max(0.1, maxV - minV)

  const colorOf = (v: number | null) => {
    if (v === null) return { fill: '#f4f6f9', fg: '#94a3b8' }
    const t = Math.min(1, Math.max(0, (v - minV) / span))
    // 青灰白 -> 墨绿石板 -> 深赭红高危极值色阶
    const r = t < 0.55 ? Math.round(238 - (t / 0.55) * 176) : Math.round(62 + ((t - 0.55) / 0.45) * 86)
    const g = t < 0.55 ? Math.round(245 - (t / 0.55) * 138) : Math.round(107 - ((t - 0.55) / 0.45) * 48)
    const b = t < 0.55 ? Math.round(242 - (t / 0.55) * 140) : Math.round(102 - ((t - 0.55) / 0.45) * 46)
    return {
      fill: `rgb(${r},${g},${b})`,
      fg: t > 0.42 ? '#ffffff' : '#1e293b',
    }
  }

  const cells = rawCells.map((c) => {
    const st = colorOf(c.val)
    const isBest = c.key === bestCellKey && c.val !== null
    return {
      ...c,
      x: padL + c.xi * cellW,
      y: padT + c.yi * cellH,
      fill: st.fill,
      fg: st.fg,
      isBest,
      text: c.val === null ? '·' : `${isBest ? '★' : ''}${fmtMetric(c.val)}`,
      subText: c.val === null ? '' : `n=${c.count}`,
    }
  })

  const legendH = yVals.length * cellH
  const legendStops = Array.from({ length: 10 }, (_, i) => {
    const t = i / 9
    const v = minV + (1 - t) * span
    return {
      y: padT + (i / 10) * legendH,
      h: legendH / 10 + 0.5,
      fill: colorOf(v).fill,
    }
  })

  return {
    W,
    H,
    padL,
    padT,
    padB,
    cellW,
    cellH,
    xAxisName: fx.name,
    yAxisName: fy.name,
    xLabels: xVals.map((v) => fx.fmt(v)),
    yLabels: yVals.map((v) => fy.fmt(v)),
    cells,
    legendX: padL + xVals.length * cellW + 14,
    legendH,
    legendStops,
    minLabel: fmtMetric(minV),
    maxLabel: fmtMetric(maxV),
  }
})

// ================================================================
//  17. 多维参数→时序响应平行坐标图 (7-Axis Parallel Coordinates Plot)
// ================================================================
const parallelCoordsData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null

  const W = 740
  const H = 282
  const padL = 48
  const padR = 48
  const padT = 34
  const padB = 30
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const enriched = data.map((r) => {
    const p = extractRowParams(r)
    return {
      row: r,
      cores: p.activeCores,
      wsLog: Math.log2(Math.max(4, p.perCoreWsKb)),
      wsRaw: p.perCoreWsKb,
      strideLog: Math.log2(Math.max(1, p.strideBytes)),
      strideRaw: p.strideBytes,
      duty: p.dutyPct,
      meanIf: r.if_trim,
      hwmIf: r.hwm_if,
      cvPct: r.cv_pct,
    }
  })

  interface AxisSpec {
    key: string
    title: string
    getVal: (e: (typeof enriched)[number]) => number
    fmt: (v: number) => string
  }

  const axesSpec: AxisSpec[] = [
    { key: 'cores', title: '并发核数', getVal: (e) => e.cores, fmt: (v) => `${Math.round(v)}C` },
    {
      key: 'ws',
      title: '单核工作集',
      getVal: (e) => e.wsLog,
      fmt: (v) => {
        const kb = Math.round(Math.pow(2, v))
        return kb >= 1024 ? `${(kb / 1024).toFixed(0)}M` : `${kb}K`
      },
    },
    {
      key: 'stride',
      title: '访问步长',
      getVal: (e) => e.strideLog,
      fmt: (v) => {
        const b = Math.round(Math.pow(2, v))
        return b >= 1024 ? `${Math.round(b / 1024)}K` : `${b}B`
      },
    },
    { key: 'duty', title: '占空比', getVal: (e) => e.duty, fmt: (v) => `${Math.round(v)}%` },
    { key: 'meanIf', title: '平均减速', getVal: (e) => e.meanIf, fmt: (v) => `${v.toFixed(2)}×` },
    { key: 'hwmIf', title: '最坏上界', getVal: (e) => e.hwmIf, fmt: (v) => `${v.toFixed(2)}×` },
    { key: 'cv', title: '抖动 CV%', getVal: (e) => e.cvPct, fmt: (v) => `${v.toFixed(1)}%` },
  ]

  const axes = axesSpec.map((ax, ai) => {
    const vals = enriched.map((e) => ax.getVal(e))
    const lo = Math.min(...vals)
    const hi = Math.max(...vals)
    const x = padL + (ai / (axesSpec.length - 1)) * innerW
    const yOf = (v: number) => {
      if (Math.abs(hi - lo) < 1e-6) return padT + innerH * 0.5
      return padT + innerH - ((v - lo) / (hi - lo)) * innerH
    }
    return {
      ...ax,
      x,
      lo,
      hi,
      mid: (lo + hi) / 2,
      topLabel: ax.fmt(hi),
      midLabel: ax.fmt((lo + hi) / 2),
      botLabel: ax.fmt(lo),
      yOf,
    }
  })

  const sortedHwm = enriched.map((e) => e.hwmIf).sort((a, b) => a - b)
  const q75Hwm = quantile(sortedHwm, 0.75)

  const dimKeys = Array.from(new Set(data.map((r) => dimValOf(r, groupDim.value))))
  const colorMap = new Map(dimKeys.map((k, i) => [k, PALETTE[i % PALETTE.length]]))

  const lines = enriched
    .map((e) => {
      const isHighlighted =
        parCoordFocus.value === 'all'
          ? true
          : parCoordFocus.value === 'hwm2x'
            ? e.hwmIf >= 2.0
            : e.hwmIf >= q75Hwm
      const coords = axes.map((ax) => ({ x: ax.x, y: ax.yOf(ax.getVal(e)) }))
      const path = coords.map((c, ci) => `${ci === 0 ? 'M' : 'L'}${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(' ')
      const grp = dimValOf(e.row, groupDim.value)
      return {
        uid: e.row.uid,
        isHighlighted,
        hwmIf: e.hwmIf,
        color: colorMap.get(grp) || '#2b4c7e',
        path,
        tip: `${e.row.program_name} × ${e.row.config_label} (${e.cores}C, WS=${e.wsRaw}KiB, Stride=${e.strideRaw}B, Duty=${e.duty}%): Mean=${e.meanIf.toFixed(2)}× → HWM=${e.hwmIf.toFixed(2)}× (CV=${e.cvPct.toFixed(2)}%)`,
      }
    })
    // 先画淡化背景轨迹，再画高亮最坏轨迹，确保顶层清晰不被遮挡
    .sort((a, b) => Number(a.isHighlighted) - Number(b.isHighlighted) || a.hwmIf - b.hwmIf)

  const highlightedCount = lines.filter((l) => l.isHighlighted).length

  return { W, H, padL, padR, padT, padB, innerW, innerH, axes, lines, highlightedCount, totalCount: lines.length }
})

// ================================================================
//  18. 饼图 / 环形构成占比图 (Pie & Donut Composition Chart)
// ================================================================
const pieDonutData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null

  interface RawSlice {
    key: string
    label: string
    value: number
    valFmt: string
    color?: string
  }
  let rawSlices: RawSlice[] = []
  let centerTitle = ''
  let centerValue = ''

  if (pieMode.value === 'channel_delay') {
    const map = new Map<string, number>()
    for (const r of data) {
      const k = channelShort[r.dominant_channel] || r.dominant_channel
      map.set(k, (map.get(k) || 0) + Math.max(0.02, r.net_delay_ms))
    }
    const tot = Array.from(map.values()).reduce((s, v) => s + v, 0)
    rawSlices = Array.from(map.entries())
      .sort((a, b) => b[1] - a[1])
      .map(([k, v], i) => ({
        key: k,
        label: k,
        value: v,
        valFmt: `${v.toFixed(1)} ms`,
        color: PALETTE[i % PALETTE.length],
      }))
    centerTitle = '总净争用延迟'
    centerValue = `${tot.toFixed(1)} ms`
  } else if (pieMode.value === 'channel_count') {
    const map = new Map<string, number>()
    for (const r of data) {
      const k = dimValOf(r, groupDim.value)
      map.set(k, (map.get(k) || 0) + 1)
    }
    rawSlices = Array.from(map.entries())
      .sort((a, b) => b[1] - a[1])
      .map(([k, v], i) => ({
        key: k,
        label: k,
        value: v,
        valFmt: `${v} 条`,
        color: PALETTE[i % PALETTE.length],
      }))
    centerTitle = '图示实验样本'
    centerValue = `${data.length} 条`
  } else if (pieMode.value === 'severity_band') {
    const bands = [
      { key: 'mild', label: '轻度干扰 (<1.4×)', cnt: 0, color: '#3d6b66' },
      { key: 'mid', label: '中度争用 (1.4~2.2×)', cnt: 0, color: '#2b4c7e' },
      { key: 'high', label: '高压减速 (2.2~3.2×)', cnt: 0, color: '#b07d3b' },
      { key: 'extreme', label: '极端恶化 (≥3.2×)', cnt: 0, color: '#8c3f39' },
    ]
    for (const r of data) {
      const v = r.hwm_if
      if (v < 1.4) bands[0].cnt++
      else if (v < 2.2) bands[1].cnt++
      else if (v < 3.2) bands[2].cnt++
      else bands[3].cnt++
    }
    rawSlices = bands
      .filter((b) => b.cnt > 0)
      .map((b) => ({
        key: b.key,
        label: b.label,
        value: b.cnt,
        valFmt: `${b.cnt} 条`,
        color: b.color,
      }))
    centerTitle = '最坏减速分级'
    centerValue = `${data.length} 条`
  } else if (pieMode.value === 'program_share') {
    const map = new Map<string, number>()
    for (const r of data) {
      const k = r.program_name.slice(0, 15)
      map.set(k, (map.get(k) || 0) + Math.max(0.05, r.hwm_if - 1.0))
    }
    rawSlices = Array.from(map.entries())
      .sort((a, b) => b[1] - a[1])
      .slice(0, 7)
      .map(([k, v], i) => ({
        key: k,
        label: k,
        value: v,
        valFmt: `累计+${v.toFixed(2)}×`,
        color: PALETTE[i % PALETTE.length],
      }))
    centerTitle = '受测程序分布'
    centerValue = `${rawSlices.length} 类`
  } else {
    // 物理四段总耗时构成占比 (T_solo / O_sync / ΔT_steady / ΔT_tail)
    let sumSolo = 0
    let sumOvh = 0
    let sumSteady = 0
    let sumTail = 0
    for (const r of data) {
      sumSolo += Math.max(0.01, r.solo_ms)
      sumOvh += Math.max(0, r.overhead_ms)
      sumSteady += Math.max(0, r.net_delay_ms)
      sumTail += Math.max(0, r.hwm_ms - r.solo_ms - r.overhead_ms - r.net_delay_ms)
    }
    const stages = [
      { key: 'solo', label: '单核有效计算 T_solo', value: sumSolo, color: '#3d6b66' },
      { key: 'steady', label: '稳态共享争用 ΔT_net', value: sumSteady, color: '#2b4c7e' },
      { key: 'tail', label: '长尾突发抖动 ΔT_tail', value: sumTail, color: '#8c3f39' },
      { key: 'ovh', label: '线程同步开销 O_sync', value: sumOvh, color: '#7b8794' },
    ]
    const totMs = sumSolo + sumOvh + sumSteady + sumTail
    rawSlices = stages
      .filter((s) => s.value > 0.001)
      .map((s) => ({
        key: s.key,
        label: s.label,
        value: s.value,
        valFmt: `${(s.value / data.length).toFixed(2)} ms/均`,
        color: s.color,
      }))
    centerTitle = '平均最坏总耗时'
    centerValue = `${(totMs / data.length).toFixed(1)} ms`
  }

  const totalVal = Math.max(1e-9, rawSlices.reduce((s, x) => s + x.value, 0))
  const W = 720
  const H = 276
  const cx = 205
  const cy = 138
  const R = 94
  const rIn = pieDonutRing.value ? 48 : 0

  let curAngle = -Math.PI / 2
  const sectors = rawSlices.map((sl, idx) => {
    const frac = sl.value / totalVal
    const sweep = Math.min(Math.PI * 2 - 0.0004, Math.max(0.002, frac * Math.PI * 2))
    const a0 = curAngle
    const a1 = curAngle + sweep
    const mid = (a0 + a1) / 2
    curAngle += frac * Math.PI * 2

    const largeArc = sweep > Math.PI ? 1 : 0
    const x0 = cx + Math.cos(a0) * R
    const y0 = cy + Math.sin(a0) * R
    const x1 = cx + Math.cos(a1) * R
    const y1 = cy + Math.sin(a1) * R

    let path = ''
    if (rIn > 0) {
      const ix1 = cx + Math.cos(a1) * rIn
      const iy1 = cy + Math.sin(a1) * rIn
      const ix0 = cx + Math.cos(a0) * rIn
      const iy0 = cy + Math.sin(a0) * rIn
      path = `M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${R} ${R} 0 ${largeArc} 1 ${x1.toFixed(2)} ${y1.toFixed(2)} L ${ix1.toFixed(2)} ${iy1.toFixed(2)} A ${rIn} ${rIn} 0 ${largeArc} 0 ${ix0.toFixed(2)} ${iy0.toFixed(2)} Z`
    } else {
      path = `M ${cx} ${cy} L ${x0.toFixed(2)} ${y0.toFixed(2)} A ${R} ${R} 0 ${largeArc} 1 ${x1.toFixed(2)} ${y1.toFixed(2)} Z`
    }

    const lx1 = cx + Math.cos(mid) * (R + 4)
    const ly1 = cy + Math.sin(mid) * (R + 4)
    const lx2 = cx + Math.cos(mid) * (R + 17)
    const ly2 = cy + Math.sin(mid) * (R + 17)
    const isRight = Math.cos(mid) >= 0

    return {
      idx,
      key: sl.key,
      label: sl.label,
      valFmt: sl.valFmt,
      pct: Number((frac * 100).toFixed(1)),
      color: sl.color || PALETTE[idx % PALETTE.length],
      path,
      showCallout: frac >= 0.055,
      lx1,
      ly1,
      lx2,
      ly2,
      tx: lx2 + (isRight ? 5 : -5),
      anchor: (isRight ? 'start' : 'end') as 'start' | 'end',
      dxHover: Math.cos(mid) * 5,
      dyHover: Math.sin(mid) * 5,
    }
  })

  return { W, H, cx, cy, R, rIn, centerTitle, centerValue, sectors }
})

// ================================================================
//  19. 二维连续核密度热力热点图 (2D Gaussian Thermal Hotspot Map)
// ================================================================
const hotspotMapData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null

  const W = 720
  const H = 278
  const padL = 58
  const padR = 62
  const padT = 26
  const padB = 38
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const getCoords = (r: DataLedgerRow): { x: number; y: number } => {
    const ep = extractRowParams(r)
    if (hotspotPlane.value === 'ws_stride') {
      return {
        x: Math.log2(Math.max(4, ep.perCoreWsKb)),
        y: Math.log2(Math.max(1, ep.strideBytes)),
      }
    }
    if (hotspotPlane.value === 'cores_ws') {
      return {
        x: Math.max(0, r.active_cores),
        y: Math.log2(Math.max(16, r.total_ws_kb || ep.perCoreWsKb)),
      }
    }
    if (hotspotPlane.value === 'if_jitter') {
      return {
        x: r.if_trim,
        y: r.cv_pct,
      }
    }
    return {
      x: r.solo_ms,
      y: r.hwm_ms,
    }
  }

  const fmtX = (v: number): string => {
    if (hotspotPlane.value === 'ws_stride') {
      const kb = Math.round(Math.pow(2, v))
      return kb >= 1024 ? `${(kb / 1024).toFixed(0)}MiB` : `${kb}KiB`
    }
    if (hotspotPlane.value === 'cores_ws') return `${v.toFixed(1)}C`
    if (hotspotPlane.value === 'if_jitter') return `${v.toFixed(2)}×`
    return `${v.toFixed(1)}ms`
  }

  const fmtY = (v: number): string => {
    if (hotspotPlane.value === 'ws_stride') {
      const b = Math.round(Math.pow(2, v))
      return b >= 1024 ? `${Math.round(b / 1024)}KiB` : `${b}B`
    }
    if (hotspotPlane.value === 'cores_ws') {
      const kb = Math.round(Math.pow(2, v))
      return kb >= 1024 ? `${(kb / 1024).toFixed(0)}MiB` : `${kb}KiB`
    }
    if (hotspotPlane.value === 'if_jitter') return `${v.toFixed(1)}%`
    return `${v.toFixed(1)}ms`
  }

  const planeAxisNames: Record<HotspotPlaneKey, { xName: string; yName: string }> = {
    ws_stride: { xName: '单核工作集容量 (KiB/MiB)', yName: '访问步长 Stride (B/KiB)' },
    cores_ws: { xName: '并发干扰核数 (Cores)', yName: '后台总工作集容量' },
    if_jitter: { xName: '稳态平均减速比 IF (×)', yName: '运行波动率 CV (%)' },
    solo_hwm: { xName: '单核基线耗时 T_solo (ms)', yName: '多核最坏耗时 HWM (ms)' },
  }

  const ptsRaw = data.map((r) => {
    const c = getCoords(r)
    const w = Math.max(0.05, metricValOf(r))
    return { row: r, x: c.x, y: c.y, w }
  })

  const xs = ptsRaw.map((p) => p.x)
  const ys = ptsRaw.map((p) => p.y)
  const rawMinX = Math.min(...xs)
  const rawMaxX = Math.max(...xs)
  const rawMinY = Math.min(...ys)
  const rawMaxY = Math.max(...ys)
  const padSpanX = Math.max(0.6, (rawMaxX - rawMinX) * 0.14)
  const padSpanY = Math.max(0.6, (rawMaxY - rawMinY) * 0.14)
  const minX = rawMinX - padSpanX
  const maxX = rawMaxX + padSpanX
  const minY = rawMinY - padSpanY
  const maxY = rawMaxY + padSpanY

  const xOf = (v: number) => padL + ((v - minX) / Math.max(1e-6, maxX - minX)) * innerW
  const yOf = (v: number) => padT + innerH - ((v - minY) / Math.max(1e-6, maxY - minY)) * innerH

  // 计算 34 × 20 连续高斯核密度加权热点场
  const NX = 34
  const NY = 20
  const sigX = Math.max(0.15, (maxX - minX) * 0.11)
  const sigY = Math.max(0.15, (maxY - minY) * 0.12)
  const tileW = innerW / NX + 0.8
  const tileH = innerH / NY + 0.8

  const rawGrid: Array<{ gx: number; gy: number; px: number; py: number; heat: number }> = []
  let maxHeat = 1e-6
  let minHeat = Infinity
  for (let iy = 0; iy < NY; iy++) {
    const yv = maxY - ((iy + 0.5) / NY) * (maxY - minY)
    for (let ix = 0; ix < NX; ix++) {
      const xv = minX + ((ix + 0.5) / NX) * (maxX - minX)
      let hSum = 0
      for (const p of ptsRaw) {
        const dx = (xv - p.x) / sigX
        const dy = (yv - p.y) / sigY
        const d2 = dx * dx + dy * dy
        if (d2 < 11) {
          hSum += p.w * Math.exp(-0.5 * d2)
        }
      }
      if (hSum > maxHeat) maxHeat = hSum
      if (hSum < minHeat) minHeat = hSum
      rawGrid.push({
        gx: ix,
        gy: iy,
        px: padL + (ix / NX) * innerW,
        py: padT + (iy / NY) * innerH,
        heat: hSum,
      })
    }
  }

  const heatColor = (t: number): string => {
    // 连续红外热点色谱：清透冰蓝 -> 翡翠绿 -> 琥珀黄 -> 炽热深红热点核
    if (t < 0.22) {
      const k = t / 0.22
      return `rgb(${Math.round(238 - k * 54)},${Math.round(246 - k * 24)},${Math.round(250 - k * 14)})`
    }
    if (t < 0.5) {
      const k = (t - 0.22) / 0.28
      return `rgb(${Math.round(184 - k * 110)},${Math.round(222 - k * 36)},${Math.round(236 - k * 96)})`
    }
    if (t < 0.78) {
      const k = (t - 0.5) / 0.28
      return `rgb(${Math.round(74 + k * 158)},${Math.round(186 - k * 32)},${Math.round(140 - k * 82)})`
    }
    const k = (t - 0.78) / 0.22
    return `rgb(${Math.round(232 - k * 52)},${Math.round(154 - k * 102)},${Math.round(58 - k * 14)})`
  }

  const tiles = rawGrid.map((g, idx) => {
    const norm = Math.min(1, Math.max(0, (g.heat - minHeat) / Math.max(1e-6, maxHeat - minHeat)))
    return {
      id: idx,
      x: g.px,
      y: g.py,
      w: tileW,
      h: tileH,
      fill: heatColor(norm),
    }
  })

  const sampleDots = ptsRaw.map((p) => ({
    row: p.row,
    cx: xOf(p.x),
    cy: yOf(p.y),
    valFmt: fmtMetric(p.w),
    tip: `[样本] ${p.row.program_name} · ${p.row.config_label}: (${fmtX(p.x)}, ${fmtY(p.y)}) → ${fmtMetric(p.w)}`,
  }))

  // 识别空间互不重叠的 Top-3 极值热点核心坐标 (Hotspot Peaks)
  const sortedByMetric = [...sampleDots].sort((a, b) => metricValOf(b.row) - metricValOf(a.row))
  const peaks: Array<{
    rank: number
    cx: number
    cy: number
    label: string
    valFmt: string
    boxX: number
    boxY: number
  }> = []
  for (const cand of sortedByMetric) {
    if (peaks.length >= 3) break
    const tooClose = peaks.some((pk) => Math.hypot(pk.cx - cand.cx, pk.cy - cand.cy) < 48)
    if (!tooClose) {
      const rank = peaks.length + 1
      const boxW = 132
      const boxX = cand.cx + 10 + boxW > W - padR ? Math.max(padL + 3, cand.cx - boxW - 8) : cand.cx + 9
      const boxY = Math.min(padT + innerH - 22, Math.max(padT + 4, cand.cy - 11))
      peaks.push({
        rank,
        cx: cand.cx,
        cy: cand.cy,
        label: `#${rank} ${cand.row.program_name.slice(0, 7)}`,
        valFmt: cand.valFmt,
        boxX,
        boxY,
      })
    }
  }

  const xTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => {
    const v = minX + t * (maxX - minX)
    return { x: xOf(v), label: fmtX(v) }
  })
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => {
    const v = minY + t * (maxY - minY)
    return { y: yOf(v), label: fmtY(v) }
  })

  const legendStops = Array.from({ length: 12 }, (_, i) => ({
    y: padT + (i / 12) * innerH,
    h: innerH / 12 + 0.6,
    fill: heatColor(1 - i / 11),
  }))

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    innerH,
    xName: planeAxisNames[hotspotPlane.value].xName,
    yName: planeAxisNames[hotspotPlane.value].yName,
    tiles,
    sampleDots,
    peaks,
    xTicks,
    yTicks,
    legendX: padL + innerW + 12,
    legendStops,
  }
})

// ================================================================
//  20. 标准垂直对称核密度小提琴图 (Classic Vertical Symmetric Violin Plot)
// ================================================================
const symmetricViolinData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null
  const buckets = new Map<string, number[]>()
  for (const r of data) {
    const gk = dimValOf(r, groupDim.value)
    const arr = buckets.get(gk) || []
    arr.push(metricValOf(r))
    buckets.set(gk, arr)
  }

  const keys = Array.from(buckets.keys()).slice(0, 8)
  const W = 720
  const H = 276
  const padL = 56
  const padR = 20
  const padT = 24
  const padB = 46
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const allVals = data.map((r) => metricValOf(r))
  const loY = yZeroBase.value ? 0 : Math.max(0, Math.min(...allVals) * 0.88)
  const hiY = Math.max(loY + 0.35, Math.max(...allVals) * 1.12)
  const spanY = Math.max(0.2, hiY - loY)
  const yOf = (v: number) => padT + innerH - ((Math.min(hiY, Math.max(loY, v)) - loY) / spanY) * innerH

  const slotW = innerW / Math.max(1, keys.length)
  const maxHalfW = Math.min(34, slotW * 0.38)
  const kdeSteps = 34

  const violins = keys.map((k, ki) => {
    const vals = (buckets.get(k) || []).slice().sort((a, b) => a - b)
    const n = vals.length
    const cx = padL + ki * slotW + slotW / 2
    const minV = vals[0]
    const q1 = quantile(vals, 0.25)
    const med = quantile(vals, 0.5)
    const q3 = quantile(vals, 0.75)
    const maxV = vals[n - 1]
    const meanV = vals.reduce((s, v) => s + v, 0) / n
    const variance = vals.reduce((s, v) => s + (v - meanV) ** 2, 0) / Math.max(1, n)
    const std = Math.max(spanY * 0.04, Math.sqrt(variance))
    const bw = Math.max(spanY * 0.045, 1.06 * std * Math.pow(Math.max(2, n), -0.2))

    const vLo = Math.max(loY, minV - bw * 1.35)
    const vHi = Math.min(hiY, maxV + bw * 1.35)
    const gridYs = Array.from({ length: kdeSteps + 1 }, (_, i) => vLo + (i / kdeSteps) * Math.max(0.05, vHi - vLo))

    const densities = gridYs.map((gy) => {
      let s = 0
      for (const v of vals) {
        const u = (gy - v) / bw
        s += Math.exp(-0.5 * u * u)
      }
      return s / (n * bw)
    })
    const peakD = Math.max(1e-9, ...densities)

    const rightSide = gridYs.map((gy, gi) => {
      const hw = (densities[gi] / peakD) * maxHalfW
      return `${(cx + hw).toFixed(1)},${yOf(gy).toFixed(1)}`
    })
    const leftSide = [...gridYs].reverse().map((gy, rgi) => {
      const gi = gridYs.length - 1 - rgi
      const hw = (densities[gi] / peakD) * maxHalfW
      return `${(cx - hw).toFixed(1)},${yOf(gy).toFixed(1)}`
    })
    const violinPath = `M ${rightSide[0]} L ${rightSide.join(' L ')} L ${leftSide.join(' L ')} Z`

    const dots = vals.map((v, vi) => ({
      cx: cx + (((vi * 19 + ki * 7) % 9) - 4) * 1.4,
      cy: yOf(v),
    }))

    return {
      key: k,
      color: PALETTE[ki % PALETTE.length],
      n,
      cx,
      minV,
      q1,
      med,
      q3,
      maxV,
      yMin: yOf(minV),
      yQ1: yOf(q1),
      yMed: yOf(med),
      yQ3: yOf(q3),
      yMax: yOf(maxV),
      violinPath,
      dots,
    }
  })

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => {
    const v = loY + t * spanY
    return { y: yOf(v), label: fmtMetric(v) }
  })

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    innerH,
    violins,
    yTicks,
    meanY: yOf(globalMeanValue.value),
    meanLabel: fmtMetric(globalMeanValue.value),
  }
})

// ================================================================
//  一键导出当前图表为矢量 SVG 或高清 2× DPI PNG
// ================================================================
function exportCurrentChart(format: 'svg' | 'png') {
  const wrap = svgContainerRef.value
  if (!wrap) return
  const svgEl = wrap.querySelector('svg')
  if (!svgEl) return

  const clone = svgEl.cloneNode(true) as SVGSVGElement
  clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg')
  const vb = (clone.getAttribute('viewBox') || '0 0 720 265').split(/\s+/).map(Number)
  const w = vb[2] || 720
  const h = vb[3] || 265
  clone.setAttribute('width', String(w))
  clone.setAttribute('height', String(h))

  // 注入白底背景确保论文/PPT 粘贴清晰
  const bg = document.createElementNS('http://www.w3.org/2000/svg', 'rect')
  bg.setAttribute('x', '0')
  bg.setAttribute('y', '0')
  bg.setAttribute('width', String(w))
  bg.setAttribute('height', String(h))
  bg.setAttribute('fill', '#ffffff')
  clone.insertBefore(bg, clone.firstChild)

  const xml = new XMLSerializer().serializeToString(clone)
  const fname = `lab_chart_${activeChart.value}_${metricKey.value}_${Date.now()}`

  if (format === 'svg') {
    const blob = new Blob([xml], { type: 'image/svg+xml;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${fname}.svg`
    a.click()
    URL.revokeObjectURL(url)
    return
  }

  const img = new Image()
  const svgBlob = new Blob([xml], { type: 'image/svg+xml;charset=utf-8' })
  const url = URL.createObjectURL(svgBlob)
  img.onload = () => {
    const scale = 2
    const canvas = document.createElement('canvas')
    canvas.width = w * scale
    canvas.height = h * scale
    const ctx = canvas.getContext('2d')
    if (ctx) {
      ctx.fillStyle = '#ffffff'
      ctx.fillRect(0, 0, canvas.width, canvas.height)
      ctx.scale(scale, scale)
      ctx.drawImage(img, 0, 0)
      const pngUrl = canvas.toDataURL('image/png')
      const a = document.createElement('a')
      a.href = pngUrl
      a.download = `${fname}.png`
      a.click()
    }
    URL.revokeObjectURL(url)
  }
  img.src = url
}
</script>

<template>
  <div v-if="fullscreenOpen" class="mcg-fs-backdrop" @click="fullscreenOpen = false"></div>
  <div class="mcg-root" :class="{ 'is-fullscreen': fullscreenOpen }">
    <!-- 顶部停靠式拉丝石板灰窗口标题栏 (Docked Pane Chrome) -->
    <div class="mcg-dock-titlebar">
      <div class="mcg-title-left">
        <h4>
          {{ title || '多维可视化图示与自定义数据分析台' }}
          <span class="mcg-scope-badge">
            {{ dataScope === 'custom' ? `自定义已选 ${effectiveRows.length} 条` : `筛选集 ${effectiveRows.length} 条` }} · 当前：{{ chartTitleOf(activeChart) }}
          </span>
        </h4>
      </div>
      <div class="mcg-export-btns">
        <div class="mcg-layout-switch" title="切换左表右图同步分屏或单画布全宽视图">
          <button
            type="button"
            :class="{ active: layoutMode === 'split' }"
            @click="layoutMode = 'split'"
          >
            左表右图联动
          </button>
          <button
            type="button"
            :class="{ active: layoutMode === 'canvas' }"
            @click="layoutMode = 'canvas'"
          >
            全宽画布
          </button>
        </div>
        <button type="button" class="btn-fig" :disabled="!effectiveRows.length" @click="fullscreenOpen = !fullscreenOpen">
          {{ fullscreenOpen ? '✕ 退出全屏' : '⊕ 全屏检视' }}
        </button>
        <button type="button" class="btn-fig" :disabled="!effectiveRows.length" @click="exportCurrentChart('svg')">
          导出 SVG
        </button>
        <button type="button" class="btn-fig primary" :disabled="!effectiveRows.length" @click="exportCurrentChart('png')">
          导出 PNG (2×)
        </button>
      </div>
    </div>

    <!-- 图表类型切换、自定义选数据与坐标控制器 -->
    <div class="mcg-toolbar">
      <!-- 第 1 排：自定义添加到图示中的数据源控制舱 -->
      <div class="mcg-data-bar">
        <span class="mdb-lbl">图示数据：</span>
        <div class="mdb-scope-pills">
          <button
            type="button"
            class="mdb-pill"
            :class="{ active: dataScope === 'all' }"
            @click="setDataScope('all')"
          >
            当前筛选集 ({{ baseAvailableRows.length }} 条)
          </button>
          <button
            type="button"
            class="mdb-pill"
            :class="{ active: dataScope === 'custom' }"
            @click="setDataScope('custom'); if (!customBasketRows.length) showDataPicker = true"
          >
            自定义已选数据 ({{ customBasketRows.length }} 条)
          </button>
        </div>

        <button
          type="button"
          class="btn-fig primary"
          @click="showDataPicker = !showDataPicker"
        >
          {{ showDataPicker ? '▴ 收起选数据面板' : '➕ 自定义挑选/添加数据到图示' }}
        </button>
        <button
          type="button"
          class="btn-fig"
          @click="showDataPicker = true; showManualForm = !showManualForm"
        >
          ✍️ 手动录入对比数据点
        </button>
        <button
          v-if="customBasketRows.length > 0"
          type="button"
          class="btn-fig"
          @click="clearBasket(); setDataScope('all')"
        >
          清空已选 ({{ customBasketRows.length }})
        </button>
      </div>

      <!-- 可展开的「自定义挑选已有记录 + 手动录入数据点」双栏工作面板 -->
      <div v-if="showDataPicker" class="mcg-picker-drawer">
        <!-- 左栏：从全平台历史实验池自由勾选加入当前图示 -->
        <div class="mpd-col">
          <div class="mpd-hd">
            <strong>① 从已有实验记录中勾选添加到图示 ({{ pickerFilteredCandidates.length }} 条可选)</strong>
            <div class="mpd-quick-btns">
              <button type="button" class="btn-pane-xs" @click="addBatchToBasket('top6')">+ 最慢 Top 6</button>
              <button type="button" class="btn-pane-xs" @click="addBatchToBasket('gradient6')">+ 轻中重梯度 6 条</button>
              <button type="button" class="btn-pane-xs" @click="addBatchToBasket('filtered_all')">+ 当前列表全加</button>
            </div>
          </div>
          <div class="mpd-filters">
            <input v-model="pickerSearch" placeholder="搜索程序 / 配置 / 板卡 / 通道..." class="mpd-inp" />
            <select v-model="pickerProg" class="mpd-sel">
              <option value="ALL">全部程序 ({{ pickerProgramOptions.length }})</option>
              <option v-for="p in pickerProgramOptions" :key="p" :value="p">{{ p }}</option>
            </select>
            <select v-model="pickerChan" class="mpd-sel">
              <option value="ALL">全部通道</option>
              <option v-for="ch in pickerChannelOptions" :key="ch" :value="ch">{{ channelShort[ch] || ch }}</option>
            </select>
          </div>
          <div class="mpd-list">
            <div
              v-for="cand in pickerFilteredCandidates.slice(0, 80)"
              :key="cand.uid"
              class="mpd-item"
              :class="{ picked: isRowInBasket(cand.uid) }"
              @click="toggleBasketRow(cand.uid)"
            >
              <button type="button" class="mpd-add-btn" :class="{ on: isRowInBasket(cand.uid) }">
                {{ isRowInBasket(cand.uid) ? '✓ 已入图' : '+ 加入' }}
              </button>
              <div class="mpd-meta">
                <strong>{{ cand.program_name }} · {{ cand.config_label }}</strong>
                <small>{{ cand.board_name }} · {{ cand.active_cores }}C · {{ channelShort[cand.dominant_channel] || cand.dominant_channel }}</small>
              </div>
              <span class="mpd-num">
                {{ cand.solo_ms.toFixed(1) }}→{{ cand.mean_ms.toFixed(1) }}ms
                <b>({{ cand.hwm_if.toFixed(2) }}×)</b>
              </span>
            </div>
            <div v-if="!pickerFilteredCandidates.length" class="mpd-empty">没有匹配该搜索条件的候选记录</div>
          </div>
        </div>

        <!-- 右栏：当前图示数据篮（可上下调整顺序/移除）+ 手动录入/粘贴自定义数据点 -->
        <div class="mpd-col">
          <div class="mpd-hd">
            <strong>② 当前图示已选数据篮 ({{ customBasketRows.length }} 条 · 按此顺序绘图)</strong>
            <div class="mpd-quick-btns">
              <button type="button" class="btn-pane-xs" @click="showManualForm = !showManualForm">
                {{ showManualForm ? '收起手动录入' : '+ 手动输入新数据' }}
              </button>
              <button v-if="customBasketRows.length > 0" type="button" class="btn-pane-xs" @click="clearBasket">清空</button>
            </div>
          </div>

          <!-- 手动新增自定义数据点表单 -->
          <div v-if="showManualForm" class="mpd-manual-box">
            <div class="mmb-grid">
              <label>程序名<input v-model="manualDraft.program_name" /></label>
              <label>方案标签<input v-model="manualDraft.config_label" /></label>
              <label>
                干扰类型
                <select v-model="manualDraft.dominant_channel">
                  <option v-for="(lbl, ck) in channelShort" :key="ck" :value="ck">{{ lbl }}</option>
                </select>
              </label>
              <label>核数<input type="number" min="0" max="16" v-model.number="manualDraft.active_cores" /></label>
              <label>单核 Solo(ms)<input type="number" step="0.1" min="0.01" v-model.number="manualDraft.solo_ms" /></label>
              <label>并发均值(ms)<input type="number" step="0.1" min="0.01" v-model.number="manualDraft.mean_ms" /></label>
              <label>最坏 HWM(ms)<input type="number" step="0.1" min="0.01" v-model.number="manualDraft.hwm_ms" /></label>
              <div class="mmb-btns">
                <button type="button" class="btn-fig primary" @click="addManualDataPoint">➕ 添加进图</button>
                <button type="button" class="btn-fig" @click="showPasteBox = !showPasteBox">批量粘贴</button>
              </div>
            </div>
            <div v-if="showPasteBox" class="mmb-paste">
              <textarea
                v-model="manualPasteText"
                rows="3"
                placeholder="每行一条，逗号或Tab分隔：程序名, 方案名, 单核ms, 并发均值ms, 最坏ms&#10;示例：姿态解算, RTOS隔离前, 8.2, 15.4, 19.6"
              ></textarea>
              <button type="button" class="btn-fig primary" @click="importPastedManualLines">导入粘贴内容入图</button>
            </div>
          </div>

          <div class="mpd-list">
            <div v-if="!customBasketRows.length" class="mpd-empty">
              尚未单独勾选数据。点击左侧记录「+ 加入」或「+ 最慢 Top 6」，即可自由组合专属对比图示！
            </div>
            <div
              v-for="(br, bi) in customBasketRows"
              :key="br.uid"
              class="mpd-item basket-row"
            >
              <span class="mpd-rank">#{{ bi + 1 }}</span>
              <div class="mpd-meta">
                <strong>{{ br.program_name }} · {{ br.config_label }}</strong>
                <small>{{ channelShort[br.dominant_channel] || br.dominant_channel }} · 平均 {{ br.if_trim.toFixed(2) }}× / 最坏 {{ br.hwm_if.toFixed(2) }}×</small>
              </div>
              <div class="mpd-order-btns">
                <button type="button" title="上移顺序" :disabled="bi === 0" @click="moveBasketItem(bi, -1)">↑</button>
                <button type="button" title="下移顺序" :disabled="bi === customBasketRows.length - 1" @click="moveBasketItem(bi, 1)">↓</button>
                <button type="button" class="rm" title="从图示移除" @click="toggleBasketRow(br.uid)">✕</button>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 第 2 排：一目了然的八大常用核心图示直达排（附带矢量微缩图标） + 更多专业实时图示 -->
      <div class="chart-hierarchy-bar">
        <span class="mdb-lbl">常用图示：</span>
        <div class="chart-type-strip">
          <button
            v-for="ct in coreVisualCharts"
            :key="ct.key"
            type="button"
            class="ct-btn visual-pill"
            :class="{ active: activeChart === ct.key }"
            :title="ct.tip"
            @click="activeChart = ct.key"
          >
            <!-- 精致矢量微缩图示图标 -->
            <svg viewBox="0 0 16 16" class="core-icon-svg" aria-hidden="true">
              <template v-if="ct.icon === 'line'">
                <polyline points="1.5,12.5 5.5,7.5 10,9.5 14.5,3" fill="none" stroke="currentColor" stroke-width="1.7" />
                <circle cx="5.5" cy="7.5" r="1.5" fill="currentColor" />
                <circle cx="10" cy="9.5" r="1.5" fill="currentColor" />
                <circle cx="14.5" cy="3" r="1.5" fill="currentColor" />
              </template>
              <template v-else-if="ct.icon === 'pie'">
                <circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" stroke-width="1.6" />
                <path d="M8,8 L8,2 A6,6 0 0,1 13.5,10.4 Z" fill="currentColor" opacity="0.65" />
              </template>
              <template v-else-if="ct.icon === 'violin'">
                <path d="M8,1.5 C11.5,4.2 12.2,6.5 10.2,8.5 C12,10.5 10.5,13 8,14.5 C5.5,13 4,10.5 5.8,8.5 C3.8,6.5 4.5,4.2 8,1.5 Z" fill="currentColor" fill-opacity="0.28" stroke="currentColor" stroke-width="1.4" />
                <line x1="8" y1="4.5" x2="8" y2="11.5" stroke="currentColor" stroke-width="1.6" />
              </template>
              <template v-else-if="ct.icon === 'heatmap'">
                <rect x="1.5" y="2" width="5.8" height="5.5" fill="currentColor" opacity="0.9" />
                <rect x="8.7" y="2" width="5.8" height="5.5" fill="currentColor" opacity="0.35" />
                <rect x="1.5" y="8.6" width="5.8" height="5.5" fill="currentColor" opacity="0.45" />
                <rect x="8.7" y="8.6" width="5.8" height="5.5" fill="currentColor" opacity="0.78" />
              </template>
              <template v-else-if="ct.icon === 'hotspot'">
                <circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" stroke-width="1.1" opacity="0.45" />
                <circle cx="8" cy="8" r="3.8" fill="currentColor" opacity="0.35" />
                <circle cx="8" cy="8" r="1.9" fill="currentColor" />
              </template>
              <template v-else-if="ct.icon === 'bar'">
                <rect x="2" y="8.5" width="3" height="5.5" fill="currentColor" opacity="0.65" />
                <rect x="6.5" y="3.5" width="3" height="10.5" fill="currentColor" />
                <rect x="11" y="6" width="3" height="8" fill="currentColor" opacity="0.8" />
              </template>
              <template v-else-if="ct.icon === 'box'">
                <line x1="8" y1="1.8" x2="8" y2="14.2" stroke="currentColor" stroke-width="1.4" />
                <rect x="4.5" y="5" width="7" height="6" fill="currentColor" fill-opacity="0.28" stroke="currentColor" stroke-width="1.4" />
                <line x1="4.5" y1="8.2" x2="11.5" y2="8.2" stroke="currentColor" stroke-width="1.6" />
              </template>
              <template v-else>
                <polygon points="8,1.8 14,6.2 11.7,13.5 4.3,13.5 2,6.2" fill="currentColor" fill-opacity="0.24" stroke="currentColor" stroke-width="1.4" />
              </template>
            </svg>
            <span>{{ ct.label }}</span>
          </button>
        </div>

        <button
          type="button"
          class="ct-btn"
          :class="{ active: showMoreExpertCharts || isExpertChartActive }"
          @click="showMoreExpertCharts = !showMoreExpertCharts"
        >
          更多专业实时图示 (12类) {{ showMoreExpertCharts || isExpertChartActive ? '▴' : '▾' }}
        </button>

        <button
          v-if="activeChart !== 'quad_overview'"
          type="button"
          class="ct-btn"
          style="margin-left: auto"
          :class="{ active: isGalleryChartPinned(activeChart) }"
          @click="togglePinGalleryChart(activeChart)"
        >
          {{ isGalleryChartPinned(activeChart) ? '📌 已固定对照' : '⊕ 固定当前图' }}
        </button>
      </div>

      <!-- 按需展开的第 3 排：12 类嵌入式实时确定性与高维科研图示 -->
      <div v-if="showMoreExpertCharts || isExpertChartActive" class="expert-chart-strip">
        <span class="mdb-lbl">专业实时与高维：</span>
        <button
          v-for="ec in expertExtraCharts"
          :key="ec.key"
          type="button"
          class="ct-btn"
          :class="{ active: activeChart === ec.key }"
          :title="ec.tip"
          @click="activeChart = ec.key"
        >
          <small class="ec-badge">{{ ec.badge }}</small>
          <span>{{ ec.label }}</span>
        </button>
      </div>

      <!-- 动态度量指标、分组轴与显示图层开关 -->
      <div class="axis-ctrl-strip">
        <label>
          度量指标 (Y / 色阶)：
          <select v-model="metricKey">
            <option v-for="(m, k) in metricMeta" :key="k" :value="k">{{ m.label }} ({{ m.unit }})</option>
          </select>
        </label>
        <label>
          分组 / 系列维度：
          <select v-model="groupDim">
            <option value="dominant_channel">按主导干扰通道 (Channel)</option>
            <option value="active_cores">按激活后台核数 (1C / 2C / 3C)</option>
            <option value="dataset_group">按课题实验分组 (Dataset Group)</option>
            <option value="program_name">按受测基准程序 (Program)</option>
          </select>
        </label>
        <label v-if="activeChart === 'ccdf_tail' || activeChart === 'dumbbell_span'">
          目标时限倍率：
          <select v-model.number="deadlineMult">
            <option :value="1.3">1.3× 严苛硬实时</option>
            <option :value="1.5">1.5× 紧致周期预算</option>
            <option :value="1.8">1.8× 常规控制时限</option>
            <option :value="2.0">2.0× 标准双倍预算</option>
            <option :value="2.5">2.5× 宽松分区时限</option>
            <option :value="3.0">3.0× 三倍极限容忍</option>
            <option :value="3.5">3.5× 极端降级上界</option>
          </select>
        </label>
        <template v-if="activeChart === 'dumbbell_span'">
          <label>
            区间粒度：
            <select v-model="dumbbellAgg">
              <option value="rows">Top 14 单条实验明细</option>
              <option value="grouped">按分组维度聚合</option>
            </select>
          </label>
          <label>
            横轴标尺：
            <select v-model="dumbbellScale">
              <option value="ratio">归一化减速倍数 (× T_solo)</option>
              <option value="ms">绝对执行时间 (ms)</option>
            </select>
          </label>
        </template>
        <label v-if="activeChart === 'jitter_quadrant'">
          纵轴抖动度量：
          <select v-model="jitterYMode">
            <option value="tail_pct">尾部突刺膨胀 (HWM-Mean)/Solo (%)</option>
            <option value="cv_pct">多轮耗时变异系数 CV (%)</option>
          </select>
        </label>
        <template v-if="activeChart === 'sched_headroom'">
          <label>
            实时调度视角：
            <select v-model="schedSubMode">
              <option value="pass_curve">时限容忍度达标率曲线 (1.0×→Max)</option>
              <option value="util_bars">周期任务 CPU 利用率膨胀 (RM/EDF)</option>
            </select>
          </label>
          <label v-if="schedSubMode === 'util_bars'">
            单核基准利用率 U<sub>solo</sub>：
            <select v-model.number="baseUtilPct">
              <option :value="20">20% 轻载周期任务</option>
              <option :value="30">30% 典型飞控/控制任务</option>
              <option :value="40">40% 中高载高频任务</option>
              <option :value="50">50% 重载核心任务</option>
            </select>
          </label>
        </template>
        <label v-if="activeChart === 'lollipop_rank'">
          排行切片：
          <select v-model="lollipopOrder">
            <option value="worst">致慢最严重 Top 15</option>
            <option value="mildest">受扰最轻微 Top 15</option>
          </select>
        </label>
        <template v-if="activeChart === 'contour_surface'">
          <label>
            横轴因子 X：
            <select v-model="contourXFactor">
              <option value="stride">访问步长 Stride</option>
              <option value="ws">单核工作集 WS</option>
              <option value="cores">并发干扰核数</option>
              <option value="duty">注入占空比 Duty%</option>
              <option value="mode">访存读写模式</option>
            </select>
          </label>
          <label>
            纵轴因子 Y：
            <select v-model="contourYFactor">
              <option value="ws">单核工作集 WS</option>
              <option value="cores">并发干扰核数</option>
              <option value="stride">访问步长 Stride</option>
              <option value="duty">注入占空比 Duty%</option>
              <option value="mode">访存读写模式</option>
            </select>
          </label>
          <label>
            格内聚合：
            <select v-model="contourAgg">
              <option value="peak">最坏峰值上界 (Peak)</option>
              <option value="mean">样本平均水平 (Mean)</option>
            </select>
          </label>
        </template>
        <label v-if="activeChart === 'parallel_coords'">
          高压轨迹聚焦：
          <select v-model="parCoordFocus">
            <option value="top25">高亮 Top 25% 最坏争用轨迹</option>
            <option value="hwm2x">高亮 HWM ≥ 2.0× 高危轨迹</option>
            <option value="all">全量等权显示所有轨迹</option>
          </select>
        </label>
        <template v-if="activeChart === 'pie_donut'">
          <label>
            饼图占比口径：
            <select v-model="pieMode">
              <option value="channel_delay">各干扰通道总净延迟贡献占比 (ΣΔT)</option>
              <option value="channel_count">当前分组实验样本数量占比 (N)</option>
              <option value="severity_band">最坏减速严重度四级占比 (轻/中/高/极)</option>
              <option value="program_share">各受测程序受扰慢化份额占比</option>
              <option value="time_4stage">物理四段总耗时构成占比 (Solo/Sync/争用/尾抖)</option>
            </select>
          </label>
          <label class="chk-inline">
            <input type="checkbox" v-model="pieDonutRing" />
            环形图样式
          </label>
        </template>
        <label v-if="activeChart === 'hotspot_map'">
          二维热点空间平面：
          <select v-model="hotspotPlane">
            <option value="ws_stride">单核工作集 × 访问步长 (存储层次热点)</option>
            <option value="cores_ws">并发干扰核数 × 总工作集 (多核容量热点)</option>
            <option value="if_jitter">稳态平均减速 × 波动率 CV% (慢化-抖动热点)</option>
            <option value="solo_hwm">单核耗时 T_solo × 最坏耗时 HWM (绝对时延热点)</option>
          </select>
        </label>
        <label v-if="activeChart === 'violin_raincloud'">
          小提琴图形态：
          <select v-model="violinStyle">
            <option value="symmetric">标准垂直对称小提琴图 (Symmetric Violin)</option>
            <option value="raincloud">横向云雨半小提琴+样本雨点图 (Raincloud)</option>
          </select>
        </label>
        <template v-if="activeChart === 'heatmap_2d'">
          <label>
            热力图行维度：
            <select v-model="heatmapRowAxis">
              <option value="program_name">受测程序 (Program)</option>
              <option value="dominant_channel">干扰通道 (Channel)</option>
              <option value="ws_tier">单核工作集分档 (WS)</option>
              <option value="active_cores">并发干扰核数 (Cores)</option>
              <option value="dataset_group">课题实验分组</option>
            </select>
          </label>
          <label>
            热力图列维度：
            <select v-model="heatmapColAxis">
              <option value="dominant_channel">干扰通道 (Channel)</option>
              <option value="active_cores">并发干扰核数 (Cores)</option>
              <option value="stride_tier">访问步长分档 (Stride)</option>
              <option value="ws_tier">单核工作集分档 (WS)</option>
              <option value="program_name">受测程序 (Program)</option>
              <option value="dataset_group">课题实验分组</option>
            </select>
          </label>
          <label>
            格内聚合：
            <select v-model="heatmapCellAgg">
              <option value="peak">峰值最坏上界</option>
              <option value="mean">样本平均值</option>
            </select>
          </label>
        </template>
        <label v-if="activeChart === 'scaling_line'">
          折线图横轴模式：
          <select v-model="lineXMode">
            <option value="selected_items">所选实验逐条多指标对比折线 (#1→#N)</option>
            <option value="stride_bytes">按访问步长趋势 Stride (1B → 32KiB)</option>
            <option value="per_core_ws_kb">按单核工作集容量趋势 (KiB)</option>
            <option value="duty_pct">按注入占空比趋势 Duty (10% → 100%)</option>
            <option value="active_cores">按并发干扰核数趋势 (1C → 3C)</option>
            <option value="access_mode">按访存读写模式对比 (READ / WRITE / RMW / RANDOM)</option>
            <option value="total_ws_kb">按后台总工作集趋势 (KiB)</option>
            <option value="rank">按施压强度分档趋势</option>
          </select>
        </label>
        <label v-if="activeChart === 'stacked_decomp'" class="chk-inline">
          <input type="checkbox" v-model="stackedNormalized" />
          100% 归一化构成
        </label>
        <label v-if="activeChart === 'bubble_pareto'">
          散点 X 轴：
          <select v-model="bubbleXKey">
            <option value="total_ws_kb">活跃总工作集 (KiB)</option>
            <option value="if_trim">平均减速比 IF (×)</option>
            <option value="solo_ms">单核基线 T_solo (ms)</option>
            <option value="cv_pct">运行抖动 CV (%)</option>
          </select>
        </label>

        <div class="mcg-display-toggles">
          <label class="chk-inline" title="在柱形/折线/箱线上显示精确数值读数">
            <input type="checkbox" v-model="showValueLabels" />
            数值标签
          </label>
          <label class="chk-inline" title="绘制当前可见样本集的全局均值水平参考标线">
            <input type="checkbox" v-model="showMeanRefLine" />
            均值标线
          </label>
          <label class="chk-inline" title="切换 Y 轴从 0 起算或自适应放大差异区间">
            <input type="checkbox" v-model="yZeroBase" />
            Y轴零起
          </label>
          <label class="chk-inline" title="显示或隐藏背景辅助刻度网格">
            <input type="checkbox" v-model="showGridLines" />
            网格线
          </label>
        </div>

        <span class="hover-readout">
          {{ hoveredTip || `全局均值 = ${fmtMetric(globalMeanValue)} · 悬停图元或左侧序列行查看精读` }}
        </span>
      </div>
    </div>

    <div v-if="!effectiveRows.length" class="mcg-empty">
      <template v-if="dataScope === 'custom'">
        <strong>当前「自定义已选图示数据篮」中还没有添加数据。</strong>
        <div style="margin-top: 8px; display: inline-flex; gap: 8px; flex-wrap: wrap">
          <button type="button" class="btn-fig primary" @click="showDataPicker = true; addBatchToBasket('top6')">
            一键载入最慢 Top 6 条体验
          </button>
          <button type="button" class="btn-fig" @click="showDataPicker = true">
            展开候选实验池自由勾选
          </button>
          <button type="button" class="btn-fig" @click="setDataScope('all')">
            切回查看全部筛选数据 ({{ baseAvailableRows.length }} 条)
          </button>
        </div>
      </template>
      <template v-else>
        当前筛选子集无数据点，请放宽筛选条件、点击上方「✍️ 手动录入对比数据点」或加载实测样本集。
      </template>
    </div>

    <!-- 主工作区：支持 [左表右图同步分屏] 与 [全宽画布] -->
    <div v-else class="mcg-workbench" :class="{ 'split-active': layoutMode === 'split' }">
      <!-- 左栏：停靠式序列显隐筛选与高水位占比明细表 -->
      <div v-if="layoutMode === 'split'" class="mcg-table-dock">
        <div class="mcg-pane-hd">
          <span>分组序列与上界占比</span>
          <div style="display: flex; align-items: center; gap: 6px">
            <span class="rvs-info-dot" data-hover-tip="勾选复选框可实时过滤右侧全部图表；点击「仅看」单独隔离目标序列。">提示</span>
            <button
              v-if="hiddenSeriesKeys.length > 0 || focusedSeriesKey"
              type="button"
              class="btn-pane-xs"
              @click="showAllSeries"
            >
              重置 ({{ companionSeriesRows.length }})
            </button>
          </div>
        </div>
        <div class="mcg-table-scroll">
          <table class="mcg-series-table">
            <thead>
              <tr>
                <th style="width: 34px">显隐</th>
                <th>序列 / 分组</th>
                <th class="num">N</th>
                <th class="num">Mean</th>
                <th>Peak / 占比条</th>
                <th style="width: 38px"></th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="sr in companionSeriesRows"
                :key="sr.key"
                :class="{
                  muted: !sr.visible,
                  focused: focusedSeriesKey === sr.key,
                }"
                @mouseenter="
                  focusedSeriesKey = sr.key;
                  hoveredTip = `[${sr.key}] 样本 N=${sr.count} | Min=${fmtMetric(sr.minV)} | Mean=${fmtMetric(sr.meanV)} | Peak=${fmtMetric(sr.peakV)}`
                "
                @mouseleave="focusedSeriesKey = null"
                @click="focusedSeriesKey = focusedSeriesKey === sr.key ? null : sr.key"
              >
                <td class="chk-cell" @click.stop>
                  <input
                    type="checkbox"
                    :checked="sr.visible"
                    @change="toggleSeriesVisible(sr.key)"
                  />
                </td>
                <td class="sr-name-cell">
                  <i class="sr-swatch" :style="{ background: sr.color }"></i>
                  <span>{{ sr.key }}</span>
                </td>
                <td class="num">{{ sr.count }}</td>
                <td class="num">{{ fmtMetric(sr.meanV) }}</td>
                <td class="meter-cell">
                  <div class="inline-meter">
                    <div
                      class="inline-meter-fill"
                      :style="{ width: `${sr.barPct}%`, background: sr.color }"
                    ></div>
                    <span class="inline-meter-txt">{{ fmtMetric(sr.peakV) }}</span>
                  </div>
                </td>
                <td class="act-cell" @click.stop>
                  <button
                    type="button"
                    class="btn-only-xs"
                    title="单独隔离检视该序列（再次点击恢复全部）"
                    @click="isolateSingleSeries(sr.key)"
                  >
                    仅看
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- 右栏：停靠式科研图形画布容器 -->
      <div ref="svgContainerRef" class="mcg-canvas-area">
      <!-- ==================== A. 四宫格联排总览 (2×2 Dashboard · 支持实时专家套组切换) ==================== -->
      <div v-if="activeChart === 'quad_overview'">
        <div class="emp-param-subbar" style="margin-bottom: 8px">
          <span style="font-size: 11px; font-weight: 700; color: #334155">四图组合主题：</span>
          <button
            type="button"
            class="ct-btn"
            :class="{ active: quadPack === 'realtime' }"
            @click="quadPack = 'realtime'"
          >
            实时确定性四联图 (专家推荐)
          </button>
          <button
            type="button"
            class="ct-btn"
            :class="{ active: quadPack === 'classic' }"
            @click="quadPack = 'classic'"
          >
            统计分布四联图 (经典科研)
          </button>
        </div>

        <!-- 套组 1: 嵌入式实时性专家四联图 -->
        <div v-if="quadPack === 'realtime'" class="quad-grid">
          <!-- RT-Q1: 对数尾部超越概率 CCDF -->
          <div class="quad-card" v-if="ccdfTailData">
            <div class="qc-head">
              <strong>[pWCET] 对数尾部超越概率 P(Y &gt; x) = 1 − F(x)</strong>
              <button type="button" class="btn-zoom" @click="activeChart = 'ccdf_tail'">放大检视 →</button>
            </div>
            <div class="mini-legend">
              <span v-for="cv in ccdfTailData.curves.slice(0, 4)" :key="cv.keyName">
                <i :style="{ background: cv.color }"></i>{{ cv.keyName }}
              </span>
              <span class="whisker-hint">超限 {{ ccdfTailData.totalExceedPct }}%</span>
            </div>
            <svg :viewBox="`0 0 ${ccdfTailData.W} ${ccdfTailData.H}`" class="chart-svg">
              <rect :x="ccdfTailData.padL" :y="ccdfTailData.padT" :width="ccdfTailData.innerW" :height="ccdfTailData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
              <g v-for="(yt, yi) in ccdfTailData.yTicks" :key="yi">
                <line :x1="ccdfTailData.padL" :y1="yt.y" :x2="ccdfTailData.W - ccdfTailData.padR" :y2="yt.y" stroke="#e2e8f0" :stroke-dasharray="yt.major ? '4 2' : undefined" />
                <text :x="ccdfTailData.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
              </g>
              <g v-for="(xt, xi) in ccdfTailData.xTicks" :key="xi">
                <text :x="xt.x" :y="ccdfTailData.H - 10" text-anchor="middle" font-size="9.2" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
              </g>
              <line :x1="ccdfTailData.thresholdSvgX" :y1="ccdfTailData.padT" :x2="ccdfTailData.thresholdSvgX" :y2="ccdfTailData.padT + ccdfTailData.innerH" stroke="#8c3f39" stroke-width="1.5" stroke-dasharray="4 2" />
              <path v-for="cv in ccdfTailData.curves" :key="cv.keyName" :d="cv.path" fill="none" :stroke="cv.color" stroke-width="2" />
            </svg>
          </div>

          <!-- RT-Q2: 单核→并发→最坏哑铃区间 -->
          <div class="quad-card" v-if="dumbbellSpanData">
            <div class="qc-head">
              <strong>[SPAN] 单核基线 ● → 并发均值 ■ → P95 ▲ → 最坏 ◆ 区间</strong>
              <button type="button" class="btn-zoom" @click="activeChart = 'dumbbell_span'">放大检视 →</button>
            </div>
            <div class="mini-legend">
              <span><i style="background:#3d6b66"></i>Solo</span>
              <span><i style="background:#2b4c7e"></i>稳态段</span>
              <span><i style="background:#8c3f39"></i>尾部极值</span>
              <span class="whisker-hint">达标 {{ dumbbellSpanData.passCount }}/{{ dumbbellSpanData.totalCount }}</span>
            </div>
            <svg :viewBox="`0 0 ${dumbbellSpanData.W} ${dumbbellSpanData.H}`" class="chart-svg">
              <rect :x="dumbbellSpanData.padL" :y="dumbbellSpanData.padT" :width="dumbbellSpanData.innerW" :height="dumbbellSpanData.H - dumbbellSpanData.padT - dumbbellSpanData.padB" fill="#fbfdff" stroke="#cbd5e1" />
              <line v-if="dumbbellSpanData.budgetLineX !== null" :x1="dumbbellSpanData.budgetLineX" :y1="dumbbellSpanData.padT" :x2="dumbbellSpanData.budgetLineX" :y2="dumbbellSpanData.H - dumbbellSpanData.padB" stroke="#8c3f39" stroke-width="1.4" stroke-dasharray="4 2" />
              <g v-for="r in dumbbellSpanData.rows.slice(0, 10)" :key="r.id">
                <text :x="dumbbellSpanData.padL - 6" :y="r.cy + 3.5" text-anchor="end" font-size="9" fill="#1e293b" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ r.label.slice(0, 22) }}</text>
                <line :x1="r.xSolo" :y1="r.cy" :x2="r.xMean" :y2="r.cy" stroke="#2b4c7e" stroke-width="3.2" />
                <line :x1="r.xMean" :y1="r.cy" :x2="r.xHwm" :y2="r.cy" stroke="#8c3f39" stroke-width="1.8" />
                <circle :cx="r.xSolo" :cy="r.cy" r="3" fill="#3d6b66" />
                <polygon :points="`${r.xHwm},${r.cy - 4} ${r.xHwm + 4},${r.cy} ${r.xHwm},${r.cy + 4} ${r.xHwm - 4},${r.cy}`" fill="#8c3f39" />
              </g>
            </svg>
          </div>

          <!-- RT-Q3: 减速-抖动确定性四象限 -->
          <div class="quad-card" v-if="jitterQuadrantData">
            <div class="qc-head">
              <strong>[QUAD] 稳态平均减速 × 尾部抖动确定性四象限</strong>
              <button type="button" class="btn-zoom" @click="activeChart = 'jitter_quadrant'">放大检视 →</button>
            </div>
            <div class="mini-legend">
              <span>Ⅰ理想 {{ jitterQuadrantData.qCounts.q1 }}</span>
              <span>Ⅱ稳态慢 {{ jitterQuadrantData.qCounts.q2 }}</span>
              <span>Ⅲ偶发毛刺 {{ jitterQuadrantData.qCounts.q3 }}</span>
              <span>Ⅳ失控争用 {{ jitterQuadrantData.qCounts.q4 }}</span>
            </div>
            <svg :viewBox="`0 0 ${jitterQuadrantData.W} ${jitterQuadrantData.H}`" class="chart-svg">
              <rect :x="jitterQuadrantData.padL" :y="jitterQuadrantData.sy" :width="jitterQuadrantData.sx - jitterQuadrantData.padL" :height="jitterQuadrantData.padT + jitterQuadrantData.innerH - jitterQuadrantData.sy" fill="#f2f8f5" />
              <rect :x="jitterQuadrantData.sx" :y="jitterQuadrantData.sy" :width="jitterQuadrantData.padL + jitterQuadrantData.innerW - jitterQuadrantData.sx" :height="jitterQuadrantData.padT + jitterQuadrantData.innerH - jitterQuadrantData.sy" fill="#f4f7fb" />
              <rect :x="jitterQuadrantData.padL" :y="jitterQuadrantData.padT" :width="jitterQuadrantData.sx - jitterQuadrantData.padL" :height="jitterQuadrantData.sy - jitterQuadrantData.padT" fill="#fdf8f0" />
              <rect :x="jitterQuadrantData.sx" :y="jitterQuadrantData.padT" :width="jitterQuadrantData.padL + jitterQuadrantData.innerW - jitterQuadrantData.sx" :height="jitterQuadrantData.sy - jitterQuadrantData.padT" fill="#fcf3f2" />
              <rect :x="jitterQuadrantData.padL" :y="jitterQuadrantData.padT" :width="jitterQuadrantData.innerW" :height="jitterQuadrantData.innerH" fill="none" stroke="#cbd5e1" />
              <line :x1="jitterQuadrantData.sx" :y1="jitterQuadrantData.padT" :x2="jitterQuadrantData.sx" :y2="jitterQuadrantData.padT + jitterQuadrantData.innerH" stroke="#64748b" stroke-dasharray="4 3" />
              <line :x1="jitterQuadrantData.padL" :y1="jitterQuadrantData.sy" :x2="jitterQuadrantData.W - jitterQuadrantData.padR" :y2="jitterQuadrantData.sy" stroke="#64748b" stroke-dasharray="4 3" />
              <circle v-for="(p, pi) in jitterQuadrantData.pts" :key="pi" :cx="p.cx" :cy="p.cy" :r="Math.max(3, p.rad * 0.78)" :fill="p.color" fill-opacity="0.76" stroke="#fff" stroke-width="0.9" />
            </svg>
          </div>

          <!-- RT-Q4: 时限容忍度达标曲线 -->
          <div class="quad-card" v-if="schedHeadroomData">
            <div class="qc-head">
              <strong>[SCHED] 时限预算倍率达标曲线（95%安全界 {{ schedHeadroomData.alpha95 }}×）</strong>
              <button type="button" class="btn-zoom" @click="activeChart = 'sched_headroom'">放大检视 →</button>
            </div>
            <div class="mini-legend">
              <span><i style="background:#3d6b66"></i>均值达标率</span>
              <span><i style="background:#8c3f39"></i>HWM 上界达标率</span>
              <span class="whisker-hint">全达标 ≥ {{ schedHeadroomData.alpha100 }}×</span>
            </div>
            <svg :viewBox="`0 0 ${schedHeadroomData.W} ${schedHeadroomData.H}`" class="chart-svg">
              <rect :x="schedHeadroomData.padL" :y="schedHeadroomData.padT" :width="schedHeadroomData.innerW" :height="schedHeadroomData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
              <polygon :points="schedHeadroomData.blindBandPolygon" fill="rgba(184, 98, 75, 0.14)" />
              <path :d="schedHeadroomData.meanPath" fill="none" stroke="#3d6b66" stroke-width="1.9" stroke-dasharray="4 3" />
              <path :d="schedHeadroomData.hwmPath" fill="none" stroke="#8c3f39" stroke-width="2.3" />
              <line :x1="schedHeadroomData.xAlpha95" :y1="schedHeadroomData.padT" :x2="schedHeadroomData.xAlpha95" :y2="schedHeadroomData.padT + schedHeadroomData.innerH" stroke="#2b4c7e" stroke-dasharray="3 2" />
              <g v-for="(xt, xi) in schedHeadroomData.passXTicks" :key="xi">
                <text :x="xt.x" :y="schedHeadroomData.H - 10" text-anchor="middle" font-size="9.2" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
              </g>
            </svg>
          </div>
        </div>

        <!-- 套组 2: 经典科研分布四联图 -->
        <div v-else class="quad-grid">
        <!-- Q1: 簇状柱形 + HWM 须线 -->
        <div class="quad-card" v-if="groupedBarData">
          <div class="qc-head">
            <strong>[BAR] 受测程序 × 分组簇状对比（柱顶 T 须线为 HWM 上界）</strong>
            <button type="button" class="btn-zoom" @click="activeChart = 'grouped_bar'">放大检视 →</button>
          </div>
          <div class="mini-legend">
            <span v-for="lg in groupedBarData.seriesLegend" :key="lg.label">
              <i :style="{ background: lg.color }"></i>{{ lg.label }}
            </span>
          </div>
          <svg :viewBox="`0 0 ${groupedBarData.W} ${groupedBarData.H}`" class="chart-svg">
            <rect :x="groupedBarData.padL" :y="groupedBarData.padT" :width="groupedBarData.innerW" :height="groupedBarData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
            <g v-for="(yt, i) in groupedBarData.yTicks" :key="i">
              <line :x1="groupedBarData.padL" :y1="yt.y" :x2="groupedBarData.W - groupedBarData.padR" :y2="yt.y" stroke="#e2e8f0" />
              <text :x="groupedBarData.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="cl in groupedBarData.positioned" :key="cl.progName">
              <text :x="cl.labelX" :y="groupedBarData.H - 14" text-anchor="middle" font-size="9.5" fill="#1e293b" font-weight="600" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ cl.shortProg }}</text>
              <template v-for="(b, bi) in cl.rects" :key="bi">
                <g v-if="b" @mouseenter="hoveredTip = `${cl.progName} [${b.sk}]: Mean=${fmtMetric(b.meanV)}, Peak=${fmtMetric(b.peakV)}`">
                  <rect :x="b.x" :y="b.y" :width="b.w" :height="b.h" :fill="b.color" opacity="0.88" />
                  <line v-if="b.yPeak < b.y - 1" :x1="b.x + b.w / 2" :y1="b.yPeak" :x2="b.x + b.w / 2" :y2="b.y" stroke="#0f172a" stroke-width="1.2" />
                  <line v-if="b.yPeak < b.y - 1" :x1="b.x + 1" :y1="b.yPeak" :x2="b.x + b.w - 1" :y2="b.yPeak" stroke="#0f172a" stroke-width="1.2" />
                </g>
              </template>
            </g>
          </svg>
        </div>

        <!-- Q2: 箱线 + 样本抖动散点分布 -->
        <div class="quad-card" v-if="boxplotStripData">
          <div class="qc-head">
            <strong>[BOX] 分组四分位箱线与样本散点分布</strong>
            <button type="button" class="btn-zoom" @click="activeChart = 'boxplot_strip'">放大检视 →</button>
          </div>
          <svg :viewBox="`0 0 ${boxplotStripData.W} ${boxplotStripData.H}`" class="chart-svg">
            <rect :x="boxplotStripData.padL" :y="boxplotStripData.padT" :width="boxplotStripData.innerW" :height="boxplotStripData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
            <g v-for="(yt, i) in boxplotStripData.yTicks" :key="i">
              <line :x1="boxplotStripData.padL" :y1="yt.y" :x2="boxplotStripData.W - boxplotStripData.padR" :y2="yt.y" stroke="#e2e8f0" />
              <text :x="boxplotStripData.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="g in boxplotStripData.groups" :key="g.key" @mouseenter="hoveredTip = `${g.key} (n=${g.n}): Min=${fmtMetric(g.minV)}, P50=${fmtMetric(g.med)}, Max=${fmtMetric(g.maxV)}`">
              <line :x1="g.cx" :y1="g.yMax" :x2="g.cx" :y2="g.yMin" stroke="#475569" stroke-width="1.3" />
              <line :x1="g.cx - g.boxW * 0.32" :y1="g.yMax" :x2="g.cx + g.boxW * 0.32" :y2="g.yMax" stroke="#475569" stroke-width="1.3" />
              <line :x1="g.cx - g.boxW * 0.32" :y1="g.yMin" :x2="g.cx + g.boxW * 0.32" :y2="g.yMin" stroke="#475569" stroke-width="1.3" />
              <rect :x="g.cx - g.boxW / 2" :y="g.yQ3" :width="g.boxW" :height="Math.max(3, g.yQ1 - g.yQ3)" :fill="g.color" fill-opacity="0.18" :stroke="g.color" stroke-width="1.4" />
              <line :x1="g.cx - g.boxW / 2" :y1="g.yMed" :x2="g.cx + g.boxW / 2" :y2="g.yMed" :stroke="g.color" stroke-width="2.2" />
              <circle v-for="(d, di) in g.dots" :key="di" :cx="d.x" :cy="d.y" r="2.4" :fill="g.color" opacity="0.72" />
              <text :x="g.cx" :y="boxplotStripData.H - 14" text-anchor="middle" font-size="9.5" fill="#1e293b" font-weight="600" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ g.key }}</text>
            </g>
          </svg>
        </div>

        <!-- Q3: 多通道敏感度雷达图 -->
        <div class="quad-card" v-if="radarSvgData">
          <div class="qc-head">
            <strong>[RADAR] 受测程序跨干扰通道敏感度特征雷达图</strong>
            <button type="button" class="btn-zoom" @click="activeChart = 'radar_spider'">放大检视 →</button>
          </div>
          <svg :viewBox="`0 0 ${radarSvgData.W} ${radarSvgData.H}`" class="chart-svg">
            <polygon v-for="(rg, ri) in radarSvgData.rings" :key="ri" :points="rg.points" fill="none" stroke="#cbd5e1" stroke-width="0.9" />
            <g v-for="(sp, si) in radarSvgData.spokes" :key="si">
              <line :x1="radarSvgData.cx" :y1="radarSvgData.cy" :x2="sp.x2" :y2="sp.y2" stroke="#cbd5e1" />
              <text :x="sp.lx" :y="sp.ly + 3" text-anchor="middle" font-size="9.5" font-weight="700" fill="#1e293b" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ sp.label }}</text>
            </g>
            <g v-for="pg in radarSvgData.polygons" :key="pg.progName">
              <polygon :points="pg.points" :fill="pg.color" fill-opacity="0.13" :stroke="pg.color" stroke-width="1.9" />
              <circle v-for="(nd, ni) in pg.nodes" :key="ni" :cx="nd.x" :cy="nd.y" r="3" :fill="pg.color" />
            </g>
            <!-- 右侧图例 -->
            <g v-for="(pg, pi) in radarSvgData.polygons" :key="'lg-' + pi">
              <rect x="372" :y="34 + pi * 22" width="11" height="11" :fill="pg.color" />
              <text x="388" :y="43.5 + pi * 22" font-size="9.8" fill="#1e293b" font-weight="600" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ pg.shortName }}</text>
            </g>
          </svg>
        </div>

        <!-- Q4: 多分组经验累积分布阶梯曲线 (ECDF) -->
        <div class="quad-card" v-if="ecdfMultiData">
          <div class="qc-head">
            <strong>[ECDF] 多分组经验累积分布阶梯曲线（含 P50 / P95 分位标尺）</strong>
            <button type="button" class="btn-zoom" @click="activeChart = 'ecdf_multi'">放大检视 →</button>
          </div>
          <div class="mini-legend">
            <span v-for="cv in ecdfMultiData.curves" :key="cv.label">
              <i :style="{ background: cv.color }"></i>{{ cv.label }}
            </span>
          </div>
          <svg
            :viewBox="`0 0 ${ecdfMultiData.W} ${ecdfMultiData.H}`"
            class="chart-svg"
            style="cursor: crosshair"
            @mousemove="onMcgSvgMove('ecdf_multi', $event, ecdfMultiData.W, ecdfMultiData.H)"
            @mouseleave="onMcgSvgLeave('ecdf_multi')"
          >
            <rect :x="ecdfMultiData.padL" :y="ecdfMultiData.padT" :width="ecdfMultiData.innerW" :height="ecdfMultiData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
            <g v-for="(yt, yi) in ecdfMultiData.yTicks" :key="yi">
              <line :x1="ecdfMultiData.padL" :y1="yt.y" :x2="ecdfMultiData.W - ecdfMultiData.padR" :y2="yt.y" stroke="#e2e8f0" :stroke-dasharray="yt.label === 'P95' ? '4 2' : undefined" />
              <text :x="ecdfMultiData.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="(xt, xi) in ecdfMultiData.xTicks" :key="xi">
              <text :x="xt.x" :y="ecdfMultiData.H - 10" text-anchor="middle" font-size="9.5" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>
            <path v-for="cv in ecdfMultiData.curves" :key="cv.label" :d="cv.path" fill="none" :stroke="cv.color" stroke-width="2.1" />
            <g v-if="ecdfMultiData.crosshair" style="pointer-events: none">
              <line :x1="ecdfMultiData.crosshair.cx" :y1="ecdfMultiData.padT" :x2="ecdfMultiData.crosshair.cx" :y2="ecdfMultiData.padT + ecdfMultiData.innerH" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
              <line :x1="ecdfMultiData.padL" :y1="ecdfMultiData.crosshair.cy" :x2="ecdfMultiData.W - ecdfMultiData.padR" :y2="ecdfMultiData.crosshair.cy" :stroke="ecdfMultiData.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
              <g v-for="pt in ecdfMultiData.crosshair.points" :key="'qe-pt-' + pt.id">
                <circle :cx="ecdfMultiData.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 3.8 : 2.8" :fill="pt.color" stroke="#ffffff" stroke-width="1" />
              </g>
              <rect :x="ecdfMultiData.crosshair.boxX" :y="ecdfMultiData.crosshair.boxY" :width="ecdfMultiData.crosshair.boxW" :height="ecdfMultiData.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
              <text :x="ecdfMultiData.crosshair.boxX + 7" :y="ecdfMultiData.crosshair.boxY + 13" font-size="9" font-weight="700" fill="#0f172a" font-family="Consolas, monospace">{{ ecdfMultiData.crosshair.xHeader }}</text>
              <g v-for="(pt, pi) in ecdfMultiData.crosshair.points" :key="'qe-r-' + pt.id">
                <rect :x="ecdfMultiData.crosshair.boxX + 7" :y="ecdfMultiData.crosshair.boxY + 18.5 + pi * 13.5" width="6" height="6" rx="1" :fill="pt.color" />
                <text :x="ecdfMultiData.crosshair.boxX + 16" :y="ecdfMultiData.crosshair.boxY + 24.5 + pi * 13.5" font-size="8.8" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? pt.color : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
              </g>
            </g>
          </svg>
        </div>
        </div>
      </div>

      <!-- ==================== A2. 实测五维参数对干扰影响剖析（分层：总览排行 ▸ 单参数响应图） ==================== -->
      <div v-else-if="activeChart === 'param_impact' && paramImpactData" class="param-impact-stage">
        <div class="emp-param-subbar">
          <button
            type="button"
            class="ct-btn"
            :class="{ active: empParamFocus === 'ranking' }"
            @click="empParamFocus = 'ranking'"
          >
            敏感度总览
          </button>
          <span class="chb-sep">▸</span>
          <button
            v-for="pn in paramImpactData.allPanels"
            :key="'epb-' + pn.key"
            type="button"
            class="ct-btn"
            :class="{ active: empParamFocus === pn.key }"
            @click="empParamFocus = pn.key as any"
          >
            {{ pn.title.replace(/^\[[A-Z]\]\s*/, '').split(/\s+/)[0] }} ({{ pn.bucketCount }}档)
          </button>
          <button
            type="button"
            class="ct-btn"
            style="margin-left: auto"
            :class="{ active: empParamFocus === 'quad' }"
            @click="empParamFocus = 'quad'"
          >
            四图并排
          </button>
        </div>

        <div v-if="empParamFocus === 'ranking'" class="quad-card" style="padding: 12px 14px">
          <div class="qc-head">
            <strong>实测五维参数干扰分布箱线总览（{{ metricMeta[metricKey].label }} · 点击任一参数进入单维图）</strong>
          </div>
          <svg :viewBox="`0 0 ${paramImpactData.overviewBoxplot.W} ${paramImpactData.overviewBoxplot.H}`" class="chart-svg">
            <rect
              :x="paramImpactData.overviewBoxplot.padL"
              :y="paramImpactData.overviewBoxplot.padT"
              :width="paramImpactData.overviewBoxplot.innerW"
              :height="paramImpactData.overviewBoxplot.innerH"
              fill="#fbfdff"
              stroke="#cbd5e1"
            />
            <g v-for="(xt, xi) in paramImpactData.overviewBoxplot.xTicks" :key="'epx-' + xi">
              <line
                :x1="xt.x"
                :y1="paramImpactData.overviewBoxplot.padT"
                :x2="xt.x"
                :y2="paramImpactData.overviewBoxplot.H - paramImpactData.overviewBoxplot.padB"
                stroke="#e2e8f0"
              />
              <text
                :x="xt.x"
                :y="paramImpactData.overviewBoxplot.H - 10"
                text-anchor="middle"
                font-size="9.5"
                fill="#475569"
                font-family="Consolas, monospace"
              >
                {{ xt.label }}
              </text>
            </g>
            <g
              v-for="row in paramImpactData.overviewBoxplot.rows"
              :key="'epr-' + row.key"
              style="cursor: pointer"
              @click="empParamFocus = row.key as any"
            >
              <text
                :x="paramImpactData.overviewBoxplot.padL - 10"
                :y="row.cy + 4"
                text-anchor="end"
                font-size="10.5"
                font-weight="700"
                fill="#1e293b"
                font-family="Consolas, 'Microsoft YaHei', sans-serif"
              >
                #{{ row.rank }} {{ row.shortTitle }} ({{ row.bucketCount }}档)
              </text>
              <line :x1="row.xMin" :y1="row.cy" :x2="row.xMax" :y2="row.cy" stroke="#475569" stroke-width="1.3" />
              <line :x1="row.xMin" :y1="row.cy - 5" :x2="row.xMin" :y2="row.cy + 5" stroke="#475569" stroke-width="1.3" />
              <rect
                :x="row.xQ1"
                :y="row.cy - 7"
                :width="Math.max(4, row.xQ3 - row.xQ1)"
                height="14"
                rx="2"
                fill="#e6f0ec"
                stroke="#1f6f54"
                stroke-width="1.4"
              />
              <line :x1="row.xMed" :y1="row.cy - 7" :x2="row.xMed" :y2="row.cy + 7" stroke="#0f172a" stroke-width="2.1" />
              <circle v-for="(dx, di) in row.dotXs" :key="di" :cx="dx" :cy="row.cy" r="2.6" fill="#2b4c7e" opacity="0.7" />
              <polygon
                :points="`${row.xMax},${row.cy - 5} ${row.xMax + 5},${row.cy} ${row.xMax},${row.cy + 5} ${row.xMax - 5},${row.cy}`"
                fill="#8b3a3a"
                stroke="#0f172a"
                stroke-width="0.9"
              />
              <text
                :x="paramImpactData.overviewBoxplot.W - paramImpactData.overviewBoxplot.padR + 10"
                :y="row.cy + 4"
                font-size="9.5"
                font-weight="700"
                fill="#1e293b"
                font-family="Consolas, 'Microsoft YaHei', monospace"
              >
                {{ row.summaryText }}
              </text>
            </g>
          </svg>
        </div>

        <div
          v-else
          :class="empParamFocus === 'quad' ? 'quad-grid' : 'single-chart-stage'"
        >
          <div
            v-for="pn in (empParamFocus === 'quad'
              ? paramImpactData.panels
              : paramImpactData.allPanels.filter((p) => p.key === empParamFocus))"
            :key="pn.key"
            class="quad-card"
          >
            <div class="qc-head">
              <strong>{{ pn.title.replace(/^\[[A-Z]\]\s*/, '') }}（已采样 {{ pn.bucketCount }} 档）</strong>
              <div style="display: inline-flex; gap: 6px">
                <button
                  v-if="empParamFocus !== 'quad'"
                  type="button"
                  class="btn-zoom"
                  @click="empParamFocus = 'ranking'"
                >
                  ← 返回总览
                </button>
                <button
                  type="button"
                  class="btn-zoom"
                  @click="lineXMode = pn.xCode; activeChart = 'scaling_line'"
                >
                  按程序拆解 →
                </button>
              </div>
            </div>
            <div class="mini-legend">
              <span><i style="background:#2b4c7e"></i>档位均值 Mean</span>
              <span><i style="background:#7a4b47"></i>档位峰值上界 Max</span>
              <span>★ 浅沙色圆点 = 当前实测干扰最强参数取值</span>
            </div>
            <svg
              :viewBox="`0 0 ${pn.W} ${pn.H}`"
              class="chart-svg"
              style="cursor: crosshair"
              @mousemove="onMcgSvgMove('param_' + pn.key, $event, pn.W, pn.H)"
              @mouseleave="onMcgSvgLeave('param_' + pn.key)"
            >
              <rect :x="pn.padL" :y="pn.padT" :width="pn.innerW" :height="pn.innerH" fill="#fbfdff" stroke="#cbd5e1" />
              <g v-for="(yt, yi) in pn.yTicks" :key="yi">
                <line :x1="pn.padL" :y1="yt.y" :x2="pn.W - pn.padR" :y2="yt.y" stroke="#e2e8f0" />
                <text :x="pn.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
              </g>
              <g v-for="pt in pn.pts" :key="String(pt.k)">
                <line :x1="pt.cx" :y1="pn.padT" :x2="pt.cx" :y2="pn.H - pn.padB" stroke="#f1f5f9" />
                <text :x="pt.cx" :y="pn.H - 11" text-anchor="middle" font-size="9.2" fill="#1e293b" font-weight="600" font-family="Consolas, monospace">{{ pt.label }}</text>
              </g>
              <path v-if="pn.pts.length >= 2" :d="pn.peakPath" fill="none" stroke="#7a4b47" stroke-width="1.5" stroke-dasharray="4 3" />
              <path v-if="pn.pts.length >= 2" :d="pn.meanPath" fill="none" stroke="#2b4c7e" stroke-width="2.1" />
              <g
                v-for="pt in pn.pts"
                :key="'dot-' + String(pt.k)"
                @mouseenter="hoveredTip = `${pn.title}: 参数=${pt.label} (样本n=${pt.count}) → 均值=${fmtMetric(pt.meanV)}, 峰值=${fmtMetric(pt.peakV)}`"
              >
                <line :x1="pt.cx" :y1="pt.cyPeak" :x2="pt.cx" :y2="pt.cyMean" stroke="#94a3b8" stroke-width="1.1" />
                <circle :cx="pt.cx" :cy="pt.cyPeak" r="2.8" fill="#7a4b47" />
                <circle
                  :cx="pt.cx"
                  :cy="pt.cyMean"
                  :r="pt.isBest ? 5.0 : 3.6"
                  :fill="pt.isBest ? '#f3e6c8' : '#2b4c7e'"
                  stroke="#2b4c7e"
                  :stroke-width="pt.isBest ? 2.1 : 1.1"
                />
                <text
                  :x="pt.cx"
                  :y="Math.max(pn.padT + 10, pt.cyMean - 7)"
                  text-anchor="middle"
                  font-size="8.8"
                  font-weight="700"
                  fill="#0f172a"
                  font-family="Consolas, monospace"
                >
                  {{ fmtMetric(pt.meanV) }}
                </text>
              </g>
              <g v-if="pn.crosshair" style="pointer-events: none">
                <line :x1="pn.crosshair.cx" :y1="pn.padT" :x2="pn.crosshair.cx" :y2="pn.padT + pn.innerH" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
                <line :x1="pn.padL" :y1="pn.crosshair.cy" :x2="pn.W - pn.padR" :y2="pn.crosshair.cy" :stroke="pn.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
                <g v-for="pt in pn.crosshair.points" :key="'pi-pt-' + pt.id">
                  <circle :cx="pn.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 3.8 : 2.8" :fill="pt.color" stroke="#ffffff" stroke-width="1" />
                </g>
                <rect :x="pn.crosshair.boxX" :y="pn.crosshair.boxY" :width="pn.crosshair.boxW" :height="pn.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
                <text :x="pn.crosshair.boxX + 6" :y="pn.crosshair.boxY + 13" font-size="8.8" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pn.crosshair.xHeader }}</text>
                <g v-for="(pt, pi) in pn.crosshair.points" :key="'pi-r-' + pt.id">
                  <rect :x="pn.crosshair.boxX + 6" :y="pn.crosshair.boxY + 18.5 + pi * 13.5" width="6" height="6" rx="1" :fill="pt.color" />
                  <text :x="pn.crosshair.boxX + 15" :y="pn.crosshair.boxY + 24.5 + pi * 13.5" font-size="8.7" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? pt.color : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
                </g>
              </g>
            </svg>
          </div>
        </div>
      </div>

      <!-- ==================== B. 单一大图精细检视模式 ==================== -->
      <div v-else class="single-chart-stage">
        <!-- 1. 簇状柱形 + HWM 须线大图 -->
        <template v-if="activeChart === 'grouped_bar' && groupedBarData">
          <div class="mini-legend">
            <span v-for="lg in groupedBarData.seriesLegend" :key="lg.label">
              <i :style="{ background: lg.color }"></i>{{ lg.label }}
            </span>
            <span class="whisker-hint">┃ 柱顶 T 型误差须线代表该组实测最坏高水位上界 (HWM)</span>
          </div>
          <svg :viewBox="`0 0 ${groupedBarData.W} ${groupedBarData.H}`" class="chart-svg large">
            <rect :x="groupedBarData.padL" :y="groupedBarData.padT" :width="groupedBarData.innerW" :height="groupedBarData.innerH" fill="#f9fbfd" stroke="#c5ceda" />
            <g v-for="(yt, i) in groupedBarData.yTicks" :key="i">
              <line v-if="showGridLines" :x1="groupedBarData.padL" :y1="yt.y" :x2="groupedBarData.W - groupedBarData.padR" :y2="yt.y" stroke="#e2e8f0" />
              <text :x="groupedBarData.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="10" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-if="showMeanRefLine">
              <line :x1="groupedBarData.padL" :y1="groupedBarData.meanY" :x2="groupedBarData.W - groupedBarData.padR" :y2="groupedBarData.meanY" stroke="#526071" stroke-width="1.2" stroke-dasharray="4 3" />
              <text :x="groupedBarData.W - groupedBarData.padR - 4" :y="groupedBarData.meanY - 4" text-anchor="end" font-size="9" font-weight="700" fill="#334155" font-family="Consolas, monospace">Mean {{ groupedBarData.meanLabel }}</text>
            </g>
            <g v-for="cl in groupedBarData.positioned" :key="cl.progName">
              <text :x="cl.labelX" :y="groupedBarData.H - 14" text-anchor="middle" font-size="10" fill="#0f172a" font-weight="700" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ cl.shortProg }}</text>
              <template v-for="(b, bi) in cl.rects" :key="bi">
                <g v-if="b" @mouseenter="hoveredTip = `${cl.progName} × ${b.sk} (n=${b.count}): 均值=${fmtMetric(b.meanV)} | 上界=${fmtMetric(b.peakV)}`">
                  <rect :x="b.x" :y="b.y" :width="b.w" :height="b.h" :fill="b.color" :opacity="focusedSeriesKey && focusedSeriesKey !== b.sk && focusedSeriesKey !== cl.shortProg ? 0.32 : 0.9" />
                  <line v-if="b.yPeak < b.y - 1" :x1="b.x + b.w / 2" :y1="b.yPeak" :x2="b.x + b.w / 2" :y2="b.y" stroke="#0f172a" stroke-width="1.3" />
                  <line v-if="b.yPeak < b.y - 1" :x1="b.x + 1" :y1="b.yPeak" :x2="b.x + b.w - 1" :y2="b.yPeak" stroke="#0f172a" stroke-width="1.3" />
                  <text v-if="showValueLabels && b.w >= 12" :x="b.x + b.w / 2" :y="Math.max(groupedBarData.padT + 9, Math.min(b.y, b.yPeak) - 3)" text-anchor="middle" font-size="8.2" fill="#1e293b" font-family="Consolas, monospace">{{ fmtMetric(b.meanV) }}</text>
                </g>
              </template>
            </g>
          </svg>
        </template>

        <!-- 2. 多序列参数梯度响应折线图 -->
        <template v-else-if="activeChart === 'scaling_line' && scalingLineData">
          <div class="mini-legend">
            <span v-for="s in scalingLineData.mappedSeries" :key="s.progName">
              <i :style="{ background: s.color }"></i>{{ s.shortName }}
            </span>
          </div>
          <svg
            :viewBox="`0 0 ${scalingLineData.W} ${scalingLineData.H}`"
            class="chart-svg large"
            style="cursor: crosshair"
            @mousemove="onMcgSvgMove('scaling_line', $event, scalingLineData.W, scalingLineData.H)"
            @mouseleave="onMcgSvgLeave('scaling_line')"
          >
            <rect :x="scalingLineData.padL" :y="scalingLineData.padT" :width="scalingLineData.innerW" :height="scalingLineData.innerH" fill="#f9fbfd" stroke="#c5ceda" />
            <g v-for="(yt, i) in scalingLineData.yTicks" :key="i">
              <line v-if="showGridLines" :x1="scalingLineData.padL" :y1="yt.y" :x2="scalingLineData.W - scalingLineData.padR" :y2="yt.y" stroke="#e2e8f0" />
              <text :x="scalingLineData.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="10" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="(xt, i) in scalingLineData.xTicks" :key="i">
              <line v-if="showGridLines" :x1="xt.x" :y1="scalingLineData.padT" :x2="xt.x" :y2="scalingLineData.padT + scalingLineData.innerH" stroke="#edf2f7" />
              <text :x="xt.x" :y="scalingLineData.H - 12" text-anchor="middle" font-size="10" fill="#1e293b" font-weight="600" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ xt.label }}</text>
            </g>
            <g v-if="showMeanRefLine">
              <line :x1="scalingLineData.padL" :y1="scalingLineData.meanY" :x2="scalingLineData.W - scalingLineData.padR" :y2="scalingLineData.meanY" stroke="#526071" stroke-width="1.2" stroke-dasharray="4 3" />
              <text :x="scalingLineData.W - scalingLineData.padR - 4" :y="scalingLineData.meanY - 4" text-anchor="end" font-size="9" font-weight="700" fill="#334155" font-family="Consolas, monospace">Mean {{ scalingLineData.meanLabel }}</text>
            </g>
            <g v-for="s in scalingLineData.mappedSeries" :key="s.progName" :opacity="focusedSeriesKey && focusedSeriesKey !== s.shortName ? 0.28 : 1">
              <path :d="s.path" fill="none" :stroke="s.color" :stroke-width="focusedSeriesKey === s.shortName ? 3 : 2.2" />
              <g v-for="(pt, pi) in s.coords" :key="pi" @mouseenter="hoveredTip = `${s.progName} @ ${pt.xLabel}: ${fmtMetric(pt.val)}`">
                <circle v-if="s.shapeIdx === 0" :cx="pt.cx" :cy="pt.cy" r="4.2" :fill="s.color" stroke="#fff" stroke-width="1.1" />
                <rect v-else-if="s.shapeIdx === 1" :x="pt.cx - 3.6" :y="pt.cy - 3.6" width="7.2" height="7.2" :fill="s.color" stroke="#fff" stroke-width="1" />
                <polygon v-else-if="s.shapeIdx === 2" :points="`${pt.cx},${pt.cy - 4.8} ${pt.cx + 4.4},${pt.cy + 3.8} ${pt.cx - 4.4},${pt.cy + 3.8}`" :fill="s.color" stroke="#fff" stroke-width="1" />
                <polygon v-else :points="`${pt.cx},${pt.cy - 4.8} ${pt.cx + 4.8},${pt.cy} ${pt.cx},${pt.cy + 4.8} ${pt.cx - 4.8},${pt.cy}`" :fill="s.color" stroke="#fff" stroke-width="1" />
                <text v-if="showValueLabels && (focusedSeriesKey === s.shortName || scalingLineData.mappedSeries.length <= 2)" :x="pt.cx" :y="Math.max(scalingLineData.padT + 10, pt.cy - 7)" text-anchor="middle" font-size="8.5" fill="#1e293b" font-family="Consolas, monospace">{{ fmtMetric(pt.val) }}</text>
              </g>
            </g>
            <g v-if="scalingLineData.crosshair" style="pointer-events: none">
              <line :x1="scalingLineData.crosshair.cx" :y1="scalingLineData.padT" :x2="scalingLineData.crosshair.cx" :y2="scalingLineData.padT + scalingLineData.innerH" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
              <line :x1="scalingLineData.padL" :y1="scalingLineData.crosshair.cy" :x2="scalingLineData.W - scalingLineData.padR" :y2="scalingLineData.crosshair.cy" :stroke="scalingLineData.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
              <g v-for="pt in scalingLineData.crosshair.points" :key="'sl-pt-' + pt.id">
                <circle :cx="scalingLineData.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 4 : 3" :fill="pt.color" stroke="#ffffff" stroke-width="1" />
              </g>
              <rect :x="scalingLineData.crosshair.xPillX" :y="scalingLineData.padT + scalingLineData.innerH + 2" width="72" height="14" rx="2" fill="#1e293b" />
              <text :x="scalingLineData.crosshair.xPillX + 36" :y="scalingLineData.padT + scalingLineData.innerH + 12" text-anchor="middle" font-size="8.5" font-weight="700" fill="#f8fafc" font-family="Consolas, monospace">X={{ scalingLineData.crosshair.xShort }}</text>
              <rect x="2" :y="scalingLineData.crosshair.yPillY" :width="scalingLineData.padL - 5" height="14" rx="2" :fill="scalingLineData.crosshair.color" />
              <text :x="2 + (scalingLineData.padL - 5) / 2" :y="scalingLineData.crosshair.yPillY + 10" text-anchor="middle" font-size="8.3" font-weight="700" fill="#ffffff" font-family="Consolas, monospace">{{ scalingLineData.crosshair.yShort }}</text>
              <rect :x="scalingLineData.crosshair.boxX" :y="scalingLineData.crosshair.boxY" :width="scalingLineData.crosshair.boxW" :height="scalingLineData.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
              <text :x="scalingLineData.crosshair.boxX + 7" :y="scalingLineData.crosshair.boxY + 13" font-size="9" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">{{ scalingLineData.crosshair.xHeader }}</text>
              <g v-for="(pt, pi) in scalingLineData.crosshair.points" :key="'sl-r-' + pt.id">
                <rect :x="scalingLineData.crosshair.boxX + 7" :y="scalingLineData.crosshair.boxY + 18.5 + pi * 13.5" width="6" height="6" rx="1" :fill="pt.color" />
                <text :x="scalingLineData.crosshair.boxX + 16" :y="scalingLineData.crosshair.boxY + 24.5 + pi * 13.5" font-size="8.8" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? pt.color : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
              </g>
            </g>
          </svg>
        </template>

        <!-- 3. 垂直箱线 + 抖动散点分布大图 -->
        <template v-else-if="activeChart === 'boxplot_strip' && boxplotStripData">
          <svg :viewBox="`0 0 ${boxplotStripData.W} ${boxplotStripData.H}`" class="chart-svg large">
            <rect :x="boxplotStripData.padL" :y="boxplotStripData.padT" :width="boxplotStripData.innerW" :height="boxplotStripData.innerH" fill="#f9fbfd" stroke="#c5ceda" />
            <g v-for="(yt, i) in boxplotStripData.yTicks" :key="i">
              <line v-if="showGridLines" :x1="boxplotStripData.padL" :y1="yt.y" :x2="boxplotStripData.W - boxplotStripData.padR" :y2="yt.y" stroke="#e2e8f0" />
              <text :x="boxplotStripData.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="10" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-if="showMeanRefLine">
              <line :x1="boxplotStripData.padL" :y1="boxplotStripData.meanY" :x2="boxplotStripData.W - boxplotStripData.padR" :y2="boxplotStripData.meanY" stroke="#526071" stroke-width="1.2" stroke-dasharray="4 3" />
              <text :x="boxplotStripData.W - boxplotStripData.padR - 4" :y="boxplotStripData.meanY - 4" text-anchor="end" font-size="9" font-weight="700" fill="#334155" font-family="Consolas, monospace">Mean {{ boxplotStripData.meanLabel }}</text>
            </g>
            <g v-for="g in boxplotStripData.groups" :key="g.key" :opacity="focusedSeriesKey && focusedSeriesKey !== g.key ? 0.32 : 1" @mouseenter="hoveredTip = `${g.key} (n=${g.n}): Min=${fmtMetric(g.minV)} | Q1=${fmtMetric(g.q1)} | P50=${fmtMetric(g.med)} | Q3=${fmtMetric(g.q3)} | Max=${fmtMetric(g.maxV)}`">
              <line :x1="g.cx" :y1="g.yMax" :x2="g.cx" :y2="g.yMin" stroke="#475569" stroke-width="1.4" />
              <line :x1="g.cx - g.boxW * 0.35" :y1="g.yMax" :x2="g.cx + g.boxW * 0.35" :y2="g.yMax" stroke="#475569" stroke-width="1.4" />
              <line :x1="g.cx - g.boxW * 0.35" :y1="g.yMin" :x2="g.cx + g.boxW * 0.35" :y2="g.yMin" stroke="#475569" stroke-width="1.4" />
              <rect :x="g.cx - g.boxW / 2" :y="g.yQ3" :width="g.boxW" :height="Math.max(3, g.yQ1 - g.yQ3)" :fill="g.color" fill-opacity="0.18" :stroke="g.color" stroke-width="1.5" />
              <line :x1="g.cx - g.boxW / 2" :y1="g.yMed" :x2="g.cx + g.boxW / 2" :y2="g.yMed" :stroke="g.color" stroke-width="2.4" />
              <polygon :points="`${g.cx},${g.yMean - 4} ${g.cx + 4},${g.yMean} ${g.cx},${g.yMean + 4} ${g.cx - 4},${g.yMean}`" fill="#0f172a" />
              <circle v-for="(d, di) in g.dots" :key="di" :cx="d.x" :cy="d.y" r="2.8" :fill="g.color" opacity="0.78" />
              <text v-if="showValueLabels" :x="g.cx" :y="Math.max(boxplotStripData.padT + 10, g.yMax - 5)" text-anchor="middle" font-size="8.6" font-weight="700" fill="#1e293b" font-family="Consolas, monospace">{{ fmtMetric(g.maxV) }}</text>
              <text :x="g.cx" :y="boxplotStripData.H - 14" text-anchor="middle" font-size="10" fill="#0f172a" font-weight="700" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ g.key }} (n={{ g.n }})</text>
            </g>
          </svg>
        </template>

        <!-- 4. 二维色阶热力图 SVG -->
        <template v-else-if="activeChart === 'heatmap_2d' && heatmapSvgData">
          <svg :viewBox="`0 0 ${heatmapSvgData.W} ${heatmapSvgData.H}`" class="chart-svg large">
            <text
              v-for="(cn, ci) in heatmapSvgData.colNames"
              :key="'hc-' + ci"
              :x="heatmapSvgData.padL + ci * heatmapSvgData.cellW + heatmapSvgData.cellW / 2"
              :y="heatmapSvgData.padT - 10"
              text-anchor="middle"
              font-size="10"
              font-weight="700"
              fill="#1e293b"
              font-family="Consolas, 'Microsoft YaHei', sans-serif"
            >
              {{ cn }}
            </text>
            <text
              v-for="(rn, ri) in heatmapSvgData.rowNames"
              :key="'hr-' + ri"
              :x="heatmapSvgData.padL - 8"
              :y="heatmapSvgData.padT + ri * heatmapSvgData.cellH + 18"
              text-anchor="end"
              font-size="10.2"
              font-weight="700"
              fill="#0f172a"
              font-family="Consolas, 'Microsoft YaHei', sans-serif"
            >
              {{ rn }}
            </text>

            <g
              v-for="c in heatmapSvgData.cells"
              :key="c.key"
              @mouseenter="hoveredTip = `${c.rowLabel} × ${c.colLabel}: ${c.text}`"
            >
              <rect
                :x="c.x"
                :y="c.y"
                :width="heatmapSvgData.cellW"
                :height="heatmapSvgData.cellH"
                :fill="c.fill"
                stroke="#ffffff"
                stroke-width="1.2"
              />
              <text
                :x="c.x + heatmapSvgData.cellW / 2"
                :y="c.y + 18"
                text-anchor="middle"
                font-size="10"
                font-weight="700"
                :fill="c.fg"
                font-family="Consolas, monospace"
              >
                {{ c.text }}
              </text>
            </g>

            <!-- 右侧连续色标卡 (Colorbar) -->
            <rect
              v-for="(st, si) in heatmapSvgData.legendStops"
              :key="'cb-' + si"
              :x="heatmapSvgData.legendX"
              :y="st.y"
              width="12"
              :height="st.h"
              :fill="st.fill"
            />
            <rect
              :x="heatmapSvgData.legendX"
              :y="heatmapSvgData.padT"
              width="12"
              :height="heatmapSvgData.legendH"
              fill="none"
              stroke="#64748b"
            />
            <text :x="heatmapSvgData.legendX + 16" :y="heatmapSvgData.padT + 9" font-size="9.2" fill="#0f172a" font-family="Consolas, monospace">{{ heatmapSvgData.maxLabel }}</text>
            <text :x="heatmapSvgData.legendX + 16" :y="heatmapSvgData.padT + heatmapSvgData.legendH" font-size="9.2" fill="#475569" font-family="Consolas, monospace">{{ heatmapSvgData.minLabel }}</text>
          </svg>
        </template>

        <!-- 5. 多通道敏感度雷达图 -->
        <template v-else-if="activeChart === 'radar_spider' && radarSvgData">
          <svg :viewBox="`0 0 ${radarSvgData.W} ${radarSvgData.H}`" class="chart-svg large" style="max-width: 680px; margin: 0 auto">
            <g v-for="(rg, ri) in radarSvgData.rings" :key="ri">
              <polygon :points="rg.points" fill="none" stroke="#cbd5e1" stroke-width="1" />
              <text :x="radarSvgData.cx + 4" :y="radarSvgData.cy - 96 * rg.ratio + 9" font-size="8.8" fill="#64748b" font-family="Consolas, monospace">{{ rg.valLabel }}</text>
            </g>
            <g v-for="(sp, si) in radarSvgData.spokes" :key="si">
              <line :x1="radarSvgData.cx" :y1="radarSvgData.cy" :x2="sp.x2" :y2="sp.y2" stroke="#cbd5e1" />
              <text :x="sp.lx" :y="sp.ly + 3.5" text-anchor="middle" font-size="10.2" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ sp.label }}</text>
            </g>
            <g v-for="pg in radarSvgData.polygons" :key="pg.progName">
              <polygon :points="pg.points" :fill="pg.color" fill-opacity="0.14" :stroke="pg.color" stroke-width="2.2" />
              <circle
                v-for="(nd, ni) in pg.nodes"
                :key="ni"
                :cx="nd.x"
                :cy="nd.y"
                r="3.6"
                :fill="pg.color"
                stroke="#fff"
                @mouseenter="hoveredTip = `${pg.progName} [${nd.axis}]: ${fmtMetric(nd.val)}`"
              />
            </g>
            <g v-for="(pg, pi) in radarSvgData.polygons" :key="'rl-' + pi">
              <rect x="372" :y="34 + pi * 24" width="12" height="12" :fill="pg.color" />
              <text x="390" :y="44 + pi * 24" font-size="10.5" fill="#0f172a" font-weight="700" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ pg.shortName }}</text>
            </g>
          </svg>
        </template>

        <!-- 6. 时序构成分解堆叠图 -->
        <template v-else-if="activeChart === 'stacked_decomp' && stackedDecompData">
          <div class="mini-legend">
            <span><i style="background:#3d6b66"></i>单核计算基线 T<sub>solo</sub></span>
            <span><i style="background:#7b8794"></i>同步调度开销 O<sub>sched</sub></span>
            <span><i style="background:#2b4c7e"></i>平均共享存储争用停顿 ΔT<sub>net</sub></span>
            <span><i style="background:#7a4b47"></i>最坏尾部展宽 (HWM - Mean)</span>
          </div>
          <svg :viewBox="`0 0 ${stackedDecompData.W} ${stackedDecompData.H}`" class="chart-svg large">
            <rect :x="stackedDecompData.padL" :y="stackedDecompData.padT" :width="stackedDecompData.innerW" :height="stackedDecompData.H - stackedDecompData.padT - stackedDecompData.padB" fill="#fbfdff" stroke="#cbd5e1" />
            <g v-for="(xt, i) in stackedDecompData.xTicks" :key="i">
              <line :x1="xt.x" :y1="stackedDecompData.padT" :x2="xt.x" :y2="stackedDecompData.H - stackedDecompData.padB" stroke="#e2e8f0" />
              <text :x="xt.x" :y="stackedDecompData.H - 8" text-anchor="middle" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>
            <g
              v-for="b in stackedDecompData.bars"
              :key="b.uid"
              @mouseenter="hoveredTip = `${b.label}: Solo=${b.soloMs}ms | O=${b.ovhMs}ms | ΔT=+${b.netMs}ms (${b.netSharePct}%) | HWM=${b.hwmMs}ms`"
            >
              <text :x="stackedDecompData.padL - 7" :y="b.y + 12" text-anchor="end" font-size="9.8" fill="#1e293b" font-weight="600" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ b.label }}</text>
              <rect :x="stackedDecompData.padL" :y="b.y" :width="b.wSolo" :height="b.h" fill="#3d6b66" />
              <rect :x="stackedDecompData.padL + b.wSolo" :y="b.y" :width="b.wOvh" :height="b.h" fill="#7b8794" />
              <rect :x="stackedDecompData.padL + b.wSolo + b.wOvh" :y="b.y" :width="b.wNet" :height="b.h" fill="#2b4c7e" />
              <rect :x="stackedDecompData.padL + b.wSolo + b.wOvh + b.wNet" :y="b.y" :width="b.wTail" :height="b.h" fill="#7a4b47" />
              <text :x="stackedDecompData.W - stackedDecompData.padR + 6" :y="b.y + 12" font-size="9.5" font-weight="700" fill="#0f172a" font-family="Consolas, monospace">
                {{ stackedNormalized ? `ΔT ${b.netSharePct}%` : `${b.hwmMs.toFixed(1)}ms` }}
              </text>
            </g>
          </svg>
        </template>

        <!-- 7. 多分组 ECDF 阶梯曲线大图 -->
        <template v-else-if="activeChart === 'ecdf_multi' && ecdfMultiData">
          <div class="mini-legend">
            <span v-for="cv in ecdfMultiData.curves" :key="cv.label">
              <i :style="{ background: cv.color }"></i>{{ cv.label }}
            </span>
          </div>
          <svg
            :viewBox="`0 0 ${ecdfMultiData.W} ${ecdfMultiData.H}`"
            class="chart-svg large"
            style="max-width: 720px; margin: 0 auto; cursor: crosshair"
            @mousemove="onMcgSvgMove('ecdf_multi', $event, ecdfMultiData.W, ecdfMultiData.H)"
            @mouseleave="onMcgSvgLeave('ecdf_multi')"
          >
            <rect :x="ecdfMultiData.padL" :y="ecdfMultiData.padT" :width="ecdfMultiData.innerW" :height="ecdfMultiData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
            <g v-for="(yt, yi) in ecdfMultiData.yTicks" :key="yi">
              <line :x1="ecdfMultiData.padL" :y1="yt.y" :x2="ecdfMultiData.W - ecdfMultiData.padR" :y2="yt.y" stroke="#e2e8f0" :stroke-dasharray="yt.label === 'P95' || yt.label === 'P50' ? '4 2' : undefined" />
              <text :x="ecdfMultiData.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9.8" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="(xt, xi) in ecdfMultiData.xTicks" :key="xi">
              <line :x1="xt.x" :y1="ecdfMultiData.padT" :x2="xt.x" :y2="ecdfMultiData.padT + ecdfMultiData.innerH" stroke="#edf2f7" />
              <text :x="xt.x" :y="ecdfMultiData.H - 10" text-anchor="middle" font-size="9.8" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>
            <path v-for="cv in ecdfMultiData.curves" :key="cv.label" :d="cv.path" fill="none" :stroke="cv.color" stroke-width="2.3" />
            <g v-if="ecdfMultiData.crosshair" style="pointer-events: none">
              <line :x1="ecdfMultiData.crosshair.cx" :y1="ecdfMultiData.padT" :x2="ecdfMultiData.crosshair.cx" :y2="ecdfMultiData.padT + ecdfMultiData.innerH" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
              <line :x1="ecdfMultiData.padL" :y1="ecdfMultiData.crosshair.cy" :x2="ecdfMultiData.W - ecdfMultiData.padR" :y2="ecdfMultiData.crosshair.cy" :stroke="ecdfMultiData.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
              <g v-for="pt in ecdfMultiData.crosshair.points" :key="'le-pt-' + pt.id">
                <circle :cx="ecdfMultiData.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 4 : 3" :fill="pt.color" stroke="#ffffff" stroke-width="1" />
              </g>
              <rect :x="ecdfMultiData.crosshair.boxX" :y="ecdfMultiData.crosshair.boxY" :width="ecdfMultiData.crosshair.boxW" :height="ecdfMultiData.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
              <text :x="ecdfMultiData.crosshair.boxX + 7" :y="ecdfMultiData.crosshair.boxY + 13" font-size="9" font-weight="700" fill="#0f172a" font-family="Consolas, monospace">{{ ecdfMultiData.crosshair.xHeader }}</text>
              <g v-for="(pt, pi) in ecdfMultiData.crosshair.points" :key="'le-r-' + pt.id">
                <rect :x="ecdfMultiData.crosshair.boxX + 7" :y="ecdfMultiData.crosshair.boxY + 18.5 + pi * 13.5" width="6" height="6" rx="1" :fill="pt.color" />
                <text :x="ecdfMultiData.crosshair.boxX + 16" :y="ecdfMultiData.crosshair.boxY + 24.5 + pi * 13.5" font-size="8.8" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? pt.color : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
              </g>
            </g>
          </svg>
        </template>

        <!-- 8. 气泡散点与帕累托上界包络前沿 -->
        <template v-else-if="activeChart === 'bubble_pareto' && bubbleParetoData">
          <div class="mini-legend">
            <span>气泡半径 ∝ 激活干扰核数 (1C~3C+)</span>
            <span class="whisker-hint">━ 虚折线代表帕累托最坏减速上包络前沿 (Pareto Upper Frontier)</span>
          </div>
          <svg
            :viewBox="`0 0 ${bubbleParetoData.W} ${bubbleParetoData.H}`"
            class="chart-svg large"
            style="cursor: crosshair"
            @mousemove="onMcgSvgMove('bubble_pareto', $event, bubbleParetoData.W, bubbleParetoData.H)"
            @mouseleave="onMcgSvgLeave('bubble_pareto')"
          >
            <rect :x="bubbleParetoData.padL" :y="bubbleParetoData.padT" :width="bubbleParetoData.innerW" :height="bubbleParetoData.innerH" fill="#f9fbfd" stroke="#c5ceda" />
            <g v-for="(yt, i) in bubbleParetoData.yTicks" :key="i">
              <line v-if="showGridLines" :x1="bubbleParetoData.padL" :y1="yt.y" :x2="bubbleParetoData.W - bubbleParetoData.padR" :y2="yt.y" stroke="#e2e8f0" />
              <text :x="bubbleParetoData.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="9.8" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="(xt, i) in bubbleParetoData.xTicks" :key="i">
              <line v-if="showGridLines" :x1="xt.x" :y1="bubbleParetoData.padT" :x2="xt.x" :y2="bubbleParetoData.padT + bubbleParetoData.innerH" stroke="#edf2f7" />
              <text :x="xt.x" :y="bubbleParetoData.H - 10" text-anchor="middle" font-size="9.8" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>
            <g v-if="showMeanRefLine">
              <line :x1="bubbleParetoData.padL" :y1="bubbleParetoData.meanY" :x2="bubbleParetoData.W - bubbleParetoData.padR" :y2="bubbleParetoData.meanY" stroke="#526071" stroke-width="1.2" stroke-dasharray="4 3" />
              <text :x="bubbleParetoData.W - bubbleParetoData.padR - 4" :y="bubbleParetoData.meanY - 4" text-anchor="end" font-size="9" font-weight="700" fill="#334155" font-family="Consolas, monospace">Mean {{ bubbleParetoData.meanLabel }}</text>
            </g>
            <path :d="bubbleParetoData.paretoPath" fill="none" stroke="#7a4b47" stroke-width="1.8" stroke-dasharray="5 3" />
            <circle
              v-for="(p, pi) in bubbleParetoData.pts"
              :key="pi"
              :cx="p.cx"
              :cy="p.cy"
              :r="p.rad"
              :fill="p.color"
              fill-opacity="0.72"
              stroke="#ffffff"
              stroke-width="1.1"
              @mouseenter="hoveredTip = `${p.row.program_name} × ${p.row.config_label} (${p.row.active_cores}C): X=${p.xv}, Y=${fmtMetric(p.yv)}`"
            />
            <g v-if="bubbleParetoData.crosshair" style="pointer-events: none">
              <line :x1="bubbleParetoData.crosshair.cx" :y1="bubbleParetoData.padT" :x2="bubbleParetoData.crosshair.cx" :y2="bubbleParetoData.padT + bubbleParetoData.innerH" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
              <line :x1="bubbleParetoData.padL" :y1="bubbleParetoData.crosshair.cy" :x2="bubbleParetoData.W - bubbleParetoData.padR" :y2="bubbleParetoData.crosshair.cy" :stroke="bubbleParetoData.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
              <circle :cx="bubbleParetoData.crosshair.cx" :cy="bubbleParetoData.crosshair.cy" r="5" fill="none" :stroke="bubbleParetoData.crosshair.color" stroke-width="1.8" />
              <rect :x="bubbleParetoData.crosshair.boxX" :y="bubbleParetoData.crosshair.boxY" :width="bubbleParetoData.crosshair.boxW" :height="bubbleParetoData.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
              <text :x="bubbleParetoData.crosshair.boxX + 7" :y="bubbleParetoData.crosshair.boxY + 13" font-size="9" font-weight="700" fill="#0f172a" font-family="Consolas, monospace">X = {{ bubbleParetoData.crosshair.xLabel }}</text>
              <text :x="bubbleParetoData.crosshair.boxX + 7" :y="bubbleParetoData.crosshair.boxY + 26" font-size="9.1" font-weight="700" :fill="bubbleParetoData.crosshair.color" font-family="Consolas, 'Microsoft YaHei', monospace">Y = {{ bubbleParetoData.crosshair.yLabel }}</text>
              <text :x="bubbleParetoData.crosshair.boxX + 7" :y="bubbleParetoData.crosshair.boxY + 38" font-size="8.4" fill="#475569" font-family="Consolas, 'Microsoft YaHei', monospace">{{ bubbleParetoData.crosshair.subLabel }}</text>
            </g>
          </svg>
        </template>

        <!-- 9. 对数尾部超越概率图 (Log10 CCDF / pWCET Exceedance) -->
        <template v-else-if="activeChart === 'ccdf_tail' && ccdfTailData">
          <div class="mini-legend">
            <span v-for="cv in ccdfTailData.curves" :key="cv.keyName">
              <i :style="{ background: cv.color }"></i>{{ cv.label }}
            </span>
            <span class="whisker-hint">
              ┃ 红色虚线 = 时限阈值 {{ ccdfTailData.thresholdLabel }}（总超限 {{ ccdfTailData.totalExceed }}/{{ effectiveRows.length }} 条 · {{ ccdfTailData.totalExceedPct }}%）
            </span>
          </div>
          <svg
            :viewBox="`0 0 ${ccdfTailData.W} ${ccdfTailData.H}`"
            class="chart-svg large"
            style="cursor: crosshair"
            @mousemove="onMcgSvgMove('ccdf_tail', $event, ccdfTailData.W, ccdfTailData.H)"
            @mouseleave="onMcgSvgLeave('ccdf_tail')"
          >
            <rect :x="ccdfTailData.padL" :y="ccdfTailData.padT" :width="ccdfTailData.innerW" :height="ccdfTailData.innerH" fill="#f9fbfd" stroke="#c5ceda" />
            <g v-for="(yt, yi) in ccdfTailData.yTicks" :key="yi">
              <line v-if="showGridLines || yt.major" :x1="ccdfTailData.padL" :y1="yt.y" :x2="ccdfTailData.W - ccdfTailData.padR" :y2="yt.y" :stroke="yt.major ? '#cbd5e1' : '#e8eef5'" :stroke-dasharray="yt.major ? '4 2' : undefined" />
              <text :x="ccdfTailData.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" :font-weight="yt.major ? '700' : '500'" :fill="yt.major ? '#1e293b' : '#475569'" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="(xt, xi) in ccdfTailData.xTicks" :key="xi">
              <line v-if="showGridLines" :x1="xt.x" :y1="ccdfTailData.padT" :x2="xt.x" :y2="ccdfTailData.padT + ccdfTailData.innerH" stroke="#edf2f7" />
              <text :x="xt.x" :y="ccdfTailData.H - 12" text-anchor="middle" font-size="10" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>
            <!-- 时限阈值竖向警戒标尺 -->
            <line :x1="ccdfTailData.thresholdSvgX" :y1="ccdfTailData.padT" :x2="ccdfTailData.thresholdSvgX" :y2="ccdfTailData.padT + ccdfTailData.innerH" stroke="#8c3f39" stroke-width="1.7" stroke-dasharray="5 3" />
            <text :x="Math.min(ccdfTailData.W - ccdfTailData.padR - 4, ccdfTailData.thresholdSvgX + 5)" :y="ccdfTailData.padT + 13" font-size="9.5" font-weight="700" fill="#8c3f39" font-family="Consolas, 'Microsoft YaHei', monospace">
              时限 {{ ccdfTailData.thresholdLabel }} (超限 {{ ccdfTailData.totalExceedPct }}%)
            </text>
            <!-- 各序列对数互补累积生存阶梯曲线 -->
            <g v-for="cv in ccdfTailData.curves" :key="cv.keyName" :opacity="focusedSeriesKey && focusedSeriesKey !== cv.keyName ? 0.25 : 1">
              <path :d="cv.path" fill="none" :stroke="cv.color" :stroke-width="focusedSeriesKey === cv.keyName ? 3 : 2.2" />
              <circle
                v-for="(d, di) in cv.dots"
                :key="di"
                :cx="d.cx"
                :cy="d.cy"
                r="2.6"
                :fill="cv.color"
                opacity="0.82"
                @mouseenter="hoveredTip = `[pWCET] ${cv.keyName}: 指标=${fmtMetric(d.val)} · 超越概率 P(Y>${fmtMetric(d.val)}) ≈ ${d.probPct}%`"
              />
            </g>
            <g v-if="ccdfTailData.crosshair" style="pointer-events: none">
              <line :x1="ccdfTailData.crosshair.cx" :y1="ccdfTailData.padT" :x2="ccdfTailData.crosshair.cx" :y2="ccdfTailData.padT + ccdfTailData.innerH" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
              <line :x1="ccdfTailData.padL" :y1="ccdfTailData.crosshair.cy" :x2="ccdfTailData.W - ccdfTailData.padR" :y2="ccdfTailData.crosshair.cy" :stroke="ccdfTailData.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
              <g v-for="pt in ccdfTailData.crosshair.points" :key="'cc-pt-' + pt.id">
                <circle :cx="ccdfTailData.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 4 : 3" :fill="pt.color" stroke="#ffffff" stroke-width="1" />
              </g>
              <rect :x="ccdfTailData.crosshair.boxX" :y="ccdfTailData.crosshair.boxY" :width="ccdfTailData.crosshair.boxW" :height="ccdfTailData.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
              <text :x="ccdfTailData.crosshair.boxX + 7" :y="ccdfTailData.crosshair.boxY + 13" font-size="9" font-weight="700" fill="#0f172a" font-family="Consolas, monospace">{{ ccdfTailData.crosshair.xHeader }}</text>
              <g v-for="(pt, pi) in ccdfTailData.crosshair.points" :key="'cc-r-' + pt.id">
                <rect :x="ccdfTailData.crosshair.boxX + 7" :y="ccdfTailData.crosshair.boxY + 18.5 + pi * 13.5" width="6" height="6" rx="1" :fill="pt.color" />
                <text :x="ccdfTailData.crosshair.boxX + 16" :y="ccdfTailData.crosshair.boxY + 24.5 + pi * 13.5" font-size="8.8" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? pt.color : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} 超越率 = {{ pt.yFmt }}</text>
              </g>
            </g>
          </svg>
        </template>

        <!-- 10. 单核→并发均值→P95→最坏上界哑铃区间与时限裕度图 -->
        <template v-else-if="activeChart === 'dumbbell_span' && dumbbellSpanData">
          <div class="mini-legend">
            <span><i style="background:#3d6b66"></i>● 单核基线 Solo</span>
            <span><i style="background:#2b4c7e"></i>■ 并发稳态均值 Mean</span>
            <span><i style="background:#b07d3b"></i>▲ P95 高分位</span>
            <span><i style="background:#8c3f39"></i>◆ 单轮最坏 HWM</span>
            <span class="whisker-hint">
              时限达标：<strong>{{ dumbbellSpanData.passCount }} / {{ dumbbellSpanData.totalCount }}</strong> 项（时限倍率 {{ deadlineMult.toFixed(1) }}× T<sub>solo</sub>）
            </span>
          </div>
          <svg :viewBox="`0 0 ${dumbbellSpanData.W} ${dumbbellSpanData.H}`" class="chart-svg large">
            <rect :x="dumbbellSpanData.padL" :y="dumbbellSpanData.padT" :width="dumbbellSpanData.innerW" :height="dumbbellSpanData.H - dumbbellSpanData.padT - dumbbellSpanData.padB" fill="#f9fbfd" stroke="#c5ceda" />
            <g v-for="(xt, xi) in dumbbellSpanData.xTicks" :key="xi">
              <line v-if="showGridLines" :x1="xt.x" :y1="dumbbellSpanData.padT" :x2="xt.x" :y2="dumbbellSpanData.H - dumbbellSpanData.padB" stroke="#e2e8f0" />
              <text :x="xt.x" :y="dumbbellSpanData.H - 9" text-anchor="middle" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>
            <g v-if="dumbbellSpanData.budgetLineX !== null">
              <line :x1="dumbbellSpanData.budgetLineX" :y1="dumbbellSpanData.padT" :x2="dumbbellSpanData.budgetLineX" :y2="dumbbellSpanData.H - dumbbellSpanData.padB" stroke="#8c3f39" stroke-width="1.6" stroke-dasharray="5 3" />
              <text :x="dumbbellSpanData.budgetLineX + 4" :y="dumbbellSpanData.padT - 6" font-size="9.2" font-weight="700" fill="#8c3f39" font-family="Consolas, 'Microsoft YaHei', monospace">{{ dumbbellSpanData.budgetLineLabel }}</text>
            </g>
            <g
              v-for="r in dumbbellSpanData.rows"
              :key="r.id"
              @mouseenter="hoveredTip = r.tip"
            >
              <line :x1="dumbbellSpanData.padL" :y1="r.cy" :x2="dumbbellSpanData.W - dumbbellSpanData.padR" :y2="r.cy" stroke="#eef2f7" />
              <text :x="dumbbellSpanData.padL - 8" :y="r.cy + 3.5" text-anchor="end" font-size="9.6" font-weight="600" fill="#1e293b" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ r.label }}</text>
              <!-- 若为绝对 ms 标尺，逐行标出该任务专属时限竖短刻度 -->
              <line v-if="!dumbbellSpanData.isRatio" :x1="r.xBudget" :y1="r.cy - 6" :x2="r.xBudget" :y2="r.cy + 6" stroke="#8c3f39" stroke-width="1.6" />
              <!-- 三段区间连杆：Solo→Mean 稳态段 / Mean→P95 分位段 / P95→HWM 长尾突刺段 -->
              <line :x1="r.xSolo" :y1="r.cy" :x2="r.xMean" :y2="r.cy" stroke="#2b4c7e" stroke-width="3.6" stroke-linecap="round" />
              <line :x1="r.xMean" :y1="r.cy" :x2="r.xP95" :y2="r.cy" stroke="#b07d3b" stroke-width="2.4" />
              <line :x1="r.xP95" :y1="r.cy" :x2="r.xHwm" :y2="r.cy" stroke="#8c3f39" stroke-width="1.6" stroke-dasharray="3 2" />
              <!-- 四大关键分位锚点 -->
              <circle :cx="r.xSolo" :cy="r.cy" r="3.6" fill="#3d6b66" stroke="#ffffff" stroke-width="1" />
              <rect :x="r.xMean - 3" :y="r.cy - 3" width="6" height="6" fill="#2b4c7e" stroke="#ffffff" stroke-width="0.9" />
              <polygon :points="`${r.xP95},${r.cy - 3.8} ${r.xP95 + 3.5},${r.cy + 3} ${r.xP95 - 3.5},${r.cy + 3}`" fill="#b07d3b" />
              <polygon :points="`${r.xHwm},${r.cy - 4.6} ${r.xHwm + 4.6},${r.cy} ${r.xHwm},${r.cy + 4.6} ${r.xHwm - 4.6},${r.cy}`" :fill="r.overrun ? '#b91c1c' : '#8c3f39'" stroke="#ffffff" stroke-width="0.9" />
              <text
                :x="dumbbellSpanData.W - dumbbellSpanData.padR + 7"
                :y="r.cy + 3.5"
                font-size="9.2"
                font-weight="700"
                :fill="r.overrun ? '#991b1b' : '#1f6f54'"
                font-family="Consolas, 'Microsoft YaHei', monospace"
              >
                {{ r.marginText }}
              </text>
            </g>
          </svg>
        </template>

        <!-- 11. 减速-抖动确定性四象限图 (Mean Slowdown × Tail Jitter 4-Quadrant) -->
        <template v-else-if="activeChart === 'jitter_quadrant' && jitterQuadrantData">
          <div class="mini-legend">
            <span>横轴 X = 稳态平均减速比 IF (×)</span>
            <span>纵轴 Y = {{ jitterQuadrantData.yAxisName }}</span>
            <span class="whisker-hint">
              分界线：IF={{ jitterQuadrantData.xSplit.toFixed(2) }}× · 抖动={{ jitterQuadrantData.ySplit.toFixed(1) }}%
            </span>
          </div>
          <svg
            :viewBox="`0 0 ${jitterQuadrantData.W} ${jitterQuadrantData.H}`"
            class="chart-svg large"
            style="cursor: crosshair"
            @mousemove="onMcgSvgMove('jitter_quadrant', $event, jitterQuadrantData.W, jitterQuadrantData.H)"
            @mouseleave="onMcgSvgLeave('jitter_quadrant')"
          >
            <!-- 四象限低眩光工程底色 -->
            <rect :x="jitterQuadrantData.padL" :y="jitterQuadrantData.sy" :width="jitterQuadrantData.sx - jitterQuadrantData.padL" :height="jitterQuadrantData.padT + jitterQuadrantData.innerH - jitterQuadrantData.sy" fill="#f1f8f4" />
            <rect :x="jitterQuadrantData.sx" :y="jitterQuadrantData.sy" :width="jitterQuadrantData.padL + jitterQuadrantData.innerW - jitterQuadrantData.sx" :height="jitterQuadrantData.padT + jitterQuadrantData.innerH - jitterQuadrantData.sy" fill="#f2f6fb" />
            <rect :x="jitterQuadrantData.padL" :y="jitterQuadrantData.padT" :width="jitterQuadrantData.sx - jitterQuadrantData.padL" :height="jitterQuadrantData.sy - jitterQuadrantData.padT" fill="#fdf8ef" />
            <rect :x="jitterQuadrantData.sx" :y="jitterQuadrantData.padT" :width="jitterQuadrantData.padL + jitterQuadrantData.innerW - jitterQuadrantData.sx" :height="jitterQuadrantData.sy - jitterQuadrantData.padT" fill="#fcf2f1" />
            <rect :x="jitterQuadrantData.padL" :y="jitterQuadrantData.padT" :width="jitterQuadrantData.innerW" :height="jitterQuadrantData.innerH" fill="none" stroke="#c5ceda" />

            <g v-for="(yt, i) in jitterQuadrantData.yTicks" :key="i">
              <line v-if="showGridLines" :x1="jitterQuadrantData.padL" :y1="yt.y" :x2="jitterQuadrantData.W - jitterQuadrantData.padR" :y2="yt.y" stroke="rgba(148,163,184,0.25)" />
              <text :x="jitterQuadrantData.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="9.6" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="(xt, i) in jitterQuadrantData.xTicks" :key="i">
              <line v-if="showGridLines" :x1="xt.x" :y1="jitterQuadrantData.padT" :x2="xt.x" :y2="jitterQuadrantData.padT + jitterQuadrantData.innerH" stroke="rgba(148,163,184,0.25)" />
              <text :x="xt.x" :y="jitterQuadrantData.H - 11" text-anchor="middle" font-size="9.6" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>

            <!-- 象限分界十字线与工程诊断角标 -->
            <line :x1="jitterQuadrantData.sx" :y1="jitterQuadrantData.padT" :x2="jitterQuadrantData.sx" :y2="jitterQuadrantData.padT + jitterQuadrantData.innerH" stroke="#475569" stroke-width="1.3" stroke-dasharray="5 3" />
            <line :x1="jitterQuadrantData.padL" :y1="jitterQuadrantData.sy" :x2="jitterQuadrantData.W - jitterQuadrantData.padR" :y2="jitterQuadrantData.sy" stroke="#475569" stroke-width="1.3" stroke-dasharray="5 3" />

            <text :x="jitterQuadrantData.padL + 8" :y="jitterQuadrantData.padT + jitterQuadrantData.innerH - 8" font-size="9.5" font-weight="700" fill="#1f6f54" font-family="Consolas, 'Microsoft YaHei', sans-serif">
              Ⅰ 高确定性理想区 (低减速·低抖动, n={{ jitterQuadrantData.qCounts.q1 }})
            </text>
            <text :x="jitterQuadrantData.W - jitterQuadrantData.padR - 8" :y="jitterQuadrantData.padT + jitterQuadrantData.innerH - 8" text-anchor="end" font-size="9.5" font-weight="700" fill="#2b4c7e" font-family="Consolas, 'Microsoft YaHei', sans-serif">
              Ⅱ 稳态慢速可预算区 (高减速·低抖动→静态放宽预算, n={{ jitterQuadrantData.qCounts.q2 }})
            </text>
            <text :x="jitterQuadrantData.padL + 8" :y="jitterQuadrantData.padT + 14" font-size="9.5" font-weight="700" fill="#9a6720" font-family="Consolas, 'Microsoft YaHei', sans-serif">
              Ⅲ 偶发长尾毛刺区 (均值正常·尾部突刺易漏检, n={{ jitterQuadrantData.qCounts.q3 }})
            </text>
            <text :x="jitterQuadrantData.W - jitterQuadrantData.padR - 8" :y="jitterQuadrantData.padT + 14" text-anchor="end" font-size="9.5" font-weight="700" fill="#8c3f39" font-family="Consolas, 'Microsoft YaHei', sans-serif">
              Ⅳ 失控争用禁区 (高减速·强抖动→需硬件/OS隔离, n={{ jitterQuadrantData.qCounts.q4 }})
            </text>

            <circle
              v-for="(p, pi) in jitterQuadrantData.pts"
              :key="pi"
              :cx="p.cx"
              :cy="p.cy"
              :r="p.rad"
              :fill="p.color"
              fill-opacity="0.76"
              stroke="#ffffff"
              stroke-width="1.1"
              @mouseenter="hoveredTip = `${p.row.program_name} × ${p.row.config_label} (${p.row.active_cores}C): 平均IF=${p.xv.toFixed(2)}× | 抖动=${p.yv.toFixed(1)}% | HWM=${p.row.hwm_if.toFixed(2)}×`"
            />

            <g v-if="jitterQuadrantData.crosshair" style="pointer-events: none">
              <line :x1="jitterQuadrantData.crosshair.cx" :y1="jitterQuadrantData.padT" :x2="jitterQuadrantData.crosshair.cx" :y2="jitterQuadrantData.padT + jitterQuadrantData.innerH" stroke="#334155" stroke-width="1.1" stroke-dasharray="3 2" />
              <line :x1="jitterQuadrantData.padL" :y1="jitterQuadrantData.crosshair.cy" :x2="jitterQuadrantData.W - jitterQuadrantData.padR" :y2="jitterQuadrantData.crosshair.cy" :stroke="jitterQuadrantData.crosshair.color" stroke-width="1.1" stroke-dasharray="3 2" />
              <circle :cx="jitterQuadrantData.crosshair.cx" :cy="jitterQuadrantData.crosshair.cy" r="6" fill="none" :stroke="jitterQuadrantData.crosshair.color" stroke-width="2" />
              <rect :x="jitterQuadrantData.crosshair.boxX" :y="jitterQuadrantData.crosshair.boxY" :width="jitterQuadrantData.crosshair.boxW" :height="jitterQuadrantData.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
              <text :x="jitterQuadrantData.crosshair.boxX + 7" :y="jitterQuadrantData.crosshair.boxY + 13" font-size="9" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">{{ jitterQuadrantData.crosshair.title }}</text>
              <text :x="jitterQuadrantData.crosshair.boxX + 7" :y="jitterQuadrantData.crosshair.boxY + 26" font-size="8.8" fill="#334155" font-family="Consolas, 'Microsoft YaHei', monospace">{{ jitterQuadrantData.crosshair.line1 }}</text>
              <text :x="jitterQuadrantData.crosshair.boxX + 7" :y="jitterQuadrantData.crosshair.boxY + 39" font-size="8.8" font-weight="700" :fill="jitterQuadrantData.crosshair.color" font-family="Consolas, 'Microsoft YaHei', monospace">{{ jitterQuadrantData.crosshair.line2 }}</text>
            </g>
          </svg>
        </template>

        <!-- 12. 时限达标率曲线与周期任务 CPU 利用率膨胀图 -->
        <template v-else-if="activeChart === 'sched_headroom' && schedHeadroomData">
          <template v-if="schedSubMode === 'pass_curve'">
            <div class="mini-legend">
              <span><i style="background:#8c3f39"></i><strong>全体 HWM 最坏上界达标率</strong></span>
              <span><i style="background:#3d6b66"></i>全体稳态均值达标率 (虚线)</span>
              <span><i style="background:rgba(184,98,75,0.28)"></i>阴影带 = 均值达标但长尾超时误判盲区</span>
              <span class="whisker-hint">
                95% 达标需 <strong>{{ schedHeadroomData.alpha95 }}×</strong> · 100% 零超时需 <strong>{{ schedHeadroomData.alpha100 }}×</strong> T<sub>solo</sub>
              </span>
            </div>
            <svg
              :viewBox="`0 0 ${schedHeadroomData.W} ${schedHeadroomData.H}`"
              class="chart-svg large"
              style="cursor: crosshair"
              @mousemove="onMcgSvgMove('sched_pass', $event, schedHeadroomData.W, schedHeadroomData.H)"
              @mouseleave="onMcgSvgLeave('sched_pass')"
            >
              <rect :x="schedHeadroomData.padL" :y="schedHeadroomData.padT" :width="schedHeadroomData.innerW" :height="schedHeadroomData.innerH" fill="#f9fbfd" stroke="#c5ceda" />
              <g v-for="(yt, yi) in schedHeadroomData.passYTicks" :key="yi">
                <line :x1="schedHeadroomData.padL" :y1="yt.y" :x2="schedHeadroomData.W - schedHeadroomData.padR" :y2="yt.y" :stroke="yt.major ? '#cbd5e1' : '#e8eef5'" :stroke-dasharray="yt.major ? '4 2' : undefined" />
                <text :x="schedHeadroomData.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" :font-weight="yt.major ? '700' : '500'" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
              </g>
              <g v-for="(xt, xi) in schedHeadroomData.passXTicks" :key="xi">
                <line v-if="showGridLines" :x1="xt.x" :y1="schedHeadroomData.padT" :x2="xt.x" :y2="schedHeadroomData.padT + schedHeadroomData.innerH" stroke="#edf2f7" />
                <text :x="xt.x" :y="schedHeadroomData.H - 11" text-anchor="middle" font-size="9.8" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
              </g>
              <polygon :points="schedHeadroomData.blindBandPolygon" fill="rgba(184, 98, 75, 0.14)" />
              <!-- 各分组细线 -->
              <path v-for="gc in schedHeadroomData.groupCurves" :key="gc.key" :d="gc.path" fill="none" :stroke="gc.color" stroke-width="1.3" opacity="0.48" />
              <!-- 全体均值 vs HWM 主干双曲线 -->
              <path :d="schedHeadroomData.meanPath" fill="none" stroke="#3d6b66" stroke-width="2.1" stroke-dasharray="5 3" />
              <path :d="schedHeadroomData.hwmPath" fill="none" stroke="#8c3f39" stroke-width="2.7" />
              <!-- α_95 与 α_100 安全预算标线 -->
              <line :x1="schedHeadroomData.xAlpha95" :y1="schedHeadroomData.padT" :x2="schedHeadroomData.xAlpha95" :y2="schedHeadroomData.padT + schedHeadroomData.innerH" stroke="#2b4c7e" stroke-width="1.3" stroke-dasharray="3 2" />
              <text :x="schedHeadroomData.xAlpha95 - 4" :y="schedHeadroomData.padT + 14" text-anchor="end" font-size="9.2" font-weight="700" fill="#2b4c7e" font-family="Consolas, 'Microsoft YaHei', monospace">P95界 {{ schedHeadroomData.alpha95 }}×</text>
              <line :x1="schedHeadroomData.xAlpha100" :y1="schedHeadroomData.padT" :x2="schedHeadroomData.xAlpha100" :y2="schedHeadroomData.padT + schedHeadroomData.innerH" stroke="#8c3f39" stroke-width="1.4" stroke-dasharray="3 2" />
              <text :x="Math.min(schedHeadroomData.W - schedHeadroomData.padR - 4, schedHeadroomData.xAlpha100 + 4)" :y="schedHeadroomData.padT + 27" font-size="9.2" font-weight="700" fill="#8c3f39" font-family="Consolas, 'Microsoft YaHei', monospace">100%界 {{ schedHeadroomData.alpha100 }}×</text>

              <g v-if="schedHeadroomData.passCrosshair" style="pointer-events: none">
                <line :x1="schedHeadroomData.passCrosshair.cx" :y1="schedHeadroomData.padT" :x2="schedHeadroomData.passCrosshair.cx" :y2="schedHeadroomData.padT + schedHeadroomData.innerH" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
                <rect :x="schedHeadroomData.passCrosshair.boxX" :y="schedHeadroomData.passCrosshair.boxY" width="188" height="52" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
                <text :x="schedHeadroomData.passCrosshair.boxX + 7" :y="schedHeadroomData.passCrosshair.boxY + 14" font-size="9.2" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">预算 = {{ schedHeadroomData.passCrosshair.alphaFmt }}</text>
                <text :x="schedHeadroomData.passCrosshair.boxX + 7" :y="schedHeadroomData.passCrosshair.boxY + 28" font-size="8.9" font-weight="700" fill="#8c3f39" font-family="Consolas, 'Microsoft YaHei', monospace">HWM 上界达标率 = {{ schedHeadroomData.passCrosshair.hwmPctFmt }}</text>
                <text :x="schedHeadroomData.passCrosshair.boxX + 7" :y="schedHeadroomData.passCrosshair.boxY + 42" font-size="8.8" fill="#3d6b66" font-family="Consolas, 'Microsoft YaHei', monospace">均值达标 {{ schedHeadroomData.passCrosshair.meanPctFmt }} (盲区 {{ schedHeadroomData.passCrosshair.gapPctFmt }})</text>
              </g>
            </svg>
          </template>
          <template v-else>
            <div class="mini-legend">
              <span><i style="background:#3d6b66"></i>单核基准利用率 U<sub>solo</sub>={{ baseUtilPct }}%</span>
              <span><i style="background:#2b4c7e"></i>+稳态争用膨胀 ΔU<sub>steady</sub></span>
              <span><i style="background:#8c3f39"></i>+最坏尾部膨胀 ΔU<sub>tail</sub></span>
              <span class="whisker-hint">┃ RM 单核界 69.3% · EDF 满载失步界 100%</span>
            </div>
            <svg :viewBox="`0 0 ${schedHeadroomData.utilChart.W} ${schedHeadroomData.utilChart.H}`" class="chart-svg large">
              <rect :x="schedHeadroomData.utilChart.padL" :y="schedHeadroomData.utilChart.padT" :width="schedHeadroomData.utilChart.innerW" :height="schedHeadroomData.utilChart.H - schedHeadroomData.utilChart.padT - schedHeadroomData.utilChart.padB" fill="#f9fbfd" stroke="#c5ceda" />
              <g v-for="(xt, xi) in schedHeadroomData.utilChart.xTicks" :key="xi">
                <line :x1="xt.x" :y1="schedHeadroomData.utilChart.padT" :x2="xt.x" :y2="schedHeadroomData.utilChart.H - schedHeadroomData.utilChart.padB" stroke="#e2e8f0" />
                <text :x="xt.x" :y="schedHeadroomData.utilChart.H - 9" text-anchor="middle" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ xt.label }}</text>
              </g>
              <g v-for="b in schedHeadroomData.utilChart.bars" :key="b.key" @mouseenter="hoveredTip = `${b.key} (n=${b.count}): U_solo=${b.uBase}% → 稳态=${(b.uBase + b.uSteadyDelta).toFixed(1)}% → 最坏 U_WCET=${b.uWcet}% [${b.status}]`">
                <text :x="schedHeadroomData.utilChart.padL - 8" :y="b.y + b.h * 0.72" text-anchor="end" font-size="9.8" font-weight="700" fill="#1e293b" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ b.key }} (n={{ b.count }})</text>
                <rect :x="schedHeadroomData.utilChart.padL" :y="b.y" :width="b.wBase" :height="b.h" fill="#3d6b66" />
                <rect :x="schedHeadroomData.utilChart.padL + b.wBase" :y="b.y" :width="b.wSteady" :height="b.h" fill="#2b4c7e" />
                <rect :x="schedHeadroomData.utilChart.padL + b.wBase + b.wSteady" :y="b.y" :width="b.wTail" :height="b.h" fill="#8c3f39" />
                <text
                  :x="schedHeadroomData.utilChart.W - schedHeadroomData.utilChart.padR + 8"
                  :y="b.y + b.h * 0.72"
                  font-size="9.3"
                  font-weight="700"
                  :fill="b.uWcet > 100 ? '#991b1b' : b.uWcet > 69.3 ? '#9a6720' : '#1f6f54'"
                  font-family="Consolas, 'Microsoft YaHei', monospace"
                >
                  {{ b.uWcet }}% · {{ b.status }}
                </text>
              </g>
              <line :x1="schedHeadroomData.utilChart.rmX" :y1="schedHeadroomData.utilChart.padT" :x2="schedHeadroomData.utilChart.rmX" :y2="schedHeadroomData.utilChart.H - schedHeadroomData.utilChart.padB" stroke="#9a6720" stroke-width="1.5" stroke-dasharray="4 3" />
              <text :x="schedHeadroomData.utilChart.rmX - 3" :y="schedHeadroomData.utilChart.padT - 6" text-anchor="end" font-size="9" font-weight="700" fill="#9a6720" font-family="Consolas, 'Microsoft YaHei', monospace">RM 69.3%</text>
              <line :x1="schedHeadroomData.utilChart.edfX" :y1="schedHeadroomData.utilChart.padT" :x2="schedHeadroomData.utilChart.edfX" :y2="schedHeadroomData.utilChart.H - schedHeadroomData.utilChart.padB" stroke="#991b1b" stroke-width="1.7" stroke-dasharray="5 2" />
              <text :x="schedHeadroomData.utilChart.edfX + 3" :y="schedHeadroomData.utilChart.padT - 6" font-size="9" font-weight="700" fill="#991b1b" font-family="Consolas, 'Microsoft YaHei', monospace">EDF 100% 失步界</text>
            </svg>
          </template>
        </template>

        <!-- 13. 小提琴图 (支持 标准垂直对称小提琴图 与 横向云雨半小提琴图 切换) -->
        <template v-else-if="activeChart === 'violin_raincloud' && violinRaincloudData && symmetricViolinData">
          <template v-if="violinStyle === 'symmetric'">
            <div class="mini-legend">
              <span>左右对称轮廓 = 高斯核密度分布包络 (宽度越大该区间样本越集中，双鼓包代表双峰跳跃)</span>
              <span>内部黑柱 = 四分位区间 [Q1, Q3] · 白圆点 = 中位数 P50 · ◆ 红菱形 = 最坏极值 Max</span>
            </div>
            <svg :viewBox="`0 0 ${symmetricViolinData.W} ${symmetricViolinData.H}`" class="chart-svg large">
              <rect :x="symmetricViolinData.padL" :y="symmetricViolinData.padT" :width="symmetricViolinData.innerW" :height="symmetricViolinData.innerH" fill="#f9fbfd" stroke="#c5ceda" />
              <g v-for="(yt, yi) in symmetricViolinData.yTicks" :key="yi">
                <line v-if="showGridLines" :x1="symmetricViolinData.padL" :y1="yt.y" :x2="symmetricViolinData.W - symmetricViolinData.padR" :y2="yt.y" stroke="#e2e8f0" />
                <text :x="symmetricViolinData.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="9.8" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
              </g>
              <g v-if="showMeanRefLine">
                <line :x1="symmetricViolinData.padL" :y1="symmetricViolinData.meanY" :x2="symmetricViolinData.W - symmetricViolinData.padR" :y2="symmetricViolinData.meanY" stroke="#526071" stroke-width="1.2" stroke-dasharray="4 3" />
                <text :x="symmetricViolinData.W - symmetricViolinData.padR - 4" :y="symmetricViolinData.meanY - 4" text-anchor="end" font-size="9" font-weight="700" fill="#334155" font-family="Consolas, monospace">Mean {{ symmetricViolinData.meanLabel }}</text>
              </g>
              <g
                v-for="vl in symmetricViolinData.violins"
                :key="vl.key"
                :opacity="focusedSeriesKey && focusedSeriesKey !== vl.key ? 0.28 : 1"
                @mouseenter="hoveredTip = `[对称小提琴图] ${vl.key} (n=${vl.n}): Min=${fmtMetric(vl.minV)} | Q1=${fmtMetric(vl.q1)} | 中位数P50=${fmtMetric(vl.med)} | Q3=${fmtMetric(vl.q3)} | Max=${fmtMetric(vl.maxV)}`"
              >
                <path :d="vl.violinPath" :fill="vl.color" fill-opacity="0.28" :stroke="vl.color" stroke-width="1.8" />
                <circle v-for="(d, di) in vl.dots" :key="di" :cx="d.cx" :cy="d.cy" r="2.0" :fill="vl.color" opacity="0.52" />
                <!-- 内部极值细须线 + 四分位粗黑柱 + 中位数白圆点 -->
                <line :x1="vl.cx" :y1="vl.yMax" :x2="vl.cx" :y2="vl.yMin" stroke="#1e293b" stroke-width="1.3" />
                <rect :x="vl.cx - 3.2" :y="vl.yQ3" width="6.4" :height="Math.max(4, vl.yQ1 - vl.yQ3)" rx="2" fill="#1e293b" />
                <circle :cx="vl.cx" :cy="vl.yMed" r="2.6" fill="#ffffff" stroke="#0f172a" stroke-width="1.1" />
                <polygon :points="`${vl.cx},${vl.yMax - 4.2} ${vl.cx + 4.2},${vl.yMax} ${vl.cx},${vl.yMax + 4.2} ${vl.cx - 4.2},${vl.yMax}`" fill="#8c3f39" stroke="#ffffff" stroke-width="0.9" />
                <text v-if="showValueLabels" :x="vl.cx" :y="Math.max(symmetricViolinData.padT + 10, vl.yMax - 6)" text-anchor="middle" font-size="8.6" font-weight="700" fill="#1e293b" font-family="Consolas, monospace">{{ fmtMetric(vl.maxV) }}</text>
                <text :x="vl.cx" :y="symmetricViolinData.H - 14" text-anchor="middle" font-size="9.8" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ vl.key }} (n={{ vl.n }})</text>
              </g>
            </svg>
          </template>
          <template v-else>
          <div class="mini-legend">
            <span>上半轨 = 高斯核密度半小提琴云 (识别单峰/双峰跳跃)</span>
            <span>中轴 = 四分位箱线 [Q1, P50, Q3] + ◆ Max</span>
            <span>下半轨 = 实测样本离散雨点</span>
          </div>
          <svg :viewBox="`0 0 ${violinRaincloudData.W} ${violinRaincloudData.H}`" class="chart-svg large">
            <rect :x="violinRaincloudData.padL" :y="violinRaincloudData.padT" :width="violinRaincloudData.innerW" :height="violinRaincloudData.H - violinRaincloudData.padT - violinRaincloudData.padB" fill="#f9fbfd" stroke="#c5ceda" />
            <g v-for="(xt, xi) in violinRaincloudData.xTicks" :key="xi">
              <line v-if="showGridLines" :x1="xt.x" :y1="violinRaincloudData.padT" :x2="xt.x" :y2="violinRaincloudData.H - violinRaincloudData.padB" stroke="#e2e8f0" />
              <text :x="xt.x" :y="violinRaincloudData.H - 9" text-anchor="middle" font-size="9.6" fill="#475569" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>
            <g v-if="showMeanRefLine">
              <line :x1="violinRaincloudData.meanX" :y1="violinRaincloudData.padT" :x2="violinRaincloudData.meanX" :y2="violinRaincloudData.H - violinRaincloudData.padB" stroke="#526071" stroke-width="1.2" stroke-dasharray="4 3" />
              <text :x="violinRaincloudData.meanX + 4" :y="violinRaincloudData.padT - 6" font-size="9" font-weight="700" fill="#334155" font-family="Consolas, monospace">Mean {{ violinRaincloudData.meanLabel }}</text>
            </g>
            <g
              v-for="ln in violinRaincloudData.lanes"
              :key="ln.key"
              :opacity="focusedSeriesKey && focusedSeriesKey !== ln.key ? 0.28 : 1"
              @mouseenter="hoveredTip = `[云雨分布] ${ln.key} (n=${ln.n}): Min=${fmtMetric(ln.minV)} | Q1=${fmtMetric(ln.q1)} | P50=${fmtMetric(ln.med)} | Q3=${fmtMetric(ln.q3)} | Max=${fmtMetric(ln.maxV)}`"
            >
              <text :x="violinRaincloudData.padL - 8" :y="ln.baseY + 2" text-anchor="end" font-size="9.8" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ ln.key }} (n={{ ln.n }})</text>
              <polygon :points="ln.cloudPolygon" :fill="ln.color" fill-opacity="0.22" />
              <path :d="ln.cloudStroke" fill="none" :stroke="ln.color" stroke-width="1.7" />
              <line :x1="ln.xMin" :y1="ln.baseY + 2" :x2="ln.xMax" :y2="ln.baseY + 2" stroke="#475569" stroke-width="1.2" />
              <rect :x="ln.xQ1" :y="ln.baseY - 1.5" :width="Math.max(3, ln.xQ3 - ln.xQ1)" height="7" rx="1.5" fill="#ffffff" :stroke="ln.color" stroke-width="1.5" />
              <line :x1="ln.xMed" :y1="ln.baseY - 2" :x2="ln.xMed" :y2="ln.baseY + 6" stroke="#0f172a" stroke-width="2.2" />
              <polygon :points="`${ln.xMax},${ln.baseY - 2} ${ln.xMax + 3.8},${ln.baseY + 2} ${ln.xMax},${ln.baseY + 6} ${ln.xMax - 3.8},${ln.baseY + 2}`" fill="#8c3f39" />
              <circle v-for="(d, di) in ln.drops" :key="di" :cx="d.cx" :cy="d.cy" r="2.2" :fill="ln.color" opacity="0.74" />
              <text v-if="showValueLabels" :x="violinRaincloudData.W - violinRaincloudData.padR + 7" :y="ln.baseY + 4" font-size="9" font-weight="700" fill="#334155" font-family="Consolas, monospace">{{ ln.summary }}</text>
            </g>
          </svg>
          </template>
        </template>

        <!-- 17. 饼图 / 环形构成占比图 (Pie & Donut Chart) -->
        <template v-else-if="activeChart === 'pie_donut' && pieDonutData">
          <div class="mini-legend">
            <span>悬停任意扇区可突出查看精确占比与累计贡献 · 右侧内置完整占比排行表（随 SVG/PNG 一并导出）</span>
          </div>
          <svg :viewBox="`0 0 ${pieDonutData.W} ${pieDonutData.H}`" class="chart-svg large">
            <!-- 饼图 / 环形图主体扇区 -->
            <g
              v-for="sc in pieDonutData.sectors"
              :key="sc.key"
              :transform="pieHoverIdx === sc.idx ? `translate(${sc.dxHover.toFixed(1)}, ${sc.dyHover.toFixed(1)})` : undefined"
              style="cursor: pointer; transition: transform 0.14s ease"
              @mouseenter="pieHoverIdx = sc.idx; hoveredTip = `[饼图占比] ${sc.label}: ${sc.valFmt} (占总体的 ${sc.pct}%)`"
              @mouseleave="pieHoverIdx = null"
            >
              <path
                :d="sc.path"
                :fill="sc.color"
                :opacity="pieHoverIdx !== null && pieHoverIdx !== sc.idx ? 0.65 : 0.92"
                stroke="#ffffff"
                stroke-width="1.8"
              />
              <template v-if="showValueLabels && sc.showCallout">
                <polyline
                  :points="`${sc.lx1.toFixed(1)},${sc.ly1.toFixed(1)} ${sc.lx2.toFixed(1)},${sc.ly2.toFixed(1)}`"
                  fill="none"
                  :stroke="sc.color"
                  stroke-width="1.2"
                />
                <text
                  :x="sc.tx"
                  :y="sc.ly2 + 3.5"
                  :text-anchor="sc.anchor"
                  font-size="9.5"
                  font-weight="700"
                  fill="#0f172a"
                  font-family="Consolas, 'Microsoft YaHei', sans-serif"
                >
                  {{ sc.pct }}%
                </text>
              </template>
            </g>

            <!-- 环形图中心汇总读数 -->
            <g v-if="pieDonutData.rIn > 0" style="pointer-events: none">
              <text :x="pieDonutData.cx" :y="pieDonutData.cy - 5" text-anchor="middle" font-size="9.2" font-weight="600" fill="#64748b" font-family="Consolas, 'Microsoft YaHei', sans-serif">
                {{ pieDonutData.centerTitle }}
              </text>
              <text :x="pieDonutData.cx" :y="pieDonutData.cy + 12" text-anchor="middle" font-size="12.5" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">
                {{ pieDonutData.centerValue }}
              </text>
            </g>

            <!-- 右侧内置排行与比例条图例 -->
            <rect x="382" y="20" width="318" :height="Math.max(70, pieDonutData.sectors.length * 28 + 18)" rx="3" fill="#f8fafc" stroke="#d5dee8" />
            <g
              v-for="(sc, si) in pieDonutData.sectors.slice(0, 8)"
              :key="'plg-' + sc.key"
              style="cursor: pointer"
              @mouseenter="pieHoverIdx = sc.idx; hoveredTip = `[饼图占比] ${sc.label}: ${sc.valFmt} (${sc.pct}%)`"
              @mouseleave="pieHoverIdx = null"
            >
              <rect x="394" :y="32 + si * 28" width="11" height="11" rx="2" :fill="sc.color" />
              <text x="411" :y="41.5 + si * 28" font-size="10" font-weight="700" fill="#1e293b" font-family="Consolas, 'Microsoft YaHei', sans-serif">
                {{ sc.label.slice(0, 15) }}
              </text>
              <rect x="554" :y="31.5 + si * 28" width="66" height="11" rx="2" fill="#e2e8f0" />
              <rect x="554" :y="31.5 + si * 28" :width="Math.max(3, (sc.pct / 100) * 66)" height="11" rx="2" :fill="sc.color" opacity="0.78" />
              <text x="690" :y="41.5 + si * 28" text-anchor="end" font-size="9.5" font-weight="700" fill="#0f172a" font-family="Consolas, monospace">
                {{ sc.pct }}% ({{ sc.valFmt }})
              </text>
            </g>
          </svg>
        </template>

        <!-- 18. 二维连续核密度热力热点图 (2D Gaussian Thermal Hotspot Map) -->
        <template v-else-if="activeChart === 'hotspot_map' && hotspotMapData">
          <div class="mini-legend">
            <span>横轴 X = <strong>{{ hotspotMapData.xName }}</strong> · 纵轴 Y = <strong>{{ hotspotMapData.yName }}</strong></span>
            <span class="whisker-hint">连续核密度热力场自动聚合高争用聚集区，并标注 Top 1~3 🔥 极值热点核心</span>
          </div>
          <svg :viewBox="`0 0 ${hotspotMapData.W} ${hotspotMapData.H}`" class="chart-svg large">
            <defs>
              <clipPath id="mcgHotspotClip">
                <rect :x="hotspotMapData.padL" :y="hotspotMapData.padT" :width="hotspotMapData.innerW" :height="hotspotMapData.innerH" />
              </clipPath>
              <filter id="mcgHotspotBlur" x="-10%" y="-10%" width="120%" height="120%">
                <feGaussianBlur stdDeviation="7.5" />
              </filter>
            </defs>

            <rect :x="hotspotMapData.padL" :y="hotspotMapData.padT" :width="hotspotMapData.innerW" :height="hotspotMapData.innerH" fill="#eef6fa" />

            <!-- 平滑高斯模糊连续热力热点场 -->
            <g clip-path="url(#mcgHotspotClip)" filter="url(#mcgHotspotBlur)">
              <rect
                v-for="tl in hotspotMapData.tiles"
                :key="tl.id"
                :x="tl.x"
                :y="tl.y"
                :width="tl.w"
                :height="tl.h"
                :fill="tl.fill"
              />
            </g>

            <!-- 坐标网格与外框 -->
            <rect :x="hotspotMapData.padL" :y="hotspotMapData.padT" :width="hotspotMapData.innerW" :height="hotspotMapData.innerH" fill="none" stroke="#94a3b8" stroke-width="1.2" />
            <g v-for="(yt, yi) in hotspotMapData.yTicks" :key="yi">
              <line v-if="showGridLines" :x1="hotspotMapData.padL" :y1="yt.y" :x2="hotspotMapData.padL + hotspotMapData.innerW" :y2="yt.y" stroke="rgba(30,41,59,0.13)" stroke-dasharray="3 3" />
              <text :x="hotspotMapData.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="9.6" fill="#334155" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="(xt, xi) in hotspotMapData.xTicks" :key="xi">
              <line v-if="showGridLines" :x1="xt.x" :y1="hotspotMapData.padT" :x2="xt.x" :y2="hotspotMapData.padT + hotspotMapData.innerH" stroke="rgba(30,41,59,0.13)" stroke-dasharray="3 3" />
              <text :x="xt.x" :y="hotspotMapData.H - 11" text-anchor="middle" font-size="9.6" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>

            <!-- 实测样本锚点 -->
            <circle
              v-for="(sd, si) in hotspotMapData.sampleDots"
              :key="si"
              :cx="sd.cx"
              :cy="sd.cy"
              r="3.3"
              fill="#0f172a"
              fill-opacity="0.72"
              stroke="#ffffff"
              stroke-width="1.1"
              @mouseenter="hoveredTip = sd.tip"
            />

            <!-- 自动定位的 Top 1~3 极值热点靶标环与读数签 -->
            <g v-for="pk in hotspotMapData.peaks" :key="pk.rank" style="pointer-events: none">
              <circle :cx="pk.cx" :cy="pk.cy" r="13" fill="none" stroke="#991b1b" stroke-width="1.3" stroke-dasharray="3 2" />
              <circle :cx="pk.cx" :cy="pk.cy" r="5.5" fill="none" stroke="#ffffff" stroke-width="1.6" />
              <rect :x="pk.boxX" :y="pk.boxY" width="130" height="19" rx="3" fill="rgba(15, 23, 42, 0.88)" stroke="#fca5a5" stroke-width="0.9" />
              <text :x="pk.boxX + 6" :y="pk.boxY + 13" font-size="8.9" font-weight="700" fill="#fef2f2" font-family="Consolas, 'Microsoft YaHei', monospace">
                热点{{ pk.label }} {{ pk.valFmt }}
              </text>
            </g>

            <!-- 右侧热点强度色阶尺 -->
            <rect
              v-for="(st, si) in hotspotMapData.legendStops"
              :key="'hsb-' + si"
              :x="hotspotMapData.legendX"
              :y="st.y"
              width="12"
              :height="st.h"
              :fill="st.fill"
            />
            <rect :x="hotspotMapData.legendX" :y="hotspotMapData.padT" width="12" :height="hotspotMapData.innerH" fill="none" stroke="#64748b" />
            <text :x="hotspotMapData.legendX + 16" :y="hotspotMapData.padT + 9" font-size="9" font-weight="700" fill="#991b1b" font-family="Consolas, 'Microsoft YaHei', sans-serif">强热点</text>
            <text :x="hotspotMapData.legendX + 16" :y="hotspotMapData.padT + hotspotMapData.innerH" font-size="9" fill="#475569" font-family="Consolas, 'Microsoft YaHei', sans-serif">冷基线</text>
          </svg>
        </template>

        <!-- 14. Top 实验致慢棒棒糖排序图 (Sorted Lollipop Ranking) -->
        <template v-else-if="activeChart === 'lollipop_rank' && lollipopRankData">
          <div class="mini-legend">
            <span>● 实心圆 = 当前所选度量 ({{ metricMeta[metricKey].label }})</span>
            <span>◆ 空心菱形 = 同配置单轮最坏高水位上界 (HWM)</span>
          </div>
          <svg :viewBox="`0 0 ${lollipopRankData.W} ${lollipopRankData.H}`" class="chart-svg large">
            <rect :x="lollipopRankData.padL" :y="lollipopRankData.padT" :width="lollipopRankData.innerW" :height="lollipopRankData.H - lollipopRankData.padT - lollipopRankData.padB" fill="#f9fbfd" stroke="#c5ceda" />
            <g v-for="(xt, xi) in lollipopRankData.xTicks" :key="xi">
              <line v-if="showGridLines" :x1="xt.x" :y1="lollipopRankData.padT" :x2="xt.x" :y2="lollipopRankData.H - lollipopRankData.padB" stroke="#e2e8f0" />
              <text :x="xt.x" :y="lollipopRankData.H - 9" text-anchor="middle" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>
            <line :x1="lollipopRankData.baseLineX" :y1="lollipopRankData.padT" :x2="lollipopRankData.baseLineX" :y2="lollipopRankData.H - lollipopRankData.padB" stroke="#3d6b66" stroke-width="1.3" stroke-dasharray="3 2" />
            <g v-for="r in lollipopRankData.rows" :key="r.uid" @mouseenter="hoveredTip = r.tip">
              <text :x="lollipopRankData.padL - 8" :y="r.cy + 3.5" text-anchor="end" font-size="9.5" font-weight="600" fill="#1e293b" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ r.label }}</text>
              <line :x1="r.xBase" :y1="r.cy" :x2="r.xVal" :y2="r.cy" :stroke="r.color" stroke-width="2.6" stroke-linecap="round" />
              <line v-if="r.hasCompanionPeak" :x1="r.xVal" :y1="r.cy" :x2="r.xPeak" :y2="r.cy" stroke="#8c3f39" stroke-width="1.3" stroke-dasharray="3 2" />
              <polygon
                v-if="r.hasCompanionPeak"
                :points="`${r.xPeak},${r.cy - 3.8} ${r.xPeak + 3.8},${r.cy} ${r.xPeak},${r.cy + 3.8} ${r.xPeak - 3.8},${r.cy}`"
                fill="#ffffff"
                stroke="#8c3f39"
                stroke-width="1.3"
              />
              <circle :cx="r.xVal" :cy="r.cy" r="4.3" :fill="r.color" stroke="#ffffff" stroke-width="1.1" />
              <text v-if="showValueLabels" :x="lollipopRankData.W - lollipopRankData.padR + 7" :y="r.cy + 3.5" font-size="9.3" font-weight="700" fill="#0f172a" font-family="Consolas, monospace">{{ r.valText }}</text>
            </g>
          </svg>
        </template>

        <!-- 15. 双参交互耦合热力面 (2-Factor Parameter Interaction Surface) -->
        <template v-else-if="activeChart === 'contour_surface' && contourSurfaceData">
          <div class="mini-legend">
            <span>横轴 X = <strong>{{ contourSurfaceData.xAxisName }}</strong></span>
            <span>纵轴 Y = <strong>{{ contourSurfaceData.yAxisName }}</strong></span>
            <span class="whisker-hint">★ 标注格代表当前双因子空间内的最坏极值点（微架构容量/带宽悬崖）</span>
          </div>
          <svg :viewBox="`0 0 ${contourSurfaceData.W} ${contourSurfaceData.H}`" class="chart-svg large">
            <text
              v-for="(xl, xi) in contourSurfaceData.xLabels"
              :key="'cxl-' + xi"
              :x="contourSurfaceData.padL + xi * contourSurfaceData.cellW + contourSurfaceData.cellW / 2"
              :y="contourSurfaceData.H - 12"
              text-anchor="middle"
              font-size="9.8"
              font-weight="700"
              fill="#1e293b"
              font-family="Consolas, 'Microsoft YaHei', sans-serif"
            >
              {{ xl }}
            </text>
            <text
              :x="contourSurfaceData.padL + (contourSurfaceData.xLabels.length * contourSurfaceData.cellW) / 2"
              :y="contourSurfaceData.padT - 12"
              text-anchor="middle"
              font-size="10.2"
              font-weight="700"
              fill="#334155"
              font-family="Consolas, 'Microsoft YaHei', sans-serif"
            >
              {{ contourSurfaceData.yAxisName }} × {{ contourSurfaceData.xAxisName }} 耦合热力响应 ({{ contourAgg === 'peak' ? '峰值上界' : '均值' }})
            </text>
            <text
              v-for="(yl, yi) in contourSurfaceData.yLabels"
              :key="'cyl-' + yi"
              :x="contourSurfaceData.padL - 8"
              :y="contourSurfaceData.padT + yi * contourSurfaceData.cellH + 20"
              text-anchor="end"
              font-size="9.8"
              font-weight="700"
              fill="#0f172a"
              font-family="Consolas, 'Microsoft YaHei', sans-serif"
            >
              {{ yl }}
            </text>

            <g
              v-for="c in contourSurfaceData.cells"
              :key="c.key"
              @mouseenter="hoveredTip = `${contourSurfaceData.yAxisName}=${c.yLabel} × ${contourSurfaceData.xAxisName}=${c.xLabel}: ${c.val === null ? '该参数交点尚未实测采样' : fmtMetric(c.val) + ' (样本 n=' + c.count + ')'}`"
            >
              <rect
                :x="c.x"
                :y="c.y"
                :width="contourSurfaceData.cellW"
                :height="contourSurfaceData.cellH"
                :fill="c.fill"
                :stroke="c.isBest ? '#fef08a' : '#ffffff'"
                :stroke-width="c.isBest ? 2.2 : 1.2"
              />
              <text
                :x="c.x + contourSurfaceData.cellW / 2"
                :y="c.y + (c.subText && showValueLabels ? 14.5 : 19.5)"
                text-anchor="middle"
                font-size="9.6"
                font-weight="700"
                :fill="c.fg"
                font-family="Consolas, monospace"
              >
                {{ c.text }}
              </text>
              <text
                v-if="c.subText && showValueLabels"
                :x="c.x + contourSurfaceData.cellW / 2"
                :y="c.y + 26.5"
                text-anchor="middle"
                font-size="8.2"
                :fill="c.fg"
                opacity="0.86"
                font-family="Consolas, monospace"
              >
                {{ c.subText }}
              </text>
            </g>

            <rect
              v-for="(st, si) in contourSurfaceData.legendStops"
              :key="'csb-' + si"
              :x="contourSurfaceData.legendX"
              :y="st.y"
              width="12"
              :height="st.h"
              :fill="st.fill"
            />
            <rect
              :x="contourSurfaceData.legendX"
              :y="contourSurfaceData.padT"
              width="12"
              :height="contourSurfaceData.legendH"
              fill="none"
              stroke="#64748b"
            />
            <text :x="contourSurfaceData.legendX + 16" :y="contourSurfaceData.padT + 9" font-size="9" fill="#0f172a" font-family="Consolas, monospace">{{ contourSurfaceData.maxLabel }}</text>
            <text :x="contourSurfaceData.legendX + 16" :y="contourSurfaceData.padT + contourSurfaceData.legendH" font-size="9" fill="#475569" font-family="Consolas, monospace">{{ contourSurfaceData.minLabel }}</text>
          </svg>
        </template>

        <!-- 16. 多维参数→时序结果平行坐标轨迹图 (7-Axis Parallel Coordinates Plot) -->
        <template v-else-if="activeChart === 'parallel_coords' && parallelCoordsData">
          <div class="mini-legend">
            <span>每条折线 = 1 组完整「4维施压参数 → 3维实时响应」实验轨迹</span>
            <span class="whisker-hint">
              当前高亮 <strong>{{ parallelCoordsData.highlightedCount }} / {{ parallelCoordsData.totalCount }}</strong> 条高压轨迹（悬停任意轨迹查看完整七维参数）
            </span>
          </div>
          <svg :viewBox="`0 0 ${parallelCoordsData.W} ${parallelCoordsData.H}`" class="chart-svg large">
            <rect :x="parallelCoordsData.padL - 12" :y="parallelCoordsData.padT - 6" :width="parallelCoordsData.innerW + 24" :height="parallelCoordsData.innerH + 12" fill="#f9fbfd" stroke="#d5dee8" rx="2" />
            <!-- 多维平行轨迹线 -->
            <path
              v-for="ln in parallelCoordsData.lines"
              :key="ln.uid"
              :d="ln.path"
              fill="none"
              :stroke="ln.isHighlighted ? ln.color : '#94a3b8'"
              :stroke-width="ln.isHighlighted ? 2.1 : 1.0"
              :opacity="ln.isHighlighted ? 0.84 : 0.16"
              @mouseenter="hoveredTip = ln.tip"
            />
            <!-- 七条垂直归一化平行坐标轴 -->
            <g v-for="ax in parallelCoordsData.axes" :key="ax.key">
              <line :x1="ax.x" :y1="parallelCoordsData.padT" :x2="ax.x" :y2="parallelCoordsData.padT + parallelCoordsData.innerH" stroke="#334155" stroke-width="1.5" />
              <text :x="ax.x" :y="parallelCoordsData.padT - 13" text-anchor="middle" font-size="9.8" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ ax.title }}</text>
              <rect :x="ax.x - 22" :y="parallelCoordsData.padT - 2" width="44" height="12" rx="2" fill="rgba(255,255,255,0.88)" />
              <text :x="ax.x" :y="parallelCoordsData.padT + 7.5" text-anchor="middle" font-size="8.6" font-weight="700" fill="#1e293b" font-family="Consolas, monospace">{{ ax.topLabel }}</text>
              <rect :x="ax.x - 20" :y="parallelCoordsData.padT + parallelCoordsData.innerH / 2 - 6" width="40" height="11" rx="2" fill="rgba(255,255,255,0.78)" />
              <text :x="ax.x" :y="parallelCoordsData.padT + parallelCoordsData.innerH / 2 + 2.5" text-anchor="middle" font-size="8.2" fill="#64748b" font-family="Consolas, monospace">{{ ax.midLabel }}</text>
              <text :x="ax.x" :y="parallelCoordsData.H - 9" text-anchor="middle" font-size="8.6" font-weight="700" fill="#475569" font-family="Consolas, monospace">{{ ax.botLabel }}</text>
            </g>
          </svg>
        </template>
      </div>

      <!-- 按需固定对照区：用户自选多张实测图表并排对照 -->
      <div
        v-if="pinnedGalleryCharts.filter((k) => k !== activeChart).length > 0"
        class="mcg-pinned-tray"
      >
        <div class="mpt-head">
          <strong>📌 已固定对照图表 ({{ pinnedGalleryCharts.filter((k) => k !== activeChart).length }})</strong>
          <button type="button" class="btn-zoom" @click="pinnedGalleryCharts = []">清空固定</button>
        </div>
        <div class="quad-grid">
          <div
            v-for="pk in pinnedGalleryCharts.filter((k) => k !== activeChart)"
            :key="'mcg-pin-' + pk"
            class="quad-card"
          >
            <div class="qc-head">
              <strong>📌 {{ chartGroups.flatMap((g) => g.items).find((it) => it.key === pk)?.label || pk }}</strong>
              <div style="display: inline-flex; gap: 6px">
                <button type="button" class="btn-zoom" @click="activeChart = pk">设为主图</button>
                <button type="button" class="btn-zoom" @click="togglePinGalleryChart(pk)">✕ 取消</button>
              </div>
            </div>
            <svg v-if="pk === 'grouped_bar' && groupedBarData" :viewBox="`0 0 ${groupedBarData.W} ${groupedBarData.H}`" class="chart-svg">
              <rect :x="groupedBarData.padL" :y="groupedBarData.padT" :width="groupedBarData.innerW" :height="groupedBarData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
              <g v-for="cl in groupedBarData.positioned" :key="cl.progName">
                <text :x="cl.labelX" :y="groupedBarData.H - 12" text-anchor="middle" font-size="9" fill="#1e293b" font-weight="600">{{ cl.shortProg }}</text>
                <template v-for="(b, bi) in cl.rects" :key="bi">
                  <rect v-if="b" :x="b.x" :y="b.y" :width="b.w" :height="b.h" :fill="b.color" opacity="0.88" />
                </template>
              </g>
            </svg>
            <svg v-else-if="pk === 'scaling_line' && scalingLineData" :viewBox="`0 0 ${scalingLineData.W} ${scalingLineData.H}`" class="chart-svg">
              <rect :x="scalingLineData.padL" :y="scalingLineData.padT" :width="scalingLineData.innerW" :height="scalingLineData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
              <g v-for="(xt, i) in scalingLineData.xTicks" :key="i">
                <text :x="xt.x" :y="scalingLineData.H - 10" text-anchor="middle" font-size="9" fill="#1e293b">{{ xt.label }}</text>
              </g>
              <path v-for="s in scalingLineData.mappedSeries" :key="s.progName" :d="s.path" fill="none" :stroke="s.color" stroke-width="2" />
            </svg>
            <svg v-else-if="pk === 'boxplot_strip' && boxplotStripData" :viewBox="`0 0 ${boxplotStripData.W} ${boxplotStripData.H}`" class="chart-svg">
              <rect :x="boxplotStripData.padL" :y="boxplotStripData.padT" :width="boxplotStripData.innerW" :height="boxplotStripData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
              <g v-for="g in boxplotStripData.groups" :key="g.key">
                <line :x1="g.cx" :y1="g.yMax" :x2="g.cx" :y2="g.yMin" stroke="#475569" stroke-width="1.3" />
                <rect :x="g.cx - g.boxW / 2" :y="g.yQ3" :width="g.boxW" :height="Math.max(3, g.yQ1 - g.yQ3)" :fill="g.color" fill-opacity="0.2" :stroke="g.color" />
                <line :x1="g.cx - g.boxW / 2" :y1="g.yMed" :x2="g.cx + g.boxW / 2" :y2="g.yMed" :stroke="g.color" stroke-width="2" />
                <text :x="g.cx" :y="boxplotStripData.H - 12" text-anchor="middle" font-size="9" fill="#1e293b">{{ g.key }}</text>
              </g>
            </svg>
            <svg v-else-if="pk === 'ecdf_multi' && ecdfMultiData" :viewBox="`0 0 ${ecdfMultiData.W} ${ecdfMultiData.H}`" class="chart-svg">
              <rect :x="ecdfMultiData.padL" :y="ecdfMultiData.padT" :width="ecdfMultiData.innerW" :height="ecdfMultiData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
              <path v-for="cv in ecdfMultiData.curves" :key="cv.label" :d="cv.path" fill="none" :stroke="cv.color" stroke-width="2" />
            </svg>
            <svg v-else-if="pk === 'radar_spider' && radarSvgData" :viewBox="`0 0 ${radarSvgData.W} ${radarSvgData.H}`" class="chart-svg">
              <polygon v-for="(rg, ri) in radarSvgData.rings" :key="ri" :points="rg.points" fill="none" stroke="#cbd5e1" stroke-width="0.9" />
              <g v-for="pg in radarSvgData.polygons" :key="pg.progName">
                <polygon :points="pg.points" :fill="pg.color" fill-opacity="0.13" :stroke="pg.color" stroke-width="1.8" />
              </g>
            </svg>
            <svg v-else-if="pk === 'param_impact' && paramImpactData" :viewBox="`0 0 ${paramImpactData.overviewBoxplot.W} ${paramImpactData.overviewBoxplot.H}`" class="chart-svg">
              <rect :x="paramImpactData.overviewBoxplot.padL" :y="paramImpactData.overviewBoxplot.padT" :width="paramImpactData.overviewBoxplot.innerW" :height="paramImpactData.overviewBoxplot.innerH" fill="#fbfdff" stroke="#cbd5e1" />
              <g v-for="row in paramImpactData.overviewBoxplot.rows" :key="row.key">
                <text :x="paramImpactData.overviewBoxplot.padL - 8" :y="row.cy + 3.5" text-anchor="end" font-size="9.5" fill="#1e293b">{{ row.shortTitle }}</text>
                <line :x1="row.xMin" :y1="row.cy" :x2="row.xMax" :y2="row.cy" stroke="#475569" stroke-width="1.2" />
                <rect :x="row.xQ1" :y="row.cy - 6" :width="Math.max(4, row.xQ3 - row.xQ1)" height="12" fill="#e6f0ec" stroke="#1f6f54" />
                <line :x1="row.xMed" :y1="row.cy - 6" :x2="row.xMed" :y2="row.cy + 6" stroke="#0f172a" stroke-width="2" />
              </g>
            </svg>
            <svg v-else-if="pk === 'ccdf_tail' && ccdfTailData" :viewBox="`0 0 ${ccdfTailData.W} ${ccdfTailData.H}`" class="chart-svg">
              <rect :x="ccdfTailData.padL" :y="ccdfTailData.padT" :width="ccdfTailData.innerW" :height="ccdfTailData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
              <line :x1="ccdfTailData.thresholdSvgX" :y1="ccdfTailData.padT" :x2="ccdfTailData.thresholdSvgX" :y2="ccdfTailData.padT + ccdfTailData.innerH" stroke="#8c3f39" stroke-dasharray="4 2" />
              <path v-for="cv in ccdfTailData.curves" :key="cv.keyName" :d="cv.path" fill="none" :stroke="cv.color" stroke-width="2" />
            </svg>
            <svg v-else-if="pk === 'dumbbell_span' && dumbbellSpanData" :viewBox="`0 0 ${dumbbellSpanData.W} ${dumbbellSpanData.H}`" class="chart-svg">
              <rect :x="dumbbellSpanData.padL" :y="dumbbellSpanData.padT" :width="dumbbellSpanData.innerW" :height="dumbbellSpanData.H - dumbbellSpanData.padT - dumbbellSpanData.padB" fill="#fbfdff" stroke="#cbd5e1" />
              <g v-for="r in dumbbellSpanData.rows.slice(0, 10)" :key="r.id">
                <text :x="dumbbellSpanData.padL - 6" :y="r.cy + 3.5" text-anchor="end" font-size="9" fill="#1e293b">{{ r.label.slice(0, 20) }}</text>
                <line :x1="r.xSolo" :y1="r.cy" :x2="r.xMean" :y2="r.cy" stroke="#2b4c7e" stroke-width="3" />
                <line :x1="r.xMean" :y1="r.cy" :x2="r.xHwm" :y2="r.cy" stroke="#8c3f39" stroke-width="1.6" />
                <circle :cx="r.xSolo" :cy="r.cy" r="2.8" fill="#3d6b66" />
                <circle :cx="r.xHwm" :cy="r.cy" r="3" fill="#8c3f39" />
              </g>
            </svg>
            <svg v-else-if="pk === 'jitter_quadrant' && jitterQuadrantData" :viewBox="`0 0 ${jitterQuadrantData.W} ${jitterQuadrantData.H}`" class="chart-svg">
              <rect :x="jitterQuadrantData.padL" :y="jitterQuadrantData.padT" :width="jitterQuadrantData.innerW" :height="jitterQuadrantData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
              <line :x1="jitterQuadrantData.sx" :y1="jitterQuadrantData.padT" :x2="jitterQuadrantData.sx" :y2="jitterQuadrantData.padT + jitterQuadrantData.innerH" stroke="#64748b" stroke-dasharray="4 2" />
              <line :x1="jitterQuadrantData.padL" :y1="jitterQuadrantData.sy" :x2="jitterQuadrantData.W - jitterQuadrantData.padR" :y2="jitterQuadrantData.sy" stroke="#64748b" stroke-dasharray="4 2" />
              <circle v-for="(p, pi) in jitterQuadrantData.pts" :key="pi" :cx="p.cx" :cy="p.cy" r="3.4" :fill="p.color" opacity="0.78" />
            </svg>
            <svg v-else-if="pk === 'sched_headroom' && schedHeadroomData" :viewBox="`0 0 ${schedHeadroomData.W} ${schedHeadroomData.H}`" class="chart-svg">
              <rect :x="schedHeadroomData.padL" :y="schedHeadroomData.padT" :width="schedHeadroomData.innerW" :height="schedHeadroomData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
              <polygon :points="schedHeadroomData.blindBandPolygon" fill="rgba(184, 98, 75, 0.14)" />
              <path :d="schedHeadroomData.meanPath" fill="none" stroke="#3d6b66" stroke-width="1.8" stroke-dasharray="4 2" />
              <path :d="schedHeadroomData.hwmPath" fill="none" stroke="#8c3f39" stroke-width="2.2" />
            </svg>
            <svg v-else-if="pk === 'pie_donut' && pieDonutData" :viewBox="`0 0 ${pieDonutData.W} ${pieDonutData.H}`" class="chart-svg">
              <path v-for="sc in pieDonutData.sectors" :key="sc.key" :d="sc.path" :fill="sc.color" stroke="#ffffff" stroke-width="1.4" />
              <g v-for="(sc, si) in pieDonutData.sectors.slice(0, 6)" :key="'pp-' + sc.key">
                <rect x="390" :y="34 + si * 26" width="10" height="10" :fill="sc.color" />
                <text x="406" :y="43 + si * 26" font-size="9.5" fill="#1e293b">{{ sc.label.slice(0, 14) }} ({{ sc.pct }}%)</text>
              </g>
            </svg>
            <svg v-else-if="pk === 'hotspot_map' && hotspotMapData" :viewBox="`0 0 ${hotspotMapData.W} ${hotspotMapData.H}`" class="chart-svg">
              <rect v-for="tl in hotspotMapData.tiles" :key="tl.id" :x="tl.x" :y="tl.y" :width="tl.w" :height="tl.h" :fill="tl.fill" />
              <circle v-for="(sd, si) in hotspotMapData.sampleDots" :key="si" :cx="sd.cx" :cy="sd.cy" r="2.6" fill="#0f172a" stroke="#fff" stroke-width="0.8" />
            </svg>
            <svg v-else-if="pk === 'violin_raincloud' && symmetricViolinData" :viewBox="`0 0 ${symmetricViolinData.W} ${symmetricViolinData.H}`" class="chart-svg">
              <rect :x="symmetricViolinData.padL" :y="symmetricViolinData.padT" :width="symmetricViolinData.innerW" :height="symmetricViolinData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
              <g v-for="vl in symmetricViolinData.violins" :key="vl.key">
                <path :d="vl.violinPath" :fill="vl.color" fill-opacity="0.28" :stroke="vl.color" stroke-width="1.5" />
                <rect :x="vl.cx - 2.4" :y="vl.yQ3" width="4.8" :height="Math.max(3, vl.yQ1 - vl.yQ3)" fill="#1e293b" />
                <text :x="vl.cx" :y="symmetricViolinData.H - 12" text-anchor="middle" font-size="9" fill="#1e293b">{{ vl.key }}</text>
              </g>
            </svg>
            <svg v-else-if="pk === 'lollipop_rank' && lollipopRankData" :viewBox="`0 0 ${lollipopRankData.W} ${lollipopRankData.H}`" class="chart-svg">
              <rect :x="lollipopRankData.padL" :y="lollipopRankData.padT" :width="lollipopRankData.innerW" :height="lollipopRankData.H - lollipopRankData.padT - lollipopRankData.padB" fill="#fbfdff" stroke="#cbd5e1" />
              <g v-for="r in lollipopRankData.rows.slice(0, 10)" :key="r.uid">
                <text :x="lollipopRankData.padL - 6" :y="r.cy + 3.5" text-anchor="end" font-size="9" fill="#1e293b">{{ r.label.slice(0, 20) }}</text>
                <line :x1="r.xBase" :y1="r.cy" :x2="r.xVal" :y2="r.cy" :stroke="r.color" stroke-width="2.2" />
                <circle :cx="r.xVal" :cy="r.cy" r="3.2" :fill="r.color" />
              </g>
            </svg>
            <svg v-else-if="pk === 'contour_surface' && contourSurfaceData" :viewBox="`0 0 ${contourSurfaceData.W} ${contourSurfaceData.H}`" class="chart-svg">
              <g v-for="c in contourSurfaceData.cells" :key="c.key">
                <rect :x="c.x" :y="c.y" :width="contourSurfaceData.cellW" :height="contourSurfaceData.cellH" :fill="c.fill" stroke="#fff" />
                <text :x="c.x + contourSurfaceData.cellW / 2" :y="c.y + 19" text-anchor="middle" font-size="8.8" font-weight="700" :fill="c.fg">{{ c.text }}</text>
              </g>
            </svg>
            <svg v-else-if="pk === 'parallel_coords' && parallelCoordsData" :viewBox="`0 0 ${parallelCoordsData.W} ${parallelCoordsData.H}`" class="chart-svg">
              <path v-for="ln in parallelCoordsData.lines" :key="ln.uid" :d="ln.path" fill="none" :stroke="ln.isHighlighted ? ln.color : '#cbd5e1'" :stroke-width="ln.isHighlighted ? 1.8 : 0.9" :opacity="ln.isHighlighted ? 0.8 : 0.2" />
              <line v-for="ax in parallelCoordsData.axes" :key="ax.key" :x1="ax.x" :y1="parallelCoordsData.padT" :x2="ax.x" :y2="parallelCoordsData.padT + parallelCoordsData.innerH" stroke="#334155" />
            </svg>
            <svg v-else-if="pk === 'heatmap_2d' && heatmapSvgData" :viewBox="`0 0 ${heatmapSvgData.W} ${heatmapSvgData.H}`" class="chart-svg">
              <g v-for="c in heatmapSvgData.cells" :key="c.key">
                <rect :x="c.x" :y="c.y" :width="heatmapSvgData.cellW" :height="heatmapSvgData.cellH" :fill="c.fill" stroke="#fff" />
              </g>
            </svg>
            <svg v-else-if="pk === 'stacked_decomp' && stackedDecompData" :viewBox="`0 0 ${stackedDecompData.W} ${stackedDecompData.H}`" class="chart-svg">
              <g v-for="b in stackedDecompData.bars.slice(0, 10)" :key="b.uid">
                <rect :x="stackedDecompData.padL" :y="b.y" :width="b.wSolo" :height="b.h" fill="#3d6b66" />
                <rect :x="stackedDecompData.padL + b.wSolo" :y="b.y" :width="b.wOvh" :height="b.h" fill="#7b8794" />
                <rect :x="stackedDecompData.padL + b.wSolo + b.wOvh" :y="b.y" :width="b.wNet" :height="b.h" fill="#2b4c7e" />
                <rect :x="stackedDecompData.padL + b.wSolo + b.wOvh + b.wNet" :y="b.y" :width="b.wTail" :height="b.h" fill="#7a4b47" />
              </g>
            </svg>
            <svg v-else-if="pk === 'bubble_pareto' && bubbleParetoData" :viewBox="`0 0 ${bubbleParetoData.W} ${bubbleParetoData.H}`" class="chart-svg">
              <rect :x="bubbleParetoData.padL" :y="bubbleParetoData.padT" :width="bubbleParetoData.innerW" :height="bubbleParetoData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
              <path :d="bubbleParetoData.paretoPath" fill="none" stroke="#7a4b47" stroke-width="1.6" stroke-dasharray="4 2" />
              <circle v-for="(p, pi) in bubbleParetoData.pts" :key="pi" :cx="p.cx" :cy="p.cy" :r="Math.max(2.5, p.rad * 0.7)" :fill="p.color" opacity="0.74" />
            </svg>
            <div v-else style="padding: 16px; text-align: center; font-size: 11.5px; color: #475569">
              已固定该视图，点击「设为主图」打开完整高清交互画布
            </div>
          </div>
        </div>
      </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.mcg-pinned-tray {
  margin-top: 10px;
  padding: 10px;
  background: #f2f6fa;
  border: 1px dashed var(--rvs-accent, #1f6f54);
  border-radius: 4px;
}
.mpt-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
  font-size: 12px;
  color: var(--rvs-accent, #1f6f54);
}
.mcg-fs-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(30, 41, 59, 0.48);
  z-index: 940;
}
.mcg-root {
  background: #f7f9fb;
  border: 1px solid #c3cdd9;
  border-top: 2px solid var(--rvs-accent);
  border-radius: 2px;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.mcg-root.is-fullscreen {
  position: fixed;
  inset: 20px;
  z-index: 950;
  box-shadow: 0 12px 36px rgba(15, 23, 42, 0.28);
  overflow: auto;
}
.mcg-dock-titlebar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  background: #dfe5ee;
  border-bottom: 1px solid #c3cdd9;
  padding: 5px 11px;
}
.mcg-title-left { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.mcg-dock-tag {
  font-family: 'Consolas', monospace;
  font-size: 9.5px;
  font-weight: 700;
  background: var(--rvs-accent);
  color: #ffffff;
  padding: 1px 6px;
  border-radius: 2px;
  letter-spacing: 0.4px;
}
.mcg-title-left h4 { font-size: 12.5px; color: #1e293b; font-weight: 700; margin: 0; }
.mcg-export-btns { display: flex; gap: 5px; flex-wrap: wrap; align-items: center; }

.mcg-layout-switch {
  display: inline-flex;
  border: 1px solid #aebac8;
  border-radius: 2px;
  overflow: hidden;
  background: #f1f5f9;
}
.mcg-layout-switch button {
  background: transparent;
  border: none;
  border-right: 1px solid #c3cdd9;
  padding: 3px 8px;
  font-size: 10.8px;
  font-weight: 700;
  color: #334155;
  cursor: pointer;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.mcg-layout-switch button:last-child { border-right: none; }
.mcg-layout-switch button.active { background: var(--rvs-accent); color: #ffffff; }

.mcg-toolbar {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px 11px;
  background: #f0f4f8;
  border-bottom: 1px solid #cbd5e1;
}

.btn-fig {
  background: #f8fafc;
  border: 1px solid #9aa7b8;
  color: #1e293b;
  padding: 3px 9px;
  border-radius: 2px;
  font-size: 11px;
  font-weight: 700;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  cursor: pointer;
}
.btn-fig:hover:not(:disabled) { background: #e6ecf3; }
.btn-fig.primary { background: var(--rvs-accent); border-color: var(--rvs-accent); color: #ffffff; }
.btn-fig.primary:hover:not(:disabled) { background: #1e3a5f; }
.btn-fig:disabled { opacity: 0.5; cursor: not-allowed; }

.chart-hierarchy-bar,
.emp-param-subbar {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}
.emp-param-subbar {
  margin-bottom: 10px;
  padding: 6px 8px;
  background: #f4f7fa;
  border: 1px solid #d5dee8;
  border-radius: 4px;
}
.chb-groups {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px;
  background: #e3e9f0;
  border: 1px solid #c5d0dd;
  border-radius: 4px;
}
.chb-grp-btn {
  border: none;
  background: transparent;
  color: #334155;
  padding: 3px 9px;
  border-radius: 3px;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}
.chb-grp-btn.active {
  background: #ffffff;
  color: var(--rvs-accent, #1f6f54);
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}
.chb-sep {
  color: #64748b;
  font-size: 12px;
  font-weight: 700;
}
.chart-type-strip {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
}
.ct-btn {
  background: #fbfcfd;
  border: 1px solid #c3cdd9;
  color: #2b3440;
  padding: 3px 8px;
  border-radius: 2px;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.ct-btn:hover { border-color: #7c8da3; background: #f2f5f9; }
.ct-btn.active { background: var(--rvs-accent); border-color: var(--rvs-accent); color: #ffffff; }
.ct-code { font-size: 9.8px; color: var(--rvs-accent); }
.ct-btn.active .ct-code { color: #dbe6f5; }

.axis-ctrl-strip {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 11px;
  font-weight: 700;
  color: #334155;
}
.axis-ctrl-strip select {
  margin-left: 3px;
  padding: 2px 6px;
  border: 1px solid #bcc7d6;
  border-radius: 2px;
  font-size: 11px;
  background: #ffffff;
  color: #1e293b;
}
.mcg-display-toggles {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  background: #e6ecf3;
  border: 1px solid #c5d0de;
  padding: 2px 8px;
  border-radius: 2px;
}
.chk-inline { display: inline-flex; align-items: center; gap: 4px; cursor: pointer; font-weight: 600; font-size: 10.8px; }
.hover-readout {
  margin-left: auto;
  background: #e4ebf3;
  border: 1px solid #bcc8d8;
  color: #1e293b;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-size: 10.8px;
  padding: 2px 8px;
  border-radius: 2px;
  font-variant-numeric: tabular-nums;
}

.mcg-empty { padding: 26px; text-align: center; font-size: 12.5px; color: #64748b; background: #f8fafc; margin: 10px; border: 1px dashed #cbd5e1; }

/* 左表右图同步停靠分屏工作台 */
.mcg-workbench {
  display: block;
  padding: 10px 12px;
}
.mcg-workbench.split-active {
  display: grid;
  grid-template-columns: 348px minmax(0, 1fr);
  gap: 10px;
  align-items: start;
}
@media (max-width: 1180px) {
  .mcg-workbench.split-active { grid-template-columns: 1fr; }
}
.mcg-table-dock {
  border: 1px solid #c3cdd9;
  border-radius: 2px;
  background: #fbfcfd;
  overflow: hidden;
}
.mcg-pane-hd {
  background: #dfe5ee;
  border-bottom: 1px solid #c3cdd9;
  padding: 5px 8px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 10.2px;
  font-weight: 700;
  color: #1e293b;
}
.btn-pane-xs {
  background: #fbfcfd;
  border: 1px solid #9aa7b8;
  color: var(--rvs-accent);
  font-size: 10px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 2px;
  cursor: pointer;
}
.mcg-table-scroll { max-height: 410px; overflow-y: auto; }
.mcg-series-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}
.mcg-series-table th,
.mcg-series-table td {
  border-bottom: 1px solid #dce3ec;
  border-right: 1px solid #e5ebf2;
  padding: 4px 6px;
  text-align: left;
}
.mcg-series-table th:last-child,
.mcg-series-table td:last-child { border-right: none; }
.mcg-series-table th {
  background: #eef2f7;
  color: #334155;
  font-size: 10px;
  font-weight: 700;
  position: sticky;
  top: 0;
  z-index: 1;
}
.mcg-series-table tbody tr:nth-child(even) { background: #f3f6fa; }
.mcg-series-table tbody tr { cursor: pointer; }
.mcg-series-table tbody tr:hover,
.mcg-series-table tbody tr.focused { background: #e5edf7; }
.mcg-series-table tbody tr.muted { opacity: 0.48; }
.mcg-series-table .num { text-align: right; font-family: 'Consolas', monospace; white-space: nowrap; }
.chk-cell { text-align: center !important; }
.sr-name-cell { display: flex; align-items: center; gap: 5px; font-weight: 600; color: #1e293b; white-space: nowrap; }
.sr-swatch { width: 9px; height: 9px; border-radius: 1px; flex-shrink: 0; display: inline-block; }
.meter-cell { min-width: 88px; }
.inline-meter {
  position: relative;
  height: 15px;
  background: #e6ecf2;
  border: 1px solid #cfd8e3;
  border-radius: 1px;
  overflow: hidden;
  display: flex;
  align-items: center;
}
.inline-meter-fill {
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  opacity: 0.28;
}
.inline-meter-txt {
  position: relative;
  z-index: 1;
  width: 100%;
  text-align: right;
  padding: 0 4px;
  font-family: 'Consolas', monospace;
  font-size: 10.2px;
  font-weight: 700;
  color: #1e293b;
}
.act-cell { text-align: center !important; }
.btn-only-xs {
  background: #f4f6f9;
  border: 1px solid #bcc7d6;
  color: #334155;
  font-size: 9.8px;
  font-weight: 700;
  padding: 1px 4px;
  border-radius: 2px;
  cursor: pointer;
}
.btn-only-xs:hover { background: var(--rvs-accent); border-color: var(--rvs-accent); color: #ffffff; }
.mcg-pane-foot {
  background: #eef2f7;
  border-top: 1px solid #d5dde8;
  padding: 4px 8px;
  font-size: 10px;
  color: #526071;
}

.mcg-canvas-area { min-width: 0; }
.quad-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
@media (max-width: 1120px) { .quad-grid { grid-template-columns: 1fr; } }
.quad-card { border: 1px solid #c5ceda; border-radius: 2px; background: #fbfcfd; overflow: hidden; }
.qc-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  padding: 5px 9px;
  margin-bottom: 5px;
  background: #e4eaf2;
  border-bottom: 1px solid #cbd4e0;
  font-size: 11.5px;
  color: #1e293b;
}
.quad-card .mini-legend,
.quad-card .chart-svg { padding: 0 8px 6px 8px; }
.btn-zoom { background: #fbfcfd; border: 1px solid #adb9c9; color: var(--rvs-accent); font-size: 10.2px; font-weight: 700; padding: 1px 7px; border-radius: 2px; cursor: pointer; white-space: nowrap; }
.btn-zoom:hover { background: var(--rvs-accent); border-color: var(--rvs-accent); color: #ffffff; }

.mini-legend { display: flex; gap: 10px; flex-wrap: wrap; font-size: 11px; color: #334155; margin-bottom: 5px; align-items: center; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.mini-legend i { display: inline-block; width: 9px; height: 9px; margin-right: 4px; vertical-align: middle; border-radius: 1px; }
.whisker-hint { color: #526071; font-size: 10.5px; margin-left: auto; }

.chart-svg { width: 100%; height: auto; display: block; }
.chart-svg.large { max-height: 380px; }
.mcg-root.is-fullscreen .chart-svg.large { max-height: 620px; }
.single-chart-stage {
  border: 1px solid #c5ceda;
  border-radius: 2px;
  background: #fbfcfd;
  padding: 8px 10px;
}

.param-impact-stage { display: flex; flex-direction: column; gap: 10px; }
.pi-tornado { background: #f4f7fa; border: 1px solid #c5ceda; border-radius: 2px; padding: 8px 10px; }
.pit-hd { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap; margin-bottom: 6px; }
.pit-hd strong { font-size: 11.5px; color: #1e293b; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.pit-hd small { font-size: 10.5px; color: #526071; }
.pit-rows { display: flex; flex-direction: column; gap: 4px; }
.pit-row { display: grid; grid-template-columns: 235px 210px 1fr auto; align-items: center; gap: 8px; background: #fbfcfd; border: 1px solid #d5dde8; padding: 4px 8px; border-radius: 2px; font-size: 11px; }
.pit-name { color: #1e293b; font-weight: 600; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.pit-name b { background: var(--rvs-accent); color: #ffffff; padding: 0 5px; border-radius: 2px; font-size: 10px; margin-right: 4px; }
.pit-track { display: flex; align-items: center; gap: 6px; background: #e8edf3; height: 16px; border-radius: 2px; overflow: hidden; padding-right: 6px; }
.pit-fill { height: 100%; background: var(--rvs-accent); opacity: 0.78; }
.pit-span { font-family: 'Consolas', monospace; font-size: 10px; font-weight: 700; color: #1e3a5f; white-space: nowrap; }
.pit-best { font-size: 10.5px; color: #334155; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
@media (max-width: 1120px) { .pit-row { grid-template-columns: 1fr; } }

/* 自定义图示数据源控制舱与双栏挑选/手动录入抽屉 */
.mcg-scope-badge {
  display: inline-block;
  margin-left: 8px;
  padding: 1px 7px;
  font-size: 10.5px;
  font-weight: 700;
  color: var(--rvs-accent, #1f6f54);
  background: #e6f0ec;
  border: 1px solid #b8d1c7;
  border-radius: 3px;
}
.mcg-data-bar {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  padding-bottom: 6px;
  border-bottom: 1px dashed #cbd5e1;
}
.mdb-lbl {
  font-size: 11px;
  font-weight: 700;
  color: #334155;
  white-space: nowrap;
}
.mdb-scope-pills {
  display: inline-flex;
  border: 1px solid #b6c4d4;
  border-radius: 3px;
  overflow: hidden;
  background: #ffffff;
}
.mdb-pill {
  border: none;
  border-right: 1px solid #cbd5e1;
  background: transparent;
  padding: 3px 10px;
  font-size: 11px;
  font-weight: 700;
  color: #334155;
  cursor: pointer;
}
.mdb-pill:last-child { border-right: none; }
.mdb-pill.active {
  background: var(--rvs-accent, #1f6f54);
  color: #ffffff;
}

.mcg-picker-drawer {
  display: grid;
  grid-template-columns: 1.15fr 1fr;
  gap: 10px;
  background: #fbfdff;
  border: 1px solid #b9c7d8;
  border-left: 3px solid var(--rvs-accent, #1f6f54);
  border-radius: 3px;
  padding: 9px 10px;
  margin: 2px 0 4px;
}
@media (max-width: 1100px) {
  .mcg-picker-drawer { grid-template-columns: 1fr; }
}
.mpd-col {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.mpd-hd {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.mpd-hd strong {
  font-size: 11.3px;
  color: #0f172a;
}
.mpd-quick-btns {
  display: inline-flex;
  gap: 4px;
  flex-wrap: wrap;
}
.mpd-filters {
  display: flex;
  gap: 5px;
  flex-wrap: wrap;
}
.mpd-inp {
  flex: 1;
  min-width: 140px;
  padding: 3px 7px;
  font-size: 11px;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
}
.mpd-sel {
  padding: 2px 6px;
  font-size: 11px;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  background: #ffffff;
}
.mpd-list {
  max-height: 196px;
  overflow-y: auto;
  border: 1px solid #d5dee8;
  border-radius: 2px;
  background: #ffffff;
}
.mpd-item {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 4px 7px;
  border-bottom: 1px solid #eef2f7;
  cursor: pointer;
  font-size: 11px;
}
.mpd-item:last-child { border-bottom: none; }
.mpd-item:hover { background: #f1f6fa; }
.mpd-item.picked { background: #edf6f2; }
.mpd-item.basket-row { cursor: default; }
.mpd-add-btn {
  padding: 2px 7px;
  font-size: 10.2px;
  font-weight: 700;
  border: 1px solid #94a3b8;
  border-radius: 2px;
  background: #f8fafc;
  color: #1e293b;
  cursor: pointer;
  white-space: nowrap;
}
.mpd-add-btn.on {
  background: var(--rvs-accent, #1f6f54);
  border-color: var(--rvs-accent, #1f6f54);
  color: #ffffff;
}
.mpd-meta {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.mpd-meta strong {
  font-size: 11px;
  color: #0f172a;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mpd-meta small {
  font-size: 10px;
  color: #64748b;
}
.mpd-num {
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  color: #334155;
  white-space: nowrap;
}
.mpd-num b { color: #8c3f39; margin-left: 2px; }
.mpd-rank {
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  font-weight: 700;
  color: var(--rvs-accent, #1f6f54);
  min-width: 22px;
}
.mpd-order-btns {
  display: inline-flex;
  gap: 3px;
}
.mpd-order-btns button {
  padding: 1px 5px;
  font-size: 10.5px;
  font-weight: 700;
  border: 1px solid #cbd5e1;
  background: #f8fafc;
  border-radius: 2px;
  cursor: pointer;
}
.mpd-order-btns button:hover:not(:disabled) {
  background: #e2e8f0;
}
.mpd-order-btns button.rm {
  color: #991b1b;
  border-color: #fecaca;
  background: #fef2f2;
}
.mpd-empty {
  padding: 18px 10px;
  text-align: center;
  font-size: 11px;
  color: #64748b;
}
.mpd-manual-box {
  background: #f4f8f6;
  border: 1px solid #c3d8cf;
  border-radius: 3px;
  padding: 7px 8px;
}
.mmb-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 6px;
  align-items: end;
}
@media (max-width: 760px) {
  .mmb-grid { grid-template-columns: repeat(2, 1fr); }
}
.mmb-grid label {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 10px;
  font-weight: 700;
  color: #334155;
}
.mmb-grid input,
.mmb-grid select {
  padding: 2px 5px;
  font-size: 10.8px;
  border: 1px solid #b8c7d6;
  border-radius: 2px;
  background: #ffffff;
}
.mmb-btns {
  display: flex;
  gap: 4px;
}
.mmb-paste {
  margin-top: 6px;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.mmb-paste textarea {
  width: 100%;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-size: 11px;
  padding: 4px 6px;
  border: 1px solid #b8c7d6;
  border-radius: 2px;
}

/* 常用图示按钮矢量微缩图标与二级专业图示条 */
.visual-pill {
  padding: 3.5px 9px;
}
.core-icon-svg {
  width: 13px;
  height: 13px;
  flex-shrink: 0;
}
.expert-chart-strip {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
  padding: 5px 7px;
  background: #e7edf4;
  border: 1px solid #cbd5e1;
  border-radius: 3px;
}
.ec-badge {
  font-size: 9px;
  padding: 0 4px;
  border-radius: 2px;
  background: rgba(31, 111, 84, 0.14);
  color: var(--rvs-accent, #1f6f54);
  font-weight: 700;
}
.ct-btn.active .ec-badge {
  background: rgba(255, 255, 255, 0.22);
  color: #ffffff;
}
</style>
