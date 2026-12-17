<script setup lang="ts">
import { ref, computed } from 'vue'
import type { DataLedgerRow } from '../api/client'

const props = defineProps<{
  rows: DataLedgerRow[]
  title?: string
  compact?: boolean
}>()

type ChartKind =
  | 'quad_overview'
  | 'grouped_bar'
  | 'scaling_line'
  | 'boxplot_strip'
  | 'heatmap_2d'
  | 'radar_spider'
  | 'stacked_decomp'
  | 'ecdf_multi'
  | 'bubble_pareto'

type MetricKey = 'if_trim' | 'hwm_if' | 'p95_ms' | 'net_pct' | 'mean_ms' | 'cv_pct'
type GroupDimKey = 'dominant_channel' | 'program_name' | 'active_cores' | 'dataset_group'

const activeChart = ref<ChartKind>('quad_overview')
const metricKey = ref<MetricKey>('hwm_if')
const groupDim = ref<GroupDimKey>('dominant_channel')
const lineXMode = ref<'active_cores' | 'total_ws_kb' | 'rank'>('active_cores')
const stackedNormalized = ref<boolean>(false)
const bubbleXKey = ref<'total_ws_kb' | 'if_trim' | 'solo_ms' | 'cv_pct'>('total_ws_kb')
const hoveredTip = ref<string>('')

const svgContainerRef = ref<HTMLElement | null>(null)

const chartTabs: Array<{ key: ChartKind; code: string; label: string }> = [
  { key: 'quad_overview', code: 'QUAD', label: '四宫格联排总览' },
  { key: 'grouped_bar', code: 'BAR', label: '簇状柱形+HWM须线' },
  { key: 'scaling_line', code: 'LINE', label: '多序列梯度折线' },
  { key: 'boxplot_strip', code: 'BOX', label: '箱线+样本散点分布' },
  { key: 'heatmap_2d', code: 'HEAT', label: '二维色阶热力图' },
  { key: 'radar_spider', code: 'RADAR', label: '多通道敏感度雷达' },
  { key: 'stacked_decomp', code: 'STACK', label: '时序构成分解堆叠' },
  { key: 'ecdf_multi', code: 'ECDF', label: '多组经验累积ECDF' },
  { key: 'bubble_pareto', code: 'PARETO', label: '气泡散点与帕累托前沿' },
]

const metricMeta: Record<MetricKey, { label: string; unit: string }> = {
  hwm_if: { label: '观测高水位减速比 HWM IF', unit: '×' },
  if_trim: { label: '去极值平均减速比 IF', unit: '×' },
  net_pct: { label: '净争用延迟增幅 ΔT%', unit: '%' },
  p95_ms: { label: 'P95 分位执行耗时', unit: 'ms' },
  mean_ms: { label: '共运行平均耗时 Mean', unit: 'ms' },
  cv_pct: { label: '运行抖动变异系数 CV', unit: '%' },
}

const channelShort: Record<string, string> = {
  hetero: '异构复合',
  cache: 'Cache写',
  memory: 'Memory流',
  row_buffer: 'DRAM跨行',
  tlb: 'TLB页表',
  ss_ptr_chase: '指针追踪',
  bus_coherency: '总线锁',
  tim_duty_mixer: '占空比混合',
  asm_micro: 'ASM内联',
  custom_c: '自定义C',
  idle: '无干扰',
}

// 学术高辨识度色盲友好配色板
const PALETTE = [
  '#1e3a8a',
  '#b91c1c',
  '#0f766e',
  '#b45309',
  '#6d28d9',
  '#0369a1',
  '#334155',
  '#be123c',
]

