<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import InterferenceCodeVisualizer from './InterferenceCodeVisualizer.vue'
import MultiChartGallery from './MultiChartGallery.vue'
import {
  contentionApi,
  type CProgramLibraryItem,
  type AutoTuneJobData,
  type BatchQueuedConfig,
  type BatchJobData,
  type BatchMatrixCell,
  type CoreInterfererSpec,
  type DataLedgerRow,
} from '../api/client'

const props = defineProps<{
  boardId: number
  boardName: string
  llcKb: number
  totalCores: number
  queuedConfigs: BatchQueuedConfig[]
}>()

const emit = defineEmits<{
  (e: 'update:queuedConfigs', list: BatchQueuedConfig[]): void
  (e: 'apply-config', payload: { interferers: CoreInterfererSpec[]; label: string }): void
  (e: 'open-workbook'): void
}>()

// ===== STEP 01: C 基准程序库多选与板端临时命令目标 =====
const library = ref<CProgramLibraryItem[]>([])
const selectedProgKeys = ref<string[]>([])
const activeCategory = ref<string>('全部')
const libLoading = ref(false)
const inspectedProgKey = ref<string>('')

const adhocTargets = ref<Array<{ name: string; command: string; working_set_kb: number }>>([])
const newAdhocName = ref('')
const newAdhocCmd = ref('')
const newAdhocWsKb = ref(1024)

// 板端目录扫描弹窗
const showScanModal = ref(false)
const scanDir = ref('~')
const scanning = ref(false)
const scanItems = ref<Array<{ name: string; path: string; source_type: string; label?: string }>>([])
const scanErr = ref('')

// ===== STEP 02: 批量干扰配置队列构建与外部导入 =====
const sweepPrimitive = ref<string>('cache')
const sweepActiveCores = ref<number>(3)
const appendMode = ref<'append' | 'replace'>('append')
const generatingSweep = ref(false)

const completedTuneJobs = ref<AutoTuneJobData[]>([])
const selectedTuneJobId = ref<number>(0)
const fileInputRef = ref<HTMLInputElement | null>(null)

const expandedQueueIdx = ref<number>(-1)
const expandedQueueCoreId = ref<number>(1)

// ===== STEP 03: 批跑调度控制参数 =====
const batchName = ref('RPi4 多通道正交矩阵批量实测')
const roundsPerPair = ref<number>(6)
const cooldownMs = ref<number>(200)
const stopOnError = ref<boolean>(false)
const starting = ref(false)
const stopping = ref(false)
const errMsg = ref('')
const infoToast = ref('')

// ===== STEP 04: 批跑任务列表、实时进度与二维矩阵展示 =====
const batchJobs = ref<BatchJobData[]>([])
const activeBatchJob = ref<BatchJobData | null>(null)
const matrixMetric = ref<'if_trim' | 'hwm' | 'p95' | 'net_delay'>('if_trim')
const tableFilter = ref('')
const showRawLog = ref(false)

let pollTimer: ReturnType<typeof setInterval> | null = null

const bgCoreCount = computed(() => Math.max(1, Math.min(7, props.totalCores - 1)))

const categories = computed(() => {
  const set = new Set<string>(['全部'])
  library.value.forEach((p) => set.add(p.category))
  return Array.from(set)
})

const filteredPrograms = computed(() => {
  if (activeCategory.value === '全部') return library.value
  return library.value.filter((p) => p.category === activeCategory.value)
})

const inspectedProg = computed(
  () => library.value.find((p) => p.key === inspectedProgKey.value) || null,
)

const totalTargetCount = computed(() => selectedProgKeys.value.length + adhocTargets.value.length)
const totalConfigCount = computed(() => props.queuedConfigs.length)
const totalPairsPlanned = computed(() => totalTargetCount.value * totalConfigCount.value)

function summarizeInterferers(cores: CoreInterfererSpec[]): string {
  const active = (cores || []).filter((c) => c.enabled)
  if (active.length === 0) return '0C (无干扰)'
  return (
    `${active.length}C · ` +
    active
      .map((c) => {
        const d = c.duty_pct && c.duty_pct < 100 ? `@${c.duty_pct}%` : ''
        return `C${c.core_id}:${c.primitive}(${c.working_set_kb}K/${c.stride_bytes}B${d})`
      })
      .join(' + ')
  )
}

function setQueue(nextList: BatchQueuedConfig[]) {
  emit('update:queuedConfigs', nextList)
}

function showInfo(msg: string) {
  infoToast.value = msg
  setTimeout(() => {
    if (infoToast.value === msg) infoToast.value = ''
  }, 4500)
}

async function loadLibrary() {
  libLoading.value = true
  try {
    const res = await contentionApi.listCLibrary()
    library.value = res.data.programs
    if (selectedProgKeys.value.length === 0 && library.value.length > 0) {
      selectRecommendedPrograms()
    }
  } catch (err: any) {
    errMsg.value = `加载 C 基准程序库失败：${err.response?.data?.detail || err.message}`
  } finally {
    libLoading.value = false
  }
}

function selectRecommendedPrograms() {
  const preferred = [
    'builtin:disparity_sliding_win',
    'builtin:mser_region_track',
    'builtin:dijkstra_ptr_graph',
    'builtin:sqlite_btree_page_scan',
  ]
  const avail = new Set(library.value.map((p) => p.key))
  const picked = preferred.filter((k) => avail.has(k))
  selectedProgKeys.value =
    picked.length > 0 ? picked : library.value.slice(0, 4).map((p) => p.key)
}

function selectAllCategory() {
  const s = new Set(selectedProgKeys.value)
  filteredPrograms.value.forEach((p) => s.add(p.key))
  selectedProgKeys.value = Array.from(s)
}

function selectAllLibrary() {
  selectedProgKeys.value = library.value.map((p) => p.key)
}

function toggleProg(key: string) {
  const idx = selectedProgKeys.value.indexOf(key)
  if (idx >= 0) selectedProgKeys.value.splice(idx, 1)
  else selectedProgKeys.value.push(key)
}

function addAdhocTarget() {
  const cmd = newAdhocCmd.value.trim()
  if (!cmd) {
    errMsg.value = '请填写板端可执行二进制路径或命令（如 /home/pxy/bench/disparity）'
    return
  }
  adhocTargets.value.push({
    name: newAdhocName.value.trim() || cmd.split(/\s+/)[0].split('/').pop() || 'board_cmd',
    command: cmd,
    working_set_kb: Math.max(64, Number(newAdhocWsKb.value) || 1024),
  })
  newAdhocName.value = ''
  newAdhocCmd.value = ''
}

function removeAdhocTarget(idx: number) {
  adhocTargets.value.splice(idx, 1)
}

// ===== 扫描板端目录导入 =====
async function handleScanBoardDir() {
  if (!props.boardId) return
  scanning.value = true
  scanErr.value = ''
  try {
    const res = await contentionApi.scanBoardDir(props.boardId, scanDir.value)
    scanItems.value = res.data.files
  } catch (err: any) {
    scanErr.value = err.response?.data?.detail || err.message
  } finally {
    scanning.value = false
  }
}

async function importScannedItem(item: { name: string; path: string; source_type: string }) {
  try {
    const res = await contentionApi.addCProgram({
      name: item.name,
      category: '板端导入',
      source_type: item.source_type,
      board_path: item.path,
      compile_flags: '-O2',
      working_set_kb: props.llcKb,
      default_iters: 1,
      sensitivity_tags: '板端导入程序',
      description: `路径: ${item.path}`,
    })
    library.value = res.data.programs
    if (!selectedProgKeys.value.includes(res.data.key)) {
      selectedProgKeys.value.push(res.data.key)
    }
    scanItems.value = scanItems.value.filter((x) => x.path !== item.path)
  } catch (err: any) {
    scanErr.value = err.response?.data?.detail || err.message
  }
}

// ===== 批量参数扫描与套件注入 =====
async function injectSweep(
  sweepType:
    | 'preset_pack'
    | 'core_scaling'
    | 'ws_llc_sweep'
    | 'duty_sweep'
    | 'stride_sweep'
    | 'orthogonal_channels',
) {
  generatingSweep.value = true
  errMsg.value = ''
  try {
    const res = await contentionApi.generateBatchSweep({
      sweep_type: sweepType,
      llc_kb: props.llcKb || 1024,
      total_cores: props.totalCores || 4,
      base_primitive: sweepPrimitive.value,
      active_cores: Math.min(bgCoreCount.value, sweepActiveCores.value),
    })
    const incoming = res.data.configs.map((c, idx) => ({
      ...c,
      id: `${c.id || sweepType}_${Date.now()}_${idx}`,
      summary: c.summary || summarizeInterferers(c.interferers),
    }))
    const next = appendMode.value === 'replace' ? incoming : [...props.queuedConfigs, ...incoming]
    setQueue(next)
    showInfo(`已向批跑队列${appendMode.value === 'replace' ? '覆盖载入' : '追加注入'} ${incoming.length} 组干扰配置（当前共 ${next.length} 组）`)
  } catch (err: any) {
    errMsg.value = `生成批量扫描配置失败：${err.response?.data?.detail || err.message}`
  } finally {
    generatingSweep.value = false
  }
}

async function quickSetupFullPlan(kind: 'presets_28' | 'orthogonal_40') {
  selectRecommendedPrograms()
  appendMode.value = 'replace'
  if (kind === 'presets_28') {
    batchName.value = `标准预设批量矩阵 (4款代表基准 × 7组预设)`
    await injectSweep('preset_pack')
  } else {
    batchName.value = `单/多通道正交耦合批量矩阵 (4款代表基准 × 10组通道)`
    await injectSweep('orthogonal_channels')
  }
  appendMode.value = 'append'
}

async function loadTuneJobsForImport() {
  try {
    const res = await contentionApi.listAutoTuneJobs(props.boardId || undefined)
    completedTuneJobs.value = res.data.filter(
      (j) => j.status === 'completed' && (j.result?.top_suite?.length || 0) > 0,
    )
    if (completedTuneJobs.value.length > 0 && !selectedTuneJobId.value) {
      selectedTuneJobId.value = completedTuneJobs.value[0].id
    }
  } catch {}
}

async function importFromAutoTuneJob() {
  if (!selectedTuneJobId.value) return
  try {
    const res = await contentionApi.getAutoTuneJob(selectedTuneJobId.value)
    const suite = res.data.result?.top_suite || []
    if (suite.length === 0) {
      errMsg.value = '所选自动调参任务中无 Top-K 优选配置'
      return
    }
    const mapped: BatchQueuedConfig[] = suite.map((s, idx) => ({
      id: `autotune_${res.data.id}_${idx + 1}_${Date.now()}`,
      label: `${res.data.name} · Top#${idx + 1} (${s.geo_slowdown}×)`,
      source_tag: 'AUTOTUNE',
      summary: summarizeInterferers(s.interferers),
      interferers: s.interferers,
    }))
    const next = appendMode.value === 'replace' ? mapped : [...props.queuedConfigs, ...mapped]
    setQueue(next)
    showInfo(`已从自动调参记录导入 ${mapped.length} 组优选干扰配置`)
  } catch (err: any) {
    errMsg.value = `导入自动调参套件失败：${err.response?.data?.detail || err.message}`
  }
}

function triggerJsonImport() {
  fileInputRef.value?.click()
}

function handleJsonFileSelected(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  const reader = new FileReader()
  reader.onload = () => {
    try {
      const parsed = JSON.parse(String(reader.result || '{}'))
      const rawList: any[] = Array.isArray(parsed)
        ? parsed
        : parsed.configs || parsed.suite || parsed.top_suite || []
      const valid: BatchQueuedConfig[] = rawList
        .filter((item) => Array.isArray(item.interferers) && item.interferers.length > 0)
        .map((item, idx) => ({
          id: `json_${Date.now()}_${idx}`,
          label: String(item.label || item.name || `JSON导入配置 #${idx + 1}`),
          source_tag: String(item.source_tag || 'JSON'),
          summary: summarizeInterferers(item.interferers),
          interferers: item.interferers,
        }))
      if (valid.length === 0) {
        errMsg.value = 'JSON 文件中未找到包含 interferers 核配置数组的有效条目'
        return
      }
      const next = appendMode.value === 'replace' ? valid : [...props.queuedConfigs, ...valid]
      setQueue(next)
      showInfo(`已从 JSON 文件导入 ${valid.length} 组干扰配置`)
    } catch (e: any) {
      errMsg.value = `解析 JSON 失败：${e.message}`
    } finally {
      input.value = ''
    }
  }
  reader.readAsText(file)
}

function exportQueueJson() {
  if (props.queuedConfigs.length === 0) return
  const payload = {
    schema: 'lab-orchestrator-batch-plan-v1',
    llc_kb: props.llcKb,
    total_cores: props.totalCores,
    program_keys: selectedProgKeys.value,
    adhoc_targets: adhocTargets.value,
    configs: props.queuedConfigs,
  }
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `batch_plan_${props.queuedConfigs.length}cfgs.json`
  a.click()
  URL.revokeObjectURL(url)
}

