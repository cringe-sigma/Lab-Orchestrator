<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import InterferenceCodeVisualizer from './InterferenceCodeVisualizer.vue'
import CodeParamTagsBar from './CodeParamTagsBar.vue'
import MultiChartGallery from './MultiChartGallery.vue'
import BoardCompatGuideBar from './BoardCompatGuideBar.vue'
import { getPrimitiveParamSpec } from '../utils/primitiveRanges'
import { buildDefaultTagValues, parseCodeParamTags } from '../utils/codeParamTags'
import { matchesSemanticSearch } from '../utils/semanticSearch'
import {
  SHARED_RESOURCE_OPTIONS,
  filterAndSortPrograms,
  formatCompatHoverTip,
  resolveProgramMeta,
  sharedResourceTone,
  type CompatFilterPreset,
} from '../utils/programLibraryFilter'
import {
  contentionApi,
  type BoardCompatEnvSummary,
  type BoardCompatSummary,
  type CProgramLibraryItem,
  type AutoTuneJobData,
  type BatchQueuedConfig,
  type BatchJobData,
  type BatchMatrixCell,
  type CoreInterfererSpec,
  type DataLedgerRow,
  type ContentionSchemeItem,
} from '../api/client'

const props = defineProps<{
  boardId: number
  boardName: string
  llcKb: number
  totalCores: number
  queuedConfigs: BatchQueuedConfig[]
  savedSchemes?: ContentionSchemeItem[]
}>()

const emit = defineEmits<{
  (e: 'update:queuedConfigs', list: BatchQueuedConfig[]): void
  (e: 'apply-config', payload: { interferers: CoreInterfererSpec[]; label: string }): void
  (e: 'open-workbook'): void
  (e: 'save-queue-scheme'): void
  (e: 'open-scheme-library'): void
  (e: 'edit-program', progKey: string): void
}>()

// ===== STEP 01: C 基准程序库多选与板端临时命令目标 =====
const library = ref<CProgramLibraryItem[]>([])
const batchBoardEnv = ref<BoardCompatEnvSummary | null>(null)
const batchCompatSummary = ref<BoardCompatSummary | null>(null)
const batchCompatPreset = ref<CompatFilterPreset>('')
const batchPreflighting = ref(false)
const selectedProgKeys = ref<string[]>([])
const activeCategory = ref<string>('全部')
const libLoading = ref(false)
const inspectedProgKey = ref<string>('')
const batchProgTagOverrides = ref<Record<string, Record<string, number | string>>>({})

function getBatchProgTags(p: CProgramLibraryItem) {
  return parseCodeParamTags(p.c_code || '')
}

function getBatchProgTagVals(p: CProgramLibraryItem): Record<string, number | string> {
  return buildDefaultTagValues(getBatchProgTags(p), batchProgTagOverrides.value[p.key])
}

function setBatchProgTagVals(p: CProgramLibraryItem, vals: Record<string, number | string>) {
  batchProgTagOverrides.value = {
    ...batchProgTagOverrides.value,
    [p.key]: vals,
  }
}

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
const selectedSavedSchemeId = ref<number>(0)

watch(
  () => props.savedSchemes,
  (list) => {
    if (list && list.length > 0 && !list.some((s) => s.id === selectedSavedSchemeId.value)) {
      selectedSavedSchemeId.value = list[0].id
    }
  },
  { immediate: true },
)

function importFromSavedScheme() {
  const list = props.savedSchemes || []
  const sc = list.find((s) => s.id === selectedSavedSchemeId.value)
  if (!sc) return
  contentionApi.markSchemeUsed(sc.id).catch(() => {})
  const tag = sc.visibility === 'platform' ? 'PLATFORM' : sc.visibility === 'shared' ? 'SHARED' : 'SAVED'
  let incoming: BatchQueuedConfig[] = []
  if (sc.scheme_type === 'suite') {
    incoming = (sc.payload.configs || []).map((c, idx) => ({
      id: `sc_${sc.id}_${Date.now()}_${idx}`,
      label: c.label || `${sc.name} #${idx + 1}`,
      source_tag: tag,
      interferers: JSON.parse(JSON.stringify(c.interferers || [])),
    }))
  } else {
    incoming = [
      {
        id: `sc_${sc.id}_${Date.now()}`,
        label: sc.name,
        source_tag: tag,
        interferers: JSON.parse(JSON.stringify(sc.payload.interferers || [])),
      },
    ]
  }
  setQueue(appendMode.value === 'replace' ? incoming : [...props.queuedConfigs, ...incoming])
}

const completedTuneJobs = ref<AutoTuneJobData[]>([])
const selectedTuneJobId = ref<number>(0)
const fileInputRef = ref<HTMLInputElement | null>(null)

const expandedQueueIdx = ref<number>(-1)
const expandedQueueCoreId = ref<number>(1)

// ===== STEP 03: 批跑调度控制参数与动态意图命名 =====
const batchName = ref('待配置批量矩阵实验')
const batchNameManuallyEdited = ref(false)
const batchActiveStep = ref<1 | 2>(1)
const batchFilterExpanded = ref(false)
const expandedBatchProgKeys = ref<Record<string, boolean>>({})
const hoveredBatchTarget = ref<string | null>(null)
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
const builderCollapsed = ref(false)
type BatchTabKey = 'matrix' | 'boxplot' | 'charts' | 'table'
const batchResultTab = ref<BatchTabKey>('matrix')
const pinnedBatchTabs = ref<BatchTabKey[]>([])

function isBatchTabPinned(k: BatchTabKey): boolean {
  return pinnedBatchTabs.value.includes(k)
}

function togglePinBatchTab(k: BatchTabKey) {
  const idx = pinnedBatchTabs.value.indexOf(k)
  if (idx >= 0) pinnedBatchTabs.value.splice(idx, 1)
  else pinnedBatchTabs.value.push(k)
}

let pollTimer: ReturnType<typeof setInterval> | null = null

const bgCoreCount = computed(() => Math.max(1, Math.min(7, props.totalCores - 1)))

const sweepPrimSpec = computed(() =>
  sweepPrimitive.value === 'all_basic'
    ? null
    : getPrimitiveParamSpec(sweepPrimitive.value, props.llcKb),
)

function clampAdhocWs() {
  const w = Number(newAdhocWsKb.value)
  newAdhocWsKb.value = Number.isFinite(w)
    ? Math.min(65536, Math.max(16, Math.round(w)))
    : props.llcKb || 1024
}

function clampBatchDispatchParams() {
  const r = Number(roundsPerPair.value)
  roundsPerPair.value = Number.isFinite(r) ? Math.min(20, Math.max(2, Math.round(r))) : 6
  const cd = Number(cooldownMs.value)
  cooldownMs.value = Number.isFinite(cd) ? Math.min(5000, Math.max(0, Math.round(cd))) : 200
}

const categories = computed(() => {
  const set = new Set<string>(['全部'])
  library.value.forEach((p) => set.add(p.category))
  return Array.from(set)
})

const progSearchQuery = ref('')
const batchOnlyFavorites = ref(false)
const batchFilterSharedRes = ref('')
const batchFilterParamBucket = ref('')
const batchFilterProgType = ref('')
const batchFilterAuthor = ref('')

const favoriteProgCount = computed(() => library.value.filter((p) => p.is_favorite).length)
const batchHasProgFilters = computed(
  () =>
    Boolean(progSearchQuery.value.trim()) ||
    batchOnlyFavorites.value ||
    activeCategory.value !== '全部' ||
    Boolean(batchCompatPreset.value) ||
    Boolean(batchFilterSharedRes.value) ||
    Boolean(batchFilterParamBucket.value) ||
    Boolean(batchFilterProgType.value) ||
    Boolean(batchFilterAuthor.value),
)

function resetBatchProgFilters() {
  progSearchQuery.value = ''
  batchOnlyFavorites.value = false
  activeCategory.value = '全部'
  batchCompatPreset.value = ''
  batchFilterSharedRes.value = ''
  batchFilterParamBucket.value = ''
  batchFilterProgType.value = ''
  batchFilterAuthor.value = ''
}

function toggleBatchTagFilter(kind: 'res' | 'type' | 'author' | 'param', val: string) {
  if (kind === 'res') batchFilterSharedRes.value = batchFilterSharedRes.value === val ? '' : val
  else if (kind === 'type') batchFilterProgType.value = batchFilterProgType.value === val ? '' : val
  else if (kind === 'author') batchFilterAuthor.value = batchFilterAuthor.value === val ? '' : val
  else if (kind === 'param') batchFilterParamBucket.value = batchFilterParamBucket.value === val ? '' : val
}

async function toggleBatchProgFavorite(p: CProgramLibraryItem) {
  const prev = Boolean(p.is_favorite)
  const next = !prev
  p.is_favorite = next
  try {
    const res = await contentionApi.toggleCProgramFavorite(p.key, next)
    const favSet = new Set(res.data.favorite_keys || [])
    library.value.forEach((item) => {
      item.is_favorite = favSet.has(item.key)
    })
  } catch (err: any) {
    p.is_favorite = prev
    errMsg.value = `更新收藏状态失败：${err.response?.data?.detail || err.message}`
  }
}

function selectFavoriteBatchPrograms() {
  const favs = library.value.filter((p) => p.is_favorite).map((p) => p.key)
  if (favs.length > 0) {
    selectedProgKeys.value = favs
  }
}

const filteredPrograms = computed(() =>
  filterAndSortPrograms(library.value, {
    query: progSearchQuery.value,
    onlyFavorites: batchOnlyFavorites.value,
    category: activeCategory.value,
    sharedResource: batchFilterSharedRes.value,
    progType: batchFilterProgType.value,
    author: batchFilterAuthor.value,
    paramBucket: batchFilterParamBucket.value,
    compatPreset: batchCompatPreset.value,
    favoritesFirst: true,
  }),
)

const inspectedProg = computed(
  () => library.value.find((p) => p.key === inspectedProgKey.value) || null,
)

const totalTargetCount = computed(() => selectedProgKeys.value.length + adhocTargets.value.length)
const totalConfigCount = computed(() => props.queuedConfigs.length)
const totalPairsPlanned = computed(() => totalTargetCount.value * totalConfigCount.value)

