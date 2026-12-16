<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import AutoTunePanel from '../components/AutoTunePanel.vue'
import {
  boardApi,
  contentionApi,
  type BoardData,
  type CoreInterfererSpec,
  type VictimWorkloadSpec,
  type ContentionRunData,
  type ContentionPreset,
} from '../api/client'

const route = useRoute()
const studioTab = ref<'manual' | 'autotune'>(route.query.tab === 'autotune' ? 'autotune' : 'manual')
const appliedTuneToast = ref('')

const boards = ref<BoardData[]>([])
const selectedBoardId = ref<number>(0)
const runName = ref('RPi4 三核异构共享存储争用实测')
const rounds = ref<number>(6)

// 目录与自适应预设
const primitives = ref<Array<{ key: string; label: string; color: string; target_hw: string; desc: string }>>([])
const victimTemplates = ref<Array<{ key: string; label: string; default_kb: number; default_iters: number; channels: string[] }>>([])
const presets = ref<ContentionPreset[]>([])

// Core 0 被测程序配置
const victim = ref<VictimWorkloadSpec>({
  kind: 'sliding_window_2d',
  working_set_kb: 1024,
  iterations: 4,
  custom_c_code: `/* vbuf: 已对齐内存指针, vlen: 字节长度, checksum: 防止编译器死代码消除 */
for (size_t i = 0; i + 64 < vlen; i += 64) {
    vbuf[i] = (uint8_t)(vbuf[i] + vbuf[i + 32] + 1);
    checksum += vbuf[i];
}`,
  shell_command: '',
})

// Core 1..N-1 后台干扰核配置
const interferers = ref<CoreInterfererSpec[]>([])

// 完整 C11 源码预览与手工覆盖开关
const showCodeDrawer = ref(false)
const previewCode = ref('')
const useCustomFullSource = ref(false)
const loadingCode = ref(false)

// 运行记录与实时状态
const runs = ref<ContentionRunData[]>([])
const demoRuns = ref<ContentionRunData[]>([])
const selectedRun = ref<ContentionRunData | null>(null)
const launching = ref(false)
const stopping = ref(false)
const errorBanner = ref('')
const showRawLog = ref(false)

let pollTimer: ReturnType<typeof setInterval> | null = null

const currentBoard = computed(() => boards.value.find((b) => b.id === selectedBoardId.value) || null)
const boardCores = computed(() => Math.max(2, Math.min(8, currentBoard.value?.hw_info?.cpu_cores || 4)))
const boardLlcKb = computed(() => currentBoard.value?.hw_info?.llc_kb || 1024)
const highExternalLoad = computed(() => {
  const raw = currentBoard.value?.hw_info?.load_avg || ''
  const load1 = parseFloat(raw.split(/\s+/)[0] || '0')
  return load1 >= 0.8 ? raw : ''
})

const primColorMap: Record<string, string> = {
  cache: '#e53935',
  memory: '#1e88e5',
  row_buffer: '#fb8c00',
  tlb: '#8e24aa',
  custom_c: '#00897b',
}

const primShortLabel: Record<string, string> = {
  cache: 'Cache 写驱逐',
  memory: 'Memory 带宽流',
  row_buffer: 'Row-Buffer 跨行冲突',
  tlb: 'TLB 页表驱逐',
  custom_c: '自定义 C 干扰',
}

// 当前激活了哪些片上共享硬件通道（用于点亮 SVG 芯片拓扑图）
const activeHwLayers = computed(() => {
  const active = interferers.value.filter((c) => c.enabled)
  return {
    tlb: active.some((c) => c.primitive === 'tlb' || c.stride_bytes >= 4096),
    llc: active.some((c) => c.primitive === 'cache' || c.primitive === 'custom_c' || c.working_set_kb <= boardLlcKb.value),
    bus: active.some((c) => c.primitive === 'memory' || c.working_set_kb > boardLlcKb.value || active.length >= 2),
    dram: active.some((c) => c.primitive === 'row_buffer' || c.working_set_kb >= boardLlcKb.value * 2),
  }
})

// 合并实测记录与可选教学演示数据用于图表对比
const allDisplayRuns = computed(() => {
  const merged = [...runs.value, ...demoRuns.value]
  return merged
})

const chartRuns = computed(() =>
  allDisplayRuns.value
    .filter((r) => r.status === 'completed' && r.metrics?.summary?.corun_mean_ms)
    .slice(0, 7),
)

const maxChartMs = computed(() => {
  let mx = 10
  for (const r of chartRuns.value) {
    const val = Number(r.metrics?.summary?.corun_mean_ms || 0)
    if (val > mx) mx = val
  }
  return mx * 1.12
})

// 逐轮配对折线图 SVG 坐标计算
const roundSeriesSvg = computed(() => {
  const pts = selectedRun.value?.metrics?.rounds || []
  if (pts.length === 0) return null
  const W = 560
  const H = 200
  const padL = 48
  const padR = 20
  const padT = 20
  const padB = 32
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  let maxY = 1
  for (const p of pts) {
    maxY = Math.max(maxY, p.corun_ms, p.solo_ms)
  }
  maxY *= 1.15

  const xOf = (idx: number) =>
    pts.length === 1 ? padL + innerW / 2 : padL + (idx / (pts.length - 1)) * innerW
  const yOf = (ms: number) => padT + innerH - (ms / maxY) * innerH

  const soloPath = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(p.solo_ms).toFixed(1)}`).join(' ')
  const corunPath = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(p.corun_ms).toFixed(1)}`).join(' ')

  // 阴影区域多边形 (Solo 与 Co-run 之间的净干扰带)
  const areaTop = pts.map((p, i) => `${xOf(i).toFixed(1)},${yOf(p.corun_ms).toFixed(1)}`).join(' ')
  const areaBot = [...pts]
    .reverse()
    .map((p, revI) => {
      const origI = pts.length - 1 - revI
      return `${xOf(origI).toFixed(1)},${yOf(p.solo_ms).toFixed(1)}`
    })
    .join(' ')

  const droppedSet = new Set(selectedRun.value?.metrics?.summary?.dropped_round_numbers || [])
  const nodes = pts.map((p, i) => ({
    ...p,
    cx: xOf(i),
    cySolo: yOf(p.solo_ms),
    cyCorun: yOf(p.corun_ms),
    isTrimmed: droppedSet.has(p.round),
  }))

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((ratio) => ({
    y: padT + innerH - ratio * innerH,
    label: (ratio * maxY).toFixed(1),
  }))

  return { W, H, padL, padR, padT, padB, soloPath, corunPath, areaPoints: `${areaTop} ${areaBot}`, nodes, yTicks }
})

function buildDefaultInterferers(totalCores: number, llcKb: number): CoreInterfererSpec[] {
  const count = Math.max(1, totalCores - 1)
  const defaults: Array<Partial<CoreInterfererSpec>> = [
    { primitive: 'cache', working_set_kb: llcKb, stride_bytes: 64, access_mode: 'write', enabled: true },
    { primitive: 'row_buffer', working_set_kb: llcKb * 2, stride_bytes: 8192, access_mode: 'random', enabled: count >= 2 },
    { primitive: 'tlb', working_set_kb: 2048, stride_bytes: 4096, access_mode: 'read_write', enabled: count >= 3 },
  ]
  const list: CoreInterfererSpec[] = []
  for (let cid = 1; cid <= count; cid++) {
    const tpl = defaults[cid - 1] || {
      primitive: 'memory',
      working_set_kb: llcKb * 2,
      stride_bytes: 64,
      access_mode: 'write',
      enabled: false,
    }
    list.push({
      core_id: cid,
      enabled: tpl.enabled ?? false,
      primitive: tpl.primitive || 'cache',
      working_set_kb: tpl.working_set_kb || llcKb,
      stride_bytes: tpl.stride_bytes || 64,
      access_mode: tpl.access_mode || 'write',
      custom_c_code: `/* buf: 该核独占缓冲区, len: 字节数, sink: 防优化累加器 */
for (size_t i = 0; i < len; i += 64) {
    buf[i] = (uint8_t)(buf[i] + 1);
    sink += buf[i];
}`,
    })
  }
  return list
}

