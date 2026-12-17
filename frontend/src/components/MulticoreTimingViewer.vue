<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import type { MulticoreTimingProfile } from '../api/client'

const props = defineProps<{
  profile: MulticoreTimingProfile
  boardTitle?: string
}>()

const activeSection = ref<'all' | 'etp' | 'boxplot' | 'swimlane' | 'hem'>('all')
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

// ===== 01. ETP 执行时间频率分布叠加直方图 SVG 坐标 =====
const etpSvg = computed(() => {
  const h = etp.value
  const W = 620
  const H = 232
  const padL = 46
  const padR = 18
  const padT = 28
  const padB = 34
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const lo = Math.min(h.axis_min_ms, h.solo_min_ms * 0.92)
  const hi = Math.max(h.axis_max_ms, budgetMs.value * 1.08, h.corun_hwm_ms * 1.08)
  const span = Math.max(1, hi - lo)

  let maxPct = 15
  for (const b of h.bins) {
    maxPct = Math.max(maxPct, b.solo_pct, b.corun_pct)
  }
  maxPct *= 1.16

  const xOf = (ms: number) => padL + Math.min(1, Math.max(0, (ms - lo) / span)) * innerW
  const yOf = (pct: number) => padT + innerH - (pct / maxPct) * innerH

  const bars = h.bins.map((b) => {
    const x0 = xOf(b.start_ms)
    const x1 = xOf(b.end_ms)
    const bw = Math.max(2, x1 - x0 - 1.2)
    return {
      ...b,
      x: x0 + 0.6,
      w: bw,
      ySolo: yOf(b.solo_pct),
      hSolo: padT + innerH - yOf(b.solo_pct),
      yCorun: yOf(b.corun_pct),
      hCorun: padT + innerH - yOf(b.corun_pct),
      overBudget: b.end_ms > budgetMs.value && b.corun_count > 0,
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

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    innerH,
    bars,
    xTicks,
    yTicks,
    soloMeanX: xOf(h.solo_mean_ms),
    corunP50X: xOf(h.corun_p50_ms),
    corunP95X: xOf(h.corun_p95_ms),
    hwmX,
    budgetX,
    bandX: Math.min(hwmX, budgetX),
    bandW: Math.abs(budgetX - hwmX),
  }
})

// ===== 02. 多场景箱线图与 HWM 包络 SVG 坐标 =====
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
      shortLabel: r.label.length > 26 ? r.label.slice(0, 25) + '…' : r.label,
    }
  })

  const xTicks = [0, 0.25, 0.5, 0.75, 1.0].map((r) => {
    const v = minMs + r * span
    return { x: xOf(v), label: `${v.toFixed(1)}` }
  })

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    rowH,
    items,
    xTicks,
    budgetX: xOf(budgetMs.value),
  }
})

