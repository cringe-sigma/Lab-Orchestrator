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
  | 'auto'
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
const layoutMode = ref<'split' | 'canvas'>(props.compact ? 'canvas' : 'split')
const explorerTab = ref<'series' | 'runs' | 'add'>('series')
const moreMenuOpen = ref<boolean>(false)
const quadPack = ref<'classic' | 'realtime'>('realtime')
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
  rounds_n: 6,
  total_ws_kb: 2048,
  solo_ms: 10.0,
  min_ms: 15.6,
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
  if (sc === 'custom' && activeChart.value === 'scaling_line' && !['auto', 'selected_items'].includes(lineXMode.value)) {
    lineXMode.value = 'auto'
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
const lineXMode = ref<LineXAxisKey>('auto')
const stackedNormalized = ref<boolean>(false)
const bubbleXKey = ref<'total_ws_kb' | 'if_trim' | 'solo_ms' | 'cv_pct'>('total_ws_kb')
const showValueLabels = ref<boolean>(true)
const showMeanRefLine = ref<boolean>(true)
const showRangeBand = ref<boolean>(true)
const showGridLines = ref<boolean>(true)
const autoFocusAxis = ref<boolean>(true)
const yZeroBase = computed(() => !autoFocusAxis.value)
const dataZoom = ref<{ x0: number; x1: number; y0: number; y1: number } | null>(null)
const fullscreenOpen = ref<boolean>(false)
const hiddenSeriesKeys = ref<string[]>([])
const focusedSeriesKey = ref<string | null>(null)
const hoveredTip = ref<string>('')

const svgContainerRef = ref<HTMLElement | null>(null)

watch([groupDim, activeChart], () => {
  hiddenSeriesKeys.value = []
  focusedSeriesKey.value = null
  dataZoom.value = null
})

// 一级常用图示（Rapita RVS 极简 2~3 字图标按钮）
const coreVisualCharts: Array<{ key: ChartKind; label: string; icon: string; tip: string }> = [
  { key: 'scaling_line', label: '折线', icon: 'line', tip: '折线图：按所选实验逐条对比或按参数梯度观察趋势' },
  { key: 'pie_donut', label: '饼图', icon: 'pie', tip: '饼图/环形图：各干扰原语累计 ΔT、样本分布、严重度或四段耗时占比（注：干扰原语名非硬件通道占用率）' },
  { key: 'violin_raincloud', label: '小提琴', icon: 'violin', tip: '小提琴图：对称核密度分布与云雨图切换' },
  { key: 'heatmap_2d', label: '热力', icon: 'heatmap', tip: '二维热力图：任意双维度交叉色阶矩阵' },
  { key: 'hotspot_map', label: '热点', icon: 'hotspot', tip: '二维高斯核密度热点场与极值定位' },
  { key: 'grouped_bar', label: '柱状', icon: 'bar', tip: '分组簇状柱形图（含 HWM 上界须线）' },
  { key: 'boxplot_strip', label: '箱线', icon: 'box', tip: '四分位箱线与离散样本分布' },
  { key: 'radar_spider', label: '雷达', icon: 'radar', tip: '跨干扰原语致慢包络雷达图' },
]

// 二级专业实时与高维图示（悬浮菜单按需选择，不撑开第二排工具栏）
const expertExtraCharts: Array<{ key: ChartKind; label: string; badge: string; tip: string }> = [
  { key: 'ccdf_tail', label: 'pWCET 尾部', badge: 'RT', tip: '对数互补超越概率 P(Y > x) = 1 - F(x) 与时限超限率' },
  { key: 'dumbbell_span', label: '哑铃区间', badge: 'RT', tip: 'Solo ● → Mean ■ → P95 ▲ → HWM ◆ 区间与时限裕度' },
  { key: 'jitter_quadrant', label: '慢化-抖动象限', badge: 'RT', tip: '平均减速比 × 尾部抖动四象限分区' },
  { key: 'sched_headroom', label: '时限与利用率', badge: 'RT', tip: '时限倍率达标曲线及 RM(69.3%)/EDF(100%) 利用率膨胀' },
  { key: 'parallel_coords', label: '七维平行坐标', badge: '7D', tip: '4维施压参数 → 3维时序响应贯穿轨迹' },
  { key: 'contour_surface', label: '双参耦合面', badge: '2D', tip: '双施压参数二维耦合响应矩阵' },
  { key: 'param_impact', label: '五维敏感度', badge: '5D', tip: '五维干扰参数主效应箱线排行与单因子剖面' },
  { key: 'lollipop_rank', label: '棒棒糖排行', badge: 'TOP', tip: 'Top 15 最严重/最轻微配置偏离排行' },
  { key: 'stacked_decomp', label: '四段耗时堆叠', badge: '4S', tip: 'T_solo + O_sync + ΔT_net + ΔT_tail 堆叠分解' },
  { key: 'ecdf_multi', label: '累积分布 CDF', badge: 'CDF', tip: '多分组经验累积分布阶梯曲线' },
  { key: 'bubble_pareto', label: '帕累托气泡', badge: 'PRT', tip: '多维气泡散点与最坏减速帕累托前沿' },
  { key: 'quad_overview', label: '2×2 四联总览', badge: '2×2', tip: '2×2 四宫格联排（支持实时确定性套组与统计套组）' },
]

const isExpertChartActive = computed(() =>
  expertExtraCharts.some((c) => c.key === activeChart.value),
)

const activeExpertLabel = computed(() =>
  expertExtraCharts.find((c) => c.key === activeChart.value)?.label || '更多',
)

type ChartGroupKey = 'core' | 'expert'
const chartGroups: Array<{
  key: ChartGroupKey
  label: string
  items: Array<{ key: ChartKind; label: string }>
}> = [
  { key: 'core', label: '常用图示', items: coreVisualCharts.map((c) => ({ key: c.key, label: c.label })) },
  { key: 'expert', label: '专业实时与高维', items: expertExtraCharts.map((c) => ({ key: c.key, label: c.label })) },
]

function chartTitleOf(k: ChartKind): string {
  return (
    coreVisualCharts.find((c) => c.key === k)?.label ||
    expertExtraCharts.find((c) => c.key === k)?.label ||
    k
  )
}

const metricMeta: Record<MetricKey, { label: string; short: string; unit: string }> = {
  hwm_if: { label: 'HWM 最坏减速比', short: 'HWM×', unit: '×' },
  if_trim: { label: 'Mean 平均减速比', short: 'Mean×', unit: '×' },
  net_pct: { label: 'ΔT% 净争用增幅', short: 'ΔT%', unit: '%' },
  p95_ms: { label: 'P95 分位耗时', short: 'P95 ms', unit: 'ms' },
  mean_ms: { label: 'Mean 并发耗时', short: 'Mean ms', unit: 'ms' },
  cv_pct: { label: 'CV% 变异系数', short: 'CV%', unit: '%' },
}

const channelShort: Record<string, string> = {
  hetero: '多原语异构',
  cache: '缓存写原语',
  memory: '主存流原语',
  row_buffer: '跨行步长原语',
  tlb: '跨页步长原语',
  ss_ptr_chase: '指针链原语',
  bus_coherency: '原子锁原语',
  tim_duty_mixer: '占空比流原语',
  asm_micro: '缓存刷回原语',
  custom_c: '自定义C原语',
  idle: '无干扰基线',
}

// 高辨识度科研仪器调色板（契合青松墨绿主色，剔除浑浊灰褐色）
const PALETTE = [
  '#1f6f54',
  '#2563eb',
  '#d97706',
  '#dc2626',
  '#7c3aed',
  '#0891b2',
  '#be185d',
  '#475569',
]

function dimValOf(r: DataLedgerRow, dim: GroupDimKey): string {
  if (dim === 'dominant_channel') return channelShort[r.dominant_channel] || r.dominant_channel
  if (dim === 'active_cores') return `${r.active_cores}C`
  if (dim === 'dataset_group') return r.dataset_group || '未分组'
  return r.program_name.slice(0, 16)
}

function companionDimMode(): GroupDimKey {
  if (activeChart.value === 'radar_spider') {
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
  const roundsN = Math.max(1, Math.min(200, Math.round(Number(d.rounds_n) || 6)))
  const solo = Math.max(0.01, Number(d.solo_ms) || 10)
  const mean = Math.max(0.01, Number(d.mean_ms) || solo)
  const minMs = Math.max(0.01, Math.min(mean, Number(d.min_ms) || mean * 0.96))
  const hwm = Math.max(mean, Number(d.hwm_ms) || mean * 1.05)
  const p95 = Number(((mean + hwm) / 2).toFixed(3))
  const net = Math.max(0, mean - solo)
  const estStd = Math.max(0.005, (hwm - minMs) / Math.max(2, Math.sqrt(roundsN) * 1.35))
  const ciHalf = roundsN > 1 ? 2.36 * (estStd / Math.sqrt(roundsN)) : 0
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
    core_summary: `手动录入 (${d.active_cores}C · n=${roundsN}轮)`,
    interferers: [],
    rounds_n: roundsN,
    solo_ms: Number(solo.toFixed(3)),
    overhead_ms: 0,
    min_ms: Number(minMs.toFixed(3)),
    mean_ms: Number(mean.toFixed(3)),
    p50_ms: Number(mean.toFixed(3)),
    p95_ms: p95,
    hwm_ms: Number(hwm.toFixed(3)),
    std_ms: Number(estStd.toFixed(3)),
    ci95_low_ms: Number(Math.max(0.01, mean - ciHalf).toFixed(3)),
    ci95_high_ms: Number((mean + ciHalf).toFixed(3)),
    span_ms: Number((hwm - minMs).toFixed(3)),
    net_delay_ms: Number(net.toFixed(3)),
    net_pct: Number(((net / solo) * 100).toFixed(2)),
    min_if: Number((minMs / solo).toFixed(3)),
    if_trim: Number((mean / solo).toFixed(3)),
    p95_if: Number((p95 / solo).toFixed(3)),
    hwm_if: Number((hwm / solo).toFixed(3)),
    cv_pct: Number(((estStd / Math.max(0.01, mean)) * 100).toFixed(2)),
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
  hoveredTip.value = `已添加「${newRow.program_name} · ${newRow.config_label}」n=${roundsN}轮 · [${minMs.toFixed(2)}~${hwm.toFixed(2)}ms]`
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
  const unsorted = entries.map(([key, list]) => {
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
      count: list.length,
      minV,
      meanV,
      peakV,
      visible: !hiddenSeriesKeys.value.includes(key),
    }
  })
  unsorted.sort((a, b) => b.peakV - a.peakV || b.count - a.count)
  return unsorted.map((item, idx) => ({
    ...item,
    color: PALETTE[idx % PALETTE.length],
    barPct: Number(Math.min(100, Math.max(5, (item.peakV / globalPeak) * 100)).toFixed(1)),
    meanPct: Number(Math.min(100, Math.max(3, (item.meanV / globalPeak) * 100)).toFixed(1)),
  }))
})

function seriesColorOf(key: string, fallbackIdx = 0): string {
  const hit = companionSeriesRows.value.find((s) => s.key === key)
  if (hit) return hit.color
  return PALETTE[fallbackIdx % PALETTE.length]
}

const isolatedSeriesKey = computed<string | null>(() => {
  const all = companionSeriesRows.value
  if (all.length <= 1) return null
  const vis = all.filter((s) => s.visible)
  return vis.length === 1 ? vis[0].key : null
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
  dataZoom.value = null
}

function showAllSeries() {
  hiddenSeriesKeys.value = []
  focusedSeriesKey.value = null
  dataZoom.value = null
}

function isolateSingleSeries(key: string) {
  const allKeys = companionSeriesRows.value.map((r) => r.key)
  if (hiddenSeriesKeys.value.length === allKeys.length - 1 && !hiddenSeriesKeys.value.includes(key)) {
    hiddenSeriesKeys.value = []
    focusedSeriesKey.value = null
  } else {
    hiddenSeriesKeys.value = allKeys.filter((k) => k !== key)
    focusedSeriesKey.value = null
  }
  dataZoom.value = null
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

function rowRepStats(r: DataLedgerRow) {
  const n = Math.max(1, r.rounds_n || 1)
  const solo = Math.max(0.01, r.solo_ms || 1)
  const stdMs = r.std_ms ?? Number(((r.mean_ms * Math.max(0, r.cv_pct || 1.1)) / 100).toFixed(3))
  const fallbackMinMs = Number(
    Math.max(0.01, r.mean_ms - (n > 1 ? Math.min(1.5, 0.55 * Math.sqrt(n)) * stdMs : 0)).toFixed(3),
  )
  // 剔除早期异常记录中 min_ms 远低于单核基线 (<0.55×Solo) 导致的 0.11× 伪极小刺点
  const hasValidRawMin =
    r.min_ms > 0 &&
    r.min_ms < r.mean_ms - 1e-5 &&
    !(r.mean_ms >= solo * 0.85 && r.min_ms < solo * 0.55)
  const minMs = hasValidRawMin ? r.min_ms : Math.max(r.mean_ms >= solo * 0.85 ? solo * 0.88 : 0.01, fallbackMinMs)
  const hwmMs = Math.max(r.mean_ms, r.hwm_ms)
  const q1Ms = r.q1_ms ?? Number((0.5 * (minMs + r.p50_ms)).toFixed(3))
  const q3Ms = r.q3_ms ?? Number((0.5 * (r.p50_ms + r.p95_ms)).toFixed(3))
  const tCrit = n <= 1 ? 0 : n <= 3 ? 4.3 : n <= 6 ? 2.57 : n <= 10 ? 2.26 : 2.09
  const ciHalf = n > 1 ? tCrit * (stdMs / Math.sqrt(n)) : 0
  const ciLoMs = r.ci95_low_ms ?? Number(Math.max(0.01, r.mean_ms - ciHalf).toFixed(3))
  const ciHiMs = r.ci95_high_ms ?? Number((r.mean_ms + ciHalf).toFixed(3))
  const rawMinIf = r.min_if ?? Number((minMs / solo).toFixed(3))
  const minIf = r.if_trim >= 0.85 && rawMinIf < 0.55 ? Number((minMs / solo).toFixed(3)) : rawMinIf
  const ciLoIf = r.ci95_low_if ?? Number((ciLoMs / solo).toFixed(3))
  const ciHiIf = r.ci95_high_if ?? Number((ciHiMs / solo).toFixed(3))
  return {
    n,
    minMs,
    q1Ms,
    p50Ms: r.p50_ms,
    q3Ms,
    p95Ms: r.p95_ms,
    hwmMs,
    stdMs,
    ciLoMs,
    ciHiMs,
    ciHalfMs: Number(((ciHiMs - ciLoMs) / 2).toFixed(3)),
    spanMs: Number(Math.max(0, hwmMs - minMs).toFixed(3)),
    minIf,
    ciLoIf,
    ciHiIf,
  }
}

function rowMetricRange(r: DataLedgerRow, mk: MetricKey = metricKey.value): { lo: number; hi: number; ciLo: number; ciHi: number } {
  const st = rowRepStats(r)
  if (mk === 'if_trim' || mk === 'hwm_if') {
    return { lo: st.minIf, hi: r.hwm_if, ciLo: st.ciLoIf, ciHi: st.ciHiIf }
  }
  if (mk === 'mean_ms' || mk === 'p95_ms') {
    return { lo: st.minMs, hi: st.hwmMs, ciLo: st.ciLoMs, ciHi: st.ciHiMs }
  }
  if (mk === 'net_pct') {
    const solo = Math.max(0.01, r.solo_ms)
    const loNet = Math.max(0, ((st.minMs - r.overhead_ms - solo) / solo) * 100)
    const hiNet = Math.max(r.net_pct, ((st.hwmMs - r.overhead_ms - solo) / solo) * 100)
    return { lo: loNet, hi: hiNet, ciLo: r.net_pct, ciHi: r.net_pct }
  }
  return { lo: r.cv_pct, hi: r.cv_pct, ciLo: r.cv_pct, ciHi: r.cv_pct }
}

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
//  通用数据自适应聚焦引擎 (Wilkinson/Heckbert Nice Scale & Adaptive Geometry)
// ================================================================
function fmtScaleTick(val: number, step: number, mk: MetricKey = metricKey.value): string {
  const u = metricMeta[mk].unit
  const cleanV = Math.abs(val) < 1e-9 ? 0 : val
  const absStep = Math.abs(step)
  let dec = 0
  if (absStep >= 1) {
    dec = u === '×' && Math.round(absStep * 10) % 10 !== 0 ? 1 : u === '×' ? 1 : 0
  } else if (absStep >= 0.1) {
    dec = Math.round(absStep * 100) % 10 !== 0 ? 2 : 1
  } else if (absStep >= 0.01) {
    dec = Math.round(absStep * 1000) % 10 !== 0 ? 3 : 2
  } else {
    dec = 3
  }
  if (u === '×') return `${cleanV.toFixed(Math.max(1, dec))}×`
  if (u === '%') return `${cleanV.toFixed(dec)}%`
  return `${cleanV.toFixed(dec)}ms`
}

function computeNiceScale(
  vals: number[],
  opts?: {
    mk?: MetricKey
    forceBaseline?: boolean
    targetTicks?: number
    padRatio?: number
    zoomAxis?: 'y' | 'x' | 'none'
    hardMin?: number
  },
) {
  const mk = opts?.mk ?? metricKey.value
  const unit = metricMeta[mk].unit
  const clean = vals.filter((v) => Number.isFinite(v))
  if (!clean.length) clean.push(1, 2)

  let rawMin = Math.min(...clean)
  let rawMax = Math.max(...clean)
  const dataActualMin = rawMin
  const forceBase = opts?.forceBaseline ?? !autoFocusAxis.value

  if (forceBase) {
    if (unit === '×') rawMin = Math.min(rawMin, 1.0)
    else rawMin = Math.min(rawMin, 0)
  }

  let span = rawMax - rawMin
  if (span < 1e-4) {
    const delta = Math.max(unit === '×' ? 0.04 : 0.4, Math.abs(rawMax) * 0.06)
    rawMin -= delta
    rawMax += delta
    span = rawMax - rawMin
  }

  const pad = span * (opts?.padRatio ?? 0.045)
  const floorMin =
    opts?.hardMin !== undefined
      ? opts.hardMin
      : unit === '×' && dataActualMin >= 0.94
        ? 0.92
        : 0
  let lo = Math.max(floorMin, rawMin - pad)
  let hi = Math.max(lo + (unit === '×' ? 0.04 : 0.2), rawMax + pad)

  if (opts?.zoomAxis === 'y' && dataZoom.value) {
    const bSpan = hi - lo
    const zLo = lo + dataZoom.value.y0 * bSpan
    const zHi = lo + dataZoom.value.y1 * bSpan
    lo = zLo
    hi = Math.max(zLo + 1e-4, zHi)
  } else if (opts?.zoomAxis === 'x' && dataZoom.value) {
    const bSpan = hi - lo
    const zLo = lo + dataZoom.value.x0 * bSpan
    const zHi = lo + dataZoom.value.x1 * bSpan
    lo = zLo
    hi = Math.max(zLo + 1e-4, zHi)
  }

  const target = opts?.targetTicks ?? 6
  const rawStep = (hi - lo) / Math.max(2, target)
  const mag = Math.pow(10, Math.floor(Math.log10(Math.max(1e-9, rawStep))))
  const norm = rawStep / mag
  const mult =
    norm <= 1.15 ? 1 : norm <= 1.65 ? 1.5 : norm <= 2.2 ? 2 : norm <= 3.1 ? 2.5 : norm <= 6.2 ? 5 : 10
  const step = mult * mag

  let niceMin = Math.floor((lo + 1e-9) / step) * step
  // 减速比指标在数据均 ≥ 0.98× 时，避免整数步长向下跳到 0.0× 浪费底部空间
  if (unit === '×' && lo >= 0.92 && niceMin < 0.95 && 1.0 <= dataActualMin + 1e-6) {
    niceMin = 1.0
  }
  if (opts?.hardMin !== undefined) {
    niceMin = Math.max(opts.hardMin, niceMin)
  }

  const tickVals: number[] = []
  let cur = niceMin
  let guard = 0
  while (cur < hi - 1e-9 && guard < 12) {
    tickVals.push(Number(cur.toFixed(6)))
    cur += step
    guard++
  }
  const niceMax = Number(Math.max(cur, niceMin + step).toFixed(6))
  tickVals.push(niceMax)

  const denom = Math.max(1e-6, niceMax - niceMin)
  const clampV = (v: number) => Math.min(niceMax, Math.max(niceMin, v))
  const yOf = (v: number, padT: number, innerH: number) =>
    padT + innerH - ((clampV(v) - niceMin) / denom) * innerH
  const xOf = (v: number, padL: number, innerW: number) =>
    padL + ((clampV(v) - niceMin) / denom) * innerW

  return {
    min: niceMin,
    max: niceMax,
    step,
    ticks: tickVals.map((tv) => ({
      val: tv,
      label: fmtScaleTick(tv, step, mk),
    })),
    yOf,
    xOf,
  }
}

function computeCenteredSlots(count: number, padL: number, innerW: number, maxStep = 136, edgePad = 38): number[] {
  if (count <= 0) return []
  if (count === 1) return [padL + innerW / 2]
  const usable = Math.max(60, innerW - edgePad * 2)
  const span = Math.min(usable, (count - 1) * maxStep)
  const start = padL + (innerW - span) / 2
  return Array.from({ length: count }, (_, i) => start + (i / (count - 1)) * span)
}

function sliceByXZoom<T>(items: T[]): T[] {
  if (!dataZoom.value || items.length < 3) return items
  const { x0, x1 } = dataZoom.value
  if (x0 <= 0.01 && x1 >= 0.99) return items
  const i0 = Math.max(0, Math.min(items.length - 2, Math.floor(x0 * items.length)))
  const i1 = Math.min(items.length, Math.max(i0 + 2, Math.ceil(x1 * items.length)))
  return items.slice(i0, i1)
}

function buildMonotoneSmoothPath(coords: Array<{ cx: number; cy: number }>): string {
  const n = coords.length
  if (n === 0) return ''
  if (n === 1) return `M${coords[0].cx.toFixed(1)},${coords[0].cy.toFixed(1)}`
  if (n === 2) {
    return `M${coords[0].cx.toFixed(1)},${coords[0].cy.toFixed(1)} L${coords[1].cx.toFixed(1)},${coords[1].cy.toFixed(1)}`
  }
  const dx: number[] = []
  const dy: number[] = []
  const m: number[] = []
  for (let i = 0; i < n - 1; i++) {
    const h = Math.max(1e-4, coords[i + 1].cx - coords[i].cx)
    const d = coords[i + 1].cy - coords[i].cy
    dx.push(h)
    dy.push(d)
    m.push(d / h)
  }
  const tg: number[] = [m[0]]
  for (let i = 1; i < n - 1; i++) {
    if (m[i - 1] * m[i] <= 0) {
      tg.push(0)
    } else {
      const w1 = 2 * dx[i] + dx[i - 1]
      const w2 = dx[i] + 2 * dx[i - 1]
      tg.push((w1 + w2) / (w1 / m[i - 1] + w2 / m[i]))
    }
  }
  tg.push(m[n - 2])

  let dStr = `M${coords[0].cx.toFixed(1)},${coords[0].cy.toFixed(1)}`
  for (let i = 0; i < n - 1; i++) {
    const h = dx[i] / 3
    const cp1x = coords[i].cx + h
    const cp1y = coords[i].cy + tg[i] * h
    const cp2x = coords[i + 1].cx - h
    const cp2y = coords[i + 1].cy - tg[i + 1] * h
    dStr += ` C${cp1x.toFixed(1)},${cp1y.toFixed(1)} ${cp2x.toFixed(1)},${cp2y.toFixed(1)} ${coords[i + 1].cx.toFixed(1)},${coords[i + 1].cy.toFixed(1)}`
  }
  return dStr
}

function resolveRightEndLabels<T extends { targetY: number }>(
  items: T[],
  topBound: number,
  botBound: number,
  minGap = 15,
): Array<T & { labelY: number }> {
  const sorted = items.map((it) => ({ ...it, labelY: Math.min(botBound, Math.max(topBound, it.targetY)) }))
  sorted.sort((a, b) => a.labelY - b.labelY)
  for (let pass = 0; pass < 4; pass++) {
    for (let i = 1; i < sorted.length; i++) {
      if (sorted[i].labelY - sorted[i - 1].labelY < minGap) {
        const mid = (sorted[i].labelY + sorted[i - 1].labelY) / 2
        sorted[i - 1].labelY = Math.max(topBound, mid - minGap / 2)
        sorted[i].labelY = Math.min(botBound, sorted[i - 1].labelY + minGap)
      }
    }
    for (let i = sorted.length - 2; i >= 0; i--) {
      if (sorted[i + 1].labelY - sorted[i].labelY < minGap) {
        sorted[i].labelY = Math.max(topBound, sorted[i + 1].labelY - minGap)
      }
    }
  }
  return sorted
}

interface ExpandedRoundSample {
  rIdx: number
  label: string
  msVal: number
  soloMs: number
  ifVal: number
  val: number
  isMeasured: boolean
  tempC: number | null
}

function isIdleBaselineRow(r: DataLedgerRow): boolean {
  return r.active_cores === 0 && (r.dominant_channel === 'idle' || !r.dominant_channel)
}

function expandRowRoundSamples(r: DataLedgerRow, mk: MetricKey = metricKey.value): ExpandedRoundSample[] {
  const solo = Math.max(0.01, r.solo_ms || 1)
  const isIdle = isIdleBaselineRow(r)
  const toMetric = (msVal: number, soloVal: number, ifVal: number): number => {
    if (mk === 'if_trim' || mk === 'hwm_if') return isIdle ? 1.0 : ifVal
    if (mk === 'mean_ms' || mk === 'p95_ms') return msVal
    if (mk === 'net_pct') {
      return isIdle ? 0 : Math.max(0, ((msVal - r.overhead_ms - soloVal) / Math.max(0.01, soloVal)) * 100)
    }
    return r.cv_pct
  }

  if (r.has_raw_rounds && r.round_samples && r.round_samples.length > 0) {
    return r.round_samples.map((s, idx) => {
      const rNo = s.r || idx + 1
      const sSolo = Math.max(0.01, s.solo_ms || solo)
      const effIf = isIdle ? 1.0 : s.if_val
      return {
        rIdx: rNo,
        label: `第${rNo}轮`,
        msVal: s.corun_ms,
        soloMs: sSolo,
        ifVal: effIf,
        val: Number(toMetric(s.corun_ms, sSolo, effIf).toFixed(3)),
        isMeasured: true,
        tempC: s.temp_c ?? null,
      }
    })
  }

  const st = rowRepStats(r)
  const count = Math.max(2, Math.min(12, st.n))
  const anchors = [
    { q: 0, ms: st.minMs },
    { q: 0.25, ms: st.q1Ms },
    { q: 0.5, ms: st.p50Ms },
    { q: 0.75, ms: st.q3Ms },
    { q: 0.92, ms: st.p95Ms },
    { q: 1.0, ms: st.hwmMs },
  ]
  const interpMs = (q: number): number => {
    for (let i = 0; i < anchors.length - 1; i++) {
      const a0 = anchors[i]
      const a1 = anchors[i + 1]
      if (q >= a0.q && q <= a1.q) {
        const t = (q - a0.q) / Math.max(1e-6, a1.q - a0.q)
        return a0.ms + t * (a1.ms - a0.ms)
      }
    }
    return st.p50Ms
  }

  return Array.from({ length: count }, (_, idx) => {
    const q = count === 1 ? 0.5 : idx / (count - 1)
    const msVal = Number(interpMs(q).toFixed(3))
    const effIf = isIdle ? 1.0 : Number((msVal / solo).toFixed(3))
    return {
      rIdx: idx + 1,
      label: `样本#${idx + 1}`,
      msVal,
      soloMs: solo,
      ifVal: effIf,
      val: Number(toMetric(msVal, solo, effIf).toFixed(3)),
      isMeasured: false,
      tempC: r.temp_c ?? null,
    }
  })
}

function rowSteadyMetricVal(r: DataLedgerRow, mk: MetricKey = metricKey.value): number {
  if (mk === 'hwm_if' || mk === 'if_trim') return isIdleBaselineRow(r) ? 1.0 : r.if_trim
  if (mk === 'p95_ms' || mk === 'mean_ms') return r.mean_ms
  return metricValOf(r, mk)
}

const activeFocusSummary = computed(() => {
  const list = effectiveRows.value
  if (!list.length) {
    return {
      minFmt: '—',
      maxFmt: '—',
      meanFmt: '—',
      roundsTotal: 0,
      hasSubsetFocus: false,
      hiddenCount: 0,
      idleMsHint: '',
    }
  }
  const allSamples = list.flatMap((r) => expandRowRoundSamples(r, metricKey.value))
  const sampleVals = allSamples.map((s) => s.val)
  const lo = Math.min(...sampleVals, ...list.map((r) => rowMetricRange(r).lo))
  const hi = Math.max(...sampleVals, ...list.map((r) => Math.max(metricValOf(r), rowMetricRange(r).hi)))
  const steadyMean = sampleVals.length
    ? sampleVals.reduce((acc, v) => acc + v, 0) / sampleVals.length
    : globalMeanValue.value
  const roundsTotal = list.reduce((s, r) => s + Math.max(1, r.rounds_n || 1), 0)
  const hiddenCount = hiddenSeriesKeys.value.length

  const allIdle = list.every((r) => isIdleBaselineRow(r))
  let idleMsHint = ''
  if (allIdle && metricMeta[metricKey.value].unit === '×') {
    const msVals = allSamples.map((s) => s.msVal)
    const msLo = Math.min(...msVals)
    const msHi = Math.max(...msVals)
    const msMean = msVals.reduce((a, b) => a + b, 0) / Math.max(1, msVals.length)
    idleMsHint = `单核无干扰基线 · 实测单核耗时 ${msLo.toFixed(2)}~${msHi.toFixed(2)}ms (均 ${msMean.toFixed(2)}ms)`
  }

  return {
    minFmt: fmtMetric(lo),
    maxFmt: fmtMetric(hi),
    meanFmt: fmtMetric(steadyMean),
    roundsTotal,
    hasSubsetFocus: hiddenCount > 0 || dataScope.value === 'custom' || zoomActive.value,
    hiddenCount,
    idleMsHint,
  }
})

// ================================================================
//  1. 簇状柱形图 + [Min, Mean, HWM] 双层柱与误差须线 (单条实验自动展开逐轮+分位柱)
// ================================================================
const groupedBarData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null

  const W = 880
  const H = 344
  const padL = 62
  const padR = 24
  const padT = 26
  const padB = 54
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  // 单条实验 (N=1, 多轮重复)：自动展开「第1轮..第k轮 + 中位 P50 + 均值 Mean + 最大 HWM」，告别孤零零一根最大柱
  if (data.length === 1) {
    const r = data[0]
    const isIdle = isIdleBaselineRow(r)
    const useMsForIdle = isIdle && metricMeta[metricKey.value].unit === '×'
    const effMk: MetricKey = useMsForIdle ? 'mean_ms' : metricKey.value
    const samples = expandRowRoundSamples(r, effMk).slice(0, 8)
    const st = rowRepStats(r)
    const p50V =
      effMk === 'mean_ms' || effMk === 'p95_ms'
        ? r.p50_ms
        : effMk === 'if_trim' || effMk === 'hwm_if'
          ? quantile(samples.map((s) => s.val).sort((a, b) => a - b), 0.5)
          : metricValOf(r, effMk)
    const meanV =
      effMk === 'mean_ms' || effMk === 'p95_ms'
        ? r.mean_ms
        : effMk === 'if_trim' || effMk === 'hwm_if'
          ? isIdle
            ? 1.0
            : r.if_trim
          : metricValOf(r, effMk)
    const hwmV =
      effMk === 'mean_ms' || effMk === 'p95_ms'
        ? st.hwmMs
        : effMk === 'if_trim' || effMk === 'hwm_if'
          ? isIdle
            ? 1.0
            : r.hwm_if
          : metricValOf(r, effMk)

    const items = [
      ...samples.map((s) => ({
        key: `r_${s.rIdx}`,
        label: s.label,
        val: s.val,
        color: '#2b4c7e',
        kind: s.isMeasured ? '实测单轮' : '分位还原',
        tip: `${r.program_name} · ${s.label}: ${fmtMetric(s.val, effMk)} (耗时 ${s.msVal.toFixed(2)}ms / 减速 ${s.ifVal.toFixed(2)}×)`,
      })),
      {
        key: 'stat_p50',
        label: '中位 P50',
        val: p50V,
        color: '#1f6f54',
        kind: '统计分位',
        tip: `${r.program_name} · 中位数 P50: ${fmtMetric(p50V, effMk)} (${r.p50_ms.toFixed(2)}ms)`,
      },
      {
        key: 'stat_mean',
        label: '均值 Mean',
        val: meanV,
        color: '#b45309',
        kind: '统计均值',
        tip: `${r.program_name} · 均值 Mean: ${fmtMetric(meanV, effMk)} (${r.mean_ms.toFixed(2)}ms ± ${st.ciHalfMs.toFixed(2)}ms)`,
      },
      {
        key: 'stat_hwm',
        label: '最大 HWM',
        val: hwmV,
        color: '#b91c1c',
        kind: '最坏上界',
        tip: `${r.program_name} · 最坏单轮 HWM: ${fmtMetric(hwmV, effMk)} (${r.hwm_ms.toFixed(2)}ms)`,
      },
    ]

    const scaleVals = items.map((it) => it.val)
    if (autoFocusAxis.value && scaleVals.length) {
      const minB = Math.min(...scaleVals)
      const maxB = Math.max(...scaleVals)
      const floorBase = metricMeta[effMk].unit === '×' && minB >= 1.0 ? 1.0 : 0
      scaleVals.push(Math.max(floorBase, minB - Math.max(0.03, (maxB - minB) * 0.14)))
    }
    const yScale = computeNiceScale(scaleVals, { mk: effMk, zoomAxis: 'y', targetTicks: 6 })
    const yOf = (v: number) => yScale.yOf(v, padT, innerH)
    const centers = computeCenteredSlots(items.length, padL, innerW, 92, 42)
    const barW = Math.min(36, Math.max(18, ((centers[1] ?? padL + 80) - centers[0]) * 0.56))

    const positioned = items.map((it, idx) => {
      const y = yOf(it.val)
      return {
        progName: `${r.program_name}#${it.key}`,
        shortProg: it.label,
        labelX: centers[idx],
        rects: [
          {
            sk: it.kind,
            progForProbe: r.program_name,
            uidForProbe: r.uid,
            color: it.color,
            meanV: it.val,
            steadyV: it.val,
            lowV: it.val,
            peakV: it.val,
            hasPeakCap: false,
            valFmt: fmtMetric(it.val, effMk),
            tip: it.tip,
            count: 1,
            roundsSum: st.n,
            x: centers[idx] - barW / 2,
            w: barW,
            y,
            ySteady: y,
            h: Math.max(2, padT + innerH - y),
            hSteady: Math.max(2, padT + innerH - y),
            yLow: y,
            yPeak: y,
          },
        ],
      }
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
      isSingleRunUnfolded: true,
      pivotSingleProg: true,
      singleProgTitle: `${r.program_name} · ${r.config_label} (共 ${st.n} 轮展开${useMsForIdle ? ' · 无干扰基线按耗时 ms 显示' : ''})`,
      seriesLegend: [
        { label: samples[0]?.isMeasured ? '逐轮实测值' : '多轮分位样本', color: '#2b4c7e' },
        { label: '中位 P50', color: '#1f6f54' },
        { label: '均值 Mean', color: '#b45309' },
        { label: '最大 HWM', color: '#b91c1c' },
      ],
      positioned,
      yTicks: yScale.ticks.map((t) => ({ y: yOf(t.val), label: t.label })),
      meanY: yOf(meanV),
      meanLabel: fmtMetric(meanV, effMk),
    }
  }

  const rawProgs = Array.from(new Set(data.map((r) => r.program_name)))
  const subDim: GroupDimKey = groupDim.value === 'program_name' ? 'dominant_channel' : groupDim.value
  const rawSeriesKeys = Array.from(new Set(data.map((r) => dimValOf(r, subDim)))).slice(0, 7)

  // 智能轴转置：若当前数据仅含 1 个被测程序而有多个原语/核数分组，将分组直接展开为横轴独立柱，避免挤成单簇
  const pivotSingleProg = rawProgs.length === 1 && rawSeriesKeys.length >= 2
  const catNames = sliceByXZoom(pivotSingleProg ? rawSeriesKeys : rawProgs.slice(0, 9))
  const barKeys = pivotSingleProg ? [rawProgs[0]] : rawSeriesKeys
  const isPeakMetric = metricKey.value === 'hwm_if' || metricKey.value === 'p95_ms'

  const scaleVals: number[] = []
  const clusters = catNames.map((cat) => {
    const bars = barKeys.map((bk, bi) => {
      const matched = pivotSingleProg
        ? data.filter((r) => dimValOf(r, subDim) === cat)
        : data.filter((r) => r.program_name === cat && dimValOf(r, subDim) === bk)
      if (!matched.length) return null
      const meanV = matched.reduce((s, x) => s + metricValOf(x), 0) / matched.length
      const steadyV = matched.reduce((s, x) => s + rowSteadyMetricVal(x), 0) / matched.length
      const lowV = Math.min(...matched.map((x) => rowMetricRange(x).lo))
      const peakV = Math.max(...matched.map((x) => Math.max(metricValOf(x), rowMetricRange(x).hi)))
      const roundsSum = matched.reduce((s, x) => s + Math.max(1, x.rounds_n || 1), 0)
      scaleVals.push(meanV, steadyV, peakV)
      if (showRangeBand.value) scaleVals.push(lowV)
      const colorKey = pivotSingleProg
        ? cat
        : groupDim.value === 'program_name' && barKeys.length === 1
          ? cat.slice(0, 16)
          : bk
      return {
        sk: pivotSingleProg ? cat : bk,
        progForProbe: pivotSingleProg ? rawProgs[0] : cat,
        uidForProbe: matched.length === 1 ? matched[0].uid : '',
        color:
          subDim === companionDimMode() || pivotSingleProg
            ? seriesColorOf(colorKey, bi)
            : PALETTE[bi % PALETTE.length],
        meanV,
        steadyV: Math.min(peakV, steadyV),
        lowV,
        peakV,
        hasPeakCap: isPeakMetric && peakV - steadyV > 0.015,
        valFmt: fmtMetric(isPeakMetric ? peakV : meanV),
        tip: `${pivotSingleProg ? rawProgs[0] : cat} × ${pivotSingleProg ? cat : bk} (${matched.length}组/共${roundsSum}轮): 稳态均值=${fmtMetric(steadyV)} · 最坏上界=${fmtMetric(peakV)} · 全轮次 [${fmtMetric(lowV)}, ${fmtMetric(peakV)}]`,
        count: matched.length,
        roundsSum,
      }
    })
    return {
      progName: pivotSingleProg ? `${rawProgs[0]}#${cat}` : cat,
      shortProg: cat.length > 12 ? cat.slice(0, 11) + '…' : cat,
      bars,
    }
  })

  // 柱状图下界保留轻微底座厚度，且在减速比 ≥1.0× 时不跌破 1.0× 避免退化回 0.0×
  if (scaleVals.length && autoFocusAxis.value) {
    const minBar = Math.min(...scaleVals)
    const maxBar = Math.max(...scaleVals)
    const padBase = Math.max(0.03, (maxBar - minBar) * 0.1)
    const floorBase = metricMeta[metricKey.value].unit === '×' && minBar >= 1.0 ? 1.0 : 0
    scaleVals.push(Math.max(floorBase, minBar - padBase))
  }
  const yScale = computeNiceScale(scaleVals, { zoomAxis: 'y', targetTicks: 6 })
  const yOf = (v: number) => yScale.yOf(v, padT, innerH)

  const centers = computeCenteredSlots(clusters.length, padL, innerW, 148, 56)
  const effSlotSpan =
    clusters.length >= 2 ? centers[1] - centers[0] : Math.min(220, innerW * 0.5)

  const positioned = clusters.map((cl, ci) => {
    const nonNullCnt = Math.max(1, cl.bars.filter(Boolean).length)
    const useCompactNonNull = barKeys.length > 1 && nonNullCnt < barKeys.length
    const activeBars = useCompactNonNull ? cl.bars.filter((x): x is NonNullable<typeof x> => Boolean(x)) : cl.bars
    const slotCount = Math.max(1, activeBars.length)
    const barSlotW = Math.min(34, Math.max(8, (effSlotSpan * 0.76) / slotCount))
    const gx = centers[ci] - (barSlotW * slotCount) / 2
    return {
      ...cl,
      labelX: centers[ci],
      rects: activeBars.map((b, bi) => {
        if (!b) return null
        const x = gx + bi * barSlotW
        const topV = isPeakMetric ? b.peakV : b.meanV
        const y = yOf(topV)
        const ySteady = yOf(b.steadyV)
        const yLow = yOf(b.lowV)
        const yPeak = yOf(b.peakV)
        return {
          ...b,
          x,
          w: Math.max(5, barSlotW - (slotCount > 1 ? 3 : 0)),
          y,
          ySteady,
          h: Math.max(2, padT + innerH - y),
          hSteady: Math.max(2, padT + innerH - ySteady),
          yLow,
          yPeak,
        }
      }),
    }
  })

  const legendKeys = pivotSingleProg ? rawSeriesKeys : barKeys
  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    innerH,
    isSingleRunUnfolded: false,
    pivotSingleProg,
    singleProgTitle: pivotSingleProg ? rawProgs[0] : '',
    seriesLegend: legendKeys.map((sk, i) => ({
      label: sk,
      color: subDim === companionDimMode() || pivotSingleProg ? seriesColorOf(sk, i) : PALETTE[i % PALETTE.length],
    })),
    positioned,
    yTicks: yScale.ticks.map((t) => ({ y: yOf(t.val), label: t.label })),
    meanY: yOf(globalMeanValue.value),
    meanLabel: fmtMetric(globalMeanValue.value),
  }
})