function removeQueueItem(idx: number) {
  const copy = [...props.queuedConfigs]
  copy.splice(idx, 1)
  if (expandedQueueIdx.value === idx) expandedQueueIdx.value = -1
  setQueue(copy)
}

function toggleQueueDiagram(idx: number, cores: CoreInterfererSpec[]) {
  if (expandedQueueIdx.value === idx) {
    expandedQueueIdx.value = -1
    return
  }
  expandedQueueIdx.value = idx
  const firstAct = cores.find((c) => c.enabled)
  expandedQueueCoreId.value = firstAct ? firstAct.core_id : 1
}

// ===== 历史批跑记录加载与实时轮询 =====
async function loadBatchJobs() {
  try {
    const res = await contentionApi.listBatchJobs(props.boardId || undefined)
    batchJobs.value = res.data
    if (!activeBatchJob.value && batchJobs.value.length > 0) {
      const detail = await contentionApi.getBatchJob(batchJobs.value[0].id)
      activeBatchJob.value = detail.data
    }
    ensurePolling()
  } catch {}
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function ensurePolling() {
  if (!activeBatchJob.value || activeBatchJob.value.is_demo || activeBatchJob.value.status !== 'running') {
    stopPolling()
    return
  }
  if (pollTimer) return
  pollTimer = setInterval(async () => {
    if (!activeBatchJob.value || activeBatchJob.value.is_demo) {
      stopPolling()
      return
    }
    try {
      const res = await contentionApi.getBatchJob(activeBatchJob.value.id)
      activeBatchJob.value = res.data
      const idx = batchJobs.value.findIndex((j) => j.id === res.data.id)
      if (idx >= 0) batchJobs.value[idx] = res.data
      if (res.data.status !== 'running') {
        stopPolling()
      }
    } catch (err: any) {
      stopPolling()
      errMsg.value = `轮询批跑进度失败：${err.response?.data?.detail || err.message}（已停止自动重试）`
    }
  }, 1500)
}

async function handleStartBatch() {
  if (!props.boardId) {
    errMsg.value = '请先在顶部选择一块在线的受测开发板'
    return
  }
  if (totalTargetCount.value === 0) {
    errMsg.value = '请在 STEP 01 至少勾选 1 款受测程序或添加 1 条板端命令'
    return
  }
  if (props.queuedConfigs.length === 0) {
    errMsg.value = '请在 STEP 02 至少注入 1 组待批跑干扰负载配置'
    return
  }
  errMsg.value = ''
  starting.value = true
  try {
    const res = await contentionApi.startBatchJob({
      name:
        batchName.value.trim() ||
        `批量争用矩阵 (${totalTargetCount.value}×${props.queuedConfigs.length})`,
      board_id: props.boardId,
      program_keys: selectedProgKeys.value,
      adhoc_targets: adhocTargets.value,
      configs: props.queuedConfigs.map((c) => ({
        id: c.id,
        label: c.label,
        source_tag: c.source_tag,
        interferers: c.interferers,
      })),
      rounds_per_pair: roundsPerPair.value,
      cooldown_ms: cooldownMs.value,
      stop_on_error: stopOnError.value,
    })
    batchJobs.value.unshift(res.data)
    activeBatchJob.value = res.data
    ensurePolling()
  } catch (err: any) {
    errMsg.value = `启动板端批量批跑失败：${err.response?.data?.detail || err.message}`
  } finally {
    starting.value = false
  }
}

async function handleStopBatch() {
  if (!activeBatchJob.value || activeBatchJob.value.is_demo) return
  stopping.value = true
  try {
    const res = await contentionApi.stopBatchJob(activeBatchJob.value.id)
    activeBatchJob.value = res.data
    const idx = batchJobs.value.findIndex((j) => j.id === res.data.id)
    if (idx >= 0) batchJobs.value[idx] = res.data
    stopPolling()
  } catch (err: any) {
    errMsg.value = `中止批跑失败：${err.response?.data?.detail || err.message}`
  } finally {
    stopping.value = false
  }
}

async function selectHistoryBatch(j: BatchJobData) {
  if (j.is_demo) {
    activeBatchJob.value = j
    return
  }
  try {
    const res = await contentionApi.getBatchJob(j.id)
    activeBatchJob.value = res.data
    ensurePolling()
  } catch {
    activeBatchJob.value = j
  }
}

async function removeBatchJob(j: BatchJobData) {
  if (j.is_demo) {
    batchJobs.value = batchJobs.value.filter((x) => x.id !== j.id)
    if (activeBatchJob.value?.id === j.id) activeBatchJob.value = batchJobs.value[0] || null
    return
  }
  if (!confirm(`确定删除批量批跑记录 "${j.name}" 吗？`)) return
  try {
    await contentionApi.deleteBatchJob(j.id)
    batchJobs.value = batchJobs.value.filter((x) => x.id !== j.id)
    if (activeBatchJob.value?.id === j.id) activeBatchJob.value = batchJobs.value[0] || null
  } catch (err: any) {
    errMsg.value = `删除记录失败：${err.response?.data?.detail || err.message}`
  }
}

// ===== 二维矩阵渲染辅助、跨配置箱线 HWM 包络与 CSV/JSON 报表导出 =====
const batchBudgetMult = ref<number>(2.55)
const focusedProgIdx = ref<number>(0)

const matrixProgs = computed(
  () => activeBatchJob.value?.result?.programs || activeBatchJob.value?.programs || [],
)
const matrixConfigs = computed(() => activeBatchJob.value?.configs || [])

watch(
  () => activeBatchJob.value?.id,
  () => {
    focusedProgIdx.value = 0
  },
)

const batchBudgetStats = computed(() => {
  const rows = activeBatchJob.value?.result?.flat_rows || []
  if (!rows.length) return { pass: 0, fail: 0, total: 0 }
  let pass = 0
  let fail = 0
  for (const r of rows) {
    if (r.hwm_if <= batchBudgetMult.value) pass++
    else fail++
  }
  return { pass, fail, total: rows.length }
})

const batchBoxplotSvg = computed(() => {
  const progs = matrixProgs.value
  const cfgs = matrixConfigs.value
  const mat = activeBatchJob.value?.result?.matrix
  if (!progs.length || !cfgs.length || !mat) return null

  const pIdx = Math.min(progs.length - 1, Math.max(0, focusedProgIdx.value))
  const pm = progs[pIdx]
  const soloMs = Number(pm.solo_ms || 10)
  const soloP95 = Number(pm.solo_p95_ms || soloMs * 1.008)
  const budgetMs = Number((soloMs * batchBudgetMult.value).toFixed(3))

  const rawRows: Array<{
    id: string
    label: string
    minMs: number
    q1Ms: number
    medMs: number
    q3Ms: number
    p95Ms: number
    hwmMs: number
    hwmIf: number
    isSolo?: boolean
  }> = [
    {
      id: 'solo',
      label: '00 // Solo 单核隔离运行基线',
      minMs: Number((soloMs * 0.992).toFixed(3)),
      q1Ms: Number((soloMs * 0.997).toFixed(3)),
      medMs: soloMs,
      q3Ms: Number((soloMs * 1.004).toFixed(3)),
      p95Ms: soloP95,
      hwmMs: Number((soloP95 * 1.003).toFixed(3)),
      hwmIf: Number(((soloP95 * 1.003) / Math.max(0.001, soloMs)).toFixed(3)),
      isSolo: true,
    },
  ]

  cfgs.forEach((cm, ci) => {
    const cell = mat[pIdx]?.[ci]
    if (!cell) return
    const q1 = Number(((cell.min_ms + cell.p50_ms) / 2).toFixed(3))
    const q3 = Number(((cell.p50_ms + cell.p95_ms) / 2).toFixed(3))
    rawRows.push({
      id: `cfg_${ci}`,
      label: `#${ci + 1} ${cm.label}`,
      minMs: cell.min_ms,
      q1Ms: q1,
      medMs: cell.p50_ms,
      q3Ms: Math.max(q1 + 0.02, q3),
      p95Ms: cell.p95_ms,
      hwmMs: cell.hwm_ms,
      hwmIf: cell.hwm_if,
    })
  })

  if (rawRows.length <= 1) return null

  const W = 880
  const rowH = 27
  const padT = 28
  const padB = 28
  const padL = 235
  const padR = 128
  const H = padT + padB + rawRows.length * rowH
  const innerW = W - padL - padR

  let lo = soloMs * 0.88
  let hi = Math.max(budgetMs * 1.08, ...rawRows.map((r) => r.hwmMs * 1.07))
  const span = Math.max(1, hi - lo)
  const xOf = (ms: number) => padL + Math.min(1, Math.max(0, (ms - lo) / span)) * innerW

  const items = rawRows.map((r, idx) => {
    const cy = padT + idx * rowH + rowH / 2
    const slack = Number((budgetMs - r.hwmMs).toFixed(2))
    return {
      ...r,
      cy,
      xMin: xOf(r.minMs),
      xQ1: xOf(r.q1Ms),
      xMed: xOf(r.medMs),
      xQ3: xOf(r.q3Ms),
      xP95: xOf(r.p95Ms),
      xHwm: xOf(r.hwmMs),
      slack,
      overrun: slack < 0,
      shortLabel: r.label.length > 31 ? r.label.slice(0, 30) + '…' : r.label,
    }
  })

  const xTicks = [0, 0.2, 0.4, 0.6, 0.8, 1.0].map((r) => {
    const v = lo + r * span
    return { x: xOf(v), label: `${v.toFixed(1)} ms` }
  })

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    rowH,
    progName: pm.name,
    soloMs,
    budgetMs,
    budgetX: xOf(budgetMs),
    items,
    xTicks,
  }
})
const summaryByCfgIdx = computed(() => {
  const m = new Map<number, { geo_if: number; max_hwm_if: number }>()
  for (const cs of activeBatchJob.value?.result?.config_summaries || []) {
    m.set(cs.cfg_idx, cs)
  }
  return m
})

type BatchSortField =
  | 'pair_seq'
  | 'solo_ms'
  | 'mean_ms'
  | 'p50_ms'
  | 'p95_ms'
  | 'hwm_if'
  | 'net_pct'
  | 'if_trim'
  | 'cv_pct'

const flatViewMode = ref<'DETAIL' | 'BY_PROG' | 'BY_CFG'>('DETAIL')
const flatQuickSlice = ref<'ALL' | 'TOP10_HWM' | 'OVERRUN' | 'MASKED'>('ALL')
const flatSortBy = ref<BatchSortField>('pair_seq')
const flatSortDir = ref<'asc' | 'desc'>('asc')

function toggleFlatSort(field: BatchSortField) {
  if (flatSortBy.value === field) {
    flatSortDir.value = flatSortDir.value === 'asc' ? 'desc' : 'asc'
  } else {
    flatSortBy.value = field
    flatSortDir.value = field === 'pair_seq' ? 'asc' : 'desc'
  }
}

const filteredFlatRows = computed(() => {
  let rows = [...(activeBatchJob.value?.result?.flat_rows || [])]
  const kw = tableFilter.value.trim().toLowerCase()
  if (kw) {
    rows = rows.filter(
      (r) =>
        r.prog_name.toLowerCase().includes(kw) ||
        r.cfg_label.toLowerCase().includes(kw) ||
        r.cfg_tag.toLowerCase().includes(kw),
    )
  }
  if (flatQuickSlice.value === 'OVERRUN') {
    rows = rows.filter((r) => r.hwm_if > batchBudgetMult.value)
  } else if (flatQuickSlice.value === 'MASKED') {
    rows = rows.filter((r) => !r.significant_3pct)
  } else if (flatQuickSlice.value === 'TOP10_HWM') {
    rows.sort((a, b) => b.hwm_if - a.hwm_if)
    return rows.slice(0, 10)
  }

  const f = flatSortBy.value
  const d = flatSortDir.value === 'asc' ? 1 : -1
  rows.sort((a, b) => (Number(a[f]) - Number(b[f])) * d)
  return rows
})

