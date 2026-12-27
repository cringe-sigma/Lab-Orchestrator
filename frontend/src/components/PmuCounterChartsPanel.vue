<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { PmuResourceTopology } from '../api/client'

export interface PmuRunHistoryEntry {
  run_id: number
  run_name: string
  slowdown_ratio: number
  solo_mean_ms: number
  corun_mean_ms: number
  topology: PmuResourceTopology
}

type PmuChartMode = 'ratio_bar' | 'log_counts' | 'derived_bars' | 'radar' | 'table'

const props = defineProps<{
  topology: PmuResourceTopology
  runsHistory?: PmuRunHistoryEntry[]
  compact?: boolean
}>()

const selectedRunId = ref<number>(0)

watch(
  () => [props.topology?.source_run_id, props.runsHistory?.length],
  () => {
    if (props.runsHistory && props.runsHistory.length > 0) {
      const match = props.runsHistory.find((r) => r.run_id === props.topology?.source_run_id)
      if (!selectedRunId.value || !props.runsHistory.some((r) => r.run_id === selectedRunId.value)) {
        selectedRunId.value = match ? match.run_id : props.runsHistory[0].run_id
      }
    }
  },
  { immediate: true },
)

const activeTopo = computed<PmuResourceTopology>(() => {
  if (props.runsHistory && props.runsHistory.length > 0 && selectedRunId.value) {
    const hit = props.runsHistory.find((r) => r.run_id === selectedRunId.value)
    if (hit) return hit.topology
  }
  return props.topology
})

const hasRawCounts = computed(
  () => Boolean(activeTopo.value.raw_pmu_rows && activeTopo.value.raw_pmu_rows.length > 0),
)

const hasMeasuredPmu = computed(
  () =>
    activeTopo.value?.pmu_mode === 'hardware_perf' &&
    (hasRawCounts.value || Boolean(activeTopo.value.pmu_table && activeTopo.value.pmu_table.length > 0)),
)

const activeMode = ref<PmuChartMode>('ratio_bar')
const pinnedModes = ref<PmuChartMode[]>([])
const ratioScope = ref<'raw' | 'derived'>('raw')
const tableScope = ref<'raw' | 'derived'>('raw')
const showValueLabels = ref(true)
const copyMsg = ref('')

watch(
  hasRawCounts,
  (ok) => {
    if (!ok) {
      ratioScope.value = 'derived'
      tableScope.value = 'derived'
      if (activeMode.value === 'log_counts') activeMode.value = 'ratio_bar'
    } else {
      ratioScope.value = 'raw'
      tableScope.value = 'raw'
    }
  },
  { immediate: true },
)

const CHART_MODES = computed<Array<{ key: PmuChartMode; label: string; tip: string; disabled?: boolean }>>(() => [
  {
    key: 'ratio_bar',
    label: '归一化倍率柱图',
    tip: '以单核 Solo = 1.00× 为基准线，同轴对比各硬件性能计数在多核并发下的相对倍率与增减百分比',
  },
  {
    key: 'log_counts',
    label: '对数绝对计数值柱图',
    tip: '在 Log₁₀ 对数坐标下并排展示 Solo 与多核并发的真实整数计数值（跨 10³~10⁹ 量级同屏可辨）',
    disabled: !hasRawCounts.value,
  },
  {
    key: 'derived_bars',
    label: '派生指标双轨图',
    tip: '逐项展示 CPI、缓存未命中率、Cache MPKI、总线活跃比与 dTLB MPKI 的单核 vs 并发双轨条形图',
  },
  {
    key: 'radar',
    label: '多维计数雷达图',
    tip: '多轴多边形包络对比单核 1.00× 正六边形基线与多核并发下各计数器的扩张形态',
  },
  {
    key: 'table',
    label: '计数明细三线表',
    tip: '查看 perf 原始整数计数值表与算术派生比例三线表，支持一键复制 CSV',
  },
])

function isPinned(m: PmuChartMode): boolean {
  return pinnedModes.value.includes(m)
}

function togglePin(m: PmuChartMode) {
  const idx = pinnedModes.value.indexOf(m)
  if (idx >= 0) pinnedModes.value.splice(idx, 1)
  else pinnedModes.value.push(m)
}

const visiblePinnedModes = computed(() =>
  pinnedModes.value.filter(
    (m) => m !== activeMode.value && !(m === 'log_counts' && !hasRawCounts.value),
  ),
)

function modeLabelOf(m: PmuChartMode): string {
  return CHART_MODES.value.find((c) => c.key === m)?.label || m
}

function shortEventCn(key: string): string {
  const map: Record<string, string> = {
    cycles: 'CPU 周期',
    instructions: '退役指令',
    'cache-references': '缓存访问',
    'cache-misses': '缓存未命中',
    'bus-cycles': '总线周期',
    'dTLB-load-misses': 'dTLB 未命中',
  }
  return map[key] || key
}

function shortDerivedCn(ev: string): { short: string; code: string } {
  if (ev.startsWith('CPI')) return { short: '每指令周期', code: 'CPI' }
  if (ev.startsWith('Cache Miss Rate') || ev.startsWith('LLC Miss Rate'))
    return { short: '缓存缺失率%', code: 'Miss%' }
  if (ev.startsWith('Cache MPKI') || ev.startsWith('LLC MPKI'))
    return { short: '缓存 MPKI', code: 'Cache MPKI' }
  if (ev.startsWith('Bus Cycles')) return { short: '总线周期比%', code: 'Bus%' }
  if (ev.startsWith('dTLB')) return { short: 'dTLB MPKI', code: 'dTLB MPKI' }
  return { short: ev.slice(0, 10), code: ev.slice(0, 10) }
}

function fmtCompactCount(n: number): string {
  const abs = Math.abs(n)
  if (abs >= 1e9) return `${(n / 1e9).toFixed(2)}B`
  if (abs >= 1e6) return `${(n / 1e6).toFixed(1)}M`
  if (abs >= 1e3) return `${(n / 1e3).toFixed(1)}K`
  return String(Math.round(n))
}

// ============================================================================
// 1. 归一化倍率柱图 (Co-Run / Solo Ratio Bar Chart + 2D Crosshair)
// ============================================================================
interface RatioItem {
  id: string
  titleCn: string
  subCode: string
  fullName: string
  soloValStr: string
  corunValStr: string
  deltaStr: string
  ratio: number
  deltaPct: number
}

const ratioItems = computed<RatioItem[]>(() => {
  if (ratioScope.value === 'raw' && hasRawCounts.value) {
    return (activeTopo.value.raw_pmu_rows || []).map((rw) => {
      const ratio = rw.solo_count > 0 ? rw.corun_count / rw.solo_count : 1
      return {
        id: rw.event_key,
        titleCn: shortEventCn(rw.event_key),
        subCode: rw.event_key,
        fullName: `${rw.label} (${rw.event_key})`,
        soloValStr: rw.solo_count.toLocaleString(),
        corunValStr: rw.corun_count.toLocaleString(),
        deltaStr: `${rw.delta_count >= 0 ? '+' : ''}${rw.delta_count.toLocaleString()} (${rw.delta_pct >= 0 ? '+' : ''}${rw.delta_pct}%)`,
        ratio: Number(ratio.toFixed(3)),
        deltaPct: rw.delta_pct,
      }
    })
  }
  return (activeTopo.value.pmu_table || []).map((row, idx) => {
    const meta = shortDerivedCn(row.event)
    const ratio = row.solo > 0 ? row.corun / row.solo : 1
    return {
      id: `drv_${idx}`,
      titleCn: meta.short,
      subCode: meta.code,
      fullName: row.event,
      soloValStr: String(row.solo),
      corunValStr: String(row.corun),
      deltaStr: `${row.delta_pct >= 0 ? '+' : ''}${row.delta_pct}%`,
      ratio: Number(ratio.toFixed(3)),
      deltaPct: row.delta_pct,
    }
  })
})