// ================================================================
//  2. 自适应数据聚焦折线图 (支持 N=1 自动展开逐轮轨迹 + 多组全轮次分位曲线)
// ================================================================
const scalingLineData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null

  const W = 880
  const H = 352
  const padL = 62
  const padT = 26

  // 特例 0：仅选入 1 组实验 (N=1, 共 n 轮) —— 自动将横轴展开为「第1轮 → 第2轮 → … → 第n轮」实测轨迹 + 均值/单核基线对照
  if (data.length === 1) {
    const r = data[0]
    const padR = 32
    const padB = 58
    const innerW = W - padL - padR
    const innerH = H - padT - padB
    const isIdle = isIdleBaselineRow(r)
    const useMs = metricMeta[metricKey.value].unit === 'ms' || (isIdle && metricMeta[metricKey.value].unit === '×')
    const effMk: MetricKey = useMs ? 'mean_ms' : metricKey.value
    const samples = sliceByXZoom(expandRowRoundSamples(r, effMk))
    const slots = computeCenteredSlots(samples.length, padL, innerW, 132, 42)
    const xOf = (xi: number) => slots[Math.min(slots.length - 1, Math.max(0, xi))] ?? padL + innerW / 2
    const meanLineV = useMs ? r.mean_ms : isIdle ? 1.0 : metricMeta[effMk].unit === '×' ? r.if_trim : metricValOf(r, effMk)

    const rawLines: Array<{
      progName: string
      shortName: string
      color: string
      shapeIdx: number
      dashed?: boolean
      pts: Array<{ xi: number; uid: string; xLabel: string; val: number; dotColor: string; fullTip: string }>
    }> = [
      {
        progName: useMs ? '逐轮实测耗时 (ms)' : `逐轮 ${metricMeta[effMk].short}`,
        shortName: samples[0]?.isMeasured ? '逐轮实测轨迹' : '多轮分位轨迹',
        color: '#1f6f54',
        shapeIdx: 0,
        pts: samples.map((s, idx) => ({
          xi: idx,
          uid: r.uid,
          xLabel: s.label,
          val: s.val,
          dotColor: idx === samples.reduce((bi, cur, ci, arr) => (cur.val > arr[bi].val ? ci : bi), 0) ? '#dc2626' : '#1f6f54',
          fullTip: `${r.program_name} · ${s.label}: ${fmtMetric(s.val, effMk)} (并发 ${s.msVal.toFixed(2)}ms / 单核 ${s.soloMs.toFixed(2)}ms / 减速 ${s.ifVal.toFixed(2)}×)`,
        })),
      },
      {
        progName: '多轮稳态均值 Mean',
        shortName: `Mean ${fmtMetric(meanLineV, effMk)}`,
        color: '#2563eb',
        shapeIdx: 1,
        dashed: true,
        pts: samples.map((s, idx) => ({
          xi: idx,
          uid: r.uid,
          xLabel: s.label,
          val: meanLineV,
          dotColor: '#2563eb',
          fullTip: `多轮均值 Mean = ${fmtMetric(meanLineV, effMk)}`,
        })),
      },
    ]

    if (useMs && !isIdle) {
      rawLines.push({
        progName: '单核基线 Solo (ms)',
        shortName: 'Solo 单核基线',
        color: '#64748b',
        shapeIdx: 2,
        dashed: true,
        pts: samples.map((s, idx) => ({
          xi: idx,
          uid: r.uid,
          xLabel: s.label,
          val: s.soloMs,
          dotColor: '#64748b',
          fullTip: `${s.label} 单核基线 Solo = ${s.soloMs.toFixed(2)}ms`,
        })),
      })
    }

    const scalePool = rawLines.flatMap((s) => s.pts.map((p) => p.val))
    const yScale = computeNiceScale(scalePool, { mk: effMk, zoomAxis: 'y', targetTicks: 5 })
    const yOf = (v: number) => yScale.yOf(v, padT, innerH)

    const mappedSeries = rawLines.map((s, si) => {
      const coords = s.pts.map((p) => ({
        ...p,
        cx: xOf(p.xi),
        cy: yOf(p.val),
        yLow: undefined as number | undefined,
        yHigh: undefined as number | undefined,
        showLbl: si === 0,
      }))
      return {
        ...s,
        coords,
        path: buildMonotoneSmoothPath(coords),
        endLabel: null as null | { text: string; labelY: number; targetY: number; x: number },
      }
    })

    const xTicks = samples.map((s, idx) => ({
      x: xOf(idx),
      label: s.label,
      subLabel: useMs ? `${s.ifVal.toFixed(2)}×` : `${s.msVal.toFixed(1)}ms`,
      fullLabel: `${r.program_name} · ${s.label}`,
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
            label: s.shortName.slice(0, 12),
            yFmt: fmtMetric(hit.val, effMk),
            cy: hit.cy,
            color: s.color,
          }
        })
        let best = rawPts[0]
        for (const p of rawPts) {
          if (Math.abs(p.cy - vy) < Math.abs(best.cy - vy)) best = p
        }
        const points = rawPts.map((p) => ({ ...p, isPrimary: p.id === best.id }))
        const boxW = 204
        const boxH = 24 + points.length * 14
        const boxX = bestTick.x + 12 + boxW > W - padR ? Math.max(padL + 4, bestTick.x - boxW - 12) : bestTick.x + 12
        const boxY = Math.min(padT + innerH - boxH - 3, Math.max(padT + 3, best.cy - boxH / 2))
        crosshair = {
          cx: bestTick.x,
          cy: best.cy,
          color: best.color,
          xHeader: `${r.program_name.slice(0, 10)} · ${bestTick.label}`,
          xShort: bestTick.label,
          yShort: best.yFmt,
          xPillX: Math.min(W - padR - 64, Math.max(padL, bestTick.x - 32)),
          yPillY: Math.min(padT + innerH - 15, Math.max(padT, best.cy - 7.5)),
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
      isFocusedItems: true,
      modeHint: `${r.program_name} · 单实验 ${samples.length} 轮逐轮展开${isIdle && useMs ? ' (无干扰基线耗时)' : ''}`,
      mappedSeries,
      rangeBandPolygon: '',
      intervalBars: [] as Array<{
        uid: string
        cx: number
        color: string
        roundsN: number
        yLow: number
        yHigh: number
        yCiLo: number
        yCiHi: number
        rawDots: Array<{ cx: number; cy: number; tip: string }>
      }>,
      xTicks,
      yTicks: yScale.ticks.map((t) => ({ y: yOf(t.val), label: t.label })),
      meanY: yOf(meanLineV),
      meanLabel: fmtMetric(meanLineV, effMk),
      crosshair,
    }
  }

  const activeGroups = Array.from(new Set(data.map((r) => dimValOf(r, groupDim.value))))

  const useFocusedItemMode =
    lineXMode.value === 'selected_items' ||
    (lineXMode.value === 'auto' &&
      (dataScope.value === 'custom' || data.length <= 16 || activeGroups.length <= 1))

  // 模式 A：单点聚焦剖析（自定义选入数据 / 单一图层聚焦 / ≤16条精简子集 / 显式逐条对比）
  if (useFocusedItemMode) {
    const padR = 28
    const padB = 62
    const innerW = W - padL - padR
    const innerH = H - padT - padB

    const orderedBase =
      dataScope.value === 'custom'
        ? data.slice(0, 28)
        : [...data].sort((a, b) => metricValOf(b) - metricValOf(a)).slice(0, 22)
    const items = sliceByXZoom(orderedBase)
    const unit = metricMeta[metricKey.value].unit
    const slots = computeCenteredSlots(items.length, padL, innerW, 128, 44)
    const xOf = (xi: number) => slots[Math.min(slots.length - 1, Math.max(0, xi))] ?? padL + innerW / 2

    const shortRunSub = (r: DataLedgerRow) => {
      const prim = channelShort[r.dominant_channel] || r.dominant_channel
      const p = extractRowParams(r)
      const wsTxt = p.perCoreWsKb >= 1024 ? `${(p.perCoreWsKb / 1024).toFixed(p.perCoreWsKb % 1024 === 0 ? 0 : 1)}M` : `${p.perCoreWsKb}K`
      if (groupDim.value === 'dominant_channel' && activeGroups.length === 1) {
        return `${r.active_cores}C·${wsTxt} (×${Math.max(1, r.rounds_n || 1)})`
      }
      return `${prim.replace(/原语$/, '')}·${r.active_cores}C`
    }

    let rawLines: Array<{
      progName: string
      shortName: string
      color: string
      shapeIdx: number
      dashed?: boolean
      pts: Array<{
        xi: number
        uid: string
        xLabel: string
        val: number
        dotColor: string
        fullTip: string
      }>
    }> = []

    if (unit === 'ms') {
      rawLines = [
        {
          progName: '最坏单轮 HWM (ms)',
          shortName: 'HWM 上界',
          color: '#dc2626',
          shapeIdx: 3,
          pts: items.map((r, i) => {
            const st = rowRepStats(r)
            const gk = dimValOf(r, groupDim.value)
            return {
              xi: i,
              uid: r.uid,
              xLabel: `${r.program_name} · ${r.config_label}`,
              val: r.hwm_ms,
              dotColor: seriesColorOf(gk, i),
              fullTip: `#${i + 1} ${r.program_name} · ${r.config_label} (n=${st.n}轮): [${st.minMs.toFixed(2)}, ${r.hwm_ms.toFixed(2)}]ms · Mean=${r.mean_ms.toFixed(2)}±${st.ciHalfMs.toFixed(2)}ms`,
            }
          }),
        },
        {
          progName: '并发均值 Mean (ms)',
          shortName: 'Mean 均值',
          color: '#2563eb',
          shapeIdx: 0,
          pts: items.map((r, i) => {
            const st = rowRepStats(r)
            return {
              xi: i,
              uid: r.uid,
              xLabel: `${r.program_name} · ${r.config_label}`,
              val: r.mean_ms,
              dotColor: '#2563eb',
              fullTip: `#${i + 1} ${r.program_name} (n=${st.n}轮): Mean=${r.mean_ms.toFixed(2)}ms · 95%CI [${st.ciLoMs.toFixed(2)}, ${st.ciHiMs.toFixed(2)}]ms`,
            }
          }),
        },
        {
          progName: '单核基线 Solo (ms)',
          shortName: 'Solo 基线',
          color: '#1f6f54',
          shapeIdx: 1,
          dashed: true,
          pts: items.map((r, i) => ({
            xi: i,
            uid: r.uid,
            xLabel: `${r.program_name} · ${r.config_label}`,
            val: r.solo_ms,
            dotColor: '#1f6f54',
            fullTip: `#${i + 1} ${r.program_name}: Solo=${r.solo_ms.toFixed(2)}ms`,
          })),
        },
      ]
    } else if (unit === '×') {
      rawLines = [
        {
          progName: '单轮最坏 HWM×',
          shortName: 'HWM× 上界',
          color: '#dc2626',
          shapeIdx: 0,
          pts: items.map((r, i) => {
            const st = rowRepStats(r)
            const gk = dimValOf(r, groupDim.value)
            return {
              xi: i,
              uid: r.uid,
              xLabel: `${r.program_name} · ${r.config_label}`,
              val: r.hwm_if,
              dotColor: seriesColorOf(gk, i),
              fullTip: `#${i + 1} ${r.program_name} · ${r.config_label} (n=${st.n}轮): 区间 [${st.minIf.toFixed(2)}×, ${r.hwm_if.toFixed(2)}×] · 95%CI [${st.ciLoIf.toFixed(2)}×, ${st.ciHiIf.toFixed(2)}×]`,
            }
          }),
        },
        {
          progName: '平均减速 Mean×',
          shortName: 'Mean× 均值',
          color: '#2563eb',
          shapeIdx: 1,
          dashed: true,
          pts: items.map((r, i) => {
            const st = rowRepStats(r)
            return {
              xi: i,
              uid: r.uid,
              xLabel: `${r.program_name} · ${r.config_label}`,
              val: r.if_trim,
              dotColor: '#2563eb',
              fullTip: `#${i + 1} ${r.program_name} (n=${st.n}轮): Mean=${r.if_trim.toFixed(2)}× · P95=${r.p95_if.toFixed(2)}×`,
            }
          }),
        },
      ]
    } else {
      rawLines = [
        {
          progName: metricMeta[metricKey.value].label,
          shortName: metricMeta[metricKey.value].short,
          color: '#1f6f54',
          shapeIdx: 0,
          pts: items.map((r, i) => ({
            xi: i,
            uid: r.uid,
            xLabel: `${r.program_name} · ${r.config_label}`,
            val: metricValOf(r),
            dotColor: seriesColorOf(dimValOf(r, groupDim.value), i),
            fullTip: `#${i + 1} ${r.program_name} (n=${Math.max(1, r.rounds_n || 1)}轮): ${fmtMetric(metricValOf(r))}`,
          })),
        },
      ]
    }

    const scalePool: number[] = rawLines.flatMap((s) => s.pts.map((p) => p.val))
    if (showRangeBand.value && (unit === 'ms' || unit === '×')) {
      for (const r of items) {
        const rng = rowMetricRange(r)
        scalePool.push(rng.lo, rng.hi)
      }
    }
    const yScale = computeNiceScale(scalePool, { zoomAxis: 'y', targetTicks: 5 })
    const yOf = (v: number) => yScale.yOf(v, padT, innerH)

    const labelStep = items.length <= 10 ? 1 : items.length <= 16 ? 2 : 3
    const mappedSeries = rawLines.map((s, si) => {
      const coords = s.pts.map((p, pi) => ({
        ...p,
        cx: xOf(p.xi),
        cy: yOf(p.val),
        yLow: undefined as number | undefined,
        yHigh: undefined as number | undefined,
        showLbl: si === 0 && (pi % labelStep === 0 || pi === s.pts.length - 1),
      }))
      const path = buildMonotoneSmoothPath(coords)
      return { ...s, coords, path, endLabel: null as null | { text: string; labelY: number; targetY: number; x: number } }
    })

    const intervalBars = items.map((r, i) => {
      const rng = rowMetricRange(r)
      const st = rowRepStats(r)
      const cx = xOf(i)
      const color = seriesColorOf(dimValOf(r, groupDim.value), i)
      const rawDots =
        r.has_raw_rounds && r.round_samples?.length
          ? r.round_samples.map((rs, ri) => {
              const rv = unit === 'ms' ? rs.corun_ms : unit === '×' ? rs.if_val : metricValOf(r)
              const jx = ((ri % 5) - 2) * 1.6
              return { cx: cx + jx, cy: yOf(rv), tip: `R${rs.r}: ${rs.corun_ms.toFixed(2)}ms (${rs.if_val.toFixed(2)}×)` }
            })
          : []
      return {
        uid: r.uid,
        cx,
        color,
        roundsN: st.n,
        yLow: yOf(rng.lo),
        yHigh: yOf(rng.hi),
        yCiLo: yOf(rng.ciLo),
        yCiHi: yOf(rng.ciHi),
        rawDots,
      }
    })

    const rangeBandPolygon =
      items.length >= 2 && (unit === 'ms' || unit === '×')
        ? [
            ...intervalBars.map((b) => `${b.cx.toFixed(1)},${b.yHigh.toFixed(1)}`),
            ...[...intervalBars].reverse().map((b) => `${b.cx.toFixed(1)},${b.yLow.toFixed(1)}`),
          ].join(' ')
        : ''

    const tickDecim = items.length <= 12 ? 1 : items.length <= 18 ? 2 : 3
    const xTicks = items.map((r, idx) => {
      const showTxt = idx % tickDecim === 0 || idx === items.length - 1
      const pShort = r.program_name.length > 7 ? r.program_name.slice(0, 6) + '…' : r.program_name
      return {
        x: xOf(idx),
        label: showTxt ? pShort : '',
        subLabel: showTxt ? shortRunSub(r) : '',
        fullLabel: `#${idx + 1} ${r.program_name} · ${r.config_label}`,
        idx,
      }
    })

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
        const hitRow = items[bestTick.idx]
        const hitSt = rowRepStats(hitRow)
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
        const boxW = 216
        const boxH = 24 + points.length * 14
        const boxX = bestTick.x + 12 + boxW > W - padR ? Math.max(padL + 4, bestTick.x - boxW - 12) : bestTick.x + 12
        const boxY = Math.min(padT + innerH - boxH - 3, Math.max(padT + 3, best.cy - boxH / 2))
        crosshair = {
          cx: bestTick.x,
          cy: best.cy,
          color: best.color,
          xHeader: `${hitRow.program_name.slice(0, 11)} · ×${hitSt.n}轮`,
          xShort: `#${bestTick.idx + 1}·${hitSt.n}轮`,
          yShort: best.yFmt,
          xPillX: Math.min(W - padR - 74, Math.max(padL, bestTick.x - 37)),
          yPillY: Math.min(padT + innerH - 15, Math.max(padT, best.cy - 7.5)),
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
      isFocusedItems: true,
      modeHint:
        dataScope.value === 'custom'
          ? `自定义聚焦 (${items.length}组)`
          : isolatedSeriesKey.value
            ? `单图层展开 (${isolatedSeriesKey.value} · ${items.length}组)`
            : `逐条实验聚焦 (${items.length}组)`,
      mappedSeries,
      rangeBandPolygon,
      intervalBars,
      xTicks,
      yTicks: yScale.ticks.map((t) => ({ y: yOf(t.val), label: t.label })),
      meanY: yOf(globalMeanValue.value),
      meanLabel: fmtMetric(globalMeanValue.value),
      crosshair,
    }
  }

  // 模式 B：多序列对比折线（自适应分位包络 P0→Peak 或显式参数梯度横轴，与左侧图层颜色 1:1 严格对应）
  const padR = 148
  const padB = 46
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const orderedSeriesKeys = companionSeriesRows.value
    .filter((s) => s.visible && activeGroups.includes(s.key))
    .map((s) => s.key)
    .slice(0, 8)
  const seriesKeys = orderedSeriesKeys.length ? orderedSeriesKeys : activeGroups.slice(0, 8)

  const effXMode: Exclude<LineXAxisKey, 'selected_items'> =
    lineXMode.value === 'auto' || lineXMode.value === 'selected_items' ? 'auto' : lineXMode.value

  let xBuckets: Array<{ key: string | number; label: string; q?: number }> = []
  if (effXMode === 'auto') {
    xBuckets = [
      { key: 'q0', label: '最快 Min', q: 0 },
      { key: 'q25', label: 'P25 下四分位', q: 0.25 },
      { key: 'q50', label: 'P50 中位数', q: 0.5 },
      { key: 'q75', label: 'P75 上四分位', q: 0.75 },
      { key: 'q90', label: 'P90 高分位', q: 0.9 },
      { key: 'q100', label: '最坏 Peak', q: 1.0 },
    ]
  } else if (effXMode === 'active_cores') {
    const cores = Array.from(new Set(data.map((r) => r.active_cores))).sort((a, b) => a - b)
    xBuckets = cores.map((c) => ({ key: c, label: `${c}C (${c}核)` }))
  } else if (effXMode === 'per_core_ws_kb') {
    const wss = Array.from(new Set(data.map((r) => extractRowParams(r).perCoreWsKb)))
      .sort((a, b) => a - b)
      .slice(0, 9)
    xBuckets = wss.map((w) => ({ key: w, label: w >= 1024 ? `${(w / 1024).toFixed(w % 1024 === 0 ? 0 : 1)}MiB` : `${w}KiB` }))
  } else if (effXMode === 'stride_bytes') {
    const sts = Array.from(new Set(data.map((r) => extractRowParams(r).strideBytes)))
      .sort((a, b) => a - b)
      .slice(0, 9)
    xBuckets = sts.map((st) => ({ key: st, label: st >= 1024 ? `${st / 1024}KiB` : `${st}B` }))
  } else if (effXMode === 'duty_pct') {
    const dts = Array.from(new Set(data.map((r) => extractRowParams(r).dutyPct))).sort((a, b) => a - b)
    xBuckets = dts.map((d) => ({ key: d, label: `${d}%` }))
  } else if (effXMode === 'access_mode') {
    const order = ['read', 'write', 'read_write', 'random']
    const present = Array.from(new Set(data.map((r) => extractRowParams(r).accessMode)))
    present.sort((a, b) => (order.indexOf(a) === -1 ? 99 : order.indexOf(a)) - (order.indexOf(b) === -1 ? 99 : order.indexOf(b)))
    xBuckets = present.map((m) => ({ key: m, label: m === 'read_write' ? 'RMW' : m.toUpperCase() }))
  } else if (effXMode === 'total_ws_kb') {
    const wss = Array.from(new Set(data.map((r) => r.total_ws_kb))).sort((a, b) => a - b).slice(0, 8)
    xBuckets = wss.map((w) => ({ key: w, label: w >= 1024 ? `${(w / 1024).toFixed(w % 1024 === 0 ? 0 : 1)}MiB` : `${w}KiB` }))
  } else {
    xBuckets = ['Rank 1(轻)', 'Rank 2', 'Rank 3', 'Rank 4', 'Rank 5', 'Rank 6(重)'].map((l, i) => ({ key: i, label: l }))
  }

  xBuckets = sliceByXZoom(xBuckets)
  const xLabels = xBuckets.map((b) => b.label)

  const matchBucket = (r: DataLedgerRow, key: string | number): boolean => {
    const ep = extractRowParams(r)
    if (effXMode === 'active_cores') return r.active_cores === key
    if (effXMode === 'per_core_ws_kb') return ep.perCoreWsKb === key
    if (effXMode === 'stride_bytes') return ep.strideBytes === key
    if (effXMode === 'duty_pct') return ep.dutyPct === key
    if (effXMode === 'access_mode') return ep.accessMode === key
    if (effXMode === 'total_ws_kb') return r.total_ws_kb === key
    return false
  }

  const scaleVals: number[] = []
  const series = seriesKeys.map((pn, pi) => {
    const pRows = data.filter((r) => dimValOf(r, groupDim.value) === pn)
    const color = seriesColorOf(pn, pi)
    const pts: Array<{
      xi: number
      uid?: string
      xLabel: string
      val: number
      loV: number
      hiV: number
      dotColor: string
      fullTip: string
    }> = []

    if (effXMode === 'auto') {
      const sortedRows = [...pRows].sort((a, b) => metricValOf(a) - metricValOf(b))
      const expandedSamples = pRows
        .flatMap((r) => expandRowRoundSamples(r, metricKey.value).map((s) => ({ val: s.val, row: r })))
        .sort((a, b) => a.val - b.val)
      const sortedVals = expandedSamples.map((s) => s.val)
      if (sortedVals.length) {
        const rSum = sortedRows.reduce((s, x) => s + Math.max(1, x.rounds_n || 1), 0)
        xBuckets.forEach((bk, bi) => {
          const q = bk.q ?? bi / Math.max(1, xBuckets.length - 1)
          const v = quantile(sortedVals, q)
          const nearIdx = Math.min(expandedSamples.length - 1, Math.round(q * (expandedSamples.length - 1)))
          const nearRow = expandedSamples[nearIdx].row
          const rng = rowMetricRange(nearRow)
          pts.push({
            xi: bi,
            uid: nearRow.uid,
            xLabel: bk.label,
            val: v,
            loV: rng.lo,
            hiV: rng.hi,
            dotColor: color,
            fullTip: `[${pn}] ${bk.label}: ${fmtMetric(v)} (该组 ${pRows.length}组/共${rSum}轮实测分位 · 代表项: ${nearRow.program_name})`,
          })
        })
      }
    } else if (effXMode !== 'rank') {
      xBuckets.forEach((bk, bi) => {
        const sub = pRows.filter((r) => matchBucket(r, bk.key))
        if (sub.length) {
          const v = sub.reduce((s, x) => s + metricValOf(x), 0) / sub.length
          const loV = Math.min(...sub.map((x) => rowMetricRange(x).lo))
          const hiV = Math.max(...sub.map((x) => Math.max(metricValOf(x), rowMetricRange(x).hi)))
          const rSum = sub.reduce((s, x) => s + Math.max(1, x.rounds_n || 1), 0)
          pts.push({
            xi: bi,
            uid: sub[0].uid,
            xLabel: bk.label,
            val: v,
            loV,
            hiV,
            dotColor: color,
            fullTip: `${pn} @ ${bk.label} (${sub.length}组/共${rSum}轮): Mean=${fmtMetric(v)} · 区间 [${fmtMetric(loV)}, ${fmtMetric(hiV)}]`,
          })
        }
      })
    } else {
      const sorted = [...pRows].sort((a, b) => metricValOf(a) - metricValOf(b))
      xBuckets.forEach((bk, i) => {
        if (!sorted.length) return
        const idx = Math.min(sorted.length - 1, Math.round((i / Math.max(1, xBuckets.length - 1)) * (sorted.length - 1)))
        const r = sorted[idx]
        const rng = rowMetricRange(r)
        pts.push({
          xi: i,
          uid: r.uid,
          xLabel: bk.label,
          val: metricValOf(r),
          loV: rng.lo,
          hiV: rng.hi,
          dotColor: color,
          fullTip: `${pn} ${bk.label} (n=${Math.max(1, r.rounds_n || 1)}轮): ${fmtMetric(metricValOf(r))} · 区间 [${fmtMetric(rng.lo)}, ${fmtMetric(rng.hi)}]`,
        })
      })
    }

    pts.forEach((p) => {
      scaleVals.push(p.val)
      if (effXMode !== 'auto' && showRangeBand.value) {
        scaleVals.push(p.loV, p.hiV)
      }
    })
    return {
      progName: pn,
      shortName: pn.slice(0, 16),
      color,
      shapeIdx: pi % 4,
      dashed: false,
      pts,
    }
  }).filter((s) => s.pts.length > 0)

  const yScale = computeNiceScale(scaleVals, { zoomAxis: 'y', targetTicks: 5 })
  const slots = computeCenteredSlots(xLabels.length, padL, innerW, 160, 26)
  const xOf = (xi: number) => slots[Math.min(slots.length - 1, Math.max(0, xi))] ?? padL + innerW / 2
  const yOf = (v: number) => yScale.yOf(v, padT, innerH)

  const rawMapped = series.map((s) => {
    const coords = s.pts.map((p, pi) => ({
      ...p,
      cx: xOf(p.xi),
      cy: yOf(p.val),
      yLow: effXMode === 'auto' ? undefined : (yOf(p.loV) as number | undefined),
      yHigh: effXMode === 'auto' ? undefined : (yOf(p.hiV) as number | undefined),
      showLbl: pi === s.pts.length - 1 && focusedSeriesKey.value === s.shortName,
    }))
    const path = buildMonotoneSmoothPath(coords)
    const last = coords[coords.length - 1]
    return {
      ...s,
      coords,
      path,
      lastPt: last,
    }
  })

  const endCallouts = resolveRightEndLabels(
    rawMapped
      .filter((s) => Boolean(s.lastPt))
      .map((s) => ({
        key: s.progName,
        targetY: s.lastPt.cy,
        text: `${s.shortName.slice(0, 7)} ${fmtMetric(s.lastPt.val)}`,
        x: s.lastPt.cx + 9,
      })),
    padT + 8,
    padT + innerH - 4,
    16,
  )
  const endMap = new Map(endCallouts.map((c) => [c.key, c]))

  const mappedSeries = rawMapped.map((s) => ({
    ...s,
    endLabel: endMap.get(s.progName) || null,
  }))

  const xTicks = xLabels.map((lbl, idx) => ({ x: xOf(idx), label: lbl, subLabel: '', idx }))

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
    if (vx >= padL && vx <= W - padR + 20) {
      let bestTick = xTicks[0]
      for (const tk of xTicks) {
        if (Math.abs(vx - tk.x) < Math.abs(vx - bestTick.x)) bestTick = tk
      }
      const rawPts: Array<{ id: string; label: string; yFmt: string; cy: number; color: string }> = []
      for (const s of mappedSeries.slice(0, 7)) {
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
        const boxW = 186
        const boxH = 24 + points.length * 14
        const boxX = bestTick.x + 12 + boxW > W - padR ? Math.max(padL + 4, bestTick.x - boxW - 12) : bestTick.x + 12
        const boxY = Math.min(padT + innerH - boxH - 3, Math.max(padT + 3, best.cy - boxH / 2))
        crosshair = {
          cx: bestTick.x,
          cy: best.cy,
          color: best.color,
          xHeader: `${bestTick.label}`,
          xShort: bestTick.label.slice(0, 9),
          yShort: best.yFmt,
          xPillX: Math.min(W - padR - 64, Math.max(padL, bestTick.x - 36)),
          yPillY: Math.min(padT + innerH - 15, Math.max(padT, best.cy - 7.5)),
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
    isFocusedItems: false,
    modeHint: effXMode === 'auto' ? `多图层分位响应曲线 (点击左侧任意行可单独展开聚焦)` : `参数梯度响应曲线`,
    mappedSeries,
    rangeBandPolygon: '',
    intervalBars: [] as Array<{
      uid: string
      cx: number
      color: string
      roundsN: number
      yLow: number
      yHigh: number
      yCiLo: number
      yCiHi: number
      rawDots: Array<{ cx: number; cy: number; tip: string }>
    }>,
    xTicks,
    yTicks: yScale.ticks.map((t) => ({ y: yOf(t.val), label: t.label })),
    meanY: yOf(globalMeanValue.value),
    meanLabel: fmtMetric(globalMeanValue.value),
    crosshair,
  }
})