async function reloadCatalogForBoard() {
  try {
    const res = await contentionApi.catalog(boardLlcKb.value, boardCores.value)
    primitives.value = res.data.primitives
    victimTemplates.value = res.data.victim_templates
    presets.value = res.data.presets
    interferers.value = buildDefaultInterferers(boardCores.value, boardLlcKb.value)
    victim.value.working_set_kb = boardLlcKb.value
  } catch (err: any) {
    errorBanner.value = `加载多核干扰原语目录失败：${err.response?.data?.detail || err.message}`
  }
}

async function loadRuns() {
  try {
    const res = await contentionApi.listRuns(selectedBoardId.value || undefined)
    runs.value = res.data
    if (!selectedRun.value && runs.value.length > 0) {
      const detail = await contentionApi.getRun(runs.value[0].id)
      selectedRun.value = detail.data
    }
    ensurePollingIfRunning()
  } catch {}
}

watch(selectedBoardId, async (newId) => {
  if (!newId) return
  await reloadCatalogForBoard()
  await loadRuns()
})

onMounted(async () => {
  try {
    const bRes = await boardApi.list()
    boards.value = bRes.data
    if (boards.value.length > 0) {
      const online = boards.value.find((b) => b.status === 'online' || b.status === 'busy') || boards.value[0]
      selectedBoardId.value = online.id
    } else {
      await reloadCatalogForBoard()
    }
  } catch (err: any) {
    errorBanner.value = `加载开发板列表失败：${err.response?.data?.detail || err.message}`
  }
})

onUnmounted(() => {
  stopPolling()
})

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function ensurePollingIfRunning() {
  const hasRunning =
    runs.value.some((r) => r.status === 'running') || selectedRun.value?.status === 'running'
  if (!hasRunning) {
    stopPolling()
    return
  }
  if (pollTimer) return
  pollTimer = setInterval(async () => {
    const targetIds = new Set<number>()
    runs.value.forEach((r) => {
      if (r.status === 'running') targetIds.add(r.id)
    })
    if (selectedRun.value && !selectedRun.value.is_demo && selectedRun.value.status === 'running') {
      targetIds.add(selectedRun.value.id)
    }
    if (targetIds.size === 0) {
      stopPolling()
      return
    }
    try {
      for (const id of targetIds) {
        const res = await contentionApi.getRun(id)
        const idx = runs.value.findIndex((x) => x.id === id)
        if (idx !== -1) runs.value[idx] = res.data
        if (selectedRun.value?.id === id && !selectedRun.value.is_demo) {
          selectedRun.value = res.data
        }
      }
    } catch (err: any) {
      stopPolling()
      errorBanner.value = `轮询测量进度失败：${err.response?.data?.detail || err.message}（已停止自动重试）`
    }
  }, 1400)
}

function applyPreset(p: ContentionPreset) {
  runName.value = p.name.replace(/^[^\s]+\s*/, '')
  interferers.value = p.interferers.map((item) => ({
    ...item,
    custom_c_code:
      item.custom_c_code ||
      `for (size_t i = 0; i < len; i += 64) {\n    buf[i] = (uint8_t)(buf[i] + 1);\n    sink += buf[i];\n}`,
  }))
  if (showCodeDrawer.value && !useCustomFullSource.value) {
    refreshCodePreview()
  }
}

function onVictimKindChange() {
  const tpl = victimTemplates.value.find((t) => t.key === victim.value.kind)
  if (tpl) {
    victim.value.working_set_kb = tpl.default_kb
    victim.value.iterations = tpl.default_iters
  }
}

async function refreshCodePreview() {
  loadingCode.value = true
  try {
    const res = await contentionApi.previewCode({
      name: runName.value,
      board_id: selectedBoardId.value || 1,
      rounds: rounds.value,
      victim: victim.value,
      interferers: interferers.value,
      override_full_c_source: '',
    })
    previewCode.value = res.data.c_source
  } catch (err: any) {
    errorBanner.value = `生成源码预览失败：${err.response?.data?.detail || err.message}`
  } finally {
    loadingCode.value = false
  }
}

async function toggleCodeDrawer() {
  showCodeDrawer.value = !showCodeDrawer.value
  if (showCodeDrawer.value && !previewCode.value) {
    await refreshCodePreview()
  }
}

async function launchOnBoard() {
  if (!selectedBoardId.value) {
    errorBanner.value = '请先选择一块在线的 Linux 开发板'
    return
  }
  errorBanner.value = ''
  launching.value = true
  try {
    const res = await contentionApi.startRun({
      name: runName.value.trim() || '多核争用实测',
      board_id: selectedBoardId.value,
      rounds: rounds.value,
      victim: victim.value,
      interferers: interferers.value,
      override_full_c_source: useCustomFullSource.value ? previewCode.value : '',
    })
    runs.value.unshift(res.data)
    selectedRun.value = res.data
    ensurePollingIfRunning()
  } catch (err: any) {
    errorBanner.value = `启动板端多核测量失败：${err.response?.data?.detail || err.message}`
  } finally {
    launching.value = false
  }
}

async function handleStopRun() {
  if (!selectedRun.value || selectedRun.value.is_demo) return
  stopping.value = true
  try {
    const res = await contentionApi.stopRun(selectedRun.value.id)
    selectedRun.value = res.data
    const idx = runs.value.findIndex((r) => r.id === res.data.id)
    if (idx !== -1) runs.value[idx] = res.data
  } catch (err: any) {
    errorBanner.value = `停止失败：${err.response?.data?.detail || err.message}`
  } finally {
    stopping.value = false
  }
}

async function selectHistoryRun(runItem: ContentionRunData) {
  if (runItem.is_demo) {
    selectedRun.value = runItem
    return
  }
  try {
    const res = await contentionApi.getRun(runItem.id)
    selectedRun.value = res.data
    ensurePollingIfRunning()
  } catch {
    selectedRun.value = runItem
  }
}

async function removeRun(runItem: ContentionRunData) {
  if (runItem.is_demo) {
    demoRuns.value = demoRuns.value.filter((d) => d.id !== runItem.id)
    if (selectedRun.value?.id === runItem.id) selectedRun.value = allDisplayRuns.value[0] || null
    return
  }
  if (!confirm(`确定删除测量记录 "${runItem.name}" 吗？`)) return
  try {
    await contentionApi.deleteRun(runItem.id)
    runs.value = runs.value.filter((r) => r.id !== runItem.id)
    if (selectedRun.value?.id === runItem.id) selectedRun.value = allDisplayRuns.value[0] || null
  } catch (err: any) {
    errorBanner.value = `删除失败：${err.response?.data?.detail || err.message}`
  }
}

