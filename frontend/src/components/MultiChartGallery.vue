<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import type { DataLedgerRow } from '../api/client'

export type GalleryChartKind =
  | 'quad_overview'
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
  title?: string
  compact?: boolean
  initialChart?: GalleryChartKind
}>()

type ChartKind = GalleryChartKind

type MetricKey = 'if_trim' | 'hwm_if' | 'p95_ms' | 'net_pct' | 'mean_ms' | 'cv_pct'
type GroupDimKey = 'dominant_channel' | 'program_name' | 'active_cores' | 'dataset_group'
type LineXAxisKey =
  | 'active_cores'
  | 'per_core_ws_kb'
  | 'stride_bytes'
  | 'duty_pct'
  | 'access_mode'
  | 'total_ws_kb'
  | 'rank'

const activeChart = ref<ChartKind>(props.initialChart || 'grouped_bar')
watch(
  () => props.initialChart,
  (v) => {
    if (v) activeChart.value = v
  },
)
const layoutMode = ref<'split' | 'canvas'>('canvas')
const empParamFocus = ref<'ranking' | 'stride' | 'ws' | 'duty' | 'cores' | 'mode' | 'quad'>('ranking')
const pinnedGalleryCharts = ref<ChartKind[]>([])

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
const lineXMode = ref<LineXAxisKey>('stride_bytes')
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

type ChartGroupKey = 'param' | 'dist' | 'multi' | 'overview'

const chartGroups: Array<{
  key: ChartGroupKey
  label: string
  items: Array<{ key: ChartKind; label: string }>
}> = [
  {
    key: 'dist',
    label: '对比与分布',
    items: [
      { key: 'grouped_bar', label: '分组柱状图' },
      { key: 'boxplot_strip', label: '箱线散点图' },
      { key: 'ecdf_multi', label: '累积分布 CDF' },
    ],
  },
  {
    key: 'param',
    label: '参数规律',
    items: [
      { key: 'scaling_line', label: '单参趋势线' },
      { key: 'param_impact', label: '参数敏感度' },
    ],
  },
  {
    key: 'multi',
    label: '多维剖析',
    items: [
      { key: 'heatmap_2d', label: '二维热力图' },
      { key: 'radar_spider', label: '通道雷达图' },
      { key: 'stacked_decomp', label: '耗时堆叠图' },
      { key: 'bubble_pareto', label: '帕累托散点' },
    ],
  },
  {
    key: 'overview',
    label: '多图并排',
    items: [{ key: 'quad_overview', label: '四图总览' }],
  },
]

const activeChartGroup = computed<ChartGroupKey>(() => {
  for (const g of chartGroups) {
    if (g.items.some((it) => it.key === activeChart.value)) return g.key
  }
  return 'dist'
})

const currentGroupCharts = computed(() => {
  return chartGroups.find((g) => g.key === activeChartGroup.value)?.items || chartGroups[0].items
})

function selectChartGroup(gk: ChartGroupKey) {
  const grp = chartGroups.find((g) => g.key === gk)
  if (grp && !grp.items.some((it) => it.key === activeChart.value)) {
    activeChart.value = grp.items[0].key
  }
}