// ================================================================
//  3. 垂直箱线图 + 样本散点分布 (自适应量程聚焦 + 居中间距)
// ================================================================
const boxplotStripData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null
  const allIdle = data.every((r) => isIdleBaselineRow(r))
  const effMk: MetricKey = allIdle && metricMeta[metricKey.value].unit === '×' ? 'mean_ms' : metricKey.value
  const buckets = new Map<string, number[]>()
  const runCounts = new Map<string, number>()
  for (const r of data) {
    const gk = dimValOf(r, groupDim.value)
    const arr = buckets.get(gk) || []
    for (const s of expandRowRoundSamples(r, effMk)) {
      arr.push(s.val)
    }
    buckets.set(gk, arr)
    runCounts.set(gk, (runCounts.get(gk) || 0) + 1)
  }

  const orderedKeys = companionSeriesRows.value
    .filter((s) => s.visible && buckets.has(s.key))
    .map((s) => s.key)
  const keys = sliceByXZoom((orderedKeys.length ? orderedKeys : Array.from(buckets.keys())).slice(0, 10))
  const W = 880
  const H = 344
  const padL = 62
  const padR = 24
  const padT = 26
  const padB = 52
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const visibleVals = keys.flatMap((k) => buckets.get(k) || [])
  const yScale = computeNiceScale(visibleVals, { mk: effMk, zoomAxis: 'y', targetTicks: 5 })
  const yOf = (v: number) => yScale.yOf(v, padT, innerH)

  const centers = computeCenteredSlots(keys.length, padL, innerW, 132, 54)
  const effSlotW = keys.length >= 2 ? centers[1] - centers[0] : 140
  const boxW = Math.min(44, Math.max(18, effSlotW * 0.44))

  const groups = keys.map((k, ki) => {
    const vals = (buckets.get(k) || []).slice().sort((a, b) => a - b)
    const cx = centers[ki]
    const minV = vals[0]
    const q1 = quantile(vals, 0.25)
    const med = quantile(vals, 0.5)
    const q3 = quantile(vals, 0.75)
    const maxV = vals[vals.length - 1]
    const meanV = vals.reduce((s, v) => s + v, 0) / vals.length
    const dotStride = vals.length > 36 ? Math.ceil(vals.length / 36) : 1
    const dots = vals
      .filter((_, vi) => vi % dotStride === 0 || vi === vals.length - 1)
      .map((v, vi) => {
        const jitter = (((vi * 37 + ki * 13) % 19) / 18 - 0.5) * (boxW * 0.64)
        return { x: cx + jitter, y: yOf(v), val: v }
      })
    const grpRuns = runCounts.get(k) || 1
    return {
      key: k,
      color: seriesColorOf(k, ki),
      cx,
      boxW,
      n: vals.length,
      runCount: grpRuns,
      countLabel: `${grpRuns}组·${vals.length}轮`,
      effMk,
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

  const allMean = visibleVals.length ? visibleVals.reduce((a, b) => a + b, 0) / visibleVals.length : globalMeanValue.value
  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    innerH,
    effMk,
    groups,
    yTicks: yScale.ticks.map((t) => ({ y: yOf(t.val), label: t.label })),
    meanY: yOf(allMean),
    meanLabel: fmtMetric(allMean, effMk),
  }
})