const ratioHoverIdx = ref<number | null>(null)
const ratioHoverYRatio = ref<number | null>(null)

const ratioBarSvg = computed(() => {
  const items = ratioItems.value
  const W = 820
  const H = 292
  const padL = 56
  const padR = 28
  const padT = 26
  const padB = 48
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const maxR = Math.max(1.6, ...items.map((it) => it.ratio * 1.16))
  const niceMax = maxR <= 2.0 ? 2.0 : maxR <= 3.0 ? Math.ceil(maxR * 2) / 2 : Math.ceil(maxR)

  const yOf = (r: number) => padT + innerH - (Math.min(niceMax, Math.max(0, r)) / niceMax) * innerH
  const slotW = innerW / Math.max(1, items.length)
  const barW = Math.min(30, Math.max(16, slotW * 0.26))

  const groups = items.map((it, idx) => {
    const cx = padL + idx * slotW + slotW / 2
    const xSolo = cx - barW - 2.5
    const xCorun = cx + 2.5
    const ySolo = yOf(1.0)
    const yCorun = yOf(it.ratio)
    const isHigh = it.deltaPct > 20
    return {
      ...it,
      idx,
      cx,
      xSolo,
      xCorun,
      barW,
      ySolo,
      hSolo: Math.max(2, padT + innerH - ySolo),
      yCorun,
      hCorun: Math.max(2, padT + innerH - yCorun),
      corunFill: isHigh ? '#8c4638' : '#2b4c7e',
      corunStroke: isHigh ? '#733529' : '#1e3a5f',
    }
  })

  const yTicks = [0, 0.25, 0.5, 0.75, 1.0].map((t) => {
    const val = t * niceMax
    return { y: yOf(val), label: `${val.toFixed(2)}×` }
  })

  let crosshair: null | {
    cx: number
    cy: number
    color: string
    xShort: string
    yShort: string
    title: string
    line1: string
    line2: string
    boxX: number
    boxY: number
    boxW: number
    boxH: number
  } = null

  if (ratioHoverIdx.value !== null && groups[ratioHoverIdx.value]) {
    const g = groups[ratioHoverIdx.value]
    const cx = g.xCorun + g.barW / 2
    const cy = g.yCorun
    const boxW = 236
    const boxH = 54
    const boxX = cx + 14 + boxW > W - padR ? Math.max(padL + 4, cx - boxW - 14) : cx + 14
    const boxY = Math.min(padT + innerH - boxH - 4, Math.max(padT + 4, cy - boxH / 2))
    crosshair = {
      cx,
      cy,
      color: g.corunFill,
      xShort: g.subCode,
      yShort: `${g.ratio.toFixed(2)}×`,
      title: `X = ${g.fullName}`,
      line1: `Solo = ${g.soloValStr} (1.00×)  →  并发 = ${g.corunValStr}`,
      line2: `倍率 Y = ${g.ratio.toFixed(2)}×  |  Δ = ${g.deltaStr}`,
      boxX,
      boxY,
      boxW,
      boxH,
    }
  }

  return { W, H, padL, padR, padT, padB, innerW, innerH, niceMax, baseOneY: yOf(1.0), groups, yTicks, crosshair }
})

function onRatioSvgMove(ev: MouseEvent) {
  const svg = ev.currentTarget as SVGSVGElement
  const rect = svg.getBoundingClientRect()
  if (!rect.width || !rect.height || !ratioBarSvg.value.groups.length) return
  const vx = ((ev.clientX - rect.left) / rect.width) * ratioBarSvg.value.W
  const vy = ((ev.clientY - rect.top) / rect.height) * ratioBarSvg.value.H
  const rx = (vx - ratioBarSvg.value.padL) / ratioBarSvg.value.innerW
  if (rx < 0 || rx > 1 || vy < ratioBarSvg.value.padT - 8 || vy > ratioBarSvg.value.padT + ratioBarSvg.value.innerH + 16) {
    ratioHoverIdx.value = null
    ratioHoverYRatio.value = null
    return
  }
  const idx = Math.min(
    ratioBarSvg.value.groups.length - 1,
    Math.max(0, Math.floor(rx * ratioBarSvg.value.groups.length)),
  )
  ratioHoverIdx.value = idx
  ratioHoverYRatio.value = vy
}

// ============================================================================
// 2. 对数绝对计数值柱图 (Log10 Raw Integer Counts Grouped Bar Chart + Crosshair)
// ============================================================================
const logHoverIdx = ref<number | null>(null)

const logCountsSvg = computed(() => {
  const rows = activeTopo.value.raw_pmu_rows || []
  const W = 820
  const H = 296
  const padL = 62
  const padR = 28
  const padT = 26
  const padB = 48
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const allVals = rows.flatMap((r) => [Math.max(1, r.solo_count), Math.max(1, r.corun_count)])
  const minExp = Math.max(0, Math.floor(Math.log10(Math.min(...(allVals.length ? allVals : [100])))) - 1)
  const maxExp = Math.max(minExp + 2, Math.ceil(Math.log10(Math.max(...(allVals.length ? allVals : [1e8])) * 1.3)))
  const expSpan = Math.max(1, maxExp - minExp)

  const yOfCount = (c: number) => {
    const lg = Math.log10(Math.max(1, c))
    const norm = Math.min(1, Math.max(0, (lg - minExp) / expSpan))
    return padT + innerH - norm * innerH
  }

  const slotW = innerW / Math.max(1, rows.length)
  const barW = Math.min(30, Math.max(16, slotW * 0.26))

  const groups = rows.map((rw, idx) => {
    const cx = padL + idx * slotW + slotW / 2
    const xSolo = cx - barW - 2.5
    const xCorun = cx + 2.5
    const ySolo = yOfCount(rw.solo_count)
    const yCorun = yOfCount(rw.corun_count)
    const isHigh = rw.delta_pct > 20
    return {
      ...rw,
      idx,
      titleCn: shortEventCn(rw.event_key),
      cx,
      xSolo,
      xCorun,
      barW,
      ySolo,
      hSolo: Math.max(2, padT + innerH - ySolo),
      yCorun,
      hCorun: Math.max(2, padT + innerH - yCorun),
      soloShort: fmtCompactCount(rw.solo_count),
      corunShort: fmtCompactCount(rw.corun_count),
      corunFill: isHigh ? '#8c4638' : '#2b4c7e',
    }
  })

  const superscripts: Record<string, string> = {
    '0': '⁰',
    '1': '¹',
    '2': '²',
    '3': '³',
    '4': '⁴',
    '5': '⁵',
    '6': '⁶',
    '7': '⁷',
    '8': '⁸',
    '9': '⁹',
  }
  const yTicks: Array<{ y: number; label: string }> = []
  for (let e = minExp; e <= maxExp; e++) {
    const sup = String(e)
      .split('')
      .map((ch) => superscripts[ch] || ch)
      .join('')
    yTicks.push({
      y: padT + innerH - ((e - minExp) / expSpan) * innerH,
      label: `10${sup}`,
    })
  }

  let crosshair: null | {
    cx: number
    cy: number
    color: string
    yShort: string
    title: string
    line1: string
    line2: string
    boxX: number
    boxY: number
    boxW: number
    boxH: number
  } = null

  if (logHoverIdx.value !== null && groups[logHoverIdx.value]) {
    const g = groups[logHoverIdx.value]
    const cx = g.xCorun + g.barW / 2
    const cy = g.yCorun
    const boxW = 240
    const boxH = 54
    const boxX = cx + 14 + boxW > W - padR ? Math.max(padL + 4, cx - boxW - 14) : cx + 14
    const boxY = Math.min(padT + innerH - boxH - 4, Math.max(padT + 4, cy - boxH / 2))
    crosshair = {
      cx,
      cy,
      color: g.corunFill,
      yShort: g.corunShort,
      title: `X = ${g.label} (${g.event_key})`,
      line1: `单核 Solo Y = ${g.solo_count.toLocaleString()}`,
      line2: `多核并发 Y = ${g.corun_count.toLocaleString()} (${g.delta_pct >= 0 ? '+' : ''}${g.delta_pct}%)`,
      boxX,
      boxY,
      boxW,
      boxH,
    }
  }

  return { W, H, padL, padR, padT, padB, innerW, innerH, groups, yTicks, crosshair }
})