function dimValOf(r: DataLedgerRow, dim: GroupDimKey): string {
  if (dim === 'dominant_channel') return channelShort[r.dominant_channel] || r.dominant_channel
  if (dim === 'active_cores') return `${r.active_cores}C`
  if (dim === 'dataset_group') return r.dataset_group || '未分组'
  return r.program_name.slice(0, 16)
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

// ================================================================
//  1. 簇状柱形图 + HWM 误差须线 (Grouped Bar + HWM Whisker)
// ================================================================
const groupedBarData = computed(() => {
  const data = props.rows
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
  const yMin = metricMeta[metricKey.value].unit === '×' ? 0.8 : 0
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
  }
})

// ================================================================
//  2. 多序列参数梯度响应折线图 (Multi-Series Scaling Line Chart)
// ================================================================
const scalingLineData = computed(() => {
  const data = props.rows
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

  let xLabels: string[] = []
  if (lineXMode.value === 'active_cores') {
    const cores = Array.from(new Set(data.map((r) => r.active_cores))).sort((a, b) => a - b)
    xLabels = cores.map((c) => `${c}C (${c}核并发)`)
  } else if (lineXMode.value === 'total_ws_kb') {
    const wss = Array.from(new Set(data.map((r) => r.total_ws_kb))).sort((a, b) => a - b).slice(0, 8)
    xLabels = wss.map((w) => `${w}KiB`)
  } else {
    xLabels = ['P1(最轻)', 'P2', 'P3', 'P4', 'P5', 'P6(最重)']
  }

  let minY = Infinity
  let maxY = -Infinity

  const series = progs.map((pn, pi) => {
    const pRows = data.filter((r) => r.program_name === pn)
    let pts: Array<{ xi: number; xLabel: string; val: number }> = []
    if (lineXMode.value === 'active_cores') {
      const cores = Array.from(new Set(data.map((r) => r.active_cores))).sort((a, b) => a - b)
      cores.forEach((c, ci) => {
        const sub = pRows.filter((r) => r.active_cores === c)
        if (sub.length) {
          const v = sub.reduce((s, x) => s + metricValOf(x), 0) / sub.length
          pts.push({ xi: ci, xLabel: `${c}C`, val: v })
        }
      })
    } else if (lineXMode.value === 'total_ws_kb') {
      const wss = Array.from(new Set(data.map((r) => r.total_ws_kb))).sort((a, b) => a - b).slice(0, 8)
      wss.forEach((w, wi) => {
        const sub = pRows.filter((r) => r.total_ws_kb === w)
        if (sub.length) {
          const v = sub.reduce((s, x) => s + metricValOf(x), 0) / sub.length
          pts.push({ xi: wi, xLabel: `${w}KiB`, val: v })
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
    return { progName: pn, shortName: pn.slice(0, 15), color: PALETTE[pi % PALETTE.length], shapeIdx: pi % 4, pts }
  })

  if (!isFinite(minY)) {
    minY = 1
    maxY = 2
  }
  const loY = Math.max(0, minY * 0.9)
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

  const xTicks = xLabels.map((lbl, idx) => ({ x: xOf(idx), label: lbl }))

  return { W, H, padL, padR, padT, padB, innerW, innerH, mappedSeries, xTicks, yTicks }
})

// ================================================================
//  3. 垂直箱线图 + 样本散点分布 (Box-and-Whisker + Jitter Strip)
// ================================================================
const boxplotStripData = computed(() => {
  const data = props.rows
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
  const loY = Math.max(0, Math.min(...allVals) * 0.9)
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

  return { W, H, padL, padR, padT, padB, innerW, innerH, groups, yTicks }
})

// ================================================================
//  4. 二维色阶热力图 SVG (2D Color-Scale Heatmap with Colorbar)
// ================================================================
const heatmapSvgData = computed(() => {
  const data = props.rows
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
    if (v === null) return { fill: '#f1f5f9', fg: '#94a3b8' }
    const t = Math.min(1, Math.max(0, (v - minV) / span))
    // 蓝白 -> 琥珀 -> 深红 科研热力色阶
    let r = 240
    let g = 246
    let b = 252
    if (t < 0.5) {
      const u = t * 2
      r = Math.round(235 + u * 18)
      g = Math.round(244 - u * 42)
      b = Math.round(252 - u * 115)
    } else {
      const u = (t - 0.5) * 2
      r = Math.round(253 - u * 68)
      g = Math.round(202 - u * 162)
      b = Math.round(137 - u * 105)
    }
    return {
      fill: `rgb(${r},${g},${b})`,
      fg: t > 0.68 ? '#ffffff' : '#0f172a',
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
  const data = props.rows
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
  const data = props.rows.slice(0, 14)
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
//  7. 多分组经验累积分布阶梯曲线 (Multi-Group Overlaid ECDF)
// ================================================================
const ecdfMultiData = computed(() => {
  const data = props.rows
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
        label: `${k} (n=${n})`,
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

  return { W, H, padL, padR, padT, padB, innerW, innerH, curves, xTicks, yTicks, yP50: yOf(0.5), yP95: yOf(0.95) }
})

// ================================================================
//  8. 多维气泡散点与帕累托上界前沿图 (Bubble Scatter & Pareto Frontier)
// ================================================================
const bubbleParetoData = computed(() => {
  const data = props.rows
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
  const loY = Math.min(...ys) * 0.9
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

  return { W, H, padL, padR, padT, padB, innerW, innerH, pts, paretoPath, xTicks, yTicks }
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
  <div class="mcg-root">
    <!-- 顶部图表类型切换与坐标维度配置主控栏 -->
    <div class="mcg-toolbar">
      <div class="mcg-top-row">
        <div>
          <span class="mcg-eyebrow">MULTI-CHART SCIENTIFIC VISUALIZATION STUDIO // 多视图图表展示与矢量导出</span>
          <h4>{{ title || `多类型实验数据可视化分析台（当前数据样本 N = ${rows.length} 条）` }}</h4>
        </div>
        <div class="mcg-export-btns">
          <button type="button" class="btn-fig" :disabled="!rows.length" @click="exportCurrentChart('svg')">
            导出矢量图 SVG
          </button>
          <button type="button" class="btn-fig primary" :disabled="!rows.length" @click="exportCurrentChart('png')">
            导出高清图 PNG (2×DPI)
          </button>
        </div>
      </div>

      <!-- 9 种图表布局切换按钮带 -->
      <div class="chart-type-strip">
        <button
          v-for="ct in chartTabs"
          :key="ct.key"
          type="button"
          class="ct-btn"
          :class="{ active: activeChart === ct.key }"
          @click="activeChart = ct.key"
        >
          <span class="ct-code">[{{ ct.code }}]</span>
          <span>{{ ct.label }}</span>
        </button>
      </div>

      <!-- 动态度量指标与分组轴控制器 -->
      <div class="axis-ctrl-strip">
        <label>
          度量指标 (Y 轴 / 色阶)：
          <select v-model="metricKey">
            <option v-for="(m, k) in metricMeta" :key="k" :value="k">{{ m.label }} ({{ m.unit }})</option>
          </select>
        </label>
        <label>
          分组 / 对比系列维度：
          <select v-model="groupDim">
            <option value="dominant_channel">按主导干扰通道 (Channel)</option>
            <option value="active_cores">按激活后台核数 (1C / 2C / 3C)</option>
            <option value="dataset_group">按课题实验分组 (Dataset Group)</option>
            <option value="program_name">按受测基准程序 (Program)</option>
          </select>
        </label>
        <label v-if="activeChart === 'scaling_line'">
          横轴梯度变量：
          <select v-model="lineXMode">
            <option value="active_cores">并发干扰核数梯度 (1C → 3C)</option>
            <option value="total_ws_kb">后台总工作集容量 (KiB)</option>
            <option value="rank">配置施压强度排序分档</option>
          </select>
        </label>
        <label v-if="activeChart === 'stacked_decomp'" class="chk-inline">
          <input type="checkbox" v-model="stackedNormalized" />
          切换为 100% 归一化占比构成图
        </label>
        <label v-if="activeChart === 'bubble_pareto'">
          散点 X 轴变量：
          <select v-model="bubbleXKey">
            <option value="total_ws_kb">活跃总工作集 (KiB)</option>
            <option value="if_trim">去极值平均减速比 IF (×)</option>
            <option value="solo_ms">单核基线 T_solo (ms)</option>
            <option value="cv_pct">运行抖动 CV (%)</option>
          </select>
        </label>
        <span v-if="hoveredTip" class="hover-readout">{{ hoveredTip }}</span>
      </div>
    </div>

    <div v-if="!rows.length" class="mcg-empty">
      当前筛选子集无数据点，请放宽筛选条件或加载实验实测样本集。
    </div>

    <!-- 图表画布容器 -->
    <div v-else ref="svgContainerRef" class="mcg-canvas-area">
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
          <svg :viewBox="`0 0 ${ecdfMultiData.W} ${ecdfMultiData.H}`" class="chart-svg">
            <rect :x="ecdfMultiData.padL" :y="ecdfMultiData.padT" :width="ecdfMultiData.innerW" :height="ecdfMultiData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
            <g v-for="(yt, yi) in ecdfMultiData.yTicks" :key="yi">
              <line :x1="ecdfMultiData.padL" :y1="yt.y" :x2="ecdfMultiData.W - ecdfMultiData.padR" :y2="yt.y" stroke="#e2e8f0" :stroke-dasharray="yt.label === 'P95' ? '4 2' : undefined" />
              <text :x="ecdfMultiData.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="(xt, xi) in ecdfMultiData.xTicks" :key="xi">
              <text :x="xt.x" :y="ecdfMultiData.H - 10" text-anchor="middle" font-size="9.5" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>
            <path v-for="cv in ecdfMultiData.curves" :key="cv.label" :d="cv.path" fill="none" :stroke="cv.color" stroke-width="2.1" />
          </svg>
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
            <rect :x="groupedBarData.padL" :y="groupedBarData.padT" :width="groupedBarData.innerW" :height="groupedBarData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
            <g v-for="(yt, i) in groupedBarData.yTicks" :key="i">
              <line :x1="groupedBarData.padL" :y1="yt.y" :x2="groupedBarData.W - groupedBarData.padR" :y2="yt.y" stroke="#e2e8f0" />
              <text :x="groupedBarData.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="10" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="cl in groupedBarData.positioned" :key="cl.progName">
              <text :x="cl.labelX" :y="groupedBarData.H - 14" text-anchor="middle" font-size="10" fill="#0f172a" font-weight="700" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ cl.shortProg }}</text>
              <template v-for="(b, bi) in cl.rects" :key="bi">
                <g v-if="b" @mouseenter="hoveredTip = `${cl.progName} × ${b.sk} (n=${b.count}): 均值=${fmtMetric(b.meanV)} | 上界=${fmtMetric(b.peakV)}`">
                  <rect :x="b.x" :y="b.y" :width="b.w" :height="b.h" :fill="b.color" opacity="0.9" />
                  <line v-if="b.yPeak < b.y - 1" :x1="b.x + b.w / 2" :y1="b.yPeak" :x2="b.x + b.w / 2" :y2="b.y" stroke="#0f172a" stroke-width="1.3" />
                  <line v-if="b.yPeak < b.y - 1" :x1="b.x + 1" :y1="b.yPeak" :x2="b.x + b.w - 1" :y2="b.yPeak" stroke="#0f172a" stroke-width="1.3" />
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
          <svg :viewBox="`0 0 ${scalingLineData.W} ${scalingLineData.H}`" class="chart-svg large">
            <rect :x="scalingLineData.padL" :y="scalingLineData.padT" :width="scalingLineData.innerW" :height="scalingLineData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
            <g v-for="(yt, i) in scalingLineData.yTicks" :key="i">
              <line :x1="scalingLineData.padL" :y1="yt.y" :x2="scalingLineData.W - scalingLineData.padR" :y2="yt.y" stroke="#e2e8f0" />
              <text :x="scalingLineData.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="10" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="(xt, i) in scalingLineData.xTicks" :key="i">
              <line :x1="xt.x" :y1="scalingLineData.padT" :x2="xt.x" :y2="scalingLineData.padT + scalingLineData.innerH" stroke="#edf2f7" />
              <text :x="xt.x" :y="scalingLineData.H - 12" text-anchor="middle" font-size="10" fill="#1e293b" font-weight="600" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ xt.label }}</text>
            </g>
            <g v-for="s in scalingLineData.mappedSeries" :key="s.progName">
              <path :d="s.path" fill="none" :stroke="s.color" stroke-width="2.2" />
              <g v-for="(pt, pi) in s.coords" :key="pi" @mouseenter="hoveredTip = `${s.progName} @ ${pt.xLabel}: ${fmtMetric(pt.val)}`">
                <circle v-if="s.shapeIdx === 0" :cx="pt.cx" :cy="pt.cy" r="4.2" :fill="s.color" stroke="#fff" stroke-width="1.1" />
                <rect v-else-if="s.shapeIdx === 1" :x="pt.cx - 3.6" :y="pt.cy - 3.6" width="7.2" height="7.2" :fill="s.color" stroke="#fff" stroke-width="1" />
                <polygon v-else-if="s.shapeIdx === 2" :points="`${pt.cx},${pt.cy - 4.8} ${pt.cx + 4.4},${pt.cy + 3.8} ${pt.cx - 4.4},${pt.cy + 3.8}`" :fill="s.color" stroke="#fff" stroke-width="1" />
                <polygon v-else :points="`${pt.cx},${pt.cy - 4.8} ${pt.cx + 4.8},${pt.cy} ${pt.cx},${pt.cy + 4.8} ${pt.cx - 4.8},${pt.cy}`" :fill="s.color" stroke="#fff" stroke-width="1" />
              </g>
            </g>
          </svg>
        </template>

        <!-- 3. 垂直箱线 + 抖动散点分布大图 -->
        <template v-else-if="activeChart === 'boxplot_strip' && boxplotStripData">
          <svg :viewBox="`0 0 ${boxplotStripData.W} ${boxplotStripData.H}`" class="chart-svg large">
            <rect :x="boxplotStripData.padL" :y="boxplotStripData.padT" :width="boxplotStripData.innerW" :height="boxplotStripData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
            <g v-for="(yt, i) in boxplotStripData.yTicks" :key="i">
              <line :x1="boxplotStripData.padL" :y1="yt.y" :x2="boxplotStripData.W - boxplotStripData.padR" :y2="yt.y" stroke="#e2e8f0" />
              <text :x="boxplotStripData.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="10" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="g in boxplotStripData.groups" :key="g.key" @mouseenter="hoveredTip = `${g.key} (n=${g.n}): Min=${fmtMetric(g.minV)} | Q1=${fmtMetric(g.q1)} | P50=${fmtMetric(g.med)} | Q3=${fmtMetric(g.q3)} | Max=${fmtMetric(g.maxV)}`">
              <line :x1="g.cx" :y1="g.yMax" :x2="g.cx" :y2="g.yMin" stroke="#475569" stroke-width="1.4" />
              <line :x1="g.cx - g.boxW * 0.35" :y1="g.yMax" :x2="g.cx + g.boxW * 0.35" :y2="g.yMax" stroke="#475569" stroke-width="1.4" />
              <line :x1="g.cx - g.boxW * 0.35" :y1="g.yMin" :x2="g.cx + g.boxW * 0.35" :y2="g.yMin" stroke="#475569" stroke-width="1.4" />
              <rect :x="g.cx - g.boxW / 2" :y="g.yQ3" :width="g.boxW" :height="Math.max(3, g.yQ1 - g.yQ3)" :fill="g.color" fill-opacity="0.18" :stroke="g.color" stroke-width="1.5" />
              <line :x1="g.cx - g.boxW / 2" :y1="g.yMed" :x2="g.cx + g.boxW / 2" :y2="g.yMed" :stroke="g.color" stroke-width="2.4" />
              <polygon :points="`${g.cx},${g.yMean - 4} ${g.cx + 4},${g.yMean} ${g.cx},${g.yMean + 4} ${g.cx - 4},${g.yMean}`" fill="#0f172a" />
              <circle v-for="(d, di) in g.dots" :key="di" :cx="d.x" :cy="d.y" r="2.8" :fill="g.color" opacity="0.78" />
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
            <span><i style="background:#0f766e"></i>单核计算基线 T<sub>solo</sub></span>
            <span><i style="background:#64748b"></i>同步调度开销 O<sub>sched</sub></span>
            <span><i style="background:#d97706"></i>平均共享存储争用停顿 ΔT<sub>net</sub></span>
            <span><i style="background:#991b1b"></i>最坏尾部展宽 (HWM - Mean)</span>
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
              <rect :x="stackedDecompData.padL" :y="b.y" :width="b.wSolo" :height="b.h" fill="#0f766e" />
              <rect :x="stackedDecompData.padL + b.wSolo" :y="b.y" :width="b.wOvh" :height="b.h" fill="#64748b" />
              <rect :x="stackedDecompData.padL + b.wSolo + b.wOvh" :y="b.y" :width="b.wNet" :height="b.h" fill="#d97706" />
              <rect :x="stackedDecompData.padL + b.wSolo + b.wOvh + b.wNet" :y="b.y" :width="b.wTail" :height="b.h" fill="#991b1b" />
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
          <svg :viewBox="`0 0 ${ecdfMultiData.W} ${ecdfMultiData.H}`" class="chart-svg large" style="max-width: 720px; margin: 0 auto">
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
          </svg>
        </template>

        <!-- 8. 气泡散点与帕累托上界包络前沿 -->
        <template v-else-if="activeChart === 'bubble_pareto' && bubbleParetoData">
          <div class="mini-legend">
            <span>气泡半径 ∝ 激活干扰核数 (1C~3C+)</span>
            <span class="whisker-hint">━ 红色虚折线代表帕累托最坏减速上包络前沿 (Pareto Upper Frontier)</span>
          </div>
          <svg :viewBox="`0 0 ${bubbleParetoData.W} ${bubbleParetoData.H}`" class="chart-svg large">
            <rect :x="bubbleParetoData.padL" :y="bubbleParetoData.padT" :width="bubbleParetoData.innerW" :height="bubbleParetoData.innerH" fill="#fbfdff" stroke="#cbd5e1" />
            <g v-for="(yt, i) in bubbleParetoData.yTicks" :key="i">
              <line :x1="bubbleParetoData.padL" :y1="yt.y" :x2="bubbleParetoData.W - bubbleParetoData.padR" :y2="yt.y" stroke="#e2e8f0" />
              <text :x="bubbleParetoData.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="9.8" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="(xt, i) in bubbleParetoData.xTicks" :key="i">
              <line :x1="xt.x" :y1="bubbleParetoData.padT" :x2="xt.x" :y2="bubbleParetoData.padT + bubbleParetoData.innerH" stroke="#edf2f7" />
              <text :x="xt.x" :y="bubbleParetoData.H - 10" text-anchor="middle" font-size="9.8" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>
            <path :d="bubbleParetoData.paretoPath" fill="none" stroke="#b91c1c" stroke-width="1.9" stroke-dasharray="5 3" />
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
          </svg>
        </template>
      </div>
    </div>
  </div>
</template>

<style scoped>
.mcg-root {
  background: #ffffff;
  border: 1px solid #c5cfdc;
  border-top: 3px solid #1e3a5f;
  border-radius: 3px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.mcg-toolbar { display: flex; flex-direction: column; gap: 8px; padding-bottom: 8px; border-bottom: 1px solid #e2e8f0; }
.mcg-top-row { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
.mcg-eyebrow { font-family: 'Consolas', monospace; font-size: 9.8px; font-weight: 700; color: #64748b; letter-spacing: 0.5px; display: block; }
.mcg-top-row h4 { font-size: 13.5px; color: #0f172a; font-weight: 700; margin-top: 2px; }
.mcg-export-btns { display: flex; gap: 6px; flex-wrap: wrap; }

.btn-fig {
  background: #f8fafc;
  border: 1px solid #94a3b8;
  color: #1e293b;
  padding: 4px 10px;
  border-radius: 2px;
  font-size: 11.5px;
  font-weight: 700;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  cursor: pointer;
}
.btn-fig:hover:not(:disabled) { background: #e2e8f0; }
.btn-fig.primary { background: #1e3a5f; border-color: #1e3a5f; color: #ffffff; }
.btn-fig.primary:hover:not(:disabled) { background: #0f172a; }
.btn-fig:disabled { opacity: 0.5; cursor: not-allowed; }

.chart-type-strip {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
  background: #f1f5f9;
  border: 1px solid #cbd5e1;
  padding: 4px 6px;
  border-radius: 2px;
}
.ct-btn {
  background: #ffffff;
  border: 1px solid #cbd5e1;
  color: #1e293b;
  padding: 4px 8px;
  border-radius: 2px;
  font-size: 11.3px;
  font-weight: 700;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.ct-btn:hover { border-color: #64748b; background: #f8fafc; }
.ct-btn.active { background: #162231; border-color: #162231; color: #ffffff; }
.ct-code { font-size: 10px; color: #0284c7; }
.ct-btn.active .ct-code { color: #7dd3fc; }

.axis-ctrl-strip {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 11.5px;
  font-weight: 700;
  color: #334155;
}
.axis-ctrl-strip select {
  margin-left: 4px;
  padding: 3px 7px;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  font-size: 11.5px;
  background: #ffffff;
  color: #0f172a;
}
.chk-inline { display: inline-flex; align-items: center; gap: 5px; cursor: pointer; }
.hover-readout {
  margin-left: auto;
  background: #121b26;
  color: #e2e8f0;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-size: 11px;
  padding: 3px 8px;
  border-radius: 2px;
}

.mcg-empty { padding: 26px; text-align: center; font-size: 12.5px; color: #64748b; background: #f8fafc; border: 1px dashed #cbd5e1; }

.quad-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
@media (max-width: 1120px) { .quad-grid { grid-template-columns: 1fr; } }
.quad-card { border: 1px solid #d5dde8; border-radius: 2px; padding: 8px 10px; background: #ffffff; }
.qc-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 5px; font-size: 12px; color: #0f172a; }
.btn-zoom { background: #f8fafc; border: 1px solid #cbd5e1; color: #1e3a8a; font-size: 10.5px; font-weight: 700; padding: 2px 7px; border-radius: 2px; cursor: pointer; }
.btn-zoom:hover { background: #eff6ff; border-color: #1e3a8a; }

.mini-legend { display: flex; gap: 10px; flex-wrap: wrap; font-size: 11px; color: #334155; margin-bottom: 5px; align-items: center; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.mini-legend i { display: inline-block; width: 9px; height: 9px; margin-right: 4px; vertical-align: middle; border-radius: 1px; }
.whisker-hint { color: #64748b; font-size: 10.5px; margin-left: auto; }

.chart-svg { width: 100%; height: auto; display: block; }
.chart-svg.large { max-height: 360px; }
.single-chart-stage { padding: 4px 2px; }
</style>