// ================================================================
//  4. 二维色阶热力图 SVG (自动按极值聚类排序 + 自适应色阶)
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

  const rawRows = Array.from(new Set(data.map((r) => heatmapDimValOf(r, rAxis))))
  const rawCols = Array.from(new Set(data.map((r) => heatmapDimValOf(r, cAxis))))

  const buildColorScale = (lo: number, hi: number) => {
    const safeLo = isFinite(lo) ? lo : 1
    const safeHi = isFinite(hi) ? hi : 2
    const span = Math.max(1e-4, safeHi - safeLo)
    const isFlat = safeHi - safeLo < 1e-4
    return (v: number | null) => {
      if (v === null) return { fill: '#f4f6f9', fg: '#94a3b8' }
      if (isFlat) return { fill: '#e6f2ed', fg: '#0f172a' }
      const t = Math.min(1, Math.max(0, (v - safeLo) / span))
      let r = 238
      let g = 246
      let b = 243
      if (t < 0.45) {
        const k = t / 0.45
        r = Math.round(238 - k * 193)
        g = Math.round(246 - k * 108)
        b = Math.round(243 - k * 135)
      } else if (t < 0.78) {
        const k = (t - 0.45) / 0.33
        r = Math.round(45 + k * 172)
        g = Math.round(138 - k * 19)
        b = Math.round(108 - k * 102)
      } else {
        const k = (t - 0.78) / 0.22
        r = Math.round(217 - k * 32)
        g = Math.round(119 - k * 91)
        b = Math.round(6 + k * 22)
      }
      return {
        fill: `rgb(${r},${g},${b})`,
        fg: t > 0.34 ? '#ffffff' : '#0f172a',
      }
    }
  }

  // ==============================================================
  // 模式 A：单维子集自动展开（当行或列仅 1 类，如自定义选入 1 组实验或聚焦单原语/单程序时，
  // 绝不退化成 300% 巨字 1×1 单一最大干扰方格，而是自动展开「第1轮..第k轮 + P50 + Mean + HWM」完整矩阵，且锁定 880px 标准视口）
  // ==============================================================
  if (rawRows.length <= 1 || rawCols.length <= 1) {
    const W = 880
    const allIdle = data.every((r) => isIdleBaselineRow(r))
    const useMsForIdle = allIdle && metricMeta[metricKey.value].unit === '×'
    const effMk: MetricKey = useMsForIdle ? 'mean_ms' : metricKey.value
    const sortedRuns = [...data].sort((a, b) => metricValOf(b, effMk) - metricValOf(a, effMk)).slice(0, 10)
    const showPerRounds = sortedRuns.length <= 4
    const maxRoundsCols = showPerRounds
      ? Math.min(6, Math.max(2, ...sortedRuns.map((r) => expandRowRoundSamples(r, effMk).length)))
      : 0

    interface UnfoldColSpec {
      key: string
      label: string
      evalCell: (r: DataLedgerRow, samples: ExpandedRoundSample[]) => { val: number | null; text: string; subText: string; tip: string }
    }

    const colSpecs: UnfoldColSpec[] = []
    if (showPerRounds) {
      for (let ri = 0; ri < maxRoundsCols; ri++) {
        colSpecs.push({
          key: `round_${ri + 1}`,
          label: `第${ri + 1}轮`,
          evalCell: (r, samples) => {
            const s = samples[ri]
            if (!s) return { val: null, text: '—', subText: '', tip: `${r.program_name}: 无第${ri + 1}轮样本` }
            const txt = fmtMetric(s.val, effMk)
            const sub = useMsForIdle
              ? '1.00×基线'
              : metricMeta[effMk].unit === '×'
                ? `${s.msVal.toFixed(1)}ms`
                : `${s.ifVal.toFixed(2)}×`
            return {
              val: s.val,
              text: txt,
              subText: sub,
              tip: `${r.program_name} · ${s.label}${s.isMeasured ? '(实板实测)' : '(分位还原)'}: ${txt} · 并发 ${s.msVal.toFixed(2)}ms / 单核 ${s.soloMs.toFixed(2)}ms (${s.ifVal.toFixed(2)}×)`,
            }
          },
        })
      }
      colSpecs.push(
        {
          key: 'p50',
          label: '中位 P50',
          evalCell: (r, samples) => {
            const sortedV = samples.map((s) => s.val).sort((a, b) => a - b)
            const v = effMk === 'mean_ms' || effMk === 'p95_ms' ? r.p50_ms : quantile(sortedV, 0.5)
            return {
              val: v,
              text: fmtMetric(v, effMk),
              subText: useMsForIdle ? 'P50耗时' : `${r.p50_ms.toFixed(1)}ms`,
              tip: `${r.program_name} · 中位数 P50: ${fmtMetric(v, effMk)} (${r.p50_ms.toFixed(2)}ms)`,
            }
          },
        },
        {
          key: 'mean',
          label: '均值 Mean',
          evalCell: (r) => {
            const v = effMk === 'mean_ms' || effMk === 'p95_ms' ? r.mean_ms : rowSteadyMetricVal(r, effMk)
            return {
              val: v,
              text: fmtMetric(v, effMk),
              subText: useMsForIdle ? '平均耗时' : `${r.mean_ms.toFixed(1)}ms`,
              tip: `${r.program_name} · 多轮均值 Mean: ${fmtMetric(v, effMk)} (${r.mean_ms.toFixed(2)}ms)`,
            }
          },
        },
        {
          key: 'hwm',
          label: '最大 HWM',
          evalCell: (r) => {
            const st = rowRepStats(r)
            const v =
              effMk === 'mean_ms' || effMk === 'p95_ms'
                ? st.hwmMs
                : effMk === 'if_trim' || effMk === 'hwm_if'
                  ? isIdleBaselineRow(r)
                    ? 1.0
                    : r.hwm_if
                  : metricValOf(r, effMk)
            return {
              val: v,
              text: fmtMetric(v, effMk),
              subText: useMsForIdle ? '最慢单轮' : `${r.hwm_ms.toFixed(1)}ms`,
              tip: `${r.program_name} · 最坏单轮上界 HWM: ${fmtMetric(v, effMk)} (${r.hwm_ms.toFixed(2)}ms)`,
            }
          },
        },
      )
    } else {
      const qCols: Array<{ key: string; label: string; q: number; useMean?: boolean }> = [
        { key: 'min', label: '最快 Min', q: 0 },
        { key: 'q1', label: '下四分 Q1', q: 0.25 },
        { key: 'p50', label: '中位 P50', q: 0.5 },
        { key: 'mean', label: '均值 Mean', q: 0.5, useMean: true },
        { key: 'p95', label: '高分位 P95', q: 0.95 },
        { key: 'hwm', label: '最大 HWM', q: 1.0 },
      ]
      for (const qc of qCols) {
        colSpecs.push({
          key: qc.key,
          label: qc.label,
          evalCell: (r, samples) => {
            const sortedV = samples.map((s) => s.val).sort((a, b) => a - b)
            const sortedMs = samples.map((s) => s.msVal).sort((a, b) => a - b)
            const v = qc.useMean
              ? effMk === 'mean_ms' || effMk === 'p95_ms'
                ? r.mean_ms
                : rowSteadyMetricVal(r, effMk)
              : quantile(sortedV, qc.q)
            const msRef = qc.useMean ? r.mean_ms : quantile(sortedMs, qc.q)
            return {
              val: v,
              text: fmtMetric(v, effMk),
              subText: metricMeta[effMk].unit === 'ms' ? `${(msRef / Math.max(0.01, r.solo_ms)).toFixed(2)}×` : `${msRef.toFixed(1)}ms`,
              tip: `${r.program_name} (${r.config_label}) · ${qc.label}: ${fmtMetric(v, effMk)} (${msRef.toFixed(2)}ms)`,
            }
          },
        })
      }
    }

    const rowLabels = sortedRuns.map((r) => {
      const prim = channelShort[r.dominant_channel] || r.dominant_channel
      if (rawRows.length <= 1 && rAxis === 'program_name') {
        const cfg = r.config_label.length > 15 ? r.config_label.slice(0, 14) + '…' : r.config_label
        return sortedRuns.length === 1 ? `${r.program_name.slice(0, 9)} · ${prim}` : `${cfg} (×${Math.max(1, r.rounds_n || 1)})`
      }
      return `${r.program_name.slice(0, 10)} · ${r.active_cores}C`
    })

    const cellW = Math.max(58, Math.min(78, Math.floor(560 / Math.max(1, colSpecs.length))))
    const cellH = sortedRuns.length <= 2 ? 48 : sortedRuns.length <= 5 ? 42 : 36
    const labelW = 176
    const legendW = 72
    const totalBlockW = labelW + colSpecs.length * cellW + legendW
    const padL = Math.max(156, Math.round((W - totalBlockW) / 2) + labelW)
    const padT = 54
    const padB = 26
    const H = Math.max(156, padT + sortedRuns.length * cellH + padB)

    let minV = Infinity
    let maxV = -Infinity
    let bestKey = ''
    const rawGrid = sortedRuns.map((r, ri) => {
      const samples = expandRowRoundSamples(r, effMk)
      return colSpecs.map((cs, ci) => {
        const res = cs.evalCell(r, samples)
        if (res.val !== null) {
          if (res.val < minV) minV = res.val
          if (res.val > maxV) {
            maxV = res.val
            bestKey = `${ri}_${ci}`
          }
        }
        return { ...res, uid: r.uid, roundsN: Math.max(1, r.rounds_n || 1) }
      })
    })

    if (!isFinite(minV)) {
      minV = 1
      maxV = 2
    }
    const colorOf = buildColorScale(minV, maxV)
    const hasDistinctPeak = maxV - minV > 1e-4

    const cells = rawGrid.flatMap((rowArr, ri) =>
      rowArr.map((c, ci) => {
        const st = colorOf(c.val)
        const key = `${ri}_${ci}`
        const isPeak = hasDistinctPeak && key === bestKey && c.val !== null
        return {
          key,
          uid: c.uid,
          rowLabel: rowLabels[ri],
          colLabel: colSpecs[ci].label,
          count: c.roundsN,
          x: padL + ci * cellW,
          y: padT + ri * cellH,
          fill: st.fill,
          fg: st.fg,
          text: isPeak ? `★${c.text}` : c.text,
          subText: c.subText,
          tip: c.tip,
        }
      }),
    )

    const legendH = Math.max(54, sortedRuns.length * cellH)
    const span = Math.max(1e-4, maxV - minV)
    const legendStops = Array.from({ length: 12 }, (_, i) => {
      const t = i / 11
      const v = minV + (1 - t) * span
      return {
        y: padT + (i / 12) * legendH,
        h: legendH / 12 + 0.6,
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
      isUnfolded: true,
      unfoldCaption: useMsForIdle
        ? `无并发干扰基线 (多核减速比恒为 1.00×) · 已自动展开逐轮实测单核耗时 (ms) 与 P50 / Mean / Max`
        : showPerRounds
          ? `已自动展开全部实测轮次 (第1轮~第${maxRoundsCols}轮) 与 P50 / 均值 Mean / 最大 HWM`
          : `单一维度子集 (${sortedRuns.length}组) · 已自动展开 [最快 Min → Q1 → P50 → Mean → P95 → 最大 HWM] 六维统计热力矩阵`,
      rowNames: rowLabels,
      colNames: colSpecs.map((c) => c.label),
      cells,
      legendX: padL + colSpecs.length * cellW + 14,
      legendH,
      legendStops,
      minLabel: fmtMetric(minV, effMk),
      maxLabel: fmtMetric(maxV, effMk),
    }
  }

  // ==============================================================
  // 模式 B：标准二维交叉热力矩阵（锁定 W=880 标准比例防巨字拉伸，每格同屏展示「峰值 + 均 Mean」双指标）
  // ==============================================================
  const rowPeakOf = (rn: string) =>
    Math.max(0, ...data.filter((r) => heatmapDimValOf(r, rAxis) === rn).map((x) => metricValOf(x)))
  const colPeakOf = (cn: string) =>
    Math.max(0, ...data.filter((r) => heatmapDimValOf(r, cAxis) === cn).map((x) => metricValOf(x)))

  const rowNames = rawRows.sort((a, b) => rowPeakOf(b) - rowPeakOf(a)).slice(0, 10)
  const colNames = (
    cAxis === 'active_cores' || cAxis === 'ws_tier' || cAxis === 'stride_tier'
      ? rawCols.sort((a, b) => parseFloat(a) - parseFloat(b))
      : rawCols.sort((a, b) => colPeakOf(b) - colPeakOf(a))
  ).slice(0, 10)

  const W = 880
  const cellW = Math.max(60, Math.min(96, Math.floor(610 / Math.max(1, colNames.length))))
  const cellH = Math.max(36, Math.min(44, Math.floor(292 / Math.max(1, rowNames.length))))
  const labelW = 158
  const legendW = 74
  const totalBlockW = labelW + colNames.length * cellW + legendW
  const padL = Math.max(152, Math.round((W - totalBlockW) / 2) + labelW)
  const padT = 50
  const padB = 26
  const H = padT + rowNames.length * cellH + padB

  let minV = Infinity
  let maxV = -Infinity
  let bestKey = ''
  const grid: Array<
    Array<{
      val: number | null
      text: string
      subText: string
      tip: string
      count: number
      uid: string
    }>
  > = rowNames.map((rn, ri) =>
    colNames.map((cn, ci) => {
      const sub = data.filter(
        (r) => heatmapDimValOf(r, rAxis) === rn && heatmapDimValOf(r, cAxis) === cn,
      )
      if (!sub.length) return { val: null, text: '—', subText: '', tip: `${rn} × ${cn}: 未采样`, count: 0, uid: '' }
      const peakV = Math.max(...sub.map((x) => Math.max(metricValOf(x), rowMetricRange(x).hi)))
      const steadyMeanV = sub.reduce((s, x) => s + rowSteadyMetricVal(x), 0) / sub.length
      const lowV = Math.min(...sub.map((x) => rowMetricRange(x).lo))
      const roundsSum = sub.reduce((s, x) => s + Math.max(1, x.rounds_n || 1), 0)
      const v =
        heatmapCellAgg.value === 'peak'
          ? Math.max(...sub.map((x) => metricValOf(x)))
          : sub.reduce((s, x) => s + metricValOf(x), 0) / sub.length
      if (v < minV) minV = v
      if (v > maxV) {
        maxV = v
        bestKey = `${ri}_${ci}`
      }
      const subTxt =
        heatmapCellAgg.value === 'peak'
          ? Math.abs(v - steadyMeanV) > 0.015
            ? `均 ${fmtMetric(steadyMeanV)}`
            : `${sub.length}组·${roundsSum}轮`
          : `峰 ${fmtMetric(peakV)}`
      return {
        val: v,
        text: fmtMetric(v),
        subText: subTxt,
        tip: `${rn} × ${cn} (${sub.length}组/共${roundsSum}轮): 稳态均值=${fmtMetric(steadyMeanV)} · 最坏上界=${fmtMetric(peakV)} · 全轮次区间 [${fmtMetric(lowV)}, ${fmtMetric(peakV)}]`,
        count: sub.length,
        uid: sub.length === 1 ? sub[0].uid : '',
      }
    }),
  )

  if (!isFinite(minV)) {
    minV = 1
    maxV = 2
  }
  const colorOf = buildColorScale(minV, maxV)
  const hasDistinctPeak = maxV - minV > 1e-4

  const cells = grid.flatMap((rowArr, ri) =>
    rowArr.map((c, ci) => {
      const st = colorOf(c.val)
      const key = `${ri}_${ci}`
      const isPeak = hasDistinctPeak && key === bestKey && c.val !== null
      return {
        key,
        uid: c.uid,
        rowLabel: rowNames[ri],
        colLabel: colNames[ci],
        count: c.count,
        x: padL + ci * cellW,
        y: padT + ri * cellH,
        fill: st.fill,
        fg: st.fg,
        text: isPeak ? `★${c.text}` : c.text,
        subText: c.subText,
        tip: c.tip,
      }
    }),
  )

  const legendH = Math.max(56, rowNames.length * cellH)
  const span = Math.max(1e-4, maxV - minV)
  const legendStops = Array.from({ length: 12 }, (_, i) => {
    const t = i / 11
    const v = minV + (1 - t) * span
    return {
      y: padT + (i / 12) * legendH,
      h: legendH / 12 + 0.6,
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
    isUnfolded: false,
    unfoldCaption: '',
    rowNames: rowNames.map((n) => (n.length > 18 ? n.slice(0, 17) + '…' : n)),
    colNames: colNames.map((n) => (n.length > 10 ? n.slice(0, 9) + '…' : n)),
    cells,
    legendX: padL + colNames.length * cellW + 14,
    legendH,
    legendStops,
    minLabel: fmtMetric(minV),
    maxLabel: fmtMetric(maxV),
  }
})

// ================================================================
//  5. 多干扰原语敏感度雷达图 (自适应环刻度聚焦 + 图层悬浮联动高亮)
// ================================================================
const radarSvgData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null
  const axesRaw = Array.from(new Set(data.map((r) => channelShort[r.dominant_channel] || r.dominant_channel)))
  const axes = axesRaw.length >= 3 ? axesRaw.slice(0, 7) : ['缓存写原语', '主存流原语', '跨行步长原语', '跨页步长原语', '多原语异构']
  const orderedProgs = companionSeriesRows.value
    .filter((s) => s.visible)
    .map((s) => s.key)
  const allProgs = Array.from(new Set(data.map((r) => r.program_name)))
  const progs = (
    orderedProgs.length && companionDimMode() === 'program_name'
      ? allProgs.filter((p) => orderedProgs.includes(p.slice(0, 16)))
      : allProgs
  ).slice(0, 6)

  const W = 720
  const H = 330
  const cx = 258
  const cy = 168
  const R = 122
  const N = axes.length

  const allRadarVals: number[] = []
  const rawSeries = progs.map((pn, pi) => {
    const vals = axes.map((ax) => {
      const sub = data.filter(
        (r) => r.program_name === pn && (channelShort[r.dominant_channel] || r.dominant_channel) === ax,
      )
      if (!sub.length) {
        const allP = data.filter((r) => r.program_name === pn)
        const fallback = allP.length ? allP.reduce((s, x) => s + metricValOf(x), 0) / allP.length : 1.0
        allRadarVals.push(fallback)
        return fallback
      }
      const v = sub.reduce((s, x) => s + metricValOf(x), 0) / sub.length
      allRadarVals.push(v)
      return v
    })
    const shortKey = pn.slice(0, 16)
    return {
      progName: pn,
      shortName: shortKey,
      color: seriesColorOf(shortKey, pi),
      vals,
    }
  })

  const rScale = computeNiceScale(allRadarVals, { targetTicks: 4, zoomAxis: 'none' })
  const scaleMin = autoFocusAxis.value ? Math.max(0, rScale.min - rScale.step * 0.35) : 0
  const scaleMax = Math.max(scaleMin + 0.1, rScale.max)
  const angleOf = (i: number) => -Math.PI / 2 + (i * 2 * Math.PI) / N
  const ptAt = (i: number, radiusRatio: number) => {
    const a = angleOf(i)
    return {
      x: cx + Math.cos(a) * R * radiusRatio,
      y: cy + Math.sin(a) * R * radiusRatio,
    }
  }

  const ringRatios = [0.25, 0.5, 0.75, 1.0]
  const rings = ringRatios.map((rr) => ({
    ratio: rr,
    valLabel: fmtScaleTick(scaleMin + (scaleMax - scaleMin) * rr, rScale.step),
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
      const rr = Math.min(1, Math.max(0.08, (v - scaleMin) / Math.max(1e-6, scaleMax - scaleMin)))
      const p = ptAt(i, rr)
      return { x: p.x, y: p.y, val: v, axis: axes[i] }
    })
    return {
      ...s,
      points: nodes.map((n) => `${n.x.toFixed(1)},${n.y.toFixed(1)}`).join(' '),
      nodes,
    }
  })

  return { W, H, cx, cy, R, rings, spokes, polygons }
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
  const allIdle = data.every((r) => isIdleBaselineRow(r))
  const effMk: MetricKey = allIdle && metricMeta[metricKey.value].unit === '×' ? 'mean_ms' : metricKey.value
  const buckets = new Map<string, number[]>()
  for (const r of data) {
    const k = dimValOf(r, groupDim.value)
    const arr = buckets.get(k) || []
    for (const s of expandRowRoundSamples(r, effMk)) {
      arr.push(s.val)
    }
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

  const allV = Array.from(buckets.values()).flat()
  const loX = Math.min(...allV) * 0.96
  const hiX = Math.max(loX + 0.12, Math.max(...allV) * 1.04)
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
        label: `${k} (${n}轮)`,
        sorted,
        color: seriesColorOf(k, idx),
        path: cmds.join(' '),
      }
    })

  const xTicks = [0, 0.25, 0.5, 0.75, 1.0].map((r) => {
    const v = loX + r * (hiX - loX)
    return { x: xOf(v), label: fmtMetric(v, effMk) }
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
  const allIdle = data.every((r) => isIdleBaselineRow(r))
  const effMk: MetricKey = allIdle && metricMeta[metricKey.value].unit === '×' ? 'mean_ms' : metricKey.value
  const buckets = new Map<string, number[]>()
  for (const r of data) {
    const k = dimValOf(r, groupDim.value)
    const arr = buckets.get(k) || []
    for (const s of expandRowRoundSamples(r, effMk)) {
      arr.push(s.val)
    }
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

  const allV = Array.from(buckets.values()).flat()
  const loX = Math.min(...allV) * 0.94
  const unit = metricMeta[effMk].unit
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
    roundsN: number
    soloV: number
    minCorunV: number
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
        const roundsSum = list.reduce((s, r) => s + Math.max(1, r.rounds_n || 1), 0)
        const soloMs = list.reduce((s, r) => s + r.solo_ms, 0) / n
        const minMs = Math.min(...list.map((r) => rowRepStats(r).minMs))
        const meanMs = list.reduce((s, r) => s + r.mean_ms, 0) / n
        const p95Ms = list.reduce((s, r) => s + r.p95_ms, 0) / n
        const hwmMs = Math.max(...list.map((r) => r.hwm_ms))
        const minIf = Math.min(...list.map((r) => rowRepStats(r).minIf))
        const meanIf = list.reduce((s, r) => s + r.if_trim, 0) / n
        const p95If = list.reduce((s, r) => s + r.p95_if, 0) / n
        const hwmIf = Math.max(...list.map((r) => r.hwm_if))
        return {
          id: `grp_${k}`,
          label: `${k} (${n}组/${roundsSum}轮)`,
          color: PALETTE[idx % PALETTE.length],
          roundsN: roundsSum,
          soloV: isRatio ? 1.0 : soloMs,
          minCorunV: isRatio ? Math.max(0.95, minIf) : Math.max(soloMs, minMs),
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
      .map((r) => {
        const st = rowRepStats(r)
        return {
          id: r.uid,
          label: `${r.program_name.slice(0, 9)}·${r.config_label.slice(0, 12)} (×${st.n}轮)`,
          color: colorMap.get(dimValOf(r, groupDim.value)) || '#2b4c7e',
          roundsN: st.n,
          soloV: isRatio ? 1.0 : r.solo_ms,
          minCorunV: isRatio ? Math.max(0.95, st.minIf) : Math.max(r.solo_ms, st.minMs),
          meanV: isRatio ? Math.max(1.0, r.if_trim) : Math.max(r.solo_ms, r.mean_ms),
          p95V: isRatio ? Math.max(r.if_trim, r.p95_if) : Math.max(r.mean_ms, r.p95_ms),
          hwmV: isRatio ? Math.max(r.p95_if, r.hwm_if) : Math.max(r.p95_ms, r.hwm_ms),
          budgetV: isRatio ? deadlineMult.value : r.solo_ms * deadlineMult.value,
        }
      })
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
      xMinCorun: xOf(it.minCorunV),
      xMean: xOf(it.meanV),
      xP95: xOf(it.p95V),
      xHwm: xOf(it.hwmV),
      xBudget: xOf(it.budgetV),
      overrun,
      marginText: overrun
        ? `超 +${Math.abs(margin).toFixed(isRatio ? 2 : 1)}${isRatio ? '×' : 'ms'}`
        : `余 ${margin.toFixed(isRatio ? 2 : 1)}${isRatio ? '×' : 'ms'}`,
      tip: `${it.label}: Solo=${fmtSpan(it.soloV)} | 并发区间 [Min=${fmtSpan(it.minCorunV)}, Mean=${fmtSpan(it.meanV)}, P95=${fmtSpan(it.p95V)}, HWM=${fmtSpan(it.hwmV)}] | 时限=${fmtSpan(it.budgetV)}`,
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
//  14. 云雨小提琴密度图 (自适应 X 轴聚焦 + 图层颜色锁定)
// ================================================================
const violinRaincloudData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null
  const allIdle = data.every((r) => isIdleBaselineRow(r))
  const effMk: MetricKey = allIdle && metricMeta[metricKey.value].unit === '×' ? 'mean_ms' : metricKey.value
  const buckets = new Map<string, number[]>()
  for (const r of data) {
    const gk = dimValOf(r, groupDim.value)
    const arr = buckets.get(gk) || []
    for (const s of expandRowRoundSamples(r, effMk)) {
      arr.push(s.val)
    }
    buckets.set(gk, arr)
  }

  const orderedKeys = companionSeriesRows.value
    .filter((s) => s.visible && buckets.has(s.key))
    .map((s) => s.key)
  const keys = (orderedKeys.length ? orderedKeys : Array.from(buckets.keys())).slice(0, 8)
  const laneH = 42
  const W = 880
  const padL = 142
  const padR = 112
  const padT = 24
  const padB = 34
  const H = padT + padB + keys.length * laneH
  const innerW = W - padL - padR

  const allVals = keys.flatMap((k) => buckets.get(k) || [])
  const xScale = computeNiceScale(allVals, { mk: effMk, zoomAxis: 'x', targetTicks: 5 })
  const loX = xScale.min
  const hiX = xScale.max
  const spanX = Math.max(1e-4, hiX - loX)
  const xOf = (v: number) => xScale.xOf(v, padL, innerW)

  const kdeSteps = 36
  const gridXs = Array.from({ length: kdeSteps + 1 }, (_, i) => loX + (i / kdeSteps) * spanX)

  const lanes = keys.map((k, ki) => {
    const vals = (buckets.get(k) || []).slice().sort((a, b) => a - b)
    const n = vals.length
    const baseY = padT + ki * laneH + 23
    const minV = vals[0]
    const q1 = quantile(vals, 0.25)
    const med = quantile(vals, 0.5)
    const q3 = quantile(vals, 0.75)
    const maxV = vals[n - 1]
    const meanV = vals.reduce((s, v) => s + v, 0) / n
    const variance = vals.reduce((s, v) => s + (v - meanV) ** 2, 0) / Math.max(1, n)
    const rawStd = Math.sqrt(variance)
    const iqrSpread = (q3 - q1) / 1.34
    const robustSpread = iqrSpread > 1e-4 ? Math.min(rawStd, iqrSpread) : rawStd
    const std = Math.max(spanX * 0.028, robustSpread)
    const bw = Math.min(spanX * 0.13, Math.max(spanX * 0.032, 0.9 * std * Math.pow(Math.max(2, n), -0.2)))

    const densities = gridXs.map((gx, gi) => {
      let sum = 0
      for (const v of vals) {
        const u = (gx - v) / bw
        sum += Math.exp(-0.5 * u * u)
      }
      const edgeTaper = gi === 0 || gi === gridXs.length - 1 ? 0 : 1
      return (sum / (n * bw)) * edgeTaper
    })
    const peakD = Math.max(1e-9, ...densities)
    const maxCloudH = 17.5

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
      color: seriesColorOf(k, ki),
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

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    lanes,
    xTicks: xScale.ticks.map((t) => ({ x: xOf(t.val), label: t.label })),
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
          rows: [] as DataLedgerRow[],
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
        rows: sub.map((s) => s.row),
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

  // 当仅选入 1 组实验时，按分类计数/通道占比只会画出一个 100% 纯色圆环；自动展开为该实验的多阶段耗时或逐轮分布占比
  const effPieMode = data.length === 1 && pieMode.value !== 'time_4stage' ? 'time_4stage' : pieMode.value

  if (effPieMode === 'channel_delay') {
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
  } else if (effPieMode === 'channel_count') {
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
  } else if (effPieMode === 'severity_band') {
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
  } else if (effPieMode === 'program_share') {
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
//  20. 标准垂直对称核密度小提琴图 (自适应 Y 轴聚焦 + 居中间距)
// ================================================================
const symmetricViolinData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null
  const allIdle = data.every((r) => isIdleBaselineRow(r))
  const effMk: MetricKey = allIdle && metricMeta[metricKey.value].unit === '×' ? 'mean_ms' : metricKey.value
  const buckets = new Map<string, number[]>()
  const runCounts = new Map<string, number>()
  for (const r of data) {
    const gk = dimValOf(r, groupDim.value)
    const arr = buckets.get(gk) || []
    for (const s of expandRowRoundSamples(r, effMk)) {
      arr.push(s.val)
    }
    buckets.set(gk, arr)
    runCounts.set(gk, (runCounts.get(gk) || 0) + 1)
  }

  const orderedKeys = companionSeriesRows.value
    .filter((s) => s.visible && buckets.has(s.key))
    .map((s) => s.key)
  const keys = sliceByXZoom((orderedKeys.length ? orderedKeys : Array.from(buckets.keys())).slice(0, 9))
  const W = 880
  const H = 344
  const padL = 62
  const padR = 24
  const padT = 26
  const padB = 52
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const visibleVals = keys.flatMap((k) => buckets.get(k) || [])
  const yScale = computeNiceScale(visibleVals, { mk: effMk, zoomAxis: 'y', targetTicks: 5 })
  const loY = yScale.min
  const hiY = yScale.max
  const spanY = Math.max(1e-4, hiY - loY)
  const yOf = (v: number) => yScale.yOf(v, padT, innerH)

  const centers = computeCenteredSlots(keys.length, padL, innerW, 132, 56)
  const effSlotW = keys.length >= 2 ? centers[1] - centers[0] : 140
  const maxHalfW = Math.min(38, Math.max(16, effSlotW * 0.36))
  const kdeSteps = 36

  const violins = keys.map((k, ki) => {
    const vals = (buckets.get(k) || []).slice().sort((a, b) => a - b)
    const n = vals.length
    const cx = centers[ki]
    const minV = vals[0]
    const q1 = quantile(vals, 0.25)
    const med = quantile(vals, 0.5)
    const q3 = quantile(vals, 0.75)
    const maxV = vals[n - 1]
    const meanV = vals.reduce((s, v) => s + v, 0) / n
    const variance = vals.reduce((s, v) => s + (v - meanV) ** 2, 0) / Math.max(1, n)
    const rawStd = Math.sqrt(variance)
    const iqrSpread = (q3 - q1) / 1.34
    const robustSpread = iqrSpread > 1e-4 ? Math.min(rawStd, iqrSpread) : rawStd
    const std = Math.max(spanY * 0.028, robustSpread)
    const bw = Math.min(spanY * 0.13, Math.max(spanY * 0.032, 0.9 * std * Math.pow(Math.max(2, n), -0.2)))

    const vLo = Math.max(loY, minV - bw * 1.15)
    const vHi = Math.min(hiY, maxV + bw * 1.15)
    const gridYs = Array.from({ length: kdeSteps + 1 }, (_, i) => vLo + (i / kdeSteps) * Math.max(1e-4, vHi - vLo))

    const densities = gridYs.map((gy, gi) => {
      let s = 0
      for (const v of vals) {
        const u = (gy - v) / bw
        s += Math.exp(-0.5 * u * u)
      }
      // 首尾边界柔和收口至 0，防止小样本宽跨度核密度在轴顶平顶截断
      const edgeTaper = gi === 0 || gi === gridYs.length - 1 ? 0 : gi === 1 || gi === gridYs.length - 2 ? 0.55 : 1
      return (s / (n * bw)) * edgeTaper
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

    const dotStride = vals.length > 36 ? Math.ceil(vals.length / 36) : 1
    const dots = vals
      .filter((_, vi) => vi % dotStride === 0 || vi === vals.length - 1)
      .map((v, vi) => ({
        cx: cx + (((vi * 19 + ki * 7) % 9) - 4) * 1.4,
        cy: yOf(v),
      }))
    const grpRuns = runCounts.get(k) || 1

    return {
      key: k,
      color: seriesColorOf(k, ki),
      n: vals.length,
      countLabel: `${grpRuns}组·${vals.length}轮`,
      effMk,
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

  const allMean = visibleVals.length ? visibleVals.reduce((a, b) => a + b, 0) / visibleVals.length : globalMeanValue.value
  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    innerH,
    effMk,
    violins,
    yTicks: yScale.ticks.map((t) => ({ y: yOf(t.val), label: t.label })),
    meanY: yOf(allMean),
    meanLabel: fmtMetric(allMean, effMk),
  }
})

// ================================================================
//  Rapita RVS 交互增强 1: 真实数据域框选聚焦 (Data-Space Box Zoom, 保持坐标轴清晰不裁切)
// ================================================================
const zoomStageRef = ref<HTMLElement | null>(null)
const zoomActive = computed(() => dataZoom.value !== null)
const dragStartPt = ref<{ x: number; y: number } | null>(null)
const marqueeRect = ref<{ left: number; top: number; width: number; height: number } | null>(null)
let suppressNextProbeClick = false

function resetCanvasZoom() {
  dataZoom.value = null
  marqueeRect.value = null
  dragStartPt.value = null
  const stage = zoomStageRef.value
  if (!stage) return
  const svg = stage.querySelector('svg.chart-svg') as SVGSVGElement | null
  if (svg && svg.dataset.baseVb) {
    svg.setAttribute('viewBox', svg.dataset.baseVb)
    delete svg.dataset.baseVb
  }
}

watch([activeChart, metricKey, groupDim, lineXMode, violinStyle, schedSubMode, empParamFocus, dataScope], () => {
  resetCanvasZoom()
})

watch([dataScope, () => basketUids.value.join(','), groupDim, () => hiddenSeriesKeys.value.join(',')], () => {
  probedSubset.value = null
  expandedProbeUid.value = null
})

function onStageMouseDown(ev: MouseEvent) {
  if (ev.button !== 0 || ['quad_overview', 'pie_donut', 'radar_spider', 'heatmap_2d', 'contour_surface'].includes(activeChart.value)) return
  const stage = zoomStageRef.value
  if (!stage) return
  const svg = stage.querySelector('svg.chart-svg') as SVGSVGElement | null
  if (!svg) return
  const sRect = stage.getBoundingClientRect()
  dragStartPt.value = { x: ev.clientX - sRect.left, y: ev.clientY - sRect.top }
  marqueeRect.value = null
}

function onStageMouseMove(ev: MouseEvent) {
  if (!dragStartPt.value || !zoomStageRef.value) return
  const sRect = zoomStageRef.value.getBoundingClientRect()
  const curX = Math.max(0, Math.min(sRect.width, ev.clientX - sRect.left))
  const curY = Math.max(0, Math.min(sRect.height, ev.clientY - sRect.top))
  const dx = Math.abs(curX - dragStartPt.value.x)
  const dy = Math.abs(curY - dragStartPt.value.y)
  if (dx > 8 || dy > 8) {
    marqueeRect.value = {
      left: Math.min(curX, dragStartPt.value.x),
      top: Math.min(curY, dragStartPt.value.y),
      width: dx,
      height: dy,
    }
  }
}

function onStageMouseUp(ev: MouseEvent) {
  const start = dragStartPt.value
  const mq = marqueeRect.value
  dragStartPt.value = null
  marqueeRect.value = null
  if (!start || !mq || mq.width < 18 || mq.height < 14) return
  const stage = zoomStageRef.value
  if (!stage) return
  const svg = stage.querySelector('svg.chart-svg') as SVGSVGElement | null
  if (!svg) return
  const svgRect = svg.getBoundingClientRect()
  const stageRect = stage.getBoundingClientRect()
  if (svgRect.width < 40 || svgRect.height < 40) return

  const vb = (svg.getAttribute('viewBox') || '0 0 880 352').split(/[\s,]+/).map(Number)
  const vw = vb[2] || 880
  const vh = vb[3] || 352
  const padL = 62
  const padR = activeChart.value === 'scaling_line' && scalingLineData.value ? scalingLineData.value.padR : 28
  const padT = 26
  const padB = activeChart.value === 'scaling_line' && scalingLineData.value ? scalingLineData.value.padB : 52
  const innerW = Math.max(80, vw - padL - padR)
  const innerH = Math.max(60, vh - padT - padB)

  const offX = svgRect.left - stageRect.left
  const offY = svgRect.top - stageRect.top
  const svgX0 = ((mq.left - offX) / svgRect.width) * vw
  const svgX1 = ((mq.left + mq.width - offX) / svgRect.width) * vw
  const svgY0 = ((mq.top - offY) / svgRect.height) * vh
  const svgY1 = ((mq.top + mq.height - offY) / svgRect.height) * vh

  const clamp01 = (v: number) => Math.max(0, Math.min(1, v))
  const sx0 = clamp01((svgX0 - padL) / innerW)
  const sx1 = clamp01((svgX1 - padL) / innerW)
  const syTop = 1 - clamp01((svgY0 - padT) / innerH)
  const syBot = 1 - clamp01((svgY1 - padT) / innerH)

  if (sx1 - sx0 < 0.04 && syTop - syBot < 0.04) return
  const prev = dataZoom.value || { x0: 0, x1: 1, y0: 0, y1: 1 }
  const nx0 = sx1 - sx0 >= 0.04 ? prev.x0 + sx0 * (prev.x1 - prev.x0) : prev.x0
  const nx1 = sx1 - sx0 >= 0.04 ? prev.x0 + sx1 * (prev.x1 - prev.x0) : prev.x1
  const ny0 = syTop - syBot >= 0.04 ? prev.y0 + syBot * (prev.y1 - prev.y0) : prev.y0
  const ny1 = syTop - syBot >= 0.04 ? prev.y0 + syTop * (prev.y1 - prev.y0) : prev.y1

  dataZoom.value = { x0: nx0, x1: nx1, y0: ny0, y1: ny1 }
  suppressNextProbeClick = true
  setTimeout(() => {
    suppressNextProbeClick = false
  }, 60)
  ev.stopPropagation()
}

// ================================================================
//  Rapita RVS 交互增强 2: 点击图元联动底部数据明细检视台 (Cross-Probe)
// ================================================================
const probedSubset = ref<{ title: string; rows: DataLedgerRow[] } | null>(null)
const expandedProbeUid = ref<string | null>(null)

function openProbe(title: string, rows: DataLedgerRow[]) {
  if (suppressNextProbeClick || !rows.length) return
  const sorted = [...rows].sort((a, b) => b.hwm_if - a.hwm_if)
  probedSubset.value = {
    title,
    rows: sorted,
  }
  expandedProbeUid.value = sorted.length === 1 ? sorted[0].uid : null
}

function probeByProgramAndGroup(progName: string, grpLabel: string) {
  const matched = effectiveRows.value.filter(
    (r) => r.program_name === progName && dimValOf(r, groupDim.value) === grpLabel,
  )
  openProbe(`${progName} × ${grpLabel}`, matched)
}

function probeByGroupKey(grpLabel: string) {
  const mode = companionDimMode()
  const matched = effectiveRows.value.filter((r) => dimValOf(r, mode) === grpLabel)
  openProbe(grpLabel, matched)
}

function probeByUid(uid: string, label?: string) {
  const found =
    effectiveRows.value.find((r) => r.uid === uid) ||
    candidatePool.value.find((r) => r.uid === uid)
  if (found) openProbe(label || `${found.program_name} · ${found.config_label}`, [found])
}

function probeHeatmapCell(rowLabel: string, colLabel: string, uid?: string) {
  if (uid) {
    probeByUid(uid, `${rowLabel} · ${colLabel}`)
    return
  }
  const rAxis = heatmapRowAxis.value
  const cAxis: HeatmapAxisKey =
    heatmapColAxis.value === rAxis
      ? rAxis === 'program_name'
        ? 'dominant_channel'
        : 'program_name'
      : heatmapColAxis.value
  const matched = effectiveRows.value.filter(
    (r) => heatmapDimValOf(r, rAxis) === rowLabel && heatmapDimValOf(r, cAxis) === colLabel,
  )
  openProbe(`${rowLabel} × ${colLabel}`, matched)
}

function probePieSlice(sc: { key: string; label: string }) {
  const data = effectiveRows.value
  const effPieMode = data.length === 1 && pieMode.value !== 'time_4stage' ? 'time_4stage' : pieMode.value
  let matched: DataLedgerRow[] = []
  if (effPieMode === 'channel_delay') {
    matched = data.filter((r) => (channelShort[r.dominant_channel] || r.dominant_channel) === sc.key)
  } else if (effPieMode === 'channel_count') {
    matched = data.filter((r) => dimValOf(r, groupDim.value) === sc.key)
  } else if (effPieMode === 'severity_band') {
    matched = data.filter((r) => {
      const v = r.hwm_if
      if (sc.key === 'mild') return v < 1.4
      if (sc.key === 'mid') return v >= 1.4 && v < 2.2
      if (sc.key === 'high') return v >= 2.2 && v < 3.2
      return v >= 3.2
    })
  } else if (effPieMode === 'program_share') {
    matched = data.filter((r) => r.program_name.slice(0, 15) === sc.key)
  } else {
    matched = [...data]
  }
  openProbe(sc.label, matched)
}

function isolateProbedIntoBasket() {
  if (!probedSubset.value || !probedSubset.value.rows.length) return
  basketUids.value = probedSubset.value.rows.map((r) => r.uid)
  setDataScope('custom')
  syncBasketEmit()
  explorerTab.value = 'runs'
}

function exportProbedCsv() {
  if (!probedSubset.value || !probedSubset.value.rows.length) return
  const esc = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""')}"`
  const hd =
    'uid,board_name,program_name,config_label,dominant_channel,active_cores,solo_ms,mean_ms,p95_ms,hwm_ms,if_trim,hwm_if,cv_pct\n'
  const body = probedSubset.value.rows
    .map((r) =>
      [
        esc(r.uid),
        esc(r.board_name),
        esc(r.program_name),
        esc(r.config_label),
        r.dominant_channel,
        r.active_cores,
        r.solo_ms,
        r.mean_ms,
        r.p95_ms,
        r.hwm_ms,
        r.if_trim,
        r.hwm_if,
        r.cv_pct,
      ].join(','),
    )
    .join('\n')
  const blob = new Blob(['\uFEFF' + hd + body], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `rvs_probe_${Date.now()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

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
  <div class="mcg-root" :class="{ 'is-fullscreen': fullscreenOpen }" @click="moreMenuOpen = false">
    <!-- Rapita RVS 风格单行紧凑图形工具栏 (36px · 零堆叠文字横幅) -->
    <div class="rvs-chart-bar">
      <!-- 左侧导航树显隐开关 -->
      <button
        type="button"
        class="rcb-icon-btn"
        :class="{ active: layoutMode === 'split' }"
        :title="layoutMode === 'split' ? '收起左侧图层/数据导航栏' : '展开左侧图层/数据导航栏'"
        @click="layoutMode = layoutMode === 'split' ? 'canvas' : 'split'"
      >
        ☷
      </button>

      <span v-if="title" class="rcb-mini-title">{{ title }}</span>

      <!-- 8 类高频核心图示（精简 2~3 字 + 13px 矢量微标） -->
      <div class="rcb-chart-strip">
        <button
          v-for="ct in coreVisualCharts"
          :key="ct.key"
          type="button"
          class="ct-btn visual-pill"
          :class="{ active: activeChart === ct.key }"
          :title="ct.tip"
          @click="activeChart = ct.key"
        >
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

        <!-- 12 类专业实时与高维图示：悬浮双列菜单，绝不撑开第二排横幅 -->
        <div class="rcb-more-wrap" @click.stop>
          <button
            type="button"
            class="ct-btn"
            :class="{ active: isExpertChartActive || moreMenuOpen }"
            title="展开 12 类嵌入式实时确定性与高维科研图示"
            @click="moreMenuOpen = !moreMenuOpen"
          >
            <span>{{ isExpertChartActive ? activeExpertLabel : '更多' }}</span>
            <small>▾</small>
          </button>
          <div v-if="moreMenuOpen" class="rcb-more-popover">
            <button
              v-for="ec in expertExtraCharts"
              :key="ec.key"
              type="button"
              class="rmp-item"
              :class="{ active: activeChart === ec.key }"
              :title="ec.tip"
              @click="activeChart = ec.key; moreMenuOpen = false"
            >
              <small class="ec-badge">{{ ec.badge }}</small>
              <span>{{ ec.label }}</span>
            </button>
          </div>
        </div>
      </div>

      <i class="rcb-div"></i>

      <!-- 极简轴与当前视图内联选择器（短代号，无冗余说明文字） -->
      <div class="rcb-inline-axes">
        <label class="rcb-ax" title="纵轴或色阶度量指标">
          <span>Y</span>
          <select v-model="metricKey">
            <option v-for="(m, k) in metricMeta" :key="k" :value="k">{{ m.short }}</option>
          </select>
        </label>
        <label
          v-if="!['heatmap_2d', 'contour_surface', 'hotspot_map', 'stacked_decomp', 'radar_spider'].includes(activeChart)"
          class="rcb-ax"
          title="分组/图层维度"
        >
          <span>组</span>
          <select v-model="groupDim">
            <option value="dominant_channel">干扰原语</option>
            <option value="program_name">被测程序</option>
            <option value="active_cores">干扰核数</option>
            <option value="dataset_group">实验分组</option>
          </select>
        </label>

        <!-- 当前激活图专属单行紧凑控件 -->
        <label v-if="activeChart === 'scaling_line'" class="rcb-ax" title="折线图横轴（默认根据数据规模自动在多图层分位包络与单实验展开聚焦间切换）">
          <span>X</span>
          <select v-model="lineXMode">
            <option value="auto">自适应聚焦</option>
            <option value="selected_items">逐条对比 (排序)</option>
            <option value="stride_bytes">步长 Stride</option>
            <option value="per_core_ws_kb">工作集 WS</option>
            <option value="duty_pct">占空比 Duty%</option>
            <option value="active_cores">核数 1C..3C</option>
            <option value="access_mode">读写模式</option>
            <option value="total_ws_kb">总工作集</option>
            <option value="rank">强度分档</option>
          </select>
        </label>

        <template v-else-if="activeChart === 'pie_donut'">
          <label class="rcb-ax" title="饼图占比口径（干扰原语仅代表后台软件原语，非硬件通道占用率）">
            <span>口径</span>
            <select v-model="pieMode">
              <option value="channel_delay">干扰原语 ΣΔT</option>
              <option value="channel_count">样本数 N</option>
              <option value="severity_band">减速四级</option>
              <option value="program_share">被测程序份额</option>
              <option value="time_4stage">四段耗时</option>
            </select>
          </label>
          <button
            type="button"
            class="rcb-chip"
            :class="{ active: pieDonutRing }"
            title="切换环形图/实心饼图"
            @click="pieDonutRing = !pieDonutRing"
          >
            环形
          </button>
        </template>

        <label v-else-if="activeChart === 'violin_raincloud'" class="rcb-ax" title="小提琴形态">
          <span>形态</span>
          <select v-model="violinStyle">
            <option value="symmetric">对称小提琴</option>
            <option value="raincloud">横向云雨图</option>
          </select>
        </label>

        <template v-else-if="activeChart === 'heatmap_2d'">
          <label class="rcb-ax" title="热力图行×列">
            <span>行×列</span>
            <select v-model="heatmapRowAxis">
              <option value="program_name">被测程序</option>
              <option value="dominant_channel">干扰原语</option>
              <option value="ws_tier">工作集</option>
              <option value="active_cores">干扰核数</option>
              <option value="dataset_group">实验分组</option>
            </select>
            <select v-model="heatmapColAxis">
              <option value="dominant_channel">干扰原语</option>
              <option value="active_cores">干扰核数</option>
              <option value="stride_tier">步长</option>
              <option value="ws_tier">工作集</option>
              <option value="program_name">被测程序</option>
            </select>
          </label>
          <select v-model="heatmapCellAgg" class="rcb-bare-sel" title="格内聚合方式">
            <option value="peak">Peak</option>
            <option value="mean">Mean</option>
          </select>
        </template>

        <label v-else-if="activeChart === 'hotspot_map'" class="rcb-ax" title="二维热点空间平面">
          <span>平面</span>
          <select v-model="hotspotPlane">
            <option value="ws_stride">工作集×步长</option>
            <option value="cores_ws">核数×总容量</option>
            <option value="if_jitter">Mean×CV%</option>
            <option value="solo_hwm">Solo×HWM</option>
          </select>
        </label>

        <label v-else-if="activeChart === 'ccdf_tail' || activeChart === 'dumbbell_span'" class="rcb-ax" title="目标时限倍率">
          <span>时限</span>
          <select v-model.number="deadlineMult">
            <option :value="1.3">1.3×</option>
            <option :value="1.5">1.5×</option>
            <option :value="1.8">1.8×</option>
            <option :value="2.0">2.0×</option>
            <option :value="2.5">2.5×</option>
            <option :value="3.0">3.0×</option>
            <option :value="3.5">3.5×</option>
          </select>
        </label>

        <template v-if="activeChart === 'dumbbell_span'">
          <select v-model="dumbbellAgg" class="rcb-bare-sel" title="区间粒度">
            <option value="rows">Top 14</option>
            <option value="grouped">按组聚合</option>
          </select>
          <select v-model="dumbbellScale" class="rcb-bare-sel" title="横轴标尺">
            <option value="ratio">倍数 ×</option>
            <option value="ms">时间 ms</option>
          </select>
        </template>

        <select v-else-if="activeChart === 'jitter_quadrant'" v-model="jitterYMode" class="rcb-bare-sel" title="纵轴抖动指标">
          <option value="tail_pct">尾抖%</option>
          <option value="cv_pct">CV%</option>
        </select>

        <template v-else-if="activeChart === 'sched_headroom'">
          <select v-model="schedSubMode" class="rcb-bare-sel">
            <option value="pass_curve">达标曲线</option>
            <option value="util_bars">CPU利用率</option>
          </select>
          <select v-if="schedSubMode === 'util_bars'" v-model.number="baseUtilPct" class="rcb-bare-sel" title="单核基准利用率">
            <option :value="20">U0=20%</option>
            <option :value="30">U0=30%</option>
            <option :value="40">U0=40%</option>
            <option :value="50">U0=50%</option>
          </select>
        </template>

        <select v-else-if="activeChart === 'lollipop_rank'" v-model="lollipopOrder" class="rcb-bare-sel">
          <option value="worst">最慢 Top15</option>
          <option value="mildest">最轻 Top15</option>
        </select>

        <template v-else-if="activeChart === 'contour_surface'">
          <label class="rcb-ax">
            <span>X×Y</span>
            <select v-model="contourXFactor">
              <option value="stride">步长</option>
              <option value="ws">工作集</option>
              <option value="cores">核数</option>
              <option value="duty">占空比</option>
              <option value="mode">模式</option>
            </select>
            <select v-model="contourYFactor">
              <option value="ws">工作集</option>
              <option value="cores">核数</option>
              <option value="stride">步长</option>
              <option value="duty">占空比</option>
              <option value="mode">模式</option>
            </select>
          </label>
          <select v-model="contourAgg" class="rcb-bare-sel">
            <option value="peak">Peak</option>
            <option value="mean">Mean</option>
          </select>
        </template>

        <select v-else-if="activeChart === 'parallel_coords'" v-model="parCoordFocus" class="rcb-bare-sel">
          <option value="top25">Top 25%</option>
          <option value="hwm2x">HWM≥2×</option>
          <option value="all">全部轨迹</option>
        </select>

        <button
          v-else-if="activeChart === 'stacked_decomp'"
          type="button"
          class="rcb-chip"
          :class="{ active: stackedNormalized }"
          @click="stackedNormalized = !stackedNormalized"
        >
          100%
        </button>

        <label v-else-if="activeChart === 'bubble_pareto'" class="rcb-ax">
          <span>X</span>
          <select v-model="bubbleXKey">
            <option value="total_ws_kb">总工作集</option>
            <option value="if_trim">Mean×</option>
            <option value="solo_ms">Solo ms</option>
            <option value="cv_pct">CV%</option>
          </select>
        </label>
      </div>

      <!-- 右侧紧凑工具簇（符号化开关，零冗长文字） -->
      <div class="rcb-tools">
        <button
          type="button"
          class="rcb-chip"
          :class="{ active: dataScope === 'custom' }"
          :title="dataScope === 'custom' ? `当前绘制自定义数据 (${customBasketRows.length} 条)，点击打开左侧选数据树` : '点击从左侧树挑选自定义数据或手动录入'"
          @click="layoutMode = 'split'; explorerTab = 'runs'"
        >
          {{ dataScope === 'custom' ? `已选(${customBasketRows.length})` : `选数据` }}
        </button>

        <div class="rcb-toggle-grp">
          <button
            type="button"
            :class="{ on: autoFocusAxis }"
            title="开启后坐标轴紧贴当前可见数据范围自动聚焦重算刻度；关闭后包含 1.0× / 0 基线"
            @click="autoFocusAxis = !autoFocusAxis"
          >
            聚焦
          </button>
          <button
            type="button"
            :class="{ on: showValueLabels }"
            title="显示/隐藏数值读数标签"
            @click="showValueLabels = !showValueLabels"
          >
            123
          </button>
          <button
            type="button"
            :class="{ on: showMeanRefLine }"
            title="显示/隐藏全局均值水平标线"
            @click="showMeanRefLine = !showMeanRefLine"
          >
            x̄
          </button>
          <button
            type="button"
            :class="{ on: showRangeBand }"
            title="显示/隐藏多轮实测波动区间 [Min, HWM] 与 95% CI 误差带"
            @click="showRangeBand = !showRangeBand"
          >
            ±
          </button>
          <button
            type="button"
            :class="{ on: showGridLines }"
            title="显示/隐藏刻度网格线"
            @click="showGridLines = !showGridLines"
          >
            #
          </button>
        </div>

        <button
          v-if="zoomActive"
          type="button"
          class="rcb-chip warn"
          title="重置框选局部放大 (双击画布亦可重置)"
          @click="resetCanvasZoom"
        >
          ↺ 1:1
        </button>

        <button
          v-if="activeChart !== 'quad_overview'"
          type="button"
          class="rcb-icon-btn"
          :class="{ active: isGalleryChartPinned(activeChart) }"
          :title="isGalleryChartPinned(activeChart) ? '取消固定对照' : '固定当前图到下方并排对照'"
          @click="togglePinGalleryChart(activeChart)"
        >
          {{ isGalleryChartPinned(activeChart) ? '已钉' : '钉住' }}
        </button>
        <button type="button" class="rcb-chip" :disabled="!effectiveRows.length" title="导出矢量 SVG" @click="exportCurrentChart('svg')">
          SVG
        </button>
        <button type="button" class="rcb-chip primary" :disabled="!effectiveRows.length" title="导出 2× 高清 PNG" @click="exportCurrentChart('png')">
          PNG
        </button>
        <button
          type="button"
          class="rcb-icon-btn"
          :class="{ active: fullscreenOpen }"
          :title="fullscreenOpen ? '退出全屏' : '全屏检视'"
          @click="fullscreenOpen = !fullscreenOpen"
        >
          {{ fullscreenOpen ? '✕' : '⛶' }}
        </button>
      </div>
    </div>

    <!-- Rapita RVS 主工作台：左侧停靠导航树 (图层 / 选数据 / +录入) + 右侧纯净大画布 -->
    <div class="mcg-workbench" :class="{ 'split-active': layoutMode === 'split' }">
      <!-- 左栏：Rapita RVS 三页签停靠资源树 (256px 紧凑列) -->
      <aside v-if="layoutMode === 'split'" class="mcg-table-dock">
        <div class="rvs-exp-tabs">
          <button
            type="button"
            :class="{ active: explorerTab === 'series' }"
            @click="explorerTab = 'series'"
          >
            图层 <small>{{ companionSeriesRows.length }}</small>
          </button>
          <button
            type="button"
            :class="{ active: explorerTab === 'runs' }"
            @click="explorerTab = 'runs'"
          >
            选数据 <small>{{ dataScope === 'custom' ? customBasketRows.length : '全' }}</small>
          </button>
          <button
            type="button"
            :class="{ active: explorerTab === 'add' }"
            @click="explorerTab = 'add'"
          >
            +录入
          </button>
        </div>

        <!-- 页签 1：序列图层显隐与上界条 -->
        <template v-if="explorerTab === 'series'">
          <div class="rvs-exp-subhd">
            <span>{{ companionDimMode() === 'dominant_channel' ? '按干扰原语' : companionDimMode() === 'active_cores' ? '按干扰核数' : companionDimMode() === 'dataset_group' ? '按实验分组' : '按被测程序' }}</span>
            <button
              v-if="hiddenSeriesKeys.length > 0 || focusedSeriesKey"
              type="button"
              class="btn-pane-xs"
              @click="showAllSeries"
            >
              全显
            </button>
          </div>
          <div class="mcg-table-scroll">
            <table class="mcg-series-table">
              <thead>
                <tr>
                  <th style="width: 24px"></th>
                  <th>序列</th>
                  <th class="num">N</th>
                  <th>Peak</th>
                  <th style="width: 30px"></th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="sr in companionSeriesRows"
                  :key="sr.key"
                  :class="{
                    muted: !sr.visible,
                    focused: focusedSeriesKey === sr.key || isolatedSeriesKey === sr.key,
                  }"
                  :title="`点击单独聚焦「${sr.key}」并自动缩放坐标轴（再点恢复全部）`"
                  @mouseenter="
                    focusedSeriesKey = sr.key;
                    hoveredTip = `[${sr.key}] N=${sr.count} · Min=${fmtMetric(sr.minV)} · Mean=${fmtMetric(sr.meanV)} · Peak=${fmtMetric(sr.peakV)}`
                  "
                  @mouseleave="focusedSeriesKey = null"
                  @click="isolateSingleSeries(sr.key)"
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
                    <span :title="sr.key">{{ sr.key }}</span>
                  </td>
                  <td class="num">{{ sr.count }}</td>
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
                      :class="{ on: isolatedSeriesKey === sr.key }"
                      :title="isolatedSeriesKey === sr.key ? '恢复显示全部图层' : '查看该组逐轮明细表'"
                      @click="isolatedSeriesKey === sr.key ? showAllSeries() : probeByGroupKey(sr.key)"
                    >
                      {{ isolatedSeriesKey === sr.key ? '全' : '表' }}
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>

        <!-- 页签 2：自定义勾选实验记录入图 + 顺序调整 -->
        <template v-else-if="explorerTab === 'runs'">
          <div class="rvs-runs-pane">
            <div class="rrp-scope">
              <button
                type="button"
                :class="{ active: dataScope === 'all' }"
                @click="setDataScope('all')"
              >
                全集 ({{ baseAvailableRows.length }})
              </button>
              <button
                type="button"
                :class="{ active: dataScope === 'custom' }"
                @click="setDataScope('custom')"
              >
                自定义 ({{ customBasketRows.length }})
              </button>
            </div>

            <div class="rrp-quick">
              <button type="button" class="btn-pane-xs" @click="addBatchToBasket('top6')">Top6</button>
              <button type="button" class="btn-pane-xs" @click="addBatchToBasket('gradient6')">梯度6</button>
              <button type="button" class="btn-pane-xs" @click="addBatchToBasket('filtered_all')">全选</button>
              <button v-if="customBasketRows.length" type="button" class="btn-pane-xs" @click="clearBasket(); setDataScope('all')">清空</button>
            </div>

            <!-- 已选自定义顺序微表 -->
            <div v-if="customBasketRows.length > 0" class="rrp-basket-mini">
              <div class="rbm-hd">绘图顺序 ({{ customBasketRows.length }})</div>
              <div class="rbm-scroll">
                <div v-for="(br, bi) in customBasketRows" :key="br.uid" class="rbm-row">
                  <span class="rbm-idx">#{{ bi + 1 }}</span>
                  <span class="rbm-name" :title="`${br.program_name} · ${br.config_label}`">{{ br.program_name }}·{{ br.config_label }}</span>
                  <div class="mpd-order-btns">
                    <button type="button" :disabled="bi === 0" @click="moveBasketItem(bi, -1)">↑</button>
                    <button type="button" :disabled="bi === customBasketRows.length - 1" @click="moveBasketItem(bi, 1)">↓</button>
                    <button type="button" class="rm" @click="toggleBasketRow(br.uid)">✕</button>
                  </div>
                </div>
              </div>
            </div>

            <div class="rrp-filters">
              <input v-model="pickerSearch" placeholder="检索实验..." class="rrp-inp" />
              <div class="rrp-sel-row">
                <select v-model="pickerProg" class="rrp-sel">
                  <option value="ALL">程序({{ pickerProgramOptions.length }})</option>
                  <option v-for="p in pickerProgramOptions" :key="p" :value="p">{{ p }}</option>
                </select>
                <select v-model="pickerChan" class="rrp-sel">
                  <option value="ALL">原语</option>
                  <option v-for="ch in pickerChannelOptions" :key="ch" :value="ch">{{ channelShort[ch] || ch }}</option>
                </select>
              </div>
            </div>

            <div class="rrp-cand-list">
              <div
                v-for="cand in pickerFilteredCandidates.slice(0, 90)"
                :key="cand.uid"
                class="rrp-item"
                :class="{ picked: isRowInBasket(cand.uid) }"
                :title="`重复 n=${Math.max(1, cand.rounds_n || 1)} 轮 · 耗时区间 [${rowRepStats(cand).minMs.toFixed(2)}, ${cand.hwm_ms.toFixed(2)}] ms · 95%CI [${rowRepStats(cand).ciLoMs.toFixed(2)}, ${rowRepStats(cand).ciHiMs.toFixed(2)}] ms`"
                @click="toggleBasketRow(cand.uid)"
              >
                <input type="checkbox" :checked="isRowInBasket(cand.uid)" @click.stop="toggleBasketRow(cand.uid)" />
                <div class="rrp-meta">
                  <strong :title="`${cand.program_name} · ${cand.config_label}`">{{ cand.program_name }} · {{ cand.config_label }}</strong>
                  <small>{{ cand.board_name }} · {{ cand.active_cores }}C · <b>×{{ Math.max(1, cand.rounds_n || 1) }}轮</b> · [{{ rowRepStats(cand).minMs.toFixed(1) }}~{{ cand.hwm_ms.toFixed(1) }}ms]</small>
                </div>
                <b class="rrp-if">{{ rowRepStats(cand).minIf.toFixed(2) }}~{{ cand.hwm_if.toFixed(2) }}×</b>
              </div>
              <div v-if="!pickerFilteredCandidates.length" class="mpd-empty">无匹配记录</div>
            </div>
          </div>
        </template>

        <!-- 页签 3：Rapita 属性表式紧凑手动录入 / 粘贴 -->
        <template v-else>
          <div class="rvs-prop-form">
            <label><span>程序</span><input v-model="manualDraft.program_name" /></label>
            <label><span>配置</span><input v-model="manualDraft.config_label" /></label>
            <label>
              <span>原语</span>
              <select v-model="manualDraft.dominant_channel">
                <option v-for="(lbl, ck) in channelShort" :key="ck" :value="ck">{{ lbl }}</option>
              </select>
            </label>
            <label><span>核数</span><input type="number" min="0" max="16" v-model.number="manualDraft.active_cores" /></label>
            <label><span>轮次 n</span><input type="number" min="1" max="200" v-model.number="manualDraft.rounds_n" /></label>
            <label><span>Solo (ms)</span><input type="number" step="0.1" min="0.01" v-model.number="manualDraft.solo_ms" /></label>
            <label><span>Min (ms)</span><input type="number" step="0.1" min="0.01" v-model.number="manualDraft.min_ms" /></label>
            <label><span>Mean (ms)</span><input type="number" step="0.1" min="0.01" v-model.number="manualDraft.mean_ms" /></label>
            <label><span>HWM (ms)</span><input type="number" step="0.1" min="0.01" v-model.number="manualDraft.hwm_ms" /></label>
            <div class="rpf-btns">
              <button type="button" class="btn-fig primary" @click="addManualDataPoint">+ 加入图示</button>
              <button type="button" class="btn-fig" @click="showPasteBox = !showPasteBox">粘贴 CSV</button>
            </div>
            <div v-if="showPasteBox" class="mmb-paste">
              <textarea
                v-model="manualPasteText"
                rows="4"
                placeholder="程序, 配置, Solo_ms, Mean_ms, HWM_ms&#10;姿态解算, 隔离前, 8.2, 15.4, 19.6"
              ></textarea>
              <button type="button" class="btn-fig primary" @click="importPastedManualLines">导入入图</button>
            </div>
          </div>
        </template>
      </aside>

      <!-- 右栏：停靠式科研图形画布容器 -->
      <div ref="svgContainerRef" class="mcg-canvas-area">
      <div v-if="!effectiveRows.length" class="mcg-empty">
        <template v-if="dataScope === 'custom'">
          <span>自定义列表为空（请在左侧「选数据」勾选实验记录）</span>
          <button type="button" class="btn-fig primary" @click="addBatchToBasket('top6')">+ Top 6</button>
          <button v-if="layoutMode !== 'split' || explorerTab !== 'runs'" type="button" class="btn-fig" @click="layoutMode = 'split'; explorerTab = 'runs'">打开选数据栏</button>
          <button type="button" class="btn-fig" @click="setDataScope('all')">切回全集 ({{ baseAvailableRows.length }})</button>
        </template>
        <template v-else>
          <span>无匹配样本</span>
          <button type="button" class="btn-fig" @click="layoutMode = 'split'; explorerTab = 'add'">+ 手动录入</button>
        </template>
      </div>
      <!-- ==================== A. 四宫格联排总览 (2×2 Dashboard · 支持实时专家套组切换) ==================== -->
      <div v-else-if="activeChart === 'quad_overview'">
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
            <strong>[RADAR] 被测程序跨干扰原语敏感度特征雷达图</strong>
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

      <!-- ==================== B. 单一大图精细检视模式（支持数据域自适应聚焦 + 拖拽框选放大 + 点击图元下钻） ==================== -->
      <div
        v-else
        ref="zoomStageRef"
        class="single-chart-stage"
        @mousedown="onStageMouseDown"
        @mousemove="onStageMouseMove"
        @mouseup="onStageMouseUp"
        @mouseleave="dragStartPt = null; marqueeRect = null"
        @dblclick="resetCanvasZoom"
      >
        <!-- 实时数据聚焦上下文单行状态条 -->
        <div class="mcg-focus-banner">
          <div class="mfb-left">
            <strong>{{ metricMeta[metricKey].label }}</strong>
            <span class="mfb-range">
              全轮次量程 <b>{{ activeFocusSummary.minFmt }} ~ {{ activeFocusSummary.maxFmt }}</b> · 均 <b>{{ activeFocusSummary.meanFmt }}</b>
            </span>
            <span class="mfb-meta">
              {{ effectiveRows.length }} 组 · {{ activeFocusSummary.roundsTotal }} 轮
              <template v-if="activeFocusSummary.idleMsHint"> · {{ activeFocusSummary.idleMsHint }}</template>
              <template v-else-if="activeChart === 'scaling_line' && scalingLineData"> · {{ scalingLineData.modeHint }}</template>
            </span>
          </div>
          <div class="mfb-right">
            <button
              v-if="isolatedSeriesKey"
              type="button"
              class="mfb-chip accent"
              @click.stop="showAllSeries"
            >
              聚焦图层: {{ isolatedSeriesKey }} ✕ 恢复全部({{ scopedSourceRows.length }})
            </button>
            <button
              v-else-if="activeFocusSummary.hiddenCount > 0"
              type="button"
              class="mfb-chip accent"
              @click.stop="showAllSeries"
            >
              已筛除 {{ activeFocusSummary.hiddenCount }} 个图层 ✕ 全显
            </button>
            <button
              v-if="dataScope === 'custom'"
              type="button"
              class="mfb-chip"
              @click.stop="setDataScope('all')"
            >
              自定义入图 ({{ customBasketRows.length }}组) ✕ 切回全集
            </button>
            <button
              v-if="zoomActive"
              type="button"
              class="mfb-chip warn"
              @click.stop="resetCanvasZoom"
            >
              局部框选聚焦中 ✕ 重置 1:1
            </button>
          </div>
        </div>

        <div
          v-if="marqueeRect"
          class="rvs-zoom-marquee"
          :style="{
            left: `${marqueeRect.left}px`,
            top: `${marqueeRect.top}px`,
            width: `${marqueeRect.width}px`,
            height: `${marqueeRect.height}px`,
          }"
        ></div>

        <!-- 1. 簇状柱形 + [Min, HWM] 区间须线大图 (开放式科研坐标轴) -->
        <template v-if="activeChart === 'grouped_bar' && groupedBarData">
          <div class="mini-legend">
            <span v-if="groupedBarData.pivotSingleProg" class="mfb-meta">被测程序：<b>{{ groupedBarData.singleProgTitle }}</b></span>
            <span v-for="lg in groupedBarData.seriesLegend" :key="lg.label">
              <i :style="{ background: lg.color }"></i>{{ lg.label }}
            </span>
            <span v-if="showRangeBand" class="whisker-hint">┴─┬ [Min, HWM]</span>
          </div>
          <svg :viewBox="`0 0 ${groupedBarData.W} ${groupedBarData.H}`" class="chart-svg large">
            <g v-for="(yt, i) in groupedBarData.yTicks" :key="i">
              <line v-if="showGridLines" :x1="groupedBarData.padL" :y1="yt.y" :x2="groupedBarData.W - groupedBarData.padR" :y2="yt.y" stroke="#e9eef5" stroke-width="1" />
              <line :x1="groupedBarData.padL - 4" :y1="yt.y" :x2="groupedBarData.padL" :y2="yt.y" stroke="#94a3b8" stroke-width="1" />
              <text :x="groupedBarData.padL - 8" :y="yt.y + 4" text-anchor="end" font-size="11" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <line :x1="groupedBarData.padL" :y1="groupedBarData.padT" :x2="groupedBarData.padL" :y2="groupedBarData.padT + groupedBarData.innerH" stroke="#cbd5e1" stroke-width="1.1" />
            <line :x1="groupedBarData.padL" :y1="groupedBarData.padT + groupedBarData.innerH" :x2="groupedBarData.W - groupedBarData.padR" :y2="groupedBarData.padT + groupedBarData.innerH" stroke="#94a3b8" stroke-width="1.3" />
            <g v-if="showMeanRefLine">
              <line :x1="groupedBarData.padL" :y1="groupedBarData.meanY" :x2="groupedBarData.W - groupedBarData.padR" :y2="groupedBarData.meanY" stroke="#64748b" stroke-width="1.2" stroke-dasharray="5 3" />
              <text
                :x="groupedBarData.isSingleRunUnfolded ? groupedBarData.padL + 6 : groupedBarData.W - groupedBarData.padR - 4"
                :y="groupedBarData.meanY - 5"
                :text-anchor="groupedBarData.isSingleRunUnfolded ? 'start' : 'end'"
                font-size="10"
                font-weight="700"
                fill="#334155"
                font-family="Consolas, monospace"
                class="svg-halo"
              >
                Mean {{ groupedBarData.meanLabel }}
              </text>
            </g>
            <g v-for="cl in groupedBarData.positioned" :key="cl.shortProg">
              <text :x="cl.labelX" :y="groupedBarData.H - 20" text-anchor="middle" font-size="11" fill="#0f172a" font-weight="700" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ cl.shortProg }}</text>
              <template v-for="(b, bi) in cl.rects" :key="bi">
                <g
                  v-if="b"
                  style="cursor: pointer"
                  @mouseenter="hoveredTip = b.tip"
                  @click.stop="b.uidForProbe ? probeByUid(b.uidForProbe) : probeByProgramAndGroup(b.progForProbe, b.sk)"
                >
                  <template v-if="b.hasPeakCap">
                    <rect :x="b.x" :y="b.yPeak" :width="b.w" :height="Math.max(2, b.h)" rx="2" :fill="b.color" :opacity="focusedSeriesKey && focusedSeriesKey !== b.sk && focusedSeriesKey !== cl.shortProg ? 0.14 : 0.28" />
                    <rect :x="b.x" :y="b.ySteady" :width="b.w" :height="b.hSteady" rx="2" :fill="b.color" :opacity="focusedSeriesKey && focusedSeriesKey !== b.sk && focusedSeriesKey !== cl.shortProg ? 0.26 : 0.9" />
                    <line :x1="b.x" :y1="b.yPeak" :x2="b.x + b.w" :y2="b.yPeak" :stroke="b.color" stroke-width="2" />
                  </template>
                  <rect v-else :x="b.x" :y="b.y" :width="b.w" :height="b.h" rx="2" :fill="b.color" :opacity="focusedSeriesKey && focusedSeriesKey !== b.sk && focusedSeriesKey !== cl.shortProg ? 0.24 : 0.88" />
                  <template v-if="showRangeBand && !groupedBarData.isSingleRunUnfolded">
                    <line :x1="b.x + b.w / 2" :y1="b.yPeak" :x2="b.x + b.w / 2" :y2="Math.min(groupedBarData.padT + groupedBarData.innerH, b.yLow)" stroke="#0f172a" stroke-width="1.35" />
                    <line :x1="b.x + Math.max(1.5, b.w * 0.2)" :y1="b.yPeak" :x2="b.x + b.w - Math.max(1.5, b.w * 0.2)" :y2="b.yPeak" stroke="#0f172a" stroke-width="1.35" />
                  </template>
                  <text v-if="showValueLabels && b.w >= 15" :x="b.x + b.w / 2" :y="Math.max(groupedBarData.padT + 11, Math.min(b.y, b.yPeak) - 4)" text-anchor="middle" font-size="9.5" font-weight="700" fill="#0f172a" font-family="Consolas, monospace" class="svg-halo">{{ b.valFmt }}</text>
                </g>
              </template>
            </g>
          </svg>
        </template>

        <!-- 2. 自适应数据聚焦折线图（开放式坐标轴 + 单调平滑曲线 + 右侧直标序列名 / 双行可读横轴） -->
        <template v-else-if="activeChart === 'scaling_line' && scalingLineData">
          <div class="mini-legend">
            <span
              v-for="s in scalingLineData.mappedSeries"
              :key="s.progName"
              style="cursor: pointer"
              @mouseenter="focusedSeriesKey = s.shortName"
              @mouseleave="focusedSeriesKey = null"
            >
              <i :style="{ background: s.color }"></i>{{ s.shortName }}
            </span>
            <span v-if="showRangeBand && scalingLineData.isFocusedItems" class="whisker-hint">┴─█─┬ [Min, 95%CI, HWM]</span>
          </div>
          <svg
            :viewBox="`0 0 ${scalingLineData.W} ${scalingLineData.H}`"
            class="chart-svg large"
            style="cursor: crosshair"
            @mousemove="onMcgSvgMove('scaling_line', $event, scalingLineData.W, scalingLineData.H)"
            @mouseleave="onMcgSvgLeave('scaling_line')"
          >
            <g v-for="(yt, i) in scalingLineData.yTicks" :key="i">
              <line v-if="showGridLines" :x1="scalingLineData.padL" :y1="yt.y" :x2="scalingLineData.padL + scalingLineData.innerW" :y2="yt.y" stroke="#e9eef5" stroke-width="1" />
              <line :x1="scalingLineData.padL - 4" :y1="yt.y" :x2="scalingLineData.padL" :y2="yt.y" stroke="#94a3b8" stroke-width="1" />
              <text :x="scalingLineData.padL - 8" :y="yt.y + 4" text-anchor="end" font-size="11" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="(xt, i) in scalingLineData.xTicks" :key="i">
              <line v-if="showGridLines" :x1="xt.x" :y1="scalingLineData.padT" :x2="xt.x" :y2="scalingLineData.padT + scalingLineData.innerH" stroke="#f1f5f9" stroke-width="1" />
              <line :x1="xt.x" :y1="scalingLineData.padT + scalingLineData.innerH" :x2="xt.x" :y2="scalingLineData.padT + scalingLineData.innerH + 4" stroke="#94a3b8" stroke-width="1" />
              <text v-if="xt.label" :x="xt.x" :y="scalingLineData.padT + scalingLineData.innerH + 18" text-anchor="middle" font-size="10.8" fill="#0f172a" font-weight="700" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ xt.label }}</text>
              <text v-if="xt.subLabel" :x="xt.x" :y="scalingLineData.padT + scalingLineData.innerH + 33" text-anchor="middle" font-size="9.6" fill="#64748b" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ xt.subLabel }}</text>
            </g>
            <line :x1="scalingLineData.padL" :y1="scalingLineData.padT" :x2="scalingLineData.padL" :y2="scalingLineData.padT + scalingLineData.innerH" stroke="#cbd5e1" stroke-width="1.1" />
            <line :x1="scalingLineData.padL" :y1="scalingLineData.padT + scalingLineData.innerH" :x2="scalingLineData.padL + scalingLineData.innerW" :y2="scalingLineData.padT + scalingLineData.innerH" stroke="#94a3b8" stroke-width="1.3" />

            <g v-if="showMeanRefLine">
              <line :x1="scalingLineData.padL" :y1="scalingLineData.meanY" :x2="scalingLineData.padL + scalingLineData.innerW" :y2="scalingLineData.meanY" stroke="#64748b" stroke-width="1.2" stroke-dasharray="5 3" />
              <text :x="scalingLineData.padL + 6" :y="Math.max(scalingLineData.padT + 11, scalingLineData.meanY - 5)" font-size="9.8" font-weight="700" fill="#475569" font-family="Consolas, monospace" class="svg-halo">Mean {{ scalingLineData.meanLabel }}</text>
            </g>

            <!-- 单点聚焦模式下的多轮实测 [Min, HWM] 阴影包络与 95%CI 胶囊误差柱 -->
            <template v-if="showRangeBand && scalingLineData.intervalBars.length">
              <polygon
                v-if="scalingLineData.rangeBandPolygon"
                :points="scalingLineData.rangeBandPolygon"
                fill="rgba(31, 111, 84, 0.07)"
              />
              <g
                v-for="ib in scalingLineData.intervalBars"
                :key="'ib-' + ib.uid"
                style="cursor: pointer"
                @click.stop="probeByUid(ib.uid)"
              >
                <line :x1="ib.cx" :y1="ib.yHigh" :x2="ib.cx" :y2="ib.yLow" :stroke="ib.color" stroke-width="1.35" opacity="0.55" />
                <line :x1="ib.cx - 4" :y1="ib.yHigh" :x2="ib.cx + 4" :y2="ib.yHigh" :stroke="ib.color" stroke-width="1.4" opacity="0.8" />
                <line :x1="ib.cx - 4" :y1="ib.yLow" :x2="ib.cx + 4" :y2="ib.yLow" :stroke="ib.color" stroke-width="1.4" opacity="0.8" />
                <rect
                  v-if="Math.abs(ib.yCiLo - ib.yCiHi) >= 1.5"
                  :x="ib.cx - 3"
                  :y="Math.min(ib.yCiLo, ib.yCiHi)"
                  width="6"
                  :height="Math.max(2.5, Math.abs(ib.yCiLo - ib.yCiHi))"
                  rx="2"
                  :fill="ib.color"
                  fill-opacity="0.28"
                />
                <circle
                  v-for="(rd, ri) in ib.rawDots"
                  :key="ri"
                  :cx="rd.cx"
                  :cy="rd.cy"
                  r="2.1"
                  :fill="ib.color"
                  opacity="0.65"
                  @mouseenter="hoveredTip = rd.tip"
                />
              </g>
            </template>

            <g
              v-for="s in scalingLineData.mappedSeries"
              :key="s.progName"
              :opacity="focusedSeriesKey && focusedSeriesKey !== s.shortName && !scalingLineData.isFocusedItems ? 0.18 : 1"
            >
              <path
                :d="s.path"
                fill="none"
                :stroke="s.color"
                :stroke-width="focusedSeriesKey === s.shortName ? 3.0 : s.dashed ? 1.65 : 2.25"
                :stroke-dasharray="s.dashed ? '5 3' : undefined"
                stroke-linecap="round"
                stroke-linejoin="round"
              />
              <!-- 右侧直接尾标（免去视线在图例与曲线间来回跳动） -->
              <g
                v-if="s.endLabel && !scalingLineData.isFocusedItems"
                style="cursor: pointer"
                @mouseenter="focusedSeriesKey = s.shortName"
                @mouseleave="focusedSeriesKey = null"
                @click.stop="isolateSingleSeries(s.shortName)"
              >
                <line
                  v-if="Math.abs(s.endLabel.labelY - s.endLabel.targetY) > 2"
                  :x1="s.endLabel.x - 6"
                  :y1="s.endLabel.targetY"
                  :x2="s.endLabel.x - 2"
                  :y2="s.endLabel.labelY"
                  :stroke="s.color"
                  stroke-width="1"
                  opacity="0.6"
                />
                <text
                  :x="s.endLabel.x"
                  :y="s.endLabel.labelY + 3.5"
                  font-size="10.4"
                  font-weight="700"
                  :fill="s.color"
                  font-family="Consolas, 'Microsoft YaHei', sans-serif"
                >
                  {{ s.endLabel.text }}
                </text>
              </g>

              <g
                v-for="(pt, pi) in s.coords"
                :key="pi"
                style="cursor: pointer"
                @mouseenter="hoveredTip = (pt as any).fullTip || `${s.progName} @ ${pt.xLabel}: ${fmtMetric(pt.val)}`"
                @click.stop="(pt as any).uid ? probeByUid((pt as any).uid) : isolateSingleSeries(s.shortName)"
              >
                <template v-if="showRangeBand && pt.yLow !== undefined && pt.yHigh !== undefined && Math.abs(pt.yLow - pt.yHigh) > 2">
                  <line :x1="pt.cx" :y1="pt.yHigh" :x2="pt.cx" :y2="pt.yLow" :stroke="s.color" stroke-width="1.25" opacity="0.55" />
                  <line :x1="pt.cx - 3.5" :y1="pt.yHigh" :x2="pt.cx + 3.5" :y2="pt.yHigh" :stroke="s.color" stroke-width="1.25" opacity="0.7" />
                  <line :x1="pt.cx - 3.5" :y1="pt.yLow" :x2="pt.cx + 3.5" :y2="pt.yLow" :stroke="s.color" stroke-width="1.25" opacity="0.7" />
                </template>
                <circle
                  :cx="pt.cx"
                  :cy="pt.cy"
                  :r="s.dashed ? 3.2 : 4.3"
                  :fill="scalingLineData.isFocusedItems && !s.dashed ? ((pt as any).dotColor || s.color) : '#ffffff'"
                  :stroke="scalingLineData.isFocusedItems && !s.dashed ? '#ffffff' : s.color"
                  :stroke-width="scalingLineData.isFocusedItems && !s.dashed ? 1.5 : 2.1"
                />
                <text
                  v-if="showValueLabels && !s.dashed && ((pt as any).showLbl || focusedSeriesKey === s.shortName)"
                  :x="pt.cx"
                  :y="Math.max(scalingLineData.padT + 11, pt.cy - 9)"
                  text-anchor="middle"
                  font-size="9.8"
                  font-weight="700"
                  fill="#0f172a"
                  font-family="Consolas, monospace"
                  class="svg-halo"
                >
                  {{ fmtMetric(pt.val) }}
                </text>
              </g>
            </g>

            <g v-if="scalingLineData.crosshair" style="pointer-events: none">
              <line :x1="scalingLineData.crosshair.cx" :y1="scalingLineData.padT" :x2="scalingLineData.crosshair.cx" :y2="scalingLineData.padT + scalingLineData.innerH" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
              <line :x1="scalingLineData.padL" :y1="scalingLineData.crosshair.cy" :x2="scalingLineData.padL + scalingLineData.innerW" :y2="scalingLineData.crosshair.cy" :stroke="scalingLineData.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
              <g v-for="pt in scalingLineData.crosshair.points" :key="'sl-pt-' + pt.id">
                <circle :cx="scalingLineData.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 4.5 : 3.2" :fill="pt.color" stroke="#ffffff" stroke-width="1.2" />
              </g>
              <rect x="2" :y="scalingLineData.crosshair.yPillY" :width="scalingLineData.padL - 7" height="16" rx="2.5" :fill="scalingLineData.crosshair.color" />
              <text :x="2 + (scalingLineData.padL - 7) / 2" :y="scalingLineData.crosshair.yPillY + 11.5" text-anchor="middle" font-size="9.2" font-weight="700" fill="#ffffff" font-family="Consolas, monospace">{{ scalingLineData.crosshair.yShort }}</text>
              <rect :x="scalingLineData.crosshair.boxX" :y="scalingLineData.crosshair.boxY" :width="scalingLineData.crosshair.boxW" :height="scalingLineData.crosshair.boxH" rx="3" fill="rgba(255,255,255,0.97)" stroke="#94a3b8" stroke-width="1" />
              <text :x="scalingLineData.crosshair.boxX + 8" :y="scalingLineData.crosshair.boxY + 14" font-size="9.8" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">{{ scalingLineData.crosshair.xHeader }}</text>
              <g v-for="(pt, pi) in scalingLineData.crosshair.points" :key="'sl-r-' + pt.id">
                <rect :x="scalingLineData.crosshair.boxX + 8" :y="scalingLineData.crosshair.boxY + 20 + pi * 14" width="7" height="7" rx="1.5" :fill="pt.color" />
                <text :x="scalingLineData.crosshair.boxX + 19" :y="scalingLineData.crosshair.boxY + 26.5 + pi * 14" font-size="9.4" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? pt.color : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }}  {{ pt.yFmt }}</text>
              </g>
            </g>
          </svg>
        </template>

        <!-- 3. 垂直箱线 + 抖动散点分布大图 (开放式科研坐标轴) -->
        <template v-else-if="activeChart === 'boxplot_strip' && boxplotStripData">
          <svg :viewBox="`0 0 ${boxplotStripData.W} ${boxplotStripData.H}`" class="chart-svg large">
            <g v-for="(yt, i) in boxplotStripData.yTicks" :key="i">
              <line v-if="showGridLines" :x1="boxplotStripData.padL" :y1="yt.y" :x2="boxplotStripData.W - boxplotStripData.padR" :y2="yt.y" stroke="#e9eef5" stroke-width="1" />
              <line :x1="boxplotStripData.padL - 4" :y1="yt.y" :x2="boxplotStripData.padL" :y2="yt.y" stroke="#94a3b8" stroke-width="1" />
              <text :x="boxplotStripData.padL - 8" :y="yt.y + 4" text-anchor="end" font-size="11" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <line :x1="boxplotStripData.padL" :y1="boxplotStripData.padT" :x2="boxplotStripData.padL" :y2="boxplotStripData.padT + boxplotStripData.innerH" stroke="#cbd5e1" stroke-width="1.1" />
            <line :x1="boxplotStripData.padL" :y1="boxplotStripData.padT + boxplotStripData.innerH" :x2="boxplotStripData.W - boxplotStripData.padR" :y2="boxplotStripData.padT + boxplotStripData.innerH" stroke="#94a3b8" stroke-width="1.3" />
            <g v-if="showMeanRefLine">
              <line :x1="boxplotStripData.padL" :y1="boxplotStripData.meanY" :x2="boxplotStripData.W - boxplotStripData.padR" :y2="boxplotStripData.meanY" stroke="#64748b" stroke-width="1.2" stroke-dasharray="5 3" />
              <text :x="boxplotStripData.W - boxplotStripData.padR - 4" :y="boxplotStripData.meanY - 5" text-anchor="end" font-size="10" font-weight="700" fill="#334155" font-family="Consolas, monospace" class="svg-halo">Mean {{ boxplotStripData.meanLabel }}</text>
            </g>
            <g
              v-for="g in boxplotStripData.groups"
              :key="g.key"
              style="cursor: pointer"
              :opacity="focusedSeriesKey && focusedSeriesKey !== g.key ? 0.25 : 1"
              @mouseenter="hoveredTip = `${g.key} (${g.countLabel}): Min=${fmtMetric(g.minV, g.effMk)} · Q1=${fmtMetric(g.q1, g.effMk)} · P50=${fmtMetric(g.med, g.effMk)} · Q3=${fmtMetric(g.q3, g.effMk)} · Max=${fmtMetric(g.maxV, g.effMk)}`"
              @click.stop="probeByGroupKey(g.key)"
            >
              <line :x1="g.cx" :y1="g.yMax" :x2="g.cx" :y2="g.yMin" stroke="#475569" stroke-width="1.4" />
              <line :x1="g.cx - g.boxW * 0.34" :y1="g.yMax" :x2="g.cx + g.boxW * 0.34" :y2="g.yMax" stroke="#475569" stroke-width="1.4" />
              <line :x1="g.cx - g.boxW * 0.34" :y1="g.yMin" :x2="g.cx + g.boxW * 0.34" :y2="g.yMin" stroke="#475569" stroke-width="1.4" />
              <rect :x="g.cx - g.boxW / 2" :y="g.yQ3" :width="g.boxW" :height="Math.max(4, g.yQ1 - g.yQ3)" rx="2" :fill="g.color" fill-opacity="0.16" :stroke="g.color" stroke-width="1.8" />
              <line :x1="g.cx - g.boxW / 2" :y1="g.yMed" :x2="g.cx + g.boxW / 2" :y2="g.yMed" :stroke="g.color" stroke-width="2.6" />
              <circle :cx="g.cx" :cy="g.yMean" r="3.2" fill="#ffffff" :stroke="g.color" stroke-width="1.8" />
              <circle v-for="(d, di) in g.dots" :key="di" :cx="d.x" :cy="d.y" r="2.6" :fill="g.color" opacity="0.68" />
              <text v-if="showValueLabels" :x="g.cx" :y="Math.max(boxplotStripData.padT + 11, g.yMax - 6)" text-anchor="middle" font-size="9.6" font-weight="700" fill="#0f172a" font-family="Consolas, monospace" class="svg-halo">{{ fmtMetric(g.maxV, g.effMk) }}</text>
              <text :x="g.cx" :y="boxplotStripData.H - 22" text-anchor="middle" font-size="10.8" fill="#0f172a" font-weight="700" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ g.key }}</text>
              <text :x="g.cx" :y="boxplotStripData.H - 8" text-anchor="middle" font-size="9.3" fill="#64748b" font-family="Consolas, 'Microsoft YaHei', monospace">{{ g.countLabel }}</text>
            </g>
          </svg>
        </template>

        <!-- 4. 二维色阶热力图 SVG（单维子集自动展开逐轮+全分位统计，标准二维格内同屏展示峰值与均值） -->
        <template v-else-if="activeChart === 'heatmap_2d' && heatmapSvgData">
          <div v-if="heatmapSvgData.unfoldCaption" class="mini-legend">
            <span class="mfb-meta">{{ heatmapSvgData.unfoldCaption }}</span>
          </div>
          <svg :viewBox="`0 0 ${heatmapSvgData.W} ${heatmapSvgData.H}`" class="chart-svg large">
            <text
              v-for="(cn, ci) in heatmapSvgData.colNames"
              :key="'hc-' + ci"
              :x="heatmapSvgData.padL + ci * heatmapSvgData.cellW + heatmapSvgData.cellW / 2"
              :y="heatmapSvgData.padT - 12"
              text-anchor="middle"
              font-size="10.5"
              font-weight="700"
              fill="#0f172a"
              font-family="Consolas, 'Microsoft YaHei', sans-serif"
            >
              {{ cn }}
            </text>
            <text
              v-for="(rn, ri) in heatmapSvgData.rowNames"
              :key="'hr-' + ri"
              :x="heatmapSvgData.padL - 10"
              :y="heatmapSvgData.padT + ri * heatmapSvgData.cellH + heatmapSvgData.cellH / 2 + 4"
              text-anchor="end"
              font-size="10.8"
              font-weight="700"
              fill="#0f172a"
              font-family="Consolas, 'Microsoft YaHei', sans-serif"
            >
              {{ rn }}
            </text>

            <g
              v-for="c in heatmapSvgData.cells"
              :key="c.key"
              style="cursor: pointer"
              @mouseenter="hoveredTip = c.tip"
              @click.stop="c.count > 0 && probeHeatmapCell(c.rowLabel, c.colLabel, c.uid)"
            >
              <rect
                :x="c.x"
                :y="c.y"
                :width="heatmapSvgData.cellW"
                :height="heatmapSvgData.cellH"
                rx="2"
                :fill="c.fill"
                stroke="#ffffff"
                stroke-width="2"
              />
              <text
                :x="c.x + heatmapSvgData.cellW / 2"
                :y="c.y + heatmapSvgData.cellH / 2 + (c.subText && heatmapSvgData.cellH >= 36 ? -1.5 : 4)"
                text-anchor="middle"
                font-size="10.4"
                font-weight="700"
                :fill="c.fg"
                font-family="Consolas, monospace"
              >
                {{ c.text }}
              </text>
              <text
                v-if="c.subText && heatmapSvgData.cellH >= 36"
                :x="c.x + heatmapSvgData.cellW / 2"
                :y="c.y + heatmapSvgData.cellH / 2 + 11.5"
                text-anchor="middle"
                font-size="8.6"
                font-weight="500"
                :fill="c.fg"
                opacity="0.84"
                font-family="Consolas, 'Microsoft YaHei', monospace"
              >
                {{ c.subText }}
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
              stroke="#94a3b8"
            />
            <text :x="heatmapSvgData.legendX + 17" :y="heatmapSvgData.padT + 10" font-size="10" font-weight="700" fill="#0f172a" font-family="Consolas, monospace">{{ heatmapSvgData.maxLabel }}</text>
            <text :x="heatmapSvgData.legendX + 17" :y="heatmapSvgData.padT + heatmapSvgData.legendH" font-size="10" fill="#475569" font-family="Consolas, monospace">{{ heatmapSvgData.minLabel }}</text>
          </svg>
        </template>

        <!-- 5. 多干扰原语敏感度雷达图 -->
        <template v-else-if="activeChart === 'radar_spider' && radarSvgData">
          <svg :viewBox="`0 0 ${radarSvgData.W} ${radarSvgData.H}`" class="chart-svg large" style="max-width: 780px; margin: 0 auto">
            <g v-for="(rg, ri) in radarSvgData.rings" :key="ri">
              <polygon :points="rg.points" :fill="ri % 2 === 0 ? 'rgba(241,245,249,0.45)' : 'none'" stroke="#cbd5e1" stroke-width="1" />
              <text :x="radarSvgData.cx + 5" :y="radarSvgData.cy - radarSvgData.R * rg.ratio + 11" font-size="9.6" fill="#475569" font-family="Consolas, monospace" class="svg-halo">{{ rg.valLabel }}</text>
            </g>
            <g v-for="(sp, si) in radarSvgData.spokes" :key="si">
              <line :x1="radarSvgData.cx" :y1="radarSvgData.cy" :x2="sp.x2" :y2="sp.y2" stroke="#cbd5e1" />
              <text :x="sp.lx" :y="sp.ly + 4" text-anchor="middle" font-size="11.2" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ sp.label }}</text>
            </g>
            <g
              v-for="pg in radarSvgData.polygons"
              :key="pg.progName"
              :opacity="focusedSeriesKey && focusedSeriesKey !== pg.shortName ? 0.16 : 1"
            >
              <polygon :points="pg.points" :fill="pg.color" :fill-opacity="focusedSeriesKey === pg.shortName ? 0.24 : 0.12" :stroke="pg.color" :stroke-width="focusedSeriesKey === pg.shortName ? 3 : 2.2" />
              <circle
                v-for="(nd, ni) in pg.nodes"
                :key="ni"
                :cx="nd.x"
                :cy="nd.y"
                r="4"
                :fill="pg.color"
                stroke="#fff"
                stroke-width="1.3"
                @mouseenter="hoveredTip = `${pg.progName} [${nd.axis}]: ${fmtMetric(nd.val)}`"
              />
            </g>
            <g
              v-for="(pg, pi) in radarSvgData.polygons"
              :key="'rl-' + pi"
              style="cursor: pointer"
              @mouseenter="focusedSeriesKey = pg.shortName"
              @mouseleave="focusedSeriesKey = null"
              @click.stop="isolateSingleSeries(pg.shortName)"
            >
              <rect x="462" :y="42 + pi * 27" width="12" height="12" rx="2" :fill="pg.color" />
              <text x="480" :y="52.5 + pi * 27" font-size="11.2" fill="#0f172a" font-weight="700" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ pg.shortName }}</text>
            </g>
          </svg>
        </template>

        <!-- 6. 时序构成分解堆叠图 -->
        <template v-else-if="activeChart === 'stacked_decomp' && stackedDecompData">
          <div class="mini-legend">
            <span><i style="background:#3d6b66"></i>T<sub>solo</sub></span>
            <span><i style="background:#7b8794"></i>O<sub>sync</sub></span>
            <span><i style="background:#2b4c7e"></i>ΔT<sub>net</sub></span>
            <span><i style="background:#7a4b47"></i>ΔT<sub>tail</sub></span>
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
              style="cursor: pointer"
              @mouseenter="hoveredTip = `${b.label}: Solo=${b.soloMs}ms · O=${b.ovhMs}ms · ΔT=+${b.netMs}ms (${b.netSharePct}%) · HWM=${b.hwmMs}ms`"
              @click.stop="probeByUid(b.uid, b.label)"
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
            <span>R ∝ Cores</span>
            <span class="whisker-hint">╌ Pareto Frontier</span>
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
              style="cursor: pointer"
              @mouseenter="hoveredTip = `${p.row.program_name} × ${p.row.config_label} (${p.row.active_cores}C): X=${p.xv} · Y=${fmtMetric(p.yv)}`"
              @click.stop="openProbe(`${p.row.program_name} · ${p.row.config_label}`, [p.row])"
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
              <i :style="{ background: cv.color }"></i>{{ cv.keyName }}
            </span>
            <span class="whisker-hint">
              时限 {{ ccdfTailData.thresholdLabel }} · 超限 {{ ccdfTailData.totalExceed }}/{{ effectiveRows.length }} ({{ ccdfTailData.totalExceedPct }}%)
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

        <!-- 10. 单核→并发 [Min, Mean, P95, HWM] 哑铃区间与时限裕度图 -->
        <template v-else-if="activeChart === 'dumbbell_span' && dumbbellSpanData">
          <div class="mini-legend">
            <span><i style="background:#3d6b66"></i>● Solo</span>
            <span><i style="background:#4a738c"></i>○ Min</span>
            <span><i style="background:#2b4c7e"></i>■ Mean</span>
            <span><i style="background:#b07d3b"></i>▲ P95</span>
            <span><i style="background:#8c3f39"></i>◆ HWM</span>
            <span class="whisker-hint">
              达标 {{ dumbbellSpanData.passCount }}/{{ dumbbellSpanData.totalCount }} ({{ deadlineMult.toFixed(1) }}×)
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
              style="cursor: pointer"
              @mouseenter="hoveredTip = r.tip"
              @click.stop="r.id.startsWith('grp_') ? probeByGroupKey(r.id.slice(4)) : probeByUid(r.id, r.label)"
            >
              <line :x1="dumbbellSpanData.padL" :y1="r.cy" :x2="dumbbellSpanData.W - dumbbellSpanData.padR" :y2="r.cy" stroke="#eef2f7" />
              <text :x="dumbbellSpanData.padL - 8" :y="r.cy + 3.5" text-anchor="end" font-size="9.5" font-weight="600" fill="#1e293b" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ r.label }}</text>
              <line v-if="!dumbbellSpanData.isRatio" :x1="r.xBudget" :y1="r.cy - 6" :x2="r.xBudget" :y2="r.cy + 6" stroke="#8c3f39" stroke-width="1.6" />
              <!-- Solo -> Min 基准跳跃细线 + [Min .. HWM] 实测多轮波动区间 -->
              <line :x1="r.xSolo" :y1="r.cy" :x2="r.xMinCorun" :y2="r.cy" stroke="#94a3b8" stroke-width="1.2" stroke-dasharray="2 2" />
              <line :x1="r.xMinCorun" :y1="r.cy" :x2="r.xMean" :y2="r.cy" stroke="#2b4c7e" stroke-width="3.4" stroke-linecap="round" />
              <line :x1="r.xMean" :y1="r.cy" :x2="r.xP95" :y2="r.cy" stroke="#b07d3b" stroke-width="2.4" />
              <line :x1="r.xP95" :y1="r.cy" :x2="r.xHwm" :y2="r.cy" stroke="#8c3f39" stroke-width="1.6" stroke-dasharray="3 2" />
              <!-- 五大关键分位锚点：Solo ● / Min ○ / Mean ■ / P95 ▲ / HWM ◆ -->
              <circle :cx="r.xSolo" :cy="r.cy" r="3.4" fill="#3d6b66" stroke="#ffffff" stroke-width="1" />
              <circle :cx="r.xMinCorun" :cy="r.cy" r="2.8" fill="#ffffff" stroke="#4a738c" stroke-width="1.4" />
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
            <span>X: Mean IF (×) · Y: {{ jitterQuadrantData.yAxisName }}</span>
            <span class="whisker-hint">
              阈值 ({{ jitterQuadrantData.xSplit.toFixed(2) }}×, {{ jitterQuadrantData.ySplit.toFixed(1) }}%)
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
              Q1 低慢·低抖 ({{ jitterQuadrantData.qCounts.q1 }})
            </text>
            <text :x="jitterQuadrantData.W - jitterQuadrantData.padR - 8" :y="jitterQuadrantData.padT + jitterQuadrantData.innerH - 8" text-anchor="end" font-size="9.5" font-weight="700" fill="#2b4c7e" font-family="Consolas, 'Microsoft YaHei', sans-serif">
              Q2 高慢·低抖 ({{ jitterQuadrantData.qCounts.q2 }})
            </text>
            <text :x="jitterQuadrantData.padL + 8" :y="jitterQuadrantData.padT + 14" font-size="9.5" font-weight="700" fill="#9a6720" font-family="Consolas, 'Microsoft YaHei', sans-serif">
              Q3 低慢·高抖 ({{ jitterQuadrantData.qCounts.q3 }})
            </text>
            <text :x="jitterQuadrantData.W - jitterQuadrantData.padR - 8" :y="jitterQuadrantData.padT + 14" text-anchor="end" font-size="9.5" font-weight="700" fill="#8c3f39" font-family="Consolas, 'Microsoft YaHei', sans-serif">
              Q4 高慢·高抖 ({{ jitterQuadrantData.qCounts.q4 }})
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
              style="cursor: pointer"
              @mouseenter="hoveredTip = `${p.row.program_name} × ${p.row.config_label} (${p.row.active_cores}C): Mean=${p.xv.toFixed(2)}× · 抖动=${p.yv.toFixed(1)}% · HWM=${p.row.hwm_if.toFixed(2)}×`"
              @click.stop="openProbe(`${p.row.program_name} · ${p.row.config_label}`, [p.row])"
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
              <span><i style="background:#8c3f39"></i>HWM 达标率</span>
              <span><i style="background:#3d6b66"></i>Mean 达标率</span>
              <span class="whisker-hint">
                P95={{ schedHeadroomData.alpha95 }}× · 100%={{ schedHeadroomData.alpha100 }}×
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

        <!-- 13. 小提琴图 (对称小提琴 / 横向云雨图 · 开放式科研坐标轴) -->
        <template v-else-if="activeChart === 'violin_raincloud' && violinRaincloudData && symmetricViolinData">
          <template v-if="violinStyle === 'symmetric'">
            <div class="mini-legend">
              <span>KDE 核密度 · 黑柱 [Q1, Q3] · ○ P50 中位 · ◆ 极值上界</span>
            </div>
            <svg :viewBox="`0 0 ${symmetricViolinData.W} ${symmetricViolinData.H}`" class="chart-svg large">
              <g v-for="(yt, yi) in symmetricViolinData.yTicks" :key="yi">
                <line v-if="showGridLines" :x1="symmetricViolinData.padL" :y1="yt.y" :x2="symmetricViolinData.W - symmetricViolinData.padR" :y2="yt.y" stroke="#e9eef5" stroke-width="1" />
                <line :x1="symmetricViolinData.padL - 4" :y1="yt.y" :x2="symmetricViolinData.padL" :y2="yt.y" stroke="#94a3b8" stroke-width="1" />
                <text :x="symmetricViolinData.padL - 8" :y="yt.y + 4" text-anchor="end" font-size="11" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
              </g>
              <line :x1="symmetricViolinData.padL" :y1="symmetricViolinData.padT" :x2="symmetricViolinData.padL" :y2="symmetricViolinData.padT + symmetricViolinData.innerH" stroke="#cbd5e1" stroke-width="1.1" />
              <line :x1="symmetricViolinData.padL" :y1="symmetricViolinData.padT + symmetricViolinData.innerH" :x2="symmetricViolinData.W - symmetricViolinData.padR" :y2="symmetricViolinData.padT + symmetricViolinData.innerH" stroke="#94a3b8" stroke-width="1.3" />
              <g v-if="showMeanRefLine">
                <line :x1="symmetricViolinData.padL" :y1="symmetricViolinData.meanY" :x2="symmetricViolinData.W - symmetricViolinData.padR" :y2="symmetricViolinData.meanY" stroke="#64748b" stroke-width="1.2" stroke-dasharray="5 3" />
                <text :x="symmetricViolinData.W - symmetricViolinData.padR - 4" :y="symmetricViolinData.meanY - 5" text-anchor="end" font-size="10" font-weight="700" fill="#334155" font-family="Consolas, monospace" class="svg-halo">Mean {{ symmetricViolinData.meanLabel }}</text>
              </g>
              <g
                v-for="vl in symmetricViolinData.violins"
                :key="vl.key"
                style="cursor: pointer"
                :opacity="focusedSeriesKey && focusedSeriesKey !== vl.key ? 0.22 : 1"
                @mouseenter="hoveredTip = `${vl.key} (${vl.countLabel}): Min=${fmtMetric(vl.minV, vl.effMk)} · Q1=${fmtMetric(vl.q1, vl.effMk)} · P50=${fmtMetric(vl.med, vl.effMk)} · Q3=${fmtMetric(vl.q3, vl.effMk)} · Max=${fmtMetric(vl.maxV, vl.effMk)}`"
                @click.stop="probeByGroupKey(vl.key)"
              >
                <path :d="vl.violinPath" :fill="vl.color" fill-opacity="0.22" :stroke="vl.color" stroke-width="1.9" />
                <circle v-for="(d, di) in vl.dots" :key="di" :cx="d.cx" :cy="d.cy" r="2.1" :fill="vl.color" opacity="0.5" />
                <line :x1="vl.cx" :y1="vl.yMax" :x2="vl.cx" :y2="vl.yMin" stroke="#1e293b" stroke-width="1.35" />
                <rect :x="vl.cx - 3.4" :y="vl.yQ3" width="6.8" :height="Math.max(4, vl.yQ1 - vl.yQ3)" rx="2" fill="#1e293b" />
                <circle :cx="vl.cx" :cy="vl.yMed" r="2.8" fill="#ffffff" stroke="#0f172a" stroke-width="1.2" />
                <polygon :points="`${vl.cx},${vl.yMax - 4.4} ${vl.cx + 4.4},${vl.yMax} ${vl.cx},${vl.yMax + 4.4} ${vl.cx - 4.4},${vl.yMax}`" fill="#dc2626" stroke="#ffffff" stroke-width="1" />
                <text v-if="showValueLabels" :x="vl.cx" :y="Math.max(symmetricViolinData.padT + 11, vl.yMax - 7)" text-anchor="middle" font-size="9.6" font-weight="700" fill="#0f172a" font-family="Consolas, monospace" class="svg-halo">{{ fmtMetric(vl.maxV, vl.effMk) }}</text>
                <text :x="vl.cx" :y="symmetricViolinData.H - 22" text-anchor="middle" font-size="10.8" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ vl.key }}</text>
                <text :x="vl.cx" :y="symmetricViolinData.H - 8" text-anchor="middle" font-size="9.3" fill="#64748b" font-family="Consolas, 'Microsoft YaHei', monospace">{{ vl.countLabel }}</text>
              </g>
            </svg>
          </template>
          <template v-else>
          <div class="mini-legend">
            <span>Half-KDE 半小提琴 · Box [Q1, P50, Q3] · ◆ Max</span>
          </div>
          <svg :viewBox="`0 0 ${violinRaincloudData.W} ${violinRaincloudData.H}`" class="chart-svg large">
            <g v-for="(xt, xi) in violinRaincloudData.xTicks" :key="xi">
              <line v-if="showGridLines" :x1="xt.x" :y1="violinRaincloudData.padT" :x2="xt.x" :y2="violinRaincloudData.H - violinRaincloudData.padB" stroke="#e9eef5" />
              <text :x="xt.x" :y="violinRaincloudData.H - 9" text-anchor="middle" font-size="10.5" fill="#475569" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>
            <line :x1="violinRaincloudData.padL" :y1="violinRaincloudData.H - violinRaincloudData.padB" :x2="violinRaincloudData.W - violinRaincloudData.padR" :y2="violinRaincloudData.H - violinRaincloudData.padB" stroke="#94a3b8" stroke-width="1.25" />
            <g v-if="showMeanRefLine">
              <line :x1="violinRaincloudData.meanX" :y1="violinRaincloudData.padT" :x2="violinRaincloudData.meanX" :y2="violinRaincloudData.H - violinRaincloudData.padB" stroke="#64748b" stroke-width="1.2" stroke-dasharray="5 3" />
              <text :x="violinRaincloudData.meanX + 4" :y="violinRaincloudData.padT - 6" font-size="9.8" font-weight="700" fill="#334155" font-family="Consolas, monospace">Mean {{ violinRaincloudData.meanLabel }}</text>
            </g>
            <g
              v-for="ln in violinRaincloudData.lanes"
              :key="ln.key"
              style="cursor: pointer"
              :opacity="focusedSeriesKey && focusedSeriesKey !== ln.key ? 0.24 : 1"
              @mouseenter="hoveredTip = `${ln.key} (n=${ln.n}): Min=${fmtMetric(ln.minV)} · Q1=${fmtMetric(ln.q1)} · P50=${fmtMetric(ln.med)} · Q3=${fmtMetric(ln.q3)} · Max=${fmtMetric(ln.maxV)}`"
              @click.stop="probeByGroupKey(ln.key)"
            >
              <text :x="violinRaincloudData.padL - 10" :y="ln.baseY + 3" text-anchor="end" font-size="10.8" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ ln.key }} (n={{ ln.n }})</text>
              <polygon :points="ln.cloudPolygon" :fill="ln.color" fill-opacity="0.2" />
              <path :d="ln.cloudStroke" fill="none" :stroke="ln.color" stroke-width="1.85" />
              <line :x1="ln.xMin" :y1="ln.baseY + 2" :x2="ln.xMax" :y2="ln.baseY + 2" stroke="#475569" stroke-width="1.3" />
              <rect :x="ln.xQ1" :y="ln.baseY - 1.5" :width="Math.max(3, ln.xQ3 - ln.xQ1)" height="7" rx="1.5" fill="#ffffff" :stroke="ln.color" stroke-width="1.6" />
              <line :x1="ln.xMed" :y1="ln.baseY - 2" :x2="ln.xMed" :y2="ln.baseY + 6" stroke="#0f172a" stroke-width="2.2" />
              <polygon :points="`${ln.xMax},${ln.baseY - 2} ${ln.xMax + 4},${ln.baseY + 2} ${ln.xMax},${ln.baseY + 6} ${ln.xMax - 4},${ln.baseY + 2}`" fill="#dc2626" />
              <circle v-for="(d, di) in ln.drops" :key="di" :cx="d.cx" :cy="d.cy" r="2.3" :fill="ln.color" opacity="0.72" />
              <text v-if="showValueLabels" :x="violinRaincloudData.W - violinRaincloudData.padR + 9" :y="ln.baseY + 4" font-size="9.6" font-weight="700" fill="#334155" font-family="Consolas, monospace">{{ ln.summary }}</text>
            </g>
          </svg>
          </template>
        </template>

        <!-- 17. 饼图 / 环形构成占比图 (Pie & Donut Chart) -->
        <template v-else-if="activeChart === 'pie_donut' && pieDonutData">
          <svg :viewBox="`0 0 ${pieDonutData.W} ${pieDonutData.H}`" class="chart-svg large">
            <!-- 饼图 / 环形图主体扇区 -->
            <g
              v-for="sc in pieDonutData.sectors"
              :key="sc.key"
              :transform="pieHoverIdx === sc.idx ? `translate(${sc.dxHover.toFixed(1)}, ${sc.dyHover.toFixed(1)})` : undefined"
              style="cursor: pointer; transition: transform 0.14s ease"
              @mouseenter="pieHoverIdx = sc.idx; hoveredTip = `${sc.label}: ${sc.valFmt} (${sc.pct}%)`"
              @mouseleave="pieHoverIdx = null"
              @click.stop="probePieSlice(sc)"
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
              @mouseenter="pieHoverIdx = sc.idx; hoveredTip = `${sc.label}: ${sc.valFmt} (${sc.pct}%)`"
              @mouseleave="pieHoverIdx = null"
              @click.stop="probePieSlice(sc)"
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
            <span>X: {{ hotspotMapData.xName }} · Y: {{ hotspotMapData.yName }}</span>
            <span class="whisker-hint">Top 1~3 Peaks</span>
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
              style="cursor: pointer"
              @mouseenter="hoveredTip = sd.tip"
              @click.stop="openProbe(`${sd.row.program_name} · ${sd.row.config_label}`, [sd.row])"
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
            <span>● {{ metricMeta[metricKey].short }}</span>
            <span>◇ HWM</span>
          </div>
          <svg :viewBox="`0 0 ${lollipopRankData.W} ${lollipopRankData.H}`" class="chart-svg large">
            <rect :x="lollipopRankData.padL" :y="lollipopRankData.padT" :width="lollipopRankData.innerW" :height="lollipopRankData.H - lollipopRankData.padT - lollipopRankData.padB" fill="#f9fbfd" stroke="#c5ceda" />
            <g v-for="(xt, xi) in lollipopRankData.xTicks" :key="xi">
              <line v-if="showGridLines" :x1="xt.x" :y1="lollipopRankData.padT" :x2="xt.x" :y2="lollipopRankData.H - lollipopRankData.padB" stroke="#e2e8f0" />
              <text :x="xt.x" :y="lollipopRankData.H - 9" text-anchor="middle" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>
            <line :x1="lollipopRankData.baseLineX" :y1="lollipopRankData.padT" :x2="lollipopRankData.baseLineX" :y2="lollipopRankData.H - lollipopRankData.padB" stroke="#3d6b66" stroke-width="1.3" stroke-dasharray="3 2" />
            <g
              v-for="r in lollipopRankData.rows"
              :key="r.uid"
              style="cursor: pointer"
              @mouseenter="hoveredTip = r.tip"
              @click.stop="probeByUid(r.uid, r.label)"
            >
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
            <span>X: {{ contourSurfaceData.xAxisName }} · Y: {{ contourSurfaceData.yAxisName }}</span>
            <span class="whisker-hint">★ Peak</span>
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
              style="cursor: pointer"
              @mouseenter="hoveredTip = `${contourSurfaceData.yAxisName}=${c.yLabel} × ${contourSurfaceData.xAxisName}=${c.xLabel}: ${c.val === null ? '未采样' : fmtMetric(c.val) + ' (n=' + c.count + ')'}`"
              @click.stop="c.rows.length > 0 && openProbe(`${c.yLabel} × ${c.xLabel}`, c.rows)"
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
            <span>高亮 {{ parallelCoordsData.highlightedCount }}/{{ parallelCoordsData.totalCount }}</span>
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
              style="cursor: pointer"
              @mouseenter="hoveredTip = ln.tip"
              @click.stop="probeByUid(ln.uid)"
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

      <!-- Rapita RVS 联动明细检视台：点击任意柱/扇区/热力格/散点即刻展开重复轮次、区间与逐轮样本 -->
      <div v-if="probedSubset" class="rvs-probe-dock">
        <div class="rpd-head">
          <span class="rpd-title">
            <b>联动明细</b> · {{ probedSubset.title }}
            <small>({{ probedSubset.rows.length }}组 · 共 {{ probedSubset.rows.reduce((s, x) => s + Math.max(1, x.rounds_n || 1), 0) }} 轮 · 点击行展开分位/逐轮明细)</small>
          </span>
          <div class="rpd-acts">
            <button type="button" class="btn-pane-xs" @click="isolateProbedIntoBasket">仅绘此子集</button>
            <button type="button" class="btn-pane-xs" @click="exportProbedCsv">导出 CSV</button>
            <button type="button" class="btn-pane-xs" @click="probedSubset = null">✕</button>
          </div>
        </div>
        <div class="rpd-scroll">
          <table class="rpd-table">
            <thead>
              <tr>
                <th>板卡</th>
                <th>程序</th>
                <th>干扰配置</th>
                <th class="num">轮次</th>
                <th class="num">Solo</th>
                <th class="num">并发区间 [Min ~ HWM] (ms)</th>
                <th class="num">Mean ± 95%CI</th>
                <th class="num">P50 / P95</th>
                <th class="num">减速区间 (×)</th>
              </tr>
            </thead>
            <tbody>
              <template v-for="pr in probedSubset.rows.slice(0, 30)" :key="pr.uid">
                <tr
                  style="cursor: pointer"
                  :class="{ 'is-expanded': expandedProbeUid === pr.uid }"
                  @click="expandedProbeUid = expandedProbeUid === pr.uid ? null : pr.uid"
                >
                  <td>{{ pr.board_name }}</td>
                  <td><strong>{{ pr.program_name }}</strong></td>
                  <td class="mono-cell">{{ pr.config_label }} ({{ pr.active_cores }}C)</td>
                  <td class="num"><span class="rpd-rounds-pill">×{{ Math.max(1, pr.rounds_n || 1) }}</span></td>
                  <td class="num">{{ pr.solo_ms.toFixed(2) }}</td>
                  <td class="num">
                    <span class="rpd-range-txt">
                      [{{ rowRepStats(pr).minMs.toFixed(2) }}, <b class="danger">{{ pr.hwm_ms.toFixed(2) }}</b>]
                      <small class="muted-span">Δ{{ rowRepStats(pr).spanMs.toFixed(2) }}</small>
                    </span>
                  </td>
                  <td class="num">
                    <b>{{ pr.mean_ms.toFixed(2) }}</b>
                    <small class="muted-span">±{{ rowRepStats(pr).ciHalfMs.toFixed(2) }}</small>
                  </td>
                  <td class="num">{{ pr.p50_ms.toFixed(2) }} / {{ pr.p95_ms.toFixed(2) }}</td>
                  <td class="num">
                    [{{ rowRepStats(pr).minIf.toFixed(2) }}× ~ <b class="danger">{{ pr.hwm_if.toFixed(2) }}×</b>]
                  </td>
                </tr>
                <tr v-if="expandedProbeUid === pr.uid" class="rpd-detail-tr">
                  <td colspan="9">
                    <div class="rpd-round-strip">
                      <span class="rrs-badge">
                        {{ pr.has_raw_rounds && pr.round_samples?.length ? `真实逐轮样本 (n=${pr.round_samples.length})` : `多轮统计分布 (n=${Math.max(1, pr.rounds_n || 1)} 轮)` }}
                      </span>
                      <template v-if="pr.has_raw_rounds && pr.round_samples?.length">
                        <span v-for="rs in pr.round_samples" :key="rs.r" class="rrs-chip">
                          <b>R{{ rs.r }}</b> {{ rs.corun_ms.toFixed(2) }}ms <small>({{ rs.if_val.toFixed(2) }}×)</small>
                        </span>
                      </template>
                      <span class="rrs-quantiles">
                        Min={{ rowRepStats(pr).minMs.toFixed(3) }} · Q1={{ rowRepStats(pr).q1Ms.toFixed(3) }} · P50={{ pr.p50_ms.toFixed(3) }} · Q3={{ rowRepStats(pr).q3Ms.toFixed(3) }} · P95={{ pr.p95_ms.toFixed(3) }} · HWM={{ pr.hwm_ms.toFixed(3) }} ms · 95%CI=[{{ rowRepStats(pr).ciLoMs.toFixed(3) }}, {{ rowRepStats(pr).ciHiMs.toFixed(3) }}] · σ={{ rowRepStats(pr).stdMs.toFixed(3) }}ms (CV={{ pr.cv_pct.toFixed(2) }}%)
                      </span>
                    </div>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
      </div>

      <!-- Rapita RVS 底部单行等宽状态栏 (24px) -->
      <div class="rvs-status-line">
        <span class="rsl-left">
          {{ chartTitleOf(activeChart) }} · {{ effectiveRows.length }}组/{{ activeFocusSummary.roundsTotal }}轮 · 区间 [{{ activeFocusSummary.minFmt }} ~ {{ activeFocusSummary.maxFmt }}] · 均 {{ activeFocusSummary.meanFmt }}
          <template v-if="dataScope === 'custom'"> · 自定义集</template>
        </span>
        <span class="rsl-right">
          {{ hoveredTip || '拖拽画布框选放大 · 双击重置 · 点击图元查看联动明细' }}
        </span>
      </div>

      <!-- 按需固定对照区：用户自选多张实测图表并排对照 -->
      <div
        v-if="pinnedGalleryCharts.filter((k) => k !== activeChart).length > 0"
        class="mcg-pinned-tray"
      >
        <div class="mpt-head">
          <strong>已固定对照图表 ({{ pinnedGalleryCharts.filter((k) => k !== activeChart).length }})</strong>
          <button type="button" class="btn-zoom" @click="pinnedGalleryCharts = []">清空固定</button>
        </div>
        <div class="quad-grid">
          <div
            v-for="pk in pinnedGalleryCharts.filter((k) => k !== activeChart)"
            :key="'mcg-pin-' + pk"
            class="quad-card"
          >
            <div class="qc-head">
              <strong>{{ chartGroups.flatMap((g) => g.items).find((it) => it.key === pk)?.label || pk }}</strong>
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
  background: transparent;
  border: none;
  display: flex;
  flex-direction: column;
}
.mcg-root.is-fullscreen {
  position: fixed;
  inset: 20px;
  z-index: 950;
  background: #ffffff;
  border: 1px solid var(--rvs-border-strong);
  padding: 14px 18px;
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
  background: transparent;
  border: none;
  color: #475569;
  padding: 4px 9px;
  border-radius: 3px;
  font-size: 11.8px;
  font-weight: 600;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.ct-btn:hover { background: var(--rvs-bg-sub, #f2f5f9); color: #0f172a; }
.ct-btn.active { background: var(--rvs-accent-soft, #e8f3ee); color: var(--rvs-accent); font-weight: 800; }
.ct-code { font-size: 9.8px; color: var(--rvs-accent); }
.ct-btn.active .ct-code { color: var(--rvs-accent); }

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
  border: none;
  border-right: 1px solid var(--rvs-border, #e5e9ef);
  padding-right: 14px;
  background: transparent;
}
.mcg-pane-hd {
  background: transparent;
  border-bottom: 1px solid var(--rvs-border, #e5e9ef);
  padding: 5px 4px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 10.5px;
  font-weight: 700;
  color: #475569;
}
.btn-pane-xs {
  background: transparent;
  border: none;
  color: var(--rvs-accent);
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 5px;
  cursor: pointer;
}
.btn-pane-xs:hover { text-decoration: underline; }
.mcg-table-scroll { max-height: 440px; overflow-y: auto; overflow-x: hidden; }
.mcg-series-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 11.2px;
  font-variant-numeric: tabular-nums;
}
.mcg-series-table th,
.mcg-series-table td {
  border-bottom: 1px solid #cbd5e1;
  border-right: none;
  padding: 6px 4px;
  text-align: left;
}
.mcg-series-table th {
  background: #e8eef3;
  border-bottom: 1.5px solid #94a3b8;
  color: #334155;
  font-size: 10.4px;
  font-weight: 700;
  position: sticky;
  top: 0;
  z-index: 1;
}
.mcg-series-table tbody tr:nth-child(even) { background: #f2f5f9; }
.mcg-series-table tbody tr { cursor: pointer; }
.mcg-series-table tbody tr:hover,
.mcg-series-table tbody tr.focused { background: #dfeee8 !important; box-shadow: inset 2.5px 0 0 var(--rvs-accent); }
.mcg-series-table tbody tr.muted { opacity: 0.48; }
.mcg-series-table .num { text-align: right; font-family: 'Consolas', monospace; white-space: nowrap; }
.chk-cell { text-align: center !important; }
.sr-name-cell { display: flex; align-items: center; gap: 5px; font-weight: 600; color: #1e293b; white-space: nowrap; }
.sr-swatch { width: 9px; height: 9px; border-radius: 1px; flex-shrink: 0; display: inline-block; }
.meter-cell { min-width: 62px; }
.inline-meter {
  position: relative;
  height: 14px;
  background: #eef2f6;
  border: none;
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
.btn-only-xs:hover,
.btn-only-xs.on { background: var(--rvs-accent); border-color: var(--rvs-accent); color: #ffffff; }
.mcg-pane-foot {
  background: #eef2f7;
  border-top: 1px solid #d5dde8;
  padding: 4px 8px;
  font-size: 10px;
  color: #526071;
}

.mcg-canvas-area { min-width: 0; }
.quad-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 24px; }
@media (max-width: 1120px) { .quad-grid { grid-template-columns: 1fr; } }
.quad-card { border: none; background: transparent; overflow: visible; }
.qc-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
  padding: 0 0 6px 0;
  margin-bottom: 8px;
  background: transparent;
  border-bottom: 1px solid var(--rvs-border, #e5e9ef);
  font-size: 12px;
  color: #0f172a;
}
.quad-card .mini-legend,
.quad-card .chart-svg { padding: 0; }
.btn-zoom { background: transparent; border: none; color: var(--rvs-accent); font-size: 11px; font-weight: 700; padding: 0; cursor: pointer; white-space: nowrap; }
.btn-zoom:hover { text-decoration: underline; }

.mini-legend { display: flex; gap: 10px; flex-wrap: wrap; font-size: 11px; color: #334155; margin-bottom: 5px; align-items: center; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.mini-legend i { display: inline-block; width: 9px; height: 9px; margin-right: 4px; vertical-align: middle; border-radius: 1px; }
.whisker-hint { color: #526071; font-size: 10.5px; margin-left: auto; }

.chart-svg { width: 100%; height: auto; display: block; }
.chart-svg.large { max-height: 432px; }
.mcg-root.is-fullscreen .chart-svg.large { max-height: 660px; }
.svg-halo {
  paint-order: stroke;
  stroke: #ffffff;
  stroke-width: 3px;
  stroke-linejoin: round;
}
.mcg-focus-banner {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 0 0 8px;
  margin-bottom: 6px;
  border-bottom: 1px solid var(--rvs-border, #e5e9ef);
  font-size: 11.4px;
}
.mfb-left {
  display: inline-flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
}
.mfb-left strong {
  font-size: 12.8px;
  color: #0f172a;
}
.mfb-range {
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-size: 11.2px;
  color: #1f6f54;
  background: #edf7f3;
  padding: 1px 7px;
  border-radius: 2px;
}
.mfb-range b { font-weight: 800; }
.mfb-meta {
  font-size: 11px;
  color: #64748b;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.mfb-right {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.mfb-chip {
  border: 1px solid #cbd5e1;
  background: #f8fafc;
  color: #1e293b;
  padding: 2px 8px;
  border-radius: 2px;
  font-size: 10.8px;
  font-weight: 700;
  cursor: pointer;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.mfb-chip:hover { background: #e2e8f0; }
.mfb-chip.accent {
  background: #e8f4ef;
  border-color: #9ec5b5;
  color: #165645;
}
.mfb-chip.accent:hover { background: #d6ede3; }
.mfb-chip.warn {
  background: #fef3c7;
  border-color: #f59e0b;
  color: #92400e;
}
.single-chart-stage {
  border: none;
  background: transparent;
  padding: 2px 0;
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

/* 无框单行图形工具栏与左列表右画布样式 */
.rvs-chart-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  padding: 2px 0 10px;
  min-height: 34px;
  background: transparent;
  border-bottom: 1px solid var(--rvs-border, #e5e9ef);
}
.rcb-mini-title {
  font-size: 11.5px;
  font-weight: 700;
  color: #0f172a;
  margin-right: 2px;
}
.rcb-icon-btn {
  border: none;
  background: transparent;
  color: #475569;
  width: 26px;
  height: 25px;
  border-radius: 3px;
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0;
}
.rcb-icon-btn:hover { background: var(--rvs-bg-sub, #edf2f7); color: #0f172a; }
.rcb-icon-btn.active { background: var(--rvs-accent-soft, #e8f3ee); color: var(--rvs-accent, #1f6f54); }
.rcb-chart-strip {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  flex-wrap: wrap;
}
.rcb-more-wrap {
  position: relative;
}
.rcb-more-popover {
  position: absolute;
  left: 0;
  top: calc(100% + 4px);
  z-index: 60;
  width: 310px;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px;
  padding: 6px;
  background: #ffffff;
  border: 1px solid #9aa8ba;
  border-radius: 4px;
  box-shadow: 0 10px 26px rgba(15, 23, 42, 0.16);
}
.rmp-item {
  border: 1px solid #dce3ec;
  background: #f8fafc;
  color: #1e293b;
  padding: 4px 6px;
  border-radius: 3px;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  text-align: left;
}
.rmp-item:hover { border-color: var(--rvs-accent, #1f6f54); background: #eef6f2; }
.rmp-item.active { background: var(--rvs-accent, #1f6f54); border-color: var(--rvs-accent, #1f6f54); color: #fff; }
.rmp-item.active .ec-badge { background: rgba(255,255,255,0.22); color: #fff; }
.rcb-div {
  width: 1px;
  height: 18px;
  background: #bcc8d6;
  display: inline-block;
  margin: 0 2px;
}
.rcb-\ inline-axes,
.rcb-inline-axes {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
}
.rcb-ax {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 11px;
  font-weight: 600;
  color: #64748b;
  background: var(--rvs-bg-sub, #f2f5f8);
  border: none;
  border-radius: 3px;
  padding: 2px 6px;
}
.rcb-ax select,
.rcb-bare-sel {
  border: none;
  background: transparent;
  font-size: 11.2px;
  font-weight: 700;
  color: #0f172a;
  padding: 2px 2px;
  cursor: pointer;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.rcb-bare-sel {
  background: var(--rvs-bg-sub, #f2f5f8);
  border: none;
  border-radius: 3px;
  padding: 3px 6px;
}
.rcb-tools {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  flex-wrap: wrap;
}
.rcb-chip {
  border: none;
  background: transparent;
  color: #475569;
  padding: 2px 7px;
  height: 25px;
  border-radius: 3px;
  font-size: 11px;
  font-weight: 700;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  cursor: pointer;
}
.rcb-chip:hover:not(:disabled) { background: var(--rvs-bg-sub, #edf2f7); color: #0f172a; }
.rcb-chip.active,
.rcb-chip.primary {
  background: var(--rvs-accent-soft, #e8f3ee);
  color: var(--rvs-accent, #1f6f54);
}
.rcb-chip.warn {
  background: #fef3c7;
  color: #92400e;
}
.rcb-toggle-grp {
  display: inline-flex;
  border: none;
  border-radius: 3px;
  overflow: hidden;
  background: var(--rvs-bg-sub, #f2f5f8);
  padding: 1px;
}
.rcb-toggle-grp button {
  border: none;
  background: transparent;
  padding: 2px 6px;
  height: 22px;
  font-size: 10.5px;
  font-weight: 700;
  font-family: 'Consolas', monospace;
  color: #64748b;
  border-radius: 2px;
  cursor: pointer;
}
.rcb-toggle-grp button.on {
  background: #ffffff;
  color: var(--rvs-accent, #1f6f54);
}

/* 左树右图开放式分栏 */
.mcg-workbench {
  display: block;
  padding: 12px 0 0;
}
.mcg-workbench.split-active {
  display: grid;
  grid-template-columns: 276px minmax(0, 1fr);
  gap: 20px;
  align-items: start;
}
@media (max-width: 1080px) {
  .mcg-workbench.split-active { grid-template-columns: 1fr; }
}
.rvs-exp-tabs {
  display: flex;
  gap: 10px;
  background: transparent;
  border-bottom: 1px solid var(--rvs-border, #e5e9ef);
}
.rvs-exp-tabs button {
  border: none;
  border-bottom: 2px solid transparent;
  background: transparent;
  padding: 5px 2px 6px;
  font-size: 11.4px;
  font-weight: 600;
  color: #64748b;
  cursor: pointer;
}
.rvs-exp-tabs button.active {
  background: transparent;
  color: var(--rvs-accent, #1f6f54);
  border-bottom-color: var(--rvs-accent, #1f6f54);
  font-weight: 800;
  box-shadow: none;
}
.rvs-exp-tabs small {
  font-family: 'Consolas', monospace;
  font-size: 10px;
  opacity: 0.85;
}
.rvs-exp-subhd {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 6px 2px;
  font-size: 10.5px;
  font-weight: 700;
  color: #64748b;
  background: transparent;
}
.sr-name-cell span {
  max-width: 114px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.rvs-runs-pane {
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.rrp-scope {
  display: grid;
  grid-template-columns: 1fr 1fr;
  border: 1px solid #b8c5d4;
  border-radius: 3px;
  overflow: hidden;
}
.rrp-scope button {
  border: none;
  background: #f8fafc;
  padding: 3px 4px;
  font-size: 10.8px;
  font-weight: 700;
  color: #334155;
  cursor: pointer;
}
.rrp-scope button.active {
  background: var(--rvs-accent, #1f6f54);
  color: #ffffff;
}
.rrp-quick {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
}
.rrp-basket-mini {
  border: 1px solid #b6d3c6;
  background: #f2f9f6;
  border-radius: 3px;
  padding: 4px 5px;
}
.rbm-hd {
  font-size: 10px;
  font-weight: 700;
  color: #165645;
  margin-bottom: 3px;
}
.rbm-scroll {
  max-height: 108px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.rbm-row {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 10.3px;
  background: #ffffff;
  border: 1px solid #dceae3;
  padding: 2px 4px;
  border-radius: 2px;
}
.rbm-idx {
  font-family: 'Consolas', monospace;
  font-weight: 700;
  color: var(--rvs-accent, #1f6f54);
}
.rbm-name {
  flex: 1;
  min-width: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.rrp-filters {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.rrp-inp {
  width: 100%;
  padding: 3px 6px;
  font-size: 10.8px;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
}
.rrp-sel-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px;
}
.rrp-sel {
  width: 100%;
  padding: 2px 4px;
  font-size: 10.5px;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  background: #fff;
}
.rrp-cand-list {
  max-height: 250px;
  overflow-y: auto;
  border: 1px solid #d5dee8;
  border-radius: 2px;
  background: #ffffff;
}
.rrp-item {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 5px 6px;
  border-bottom: 1px solid #cbd5e1;
  cursor: pointer;
  font-size: 10.5px;
}
.rrp-item:nth-child(even) { background: #f2f5f9; }
.rrp-item:hover { background: #dfeee8 !important; box-shadow: inset 2.5px 0 0 var(--rvs-accent); }
.rrp-item.picked { background: #e8f4ef; }
.rrp-meta {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.rrp-meta strong {
  font-size: 10.6px;
  color: #0f172a;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.rrp-meta small {
  font-size: 9.8px;
  color: #64748b;
}
.rrp-if {
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  color: #8c3f39;
  white-space: nowrap;
}
.rvs-prop-form {
  padding: 7px;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.rvs-prop-form label {
  display: grid;
  grid-template-columns: 70px minmax(0, 1fr);
  align-items: center;
  gap: 4px;
  font-size: 10.6px;
  font-weight: 700;
  color: #334155;
}
.rvs-prop-form input,
.rvs-prop-form select {
  padding: 2px 5px;
  font-size: 10.8px;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  background: #ffffff;
}
.rpf-btns {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px;
  margin-top: 2px;
}

/* 框选局部放大与底部联动明细台 + 单行状态栏 */
.single-chart-stage {
  position: relative;
  user-select: none;
}
.rvs-zoom-marquee {
  position: absolute;
  border: 1.5px dashed var(--rvs-accent, #1f6f54);
  background: rgba(31, 111, 84, 0.13);
  pointer-events: none;
  z-index: 20;
}
.rvs-zoom-badge {
  position: absolute;
  top: 7px;
  right: 9px;
  z-index: 22;
  border: 1px solid #d97706;
  background: rgba(254, 243, 199, 0.95);
  color: #92400e;
  font-size: 10.5px;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 3px;
  cursor: pointer;
}
.rvs-probe-dock {
  margin-top: 6px;
  border: 1px solid #9ec5b5;
  border-left: 3px solid var(--rvs-accent, #1f6f54);
  border-radius: 2px;
  background: #fbfefd;
  overflow: hidden;
}
.rpd-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 4px 8px;
  background: #e8f3ee;
  border-bottom: 1px solid #c9dfd5;
  font-size: 11px;
  color: #0f172a;
}
.rpd-acts { display: inline-flex; gap: 4px; }
.rpd-scroll { max-height: 165px; overflow: auto; }
.rpd-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 10.8px;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
}
.rpd-table th,
.rpd-table td {
  padding: 4.5px 6px;
  border-bottom: 1px solid #cbd5e1;
  border-right: none;
  text-align: left;
  white-space: nowrap;
}
.rpd-table th {
  background: #e8eef3;
  border-bottom: 1.5px solid #94a3b8;
  font-weight: 700;
  color: #1e293b;
  position: sticky;
  top: 0;
}
.rpd-table tbody tr:nth-child(even) { background: #f2f5f9; }
.rpd-table tbody tr:hover { background: #dfeee8; }
.rpd-table .num { text-align: right; }
.rpd-table .danger { color: #991b1b; }
.rpd-table .mono-cell { max-width: 220px; overflow: hidden; text-overflow: ellipsis; }
.rpd-table tr.is-expanded { background: #edf7f3; }
.rpd-rounds-pill {
  display: inline-block;
  padding: 0 5px;
  border-radius: 3px;
  background: #e2ecf5;
  color: #1e3a5f;
  font-weight: 700;
  font-size: 10.2px;
}
.muted-span { color: #64748b; font-size: 9.8px; margin-left: 3px; }
.rpd-detail-tr td { background: #f4faf7; padding: 5px 8px; white-space: normal; }
.rpd-round-strip { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; font-size: 10.4px; color: #1e293b; }
.rrs-badge { background: var(--rvs-accent, #1f6f54); color: #fff; font-weight: 700; padding: 1px 6px; border-radius: 2px; }
.rrs-chip { background: #ffffff; border: 1px solid #cbd5e1; border-radius: 2px; padding: 1px 5px; }
.rrs-chip b { color: var(--rvs-accent, #1f6f54); margin-right: 2px; }
.rrs-quantiles { color: #334155; }

.rvs-status-line {
  margin-top: 10px;
  padding: 6px 0 0;
  background: transparent;
  border: none;
  border-top: 1px solid var(--rvs-border, #e5e9ef);
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-size: 10.8px;
  color: #64748b;
}
.rsl-left { font-weight: 700; color: #0f172a; white-space: nowrap; }
.rsl-right {
  color: #475569;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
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
