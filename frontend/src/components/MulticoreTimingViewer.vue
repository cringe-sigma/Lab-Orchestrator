<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import type { MulticoreTimingProfile } from '../api/client'

const props = defineProps<{
  profile: MulticoreTimingProfile
  boardTitle?: string
}>()

type PinnableTimingPane = 'etp' | 'boxplot' | 'swimlane' | 'aggregate' | 'hem'
type ViewerMode = PinnableTimingPane | 'split'
const activeSection = ref<ViewerMode>('etp')
const splitRightTab = ref<'etp' | 'aggregate' | 'boxplot'>('etp')
const etpRenderStyle = ref<'hist' | 'density' | 'cdf'>('hist')
const etpZoomPreset = ref<'full' | 'solo' | 'corun' | 'tail'>('full')
const showGridLines = ref(true)
const showRefMarkers = ref(true)

const TIMING_PANE_META: Array<{ key: PinnableTimingPane; label: string; tip: string }> = [
  { key: 'etp', label: 'WCET 耗时分布', tip: '单核隔离基线 T_solo 与多核并发争用 T_corun 耗时直方/密度/CDF 分布及双游标测距' },
  { key: 'boxplot', label: '多场景时限箱线图', tip: '各争用场景 [Min, Q1, P50, Q3, P95, ◆WCET_obs] 分位箱线与截止时限 D_max 余量对比' },
  { key: 'swimlane', label: '多核时序与总线轨', tip: '多核同步执行时间线泳道与共享互连总线/LLC 瞬时负载饱和度轨迹' },
  { key: 'aggregate', label: '阶段阻塞分解', tip: '被测任务各执行阶段与共享存储通道阻塞的层级聚合冰柱图及 HWM 贡献权重' },
  { key: 'hem', label: '硬件事件归因 (HEM)', tip: '硬件性能事件注入速率与实测最坏减速比相关性回归归因 (R²)' },
]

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
  return TIMING_PANE_META.find((m) => m.key === k)?.label || k
}

const budgetMult = ref<number>(props.profile?.etp_histogram?.default_budget_mult || 2.15)

watch(
  () => props.profile?.etp_histogram?.default_budget_mult,
  (v) => {
    if (v && v > 1.0) budgetMult.value = v
  },
)