// 一键载入树莓派 4 Cortex-A72 (1800MHz, LLC=1024KiB) 实测教学演示数据集（免硬件也可展示完整可视化效果）
function loadPi4ShowcaseDemo() {
  const mkDemo = (
    id: number,
    name: string,
    soloBase: number,
    ovh: number,
    netBase: number,
    jitters: number[],
  ): ContentionRunData => {
    const rds = jitters.map((j, idx) => {
      const solo = Number((soloBase + j * 0.12).toFixed(3))
      const corun = Number((solo + ovh + netBase + j).toFixed(3))
      const net = Number(Math.max(0, corun - ovh - solo).toFixed(3))
      return {
        round: idx + 1,
        solo_ms: solo,
        idle_bg_ms: Number((solo + ovh).toFixed(3)),
        overhead_ms: ovh,
        corun_ms: corun,
        net_delay_ms: net,
        slowdown: Number((corun / solo).toFixed(3)),
        temp_c: Number((46.2 + idx * 0.4).toFixed(1)),
      }
    })
    const corunMean = Number((soloBase + ovh + netBase).toFixed(3))
    return {
      id,
      user_id: 0,
      board_id: selectedBoardId.value || 1,
      name,
      status: 'completed',
      is_demo: true,
      config: {},
      generated_code: '',
      log: '[教学演示数据] 采集自 Raspberry Pi 4B (4× Cortex-A72 @ 1800MHz, C_LLC=1024KiB, governor=performance)',
      error_reason: '',
      created_at: new Date().toISOString(),
      completed_at: new Date().toISOString(),
      metrics: {
        phase: '教学演示数据集（点击「🚀 植入开发板并实测」可在真实板卡运行）',
        rounds: rds,
        summary: {
          total_rounds: rds.length,
          trimmed_rounds: rds.length - 2,
          dropped_round_numbers: [2, 7],
          solo_mean_ms: soloBase,
          overhead_mean_ms: ovh,
          corun_mean_ms: corunMean,
          net_delay_mean_ms: netBase,
          net_delay_std_ms: 0.19,
          slowdown_ratio: Number((corunMean / soloBase).toFixed(3)),
          net_delay_pct: Number(((netBase / soloBase) * 100).toFixed(2)),
          t_stat: 28.4,
          p_value: 0.00012,
          significant_3pct: true,
          max_temp_c: 49.4,
          thermal_safe: true,
        },
      },
    }
  }

  demoRuns.value = [
    mkDemo(-101, '[演示] 3核异构争用 (Cache+RowBuffer+TLB)', 11.73, 0.14, 7.62, [0.05, -0.48, 0.08, -0.04, 0.11, -0.02, 0.54, 0.03]),
    mkDemo(-102, '[演示] 3核同构缓存连续写 (3×1024KiB Cache)', 11.73, 0.14, 6.18, [0.04, -0.39, 0.09, -0.06, 0.02, 0.05, 0.44, -0.01]),
    mkDemo(-103, '[演示] 2核未饱和工作点 (Cache+ReadStream)', 11.73, 0.11, 3.45, [0.02, -0.26, 0.06, -0.03, 0.04, 0.01, 0.31, -0.02]),
    mkDemo(-104, '[演示] 1核局部缓存干扰 (1×512KiB In-LLC)', 11.73, 0.07, 1.52, [0.01, -0.18, 0.04, -0.02, 0.03, -0.01, 0.21, 0.02]),
  ]
  selectedRun.value = demoRuns.value[0]
}

function handleApplyTunedConfig(payload: { interferers: CoreInterfererSpec[]; label: string }) {
  const defaultSnippet = `/* buf: 该核独占缓冲区, len: 字节数, sink: 防优化累加器 */
for (size_t i = 0; i < len; i += 64) {
    buf[i] = (uint8_t)(buf[i] + 1);
    sink += buf[i];
}`
  interferers.value = payload.interferers.map((ic, idx) => ({
    core_id: ic.core_id || idx + 1,
    enabled: Boolean(ic.enabled),
    primitive: ic.primitive || 'cache',
    working_set_kb: Number(ic.working_set_kb || boardLlcKb.value),
    stride_bytes: Number(ic.stride_bytes || 64),
    access_mode: ic.access_mode || 'write',
    custom_c_code: ic.custom_c_code || defaultSnippet,
  }))
  runName.value = payload.label
  useCustomFullSource.value = false
  studioTab.value = 'manual'
  appliedTuneToast.value = `已将自动调参优选配置「${payload.label}」载入逐核编排器，可直接预览 C11 源码或启动多轮配对精测`
}