function onLogSvgMove(ev: MouseEvent) {
  const svg = ev.currentTarget as SVGSVGElement
  const rect = svg.getBoundingClientRect()
  if (!rect.width || !rect.height || !logCountsSvg.value.groups.length) return
  const vx = ((ev.clientX - rect.left) / rect.width) * logCountsSvg.value.W
  const vy = ((ev.clientY - rect.top) / rect.height) * logCountsSvg.value.H
  const rx = (vx - logCountsSvg.value.padL) / logCountsSvg.value.innerW
  if (rx < 0 || rx > 1 || vy < logCountsSvg.value.padT - 8 || vy > logCountsSvg.value.padT + logCountsSvg.value.innerH + 16) {
    logHoverIdx.value = null
    return
  }
  logHoverIdx.value = Math.min(
    logCountsSvg.value.groups.length - 1,
    Math.max(0, Math.floor(rx * logCountsSvg.value.groups.length)),
  )
}

// ============================================================================
// 3. 派生指标双轨条形图 (Derived Arithmetic Ratios Dual-Bar SVG + Crosshair)
// ============================================================================
const derivedHoverIdx = ref<number | null>(null)

const derivedBarsSvg = computed(() => {
  const rows = activeTopo.value.pmu_table || []
  const W = 900
  const rowH = 50
  const padL = 332
  const padR = 152
  const padT = 18
  const padB = 18
  const H = padT + padB + Math.max(1, rows.length) * rowH
  const innerW = W - padL - padR

  const splitTitle = (ev: string) => {
    const idx = ev.indexOf('(')
    if (idx > 0) {
      return {
        main: ev.slice(0, idx).trim(),
        formula: ev.slice(idx).trim(),
      }
    }
    return { main: ev, formula: '' }
  }

  const items = rows.map((r, idx) => {
    const y0 = padT + idx * rowH
    const maxV = Math.max(0.001, r.solo, r.corun) * 1.16
    const wSolo = Math.max(4, (r.solo / maxV) * innerW)
    const wCorun = Math.max(4, (r.corun / maxV) * innerW)
    const isHigh = r.delta_pct > 20
    const sp = splitTitle(r.event)
    return {
      ...r,
      idx,
      mainTitle: `${sp.main} · ${r.target_component}`,
      formulaSub: sp.formula || r.target_component,
      y0,
      cy: y0 + rowH / 2,
      wSolo,
      wCorun,
      corunFill: isHigh ? '#8c4638' : '#2b4c7e',
    }
  })

  const hovered = derivedHoverIdx.value !== null ? items[derivedHoverIdx.value] || null : null
  return { W, H, padL, padR, padT, padB, innerW, rowH, items, hovered }
})

function onDerivedSvgMove(ev: MouseEvent) {
  const svg = ev.currentTarget as SVGSVGElement
  const rect = svg.getBoundingClientRect()
  if (!rect.width || !rect.height || !derivedBarsSvg.value.items.length) return
  const vy = ((ev.clientY - rect.top) / rect.height) * derivedBarsSvg.value.H
  const ry = vy - derivedBarsSvg.value.padT
  if (ry < 0 || ry > derivedBarsSvg.value.items.length * derivedBarsSvg.value.rowH) {
    derivedHoverIdx.value = null
    return
  }
  derivedHoverIdx.value = Math.min(
    derivedBarsSvg.value.items.length - 1,
    Math.max(0, Math.floor(ry / derivedBarsSvg.value.rowH)),
  )
}

// ============================================================================
// 4. 多维计数雷达包络图 (6-Axis Normalized PMU Counter Polygon Radar)
// ============================================================================
const radarHoverIdx = ref<number | null>(null)

const radarSvg = computed(() => {
  const W = 680
  const H = 300
  const cx = 248
  const cy = 152
  const R = 108

  const items = ratioItems.value
  const n = Math.max(3, items.length)
  const maxRatio = Math.max(1.6, ...items.map((it) => it.ratio * 1.12))
  const scaleMax = maxRatio <= 2.0 ? 2.0 : Math.ceil(maxRatio * 2) / 2

  const angleOf = (i: number) => -Math.PI / 2 + (i * 2 * Math.PI) / n
  const ptAt = (i: number, ratioVal: number) => {
    const rNorm = Math.min(1, Math.max(0.04, ratioVal / scaleMax)) * R
    const ang = angleOf(i)
    return {
      x: cx + Math.cos(ang) * rNorm,
      y: cy + Math.sin(ang) * rNorm,
    }
  }

  const rings = [0.5, 1.0, 1.5, scaleMax]
    .filter((v, i, arr) => v <= scaleMax && arr.indexOf(v) === i)
    .map((rv) => {
      const pts = Array.from({ length: n }, (_, i) => {
        const p = ptAt(i, rv)
        return `${p.x.toFixed(1)},${p.y.toFixed(1)}`
      }).join(' ')
      return { rv, label: `${rv.toFixed(1)}×`, pts, isSoloBase: Math.abs(rv - 1.0) < 1e-6, labelY: cy - (rv / scaleMax) * R }
    })

  const soloPoly = items
    .map((_, i) => {
      const p = ptAt(i, 1.0)
      return `${p.x.toFixed(1)},${p.y.toFixed(1)}`
    })
    .join(' ')

  const corunPoly = items
    .map((it, i) => {
      const p = ptAt(i, it.ratio)
      return `${p.x.toFixed(1)},${p.y.toFixed(1)}`
    })
    .join(' ')

  const axes = items.map((it, i) => {
    const ang = angleOf(i)
    const outer = { x: cx + Math.cos(ang) * R, y: cy + Math.sin(ang) * R }
    const lblPt = { x: cx + Math.cos(ang) * (R + 22), y: cy + Math.sin(ang) * (R + 18) }
    const soloPt = ptAt(i, 1.0)
    const corunPt = ptAt(i, it.ratio)
    const anchor = Math.abs(Math.cos(ang)) < 0.22 ? 'middle' : Math.cos(ang) > 0 ? 'start' : 'end'
    return {
      ...it,
      i,
      outer,
      lblPt,
      soloPt,
      corunPt,
      anchor,
      isHigh: it.deltaPct > 20,
    }
  })

  const activeAxis = radarHoverIdx.value !== null ? axes[radarHoverIdx.value] || axes[0] : axes[0]
  return { W, H, cx, cy, R, scaleMax, rings, soloPoly, corunPoly, axes, activeAxis }
})

// ============================================================================
// SVG 导出 & CSV 复制
// ============================================================================
const mainChartWrapRef = ref<HTMLElement | null>(null)