const etp = computed(() => props.profile.etp_histogram)
const budgetMs = computed(() => Number((etp.value.solo_mean_ms * budgetMult.value).toFixed(3)))
const safetySlackMs = computed(() => Number((budgetMs.value - etp.value.corun_hwm_ms).toFixed(3)))
const safetySlackPct = computed(() =>
  Number(((safetySlackMs.value / Math.max(0.01, budgetMs.value)) * 100).toFixed(1)),
)
const budgetPassed = computed(() => safetySlackMs.value >= 0)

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
  let hi = Math.max(h.axis_max_ms, budgetMs.value * 1.06, h.corun_hwm_ms * 1.06)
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
    hi = Math.max(lo + 1.2, Math.max(h.corun_hwm_ms, budgetMs.value) * 1.05)
  }

  const span = Math.max(0.4, hi - lo)
  const isCdf = etpRenderStyle.value === 'cdf'

  let maxPct = isCdf ? 100 : 16
  if (!isCdf) {
    for (const b of h.bins) {
      maxPct = Math.max(maxPct, b.solo_pct, b.corun_pct)
    }
    maxPct *= 1.18
  }

  const xOf = (ms: number) => padL + Math.min(1, Math.max(0, (ms - lo) / span)) * innerW
  const yOf = (pct: number) => padT + innerH - (Math.min(maxPct, Math.max(0, pct)) / maxPct) * innerH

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
        overBudget: b.end_ms > budgetMs.value && b.corun_count > 0,
      }
    })

  // Solo / Co-Run 平滑折线或 CDF 累积曲线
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
    const valS = isCdf ? Math.min(100, accS) : b.solo_pct
    const valC = isCdf ? Math.min(100, accC) : b.corun_pct
    soloKnots.push({ t: b.center_ms, y: valS })
    corunKnots.push({ t: b.center_ms, y: valC })
    const ys = yOf(valS)
    const yc = yOf(valC)
    soloPts.push(`${soloPts.length === 0 ? 'M' : 'L'}${cx.toFixed(1)},${ys.toFixed(1)}`)
    corunPts.push(`${corunPts.length === 0 ? 'M' : 'L'}${cx.toFixed(1)},${yc.toFixed(1)}`)
  })

  // 左表勾选的场景分位叠绘曲线 (基于五数分位构造经验分布/CDF)
  const overlayCurves = (props.profile.scenario_boxplots || [])
    .filter((sc) => overlayScenarioIds.value.includes(sc.id))
    .map((sc, idx) => {
      const color = OVERLAY_COLORS[idx % OVERLAY_COLORS.length]
      const knots = isCdf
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
  const yTicks = [0, 0.25, 0.5, 0.75, 1.0].map((r) => {
    const val = r * maxPct
    return { y: yOf(val), label: `${val.toFixed(0)}%` }
  })

  const hwmX = xOf(h.corun_hwm_ms)
  const budgetX = xOf(budgetMs.value)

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
      const rightS = isCdf ? (soloKnots.length ? soloKnots[soloKnots.length - 1].y : 100) : 0
      const rightC = isCdf ? (corunKnots.length ? corunKnots[corunKnots.length - 1].y : 100) : 0
      soloVal = interpKnots(soloKnots, t, 0, rightS)
      corunVal = interpKnots(corunKnots, t, 0, rightC)
    }

    const rawPts = [
      {
        id: 'corun',
        label: isCdf ? '多核 CDF' : '多核占比',
        yVal: corunVal,
        yFmt: `${corunVal.toFixed(1)}%`,
        cy: yOf(corunVal),
        color: '#2b4c7e',
      },
      {
        id: 'solo',
        label: isCdf ? '单核 CDF' : '单核占比',
        yVal: soloVal,
        yFmt: `${soloVal.toFixed(1)}%`,
        cy: yOf(soloVal),
        color: '#3d6b66',
      },
      ...overlayCurves.slice(0, 2).map((ov) => {
        const ovVal = interpKnots(ov.knots, t, 0, isCdf ? 100 : 0)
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
    corunP95X: xOf(h.corun_p95_ms),
    hwmX,
    budgetX,
    bandX: Math.min(hwmX, budgetX),
    bandW: Math.abs(budgetX - hwmX),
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
  const totalHwm = Math.max(0.1, h.corun_hwm_ms)
  const soloCompute = Math.min(totalHwm * 0.85, h.solo_mean_ms)
  const meanStall = Math.max(0.05, h.corun_mean_ms - soloCompute)
  const tailSpread = Math.max(0.04, totalHwm - h.corun_mean_ms)

  const auth = props.profile.hem_correlation?.authority_bars || []
  const sumContrib = Math.max(1, auth.reduce((s, a) => s + (a.contribution_pct || 25), 0))

  const nodes: AggregateNode[] = [
    {
      id: 'root_uut',
      parentId: null,
      depth: 0,
      name: `${h.target_name} // root_invocation()`,
      category: '受测根任务总包络 (HWM)',
      durMs: Number(totalHwm.toFixed(3)),
      sharePct: 100,
      stallPct: Number((((totalHwm - soloCompute) / totalHwm) * 100).toFixed(1)),
      startMs: 0,
      color: '#344963',
      note: '完整单次受测调用高水位总耗时包络',
    },
    {
      id: 'grp_compute',
      parentId: 'root_uut',
      depth: 1,
      name: 'compute_core_pipeline()',
      category: '有效指令与本地缓存命中',
      durMs: Number(soloCompute.toFixed(3)),
      sharePct: Number(((soloCompute / totalHwm) * 100).toFixed(1)),
      stallPct: 0,
      startMs: 0,
      color: '#3d6b66',
      note: '单核隔离基线计算与 L1D/寄存器窗口推进耗时',
    },
    {
      id: 'grp_contention',
      parentId: 'root_uut',
      depth: 1,
      name: 'shared_mem_contention_stall()',
      category: '跨核共享存储争用阻塞 ΔT',
      durMs: Number(meanStall.toFixed(3)),
      sharePct: Number(((meanStall / totalHwm) * 100).toFixed(1)),
      stallPct: 100,
      startMs: soloCompute,
      color: '#2b4c7e',
      note: '由后台干扰守护引发的 LLC/DRAM/Bus/TLB 净排队停顿',
    },
    {
      id: 'grp_tail',
      parentId: 'root_uut',
      depth: 1,
      name: 'worst_case_tail_and_sync()',
      category: '最坏尾部抖动与屏障开销',
      durMs: Number(tailSpread.toFixed(3)),
      sharePct: Number(((tailSpread / totalHwm) * 100).toFixed(1)),
      stallPct: 100,
      startMs: soloCompute + meanStall,
      color: '#7f3b36',
      note: 'HWM 相对均值的尾部脉冲展宽与同步屏障边界',
    },
    // Depth 2 under compute
    {
      id: 'leaf_alu_l1',
      parentId: 'grp_compute',
      depth: 2,
      name: 'inner_window_alu_l1d()',
      category: 'L1D 命中与算术流水',
      durMs: Number((soloCompute * 0.62).toFixed(3)),
      sharePct: Number((((soloCompute * 0.62) / totalHwm) * 100).toFixed(1)),
      stallPct: 0,
      startMs: 0,
      color: '#487872',
      note: '核心内私有 L1 缓存命中计算段',
    },
    {
      id: 'leaf_solo_llc',
      parentId: 'grp_compute',
      depth: 2,
      name: 'working_set_llc_fetch()',
      category: '基线工作集缓存装填',
      durMs: Number((soloCompute * 0.38).toFixed(3)),
      sharePct: Number((((soloCompute * 0.38) / totalHwm) * 100).toFixed(1)),
      stallPct: 0,
      startMs: soloCompute * 0.62,
      color: '#57857f',
      note: '单核基线工作集常规装填耗时',
    },
  ]

  let cursor = soloCompute
  const chPalette = ['#2b4c7e', '#436891', '#5c5b80', '#7a6248']
  if (auth.length > 0) {
    auth.forEach((ab, idx) => {
      const ratio = (ab.contribution_pct || 25) / sumContrib
      const dMs = meanStall * ratio
      nodes.push({
        id: `leaf_ch_${ab.channel_id || idx}`,
        parentId: 'grp_contention',
        depth: 2,
        name: `${ab.channel_id || 'ch'}_stall()`,
        category: ab.channel_name,
        durMs: Number(dMs.toFixed(3)),
        sharePct: Number(((dMs / totalHwm) * 100).toFixed(1)),
        stallPct: 100,
        startMs: cursor,
        color: chPalette[idx % chPalette.length],
        note: `注入速率 ${ab.stressor_injected_rate} ${ab.unit} (贡献占争用停顿 ${ab.contribution_pct}%)`,
      })
      cursor += dMs
    })
  } else {
    nodes.push({
      id: 'leaf_ch_llc',
      parentId: 'grp_contention',
      depth: 2,
      name: 'llc_and_mc_queue_stall()',
      category: '共享 LLC 与主存队列阻塞',
      durMs: Number(meanStall.toFixed(3)),
      sharePct: Number(((meanStall / totalHwm) * 100).toFixed(1)),
      stallPct: 100,
      startMs: cursor,
      color: '#2b4c7e',
      note: '共享末级缓存缺失与内存控制器排队',
    })
  }

  nodes.push({
    id: 'leaf_tail_burst',
    parentId: 'grp_tail',
    depth: 2,
    name: 'mc_arbitration_tail_spike()',
    category: '总线仲裁高水位脉冲',
    durMs: Number(tailSpread.toFixed(3)),
    sharePct: Number(((tailSpread / totalHwm) * 100).toFixed(1)),
    stallPct: 100,
    startMs: soloCompute + meanStall,
    color: '#8c4640',
    note: '多核突发同相重叠引发的最坏尾部延迟 (HWM - Mean)',
  })

  return nodes
})

const icicleSvg = computed(() => {
  const W = 640
  const rowH = 38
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
    const y = padT + n.depth * (rowH + 4)
    return {
      ...n,
      x,
      y,
      w,
      h: rowH,
      isFocused: n.id === focusedAggId.value,
    }
  })

  return { W, H: padT + 3 * (rowH + 4) + 8, rects, root }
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
  let maxMs = Math.max(budgetMs.value * 1.08, etp.value.corun_hwm_ms * 1.08)
  for (const r of rows) {
    minMs = Math.min(minMs, r.min_ms * 0.94)
    maxMs = Math.max(maxMs, r.hwm_ms * 1.06)
  }
  const span = Math.max(1, maxMs - minMs)
  const xOf = (ms: number) => padL + Math.min(1, Math.max(0, (ms - minMs) / span)) * innerW

  const items = rows.map((r, idx) => {
    const cy = padT + idx * rowH + rowH / 2
    const slack = Number((budgetMs.value - r.hwm_ms).toFixed(2))
    return {
      ...r,
      cy,
      xMin: xOf(r.min_ms),
      xQ1: xOf(r.q1_ms),
      xMed: xOf(r.median_ms),
      xQ3: xOf(r.q3_ms),
      xP95: xOf(r.p95_ms),
      xHwm: xOf(r.hwm_ms),
      slack,
      overrun: slack < 0,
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

  return { W, H, padL, padR, padT, padB, innerW, innerH, minMs, span, rowH, items, xTicks, budgetX: xOf(budgetMs.value), crosshair }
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

  const pts = sw.bus_load_trace.filter((p) => p.t_ms >= winStart - winDur * 0.08 && p.t_ms <= winEnd + winDur * 0.08)
  const busPts = pts.length >= 2 ? pts : sw.bus_load_trace
  const busLine = busPts
    .map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(p.t_ms).toFixed(1)},${yBus(p.load_pct).toFixed(1)}`)
    .join(' ')
  const busArea = busPts.length
    ? `${busLine} L${xOf(busPts[busPts.length - 1].t_ms).toFixed(1)},${(busTop + busH).toFixed(1)} L${xOf(busPts[0].t_ms).toFixed(1)},${(busTop + busH).toFixed(1)} Z`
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

  const busKnots = sw.bus_load_trace.map((p) => ({ t: p.t_ms, y: p.load_pct }))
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
    const busVal = interpKnots(
      busKnots,
      t,
      busKnots.length ? busKnots[0].y : 0,
      busKnots.length ? busKnots[busKnots.length - 1].y : 0,
    )
    const busCy = yBus(busVal)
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
      busLabel: `${busVal.toFixed(1)}%`,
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
    satY: yBus(85),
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
  let busLoad = 0
  for (const bp of sw.bus_load_trace) {
    if (bp.t_ms <= t) busLoad = bp.load_pct
  }
  return `t = ${t.toFixed(2)} ms  ·  Bus=${busLoad.toFixed(0)}%  ·  ${states}`
})

const tlCaliperDelta = computed(() => {
  if (tlCursorA.value === null || tlCursorB.value === null) return null
  const diff = Math.abs(tlCursorB.value - tlCursorA.value)
  return { a: tlCursorA.value, b: tlCursorB.value, deltaMs: diff.toFixed(2) }
})

// ===== 05. HEM 事件速率 vs HWM 减速比相关性散点回归 SVG (带二维十字准星) =====
const hemHoverX = ref<number | null>(null)
const hemHoverSvgY = ref<number | null>(null)

const hemSvg = computed(() => {
  const hc = props.profile.hem_correlation
  const W = 450
  const H = 225
  const padL = 46
  const padR = 18
  const padT = 18
  const padB = 34
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const xs = hc.points.map((p) => p.hem_rate_kev_ms)
  const ys = hc.points.map((p) => p.hwm_if)
  const minX = 0
  const maxX = Math.max(135, ...xs) * 1.08
  const minY = 0.92
  const maxY = Math.max(2.1, ...ys) * 1.1

  const xOf = (v: number) => padL + ((v - minX) / (maxX - minX)) * innerW
  const yOf = (v: number) => padT + innerH - ((v - minY) / (maxY - minY)) * innerH

  const reg = hc.regression
  const xStart = minX + 8
  const xEnd = Math.min(maxX * 0.96, reg.saturation_knee_kev_ms * 1.12)
  const yStart = Math.max(minY, Math.min(maxY, reg.slope * xStart + reg.intercept))
  const yEnd = Math.max(minY, Math.min(maxY, reg.slope * xEnd + reg.intercept))

  const xTicks = [0, 0.25, 0.5, 0.75, 1.0].map((r) => {
    const v = minX + r * (maxX - minX)
    return { x: xOf(v), label: v.toFixed(0) }
  })
  const yTicks = [0, 0.33, 0.66, 1.0].map((r) => {
    const v = minY + r * (maxY - minY)
    return { y: yOf(v), label: `${v.toFixed(2)}×` }
  })

  const dots = hc.points.map((pt) => ({
    ...pt,
    cx: xOf(pt.hem_rate_kev_ms),
    cy: yOf(pt.hwm_if),
    color:
      pt.channel_tag === 'SOLO'
        ? '#3d6b66'
        : pt.channel_tag.includes('COUPLED')
          ? '#7f3b36'
          : pt.active_cores >= 2
            ? '#2b4c7e'
            : '#876240',
  }))

  let crosshair: null | {
    cx: number
    cy: number
    xLabel: string
    yLabel: string
    subLabel: string
    color: string
    boxX: number
    boxY: number
    boxW: number
    boxH: number
  } = null

  if (hemHoverX.value !== null) {
    const rawCx = xOf(hemHoverX.value)
    const rawCy = hemHoverSvgY.value ?? padT + innerH / 2
    let snappedDot: (typeof dots)[number] | null = null
    let bestD = 18
    for (const d of dots) {
      const dist = Math.hypot(d.cx - rawCx, d.cy - rawCy)
      if (dist < bestD) {
        bestD = dist
        snappedDot = d
      }
    }
    const xVal = snappedDot ? snappedDot.hem_rate_kev_ms : hemHoverX.value
    const clampedXForReg = Math.min(xEnd, Math.max(0, xVal))
    const regYVal = Math.max(minY, Math.min(maxY, reg.slope * clampedXForReg + reg.intercept))
    const yVal = snappedDot ? snappedDot.hwm_if : regYVal
    const cx = xOf(xVal)
    const cy = yOf(yVal)
    const boxW = 166
    const boxH = 44
    const boxX = cx + 10 + boxW > W - padR ? Math.max(padL + 4, cx - boxW - 10) : cx + 10
    const boxY = Math.min(padT + innerH - boxH - 4, Math.max(padT + 4, cy - boxH / 2))
    crosshair = {
      cx,
      cy,
      xLabel: `${xVal.toFixed(1)} kEv/ms`,
      yLabel: `${yVal.toFixed(2)}×`,
      subLabel: snappedDot ? snappedDot.label.slice(0, 18) : '回归拟合曲线 Y(X)',
      color: snappedDot ? snappedDot.color : '#2b4c7e',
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
    padB,
    innerW,
    innerH,
    minX,
    maxX,
    dots,
    regLine: { x1: xOf(xStart), y1: yOf(yStart), x2: xOf(xEnd), y2: yOf(yEnd) },
    kneeX: xOf(reg.saturation_knee_kev_ms),
    xTicks,
    yTicks,
    crosshair,
  }
})

function onHemMove(ev: MouseEvent) {
  const svg = ev.currentTarget as SVGSVGElement
  const rect = svg.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  const vx = ((ev.clientX - rect.left) / rect.width) * hemSvg.value.W
  const vy = ((ev.clientY - rect.top) / rect.height) * hemSvg.value.H
  const rx = (vx - hemSvg.value.padL) / hemSvg.value.innerW
  if (rx < 0 || rx > 1) {
    hemHoverX.value = null
    hemHoverSvgY.value = null
    return
  }
  hemHoverX.value = hemSvg.value.minX + rx * (hemSvg.value.maxX - hemSvg.value.minX)
  hemHoverSvgY.value = vy
}

function onHemLeave() {
  hemHoverX.value = null
  hemHoverSvgY.value = null
}

// 全屏放大检视弹窗
const fullscreenPane = ref<null | 'etp' | 'aggregate' | 'swimlane' | 'boxplot'>(null)
</script>

<template>
  <div class="mc-viewer">
    <!-- 顶部六格嵌入式实时性 (T_solo / WCET_obs / Deadline D_max / Slack) 与微架构遥测栏 -->
    <div class="inst-telemetry-bar">
      <div class="it-cell wide">
        <span class="it-lbl">受测实时任务与硬件平台</span>
        <strong class="it-val">{{ etp.target_name }}</strong>
        <small class="it-sub">{{ boardTitle || 'ARM64 多核处理器平台' }}</small>
      </div>
      <div class="it-cell">
        <span class="it-lbl">① 单核隔离基线 (T<sub>solo</sub>)</span>
        <strong class="it-val">{{ etp.solo_mean_ms.toFixed(2) }} <small>ms</small></strong>
        <small class="it-sub">无争用范围: {{ etp.solo_min_ms.toFixed(1) }}~{{ etp.solo_hwm_ms.toFixed(1) }} ms</small>
      </div>
      <div class="it-cell">
        <span class="it-lbl">② 多核并发耗时 (T<sub>corun</sub>)</span>
        <strong class="it-val">{{ etp.corun_mean_ms.toFixed(2) }} <small>ms</small></strong>
        <small class="it-sub">P50: {{ etp.corun_p50_ms.toFixed(1) }} ms · P95: {{ etp.corun_p95_ms.toFixed(1) }} ms</small>
      </div>
      <div class="it-cell hwm">
        <span class="it-lbl">③ 实测最坏耗时 (WCET<sub>obs</sub>)</span>
        <strong class="it-val">{{ etp.corun_hwm_ms.toFixed(2) }} <small>ms</small></strong>
        <small class="it-sub">
          最坏减速 <strong>{{ etp.hwm_slowdown_if.toFixed(2) }}×</strong> · 抖动 {{ Math.max(0, etp.corun_hwm_ms - etp.corun_min_ms).toFixed(1) }}ms
        </small>
      </div>
      <div class="it-cell">
        <span class="it-lbl">④ 实时截止时限设定 (D<sub>max</sub>)</span>
        <div class="b-slider-row">
          <input type="range" min="1.2" max="3.8" step="0.05" v-model.number="budgetMult" />
          <strong>{{ budgetMs.toFixed(1) }}ms</strong>
        </div>
        <small class="it-sub">控制周期预算: {{ budgetMult.toFixed(2) }}× T<sub>solo</sub></small>
      </div>
      <div class="it-cell verdict" :class="budgetPassed ? 'pass' : 'fail'">
        <span class="it-lbl">⑤ 时限可调度性判定 (Slack)</span>
        <strong class="it-val">{{ budgetPassed ? 'DEADLINE MET' : 'DEADLINE MISS' }}</strong>
        <small class="it-sub">
          余量 {{ safetySlackMs >= 0 ? `+${safetySlackMs.toFixed(2)}` : safetySlackMs.toFixed(2) }} ms ({{ safetySlackPct }}%)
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
        <label class="vn-chk" title="显示或隐藏 T_solo 基线、实测 WCET_obs 上界与 D_max 实时截止时限标线"><input type="checkbox" v-model="showRefMarkers" /> 时限标线</label>
      </div>
    </div>

    <!-- ========================================================================= -->
    <!-- 模式 A: 左表右图同步对比台 -->
    <!-- ========================================================================= -->
    <div v-if="activeSection === 'split'" class="rvs-split-workbench">
      <!-- 左窗格：实测实验场景对比表 -->
      <div class="docked-pane left-table-pane">
        <div class="dock-titlebar">
          <span class="dt-title">微架构争用场景与实测 WCET 对比表</span>
          <span class="dt-hint rvs-info-dot" data-hover-tip="勾选左侧复选框可在右图同时叠绘多条分布曲线，对比不同共享存储通道对实时任务 WCET 的右移影响。">操作提示</span>
        </div>
        <div class="dock-table-scroll">
          <table class="rvs-data-tbl">
            <thead>
              <tr>
                <th class="w-chk">叠绘</th>
                <th>争用场景 / 微架构通道</th>
                <th class="num">并发均值 (ms)</th>
                <th class="num">WCET<sub>obs</sub> (ms)</th>
                <th class="num">净阻塞 ΔT%</th>
                <th class="num">最坏减速</th>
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
            <span><i class="epl-dot solo"></i><strong>绿色</strong> = 单核隔离基线分布 (T<sub>solo</sub>)</span>
            <span><i class="epl-dot corun"></i><strong>蓝色</strong> = 多核共享存储争用耗时分布 (T<sub>corun</sub>)</span>
            <span><i class="epl-line max"></i><strong>红实线</strong> = 实测 WCET<sub>obs</sub> ({{ etp.corun_hwm_ms.toFixed(2) }}ms) · <strong>蓝虚线</strong> = 截止时限 D<sub>max</sub> ({{ budgetMs.toFixed(1) }}ms)</span>
          </div>

          <svg
            :viewBox="`0 0 ${etpSvg.W} ${etpSvg.H}`"
            class="blueprint-svg interactive-svg"
            @mousemove="onEtpSvgMove"
            @mouseleave="onEtpSvgLeave"
            @click="onEtpSvgClick"
          >
            <rect :x="etpSvg.padL" :y="etpSvg.padT" :width="etpSvg.innerW" :height="etpSvg.innerH" fill="#f9fbfd" stroke="#c5ceda" />
            <rect
              v-if="showRefMarkers"
              :x="etpSvg.bandX"
              :y="etpSvg.padT"
              :width="etpSvg.bandW"
              :height="etpSvg.innerH"
              :fill="budgetPassed ? 'rgba(61, 107, 102, 0.07)' : 'rgba(127, 45, 42, 0.09)'"
            />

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
                <rect v-if="b.corun_count > 0" :x="b.x" :y="b.yCorun" :width="b.w" :height="b.hCorun" :fill="b.overBudget ? 'rgba(127, 59, 54, 0.74)' : 'rgba(43, 76, 126, 0.68)'" :stroke="b.overBudget ? '#7f3b36' : '#2b4c7e'" stroke-width="0.7" />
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

            <!-- T_solo 基线、实测最坏耗时 WCET_obs 与实时截止时限 D_max 参考线 -->
            <template v-if="showRefMarkers">
              <line :x1="etpSvg.soloMeanX" :y1="etpSvg.padT" :x2="etpSvg.soloMeanX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#3d6b66" stroke-width="1.3" stroke-dasharray="3 2" />
              <text :x="etpSvg.soloMeanX + 3" :y="etpSvg.padT + 11" font-size="9.0" font-weight="700" fill="#2d5450" font-family="Consolas, monospace">T_solo {{ etp.solo_mean_ms.toFixed(1) }}ms</text>
              <line :x1="etpSvg.hwmX" :y1="etpSvg.padT - 2" :x2="etpSvg.hwmX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#7f2d2a" stroke-width="1.9" />
              <text :x="etpSvg.hwmX - 3" :y="etpSvg.padT - 5" text-anchor="end" font-size="9.1" font-weight="700" fill="#7f2d2a" font-family="Consolas, monospace">WCET {{ etp.corun_hwm_ms.toFixed(2) }}ms</text>
              <line :x1="etpSvg.budgetX" :y1="etpSvg.padT - 2" :x2="etpSvg.budgetX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#2b4c7e" stroke-width="1.6" stroke-dasharray="5 3" />
              <text :x="Math.min(etpSvg.W - etpSvg.padR - 2, etpSvg.budgetX + 3)" :y="etpSvg.padT + 22" :text-anchor="etpSvg.budgetX > etpSvg.W - 110 ? 'end' : 'start'" font-size="8.9" font-weight="700" fill="#2b4c7e" font-family="Consolas, monospace">D_max {{ budgetMs.toFixed(1) }}ms</text>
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
            <line :x1="boxplotSvg.budgetX" :y1="boxplotSvg.padT - 4" :x2="boxplotSvg.budgetX" :y2="boxplotSvg.H - boxplotSvg.padB" stroke="#2b4c7e" stroke-width="1.7" stroke-dasharray="5 3" />
            <text :x="boxplotSvg.budgetX" :y="boxplotSvg.padT - 7" text-anchor="middle" font-size="9.2" fill="#2b4c7e" font-weight="700" font-family="Consolas, monospace">D_max={{ budgetMs.toFixed(1) }}ms</text>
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
              <text :x="boxplotSvg.padL - 7" :y="it.cy + 3.5" text-anchor="end" font-size="9.8" :fill="it.overrun ? '#7f2d2a' : '#1f2937'" font-weight="600" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ it.shortLabel }}</text>
              <line :x1="it.xMin" :y1="it.cy" :x2="it.xP95" :y2="it.cy" stroke="#526071" stroke-width="1.3" />
              <rect :x="it.xQ1" :y="it.cy - 6" :width="Math.max(3, it.xQ3 - it.xQ1)" height="12" :fill="it.channel_tag === 'SOLO' ? '#edf3f2' : it.overrun ? '#f4e9e8' : '#eaeff6'" :stroke="it.channel_tag === 'SOLO' ? '#3d6b66' : it.overrun ? '#7f3b36' : '#2b4c7e'" stroke-width="1.2" />
              <line :x1="it.xMed" :y1="it.cy - 6" :x2="it.xMed" :y2="it.cy + 6" stroke="#1f2937" stroke-width="2" />
              <polygon :points="`${it.xHwm},${it.cy - 4.8} ${it.xHwm + 4.6},${it.cy} ${it.xHwm},${it.cy + 4.8} ${it.xHwm - 4.6},${it.cy}`" :fill="it.overrun ? '#7f2d2a' : '#344963'" />
              <text :x="boxplotSvg.W - boxplotSvg.padR + 7" :y="it.cy + 3.5" font-size="9.2" :fill="it.overrun ? '#7f2d2a' : '#1f2937'" font-weight="700" font-family="Consolas, monospace">{{ it.hwm_if.toFixed(2) }}× | {{ it.slack >= 0 ? `+${it.slack.toFixed(1)}` : it.slack.toFixed(1) }}</text>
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
          <span class="dt-title">WCET 执行时间分布 (ETP) 与双游标测距</span>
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
            <span><i class="epl-dot solo"></i><strong>绿色</strong> = 单核隔离基线 (T<sub>solo</sub>)</span>
            <span><i class="epl-dot corun"></i><strong>蓝色</strong> = 多核共享存储争用耗时 (T<sub>corun</sub>)</span>
            <span><i class="epl-line max"></i><strong>红实线</strong> = 实测 WCET<sub>obs</sub> ({{ etp.corun_hwm_ms.toFixed(2) }}ms) · <strong>蓝虚线</strong> = 截止时限 D<sub>max</sub> ({{ budgetMs.toFixed(1) }}ms)</span>
          </div>

          <svg
            :viewBox="`0 0 ${etpSvg.W} ${etpSvg.H}`"
            class="blueprint-svg interactive-svg"
            @mousemove="onEtpSvgMove"
            @mouseleave="onEtpSvgLeave"
            @click="onEtpSvgClick"
          >
            <rect :x="etpSvg.padL" :y="etpSvg.padT" :width="etpSvg.innerW" :height="etpSvg.innerH" fill="#f9fbfd" stroke="#c5ceda" />
            <rect
              v-if="showRefMarkers"
              :x="etpSvg.bandX"
              :y="etpSvg.padT"
              :width="etpSvg.bandW"
              :height="etpSvg.innerH"
              :fill="budgetPassed ? 'rgba(61, 107, 102, 0.07)' : 'rgba(127, 45, 42, 0.09)'"
            />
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
                <rect v-if="b.corun_count > 0" :x="b.x" :y="b.yCorun" :width="b.w" :height="b.hCorun" :fill="b.overBudget ? 'rgba(127, 59, 54, 0.74)' : 'rgba(43, 76, 126, 0.68)'" :stroke="b.overBudget ? '#7f3b36' : '#2b4c7e'" stroke-width="0.7" />
              </g>
            </g>
            <g v-else>
              <path :d="etpSvg.soloCurvePath" fill="none" stroke="#3d6b66" stroke-width="2.1" />
              <path :d="etpSvg.corunCurvePath" fill="none" stroke="#2b4c7e" stroke-width="2.3" />
            </g>
            <template v-if="showRefMarkers">
              <line :x1="etpSvg.soloMeanX" :y1="etpSvg.padT" :x2="etpSvg.soloMeanX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#3d6b66" stroke-width="1.3" stroke-dasharray="3 2" />
              <text :x="etpSvg.soloMeanX + 3" :y="etpSvg.padT + 11" font-size="9.0" font-weight="700" fill="#2d5450" font-family="Consolas, monospace">T_solo {{ etp.solo_mean_ms.toFixed(1) }}ms</text>
              <line :x1="etpSvg.hwmX" :y1="etpSvg.padT - 2" :x2="etpSvg.hwmX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#7f2d2a" stroke-width="1.9" />
              <text :x="etpSvg.hwmX - 3" :y="etpSvg.padT - 5" text-anchor="end" font-size="9.2" fill="#7f2d2a" font-weight="700" font-family="Consolas, monospace">WCET {{ etp.corun_hwm_ms.toFixed(2) }}ms</text>
              <line :x1="etpSvg.budgetX" :y1="etpSvg.padT - 2" :x2="etpSvg.budgetX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#2b4c7e" stroke-width="1.7" stroke-dasharray="5 3" />
              <text :x="Math.min(etpSvg.W - etpSvg.padR - 2, etpSvg.budgetX + 3)" :y="etpSvg.padT + 22" :text-anchor="etpSvg.budgetX > etpSvg.W - 110 ? 'end' : 'start'" font-size="8.9" font-weight="700" fill="#2b4c7e" font-family="Consolas, monospace">D_max {{ budgetMs.toFixed(1) }}ms</text>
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
          <span class="dt-title">多场景时限箱线分布 ([Min, Q1, P50, Q3, P95, ◆WCET<sub>obs</sub>])</span>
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
            <line :x1="boxplotSvg.budgetX" :y1="boxplotSvg.padT - 4" :x2="boxplotSvg.budgetX" :y2="boxplotSvg.H - boxplotSvg.padB" stroke="#2b4c7e" stroke-width="1.7" stroke-dasharray="5 3" />
            <g v-for="it in boxplotSvg.items" :key="it.id">
              <text :x="boxplotSvg.padL - 7" :y="it.cy + 3.5" text-anchor="end" font-size="9.8" :fill="it.overrun ? '#7f2d2a' : '#1f2937'" font-weight="600" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ it.shortLabel }}</text>
              <line :x1="it.xMin" :y1="it.cy" :x2="it.xP95" :y2="it.cy" stroke="#526071" stroke-width="1.3" />
              <rect :x="it.xQ1" :y="it.cy - 6" :width="Math.max(3, it.xQ3 - it.xQ1)" height="12" :fill="it.channel_tag === 'SOLO' ? '#edf3f2' : it.overrun ? '#f4e9e8' : '#eaeff6'" :stroke="it.channel_tag === 'SOLO' ? '#3d6b66' : it.overrun ? '#7f3b36' : '#2b4c7e'" stroke-width="1.2" />
              <line :x1="it.xMed" :y1="it.cy - 6" :x2="it.xMed" :y2="it.cy + 6" stroke="#1f2937" stroke-width="2" />
              <polygon :points="`${it.xHwm},${it.cy - 4.8} ${it.xHwm + 4.6},${it.cy} ${it.xHwm},${it.cy + 4.8} ${it.xHwm - 4.6},${it.cy}`" :fill="it.overrun ? '#7f2d2a' : '#344963'" />
              <text :x="boxplotSvg.W - boxplotSvg.padR + 7" :y="it.cy + 3.5" font-size="9.2" :fill="it.overrun ? '#7f2d2a' : '#1f2937'" font-weight="700" font-family="Consolas, monospace">{{ it.hwm_if.toFixed(2) }}× | {{ it.slack >= 0 ? `+${it.slack.toFixed(1)}` : it.slack.toFixed(1) }}</text>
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

    <!-- 独立模块 02: Aggregate Profile 层级冰柱图 + 同步明细表 -->
    <div v-if="activeSection === 'aggregate'" class="inst-pane">
      <div class="dock-titlebar">
        <span class="dt-title">层级耗时聚合冰柱图与贡献明细</span>
        <button v-if="focusedAggId !== 'root_uut'" type="button" class="btn-dock-tool" @click="focusedAggId = 'root_uut'">
          ↺ 还原根调用全景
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
              <th>调用层级 / 通道阻塞节点</th>
              <th>归属类别</th>
              <th class="num">耗时 (ms)</th>
              <th style="width: 130px">HWM 贡献权重</th>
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

    <!-- MODULE 03: 多核同步驻留泳道与共享总线负载时序轨 -->
    <div class="inst-pane" v-if="activeSection === 'swimlane'">
      <div class="dock-titlebar">
        <span class="dt-title">
          多核同步执行时间线与总线负载 (峰值负载 {{ profile.core_swimlanes.peak_bus_load_pct }}%)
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

          <!-- 第 5 轨：共享存储控制器与互连总线瞬时负载轨 -->
          <rect x="4" :y="swimlaneSvg.busTop" :width="swimlaneSvg.padL - 8" :height="swimlaneSvg.busH" fill="#364152" />
          <text x="10" :y="swimlaneSvg.busTop + 20" font-size="10" font-weight="700" fill="#f1f5f9" font-family="Consolas, monospace">BUS / LLC LOAD</text>
          <text x="10" :y="swimlaneSvg.busTop + 36" font-size="9.2" fill="#cbd5e1" font-family="Consolas, 'Microsoft YaHei', sans-serif">
            峰值饱和度 {{ profile.core_swimlanes.peak_bus_load_pct }}%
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
            <text :x="swimlaneSvg.crosshair.boxX + 7" :y="swimlaneSvg.crosshair.boxY + 28" font-size="9" font-weight="700" fill="#2b4c7e" font-family="Consolas, 'Microsoft YaHei', monospace">总线负载 Y = {{ swimlaneSvg.crosshair.busLabel }}</text>
            <text :x="swimlaneSvg.crosshair.boxX + 7" :y="swimlaneSvg.crosshair.boxY + 41.5" font-size="8.6" fill="#334155" font-family="Consolas, 'Microsoft YaHei', monospace">{{ swimlaneSvg.crosshair.cpu0State }}</text>
          </g>
        </svg>
      </div>
    </div>

    <!-- HEM 硬件事件速率与 HWM 减速比相关性归因 -->
    <div class="inst-pane" v-if="activeSection === 'hem'">
      <div class="dock-titlebar">
        <span class="dt-title">
          HEM 硬件事件速率与 WCET 归因 (R² = {{ profile.hem_correlation.regression.r_squared }})
        </span>
        <button type="button" class="btn-dock-tool" :class="{ on: isPanePinned('hem') }" @click="togglePinPane('hem')">
          {{ isPanePinned('hem') ? '📌 已固定' : '⊕ 固定对照' }}
        </button>
      </div>
      <div class="pane-body hem-split">
        <svg
          :viewBox="`0 0 ${hemSvg.W} ${hemSvg.H}`"
          class="blueprint-svg interactive-svg"
          @mousemove="onHemMove"
          @mouseleave="onHemLeave"
        >
          <rect :x="hemSvg.padL" :y="hemSvg.padT" :width="hemSvg.innerW" :height="hemSvg.innerH" fill="#f9fbfd" stroke="#c5ceda" />
          <g v-for="(yt, idx) in hemSvg.yTicks" :key="'hy-' + idx">
            <line :x1="hemSvg.padL" :y1="yt.y" :x2="hemSvg.W - hemSvg.padR" :y2="yt.y" stroke="#e3e8f0" />
            <text :x="hemSvg.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#526071" font-family="Consolas, monospace">{{ yt.label }}</text>
          </g>
          <g v-for="(xt, idx) in hemSvg.xTicks" :key="'hx-' + idx">
            <line :x1="xt.x" :y1="hemSvg.padT" :x2="xt.x" :y2="hemSvg.padT + hemSvg.innerH" stroke="#eaeff5" />
            <text :x="xt.x" :y="hemSvg.H - 9" text-anchor="middle" font-size="9.5" fill="#374151" font-family="Consolas, monospace">{{ xt.label }} kEv/ms</text>
          </g>
          <line :x1="hemSvg.kneeX" :y1="hemSvg.padT" :x2="hemSvg.kneeX" :y2="hemSvg.padT + hemSvg.innerH" stroke="#876240" stroke-width="1.3" stroke-dasharray="4 3" />
          <text :x="hemSvg.kneeX - 4" :y="hemSvg.padT + 12" text-anchor="end" font-size="8.8" fill="#876240" font-weight="700" font-family="Consolas, monospace">SATURATION KNEE</text>
          <line :x1="hemSvg.regLine.x1" :y1="hemSvg.regLine.y1" :x2="hemSvg.regLine.x2" :y2="hemSvg.regLine.y2" stroke="#2b4c7e" stroke-width="1.8" stroke-dasharray="5 3" />
          <g v-for="(d, di) in hemSvg.dots" :key="di">
            <circle :cx="d.cx" :cy="d.cy" r="4.5" :fill="d.color" stroke="#ffffff" stroke-width="1.1">
              <title>{{ d.label }} | HEM={{ d.hem_rate_kev_ms }} kEv/ms -> HWM={{ d.hwm_if }}×</title>
            </circle>
          </g>
          <g v-if="hemSvg.crosshair" style="pointer-events: none">
            <line :x1="hemSvg.crosshair.cx" :y1="hemSvg.padT" :x2="hemSvg.crosshair.cx" :y2="hemSvg.padT + hemSvg.innerH" stroke="#334155" stroke-width="1.1" stroke-dasharray="3 2" />
            <line :x1="hemSvg.padL" :y1="hemSvg.crosshair.cy" :x2="hemSvg.W - hemSvg.padR" :y2="hemSvg.crosshair.cy" :stroke="hemSvg.crosshair.color" stroke-width="1.1" stroke-dasharray="3 2" />
            <circle :cx="hemSvg.crosshair.cx" :cy="hemSvg.crosshair.cy" r="5" fill="none" :stroke="hemSvg.crosshair.color" stroke-width="1.6" />
            <rect :x="hemSvg.crosshair.boxX" :y="hemSvg.crosshair.boxY" :width="hemSvg.crosshair.boxW" :height="hemSvg.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
            <text :x="hemSvg.crosshair.boxX + 7" :y="hemSvg.crosshair.boxY + 13" font-size="9" font-weight="700" fill="#0f172a" font-family="Consolas, monospace">X = {{ hemSvg.crosshair.xLabel }}</text>
            <text :x="hemSvg.crosshair.boxX + 7" :y="hemSvg.crosshair.boxY + 26.5" font-size="9.2" font-weight="700" :fill="hemSvg.crosshair.color" font-family="Consolas, 'Microsoft YaHei', monospace">减速比 Y = {{ hemSvg.crosshair.yLabel }}</text>
            <text :x="hemSvg.crosshair.boxX + 7" :y="hemSvg.crosshair.boxY + 38.5" font-size="8.4" fill="#475569" font-family="Consolas, 'Microsoft YaHei', monospace">{{ hemSvg.crosshair.subLabel }}</text>
          </g>
        </svg>

        <div class="hem-auth-table-wrap">
          <table class="rvs-data-tbl">
            <thead>
              <tr>
                <th>共享硬件资源监测通道 (HEM)</th>
                <th class="num">Solo 需求</th>
                <th class="num">干扰注入速率</th>
                <th class="num">并发总速率</th>
                <th style="width: 118px">停顿归因占比</th>
                <th>包络核验</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="ab in profile.hem_correlation.authority_bars" :key="ab.channel_id">
                <td><strong>{{ ab.channel_name }}</strong></td>
                <td class="num">{{ ab.victim_solo_rate }} <small>{{ ab.unit }}</small></td>
                <td class="num hwm-txt">{{ ab.stressor_injected_rate }} <small>{{ ab.unit }}</small></td>
                <td class="num"><strong>{{ ab.combined_corun_rate }}</strong> <small>{{ ab.unit }}</small></td>
                <td>
                  <div class="cell-meter">
                    <div class="cm-fill" :style="{ width: `${Math.min(100, ab.contribution_pct * 2)}%` }"></div>
                    <span>{{ ab.contribution_pct }}%</span>
                  </div>
                </td>
                <td><span class="bnd-tag" :class="{ ok: ab.status === 'BOUNDED' }">{{ ab.status }}</span></td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- ===== 用户按需固定的时序/微架构对照图表区 ===== -->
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
              <line :x1="etpSvg.budgetX" :y1="etpSvg.padT" :x2="etpSvg.budgetX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#2b4c7e" stroke-width="1.6" stroke-dasharray="5 3" />
            </svg>

            <svg v-else-if="pk === 'boxplot'" :viewBox="`0 0 ${boxplotSvg.W} ${boxplotSvg.H}`" class="blueprint-svg">
              <rect :x="boxplotSvg.padL" :y="boxplotSvg.padT" :width="boxplotSvg.W - boxplotSvg.padL - boxplotSvg.padR" :height="boxplotSvg.H - boxplotSvg.padT - boxplotSvg.padB" fill="#f9fbfd" stroke="#c5ceda" />
              <g v-for="(xt, idx) in boxplotSvg.xTicks" :key="'pbx-' + idx">
                <line :x1="xt.x" :y1="boxplotSvg.padT" :x2="xt.x" :y2="boxplotSvg.H - boxplotSvg.padB" stroke="#e3e8f0" />
                <text :x="xt.x" :y="boxplotSvg.H - 9" text-anchor="middle" font-size="9.5" fill="#374151" font-family="Consolas, monospace">{{ xt.label }} ms</text>
              </g>
              <line :x1="boxplotSvg.budgetX" :y1="boxplotSvg.padT - 4" :x2="boxplotSvg.budgetX" :y2="boxplotSvg.H - boxplotSvg.padB" stroke="#2b4c7e" stroke-width="1.7" stroke-dasharray="5 3" />
              <text :x="boxplotSvg.budgetX" :y="boxplotSvg.padT - 7" text-anchor="middle" font-size="9.2" fill="#2b4c7e" font-weight="700" font-family="Consolas, monospace">D_max={{ budgetMs.toFixed(1) }}ms</text>
              <g v-for="it in boxplotSvg.items" :key="'pb-' + it.id">
                <text :x="boxplotSvg.padL - 7" :y="it.cy + 3.5" text-anchor="end" font-size="9.6" :fill="it.overrun ? '#7f2d2a' : '#1f2937'" font-weight="600" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ it.shortLabel }}</text>
                <line :x1="it.xMin" :y1="it.cy" :x2="it.xP95" :y2="it.cy" stroke="#526071" stroke-width="1.3" />
                <rect :x="it.xQ1" :y="it.cy - 6" :width="Math.max(3, it.xQ3 - it.xQ1)" height="12" :fill="it.channel_tag === 'SOLO' ? '#edf3f2' : it.overrun ? '#f4e9e8' : '#eaeff6'" :stroke="it.channel_tag === 'SOLO' ? '#3d6b66' : it.overrun ? '#7f3b36' : '#2b4c7e'" stroke-width="1.2" />
                <line :x1="it.xMed" :y1="it.cy - 6" :x2="it.xMed" :y2="it.cy + 6" stroke="#1f2937" stroke-width="2" />
                <polygon :points="`${it.xHwm},${it.cy - 4.8} ${it.xHwm + 4.6},${it.cy} ${it.xHwm},${it.cy + 4.8} ${it.xHwm - 4.6},${it.cy}`" :fill="it.overrun ? '#7f2d2a' : '#344963'" />
                <text :x="boxplotSvg.W - boxplotSvg.padR + 7" :y="it.cy + 3.5" font-size="9.0" :fill="it.overrun ? '#7f2d2a' : '#1f2937'" font-weight="700" font-family="Consolas, monospace">{{ it.hwm_if.toFixed(2) }}×</text>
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

            <svg v-else-if="pk === 'aggregate'" :viewBox="`0 0 ${icicleSvg.W} ${icicleSvg.H}`" class="blueprint-svg">
              <g v-for="rc in icicleSvg.rects" :key="'pa-' + rc.id">
                <rect :x="rc.x" :y="rc.y" :width="rc.w" :height="rc.h" :fill="rc.color" stroke="#f7f9fb" stroke-width="1.2" rx="1.5" />
                <text v-if="rc.w > 54" :x="rc.x + 6" :y="rc.y + 15" font-size="9.4" font-weight="700" fill="#ffffff" font-family="Consolas, 'Microsoft YaHei', monospace">{{ rc.category.slice(0, Math.floor(rc.w / 8)) }}</text>
                <text v-if="rc.w > 64" :x="rc.x + 6" :y="rc.y + 29" font-size="8.6" fill="#e2e8f0" font-family="Consolas, monospace">{{ rc.durMs }}ms ({{ rc.sharePct }}%)</text>
              </g>
            </svg>

            <svg v-else :viewBox="`0 0 ${hemSvg.W} ${hemSvg.H}`" class="blueprint-svg">
              <rect :x="hemSvg.padL" :y="hemSvg.padT" :width="hemSvg.innerW" :height="hemSvg.innerH" fill="#f9fbfd" stroke="#c5ceda" />
              <line :x1="hemSvg.kneeX" :y1="hemSvg.padT" :x2="hemSvg.kneeX" :y2="hemSvg.padT + hemSvg.innerH" stroke="#876240" stroke-width="1.3" stroke-dasharray="4 3" />
              <line :x1="hemSvg.regLine.x1" :y1="hemSvg.regLine.y1" :x2="hemSvg.regLine.x2" :y2="hemSvg.regLine.y2" stroke="#2b4c7e" stroke-width="1.8" stroke-dasharray="5 3" />
              <circle v-for="(d, di) in hemSvg.dots" :key="'ph-' + di" :cx="d.cx" :cy="d.cy" r="4.2" :fill="d.color" stroke="#ffffff" stroke-width="1" />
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
            <line :x1="etpSvg.budgetX" :y1="etpSvg.padT" :x2="etpSvg.budgetX" :y2="etpSvg.padT + etpSvg.innerH" stroke="#2b4c7e" stroke-width="1.8" stroke-dasharray="5 3" />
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