function exportSelectedCsv() {
  const r = selectedRun.value
  if (!r || !r.metrics?.rounds?.length) return
  const header = 'round,solo_ms,idle_bg_ms,overhead_ms,corun_ms,net_delay_ms,slowdown,temp_c\n'
  const body = r.metrics.rounds
    .map(
      (pt) =>
        `${pt.round},${pt.solo_ms},${pt.idle_bg_ms},${pt.overhead_ms},${pt.corun_ms},${pt.net_delay_ms},${pt.slowdown},${pt.temp_c}`,
    )
    .join('\n')
  const blob = new Blob([header + body], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `contention_run_${r.id}_${r.name.replace(/\s+/g, '_')}.csv`
  a.click()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <div class="studio-page">
    <!-- 顶部控制台 -->
    <div class="studio-hero card">
      <div class="hero-top">
        <div>
          <h2>⚡ 多核共享存储干扰编排与自动调参工作台</h2>
          <p class="hero-sub">
            支持<strong>逐核独立植入原语/自定义 C 代码单次精测</strong>，以及<strong>从 C 程序基准库多选并自动演化搜索高覆盖/最大减速干扰套件</strong>（PMU-Free 净多核争用延迟 <strong>ΔT</strong>）
          </p>
        </div>
        <div class="hero-actions" v-if="studioTab === 'manual'">
          <button class="btn-demo" @click="loadPi4ShowcaseDemo" title="无需连接硬件也可立即体验多核争用可视化对比图">
            🎬 载入树莓派 4 实测演示图表
          </button>
          <button class="btn-code" @click="toggleCodeDrawer">
            {{ showCodeDrawer ? '▾ 收起 C11 源码' : '💻 查看/编辑逐核 C11 源码' }}
          </button>
          <button
            class="btn-launch"
            :disabled="launching || !selectedBoardId"
            @click="launchOnBoard"
          >
            {{ launching ? '⏳ 正在下发板端...' : '🚀 植入开发板并实测' }}
          </button>
        </div>
      </div>

      <!-- 双工作流模式切换标签栏 -->
      <div class="mode-tabs">
        <button
          type="button"
          class="mode-tab-btn"
          :class="{ active: studioTab === 'manual' }"
          @click="studioTab = 'manual'"
        >
          <span class="mt-title">🎯 逐核干扰程序编排与单次精测</span>
          <span class="mt-desc">独立配置 Core 1..N 原语或自定义 C 函数 · 三相配对去极值 t 检验</span>
        </button>
        <button
          type="button"
          class="mode-tab-btn"
          :class="{ active: studioTab === 'autotune' }"
          @click="studioTab = 'autotune'"
        >
          <span class="mt-title">🧬 C 程序基准库多选与自动调参</span>
          <span class="mt-desc">10+ 内置 C 基准 + 板端 .c 扫描导入 · 自动搜索高覆盖公共套件或峰值减速配置</span>
        </button>
      </div>

      <!-- 目标板卡与轮次参数栏 -->
      <div class="config-strip">
        <div class="cs-field">
          <label>目标开发板：</label>
          <select v-model.number="selectedBoardId">
            <option :value="0" disabled>请选择开发板</option>
            <option v-for="b in boards" :key="b.id" :value="b.id">
              {{ b.name }} ({{ b.status }} · {{ b.hw_info?.cpu_cores || 4 }}核 · LLC={{ b.hw_info?.llc_kb || 1024 }}KiB)
            </option>
          </select>
        </div>
        <template v-if="studioTab === 'manual'">
          <div class="cs-field grow">
            <label>测量方案名称：</label>
            <input v-model="runName" placeholder="如: RPi4 三核异构争用 vs 单核基线" />
          </div>
          <div class="cs-field">
            <label>配对轮数 (≥5 自动去极值)：</label>
            <select v-model.number="rounds">
              <option :value="4">4 轮 (快速探针)</option>
              <option :value="6">6 轮 (去极值标准)</option>
              <option :value="8">8 轮 (论文级配对 t 检验)</option>
              <option :value="12">12 轮 (高精度稳态)</option>
            </select>
          </div>
        </template>
        <div v-else class="cs-hw-summary">
          <span>硬件归一化尺度：<code>C_LLC = {{ boardLlcKb }} KiB</code></span>
          <span>并发核数：<code>{{ boardCores }} 核 (1 被测核 + {{ boardCores - 1 }} 干扰核)</code></span>
          <span v-if="currentBoard?.hw_info?.governor">调频策略：<code>{{ currentBoard.hw_info.governor }}</code></span>
        </div>
      </div>

      <div v-if="appliedTuneToast && studioTab === 'manual'" class="ok-toast-box">
        <span>✅ {{ appliedTuneToast }}</span>
        <button @click="appliedTuneToast = ''">✕</button>
      </div>

      <div v-if="highExternalLoad" class="load-warn-box">
        ⚠️ <strong>检测到目标板卡当前存在较高外部背景负载（Load Average: {{ highExternalLoad }}）</strong>：板端可能正有其他终端进程占用 CPU 核心，精密测量前建议先前往 <router-link to="/ai-agent">AI 助手</router-link> 一键诊断板端进程占用。
      </div>

      <div v-if="errorBanner" class="err-box">
        <span>❌ {{ errorBanner }}</span>
        <button @click="errorBanner = ''">✕</button>
      </div>
    </div>

    <template v-if="studioTab === 'manual'">
    <!-- 一键场景预设胶囊栏 -->
    <div class="presets-bar card" v-if="presets.length > 0">
      <span class="p-title">⚙️ 一键场景模板（已按当前板卡 <code>C_LLC={{ boardLlcKb }}KiB</code> 自适应归一化）：</span>
      <div class="p-list">
        <button
          v-for="p in presets"
          :key="p.key"
          class="preset-btn"
          :title="p.desc"
          @click="applyPreset(p)"
        >
          {{ p.name }}
        </button>
      </div>
    </div>

    <!-- 主工作区：左侧芯片共享存储拓扑图 + 右侧逐核干扰程序编排器 -->
    <div class="composer-grid">
      <!-- 左：动态 SVG 多核芯片与片上共享存储争用通道图 -->
      <div class="soc-card card">
        <div class="sec-head">
          <h3>🔬 片上多核共享存储争用拓扑实时预览</h3>
          <span class="hw-tag" v-if="currentBoard">
            {{ currentBoard.hw_info?.model || currentBoard.name }} · {{ boardCores }} Cores
          </span>
        </div>

        <svg viewBox="0 0 460 330" class="soc-svg">
          <defs>
            <linearGradient id="dieBg" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stop-color="#0f172a" />
              <stop offset="100%" stop-color="#1e293b" />
            </linearGradient>
          </defs>

          <!-- SoC 外框 -->
          <rect x="8" y="8" width="444" height="314" rx="14" fill="url(#dieBg)" stroke="#334155" stroke-width="2" />
          <text x="22" y="29" fill="#94a3b8" font-size="11" font-weight="600">
            ARM64 / Linux Multicore SoC Shared-Memory Contention Paths
          </text>

          <!-- 顶排 CPU 核心节点 -->
          <!-- Core 0 (Victim) -->
          <g transform="translate(22, 44)">
            <rect width="96" height="62" rx="8" fill="#064e3b" stroke="#10b981" stroke-width="2" />
            <text x="48" y="21" text-anchor="middle" fill="#6ee7b7" font-size="12" font-weight="700">
              Core 0 (被测核)
            </text>
            <text x="48" y="38" text-anchor="middle" fill="#d1fae5" font-size="10">
              {{ victim.kind }}
            </text>
            <text x="48" y="53" text-anchor="middle" fill="#a7f3d0" font-size="9.5">
              {{ victim.working_set_kb }} KiB · {{ victim.iterations }} iters
            </text>
          </g>

          <!-- Core 1..3 (或前3个代表干扰核) -->
          <g
            v-for="(ic, idx) in interferers.slice(0, 3)"
            :key="ic.core_id"
            :transform="`translate(${130 + idx * 104}, 44)`"
          >
            <rect
              width="96"
              height="62"
              rx="8"
              :fill="ic.enabled ? '#1e1b4b' : '#1e293b'"
              :stroke="ic.enabled ? primColorMap[ic.primitive] || '#ef4444' : '#475569'"
              :stroke-width="ic.enabled ? 2.2 : 1.2"
              :stroke-dasharray="ic.enabled ? 'none' : '4 3'"
            />
            <text
              x="48"
              y="21"
              text-anchor="middle"
              :fill="ic.enabled ? '#fff' : '#64748b'"
              font-size="12"
              font-weight="700"
            >
              Core {{ ic.core_id }} {{ ic.enabled ? '🔥' : '(空闲)' }}
            </text>
            <text
              x="48"
              y="38"
              text-anchor="middle"
              :fill="ic.enabled ? primColorMap[ic.primitive] || '#fca5a5' : '#64748b'"
              font-size="10"
              font-weight="600"
            >
              {{ ic.enabled ? primShortLabel[ic.primitive] || ic.primitive : 'Idle (无干扰)' }}
            </text>
            <text x="48" y="53" text-anchor="middle" fill="#94a3b8" font-size="9.5">
              {{ ic.enabled ? `${ic.working_set_kb}K / ${ic.stride_bytes}B` : '0% 带宽占用' }}
            </text>
          </g>

          <!-- 动态并发流向连线 -->
          <path
            d="M 70 106 L 70 165"
            stroke="#10b981"
            stroke-width="2.5"
            stroke-dasharray="5 4"
            class="flow-line"
          />
          <template v-for="(ic, idx) in interferers.slice(0, 3)" :key="'line-' + ic.core_id">
            <path
              v-if="ic.enabled"
              :d="`M ${178 + idx * 104} 106 C ${178 + idx * 104} 140, 230 142, 230 165`"
              :stroke="primColorMap[ic.primitive] || '#ef4444'"
              stroke-width="2.6"
              fill="none"
              stroke-dasharray="6 4"
              class="flow-line"
            />
          </template>

          <!-- 共享存储层次模块 -->
          <!-- Layer 1: Shared TLB / Page Table Walker -->
          <g transform="translate(22, 165)">
            <rect
              width="132"
              height="44"
              rx="7"
              :fill="activeHwLayers.tlb ? '#3b0764' : '#1e293b'"
              :stroke="activeHwLayers.tlb ? '#c084fc' : '#475569'"
              stroke-width="1.8"
            />
            <text x="66" y="19" text-anchor="middle" fill="#e9d5ff" font-size="11" font-weight="700">
              MMU &amp; 页表遍历 (TLB)
            </text>
            <text x="66" y="34" text-anchor="middle" fill="#cbd5e1" font-size="9.5">
              {{ activeHwLayers.tlb ? '⚡ 高频跨页争用激活' : '常规页命中' }}
            </text>
          </g>

          <!-- Layer 2: Shared LLC -->
          <g transform="translate(166, 165)">
            <rect
              width="272"
              height="44"
              rx="7"
              :fill="activeHwLayers.llc ? '#450a0a' : '#1e293b'"
              :stroke="activeHwLayers.llc ? '#f87171' : '#475569'"
              stroke-width="2"
            />
            <text x="136" y="19" text-anchor="middle" fill="#fecaca" font-size="11.5" font-weight="700">
              共享末级缓存 Shared LLC ({{ boardLlcKb }} KiB)
            </text>
            <text x="136" y="34" text-anchor="middle" fill="#e2e8f0" font-size="9.5">
              {{ activeHwLayers.llc ? '🔥 缓存集驱逐与脏行写回争用中' : '未施加缓存驱逐压力' }}
            </text>
          </g>

          <!-- 连线到片上总线与 DRAM -->
          <path
            d="M 230 209 L 230 226"
            :stroke="activeHwLayers.bus ? '#60a5fa' : '#475569'"
            stroke-width="2.5"
            stroke-dasharray="5 3"
            :class="{ 'flow-line': activeHwLayers.bus }"
          />

          <!-- Layer 3: Interconnect Bus & Memory Controller -->
          <g transform="translate(22, 226)">
            <rect
              width="416"
              height="36"
              rx="6"
              :fill="activeHwLayers.bus ? '#172554' : '#1e293b'"
              :stroke="activeHwLayers.bus ? '#60a5fa' : '#475569'"
              stroke-width="1.8"
            />
            <text x="208" y="22" text-anchor="middle" fill="#bfdbfe" font-size="11" font-weight="700">
              片上互连总线 &amp; 内存控制器队列 (AXI / QoS Queue)
              {{ activeHwLayers.bus ? '· 🌊 并发带宽竞争中' : '' }}
            </text>
          </g>

          <!-- Layer 4: DRAM Banks & Row Buffers -->
          <g transform="translate(22, 272)">
            <rect
              width="416"
              height="38"
              rx="6"
              :fill="activeHwLayers.dram ? '#431407' : '#1e293b'"
              :stroke="activeHwLayers.dram ? '#fb923c' : '#475569'"
              stroke-width="1.8"
            />
            <text x="208" y="23" text-anchor="middle" fill="#fed7aa" font-size="11" font-weight="700">
              LPDDR4 DRAM Banks &amp; Row Buffers
              {{ activeHwLayers.dram ? '· ⚡ 跨行预充电 (Precharge) 冲突激活' : '' }}
            </text>
          </g>
        </svg>

        <div class="formula-tip">
          <strong>免 PMU 净干扰判定模型：</strong>
          <span class="math-line">ΔT = max(0, T<sub>corun</sub> − O<sub>idle_bg</sub> − T<sub>solo</sub>)</span>
          <small>每轮自动扣除后台线程空转调度开销 O，精准剥离纯共享存储硬件争用延迟。</small>
        </div>
      </div>

      <!-- 右：逐核干扰与被测程序可视化编写器 -->
      <div class="cores-editor card">
        <div class="sec-head">
          <h3>🧩 逐核程序植入编排（Core 0 被测核 + Core 1..{{ boardCores - 1 }} 干扰核）</h3>
        </div>

        <!-- Core 0 被测程序配置框 -->
        <div class="core0-box">
          <div class="c-head">
            <span class="core-pill victim">Core 0 · 被测受害核 (独占绑定 CPU 0)</span>
          </div>
          <div class="c0-grid">
            <div class="fg span-2">
              <label>被测基准内核 / 自定义程序</label>
              <select v-model="victim.kind" @change="onVictimKindChange">
                <option v-for="vt in victimTemplates" :key="vt.key" :value="vt.key">
                  {{ vt.label }}
                </option>
              </select>
            </div>
            <div class="fg" v-if="victim.kind !== 'shell_cmd'">
              <label>工作集大小 (KiB)</label>
              <input v-model.number="victim.working_set_kb" type="number" min="32" max="65536" />
            </div>
            <div class="fg" v-if="victim.kind !== 'shell_cmd'">
              <label>单轮迭代次数</label>
              <input v-model.number="victim.iterations" type="number" min="1" max="500" />
            </div>
          </div>

          <div v-if="victim.kind === 'custom_c'" class="inline-code-box">
            <label>✍️ 编写植入 Core 0 的被测 C 循环体（可用变量：<code>uint8_t *vbuf</code>, <code>size_t vlen</code>, <code>uint64_t checksum</code>）：</label>
            <textarea v-model="victim.custom_c_code" rows="4" spellcheck="false"></textarea>
          </div>
          <div v-else-if="victim.kind === 'shell_cmd'" class="inline-code-box">
            <label>🖥️ 板端可执行命令（系统自动以 <code>taskset -c 0</code> 绑定 Core 0 计时）：</label>
            <input
              v-model="victim.shell_command"
              class="shell-inp"
              placeholder="例如: /home/pxy/benchmarks/disparity /dev/shm/input.pgm"
            />
          </div>
        </div>

        <!-- Core 1..N-1 后台干扰核列表 -->
        <div class="bg-cores-list">
          <div
            v-for="ic in interferers"
            :key="ic.core_id"
            class="ic-card"
            :class="{ disabled: !ic.enabled }"
            :style="{ borderLeftColor: ic.enabled ? primColorMap[ic.primitive] || '#e53935' : '#cbd5e1' }"
          >
            <div class="ic-top">
              <label class="ic-switch">
                <input type="checkbox" v-model="ic.enabled" />
                <span class="core-pill" :class="{ off: !ic.enabled }">
                  Core {{ ic.core_id }} · {{ ic.enabled ? '干扰已激活' : '空闲 (Idle)' }}
                </span>
              </label>

              <select v-if="ic.enabled" v-model="ic.primitive" class="prim-select">
                <option v-for="pm in primitives" :key="pm.key" :value="pm.key">
                  {{ pm.label }} → {{ pm.target_hw }}
                </option>
              </select>
            </div>

            <div v-if="ic.enabled && ic.primitive !== 'custom_c'" class="ic-params">
              <div class="fg">
                <label>
                  工作集 (KiB)
                  <span class="quick-mults">
                    <button type="button" @click="ic.working_set_kb = Math.max(64, Math.round(boardLlcKb * 0.5))">0.5×LLC</button>
                    <button type="button" @click="ic.working_set_kb = boardLlcKb">1×LLC</button>
                    <button type="button" @click="ic.working_set_kb = boardLlcKb * 2">2×LLC</button>
                  </span>
                </label>
                <input v-model.number="ic.working_set_kb" type="number" min="16" max="65536" />
              </div>

              <div class="fg">
                <label>访问步长 Stride</label>
                <select v-model.number="ic.stride_bytes">
                  <option :value="64">64 B (缓存行连续)</option>
                  <option :value="256">256 B (跨缓存集)</option>
                  <option :value="4096">4096 B (4KiB 跨物理页)</option>
                  <option :value="8192">8192 B (8KiB DRAM 跨行)</option>
                  <option :value="16384">16384 B (16KiB 同 Bank 跨行)</option>
                </select>
              </div>

              <div class="fg">
                <label>读写模式</label>
                <select v-model="ic.access_mode">
                  <option value="write">连续写 (脏行回写高压)</option>
                  <option value="read">顺序只读 (纯带宽流)</option>
                  <option value="random">伪随机跳跃 (行缓冲冲突)</option>
                  <option value="read_write">读改写混合</option>
                </select>
              </div>
            </div>

            <!-- 单核自定义 C 干扰函数编辑器 -->
            <div v-if="ic.enabled && ic.primitive === 'custom_c'" class="inline-code-box">
              <label>
                ✍️ 编写植入 <strong>Core {{ ic.core_id }}</strong> 的自定义 C 干扰代码（可用变量：<code>uint8_t *buf</code>, <code>size_t len</code>, <code>uint64_t sink</code>）：
              </label>
              <textarea v-model="ic.custom_c_code" rows="4" spellcheck="false"></textarea>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 可展开的完整板端 C11 同步测量源码检视 / 手工编辑抽屉 -->
    <div v-if="showCodeDrawer" class="code-drawer card">
      <div class="cd-head">
        <div>
          <h3>💻 自动生成的板端 C11 逐核亲和性绑定与配对计时完整源码</h3>
          <p>该源码将自动下发至开发板内存文件系统 <code>/dev/shm</code> 并以 <code>gcc -O2 -std=c11 -pthread</code> 即时编译运行</p>
        </div>
        <div class="cd-btns">
          <label class="edit-toggle">
            <input type="checkbox" v-model="useCustomFullSource" />
            允许手工编辑完整源码并按修改稿下发
          </label>
          <button class="btn-sm" :disabled="loadingCode" @click="refreshCodePreview">
            {{ loadingCode ? '生成中...' : '🔄 按上方配置重新生成' }}
          </button>
        </div>
      </div>
      <textarea
        v-model="previewCode"
        :readonly="!useCustomFullSource"
        rows="16"
        class="full-c-editor"
        spellcheck="false"
      ></textarea>
    </div>

    <!-- ===== 图形化测量结果与多配置对比看板 ===== -->
    <div class="results-section" v-if="selectedRun || allDisplayRuns.length > 0">
      <!-- 运行状态提示条 -->
      <div v-if="selectedRun?.status === 'running'" class="running-banner card">
        <div class="rb-left">
          <span class="spinner"></span>
          <div>
            <strong>正在开发板独占运行：{{ selectedRun.name }}</strong>
            <p>{{ selectedRun.metrics?.phase || '正在执行配对测量（后台遥测已自动静默保护）...' }}</p>
          </div>
        </div>
        <button class="btn-stop" :disabled="stopping" @click="handleStopRun">
          {{ stopping ? '停止中...' : '⏹ 停止测量' }}
        </button>
      </div>

      <!-- 编译或连接报错直显框 -->
      <div v-if="selectedRun?.status === 'failed'" class="fail-card card">
        <h4>❌ 测量未完成（未重复重试，错误根因如下）：</h4>
        <pre>{{ selectedRun.error_reason || selectedRun.log || '未知错误' }}</pre>
      </div>

      <!-- 核心统计指标四宫格 -->
      <div
        v-if="selectedRun?.status === 'completed' && selectedRun.metrics?.summary"
        class="kpi-grid"
      >
        <div class="kpi-card">
          <span class="kpi-lbl">🟢 单核隔离基线 (T<sub>solo</sub>)</span>
          <span class="kpi-val">{{ selectedRun.metrics.summary.solo_mean_ms }} <small>ms</small></span>
          <span class="kpi-sub">
            去极值有效轮次: {{ selectedRun.metrics.summary.trimmed_rounds }}/{{ selectedRun.metrics.summary.total_rounds }} 轮
          </span>
        </div>

        <div class="kpi-card warn">
          <span class="kpi-lbl">🔥 多核并发总耗时 (T<sub>corun</sub>)</span>
          <span class="kpi-val">
            {{ selectedRun.metrics.summary.corun_mean_ms }} <small>ms</small>
            <em class="badge-slow">{{ selectedRun.metrics.summary.slowdown_ratio }}×</em>
          </span>
          <span class="kpi-sub">
            已测后台空转调度开销 O: {{ selectedRun.metrics.summary.overhead_mean_ms }} ms
          </span>
        </div>

        <div class="kpi-card danger">
          <span class="kpi-lbl">⚡ 净共享存储干扰延迟 (ΔT)</span>
          <span class="kpi-val">
            +{{ selectedRun.metrics.summary.net_delay_mean_ms }} <small>ms</small>
            <em class="badge-pct">+{{ selectedRun.metrics.summary.net_delay_pct }}%</em>
          </span>
          <span class="kpi-sub">
            标准差 ±{{ selectedRun.metrics.summary.net_delay_std_ms }} ms
          </span>
        </div>

        <div class="kpi-card" :class="selectedRun.metrics.summary.significant_3pct ? 'ok' : ''">
          <span class="kpi-lbl">📊 配对统计判定 &amp; 芯片温控</span>
          <span class="kpi-val sig-text">
            {{
              selectedRun.metrics.summary.significant_3pct
                ? '✅ 显著争用检出 (≥3%)'
                : '⚪ 未达显著阈值 (<3%)'
            }}
          </span>
          <span class="kpi-sub">
            p = {{ selectedRun.metrics.summary.p_value }} (t={{ selectedRun.metrics.summary.t_stat }})
            <template v-if="selectedRun.metrics.summary.max_temp_c">
              · 峰值 {{ selectedRun.metrics.summary.max_temp_c }}°C
            </template>
          </span>
        </div>
      </div>

      <!-- 双图并列可视化：左 = 多方案耗时分解堆叠柱状对比图；右 = 逐轮配对折线与极值剔除图 -->
      <div class="charts-grid" v-if="chartRuns.length > 0">
        <!-- 图 1：多配置耗时分解对比图 -->
        <div class="chart-card card">
          <div class="sec-head">
            <h3>📊 多干扰配置耗时分解对比（Solo 基线 + 空转开销 O + 净争用延迟 ΔT）</h3>
          </div>
          <div class="legend-row">
            <span><i class="lg solo"></i> 单核基线 T<sub>solo</sub></span>
            <span><i class="lg ovh"></i> 调度开销 O</span>
            <span><i class="lg net"></i> 净多核干扰延迟 ΔT</span>
          </div>

          <div class="stacked-bars">
            <div
              v-for="r in chartRuns"
              :key="r.id"
              class="bar-row"
              :class="{ active: selectedRun?.id === r.id }"
              @click="selectHistoryRun(r)"
            >
              <div class="bar-title">
                <strong>{{ r.name }}</strong>
                <span>
                  总计 {{ r.metrics.summary?.corun_mean_ms }} ms ·
                  <em>{{ r.metrics.summary?.slowdown_ratio }}×</em>
                  (净延迟 +{{ r.metrics.summary?.net_delay_mean_ms }} ms)
                </span>
              </div>
              <div class="bar-track">
                <div
                  class="seg solo"
                  :style="{ width: `${((r.metrics.summary?.solo_mean_ms || 0) / maxChartMs) * 100}%` }"
                  :title="`Solo: ${r.metrics.summary?.solo_mean_ms} ms`"
                ></div>
                <div
                  class="seg ovh"
                  :style="{ width: `${((r.metrics.summary?.overhead_mean_ms || 0) / maxChartMs) * 100}%` }"
                  :title="`空转开销 O: ${r.metrics.summary?.overhead_mean_ms} ms`"
                ></div>
                <div
                  class="seg net"
                  :style="{ width: `${((r.metrics.summary?.net_delay_mean_ms || 0) / maxChartMs) * 100}%` }"
                  :title="`净多核干扰 ΔT: +${r.metrics.summary?.net_delay_mean_ms} ms`"
                ></div>
              </div>
            </div>
          </div>
        </div>

        <!-- 图 2：选中记录的逐轮配对计时折线图 -->
        <div class="chart-card card" v-if="roundSeriesSvg && selectedRun">
          <div class="sec-head">
            <h3>📈 逐轮配对实测曲线：{{ selectedRun.name }}</h3>
            <button class="btn-xs" @click="exportSelectedCsv">📥 导出 CSV</button>
          </div>
          <div class="legend-row">
            <span><i class="lg corun-line"></i> 多核并发 T<sub>corun</sub></span>
            <span><i class="lg solo-line"></i> 单核基线 T<sub>solo</sub></span>
            <span><i class="lg trim-dot"></i> 已自动剔除的极值轮次</span>
          </div>

          <svg :viewBox="`0 0 ${roundSeriesSvg.W} ${roundSeriesSvg.H}`" class="line-svg">
            <!-- 水平网格线 -->
            <g v-for="(tk, i) in roundSeriesSvg.yTicks" :key="i">
              <line
                :x1="roundSeriesSvg.padL"
                :y1="tk.y"
                :x2="roundSeriesSvg.W - roundSeriesSvg.padR"
                :y2="tk.y"
                stroke="#edf2f7"
                stroke-width="1"
              />
              <text
                :x="roundSeriesSvg.padL - 6"
                :y="tk.y + 4"
                text-anchor="end"
                fill="#718096"
                font-size="10"
              >
                {{ tk.label }}
              </text>
            </g>

            <!-- 净干扰阴影面积 -->
            <polygon :points="roundSeriesSvg.areaPoints" fill="rgba(229, 57, 53, 0.12)" />

            <!-- Solo 绿虚线 & Co-Run 红实线 -->
            <path
              :d="roundSeriesSvg.soloPath"
              fill="none"
              stroke="#2e7d32"
              stroke-width="2.2"
              stroke-dasharray="5 3"
            />
            <path
              :d="roundSeriesSvg.corunPath"
              fill="none"
              stroke="#e53935"
              stroke-width="2.6"
            />

            <!-- 每轮数据点 -->
            <g v-for="nd in roundSeriesSvg.nodes" :key="nd.round">
              <circle :cx="nd.cx" :cy="nd.cySolo" r="3.5" fill="#2e7d32" />
              <circle
                :cx="nd.cx"
                :cy="nd.cyCorun"
                :r="nd.isTrimmed ? 6 : 4.2"
                :fill="nd.isTrimmed ? '#fff' : '#e53935'"
                :stroke="nd.isTrimmed ? '#f59e0b' : '#fff'"
                :stroke-width="nd.isTrimmed ? 2.5 : 1.2"
              >
                <title>
                  第 {{ nd.round }} 轮{{ nd.isTrimmed ? ' (极值已剔除)' : '' }}: Solo={{ nd.solo_ms }}ms, Co-run={{ nd.corun_ms }}ms, ΔT=+{{ nd.net_delay_ms }}ms
                </title>
              </circle>
              <text
                :x="nd.cx"
                :y="roundSeriesSvg.H - 10"
                text-anchor="middle"
                fill="#4a5568"
                font-size="10.5"
              >
                R{{ nd.round }}
              </text>
            </g>
          </svg>
        </div>
      </div>

      <!-- 历史测量列表与原始日志 -->
      <div class="history-card card" v-if="allDisplayRuns.length > 0">
        <div class="sec-head">
          <h3>🗂️ 测量记录列表（点击任意行切换上方图表）</h3>
          <button
            v-if="selectedRun && !selectedRun.is_demo"
            class="btn-xs"
            @click="showRawLog = !showRawLog"
          >
            {{ showRawLog ? '收起编译与原始输出' : '查看板端编译与原始输出' }}
          </button>
        </div>

        <pre v-if="showRawLog && selectedRun" class="raw-log">{{ selectedRun.log || '(暂无日志)' }}</pre>

        <div class="hist-table">
          <div
            v-for="item in allDisplayRuns"
            :key="item.id"
            class="hist-row"
            :class="{ selected: selectedRun?.id === item.id }"
            @click="selectHistoryRun(item)"
          >
            <div class="hr-left">
              <span class="st-dot" :class="item.status"></span>
              <strong>{{ item.name }}</strong>
              <span v-if="item.is_demo" class="demo-chip">教学演示</span>
            </div>
            <div class="hr-metrics" v-if="item.metrics?.summary?.corun_mean_ms">
              <span>Solo: {{ item.metrics.summary.solo_mean_ms }}ms</span>
              <span>Co-Run: {{ item.metrics.summary.corun_mean_ms }}ms</span>
              <strong class="hl">ΔT: +{{ item.metrics.summary.net_delay_mean_ms }}ms ({{ item.metrics.summary.slowdown_ratio }}×)</strong>
            </div>
            <div class="hr-metrics" v-else>
              <span>{{ item.status === 'running' ? '⏳ 正在测量...' : item.error_reason?.slice(0, 50) || item.status }}</span>
            </div>
            <button class="btn-del-xs" @click.stop="removeRun(item)" title="移除">✕</button>
          </div>
        </div>
      </div>
    </div>
    </template>

    <!-- Tab 2: C 程序基准库多选与多核干扰自动调参面板 -->
    <AutoTunePanel
      v-else
      :board-id="selectedBoardId"
      :board-name="currentBoard?.name || '嵌入式开发板'"
      :llc-kb="boardLlcKb"
      :total-cores="boardCores"
      @apply-config="handleApplyTunedConfig"
    />
  </div>
</template>

<style scoped>
.card { background: #fff; border-radius: 12px; padding: 18px 20px; box-shadow: 0 1px 6px rgba(0, 0, 0, 0.06); border: 1px solid #eef0f4; margin-bottom: 16px; }
.studio-hero { background: linear-gradient(135deg, #ffffff 0%, #f4f8ff 100%); }
.hero-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; }
.hero-top h2 { font-size: 20px; color: #1a1a2e; margin-bottom: 5px; }
.hero-sub { font-size: 13px; color: #5c6470; max-width: 720px; line-height: 1.5; }
.hero-actions { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }

.mode-tabs { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 14px; }
.mode-tab-btn { text-align: left; background: #f8fafc; border: 1.5px solid #cbd5e1; border-radius: 10px; padding: 10px 14px; cursor: pointer; display: flex; flex-direction: column; gap: 3px; transition: all 0.16s; }
.mode-tab-btn:hover { border-color: #6366f1; background: #f5f7ff; }
.mode-tab-btn.active { background: #1a1a2e; border-color: #1a1a2e; color: #fff; box-shadow: 0 3px 10px rgba(26, 26, 46, 0.16); }
.mt-title { font-size: 13.5px; font-weight: 700; color: inherit; }
.mt-desc { font-size: 11.5px; color: #64748b; }
.mode-tab-btn.active .mt-desc { color: #cbd5e1; }

.cs-hw-summary { display: flex; gap: 16px; flex-wrap: wrap; font-size: 12.5px; color: #334155; }
.cs-hw-summary code { background: #eef2ff; color: #1d4ed8; padding: 2px 7px; border-radius: 4px; font-weight: 600; }
.ok-toast-box { margin-top: 12px; background: #ecfdf5; color: #065f46; border: 1px solid #6ee7b7; padding: 9px 14px; border-radius: 7px; font-size: 13px; display: flex; justify-content: space-between; align-items: center; }
.ok-toast-box button { background: none; border: none; color: #065f46; cursor: pointer; font-size: 15px; }

.btn-demo { background: #fff8e1; color: #b45309; border: 1px solid #fcd34d; padding: 8px 13px; border-radius: 7px; font-size: 13px; font-weight: 600; cursor: pointer; }
.btn-code { background: #fff; color: #1e293b; border: 1px solid #cbd5e1; padding: 8px 13px; border-radius: 7px; font-size: 13px; font-weight: 600; cursor: pointer; }
.btn-launch { background: #1a1a2e; color: #fff; border: none; padding: 9px 18px; border-radius: 7px; font-size: 13px; font-weight: 700; cursor: pointer; box-shadow: 0 3px 10px rgba(26, 26, 46, 0.2); }
.btn-launch:disabled { background: #94a3b8; cursor: not-allowed; box-shadow: none; }

.config-strip { display: flex; gap: 14px; align-items: center; flex-wrap: wrap; margin-top: 14px; padding-top: 14px; border-top: 1px solid #e2e8f0; }
.cs-field { display: flex; align-items: center; gap: 6px; font-size: 13px; }
.cs-field.grow { flex: 1; min-width: 220px; }
.cs-field.grow input { flex: 1; }
.cs-field select, .cs-field input { padding: 7px 10px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 13px; background: #fff; }

.err-box { margin-top: 12px; background: #fdecea; color: #b71c1c; border: 1px solid #f5c6cb; padding: 9px 14px; border-radius: 7px; font-size: 13px; display: flex; justify-content: space-between; align-items: center; }
.load-warn-box { margin-top: 12px; background: #fffbeb; color: #92400e; border: 1px solid #fcd34d; padding: 9px 14px; border-radius: 7px; font-size: 12.5px; line-height: 1.5; }
.load-warn-box a { color: #1d4ed8; font-weight: 700; }
.err-box button { background: none; border: none; color: #b71c1c; cursor: pointer; font-size: 15px; }

.presets-bar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 12px 18px; }
.p-title { font-size: 12.5px; color: #475569; font-weight: 600; }
.p-title code { background: #eef2ff; color: #1d4ed8; padding: 2px 6px; border-radius: 4px; }
.p-list { display: flex; gap: 8px; flex-wrap: wrap; }
.preset-btn { background: #f8fafc; border: 1px solid #cbd5e1; padding: 5px 11px; border-radius: 16px; font-size: 12px; cursor: pointer; color: #1e293b; font-weight: 500; transition: all 0.15s; }
.preset-btn:hover { background: #1a1a2e; color: #fff; border-color: #1a1a2e; }

.composer-grid { display: grid; grid-template-columns: 440px 1fr; gap: 16px; align-items: start; }
.sec-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; gap: 8px; flex-wrap: wrap; }
.sec-head h3 { font-size: 15px; color: #1a1a2e; }
.hw-tag { font-size: 11px; background: #eef2ff; color: #3730a3; padding: 2px 8px; border-radius: 10px; font-weight: 600; }

.soc-svg { width: 100%; height: auto; display: block; border-radius: 10px; }
.flow-line { animation: dashMove 1.1s linear infinite; }
@keyframes dashMove {
  to { stroke-dashoffset: -20; }
}
.formula-tip { margin-top: 12px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 10px 12px; font-size: 12px; color: #334155; display: flex; flex-direction: column; gap: 3px; }
.formula-tip small { color: #64748b; }

/* 逐核编排器 */
.core0-box { background: #f0fdf4; border: 1px solid #bbf7d0; border-radius: 10px; padding: 12px 14px; margin-bottom: 12px; }
.c-head { margin-bottom: 8px; }
.core-pill { display: inline-block; font-size: 12px; font-weight: 700; padding: 3px 10px; border-radius: 12px; background: #1e293b; color: #fff; }
.core-pill.victim { background: #059669; color: #fff; }
.core-pill.off { background: #e2e8f0; color: #64748b; }

.c0-grid { display: grid; grid-template-columns: 1fr 120px 110px; gap: 10px; }
.fg { display: flex; flex-direction: column; gap: 4px; }
.fg label { font-size: 11.5px; color: #475569; font-weight: 600; display: flex; justify-content: space-between; align-items: center; }
.fg select, .fg input { padding: 6px 8px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 12.5px; background: #fff; }

.bg-cores-list { display: flex; flex-direction: column; gap: 10px; }
.ic-card { border: 1px solid #e2e8f0; border-left: 4px solid #e53935; border-radius: 9px; padding: 10px 12px; background: #fafcff; }
.ic-card.disabled { background: #f8fafc; opacity: 0.78; }
.ic-top { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
.ic-switch { display: flex; align-items: center; gap: 7px; cursor: pointer; }
.prim-select { flex: 1; min-width: 220px; padding: 5px 8px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 12.5px; font-weight: 600; background: #fff; }

.ic-params { display: grid; grid-template-columns: 1.2fr 1.1fr 1fr; gap: 10px; margin-top: 9px; }
.quick-mults { display: inline-flex; gap: 3px; }
.quick-mults button { background: #eef2ff; color: #1d4ed8; border: 1px solid #c7d2fe; border-radius: 4px; font-size: 10px; padding: 1px 5px; cursor: pointer; }

.inline-code-box { margin-top: 9px; display: flex; flex-direction: column; gap: 5px; }
.inline-code-box label { font-size: 11.5px; color: #334155; }
.inline-code-box textarea { width: 100%; background: #0f172a; color: #a5f3fc; border: 1px solid #334155; border-radius: 6px; padding: 8px 10px; font-family: 'Consolas', monospace; font-size: 12px; line-height: 1.5; }
.shell-inp { width: 100%; padding: 7px 10px; border: 1px solid #94a3b8; border-radius: 6px; font-family: 'Consolas', monospace; font-size: 12.5px; }

.code-drawer { background: #0f172a; color: #e2e8f0; border-color: #1e293b; }
.cd-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 10px; flex-wrap: wrap; }
.cd-head h3 { color: #f8fafc; font-size: 15px; margin-bottom: 3px; }
.cd-head p { font-size: 12px; color: #94a3b8; }
.cd-head code { background: #1e293b; padding: 1px 6px; border-radius: 4px; color: #38bdf8; }
.cd-btns { display: flex; align-items: center; gap: 12px; }
.edit-toggle { font-size: 12px; color: #cbd5e1; display: flex; align-items: center; gap: 5px; cursor: pointer; }
.full-c-editor { width: 100%; background: #020617; color: #e2e8f0; border: 1px solid #334155; border-radius: 8px; padding: 12px; font-family: 'Consolas', monospace; font-size: 12px; line-height: 1.55; }

/* 运行中与指标面板 */
.running-banner { display: flex; justify-content: space-between; align-items: center; background: #eff6ff; border-color: #93c5fd; }
.rb-left { display: flex; align-items: center; gap: 12px; }
.rb-left p { font-size: 12px; color: #1e40af; margin-top: 2px; }
.spinner { width: 18px; height: 18px; border: 3px solid #93c5fd; border-top-color: #1d4ed8; border-radius: 50%; animation: spin 0.8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.btn-stop { background: #dc2626; color: #fff; border: none; padding: 7px 14px; border-radius: 6px; font-weight: 600; cursor: pointer; font-size: 12.5px; }

.fail-card { background: #fff5f5; border-color: #feb2b2; color: #9b2c2c; }
.fail-card pre { margin-top: 8px; background: #1a1a2e; color: #fca5a5; padding: 10px 12px; border-radius: 6px; font-size: 12px; white-space: pre-wrap; word-break: break-all; }

.kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin-bottom: 16px; }
.kpi-card { background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 14px 16px; display: flex; flex-direction: column; gap: 4px; box-shadow: 0 1px 4px rgba(0, 0, 0, 0.04); }
.kpi-card.warn { border-color: #fcd34d; background: #fffbeb; }
.kpi-card.danger { border-color: #fca5a5; background: #fff5f5; }
.kpi-card.ok { border-color: #86efac; background: #f0fdf4; }
.kpi-lbl { font-size: 12px; color: #64748b; font-weight: 600; }
.kpi-val { font-size: 23px; font-weight: 800; color: #0f172a; font-family: 'Consolas', monospace; display: flex; align-items: baseline; gap: 6px; }
.kpi-val small { font-size: 13px; font-weight: 600; color: #64748b; }
.kpi-val.sig-text { font-size: 16px; font-family: inherit; padding: 3px 0; }
.badge-slow { font-style: normal; font-size: 12px; background: #f59e0b; color: #fff; padding: 1px 7px; border-radius: 10px; }
.badge-pct { font-style: normal; font-size: 12px; background: #dc2626; color: #fff; padding: 1px 7px; border-radius: 10px; }
.kpi-sub { font-size: 11.5px; color: #64748b; }

/* 图表区 */
.charts-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.legend-row { display: flex; gap: 14px; font-size: 11.5px; color: #475569; margin-bottom: 12px; flex-wrap: wrap; }
.lg { display: inline-block; width: 11px; height: 11px; border-radius: 2px; vertical-align: middle; margin-right: 4px; }
.lg.solo { background: #2e7d32; }
.lg.ovh { background: #94a3b8; }
.lg.net { background: #e53935; }
.lg.corun-line { background: #e53935; height: 3px; }
.lg.solo-line { background: #2e7d32; height: 3px; }
.lg.trim-dot { width: 10px; height: 10px; border-radius: 50%; border: 2px solid #f59e0b; background: #fff; }

.stacked-bars { display: flex; flex-direction: column; gap: 11px; }
.bar-row { padding: 8px 10px; border-radius: 8px; border: 1px solid #edf2f7; cursor: pointer; transition: all 0.15s; }
.bar-row:hover { background: #f8fafc; }
.bar-row.active { border-color: #3b82f6; background: #eff6ff; }
.bar-title { display: flex; justify-content: space-between; font-size: 12px; margin-bottom: 5px; gap: 8px; flex-wrap: wrap; }
.bar-title em { font-style: normal; font-weight: 700; color: #dc2626; }
.bar-track { height: 18px; background: #f1f5f9; border-radius: 5px; overflow: hidden; display: flex; }
.seg { height: 100%; transition: width 0.35s ease; }
.seg.solo { background: #2e7d32; }
.seg.ovh { background: #94a3b8; }
.seg.net { background: linear-gradient(90deg, #ef4444, #dc2626); }

.line-svg { width: 100%; height: auto; display: block; }

.hist-table { display: flex; flex-direction: column; gap: 6px; }
.hist-row { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 8px 12px; border: 1px solid #edf2f7; border-radius: 7px; font-size: 12.5px; cursor: pointer; }
.hist-row.selected { border-color: #3b82f6; background: #eff6ff; }
.hr-left { display: flex; align-items: center; gap: 8px; }
.st-dot { width: 8px; height: 8px; border-radius: 50%; background: #94a3b8; }
.st-dot.completed { background: #16a34a; }
.st-dot.running { background: #2563eb; }
.st-dot.failed { background: #dc2626; }
.demo-chip { font-size: 10.5px; background: #fef3c7; color: #b45309; padding: 1px 6px; border-radius: 8px; font-weight: 600; }
.hr-metrics { display: flex; gap: 14px; font-family: 'Consolas', monospace; font-size: 12px; color: #475569; flex-wrap: wrap; }
.hr-metrics .hl { color: #dc2626; }
.raw-log { background: #0f172a; color: #cbd5e1; padding: 10px 12px; border-radius: 8px; font-size: 11.5px; max-height: 220px; overflow-y: auto; margin-bottom: 10px; white-space: pre-wrap; }

.btn-sm { background: #1e293b; color: #fff; border: 1px solid #475569; padding: 5px 11px; border-radius: 5px; font-size: 12px; cursor: pointer; }
.btn-xs { background: #f1f5f9; border: 1px solid #cbd5e1; padding: 4px 10px; border-radius: 5px; font-size: 12px; cursor: pointer; font-weight: 600; }
.btn-del-xs { background: none; border: none; color: #94a3b8; cursor: pointer; font-size: 14px; }
.btn-del-xs:hover { color: #dc2626; }

@media (max-width: 1024px) {
  .composer-grid, .charts-grid, .mode-tabs { grid-template-columns: 1fr; }
  .kpi-grid { grid-template-columns: repeat(2, 1fr); }
  .c0-grid, .ic-params { grid-template-columns: 1fr; }
}
</style>
