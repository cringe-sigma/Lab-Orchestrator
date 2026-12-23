<script setup lang="ts">
import { ref, computed, watch, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import MulticoreTimingViewer from './MulticoreTimingViewer.vue'
import { contentionApi, type PaperAnalysisPayload } from '../api/client'

const props = defineProps<{
  boardId: number
  boardName: string
}>()

const emit = defineEmits<{
  (e: 'launch-framework-autotune', mode: string): void
}>()

const loading = ref(false)
const dataSourceMode = ref<'auto' | 'live' | 'reference'>('live')
const payload = ref<PaperAnalysisPayload | null>(null)
const errMsg = ref('')
const copyToast = ref('')
const showExportDrawer = ref(false)
const exportTab = ref<'latex' | 'markdown'>('latex')

type PaLayerKey = 'wcet_timing' | 'pmu_attribution' | 'channel_coupling' | 'steady_ecdf' | 'mechanisms'
const route = useRoute()
const router = useRouter()

function resolveLayerFromQuery(q: unknown): PaLayerKey {
  if (
    q === 'wcet_timing' ||
    q === 'pmu_attribution' ||
    q === 'channel_coupling' ||
    q === 'steady_ecdf' ||
    q === 'mechanisms'
  ) {
    return q
  }
  return 'wcet_timing'
}

const paLayer = ref<PaLayerKey>(resolveLayerFromQuery(route.query.layer))
const pinnedPaLayers = ref<PaLayerKey[]>([])
const couplingSubTab = ref<'duty_curve' | 'single_ch' | 'synergy_eta'>('duty_curve')
const mechSubTab = ref<'overview' | 'sweet_spot'>('overview')
const pmuSubTab = ref<'raw_counts' | 'derived_ratios'>('raw_counts')

watch(
  () => route.query.layer,
  (ql) => {
    const next = resolveLayerFromQuery(ql)
    if (paLayer.value !== next) paLayer.value = next
  },
)

function selectPaLayer(k: PaLayerKey) {
  paLayer.value = k
  if (route.path === '/contention' && route.query.tab === 'analytics' && route.query.layer !== k) {
    router.replace({
      path: '/contention',
      query: { ...route.query, tab: 'analytics', layer: k },
    })
  }
}

const panelHeaderTitle = computed(() => {
  if (paLayer.value === 'pmu_attribution') {
    return 'PMU 硬件性能计数器（Linux perf 单核与多核并发事件计数值及算术派生比例）'
  }
  if (paLayer.value === 'channel_coupling') {
    return '多核干扰通道占空比步进响应与多通道耦合协同分析 (η)'
  }
  if (paLayer.value === 'steady_ecdf') {
    return '经验累积分布 (ECDF) 与 Bootstrap 95% 置信区间稳态检验'
  }
  if (paLayer.value === 'mechanisms') {
    return '多类最坏干扰搜索机制指标与减速敏感区间对比'
  }
  return '单核与多核并发执行耗时分布（直方图、分位数与实测最大耗时）'
})

const availablePaLayers = computed<Array<{ key: PaLayerKey; label: string; tip: string }>>(() => {
  const list: Array<{ key: PaLayerKey; label: string; tip: string }> = [
    { key: 'wcet_timing', label: '执行耗时分布', tip: '单核 T_solo 与多核并发 T_corun 实测耗时直方图、分位箱线图与实测最大耗时对比' },
  ]
  if (payload.value?.pmu_topology) {
    list.push({
      key: 'pmu_attribution',
      label: 'PMU 性能计数',
      tip: 'Linux perf 采集的硬件事件原始计数值（cycles / instructions / cache-misses / bus-cycles / dTLB-misses）及算术派生比例',
    })
  }
  list.push(
    { key: 'channel_coupling', label: '通道耦合与占空比', tip: '占空比步进响应曲线、单通道同构饱和增益与多通道耦合协同系数 η_synergy' },
    { key: 'steady_ecdf', label: '稳态置信区间 ECDF', tip: 'Solo vs Co-Run 经验累积分布曲线与非参数 Bootstrap 95% 置信区间稳态检验' },
  )
  if (payload.value && payload.value.source !== 'live_board') {
    list.push({
      key: 'mechanisms',
      label: '调参机制对比',
      tip: '多类最坏干扰搜索机制综合指标对比与减速强度敏感区间分析',
    })
  }
  return list
})

function isPaLayerPinned(k: PaLayerKey): boolean {
  return pinnedPaLayers.value.includes(k)
}

function togglePinPaLayer(k: PaLayerKey) {
  const idx = pinnedPaLayers.value.indexOf(k)
  if (idx >= 0) pinnedPaLayers.value.splice(idx, 1)
  else pinnedPaLayers.value.push(k)
}

const visiblePinnedPaLayers = computed(() =>
  pinnedPaLayers.value.filter(
    (k) => k !== paLayer.value && availablePaLayers.value.some((a) => a.key === k),
  ),
)

function paLayerLabel(k: PaLayerKey): string {
  return availablePaLayers.value.find((a) => a.key === k)?.label || k
}

async function loadAnalysis() {
  loading.value = true
  errMsg.value = ''
  try {
    const res = await contentionApi.getPaperAnalysis(props.boardId || undefined, dataSourceMode.value)
    payload.value = res.data
  } catch (err: any) {
    errMsg.value = `加载多论文数据分析失败：${err.response?.data?.detail || err.message}`
  } finally {
    loading.value = false
  }
}

watch(() => [props.boardId, dataSourceMode.value], () => {
  loadAnalysis()
})

onMounted(() => {
  loadAnalysis()
})

async function copyText(content: string, label: string) {
  try {
    await navigator.clipboard.writeText(content)
    copyToast.value = `已复制 ${label} 到剪贴板`
    setTimeout(() => {
      copyToast.value = ''
    }, 3000)
  } catch {
    showExportDrawer.value = true
  }
}

const maxSynergyPct = computed(() => {
  let mx = 50
  for (const r of payload.value?.tim_coupling?.combined_synergy || []) {
    mx = Math.max(mx, r.actual_net_pct, r.expected_linear_pct)
  }
  return mx * 1.12
})

const maxSinglePct = computed(() => {
  let mx = 40
  for (const s of payload.value?.tim_coupling?.single_channels || []) {
    mx = Math.max(mx, s.multi_core_net_pct || 0, s.one_core_net_pct || 0)
  }
  return mx * 1.15
})

// Slow & Steady ECDF SVG 曲线坐标计算 (含二维十字准星 X, Y(X))
const ecdfHoverMs = ref<number | null>(null)
const ecdfHoverSvgY = ref<number | null>(null)

function stepCdfAt(pts: Array<{ ms: number; cdf: number }>, ms: number): number {
  if (!pts.length || ms < pts[0].ms) return 0
  let cur = 0
  for (const p of pts) {
    if (p.ms <= ms) cur = p.cdf
    else break
  }
  return Math.min(1, Math.max(0, cur))
}

const ecdfSvg = computed(() => {
  const ss = payload.value?.slow_and_steady
  if (!ss || !ss.corun_ecdf?.length) return null
  const W = 540
  const H = 220
  const padL = 46
  const padR = 20
  const padT = 18
  const padB = 34
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const allMs = [
    ...ss.solo_ecdf.map((p) => p.ms),
    ...ss.corun_ecdf.map((p) => p.ms),
  ]
  const minX = Math.max(0, Math.min(...allMs) * 0.9)
  const maxX = Math.max(...allMs) * 1.06 || 10
  const spanX = Math.max(0.5, maxX - minX)

  const xOf = (ms: number) => padL + ((ms - minX) / spanX) * innerW
  const yOf = (cdf: number) => padT + innerH - cdf * innerH

  const buildStepPath = (pts: Array<{ ms: number; cdf: number }>) => {
    if (!pts.length) return ''
    const cmds: string[] = [`M${xOf(pts[0].ms).toFixed(1)},${yOf(0).toFixed(1)}`]
    for (let i = 0; i < pts.length; i++) {
      const x = xOf(pts[i].ms).toFixed(1)
      const y = yOf(pts[i].cdf).toFixed(1)
      cmds.push(`L${x},${y}`)
      if (i + 1 < pts.length) {
        cmds.push(`L${xOf(pts[i + 1].ms).toFixed(1)},${y}`)
      }
    }
    return cmds.join(' ')
  }

  const xTicks = [0, 0.25, 0.5, 0.75, 1].map((r) => {
    const val = minX + r * spanX
    return { x: xOf(val), label: val.toFixed(1) }
  })
  const yTicks = [0, 0.5, 0.9, 0.95, 1].map((q) => ({
    y: yOf(q),
    label: q === 0.95 ? 'P95' : q === 0.9 ? 'P90' : q === 0.5 ? 'P50' : `${Math.round(q * 100)}%`,
  }))

  let crosshair: null | {
    cx: number
    cy: number
    color: string
    xLabel: string
    yShort: string
    xPillX: number
    yPillY: number
    boxX: number
    boxY: number
    boxW: number
    boxH: number
    points: Array<{ id: string; label: string; yFmt: string; cy: number; color: string; isPrimary: boolean }>
  } = null

  if (ecdfHoverMs.value !== null) {
    const t = ecdfHoverMs.value
    const cx = xOf(t)
    const cVal = stepCdfAt(ss.corun_ecdf, t) * 100
    const sVal = stepCdfAt(ss.solo_ecdf, t) * 100
    const rawPts = [
      { id: 'corun', label: '多核 CDF', yVal: cVal, yFmt: `${cVal.toFixed(1)}%`, cy: yOf(cVal / 100), color: '#2b4c7e' },
      { id: 'solo', label: '单核 CDF', yVal: sVal, yFmt: `${sVal.toFixed(1)}%`, cy: yOf(sVal / 100), color: '#3d6b66' },
    ]
    const targetY = ecdfHoverSvgY.value ?? rawPts[0].cy
    const best = Math.abs(rawPts[1].cy - targetY) < Math.abs(rawPts[0].cy - targetY) ? rawPts[1] : rawPts[0]
    const points = rawPts.map((p) => ({ ...p, isPrimary: p.id === best.id }))
    const boxW = 158
    const boxH = 52
    const boxX = cx + 10 + boxW > W - padR ? Math.max(padL + 4, cx - boxW - 10) : cx + 10
    const boxY = Math.min(padT + innerH - boxH - 4, Math.max(padT + 4, best.cy - boxH / 2))
    crosshair = {
      cx,
      cy: best.cy,
      color: best.color,
      xLabel: `${t.toFixed(2)} ms`,
      yShort: `${best.yVal.toFixed(0)}%`,
      xPillX: Math.min(W - padR - 78, Math.max(padL, cx - 39)),
      yPillY: Math.min(padT + innerH - 14, Math.max(padT, best.cy - 7)),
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
    minX,
    spanX,
    soloPath: buildStepPath(ss.solo_ecdf),
    corunPath: buildStepPath(ss.corun_ecdf),
    p50X: xOf(ss.corun_p50_ms),
    p95X: xOf(ss.corun_p95_ms),
    xTicks,
    yTicks,
    crosshair,
  }
})

function onPaEcdfMove(ev: MouseEvent) {
  if (!ecdfSvg.value) return
  const svg = ev.currentTarget as SVGSVGElement
  const rect = svg.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  const vx = ((ev.clientX - rect.left) / rect.width) * ecdfSvg.value.W
  const vy = ((ev.clientY - rect.top) / rect.height) * ecdfSvg.value.H
  const rx = (vx - ecdfSvg.value.padL) / ecdfSvg.value.innerW
  if (rx < 0 || rx > 1) {
    ecdfHoverMs.value = null
    ecdfHoverSvgY.value = null
    return
  }
  ecdfHoverMs.value = Number((ecdfSvg.value.minX + rx * ecdfSvg.value.spanX).toFixed(2))
  ecdfHoverSvgY.value = vy
}

function onPaEcdfLeave() {
  ecdfHoverMs.value = null
  ecdfHoverSvgY.value = null
}

// TIM 占空比响应曲线 SVG (含二维十字准星 X=占空比%, Y=减速比×)
const dutyHoverPct = ref<number | null>(null)
const dutyHoverSvgY = ref<number | null>(null)

const dutyCurveSvg = computed(() => {
  const pts = payload.value?.duty_response_curve || []
  if (pts.length < 2) return null
  const W = 520
  const H = 195
  const padL = 44
  const padR = 18
  const padT = 16
  const padB = 30
  const innerW = W - padL - padR
  const innerH = H - padT - padB
  const maxY = Math.max(2.1, ...pts.map((p) => Math.max(p.cache_if, p.mem_if, p.hetero_if))) * 1.04
  const minY = 0.96

  const xOf = (duty: number) => padL + (duty / 100) * innerW
  const yOf = (val: number) => padT + innerH - ((val - minY) / (maxY - minY)) * innerH

  const interpDuty = (key: 'cache_if' | 'mem_if' | 'hetero_if', d: number) => {
    if (d <= pts[0].duty_pct) return pts[0][key]
    if (d >= pts[pts.length - 1].duty_pct) return pts[pts.length - 1][key]
    for (let i = 0; i < pts.length - 1; i++) {
      const a = pts[i]
      const b = pts[i + 1]
      if (d >= a.duty_pct && d <= b.duty_pct) {
        const span = Math.max(1e-6, b.duty_pct - a.duty_pct)
        return a[key] + ((d - a.duty_pct) / span) * (b[key] - a[key])
      }
    }
    return pts[pts.length - 1][key]
  }

  const lineOf = (key: 'cache_if' | 'mem_if' | 'hetero_if') =>
    pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(p.duty_pct).toFixed(1)},${yOf(p[key]).toFixed(1)}`).join(' ')

  let crosshair: null | {
    cx: number
    cy: number
    color: string
    xLabel: string
    yShort: string
    boxX: number
    boxY: number
    boxW: number
    boxH: number
    points: Array<{ id: string; label: string; yFmt: string; cy: number; color: string; isPrimary: boolean }>
  } = null

  if (dutyHoverPct.value !== null) {
    const d = dutyHoverPct.value
    const cx = xOf(d)
    const vHet = interpDuty('hetero_if', d)
    const vMem = interpDuty('mem_if', d)
    const vCache = interpDuty('cache_if', d)
    const rawPts = [
      { id: 'hetero', label: '三通道异构', yVal: vHet, yFmt: `${vHet.toFixed(2)}×`, cy: yOf(vHet), color: '#3d6b66' },
      { id: 'mem', label: '纯内存写流', yVal: vMem, yFmt: `${vMem.toFixed(2)}×`, cy: yOf(vMem), color: '#2b4c7e' },
      { id: 'cache', label: '纯缓存写', yVal: vCache, yFmt: `${vCache.toFixed(2)}×`, cy: yOf(vCache), color: '#876240' },
    ]
    const targetY = dutyHoverSvgY.value ?? rawPts[0].cy
    let best = rawPts[0]
    for (const p of rawPts) {
      if (Math.abs(p.cy - targetY) < Math.abs(best.cy - targetY)) best = p
    }
    const points = rawPts.map((p) => ({ ...p, isPrimary: p.id === best.id }))
    const boxW = 166
    const boxH = 66
    const boxX = cx + 10 + boxW > W - padR ? Math.max(padL + 4, cx - boxW - 10) : cx + 10
    const boxY = Math.min(padT + innerH - boxH - 2, Math.max(padT + 2, best.cy - boxH / 2))
    crosshair = {
      cx,
      cy: best.cy,
      color: best.color,
      xLabel: `${d.toFixed(1)}%`,
      yShort: `${best.yVal.toFixed(2)}×`,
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
    cachePath: lineOf('cache_if'),
    memPath: lineOf('mem_if'),
    heteroPath: lineOf('hetero_if'),
    nodes: pts.map((p) => ({
      ...p,
      cx: xOf(p.duty_pct),
      yCache: yOf(p.cache_if),
      yMem: yOf(p.mem_if),
      yHetero: yOf(p.hetero_if),
    })),
    crosshair,
  }
})

function onPaDutyMove(ev: MouseEvent) {
  if (!dutyCurveSvg.value) return
  const svg = ev.currentTarget as SVGSVGElement
  const rect = svg.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  const vx = ((ev.clientX - rect.left) / rect.width) * dutyCurveSvg.value.W
  const vy = ((ev.clientY - rect.top) / rect.height) * dutyCurveSvg.value.H
  const rx = (vx - dutyCurveSvg.value.padL) / dutyCurveSvg.value.innerW
  if (rx < 0 || rx > 1) {
    dutyHoverPct.value = null
    dutyHoverSvgY.value = null
    return
  }
  dutyHoverPct.value = Number((rx * 100).toFixed(1))
  dutyHoverSvgY.value = vy
}

function onPaDutyLeave() {
  dutyHoverPct.value = null
  dutyHoverSvgY.value = null
}
</script>

<template>
  <div class="paper-analytics">
    <!-- 顶部数据源与导出控制台（默认仅显示当前开发板真实测量数据） -->
    <div class="pa-toolbar card">
      <div class="pat-left">
        <div>
          <h3>{{ panelHeaderTitle }}</h3>
          <p v-if="payload">
            目标微架构节点：<strong>{{ payload.board_title }}</strong>
            <span v-if="payload.source === 'live_board'" class="src-badge live_board">
              实板真实测量数据 (共 {{ payload.live_record_count }} 组)
            </span>
            <span v-else-if="payload.source === 'empty_live'" class="src-badge">
              当前开发板暂无实板测量记录
            </span>
            <span v-else class="src-badge reference">
              内置微架构参考样本（非当前实板运行）
            </span>
          </p>
        </div>
      </div>

      <div class="pat-actions">
        <select v-model="dataSourceMode" class="src-select">
          <option value="live">数据源: 仅展示当前开发板实测数据 (默认)</option>
          <option value="reference">数据源: 查看内置示例参考集 (演示用)</option>
        </select>
        <button
          v-if="payload?.exports"
          class="btn-exp"
          @click="copyText(payload.exports.latex, 'LaTeX booktabs 三线表')"
        >
          复制 LaTeX 三线表
        </button>
        <button
          v-if="payload?.exports"
          class="btn-exp"
          @click="copyText(payload.exports.markdown, 'Markdown 统计报告表')"
        >
          复制 Markdown 表
        </button>
        <button class="btn-exp dark" @click="showExportDrawer = !showExportDrawer">
          {{ showExportDrawer ? '▾ 收起报告表格源码' : '预览统计报告表格' }}
        </button>
      </div>
    </div>

    <div v-if="copyToast" class="toast-ok">[OK] {{ copyToast }}</div>
    <div v-if="errMsg" class="toast-err">[ERR] {{ errMsg }}</div>

    <!-- 可展开的 LaTeX / Markdown 报告表格代码预览 -->
    <div v-if="showExportDrawer && payload?.exports" class="export-drawer card">
      <div class="ed-head">
        <div class="ed-tabs">
          <button :class="{ active: exportTab === 'latex' }" @click="exportTab = 'latex'">
            LaTeX (booktabs 标准三线表)
          </button>
          <button :class="{ active: exportTab === 'markdown' }" @click="exportTab = 'markdown'">
            Markdown (多核争用评估报告表)
          </button>
        </div>
        <button
          class="btn-exp"
          @click="copyText(exportTab === 'latex' ? payload.exports.latex : payload.exports.markdown, exportTab.toUpperCase())"
        >
          复制当前表格源码
        </button>
      </div>
      <pre class="ed-pre">{{ exportTab === 'latex' ? payload.exports.latex : payload.exports.markdown }}</pre>
    </div>

    <div v-if="loading && !payload" class="card">正在计算共享资源拓扑、通道耦合与统计指标...</div>

    <template v-if="payload">
      <div v-if="payload.source === 'empty_live'" class="card" style="padding: 18px; text-align: center">
        <strong style="font-size: 14px; color: #1f2937">当前开发板暂无实板测量数据（已默认隐藏内置示例数据，防止与真机结果混淆）。</strong>
        <p style="margin: 8px 0 12px; font-size: 12.5px; color: #526071">
          请先在「逐核干扰实测」或「批量矩阵批跑」中点击「下发板端实测」采集真机数据；若仅想体验分布图表，可临时切换查看内置示例集：
        </p>
        <button type="button" class="btn-exp dark" @click="dataSourceMode = 'reference'">
          临时查看内置示例参考集
        </button>
      </div>

      <template v-else>
      <!-- 一级分层切换栏（避免多块大型图表纵向堆叠，支持按需固定对照模块） -->
      <div class="pa-layer-bar">
        <span class="pal-prefix">分析层级：</span>
        <div
          v-for="ly in availablePaLayers"
          :key="ly.key"
          class="pal-chip"
          :class="{ active: paLayer === ly.key, pinned: isPaLayerPinned(ly.key) }"
        >
          <button
            type="button"
            class="pal-btn"
            :class="{ active: paLayer === ly.key }"
            :title="ly.tip"
            @click="selectPaLayer(ly.key)"
          >
            {{ ly.label }}
          </button>
          <button
            type="button"
            class="pal-pin"
            :class="{ on: isPaLayerPinned(ly.key) }"
            :title="isPaLayerPinned(ly.key) ? `取消固定「${ly.label}」` : `固定「${ly.label}」到下方对照`"
            @click.stop="togglePinPaLayer(ly.key)"
          >
            {{ isPaLayerPinned(ly.key) ? '📌' : '⊕' }}
          </button>
        </div>
        <button
          v-if="pinnedPaLayers.length > 0"
          type="button"
          class="pal-clear"
          @click="pinnedPaLayers = []"
        >
          清空固定 ({{ pinnedPaLayers.length }})
        </button>
      </div>

      <!-- ===== 层级 1：实时 WCET 与时序分布（单图聚焦） ===== -->
      <MulticoreTimingViewer
        v-if="(paLayer === 'wcet_timing' || isPaLayerPinned('wcet_timing')) && payload.multicore_timing_profile"
        :profile="payload.multicore_timing_profile"
        :board-title="payload.board_title"
      />

      <!-- ===== 层级 2：通道耦合与占空比（二级单图切换） ===== -->
      <div
        v-if="paLayer === 'channel_coupling' || visiblePinnedPaLayers.includes('channel_coupling')"
        class="card"
      >
        <div class="pa-sub-bar">
          <div class="pas-tabs">
            <span class="pal-prefix">子视图：</span>
            <button
              v-if="dutyCurveSvg"
              type="button"
              :class="{ active: couplingSubTab === 'duty_curve' }"
              @click="couplingSubTab = 'duty_curve'"
            >
              占空比步进响应曲线
            </button>
            <button
              type="button"
              :class="{ active: couplingSubTab === 'single_ch' }"
              @click="couplingSubTab = 'single_ch'"
            >
              单通道同构饱和增益 ({{ payload.tim_coupling.single_channels.length }})
            </button>
            <button
              type="button"
              :class="{ active: couplingSubTab === 'synergy_eta' }"
              @click="couplingSubTab = 'synergy_eta'"
            >
              多通道耦合协同 η ({{ payload.tim_coupling.combined_synergy.length }})
            </button>
          </div>
          <button
            v-if="paLayer !== 'channel_coupling'"
            type="button"
            class="pal-clear"
            @click="togglePinPaLayer('channel_coupling')"
          >
            ✕ 取消固定
          </button>
        </div>

        <!-- 子图 A: 占空比步进响应曲线 (单图聚焦) -->
        <div v-if="couplingSubTab === 'duty_curve' && dutyCurveSvg" class="duty-box" style="margin-top: 4px; padding-top: 0; border-top: none">
          <div class="duty-title">
            占空比步进响应曲线 (0% → 100%)
            <span class="mini-lg"><i class="dot hetero"></i>三通道异构</span>
            <span class="mini-lg"><i class="dot mem"></i>纯内存写流</span>
            <span class="mini-lg"><i class="dot cache"></i>纯缓存写</span>
          </div>
          <svg
            :viewBox="`0 0 ${dutyCurveSvg.W} ${dutyCurveSvg.H}`"
            class="pa-svg"
            style="cursor: crosshair; max-height: 290px"
            @mousemove="onPaDutyMove"
            @mouseleave="onPaDutyLeave"
          >
            <path :d="dutyCurveSvg.cachePath" fill="none" stroke="#876240" stroke-width="2" stroke-dasharray="4 3" />
            <path :d="dutyCurveSvg.memPath" fill="none" stroke="#2b4c7e" stroke-width="2.2" />
            <path :d="dutyCurveSvg.heteroPath" fill="none" stroke="#3d6b66" stroke-width="2.5" />
            <g v-for="nd in dutyCurveSvg.nodes" :key="nd.duty_pct">
              <circle :cx="nd.cx" :cy="nd.yHetero" r="3.8" fill="#3d6b66" />
              <circle :cx="nd.cx" :cy="nd.yMem" r="3.3" fill="#2b4c7e" />
              <text :x="nd.cx" :y="dutyCurveSvg.H - 8" text-anchor="middle" font-size="10.5" fill="#475569">
                {{ nd.duty_pct }}%
              </text>
            </g>
            <g v-if="dutyCurveSvg.crosshair" style="pointer-events: none">
              <line :x1="dutyCurveSvg.crosshair.cx" :y1="dutyCurveSvg.padT" :x2="dutyCurveSvg.crosshair.cx" :y2="dutyCurveSvg.H - dutyCurveSvg.padB" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
              <line :x1="dutyCurveSvg.padL" :y1="dutyCurveSvg.crosshair.cy" :x2="dutyCurveSvg.W - dutyCurveSvg.padR" :y2="dutyCurveSvg.crosshair.cy" :stroke="dutyCurveSvg.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
              <g v-for="pt in dutyCurveSvg.crosshair.points" :key="'dc-pt-' + pt.id">
                <circle :cx="dutyCurveSvg.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 4 : 3" :fill="pt.color" stroke="#ffffff" stroke-width="1" />
              </g>
              <rect :x="dutyCurveSvg.crosshair.boxX" :y="dutyCurveSvg.crosshair.boxY" :width="dutyCurveSvg.crosshair.boxW" :height="dutyCurveSvg.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
              <text :x="dutyCurveSvg.crosshair.boxX + 7" :y="dutyCurveSvg.crosshair.boxY + 13" font-size="9.2" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">占空比 X = {{ dutyCurveSvg.crosshair.xLabel }}</text>
              <g v-for="(pt, pi) in dutyCurveSvg.crosshair.points" :key="'dc-row-' + pt.id">
                <rect :x="dutyCurveSvg.crosshair.boxX + 7" :y="dutyCurveSvg.crosshair.boxY + 19 + pi * 14" width="6.5" height="6.5" rx="1" :fill="pt.color" />
                <text :x="dutyCurveSvg.crosshair.boxX + 17" :y="dutyCurveSvg.crosshair.boxY + 25.5 + pi * 14" font-size="8.9" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? pt.color : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
              </g>
            </g>
          </svg>
        </div>

        <!-- 子图 B: 单通道 1核 vs 多核同构饱和增益 -->
        <div v-else-if="couplingSubTab === 'single_ch'">
          <div class="sec-hd" style="margin-bottom: 8px">
            <div style="display: flex; align-items: center; gap: 8px">
              <h4>单通道隔离强度与同构多核饱和增益</h4>
              <span class="rvs-info-dot" data-hover-tip="对比单核单位施压与多核同构施压的净干扰增幅 ΔT%，识别各独立通道的饱和余量。">说明</span>
            </div>
          </div>
          <div class="single-ch-list">
            <div v-for="sc in payload.tim_coupling.single_channels" :key="sc.channel" class="sch-item">
              <div class="sch-top">
                <strong>{{ sc.channel_label }}</strong>
                <span class="sch-meta">
                  <template v-if="sc.one_core_slowdown">1核: {{ sc.one_core_slowdown }}× → </template>
                  多核峰值: <em>{{ sc.multi_core_slowdown }}× (+{{ sc.multi_core_net_pct }}%)</em>
                  <span v-if="sc.saturation_gain_ratio" class="gain-pill">
                    {{ sc.saturation_gain_ratio }}×
                  </span>
                </span>
              </div>
              <div class="dual-bars">
                <div
                  v-if="sc.one_core_net_pct !== null"
                  class="db-bar one"
                  :style="{ width: `${Math.min(100, (sc.one_core_net_pct / maxSinglePct) * 100)}%` }"
                >
                  1C: +{{ sc.one_core_net_pct }}%
                </div>
                <div
                  class="db-bar multi"
                  :style="{ width: `${Math.min(100, (sc.multi_core_net_pct / maxSinglePct) * 100)}%` }"
                >
                  多核: +{{ sc.multi_core_net_pct }}%
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- 子图 C: 多通道混合耦合协同系数 η_synergy -->
        <div v-else>
          <div class="sec-hd" style="margin-bottom: 8px">
            <div style="display: flex; align-items: center; gap: 8px">
              <h4>多通道耦合协同系数 η<sub>synergy</sub></h4>
              <span class="rvs-info-dot" data-hover-tip="η = ΔT_comb / ΣΔT_single。区分超线性跨层联动恶化 (η > 1.08) 与总线队列打满导致的亚线性饱和掩蔽 (η < 0.85)。">公式</span>
            </div>
          </div>
          <div v-if="payload.tim_coupling.combined_synergy.length === 0" class="empty-note">
            当前实测记录均为单通道同构运行；运行异构组合或「多通道耦合矩阵扫描」后自动解耦 η<sub>synergy</sub>。
          </div>
          <div v-else class="syn-list">
            <div v-for="(sr, idx) in payload.tim_coupling.combined_synergy" :key="idx" class="syn-card">
              <div class="syn-head">
                <strong>{{ sr.label }}</strong>
                <span class="eta-badge" :class="sr.regime">
                  η = {{ sr.synergy_eta }} · {{ sr.regime_label }}
                </span>
              </div>
              <div class="syn-sub">
                并发减速 <strong>{{ sr.actual_slowdown }}×</strong> (P95: {{ sr.p95_slowdown }}×) ·
                {{ sr.channel_names.join(' + ') }}
              </div>
              <div class="syn-bars">
                <div class="sb-row">
                  <span>线性叠加预期</span>
                  <div class="sb-track">
                    <div
                      class="sb-fill expected"
                      :style="{ width: `${Math.min(100, (sr.expected_linear_pct / maxSynergyPct) * 100)}%` }"
                    ></div>
                  </div>
                  <code>+{{ sr.expected_linear_pct }}%</code>
                </div>
                <div class="sb-row">
                  <span>实测多通道 ΔT</span>
                  <div class="sb-track">
                    <div
                      class="sb-fill actual"
                      :class="sr.regime"
                      :style="{ width: `${Math.min(100, (sr.actual_net_pct / maxSynergyPct) * 100)}%` }"
                    ></div>
                  </div>
                  <code>+{{ sr.actual_net_pct }}%</code>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- ===== 层级 3：分位数 95% 置信区间与稳态 ECDF（顶部指标带 + 单图聚焦） ===== -->
      <div
        v-if="paLayer === 'steady_ecdf' || visiblePinnedPaLayers.includes('steady_ecdf')"
        class="card"
      >
        <div class="sec-hd" style="display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap">
          <div style="display: flex; align-items: center; gap: 8px">
            <h4>Solo vs Co-Run 经验累积分布曲线 (ECDF) 与 Bootstrap 95% 置信区间</h4>
            <span class="rvs-info-dot" data-hover-tip="基于 Bootstrap 秩次统计量评估置信区间相对半宽波动率 CI_var，校验样本是否满足 ≤ 5% 稳态判据。">判据</span>
          </div>
          <div class="ss-foot" style="margin-top: 0; padding-top: 0; border-top: none">
            <span>Wilcoxon <code>p = {{ payload.slow_and_steady.wilcoxon_p }}</code></span>
            <span>CV <code>{{ payload.slow_and_steady.cv_pct }}%</code></span>
            <span>N = <code>{{ payload.slow_and_steady.sample_n }}</code></span>
            <button
              v-if="paLayer !== 'steady_ecdf'"
              type="button"
              class="pal-clear"
              @click="togglePinPaLayer('steady_ecdf')"
            >
              ✕ 取消固定
            </button>
          </div>
        </div>

        <div class="ss-kpis four-inline" style="margin-bottom: 10px">
          <div class="ssk-box">
            <span>中位数减速比 (P50)</span>
            <strong>{{ payload.slow_and_steady.slowdown_p50 }}×</strong>
            <small>95% CI: [{{ payload.slow_and_steady.median_ci95[0] }}×, {{ payload.slow_and_steady.median_ci95[1] }}×]</small>
          </div>
          <div class="ssk-box hl">
            <span>长尾减速比 (P95)</span>
            <strong>{{ payload.slow_and_steady.slowdown_p95 }}×</strong>
            <small>95% CI: [{{ payload.slow_and_steady.p95_ci95[0] }}×, {{ payload.slow_and_steady.p95_ci95[1] }}×]</small>
          </div>
          <div class="ssk-box">
            <span>P99 / 实测最大减速比</span>
            <strong>{{ payload.slow_and_steady.slowdown_p99 }}× / {{ payload.slow_and_steady.slowdown_max }}×</strong>
            <small>P95: {{ payload.slow_and_steady.corun_p95_ms }} ms (IQR {{ payload.slow_and_steady.corun_iqr_ms }}ms)</small>
          </div>
          <div class="ssk-box" :class="{ ok: payload.slow_and_steady.is_steady_ci_5pct }">
            <span>CI 稳态收敛 (≤ 5%)</span>
            <strong>±{{ payload.slow_and_steady.p95_ci_var_pct }}%</strong>
            <small>{{ payload.slow_and_steady.is_steady_ci_5pct ? '达标 (≤5%)' : '建议增至 N≥8' }}</small>
          </div>
        </div>

        <div v-if="ecdfSvg">
          <div class="ecdf-legend">
            <span><i class="ln green"></i> Solo 单核隔离</span>
            <span><i class="ln amber"></i> Co-Run 多核争用</span>
            <span><i class="ln dash"></i> P50 / P95 分位线</span>
          </div>
          <svg
            :viewBox="`0 0 ${ecdfSvg.W} ${ecdfSvg.H}`"
            class="pa-svg"
            style="cursor: crosshair; max-height: 280px"
            @mousemove="onPaEcdfMove"
            @mouseleave="onPaEcdfLeave"
          >
            <g v-for="(yt, yi) in ecdfSvg.yTicks" :key="yi">
              <line :x1="ecdfSvg.padL" :y1="yt.y" :x2="ecdfSvg.W - ecdfSvg.padR" :y2="yt.y" stroke="#e2e8f0" stroke-width="1" />
              <text :x="ecdfSvg.padL - 6" :y="yt.y + 4" text-anchor="end" font-size="10" fill="#64748b">{{ yt.label }}</text>
            </g>
            <line :x1="ecdfSvg.p50X" :y1="ecdfSvg.padT" :x2="ecdfSvg.p50X" :y2="ecdfSvg.H - ecdfSvg.padB" stroke="#94a3b8" stroke-dasharray="4 3" />
            <line :x1="ecdfSvg.p95X" :y1="ecdfSvg.padT" :x2="ecdfSvg.p95X" :y2="ecdfSvg.H - ecdfSvg.padB" stroke="#876240" stroke-dasharray="4 3" />
            <path :d="ecdfSvg.soloPath" fill="none" stroke="#3d6b66" stroke-width="2.2" />
            <path :d="ecdfSvg.corunPath" fill="none" stroke="#2b4c7e" stroke-width="2.4" />
            <g v-for="(xt, xi) in ecdfSvg.xTicks" :key="xi">
              <text :x="xt.x" :y="ecdfSvg.H - 9" text-anchor="middle" font-size="10.5" fill="#475569">{{ xt.label }} ms</text>
            </g>
            <g v-if="ecdfSvg.crosshair" style="pointer-events: none">
              <line :x1="ecdfSvg.crosshair.cx" :y1="ecdfSvg.padT" :x2="ecdfSvg.crosshair.cx" :y2="ecdfSvg.H - ecdfSvg.padB" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
              <line :x1="ecdfSvg.padL" :y1="ecdfSvg.crosshair.cy" :x2="ecdfSvg.W - ecdfSvg.padR" :y2="ecdfSvg.crosshair.cy" :stroke="ecdfSvg.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
              <g v-for="pt in ecdfSvg.crosshair.points" :key="'pe-pt-' + pt.id">
                <circle :cx="ecdfSvg.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 4 : 3" :fill="pt.color" stroke="#ffffff" stroke-width="1" />
              </g>
              <rect :x="ecdfSvg.crosshair.xPillX" :y="ecdfSvg.H - ecdfSvg.padB + 2" width="78" height="14" rx="2" fill="#1e293b" />
              <text :x="ecdfSvg.crosshair.xPillX + 39" :y="ecdfSvg.H - ecdfSvg.padB + 12" text-anchor="middle" font-size="8.6" font-weight="700" fill="#f8fafc" font-family="Consolas, monospace">X={{ ecdfSvg.crosshair.xLabel }}</text>
              <rect x="2" :y="ecdfSvg.crosshair.yPillY" :width="ecdfSvg.padL - 5" height="14" rx="2" :fill="ecdfSvg.crosshair.color" />
              <text :x="2 + (ecdfSvg.padL - 5) / 2" :y="ecdfSvg.crosshair.yPillY + 10" text-anchor="middle" font-size="8.4" font-weight="700" fill="#ffffff" font-family="Consolas, monospace">{{ ecdfSvg.crosshair.yShort }}</text>
              <rect :x="ecdfSvg.crosshair.boxX" :y="ecdfSvg.crosshair.boxY" :width="ecdfSvg.crosshair.boxW" :height="ecdfSvg.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
              <text :x="ecdfSvg.crosshair.boxX + 7" :y="ecdfSvg.crosshair.boxY + 13" font-size="9.2" font-weight="700" fill="#0f172a" font-family="Consolas, monospace">X = {{ ecdfSvg.crosshair.xLabel }}</text>
              <g v-for="(pt, pi) in ecdfSvg.crosshair.points" :key="'pe-row-' + pt.id">
                <rect :x="ecdfSvg.crosshair.boxX + 7" :y="ecdfSvg.crosshair.boxY + 19 + pi * 14" width="6.5" height="6.5" rx="1" :fill="pt.color" />
                <text :x="ecdfSvg.crosshair.boxX + 17" :y="ecdfSvg.crosshair.boxY + 25.5 + pi * 14" font-size="9" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? pt.color : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
              </g>
            </g>
          </svg>
        </div>
      </div>

      <!-- ===== 层级 4：纯粹 PMU 硬件性能计数（perf 原始事件计数值 + 算术派生比例） ===== -->
      <div
        v-if="(paLayer === 'pmu_attribution' || visiblePinnedPaLayers.includes('pmu_attribution')) && payload.pmu_topology"
        class="card"
      >
        <div class="pa-sub-bar">
          <div class="pas-tabs">
            <span class="pal-prefix">计数视图：</span>
            <button
              type="button"
              :class="{ active: pmuSubTab === 'raw_counts' }"
              @click="pmuSubTab = 'raw_counts'"
            >
              perf 原始事件计数值 ({{ payload.pmu_topology.raw_pmu_rows?.length || 0 }})
            </button>
            <button
              type="button"
              :class="{ active: pmuSubTab === 'derived_ratios' }"
              @click="pmuSubTab = 'derived_ratios'"
            >
              算术派生比例 (CPI / 缺失率 / MPKI)
            </button>
          </div>
          <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap">
            <span
              class="pmu-src-pill"
              :class="payload.pmu_topology.pmu_mode === 'hardware_perf' ? 'ok' : 'warn'"
            >
              {{
                payload.pmu_topology.pmu_mode === 'hardware_perf'
                  ? '✓ 实板 Linux perf 硬件寄存器计数'
                  : '未开启 perf 硬件采集（仅参考值）'
              }}
            </span>
            <small v-if="payload.pmu_topology.source_run_name" style="color: #526071; font-size: 11.5px">
              记录：{{ payload.pmu_topology.source_run_name }}
            </small>
            <button
              v-if="paLayer !== 'pmu_attribution'"
              type="button"
              class="pal-clear"
              @click="togglePinPaLayer('pmu_attribution')"
            >
              ✕ 取消固定
            </button>
          </div>
        </div>

        <!-- 子视图 1：Linux perf 原始硬件事件整数计数值表 -->
        <div v-if="pmuSubTab === 'raw_counts'">
          <div
            v-if="payload.pmu_topology.raw_pmu_rows && payload.pmu_topology.raw_pmu_rows.length > 0"
          >
            <table class="pmu-hem-tbl">
              <thead>
                <tr>
                  <th>perf 事件标识符</th>
                  <th>计数器说明</th>
                  <th class="num">单核 Solo 计数值</th>
                  <th class="num">多核并发计数值</th>
                  <th class="num">差值 (ΔCount)</th>
                  <th class="num">相对增减 (Δ%)</th>
                  <th style="width: 155px">Solo vs 并发计数条</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="rw in payload.pmu_topology.raw_pmu_rows" :key="rw.event_key">
                  <td><code>{{ rw.event_key }}</code></td>
                  <td><strong>{{ rw.label }}</strong></td>
                  <td class="num">{{ rw.solo_count.toLocaleString() }}</td>
                  <td class="num"><strong>{{ rw.corun_count.toLocaleString() }}</strong></td>
                  <td class="num">
                    {{ rw.delta_count >= 0 ? '+' : '' }}{{ rw.delta_count.toLocaleString() }}
                  </td>
                  <td class="num">
                    <strong :style="{ color: rw.delta_pct > 15 ? '#8c3727' : '#1e293b' }">
                      {{ rw.delta_pct >= 0 ? '+' : '' }}{{ rw.delta_pct }}%
                    </strong>
                  </td>
                  <td>
                    <div class="pmu-dual-mini">
                      <div
                        class="pdm-bar solo"
                        :style="{
                          width: `${Math.max(3, Math.round((rw.solo_count / Math.max(1, rw.solo_count, rw.corun_count)) * 100))}%`,
                        }"
                        :title="`Solo: ${rw.solo_count.toLocaleString()}`"
                      ></div>
                      <div
                        class="pdm-bar corun"
                        :style="{
                          width: `${Math.max(3, Math.round((rw.corun_count / Math.max(1, rw.solo_count, rw.corun_count)) * 100))}%`,
                        }"
                        :title="`并发: ${rw.corun_count.toLocaleString()}`"
                      ></div>
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-else class="empty-note">
            当前开发板历史记录尚未采集 <code>perf stat</code> 原始硬件计数值。请在多核干扰实验台顶栏勾选
            <strong>☑ PMU</strong> 后点击「下发实测」，平台将在主计时结束后独立运行
            <code>perf stat -e cycles,instructions,cache-references,cache-misses,bus-cycles,dTLB-load-misses</code>
            记录真实计数值；也可点击上方「算术派生比例」查看派生指标。
          </div>
        </div>

        <!-- 子视图 2：由原始计数值直接做除法得到的算术派生比例表 -->
        <div v-else>
          <table class="pmu-hem-tbl">
            <thead>
              <tr>
                <th>派生计数指标与计算公式</th>
                <th>统计含义</th>
                <th class="num">单核 Solo</th>
                <th class="num">多核并发</th>
                <th class="num">相对变化 (Δ%)</th>
                <th style="width: 155px">Solo vs 并发比例条</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in payload.pmu_topology.pmu_table" :key="row.event">
                <td><strong>{{ row.event }}</strong></td>
                <td>{{ row.target_component }}</td>
                <td class="num">{{ row.solo }}</td>
                <td class="num"><strong>{{ row.corun }}</strong></td>
                <td class="num">
                  <strong :style="{ color: row.delta_pct > 15 ? '#8c3727' : '#1e293b' }">
                    {{ row.delta_pct >= 0 ? '+' : '' }}{{ row.delta_pct }}%
                  </strong>
                </td>
                <td>
                  <div class="pmu-dual-mini">
                    <div
                      class="pdm-bar solo"
                      :style="{
                        width: `${Math.max(3, Math.round((row.solo / Math.max(0.001, row.solo, row.corun)) * 100))}%`,
                      }"
                    ></div>
                    <div
                      class="pdm-bar corun"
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

      <!-- ===== 层级 5：仅参考集模式下展示的多类争用调参机制对比 ===== -->
      <div
        v-if="(paLayer === 'mechanisms' || visiblePinnedPaLayers.includes('mechanisms')) && payload.source !== 'live_board'"
        class="card"
      >
        <div class="pa-sub-bar">
          <div class="pas-tabs">
            <span class="pal-prefix">机制视图：</span>
            <button type="button" :class="{ active: mechSubTab === 'overview' }" @click="mechSubTab = 'overview'">
              综合指标与一键调参入口
            </button>
            <button type="button" :class="{ active: mechSubTab === 'sweet_spot' }" @click="mechSubTab = 'sweet_spot'">
              减速强度区间 vs 检出率分布
            </button>
          </div>
          <button
            v-if="paLayer !== 'mechanisms'"
            type="button"
            class="pal-clear"
            @click="togglePinPaLayer('mechanisms')"
          >
            ✕ 取消固定
          </button>
        </div>

        <div v-if="mechSubTab === 'overview'" style="display: flex; flex-direction: column; gap: 12px">
          <div class="fw-grid">
            <div
              v-for="fw in payload.frameworks"
              :key="fw.id"
              class="fw-card card rvs-tip-host"
              style="margin-bottom: 0"
              :style="{ borderTopColor: fw.accent_color }"
            >
              <div class="fw-top">
                <div style="display: flex; justify-content: space-between; align-items: center; gap: 6px">
                  <strong>{{ fw.short_name }}</strong>
                  <span class="rvs-info-dot">机制备注</span>
                </div>
              </div>
              <p class="fw-focus">{{ fw.focus }}</p>
              <button
                class="btn-fw-run"
                @click="emit('launch-framework-autotune', fw.tune_mode)"
              >
                使用「{{ fw.short_name }}」开始搜索 →
              </button>
              <div class="rvs-tip-pop">
                <strong>{{ fw.short_name }}</strong>
                <div style="margin-bottom: 4px; color: #cbd5e1">● {{ fw.c_mechanisms.join('；') }}</div>
                <div style="margin-bottom: 4px; color: #94a3b8">● {{ fw.analysis_metrics.join('；') }}</div>
                <div style="color: #94a3b8; font-size: 11px">{{ fw.venue }}</div>
              </div>
            </div>
          </div>

          <div class="fw-comp-table">
            <div
              v-for="fc in payload.framework_comparison"
              :key="fc.key"
              class="fc-row"
              :data-hover-tip="`${fc.strength}\n(${fc.venue})`"
            >
              <div class="fc-head">
                <strong>{{ fc.name }}</strong>
                <span class="fc-peak">P95 峰值 {{ fc.p95_peak_slowdown }}×</span>
              </div>
              <div class="fc-metrics">
                <span>可观测覆盖: <b>{{ fc.observable_cov_pct }}%</b></span>
                <span>参数掩蔽: <b :class="{ good: fc.masking_pct <= 15 }">{{ fc.masking_pct }}%</b></span>
                <span>退化检出: <b>{{ fc.regression_detect_pct }}%</b></span>
              </div>
            </div>
          </div>
        </div>

        <div v-else>
          <div class="sec-hd">
            <div style="display: flex; align-items: center; gap: 8px">
              <h4>减速强度区间 vs 访存变更检出率分布</h4>
              <span class="rvs-info-dot" data-hover-tip="极端总线饱和区 (4.2~4.7×) 易掩蔽细粒度访存差异，2.2~3.5× 异构区具备最高诊断区分度。">结论</span>
            </div>
          </div>
          <div class="sweet-bars">
            <div v-for="bk in payload.sweet_spot_buckets" :key="bk.range_label" class="sw-row" :class="bk.zone">
              <div class="sw-lbl">
                <strong>{{ bk.range_label }}</strong>
                <span>双目视差滑窗: <b>{{ bk.disparity_detect_pct }}%</b> · 区域特征跟踪: <b>{{ bk.mser_detect_pct }}%</b></span>
              </div>
              <div class="sw-tracks">
                <div class="swt"><div class="swf disp" :style="{ width: `${bk.disparity_detect_pct}%` }"></div></div>
                <div class="swt"><div class="swf mser" :style="{ width: `${bk.mser_detect_pct}%` }"></div></div>
              </div>
            </div>
          </div>
        </div>
      </div>
      </template>
    </template>
  </div>
</template>

<style scoped>
.card { background: #fbfcfd; border-radius: 2px; padding: 12px 14px; border: 1px solid #cfd6e0; border-top: 2px solid var(--rvs-accent); box-shadow: none; margin-bottom: 12px; }
.pa-eyebrow { font-family: 'Consolas', monospace; font-size: 9.8px; font-weight: 700; color: #64748b; letter-spacing: 0.6px; margin-bottom: 2px; }
.pa-toolbar { display: flex; justify-content: space-between; align-items: center; gap: 14px; flex-wrap: wrap; background: #ffffff; border-top: 3px solid #1e3a5f; }
.pat-left h3 { font-size: 15.5px; color: #0f172a; margin-bottom: 4px; }
.pat-left p { font-size: 12px; color: #475569; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.src-badge { font-size: 10.5px; padding: 1px 7px; border-radius: 2px; font-weight: 700; background: #eff6ff; border: 1px solid #bfdbfe; color: #1e3a8a; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.src-badge.live_board { background: #dcfce7; border-color: #86efac; color: #166534; }
.src-badge.reference { background: #fef3c7; border-color: #fcd34d; color: #92400e; }

.pat-actions { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
.src-select { padding: 5px 9px; border-radius: 3px; border: 1px solid #cbd5e1; font-size: 12px; background: #fff; font-weight: 600; color: #1e293b; }
.btn-exp { background: #f8fafc; border: 1px solid #94a3b8; color: #1e293b; padding: 5px 11px; border-radius: 3px; font-size: 12px; font-weight: 600; cursor: pointer; }
.btn-exp:hover { background: #eef2f6; }
.btn-exp.dark { background: #1e3a5f; color: #fff; border-color: #1e3a5f; }

.toast-ok { background: #f0fdf4; border: 1px solid #86efac; color: #166534; padding: 7px 12px; border-radius: 3px; font-size: 12.5px; margin-bottom: 10px; font-weight: 600; }
.toast-err { background: #fef2f2; border: 1px solid #fca5a5; color: #991b1b; padding: 7px 12px; border-radius: 3px; font-size: 12.5px; margin-bottom: 10px; }

.export-drawer { background: #111827; color: #e2e8f0; border-color: #1e293b; }
.ed-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; gap: 10px; flex-wrap: wrap; }
.ed-tabs { display: flex; gap: 5px; }
.ed-tabs button { background: #1e293b; color: #cbd5e1; border: 1px solid #334155; padding: 5px 11px; border-radius: 2px; font-size: 11.5px; cursor: pointer; font-weight: 600; }
.ed-tabs button.active { background: #4a6585; color: #ffffff; border-color: #4a6585; }
.ed-pre { background: #090d16; padding: 10px 12px; border-radius: 3px; font-family: 'Consolas', monospace; font-size: 11.5px; line-height: 1.55; overflow-x: auto; color: #e2e8f0; margin: 0; max-height: 280px; }

.pa-layer-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  background: #ffffff;
  border: 1px solid #cfd6e0;
  padding: 6px 10px;
  border-radius: 2px;
  margin-bottom: 10px;
}
.pal-prefix {
  font-size: 11px;
  font-weight: 700;
  color: #475569;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.pal-chip {
  display: inline-flex;
  align-items: stretch;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  overflow: hidden;
  background: #f8fafc;
}
.pal-chip.active { border-color: var(--rvs-accent); }
.pal-btn {
  background: transparent;
  border: none;
  padding: 4px 10px;
  font-size: 12px;
  font-weight: 700;
  color: #1e293b;
  cursor: pointer;
}
.pal-btn:hover { background: #ffffff; }
.pal-btn.active { background: var(--rvs-accent); color: #ffffff; }
.pal-pin {
  background: rgba(255, 255, 255, 0.6);
  border: none;
  border-left: 1px solid #dbe3ec;
  padding: 2px 7px;
  font-size: 10.5px;
  color: #64748b;
  cursor: pointer;
}
.pal-pin:hover { color: var(--rvs-accent); background: #ffffff; }
.pal-pin.on { background: #eaf3f0; color: var(--rvs-accent); font-weight: 700; }
.pal-clear {
  margin-left: auto;
  background: #f8fafc;
  border: 1px solid #cbd5e1;
  color: #475569;
  padding: 3px 9px;
  border-radius: 2px;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}
.pal-clear:hover { background: #eef2f6; color: #0f172a; }
.pa-sub-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-bottom: 8px;
  margin-bottom: 10px;
  border-bottom: 1px solid #e2e8f0;
}
.pas-tabs { display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.pas-tabs button {
  background: #f8fafc;
  border: 1px solid #cbd5e1;
  color: #334155;
  padding: 4px 10px;
  border-radius: 2px;
  font-size: 11.5px;
  font-weight: 700;
  cursor: pointer;
}
.pas-tabs button.active {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}
.ss-kpis.four-inline { grid-template-columns: repeat(4, 1fr); }
@media (max-width: 1080px) { .ss-kpis.four-inline { grid-template-columns: repeat(2, 1fr); } }
.pmu-hem-tbl { width: 100%; border-collapse: collapse; font-size: 12px; }
.pmu-hem-tbl th, .pmu-hem-tbl td { border-bottom: 1px solid #e2e8f0; padding: 7px 10px; text-align: left; }
.pmu-hem-tbl thead th { background: #f1f5f9; font-weight: 700; color: #1e293b; }
.pmu-hem-tbl .num { text-align: right; font-family: 'Consolas', monospace; }
.pa-folds-stack { display: flex; flex-direction: column; gap: 10px; margin-top: 12px; }
.fw-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
.fw-card { border-top: 3px solid #1e3a5f; display: flex; flex-direction: column; gap: 8px; padding: 13px 14px; }
.fw-top { display: flex; flex-direction: column; gap: 2px; }
.fw-venue { color: #94a3b8; font-size: 10.5px; font-weight: 400; padding: 0; background: none; }
.fw-top strong { font-size: 14px; color: #0f172a; }
.fw-focus { font-size: 11.5px; color: #334155; font-weight: 600; line-height: 1.5; background: #f8fafc; border: 1px solid #e2e8f0; padding: 5px 8px; border-radius: 2px; }
.fw-sec { font-size: 11.5px; color: #475569; line-height: 1.5; }
.fws-title { font-weight: 700; color: #1e293b; margin-bottom: 3px; }
.fw-sec ul { padding-left: 16px; margin: 0; display: flex; flex-direction: column; gap: 3px; }
.btn-fw-run { margin-top: auto; background: #f8fafc; border: 1px solid #94a3b8; color: #1e293b; border-radius: 3px; padding: 6px 10px; font-size: 11.5px; font-weight: 700; cursor: pointer; }
.btn-fw-run:hover { background: #1e3a5f; border-color: #1e3a5f; color: #fff; }

.two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; align-items: start; }
.sec-hd { margin-bottom: 12px; }
.sec-hd h4 { font-size: 15px; color: #0f172a; margin-bottom: 3px; }
.sec-hd p { font-size: 12px; color: #64748b; line-height: 1.45; }

/* TIM Single vs Combined */
.single-ch-list { display: flex; flex-direction: column; gap: 8px; }
.sch-item { border: 1px solid #d5dde8; border-radius: 2px; padding: 7px 10px; background: #fbfdff; }
.sch-top { display: flex; justify-content: space-between; font-size: 12px; margin-bottom: 5px; gap: 6px; flex-wrap: wrap; }
.sch-meta { color: #475569; font-family: 'Consolas', monospace; }
.sch-meta em { font-style: normal; font-weight: 700; color: #1e3a8a; }
.gain-pill { background: #dbeafe; color: #1e3a8a; padding: 1px 6px; border-radius: 2px; font-size: 10.5px; margin-left: 4px; font-weight: 700; }
.dual-bars { display: flex; flex-direction: column; gap: 4px; }
.db-bar { height: 15px; border-radius: 2px; font-size: 10.5px; font-weight: 700; color: #fff; display: flex; align-items: center; padding: 0 7px; white-space: nowrap; min-width: 68px; font-family: 'Consolas', 'Microsoft YaHei', monospace; }
.db-bar.one { background: #64748b; }
.db-bar.multi { background: #1e3a5f; }

.duty-box { margin-top: 12px; padding-top: 10px; border-top: 1px dashed #cbd5e1; }
.duty-title { font-size: 12px; font-weight: 700; color: #1e293b; margin-bottom: 6px; display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }
.mini-lg { font-weight: 500; font-size: 11px; color: #475569; display: inline-flex; align-items: center; gap: 4px; }
.dot { width: 8px; height: 8px; border-radius: 1px; display: inline-block; }
.dot.hetero { background: #0f766e; }
.dot.mem { background: #1d4ed8; }
.dot.cache { background: #b91c1c; }
.dot.disp { background: #1e3a8a; }
.dot.mser { background: #b45309; }

.syn-list { display: flex; flex-direction: column; gap: 8px; }
.syn-card { border: 1px solid #d5dde8; border-radius: 2px; padding: 9px 11px; background: #fbfdff; }
.syn-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12.5px; }
.eta-badge { font-size: 10.5px; font-weight: 700; padding: 2px 7px; border-radius: 2px; background: #e2e8f0; color: #1e293b; font-family: 'Consolas', 'Microsoft YaHei', monospace; }
.eta-badge.super_additive { background: #fee2e2; color: #991b1b; }
.eta-badge.sub_additive_saturated { background: #fef3c7; color: #92400e; }
.eta-badge.linear_additive { background: #dcfce7; color: #166534; }
.syn-sub { font-size: 11.5px; color: #64748b; margin: 4px 0 7px 0; }
.syn-bars { display: flex; flex-direction: column; gap: 5px; }
.sb-row { display: grid; grid-template-columns: 118px 1fr 58px; align-items: center; gap: 8px; font-size: 11.5px; color: #475569; }
.sb-track { height: 11px; background: #e2e8f0; border-radius: 1px; overflow: hidden; }
.sb-fill { height: 100%; border-radius: 1px; }
.sb-fill.expected { background: #94a3b8; }
.sb-fill.actual { background: #0f766e; }
.sb-fill.actual.super_additive { background: #b91c1c; }
.sb-fill.actual.sub_additive_saturated { background: #d97706; }
.sb-row code { font-family: 'Consolas', monospace; font-weight: 700; text-align: right; color: #0f172a; }

/* Slow & Steady ECDF & KPIs */
.pa-svg { width: 100%; height: auto; display: block; }
.ecdf-legend { display: flex; gap: 14px; font-size: 11.5px; color: #475569; margin-bottom: 8px; flex-wrap: wrap; }
.ln { display: inline-block; width: 14px; height: 3px; vertical-align: middle; margin-right: 4px; }
.ln.green { background: #0f766e; }
.ln.amber { background: #d97706; }
.ln.dash { border-top: 2px dashed #64748b; height: 0; }

.ss-kpis { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.ssk-box { border: 1px solid #cbd5e1; border-top: 2px solid #475569; border-radius: 2px; padding: 9px 11px; display: flex; flex-direction: column; gap: 2px; background: #fbfdff; }
.ssk-box.hl { border-top-color: #b45309; background: #fffdf7; }
.ssk-box.ok { border-top-color: #15803d; background: #f7fee7; }
.ssk-box span { font-size: 11px; color: #64748b; font-weight: 700; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.ssk-box strong { font-size: 19px; color: #0f172a; font-family: 'Consolas', monospace; }
.ssk-box small { font-size: 11px; color: #475569; font-family: 'Consolas', 'Microsoft YaHei', monospace; }
.ss-foot { margin-top: 10px; padding-top: 8px; border-top: 1px solid #e2e8f0; display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; font-size: 11.5px; color: #475569; }
.ss-foot code { background: #f1f5f9; border: 1px solid #cbd5e1; padding: 1px 5px; border-radius: 2px; font-weight: 700; color: #0f172a; font-family: 'Consolas', monospace; }

/* Framework Comparison & Sweet Spot */
.fw-comp-table { display: flex; flex-direction: column; gap: 8px; }
.fc-row { border: 1px solid #d5dde8; border-left: 3px solid #1e3a5f; border-radius: 2px; padding: 8px 11px; background: #fbfdff; }
.fc-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px; font-size: 12.5px; }
.fc-v { font-size: 10.5px; color: #94a3b8; margin-left: 6px; font-weight: 400; }
.fc-peak { font-family: 'Consolas', monospace; font-weight: 700; color: #991b1b; font-size: 12px; }
.fc-metrics { display: flex; gap: 12px; flex-wrap: wrap; font-size: 11.5px; color: #334155; margin-bottom: 4px; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.fc-metrics b.good { color: #15803d; }
.fc-note { font-size: 11px; color: #64748b; line-height: 1.45; margin: 0; }

.sweet-bars { display: flex; flex-direction: column; gap: 7px; }
.sw-row { padding: 6px 9px; border-radius: 2px; border: 1px solid #d5dde8; background: #fbfdff; }
.sw-row.sweet_spot { background: #f0fdf4; border-color: #86efac; border-left: 3px solid #15803d; }
.sw-row.masked_deadzone { background: #fef2f2; border-color: #fca5a5; border-left: 3px solid #b91c1c; }
.sw-lbl { display: flex; justify-content: space-between; font-size: 11.5px; margin-bottom: 4px; flex-wrap: wrap; gap: 6px; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.sw-tracks { display: flex; flex-direction: column; gap: 4px; }
.swt { height: 8px; background: #e2e8f0; border-radius: 1px; overflow: hidden; }
.swf { height: 100%; border-radius: 1px; }
.swf.disp { background: #1e3a8a; }
.swf.mser { background: #d97706; }
.sweet-legend { margin-top: 9px; font-size: 11px; color: #475569; display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }
.hl-tip { color: #166534; font-weight: 700; }
.empty-note { font-size: 12px; color: #64748b; padding: 14px; background: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 2px; }
.pmu-src-pill { display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 2px; font-size: 11px; font-weight: 700; border: 1px solid #cbd5e1; background: #f8fafc; color: #334155; }
.pmu-src-pill.ok { background: #edf7f2; border-color: #a7d7c5; color: #1f5c48; }
.pmu-src-pill.warn { background: #fdf6ec; border-color: #e6c99c; color: #8c581c; }
.pmu-dual-mini { display: flex; flex-direction: column; gap: 3px; background: #f1f5f9; padding: 3px 4px; border-radius: 2px; }
.pdm-bar { height: 5px; border-radius: 1px; }
.pdm-bar.solo { background: #3d6b66; }
.pdm-bar.corun { background: #2b4c7e; }

@media (max-width: 1180px) {
  .fw-grid { grid-template-columns: repeat(2, 1fr); }
  .two-col { grid-template-columns: 1fr; }
}
@media (max-width: 680px) {
  .fw-grid, .ss-kpis { grid-template-columns: 1fr; }
}
</style>