const metricMeta: Record<MetricKey, { label: string; unit: string }> = {
  hwm_if: { label: '最大减速比 (Max Slowdown)', unit: '×' },
  if_trim: { label: '去极值平均减速比 (Mean)', unit: '×' },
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

const companionSeriesRows = computed(() => {
  const mode = companionDimMode()
  const map = new Map<string, DataLedgerRow[]>()
  for (const r of props.rows) {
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
  if (!hiddenSeriesKeys.value.length) return props.rows
  const mode = companionDimMode()
  const filtered = props.rows.filter((r) => !hiddenSeriesKeys.value.includes(dimValOf(r, mode)))
  return filtered.length > 0 ? filtered : props.rows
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
  const progs = Array.from(new Set(data.map((r) => r.program_name))).slice(0, 6)

  const W = 720
  const H = 265
  const padL = 54
  const padR = 22
  const padT = 26
  const padB = 42
  const innerW = W - padL - padR
  const innerH = H - padT - padB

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
const heatmapSvgData = computed(() => {
  const data = effectiveRows.value
  if (!data.length) return null
  const rowNames = Array.from(new Set(data.map((r) => r.program_name))).slice(0, 8)
  const colNames = Array.from(
    new Set(
      data.map((r) =>
        groupDim.value === 'program_name'
          ? channelShort[r.dominant_channel] || r.dominant_channel
          : dimValOf(r, groupDim.value),
      ),
    ),
  ).slice(0, 10)

  const padL = 152
  const padR = 58
  const padT = 46
  const padB = 24
  const cellW = Math.max(46, Math.min(76, Math.floor(490 / Math.max(1, colNames.length))))
  const cellH = 28
  const W = padL + colNames.length * cellW + padR
  const H = padT + rowNames.length * cellH + padB

  let minV = Infinity
  let maxV = -Infinity
  const grid: Array<Array<{ val: number | null; text: string }>> = rowNames.map((rn) =>
    colNames.map((cn) => {
      const sub = data.filter((r) => {
        const cKey =
          groupDim.value === 'program_name'
            ? channelShort[r.dominant_channel] || r.dominant_channel
            : dimValOf(r, groupDim.value)
        return r.program_name === rn && cKey === cn
      })
      if (!sub.length) return { val: null, text: '—' }
      const v = sub.reduce((s, x) => s + metricValOf(x), 0) / sub.length
      minV = Math.min(minV, v)
      maxV = Math.max(maxV, v)
      return { val: v, text: fmtMetric(v) }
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
    // 单色调灰蓝顺序热力色阶 (#f4f7fb -> #a9bed8 -> #2b4c7e)，低眩光不刺眼
    const r = Math.round(244 - t * 201)
    const g = Math.round(247 - t * 171)
    const b = Math.round(251 - t * 125)
    return {
      fill: `rgb(${r},${g},${b})`,
      fg: t > 0.62 ? '#ffffff' : '#1f2937',
    }
  }

  const cells = grid.flatMap((rowArr, ri) =>
    rowArr.map((c, ci) => {
      const st = colorOf(c.val)
      return {
        key: `${ri}_${ci}`,
        rowLabel: rowNames[ri],
        colLabel: colNames[ci],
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
        <h4>{{ title || `实验数据可视化分析台（样本 ${effectiveRows.length}/${rows.length} 条）` }}</h4>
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
        <button type="button" class="btn-fig" :disabled="!rows.length" @click="fullscreenOpen = !fullscreenOpen">
          {{ fullscreenOpen ? '✕ 退出全屏' : '⊕ 全屏检视' }}
        </button>
        <button type="button" class="btn-fig" :disabled="!rows.length" @click="exportCurrentChart('svg')">
          导出 SVG
        </button>
        <button type="button" class="btn-fig primary" :disabled="!rows.length" @click="exportCurrentChart('png')">
          导出 PNG (2×)
        </button>
      </div>
    </div>

    <!-- 图表类型切换与坐标/图层控制器 -->
    <div class="mcg-toolbar">
      <!-- 两级图表分层切换：一级图表大类 ▸ 二级具体图表 -->
      <div class="chart-hierarchy-bar">
        <div class="chb-groups" role="tablist" aria-label="图表分类">
          <button
            v-for="grp in chartGroups"
            :key="grp.key"
            type="button"
            class="chb-grp-btn"
            :class="{ active: activeChartGroup === grp.key }"
            @click="selectChartGroup(grp.key)"
          >
            {{ grp.label }}
          </button>
        </div>
        <span class="chb-sep" aria-hidden="true">▸</span>
        <div class="chart-type-strip">
          <button
            v-for="ct in currentGroupCharts"
            :key="ct.key"
            type="button"
            class="ct-btn"
            :class="{ active: activeChart === ct.key }"
            @click="activeChart = ct.key"
          >
            <span>{{ ct.label }}</span>
          </button>
        </div>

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
        <label v-if="activeChart === 'scaling_line'">
          横轴参数变量：
          <select v-model="lineXMode">
            <option value="stride_bytes">访问步长梯度 Stride (1B → 32KiB)</option>
            <option value="per_core_ws_kb">单核工作集容量 (KiB)</option>
            <option value="duty_pct">注入占空比梯度 Duty (10% → 100%)</option>
            <option value="active_cores">并发干扰核数梯度 (1C → 3C)</option>
            <option value="access_mode">访存读写模式 (READ / WRITE / RMW / RANDOM)</option>
            <option value="total_ws_kb">后台总工作集容量 (KiB)</option>
            <option value="rank">配置施压强度排序分档</option>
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
            <option value="if_trim">去极值平均减速比 IF (×)</option>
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

    <div v-if="!rows.length" class="mcg-empty">
      当前筛选子集无数据点，请放宽筛选条件或加载实验实测样本集。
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
      <!-- ==================== A. 四宫格联排总览 (2×2 Dashboard) ==================== -->
      <div v-if="activeChart === 'quad_overview'" class="quad-grid">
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
</style>