function exportActiveSvg() {
  const wrap = mainChartWrapRef.value
  const svgEl = wrap?.querySelector('svg')
  if (!svgEl) return
  const clone = svgEl.cloneNode(true) as SVGSVGElement
  clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg')
  const xml = '<?xml version="1.0" encoding="UTF-8"?>\n' + clone.outerHTML
  const blob = new Blob([xml], { type: 'image/svg+xml;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `pmu_counters_${activeMode.value}.svg`
  a.click()
  URL.revokeObjectURL(url)
}

async function copyCsvTable() {
  let lines: string[] = []
  if (tableScope.value === 'raw' && hasRawCounts.value) {
    lines.push('event_key,label,solo_count,corun_count,delta_count,delta_pct')
    for (const r of activeTopo.value.raw_pmu_rows || []) {
      lines.push(`${r.event_key},${r.label},${r.solo_count},${r.corun_count},${r.delta_count},${r.delta_pct}%`)
    }
  } else {
    lines.push('metric,meaning,solo,corun,delta_pct')
    for (const r of activeTopo.value.pmu_table || []) {
      lines.push(`"${r.event}","${r.target_component}",${r.solo},${r.corun},${r.delta_pct}%`)
    }
  }
  try {
    await navigator.clipboard.writeText(lines.join('\n'))
    copyMsg.value = '已复制 CSV'
    setTimeout(() => (copyMsg.value = ''), 2000)
  } catch {
    copyMsg.value = '复制失败'
  }
}
</script>

<template>
  <div class="pmu-charts-panel" :class="{ compact }">
    <!-- 一级图表切换栏（严格单图默认聚焦，支持 ⊕ 固定多视图对照） -->
    <div class="pcp-toolbar">
      <div class="pcp-tabs">
        <span class="pcp-prefix">图表切换：</span>
        <div
          v-for="cm in CHART_MODES"
          :key="cm.key"
          class="pcp-chip"
          :class="{ active: activeMode === cm.key, pinned: isPinned(cm.key), disabled: cm.disabled }"
        >
          <button
            type="button"
            class="pcp-main-btn"
            :class="{ active: activeMode === cm.key }"
            :disabled="cm.disabled"
            :title="cm.disabled ? '当前记录无 perf 原始事件整数值，勾选 PMU 实测后可用' : cm.tip"
            @click="!cm.disabled && (activeMode = cm.key)"
          >
            {{ cm.label }}
          </button>
          <button
            v-if="!cm.disabled"
            type="button"
            class="pcp-pin-btn"
            :class="{ on: isPinned(cm.key) }"
            :title="isPinned(cm.key) ? `取消固定「${cm.label}」` : `固定「${cm.label}」到下方并排对照`"
            @click.stop="togglePin(cm.key)"
          >
            {{ isPinned(cm.key) ? '📌' : '⊕' }}
          </button>
        </div>
        <button
          v-if="pinnedModes.length > 0"
          type="button"
          class="pcp-tool-btn"
          @click="pinnedModes = []"
        >
          清空固定 ({{ pinnedModes.length }})
        </button>
      </div>

      <div class="pcp-right">
        <select
          v-if="runsHistory && runsHistory.length > 1"
          v-model.number="selectedRunId"
          class="pcp-run-select"
          title="切换不同的 PMU 实板采样记录"
        >
          <option v-for="rh in runsHistory" :key="rh.run_id" :value="rh.run_id">
            #{{ rh.run_id }} {{ rh.run_name }} ({{ rh.slowdown_ratio.toFixed(2) }}×)
          </option>
        </select>

        <span
          class="pcp-src-badge"
          :class="hasMeasuredPmu ? 'ok' : 'warn'"
          :title="activeTopo.pmu_mode_label"
        >
          {{
            hasMeasuredPmu
              ? '✓ 实板 perf 硬件计数'
              : '未开启 perf 采集（无实测计数）'
          }}
        </span>

        <button
          v-if="hasMeasuredPmu && activeMode !== 'table'"
          type="button"
          class="pcp-tool-btn"
          title="导出当前 PMU 性能计数矢量 SVG 图表"
          @click="exportActiveSvg"
        >
          导出 SVG
        </button>
      </div>
    </div>

    <div
      v-if="!hasMeasuredPmu"
      class="pcp-stage-box"
      style="padding: 18px 16px; text-align: center; color: #475569; font-size: 12.5px; background: #f8fafc; border: 1px dashed #cbd5e1"
    >
      <strong style="color: #0f172a; display: block; margin-bottom: 4px">
        当前所选运行未开启 Linux perf 硬件计数器采集（无实测 PMU 数据）
      </strong>
      <span>
        平台不展示未实测的估算计数值或虚构通道占用率。如需查看真实硬件事件（cycles / instructions / cache-misses / bus-cycles / dTLB-load-misses），请在「多核干扰实验台」右下角勾选 <b>☑ PMU</b> 执行实测。
      </span>
    </div>

    <!-- 主视图 + 用户按需固定的对照视图栈 -->
    <div
      v-else
      v-for="viewKey in [activeMode, ...visiblePinnedModes]"
      :key="'pmu-v-' + viewKey"
      :ref="(el) => { if (viewKey === activeMode) mainChartWrapRef = el as HTMLElement }"
      class="pcp-stage-box"
      :class="{ 'is-pinned': viewKey !== activeMode }"
    >
      <div v-if="viewKey !== activeMode" class="pcp-pin-head">
        <strong>📌 {{ modeLabelOf(viewKey) }}</strong>
        <div class="pcp-pin-acts">
          <button type="button" class="pcp-tool-btn" @click="activeMode = viewKey">设为主图</button>
          <button type="button" class="pcp-tool-btn" @click="togglePin(viewKey)">✕ 取消固定</button>
        </div>
      </div>

      <!-- ==================== 图表 1：归一化倍率柱图 (Co-Run / Solo) ==================== -->
      <div v-if="viewKey === 'ratio_bar'">
        <div class="pcp-subbar">
          <div class="pcp-scope-group">
            <span class="pcp-sub-lbl">计数对象：</span>
            <button
              v-if="hasRawCounts"
              type="button"
              :class="{ active: ratioScope === 'raw' }"
              @click="ratioScope = 'raw'"
            >
              perf 原始事件 ({{ activeTopo.raw_pmu_rows?.length || 0 }})
            </button>
            <button
              type="button"
              :class="{ active: ratioScope === 'derived' }"
              @click="ratioScope = 'derived'"
            >
              算术派生比例 ({{ activeTopo.pmu_table.length }})
            </button>
          </div>

          <div class="pcp-legend">
            <span><i class="lg-box solo"></i>单核 Solo 基准 (1.00×)</span>
            <span><i class="lg-box corun"></i>多核并发倍率</span>
            <span><i class="lg-box high"></i>增幅 &gt; 20%</span>
            <label class="pcp-chk"><input v-model="showValueLabels" type="checkbox" /> 数值标签</label>
          </div>
        </div>

        <svg
          :viewBox="`0 0 ${ratioBarSvg.W} ${ratioBarSvg.H}`"
          class="pcp-svg"
          @mousemove="onRatioSvgMove"
          @mouseleave="ratioHoverIdx = null"
        >
          <rect
            :x="ratioBarSvg.padL"
            :y="ratioBarSvg.padT"
            :width="ratioBarSvg.innerW"
            :height="ratioBarSvg.innerH"
            fill="#f9fbfd"
            stroke="#cfd8e3"
          />
          <g v-for="(yt, yi) in ratioBarSvg.yTicks" :key="'ry-' + yi">
            <line
              :x1="ratioBarSvg.padL"
              :y1="yt.y"
              :x2="ratioBarSvg.W - ratioBarSvg.padR"
              :y2="yt.y"
              stroke="#e5ebf2"
            />
            <text
              :x="ratioBarSvg.padL - 7"
              :y="yt.y + 3.5"
              text-anchor="end"
              font-size="9.6"
              fill="#526071"
              font-family="Consolas, monospace"
            >
              {{ yt.label }}
            </text>
          </g>

          <!-- Solo = 1.00× 基准参考虚线 -->
          <line
            :x1="ratioBarSvg.padL"
            :y1="ratioBarSvg.baseOneY"
            :x2="ratioBarSvg.W - ratioBarSvg.padR"
            :y2="ratioBarSvg.baseOneY"
            stroke="#3d6b66"
            stroke-width="1.35"
            stroke-dasharray="5 3"
          />

          <g v-for="g in ratioBarSvg.groups" :key="g.id">
            <!-- 悬停高亮背景列 -->
            <rect
              v-if="ratioHoverIdx === g.idx"
              :x="g.cx - (ratioBarSvg.innerW / ratioBarSvg.groups.length) * 0.44"
              :y="ratioBarSvg.padT + 1"
              :width="(ratioBarSvg.innerW / ratioBarSvg.groups.length) * 0.88"
              :height="ratioBarSvg.innerH - 2"
              fill="rgba(43, 76, 126, 0.05)"
            />
            <!-- Solo 1.00x 柱 -->
            <rect
              :x="g.xSolo"
              :y="g.ySolo"
              :width="g.barW"
              :height="g.hSolo"
              fill="rgba(61, 107, 102, 0.78)"
              stroke="#3d6b66"
              stroke-width="0.9"
              rx="1.5"
            />
            <!-- Co-Run 倍率柱 -->
            <rect
              :x="g.xCorun"
              :y="g.yCorun"
              :width="g.barW"
              :height="g.hCorun"
              :fill="g.corunFill"
              :stroke="g.corunStroke"
              stroke-width="0.9"
              rx="1.5"
            />
            <text
              v-if="showValueLabels"
              :x="g.xCorun + g.barW / 2"
              :y="Math.max(ratioBarSvg.padT + 10, g.yCorun - 5)"
              text-anchor="middle"
              font-size="9.2"
              font-weight="700"
              :fill="g.corunFill"
              font-family="Consolas, monospace"
            >
              {{ g.ratio.toFixed(2) }}× ({{ g.deltaPct >= 0 ? '+' : '' }}{{ g.deltaPct }}%)
            </text>
            <!-- 双行 X 轴标签 -->
            <text
              :x="g.cx"
              :y="ratioBarSvg.padT + ratioBarSvg.innerH + 16"
              text-anchor="middle"
              font-size="10.2"
              font-weight="700"
              fill="#1e293b"
              font-family="'Microsoft YaHei', sans-serif"
            >
              {{ g.titleCn }}
            </text>
            <text
              :x="g.cx"
              :y="ratioBarSvg.padT + ratioBarSvg.innerH + 30"
              text-anchor="middle"
              font-size="8.9"
              fill="#64748b"
              font-family="Consolas, monospace"
            >
              {{ g.subCode }}
            </text>
          </g>

          <!-- 二维十字准星 (X, Y) 与坐标浮窗 -->
          <g v-if="ratioBarSvg.crosshair" style="pointer-events: none">
            <line
              :x1="ratioBarSvg.crosshair.cx"
              :y1="ratioBarSvg.padT"
              :x2="ratioBarSvg.crosshair.cx"
              :y2="ratioBarSvg.padT + ratioBarSvg.innerH"
              stroke="#334155"
              stroke-width="1.1"
              stroke-dasharray="3 2"
            />
            <line
              :x1="ratioBarSvg.padL"
              :y1="ratioBarSvg.crosshair.cy"
              :x2="ratioBarSvg.W - ratioBarSvg.padR"
              :y2="ratioBarSvg.crosshair.cy"
              :stroke="ratioBarSvg.crosshair.color"
              stroke-width="1.1"
              stroke-dasharray="3 2"
            />
            <circle
              :cx="ratioBarSvg.crosshair.cx"
              :cy="ratioBarSvg.crosshair.cy"
              r="3.8"
              :fill="ratioBarSvg.crosshair.color"
              stroke="#ffffff"
              stroke-width="1.2"
            />
            <rect
              x="3"
              :y="Math.max(ratioBarSvg.padT, ratioBarSvg.crosshair.cy - 7)"
              :width="ratioBarSvg.padL - 6"
              height="15"
              rx="2"
              :fill="ratioBarSvg.crosshair.color"
            />
            <text
              :x="3 + (ratioBarSvg.padL - 6) / 2"
              :y="Math.max(ratioBarSvg.padT, ratioBarSvg.crosshair.cy - 7) + 10.5"
              text-anchor="middle"
              font-size="8.6"
              font-weight="700"
              fill="#ffffff"
              font-family="Consolas, monospace"
            >
              {{ ratioBarSvg.crosshair.yShort }}
            </text>
            <rect
              :x="ratioBarSvg.crosshair.boxX"
              :y="ratioBarSvg.crosshair.boxY"
              :width="ratioBarSvg.crosshair.boxW"
              :height="ratioBarSvg.crosshair.boxH"
              rx="2.5"
              fill="rgba(255,255,255,0.97)"
              stroke="#334155"
              stroke-width="1"
            />
            <text
              :x="ratioBarSvg.crosshair.boxX + 8"
              :y="ratioBarSvg.crosshair.boxY + 14.5"
              font-size="9.3"
              font-weight="700"
              fill="#0f172a"
              font-family="Consolas, 'Microsoft YaHei', monospace"
            >
              {{ ratioBarSvg.crosshair.title }}
            </text>
            <text
              :x="ratioBarSvg.crosshair.boxX + 8"
              :y="ratioBarSvg.crosshair.boxY + 30"
              font-size="8.8"
              fill="#334155"
              font-family="Consolas, 'Microsoft YaHei', monospace"
            >
              {{ ratioBarSvg.crosshair.line1 }}
            </text>
            <text
              :x="ratioBarSvg.crosshair.boxX + 8"
              :y="ratioBarSvg.crosshair.boxY + 44.5"
              font-size="9"
              font-weight="700"
              :fill="ratioBarSvg.crosshair.color"
              font-family="Consolas, 'Microsoft YaHei', monospace"
            >
              {{ ratioBarSvg.crosshair.line2 }}
            </text>
          </g>
        </svg>
      </div>

      <!-- ==================== 图表 2：对数绝对计数值柱图 (Log10 原值) ==================== -->
      <div v-else-if="viewKey === 'log_counts'">
        <div class="pcp-subbar">
          <span class="pcp-sub-note">
            纵轴为 Log₁₀ 对数计数值标尺（将 10⁴ 级未命中与 10⁸ 级周期/指令置于同张坐标系内如实对照整数计数值）
          </span>
          <div class="pcp-legend">
            <span><i class="lg-box solo"></i>单核 Solo 计数值</span>
            <span><i class="lg-box corun"></i>多核并发计数值</span>
            <label class="pcp-chk"><input v-model="showValueLabels" type="checkbox" /> 简写读数</label>
          </div>
        </div>

        <svg
          :viewBox="`0 0 ${logCountsSvg.W} ${logCountsSvg.H}`"
          class="pcp-svg"
          @mousemove="onLogSvgMove"
          @mouseleave="logHoverIdx = null"
        >
          <rect
            :x="logCountsSvg.padL"
            :y="logCountsSvg.padT"
            :width="logCountsSvg.innerW"
            :height="logCountsSvg.innerH"
            fill="#f9fbfd"
            stroke="#cfd8e3"
          />
          <g v-for="(yt, yi) in logCountsSvg.yTicks" :key="'ly-' + yi">
            <line
              :x1="logCountsSvg.padL"
              :y1="yt.y"
              :x2="logCountsSvg.W - logCountsSvg.padR"
              :y2="yt.y"
              stroke="#e5ebf2"
            />
            <text
              :x="logCountsSvg.padL - 8"
              :y="yt.y + 3.5"
              text-anchor="end"
              font-size="10"
              fill="#526071"
              font-family="Consolas, monospace"
            >
              {{ yt.label }}
            </text>
          </g>

          <g v-for="g in logCountsSvg.groups" :key="g.event_key">
            <rect
              v-if="logHoverIdx === g.idx"
              :x="g.cx - (logCountsSvg.innerW / logCountsSvg.groups.length) * 0.44"
              :y="logCountsSvg.padT + 1"
              :width="(logCountsSvg.innerW / logCountsSvg.groups.length) * 0.88"
              :height="logCountsSvg.innerH - 2"
              fill="rgba(43, 76, 126, 0.05)"
            />
            <rect
              :x="g.xSolo"
              :y="g.ySolo"
              :width="g.barW"
              :height="g.hSolo"
              fill="rgba(61, 107, 102, 0.78)"
              stroke="#3d6b66"
              stroke-width="0.9"
              rx="1.5"
            />
            <rect
              :x="g.xCorun"
              :y="g.yCorun"
              :width="g.barW"
              :height="g.hCorun"
              :fill="g.corunFill"
              stroke="#1e3a5f"
              stroke-width="0.9"
              rx="1.5"
            />
            <template v-if="showValueLabels">
              <text
                :x="g.xSolo + g.barW / 2"
                :y="Math.max(logCountsSvg.padT + 10, g.ySolo - 4)"
                text-anchor="middle"
                font-size="8.4"
                fill="#2d5450"
                font-family="Consolas, monospace"
              >
                {{ g.soloShort }}
              </text>
              <text
                :x="g.xCorun + g.barW / 2"
                :y="Math.max(logCountsSvg.padT + 10, g.yCorun - 4)"
                text-anchor="middle"
                font-size="8.6"
                font-weight="700"
                :fill="g.corunFill"
                font-family="Consolas, monospace"
              >
                {{ g.corunShort }}
              </text>
            </template>
            <text
              :x="g.cx"
              :y="logCountsSvg.padT + logCountsSvg.innerH + 16"
              text-anchor="middle"
              font-size="10.2"
              font-weight="700"
              fill="#1e293b"
              font-family="'Microsoft YaHei', sans-serif"
            >
              {{ g.titleCn }}
            </text>
            <text
              :x="g.cx"
              :y="logCountsSvg.padT + logCountsSvg.innerH + 30"
              text-anchor="middle"
              font-size="8.9"
              fill="#64748b"
              font-family="Consolas, monospace"
            >
              {{ g.event_key }}
            </text>
          </g>

          <g v-if="logCountsSvg.crosshair" style="pointer-events: none">
            <line
              :x1="logCountsSvg.crosshair.cx"
              :y1="logCountsSvg.padT"
              :x2="logCountsSvg.crosshair.cx"
              :y2="logCountsSvg.padT + logCountsSvg.innerH"
              stroke="#334155"
              stroke-width="1.1"
              stroke-dasharray="3 2"
            />
            <line
              :x1="logCountsSvg.padL"
              :y1="logCountsSvg.crosshair.cy"
              :x2="logCountsSvg.W - logCountsSvg.padR"
              :y2="logCountsSvg.crosshair.cy"
              :stroke="logCountsSvg.crosshair.color"
              stroke-width="1.1"
              stroke-dasharray="3 2"
            />
            <circle
              :cx="logCountsSvg.crosshair.cx"
              :cy="logCountsSvg.crosshair.cy"
              r="3.8"
              :fill="logCountsSvg.crosshair.color"
              stroke="#ffffff"
              stroke-width="1.2"
            />
            <rect
              :x="logCountsSvg.crosshair.boxX"
              :y="logCountsSvg.crosshair.boxY"
              :width="logCountsSvg.crosshair.boxW"
              :height="logCountsSvg.crosshair.boxH"
              rx="2.5"
              fill="rgba(255,255,255,0.97)"
              stroke="#334155"
              stroke-width="1"
            />
            <text
              :x="logCountsSvg.crosshair.boxX + 8"
              :y="logCountsSvg.crosshair.boxY + 14.5"
              font-size="9.2"
              font-weight="700"
              fill="#0f172a"
              font-family="Consolas, 'Microsoft YaHei', monospace"
            >
              {{ logCountsSvg.crosshair.title }}
            </text>
            <text
              :x="logCountsSvg.crosshair.boxX + 8"
              :y="logCountsSvg.crosshair.boxY + 30"
              font-size="8.8"
              fill="#2d5450"
              font-family="Consolas, 'Microsoft YaHei', monospace"
            >
              {{ logCountsSvg.crosshair.line1 }}
            </text>
            <text
              :x="logCountsSvg.crosshair.boxX + 8"
              :y="logCountsSvg.crosshair.boxY + 44.5"
              font-size="9"
              font-weight="700"
              :fill="logCountsSvg.crosshair.color"
              font-family="Consolas, 'Microsoft YaHei', monospace"
            >
              {{ logCountsSvg.crosshair.line2 }}
            </text>
          </g>
        </svg>
      </div>

      <!-- ==================== 图表 3：派生指标双轨条形图 ==================== -->
      <div v-else-if="viewKey === 'derived_bars'">
        <div class="pcp-subbar">
          <span class="pcp-sub-note">
            由硬件事件计数值直接相除得到的 5 项通用算术比例（各行独立归一化横轴长度以清晰对比单核与并发双轨）
          </span>
          <div class="pcp-legend">
            <span><i class="lg-box solo"></i>上轨：单核 Solo</span>
            <span><i class="lg-box corun"></i>下轨：多核并发</span>
          </div>
        </div>

        <svg
          :viewBox="`0 0 ${derivedBarsSvg.W} ${derivedBarsSvg.H}`"
          class="pcp-svg"
          @mousemove="onDerivedSvgMove"
          @mouseleave="derivedHoverIdx = null"
        >
          <g v-for="it in derivedBarsSvg.items" :key="it.event">
            <rect
              x="6"
              :y="it.y0 + 2"
              :width="derivedBarsSvg.W - 12"
              :height="derivedBarsSvg.rowH - 4"
              :fill="derivedHoverIdx === it.idx ? '#eef3f9' : '#fbfdff'"
              stroke="#e5ebf2"
              rx="2"
            />
            <text
              :x="derivedBarsSvg.padL - 14"
              :y="it.y0 + 20"
              text-anchor="end"
              font-size="10.4"
              font-weight="700"
              fill="#1e293b"
              font-family="Consolas, 'Microsoft YaHei', sans-serif"
            >
              {{ it.mainTitle }}
            </text>
            <text
              :x="derivedBarsSvg.padL - 14"
              :y="it.y0 + 36"
              text-anchor="end"
              font-size="8.6"
              fill="#64748b"
              font-family="Consolas, 'Microsoft YaHei', sans-serif"
            >
              {{ it.formulaSub }}
            </text>

            <!-- Solo 轨道 -->
            <rect
              :x="derivedBarsSvg.padL"
              :y="it.y0 + 10"
              :width="it.wSolo"
              height="11"
              fill="rgba(61, 107, 102, 0.8)"
              rx="1.5"
            />
            <text
              :x="derivedBarsSvg.padL + it.wSolo + 6"
              :y="it.y0 + 19"
              font-size="9.2"
              fill="#2d5450"
              font-family="Consolas, monospace"
            >
              Solo {{ it.solo }}
            </text>

            <!-- Co-Run 轨道 -->
            <rect
              :x="derivedBarsSvg.padL"
              :y="it.y0 + 26"
              :width="it.wCorun"
              height="11"
              :fill="it.corunFill"
              rx="1.5"
            />
            <text
              :x="derivedBarsSvg.padL + it.wCorun + 6"
              :y="it.y0 + 35"
              font-size="9.4"
              font-weight="700"
              :fill="it.corunFill"
              font-family="Consolas, monospace"
            >
              并发 {{ it.corun }} ({{ it.delta_pct >= 0 ? '+' : '' }}{{ it.delta_pct }}%)
            </text>
          </g>
        </svg>
      </div>

      <!-- ==================== 图表 4：多维计数雷达包络图 ==================== -->
      <div v-else-if="viewKey === 'radar'">
        <div class="pcp-subbar">
          <div class="pcp-scope-group">
            <span class="pcp-sub-lbl">雷达轴维度：</span>
            <button
              v-if="hasRawCounts"
              type="button"
              :class="{ active: ratioScope === 'raw' }"
              @click="ratioScope = 'raw'"
            >
              6 项 perf 原始计数
            </button>
            <button
              type="button"
              :class="{ active: ratioScope === 'derived' }"
              @click="ratioScope = 'derived'"
            >
              5 项算术派生比例
            </button>
          </div>
          <div class="pcp-legend">
            <span><i class="lg-box solo"></i>虚线正多边形：单核 Solo (1.00×)</span>
            <span><i class="lg-box corun"></i>实线包络：多核并发倍率</span>
          </div>
        </div>

        <svg :viewBox="`0 0 ${radarSvg.W} ${radarSvg.H}`" class="pcp-svg">
          <!-- 同心倍率环 -->
          <g v-for="rg in radarSvg.rings" :key="'rg-' + rg.rv">
            <polygon
              :points="rg.pts"
              fill="none"
              :stroke="rg.isSoloBase ? '#3d6b66' : '#dce4ee'"
              :stroke-width="rg.isSoloBase ? 1.4 : 1"
              :stroke-dasharray="rg.isSoloBase ? '4 3' : undefined"
            />
            <text
              :x="radarSvg.cx + 4"
              :y="rg.labelY - 2"
              font-size="8.6"
              :fill="rg.isSoloBase ? '#2d5450' : '#64748b'"
              font-family="Consolas, monospace"
            >
              {{ rg.label }}
            </text>
          </g>

          <!-- 辐射轴线 -->
          <g v-for="ax in radarSvg.axes" :key="'ax-' + ax.id">
            <line
              :x1="radarSvg.cx"
              :y1="radarSvg.cy"
              :x2="ax.outer.x"
              :y2="ax.outer.y"
              stroke="#d5dee9"
              stroke-width="1"
            />
            <text
              :x="ax.lblPt.x"
              :y="ax.lblPt.y"
              :text-anchor="ax.anchor"
              font-size="9.8"
              font-weight="700"
              fill="#1e293b"
              font-family="'Microsoft YaHei', Consolas, sans-serif"
            >
              {{ ax.titleCn }} ({{ ax.ratio.toFixed(2) }}×)
            </text>
          </g>

          <!-- Solo 1.00× 多边形 & Co-Run 扩张包络 -->
          <polygon
            :points="radarSvg.soloPoly"
            fill="rgba(61, 107, 102, 0.10)"
            stroke="#3d6b66"
            stroke-width="1.6"
            stroke-dasharray="4 3"
          />
          <polygon
            :points="radarSvg.corunPoly"
            fill="rgba(43, 76, 126, 0.20)"
            stroke="#2b4c7e"
            stroke-width="2.1"
          />

          <!-- 顶点交互热区 -->
          <g
            v-for="ax in radarSvg.axes"
            :key="'pt-' + ax.id"
            style="cursor: pointer"
            @mouseenter="radarHoverIdx = ax.i"
          >
            <circle :cx="ax.soloPt.x" :cy="ax.soloPt.y" r="3" fill="#3d6b66" />
            <circle
              :cx="ax.corunPt.x"
              :cy="ax.corunPt.y"
              :r="radarHoverIdx === ax.i ? 5.5 : 4.2"
              :fill="ax.isHigh ? '#8c4638' : '#2b4c7e'"
              stroke="#ffffff"
              stroke-width="1.2"
            />
          </g>

          <!-- 右侧固定坐标读数面板 -->
          <g v-if="radarSvg.activeAxis">
            <rect
              x="448"
              y="34"
              width="216"
              height="226"
              rx="3"
              fill="#f8fafc"
              stroke="#cfd8e3"
            />
            <text
              x="460"
              y="56"
              font-size="10.5"
              font-weight="700"
              fill="#0f172a"
              font-family="'Microsoft YaHei', sans-serif"
            >
              当前聚焦轴：{{ radarSvg.activeAxis.titleCn }}
            </text>
            <text x="460" y="73" font-size="9" fill="#64748b" font-family="Consolas, monospace">
              {{ radarSvg.activeAxis.subCode }}
            </text>
            <text x="460" y="96" font-size="9.2" fill="#2d5450" font-family="Consolas, 'Microsoft YaHei', monospace">
              单核 Solo: {{ radarSvg.activeAxis.soloValStr }}
            </text>
            <text x="460" y="114" font-size="9.4" font-weight="700" fill="#2b4c7e" font-family="Consolas, 'Microsoft YaHei', monospace">
              多核并发: {{ radarSvg.activeAxis.corunValStr }}
            </text>
            <text x="460" y="132" font-size="9.4" font-weight="700" :fill="radarSvg.activeAxis.isHigh ? '#8c4638' : '#1e293b'" font-family="Consolas, 'Microsoft YaHei', monospace">
              并发倍率: {{ radarSvg.activeAxis.ratio.toFixed(2) }}× ({{ radarSvg.activeAxis.deltaPct >= 0 ? '+' : '' }}{{ radarSvg.activeAxis.deltaPct }}%)
            </text>
            <line x1="460" y1="146" x2="652" y2="146" stroke="#e2e8f0" />
            <text x="460" y="164" font-size="8.8" font-weight="700" fill="#475569" font-family="'Microsoft YaHei', sans-serif">
              各轴倍率速览（悬停顶点切换）：
            </text>
            <g v-for="(ax, ai) in radarSvg.axes" :key="'rl-' + ax.id">
              <text
                x="460"
                :y="181 + ai * 13.5"
                font-size="8.5"
                :font-weight="radarSvg.activeAxis.i === ai ? '700' : '400'"
                :fill="ax.isHigh ? '#8c4638' : '#334155'"
                font-family="Consolas, 'Microsoft YaHei', monospace"
              >
                {{ ax.titleCn }}: {{ ax.ratio.toFixed(2) }}× ({{ ax.deltaPct >= 0 ? '+' : '' }}{{ ax.deltaPct }}%)
              </text>
            </g>
          </g>
        </svg>
      </div>

      <!-- ==================== 视图 5：数据明细三线表 ==================== -->
      <div v-else>
        <div class="pcp-subbar">
          <div class="pcp-scope-group">
            <span class="pcp-sub-lbl">表格内容：</span>
            <button
              v-if="hasRawCounts"
              type="button"
              :class="{ active: tableScope === 'raw' }"
              @click="tableScope = 'raw'"
            >
              perf 原始事件计数值 ({{ activeTopo.raw_pmu_rows?.length || 0 }})
            </button>
            <button
              type="button"
              :class="{ active: tableScope === 'derived' }"
              @click="tableScope = 'derived'"
            >
              算术派生比例 ({{ activeTopo.pmu_table.length }})
            </button>
          </div>
          <div style="display: flex; align-items: center; gap: 8px">
            <span v-if="copyMsg" class="pcp-copy-ok">{{ copyMsg }}</span>
            <button type="button" class="pcp-tool-btn" @click="copyCsvTable">复制 CSV</button>
          </div>
        </div>

        <table v-if="tableScope === 'raw' && hasRawCounts" class="pcp-table">
          <thead>
            <tr>
              <th>perf 事件标识符</th>
              <th>计数器说明</th>
              <th class="num">单核 Solo 计数值</th>
              <th class="num">多核并发计数值</th>
              <th class="num">差值 (ΔCount)</th>
              <th class="num">相对增减 (Δ%)</th>
              <th style="width: 150px">Solo vs 并发比例条</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="rw in activeTopo.raw_pmu_rows" :key="rw.event_key">
              <td><code>{{ rw.event_key }}</code></td>
              <td><strong>{{ rw.label }}</strong></td>
              <td class="num">{{ rw.solo_count.toLocaleString() }}</td>
              <td class="num"><strong>{{ rw.corun_count.toLocaleString() }}</strong></td>
              <td class="num">{{ rw.delta_count >= 0 ? '+' : '' }}{{ rw.delta_count.toLocaleString() }}</td>
              <td class="num">
                <strong :style="{ color: rw.delta_pct > 20 ? '#8c4638' : '#1e293b' }">
                  {{ rw.delta_pct >= 0 ? '+' : '' }}{{ rw.delta_pct }}%
                </strong>
              </td>
              <td>
                <div class="pcp-dual-mini">
                  <div
                    class="pdm solo"
                    :style="{
                      width: `${Math.max(3, Math.round((rw.solo_count / Math.max(1, rw.solo_count, rw.corun_count)) * 100))}%`,
                    }"
                  ></div>
                  <div
                    class="pdm corun"
                    :style="{
                      width: `${Math.max(3, Math.round((rw.corun_count / Math.max(1, rw.solo_count, rw.corun_count)) * 100))}%`,
                    }"
                  ></div>
                </div>
              </td>
            </tr>
          </tbody>
        </table>

        <table v-else class="pcp-table">
          <thead>
            <tr>
              <th>派生计数指标与计算公式</th>
              <th>统计含义</th>
              <th class="num">单核 Solo</th>
              <th class="num">多核并发</th>
              <th class="num">相对变化 (Δ%)</th>
              <th style="width: 150px">Solo vs 并发比例条</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in activeTopo.pmu_table" :key="row.event">
              <td><strong>{{ row.event }}</strong></td>
              <td>{{ row.target_component }}</td>
              <td class="num">{{ row.solo }}</td>
              <td class="num"><strong>{{ row.corun }}</strong></td>
              <td class="num">
                <strong :style="{ color: row.delta_pct > 20 ? '#8c4638' : '#1e293b' }">
                  {{ row.delta_pct >= 0 ? '+' : '' }}{{ row.delta_pct }}%
                </strong>
              </td>
              <td>
                <div class="pcp-dual-mini">
                  <div
                    class="pdm solo"
                    :style="{
                      width: `${Math.max(3, Math.round((row.solo / Math.max(0.001, row.solo, row.corun)) * 100))}%`,
                    }"
                  ></div>
                  <div
                    class="pdm corun"
                    :style="{
                      width: `${Math.max(3, Math.round((row.corun / Math.max(0.001, row.solo, row.corun)) * 100))}%`,
                    }"
                  ></div>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.pmu-charts-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.pcp-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-bottom: 8px;
  border-bottom: 1px solid #e2e8f0;
}

