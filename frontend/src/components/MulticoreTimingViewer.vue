<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import type { MulticoreTimingProfile } from '../api/client'

const props = defineProps<{
  profile: MulticoreTimingProfile
  boardTitle?: string
}>()

type PinnableTimingPane = 'etp' | 'boxplot' | 'aggregate' | 'swimlane' | 'hem_reg'
type ViewerMode = PinnableTimingPane | 'split'
const activeSection = ref<ViewerMode>('etp')
const splitRightTab = ref<'etp' | 'aggregate' | 'boxplot'>('etp')
const etpRenderStyle = ref<'hist' | 'density' | 'cdf' | 'ccdf'>('hist')
const etpZoomPreset = ref<'full' | 'solo' | 'corun' | 'tail'>('full')
const showGridLines = ref(true)
const showRefMarkers = ref(true)

const TIMING_PANE_META = computed<Array<{ key: PinnableTimingPane; label: string; tip: string }>>(() => {
  const base: Array<{ key: PinnableTimingPane; label: string; tip: string }> = [
    { key: 'etp', label: '耗时频率与超越分布', tip: '单核基线 T_solo 与多核并发 T_corun 实测耗时直方图、平滑密度、累积 CDF 与对数尾部超越概率 1-CDF' },
    { key: 'boxplot', label: '多场景分位箱线图', tip: '各实测场景 [Min, Q1, P50, Q3, P95, ◆Max] 分位数箱线与参考预算线对比' },
    { key: 'aggregate', label: '三相实测耗时构成', tip: '基于三相配对实测拆分 T_max = 单核基线 T_solo + 同步开销 O_sync + 并发净增均值 ΔT_net + 尾部波动 ΔT_tail' },
    { key: 'swimlane', label: '三相配对时间线', tip: 'Phase A 单核基线 → Phase B 空转开销校准 → Phase C 多核并发实测时长对照轨' },
  ]
  if (props.profile?.hem_correlation?.points?.length) {
    base.push({
      key: 'hem_reg',
      label: '事件率×致慢回归',
      tip: '共享硬件争用事件注入率 (kEv/ms) 与观测致慢比 (Mean / Max) 线性回归、饱和拐点与通道贡献权威度',
    })
  }
  return base
})

const pinnedPanes = ref<PinnableTimingPane[]>([])
const pinnedCols = ref<1 | 2>(1)

function isPanePinned(k: PinnableTimingPane): boolean {
  return pinnedPanes.value.includes(k)
}

function togglePinPane(k: PinnableTimingPane) {
  const idx = pinnedPanes.value.indexOf(k)
  if (idx >= 0) {
    pinnedPanes.value.splice(idx, 1)
  } else {
    pinnedPanes.value.push(k)
  }
}

const visiblePinnedPanes = computed(() =>
  pinnedPanes.value.filter((k) => k !== activeSection.value),
)

function paneLabelOf(k: PinnableTimingPane): string {
  return TIMING_PANE_META.value.find((m) => m.key === k)?.label || k
}

const etp = computed(() => props.profile.etp_histogram)
const meanSlowdown = computed(() =>
  Number((etp.value.corun_mean_ms / Math.max(0.001, etp.value.solo_mean_ms)).toFixed(2)),
)
const ovhMeanMs = computed(() => Number(Math.max(0, Number(etp.value.overhead_mean_ms || 0)).toFixed(2)))
const netDelayMeanMs = computed(() =>
  Number(Math.max(0, etp.value.corun_mean_ms - etp.value.solo_mean_ms - ovhMeanMs.value).toFixed(2)),
)
const netDelayMeanPct = computed(() =>
  Number(((netDelayMeanMs.value / Math.max(0.001, etp.value.solo_mean_ms)) * 100).toFixed(1)),
)
const corunRangeMs = computed(() =>
  Number(Math.max(0, etp.value.corun_hwm_ms - etp.value.corun_min_ms).toFixed(2)),
)

// ===== 左表右图联动：场景选择与多曲线同图叠绘状态 =====
const selectedScenarioId = ref<string>('')
const overlayScenarioIds = ref<string[]>([])

watch(
  () => props.profile?.scenario_boxplots,
  (rows) => {
    if (!rows || !rows.length) return
    if (!selectedScenarioId.value || !rows.some((r) => r.id === selectedScenarioId.value)) {
      selectedScenarioId.value = rows[rows.length - 1].id
    }
    if (!overlayScenarioIds.value.length) {
      const defaults = rows.filter((_, i) => i === 0 || i === Math.floor(rows.length / 2) || i === rows.length - 1)
      overlayScenarioIds.value = defaults.map((d) => d.id)
    }
  },
  { immediate: true },
)

function toggleScenarioOverlay(id: string) {
  const idx = overlayScenarioIds.value.indexOf(id)
  if (idx >= 0) {
    overlayScenarioIds.value.splice(idx, 1)
  } else {
    if (overlayScenarioIds.value.length >= 4) overlayScenarioIds.value.shift()
    overlayScenarioIds.value.push(id)
  }
}

const OVERLAY_COLORS = ['#386b5e', '#2f5568', '#b8624b', '#675c87']

// ===== 通用分段线性插值辅助函数 =====
function interpKnots(
  knots: Array<{ t: number; y: number }>,
  t: number,
  leftVal: number,
  rightVal: number,
): number {
  if (!knots.length) return 0
  if (t <= knots[0].t) return leftVal
  if (t >= knots[knots.length - 1].t) return rightVal
  for (let i = 0; i < knots.length - 1; i++) {
    const a = knots[i]
    const b = knots[i + 1]
    if (t >= a.t && t <= b.t) {
      const dt = b.t - a.t
      if (dt <= 1e-9) return b.y
      return a.y + ((t - a.t) / dt) * (b.y - a.y)
    }
  }
  return rightVal
}

// ===== ETP 图表鼠标十字准星 (X, Y) 与 A/B 双卡尺测距 =====
const etpHoverMs = ref<number | null>(null)
const etpHoverSvgY = ref<number | null>(null)
const etpCursorA = ref<number | null>(null)
const etpCursorB = ref<number | null>(null)

function onEtpSvgMove(ev: MouseEvent) {
  const svg = ev.currentTarget as SVGSVGElement
  const rect = svg.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  const vx = ((ev.clientX - rect.left) / rect.width) * etpSvg.value.W
  const vy = ((ev.clientY - rect.top) / rect.height) * etpSvg.value.H
  const ratio = (vx - etpSvg.value.padL) / etpSvg.value.innerW
  if (ratio < 0 || ratio > 1) {
    etpHoverMs.value = null
    etpHoverSvgY.value = null
    return
  }
  etpHoverMs.value = Number((etpSvg.value.lo + ratio * etpSvg.value.span).toFixed(3))
  etpHoverSvgY.value = vy
}

function onEtpSvgLeave() {
  etpHoverMs.value = null
  etpHoverSvgY.value = null
}

function onEtpSvgClick() {
  if (etpHoverMs.value === null) return
  if (etpCursorA.value === null || (etpCursorA.value !== null && etpCursorB.value !== null)) {
    etpCursorA.value = etpHoverMs.value
    etpCursorB.value = null
  } else {
    etpCursorB.value = etpHoverMs.value
  }
}

function clearEtpCursors() {
  etpCursorA.value = null
  etpCursorB.value = null
}

const etpCaliperDelta = computed(() => {
  if (etpCursorA.value === null || etpCursorB.value === null) return null
  const a = etpCursorA.value
  const b = etpCursorB.value
  const diff = Number((b - a).toFixed(3))
  const ratio = Number((Math.max(a, b) / Math.max(0.01, Math.min(a, b))).toFixed(3))
  return { a, b, absMs: Math.abs(diff).toFixed(3), signedMs: diff >= 0 ? `+${diff.toFixed(3)}` : diff.toFixed(3), ratio }
})