const selectedProgShortNames = computed(() => {
  const fromLib = library.value
    .filter((p) => selectedProgKeys.value.includes(p.key))
    .map((p) => p.name.split(' ')[0])
  const fromAdhoc = adhocTargets.value.map((a) => a.name)
  return [...fromLib, ...fromAdhoc]
})

const autoBatchName = computed(() => {
  const names = selectedProgShortNames.value
  const pCnt = names.length
  const cCnt = totalConfigCount.value
  if (pCnt === 0 && cCnt === 0) return '待配置批量干扰测试'
  if (pCnt === 0) return `待选被测程序 × ${cCnt}组干扰`
  if (pCnt === 1) return `${names[0]} × ${cCnt}组干扰批量测试`
  return `${names[0]}等${pCnt}程序 × ${cCnt}组干扰(${pCnt * cCnt}次)`
})

watch(
  autoBatchName,
  (nextName) => {
    if (!batchNameManuallyEdited.value) {
      batchName.value = nextName
    }
  },
  { immediate: true },
)

function resyncBatchName() {
  batchNameManuallyEdited.value = false
  batchName.value = autoBatchName.value
}

function toggleBatchProgDetail(progKey: string) {
  expandedBatchProgKeys.value = {
    ...expandedBatchProgKeys.value,
    [progKey]: !expandedBatchProgKeys.value[progKey],
  }
}

function onBatchKeydown(ev: KeyboardEvent) {
  const tag = (ev.target as HTMLElement | null)?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return
  if (ev.altKey && ev.code === 'KeyE' && hoveredBatchTarget.value) {
    ev.preventDefault()
    const tgt = hoveredBatchTarget.value
    if (tgt.startsWith('prog:')) {
      toggleBatchProgDetail(tgt.slice(5))
    } else if (tgt.startsWith('q:')) {
      const qIdx = Number(tgt.slice(2))
      const cfg = props.queuedConfigs[qIdx]
      if (cfg) toggleQueueDiagram(qIdx, cfg.interferers)
    }
  }
}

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
    const res = await contentionApi.listCLibrary(props.boardId || undefined)
    library.value = res.data.programs
    batchBoardEnv.value = res.data.board_env || null
    batchCompatSummary.value = res.data.compat_summary || null
    if (selectedProgKeys.value.length === 0 && library.value.length > 0) {
      selectRecommendedPrograms()
    }
  } catch (err: any) {
    errMsg.value = `加载 C 基准程序库失败：${err.response?.data?.detail || err.message}`
  } finally {
    libLoading.value = false
  }
}

async function handleBatchPreflight() {
  if (!props.boardId) return
  batchPreflighting.value = true
  errMsg.value = ''
  try {
    const res = await contentionApi.preflightBoardPrograms(props.boardId)
    library.value = res.data.programs
    batchBoardEnv.value = res.data.board_env
    batchCompatSummary.value = res.data.compat_summary
    showInfo(`✓ ${res.data.preflight.board_name} 适配预检完成：通过 ${res.data.preflight.verified_count}/${res.data.preflight.probed_count} 款`)
  } catch (err: any) {
    errMsg.value = `实板适配预检失败：${err.response?.data?.detail || err.message}`
  } finally {
    batchPreflighting.value = false
  }
}

function applyBatchGuidedSelection(keys: string[], label: string) {
  selectedProgKeys.value = [...keys]
  showInfo(`✓ 已按「${label}」勾选 ${keys.length} 款适配程序`)
}