.pcp-tabs {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
}

.pcp-prefix {
  font-size: 11.5px;
  font-weight: 700;
  color: #475569;
  margin-right: 2px;
}

.pcp-chip {
  display: inline-flex;
  align-items: stretch;
  border: 1px solid #cbd5e1;
  border-radius: 3px;
  background: #f8fafc;
  overflow: hidden;
}

.pcp-chip.active {
  border-color: var(--rvs-accent, #1f6f58);
  background: var(--rvs-accent-soft, #eaf4f0);
}

.pcp-chip.disabled {
  opacity: 0.45;
}

.pcp-main-btn {
  border: none;
  background: transparent;
  padding: 4px 9px;
  font-size: 11.5px;
  font-weight: 600;
  color: #334155;
  cursor: pointer;
}

.pcp-main-btn.active {
  background: var(--rvs-accent, #1f6f58);
  color: #ffffff;
}

.pcp-main-btn:disabled {
  cursor: not-allowed;
}

.pcp-pin-btn {
  border: none;
  border-left: 1px solid #dbe3ec;
  background: transparent;
  padding: 0 6px;
  font-size: 11px;
  color: #64748b;
  cursor: pointer;
}

.pcp-pin-btn.on {
  background: #fef3c7;
  color: #92400e;
}

.pcp-right {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

.pcp-run-select {
  font-size: 11.5px;
  padding: 3px 7px;
  border: 1px solid #cbd5e1;
  border-radius: 3px;
  background: #ffffff;
  color: #1e293b;
  max-width: 250px;
}

.pcp-src-badge {
  display: inline-flex;
  align-items: center;
  padding: 2.5px 8px;
  border-radius: 3px;
  font-size: 11px;
  font-weight: 700;
  border: 1px solid #cbd5e1;
}

.pcp-src-badge.ok {
  background: #edf7f2;
  border-color: #a7d7c5;
  color: #1f5c48;
}

.pcp-src-badge.warn {
  background: #fdf6ec;
  border-color: #e6c99c;
  color: #8c581c;
}

.pcp-tool-btn {
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #334155;
  font-size: 11px;
  font-weight: 600;
  padding: 3px 8px;
  border-radius: 3px;
  cursor: pointer;
}

.pcp-tool-btn:hover {
  background: #f1f5f9;
}

.pcp-stage-box.is-pinned {
  margin-top: 6px;
  padding-top: 10px;
  border-top: 1px dashed #cbd5e1;
}

.pcp-pin-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 6px;
  font-size: 12px;
  color: #1e293b;
}

.pcp-pin-acts {
  display: flex;
  gap: 6px;
}

.pcp-subbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}

.pcp-scope-group {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.pcp-sub-lbl {
  font-size: 11px;
  font-weight: 700;
  color: #475569;
}

.pcp-scope-group button {
  border: 1px solid #cbd5e1;
  background: #f8fafc;
  color: #334155;
  font-size: 11px;
  font-weight: 600;
  padding: 2.5px 8px;
  border-radius: 2.5px;
  cursor: pointer;
}

.pcp-scope-group button.active {
  background: #2b4c7e;
  border-color: #2b4c7e;
  color: #ffffff;
}

.pcp-sub-note {
  font-size: 11px;
  color: #526071;
}

.pcp-legend {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 11px;
  color: #475569;
}

.lg-box {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 1.5px;
  vertical-align: -1px;
  margin-right: 4px;
}

.lg-box.solo {
  background: #3d6b66;
}

.lg-box.corun {
  background: #2b4c7e;
}

.lg-box.high {
  background: #8c4638;
}

.pcp-chk {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  cursor: pointer;
  font-weight: 600;
}

.pcp-svg {
  width: 100%;
  height: auto;
  display: block;
  cursor: crosshair;
}

.pcp-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}

.pcp-table th,
.pcp-table td {
  border-bottom: 1px solid #e2e8f0;
  padding: 7px 10px;
  text-align: left;
}

.pcp-table thead th {
  background: #f1f5f9;
  font-weight: 700;
  color: #1e293b;
}

.pcp-table .num {
  text-align: right;
  font-family: 'Consolas', monospace;
}

.pcp-dual-mini {
  display: flex;
  flex-direction: column;
  gap: 3px;
  background: #f1f5f9;
  padding: 3px 4px;
  border-radius: 2px;
}

.pdm {
  height: 5px;
  border-radius: 1px;
}

.pdm.solo {
  background: #3d6b66;
}

.pdm.corun {
  background: #2b4c7e;
}

.pcp-copy-ok {
  font-size: 11px;
  color: #1f5c48;
  font-weight: 700;
}
</style>