// ===== 03. 多核并发驻留泳道与共享总线负载时序轨 SVG =====
const swimlaneSvg = computed(() => {
  const sw = props.profile.core_swimlanes
  const W = 940
  const padL = 138
  const padR = 22
  const padT = 36
  const trackH = 33
  const busH = 54
  const nTracks = sw.tracks.length
  const busTop = padT + nTracks * trackH + 12
  const H = busTop + busH + 28
  const innerW = W - padL - padR
  const totalMs = Math.max(1, sw.total_window_ms)

  const xOf = (ms: number) => padL + Math.min(1, Math.max(0, ms / totalMs)) * innerW
  const yBus = (pct: number) => busTop + busH - (Math.min(100, Math.max(0, pct)) / 100) * busH

  const primFill: Record<string, string> = {
    cache: '#b91c1c',
    memory: '#1d4ed8',
    row_buffer: '#b45309',
    tlb: '#6d28d9',
    ss_ptr_chase: '#0f766e',
    bus_coherency: '#0369a1',
    tim_duty_mixer: '#0e7490',
    custom_c: '#334155',
  }

  const segColor = (seg: { state: string; primitive?: string }) => {
    if (seg.state === 'compute') return '#1e3a5f'
    if (seg.state === 'sched_ovh') return '#64748b'
    if (seg.state === 'mem_stall') return '#d97706'
    if (seg.state === 'tail_hwm') return '#991b1b'
    if (seg.state === 'stressor_burst') return primFill[seg.primitive || 'cache'] || '#b91c1c'
    if (seg.state === 'duty_pause') return '#cbd5e1'
    if (seg.state === 'daemon_parked') return '#94a3b8'
    if (seg.state === 'barrier') return '#e2e8f0'
    return 'transparent'
  }

  const tracks = sw.tracks.map((tr, idx) => {
    const y0 = padT + idx * trackH
    return {
      ...tr,
      y0,
      cy: y0 + trackH / 2,
      rects: tr.segments.map((sg) => ({
        ...sg,
        x: xOf(sg.start_ms),
        w: Math.max(1.2, xOf(sg.end_ms) - xOf(sg.start_ms)),
        fill: segColor(sg),
      })),
    }
  })

  // 构造总线负载阶梯折线与面积路径
  const pts = sw.bus_load_trace
  const busLine = pts
    .map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(p.t_ms).toFixed(1)},${yBus(p.load_pct).toFixed(1)}`)
    .join(' ')
  const busArea = pts.length
    ? `${busLine} L${xOf(pts[pts.length - 1].t_ms).toFixed(1)},${(busTop + busH).toFixed(1)} L${xOf(pts[0].t_ms).toFixed(1)},${(busTop + busH).toFixed(1)} Z`
    : ''

  const ticks = [0, 0.2, 0.4, 0.6, 0.8, 1.0].map((r) => {
    const t = r * totalMs
    return { x: xOf(t), label: `${t.toFixed(1)} ms` }
  })

  const phases = sw.phase_boundaries.map((pb) => ({
    ...pb,
    x0: xOf(pb.start_ms),
    w: Math.max(10, xOf(pb.end_ms) - xOf(pb.start_ms)),
  }))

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
    tracks,
    busLine,
    busArea,
    satY: yBus(85),
    ticks,
    phases,
  }
})

// ===== 04. HEM 事件速率 vs HWM 减速比相关性散点回归 SVG =====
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

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    innerH,
    dots: hc.points.map((pt) => ({
      ...pt,
      cx: xOf(pt.hem_rate_kev_ms),
      cy: yOf(pt.hwm_if),
      color:
        pt.channel_tag === 'SOLO'
          ? '#0f766e'
          : pt.channel_tag.includes('COUPLED')
            ? '#991b1b'
            : pt.active_cores >= 2
              ? '#1d4ed8'
              : '#b45309',
    })),
    regLine: { x1: xOf(xStart), y1: yOf(yStart), x2: xOf(xEnd), y2: yOf(yEnd) },
    kneeX: xOf(reg.saturation_knee_kev_ms),
    xTicks,
    yTicks,
  }
})
</script>

<template>
  <div class="mc-viewer">
    <!-- 顶部暗色仪器状态与时限预算 (Timing Budget / HWM Slack) 主控读数带 -->
    <div class="inst-telemetry-bar">
      <div class="it-cell wide">
        <span class="it-lbl">TARGET WORKLOAD // 受测任务</span>
        <strong class="it-val">{{ etp.target_name }}</strong>
        <small class="it-sub">{{ boardTitle || 'ARM64 Multicore Node' }}</small>
      </div>
      <div class="it-cell">
        <span class="it-lbl">SOLO BASELINE // T<sub>solo</sub></span>
        <strong class="it-val">{{ etp.solo_mean_ms.toFixed(3) }} <small>ms</small></strong>
        <small class="it-sub">HWM<sub>solo</sub>: {{ etp.solo_hwm_ms.toFixed(3) }} ms</small>
      </div>
      <div class="it-cell">
        <span class="it-lbl">CO-RUN P95 // 95分位</span>
        <strong class="it-val">{{ etp.corun_p95_ms.toFixed(3) }} <small>ms</small></strong>
        <small class="it-sub">P50: {{ etp.corun_p50_ms.toFixed(3) }} ms</small>
      </div>
      <div class="it-cell hwm">
        <span class="it-lbl">OBSERVED HWM // 高水位上界</span>
        <strong class="it-val">{{ etp.corun_hwm_ms.toFixed(3) }} <small>ms</small></strong>
        <small class="it-sub">IF<sub>max</sub> = {{ etp.hwm_slowdown_if.toFixed(3) }}×</small>
      </div>
      <div class="it-cell budget-ctrl">
        <span class="it-lbl">TIMING BUDGET D<sub>max</sub> // 时限预算设定 ({{ budgetMult.toFixed(2) }}× T<sub>solo</sub>)</span>
        <div class="b-slider-row">
          <input
            type="range"
            min="1.35"
            max="2.80"
            step="0.05"
            v-model.number="budgetMult"
          />
          <strong>{{ budgetMs.toFixed(2) }} ms</strong>
        </div>
      </div>
      <div class="it-cell verdict" :class="{ pass: budgetPassed, fail: !budgetPassed }">
        <span class="it-lbl">BUDGET MARGIN // 时限安全余量</span>
        <strong class="it-val">
          {{ safetySlackMs >= 0 ? `+${safetySlackMs.toFixed(2)}` : safetySlackMs.toFixed(2) }} ms
        </strong>
        <small class="it-sub">
          {{ budgetPassed ? `[PASS · 余量 +${safetySlackPct}%]` : `[OVERRUN · 超限 ${safetySlackPct}%]` }}
        </small>
      </div>
    </div>

    <!-- 工程视图模块切换导航条 -->
    <div class="view-nav-bar">
      <span class="vn-prefix">ANALYSIS MODULES //</span>
      <button type="button" :class="{ active: activeSection === 'all' }" @click="activeSection = 'all'">
        [ALL] 全量多核时序核验面板
      </button>
      <button type="button" :class="{ active: activeSection === 'etp' }" @click="activeSection = 'etp'">
        [01] 执行时间频率剖面 (ETP &amp; HWM)
      </button>
      <button type="button" :class="{ active: activeSection === 'boxplot' }" @click="activeSection = 'boxplot'">
        [02] 多场景箱线与时限包络 (Boxplot)
      </button>
      <button type="button" :class="{ active: activeSection === 'swimlane' }" @click="activeSection = 'swimlane'">
        [03] 多核并发泳道与总线负载轨
      </button>
      <button type="button" :class="{ active: activeSection === 'hem' }" @click="activeSection = 'hem'">
        [04] HEM 硬件事件相关性归因
      </button>
    </div>

    <!-- 第一行双联视图：左 = ETP 频率分布叠加直方图；右 = 多干扰场景箱线分布与 HWM 包络 -->
    <div
      class="dual-view-grid"
      v-if="activeSection === 'all' || activeSection === 'etp' || activeSection === 'boxplot'"
      :class="{ single: activeSection !== 'all' }"
    >
      <!-- MODULE 01: ETP 执行时间频率分布剖面图 -->
      <div class="inst-pane" v-if="activeSection === 'all' || activeSection === 'etp'">
        <div class="pane-head">
          <div>
            <span class="ph-code">MODULE 01 // EXECUTION TIME PROFILE (ETP HISTOGRAM)</span>
            <h4>单核隔离 vs 多核受扰执行时间频率分布剖面与观测高水位（HWM）余量标尺</h4>
          </div>
          <div class="ph-legend">
            <span><i class="sw solo"></i>Solo 基线分布</span>
            <span><i class="sw corun"></i>Co-Run 受扰分布</span>
            <span><i class="sw hwm"></i>HWM 上界</span>
            <span><i class="sw bgt"></i>预算 D<sub>max</sub></span>
          </div>
        </div>

        <svg :viewBox="`0 0 ${etpSvg.W} ${etpSvg.H}`" class="blueprint-svg">
          <rect
            :x="etpSvg.padL"
            :y="etpSvg.padT"
            :width="etpSvg.innerW"
            :height="etpSvg.innerH"
            fill="#fbfdff"
            stroke="#cbd5e1"
          />

          <!-- HWM 与时限预算之间的余量/超限高亮带 -->
          <rect
            :x="etpSvg.bandX"
            :y="etpSvg.padT"
            :width="etpSvg.bandW"
            :height="etpSvg.innerH"
            :fill="budgetPassed ? 'rgba(22, 163, 74, 0.08)' : 'rgba(220, 38, 38, 0.10)'"
          />

          <!-- 水平网格线 -->
          <g v-for="(yt, idx) in etpSvg.yTicks" :key="'ey-' + idx">
            <line
              :x1="etpSvg.padL"
              :y1="yt.y"
              :x2="etpSvg.W - etpSvg.padR"
              :y2="yt.y"
              stroke="#e2e8f0"
              stroke-width="1"
            />
            <text
              :x="etpSvg.padL - 5"
              :y="yt.y + 3.5"
              text-anchor="end"
              font-size="9.5"
              fill="#475569"
              font-family="Consolas, monospace"
            >
              {{ yt.label }}
            </text>
          </g>

          <!-- 顶部与底部精细标尺刻度 -->
          <g v-for="(xt, idx) in etpSvg.xTicks" :key="'ex-' + idx">
            <line
              :x1="xt.x"
              :y1="etpSvg.padT"
              :x2="xt.x"
              :y2="etpSvg.padT + etpSvg.innerH"
              stroke="#edf2f7"
            />
            <line
              :x1="xt.x"
              :y1="etpSvg.padT + etpSvg.innerH"
              :x2="xt.x"
              :y2="etpSvg.padT + etpSvg.innerH + 4"
              stroke="#64748b"
            />
            <text
              :x="xt.x"
              :y="etpSvg.H - 10"
              text-anchor="middle"
              font-size="10"
              fill="#334155"
              font-family="Consolas, monospace"
            >
              {{ xt.label }} ms
            </text>
          </g>

          <!-- Solo 与 Co-Run 频率直方柱 -->
          <g v-for="b in etpSvg.bars" :key="b.bin_idx">
            <rect
              v-if="b.solo_count > 0"
              :x="b.x"
              :y="b.ySolo"
              :width="b.w"
              :height="b.hSolo"
              fill="rgba(15, 118, 110, 0.78)"
              stroke="#0f766e"
              stroke-width="0.8"
            >
              <title>Solo [{{ b.start_ms }}~{{ b.end_ms }} ms]: {{ b.solo_pct }}%</title>
            </rect>
            <rect
              v-if="b.corun_count > 0"
              :x="b.x"
              :y="b.yCorun"
              :width="b.w"
              :height="b.hCorun"
              :fill="b.overBudget ? 'rgba(185, 28, 28, 0.78)' : 'rgba(217, 119, 6, 0.75)'"
              :stroke="b.overBudget ? '#991b1b' : '#b45309'"
              stroke-width="0.8"
            >
              <title>Co-Run [{{ b.start_ms }}~{{ b.end_ms }} ms]: {{ b.corun_pct }}%</title>
            </rect>
          </g>

          <!-- 关键时序边界标线: T_solo / P95 / HWM / Budget -->
          <line
            :x1="etpSvg.soloMeanX"
            :y1="etpSvg.padT"
            :x2="etpSvg.soloMeanX"
            :y2="etpSvg.padT + etpSvg.innerH"
            stroke="#0f766e"
            stroke-width="1.5"
            stroke-dasharray="3 2"
          />
          <text :x="etpSvg.soloMeanX + 3" :y="etpSvg.padT - 6" font-size="9.5" fill="#0f766e" font-weight="700" font-family="Consolas, monospace">
            T_solo {{ etp.solo_mean_ms.toFixed(2) }}
          </text>

          <line
            :x1="etpSvg.corunP95X"
            :y1="etpSvg.padT"
            :x2="etpSvg.corunP95X"
            :y2="etpSvg.padT + etpSvg.innerH"
            stroke="#b45309"
            stroke-width="1.3"
            stroke-dasharray="4 3"
          />

          <!-- HWM 实测高水位上界旗标 -->
          <line
            :x1="etpSvg.hwmX"
            :y1="etpSvg.padT - 3"
            :x2="etpSvg.hwmX"
            :y2="etpSvg.padT + etpSvg.innerH"
            stroke="#991b1b"
            stroke-width="2.1"
          />
          <text
            :x="etpSvg.hwmX - 3"
            :y="etpSvg.padT - 6"
            text-anchor="end"
            font-size="9.5"
            fill="#991b1b"
            font-weight="700"
            font-family="Consolas, monospace"
          >
            HWM {{ etp.corun_hwm_ms.toFixed(2) }}ms
          </text>

          <!-- 时限预算阈值 D_max 标线 -->
          <line
            :x1="etpSvg.budgetX"
            :y1="etpSvg.padT - 3"
            :x2="etpSvg.budgetX"
            :y2="etpSvg.padT + etpSvg.innerH"
            :stroke="budgetPassed ? '#1e3a8a' : '#dc2626'"
            stroke-width="2"
            stroke-dasharray="5 3"
          />
          <text
            :x="etpSvg.budgetX + 3"
            :y="etpSvg.padT + 12"
            font-size="9.5"
            :fill="budgetPassed ? '#1e3a8a' : '#dc2626'"
            font-weight="700"
            font-family="Consolas, monospace"
          >
            D_max {{ budgetMs.toFixed(2) }}ms
          </text>
        </svg>

        <!-- ETP 底部数值对照小表 -->
        <table class="mini-spec-tbl">
          <thead>
            <tr>
              <th>运行模式</th>
              <th>Min (ms)</th>
              <th>Mean (ms)</th>
              <th>P50 (ms)</th>
              <th>P95 (ms)</th>
              <th>HWM 上界 (ms)</th>
              <th>分布展宽 (HWM-Min)</th>
              <th>距预算 D<sub>max</sub></th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>Solo 隔离基线</strong></td>
              <td>{{ etp.solo_min_ms.toFixed(3) }}</td>
              <td>{{ etp.solo_mean_ms.toFixed(3) }}</td>
              <td>{{ etp.solo_mean_ms.toFixed(3) }}</td>
              <td>{{ etp.solo_hwm_ms.toFixed(3) }}</td>
              <td><strong>{{ etp.solo_hwm_ms.toFixed(3) }}</strong></td>
              <td>{{ (etp.solo_hwm_ms - etp.solo_min_ms).toFixed(3) }} ms</td>
              <td class="ok-txt">+{{ (budgetMs - etp.solo_hwm_ms).toFixed(3) }} ms</td>
            </tr>
            <tr>
              <td><strong>Co-Run 受扰分布</strong></td>
              <td>{{ etp.corun_min_ms.toFixed(3) }}</td>
              <td>{{ etp.corun_mean_ms.toFixed(3) }}</td>
              <td>{{ etp.corun_p50_ms.toFixed(3) }}</td>
              <td>{{ etp.corun_p95_ms.toFixed(3) }}</td>
              <td class="hwm-txt"><strong>{{ etp.corun_hwm_ms.toFixed(3) }}</strong></td>
              <td>{{ (etp.corun_hwm_ms - etp.corun_min_ms).toFixed(3) }} ms</td>
              <td :class="budgetPassed ? 'ok-txt' : 'err-txt'">
                {{ safetySlackMs >= 0 ? `+${safetySlackMs.toFixed(3)}` : safetySlackMs.toFixed(3) }} ms
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- MODULE 02: 多干扰场景箱线分布与 HWM 时限包络横评图 -->
      <div class="inst-pane" v-if="activeSection === 'all' || activeSection === 'boxplot'">
        <div class="pane-head">
          <div>
            <span class="ph-code">MODULE 02 // MULTI-SCENARIO BOXPLOT &amp; HWM ENVELOPE</span>
            <h4>多干扰通道执行时间箱线图（Min / Q1–P50–Q3 / P95）与 ◆ HWM 上界对比</h4>
          </div>
          <div class="ph-legend">
            <span><i class="sw box"></i>四分位箱体 [Q1..Q3]</span>
            <span>◆ HWM 实测极值</span>
          </div>
        </div>

        <svg :viewBox="`0 0 ${boxplotSvg.W} ${boxplotSvg.H}`" class="blueprint-svg">
          <rect
            :x="boxplotSvg.padL"
            :y="boxplotSvg.padT"
            :width="boxplotSvg.W - boxplotSvg.padL - boxplotSvg.padR"
            :height="boxplotSvg.H - boxplotSvg.padT - boxplotSvg.padB"
            fill="#fbfdff"
            stroke="#cbd5e1"
          />

          <!-- 纵向网格刻度 -->
          <g v-for="(xt, idx) in boxplotSvg.xTicks" :key="'bx-' + idx">
            <line
              :x1="xt.x"
              :y1="boxplotSvg.padT"
              :x2="xt.x"
              :y2="boxplotSvg.H - boxplotSvg.padB"
              stroke="#e2e8f0"
            />
            <text
              :x="xt.x"
              :y="boxplotSvg.H - 9"
              text-anchor="middle"
              font-size="10"
              fill="#334155"
              font-family="Consolas, monospace"
            >
              {{ xt.label }} ms
            </text>
          </g>

          <!-- 右侧列标题 -->
          <text
            :x="boxplotSvg.W - boxplotSvg.padR + 8"
            :y="boxplotSvg.padT - 8"
            font-size="9.5"
            fill="#475569"
            font-weight="700"
            font-family="Consolas, monospace"
          >
            HWM (IF_max) | 余量
          </text>

          <!-- 时限预算阈值贯穿标线 -->
          <line
            :x1="boxplotSvg.budgetX"
            :y1="boxplotSvg.padT - 4"
            :x2="boxplotSvg.budgetX"
            :y2="boxplotSvg.H - boxplotSvg.padB"
            stroke="#1e3a8a"
            stroke-width="1.8"
            stroke-dasharray="5 3"
          />
          <text
            :x="boxplotSvg.budgetX"
            :y="boxplotSvg.padT - 8"
            text-anchor="middle"
            font-size="9.5"
            fill="#1e3a8a"
            font-weight="700"
            font-family="Consolas, monospace"
          >
            D_max={{ budgetMs.toFixed(1) }}ms
          </text>

          <!-- 各场景箱线行 -->
          <g v-for="(it, idx) in boxplotSvg.items" :key="it.id">
            <line
              v-if="idx > 0"
              :x1="8"
              :y1="it.cy - boxplotSvg.rowH / 2"
              :x2="boxplotSvg.W - 6"
              :y2="it.cy - boxplotSvg.rowH / 2"
              stroke="#f1f5f9"
            />
            <text
              :x="boxplotSvg.padL - 7"
              :y="it.cy + 3.5"
              text-anchor="end"
              font-size="10"
              :fill="it.overrun ? '#991b1b' : '#1e293b'"
              font-weight="600"
              font-family="Consolas, 'Microsoft YaHei', sans-serif"
            >
              {{ it.shortLabel }}
            </text>

            <!-- Min -> P95 须线 -->
            <line :x1="it.xMin" :y1="it.cy" :x2="it.xP95" :y2="it.cy" stroke="#475569" stroke-width="1.3" />
            <line :x1="it.xMin" :y1="it.cy - 4.5" :x2="it.xMin" :y2="it.cy + 4.5" stroke="#475569" stroke-width="1.3" />
            <line :x1="it.xP95" :y1="it.cy - 4.5" :x2="it.xP95" :y2="it.cy + 4.5" stroke="#475569" stroke-width="1.3" />

            <!-- Q1..Q3 四分位箱体 -->
            <rect
              :x="it.xQ1"
              :y="it.cy - 6.5"
              :width="Math.max(3, it.xQ3 - it.xQ1)"
              height="13"
              :fill="it.channel_tag === 'SOLO' ? '#ccfbf1' : it.overrun ? '#fee2e2' : '#dbeafe'"
              :stroke="it.channel_tag === 'SOLO' ? '#0f766e' : it.overrun ? '#b91c1c' : '#1e40af'"
              stroke-width="1.2"
            >
              <title>{{ it.label }} | Min={{ it.min_ms }} Q1={{ it.q1_ms }} P50={{ it.median_ms }} Q3={{ it.q3_ms }} P95={{ it.p95_ms }} HWM={{ it.hwm_ms }}ms</title>
            </rect>

            <!-- P50 中位线 -->
            <line :x1="it.xMed" :y1="it.cy - 6.5" :x2="it.xMed" :y2="it.cy + 6.5" stroke="#0f172a" stroke-width="2" />

            <!-- P95 -> HWM 尾段与 ◆ HWM 菱形标记 -->
            <line :x1="it.xP95" :y1="it.cy" :x2="it.xHwm" :y2="it.cy" stroke="#991b1b" stroke-width="1.1" stroke-dasharray="2 2" />
            <polygon
              :points="`${it.xHwm},${it.cy - 5} ${it.xHwm + 4.8},${it.cy} ${it.xHwm},${it.cy + 5} ${it.xHwm - 4.8},${it.cy}`"
              :fill="it.overrun ? '#dc2626' : '#991b1b'"
            />

            <!-- 右侧 HWM 与时限余量读数 -->
            <text
              :x="boxplotSvg.W - boxplotSvg.padR + 7"
              :y="it.cy + 3.5"
              font-size="9.5"
              :fill="it.overrun ? '#b91c1c' : '#1e293b'"
              font-weight="700"
              font-family="Consolas, monospace"
            >
              {{ it.hwm_if.toFixed(2) }}× | {{ it.slack >= 0 ? `+${it.slack.toFixed(1)}` : it.slack.toFixed(1) }}
            </text>
          </g>
        </svg>
      </div>
    </div>

    <!-- MODULE 03: 多核并发驻留泳道与共享总线瞬时负载时序轨 -->
    <div class="inst-pane" v-if="activeSection === 'all' || activeSection === 'swimlane'">
      <div class="pane-head">
        <div>
          <span class="ph-code">MODULE 03 // SYNCHRONIZED MULTI-CORE EXECUTION TIMELINE &amp; SHARED BUS LOAD</span>
          <h4>四核同步驻留时序泳道（CPU 0..3）与片上共享存储控制器瞬时负载剖面（峰值负载 {{ profile.core_swimlanes.peak_bus_load_pct }}%）</h4>
        </div>
        <div class="ph-legend">
          <span><i class="sw comp"></i>有效计算推进</span>
          <span><i class="sw stall"></i>共享存储争用停顿 ΔT</span>
          <span><i class="sw hwm"></i>尾部抖动→HWM</span>
          <span><i class="sw burst"></i>后台核干扰脉冲</span>
        </div>
      </div>

      <svg :viewBox="`0 0 ${swimlaneSvg.W} ${swimlaneSvg.H}`" class="blueprint-svg">
        <!-- 顶部三阶段标头框 -->
        <g v-for="ph in swimlaneSvg.phases" :key="ph.id">
          <rect
            :x="ph.x0"
            y="6"
            :width="ph.w"
            height="20"
            fill="#f1f5f9"
            stroke="#cbd5e1"
          />
          <text
            :x="ph.x0 + ph.w / 2"
            y="19.5"
            text-anchor="middle"
            font-size="9.8"
            font-weight="700"
            fill="#1e293b"
            font-family="Consolas, 'Microsoft YaHei', sans-serif"
          >
            {{ ph.title }}
          </text>
        </g>

        <!-- CPU 0..3 泳道背景与执行块 -->
        <g v-for="tr in swimlaneSvg.tracks" :key="tr.core_id">
          <rect
            x="4"
            :y="tr.y0"
            :width="swimlaneSvg.padL - 8"
            :height="swimlaneSvg.trackH - 3"
            fill="#f8fafc"
            stroke="#cbd5e1"
          />
          <text x="10" :y="tr.y0 + 13" font-size="10.5" font-weight="700" fill="#0f172a" font-family="Consolas, monospace">
            {{ tr.core_name }} · {{ tr.utilization_pct }}%
          </text>
          <text x="10" :y="tr.y0 + 25" font-size="9" fill="#475569" font-family="Consolas, 'Microsoft YaHei', sans-serif">
            {{ tr.role.slice(0, 17) }}
          </text>

          <rect
            :x="swimlaneSvg.padL"
            :y="tr.y0"
            :width="swimlaneSvg.innerW"
            :height="swimlaneSvg.trackH - 3"
            fill="#fbfdff"
            stroke="#cbd5e1"
          />

          <g v-for="(sg, si) in tr.rects" :key="si">
            <rect
              v-if="sg.state !== 'idle'"
              :x="sg.x"
              :y="tr.y0 + 4"
              :width="sg.w"
              :height="swimlaneSvg.trackH - 11"
              :fill="sg.fill"
              rx="1"
            >
              <title>{{ tr.core_name }} [{{ sg.start_ms }}~{{ sg.end_ms }} ms]: {{ sg.label }}</title>
            </rect>
            <text
              v-if="sg.w > 78 && sg.state !== 'idle' && sg.state !== 'barrier'"
              :x="sg.x + 5"
              :y="tr.y0 + 18.5"
              font-size="9.2"
              font-weight="700"
              :fill="sg.state === 'duty_pause' ? '#334155' : '#ffffff'"
              font-family="Consolas, 'Microsoft YaHei', sans-serif"
            >
              {{ sg.label.slice(0, Math.floor(sg.w / 6.2)) }}
            </text>
          </g>
        </g>

        <!-- 第 5 轨：共享存储控制器与互连总线瞬时负载轨 (0~100%) -->
        <rect
          x="4"
          :y="swimlaneSvg.busTop"
          :width="swimlaneSvg.padL - 8"
          :height="swimlaneSvg.busH"
          fill="#162231"
        />
        <text x="10" :y="swimlaneSvg.busTop + 20" font-size="10" font-weight="700" fill="#e2e8f0" font-family="Consolas, monospace">
          BUS / LLC LOAD
        </text>
        <text x="10" :y="swimlaneSvg.busTop + 36" font-size="9.5" fill="#7dd3fc" font-family="Consolas, 'Microsoft YaHei', sans-serif">
          峰值饱和度 {{ profile.core_swimlanes.peak_bus_load_pct }}%
        </text>

        <rect
          :x="swimlaneSvg.padL"
          :y="swimlaneSvg.busTop"
          :width="swimlaneSvg.innerW"
          :height="swimlaneSvg.busH"
          fill="#fbfdff"
          stroke="#cbd5e1"
        />
        <path :d="swimlaneSvg.busArea" fill="rgba(2, 132, 199, 0.16)" />
        <path :d="swimlaneSvg.busLine" fill="none" stroke="#0284c7" stroke-width="2" />

        <!-- 85% 总线饱和警戒线 -->
        <line
          :x1="swimlaneSvg.padL"
          :y1="swimlaneSvg.satY"
          :x2="swimlaneSvg.W - swimlaneSvg.padR"
          :y2="swimlaneSvg.satY"
          stroke="#dc2626"
          stroke-width="1.1"
          stroke-dasharray="4 3"
        />
        <text
          :x="swimlaneSvg.W - swimlaneSvg.padR - 4"
          :y="swimlaneSvg.satY - 3"
          text-anchor="end"
          font-size="9"
          fill="#dc2626"
          font-weight="700"
          font-family="Consolas, monospace"
        >
          85% BUS SATURATION THRESHOLD
        </text>

        <!-- 底部时间标尺刻度 -->
        <g v-for="(tk, ti) in swimlaneSvg.ticks" :key="'st-' + ti">
          <line
            :x1="tk.x"
            :y1="swimlaneSvg.padT"
            :x2="tk.x"
            :y2="swimlaneSvg.busTop + swimlaneSvg.busH"
            stroke="#e2e8f0"
            stroke-dasharray="2 2"
          />
          <text
            :x="tk.x"
            :y="swimlaneSvg.H - 8"
            text-anchor="middle"
            font-size="10"
            fill="#334155"
            font-family="Consolas, monospace"
          >
            {{ tk.label }}
          </text>
        </g>
      </svg>
    </div>

    <!-- MODULE 04: HEM 硬件事件速率与减速比相关性拟合 + 四通道负载权限归因 -->
    <div class="inst-pane" v-if="activeSection === 'all' || activeSection === 'hem'">
      <div class="pane-head">
        <div>
          <span class="ph-code">MODULE 04 // HARDWARE EVENT MONITOR (HEM) CORRELATION &amp; AUTHORITY</span>
          <h4>共享存储硬件事件速率（HEM Events/ms）与高水位减速比（HWM IF）相关性及通道施压上界核验</h4>
        </div>
        <div class="ph-legend">
          <span>线性拟合 R² = <strong>{{ profile.hem_correlation.regression.r_squared }}</strong></span>
          <span>控制器饱和膝点 ≈ <strong>{{ profile.hem_correlation.regression.saturation_knee_kev_ms }} kEv/ms</strong></span>
        </div>
      </div>

      <div class="hem-split">
        <!-- 左：HEM vs HWM IF 回归散点图 -->
        <svg :viewBox="`0 0 ${hemSvg.W} ${hemSvg.H}`" class="blueprint-svg">
          <rect
            :x="hemSvg.padL"
            :y="hemSvg.padT"
            :width="hemSvg.innerW"
            :height="hemSvg.innerH"
            fill="#fbfdff"
            stroke="#cbd5e1"
          />
          <g v-for="(yt, idx) in hemSvg.yTicks" :key="'hy-' + idx">
            <line :x1="hemSvg.padL" :y1="yt.y" :x2="hemSvg.W - hemSvg.padR" :y2="yt.y" stroke="#e2e8f0" />
            <text :x="hemSvg.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#475569" font-family="Consolas, monospace">
              {{ yt.label }}
            </text>
          </g>
          <g v-for="(xt, idx) in hemSvg.xTicks" :key="'hx-' + idx">
            <line :x1="xt.x" :y1="hemSvg.padT" :x2="xt.x" :y2="hemSvg.padT + hemSvg.innerH" stroke="#edf2f7" />
            <text :x="xt.x" :y="hemSvg.H - 9" text-anchor="middle" font-size="9.5" fill="#334155" font-family="Consolas, monospace">
              {{ xt.label }} kEv/ms
            </text>
          </g>

          <!-- 饱和膝点标线 -->
          <line
            :x1="hemSvg.kneeX"
            :y1="hemSvg.padT"
            :x2="hemSvg.kneeX"
            :y2="hemSvg.padT + hemSvg.innerH"
            stroke="#b45309"
            stroke-width="1.3"
            stroke-dasharray="4 3"
          />
          <text :x="hemSvg.kneeX - 4" :y="hemSvg.padT + 12" text-anchor="end" font-size="9" fill="#b45309" font-weight="700" font-family="Consolas, monospace">
            SATURATION KNEE
          </text>

          <!-- 线性回归趋势线 -->
          <line
            :x1="hemSvg.regLine.x1"
            :y1="hemSvg.regLine.y1"
            :x2="hemSvg.regLine.x2"
            :y2="hemSvg.regLine.y2"
            stroke="#1e3a5f"
            stroke-width="1.8"
            stroke-dasharray="5 3"
          />

          <g v-for="(d, di) in hemSvg.dots" :key="di">
            <circle :cx="d.cx" :cy="d.cy" r="4.6" :fill="d.color" stroke="#ffffff" stroke-width="1.1">
              <title>{{ d.label }} | HEM={{ d.hem_rate_kev_ms }} kEv/ms -> HWM={{ d.hwm_if }}×</title>
            </circle>
          </g>
        </svg>

        <!-- 右：受测任务基线 vs 后台干扰源四通道事件吞吐包络核验表 -->
        <div class="hem-auth-table-wrap">
          <table class="mini-spec-tbl">
            <thead>
              <tr>
                <th>共享硬件资源监测通道 (HEM)</th>
                <th>受测 Solo 需求</th>
                <th>干扰源注入速率</th>
                <th>并发合成速率</th>
                <th>停顿归因占比</th>
                <th>包络核验</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="ab in profile.hem_correlation.authority_bars" :key="ab.channel_id">
                <td><strong>{{ ab.channel_name }}</strong></td>
                <td>{{ ab.victim_solo_rate }} <small>{{ ab.unit }}</small></td>
                <td class="hwm-txt">{{ ab.stressor_injected_rate }} <small>{{ ab.unit }}</small></td>
                <td><strong>{{ ab.combined_corun_rate }}</strong> <small>{{ ab.unit }}</small></td>
                <td>
                  <div class="pct-bar-inline">
                    <div class="pbi-fill" :style="{ width: `${Math.min(100, ab.contribution_pct * 2)}%` }"></div>
                    <span>{{ ab.contribution_pct }}%</span>
                  </div>
                </td>
                <td>
                  <span class="bnd-tag" :class="{ ok: ab.status === 'BOUNDED' }">{{ ab.status }}</span>
                </td>
              </tr>
            </tbody>
          </table>
          <div class="hem-note">
            核验准则：当各共享资源通道上「后台干扰源注入事件速率 &gt; 受测任务自身基线需求」且 HWM 满足 <code>D_max</code> 时限预算时，构成有效的多核争用压力上界证据。
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.mc-viewer { display: flex; flex-direction: column; gap: 10px; margin-bottom: 14px; }

/* 顶部暗色仪器读数带 */
.inst-telemetry-bar {
  display: grid;
  grid-template-columns: 1.35fr 0.85fr 0.85fr 0.95fr 1.25fr 1.05fr;
  background: #121b26;
  border: 1px solid #263649;
  border-top: 3px solid #38bdf8;
  border-radius: 3px;
  color: #f1f5f9;
}
@media (max-width: 1160px) {
  .inst-telemetry-bar { grid-template-columns: repeat(3, 1fr); }
}
@media (max-width: 680px) {
  .inst-telemetry-bar { grid-template-columns: 1fr; }
}
.it-cell {
  padding: 9px 12px;
  border-right: 1px solid #243346;
  display: flex;
  flex-direction: column;
  gap: 2px;
  justify-content: center;
}
.it-cell:last-child { border-right: none; }
.it-lbl { font-family: 'Consolas', monospace; font-size: 9.8px; font-weight: 700; color: #8da2be; letter-spacing: 0.4px; }
.it-val { font-family: 'Consolas', 'Microsoft YaHei', monospace; font-size: 16.5px; font-weight: 700; color: #f8fafc; font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.it-val small { font-size: 11px; color: #94a3b8; font-weight: 600; }
.it-sub { font-family: 'Consolas', 'Microsoft YaHei', monospace; font-size: 10.5px; color: #94a3b8; }
.it-cell.hwm .it-val { color: #fca5a5; }
.it-cell.verdict.pass { background: rgba(21, 128, 61, 0.22); }
.it-cell.verdict.pass .it-val { color: #86efac; }
.it-cell.verdict.pass .it-sub { color: #bbf7d0; font-weight: 700; }
.it-cell.verdict.fail { background: rgba(185, 28, 28, 0.28); }
.it-cell.verdict.fail .it-val { color: #fecaca; }
.it-cell.verdict.fail .it-sub { color: #fca5a5; font-weight: 700; }

.b-slider-row { display: flex; align-items: center; gap: 8px; margin-top: 2px; }
.b-slider-row input[type='range'] { flex: 1; accent-color: #38bdf8; cursor: pointer; height: 5px; }
.b-slider-row strong { font-family: 'Consolas', monospace; font-size: 13.5px; color: #7dd3fc; min-width: 66px; text-align: right; }

/* 视图模块导航条 */
.view-nav-bar {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
  background: #f1f5f9;
  border: 1px solid #cbd5e1;
  padding: 5px 10px;
  border-radius: 3px;
}
.vn-prefix { font-family: 'Consolas', monospace; font-size: 10.5px; font-weight: 700; color: #475569; margin-right: 4px; }
.view-nav-bar button {
  background: #ffffff;
  border: 1px solid #cbd5e1;
  color: #1e293b;
  padding: 4px 10px;
  border-radius: 2px;
  font-size: 11.5px;
  font-weight: 700;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  cursor: pointer;
}
.view-nav-bar button:hover { border-color: #64748b; background: #f8fafc; }
.view-nav-bar button.active { background: #162231; border-color: #162231; color: #ffffff; }

.dual-view-grid { display: grid; grid-template-columns: 1fr 1.06fr; gap: 10px; align-items: start; }
.dual-view-grid.single { grid-template-columns: 1fr; }
@media (max-width: 1160px) { .dual-view-grid { grid-template-columns: 1fr; } }

.inst-pane {
  background: #ffffff;
  border: 1px solid #c5cfdc;
  border-top: 2px solid #1e3a5f;
  border-radius: 3px;
  padding: 11px 13px;
}
.pane-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 8px;
  padding-bottom: 6px;
  border-bottom: 1px solid #e2e8f0;
}
.ph-code { font-family: 'Consolas', monospace; font-size: 9.8px; font-weight: 700; color: #475569; letter-spacing: 0.5px; display: block; }
.pane-head h4 { font-size: 13px; color: #0f172a; font-weight: 700; margin-top: 1px; }
.ph-legend { display: flex; gap: 10px; flex-wrap: wrap; font-size: 11px; color: #334155; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; align-items: center; }
.sw { display: inline-block; width: 10px; height: 10px; margin-right: 4px; vertical-align: middle; border-radius: 1px; }
.sw.solo { background: #0f766e; }
.sw.corun { background: #d97706; }
.sw.hwm { background: #991b1b; }
.sw.bgt { border: 2px dashed #1e3a8a; background: transparent; }
.sw.box { background: #dbeafe; border: 1px solid #1e40af; }
.sw.comp { background: #1e3a5f; }
.sw.stall { background: #d97706; }
.sw.burst { background: #b91c1c; }

.blueprint-svg { width: 100%; height: auto; display: block; }

.mini-spec-tbl {
  width: 100%;
  border-collapse: collapse;
  font-size: 11.5px;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-variant-numeric: tabular-nums;
  margin-top: 8px;
  border: 1px solid #cbd5e1;
}
.mini-spec-tbl th, .mini-spec-tbl td {
  border-bottom: 1px solid #e2e8f0;
  border-right: 1px solid #e2e8f0;
  padding: 4px 7px;
  text-align: right;
}
.mini-spec-tbl th:first-child, .mini-spec-tbl td:first-child { text-align: left; }
.mini-spec-tbl thead th { background: #f1f5f9; color: #1e293b; font-weight: 700; white-space: nowrap; }
.ok-txt { color: #166534; font-weight: 700; }
.err-txt { color: #b91c1c; font-weight: 700; background: #fef2f2; }
.hwm-txt { color: #991b1b; font-weight: 700; }

.hem-split { display: grid; grid-template-columns: 440px 1fr; gap: 12px; align-items: start; }
@media (max-width: 1100px) { .hem-split { grid-template-columns: 1fr; } }
.pct-bar-inline { display: flex; align-items: center; justify-content: flex-end; gap: 6px; }
.pbi-fill { height: 7px; background: #1e3a5f; border-radius: 1px; }
.bnd-tag { font-size: 10px; font-weight: 700; padding: 1px 5px; border-radius: 2px; background: #fef3c7; color: #92400e; }
.bnd-tag.ok { background: #dcfce7; color: #166534; }
.hem-note { margin-top: 7px; background: #f8fafc; border: 1px solid #cbd5e1; border-left: 3px solid #1e3a5f; padding: 6px 9px; font-size: 11.5px; color: #334155; line-height: 1.45; }
.hem-note code { font-family: 'Consolas', monospace; background: #fff; border: 1px solid #cbd5e1; padding: 0 4px; border-radius: 2px; }
</style>