// ===== 01. ETP 执行时间频率分布 / 密度 / CDF + 多场景叠绘 SVG =====
const etpSvg = computed(() => {
  const h = etp.value
  const W = 640
  const H = 244
  const padL = 48
  const padR = 34
  const padT = 28
  const padB = 34
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  let lo = Math.min(h.axis_min_ms, h.solo_min_ms * 0.92)
  let hi = Math.max(h.axis_max_ms, h.corun_hwm_ms * 1.06)
  for (const r of props.profile.scenario_boxplots || []) {
    if (overlayScenarioIds.value.includes(r.id)) {
      hi = Math.max(hi, r.hwm_ms * 1.05)
    }
  }

  if (etpZoomPreset.value === 'solo') {
    lo = Math.max(0, h.solo_min_ms * 0.94)
    hi = Math.max(lo + 0.8, h.solo_hwm_ms * 1.12)
  } else if (etpZoomPreset.value === 'corun') {
    lo = Math.max(0, h.corun_min_ms * 0.94)
    hi = Math.max(lo + 1.2, h.corun_hwm_ms * 1.06)
  } else if (etpZoomPreset.value === 'tail') {
    lo = Math.max(0, h.corun_p50_ms * 0.96)
    hi = Math.max(lo + 1.2, h.corun_hwm_ms * 1.05)
  }

  const span = Math.max(0.4, hi - lo)
  const isCdf = etpRenderStyle.value === 'cdf'
  const isCcdf = etpRenderStyle.value === 'ccdf'

  let maxPct = isCdf || isCcdf ? 100 : 16
  if (!isCdf && !isCcdf) {
    for (const b of h.bins) {
      maxPct = Math.max(maxPct, b.solo_pct, b.corun_pct)
    }
    maxPct *= 1.18
  }

  const ccdfMinPct = 0.5
  const ccdfLogMin = Math.log10(ccdfMinPct)
  const ccdfLogMax = 2.0 // log10(100)

  const xOf = (ms: number) => padL + Math.min(1, Math.max(0, (ms - lo) / span)) * innerW
  const yOf = (pct: number) => {
    if (isCcdf) {
      const clamped = Math.min(100, Math.max(ccdfMinPct, pct))
      const lg = Math.log10(clamped)
      return padT + innerH - ((lg - ccdfLogMin) / (ccdfLogMax - ccdfLogMin)) * innerH
    }
    return padT + innerH - (Math.min(maxPct, Math.max(0, pct)) / maxPct) * innerH
  }

  const bars = h.bins
    .filter((b) => b.end_ms >= lo && b.start_ms <= hi)
    .map((b) => {
      const x0 = xOf(Math.max(lo, b.start_ms))
      const x1 = xOf(Math.min(hi, b.end_ms))
      const bw = Math.max(2, x1 - x0 - 1.1)
      return {
        ...b,
        x: x0 + 0.5,
        cx: (x0 + x1) / 2,
        w: bw,
        ySolo: yOf(b.solo_pct),
        hSolo: padT + innerH - yOf(b.solo_pct),
        yCorun: yOf(b.corun_pct),
        hCorun: padT + innerH - yOf(b.corun_pct),
      }
    })

  // Solo / Co-Run 平滑折线、CDF 累积曲线或 Log10 CCDF 尾部超越概率曲线
  let accS = 0
  let accC = 0
  const soloPts: string[] = []
  const corunPts: string[] = []
  const soloKnots: Array<{ t: number; y: number }> = []
  const corunKnots: Array<{ t: number; y: number }> = []
  h.bins.forEach((b) => {
    accS += b.solo_pct
    accC += b.corun_pct
    const cx = xOf(b.center_ms)
    const valS = isCcdf
      ? Math.max(ccdfMinPct, 100 - Math.min(100, accS))
      : isCdf
        ? Math.min(100, accS)
        : b.solo_pct
    const valC = isCcdf
      ? Math.max(ccdfMinPct, 100 - Math.min(100, accC))
      : isCdf
        ? Math.min(100, accC)
        : b.corun_pct
    soloKnots.push({ t: b.center_ms, y: valS })
    corunKnots.push({ t: b.center_ms, y: valC })
    const ys = yOf(valS)
    const yc = yOf(valC)
    soloPts.push(`${soloPts.length === 0 ? 'M' : 'L'}${cx.toFixed(1)},${ys.toFixed(1)}`)
    corunPts.push(`${corunPts.length === 0 ? 'M' : 'L'}${cx.toFixed(1)},${yc.toFixed(1)}`)
  })

  // 左表勾选的场景分位叠绘曲线 (基于五数分位构造经验分布/CDF/1-CDF)
  const overlayCurves = (props.profile.scenario_boxplots || [])
    .filter((sc) => overlayScenarioIds.value.includes(sc.id))
    .map((sc, idx) => {
      const color = OVERLAY_COLORS[idx % OVERLAY_COLORS.length]
      const knots = isCcdf
        ? [
            { t: sc.min_ms * 0.985, y: 100 },
            { t: sc.min_ms, y: 94 },
            { t: sc.q1_ms, y: 75 },
            { t: sc.median_ms, y: 50 },
            { t: sc.q3_ms, y: 25 },
            { t: sc.p95_ms, y: 5 },
            { t: sc.hwm_ms, y: 0.7 },
          ]
        : isCdf
          ? [
              { t: sc.min_ms * 0.985, y: 0 },
              { t: sc.min_ms, y: 6 },
              { t: sc.q1_ms, y: 25 },
              { t: sc.median_ms, y: 50 },
              { t: sc.q3_ms, y: 75 },
              { t: sc.p95_ms, y: 95 },
              { t: sc.hwm_ms, y: 100 },
            ]
          : [
              { t: Math.max(lo, sc.min_ms * 0.985), y: 0 },
              { t: sc.q1_ms, y: maxPct * 0.34 },
              { t: sc.median_ms, y: maxPct * 0.66 },
              { t: sc.q3_ms, y: maxPct * 0.38 },
              { t: sc.p95_ms, y: maxPct * 0.14 },
              { t: sc.hwm_ms, y: maxPct * 0.04 },
              { t: Math.min(hi, sc.hwm_ms * 1.01), y: 0 },
            ]
      const path = knots
        .map((k, ki) => `${ki === 0 ? 'M' : 'L'}${xOf(k.t).toFixed(1)},${yOf(k.y).toFixed(1)}`)
        .join(' ')
      return {
        id: sc.id,
        label: sc.label.slice(0, 18),
        color,
        hwmX: xOf(sc.hwm_ms),
        hwmMs: sc.hwm_ms,
        knots,
        path,
      }
    })

  const xTicks = [0, 0.2, 0.4, 0.6, 0.8, 1.0].map((r) => {
    const val = lo + r * span
    return { x: xOf(val), label: val.toFixed(1) }
  })
  const yTicks = isCcdf
    ? [100, 50, 10, 5, 1].map((val) => ({
        y: yOf(val),
        label: val === 10 ? '10%' : val === 5 ? '5%' : val === 1 ? '1%' : `${val}%`,
      }))
    : [0, 0.25, 0.5, 0.75, 1.0].map((r) => {
        const val = r * maxPct
        return { y: yOf(val), label: `${val.toFixed(0)}%` }
      })

  const hwmX = xOf(h.corun_hwm_ms)
  const p95X = xOf(h.corun_p95_ms)

  // 计算二维十字准星 (X 与当前 X 对应的各序列 Y 值)
  let crosshair: null | {
    xMs: number
    xLabel: string
    cx: number
    cy: number
    yVal: number
    yShort: string
    primaryLabel: string
    color: string
    xPillX: number
    yPillY: number
    boxX: number
    boxY: number
    boxW: number
    boxH: number
    points: Array<{ id: string; label: string; yVal: number; yFmt: string; cy: number; color: string; isPrimary: boolean }>
  } = null

  if (etpHoverMs.value !== null) {
    const t = etpHoverMs.value
    const cx = xOf(t)
    let soloVal = 0
    let corunVal = 0
    if (etpRenderStyle.value === 'hist') {
      const hitBin = h.bins.find((b) => t >= b.start_ms && t <= b.end_ms)
      soloVal = hitBin ? hitBin.solo_pct : 0
      corunVal = hitBin ? hitBin.corun_pct : 0
    } else {
      const leftBound = isCcdf ? 100 : 0
      const rightS = isCcdf ? ccdfMinPct : isCdf ? (soloKnots.length ? soloKnots[soloKnots.length - 1].y : 100) : 0
      const rightC = isCcdf ? ccdfMinPct : isCdf ? (corunKnots.length ? corunKnots[corunKnots.length - 1].y : 100) : 0
      soloVal = interpKnots(soloKnots, t, leftBound, rightS)
      corunVal = interpKnots(corunKnots, t, leftBound, rightC)
    }

    const rawPts = [
      {
        id: 'corun',
        label: isCcdf ? '多核 1-CDF' : isCdf ? '多核 CDF' : '多核占比',
        yVal: corunVal,
        yFmt: `${corunVal.toFixed(1)}%`,
        cy: yOf(corunVal),
        color: '#2b4c7e',
      },
      {
        id: 'solo',
        label: isCcdf ? '单核 1-CDF' : isCdf ? '单核 CDF' : '单核占比',
        yVal: soloVal,
        yFmt: `${soloVal.toFixed(1)}%`,
        cy: yOf(soloVal),
        color: '#3d6b66',
      },
      ...overlayCurves.slice(0, 2).map((ov) => {
        const ovVal = interpKnots(ov.knots, t, isCcdf ? 100 : 0, isCcdf ? 0.7 : isCdf ? 100 : 0)
        const cleanLbl = ov.label
          .replace(/^\d+\s*\/\/\s*/, '')
          .replace(/\s*[（(].*$/, '')
          .trim()
          .slice(0, 9)
        return {
          id: ov.id,
          label: cleanLbl || ov.label.slice(0, 8),
          yVal: ovVal,
          yFmt: `${ovVal.toFixed(1)}%`,
          cy: yOf(ovVal),
          color: ov.color,
        }
      }),
    ]

    let pool = rawPts
    if (etpRenderStyle.value === 'hist') {
      const nonZero = rawPts.filter((p) => p.yVal > 0.01)
      if (nonZero.length > 0) pool = nonZero
    }
    const targetSvgY = etpHoverSvgY.value ?? rawPts[0].cy
    let best = pool[0]
    let bestDist = Math.abs(best.cy - targetSvgY)
    for (const cand of pool) {
      const d = Math.abs(cand.cy - targetSvgY)
      if (d < bestDist) {
        best = cand
        bestDist = d
      }
    }

    const points = rawPts.map((p) => ({ ...p, isPrimary: p.id === best.id }))
    const boxW = 184
    const boxH = 22 + points.length * 14
    const boxX = cx + 12 + boxW > W - padR ? Math.max(padL + 4, cx - boxW - 12) : cx + 12
    const boxY = Math.min(padT + innerH - boxH - 4, Math.max(padT + 4, best.cy - boxH / 2))
    const xPillW = 80
    const xPillX = Math.min(W - padR - xPillW, Math.max(padL, cx - xPillW / 2))
    const yPillY = Math.min(padT + innerH - 15, Math.max(padT, best.cy - 7.5))

    crosshair = {
      xMs: t,
      xLabel: `${t.toFixed(2)}ms`,
      cx,
      cy: best.cy,
      yVal: best.yVal,
      yShort: `${best.yVal.toFixed(1)}%`,
      primaryLabel: best.label,
      color: best.color,
      xPillX,
      yPillY,
      boxX,
      boxY,
      boxW,
      boxH,
      points,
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
    lo,
    hi,
    span,
    bars,
    soloCurvePath: soloPts.join(' '),
    corunCurvePath: corunPts.join(' '),
    overlayCurves,
    xTicks,
    yTicks,
    soloMeanX: xOf(h.solo_mean_ms),
    corunP50X: xOf(h.corun_p50_ms),
    corunP95X: p95X,
    hwmX,
    hoverX: etpHoverMs.value !== null ? xOf(etpHoverMs.value) : null,
    crosshair,
    cursorAX: etpCursorA.value !== null ? xOf(etpCursorA.value) : null,
    cursorBX: etpCursorB.value !== null ? xOf(etpCursorB.value) : null,
  }
})

// ===== 02. 层级执行阶段与共享通道聚合剖面图 (Aggregate Icicle Profile + 联动贡献表) =====
interface AggregateNode {
  id: string
  parentId: string | null
  depth: number
  name: string
  category: string
  durMs: number
  sharePct: number
  stallPct: number
  startMs: number
  color: string
  note: string
}

const focusedAggId = ref<string>('root_uut')

const aggregateNodes = computed<AggregateNode[]>(() => {
  const h = etp.value
  const totalMax = Math.max(0.1, h.corun_hwm_ms)
  const soloMs = Math.min(totalMax, Math.max(0.01, h.solo_mean_ms))
  const rawOvh = Math.max(0, Number(h.overhead_mean_ms || 0))
  const syncOvhMs = Math.min(Math.max(0, totalMax - soloMs), rawOvh)
  const meanNetMs = Math.max(0, Math.min(totalMax - soloMs - syncOvhMs, h.corun_mean_ms - soloMs - syncOvhMs))
  const tailMs = Math.max(0, totalMax - soloMs - syncOvhMs - meanNetMs)

  const nodes: AggregateNode[] = [
    {
      id: 'root_uut',
      parentId: null,
      depth: 0,
      name: `${h.target_name} // T_max`,
      category: `实测单轮最大总耗时 T_max (${h.observed_rounds} 轮观测极大值)`,
      durMs: Number(totalMax.toFixed(3)),
      sharePct: 100,
      stallPct: Number((((totalMax - soloMs) / totalMax) * 100).toFixed(1)),
      startMs: 0,
      color: '#344963',
      note: 'T_max = T_solo + O_sync + ΔT_net + ΔT_tail（全部由三相配对实测直接相减所得，无模型估算拆分）',
    },
    {
      id: 'grp_compute',
      parentId: 'root_uut',
      depth: 1,
      name: 'Phase A // T_solo',
      category: '单核基线均值 (T_solo)',
      durMs: Number(soloMs.toFixed(3)),
      sharePct: Number(((soloMs / totalMax) * 100).toFixed(1)),
      stallPct: 0,
      startMs: 0,
      color: '#3d6b66',
      note: 'Phase A 后台核静默时测得的被测程序单独运行平均耗时',
    },
  ]

  let cursor = soloMs
  if (syncOvhMs > 0.001) {
    nodes.push({
      id: 'grp_sync',
      parentId: 'root_uut',
      depth: 1,
      name: 'Phase B − A // O_sync',
      category: '多线程空转同步开销 (O_sync)',
      durMs: Number(syncOvhMs.toFixed(3)),
      sharePct: Number(((syncOvhMs / totalMax) * 100).toFixed(1)),
      stallPct: 100,
      startMs: cursor,
      color: '#6b7c8f',
      note: 'Phase B 后台线程驻留空转与 Phase A 单核基线之差（剥离线程唤醒与屏障同步开销）',
    })
    cursor += syncOvhMs
  }

  nodes.push({
    id: 'grp_contention',
    parentId: 'root_uut',
    depth: 1,
    name: 'Phase C − B // ΔT_net',
    category: '多核并发净增延迟均值 (ΔT_net)',
    durMs: Number(meanNetMs.toFixed(3)),
    sharePct: Number(((meanNetMs / totalMax) * 100).toFixed(1)),
    stallPct: 100,
    startMs: cursor,
    color: '#2b4c7e',
    note: 'Phase C 多核并发平均耗时扣除单核基线与同步开销后的实测净增延迟均值',
  })
  cursor += meanNetMs

  nodes.push({
    id: 'grp_tail',
    parentId: 'root_uut',
    depth: 1,
    name: 'T_max − T_mean // ΔT_tail',
    category: '多轮最大耗时尾部波动 (ΔT_tail)',
    durMs: Number(tailMs.toFixed(3)),
    sharePct: Number(((tailMs / totalMax) * 100).toFixed(1)),
    stallPct: 100,
    startMs: cursor,
    color: '#7f3b36',
    note: '实测最大单轮耗时 T_max 超出多核并发均值 T_corun_mean 的尾部样本离散增量',
  })

  return nodes
})

const icicleSvg = computed(() => {
  const W = 640
  const rowH = 42
  const padL = 10
  const padR = 10
  const padT = 10
  const innerW = W - padL - padR
  const all = aggregateNodes.value
  const root = all.find((n) => n.id === focusedAggId.value) || all[0]
  const winStart = root.startMs
  const winDur = Math.max(0.01, root.durMs)

  const visible = all.filter(
    (n) => n.startMs + n.durMs > winStart + 0.0001 && n.startMs < winStart + winDur - 0.0001,
  )
  const rects = visible.map((n) => {
    const s = Math.max(winStart, n.startMs)
    const e = Math.min(winStart + winDur, n.startMs + n.durMs)
    const x = padL + ((s - winStart) / winDur) * innerW
    const w = Math.max(2, ((e - s) / winDur) * innerW - 1.5)
    const y = padT + n.depth * (rowH + 6)
    return {
      ...n,
      x,
      y,
      w,
      h: rowH,
      isFocused: n.id === focusedAggId.value,
    }
  })

  return { W, H: padT + 2 * (rowH + 6) + 8, rects, root }
})

// ===== 03. 多场景箱线图与 HWM 包络 SVG (带二维十字准星 X=ms, Y=场景分位) =====
const bpHoverMs = ref<number | null>(null)
const bpHoverRowIdx = ref<number | null>(null)

const boxplotSvg = computed(() => {
  const rows = props.profile.scenario_boxplots || []
  const W = 660
  const rowH = 29
  const padT = 28
  const padB = 30
  const padL = 196
  const padR = 112
  const H = padT + padB + rows.length * rowH
  const innerW = W - padL - padR
  const innerH = Math.max(1, rows.length * rowH)

  let minMs = etp.value.solo_min_ms * 0.9
  let maxMs = etp.value.corun_hwm_ms * 1.08
  for (const r of rows) {
    minMs = Math.min(minMs, r.min_ms * 0.94)
    maxMs = Math.max(maxMs, r.hwm_ms * 1.06)
  }
  const span = Math.max(1, maxMs - minMs)
  const xOf = (ms: number) => padL + Math.min(1, Math.max(0, (ms - minMs) / span)) * innerW

  const items = rows.map((r, idx) => {
    const cy = padT + idx * rowH + rowH / 2
    return {
      ...r,
      cy,
      xMin: xOf(r.min_ms),
      xQ1: xOf(r.q1_ms),
      xMed: xOf(r.median_ms),
      xQ3: xOf(r.q3_ms),
      xP95: xOf(r.p95_ms),
      xHwm: xOf(r.hwm_ms),
      isSelected: r.id === selectedScenarioId.value,
      shortLabel: r.label.length > 26 ? r.label.slice(0, 25) + '…' : r.label,
    }
  })

  const xTicks = [0, 0.25, 0.5, 0.75, 1.0].map((r) => {
    const v = minMs + r * span
    return { x: xOf(v), label: `${v.toFixed(1)}` }
  })

  let crosshair: null | {
    cx: number
    cy: number
    xLabel: string
    rowLabel: string
    medLabel: string
    hwmLabel: string
    boxX: number
    boxY: number
    boxW: number
    boxH: number
  } = null
  if (bpHoverMs.value !== null && bpHoverRowIdx.value !== null && items[bpHoverRowIdx.value]) {
    const row = items[bpHoverRowIdx.value]
    const cx = xOf(bpHoverMs.value)
    const boxW = 192
    const boxH = 48
    const boxX = cx + 10 + boxW > W - padR ? Math.max(padL + 4, cx - boxW - 10) : cx + 10
    const boxY = Math.min(padT + innerH - boxH - 2, Math.max(padT + 2, row.cy - boxH / 2))
    crosshair = {
      cx,
      cy: row.cy,
      xLabel: `${bpHoverMs.value.toFixed(2)} ms`,
      rowLabel: row.shortLabel.slice(0, 20),
      medLabel: `中位数 ${row.median_ms.toFixed(2)}ms`,
      hwmLabel: `Max ${row.hwm_ms.toFixed(2)}ms (${row.hwm_if.toFixed(2)}×)`,
      boxX,
      boxY,
      boxW,
      boxH,
    }
  }

  return { W, H, padL, padR, padT, padB, innerW, innerH, minMs, span, rowH, items, xTicks, crosshair }
})

function onBoxplotMove(ev: MouseEvent) {
  const svg = ev.currentTarget as SVGSVGElement
  const rect = svg.getBoundingClientRect()
  if (!rect.width || !rect.height || !boxplotSvg.value.items.length) return
  const vx = ((ev.clientX - rect.left) / rect.width) * boxplotSvg.value.W
  const vy = ((ev.clientY - rect.top) / rect.height) * boxplotSvg.value.H
  const rx = (vx - boxplotSvg.value.padL) / boxplotSvg.value.innerW
  const ry = vy - boxplotSvg.value.padT
  if (rx < 0 || rx > 1 || ry < 0 || ry > boxplotSvg.value.innerH) {
    bpHoverMs.value = null
    bpHoverRowIdx.value = null
    return
  }
  bpHoverMs.value = Number((boxplotSvg.value.minMs + rx * boxplotSvg.value.span).toFixed(2))
  bpHoverRowIdx.value = Math.min(
    boxplotSvg.value.items.length - 1,
    Math.max(0, Math.floor(ry / boxplotSvg.value.rowH)),
  )
}

function onBoxplotLeave() {
  bpHoverMs.value = null
  bpHoverRowIdx.value = null
}

// ===== 04. 多核同步执行时间线 (带缩放窗口 Zoom、平移 Pan 与跨五轨同步游标) =====
const tlZoomFactor = ref<number>(1)
const tlPanRatio = ref<number>(0) // 0..1
const tlHoverMs = ref<number | null>(null)
const tlCursorA = ref<number | null>(null)
const tlCursorB = ref<number | null>(null)

function focusTimelinePhase(phaseIdx: number | 'all') {
  const pbs = props.profile.core_swimlanes.phase_boundaries || []
  const total = Math.max(1, props.profile.core_swimlanes.total_window_ms)
  if (phaseIdx === 'all' || !pbs[phaseIdx]) {
    tlZoomFactor.value = 1
    tlPanRatio.value = 0
    return
  }
  const pb = pbs[phaseIdx]
  const dur = Math.max(0.5, pb.end_ms - pb.start_ms)
  const z = Math.min(6, Math.max(1.2, Number((total / dur).toFixed(2))))
  tlZoomFactor.value = z
  const maxStart = Math.max(0.01, total - total / z)
  tlPanRatio.value = Math.min(1, Math.max(0, pb.start_ms / maxStart))
}

const swimlaneSvg = computed(() => {
  const sw = props.profile.core_swimlanes
  const W = 940
  const padL = 142
  const padR = 22
  const padT = 36
  const trackH = 33
  const busH = 54
  const nTracks = sw.tracks.length
  const busTop = padT + nTracks * trackH + 12
  const H = busTop + busH + 28
  const innerW = W - padL - padR
  const totalMs = Math.max(1, sw.total_window_ms)

  const winDur = totalMs / Math.max(1, tlZoomFactor.value)
  const maxStart = Math.max(0, totalMs - winDur)
  const winStart = maxStart * Math.min(1, Math.max(0, tlPanRatio.value))
  const winEnd = winStart + winDur

  const xOf = (ms: number) => padL + Math.min(1, Math.max(0, (ms - winStart) / winDur)) * innerW
  const yBus = (pct: number) => busTop + busH - (Math.min(100, Math.max(0, pct)) / 100) * busH

  const primFill: Record<string, string> = {
    cache: '#3b5b85',
    memory: '#4a738c',
    row_buffer: '#7a6248',
    tlb: '#5c5b80',
    ss_ptr_chase: '#3d6b66',
    bus_coherency: '#3f6b75',
    tim_duty_mixer: '#486e6a',
    custom_c: '#526071',
  }

  const segColor = (seg: { state: string; primitive?: string }) => {
    if (seg.state === 'compute') return '#2b4c7e'
    if (seg.state === 'sched_ovh') return '#7b8794'
    if (seg.state === 'mem_stall') return '#6683a6'
    if (seg.state === 'tail_hwm') return '#7f3b36'
    if (seg.state === 'stressor_burst') return primFill[seg.primitive || 'cache'] || '#3b5b85'
    if (seg.state === 'duty_pause') return '#d5dde7'
    if (seg.state === 'daemon_parked') return '#9aa5b4'
    if (seg.state === 'barrier') return '#e5e9f0'
    return 'transparent'
  }

  const tracks = sw.tracks.map((tr, idx) => {
    const y0 = padT + idx * trackH
    const visibleSegs = tr.segments
      .filter((sg) => sg.end_ms > winStart && sg.start_ms < winEnd)
      .map((sg) => {
        const s = Math.max(winStart, sg.start_ms)
        const e = Math.min(winEnd, sg.end_ms)
        return {
          ...sg,
          x: xOf(s),
          w: Math.max(1.2, xOf(e) - xOf(s)),
          fill: segColor(sg),
        }
      })
    return {
      ...tr,
      y0,
      cy: y0 + trackH / 2,
      rects: visibleSegs,
    }
  })

  // 第 5 轨改为 100% 真实的并发活跃施压核数阶梯轨 (0 核 -> 空转校准 0 核 -> Phase C 激活施压核数)，绝不虚构总线瞬时饱和度曲线
  const bgTracks = sw.tracks.slice(1)
  const maxBgCap = Math.max(1, bgTracks.length)
  const activeBgAt = (t: number) =>
    bgTracks.reduce(
      (cnt, tr) =>
        cnt +
        (tr.segments.some((sg) => sg.state === 'stressor_burst' && t >= sg.start_ms && t < sg.end_ms)
          ? 1
          : 0),
      0,
    )
  const maxActiveBg =
    sw.active_bg_cores ??
    bgTracks.filter((tr) => tr.segments.some((sg) => sg.state === 'stressor_burst')).length
  const yCores = (c: number) =>
    busTop + busH - 5 - (Math.min(maxBgCap, Math.max(0, c)) / maxBgCap) * (busH - 12)

  const sampleN = 80
  const coreStepPts: Array<{ t_ms: number; cores: number }> = []
  for (let i = 0; i <= sampleN; i++) {
    const t = winStart + (i / sampleN) * winDur
    coreStepPts.push({ t_ms: t, cores: activeBgAt(t) })
  }
  const busLine = coreStepPts
    .map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(p.t_ms).toFixed(1)},${yCores(p.cores).toFixed(1)}`)
    .join(' ')
  const busArea = coreStepPts.length
    ? `${busLine} L${xOf(coreStepPts[coreStepPts.length - 1].t_ms).toFixed(1)},${(busTop + busH - 5).toFixed(1)} L${xOf(coreStepPts[0].t_ms).toFixed(1)},${(busTop + busH - 5).toFixed(1)} Z`
    : ''

  const ticks = [0, 0.2, 0.4, 0.6, 0.8, 1.0].map((r) => {
    const t = winStart + r * winDur
    return { x: xOf(t), label: `${t.toFixed(1)} ms` }
  })

  const phases = sw.phase_boundaries
    .filter((pb) => pb.end_ms > winStart && pb.start_ms < winEnd)
    .map((pb) => {
      const s = Math.max(winStart, pb.start_ms)
      const e = Math.min(winEnd, pb.end_ms)
      return {
        ...pb,
        x0: xOf(s),
        w: Math.max(8, xOf(e) - xOf(s)),
      }
    })

  let crosshair: null | {
    cx: number
    busCy: number
    xLabel: string
    busLabel: string
    cpu0State: string
    xPillX: number
    boxX: number
    boxY: number
    boxW: number
    boxH: number
  } = null
  if (tlHoverMs.value !== null && tlHoverMs.value >= winStart && tlHoverMs.value <= winEnd) {
    const t = tlHoverMs.value
    const cx = xOf(t)
    const curActiveC = activeBgAt(t)
    const busCy = yCores(curActiveC)
    const tr0 = sw.tracks[0]
    const seg0 = tr0?.segments.find((s) => t >= s.start_ms && t <= s.end_ms)
    const cpu0State = tr0 ? `${tr0.core_name}: ${seg0 ? seg0.label.slice(0, 16) : '空闲'}` : ''
    const boxW = 184
    const boxH = 48
    const boxX = cx + 12 + boxW > W - padR ? Math.max(padL + 4, cx - boxW - 12) : cx + 12
    const boxY = Math.max(padT + 4, busTop - boxH - 4)
    const xPillX = Math.min(W - padR - 80, Math.max(padL, cx - 40))
    crosshair = {
      cx,
      busCy,
      xLabel: `${t.toFixed(2)} ms`,
      busLabel: `${curActiveC} / ${maxBgCap} 核`,
      cpu0State,
      xPillX,
      boxX,
      boxY,
      boxW,
      boxH,
    }
  }

  return {
    W,
    H,
    padL,
    padR,
    padT,
    trackH,
    busTop,
    busH,
    innerW,
    winStart,
    winEnd,
    winDur,
    tracks,
    busLine,
    busArea,
    maxActiveBg,
    maxBgCap,
    satY: yCores(maxBgCap),
    ticks,
    phases,
    hoverX: tlHoverMs.value !== null && tlHoverMs.value >= winStart && tlHoverMs.value <= winEnd ? xOf(tlHoverMs.value) : null,
    crosshair,
    cursorAX: tlCursorA.value !== null && tlCursorA.value >= winStart && tlCursorA.value <= winEnd ? xOf(tlCursorA.value) : null,
    cursorBX: tlCursorB.value !== null && tlCursorB.value >= winStart && tlCursorB.value <= winEnd ? xOf(tlCursorB.value) : null,
  }
})

function onTimelineMove(ev: MouseEvent) {
  const svg = ev.currentTarget as SVGSVGElement
  const rect = svg.getBoundingClientRect()
  if (!rect.width) return
  const vx = ((ev.clientX - rect.left) / rect.width) * swimlaneSvg.value.W
  const ratio = (vx - swimlaneSvg.value.padL) / swimlaneSvg.value.innerW
  if (ratio < 0 || ratio > 1) {
    tlHoverMs.value = null
    return
  }
  tlHoverMs.value = Number((swimlaneSvg.value.winStart + ratio * swimlaneSvg.value.winDur).toFixed(2))
}

function onTimelineClick() {
  if (tlHoverMs.value === null) return
  if (tlCursorA.value === null || (tlCursorA.value !== null && tlCursorB.value !== null)) {
    tlCursorA.value = tlHoverMs.value
    tlCursorB.value = null
  } else {
    tlCursorB.value = tlHoverMs.value
  }
}

const timelineHoverReadout = computed(() => {
  const t = tlHoverMs.value
  if (t === null) return ''
  const sw = props.profile.core_swimlanes
  const states = sw.tracks
    .map((tr) => {
      const seg = tr.segments.find((s) => t >= s.start_ms && t <= s.end_ms)
      return `${tr.core_name}: ${seg ? seg.label.slice(0, 14) : 'Idle'}`
    })
    .join(' | ')
  const activeC = sw.tracks
    .slice(1)
    .filter((tr) => tr.segments.some((s) => s.state === 'stressor_burst' && t >= s.start_ms && t < s.end_ms))
    .length
  return `t = ${t.toFixed(2)} ms  ·  并发施压=${activeC}C  ·  ${states}`
})

const tlCaliperDelta = computed(() => {
  if (tlCursorA.value === null || tlCursorB.value === null) return null
  const diff = Math.abs(tlCursorB.value - tlCursorA.value)
  return { a: tlCursorA.value, b: tlCursorB.value, deltaMs: diff.toFixed(2) }
})

// ===== 05. 硬件争用事件率 × 致慢比回归与通道权威度视图 =====
const hemHoverIdx = ref<number | null>(null)

const hemRegSvg = computed(() => {
  const hc = props.profile?.hem_correlation
  if (!hc || !hc.points?.length) return null

  const W = 720
  const H = 252
  const padL = 54
  const padR = 24
  const padT = 26
  const padB = 38
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const pts = hc.points
  const xs = pts.map((p) => p.hem_rate_kev_ms)
  const ys = pts.flatMap((p) => [p.slowdown_if, p.hwm_if])

  const minX = 0
  const maxX = Math.max(10, Math.max(...xs, hc.regression?.saturation_knee_kev_ms || 0) * 1.12)
  const minY = Math.min(0.95, Math.min(...ys) * 0.94)
  const maxY = Math.max(minY + 0.5, Math.max(...ys) * 1.12)

  const xOf = (x: number) => padL + ((Math.min(maxX, Math.max(minX, x)) - minX) / Math.max(0.1, maxX - minX)) * innerW
  const yOf = (y: number) => padT + innerH - ((Math.min(maxY, Math.max(minY, y)) - minY) / Math.max(0.1, maxY - minY)) * innerH

  const reg = hc.regression || { slope: 0.01, intercept: 1.0, r_squared: 0, saturation_knee_kev_ms: maxX * 0.7 }
  const regX0 = minX
  const regX1 = maxX * 0.96
  const regY0 = reg.intercept + reg.slope * regX0
  const regY1 = reg.intercept + reg.slope * regX1

  const mappedPts = pts.map((p, idx) => ({
    ...p,
    idx,
    cx: xOf(p.hem_rate_kev_ms),
    cyMean: yOf(p.slowdown_if),
    cyHwm: yOf(p.hwm_if),
  }))

  const xTicks = [0, 0.25, 0.5, 0.75, 1.0].map((t) => {
    const v = minX + t * (maxX - minX)
    return { x: xOf(v), label: `${v.toFixed(1)}` }
  })
  const yTicks = [0, 0.25, 0.5, 0.75, 1.0].map((t) => {
    const v = minY + t * (maxY - minY)
    return { y: yOf(v), label: `${v.toFixed(2)}×` }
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
    reg,
    regLine: { x1: xOf(regX0), y1: yOf(regY0), x2: xOf(regX1), y2: yOf(regY1) },
    kneeX: xOf(reg.saturation_knee_kev_ms),
    pts: mappedPts,
    xTicks,
    yTicks,
    authorityBars: (hc.authority_bars || []).map((ab) => {
      const mx = Math.max(1, ...(hc.authority_bars || []).map((x) => x.combined_corun_rate))
      return {
        ...ab,
        soloPct: Math.min(100, (ab.victim_solo_rate / mx) * 100),
        injPct: Math.min(100, (ab.stressor_injected_rate / mx) * 100),
      }
    }),
  }
})

// 全屏放大检视弹窗
const fullscreenPane = ref<null | 'etp' | 'aggregate' | 'swimlane' | 'boxplot' | 'hem_reg'>(null)
</script>

<template>
  <div class="mc-viewer">
    <!-- 顶部六格纯粹描述性耗时分布统计（无预设参考线或及格/超限主观判定） -->
    <div class="inst-telemetry-bar">
      <div class="it-cell wide">
        <span class="it-lbl">受测程序与硬件平台</span>
        <strong class="it-val">{{ etp.target_name }}</strong>
        <small class="it-sub">{{ boardTitle || 'ARM64 多核处理器平台' }} · {{ etp.observed_rounds }} 轮实测样本</small>
      </div>
      <div class="it-cell">
        <span class="it-lbl">① 单核基线均值 (T<sub>solo</sub>)</span>
        <strong class="it-val">{{ etp.solo_mean_ms.toFixed(2) }} <small>ms</small></strong>
        <small class="it-sub">范围: {{ etp.solo_min_ms.toFixed(1) }}~{{ etp.solo_hwm_ms.toFixed(1) }} ms</small>
      </div>
      <div class="it-cell">
        <span class="it-lbl">② 多核并发均值 (T<sub>corun</sub>)</span>
        <strong class="it-val">{{ etp.corun_mean_ms.toFixed(2) }} <small>ms</small></strong>
        <small class="it-sub">平均减速比: <strong>{{ meanSlowdown.toFixed(2) }}×</strong></small>
      </div>
      <div class="it-cell">
        <span class="it-lbl">③ 中位数与高分位 (P50 / P95)</span>
        <strong class="it-val">{{ etp.corun_p50_ms.toFixed(1) }} / {{ etp.corun_p95_ms.toFixed(1) }} <small>ms</small></strong>
        <small class="it-sub">并发最快单轮: {{ etp.corun_min_ms.toFixed(2) }} ms</small>
      </div>
      <div
        class="it-cell hwm"
        title="当前采样轮次内观测到的单轮最大耗时（经验观测极大值）"
      >
        <span class="it-lbl">④ 实测最大耗时 (T<sub>max</sub>)</span>
        <strong class="it-val">{{ etp.corun_hwm_ms.toFixed(2) }} <small>ms</small></strong>
        <small class="it-sub">
          最大减速 <strong>{{ etp.hwm_slowdown_if.toFixed(2) }}×</strong> · 极差 {{ corunRangeMs.toFixed(1) }}ms
        </small>
      </div>
      <div class="it-cell">
        <span class="it-lbl">⑤ 并发净增延迟均值 (ΔT<sub>net</sub>)</span>
        <strong class="it-val">+{{ netDelayMeanMs.toFixed(2) }} <small>ms</small></strong>
        <small class="it-sub">
          相对基线 +{{ netDelayMeanPct }}% · 同步开销 {{ ovhMeanMs.toFixed(2) }}ms
        </small>
      </div>
    </div>

    <!-- 分层单图导航栏（默认聚焦单张 WCET 分布图，支持按需固定多张关联图表同屏对照） -->
    <div class="view-nav-bar">
      <span class="vn-prefix">视图层级：</span>
      <div
        v-for="pm in TIMING_PANE_META"
        :key="pm.key"
        class="vn-tab-chip"
        :class="{ active: activeSection === pm.key, pinned: isPanePinned(pm.key) }"
      >
        <button
          type="button"
          class="vn-main-btn"
          :class="{ active: activeSection === pm.key }"
          :title="pm.tip"
          @click="activeSection = pm.key"
        >
          {{ pm.label }}
        </button>
        <button
          type="button"
          class="vn-pin-btn"
          :class="{ on: isPanePinned(pm.key) }"
          :title="isPanePinned(pm.key) ? `取消固定「${pm.label}」` : `固定「${pm.label}」到下方对照区`"
          @click.stop="togglePinPane(pm.key)"
        >
          {{ isPanePinned(pm.key) ? '📌' : '⊕' }}
        </button>
      </div>

      <span class="vn-sep"></span>
      <button
        type="button"
        class="vn-split-btn"
        :class="{ active: activeSection === 'split' }"
        title="展开左侧多场景统计表并勾选多条分布曲线同图叠绘"
        @click="activeSection = 'split'"
      >
        场景表联动叠绘
      </button>

      <div class="vn-right-tools">
        <button
          v-if="activeSection !== 'split'"
          type="button"
          class="btn-dock-tool"
          :class="{ on: isPanePinned(activeSection) }"
          @click="togglePinPane(activeSection)"
        >
          {{ isPanePinned(activeSection) ? '📌 已固定对照' : '⊕ 固定当前图' }}
        </button>
        <label class="vn-chk"><input type="checkbox" v-model="showGridLines" /> 网格线</label>
        <label class="vn-chk" title="显示或隐藏单核均值 T_solo、P95 分位线与实测最大值 Max 统计标线"><input type="checkbox" v-model="showRefMarkers" /> 统计标线</label>
      </div>
    </div>

    <!-- ========================================================================= -->
    <!-- 模式 A: 左表右图同步对比台 -->
    <!-- ========================================================================= -->
    <div v-if="activeSection === 'split'" class="rvs-split-workbench">
      <!-- 左窗格：实测实验场景对比表 -->
      <div class="docked-pane left-table-pane">
        <div class="dock-titlebar">
          <span class="dt-title">多场景实测耗时分位与最大耗时对比表</span>
          <span class="dt-hint rvs-info-dot" data-hover-tip="勾选左侧复选框可在右图同时叠绘多条经验耗时分布曲线，对比不同并发配置下的耗时偏移。">操作提示</span>
        </div>
        <div class="dock-table-scroll">
          <table class="rvs-data-tbl">
            <thead>
              <tr>
                <th class="w-chk">叠绘</th>
                <th>测试场景 / 并发配置</th>
                <th class="num">并发均值 (ms)</th>
                <th class="num">实测最大 (ms)</th>
                <th class="num">净延迟 ΔT%</th>
                <th class="num">最大减速</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="sc in profile.scenario_boxplots"
                :key="sc.id"
                :class="{
                  active: selectedScenarioId === sc.id,
                  overlaid: overlayScenarioIds.includes(sc.id),
                }"
                :title="`${sc.label}\n最快=${sc.min_ms.toFixed(2)}ms | 中位数=${sc.median_ms.toFixed(2)}ms | 平均=${sc.mean_ms.toFixed(2)}ms | 最慢=${sc.hwm_ms.toFixed(2)}ms`"
                @click="selectedScenarioId = sc.id"
              >
                <td class="w-chk" @click.stop>
                  <input
                    type="checkbox"
                    :checked="overlayScenarioIds.includes(sc.id)"
                    @change="toggleScenarioOverlay(sc.id)"
                  />
                </td>
                <td class="sc-name-td">
                  <span
                    v-if="overlayScenarioIds.includes(sc.id)"
                    class="ov-dot"
                    :style="{
                      background: OVERLAY_COLORS[overlayScenarioIds.indexOf(sc.id) % OVERLAY_COLORS.length],
                    }"
                  ></span>
                  <strong>{{ sc.label }}</strong>
                </td>
                <td class="num">{{ sc.mean_ms.toFixed(2) }}</td>
                <td class="num hwm-txt">{{ sc.hwm_ms.toFixed(2) }}</td>
                <td class="num">{{ sc.channel_tag === 'SOLO' ? '基准 0%' : `+${sc.net_pct.toFixed(1)}%` }}</td>
                <td class="num"><strong>{{ sc.hwm_if.toFixed(2) }}×</strong></td>
              </tr>
            </tbody>
          </table>
        </div>

        <!-- 左下附带：当前聚焦阶段的层级耗时分解（默认折叠减负，点击按需展开） -->
        <details class="rvs-fold" style="border-width: 1px 0 0 0; border-radius: 0">
          <summary>
            <span class="rvs-fold-title">查看阶段耗时与争用贡献分解</span>
            <span class="rvs-fold-meta">{{ aggregateNodes.filter((n) => n.depth >= 1).length }} 个子节点</span>
          </summary>
          <div class="dock-table-scroll compact">
            <table class="rvs-data-tbl">
              <thead>
                <tr>
                  <th>执行阶段 / 争用通道节点</th>
                  <th class="num">耗时 (ms)</th>
                  <th style="width: 115px">占最大耗时比例</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="nd in aggregateNodes.filter((n) => n.depth >= 1)"
                  :key="nd.id"
                  :class="{ active: focusedAggId === nd.id }"
                  @click="focusedAggId = nd.id; splitRightTab = 'aggregate'"
                >
                  <td>
                    <span class="tree-indent" :style="{ paddingLeft: `${(nd.depth - 1) * 12}px` }">
                      {{ nd.depth === 2 ? '└ ' : '▸ ' }}{{ nd.category }}
                    </span>
                  </td>
                  <td class="num">{{ nd.durMs.toFixed(2) }}</td>
                  <td>
                    <div class="cell-meter">
                      <div class="cm-fill" :style="{ width: `${nd.sharePct}%`, background: nd.color }"></div>
                      <span>{{ nd.sharePct }}%</span>
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </details>
      </div>

      <!-- 右窗格：多标签交互图表画布 (支持切换 ETP分布 / 层级冰柱图 / 多场景箱线) -->
      <div class="docked-pane right-chart-pane">
        <div class="dock-titlebar">
          <div class="dock-tabs">
            <button type="button" :class="{ active: splitRightTab === 'etp' }" @click="splitRightTab = 'etp'">
              耗时分布直方图 &amp; 累积分布 CDF
            </button>
            <button type="button" :class="{ active: splitRightTab === 'aggregate' }" @click="splitRightTab = 'aggregate'">
              阶段耗时分解图
            </button>
            <button type="button" :class="{ active: splitRightTab === 'boxplot' }" @click="splitRightTab = 'boxplot'">
              多场景箱线对比图
            </button>
          </div>
          <button type="button" class="btn-dock-tool" @click="fullscreenPane = splitRightTab">
            ⊕ 全屏检视
          </button>
        </div>

        <!-- 右窗格内容 1: 交互式 ETP / 密度 / CDF + A/B 游标测距 -->
        <div v-if="splitRightTab === 'etp'" class="dock-canvas-body">
          <div class="chart-inspector-strip">
            <div class="cis-group">
              <span class="cis-lbl">曲线形态:</span>
              <button type="button" :class="{ active: etpRenderStyle === 'hist' }" @click="etpRenderStyle = 'hist'">直方+叠绘</button>
              <button type="button" :class="{ active: etpRenderStyle === 'density' }" @click="etpRenderStyle = 'density'">平滑密度</button>
              <button type="button" :class="{ active: etpRenderStyle === 'cdf' }" @click="etpRenderStyle = 'cdf'">累积 CDF</button>
              <button type="button" :class="{ active: etpRenderStyle === 'ccdf' }" @click="etpRenderStyle = 'ccdf'" title="对数坐标互补超越概率 P(T > t) = 1 - F(t)，放大检视 P95 / P99 长尾极值">尾部超越 1-CDF</button>
            </div>
            <div class="cis-group">
              <span class="cis-lbl">时间轴缩放:</span>
              <button type="button" :class="{ active: etpZoomPreset === 'full' }" @click="etpZoomPreset = 'full'">1× 全域</button>
              <button type="button" :class="{ active: etpZoomPreset === 'solo' }" @click="etpZoomPreset = 'solo'">单核区</button>
              <button type="button" :class="{ active: etpZoomPreset === 'corun' }" @click="etpZoomPreset = 'corun'">争用峰</button>
              <button type="button" :class="{ active: etpZoomPreset === 'tail' }" @click="etpZoomPreset = 'tail'">最大耗时区</button>
            </div>
            <div class="cis-readout">
              <template v-if="etpCaliperDelta">
                <strong>A={{ etpCaliperDelta.a }}ms | B={{ etpCaliperDelta.b }}ms | Δt={{ etpCaliperDelta.signedMs }}ms ({{ etpCaliperDelta.ratio }}×)</strong>
                <button type="button" class="btn-clr-cur" @click="clearEtpCursors">清除游标</button>
              </template>
              <template v-else-if="etpSvg.crosshair">
                <span>
                  十字准星 <strong>X = {{ etpSvg.crosshair.xMs.toFixed(2) }} ms</strong>
                  &nbsp;|&nbsp;
                  <template v-for="(pt, pi) in etpSvg.crosshair.points" :key="pt.id">
                    <span v-if="pi > 0"> · </span>
                    <strong :style="{ color: pt.color }">{{ pt.label }} Y = {{ pt.yFmt }}</strong>
                  </template>
                </span>
              </template>
              <template v-else>
                <span>提示：在图表上移动鼠标显示二维十字准星 (X, Y)，连续点击两点启用 A/B 时间差卡尺</span>
              </template>
            </div>
          </div>

          <div class="etp-plain-legend">
            <span><i class="epl-dot solo"></i><strong>绿色</strong> = 单核基线分布 (T<sub>solo</sub>)</span>
            <span><i class="epl-dot corun"></i><strong>蓝色</strong> = 多核并发耗时分布 (T<sub>corun</sub>)</span>
            <span><i class="epl-line max"></i><strong>虚线</strong> = P95 分位 ({{ etp.corun_p95_ms.toFixed(2) }}ms) · <strong>实线</strong> = 实测最大 T<sub>max</sub> ({{ etp.corun_hwm_ms.toFixed(2) }}ms)</span>
          </div>

          <svg
            :viewBox="`0 0 ${etpSvg.W} ${etpSvg.H}`"
            class="blueprint-svg interactive-svg"
            @mousemove="onEtpSvgMove"
            @mouseleave="onEtpSvgLeave"
            @click="onEtpSvgClick"
          >
            <rect :x="etpSvg.padL" :y="etpSvg.padT" :width="etpSvg.innerW" :height="etpSvg.innerH" fill="#f9fbfd" stroke="#c5ceda" />

            <template v-if="showGridLines">
              <g v-for="(yt, idx) in etpSvg.yTicks" :key="'sey-' + idx">
                <line :x1="etpSvg.padL" :y1="yt.y" :x2="etpSvg.W - etpSvg.padR" :y2="yt.y" stroke="#e3e8f0" />
                <text :x="etpSvg.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#526071" font-family="Consolas, monospace">{{ yt.label }}</text>
              </g>
              <g v-for="(xt, idx) in etpSvg.xTicks" :key="'sex-' + idx">
                <line :x1="xt.x" :y1="etpSvg.padT" :x2="xt.x" :y2="etpSvg.padT + etpSvg.innerH" stroke="#eaeff5" />
                <text :x="xt.x" :y="etpSvg.H - 10" text-anchor="middle" font-size="9.5" fill="#374151" font-family="Consolas, monospace">{{ xt.label }} ms</text>
              </g>
            </template>

            <!-- 直方柱模式 -->
            <g v-if="etpRenderStyle === 'hist'">
              <g v-for="b in etpSvg.bars" :key="b.bin_idx">
                <rect v-if="b.solo_count > 0" :x="b.x" :y="b.ySolo" :width="b.w" :height="b.hSolo" fill="rgba(61, 107, 102, 0.72)" stroke="#3d6b66" stroke-width="0.7" />
                <rect v-if="b.corun_count > 0" :x="b.x" :y="b.yCorun" :width="b.w" :height="b.hCorun" fill="rgba(43, 76, 126, 0.68)" stroke="#2b4c7e" stroke-width="0.7" />
              </g>
            </g>
            <!-- 密度 / CDF 主曲线 -->
            <g v-else>
              <path :d="etpSvg.soloCurvePath" fill="none" stroke="#3d6b66" stroke-width="2.1" />
              <path :d="etpSvg.corunCurvePath" fill="none" stroke="#2b4c7e" stroke-width="2.3" />
            </g>

            <!-- 左表勾选的多场景叠绘包络曲线 -->
            <g v-for="ov in etpSvg.overlayCurves" :key="ov.id">
              <path :d="ov.path" fill="none" :stroke="ov.color" stroke-width="1.7" stroke-dasharray="4 2" />
            </g>

            <!-- T_solo 均值、P95 分位数与实测最大耗时 T_max 客观统计线 -->
            <template v-if="showRefMarkers">
              <line :x1="etpSvg.soloMeanX" :y1="etpSvg.padT" :x2="etpSvg.soloMeanX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#3d6b66" stroke-width="1.3" stroke-dasharray="3 2" />
              <text :x="etpSvg.soloMeanX + 3" :y="etpSvg.padT + 11" font-size="9.0" font-weight="700" fill="#2d5450" font-family="Consolas, monospace">T_solo {{ etp.solo_mean_ms.toFixed(1) }}ms</text>
              <line v-if="Math.abs(etpSvg.hwmX - etpSvg.corunP95X) > 22" :x1="etpSvg.corunP95X" :y1="etpSvg.padT" :x2="etpSvg.corunP95X" :y2="etpSvg.padT + etpSvg.innerH" stroke="#2b4c7e" stroke-width="1.3" stroke-dasharray="4 3" />
              <text v-if="Math.abs(etpSvg.hwmX - etpSvg.corunP95X) > 22" :x="etpSvg.corunP95X - 3" :y="etpSvg.padT + 22" text-anchor="end" font-size="8.8" font-weight="700" fill="#2b4c7e" font-family="Consolas, monospace">P95 {{ etp.corun_p95_ms.toFixed(1) }}ms</text>
              <line :x1="etpSvg.hwmX" :y1="etpSvg.padT - 2" :x2="etpSvg.hwmX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#7f2d2a" stroke-width="1.8" />
              <text :x="etpSvg.hwmX - 3" :y="etpSvg.padT - 5" text-anchor="end" font-size="9.1" font-weight="700" fill="#7f2d2a" font-family="Consolas, monospace">Max {{ etp.corun_hwm_ms.toFixed(2) }}ms</text>
            </template>

            <!-- A/B 双游标测距带 -->
            <rect
              v-if="etpSvg.cursorAX !== null && etpSvg.cursorBX !== null"
              :x="Math.min(etpSvg.cursorAX, etpSvg.cursorBX)"
              :y="etpSvg.padT"
              :width="Math.abs(etpSvg.cursorBX - etpSvg.cursorAX)"
              :height="etpSvg.innerH"
              fill="rgba(43, 76, 126, 0.11)"
            />
            <line v-if="etpSvg.cursorAX !== null" :x1="etpSvg.cursorAX" :y1="etpSvg.padT" :x2="etpSvg.cursorAX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#2b4c7e" stroke-width="1.5" />
            <line v-if="etpSvg.cursorBX !== null" :x1="etpSvg.cursorBX" :y1="etpSvg.padT" :x2="etpSvg.cursorBX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#876240" stroke-width="1.5" />

            <!-- 二维十字准星 (X 轴竖线 + 对应曲线 Y(X) 横线 + 交点 + 浮动坐标读数盒) -->
            <g v-if="etpSvg.crosshair" style="pointer-events: none">
              <line :x1="etpSvg.crosshair.cx" :y1="etpSvg.padT" :x2="etpSvg.crosshair.cx" :y2="etpSvg.padT + etpSvg.innerH" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
              <line :x1="etpSvg.padL" :y1="etpSvg.crosshair.cy" :x2="etpSvg.W - etpSvg.padR" :y2="etpSvg.crosshair.cy" :stroke="etpSvg.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />

              <g v-for="pt in etpSvg.crosshair.points" :key="'ch-pt-' + pt.id">
                <circle v-if="pt.isPrimary" :cx="etpSvg.crosshair.cx" :cy="pt.cy" r="5.5" fill="rgba(255,255,255,0.9)" :stroke="pt.color" stroke-width="1.6" />
                <circle :cx="etpSvg.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 3.3 : 2.8" :fill="pt.color" stroke="#ffffff" stroke-width="0.9" />
              </g>

              <rect :x="etpSvg.crosshair.xPillX" :y="etpSvg.padT + etpSvg.innerH + 2" width="80" height="15" rx="2" fill="#1e293b" />
              <text :x="etpSvg.crosshair.xPillX + 40" :y="etpSvg.padT + etpSvg.innerH + 12.5" text-anchor="middle" font-size="8.8" font-weight="700" fill="#f8fafc" font-family="Consolas, monospace">X={{ etpSvg.crosshair.xLabel }}</text>

              <rect x="2" :y="etpSvg.crosshair.yPillY" :width="etpSvg.padL - 5" height="15" rx="2" :fill="etpSvg.crosshair.color" />
              <text :x="2 + (etpSvg.padL - 5) / 2" :y="etpSvg.crosshair.yPillY + 10.5" text-anchor="middle" font-size="8.5" font-weight="700" fill="#ffffff" font-family="Consolas, monospace">{{ etpSvg.crosshair.yShort }}</text>

              <rect :x="etpSvg.crosshair.boxX" :y="etpSvg.crosshair.boxY" :width="etpSvg.crosshair.boxW" :height="etpSvg.crosshair.boxH" rx="2.5" fill="rgba(255, 255, 255, 0.96)" stroke="#334155" stroke-width="1" />
              <text :x="etpSvg.crosshair.boxX + 7" :y="etpSvg.crosshair.boxY + 13.5" font-size="9.4" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">X = {{ etpSvg.crosshair.xMs.toFixed(2) }} ms</text>
              <g v-for="(pt, pi) in etpSvg.crosshair.points" :key="'ch-row-' + pt.id">
                <rect :x="etpSvg.crosshair.boxX + 7" :y="etpSvg.crosshair.boxY + 20 + pi * 14" width="6.5" height="6.5" rx="1" :fill="pt.color" />
                <text :x="etpSvg.crosshair.boxX + 17" :y="etpSvg.crosshair.boxY + 26.5 + pi * 14" font-size="9" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? pt.color : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
              </g>
            </g>
          </svg>

          <div class="ov-legend-bar" v-if="etpSvg.overlayCurves.length">
            <span class="ov-lbl">当前叠绘曲线：</span>
            <span v-for="ov in etpSvg.overlayCurves" :key="ov.id" class="ov-item">
              <i :style="{ background: ov.color }"></i>{{ ov.label }} (Max {{ ov.hwmMs.toFixed(2) }}ms)
            </span>
          </div>
        </div>

        <!-- 右窗格内容 2: 层级执行阶段与共享通道聚合冰柱图 (Aggregate Icicle Profile) -->
        <div v-else-if="splitRightTab === 'aggregate'" class="dock-canvas-body">
          <div class="chart-inspector-strip">
            <div class="cis-group">
              <span class="cis-lbl">当前聚焦节点:</span>
              <strong>{{ icicleSvg.root.name }} ({{ icicleSvg.root.durMs }} ms · {{ icicleSvg.root.sharePct }}%)</strong>
            </div>
            <button
              v-if="focusedAggId !== 'root_uut'"
              type="button"
              class="btn-clr-cur"
              @click="focusedAggId = 'root_uut'"
            >
              ↺ 还原根调用全景
            </button>
            <span v-else class="cis-tip">点击下方任意阶段色块可放大下钻该分支耗时构成</span>
          </div>

          <svg :viewBox="`0 0 ${icicleSvg.W} ${icicleSvg.H}`" class="blueprint-svg">
            <g
              v-for="rc in icicleSvg.rects"
              :key="rc.id"
              class="icicle-node"
              @click="focusedAggId = rc.id"
            >
              <rect
                :x="rc.x"
                :y="rc.y"
                :width="rc.w"
                :height="rc.h"
                :fill="rc.color"
                :opacity="rc.isFocused ? 0.96 : 0.85"
                stroke="#f7f9fb"
                stroke-width="1.2"
                rx="1.5"
              >
                <title>{{ rc.name }} ({{ rc.category }}): {{ rc.durMs }} ms ({{ rc.sharePct }}% of HWM) — {{ rc.note }}</title>
              </rect>
              <text
                v-if="rc.w > 54"
                :x="rc.x + 6"
                :y="rc.y + 15"
                font-size="9.5"
                font-weight="700"
                fill="#ffffff"
                font-family="Consolas, 'Microsoft YaHei', monospace"
              >
                {{ rc.category.slice(0, Math.floor(rc.w / 8)) }}
              </text>
              <text
                v-if="rc.w > 64"
                :x="rc.x + 6"
                :y="rc.y + 29"
                font-size="8.8"
                fill="#e2e8f0"
                font-family="Consolas, monospace"
              >
                {{ rc.durMs }}ms ({{ rc.sharePct }}%)
              </text>
            </g>
          </svg>
          <div class="agg-detail-strip">
            <strong>选中阶段说明：</strong>{{ icicleSvg.root.category }} — {{ icicleSvg.root.note }}
          </div>
        </div>

        <!-- 右窗格内容 3: 多场景箱线与 HWM 包络 -->
        <div v-else class="dock-canvas-body">
          <svg
            :viewBox="`0 0 ${boxplotSvg.W} ${boxplotSvg.H}`"
            class="blueprint-svg interactive-svg"
            @mousemove="onBoxplotMove"
            @mouseleave="onBoxplotLeave"
          >
            <rect :x="boxplotSvg.padL" :y="boxplotSvg.padT" :width="boxplotSvg.W - boxplotSvg.padL - boxplotSvg.padR" :height="boxplotSvg.H - boxplotSvg.padT - boxplotSvg.padB" fill="#f9fbfd" stroke="#c5ceda" />
            <g v-for="(xt, idx) in boxplotSvg.xTicks" :key="'sbx-' + idx">
              <line :x1="xt.x" :y1="boxplotSvg.padT" :x2="xt.x" :y2="boxplotSvg.H - boxplotSvg.padB" stroke="#e3e8f0" />
              <text :x="xt.x" :y="boxplotSvg.H - 9" text-anchor="middle" font-size="9.5" fill="#374151" font-family="Consolas, monospace">{{ xt.label }} ms</text>
            </g>
            <g v-for="it in boxplotSvg.items" :key="it.id" style="cursor: pointer" @click="selectedScenarioId = it.id">
              <rect
                v-if="it.isSelected"
                x="4"
                :y="it.cy - boxplotSvg.rowH / 2 + 1"
                :width="boxplotSvg.W - 8"
                :height="boxplotSvg.rowH - 2"
                fill="#e8eef6"
                opacity="0.55"
              />
              <text :x="boxplotSvg.padL - 7" :y="it.cy + 3.5" text-anchor="end" font-size="9.8" fill="#1f2937" font-weight="600" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ it.shortLabel }}</text>
              <line :x1="it.xMin" :y1="it.cy" :x2="it.xP95" :y2="it.cy" stroke="#526071" stroke-width="1.3" />
              <rect :x="it.xQ1" :y="it.cy - 6" :width="Math.max(3, it.xQ3 - it.xQ1)" height="12" :fill="it.channel_tag === 'SOLO' ? '#edf3f2' : '#eaeff6'" :stroke="it.channel_tag === 'SOLO' ? '#3d6b66' : '#2b4c7e'" stroke-width="1.2" />
              <line :x1="it.xMed" :y1="it.cy - 6" :x2="it.xMed" :y2="it.cy + 6" stroke="#1f2937" stroke-width="2" />
              <polygon :points="`${it.xHwm},${it.cy - 4.8} ${it.xHwm + 4.6},${it.cy} ${it.xHwm},${it.cy + 4.8} ${it.xHwm - 4.6},${it.cy}`" fill="#344963" />
              <text :x="boxplotSvg.W - boxplotSvg.padR + 7" :y="it.cy + 3.5" font-size="9.0" fill="#1f2937" font-weight="700" font-family="Consolas, monospace">{{ it.hwm_ms.toFixed(1) }}ms ({{ it.hwm_if.toFixed(2) }}×)</text>
            </g>
            <g v-if="boxplotSvg.crosshair" style="pointer-events: none">
              <line :x1="boxplotSvg.crosshair.cx" :y1="boxplotSvg.padT" :x2="boxplotSvg.crosshair.cx" :y2="boxplotSvg.H - boxplotSvg.padB" stroke="#334155" stroke-width="1.1" stroke-dasharray="3 2" />
              <line :x1="boxplotSvg.padL" :y1="boxplotSvg.crosshair.cy" :x2="boxplotSvg.W - boxplotSvg.padR" :y2="boxplotSvg.crosshair.cy" stroke="#2b4c7e" stroke-width="1.1" stroke-dasharray="3 2" />
              <circle :cx="boxplotSvg.crosshair.cx" :cy="boxplotSvg.crosshair.cy" r="3.6" fill="#2b4c7e" stroke="#ffffff" stroke-width="1" />
              <rect :x="boxplotSvg.crosshair.boxX" :y="boxplotSvg.crosshair.boxY" :width="boxplotSvg.crosshair.boxW" :height="boxplotSvg.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
              <text :x="boxplotSvg.crosshair.boxX + 7" :y="boxplotSvg.crosshair.boxY + 13" font-size="9.2" font-weight="700" fill="#0f172a" font-family="Consolas, monospace">X = {{ boxplotSvg.crosshair.xLabel }}</text>
              <text :x="boxplotSvg.crosshair.boxX + 7" :y="boxplotSvg.crosshair.boxY + 27" font-size="8.8" font-weight="700" fill="#2b4c7e" font-family="Consolas, 'Microsoft YaHei', monospace">Y = {{ boxplotSvg.crosshair.rowLabel }}</text>
              <text :x="boxplotSvg.crosshair.boxX + 7" :y="boxplotSvg.crosshair.boxY + 41" font-size="8.6" fill="#334155" font-family="Consolas, 'Microsoft YaHei', monospace">{{ boxplotSvg.crosshair.medLabel }} · {{ boxplotSvg.crosshair.hwmLabel }}</text>
            </g>
          </svg>
        </div>
      </div>
    </div>

    <!-- ========================================================================= -->
    <!-- 单图聚焦区（默认仅渲染 1 张主视图，下方可按需展开用户固定的对照图表）         -->
    <!-- ========================================================================= -->
    <div
      class="dual-view-grid single"
      v-if="activeSection === 'etp' || activeSection === 'boxplot'"
    >
      <div class="inst-pane" v-if="activeSection === 'etp'">
        <div class="dock-titlebar">
          <span class="dt-title">执行耗时分布（直方图 / 平滑密度 / 累积 CDF / 对数尾部超越 1-CDF）与双游标测距</span>
          <div class="dt-btns">
            <button type="button" class="btn-dock-tool" :class="{ on: isPanePinned('etp') }" @click="togglePinPane('etp')">
              {{ isPanePinned('etp') ? '📌 已固定' : '⊕ 固定对照' }}
            </button>
            <button type="button" class="btn-dock-tool" @click="fullscreenPane = 'etp'">⊕ 放大</button>
          </div>
        </div>
        <div class="pane-body">
          <div class="chart-inspector-strip">
            <div class="cis-group">
              <span class="cis-lbl">曲线形态:</span>
              <button type="button" :class="{ active: etpRenderStyle === 'hist' }" @click="etpRenderStyle = 'hist'">直方分布</button>
              <button type="button" :class="{ active: etpRenderStyle === 'density' }" @click="etpRenderStyle = 'density'">平滑密度</button>
              <button type="button" :class="{ active: etpRenderStyle === 'cdf' }" @click="etpRenderStyle = 'cdf'">累积 CDF</button>
              <button type="button" :class="{ active: etpRenderStyle === 'ccdf' }" @click="etpRenderStyle = 'ccdf'" title="对数坐标互补超越概率 P(T > t) = 1 - F(t)，放大检视 P95 / P99 长尾极值">尾部超越 1-CDF (Log)</button>
            </div>
            <div class="cis-group">
              <span class="cis-lbl">时间轴缩放:</span>
              <button type="button" :class="{ active: etpZoomPreset === 'full' }" @click="etpZoomPreset = 'full'">1× 全域</button>
              <button type="button" :class="{ active: etpZoomPreset === 'solo' }" @click="etpZoomPreset = 'solo'">单核区</button>
              <button type="button" :class="{ active: etpZoomPreset === 'corun' }" @click="etpZoomPreset = 'corun'">争用峰</button>
              <button type="button" :class="{ active: etpZoomPreset === 'tail' }" @click="etpZoomPreset = 'tail'">最大耗时区</button>
            </div>
            <div class="cis-readout">
              <template v-if="etpCaliperDelta">
                <strong>A={{ etpCaliperDelta.a }}ms | B={{ etpCaliperDelta.b }}ms | Δt={{ etpCaliperDelta.signedMs }}ms ({{ etpCaliperDelta.ratio }}×)</strong>
                <button type="button" class="btn-clr-cur" @click="clearEtpCursors">清除游标</button>
              </template>
              <template v-else-if="etpSvg.crosshair">
                <span>
                  十字准星 <strong>X = {{ etpSvg.crosshair.xMs.toFixed(2) }} ms</strong>
                  &nbsp;|&nbsp;
                  <template v-for="(pt, pi) in etpSvg.crosshair.points" :key="pt.id">
                    <span v-if="pi > 0"> · </span>
                    <strong :style="{ color: pt.color }">{{ pt.label }} Y = {{ pt.yFmt }}</strong>
                  </template>
                </span>
              </template>
              <template v-else>
                <span>移动鼠标读取 (X, Y) 坐标 · 点击两点启用 A/B 时间差卡尺</span>
              </template>
            </div>
          </div>

          <div class="etp-plain-legend">
            <span><i class="epl-dot solo"></i><strong>绿色</strong> = 单核基线 (T<sub>solo</sub>)</span>
            <span><i class="epl-dot corun"></i><strong>蓝色</strong> = 多核并发耗时 (T<sub>corun</sub>)</span>
            <span><i class="epl-line max"></i><strong>虚线</strong> = P95 分位 ({{ etp.corun_p95_ms.toFixed(2) }}ms) · <strong>实线</strong> = 实测最大 T<sub>max</sub> ({{ etp.corun_hwm_ms.toFixed(2) }}ms)</span>
          </div>

          <svg
            :viewBox="`0 0 ${etpSvg.W} ${etpSvg.H}`"
            class="blueprint-svg interactive-svg"
            @mousemove="onEtpSvgMove"
            @mouseleave="onEtpSvgLeave"
            @click="onEtpSvgClick"
          >
            <rect :x="etpSvg.padL" :y="etpSvg.padT" :width="etpSvg.innerW" :height="etpSvg.innerH" fill="#f9fbfd" stroke="#c5ceda" />
            <g v-if="showGridLines">
              <g v-for="(yt, idx) in etpSvg.yTicks" :key="'ey-' + idx">
                <line :x1="etpSvg.padL" :y1="yt.y" :x2="etpSvg.W - etpSvg.padR" :y2="yt.y" stroke="#e3e8f0" />
                <text :x="etpSvg.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#526071" font-family="Consolas, monospace">{{ yt.label }}</text>
              </g>
              <g v-for="(xt, idx) in etpSvg.xTicks" :key="'ex-' + idx">
                <line :x1="xt.x" :y1="etpSvg.padT" :x2="xt.x" :y2="etpSvg.padT + etpSvg.innerH" stroke="#eaeff5" />
                <text :x="xt.x" :y="etpSvg.H - 10" text-anchor="middle" font-size="9.5" fill="#374151" font-family="Consolas, monospace">{{ xt.label }} ms</text>
              </g>
            </g>
            <g v-if="etpRenderStyle === 'hist'">
              <g v-for="b in etpSvg.bars" :key="b.bin_idx">
                <rect v-if="b.solo_count > 0" :x="b.x" :y="b.ySolo" :width="b.w" :height="b.hSolo" fill="rgba(61, 107, 102, 0.72)" stroke="#3d6b66" stroke-width="0.7" />
                <rect v-if="b.corun_count > 0" :x="b.x" :y="b.yCorun" :width="b.w" :height="b.hCorun" fill="rgba(43, 76, 126, 0.68)" stroke="#2b4c7e" stroke-width="0.7" />
              </g>
            </g>
            <g v-else>
              <path :d="etpSvg.soloCurvePath" fill="none" stroke="#3d6b66" stroke-width="2.1" />
              <path :d="etpSvg.corunCurvePath" fill="none" stroke="#2b4c7e" stroke-width="2.3" />
            </g>
            <template v-if="showRefMarkers">
              <line :x1="etpSvg.soloMeanX" :y1="etpSvg.padT" :x2="etpSvg.soloMeanX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#3d6b66" stroke-width="1.3" stroke-dasharray="3 2" />
              <text :x="etpSvg.soloMeanX + 3" :y="etpSvg.padT + 11" font-size="9.0" font-weight="700" fill="#2d5450" font-family="Consolas, monospace">T_solo {{ etp.solo_mean_ms.toFixed(1) }}ms</text>
              <line v-if="Math.abs(etpSvg.hwmX - etpSvg.corunP95X) > 22" :x1="etpSvg.corunP95X" :y1="etpSvg.padT" :x2="etpSvg.corunP95X" :y2="etpSvg.padT + etpSvg.innerH" stroke="#2b4c7e" stroke-width="1.3" stroke-dasharray="4 3" />
              <text v-if="Math.abs(etpSvg.hwmX - etpSvg.corunP95X) > 22" :x="etpSvg.corunP95X - 3" :y="etpSvg.padT + 22" text-anchor="end" font-size="8.8" font-weight="700" fill="#2b4c7e" font-family="Consolas, monospace">P95 {{ etp.corun_p95_ms.toFixed(1) }}ms</text>
              <line :x1="etpSvg.hwmX" :y1="etpSvg.padT - 2" :x2="etpSvg.hwmX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#7f2d2a" stroke-width="1.8" />
              <text :x="etpSvg.hwmX - 3" :y="etpSvg.padT - 5" text-anchor="end" font-size="9.2" fill="#7f2d2a" font-weight="700" font-family="Consolas, monospace">Max {{ etp.corun_hwm_ms.toFixed(2) }}ms</text>
            </template>
            <rect
              v-if="etpSvg.cursorAX !== null && etpSvg.cursorBX !== null"
              :x="Math.min(etpSvg.cursorAX, etpSvg.cursorBX)"
              :y="etpSvg.padT"
              :width="Math.abs(etpSvg.cursorBX - etpSvg.cursorAX)"
              :height="etpSvg.innerH"
              fill="rgba(43, 76, 126, 0.11)"
            />
            <line v-if="etpSvg.cursorAX !== null" :x1="etpSvg.cursorAX" :y1="etpSvg.padT" :x2="etpSvg.cursorAX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#2b4c7e" stroke-width="1.5" />
            <line v-if="etpSvg.cursorBX !== null" :x1="etpSvg.cursorBX" :y1="etpSvg.padT" :x2="etpSvg.cursorBX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#876240" stroke-width="1.5" />
            <g v-if="etpSvg.crosshair" style="pointer-events: none">
              <line :x1="etpSvg.crosshair.cx" :y1="etpSvg.padT" :x2="etpSvg.crosshair.cx" :y2="etpSvg.padT + etpSvg.innerH" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
              <line :x1="etpSvg.padL" :y1="etpSvg.crosshair.cy" :x2="etpSvg.W - etpSvg.padR" :y2="etpSvg.crosshair.cy" :stroke="etpSvg.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
              <g v-for="pt in etpSvg.crosshair.points" :key="'sa-pt-' + pt.id">
                <circle :cx="etpSvg.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 3.8 : 2.8" :fill="pt.color" stroke="#ffffff" stroke-width="1" />
              </g>
              <rect :x="etpSvg.crosshair.boxX" :y="etpSvg.crosshair.boxY" :width="etpSvg.crosshair.boxW" :height="etpSvg.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
              <text :x="etpSvg.crosshair.boxX + 7" :y="etpSvg.crosshair.boxY + 13.5" font-size="9.4" font-weight="700" fill="#0f172a" font-family="Consolas, monospace">X = {{ etpSvg.crosshair.xMs.toFixed(2) }} ms</text>
              <g v-for="(pt, pi) in etpSvg.crosshair.points" :key="'sa-row-' + pt.id">
                <rect :x="etpSvg.crosshair.boxX + 7" :y="etpSvg.crosshair.boxY + 20 + pi * 14" width="6.5" height="6.5" rx="1" :fill="pt.color" />
                <text :x="etpSvg.crosshair.boxX + 17" :y="etpSvg.crosshair.boxY + 26.5 + pi * 14" font-size="9" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? pt.color : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
              </g>
            </g>
          </svg>
        </div>
      </div>

      <div class="inst-pane" v-if="activeSection === 'boxplot'">
        <div class="dock-titlebar">
          <span class="dt-title">多场景实测耗时分位箱线图 ([Min, Q1, P50, Q3, P95, ◆Max])</span>
          <div class="dt-btns">
            <button type="button" class="btn-dock-tool" :class="{ on: isPanePinned('boxplot') }" @click="togglePinPane('boxplot')">
              {{ isPanePinned('boxplot') ? '📌 已固定' : '⊕ 固定对照' }}
            </button>
            <button type="button" class="btn-dock-tool" @click="fullscreenPane = 'boxplot'">⊕ 放大</button>
          </div>
        </div>
        <div class="pane-body">
          <svg
            :viewBox="`0 0 ${boxplotSvg.W} ${boxplotSvg.H}`"
            class="blueprint-svg interactive-svg"
            @mousemove="onBoxplotMove"
            @mouseleave="onBoxplotLeave"
          >
            <rect :x="boxplotSvg.padL" :y="boxplotSvg.padT" :width="boxplotSvg.W - boxplotSvg.padL - boxplotSvg.padR" :height="boxplotSvg.H - boxplotSvg.padT - boxplotSvg.padB" fill="#f9fbfd" stroke="#c5ceda" />
            <g v-for="(xt, idx) in boxplotSvg.xTicks" :key="'bx-' + idx">
              <line :x1="xt.x" :y1="boxplotSvg.padT" :x2="xt.x" :y2="boxplotSvg.H - boxplotSvg.padB" stroke="#e3e8f0" />
              <text :x="xt.x" :y="boxplotSvg.H - 9" text-anchor="middle" font-size="9.5" fill="#374151" font-family="Consolas, monospace">{{ xt.label }} ms</text>
            </g>
            <g v-for="it in boxplotSvg.items" :key="it.id">
              <text :x="boxplotSvg.padL - 7" :y="it.cy + 3.5" text-anchor="end" font-size="9.8" fill="#1f2937" font-weight="600" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ it.shortLabel }}</text>
              <line :x1="it.xMin" :y1="it.cy" :x2="it.xP95" :y2="it.cy" stroke="#526071" stroke-width="1.3" />
              <rect :x="it.xQ1" :y="it.cy - 6" :width="Math.max(3, it.xQ3 - it.xQ1)" height="12" :fill="it.channel_tag === 'SOLO' ? '#edf3f2' : '#eaeff6'" :stroke="it.channel_tag === 'SOLO' ? '#3d6b66' : '#2b4c7e'" stroke-width="1.2" />
              <line :x1="it.xMed" :y1="it.cy - 6" :x2="it.xMed" :y2="it.cy + 6" stroke="#1f2937" stroke-width="2" />
              <polygon :points="`${it.xHwm},${it.cy - 4.8} ${it.xHwm + 4.6},${it.cy} ${it.xHwm},${it.cy + 4.8} ${it.xHwm - 4.6},${it.cy}`" fill="#344963" />
              <text :x="boxplotSvg.W - boxplotSvg.padR + 7" :y="it.cy + 3.5" font-size="9.0" fill="#1f2937" font-weight="700" font-family="Consolas, monospace">{{ it.hwm_ms.toFixed(1) }}ms ({{ it.hwm_if.toFixed(2) }}×)</text>
            </g>
            <g v-if="boxplotSvg.crosshair" style="pointer-events: none">
              <line :x1="boxplotSvg.crosshair.cx" :y1="boxplotSvg.padT" :x2="boxplotSvg.crosshair.cx" :y2="boxplotSvg.H - boxplotSvg.padB" stroke="#334155" stroke-width="1.1" stroke-dasharray="3 2" />
              <line :x1="boxplotSvg.padL" :y1="boxplotSvg.crosshair.cy" :x2="boxplotSvg.W - boxplotSvg.padR" :y2="boxplotSvg.crosshair.cy" stroke="#2b4c7e" stroke-width="1.1" stroke-dasharray="3 2" />
              <circle :cx="boxplotSvg.crosshair.cx" :cy="boxplotSvg.crosshair.cy" r="3.6" fill="#2b4c7e" stroke="#ffffff" stroke-width="1" />
              <rect :x="boxplotSvg.crosshair.boxX" :y="boxplotSvg.crosshair.boxY" :width="boxplotSvg.crosshair.boxW" :height="boxplotSvg.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
              <text :x="boxplotSvg.crosshair.boxX + 7" :y="boxplotSvg.crosshair.boxY + 13" font-size="9.2" font-weight="700" fill="#0f172a" font-family="Consolas, monospace">X = {{ boxplotSvg.crosshair.xLabel }}</text>
              <text :x="boxplotSvg.crosshair.boxX + 7" :y="boxplotSvg.crosshair.boxY + 27" font-size="8.8" font-weight="700" fill="#2b4c7e" font-family="Consolas, 'Microsoft YaHei', monospace">Y = {{ boxplotSvg.crosshair.rowLabel }}</text>
              <text :x="boxplotSvg.crosshair.boxX + 7" :y="boxplotSvg.crosshair.boxY + 41" font-size="8.6" fill="#334155" font-family="Consolas, 'Microsoft YaHei', monospace">{{ boxplotSvg.crosshair.medLabel }} · {{ boxplotSvg.crosshair.hwmLabel }}</text>
            </g>
          </svg>
        </div>
      </div>
    </div>

    <!-- 独立模块 02: 三相配对实测耗时构成图 + 实测明细表 -->
    <div v-if="activeSection === 'aggregate'" class="inst-pane">
      <div class="dock-titlebar">
        <span class="dt-title">三相配对实测耗时构成 (T_solo + O_sync + ΔT_net + ΔT_tail = T_max)</span>
        <button v-if="focusedAggId !== 'root_uut'" type="button" class="btn-dock-tool" @click="focusedAggId = 'root_uut'">
          ↺ 还原总耗时全景
        </button>
      </div>
      <div class="pane-body agg-split">
        <svg :viewBox="`0 0 ${icicleSvg.W} ${icicleSvg.H}`" class="blueprint-svg">
          <g v-for="rc in icicleSvg.rects" :key="rc.id" class="icicle-node" @click="focusedAggId = rc.id">
            <rect :x="rc.x" :y="rc.y" :width="rc.w" :height="rc.h" :fill="rc.color" stroke="#f7f9fb" stroke-width="1.2" rx="1.5" />
            <text v-if="rc.w > 50" :x="rc.x + 6" :y="rc.y + 15" font-size="9.5" font-weight="700" fill="#ffffff" font-family="Consolas, 'Microsoft YaHei', monospace">{{ rc.category.slice(0, Math.floor(rc.w / 8)) }}</text>
            <text v-if="rc.w > 60" :x="rc.x + 6" :y="rc.y + 29" font-size="8.8" fill="#e2e8f0" font-family="Consolas, monospace">{{ rc.durMs }}ms ({{ rc.sharePct }}%)</text>
          </g>
        </svg>
        <table class="rvs-data-tbl">
          <thead>
            <tr>
              <th>实测阶段项</th>
              <th>物理含义</th>
              <th class="num">实测时长 (ms)</th>
              <th style="width: 130px">占 T_max 比例</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="nd in aggregateNodes" :key="nd.id" :class="{ active: focusedAggId === nd.id }" @click="focusedAggId = nd.id">
              <td><code :style="{ paddingLeft: `${nd.depth * 14}px` }">{{ nd.name }}</code></td>
              <td>{{ nd.category }}</td>
              <td class="num">{{ nd.durMs.toFixed(3) }}</td>
              <td>
                <div class="cell-meter">
                  <div class="cm-fill" :style="{ width: `${nd.sharePct}%`, background: nd.color }"></div>
                  <span>{{ nd.sharePct }}%</span>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- MODULE 03: 三相配对各核实测时间线 -->
    <div class="inst-pane" v-if="activeSection === 'swimlane'">
      <div class="dock-titlebar">
        <span class="dt-title">
          三相配对执行时间线 (Phase A 单核基线 → Phase B 空转校准 → Phase C 多核并发)
        </span>
        <div class="dt-btns">
          <button type="button" class="btn-dock-tool" :class="{ on: tlZoomFactor === 1 }" @click="focusTimelinePhase('all')">1× 全窗口</button>
          <button type="button" class="btn-dock-tool" @click="focusTimelinePhase(0)">Phase I Solo</button>
          <button type="button" class="btn-dock-tool" @click="focusTimelinePhase(2)">Phase III 并发争用</button>
          <button type="button" class="btn-dock-tool" :class="{ on: tlZoomFactor === 2 }" @click="tlZoomFactor = 2">2×</button>
          <button type="button" class="btn-dock-tool" :class="{ on: tlZoomFactor === 4 }" @click="tlZoomFactor = 4">4×</button>
          <button type="button" class="btn-dock-tool" @click="fullscreenPane = 'swimlane'">⊕ 放大</button>
        </div>
      </div>

      <div class="pane-body">
        <div class="chart-inspector-strip">
          <div class="ph-legend">
            <span><i class="sw comp"></i>有效计算</span>
            <span><i class="sw stall"></i>共享存储停顿 ΔT</span>
            <span><i class="sw hwm"></i>尾部→HWM</span>
            <span><i class="sw burst"></i>后台干扰脉冲</span>
          </div>
          <div v-if="tlZoomFactor > 1" class="tl-pan-ctrl">
            <span>窗口平移 ({{ swimlaneSvg.winStart.toFixed(1) }}~{{ swimlaneSvg.winEnd.toFixed(1) }}ms):</span>
            <input type="range" min="0" max="1" step="0.02" v-model.number="tlPanRatio" />
          </div>
          <div class="cis-readout">
            <template v-if="tlCaliperDelta">
              <strong>游标 A={{ tlCaliperDelta.a }}ms | B={{ tlCaliperDelta.b }}ms | Δt={{ tlCaliperDelta.deltaMs }}ms</strong>
              <button type="button" class="btn-clr-cur" @click="tlCursorA = null; tlCursorB = null">清除</button>
            </template>
            <template v-else-if="timelineHoverReadout">
              <span>{{ timelineHoverReadout }}</span>
            </template>
            <template v-else>
              <span>移动鼠标跨五轨同步检视各核状态，点击两点测量区间 Δt</span>
            </template>
          </div>
        </div>

        <svg
          :viewBox="`0 0 ${swimlaneSvg.W} ${swimlaneSvg.H}`"
          class="blueprint-svg interactive-svg"
          @mousemove="onTimelineMove"
          @mouseleave="tlHoverMs = null"
          @click="onTimelineClick"
        >
          <g v-for="ph in swimlaneSvg.phases" :key="ph.id">
            <rect :x="ph.x0" y="6" :width="ph.w" height="20" fill="#eaeff5" stroke="#c5ceda" />
            <text :x="ph.x0 + ph.w / 2" y="19.5" text-anchor="middle" font-size="9.5" font-weight="700" fill="#1f2937" font-family="Consolas, 'Microsoft YaHei', sans-serif">
              {{ ph.title.slice(0, Math.max(6, Math.floor(ph.w / 7.5))) }}
            </text>
          </g>

          <g v-for="tr in swimlaneSvg.tracks" :key="tr.core_id">
            <rect x="4" :y="tr.y0" :width="swimlaneSvg.padL - 8" :height="swimlaneSvg.trackH - 3" fill="#eef2f6" stroke="#c5ceda" />
            <text x="10" :y="tr.y0 + 13" font-size="10.2" font-weight="700" fill="#1f2937" font-family="Consolas, monospace">
              {{ tr.core_name }} · {{ tr.utilization_pct }}%
            </text>
            <text x="10" :y="tr.y0 + 25" font-size="8.8" fill="#526071" font-family="Consolas, 'Microsoft YaHei', sans-serif">
              {{ tr.role.slice(0, 17) }}
            </text>

            <rect :x="swimlaneSvg.padL" :y="tr.y0" :width="swimlaneSvg.innerW" :height="swimlaneSvg.trackH - 3" fill="#f9fbfd" stroke="#c5ceda" />

            <g v-for="(sg, si) in tr.rects" :key="si">
              <rect v-if="sg.state !== 'idle'" :x="sg.x" :y="tr.y0 + 4" :width="sg.w" :height="swimlaneSvg.trackH - 11" :fill="sg.fill" rx="1">
                <title>{{ tr.core_name }} [{{ sg.start_ms }}~{{ sg.end_ms }} ms]: {{ sg.label }}</title>
              </rect>
              <text
                v-if="sg.w > 78 && sg.state !== 'idle' && sg.state !== 'barrier'"
                :x="sg.x + 5"
                :y="tr.y0 + 18.5"
                font-size="9"
                font-weight="700"
                :fill="sg.state === 'duty_pause' ? '#374151' : '#ffffff'"
                font-family="Consolas, 'Microsoft YaHei', sans-serif"
              >
                {{ sg.label.slice(0, Math.floor(sg.w / 6.2)) }}
              </text>
            </g>
          </g>

          <!-- 第 5 轨：并发活跃后台施压核数阶梯轨（基于实际配置阶段，零虚构总线饱和度） -->
          <rect x="4" :y="swimlaneSvg.busTop" :width="swimlaneSvg.padL - 8" :height="swimlaneSvg.busH" fill="#364152" />
          <text x="10" :y="swimlaneSvg.busTop + 20" font-size="9.6" font-weight="700" fill="#f1f5f9" font-family="Consolas, monospace">ACTIVE STRESSORS</text>
          <text x="10" :y="swimlaneSvg.busTop + 36" font-size="9.2" fill="#cbd5e1" font-family="Consolas, 'Microsoft YaHei', sans-serif">
            并发施压 {{ swimlaneSvg.maxActiveBg }} / {{ swimlaneSvg.maxBgCap }} 核
          </text>

          <rect :x="swimlaneSvg.padL" :y="swimlaneSvg.busTop" :width="swimlaneSvg.innerW" :height="swimlaneSvg.busH" fill="#f9fbfd" stroke="#c5ceda" />
          <path :d="swimlaneSvg.busArea" fill="rgba(43, 76, 126, 0.14)" />
          <path :d="swimlaneSvg.busLine" fill="none" stroke="#2b4c7e" stroke-width="1.9" />
          <line :x1="swimlaneSvg.padL" :y1="swimlaneSvg.satY" :x2="swimlaneSvg.W - swimlaneSvg.padR" :y2="swimlaneSvg.satY" stroke="#7f3b36" stroke-width="1.1" stroke-dasharray="4 3" />

          <g v-for="(tk, idx) in swimlaneSvg.ticks" :key="'st-' + idx">
            <line :x1="tk.x" :y1="swimlaneSvg.padT" :x2="tk.x" :y2="swimlaneSvg.busTop + swimlaneSvg.busH" stroke="rgba(197, 206, 218, 0.45)" stroke-dasharray="2 2" />
            <text :x="tk.x" :y="swimlaneSvg.H - 7" text-anchor="middle" font-size="9.5" fill="#374151" font-family="Consolas, monospace">{{ tk.label }}</text>
          </g>

          <!-- 跨五轨同步游标与 A/B 测距卡尺 -->
          <rect
            v-if="swimlaneSvg.cursorAX !== null && swimlaneSvg.cursorBX !== null"
            :x="Math.min(swimlaneSvg.cursorAX, swimlaneSvg.cursorBX)"
            :y="swimlaneSvg.padT"
            :width="Math.abs(swimlaneSvg.cursorBX - swimlaneSvg.cursorAX)"
            :height="swimlaneSvg.busTop + swimlaneSvg.busH - swimlaneSvg.padT"
            fill="rgba(43, 76, 126, 0.11)"
          />
          <line v-if="swimlaneSvg.cursorAX !== null" :x1="swimlaneSvg.cursorAX" :y1="swimlaneSvg.padT" :x2="swimlaneSvg.cursorAX" :y2="swimlaneSvg.busTop + swimlaneSvg.busH" stroke="#2b4c7e" stroke-width="1.6" />
          <line v-if="swimlaneSvg.cursorBX !== null" :x1="swimlaneSvg.cursorBX" :y1="swimlaneSvg.padT" :x2="swimlaneSvg.cursorBX" :y2="swimlaneSvg.busTop + swimlaneSvg.busH" stroke="#876240" stroke-width="1.6" />
          <g v-if="swimlaneSvg.crosshair" style="pointer-events: none">
            <line :x1="swimlaneSvg.crosshair.cx" :y1="swimlaneSvg.padT" :x2="swimlaneSvg.crosshair.cx" :y2="swimlaneSvg.busTop + swimlaneSvg.busH" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
            <line :x1="swimlaneSvg.padL" :y1="swimlaneSvg.crosshair.busCy" :x2="swimlaneSvg.W - swimlaneSvg.padR" :y2="swimlaneSvg.crosshair.busCy" stroke="#2b4c7e" stroke-width="1.15" stroke-dasharray="3 2" />
            <circle :cx="swimlaneSvg.crosshair.cx" :cy="swimlaneSvg.crosshair.busCy" r="4.2" fill="#2b4c7e" stroke="#ffffff" stroke-width="1.2" />
            <rect :x="swimlaneSvg.crosshair.xPillX" :y="swimlaneSvg.busTop + swimlaneSvg.busH + 3" width="80" height="14" rx="2" fill="#1e293b" />
            <text :x="swimlaneSvg.crosshair.xPillX + 40" :y="swimlaneSvg.busTop + swimlaneSvg.busH + 13" text-anchor="middle" font-size="8.8" font-weight="700" fill="#f8fafc" font-family="Consolas, monospace">X={{ swimlaneSvg.crosshair.xLabel }}</text>
            <rect :x="swimlaneSvg.crosshair.boxX" :y="swimlaneSvg.crosshair.boxY" :width="swimlaneSvg.crosshair.boxW" :height="swimlaneSvg.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
            <text :x="swimlaneSvg.crosshair.boxX + 7" :y="swimlaneSvg.crosshair.boxY + 13.5" font-size="9.2" font-weight="700" fill="#0f172a" font-family="Consolas, monospace">X = {{ swimlaneSvg.crosshair.xLabel }}</text>
            <text :x="swimlaneSvg.crosshair.boxX + 7" :y="swimlaneSvg.crosshair.boxY + 28" font-size="9" font-weight="700" fill="#2b4c7e" font-family="Consolas, 'Microsoft YaHei', monospace">活跃施压核 Y = {{ swimlaneSvg.crosshair.busLabel }}</text>
            <text :x="swimlaneSvg.crosshair.boxX + 7" :y="swimlaneSvg.crosshair.boxY + 41.5" font-size="8.6" fill="#334155" font-family="Consolas, 'Microsoft YaHei', monospace">{{ swimlaneSvg.crosshair.cpu0State }}</text>
          </g>
        </svg>
      </div>
    </div>

    <!-- MODULE 04: 硬件争用事件注入率 × 观测致慢比回归与通道权威度 -->
    <div class="inst-pane" v-if="activeSection === 'hem_reg' && hemRegSvg">
      <div class="dock-titlebar">
        <span class="dt-title">
          硬件共享资源争用事件率 (kEv/ms) × 观测致慢比线性回归与饱和拐点 (R² = {{ hemRegSvg.reg.r_squared.toFixed(3) }})
        </span>
        <div class="dt-btns">
          <button type="button" class="btn-dock-tool" :class="{ on: isPanePinned('hem_reg') }" @click="togglePinPane('hem_reg')">
            {{ isPanePinned('hem_reg') ? '📌 已固定' : '⊕ 固定对照' }}
          </button>
          <button type="button" class="btn-dock-tool" @click="fullscreenPane = 'hem_reg'">⊕ 放大</button>
        </div>
      </div>
      <div class="pane-body agg-split">
        <div>
          <div class="etp-plain-legend" style="margin-bottom: 6px">
            <span><i class="epl-dot corun"></i><strong>● 实心圆</strong> = 稳态平均减速 IF</span>
            <span><i class="epl-line max"></i><strong>◆ 菱形</strong> = 单轮最大减速 HWM</span>
            <span><strong>虚斜线</strong> = 回归拟合 (斜率 {{ hemRegSvg.reg.slope.toFixed(4) }}) · <strong>竖虚线</strong> = 带宽饱和拐点 {{ hemRegSvg.reg.saturation_knee_kev_ms }} kEv/ms</span>
          </div>
          <svg :viewBox="`0 0 ${hemRegSvg.W} ${hemRegSvg.H}`" class="blueprint-svg">
            <rect :x="hemRegSvg.padL" :y="hemRegSvg.padT" :width="hemRegSvg.innerW" :height="hemRegSvg.innerH" fill="#f9fbfd" stroke="#c5ceda" />
            <g v-for="(yt, yi) in hemRegSvg.yTicks" :key="'hy-' + yi">
              <line v-if="showGridLines" :x1="hemRegSvg.padL" :y1="yt.y" :x2="hemRegSvg.W - hemRegSvg.padR" :y2="yt.y" stroke="#e3e8f0" />
              <text :x="hemRegSvg.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#526071" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="(xt, xi) in hemRegSvg.xTicks" :key="'hx-' + xi">
              <line v-if="showGridLines" :x1="xt.x" :y1="hemRegSvg.padT" :x2="xt.x" :y2="hemRegSvg.padT + hemRegSvg.innerH" stroke="#eaeff5" />
              <text :x="xt.x" :y="hemRegSvg.H - 10" text-anchor="middle" font-size="9.5" fill="#374151" font-family="Consolas, monospace">{{ xt.label }} kEv/ms</text>
            </g>
            <!-- 饱和拐点线 -->
            <line :x1="hemRegSvg.kneeX" :y1="hemRegSvg.padT" :x2="hemRegSvg.kneeX" :y2="hemRegSvg.padT + hemRegSvg.innerH" stroke="#876240" stroke-width="1.3" stroke-dasharray="4 3" />
            <text :x="Math.min(hemRegSvg.W - hemRegSvg.padR - 4, hemRegSvg.kneeX + 5)" :y="hemRegSvg.padT + 13" font-size="9" font-weight="700" fill="#876240" font-family="Consolas, 'Microsoft YaHei', monospace">饱和拐点 {{ hemRegSvg.reg.saturation_knee_kev_ms }} kEv/ms</text>
            <!-- 线性回归线 -->
            <line :x1="hemRegSvg.regLine.x1" :y1="hemRegSvg.regLine.y1" :x2="hemRegSvg.regLine.x2" :y2="hemRegSvg.regLine.y2" stroke="#3d6b66" stroke-width="1.9" stroke-dasharray="5 3" />
            <!-- 样本点 (均值 → HWM 连杆) -->
            <g v-for="p in hemRegSvg.pts" :key="p.idx" @mouseenter="hemHoverIdx = p.idx" @mouseleave="hemHoverIdx = null">
              <line :x1="p.cx" :y1="p.cyMean" :x2="p.cx" :y2="p.cyHwm" stroke="#94a3b8" stroke-width="1.2" />
              <circle :cx="p.cx" :cy="p.cyMean" :r="hemHoverIdx === p.idx ? 5.2 : 4.0" fill="#2b4c7e" stroke="#ffffff" stroke-width="1" />
              <polygon :points="`${p.cx},${p.cyHwm - 4.4} ${p.cx + 4.4},${p.cyHwm} ${p.cx},${p.cyHwm + 4.4} ${p.cx - 4.4},${p.cyHwm}`" fill="#7f2d2a" stroke="#ffffff" stroke-width="0.9" />
              <title>{{ p.label }} ({{ p.active_cores }}C): 事件率={{ p.hem_rate_kev_ms }} kEv/ms | Mean={{ p.slowdown_if }}× | Max={{ p.hwm_if }}×</title>
            </g>
          </svg>
        </div>

        <table v-if="hemRegSvg.authorityBars.length" class="rvs-data-tbl">
          <thead>
            <tr>
              <th>共享硬件通道</th>
              <th class="num">单核速率</th>
              <th class="num">并发总速率</th>
              <th style="width: 120px">争用贡献权重</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="ab in hemRegSvg.authorityBars" :key="ab.channel_id">
              <td><strong>{{ ab.channel_name }}</strong></td>
              <td class="num">{{ ab.victim_solo_rate }} <small>{{ ab.unit }}</small></td>
              <td class="num"><strong>{{ ab.combined_corun_rate }}</strong> <small>{{ ab.unit }}</small></td>
              <td>
                <div class="cell-meter">
                  <div class="cm-fill" :style="{ width: `${ab.contribution_pct}%`, background: '#2b4c7e' }"></div>
                  <span>{{ ab.contribution_pct }}%</span>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- ===== 用户按需固定的时序对照图表区 ===== -->
    <div v-if="visiblePinnedPanes.length > 0" class="mc-pinned-tray">
      <div class="mcp-head">
        <span class="mcp-title">📌 已固定对照图表 ({{ visiblePinnedPanes.length }})</span>
        <div class="mcp-tools">
          <button
            v-if="visiblePinnedPanes.length >= 2"
            type="button"
            class="btn-dock-tool"
            :class="{ on: pinnedCols === 1 }"
            @click="pinnedCols = 1"
          >
            单列宽图
          </button>
          <button
            v-if="visiblePinnedPanes.length >= 2"
            type="button"
            class="btn-dock-tool"
            :class="{ on: pinnedCols === 2 }"
            @click="pinnedCols = 2"
          >
            双列并排
          </button>
          <button type="button" class="btn-dock-tool" @click="pinnedPanes = []">清空固定</button>
        </div>
      </div>

      <div class="mcp-grid" :class="{ 'cols-2': pinnedCols === 2 && visiblePinnedPanes.length >= 2 }">
        <div v-for="pk in visiblePinnedPanes" :key="'pin-' + pk" class="inst-pane">
          <div class="dock-titlebar">
            <span class="dt-title">📌 {{ paneLabelOf(pk) }}</span>
            <div class="dt-btns">
              <button type="button" class="btn-dock-tool" @click="activeSection = pk">设为主图</button>
              <button type="button" class="btn-dock-tool" @click="togglePinPane(pk)">✕ 取消</button>
            </div>
          </div>
          <div class="pane-body">
            <svg v-if="pk === 'etp'" :viewBox="`0 0 ${etpSvg.W} ${etpSvg.H}`" class="blueprint-svg">
              <rect :x="etpSvg.padL" :y="etpSvg.padT" :width="etpSvg.innerW" :height="etpSvg.innerH" fill="#f9fbfd" stroke="#c5ceda" />
              <g v-for="b in etpSvg.bars" :key="'pe-' + b.bin_idx">
                <rect v-if="b.solo_count > 0" :x="b.x" :y="b.ySolo" :width="b.w" :height="b.hSolo" fill="rgba(61, 107, 102, 0.72)" stroke="#3d6b66" stroke-width="0.6" />
                <rect v-if="b.corun_count > 0" :x="b.x" :y="b.yCorun" :width="b.w" :height="b.hCorun" fill="rgba(43, 76, 126, 0.68)" stroke="#2b4c7e" stroke-width="0.6" />
              </g>
              <line :x1="etpSvg.hwmX" :y1="etpSvg.padT" :x2="etpSvg.hwmX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#7f2d2a" stroke-width="1.8" />
              <line :x1="etpSvg.corunP95X" :y1="etpSvg.padT" :x2="etpSvg.corunP95X" :y2="etpSvg.padT + etpSvg.innerH" stroke="#2b4c7e" stroke-width="1.4" stroke-dasharray="4 3" />
            </svg>

            <svg v-else-if="pk === 'boxplot'" :viewBox="`0 0 ${boxplotSvg.W} ${boxplotSvg.H}`" class="blueprint-svg">
              <rect :x="boxplotSvg.padL" :y="boxplotSvg.padT" :width="boxplotSvg.W - boxplotSvg.padL - boxplotSvg.padR" :height="boxplotSvg.H - boxplotSvg.padT - boxplotSvg.padB" fill="#f9fbfd" stroke="#c5ceda" />
              <g v-for="(xt, idx) in boxplotSvg.xTicks" :key="'pbx-' + idx">
                <line :x1="xt.x" :y1="boxplotSvg.padT" :x2="xt.x" :y2="boxplotSvg.H - boxplotSvg.padB" stroke="#e3e8f0" />
                <text :x="xt.x" :y="boxplotSvg.H - 9" text-anchor="middle" font-size="9.5" fill="#374151" font-family="Consolas, monospace">{{ xt.label }} ms</text>
              </g>
              <g v-for="it in boxplotSvg.items" :key="'pb-' + it.id">
                <text :x="boxplotSvg.padL - 7" :y="it.cy + 3.5" text-anchor="end" font-size="9.6" fill="#1f2937" font-weight="600" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ it.shortLabel }}</text>
                <line :x1="it.xMin" :y1="it.cy" :x2="it.xP95" :y2="it.cy" stroke="#526071" stroke-width="1.3" />
                <rect :x="it.xQ1" :y="it.cy - 6" :width="Math.max(3, it.xQ3 - it.xQ1)" height="12" :fill="it.channel_tag === 'SOLO' ? '#edf3f2' : '#eaeff6'" :stroke="it.channel_tag === 'SOLO' ? '#3d6b66' : '#2b4c7e'" stroke-width="1.2" />
                <line :x1="it.xMed" :y1="it.cy - 6" :x2="it.xMed" :y2="it.cy + 6" stroke="#1f2937" stroke-width="2" />
                <polygon :points="`${it.xHwm},${it.cy - 4.8} ${it.xHwm + 4.6},${it.cy} ${it.xHwm},${it.cy + 4.8} ${it.xHwm - 4.6},${it.cy}`" fill="#344963" />
                <text :x="boxplotSvg.W - boxplotSvg.padR + 7" :y="it.cy + 3.5" font-size="9.0" fill="#1f2937" font-weight="700" font-family="Consolas, monospace">{{ it.hwm_if.toFixed(2) }}×</text>
              </g>
            </svg>

            <svg v-else-if="pk === 'swimlane'" :viewBox="`0 0 ${swimlaneSvg.W} ${swimlaneSvg.H}`" class="blueprint-svg">
              <g v-for="tr in swimlaneSvg.tracks" :key="'ps-' + tr.core_id">
                <rect x="4" :y="tr.y0" :width="swimlaneSvg.padL - 8" :height="swimlaneSvg.trackH - 3" fill="#eef2f6" stroke="#c5ceda" />
                <text x="10" :y="tr.y0 + 18" font-size="10" font-weight="700" fill="#1f2937" font-family="Consolas, monospace">{{ tr.core_name }} · {{ tr.utilization_pct }}%</text>
                <rect :x="swimlaneSvg.padL" :y="tr.y0" :width="swimlaneSvg.innerW" :height="swimlaneSvg.trackH - 3" fill="#f9fbfd" stroke="#c5ceda" />
                <g v-for="(sg, si) in tr.rects" :key="si">
                  <rect v-if="sg.state !== 'idle'" :x="sg.x" :y="tr.y0 + 4" :width="sg.w" :height="swimlaneSvg.trackH - 11" :fill="sg.fill" rx="1" />
                </g>
              </g>
              <rect :x="swimlaneSvg.padL" :y="swimlaneSvg.busTop" :width="swimlaneSvg.innerW" :height="swimlaneSvg.busH" fill="#f9fbfd" stroke="#c5ceda" />
              <path :d="swimlaneSvg.busArea" fill="rgba(43, 76, 126, 0.14)" />
              <path :d="swimlaneSvg.busLine" fill="none" stroke="#2b4c7e" stroke-width="1.9" />
            </svg>

            <svg v-else-if="pk === 'hem_reg' && hemRegSvg" :viewBox="`0 0 ${hemRegSvg.W} ${hemRegSvg.H}`" class="blueprint-svg">
              <rect :x="hemRegSvg.padL" :y="hemRegSvg.padT" :width="hemRegSvg.innerW" :height="hemRegSvg.innerH" fill="#f9fbfd" stroke="#c5ceda" />
              <line :x1="hemRegSvg.regLine.x1" :y1="hemRegSvg.regLine.y1" :x2="hemRegSvg.regLine.x2" :y2="hemRegSvg.regLine.y2" stroke="#3d6b66" stroke-width="1.8" stroke-dasharray="5 3" />
              <g v-for="p in hemRegSvg.pts" :key="'ph-' + p.idx">
                <line :x1="p.cx" :y1="p.cyMean" :x2="p.cx" :y2="p.cyHwm" stroke="#94a3b8" />
                <circle :cx="p.cx" :cy="p.cyMean" r="3.6" fill="#2b4c7e" />
                <polygon :points="`${p.cx},${p.cyHwm - 4} ${p.cx + 4},${p.cyHwm} ${p.cx},${p.cyHwm + 4} ${p.cx - 4},${p.cyHwm}`" fill="#7f2d2a" />
              </g>
            </svg>

            <svg v-else :viewBox="`0 0 ${icicleSvg.W} ${icicleSvg.H}`" class="blueprint-svg">
              <g v-for="rc in icicleSvg.rects" :key="'pa-' + rc.id">
                <rect :x="rc.x" :y="rc.y" :width="rc.w" :height="rc.h" :fill="rc.color" stroke="#f7f9fb" stroke-width="1.2" rx="1.5" />
                <text v-if="rc.w > 54" :x="rc.x + 6" :y="rc.y + 15" font-size="9.4" font-weight="700" fill="#ffffff" font-family="Consolas, 'Microsoft YaHei', monospace">{{ rc.category.slice(0, Math.floor(rc.w / 8)) }}</text>
                <text v-if="rc.w > 64" :x="rc.x + 6" :y="rc.y + 29" font-size="8.6" fill="#e2e8f0" font-family="Consolas, monospace">{{ rc.durMs }}ms ({{ rc.sharePct }}%)</text>
              </g>
            </svg>
          </div>
        </div>
      </div>
    </div>

    <!-- 全屏放大图表检视灯箱 -->
    <div v-if="fullscreenPane" class="fs-chart-mask" @click.self="fullscreenPane = null">
      <div class="fs-chart-dialog">
        <div class="dock-titlebar">
          <span class="dt-title">高清交互放大视图 ({{ fullscreenPane.toUpperCase() }})</span>
          <button type="button" class="btn-dock-tool" @click="fullscreenPane = null">✕ 关闭全屏</button>
        </div>
        <div class="fs-chart-body">
          <svg v-if="fullscreenPane === 'etp'" :viewBox="`0 0 ${etpSvg.W} ${etpSvg.H}`" class="blueprint-svg interactive-svg" @mousemove="onEtpSvgMove" @mouseleave="onEtpSvgLeave" @click="onEtpSvgClick">
            <rect :x="etpSvg.padL" :y="etpSvg.padT" :width="etpSvg.innerW" :height="etpSvg.innerH" fill="#f9fbfd" stroke="#c5ceda" />
            <g v-for="b in etpSvg.bars" :key="'fs-' + b.bin_idx">
              <rect v-if="b.solo_count > 0" :x="b.x" :y="b.ySolo" :width="b.w" :height="b.hSolo" fill="rgba(61, 107, 102, 0.72)" stroke="#3d6b66" />
              <rect v-if="b.corun_count > 0" :x="b.x" :y="b.yCorun" :width="b.w" :height="b.hCorun" fill="rgba(43, 76, 126, 0.70)" stroke="#2b4c7e" />
            </g>
            <path v-for="ov in etpSvg.overlayCurves" :key="ov.id" :d="ov.path" fill="none" :stroke="ov.color" stroke-width="1.8" stroke-dasharray="4 2" />
            <line :x1="etpSvg.hwmX" :y1="etpSvg.padT" :x2="etpSvg.hwmX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#7f2d2a" stroke-width="2" />
            <line :x1="etpSvg.corunP95X" :y1="etpSvg.padT" :x2="etpSvg.corunP95X" :y2="etpSvg.padT + etpSvg.innerH" stroke="#2b4c7e" stroke-width="1.5" stroke-dasharray="4 3" />
            <g v-if="etpSvg.crosshair" style="pointer-events: none">
              <line :x1="etpSvg.crosshair.cx" :y1="etpSvg.padT" :x2="etpSvg.crosshair.cx" :y2="etpSvg.padT + etpSvg.innerH" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
              <line :x1="etpSvg.padL" :y1="etpSvg.crosshair.cy" :x2="etpSvg.W - etpSvg.padR" :y2="etpSvg.crosshair.cy" :stroke="etpSvg.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
              <g v-for="pt in etpSvg.crosshair.points" :key="'fs-pt-' + pt.id">
                <circle :cx="etpSvg.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 3.8 : 2.8" :fill="pt.color" stroke="#ffffff" stroke-width="1" />
              </g>
              <rect :x="etpSvg.crosshair.boxX" :y="etpSvg.crosshair.boxY" :width="etpSvg.crosshair.boxW" :height="etpSvg.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
              <text :x="etpSvg.crosshair.boxX + 7" :y="etpSvg.crosshair.boxY + 13.5" font-size="9.4" font-weight="700" fill="#0f172a" font-family="Consolas, monospace">X = {{ etpSvg.crosshair.xMs.toFixed(2) }} ms</text>
              <g v-for="(pt, pi) in etpSvg.crosshair.points" :key="'fs-row-' + pt.id">
                <rect :x="etpSvg.crosshair.boxX + 7" :y="etpSvg.crosshair.boxY + 20 + pi * 14" width="6.5" height="6.5" rx="1" :fill="pt.color" />
                <text :x="etpSvg.crosshair.boxX + 17" :y="etpSvg.crosshair.boxY + 26.5 + pi * 14" font-size="9" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? pt.color : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
              </g>
            </g>
          </svg>
          <svg v-else-if="fullscreenPane === 'aggregate'" :viewBox="`0 0 ${icicleSvg.W} ${icicleSvg.H}`" class="blueprint-svg">
            <g v-for="rc in icicleSvg.rects" :key="'fs-' + rc.id" class="icicle-node" @click="focusedAggId = rc.id">
              <rect :x="rc.x" :y="rc.y" :width="rc.w" :height="rc.h" :fill="rc.color" stroke="#f7f9fb" stroke-width="1.2" />
              <text v-if="rc.w > 46" :x="rc.x + 6" :y="rc.y + 15" font-size="10" font-weight="700" fill="#ffffff">{{ rc.category }}</text>
              <text v-if="rc.w > 56" :x="rc.x + 6" :y="rc.y + 29" font-size="9" fill="#e2e8f0">{{ rc.durMs }}ms ({{ rc.sharePct }}%)</text>
            </g>
          </svg>
          <svg v-else-if="fullscreenPane === 'boxplot'" :viewBox="`0 0 ${boxplotSvg.W} ${boxplotSvg.H}`" class="blueprint-svg">
            <rect :x="boxplotSvg.padL" :y="boxplotSvg.padT" :width="boxplotSvg.W - boxplotSvg.padL - boxplotSvg.padR" :height="boxplotSvg.H - boxplotSvg.padT - boxplotSvg.padB" fill="#f9fbfd" stroke="#c5ceda" />
            <g v-for="it in boxplotSvg.items" :key="'fs-' + it.id">
              <text :x="boxplotSvg.padL - 7" :y="it.cy + 3.5" text-anchor="end" font-size="10" fill="#1f2937" font-weight="600">{{ it.shortLabel }}</text>
              <line :x1="it.xMin" :y1="it.cy" :x2="it.xP95" :y2="it.cy" stroke="#526071" stroke-width="1.4" />
              <rect :x="it.xQ1" :y="it.cy - 6" :width="Math.max(3, it.xQ3 - it.xQ1)" height="12" fill="#eaeff6" stroke="#2b4c7e" />
              <polygon :points="`${it.xHwm},${it.cy - 5} ${it.xHwm + 5},${it.cy} ${it.xHwm},${it.cy + 5} ${it.xHwm - 5},${it.cy}`" fill="#7f2d2a" />
            </g>
          </svg>
          <svg v-else-if="fullscreenPane === 'hem_reg' && hemRegSvg" :viewBox="`0 0 ${hemRegSvg.W} ${hemRegSvg.H}`" class="blueprint-svg">
            <rect :x="hemRegSvg.padL" :y="hemRegSvg.padT" :width="hemRegSvg.innerW" :height="hemRegSvg.innerH" fill="#f9fbfd" stroke="#c5ceda" />
            <g v-for="(yt, yi) in hemRegSvg.yTicks" :key="'fhy-' + yi">
              <line :x1="hemRegSvg.padL" :y1="yt.y" :x2="hemRegSvg.W - hemRegSvg.padR" :y2="yt.y" stroke="#e3e8f0" />
              <text :x="hemRegSvg.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#526071" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="(xt, xi) in hemRegSvg.xTicks" :key="'fhx-' + xi">
              <text :x="xt.x" :y="hemRegSvg.H - 10" text-anchor="middle" font-size="9.5" fill="#374151" font-family="Consolas, monospace">{{ xt.label }} kEv/ms</text>
            </g>
            <line :x1="hemRegSvg.kneeX" :y1="hemRegSvg.padT" :x2="hemRegSvg.kneeX" :y2="hemRegSvg.padT + hemRegSvg.innerH" stroke="#876240" stroke-width="1.3" stroke-dasharray="4 3" />
            <line :x1="hemRegSvg.regLine.x1" :y1="hemRegSvg.regLine.y1" :x2="hemRegSvg.regLine.x2" :y2="hemRegSvg.regLine.y2" stroke="#3d6b66" stroke-width="2" stroke-dasharray="5 3" />
            <g v-for="p in hemRegSvg.pts" :key="'fhp-' + p.idx">
              <line :x1="p.cx" :y1="p.cyMean" :x2="p.cx" :y2="p.cyHwm" stroke="#94a3b8" stroke-width="1.3" />
              <circle :cx="p.cx" :cy="p.cyMean" r="4.2" fill="#2b4c7e" stroke="#ffffff" stroke-width="1" />
              <polygon :points="`${p.cx},${p.cyHwm - 4.6} ${p.cx + 4.6},${p.cyHwm} ${p.cx},${p.cyHwm + 4.6} ${p.cx - 4.6},${p.cyHwm}`" fill="#7f2d2a" stroke="#ffffff" stroke-width="0.9" />
            </g>
          </svg>
          <svg v-else :viewBox="`0 0 ${swimlaneSvg.W} ${swimlaneSvg.H}`" class="blueprint-svg">
            <g v-for="tr in swimlaneSvg.tracks" :key="'fs-' + tr.core_id">
              <rect x="4" :y="tr.y0" :width="swimlaneSvg.padL - 8" :height="swimlaneSvg.trackH - 3" fill="#eef2f6" stroke="#c5ceda" />
              <text x="10" :y="tr.y0 + 18" font-size="10.5" font-weight="700" fill="#1f2937">{{ tr.core_name }}</text>
              <rect :x="swimlaneSvg.padL" :y="tr.y0" :width="swimlaneSvg.innerW" :height="swimlaneSvg.trackH - 3" fill="#f9fbfd" stroke="#c5ceda" />
              <rect v-for="(sg, si) in tr.rects" :key="si" :x="sg.x" :y="tr.y0 + 4" :width="sg.w" :height="swimlaneSvg.trackH - 11" :fill="sg.fill" />
            </g>
            <path :d="swimlaneSvg.busArea" fill="rgba(43, 76, 126, 0.14)" />
            <path :d="swimlaneSvg.busLine" fill="none" stroke="#2b4c7e" stroke-width="2" />
          </svg>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.mc-viewer { display: flex; flex-direction: column; gap: 9px; margin-bottom: 12px; }

/* 低眩光灰蓝遥测条 */
.inst-telemetry-bar {
  display: grid;
  grid-template-columns: 1.35fr 0.85fr 0.85fr 0.95fr 1.25fr 1.05fr;
  background: #eef2f7;
  border: 1px solid #c3cdd9;
  border-top: 2px solid var(--rvs-accent);
  border-radius: 2px;
  color: #1f2937;
}
@media (max-width: 1160px) { .inst-telemetry-bar { grid-template-columns: repeat(3, 1fr); } }
@media (max-width: 680px) { .inst-telemetry-bar { grid-template-columns: 1fr; } }
.it-cell { padding: 7px 11px; border-right: 1px solid #d2dbe6; display: flex; flex-direction: column; gap: 2px; justify-content: center; }
.it-cell:last-child { border-right: none; }
.it-lbl { font-family: 'Consolas', monospace; font-size: 9.5px; font-weight: 700; color: #526071; letter-spacing: 0.3px; }
.it-val { font-family: 'Consolas', 'Microsoft YaHei', monospace; font-size: 15.5px; font-weight: 700; color: #1f2937; font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.it-val small { font-size: 10.5px; color: #64748b; font-weight: 600; }
.it-sub { font-family: 'Consolas', 'Microsoft YaHei', monospace; font-size: 10px; color: #64748b; }
.it-cell.hwm .it-val { color: #7f2d2a; }
.it-cell.verdict.pass { background: #e9f2f0; }
.it-cell.verdict.pass .it-val { color: #2d5e56; }
.it-cell.verdict.pass .it-sub { color: #3d6b66; font-weight: 700; }
.it-cell.verdict.fail { background: #f4eae9; }
.it-cell.verdict.fail .it-val, .it-cell.verdict.fail .it-sub { color: #7f2d2a; font-weight: 700; }

.b-slider-row { display: flex; align-items: center; gap: 8px; margin-top: 2px; }
.b-slider-row input[type='range'] { flex: 1; accent-color: var(--rvs-accent); cursor: pointer; height: 5px; }
.b-slider-row strong { font-family: 'Consolas', monospace; font-size: 12.5px; color: var(--rvs-accent); min-width: 64px; text-align: right; }

/* 工程视图工作台导航栏 */
.view-nav-bar {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
  background: #e3e8ef;
  border: 1px solid #c3cdd9;
  padding: 4px 8px;
  border-radius: 2px;
}
.vn-prefix { font-family: 'Consolas', monospace; font-size: 10px; font-weight: 700; color: #475569; margin-right: 4px; }
.vn-tab-chip {
  display: inline-flex;
  align-items: stretch;
  border: 1px solid #c2cbd7;
  border-radius: 2px;
  overflow: hidden;
  background: #f6f8fb;
}
.vn-tab-chip.active {
  border-color: var(--rvs-accent);
}
.vn-tab-chip.pinned:not(.active) {
  border-color: #7c978e;
}
.vn-main-btn {
  background: transparent;
  border: none;
  color: #2b3440;
  padding: 3px 9px;
  font-size: 11px;
  font-weight: 700;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  cursor: pointer;
}
.vn-main-btn:hover { background: #ffffff; }
.vn-main-btn.active { background: var(--rvs-accent); color: #ffffff; }
.vn-pin-btn {
  background: rgba(255, 255, 255, 0.55);
  border: none;
  border-left: 1px solid rgba(148, 163, 184, 0.35);
  color: #64748b;
  padding: 2px 6px;
  font-size: 10px;
  cursor: pointer;
}
.vn-pin-btn:hover { background: #ffffff; color: var(--rvs-accent); }
.vn-pin-btn.on { background: #eaf3f0; color: var(--rvs-accent); font-weight: 700; }
.vn-sep { width: 1px; height: 16px; background: #c2cbd7; margin: 0 3px; }
.vn-split-btn {
  background: #f6f8fb;
  border: 1px solid #c2cbd7;
  color: #2b3440;
  padding: 3px 9px;
  border-radius: 2px;
  font-size: 11px;
  font-weight: 700;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  cursor: pointer;
}
.vn-split-btn:hover { background: #ffffff; border-color: #8b9bb0; }
.vn-split-btn.active { background: var(--rvs-accent); border-color: var(--rvs-accent); color: #ffffff; }
.vn-right-tools { margin-left: auto; display: flex; align-items: center; gap: 10px; font-size: 11px; color: #374151; font-weight: 600; }
.vn-chk { display: inline-flex; align-items: center; gap: 4px; cursor: pointer; }

.mc-pinned-tray {
  border: 1px solid #c3cdd9;
  border-top: 2px solid var(--rvs-accent);
  border-radius: 2px;
  background: #f4f7fa;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.mcp-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.mcp-title {
  font-size: 11.5px;
  font-weight: 700;
  color: #1f2937;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.mcp-tools { display: inline-flex; gap: 5px; }
.mcp-grid { display: grid; grid-template-columns: 1fr; gap: 10px; }
.mcp-grid.cols-2 { grid-template-columns: 1fr 1fr; }
@media (max-width: 1120px) { .mcp-grid.cols-2 { grid-template-columns: 1fr; } }

/* 左表右图同步分屏工作台 (Docked Panes) */
.rvs-split-workbench {
  display: grid;
  grid-template-columns: 440px 1fr;
  gap: 10px;
  align-items: stretch;
}
@media (max-width: 1180px) { .rvs-split-workbench { grid-template-columns: 1fr; } }

.docked-pane, .inst-pane {
  background: #f7f9fb;
  border: 1px solid #c3cdd9;
  border-radius: 2px;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.dock-titlebar {
  background: #dfe5ee;
  border-bottom: 1px solid #c3cdd9;
  padding: 5px 10px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  min-height: 31px;
}
.dt-title { font-family: 'Consolas', 'Microsoft YaHei', sans-serif; font-size: 10.5px; font-weight: 700; color: #1f2937; letter-spacing: 0.3px; }
.dt-hint { font-size: 10px; color: #526071; }
.dt-btns { display: flex; gap: 4px; flex-wrap: wrap; }
.btn-dock-tool {
  background: #f4f7fa;
  border: 1px solid #b5c0ce;
  color: #2b3440;
  font-size: 10.5px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 2px;
  cursor: pointer;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.btn-dock-tool:hover, .btn-dock-tool.on { background: var(--rvs-accent); border-color: var(--rvs-accent); color: #ffffff; }

.dock-tabs { display: flex; gap: 2px; margin: -5px 0 -6px -4px; }
.dock-tabs button {
  background: transparent;
  border: 1px solid transparent;
  border-bottom: none;
  padding: 5px 10px;
  font-size: 11px;
  font-weight: 700;
  color: #475569;
  cursor: pointer;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.dock-tabs button.active {
  background: #f7f9fb;
  border-color: #c3cdd9;
  border-top: 2px solid var(--rvs-accent);
  color: #1f2937;
}

.dock-subbar {
  background: #e6ebf2;
  border-top: 1px solid #c3cdd9;
  border-bottom: 1px solid #c3cdd9;
  padding: 4px 10px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 10px;
  font-weight: 700;
  color: #374151;
}

.dock-table-scroll { overflow-x: auto; overflow-y: auto; max-height: 215px; }
.dock-table-scroll.compact { max-height: 155px; }

/* 带行内进度条的斑马纹工程表格 */
.rvs-data-tbl { width: 100%; border-collapse: collapse; font-size: 11px; font-variant-numeric: tabular-nums; }
.rvs-data-tbl th, .rvs-data-tbl td { border-bottom: 1px solid #dde3ec; border-right: 1px solid #e6ebf2; padding: 4px 6px; text-align: left; }
.rvs-data-tbl thead th { position: sticky; top: 0; background: #eaeff5; color: #2b3440; font-weight: 700; font-size: 10px; white-space: nowrap; z-index: 1; }
.rvs-data-tbl tbody tr:nth-child(even) { background: #f2f5f9; }
.rvs-data-tbl tbody tr:hover { background: #e8eef6; cursor: pointer; }
.rvs-data-tbl tbody tr.active { background: #dce6f3; }
.rvs-data-tbl .w-chk { width: 32px; text-align: center; }
.rvs-data-tbl .num { text-align: right; font-family: 'Consolas', monospace; white-space: nowrap; }
.sc-name-td { display: flex; align-items: center; gap: 5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 155px; }
.ov-dot { width: 8px; height: 8px; border-radius: 1px; flex-shrink: 0; }

.cell-meter { position: relative; height: 14px; background: #e5eaf1; border: 1px solid #cbd4e0; border-radius: 1px; overflow: hidden; display: flex; align-items: center; }
.cm-fill { height: 100%; background: #4a6b94; opacity: 0.35; transition: width 0.2s; }
.cm-fill.solo { background: #3d6b66; }
.cm-fill.over { background: #8c4640; opacity: 0.42; }
.cell-meter span { position: absolute; right: 4px; font-family: 'Consolas', monospace; font-size: 9.5px; font-weight: 700; color: #1f2937; }
.tree-indent { font-family: 'Consolas', 'Microsoft YaHei', sans-serif; font-size: 10.5px; color: #1f2937; white-space: nowrap; }

.dock-canvas-body, .pane-body { padding: 8px 11px; display: flex; flex-direction: column; gap: 7px; }

/* 图表内部交互控制条 */
.chart-inspector-strip {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  background: #edf1f6;
  border: 1px solid #cfd7e2;
  padding: 4px 8px;
  border-radius: 2px;
  font-size: 10.5px;
}
.cis-group { display: inline-flex; align-items: center; gap: 3px; }
.cis-lbl { font-weight: 700; color: #475569; margin-right: 2px; }
.cis-group button, .btn-clr-cur {
  background: #fbfcfd;
  border: 1px solid #c2cbd7;
  color: #2b3440;
  font-size: 10px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 2px;
  cursor: pointer;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.cis-group button.active { background: var(--rvs-accent); border-color: var(--rvs-accent); color: #ffffff; }
.cis-readout { margin-left: auto; font-family: 'Consolas', 'Microsoft YaHei', monospace; font-size: 10.5px; color: #1f2937; display: flex; align-items: center; gap: 6px; }
.cis-tip { font-size: 10.5px; color: #526071; margin-left: auto; }
.tl-pan-ctrl { display: inline-flex; align-items: center; gap: 6px; font-family: 'Consolas', monospace; font-size: 10px; color: #374151; }
.tl-pan-ctrl input[type='range'] { width: 110px; accent-color: var(--rvs-accent); height: 4px; }

.interactive-svg { cursor: crosshair; }
.blueprint-svg { width: 100%; height: auto; display: block; }
.icicle-node { cursor: pointer; }
.icicle-node:hover rect { opacity: 1; stroke: #1f2937; }
.agg-detail-strip { background: #eef2f6; border: 1px solid #d2dbe6; padding: 5px 8px; border-radius: 2px; font-size: 11px; color: #374151; }
.agg-split { display: grid; grid-template-columns: 1.15fr 1fr; gap: 10px; align-items: start; }
@media (max-width: 1100px) { .agg-split { grid-template-columns: 1fr; } }

.ov-legend-bar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 10.5px; color: #374151; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.ov-lbl { font-weight: 700; color: #526071; }
.ov-item { display: inline-flex; align-items: center; gap: 4px; }
.ov-item i { width: 10px; height: 3px; display: inline-block; }

.dual-view-grid { display: grid; grid-template-columns: 1fr 1.06fr; gap: 10px; align-items: start; }
.dual-view-grid.single { grid-template-columns: 1fr; }
@media (max-width: 1160px) { .dual-view-grid { grid-template-columns: 1fr; } }

.ph-legend { display: flex; gap: 10px; flex-wrap: wrap; font-size: 10.5px; color: #374151; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; align-items: center; }
.sw { display: inline-block; width: 10px; height: 10px; margin-right: 4px; vertical-align: middle; border-radius: 1px; }
.sw.comp { background: var(--rvs-accent); }
.sw.stall { background: #6683a6; }
.sw.hwm { background: #7f3b36; }
.sw.burst { background: #3b5b85; }

.ok-txt { color: #2d5e56; font-weight: 700; }
.err-txt { color: #7f2d2a; font-weight: 700; }
.hwm-txt { color: #7f2d2a; font-weight: 700; }

.hem-split { display: grid; grid-template-columns: 430px 1fr; gap: 12px; align-items: start; }
@media (max-width: 1100px) { .hem-split { grid-template-columns: 1fr; } }
.bnd-tag { font-size: 9.5px; font-weight: 700; padding: 1px 5px; border-radius: 2px; background: #f3efe6; color: #6e522c; }
.bnd-tag.ok { background: #eaf2f0; color: #2d5e56; }

/* 全屏放大图表检视弹窗 */
.inst-telemetry-bar.four-cols {
  grid-template-columns: 1.35fr 1fr 1fr 1fr;
}
.etp-plain-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
  padding: 5px 9px;
  margin-bottom: 6px;
  background: #f1f5f9;
  border: 1px solid #d5dde8;
  border-radius: 2px;
  font-size: 11.5px;
  color: #334155;
}
.epl-dot {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 2px;
  vertical-align: middle;
  margin-right: 4px;
}
.epl-dot.solo {
  background: rgba(61, 107, 102, 0.85);
}
.epl-dot.corun {
  background: rgba(43, 76, 126, 0.82);
}
.epl-line.max {
  display: inline-block;
  width: 3px;
  height: 12px;
  background: #7f2d2a;
  vertical-align: middle;
  margin-right: 4px;
}
.fs-chart-mask { position: fixed; inset: 0; background: rgba(25, 31, 40, 0.78); z-index: 1300; display: flex; justify-content: center; align-items: center; padding: 20px; }
.fs-chart-dialog { width: 1260px; max-width: 96vw; background: #f7f9fb; border: 1px solid #9aa7b8; border-top: 2px solid var(--rvs-accent); border-radius: 2px; overflow: hidden; }
.fs-chart-body { padding: 14px 18px; background: #f7f9fb; }
</style>