const batchLedgerRows = computed<DataLedgerRow[]>(() => {
  const job = activeBatchJob.value
  const flat = job?.result?.flat_rows || []
  if (!job || !flat.length) return []
  const cfgByIdx = new Map((job.configs || []).map((c) => [c.idx, c]))
  return flat.map((r) => {
    const cm = cfgByIdx.get(r.cfg_idx)
    const cores = cm?.interferers || []
    const act = cores.filter((c) => c.enabled)
    const prims = new Set(act.map((c) => c.primitive))
    const dom = prims.size >= 2 ? 'hetero' : act[0]?.primitive || 'idle'
    const totWs = act.reduce((s, c) => s + (c.working_set_kb || 0), 0)
    return {
      uid: `batch:${job.id}:p${r.prog_idx}:c${r.cfg_idx}`,
      source_kind: 'BATCH',
      source_id: job.id,
      source_title: job.name,
      board_id: job.board_id,
      board_name: props.boardName,
      program_key: r.prog_key,
      program_name: r.prog_name,
      config_label: r.cfg_label,
      dominant_channel: dom,
      active_cores: r.active_cores,
      total_ws_kb: totWs || 1024,
      core_summary: cm?.summary || '',
      interferers: cores,
      rounds_n: job.rounds_per_pair,
      solo_ms: r.solo_ms,
      overhead_ms: r.overhead_ms,
      min_ms: r.min_ms,
      mean_ms: r.mean_ms,
      p50_ms: r.p50_ms,
      p95_ms: r.p95_ms,
      hwm_ms: r.hwm_ms,
      net_delay_ms: r.net_delay_ms,
      net_pct: r.net_pct,
      if_trim: r.if_trim,
      p95_if: r.p95_if,
      hwm_if: r.hwm_if,
      cv_pct: r.cv_pct,
      p_value: null,
      significant_3pct: r.significant_3pct,
      temp_c: r.temp_c,
      created_at: job.created_at,
      starred: false,
      archived: false,
      dataset_group: r.cfg_tag,
      note: '',
    }
  })
})

const groupedBatchSummary = computed(() => {
  const rows = activeBatchJob.value?.result?.flat_rows || []
  const map = new Map<string, BatchMatrixCell[]>()
  for (const r of rows) {
    const key = flatViewMode.value === 'BY_PROG' ? r.prog_name : `#${r.cfg_idx + 1} [${r.cfg_tag}] ${r.cfg_label}`
    const arr = map.get(key) || []
    arr.push(r)
    map.set(key, arr)
  }
  return Array.from(map.entries())
    .map(([key, items]) => {
      const n = items.length
      const geoIf = Math.exp(items.reduce((s, x) => s + Math.log(Math.max(0.5, x.if_trim)), 0) / n)
      const meanP95If = items.reduce((s, x) => s + x.p95_if, 0) / n
      const maxHwmIf = Math.max(...items.map((x) => x.hwm_if))
      const meanNetPct = items.reduce((s, x) => s + x.net_pct, 0) / n
      const passCnt = items.filter((x) => x.hwm_if <= batchBudgetMult.value).length
      return {
        key,
        count: n,
        geoIf: Number(geoIf.toFixed(3)),
        meanP95If: Number(meanP95If.toFixed(3)),
        maxHwmIf: Number(maxHwmIf.toFixed(3)),
        meanNetPct: Number(meanNetPct.toFixed(2)),
        passCnt,
      }
    })
    .sort((a, b) => b.geoIf - a.geoIf)
})

function formatMatrixCell(cell: BatchMatrixCell | null | undefined): string {
  if (!cell) return '···'
  if (matrixMetric.value === 'if_trim') return `${cell.if_trim.toFixed(2)}×`
  if (matrixMetric.value === 'hwm') return `${cell.hwm_ms.toFixed(1)}ms (${cell.hwm_if.toFixed(2)}×)`
  if (matrixMetric.value === 'p95') return `${cell.p95_ms.toFixed(2)}ms`
  return `+${cell.net_delay_ms.toFixed(2)}ms`
}

function matrixCellStyle(cell: BatchMatrixCell | null | undefined) {
  if (!cell) return { background: '#f8fafc', color: '#94a3b8' }
  const ratio = matrixMetric.value === 'hwm' ? cell.hwm_if : cell.if_trim
  const t = Math.min(1, Math.max(0, (ratio - 1.0) / 2.2))
  const r = Math.round(248 - t * 26)
  const g = Math.round(250 - t * 145)
  const b = Math.round(252 - t * 150)
  return {
    background: `rgb(${r}, ${g}, ${b})`,
    color: t > 0.55 ? '#7f1d1d' : '#0f172a',
    fontWeight: t > 0.35 ? '700' : '600',
  }
}