function selectRecommendedPrograms() {
  const preferred = [
    'builtin:disparity_sad',
    'builtin:kalman_gemm',
    'builtin:bfs_csr_traverse',
    'builtin:hash_page_probe',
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
  clampAdhocWs()
  adhocTargets.value.push({
    name: newAdhocName.value.trim() || cmd.split(/\s+/)[0].split('/').pop() || 'board_cmd',
    command: cmd,
    working_set_kb: newAdhocWsKb.value,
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
    | 'mode_sweep'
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
  batchNameManuallyEdited.value = false
  if (kind === 'presets_28') {
    await injectSweep('preset_pack')
  } else {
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
  clampBatchDispatchParams()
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
      program_tag_overrides: batchProgTagOverrides.value,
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
    rows = rows.filter((r) =>
      matchesSemanticSearch(`${r.prog_name} ${r.cfg_label} ${r.cfg_tag}`, kw),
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
  if (!cell) return { background: '#f6f8fb', color: '#94a3b8' }
  const ratio = matrixMetric.value === 'hwm' ? cell.hwm_if : cell.if_trim
  const t = Math.min(1, Math.max(0, (ratio - 1.0) / 2.2))
  // 低眩光灰蓝单色顺序梯度 (#f7f9fc -> #c6d6ea)
  const r = Math.round(247 - t * 49)
  const g = Math.round(249 - t * 35)
  const b = Math.round(252 - t * 18)
  return {
    background: `rgb(${r}, ${g}, ${b})`,
    color: t > 0.55 ? '#1e3557' : '#1f2937',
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
    { idx: 0, key: 'builtin:disparity_sad', name: '双目视差滑窗计算', category: '视觉与图像处理', working_set_kb: 1024, solo_ms: 11.73, solo_p95_ms: 11.81, overhead_ms: 0.17 },
    { idx: 1, key: 'builtin:stencil_conv2d', name: '二维图像卷积滤波', category: '视觉与图像处理', working_set_kb: 1536, solo_ms: 9.42, solo_p95_ms: 9.49, overhead_ms: 0.14 },
    { idx: 2, key: 'builtin:bfs_csr_traverse', name: '稀疏图广度遍历', category: '图计算与指针寻址', working_set_kb: 2048, solo_ms: 14.85, solo_p95_ms: 14.96, overhead_ms: 0.19 },
    { idx: 3, key: 'builtin:btree_cursor_scan', name: 'B树索引随机查找', category: '图计算与指针寻址', working_set_kb: 2048, solo_ms: 18.64, solo_p95_ms: 18.78, overhead_ms: 0.22 },
    { idx: 4, key: 'builtin:fft_butterfly', name: 'FFT频谱蝶形变换', category: '控制与信号处理', working_set_kb: 1024, solo_ms: 8.91, solo_p95_ms: 8.97, overhead_ms: 0.13 },
    { idx: 5, key: 'builtin:lz_ring_compress', name: '环形缓冲滑动压缩', category: '流式压缩与通信', working_set_kb: 1024, solo_ms: 10.28, solo_p95_ms: 10.35, overhead_ms: 0.15 },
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
    { idx: 0, id: 'c1', label: '单核轻量 1核 · 共享缓存写入 (512KiB/64B)', source_tag: 'ORTHOGONAL', active_cores: 1, interferers: [mkC(1, true, 'cache', 512, 64, 'write'), mkC(2, false, 'cache', 1024, 64, 'write'), mkC(3, false, 'cache', 1024, 64, 'write')] },
    { idx: 1, id: 'c2', label: '核数梯度 2核 · 共享缓存写入 (1024KiB/64B)', source_tag: 'SWEEP-CORES', active_cores: 2, interferers: [mkC(1, true, 'cache', 1024, 64, 'write'), mkC(2, true, 'cache', 1024, 64, 'write'), mkC(3, false, 'cache', 1024, 64, 'write')] },
    { idx: 2, id: 'c3', label: '满载压力 3核 · 共享缓存写入 (1024KiB/★64B)', source_tag: 'ORTHOGONAL', active_cores: 3, interferers: [mkC(1, true, 'cache', 1024, 64, 'write'), mkC(2, true, 'cache', 1024, 64, 'write'), mkC(3, true, 'cache', 1024, 64, 'write')] },
    { idx: 3, id: 'c3b', label: '步长梯度 256B · 3核 共享缓存写入', source_tag: 'SWEEP-STRIDE', active_cores: 3, interferers: [mkC(1, true, 'cache', 1024, 256, 'write'), mkC(2, true, 'cache', 1024, 256, 'write'), mkC(3, true, 'cache', 1024, 256, 'write')] },
    { idx: 4, id: 'c3c', label: '模式对比 只读 · 3核 主存连续带宽 (2048KiB)', source_tag: 'SWEEP-MODE', active_cores: 3, interferers: [mkC(1, true, 'memory', 2048, 64, 'read'), mkC(2, true, 'memory', 2048, 64, 'read'), mkC(3, true, 'memory', 2048, 64, 'read')] },
    { idx: 5, id: 'c4', label: '主存满载 3核 · 主存连续带宽写入 (2048KiB)', source_tag: 'ORTHOGONAL', active_cores: 3, interferers: [mkC(1, true, 'memory', 2048, 64, 'write'), mkC(2, true, 'memory', 2048, 64, 'write'), mkC(3, true, 'memory', 2048, 64, 'write')] },
    { idx: 6, id: 'c5', label: '跨行冲突 3核 · DRAM跨行访问冲突 (★8KiB)', source_tag: 'ORTHOGONAL', active_cores: 3, interferers: [mkC(1, true, 'row_buffer', 2048, 8192, 'random'), mkC(2, true, 'row_buffer', 2048, 8192, 'random'), mkC(3, true, 'row_buffer', 2048, 8192, 'random')] },
    { idx: 7, id: 'c5b', label: '跨行步长 16KiB · 3核 DRAM跨行访问冲突', source_tag: 'SWEEP-STRIDE', active_cores: 3, interferers: [mkC(1, true, 'row_buffer', 4096, 16384, 'random'), mkC(2, true, 'row_buffer', 4096, 16384, 'random'), mkC(3, true, 'row_buffer', 4096, 16384, 'random')] },
    { idx: 8, id: 'c6', label: '跨页遍历 3核 · TLB跨页表访问 (★4KiB/512页)', source_tag: 'ORTHOGONAL', active_cores: 3, interferers: [mkC(1, true, 'tlb', 2048, 4096, 'read_write'), mkC(2, true, 'tlb', 2048, 4096, 'read_write'), mkC(3, true, 'tlb', 2048, 4096, 'read_write')] },
    { idx: 9, id: 'c7a', label: '占空比步进 50% · 3核 占空比混合访存', source_tag: 'SWEEP-DUTY', active_cores: 3, interferers: [mkC(1, true, 'tim_duty_mixer', 2048, 64, 'write', 50), mkC(2, true, 'tim_duty_mixer', 2048, 64, 'write', 50), mkC(3, true, 'tim_duty_mixer', 2048, 64, 'write', 50)] },
    { idx: 10, id: 'c7b', label: '占空比甜点 ★75% · 3核 占空比混合访存', source_tag: 'SWEEP-DUTY', active_cores: 3, interferers: [mkC(1, true, 'tim_duty_mixer', 2048, 64, 'write', 75), mkC(2, true, 'tim_duty_mixer', 2048, 64, 'write', 75), mkC(3, true, 'tim_duty_mixer', 2048, 64, 'write', 75)] },
    { idx: 11, id: 'c8', label: '三通道异构组合 3核 · 缓存+跨行+TLB', source_tag: 'PRESET', active_cores: 3, interferers: [mkC(1, true, 'cache', 1024, 64, 'write'), mkC(2, true, 'row_buffer', 2048, 8192, 'random'), mkC(3, true, 'tlb', 2048, 4096, 'read_write')] },
  ].map((c) => ({ ...c, summary: summarizeInterferers(c.interferers) }))

  // 6 × 12 真实特征减速比表（涵盖核数、工作集、步长、占空比、读写模式五维梯度）
  const ifTable: number[][] = [
    [1.24, 1.81, 2.39, 2.04, 1.58, 2.26, 2.08, 2.15, 1.62, 1.74, 2.12, 2.68],
    [1.19, 1.72, 2.24, 1.96, 1.52, 2.15, 2.31, 2.38, 1.78, 1.69, 2.06, 2.74],
    [1.28, 1.86, 2.18, 1.94, 1.64, 2.34, 2.89, 2.98, 2.46, 1.92, 2.35, 3.12],
    [1.22, 1.76, 2.09, 1.88, 1.61, 2.28, 2.64, 2.72, 2.94, 1.88, 2.31, 3.24],
    [1.16, 1.64, 2.15, 1.85, 1.67, 2.41, 1.96, 2.02, 1.54, 1.63, 1.98, 2.45],
    [1.21, 1.75, 2.32, 1.99, 1.63, 2.38, 2.12, 2.19, 1.71, 1.72, 2.08, 2.59],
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

  const totalPairs = progs.length * cfgs.length
  const demoJob: BatchJobData = {
    id: 9801,
    user_id: 0,
    board_id: props.boardId || 1,
    name: `[参考实测] RPi4 Cortex-A72 五维参数批量争用矩阵 (${progs.length}款基准 × ${cfgs.length}组配置 = ${totalPairs}组)`,
    status: 'completed',
    is_demo: true,
    rounds_per_pair: 8,
    cooldown_ms: 200,
    stop_on_error: false,
    programs: progs,
    configs: cfgs,
    result: {
      phase: `参考实测批次：${progs.length} 款 C 基准程序 × ${cfgs.length} 组五维梯度干扰配置 = ${totalPairs} 组配对实验（每组 8 轮全样本统计）`,
      llc_kb: 1024,
      bg_cores: 3,
      completed_pairs: totalPairs,
      total_pairs: totalPairs,
      completed_configs: cfgs.length,
      total_configs: cfgs.length,
      max_temp_c: 51.3,
      peak_if: peakIf,
      peak_hwm_if: peakHwmIf,
      peak_pair_label: peakLabel,
      programs: progs,
      config_summaries: cfgSummaries,
      matrix,
      flat_rows: flatRows,
    },
    log: `[STEP 1] /dev/shm/lab_batch_ref 单次编译 ${progs.length} 款 C11 基准与批量同步引擎完成 (0.64s)\n[STEP 2] Solo 单核与调度开销 O_sched 基线采集完成 (R=8)\n[STEP 3] ${cfgs.length} 组多核干扰负载 × ${progs.length} 款基准 = ${totalPairs} 组配对测量全部通过控温校验 (< 52°C)`,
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
  builderCollapsed.value = true
}

watch(
  () => props.boardId,
  () => {
    loadBatchJobs()
    loadTuneJobsForImport()
  },
)

onMounted(async () => {
  window.addEventListener('keydown', onBatchKeydown)
  await loadLibrary()
  await loadTuneJobsForImport()
  await loadBatchJobs()
  // 初次进入若队列为空，默认预装载 7 类标准预设包方便研究员开箱即跑
  if (props.queuedConfigs.length === 0) {
    await injectSweep('preset_pack')
  }
})

watch(
  () => props.boardId,
  () => {
    loadLibrary()
  },
)

onUnmounted(() => {
  window.removeEventListener('keydown', onBatchKeydown)
  stopPolling()
})
</script>

<template>
  <div class="batch-panel">
    <!-- 单行批量矩阵控制与下发工具条（合并原顶部总览框与底部 STEP 03 下发大框） -->
    <div class="batch-overview-bar card">
      <div class="bob-left">
        <span class="bob-formula">
          批量组合：<strong>{{ totalTargetCount }}</strong> 程序 × <strong>{{ totalConfigCount }}</strong> 干扰 = <strong>{{ totalPairsPlanned }}</strong> 次测试
        </span>
        <label class="bob-inline-inp" :title="`当前批次名：${batchName}\n自动意图名：${autoBatchName}`">
          <span>实验名</span>
          <input
            v-model="batchName"
            class="bob-name"
            placeholder="批次名称（自动跟随所选程序与队列）"
            @input="batchNameManuallyEdited = true"
          />
          <button
            v-if="batchNameManuallyEdited || batchName !== autoBatchName"
            type="button"
            class="bob-resync-btn"
            :title="`恢复自动意图命名：${autoBatchName}`"
            @click="resyncBatchName"
          >
            ↻
          </button>
        </label>
        <label class="bob-inline-inp" title="每组配对采样轮次 (2~20 轮)">
          <span>轮次</span>
          <input
            v-model.number="roundsPerPair"
            type="number"
            min="2"
            max="20"
            step="1"
            class="dbf-num-inp"
            @blur="clampBatchDispatchParams"
          />
        </label>
        <label class="bob-inline-inp" title="组间散热冷却间隔 (0~5000 ms)">
          <span>冷却</span>
          <input
            v-model.number="cooldownMs"
            type="number"
            min="0"
            max="5000"
            step="50"
            class="dbf-num-inp"
            @blur="clampBatchDispatchParams"
          />
          <small>ms</small>
        </label>
      </div>
      <div class="bob-actions">
        <button
          v-if="activeBatchJob"
          type="button"
          class="btn-inst"
          @click="builderCollapsed = !builderCollapsed"
        >
          {{ builderCollapsed ? '▸ 展开构建表' : '▾ 收起构建表' }}
        </button>
        <button type="button" class="btn-inst" title="自动勾选 4 款代表基准 × 7 组标准预设" @click="builderCollapsed = false; quickSetupFullPlan('presets_28')">
          快装28组
        </button>
        <button type="button" class="btn-inst" title="自动勾选 4 款代表基准 × 10 组正交矩阵" @click="builderCollapsed = false; quickSetupFullPlan('orthogonal_40')">
          快装40组
        </button>
        <button
          type="button"
          class="btn-inst accent"
          :disabled="starting || !boardId || totalPairsPlanned === 0"
          @click="handleStartBatch"
        >
          {{ starting ? '编译运行中...' : `▶ 开始批量测试 (${totalPairsPlanned}次)` }}
        </button>
      </div>
    </div>

    <div v-if="errMsg" class="err-banner">
      <span>{{ errMsg }}</span>
      <button type="button" @click="errMsg = ''">✕</button>
    </div>
    <div v-if="infoToast" class="ok-banner">
      <span>{{ infoToast }}</span>
      <button type="button" @click="infoToast = ''">✕</button>
    </div>

    <!-- 分步折叠构建器（每步自动收起非当前步骤内容；条目默认仅显示名称，悬停看概况，点击 ▸ 或按 Alt+E 展开详情） -->
    <template v-if="!builderCollapsed">
    <div class="batch-step-stack">
      <!-- ===== 步骤 1：选择受测程序 ===== -->
      <div class="card batch-step-card" :class="{ collapsed: batchActiveStep !== 1 }">
        <div
          v-if="batchActiveStep !== 1"
          class="bsc-collapsed-bar"
          @click="batchActiveStep = 1"
        >
          <span class="bsc-step-tag done">✓ 步骤 1 · 受测程序</span>
          <span class="bsc-step-sum">
            已选 <strong>{{ totalTargetCount }}</strong> 款
            <template v-if="selectedProgShortNames.length > 0">
              （{{ selectedProgShortNames.slice(0, 4).join('、') }}{{ selectedProgShortNames.length > 4 ? '…' : '' }}）
            </template>
          </span>
          <button type="button" class="btn-xs primary">▸ 展开修改</button>
        </div>

        <template v-else>
          <div class="col-head">
            <div style="display: flex; align-items: center; gap: 8px">
              <h3>步骤 1 · 选择受测程序（已选 {{ totalTargetCount }} 款）</h3>
              <span class="rvs-info-dot" data-hover-tip="条目仅保留程序名；鼠标指向可看概况，点击右侧 ▸ 或按快捷键 Alt+E 展开完整标签与调参项。">快捷键 Alt+E</span>
            </div>
            <div class="mini-btns">
              <button
                v-if="favoriteProgCount > 0"
                type="button"
                class="btn-xs fav-btn"
                title="一键勾选全部已收藏的常用程序"
                @click="selectFavoriteBatchPrograms"
              >
                ★收藏({{ favoriteProgCount }})
              </button>
              <button type="button" class="btn-xs" @click="selectRecommendedPrograms">代表集(4)</button>
              <button type="button" class="btn-xs" @click="selectAllCategory">全选</button>
              <button type="button" class="btn-xs" @click="selectedProgKeys = []; adhocTargets = []">清空</button>
              <button
                type="button"
                class="btn-xs"
                :class="{ active: batchFilterExpanded || batchHasProgFilters }"
                @click="batchFilterExpanded = !batchFilterExpanded"
              >
                {{ batchFilterExpanded || batchHasProgFilters ? '▾ 收起筛选' : '▸ 筛选/预检' }}
              </button>
              <button type="button" class="btn-xs primary" @click="batchActiveStep = 2">
                下一步：配置干扰队列 ({{ totalConfigCount }}) →
              </button>
            </div>
          </div>

          <!-- 分类层级导航 + 按需展开的高级筛选/适配预检栏 -->
          <div class="cat-strip">
            <button
              type="button"
              :class="{ active: !batchOnlyFavorites && activeCategory === '全部' }"
              @click="batchOnlyFavorites = false; activeCategory = '全部'"
            >
              全部 ({{ library.length }})
            </button>
            <button
              type="button"
              class="fav-tab"
              :class="{ active: batchOnlyFavorites }"
              @click="batchOnlyFavorites = !batchOnlyFavorites"
            >
              ★ 收藏 ({{ favoriteProgCount }})
            </button>
            <button
              v-for="cat in categories.filter((c) => c !== '全部')"
              :key="cat"
              type="button"
              :class="{ active: !batchOnlyFavorites && activeCategory === cat }"
              @click="batchOnlyFavorites = false; activeCategory = cat"
            >
              {{ cat }}
            </button>
          </div>

          <template v-if="batchFilterExpanded || batchHasProgFilters">
            <BoardCompatGuideBar
              v-model:active-preset="batchCompatPreset"
              compact
              :programs="library"
              :board-id="boardId"
              :board-name="boardName"
              :llc-kb="llcKb"
              :board-env="batchBoardEnv"
              :compat-summary="batchCompatSummary"
              :preflighting="batchPreflighting"
              @run-preflight="handleBatchPreflight"
              @select-matching="applyBatchGuidedSelection"
            />

            <div class="batch-prog-search-row">
              <div class="bps-inp-wrap">
                <input
                  v-model="progSearchQuery"
                  type="text"
                  placeholder="搜索程序名 / 作者 / 类型 / 共享资源..."
                />
                <button v-if="progSearchQuery" type="button" class="bps-clear" @click="progSearchQuery = ''">✕</button>
              </div>
              <select v-model="batchFilterSharedRes" title="按影响共享资源过滤">
                <option value="">共享资源: 全部</option>
                <option v-for="sr in SHARED_RESOURCE_OPTIONS" :key="sr" :value="sr">{{ sr }}</option>
              </select>
              <select v-model="batchFilterParamBucket" title="按 @param 参数个数过滤">
                <option value="">参数: 全部</option>
                <option value="3_plus">≥3参</option>
                <option value="1_2">1~2参</option>
                <option value="0">0参</option>
              </select>
              <button type="button" class="btn-xs" @click="showScanModal = true; scanErr = ''">板端扫描</button>
              <button v-if="batchHasProgFilters" type="button" class="bps-reset" @click="resetBatchProgFilters">
                重置
              </button>
            </div>
          </template>

          <div v-if="libLoading" class="empty-hint">正在读取 C 基准程序库...</div>
          <div v-else-if="filteredPrograms.length === 0" class="empty-hint">
            未找到匹配的受测程序 ·
            <button type="button" class="bps-reset" @click="resetBatchProgFilters">清除筛选</button>
          </div>
          <div v-else class="prog-checklist">
            <div
              v-for="p in filteredPrograms"
              :key="p.key"
              class="pchk-row"
              :class="{
                checked: selectedProgKeys.includes(p.key),
                favorited: p.is_favorite,
                expanded: expandedBatchProgKeys[p.key],
              }"
              :data-hover-tip="expandedBatchProgKeys[p.key] ? '' : formatCompatHoverTip(p)"
              data-hover-pos="left"
              @mouseenter="hoveredBatchTarget = 'prog:' + p.key"
              @mouseleave="hoveredBatchTarget = null"
              @click="toggleProg(p.key)"
            >
              <input
                type="checkbox"
                :checked="selectedProgKeys.includes(p.key)"
                @click.stop="toggleProg(p.key)"
              />
              <button
                type="button"
                class="btn-batch-fav"
                :class="{ active: p.is_favorite }"
                :title="p.is_favorite ? '取消收藏' : '收藏常用受测程序'"
                @click.stop="toggleBatchProgFavorite(p)"
              >
                {{ p.is_favorite ? '★' : '☆' }}
              </button>
              <div class="pchk-main">
                <div class="pchk-title">
                  <strong>{{ p.name.split(' ')[0] }}</strong>
                </div>
                <div v-if="expandedBatchProgKeys[p.key]" class="pchk-tags-row" @click.stop>
                  <span class="chip mono">{{ p.working_set_kb }} KiB</span>
                  <span
                    v-if="p.compat"
                    class="bcompat-pill"
                    :class="p.compat.run_status"
                  >
                    {{ p.compat.run_status === 'verified' ? `✓已跑(${p.compat.run_count})` : p.compat.run_status === 'failed' ? '✗实测异常' : '○未跑' }}
                  </span>
                  <button
                    type="button"
                    class="btag-txt"
                    :class="{ active: batchFilterAuthor === resolveProgramMeta(p).author }"
                    @click="toggleBatchTagFilter('author', resolveProgramMeta(p).author)"
                  >
                    {{ resolveProgramMeta(p).author }}
                  </button>
                  <span class="btag-sep">·</span>
                  <button
                    type="button"
                    class="btag-txt"
                    :class="{ active: batchFilterProgType === resolveProgramMeta(p).progType }"
                    @click="toggleBatchTagFilter('type', resolveProgramMeta(p).progType)"
                  >
                    {{ resolveProgramMeta(p).progType }}
                  </button>
                  <span class="btag-sep">·</span>
                  <button
                    type="button"
                    class="btag-txt param"
                    :class="{ active: batchFilterParamBucket === `exact:${resolveProgramMeta(p).paramCount}` }"
                    @click="toggleBatchTagFilter('param', `exact:${resolveProgramMeta(p).paramCount}`)"
                  >
                    {{ resolveProgramMeta(p).paramLabel }}
                  </button>
                  <button
                    v-for="sr in resolveProgramMeta(p).sharedResources"
                    :key="sr"
                    type="button"
                    class="btag-res"
                    :class="[sharedResourceTone(sr), { active: batchFilterSharedRes === sr }]"
                    @click="toggleBatchTagFilter('res', sr)"
                  >
                    {{ sr }}
                  </button>
                  <button
                    type="button"
                    class="btn-xs"
                    :class="{ active: inspectedProgKey === p.key }"
                    @click="inspectedProgKey = inspectedProgKey === p.key ? '' : p.key"
                  >
                    {{ inspectedProgKey === p.key ? '收起图解' : '结构/调参' }}
                  </button>
                  <button
                    type="button"
                    class="btn-xs edit-jump"
                    @click="emit('edit-program', p.key)"
                  >
                    编辑 →
                  </button>
                </div>
              </div>
              <div class="pchk-acts" @click.stop>
                <button
                  type="button"
                  class="btn-xs"
                  :class="{ active: expandedBatchProgKeys[p.key] }"
                  :title="expandedBatchProgKeys[p.key] ? '收起详情 (Alt+E)' : '展开详情与调参 (快捷键 Alt+E)'"
                  @click="toggleBatchProgDetail(p.key)"
                >
                  {{ expandedBatchProgKeys[p.key] ? '▾' : '▸' }}
                </button>
              </div>
            </div>
          </div>

          <div v-if="inspectedProg" class="inline-vis-box">
            <div class="ivb-head">
              <span>正在检视：<strong>{{ inspectedProg.name }}</strong></span>
              <button type="button" class="btn-xs primary" @click="emit('edit-program', inspectedProg.key)">
                跳转至编辑源码与标签 →
              </button>
            </div>
            <CodeParamTagsBar
              v-if="inspectedProg.c_code"
              :c-code="inspectedProg.c_code"
              :model-value="getBatchProgTagVals(inspectedProg)"
              compact
              :title="`${inspectedProg.name.split(' ')[0]} · 批跑 @param 参数定制`"
              @update:model-value="(vals) => setBatchProgTagVals(inspectedProg!, vals)"
            />
            <InterferenceCodeVisualizer
              primitive="victim_c"
              :core-label="inspectedProg.category"
              :program-title="inspectedProg.name"
              :working-set-kb="inspectedProg.working_set_kb"
              :iterations="inspectedProg.default_iters"
              :llc-kb="llcKb"
              :custom-c-code="inspectedProg.c_code || ''"
              :tag-values="getBatchProgTagVals(inspectedProg)"
            />
          </div>

          <!-- 点击展开：附加板端任意可执行二进制 / 命令行受测目标 -->
          <details class="rvs-fold" style="margin-top: 8px">
            <summary>
              <span class="rvs-fold-title">追加板端命令行受测目标</span>
              <span class="rvs-fold-meta" v-if="adhocTargets.length > 0">已添加 {{ adhocTargets.length }} 项</span>
            </summary>
            <div class="rvs-fold-body adhoc-box" style="margin-top: 0; border: none">
              <div class="adhoc-form">
                <input v-model="newAdhocName" placeholder="标识名 (如 disparity_O3)" class="w-name" />
                <input v-model="newAdhocCmd" placeholder="板端路径与参数 (如 /home/pxy/bench/disparity 640)" class="w-cmd" />
                <input
                  v-model.number="newAdhocWsKb"
                  type="number"
                  min="16"
                  max="65536"
                  step="64"
                  title="估计工作集容量: 16 ~ 65,536 KiB"
                  class="w-ws"
                  @blur="clampAdhocWs"
                />
                <button type="button" class="btn-xs primary" @click="addAdhocTarget">+ 加入</button>
              </div>
              <div v-if="adhocTargets.length > 0" class="adhoc-list">
                <div v-for="(at, idx) in adhocTargets" :key="idx" class="adhoc-pill">
                  <strong>{{ at.name }}</strong>
                  <code>{{ at.command }}</code>
                  <button type="button" @click="removeAdhocTarget(idx)">✕</button>
                </div>
              </div>
            </div>
          </details>
        </template>
      </div>

      <!-- ===== 步骤 2：构建批量干扰方案队列 ===== -->
      <div class="card batch-step-card" :class="{ collapsed: batchActiveStep !== 2 }">
        <div
          v-if="batchActiveStep !== 2"
          class="bsc-collapsed-bar"
          @click="batchActiveStep = 2"
        >
          <span class="bsc-step-tag">步骤 2 · 干扰方案队列</span>
          <span class="bsc-step-sum">
            已排 <strong>{{ totalConfigCount }}</strong> 组方案 · 共计划 <strong>{{ totalPairsPlanned }}</strong> 组配对实验
          </span>
          <button type="button" class="btn-xs primary">▸ 展开配置</button>
        </div>

        <template v-else>
          <div class="col-head">
            <div style="display: flex; align-items: center; gap: 8px">
              <button type="button" class="btn-xs" @click="batchActiveStep = 1">← 上一步</button>
              <h3>步骤 2 · 干扰方案队列（已排 {{ totalConfigCount }} 组）</h3>
              <span class="rvs-info-dot" :data-hover-tip="`队列仅展示方案名；悬停查看各核参数概况，点击 ▸ 或按 Alt+E 展开逐核图解。`">快捷键 Alt+E</span>
            </div>
            <div class="mini-btns">
              <button
                type="button"
                class="btn-xs primary"
                :disabled="queuedConfigs.length === 0"
                @click="emit('save-queue-scheme')"
              >
                保存至方案库
              </button>
              <button type="button" class="btn-xs" @click="emit('open-scheme-library')">
                方案库 ({{ savedSchemes?.length || 0 }})
              </button>
              <button type="button" class="btn-xs" :disabled="queuedConfigs.length === 0" @click="exportQueueJson">
                导出
              </button>
              <button type="button" class="btn-xs" @click="triggerJsonImport">
                导入
              </button>
              <input
                ref="fileInputRef"
                type="file"
                accept=".json,application/json"
                style="display: none"
                @change="handleJsonFileSelected"
              />
              <button type="button" class="btn-xs danger" :disabled="queuedConfigs.length === 0" @click="setQueue([])">
                清空
              </button>
            </div>
          </div>

          <!-- 紧凑单行参数扫描注入条 -->
          <div class="sweep-box compact-sweep">
            <div class="sweep-params">
              <label>
                干扰程序
                <select v-model="sweepPrimitive">
                  <option value="cache">共享缓存写入干扰</option>
                  <option value="memory">主存连续带宽干扰</option>
                  <option value="row_buffer">DRAM 跨行访问冲突</option>
                  <option value="tlb">TLB 跨页表访问</option>
                  <option value="ss_ptr_chase">随机链表指针访存</option>
                  <option value="bus_coherency">多核原子锁总线争用</option>
                  <option value="tim_duty_mixer">占空比可调混合访存</option>
                  <option value="asm_micro">缓存行强制刷回 (ARM64)</option>
                  <option value="all_basic">四类基础通道全测</option>
                </select>
              </label>
              <label>
                核数
                <select v-model.number="sweepActiveCores">
                  <option v-for="n in bgCoreCount" :key="n" :value="n">{{ n }}核</option>
                </select>
              </label>
              <label>
                <select v-model="appendMode">
                  <option value="append">追加</option>
                  <option value="replace">替换</option>
                </select>
              </label>
              <div class="sweep-inline-pills">
                <button type="button" class="btn-xs" :disabled="generatingSweep" @click="injectSweep('preset_pack')">+常用预设(7)</button>
                <button type="button" class="btn-xs" :disabled="generatingSweep" @click="injectSweep('orthogonal_channels')">+多通道组合({{ bgCoreCount >= 3 ? 10 : 7 }})</button>
                <button type="button" class="btn-xs" :disabled="generatingSweep" @click="injectSweep('core_scaling')">+核数梯度</button>
                <button type="button" class="btn-xs" :disabled="generatingSweep" @click="injectSweep('ws_llc_sweep')">+工作集梯度</button>
                <button type="button" class="btn-xs" :disabled="generatingSweep" @click="injectSweep('stride_sweep')">+步长梯度</button>
                <button type="button" class="btn-xs" :disabled="generatingSweep" @click="injectSweep('duty_sweep')">+占空比梯度</button>
              </div>
            </div>

            <div v-if="(savedSchemes && savedSchemes.length > 0) || completedTuneJobs.length > 0" class="autotune-import-row">
              <template v-if="savedSchemes && savedSchemes.length > 0">
                <span>导入方案：</span>
                <select v-model.number="selectedSavedSchemeId">
                  <option v-for="sc in savedSchemes" :key="sc.id" :value="sc.id">
                    {{ sc.name }}
                  </option>
                </select>
                <button type="button" class="btn-xs primary" @click="importFromSavedScheme">+导入</button>
              </template>
              <template v-if="completedTuneJobs.length > 0">
                <span>调参套件：</span>
                <select v-model.number="selectedTuneJobId">
                  <option v-for="tj in completedTuneJobs" :key="tj.id" :value="tj.id">
                    {{ tj.name }}
                  </option>
                </select>
                <button type="button" class="btn-xs primary" @click="importFromAutoTuneJob">+导入</button>
              </template>
            </div>
          </div>

          <!-- 已排队干扰方案清单（默认仅显示方案名，悬停显示概况，点击 ▸ 或 Alt+E 展开详情） -->
          <div v-if="queuedConfigs.length === 0" class="empty-hint">
            当前队列为空：请点击上方任一扫描按钮注入方案。
          </div>
          <div v-else class="queue-list">
            <div
              v-for="(cfg, idx) in queuedConfigs"
              :key="cfg.id || idx"
              class="q-item-wrap"
              @mouseenter="hoveredBatchTarget = 'q:' + idx"
              @mouseleave="hoveredBatchTarget = null"
            >
              <div
                class="q-item"
                :data-hover-tip="expandedQueueIdx === idx ? '' : (cfg.summary || summarizeInterferers(cfg.interferers))"
                data-hover-pos="left"
              >
                <span class="q-idx">#{{ idx + 1 }}</span>
                <div class="q-body">
                  <input v-model="cfg.label" class="q-label-input" />
                </div>
                <button
                  type="button"
                  class="btn-xs"
                  :class="{ active: expandedQueueIdx === idx }"
                  :title="expandedQueueIdx === idx ? '收起详情 (Alt+E)' : '展开各核详情与单测 (快捷键 Alt+E)'"
                  @click="toggleQueueDiagram(idx, cfg.interferers)"
                >
                  {{ expandedQueueIdx === idx ? '▾' : '▸' }}
                </button>
                <button type="button" class="btn-rm-q" title="移出队列" @click="removeQueueItem(idx)">✕</button>
              </div>

              <div v-if="expandedQueueIdx === idx" class="q-vis-drawer">
                <div class="qvd-tabs">
                  <span class="q-tag">{{ cfg.source_tag || 'MANUAL' }}</span>
                  <span>{{ cfg.summary || summarizeInterferers(cfg.interferers) }}</span>
                  <button
                    type="button"
                    class="btn-xs primary"
                    style="margin-left: auto"
                    @click="emit('apply-config', { interferers: cfg.interferers, label: cfg.label })"
                  >
                    载入逐核实测台 →
                  </button>
                </div>
                <div class="qvd-tabs" style="margin-top: 6px">
                  <span>检视各核机理：</span>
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
                    <div v-else class="idle-core-msg">CPU {{ ic.core_id }} 在该组方案中保持静默 (IDLE)。</div>
                  </template>
                </template>
              </div>
            </div>
          </div>
        </template>
      </div>
    </div>
    </template>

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

        <!-- 清爽批次指标读数带（悬停查看完整配对信息） -->
        <div class="batch-telemetry-bar" v-if="(activeBatchJob.result?.completed_pairs || 0) > 0">
          <div class="bt-cell">
            <span class="bt-lbl">完成配对</span>
            <strong class="bt-val">{{ activeBatchJob.result.completed_pairs }} <small>/ {{ activeBatchJob.result.total_pairs }} 组</small></strong>
            <span class="bt-sub">{{ matrixProgs.length }} 款 × {{ matrixConfigs.length }} 组</span>
          </div>
          <div class="bt-cell" :data-hover-tip="`峰值组合: ${activeBatchJob.result.peak_pair_label || '—'}`">
            <span class="bt-lbl">峰值平均减速比</span>
            <strong class="bt-val">{{ activeBatchJob.result.peak_if?.toFixed(2) || '1.00' }}×</strong>
            <span class="bt-sub">悬停查看峰值配对</span>
          </div>
          <div class="bt-cell hwm">
            <span class="bt-lbl">单轮最大减速比 (Max)</span>
            <strong class="bt-val">{{ activeBatchJob.result.peak_hwm_if?.toFixed(2) || '1.00' }}×</strong>
            <span class="bt-sub">实测最坏单轮倍数</span>
          </div>
          <div class="bt-cell">
            <span class="bt-lbl">截止时限阈值</span>
            <div class="bt-slider">
              <input type="range" min="1.40" max="3.60" step="0.05" v-model.number="batchBudgetMult" />
              <strong>{{ batchBudgetMult.toFixed(2) }}×</strong>
            </div>
          </div>
          <div class="bt-cell" :class="batchBudgetStats.fail === 0 ? 'pass' : 'fail'">
            <span class="bt-lbl">时限达标</span>
            <strong class="bt-val">
              {{ batchBudgetStats.pass }}/{{ batchBudgetStats.total }}
            </strong>
            <span class="bt-sub">
              {{ batchBudgetStats.fail === 0 ? '全部达标' : `${batchBudgetStats.fail} 组超限` }}
            </span>
          </div>
          <div class="bt-cell">
            <span class="bt-lbl">峰值温度</span>
            <strong class="bt-val">{{ activeBatchJob.result.max_temp_c ? `${activeBatchJob.result.max_temp_c}°C` : 'N/A' }}</strong>
            <span class="bt-sub">{{ (activeBatchJob.result.max_temp_c || 0) < 65 ? '< 65°C 安全' : '接近阈值' }}</span>
          </div>
        </div>

        <!-- 批次结果分层标签栏（单视图聚焦 + 支持按需固定多个关联视图同屏对照） -->
        <div class="batch-view-tabs card" v-if="matrixProgs.length > 0">
          <span class="bvt-lbl">结果视图：</span>
          <div
            v-for="tb in [
              { key: 'matrix' as BatchTabKey, label: `二维响应矩阵 (${matrixProgs.length}×${matrixConfigs.length})` },
              { key: 'boxplot' as BatchTabKey, label: '时限余量箱线图' },
              { key: 'charts' as BatchTabKey, label: '参数影响与十类图表' },
              { key: 'table' as BatchTabKey, label: `全量明细与导出 (${activeBatchJob.result.flat_rows?.length || 0})` },
            ]"
            :key="tb.key"
            style="display: inline-flex; border: 1px solid #cbd5e1; border-radius: 3px; overflow: hidden; background: #f8fafc"
          >
            <button
              type="button"
              :class="{ active: batchResultTab === tb.key }"
              style="border: none; border-radius: 0"
              @click="batchResultTab = tb.key"
            >
              {{ tb.label }}
            </button>
            <button
              type="button"
              :title="isBatchTabPinned(tb.key) ? '取消固定对照' : '固定到下方同屏对照'"
              :style="isBatchTabPinned(tb.key) ? 'background: #eaf3f0; color: var(--rvs-accent); border: none; border-left: 1px solid #dbe3ec; padding: 2px 6px; font-size: 10.5px; font-weight: 700; cursor: pointer' : 'background: #ffffff; color: #64748b; border: none; border-left: 1px solid #dbe3ec; padding: 2px 6px; font-size: 10.5px; cursor: pointer'"
              @click.stop="togglePinBatchTab(tb.key)"
            >
              {{ isBatchTabPinned(tb.key) ? '已钉' : '⊕' }}
            </button>
          </div>
          <button
            v-if="pinnedBatchTabs.length > 0"
            type="button"
            style="margin-left: auto"
            @click="pinnedBatchTabs = []"
          >
            清空固定 ({{ pinnedBatchTabs.length }})
          </button>
        </div>

        <!-- 视图 1: M × N 二维争用结果矩阵 -->
        <div
          class="card"
          v-if="(batchResultTab === 'matrix' || isBatchTabPinned('matrix')) && matrixProgs.length > 0 && matrixConfigs.length > 0"
        >
          <div class="mat-head">
            <div style="display: flex; align-items: center; gap: 8px">
              <h3>被测程序 × 干扰配置 减速比矩阵</h3>
              <span class="rvs-info-dot" data-hover-tip="悬停任意单元格查看单核基线、并发均值、P95、最大耗时 Max 与净延迟 ΔT 完整数据；点击程序行可切换箱线图目标。">操作提示</span>
            </div>
            <div class="metric-tabs">
              <span>单元格指标：</span>
              <button type="button" :class="{ active: matrixMetric === 'if_trim' }" @click="matrixMetric = 'if_trim'">
                平均减速比 (×)
              </button>
              <button type="button" :class="{ active: matrixMetric === 'hwm' }" @click="matrixMetric = 'hwm'">
                最大耗时 Max (ms/×)
              </button>
              <button type="button" :class="{ active: matrixMetric === 'p95' }" @click="matrixMetric = 'p95'">
                P95 分位 (ms)
              </button>
              <button type="button" :class="{ active: matrixMetric === 'net_delay' }" @click="matrixMetric = 'net_delay'">
                净延迟 ΔT (+ms)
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

        <!-- 视图 2: 选中受测程序的跨干扰配置箱线分布 (Boxplot) 与 HWM 时限余量视图 -->
        <div class="card" v-if="(batchResultTab === 'boxplot' || isBatchTabPinned('boxplot')) && batchBoxplotSvg">
          <div class="mat-head">
            <div>
              <h3>受测程序跨干扰配置箱线剖面与 HWM 时限余量图</h3>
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

        <!-- 视图 3: 批次实测数据多类型科研图表展示画廊 -->
        <MultiChartGallery
          v-if="(batchResultTab === 'charts' || isBatchTabPinned('charts')) && batchLedgerRows.length > 0"
          :rows="batchLedgerRows"
          initial-chart="param_impact"
          title="批次实验参数影响剖析与十类科研图表台"
        />

        <!-- 视图 4: 扁平化全量 M×N 计时与观测高水位 HWM 明细表 -->
        <div class="card" v-if="(batchResultTab === 'table' || isBatchTabPinned('table')) && (activeBatchJob.result?.flat_rows?.length || 0) > 0">
          <div class="mat-head">
            <div>
              <h3>全批次配对数据明细（共 {{ activeBatchJob.result.flat_rows?.length }} 组）</h3>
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
                    平均减速比 IF {{ flatSortBy === 'if_trim' ? (flatSortDir === 'asc' ? '▲' : '▼') : '' }}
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
.batch-panel { display: flex; flex-direction: column; gap: 0; background: #ffffff; }
.card { background: #ffffff; border: none; border-radius: 0; padding: 14px 22px; box-shadow: none; }

.batch-overview-bar {
  background: #f9fbfd;
  border: none;
  border-bottom: 1px solid #e4eaf0;
  border-radius: 0;
  padding: 10px 22px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.bob-left { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.bob-inline-inp { display: inline-flex; align-items: center; gap: 5px; font-size: 11.8px; font-weight: 600; color: #475569; }
.bob-inline-inp input {
  padding: 4px 8px;
  border: 1px solid transparent;
  border-radius: 4px;
  font-size: 12px;
  background: #edf2f7;
  color: #1e293b;
  transition: background 0.12s, border-color 0.12s;
}
.bob-inline-inp input:focus {
  background: #ffffff;
  border-color: var(--rvs-accent);
  outline: none;
}
.bob-name { width: 252px; }
.sweep-inline-pills { display: inline-flex; gap: 2px; flex-wrap: wrap; }
.compact-sweep { padding: 4px 0 10px; margin-bottom: 6px; gap: 8px; }
.bob-eyebrow { font-family: 'Consolas', monospace; font-size: 10px; font-weight: 700; color: #526071; letter-spacing: 0.6px; margin-bottom: 2px; }
.bob-formula { font-size: 12.8px; color: #334155; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; padding-right: 6px; border-right: 1px solid #dce4ec; }
.bob-formula strong { font-size: 14.5px; color: #1e293b; font-variant-numeric: tabular-nums; }
.bob-formula .mul { margin: 0 6px; color: #64748b; font-weight: 700; }
.rounds-note { font-size: 11.5px; color: #526071; margin-left: 6px; }
.bob-actions { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }

.btn-inst {
  background: transparent;
  border: none;
  color: #475569;
  padding: 5px 9px;
  border-radius: 4px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.12s, color 0.12s;
}
.btn-inst:hover:not(:disabled) { background: #edf2f7; color: #1e293b; }
.btn-inst.accent {
  background: var(--rvs-accent);
  color: #ffffff;
  padding: 6px 14px;
  margin-left: 4px;
  font-weight: 700;
}
.btn-inst.accent:hover:not(:disabled) { background: var(--rvs-accent-hover); color: #ffffff; }
.btn-inst:disabled { opacity: 0.5; cursor: not-allowed; }

.err-banner { background: #fdf3f1; border-bottom: 1px solid #eccbc3; color: #8f3d2b; padding: 8px 22px; font-size: 12.5px; display: flex; justify-content: space-between; align-items: center; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.err-banner button, .ok-banner button { background: none; border: none; cursor: pointer; font-size: 14px; color: inherit; }
.ok-banner { background: #f1f8f6; border-bottom: 1px solid #c7dfd8; color: #2b5a4e; padding: 8px 22px; font-size: 12.5px; display: flex; justify-content: space-between; align-items: center; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }

.builder-grid {
  display: grid;
  grid-template-columns: 1fr 1.16fr;
  gap: 0;
  align-items: stretch;
  border-bottom: 1px solid #e4eaf0;
}
.builder-col {
  padding: 16px 22px 18px;
  background: #ffffff;
}
.builder-col:first-child {
  border-right: 1px solid #e4eaf0;
}
@media (max-width: 1180px) {
  .builder-grid { grid-template-columns: 1fr; }
  .builder-col:first-child { border-right: none; border-bottom: 1px solid #e4eaf0; }
}

.col-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; padding-bottom: 0; border-bottom: none; }
.col-head h3 { font-size: 13.5px; color: #0f172a; font-weight: 700; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; margin-bottom: 0; }
.col-head p { font-size: 11.5px; color: #64748b; }
.col-head code { background: #edf2f7; padding: 1px 5px; border-radius: 3px; font-family: 'Consolas', monospace; color: #0f172a; }
.mini-btns { display: flex; gap: 2px; flex-wrap: wrap; align-items: center; }

.btn-xs {
  background: transparent;
  border: none;
  color: #526273;
  padding: 4px 7px;
  border-radius: 4px;
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.12s, color 0.12s;
}
.btn-xs:hover:not(:disabled) { background: #edf2f7; color: #0f172a; }
.btn-xs.primary, .btn-xs.active { background: #eaf1f6; color: var(--rvs-accent); font-weight: 700; }
.btn-xs.danger { color: #9f3e2e; background: transparent; }
.btn-xs.danger:hover:not(:disabled) { background: #fbeee9; color: #7f2d20; }
.btn-xs:disabled { opacity: 0.45; cursor: not-allowed; }

.cat-strip {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
  margin-bottom: 4px;
  border-bottom: 1px solid #e4eaf0;
}
.cat-strip button {
  background: none;
  border: none;
  border-bottom: 2px solid transparent;
  color: #64748b;
  padding: 6px 0 7px;
  border-radius: 0;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.cat-strip button:hover { color: #1e293b; }
.cat-strip button.active {
  background: none;
  color: #1e293b;
  border-bottom-color: var(--rvs-accent);
}
.cat-strip button.fav-tab { color: #8c621f; }
.cat-strip button.fav-tab.active { color: #7a5212; border-bottom-color: #b88028; }
.btn-xs.fav-btn { color: #8c621f; font-weight: 700; }
.btn-xs.fav-btn:hover { background: #fbf4e6; color: #6e480d; }

.batch-prog-search-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  padding: 6px 0 8px;
  border-bottom: 1px solid #edf2f7;
}
.bps-inp-wrap {
  position: relative;
  flex: 1;
  min-width: 195px;
  display: flex;
  align-items: center;
}
.bps-inp-wrap input {
  width: 100%;
  background: #edf2f7;
  border: 1px solid transparent;
  border-radius: 4px;
  padding: 4px 22px 4px 8px;
  font-size: 11.8px;
  color: #1e293b;
}
.bps-inp-wrap input:focus {
  background: #ffffff;
  border-color: var(--rvs-accent);
  outline: none;
}
.bps-clear {
  position: absolute;
  right: 5px;
  background: none;
  border: none;
  color: #64748b;
  cursor: pointer;
  font-size: 11px;
}
.batch-prog-search-row select {
  background: #edf2f7;
  border: 1px solid transparent;
  border-radius: 4px;
  padding: 4px 7px;
  font-size: 11.5px;
  font-weight: 600;
  color: #334155;
  cursor: pointer;
}
.bps-reset {
  background: none;
  border: none;
  color: var(--rvs-accent);
  font-size: 11.5px;
  font-weight: 700;
  cursor: pointer;
  padding: 2px 4px;
}
.bps-reset:hover { text-decoration: underline; }

.btn-batch-fav {
  background: none;
  border: none;
  font-size: 14px;
  line-height: 1;
  color: #c5d0dc;
  cursor: pointer;
  padding: 0 2px;
}
.btn-batch-fav:hover,
.btn-batch-fav.active {
  color: #c48b2c;
}
.pchk-row.favorited {
  box-shadow: inset 2.5px 0 0 #d6a146;
}
.pchk-tags-row {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
  margin-top: 3px;
}
.btag-sep { color: #cbd5e1; font-size: 10.5px; }
.btag-txt {
  background: none;
  border: none;
  padding: 0 3px;
  border-radius: 2px;
  font-size: 11px;
  color: #64748b;
  cursor: pointer;
}
.btag-txt:hover { color: #0f172a; background: #edf2f7; }
.btag-txt.param { font-family: 'Consolas', 'Microsoft YaHei', sans-serif; color: var(--rvs-accent); font-weight: 700; }
.btag-txt.active { background: var(--rvs-accent); color: #ffffff !important; font-weight: 700; }

.btag-res {
  border: none;
  padding: 1px 6px;
  border-radius: 3px;
  font-size: 10.5px;
  font-weight: 600;
  cursor: pointer;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.btag-res.llc { background: #eaf1f6; color: #2a4e61; }
.btag-res.dram { background: #f8eee9; color: #8f4331; }
.btag-res.tlb { background: #efeef7; color: #524775; }
.btag-res.bw { background: #ebf4f1; color: #2a5c50; }
.btag-res.bus { background: #f4f1e8; color: #6e572b; }
.btag-res.active { box-shadow: inset 0 0 0 1.5px currentColor; font-weight: 700; }

.prog-checklist {
  max-height: 325px;
  overflow-y: auto;
  border: none;
  border-top: 1.5px solid #334155;
  border-bottom: 1.5px solid #334155;
  border-radius: 0;
}
.pchk-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 8px;
  border-bottom: 1px solid #cbd5e1;
  background: #ffffff;
  cursor: pointer;
  transition: background 0.1s;
}
.pchk-row:nth-child(even) { background: #f2f5f9; }
.pchk-row:last-child { border-bottom: none; }
.pchk-row:hover { background: #dfeee8 !important; box-shadow: inset 3px 0 0 var(--rvs-accent); }
.pchk-row.checked { background: #eaf5f1; }
.pchk-main { flex: 1; min-width: 0; }
.pchk-title { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; font-size: 12.5px; color: #0f172a; }
.pchk-sens { font-size: 11px; color: #64748b; margin-top: 1px; }
.chip { background: none; border: none; color: #64748b; padding: 0; font-size: 11px; font-weight: 500; }
.chip.mono { font-family: 'Consolas', monospace; background: none; border: none; color: #64748b; }
.chip.tag-chip { font-family: 'Consolas', 'Microsoft YaHei', sans-serif; background: none; border: none; color: var(--rvs-accent); font-weight: 700; }

.inline-vis-box { margin-top: 10px; padding-top: 10px; border-top: 1px solid #e4eaf0; }
.ivb-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
  font-size: 12px;
  color: #1e293b;
}
.pchk-acts {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  flex-shrink: 0;
}
.btn-xs.edit-jump {
  color: var(--rvs-accent);
  font-weight: 700;
}

.rvs-fold { border: none; background: transparent; border-radius: 0; padding: 6px 0 0; }
.rvs-fold summary { font-size: 12px; color: #475569; cursor: pointer; font-weight: 600; display: flex; align-items: center; gap: 8px; padding: 4px 0; }
.rvs-fold summary:hover { color: #1e293b; }
.adhoc-box { margin-top: 6px; padding-top: 6px; border-top: none; }
.adhoc-title { font-size: 11.5px; font-weight: 700; color: #334155; margin-bottom: 6px; }
.adhoc-title code { font-family: 'Consolas', monospace; background: #edf2f7; padding: 1px 4px; border-radius: 2px; }
.adhoc-form { display: flex; gap: 6px; flex-wrap: wrap; }
.adhoc-form input { background: #edf2f7; border: 1px solid transparent; border-radius: 4px; padding: 5px 8px; font-size: 12px; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.adhoc-form input:focus { background: #ffffff; border-color: var(--rvs-accent); outline: none; }
.adhoc-form .w-name { width: 130px; }
.adhoc-form .w-cmd { flex: 1; min-width: 180px; }
.adhoc-form .w-ws { width: 74px; }
.adhoc-list { margin-top: 6px; display: flex; flex-direction: column; gap: 2px; }
.adhoc-pill { display: flex; align-items: center; gap: 8px; background: transparent; border: none; border-bottom: 1px solid #f1f5f9; padding: 5px 4px; font-size: 11.5px; }
.adhoc-pill code { flex: 1; font-family: 'Consolas', monospace; color: var(--rvs-accent); }
.adhoc-pill button { background: none; border: none; color: #991b1b; cursor: pointer; font-weight: 700; }

.sweep-box {
  background: transparent;
  border: none;
  border-top: 1px solid #e4eaf0;
  border-bottom: 1px solid #cbd5e1;
  border-radius: 0;
  padding: 8px 0;
  margin-bottom: 4px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.sweep-params { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; font-size: 11.5px; font-weight: 600; color: #475569; }
.sweep-params select {
  margin-left: 4px;
  padding: 4px 8px;
  border: 1px solid transparent;
  border-radius: 4px;
  font-size: 11.8px;
  background: #edf2f7;
  color: #0f172a;
}
.sweep-params select:focus { background: #ffffff; border-color: var(--rvs-accent); outline: none; }
.dbf-num-inp { width: 58px; font-family: 'Consolas', monospace; font-weight: 700; font-variant-numeric: tabular-nums; }
.dbf-num-inp.wide { width: 78px; }

.autotune-import-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding-top: 6px; border-top: 1px solid #f1f5f9; font-size: 11.5px; color: #475569; font-weight: 600; }
.autotune-import-row select { flex: 1; min-width: 180px; padding: 4px 8px; border: 1px solid transparent; border-radius: 4px; font-size: 11.8px; background: #edf2f7; color: #1e293b; }

.empty-hint { padding: 20px 12px; text-align: center; font-size: 12px; color: #64748b; background: transparent; border: none; border-bottom: 1px solid #e4eaf0; }

.queue-list {
  max-height: 320px;
  overflow-y: auto;
  border: none;
  border-top: 1.5px solid #334155;
  border-bottom: 1.5px solid #334155;
  border-radius: 0;
}
.q-item-wrap { border-bottom: 1px solid #cbd5e1; background: #ffffff; }
.q-item-wrap:nth-child(even) .q-item { background: #f2f5f9; }
.q-item-wrap:last-child { border-bottom: none; }
.q-item { display: flex; align-items: center; gap: 8px; padding: 7px 8px; background: #ffffff; }
.q-item:hover { background: #dfeee8 !important; box-shadow: inset 3px 0 0 var(--rvs-accent); }
.q-idx { font-family: 'Consolas', monospace; font-size: 11.5px; font-weight: 700; color: #64748b; min-width: 24px; }
.q-tag { font-family: 'Consolas', monospace; font-size: 10.5px; font-weight: 600; background: none; color: #64748b; padding: 0; white-space: nowrap; }
.q-body { flex: 1; min-width: 0; }
.q-label-input { width: 100%; border: 1px solid transparent; background: transparent; font-size: 12.2px; font-weight: 600; color: #0f172a; padding: 2px 6px; border-radius: 4px; }
.q-label-input:hover, .q-label-input:focus { background: #edf2f7; border-color: transparent; outline: none; }
.q-sum { font-family: 'Consolas', monospace; font-size: 10.5px; color: #64748b; padding-left: 4px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.btn-rm-q { background: none; border: none; color: #94a3b8; cursor: pointer; font-size: 12.5px; padding: 2px 4px; }
.btn-rm-q:hover { color: #991b1b; }

.q-vis-drawer { background: #fafcfe; padding: 10px 8px; border-top: 1px solid #edf2f7; }
.qvd-tabs { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; margin-bottom: 8px; font-size: 11.5px; color: #475569; font-weight: 600; border-bottom: 1px solid #e4eaf0; }
.qvd-tabs button { background: none; border: none; border-bottom: 2px solid transparent; padding: 4px 0 6px; font-size: 11.5px; font-family: 'Consolas', monospace; color: #64748b; cursor: pointer; }
.qvd-tabs button.active { color: #1e293b; border-bottom-color: var(--rvs-accent); font-weight: 700; }
.idle-core-msg { padding: 8px 2px; font-size: 11.5px; color: #64748b; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }

.results-zone { display: flex; flex-direction: column; gap: 0; background: #ffffff; }
.history-strip {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  padding: 8px 22px;
  background: #fafcfe;
  border-bottom: 1px solid #e4eaf0;
}
.hs-label { font-size: 11.8px; font-weight: 700; color: #475569; }
.hs-items { display: flex; gap: 14px; flex-wrap: wrap; }
.hs-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: none;
  border: none;
  border-bottom: 2px solid transparent;
  padding: 4px 2px;
  border-radius: 0;
  font-size: 12px;
  color: #64748b;
  cursor: pointer;
  font-weight: 600;
}
.hs-btn:hover { color: #1e293b; }
.hs-btn.active { color: #1e293b; border-bottom-color: var(--rvs-accent); background: none; }
.hs-btn small { font-family: 'Consolas', monospace; opacity: 0.85; }
.hs-btn .rm-x { font-style: normal; margin-left: 3px; opacity: 0.55; }
.hs-btn .rm-x:hover { opacity: 1; color: #dc2626; }
.st-dot { width: 7px; height: 7px; border-radius: 50%; background: #94a3b8; }
.st-dot.running { background: #0284c7; }
.st-dot.completed { background: #2d6a5b; }
.st-dot.failed { background: #dc2626; }
.st-dot.stopped { background: #d97706; }

.prog-card { border-bottom: 1px solid #e4eaf0; background: #f8fbfe; padding: 12px 22px; }
.pc-top { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; font-size: 12.5px; color: #0f172a; }
.pc-meta { margin-left: 10px; font-family: 'Consolas', monospace; font-size: 12px; color: #475569; }
.btn-abort { background: #991b1b; color: #ffffff; border: none; padding: 5px 12px; border-radius: 4px; font-size: 12px; font-weight: 700; cursor: pointer; }
.pbar { height: 5px; background: #e2e8f0; border-radius: 2px; overflow: hidden; }
.pbar-fill { height: 100%; background: var(--rvs-accent); transition: width 0.25s; }

.fail-card { background: #fdf3f1; border-bottom: 1px solid #eccbc3; color: #991b1b; padding: 12px 22px; }
.fail-card h4 { font-size: 13px; margin-bottom: 6px; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.fail-card pre { white-space: pre-wrap; font-family: 'Consolas', monospace; font-size: 11.5px; }
.warn-card { background: #fffbeb; border-bottom: 1px solid #fde68a; color: #92400e; font-size: 12.5px; padding: 10px 22px; }

.batch-telemetry-bar {
  display: grid;
  grid-template-columns: repeat(6, 1fr);
  background: #ffffff;
  border: none;
  border-bottom: 1px solid #e4eaf0;
  padding: 14px 22px;
  gap: 0;
  color: #1f2937;
}
@media (max-width: 1180px) { .batch-telemetry-bar { grid-template-columns: repeat(3, 1fr); row-gap: 12px; } }
@media (max-width: 680px) { .batch-telemetry-bar { grid-template-columns: 1fr; } }
.bt-cell { padding: 0 18px; border-right: 1px solid #eef2f7; display: flex; flex-direction: column; gap: 2px; justify-content: center; background: transparent !important; }
.bt-cell:first-child { padding-left: 0; }
.bt-cell:last-child { border-right: none; }
.bt-lbl { font-size: 11px; font-weight: 600; color: #64748b; }
.bt-val { font-family: 'Consolas', monospace; font-size: 19px; font-weight: 700; color: #0f172a; font-variant-numeric: tabular-nums; }
.bt-val small { font-size: 11.5px; color: #64748b; font-weight: 500; }
.bt-sub { font-size: 10.5px; color: #64748b; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.bt-cell.hwm .bt-val { color: #8f322a; }
.bt-cell.pass .bt-val { color: #2d6658; }
.bt-cell.fail .bt-val { color: #8f322a; }
.bt-slider { display: flex; align-items: center; gap: 6px; margin-top: 2px; }
.bt-slider input[type='range'] { flex: 1; accent-color: var(--rvs-accent); cursor: pointer; height: 4px; }
.bt-slider strong { font-family: 'Consolas', monospace; font-size: 13px; color: var(--rvs-accent); }

.batch-view-tabs {
  display: flex;
  align-items: center;
  gap: 22px;
  flex-wrap: wrap;
  padding: 0 22px;
  background: #ffffff;
  border: none;
  border-bottom: 1px solid #e4eaf0;
}
.batch-view-tabs .bvt-lbl {
  font-size: 11.5px;
  font-weight: 600;
  color: #64748b;
}
.batch-view-tabs button {
  background: none;
  border: none;
  border-bottom: 2px solid transparent;
  color: #64748b;
  padding: 10px 0;
  border-radius: 0;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}
.batch-view-tabs button:hover {
  color: #1e293b;
  background: none;
}
.batch-view-tabs button.active {
  background: none;
  color: #1e293b;
  border-bottom-color: var(--rvs-accent);
}

.row-focused td.sticky-col { background: #f2f7fa !important; box-shadow: inset 3px 0 0 var(--rvs-accent); }
.matrix-tbl tbody tr { cursor: pointer; }
.prog-focus-sel { padding: 4px 10px; border: 1px solid transparent; border-radius: 4px; font-size: 12px; font-weight: 600; color: #0f172a; background: #edf2f7; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.batch-bp-svg { width: 100%; height: auto; display: block; }

.mat-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; }
.mat-head h3 { font-size: 13.5px; color: #0f172a; font-weight: 700; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.mat-head p { font-size: 11.5px; color: #64748b; margin-top: 2px; }
.metric-tabs { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; font-size: 11.5px; font-weight: 600; color: #64748b; }
.metric-tabs button {
  background: none;
  border: none;
  border-bottom: 2px solid transparent;
  color: #64748b;
  padding: 4px 0;
  border-radius: 0;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.metric-tabs button:hover { color: #1e293b; }
.metric-tabs button.active { background: none; border-bottom-color: var(--rvs-accent); color: #1e293b; }

.matrix-scroll, .flat-table-wrap {
  overflow-x: auto;
  border: none;
  border-top: 1.5px solid #334155;
  border-bottom: 1.5px solid #334155;
  border-radius: 0;
}
.matrix-tbl, .flat-tbl { width: 100%; border-collapse: collapse; font-size: 12px; font-variant-numeric: tabular-nums; }
.matrix-tbl th, .matrix-tbl td, .flat-tbl th, .flat-tbl td { border-bottom: 1px solid #cbd5e1; border-right: none; padding: 8px 10px; }
.matrix-tbl thead th, .flat-tbl thead th { background: #e8eef3; border-bottom: 1.5px solid #94a3b8; color: #1e293b; font-weight: 700; text-align: left; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; white-space: nowrap; }
.flat-tbl tbody tr:nth-child(even) { background: #f2f5f9; }
.flat-tbl tbody tr:hover { background: #dfeee8; box-shadow: inset 3px 0 0 var(--rvs-accent); }
.matrix-tbl tbody tr:nth-child(even) td.sticky-col { background: #f2f5f9; }
.matrix-tbl tbody tr:hover td.sticky-col { background: #dfeee8 !important; box-shadow: inset 3px 0 0 var(--rvs-accent); }
.sticky-col { position: sticky; left: 0; background: #ffffff; z-index: 1; min-width: 175px; }
.matrix-tbl thead .sticky-col { background: #e8eef3; z-index: 2; }
.prog-cell { display: flex; justify-content: space-between; align-items: center; gap: 6px; }
.prog-cell small { font-family: 'Consolas', monospace; color: #64748b; }
.th-cfg { font-size: 10.5px; color: var(--rvs-accent); font-family: 'Consolas', monospace; }
.th-sub { font-size: 11px; color: #475569; font-weight: 600; max-width: 130px; overflow: hidden; text-overflow: ellipsis; }
.num { text-align: right; font-family: 'Consolas', monospace; white-space: nowrap; }
.solo-col { background: #fafcfe; color: #475569; }
.sum-row td { background: #fafcfe; border-top: 1px solid #94a3b8; border-bottom: none; }
.hwm-sub { display: block; font-size: 10px; color: #991b1b; }

.export-bar { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.batch-data-org-bar { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; background: transparent; border: none; padding: 0 0 8px; margin-bottom: 6px; font-size: 11.5px; font-weight: 600; color: #475569; }
.bdo-group { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }
.th-sort { cursor: pointer; user-select: none; }
.th-sort:hover { color: #0f172a; }
.filter-inp { padding: 4px 10px; border: 1px solid transparent; border-radius: 4px; background: #edf2f7; font-size: 12px; min-width: 180px; }
.filter-inp:focus { background: #ffffff; border-color: var(--rvs-accent); outline: none; }
.raw-log { background: #0f172a; color: #e2e8f0; padding: 10px 12px; border-radius: 4px; font-family: 'Consolas', monospace; font-size: 11.5px; max-height: 220px; overflow: auto; margin-bottom: 10px; white-space: pre-wrap; }
.flat-table-wrap { max-height: 400px; overflow-y: auto; }
.tag-sm { font-family: 'Consolas', monospace; font-size: 10.5px; font-weight: 600; color: #64748b; margin-right: 4px; }
.hwm-td { color: #8f322a; font-weight: 700; }
.delta-td { color: var(--rvs-accent); }
.sig-badge { font-family: 'Consolas', monospace; font-size: 10.5px; font-weight: 700; color: #94a3b8; }
.sig-badge.pass { color: #2d6658; }

.modal-mask { position: fixed; inset: 0; background: rgba(15, 23, 42, 0.45); display: flex; align-items: center; justify-content: center; z-index: 1000; }
.modal-box { background: #ffffff; border-top: 3px solid var(--rvs-accent); border-radius: 4px; width: 580px; max-width: 94vw; padding: 18px 20px; box-shadow: 0 16px 40px rgba(15, 23, 42, 0.18); }
.mb-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
.mb-head h3 { font-size: 14px; color: #0f172a; }
.mb-head button { background: none; border: none; font-size: 16px; cursor: pointer; }
.scan-row { display: flex; gap: 8px; margin-bottom: 10px; }
.scan-row input { flex: 1; padding: 6px 10px; border: 1px solid transparent; background: #edf2f7; border-radius: 4px; font-family: 'Consolas', monospace; }
.scan-list { max-height: 260px; overflow-y: auto; display: flex; flex-direction: column; }
.scan-item { display: flex; justify-content: space-between; align-items: center; padding: 7px 4px; border-bottom: 1px solid #eef2f7; font-size: 12px; }
.scan-item code { display: block; font-size: 11px; color: #64748b; font-family: 'Consolas', monospace; }
.bob-resync-btn {
  background: none;
  border: none;
  color: var(--rvs-accent);
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
  padding: 0 3px;
}
.batch-step-stack {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 10px;
}
.batch-step-card.collapsed {
  padding: 8px 14px;
}
.bsc-collapsed-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  cursor: pointer;
  font-size: 12.5px;
}
.bsc-step-tag {
  font-weight: 700;
  color: var(--rvs-accent);
}
.bsc-step-tag.done {
  color: var(--rvs-accent);
}
.bsc-step-sum {
  color: #475569;
  flex: 1;
}
.bcompat-pill {
  font-size: 10px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 2px;
}
.bcompat-pill.verified {
  background: #dff7ee;
  color: #0f766e;
}
.bcompat-pill.unverified {
  background: #f1f5f9;
  color: #64748b;
  font-weight: 500;
}
.bcompat-pill.failed {
  background: #fee2e2;
  color: #b91c1c;
}
.bcompat-issue {
  font-size: 10px;
  font-weight: 600;
  padding: 1px 5px;
  border-radius: 3px;
}
.bcompat-issue.info {
  background: #eff6ff;
  color: #1d4ed8;
}
.bcompat-issue.caution {
  background: #fffbeb;
  color: #b45309;
  border: 1px solid #fde68a;
}
.bcompat-issue.blocker {
  background: #fef2f2;
  color: #b91c1c;
  border: 1px solid #fecaca;
}
</style>