function exportBatchCsv() {
  const job = activeBatchJob.value
  const rows = job?.result?.flat_rows || []
  if (!job || rows.length === 0) return
  const header =
    'pair_seq,program_key,program_name,config_idx,config_tag,config_label,active_cores,solo_ms,overhead_ms,min_ms,mean_ms,p50_ms,p95_ms,hwm_ms,net_delay_ms,net_pct,trimmed_if,p95_if,hwm_if,cv_pct,significant_3pct,temp_c\n'
  const esc = (s: string) => `"${String(s).replace(/"/g, '""')}"`
  const body = rows
    .map((r) =>
      [
        r.pair_seq,
        esc(r.prog_key),
        esc(r.prog_name),
        r.cfg_idx + 1,
        esc(r.cfg_tag),
        esc(r.cfg_label),
        r.active_cores,
        r.solo_ms,
        r.overhead_ms,
        r.min_ms,
        r.mean_ms,
        r.p50_ms,
        r.p95_ms,
        r.hwm_ms,
        r.net_delay_ms,
        r.net_pct,
        r.if_trim,
        r.p95_if,
        r.hwm_if,
        r.cv_pct,
        r.significant_3pct ? 1 : 0,
        r.temp_c ?? '',
      ].join(','),
    )
    .join('\n')
  const blob = new Blob(['\uFEFF' + header + body], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `batch_matrix_${job.id}_${rows.length}pairs.csv`
  a.click()
  URL.revokeObjectURL(url)
}

function exportBatchResultJson() {
  const job = activeBatchJob.value
  if (!job) return
  const blob = new Blob([JSON.stringify(job, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `batch_result_${job.id}.json`
  a.click()
  URL.revokeObjectURL(url)
}

// ===== 免硬件树莓派 4 (6×8 = 48 组) 批量矩阵实测参考样本集 =====
function loadPi4BatchShowcaseDemo() {
  const progs = [
    { idx: 0, key: 'builtin:disparity_sliding_win', name: 'Disparity 双目视差滑窗', category: '视觉与图像', working_set_kb: 1024, solo_ms: 11.73, solo_p95_ms: 11.81, overhead_ms: 0.17 },
    { idx: 1, key: 'builtin:mser_region_track', name: 'MSER 极值区域特征跟踪', category: '视觉与图像', working_set_kb: 1024, solo_ms: 9.42, solo_p95_ms: 9.49, overhead_ms: 0.14 },
    { idx: 2, key: 'builtin:dijkstra_ptr_graph', name: 'Dijkstra 最短路邻接遍历', category: '图与指针追踪', working_set_kb: 1536, solo_ms: 14.85, solo_p95_ms: 14.96, overhead_ms: 0.19 },
    { idx: 3, key: 'builtin:sqlite_btree_page_scan', name: 'SQLite B-Tree 跨页索引扫描', category: '数据库与页索引', working_set_kb: 2048, solo_ms: 18.64, solo_p95_ms: 18.78, overhead_ms: 0.22 },
    { idx: 4, key: 'builtin:fft_2d_butterfly', name: '2D-FFT 频域蝶形变换', category: '信号与矩阵计算', working_set_kb: 1024, solo_ms: 8.91, solo_p95_ms: 8.97, overhead_ms: 0.13 },
    { idx: 5, key: 'builtin:lz4_block_compress', name: 'LZ4 哈希滑窗块压缩', category: '流与压缩存储', working_set_kb: 1536, solo_ms: 10.28, solo_p95_ms: 10.35, overhead_ms: 0.15 },
  ]

  const mkC = (cid: number, en: boolean, prim: string, ws: number, st: number, md: string, duty = 100): CoreInterfererSpec => ({
    core_id: cid,
    enabled: en,
    primitive: prim,
    working_set_kb: ws,
    stride_bytes: st,
    access_mode: md,
    duty_pct: duty,
    custom_c_code: '',
  })

  const cfgs = [
    { idx: 0, id: 'c1', label: '单核未饱和 1C · Cache (512KiB)', source_tag: 'ORTHOGONAL', active_cores: 1, interferers: [mkC(1, true, 'cache', 512, 64, 'write'), mkC(2, false, 'cache', 1024, 64, 'write'), mkC(3, false, 'cache', 1024, 64, 'write')] },
    { idx: 1, id: 'c2', label: '核数梯度 2C · Cache (1024KiB)', source_tag: 'SWEEP-CORES', active_cores: 2, interferers: [mkC(1, true, 'cache', 1024, 64, 'write'), mkC(2, true, 'cache', 1024, 64, 'write'), mkC(3, false, 'cache', 1024, 64, 'write')] },
    { idx: 2, id: 'c3', label: '满载写风暴 3C · Cache (1024KiB)', source_tag: 'ORTHOGONAL', active_cores: 3, interferers: [mkC(1, true, 'cache', 1024, 64, 'write'), mkC(2, true, 'cache', 1024, 64, 'write'), mkC(3, true, 'cache', 1024, 64, 'write')] },
    { idx: 3, id: 'c4', label: '主存带宽饱和 3C · Memory (2048KiB)', source_tag: 'ORTHOGONAL', active_cores: 3, interferers: [mkC(1, true, 'memory', 2048, 64, 'write'), mkC(2, true, 'memory', 2048, 64, 'write'), mkC(3, true, 'memory', 2048, 64, 'write')] },
    { idx: 4, id: 'c5', label: '跨行激活冲突 3C · Row-Buffer (2048KiB)', source_tag: 'ORTHOGONAL', active_cores: 3, interferers: [mkC(1, true, 'row_buffer', 2048, 8192, 'random'), mkC(2, true, 'row_buffer', 2048, 8192, 'random'), mkC(3, true, 'row_buffer', 2048, 8192, 'random')] },
    { idx: 5, id: 'c6', label: '页表遍历驱逐 3C · TLB (512页)', source_tag: 'ORTHOGONAL', active_cores: 3, interferers: [mkC(1, true, 'tlb', 2048, 4096, 'read_write'), mkC(2, true, 'tlb', 2048, 4096, 'read_write'), mkC(3, true, 'tlb', 2048, 4096, 'read_write')] },
    { idx: 6, id: 'c7', label: '占空比步进 50% · 3C Cache+Row', source_tag: 'SWEEP-DUTY', active_cores: 3, interferers: [mkC(1, true, 'tim_duty_mixer', 2048, 64, 'write', 50), mkC(2, true, 'tim_duty_mixer', 2048, 64, 'write', 50), mkC(3, true, 'tim_duty_mixer', 2048, 64, 'write', 50)] },
    { idx: 7, id: 'c8', label: '三通道异构复合 3C · Cache+Row+TLB', source_tag: 'PRESET', active_cores: 3, interferers: [mkC(1, true, 'cache', 1024, 64, 'write'), mkC(2, true, 'row_buffer', 2048, 8192, 'random'), mkC(3, true, 'tlb', 2048, 4096, 'read_write')] },
  ].map((c) => ({ ...c, summary: summarizeInterferers(c.interferers) }))

  // 6 × 8 真实特征减速比表
  const ifTable: number[][] = [
    [1.24, 1.81, 2.39, 2.26, 2.08, 1.62, 1.74, 2.68],
    [1.19, 1.72, 2.24, 2.15, 2.31, 1.78, 1.69, 2.74],
    [1.28, 1.86, 2.18, 2.34, 2.89, 2.46, 1.92, 3.12],
    [1.22, 1.76, 2.09, 2.28, 2.64, 2.94, 1.88, 3.24],
    [1.16, 1.64, 2.15, 2.41, 1.96, 1.54, 1.63, 2.45],
    [1.21, 1.75, 2.32, 2.38, 2.12, 1.71, 1.72, 2.59],
  ]

  const matrix: Array<Array<BatchMatrixCell | null>> = progs.map(() => cfgs.map(() => null))
  const flatRows: BatchMatrixCell[] = []
  let seq = 0
  let peakIf = 1.0
  let peakHwmIf = 1.0
  let peakLabel = ''

  const cfgSummaries = cfgs.map((cm, ci) => {
    let logSum = 0
    let maxHwm = 1.0
    progs.forEach((pm, pi) => {
      seq++
      const ratio = ifTable[pi][ci]
      const meanMs = Number((pm.solo_ms * ratio).toFixed(3))
      const p50Ms = Number((meanMs * 0.996).toFixed(3))
      const p95Ms = Number((meanMs * 1.028).toFixed(3))
      const hwmMs = Number((meanMs * 1.046).toFixed(3))
      const minMs = Number((meanMs * 0.978).toFixed(3))
      const netMs = Number(Math.max(0, meanMs - pm.overhead_ms - pm.solo_ms).toFixed(3))
      const netPct = Number(((netMs / pm.solo_ms) * 100).toFixed(2))
      const hwmIf = Number((hwmMs / pm.solo_ms).toFixed(3))
      const p95If = Number((p95Ms / pm.solo_ms).toFixed(3))
      if (ratio > peakIf) {
        peakIf = ratio
        peakLabel = `${pm.name} × ${cm.label}`
      }
      if (hwmIf > peakHwmIf) peakHwmIf = hwmIf
      if (hwmIf > maxHwm) maxHwm = hwmIf
      logSum += Math.log(ratio)
      const cell: BatchMatrixCell = {
        pair_seq: seq,
        prog_idx: pi,
        prog_key: pm.key,
        prog_name: pm.name,
        cfg_idx: ci,
        cfg_label: cm.label,
        cfg_tag: cm.source_tag,
        active_cores: cm.active_cores,
        solo_ms: pm.solo_ms,
        overhead_ms: pm.overhead_ms,
        min_ms: minMs,
        mean_ms: meanMs,
        p50_ms: p50Ms,
        p95_ms: p95Ms,
        hwm_ms: hwmMs,
        net_delay_ms: netMs,
        net_pct: netPct,
        if_trim: ratio,
        p95_if: p95If,
        hwm_if: hwmIf,
        cv_pct: Number((1.05 + ((pi + ci) % 4) * 0.24).toFixed(2)),
        significant_3pct: netPct >= 3.0,
        temp_c: Number((47.4 + ci * 0.55).toFixed(1)),
      }
      matrix[pi][ci] = cell
      flatRows.push(cell)
    })
    return {
      cfg_idx: ci,
      label: cm.label,
      source_tag: cm.source_tag,
      summary: cm.summary,
      active_cores: cm.active_cores,
      geo_if: Number(Math.exp(logSum / progs.length).toFixed(3)),
      max_hwm_if: Number(maxHwm.toFixed(3)),
    }
  })

  const demoJob: BatchJobData = {
    id: 9801,
    user_id: 0,
    board_id: props.boardId || 1,
    name: '[参考实测] RPi4 Cortex-A72 批量争用矩阵 (6款基准 × 8组干扰 = 48组)',
    status: 'completed',
    is_demo: true,
    rounds_per_pair: 8,
    cooldown_ms: 200,
    stop_on_error: false,
    programs: progs,
    configs: cfgs,
    result: {
      phase: '参考实测批次：6 款 C 基准程序 × 8 组多通道干扰配置 = 48 组配对实验（每组 8 轮去极值统计）',
      llc_kb: 1024,
      bg_cores: 3,
      completed_pairs: 48,
      total_pairs: 48,
      completed_configs: 8,
      total_configs: 8,
      max_temp_c: 51.3,
      peak_if: peakIf,
      peak_hwm_if: peakHwmIf,
      peak_pair_label: peakLabel,
      programs: progs,
      config_summaries: cfgSummaries,
      matrix,
      flat_rows: flatRows,
    },
    log: '[STEP 1] /dev/shm/lab_batch_ref 单次编译 6 款 C11 基准与批量同步引擎完成 (0.64s)\n[STEP 2] Solo 单核与调度开销 O_sched 基线采集完成 (R=8)\n[STEP 3] 8 组多核干扰负载 × 6 款基准 = 48 组配对测量全部通过控温校验 (< 52°C)',
    error_reason: '',
    created_at: new Date().toISOString(),
    completed_at: new Date().toISOString(),
  }

  // 若当前待批跑队列为空，同步预填该 8 组配置方便直接修改或下发真机
  if (props.queuedConfigs.length === 0) {
    setQueue(
      cfgs.map((c) => ({
        id: c.id,
        label: c.label,
        source_tag: c.source_tag,
        summary: c.summary,
        interferers: c.interferers,
      })),
    )
  }
  batchJobs.value = [demoJob, ...batchJobs.value.filter((x) => !x.is_demo)]
  activeBatchJob.value = demoJob
}

watch(
  () => props.boardId,
  () => {
    loadBatchJobs()
    loadTuneJobsForImport()
  },
)

onMounted(async () => {
  await loadLibrary()
  await loadTuneJobsForImport()
  await loadBatchJobs()
  // 初次进入若队列为空，默认预装载 7 类标准预设包方便研究员开箱即跑
  if (props.queuedConfigs.length === 0) {
    await injectSweep('preset_pack')
  }
})

onUnmounted(() => {
  stopPolling()
})
</script>

<template>
  <div class="batch-panel">
    <!-- 顶部矩阵实验设计总览与一键快装栏 -->
    <div class="batch-overview-bar card">
      <div class="bob-left">
        <div class="bob-eyebrow">UNATTENDED BOARD BATCH MATRIX RUNNER // 单次 /dev/shm 编译 · 无人值守连续配对批跑</div>
        <div class="bob-formula">
          受测程序 <strong>M = {{ totalTargetCount }}</strong> 款
          <span class="mul">×</span>
          排队干扰配置 <strong>N = {{ totalConfigCount }}</strong> 组
          <span class="mul">=</span>
          共 <strong>{{ totalPairsPlanned }}</strong> 组配对实验
          <span class="rounds-note">（每组 {{ roundsPerPair }} 轮 Solo / O<sub>sched</sub> / Co-run，合计 {{ totalPairsPlanned * roundsPerPair }} 轮同步采样）</span>
        </div>
      </div>
      <div class="bob-actions">
        <button type="button" class="btn-inst" @click="quickSetupFullPlan('presets_28')">
          快装方案 A：4款代表基准 × 7组标准预设 (28组)
        </button>
        <button type="button" class="btn-inst" @click="quickSetupFullPlan('orthogonal_40')">
          快装方案 B：4款代表基准 × 10组正交耦合 (40组)
        </button>
        <button type="button" class="btn-inst accent" @click="loadPi4BatchShowcaseDemo">
          加载 Pi4 批量矩阵实测样本 (6×8)
        </button>
      </div>
    </div>

    <div v-if="errMsg" class="err-banner">
      <span>[ERROR] {{ errMsg }}</span>
      <button type="button" @click="errMsg = ''">✕</button>
    </div>
    <div v-if="infoToast" class="ok-banner">
      <span>[BATCH-QUEUE] {{ infoToast }}</span>
      <button type="button" @click="infoToast = ''">✕</button>
    </div>

    <!-- 双栏构建器：左 = 受测程序多选 (M)；右 = 批量干扰配置队列构建 (N) -->
    <div class="builder-grid">
      <!-- 左栏：STEP 01 受测程序集多选 -->
      <div class="card builder-col">
        <div class="col-head">
          <div>
            <h3>STEP 01 // 受测程序集多选（CPU 0 被测目标，已选 {{ totalTargetCount }} 款）</h3>
            <p>勾选 C 基准库程序或直接附加板端已编译二进制路径，批跑引擎将自动采集各程序单核基线。</p>
          </div>
          <div class="mini-btns">
            <button type="button" class="btn-xs primary" @click="selectRecommendedPrograms">代表集(4款)</button>
            <button type="button" class="btn-xs" @click="selectAllCategory">全选当前类</button>
            <button type="button" class="btn-xs" @click="selectAllLibrary">全选全部</button>
            <button type="button" class="btn-xs" @click="selectedProgKeys = []; adhocTargets = []">清空</button>
            <button type="button" class="btn-xs" @click="showScanModal = true; scanErr = ''">扫描板端导入</button>
          </div>
        </div>

        <div class="cat-strip">
          <button
            v-for="cat in categories"
            :key="cat"
            type="button"
            :class="{ active: activeCategory === cat }"
            @click="activeCategory = cat"
          >
            {{ cat }}
          </button>
        </div>

        <div v-if="libLoading" class="empty-hint">正在读取 C 基准程序库...</div>
        <div v-else class="prog-checklist">
          <div
            v-for="p in filteredPrograms"
            :key="p.key"
            class="pchk-row"
            :class="{ checked: selectedProgKeys.includes(p.key) }"
            @click="toggleProg(p.key)"
          >
            <input
              type="checkbox"
              :checked="selectedProgKeys.includes(p.key)"
              @click.stop="toggleProg(p.key)"
            />
            <div class="pchk-main">
              <div class="pchk-title">
                <strong>{{ p.name }}</strong>
                <span class="chip">{{ p.category }}</span>
                <span class="chip mono">{{ p.working_set_kb }} KiB</span>
              </div>
              <div class="pchk-sens">{{ p.sensitivity_tags }}</div>
            </div>
            <button
              type="button"
              class="btn-xs"
              :class="{ active: inspectedProgKey === p.key }"
              @click.stop="inspectedProgKey = inspectedProgKey === p.key ? '' : p.key"
            >
              {{ inspectedProgKey === p.key ? '收起图解' : '图解' }}
            </button>
          </div>
        </div>

        <div v-if="inspectedProg" class="inline-vis-box">
          <InterferenceCodeVisualizer
            primitive="victim_c"
            :core-label="inspectedProg.category"
            :program-title="inspectedProg.name"
            :working-set-kb="inspectedProg.working_set_kb"
            :llc-kb="llcKb"
            :custom-c-code="inspectedProg.c_code || ''"
          />
        </div>

        <!-- 附加板端任意可执行二进制 / 命令行受测目标 -->
        <div class="adhoc-box">
          <div class="adhoc-title">追加板端可执行程序 / 命令行目标（自动绑核 <code>taskset -c 0</code>）：</div>
          <div class="adhoc-form">
            <input v-model="newAdhocName" placeholder="标识名 (如 disparity_O3)" class="w-name" />
            <input v-model="newAdhocCmd" placeholder="板端路径与参数 (如 /home/pxy/bench/disparity 640)" class="w-cmd" />
            <input v-model.number="newAdhocWsKb" type="number" min="64" step="128" title="工作集估计(KiB)" class="w-ws" />
            <button type="button" class="btn-xs primary" @click="addAdhocTarget">+ 加入受测</button>
          </div>
          <div v-if="adhocTargets.length > 0" class="adhoc-list">
            <div v-for="(at, idx) in adhocTargets" :key="idx" class="adhoc-pill">
              <strong>[CMD] {{ at.name }}</strong>
              <code>{{ at.command }}</code>
              <button type="button" @click="removeAdhocTarget(idx)">✕</button>
            </div>
          </div>
        </div>
      </div>

      <!-- 右栏：STEP 02 批量干扰配置队列构建器 -->
      <div class="card builder-col">
        <div class="col-head">
          <div>
            <h3>STEP 02 // 批量干扰负载队列构建器（CPU 1..{{ bgCoreCount }}，已排队 {{ totalConfigCount }} 组）</h3>
            <p>支持按 <code>C_LLC = {{ llcKb }} KiB</code> 一键生成参数梯度扫描、导入自动调参套件、导入 JSON 或从单测台逐组入队。</p>
          </div>
          <div class="mini-btns">
            <button type="button" class="btn-xs" :disabled="queuedConfigs.length === 0" @click="exportQueueJson">
              导出队列 JSON
            </button>
            <button type="button" class="btn-xs" @click="triggerJsonImport">
              导入 JSON 文件
            </button>
            <input
              ref="fileInputRef"
              type="file"
              accept=".json,application/json"
              style="display: none"
              @change="handleJsonFileSelected"
            />
            <button type="button" class="btn-xs danger" :disabled="queuedConfigs.length === 0" @click="setQueue([])">
              清空队列
            </button>
          </div>
        </div>

        <!-- 参数扫描生成器控制面板 -->
        <div class="sweep-box">
          <div class="sweep-params">
            <label>
              扫描目标原语：
              <select v-model="sweepPrimitive">
                <option value="cache">Cache 写驱逐 (cache)</option>
                <option value="memory">Memory 带宽流 (memory)</option>
                <option value="row_buffer">双数组跨行冲突 (row_buffer)</option>
                <option value="tlb">TLB 页表驱逐 (tlb)</option>
                <option value="ss_ptr_chase">反预取指针追踪 (ss_ptr_chase)</option>
                <option value="bus_coherency">一致性总线锁 (bus_coherency)</option>
                <option value="tim_duty_mixer">占空比多通道混合 (tim_duty_mixer)</option>
                <option value="asm_micro">ARM64 内联汇编微架构直驱 (asm_micro)</option>
                <option value="all_basic">四类基础通道全扫 (仅核数梯度 4×{{ bgCoreCount }} 组)</option>
              </select>
            </label>
            <label>
              激活干扰核数：
              <select v-model.number="sweepActiveCores">
                <option v-for="n in bgCoreCount" :key="n" :value="n">{{ n }} 个后台核 ({{ n }}C)</option>
              </select>
            </label>
            <label>
              入队方式：
              <select v-model="appendMode">
                <option value="append">追加至队列末尾</option>
                <option value="replace">替换当前队列</option>
              </select>
            </label>
          </div>

          <div class="sweep-btns">
            <button type="button" class="btn-sweep" :disabled="generatingSweep" @click="injectSweep('preset_pack')">
              + 标准争用预设包 (7组)
            </button>
            <button type="button" class="btn-sweep" :disabled="generatingSweep" @click="injectSweep('orthogonal_channels')">
              + 单/多通道正交耦合矩阵 ({{ bgCoreCount >= 3 ? 10 : 7 }}组)
            </button>
            <button type="button" class="btn-sweep" :disabled="generatingSweep" @click="injectSweep('core_scaling')">
              + 核数梯度扫描 (1C→{{ bgCoreCount }}C)
            </button>
            <button type="button" class="btn-sweep" :disabled="generatingSweep" @click="injectSweep('ws_llc_sweep')">
              + 工作集跨 LLC 扫描 (0.25×..4×)
            </button>
            <button type="button" class="btn-sweep" :disabled="generatingSweep" @click="injectSweep('duty_sweep')">
              + 占空比步进扫描 (25%..100%)
            </button>
            <button type="button" class="btn-sweep" :disabled="generatingSweep" @click="injectSweep('stride_sweep')">
              + 访存步长扫描 (64B..16KiB)
            </button>
          </div>

          <!-- 从历史自动调参记录导入 Top-K 优选套件 -->
          <div class="autotune-import-row" v-if="completedTuneJobs.length > 0">
            <span>从已完成自动调参导入：</span>
            <select v-model.number="selectedTuneJobId">
              <option v-for="tj in completedTuneJobs" :key="tj.id" :value="tj.id">
                #{{ tj.id }} {{ tj.name }} ({{ tj.result?.top_suite?.length || 0 }}组 Top-K)
              </option>
            </select>
            <button type="button" class="btn-xs primary" @click="importFromAutoTuneJob">
              + 导入该 Top-K 套件
            </button>
          </div>
        </div>

        <!-- 已排队干扰配置清单 -->
        <div v-if="queuedConfigs.length === 0" class="empty-hint">
          当前队列为空：请点击上方任一参数扫描按钮一键注入，或在「01 // 逐核干扰注入」页点击「+ 加入批跑队列」。
        </div>
        <div v-else class="queue-list">
          <div v-for="(cfg, idx) in queuedConfigs" :key="cfg.id || idx" class="q-item-wrap">
            <div class="q-item">
              <span class="q-idx">#{{ idx + 1 }}</span>
              <span class="q-tag">{{ cfg.source_tag || 'MANUAL' }}</span>
              <div class="q-body">
                <input v-model="cfg.label" class="q-label-input" title="可直接编辑该组配置名称" />
                <div class="q-sum">{{ cfg.summary || summarizeInterferers(cfg.interferers) }}</div>
              </div>
              <button
                type="button"
                class="btn-xs"
                :class="{ active: expandedQueueIdx === idx }"
                @click="toggleQueueDiagram(idx, cfg.interferers)"
              >
                {{ expandedQueueIdx === idx ? '收起' : '图解' }}
              </button>
              <button
                type="button"
                class="btn-xs"
                title="载入 Tab 01 单组逐核编排台检视或精测"
                @click="emit('apply-config', { interferers: cfg.interferers, label: cfg.label })"
              >
                单测→
              </button>
              <button type="button" class="btn-rm-q" title="移出队列" @click="removeQueueItem(idx)">✕</button>
            </div>

            <div v-if="expandedQueueIdx === idx" class="q-vis-drawer">
              <div class="qvd-tabs">
                <span>检视各核干扰机理：</span>
                <button
                  v-for="ic in cfg.interferers"
                  :key="ic.core_id"
                  type="button"
                  :class="{ active: expandedQueueCoreId === ic.core_id }"
                  @click="expandedQueueCoreId = ic.core_id"
                >
                  CPU {{ ic.core_id }} ({{ ic.enabled ? ic.primitive : 'IDLE' }})
                </button>
              </div>
              <template v-for="ic in cfg.interferers" :key="'qv-' + ic.core_id">
                <template v-if="ic.core_id === expandedQueueCoreId">
                  <InterferenceCodeVisualizer
                    v-if="ic.enabled"
                    :primitive="ic.primitive"
                    :core-label="`队列 #${idx + 1} · CPU ${ic.core_id}`"
                    :working-set-kb="ic.working_set_kb"
                    :llc-kb="llcKb"
                    :stride-bytes="ic.stride_bytes"
                    :access-mode="ic.access_mode"
                    :duty-pct="ic.duty_pct || 100"
                    :custom-c-code="ic.custom_c_code || ''"
                  />
                  <div v-else class="idle-core-msg">CPU {{ ic.core_id }} 在该组配置中保持静默 (IDLE)。</div>
                </template>
              </template>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- STEP 03: 批跑调度与一键下发执行控制条 -->
    <div class="dispatch-bar card">
      <div class="db-fields">
        <div class="dbf grow">
          <label>STEP 03 // 批次实验标识：</label>
          <input v-model="batchName" placeholder="如: RPi4_Orthogonal_Matrix_Run" />
        </div>
        <div class="dbf">
          <label>每组配对轮次 R：</label>
          <select v-model.number="roundsPerPair">
            <option :value="4">4 轮 (快速摸底)</option>
            <option :value="6">6 轮 (去极值标准)</option>
            <option :value="8">8 轮 (论文稳健级)</option>
            <option :value="12">12 轮 (高精度分位)</option>
          </select>
        </div>
        <div class="dbf">
          <label>组间冷却间隔：</label>
          <select v-model.number="cooldownMs">
            <option :value="0">0 ms (连续压测)</option>
            <option :value="200">200 ms (推荐控温)</option>
            <option :value="500">500 ms (稳态散热)</option>
            <option :value="1000">1000 ms (严格热隔离)</option>
          </select>
        </div>
        <label class="chk-stop">
          <input type="checkbox" v-model="stopOnError" />
          单项异常立即中止
        </label>
      </div>

      <div class="db-right">
        <button
          type="button"
          class="btn-dispatch"
          :disabled="starting || !boardId || totalPairsPlanned === 0"
          @click="handleStartBatch"
        >
          {{
            starting
              ? '正在下发编译批量引擎...'
              : `下发开发板启动批量批跑 (${totalTargetCount}×${totalConfigCount} = ${totalPairsPlanned} 组)`
          }}
        </button>
      </div>
    </div>

    <!-- STEP 04: 批跑实时进度、M×N 二维矩阵与全量 HWM 明细表 -->
    <div v-if="batchJobs.length > 0 || activeBatchJob" class="results-zone">
      <!-- 历史批次切换栏 -->
      <div class="history-strip card" v-if="batchJobs.length > 0">
        <span class="hs-label">历史批跑批次记录：</span>
        <div class="hs-items">
          <button
            v-for="bj in batchJobs"
            :key="bj.id"
            type="button"
            class="hs-btn"
            :class="{ active: activeBatchJob?.id === bj.id }"
            @click="selectHistoryBatch(bj)"
          >
            <span class="st-dot" :class="bj.status"></span>
            <span>{{ bj.name }}</span>
            <small>({{ bj.result?.completed_pairs || 0 }}/{{ bj.result?.total_pairs || 0 }})</small>
            <i class="rm-x" title="删除该批次" @click.stop="removeBatchJob(bj)">✕</i>
          </button>
        </div>
      </div>

      <template v-if="activeBatchJob">
        <!-- 实时进度条 -->
        <div class="prog-card card" v-if="activeBatchJob.status === 'running'">
          <div class="pc-top">
            <div>
              <strong>[RUNNING] {{ activeBatchJob.result?.phase || '正在板端执行批量配对测量...' }}</strong>
              <span class="pc-meta">
                已完成配对 {{ activeBatchJob.result?.completed_pairs || 0 }} / {{ activeBatchJob.result?.total_pairs || 0 }}
                · 配置进度 {{ activeBatchJob.result?.completed_configs || 0 }} / {{ activeBatchJob.result?.total_configs || 0 }}
              </span>
            </div>
            <button type="button" class="btn-abort" :disabled="stopping" @click="handleStopBatch">
              {{ stopping ? '正在中止...' : '中止批量批跑 (保留已测数据)' }}
            </button>
          </div>
          <div class="pbar">
            <div
              class="pbar-fill"
              :style="{
                width: `${Math.min(
                  100,
                  Math.round(
                    ((activeBatchJob.result?.completed_pairs || 0) /
                      Math.max(1, activeBatchJob.result?.total_pairs || 1)) *
                      100,
                  ),
                )}%`,
              }"
            ></div>
          </div>
        </div>

        <!-- 失败或手动中止提示 -->
        <div v-if="activeBatchJob.status === 'failed'" class="fail-card card">
          <h4>[BATCH-FAILED] 批量批跑未完成（单次快速失败，未循环重试）：</h4>
          <pre>{{ activeBatchJob.error_reason || activeBatchJob.log }}</pre>
        </div>
        <div v-else-if="activeBatchJob.status === 'stopped'" class="warn-card card">
          <strong>[BATCH-STOPPED]</strong> {{ activeBatchJob.error_reason || '批量任务已手动中止，以下为已完成单元格实测数据。' }}
        </div>

        <!-- 暗色仪器级批次遥测与时限预算 (D_max / HWM Slack) 主控读数带 -->
        <div class="batch-telemetry-bar" v-if="(activeBatchJob.result?.completed_pairs || 0) > 0">
          <div class="bt-cell">
            <span class="bt-lbl">BATCH PROGRESS // 完成配对</span>
            <strong class="bt-val">{{ activeBatchJob.result.completed_pairs }} <small>/ {{ activeBatchJob.result.total_pairs }} 组</small></strong>
            <span class="bt-sub">{{ matrixProgs.length }} 款程序 × {{ matrixConfigs.length }} 组干扰 (R={{ activeBatchJob.rounds_per_pair }})</span>
          </div>
          <div class="bt-cell">
            <span class="bt-lbl">PEAK TRIMMED IF // 峰值去极值减速</span>
            <strong class="bt-val">{{ activeBatchJob.result.peak_if?.toFixed(2) || '1.00' }}×</strong>
            <span class="bt-sub">{{ activeBatchJob.result.peak_pair_label || '—' }}</span>
          </div>
          <div class="bt-cell hwm">
            <span class="bt-lbl">PEAK HWM BOUND // 观测高水位极值</span>
            <strong class="bt-val">{{ activeBatchJob.result.peak_hwm_if?.toFixed(2) || '1.00' }}×</strong>
            <span class="bt-sub">全批次单轮最坏上界 IF<sub>max</sub></span>
          </div>
          <div class="bt-cell">
            <span class="bt-lbl">TIMING BUDGET D<sub>max</sub> // 时限阈值设定 ({{ batchBudgetMult.toFixed(2) }}× T<sub>solo</sub>)</span>
            <div class="bt-slider">
              <input type="range" min="1.40" max="3.60" step="0.05" v-model.number="batchBudgetMult" />
              <strong>{{ batchBudgetMult.toFixed(2) }}×</strong>
            </div>
            <span class="bt-sub">动态核验全矩阵 HWM 时限余量</span>
          </div>
          <div class="bt-cell" :class="batchBudgetStats.fail === 0 ? 'pass' : 'fail'">
            <span class="bt-lbl">BUDGET VERDICT // 时限达标统计</span>
            <strong class="bt-val">
              {{ batchBudgetStats.pass }}/{{ batchBudgetStats.total }} <small>PASS</small>
            </strong>
            <span class="bt-sub">
              {{ batchBudgetStats.fail === 0 ? '[ALL PASS · 全部满足时限上界]' : `[OVERRUN · ${batchBudgetStats.fail} 组超出预算阈值]` }}
            </span>
          </div>
          <div class="bt-cell">
            <span class="bt-lbl">THERMAL ENVELOPE // 峰值温度</span>
            <strong class="bt-val">{{ activeBatchJob.result.max_temp_c ? `${activeBatchJob.result.max_temp_c}°C` : 'N/A' }}</strong>
            <span class="bt-sub">{{ (activeBatchJob.result.max_temp_c || 0) < 65 ? 'SAFE < 65°C 无热降频' : '接近温控阈值' }}</span>
          </div>
        </div>

        <!-- M × N 二维争用结果矩阵 -->
        <div class="card" v-if="matrixProgs.length > 0 && matrixConfigs.length > 0">
          <div class="mat-head">
            <div>
              <h3>STEP 04-A // 受测程序 × 干扰配置 二维实测响应矩阵（{{ matrixProgs.length }} × {{ matrixConfigs.length }}）</h3>
              <p>底部汇总行给出每组干扰负载在全体受测程序上的几何平均减速比（GeoMean IF）与最高观测水位（Max HWM）。</p>
            </div>
            <div class="metric-tabs">
              <span>单元格指标：</span>
              <button type="button" :class="{ active: matrixMetric === 'if_trim' }" @click="matrixMetric = 'if_trim'">
                去极值 IF (×)
              </button>
              <button type="button" :class="{ active: matrixMetric === 'hwm' }" @click="matrixMetric = 'hwm'">
                高水位 HWM (ms/×)
              </button>
              <button type="button" :class="{ active: matrixMetric === 'p95' }" @click="matrixMetric = 'p95'">
                P95 分位 (ms)
              </button>
              <button type="button" :class="{ active: matrixMetric === 'net_delay' }" @click="matrixMetric = 'net_delay'">
                净争用 ΔT (+ms)
              </button>
            </div>
          </div>

          <div class="matrix-scroll">
            <table class="matrix-tbl">
              <thead>
                <tr>
                  <th class="sticky-col">受测程序 \ 干扰配置</th>
                  <th class="num">T<sub>solo</sub></th>
                  <th v-for="(cm, ci) in matrixConfigs" :key="ci" :title="`${cm.label}\n${cm.summary}`">
                    <div class="th-cfg">#{{ ci + 1 }} [{{ cm.source_tag }}]</div>
                    <div class="th-sub">{{ cm.label.slice(0, 18) }}</div>
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="(pm, pi) in matrixProgs"
                  :key="pm.key"
                  :class="{ 'row-focused': focusedProgIdx === pi }"
                  @click="focusedProgIdx = pi"
                >
                  <td class="sticky-col prog-cell" title="点击切换下方跨配置箱线与 HWM 包络视图">
                    <strong>{{ pm.name }}</strong>
                    <small>{{ pm.working_set_kb }}KiB</small>
                  </td>
                  <td class="num solo-col">{{ pm.solo_ms ? `${pm.solo_ms.toFixed(2)}ms` : '—' }}</td>
                  <td
                    v-for="(_, ci) in matrixConfigs"
                    :key="ci"
                    class="num mat-cell"
                    :style="matrixCellStyle(activeBatchJob.result?.matrix?.[pi]?.[ci])"
                    :title="
                      activeBatchJob.result?.matrix?.[pi]?.[ci]
                        ? `${pm.name} × #${ci + 1} ${matrixConfigs[ci].label}\nSolo: ${activeBatchJob.result.matrix[pi][ci]?.solo_ms}ms | Mean: ${activeBatchJob.result.matrix[pi][ci]?.mean_ms}ms | P95: ${activeBatchJob.result.matrix[pi][ci]?.p95_ms}ms | HWM: ${activeBatchJob.result.matrix[pi][ci]?.hwm_ms}ms (${activeBatchJob.result.matrix[pi][ci]?.hwm_if}×) | ΔT: +${activeBatchJob.result.matrix[pi][ci]?.net_delay_ms}ms (+${activeBatchJob.result.matrix[pi][ci]?.net_pct}%)`
                        : '待测量...'
                    "
                  >
                    {{ formatMatrixCell(activeBatchJob.result?.matrix?.[pi]?.[ci]) }}
                  </td>
                </tr>
              </tbody>
              <tfoot>
                <tr class="sum-row">
                  <td class="sticky-col"><strong>跨程序几何均值 GeoMean IF / Max HWM</strong></td>
                  <td class="num">—</td>
                  <td v-for="(_, ci) in matrixConfigs" :key="'sum-' + ci" class="num">
                    <template v-if="summaryByCfgIdx.get(ci)">
                      <strong>{{ summaryByCfgIdx.get(ci)?.geo_if.toFixed(2) }}×</strong>
                      <small class="hwm-sub">HWM {{ summaryByCfgIdx.get(ci)?.max_hwm_if.toFixed(2) }}×</small>
                    </template>
                    <span v-else>—</span>
                  </td>
                </tr>
              </tfoot>
            </table>
          </div>
        </div>

        <!-- STEP 04-A2: 选中受测程序的跨干扰配置箱线分布 (Boxplot) 与 ◆ HWM 时限包络横评视图 -->
        <div class="card" v-if="batchBoxplotSvg">
          <div class="mat-head">
            <div>
              <h3>STEP 04-A2 // 受测程序跨干扰配置执行时间箱线剖面（Min / Q1–P50–Q3 / P95）与 ◆ HWM 时限余量图</h3>
              <p>点击上方矩阵任意行或使用右侧下拉框切换受测程序，对比不同后台干扰通道下的分布偏移与高水位时限余量。</p>
            </div>
            <div class="metric-tabs">
              <span>检视受测程序：</span>
              <select v-model.number="focusedProgIdx" class="prog-focus-sel">
                <option v-for="(pm, pi) in matrixProgs" :key="pm.key" :value="pi">
                  {{ pm.name }} (T_solo = {{ pm.solo_ms?.toFixed(2) || '—' }} ms)
                </option>
              </select>
            </div>
          </div>

          <svg :viewBox="`0 0 ${batchBoxplotSvg.W} ${batchBoxplotSvg.H}`" class="batch-bp-svg">
            <rect
              :x="batchBoxplotSvg.padL"
              :y="batchBoxplotSvg.padT"
              :width="batchBoxplotSvg.W - batchBoxplotSvg.padL - batchBoxplotSvg.padR"
              :height="batchBoxplotSvg.H - batchBoxplotSvg.padT - batchBoxplotSvg.padB"
              fill="#fbfdff"
              stroke="#cbd5e1"
            />
            <g v-for="(xt, xi) in batchBoxplotSvg.xTicks" :key="xi">
              <line
                :x1="xt.x"
                :y1="batchBoxplotSvg.padT"
                :x2="xt.x"
                :y2="batchBoxplotSvg.H - batchBoxplotSvg.padB"
                stroke="#e2e8f0"
              />
              <text
                :x="xt.x"
                :y="batchBoxplotSvg.H - 8"
                text-anchor="middle"
                font-size="10"
                fill="#334155"
                font-family="Consolas, monospace"
              >
                {{ xt.label }}
              </text>
            </g>

            <text
              :x="batchBoxplotSvg.W - batchBoxplotSvg.padR + 8"
              :y="batchBoxplotSvg.padT - 8"
              font-size="9.5"
              fill="#475569"
              font-weight="700"
              font-family="Consolas, monospace"
            >
              HWM (IF_max) | 余量
            </text>

            <!-- 时限预算阈值 D_max 标线 -->
            <line
              :x1="batchBoxplotSvg.budgetX"
              :y1="batchBoxplotSvg.padT - 4"
              :x2="batchBoxplotSvg.budgetX"
              :y2="batchBoxplotSvg.H - batchBoxplotSvg.padB"
              stroke="#1e3a8a"
              stroke-width="1.8"
              stroke-dasharray="5 3"
            />
            <text
              :x="batchBoxplotSvg.budgetX"
              :y="batchBoxplotSvg.padT - 8"
              text-anchor="middle"
              font-size="9.5"
              fill="#1e3a8a"
              font-weight="700"
              font-family="Consolas, monospace"
            >
              D_max={{ batchBoxplotSvg.budgetMs.toFixed(2) }}ms ({{ batchBudgetMult.toFixed(2) }}×)
            </text>

            <g v-for="(it, idx) in batchBoxplotSvg.items" :key="it.id">
              <line
                v-if="idx > 0"
                x1="8"
                :y1="it.cy - batchBoxplotSvg.rowH / 2"
                :x2="batchBoxplotSvg.W - 8"
                :y2="it.cy - batchBoxplotSvg.rowH / 2"
                stroke="#f1f5f9"
              />
              <text
                :x="batchBoxplotSvg.padL - 8"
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
              <line :x1="it.xMin" :y1="it.cy - 4" :x2="it.xMin" :y2="it.cy + 4" stroke="#475569" stroke-width="1.3" />
              <line :x1="it.xP95" :y1="it.cy - 4" :x2="it.xP95" :y2="it.cy + 4" stroke="#475569" stroke-width="1.3" />

              <!-- Q1..Q3 箱体 -->
              <rect
                :x="it.xQ1"
                :y="it.cy - 6"
                :width="Math.max(3, it.xQ3 - it.xQ1)"
                height="12"
                :fill="it.isSolo ? '#ccfbf1' : it.overrun ? '#fee2e2' : '#dbeafe'"
                :stroke="it.isSolo ? '#0f766e' : it.overrun ? '#b91c1c' : '#1e40af'"
                stroke-width="1.2"
              />
              <line :x1="it.xMed" :y1="it.cy - 6" :x2="it.xMed" :y2="it.cy + 6" stroke="#0f172a" stroke-width="2" />

              <!-- P95 -> ◆ HWM 极值标记 -->
              <line :x1="it.xP95" :y1="it.cy" :x2="it.xHwm" :y2="it.cy" stroke="#991b1b" stroke-width="1.1" stroke-dasharray="2 2" />
              <polygon
                :points="`${it.xHwm},${it.cy - 4.8} ${it.xHwm + 4.8},${it.cy} ${it.xHwm},${it.cy + 4.8} ${it.xHwm - 4.8},${it.cy}`"
                :fill="it.overrun ? '#dc2626' : '#991b1b'"
              />

              <text
                :x="batchBoxplotSvg.W - batchBoxplotSvg.padR + 8"
                :y="it.cy + 3.5"
                font-size="9.5"
                :fill="it.overrun ? '#b91b1b' : '#1e293b'"
                font-weight="700"
                font-family="Consolas, monospace"
              >
                {{ it.hwmIf.toFixed(2) }}× | {{ it.slack >= 0 ? `+${it.slack.toFixed(1)}` : it.slack.toFixed(1) }}ms
              </text>
            </g>
          </svg>
        </div>

        <!-- STEP 04-A3: 批次实测数据多类型科研图表展示画廊 (9 种图表布局 + SVG/PNG 导出) -->
        <MultiChartGallery
          v-if="batchLedgerRows.length > 0"
          :rows="batchLedgerRows"
          title="STEP 04-A3 // 批次实验多类型科研图表展示台（四宫格总览 / 簇状柱图 / 梯度折线 / 箱线 / 热力 / 雷达 / ECDF / 帕累托）"
        />

        <!-- 扁平化全量 M×N 计时与观测高水位 HWM 明细表 + 分组聚合/排序/切片 + CSV/JSON 导出 -->
        <div class="card" v-if="(activeBatchJob.result?.flat_rows?.length || 0) > 0">
          <div class="mat-head">
            <div>
              <h3>STEP 04-B // 全批次数据查看、分组透视与异常切片明细（共 {{ activeBatchJob.result.flat_rows?.length }} 组）</h3>
            </div>
            <div class="export-bar">
              <input v-model="tableFilter" placeholder="按程序名 / 配置名过滤..." class="filter-inp" />
              <button type="button" class="btn-xs" @click="showRawLog = !showRawLog">
                {{ showRawLog ? '收起原始日志' : '板端运行日志' }}
              </button>
              <button type="button" class="btn-xs" @click="exportBatchResultJson">导出 JSON</button>
              <button type="button" class="btn-xs" @click="exportBatchCsv">
                导出 M×N CSV
              </button>
              <button type="button" class="btn-xs primary" @click="emit('open-workbook')">
                在数据整理总库中深挖/归组 →
              </button>
            </div>
          </div>

          <!-- 视图分组模式与异常值快速切片工具栏 -->
          <div class="batch-data-org-bar">
            <div class="bdo-group">
              <span>展示维度：</span>
              <button type="button" class="btn-xs" :class="{ active: flatViewMode === 'DETAIL' }" @click="flatViewMode = 'DETAIL'">
                逐配对明细 ({{ filteredFlatRows.length }})
              </button>
              <button type="button" class="btn-xs" :class="{ active: flatViewMode === 'BY_PROG' }" @click="flatViewMode = 'BY_PROG'">
                按受测程序分组汇总 ({{ matrixProgs.length }})
              </button>
              <button type="button" class="btn-xs" :class="{ active: flatViewMode === 'BY_CFG' }" @click="flatViewMode = 'BY_CFG'">
                按干扰配置分组汇总 ({{ matrixConfigs.length }})
              </button>
            </div>
            <div class="bdo-group" v-if="flatViewMode === 'DETAIL'">
              <span>快速切片：</span>
              <button type="button" class="btn-xs" :class="{ active: flatQuickSlice === 'ALL' }" @click="flatQuickSlice = 'ALL'">
                全部
              </button>
              <button type="button" class="btn-xs" :class="{ active: flatQuickSlice === 'TOP10_HWM' }" @click="flatQuickSlice = 'TOP10_HWM'">
                Top-10 最高 HWM
              </button>
              <button type="button" class="btn-xs" :class="{ active: flatQuickSlice === 'OVERRUN' }" @click="flatQuickSlice = 'OVERRUN'">
                仅超预算项 (&gt;{{ batchBudgetMult.toFixed(2) }}×)
              </button>
              <button type="button" class="btn-xs" :class="{ active: flatQuickSlice === 'MASKED' }" @click="flatQuickSlice = 'MASKED'">
                仅掩蔽项 (&lt;3%)
              </button>
            </div>
          </div>

          <pre v-if="showRawLog" class="raw-log">{{ activeBatchJob.log || '(暂无日志)' }}</pre>

          <!-- 分组聚合视图 -->
          <div v-if="flatViewMode !== 'DETAIL'" class="flat-table-wrap">
            <table class="flat-tbl">
              <thead>
                <tr>
                  <th>{{ flatViewMode === 'BY_PROG' ? '受测程序名称' : '干扰配置方案' }}</th>
                  <th class="num">配对样本数</th>
                  <th class="num">几何平均 GeoMean IF</th>
                  <th class="num">平均 P95 IF</th>
                  <th class="num">最坏高水位 Max HWM</th>
                  <th class="num">平均净延迟增幅 ΔT%</th>
                  <th class="num">时限预算达标 (≤{{ batchBudgetMult.toFixed(2) }}×)</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="gr in groupedBatchSummary" :key="gr.key">
                  <td><strong>{{ gr.key }}</strong></td>
                  <td class="num">{{ gr.count }}</td>
                  <td class="num"><strong>{{ gr.geoIf.toFixed(3) }}×</strong></td>
                  <td class="num">{{ gr.meanP95If.toFixed(3) }}×</td>
                  <td class="num hwm-td">{{ gr.maxHwmIf.toFixed(3) }}×</td>
                  <td class="num delta-td">+{{ gr.meanNetPct.toFixed(1) }}%</td>
                  <td class="num">
                    <span class="sig-badge" :class="{ pass: gr.passCnt === gr.count }">
                      {{ gr.passCnt }} / {{ gr.count }} PASS
                    </span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <!-- 逐配对可点击列头排序明细表 -->
          <div v-else class="flat-table-wrap">
            <table class="flat-tbl">
              <thead>
                <tr>
                  <th class="th-sort" @click="toggleFlatSort('pair_seq')">
                    # {{ flatSortBy === 'pair_seq' ? (flatSortDir === 'asc' ? '▲' : '▼') : '' }}
                  </th>
                  <th>受测程序 (CPU 0)</th>
                  <th>干扰配置方案 (CPU 1..{{ bgCoreCount }})</th>
                  <th class="th-sort num" @click="toggleFlatSort('solo_ms')">
                    T<sub>solo</sub> {{ flatSortBy === 'solo_ms' ? (flatSortDir === 'asc' ? '▲' : '▼') : '' }}
                  </th>
                  <th class="num">O<sub>sched</sub></th>
                  <th class="th-sort num" @click="toggleFlatSort('mean_ms')">
                    Mean (ms) {{ flatSortBy === 'mean_ms' ? (flatSortDir === 'asc' ? '▲' : '▼') : '' }}
                  </th>
                  <th class="th-sort num" @click="toggleFlatSort('p50_ms')">
                    P50 (ms) {{ flatSortBy === 'p50_ms' ? (flatSortDir === 'asc' ? '▲' : '▼') : '' }}
                  </th>
                  <th class="th-sort num" @click="toggleFlatSort('p95_ms')">
                    P95 (ms) {{ flatSortBy === 'p95_ms' ? (flatSortDir === 'asc' ? '▲' : '▼') : '' }}
                  </th>
                  <th class="th-sort num" @click="toggleFlatSort('hwm_if')">
                    HWM 上界 (ms / IF<sub>max</sub>) {{ flatSortBy === 'hwm_if' ? (flatSortDir === 'asc' ? '▲' : '▼') : '' }}
                  </th>
                  <th class="th-sort num" @click="toggleFlatSort('net_pct')">
                    净争用 ΔT {{ flatSortBy === 'net_pct' ? (flatSortDir === 'asc' ? '▲' : '▼') : '' }}
                  </th>
                  <th class="th-sort num" @click="toggleFlatSort('if_trim')">
                    去极值 IF {{ flatSortBy === 'if_trim' ? (flatSortDir === 'asc' ? '▲' : '▼') : '' }}
                  </th>
                  <th class="th-sort num" @click="toggleFlatSort('cv_pct')">
                    CV% {{ flatSortBy === 'cv_pct' ? (flatSortDir === 'asc' ? '▲' : '▼') : '' }}
                  </th>
                  <th>温度</th>
                  <th>判定</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="r in filteredFlatRows" :key="r.pair_seq">
                  <td class="num">{{ r.pair_seq }}</td>
                  <td><strong>{{ r.prog_name }}</strong></td>
                  <td>
                    <span class="tag-sm">{{ r.cfg_tag }}</span>
                    {{ r.cfg_label }}
                  </td>
                  <td class="num">{{ r.solo_ms.toFixed(3) }}</td>
                  <td class="num">{{ r.overhead_ms.toFixed(3) }}</td>
                  <td class="num">{{ r.mean_ms.toFixed(3) }}</td>
                  <td class="num">{{ r.p50_ms.toFixed(3) }}</td>
                  <td class="num">{{ r.p95_ms.toFixed(3) }}</td>
                  <td class="num hwm-td">{{ r.hwm_ms.toFixed(3) }} ({{ r.hwm_if.toFixed(2) }}×)</td>
                  <td class="num delta-td">+{{ r.net_delay_ms.toFixed(3) }} (+{{ r.net_pct.toFixed(1) }}%)</td>
                  <td class="num"><strong>{{ r.if_trim.toFixed(3) }}×</strong></td>
                  <td class="num">{{ r.cv_pct.toFixed(2) }}%</td>
                  <td class="num">{{ r.temp_c ? `${r.temp_c}°C` : '—' }}</td>
                  <td>
                    <span class="sig-badge" :class="{ pass: r.significant_3pct }">
                      {{ r.significant_3pct ? 'SIG≥3%' : 'MASKED' }}
                    </span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </template>
    </div>

    <!-- 开发板目录自动扫描导入弹窗 -->
    <div v-if="showScanModal" class="modal-mask" @click.self="showScanModal = false">
      <div class="modal-box">
        <div class="mb-head">
          <h3>扫描受测开发板目录批量导入 C 源码或可执行基准</h3>
          <button type="button" @click="showScanModal = false">✕</button>
        </div>
        <div class="scan-row">
          <input v-model="scanDir" placeholder="输入板端路径，如 ~ 或 /home/pxy/benchmarks" />
          <button type="button" class="btn-xs primary" :disabled="scanning || !boardId" @click="handleScanBoardDir">
            {{ scanning ? '正在扫描...' : '扫描目录' }}
          </button>
        </div>
        <div v-if="scanErr" class="err-banner">{{ scanErr }}</div>
        <div v-if="scanItems.length > 0" class="scan-list">
          <div v-for="it in scanItems" :key="it.path" class="scan-item">
            <div>
              <strong>{{ it.name }}</strong>
              <code>{{ it.path }}</code>
            </div>
            <button type="button" class="btn-xs primary" @click="importScannedItem(it)">导入并勾选</button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.batch-panel { display: flex; flex-direction: column; gap: 12px; }
.card { background: #ffffff; border: 1px solid #cfd7e3; border-radius: 4px; padding: 14px 16px; box-shadow: none; }

.batch-overview-bar { border-top: 3px solid #1e3a5f; display: flex; justify-content: space-between; align-items: center; gap: 14px; flex-wrap: wrap; background: #f8fafc; }
.bob-eyebrow { font-family: 'Consolas', monospace; font-size: 10.5px; font-weight: 700; color: #475569; letter-spacing: 0.6px; margin-bottom: 3px; }
.bob-formula { font-size: 13.5px; color: #0f172a; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.bob-formula strong { font-size: 15px; color: #1e3a5f; font-variant-numeric: tabular-nums; }
.bob-formula .mul { margin: 0 6px; color: #64748b; font-weight: 700; }
.rounds-note { font-size: 12px; color: #475569; margin-left: 6px; }
.bob-actions { display: flex; gap: 6px; flex-wrap: wrap; }

.btn-inst { background: #ffffff; border: 1px solid #94a3b8; color: #1e293b; padding: 6px 11px; border-radius: 3px; font-size: 12px; font-weight: 600; cursor: pointer; }
.btn-inst:hover { background: #f1f5f9; border-color: #1e3a5f; }
.btn-inst.accent { background: #1e3a5f; border-color: #1e3a5f; color: #ffffff; }
.btn-inst.accent:hover { background: #152a45; }

.err-banner { background: #fef2f2; border: 1px solid #fca5a5; color: #991b1b; padding: 8px 12px; border-radius: 3px; font-size: 12.5px; display: flex; justify-content: space-between; align-items: center; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.err-banner button, .ok-banner button { background: none; border: none; cursor: pointer; font-size: 14px; color: inherit; }
.ok-banner { background: #f0fdf4; border: 1px solid #86efac; color: #166534; padding: 8px 12px; border-radius: 3px; font-size: 12.5px; display: flex; justify-content: space-between; align-items: center; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }

.builder-grid { display: grid; grid-template-columns: 1fr 1.18fr; gap: 12px; align-items: start; }
@media (max-width: 1180px) { .builder-grid { grid-template-columns: 1fr; } }

.col-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; padding-bottom: 8px; border-bottom: 1px solid #e2e8f0; }
.col-head h3 { font-size: 13.5px; color: #0f172a; font-weight: 700; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; margin-bottom: 2px; }
.col-head p { font-size: 11.5px; color: #64748b; }
.col-head code { background: #f1f5f9; border: 1px solid #cbd5e1; padding: 0 4px; border-radius: 2px; font-family: 'Consolas', monospace; color: #0f172a; }
.mini-btns { display: flex; gap: 5px; flex-wrap: wrap; }

.btn-xs { background: #f8fafc; border: 1px solid #cbd5e1; color: #1e293b; padding: 3px 8px; border-radius: 3px; font-size: 11.5px; font-weight: 600; cursor: pointer; white-space: nowrap; }
.btn-xs:hover:not(:disabled) { border-color: #64748b; background: #eef2f6; }
.btn-xs.primary, .btn-xs.active { background: #1e3a5f; border-color: #1e3a5f; color: #ffffff; }
.btn-xs.danger { color: #991b1b; border-color: #fca5a5; background: #fff5f5; }
.btn-xs:disabled { opacity: 0.5; cursor: not-allowed; }

.cat-strip { display: flex; gap: 5px; flex-wrap: wrap; margin-bottom: 8px; }
.cat-strip button { background: #f8fafc; border: 1px solid #cbd5e1; color: #475569; padding: 2px 8px; border-radius: 2px; font-size: 11.5px; font-weight: 600; cursor: pointer; }
.cat-strip button.active { background: #162231; border-color: #162231; color: #ffffff; }

.prog-checklist { max-height: 310px; overflow-y: auto; border: 1px solid #e2e8f0; border-radius: 3px; divide-y: 1px solid #f1f5f9; }
.pchk-row { display: flex; align-items: center; gap: 8px; padding: 6px 9px; border-bottom: 1px solid #f1f5f9; cursor: pointer; transition: background 0.1s; }
.pchk-row:hover { background: #f8fafc; }
.pchk-row.checked { background: #f0f7ff; }
.pchk-main { flex: 1; min-width: 0; }
.pchk-title { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; font-size: 12.5px; color: #0f172a; }
.pchk-sens { font-size: 11px; color: #64748b; margin-top: 1px; }
.chip { background: #e2e8f0; color: #334155; padding: 0 5px; border-radius: 2px; font-size: 10.5px; font-weight: 600; }
.chip.mono { font-family: 'Consolas', monospace; background: #f1f5f9; border: 1px solid #cbd5e1; }

.inline-vis-box { margin-top: 8px; }

.adhoc-box { margin-top: 10px; padding-top: 9px; border-top: 1px dashed #cbd5e1; }
.adhoc-title { font-size: 11.5px; font-weight: 700; color: #334155; margin-bottom: 6px; }
.adhoc-title code { font-family: 'Consolas', monospace; background: #f1f5f9; padding: 1px 4px; border-radius: 2px; }
.adhoc-form { display: flex; gap: 5px; flex-wrap: wrap; }
.adhoc-form input { border: 1px solid #cbd5e1; border-radius: 3px; padding: 4px 7px; font-size: 12px; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.adhoc-form .w-name { width: 130px; }
.adhoc-form .w-cmd { flex: 1; min-width: 180px; }
.adhoc-form .w-ws { width: 74px; }
.adhoc-list { margin-top: 6px; display: flex; flex-direction: column; gap: 4px; }
.adhoc-pill { display: flex; align-items: center; gap: 8px; background: #f8fafc; border: 1px solid #cbd5e1; padding: 4px 8px; border-radius: 3px; font-size: 11.5px; }
.adhoc-pill code { flex: 1; font-family: 'Consolas', monospace; color: #1e3a8a; }
.adhoc-pill button { background: none; border: none; color: #991b1b; cursor: pointer; font-weight: 700; }

.sweep-box { background: #f8fafc; border: 1px solid #d5dbe3; border-radius: 3px; padding: 9px 10px; margin-bottom: 10px; display: flex; flex-direction: column; gap: 8px; }
.sweep-params { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; font-size: 11.5px; font-weight: 600; color: #334155; }
.sweep-params select { margin-left: 4px; padding: 3px 7px; border: 1px solid #cbd5e1; border-radius: 3px; font-size: 11.5px; background: #ffffff; color: #0f172a; }
.sweep-btns { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; }
@media (max-width: 720px) { .sweep-btns { grid-template-columns: repeat(2, 1fr); } }
.btn-sweep { background: #ffffff; border: 1px solid #94a3b8; border-left: 3px solid #1e3a5f; color: #0f172a; padding: 5px 8px; border-radius: 3px; font-size: 11.5px; font-weight: 700; cursor: pointer; text-align: left; transition: all 0.12s; }
.btn-sweep:hover:not(:disabled) { background: #1e3a5f; color: #ffffff; border-color: #1e3a5f; }

.autotune-import-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding-top: 6px; border-top: 1px solid #e2e8f0; font-size: 11.5px; color: #334155; font-weight: 600; }
.autotune-import-row select { flex: 1; min-width: 180px; padding: 3px 7px; border: 1px solid #cbd5e1; border-radius: 3px; font-size: 11.5px; background: #fff; }

.empty-hint { padding: 18px 12px; text-align: center; font-size: 12px; color: #64748b; background: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 3px; }

.queue-list { max-height: 295px; overflow-y: auto; border: 1px solid #e2e8f0; border-radius: 3px; }
.q-item-wrap { border-bottom: 1px solid #e2e8f0; }
.q-item-wrap:last-child { border-bottom: none; }
.q-item { display: flex; align-items: center; gap: 6px; padding: 5px 8px; background: #ffffff; }
.q-item:hover { background: #f8fafc; }
.q-idx { font-family: 'Consolas', monospace; font-size: 11.5px; font-weight: 700; color: #475569; min-width: 24px; }
.q-tag { font-family: 'Consolas', monospace; font-size: 10px; font-weight: 700; background: #e2e8f0; color: #1e293b; padding: 1px 5px; border-radius: 2px; white-space: nowrap; }
.q-body { flex: 1; min-width: 0; }
.q-label-input { width: 100%; border: 1px solid transparent; background: transparent; font-size: 12px; font-weight: 700; color: #0f172a; padding: 1px 4px; border-radius: 2px; }
.q-label-input:hover, .q-label-input:focus { border-color: #cbd5e1; background: #ffffff; outline: none; }
.q-sum { font-family: 'Consolas', monospace; font-size: 10.5px; color: #64748b; padding-left: 4px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.btn-rm-q { background: none; border: none; color: #94a3b8; cursor: pointer; font-size: 12.5px; padding: 2px 4px; }
.btn-rm-q:hover { color: #991b1b; }

.q-vis-drawer { background: #f8fafc; padding: 8px 10px; border-top: 1px solid #e2e8f0; }
.qvd-tabs { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-bottom: 6px; font-size: 11.5px; color: #475569; font-weight: 600; }
.qvd-tabs button { background: #ffffff; border: 1px solid #cbd5e1; padding: 2px 8px; border-radius: 2px; font-size: 11px; font-family: 'Consolas', monospace; cursor: pointer; }
.qvd-tabs button.active { background: #1e3a5f; border-color: #1e3a5f; color: #ffffff; }
.idle-core-msg { padding: 8px; font-size: 11.5px; color: #64748b; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }

.dispatch-bar { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; background: #f8fafc; border-left: 4px solid #1e3a5f; }
.db-fields { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; flex: 1; }
.dbf { display: flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 700; color: #1e293b; }
.dbf.grow { flex: 1; min-width: 240px; }
.dbf.grow input { flex: 1; }
.dbf input, .dbf select { padding: 5px 9px; border: 1px solid #cbd5e1; border-radius: 3px; font-size: 12px; background: #ffffff; color: #0f172a; }
.chk-stop { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; font-weight: 600; color: #334155; cursor: pointer; }
.btn-dispatch { background: #1e3a5f; border: 1px solid #1e3a5f; color: #ffffff; padding: 8px 18px; border-radius: 3px; font-size: 13px; font-weight: 700; cursor: pointer; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; white-space: nowrap; }
.btn-dispatch:hover:not(:disabled) { background: #0f172a; }
.btn-dispatch:disabled { background: #94a3b8; border-color: #94a3b8; cursor: not-allowed; }

.results-zone { display: flex; flex-direction: column; gap: 12px; }
.history-strip { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 8px 14px; background: #f8fafc; }
.hs-label { font-size: 12px; font-weight: 700; color: #334155; }
.hs-items { display: flex; gap: 6px; flex-wrap: wrap; }
.hs-btn { display: inline-flex; align-items: center; gap: 6px; background: #ffffff; border: 1px solid #cbd5e1; padding: 4px 9px; border-radius: 3px; font-size: 11.5px; color: #1e293b; cursor: pointer; font-weight: 600; }
.hs-btn.active { background: #162231; border-color: #162231; color: #ffffff; }
.hs-btn small { font-family: 'Consolas', monospace; opacity: 0.85; }
.hs-btn .rm-x { font-style: normal; margin-left: 3px; opacity: 0.65; }
.hs-btn .rm-x:hover { opacity: 1; color: #ef4444; }
.st-dot { width: 7px; height: 7px; border-radius: 50%; background: #94a3b8; }
.st-dot.running { background: #0284c7; }
.st-dot.completed { background: #16a34a; }
.st-dot.failed { background: #dc2626; }
.st-dot.stopped { background: #d97706; }

.prog-card { border-left: 4px solid #0284c7; }
.pc-top { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; font-size: 12.5px; color: #0f172a; }
.pc-meta { margin-left: 10px; font-family: 'Consolas', monospace; font-size: 12px; color: #475569; }
.btn-abort { background: #991b1b; color: #ffffff; border: none; padding: 5px 12px; border-radius: 3px; font-size: 12px; font-weight: 700; cursor: pointer; }
.pbar { height: 8px; background: #e2e8f0; border-radius: 2px; overflow: hidden; }
.pbar-fill { height: 100%; background: #1e3a5f; transition: width 0.25s; }

.fail-card { background: #fef2f2; border-color: #fca5a5; color: #991b1b; }
.fail-card h4 { font-size: 13px; margin-bottom: 6px; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.fail-card pre { white-space: pre-wrap; font-family: 'Consolas', monospace; font-size: 11.5px; }
.warn-card { background: #fffbeb; border-color: #fcd34d; color: #92400e; font-size: 12.5px; }

.batch-telemetry-bar {
  display: grid;
  grid-template-columns: repeat(6, 1fr);
  background: #121b26;
  border: 1px solid #263649;
  border-top: 3px solid #38bdf8;
  border-radius: 3px;
  color: #f1f5f9;
}
@media (max-width: 1180px) { .batch-telemetry-bar { grid-template-columns: repeat(3, 1fr); } }
@media (max-width: 680px) { .batch-telemetry-bar { grid-template-columns: 1fr; } }
.bt-cell { padding: 9px 11px; border-right: 1px solid #243346; display: flex; flex-direction: column; gap: 2px; justify-content: center; }
.bt-cell:last-child { border-right: none; }
.bt-lbl { font-family: 'Consolas', monospace; font-size: 9.8px; font-weight: 700; color: #8da2be; }
.bt-val { font-family: 'Consolas', monospace; font-size: 17px; font-weight: 700; color: #f8fafc; font-variant-numeric: tabular-nums; }
.bt-val small { font-size: 11px; color: #94a3b8; }
.bt-sub { font-size: 10.5px; color: #94a3b8; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.bt-cell.hwm .bt-val { color: #fca5a5; }
.bt-cell.pass { background: rgba(21, 128, 61, 0.22); }
.bt-cell.pass .bt-val { color: #86efac; }
.bt-cell.fail { background: rgba(185, 28, 28, 0.26); }
.bt-cell.fail .bt-val { color: #fecaca; }
.bt-slider { display: flex; align-items: center; gap: 6px; margin-top: 1px; }
.bt-slider input[type='range'] { flex: 1; accent-color: #38bdf8; cursor: pointer; height: 5px; }
.bt-slider strong { font-family: 'Consolas', monospace; font-size: 13px; color: #7dd3fc; }

.row-focused td.sticky-col { background: #eff6ff !important; border-left: 3px solid #1e3a8a; }
.matrix-tbl tbody tr { cursor: pointer; }
.prog-focus-sel { padding: 4px 8px; border: 1px solid #cbd5e1; border-radius: 3px; font-size: 12px; font-weight: 600; color: #0f172a; background: #ffffff; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.batch-bp-svg { width: 100%; height: auto; display: block; }

.mat-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; }
.mat-head h3 { font-size: 13.5px; color: #0f172a; font-weight: 700; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.mat-head p { font-size: 11.5px; color: #64748b; margin-top: 2px; }
.metric-tabs { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; font-size: 11.5px; font-weight: 700; color: #475569; }
.metric-tabs button { background: #f8fafc; border: 1px solid #cbd5e1; color: #334155; padding: 4px 9px; border-radius: 3px; font-size: 11.5px; font-weight: 600; cursor: pointer; }
.metric-tabs button.active { background: #1e3a5f; border-color: #1e3a5f; color: #ffffff; }

.matrix-scroll, .flat-table-wrap { overflow-x: auto; border: 1px solid #cfd7e3; border-radius: 3px; }
.matrix-tbl, .flat-tbl { width: 100%; border-collapse: collapse; font-size: 12px; font-variant-numeric: tabular-nums; }
.matrix-tbl th, .matrix-tbl td, .flat-tbl th, .flat-tbl td { border-bottom: 1px solid #e2e8f0; border-right: 1px solid #e2e8f0; padding: 6px 8px; }
.matrix-tbl thead th, .flat-tbl thead th { background: #f1f5f9; color: #1e293b; font-weight: 700; text-align: left; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; white-space: nowrap; }
.sticky-col { position: sticky; left: 0; background: #ffffff; z-index: 1; min-width: 175px; }
.matrix-tbl thead .sticky-col { background: #f1f5f9; z-index: 2; }
.prog-cell { display: flex; justify-content: space-between; align-items: center; gap: 6px; }
.prog-cell small { font-family: 'Consolas', monospace; color: #64748b; }
.th-cfg { font-size: 10.5px; color: #1e3a5f; font-family: 'Consolas', monospace; }
.th-sub { font-size: 11px; color: #334155; font-weight: 600; max-width: 130px; overflow: hidden; text-overflow: ellipsis; }
.num { text-align: right; font-family: 'Consolas', monospace; white-space: nowrap; }
.solo-col { background: #f8fafc; color: #475569; }
.sum-row td { background: #f8fafc; border-top: 2px solid #94a3b8; }
.hwm-sub { display: block; font-size: 10px; color: #991b1b; }

.export-bar { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.batch-data-org-bar { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; background: #f8fafc; border: 1px solid #cbd5e1; padding: 6px 10px; border-radius: 3px; margin-bottom: 8px; font-size: 11.5px; font-weight: 700; color: #334155; }
.bdo-group { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.th-sort { cursor: pointer; user-select: none; }
.th-sort:hover { background: #e2e8f0 !important; }
.filter-inp { padding: 4px 8px; border: 1px solid #cbd5e1; border-radius: 3px; font-size: 12px; min-width: 180px; }
.raw-log { background: #0f172a; color: #e2e8f0; padding: 10px 12px; border-radius: 3px; font-family: 'Consolas', monospace; font-size: 11.5px; max-height: 220px; overflow: auto; margin-bottom: 10px; white-space: pre-wrap; }
.flat-table-wrap { max-height: 380px; overflow-y: auto; }
.tag-sm { font-family: 'Consolas', monospace; font-size: 10px; font-weight: 700; background: #e2e8f0; color: #1e293b; padding: 1px 4px; border-radius: 2px; margin-right: 4px; }
.hwm-td { color: #991b1b; font-weight: 700; background: #fffafa; }
.delta-td { color: #1e3a8a; }
.sig-badge { font-family: 'Consolas', monospace; font-size: 10.5px; font-weight: 700; padding: 1px 5px; border-radius: 2px; background: #e2e8f0; color: #475569; }
.sig-badge.pass { background: #dcfce7; color: #166534; }

.modal-mask { position: fixed; inset: 0; background: rgba(15, 23, 42, 0.45); display: flex; align-items: center; justify-content: center; z-index: 1000; }
.modal-box { background: #ffffff; border: 1px solid #94a3b8; border-top: 3px solid #1e3a5f; border-radius: 4px; width: 580px; max-width: 94vw; padding: 16px; }
.mb-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.mb-head h3 { font-size: 14px; color: #0f172a; }
.mb-head button { background: none; border: none; font-size: 16px; cursor: pointer; }
.scan-row { display: flex; gap: 6px; margin-bottom: 10px; }
.scan-row input { flex: 1; padding: 5px 8px; border: 1px solid #cbd5e1; border-radius: 3px; font-family: 'Consolas', monospace; }
.scan-list { max-height: 260px; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; }
.scan-item { display: flex; justify-content: space-between; align-items: center; padding: 6px 8px; border: 1px solid #e2e8f0; border-radius: 3px; font-size: 12px; }
.scan-item code { display: block; font-size: 11px; color: #64748b; font-family: 'Consolas', monospace; }
</style>
