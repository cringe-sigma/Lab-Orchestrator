<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import InterferenceCodeVisualizer from './InterferenceCodeVisualizer.vue'
import HighlightedCodePane from './HighlightedCodePane.vue'
import CodeParamTagsBar from './CodeParamTagsBar.vue'
import GccOptInspector from './GccOptInspector.vue'
import BoardCompatGuideBar from './BoardCompatGuideBar.vue'
import { getPrimitiveParamSpec } from '../utils/primitiveRanges'
import {
  applyTagValuesToCCode,
  buildDefaultTagValues,
  parseCodeParamTags,
} from '../utils/codeParamTags'
import {
  SHARED_RESOURCE_OPTIONS,
  PROG_TYPE_PRESETS,
  filterAndSortPrograms,
  formatCompatHoverTip,
  resolveProgramMeta,
  scanLiveCodeAdaptationIssues,
  sharedResourceTone,
  type CompatFilterPreset,
} from '../utils/programLibraryFilter'
import {
  contentionApi,
  type BoardCompatEnvSummary,
  type BoardCompatSummary,
  type CProgramLibraryItem,
  type AutoTuneJobData,
  type CoreInterfererSpec,
} from '../api/client'

const props = defineProps<{
  boardId: number
  boardName: string
  llcKb: number
  totalCores: number
  initialMode?: string
  initialEditProgKey?: string
  returnTabLabel?: string
}>()

const emit = defineEmits<{
  (e: 'apply-config', payload: { interferers: CoreInterfererSpec[]; label: string }): void
  (
    e: 'send-suite-to-batch',
    payload: {
      suite: Array<{ label: string; interferers: CoreInterfererSpec[] }>
      jobName: string
    },
  ): void
  (
    e: 'save-suite-scheme',
    payload: {
      suite: Array<{ label: string; interferers: CoreInterfererSpec[] }>
      jobName: string
    },
  ): void
  (
    e: 'apply-victim-program',
    payload: {
      key?: string
      name: string
      cCode: string
      workingSetKb: number
      iterations: number
      compileFlags?: string
      tagParams: Record<string, number | string>
    },
  ): void
  (e: 'clear-edit-prog'): void
  (e: 'return-from-edit', savedProgram?: CProgramLibraryItem): void
}>()

// C 程序基准库
const library = ref<CProgramLibraryItem[]>([])
const boardEnv = ref<BoardCompatEnvSummary | null>(null)
const compatSummary = ref<BoardCompatSummary | null>(null)
const compatPreset = ref<CompatFilterPreset>('')
const preflighting = ref(false)
const preflightingSingleKey = ref<string>('')
const preflightToast = ref('')
const selectedKeys = ref<string[]>([])
const activeCategory = ref<string>('全部')
const libLoading = ref(false)
const inspectedLibProgKey = ref<string>('')
const programTagOverrides = ref<Record<string, Record<string, number | string>>>({})
const modalTagPreviewValues = ref<Record<string, number | string>>({})
const showModalCodeDiagram = ref(true)
const modalVisTab = ref<'gcc_opt' | 'cfg'>('gcc_opt')
const expandedSuiteSig = ref<string>('')
const expandedSuiteCoreId = ref<number>(1)
const benchPickerCollapsed = ref(false)
type TuneResultTab = 'top_suite' | 'convergence' | 'heatmap'
const tuneResultTab = ref<TuneResultTab>('top_suite')
const pinnedTuneTabs = ref<TuneResultTab[]>([])

function isTuneTabPinned(k: TuneResultTab): boolean {
  return pinnedTuneTabs.value.includes(k)
}

function togglePinTuneTab(k: TuneResultTab) {
  const idx = pinnedTuneTabs.value.indexOf(k)
  if (idx >= 0) pinnedTuneTabs.value.splice(idx, 1)
  else pinnedTuneTabs.value.push(k)
}

const inspectedLibProg = computed(
  () => library.value.find((p) => p.key === inspectedLibProgKey.value) || null,
)

function getProgTags(p: CProgramLibraryItem) {
  return parseCodeParamTags(p.c_code || '')
}

function getProgTagValues(p: CProgramLibraryItem): Record<string, number | string> {
  const tags = getProgTags(p)
  return buildDefaultTagValues(tags, programTagOverrides.value[p.key])
}

function setProgTagValues(p: CProgramLibraryItem, vals: Record<string, number | string>) {
  programTagOverrides.value = {
    ...programTagOverrides.value,
    [p.key]: vals,
  }
}

function sendLibProgToCpu0(p: CProgramLibraryItem) {
  emit('apply-victim-program', {
    key: p.key,
    name: p.name,
    cCode: p.c_code || '',
    workingSetKb: p.working_set_kb || 1024,
    iterations: p.default_iters || 4,
    compileFlags: p.compile_flags || '-O2',
    tagParams: getProgTagValues(p),
  })
}

function cloneProgWithCurrentTags(p: CProgramLibraryItem) {
  openEditProgModal(p)
  const curVals = getProgTagValues(p)
  newProg.value.c_code = applyTagValuesToCCode(p.c_code || '', curVals)
  modalTagPreviewValues.value = { ...curVals }
}

function insertTagSnippetToModal(tagLine: string) {
  const cur = newProg.value.c_code || ''
  newProg.value.c_code = cur.trim() ? `${tagLine}\n${cur}` : tagLine
}

function toggleInspectLibProg(key: string) {
  inspectedLibProgKey.value = inspectedLibProgKey.value === key ? '' : key
}

function toggleSuiteDiagram(sig: string, interferers: CoreInterfererSpec[]) {
  if (expandedSuiteSig.value === sig) {
    expandedSuiteSig.value = ''
    return
  }
  expandedSuiteSig.value = sig
  const firstActive = interferers.find((x) => x.enabled) || interferers[0]
  expandedSuiteCoreId.value = firstActive?.core_id || 1
}

// 新增或编辑自定义 C 程序弹窗（左右对照模式）
const showAddModal = ref(false)
const editingProgId = ref<number | null>(null)
const refBaselineCode = ref('')
const refBaselineTitle = ref('原始基准代码')
const refTemplateSelect = ref('')
const newProg = ref({
  name: '',
  author: '',
  prog_type: '自定义 C 核心片段',
  category: '自定义基准',
  source_type: 'c_snippet',
  board_path: '',
  compile_flags: '-O2',
  run_args: '',
  working_set_kb: 1024,
  default_iters: 4,
  shared_resources: ['Shared LLC'] as string[],
  extra_tags_text: '',
  sensitivity_tags: '自定义访存程序',
  description: '',
  c_code: `/* vbuf: 缓冲区指针, vlen: 字节大小, checksum: 防死代码消除 */
for (size_t i = 0; i + 64 < vlen; i += 64) {
    vbuf[i] = (uint8_t)(vbuf[i] + 1);
    checksum += vbuf[i];
}`,
})
const addErr = ref('')

// 多维标签检索与收藏过滤状态
const searchQuery = ref('')
const onlyFavorites = ref(false)
const filterSharedRes = ref('')
const filterProgType = ref('')
const filterAuthor = ref('')
const filterParamBucket = ref('')

const favoriteCount = computed(() => library.value.filter((p) => p.is_favorite).length)
const uniqueAuthors = computed(() => {
  const s = new Set<string>()
  library.value.forEach((p) => s.add(resolveProgramMeta(p).author))
  return Array.from(s)
})
const uniqueProgTypes = computed(() => {
  const s = new Set<string>()
  library.value.forEach((p) => s.add(resolveProgramMeta(p).progType))
  return Array.from(s)
})
const hasActiveFilters = computed(
  () =>
    Boolean(searchQuery.value.trim()) ||
    onlyFavorites.value ||
    activeCategory.value !== '全部' ||
    Boolean(compatPreset.value) ||
    Boolean(filterSharedRes.value) ||
    Boolean(filterProgType.value) ||
    Boolean(filterAuthor.value) ||
    Boolean(filterParamBucket.value),
)
const modalLiveParamCount = computed(() => parseCodeParamTags(newProg.value.c_code || '').length)
const modalLiveCompatIssues = computed(() =>
  newProg.value.source_type === 'c_snippet'
    ? scanLiveCodeAdaptationIssues(
        newProg.value.c_code || '',
        newProg.value.working_set_kb || 1024,
        props.llcKb || 1024,
        boardEnv.value?.arch || 'aarch64',
        boardEnv.value?.page_size_b || 4096,
      )
    : [],
)

function resetAllFilters() {
  searchQuery.value = ''
  onlyFavorites.value = false
  activeCategory.value = '全部'
  compatPreset.value = ''
  filterSharedRes.value = ''
  filterProgType.value = ''
  filterAuthor.value = ''
  filterParamBucket.value = ''
}

function toggleModalSharedResource(resName: string) {
  const list = newProg.value.shared_resources
  if (list.includes(resName)) {
    if (list.length > 1) {
      newProg.value.shared_resources = list.filter((x) => x !== resName)
    }
  } else {
    newProg.value.shared_resources = [...list, resName]
  }
}

async function toggleProgramFavorite(p: CProgramLibraryItem) {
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
    bannerError.value = `更新收藏状态失败：${err.response?.data?.detail || err.message}`
  }
}

function selectFavoritePrograms() {
  const favs = library.value.filter((p) => p.is_favorite).map((p) => p.key)
  if (favs.length > 0) {
    selectedKeys.value = favs
  }
}

function toggleTagFilter(kind: 'res' | 'type' | 'author' | 'param', val: string) {
  if (kind === 'res') filterSharedRes.value = filterSharedRes.value === val ? '' : val
  else if (kind === 'type') filterProgType.value = filterProgType.value === val ? '' : val
  else if (kind === 'author') filterAuthor.value = filterAuthor.value === val ? '' : val
  else if (kind === 'param') filterParamBucket.value = filterParamBucket.value === val ? '' : val
}

// 板端目录自动扫描弹窗
const showScanModal = ref(false)
const scanDir = ref('~')
const scanning = ref(false)
const scannedFiles = ref<Array<{ name: string; path: string; source_type: string; label: string }>>([])
const scanErr = ref('')

// 自动调参配置与动态意图命名
const jobName = ref('待配置自动调参实验')
const tuneNameManuallyEdited = ref(false)
const tuneFilterOpen = ref(false)
const expandedTuneProgKeys = ref<Record<string, boolean>>({})
const hoveredTuneTarget = ref<string | null>(null)
const tuneMode = ref<string>(props.initialMode || 'mucotest_suite')
const budget = ref<number>(12)
const suiteSizeK = ref<number>(6)
const roundsPerEval = ref<number>(2)

const TUNE_MODE_INTENT_SHORT: Record<string, string> = {
  mucotest_suite: '最坏干扰搜索',
  tim_channel_mixer: '通道干扰对比',
  polyrhythm_ga: '满载峰值干扰搜索',
  slow_steady_sa: '尾延迟干扰搜索',
  peak_slowdown: '最大减速搜索',
}

const selectedTuneProgShortNames = computed(() =>
  library.value
    .filter((p) => selectedKeys.value.includes(p.key))
    .map((p) => p.name.split(' ')[0]),
)

const autoTuneJobName = computed(() => {
  const names = selectedTuneProgShortNames.value
  const modeTxt = TUNE_MODE_INTENT_SHORT[tuneMode.value] || '最坏干扰搜索'
  const k = Math.min(suiteSizeK.value || 6, budget.value || 12)
  if (names.length === 0) return `待选程序 · ${modeTxt}(前${k}组)`
  if (names.length === 1) return `${names[0]} · ${modeTxt}(前${k}组)`
  return `${names[0]}等${names.length}程序 · ${modeTxt}(前${k}组)`
})

watch(
  autoTuneJobName,
  (nextName) => {
    if (!tuneNameManuallyEdited.value) {
      jobName.value = nextName
    }
  },
  { immediate: true },
)

function resyncTuneJobName() {
  tuneNameManuallyEdited.value = false
  jobName.value = autoTuneJobName.value
}

function toggleTuneProgDetail(progKey: string) {
  expandedTuneProgKeys.value = {
    ...expandedTuneProgKeys.value,
    [progKey]: !expandedTuneProgKeys.value[progKey],
  }
}

function onTuneKeydown(ev: KeyboardEvent) {
  const tag = (ev.target as HTMLElement | null)?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return
  if (ev.altKey && ev.code === 'KeyE' && hoveredTuneTarget.value) {
    ev.preventDefault()
    const tgt = hoveredTuneTarget.value
    if (tgt.startsWith('prog:')) {
      toggleTuneProgDetail(tgt.slice(5))
    } else if (tgt.startsWith('suite:')) {
      const sig = tgt.slice(6)
      const cfg = activeJob.value?.result?.top_suite?.find((c: any) => c.sig === sig)
      if (cfg) toggleSuiteDiagram(cfg.sig, cfg.interferers)
    }
  }
}

watch(
  () => props.initialMode,
  (m) => {
    if (m) tuneMode.value = m
  },
)

// 调参任务状态
const jobs = ref<AutoTuneJobData[]>([])
const activeJob = ref<AutoTuneJobData | null>(null)
const starting = ref(false)
const stopping = ref(false)
const bannerError = ref('')

let pollTimer: ReturnType<typeof setInterval> | null = null

const categories = computed(() => {
  const set = new Set<string>(['全部'])
  library.value.forEach((p) => set.add(p.category))
  return Array.from(set)
})

const filteredPrograms = computed(() =>
  filterAndSortPrograms(library.value, {
    query: searchQuery.value,
    onlyFavorites: onlyFavorites.value,
    category: activeCategory.value,
    sharedResource: filterSharedRes.value,
    progType: filterProgType.value,
    author: filterAuthor.value,
    paramBucket: filterParamBucket.value,
    compatPreset: compatPreset.value,
    favoritesFirst: true,
  }),
)

const primDotColor: Record<string, string> = {
  cache: '#2f5568',
  memory: '#4b768c',
  row_buffer: '#b8624b',
  tlb: '#675c87',
  ss_ptr_chase: '#87653e',
  bus_coherency: '#3d6d78',
  tim_duty_mixer: '#386b5e',
  hetero: '#386b5e',
}

const convHoverStep = ref<number | null>(null)
const convHoverSvgY = ref<number | null>(null)

// 调参收敛曲线 SVG 计算 (含二维十字准星 X=评估序号, Y=减速比)
const convergenceSvg = computed(() => {
  const hist = activeJob.value?.result?.history || []
  if (hist.length === 0) return null
  const W = 580
  const H = 215
  const padL = 46
  const padR = 18
  const padT = 20
  const padB = 32
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const totalB = Math.max(hist.length, activeJob.value?.budget || hist.length)
  let minY = 0.95
  let maxY = 1.4
  for (const pt of hist) {
    maxY = Math.max(maxY, pt.geo_slowdown, pt.best_so_far)
  }
  maxY = maxY * 1.08

  const xOf = (evalIdx: number) =>
    totalB <= 1 ? padL + innerW / 2 : padL + ((evalIdx - 1) / (totalB - 1)) * innerW
  const yOf = (val: number) => padT + innerH - ((Math.max(minY, val) - minY) / (maxY - minY)) * innerH

  const bestPath = hist
    .map((pt, i) => `${i === 0 ? 'M' : 'L'}${xOf(pt.eval_index).toFixed(1)},${yOf(pt.best_so_far).toFixed(1)}`)
    .join(' ')

  const stageSplitIdx = hist.findIndex((pt) => pt.stage?.includes('Stage 2') || pt.stage?.includes('阶段2'))
  const splitX = stageSplitIdx > 0 ? xOf(hist[stageSplitIdx].eval_index) : null

  const dots = hist.map((pt) => ({
    ...pt,
    cx: xOf(pt.eval_index),
    cy: yOf(pt.geo_slowdown),
    cyBest: yOf(pt.best_so_far),
    color: primDotColor[pt.dominant_primitive] || '#64748b',
  }))

  const yTicks = [0, 0.33, 0.66, 1].map((r) => ({
    y: padT + innerH - r * innerH,
    label: (minY + r * (maxY - minY)).toFixed(2) + '×',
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

  if (convHoverStep.value !== null && dots.length > 0) {
    const idx = Math.min(dots.length - 1, Math.max(0, convHoverStep.value))
    const d = dots[idx]
    const rawPts = [
      { id: 'best', label: '最优包络', yFmt: `${d.best_so_far.toFixed(2)}×`, cy: d.cyBest, color: '#0f172a' },
      { id: 'cur', label: `候选(${d.dominant_primitive})`, yFmt: `${d.geo_slowdown.toFixed(2)}×`, cy: d.cy, color: d.color },
    ]
    const vy = convHoverSvgY.value ?? d.cy
    const best = Math.abs(rawPts[1].cy - vy) < Math.abs(rawPts[0].cy - vy) ? rawPts[1] : rawPts[0]
    const points = rawPts.map((p) => ({ ...p, isPrimary: p.id === best.id }))
    const boxW = 168
    const boxH = 50
    const boxX = d.cx + 10 + boxW > W - padR ? Math.max(padL + 4, d.cx - boxW - 10) : d.cx + 10
    const boxY = Math.min(padT + innerH - boxH - 3, Math.max(padT + 3, best.cy - boxH / 2))
    crosshair = {
      cx: d.cx,
      cy: best.cy,
      color: best.color,
      xHeader: `评估步次 X = #${d.eval_index}`,
      boxX,
      boxY,
      boxW,
      boxH,
      points,
    }
  }

  return { W, H, padL, padR, padT, padB, innerW, innerH, bestPath, splitX, dots, yTicks, totalB, crosshair }
})

function onConvMove(ev: MouseEvent) {
  if (!convergenceSvg.value) return
  const svg = ev.currentTarget as SVGSVGElement
  const rect = svg.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  const vx = ((ev.clientX - rect.left) / rect.width) * convergenceSvg.value.W
  const vy = ((ev.clientY - rect.top) / rect.height) * convergenceSvg.value.H
  if (vx < convergenceSvg.value.padL || vx > convergenceSvg.value.W - convergenceSvg.value.padR) {
    convHoverStep.value = null
    convHoverSvgY.value = null
    return
  }
  let bestIdx = 0
  let bestDist = Infinity
  convergenceSvg.value.dots.forEach((d, idx) => {
    const dist = Math.abs(d.cx - vx)
    if (dist < bestDist) {
      bestDist = dist
      bestIdx = idx
    }
  })
  convHoverStep.value = bestIdx
  convHoverSvgY.value = vy
}

function onConvLeave() {
  convHoverStep.value = null
  convHoverSvgY.value = null
}

function heatCellStyle(slowdown: number): Record<string, string> {
  // 学术雾青灰顺序热力色阶（对齐论文图表低饱和对比度）
  const clamped = Math.max(0, Math.min(1, (slowdown - 1.0) / 0.95))
  if (clamped < 0.12) {
    return { background: '#f5f7f9', color: '#566473' }
  }
  if (clamped < 0.45) {
    return { background: '#e8f0f4', color: '#2f5568', fontWeight: '700' }
  }
  if (clamped < 0.75) {
    return { background: '#d4e4ec', color: '#234252', fontWeight: '700' }
  }
  return { background: '#f4dfd8', color: '#8f3f2b', fontWeight: '800' }
}

const jumpedFromOtherTab = ref(false)

function tryOpenRequestedEditProg() {
  const reqKey = (props.initialEditProgKey || '').trim()
  if (!reqKey || library.value.length === 0) return
  benchPickerCollapsed.value = false
  if (reqKey === '__new__') {
    jumpedFromOtherTab.value = Boolean(props.returnTabLabel)
    openCreateProgModal()
    emit('clear-edit-prog')
    return
  }
  const found = library.value.find((p) => p.key === reqKey)
  if (found) {
    jumpedFromOtherTab.value = Boolean(props.returnTabLabel)
    openEditProgModal(found)
    emit('clear-edit-prog')
  }
}

watch(
  () => props.initialEditProgKey,
  (val) => {
    if (val) tryOpenRequestedEditProg()
  },
)

async function loadLibrary() {
  libLoading.value = true
  try {
    const res = await contentionApi.listCLibrary(props.boardId || undefined)
    library.value = res.data.programs
    boardEnv.value = res.data.board_env || null
    compatSummary.value = res.data.compat_summary || null
    if (selectedKeys.value.length === 0) {
      selectRecommendedSet()
    }
    tryOpenRequestedEditProg()
  } catch (err: any) {
    bannerError.value = `加载 C 程序库失败：${err.response?.data?.detail || err.message}`
  } finally {
    libLoading.value = false
  }
}

async function handleRunPreflight(targetKeys?: string[]) {
  if (!props.boardId) {
    bannerError.value = '请先在顶部选定在线开发板再执行适配预检'
    return
  }
  bannerError.value = ''
  if (targetKeys && targetKeys.length === 1) {
    preflightingSingleKey.value = targetKeys[0]
  } else {
    preflighting.value = true
  }
  try {
    const res = await contentionApi.preflightBoardPrograms(props.boardId, targetKeys)
    library.value = res.data.programs
    boardEnv.value = res.data.board_env
    compatSummary.value = res.data.compat_summary
    const pf = res.data.preflight
    preflightToast.value = `✓ ${pf.board_name} 实板预检完成：通过 ${pf.verified_count}/${pf.probed_count} 款${pf.failed_count > 0 ? `，异常 ${pf.failed_count} 款` : ''}`
    setTimeout(() => {
      preflightToast.value = ''
    }, 5000)
  } catch (err: any) {
    bannerError.value = `实板适配预检失败：${err.response?.data?.detail || err.message}`
  } finally {
    preflighting.value = false
    preflightingSingleKey.value = ''
  }
}

function applyGuidedSelection(keys: string[], label: string) {
  selectedKeys.value = [...keys]
  preflightToast.value = `✓ 已按「${label}」为您选定 ${keys.length} 款最适配受测程序`
  setTimeout(() => {
    preflightToast.value = ''
  }, 4000)
}

async function loadJobs() {
  try {
    const res = await contentionApi.listAutoTuneJobs(props.boardId || undefined)
    jobs.value = res.data
    if (!activeJob.value && jobs.value.length > 0) {
      const detail = await contentionApi.getAutoTuneJob(jobs.value[0].id)
      activeJob.value = detail.data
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
  const running =
    jobs.value.some((j) => j.status === 'running') ||
    (activeJob.value && !activeJob.value.is_demo && activeJob.value.status === 'running')
  if (!running) {
    stopPolling()
    return
  }
  if (pollTimer) return
  pollTimer = setInterval(async () => {
    const ids = new Set<number>()
    jobs.value.forEach((j) => {
      if (j.status === 'running') ids.add(j.id)
    })
    if (activeJob.value && !activeJob.value.is_demo && activeJob.value.status === 'running') {
      ids.add(activeJob.value.id)
    }
    if (ids.size === 0) {
      stopPolling()
      return
    }
    try {
      for (const id of ids) {
        const res = await contentionApi.getAutoTuneJob(id)
        const idx = jobs.value.findIndex((x) => x.id === id)
        if (idx !== -1) jobs.value[idx] = res.data
        if (activeJob.value?.id === id && !activeJob.value.is_demo) {
          activeJob.value = res.data
        }
      }
    } catch (err: any) {
      stopPolling()
      bannerError.value = `同步调参进度失败：${err.response?.data?.detail || err.message}（已停止重试）`
    }
  }, 1500)
}

watch(
  () => props.boardId,
  () => {
    loadLibrary()
    if (props.boardId) loadJobs()
  },
)

onMounted(async () => {
  window.addEventListener('keydown', onTuneKeydown)
  await loadLibrary()
  await loadJobs()
})

onUnmounted(() => {
  window.removeEventListener('keydown', onTuneKeydown)
  stopPolling()
})

function toggleProgram(key: string) {
  const idx = selectedKeys.value.indexOf(key)
  if (idx >= 0) selectedKeys.value.splice(idx, 1)
  else selectedKeys.value.push(key)
}

function selectRecommendedSet() {
  selectedKeys.value = library.value.filter((p) => p.recommended_train).map((p) => p.key)
}

function selectAllVisible() {
  const set = new Set(selectedKeys.value)
  filteredPrograms.value.forEach((p) => set.add(p.key))
  selectedKeys.value = Array.from(set)
}

function openCreateProgModal() {
  editingProgId.value = null
  addErr.value = ''
  const firstBuiltin = library.value.find((x) => x.c_code?.trim())
  const initRef =
    firstBuiltin?.c_code ||
    `/* vbuf: 缓冲区指针, vlen: 字节大小, checksum: 防死代码消除 */
for (size_t i = 0; i + 64 < vlen; i += 64) {
    vbuf[i] = (uint8_t)(vbuf[i] + 1);
    checksum += vbuf[i];
}`
  refBaselineCode.value = initRef
  refBaselineTitle.value = firstBuiltin ? `参考模板：${firstBuiltin.name}` : '标准访存循环模板'
  refTemplateSelect.value = firstBuiltin?.key || ''
  let currentUserLabel = ''
  try {
    const uObj = JSON.parse(localStorage.getItem('user') || '{}')
    currentUserLabel = uObj.display_name || uObj.username || ''
  } catch {}
  newProg.value = {
    name: '',
    author: currentUserLabel,
    prog_type: '自定义 C 核心片段',
    category: '自定义基准',
    source_type: 'c_snippet',
    board_path: '',
    compile_flags: '-O2',
    run_args: '',
    working_set_kb: firstBuiltin?.working_set_kb || 1024,
    default_iters: firstBuiltin?.default_iters || 4,
    shared_resources: ['Shared LLC'],
    extra_tags_text: '',
    sensitivity_tags: '自定义访存程序',
    description: '',
    c_code: initRef,
  }
  showAddModal.value = true
}

function openEditProgModal(p: CProgramLibraryItem) {
  addErr.value = ''
  editingProgId.value = !p.is_builtin && p.id ? p.id : null
  const validTypes = ['c_snippet', 'full_c_file', 'board_binary']
  const normSourceType = validTypes.includes(p.source_type) ? p.source_type : 'c_snippet'
  const origCode = p.c_code || ''
  const meta = resolveProgramMeta(p)
  let currentUserLabel = ''
  try {
    const uObj = JSON.parse(localStorage.getItem('user') || '{}')
    currentUserLabel = uObj.display_name || uObj.username || ''
  } catch {}
  refBaselineCode.value = origCode
  refBaselineTitle.value = p.is_builtin ? `内置原版：${p.name}` : `修改前原稿：${p.name}`
  refTemplateSelect.value = p.key
  newProg.value = {
    name: p.is_builtin ? `${p.name.split(' ')[0]}_custom` : p.name,
    author: p.is_builtin ? currentUserLabel || meta.author : meta.author,
    prog_type: meta.progType,
    category: p.category || '自定义基准',
    source_type: normSourceType,
    board_path: p.board_path || '',
    compile_flags: p.compile_flags || '-O2',
    run_args: p.run_args || '',
    working_set_kb: p.working_set_kb || 1024,
    default_iters: p.default_iters || 4,
    shared_resources: [...meta.sharedResources],
    extra_tags_text: meta.extraTags.join(', '),
    sensitivity_tags: p.sensitivity_tags || '定制访存基准',
    description: p.description || '',
    c_code: origCode,
  }
  showAddModal.value = true
}

function onSwitchRefTemplate() {
  const found = library.value.find((x) => x.key === refTemplateSelect.value)
  if (found && found.c_code) {
    refBaselineCode.value = found.c_code
    refBaselineTitle.value = `对照基准：${found.name}`
  }
}

const sideBySideDiff = computed(() => {
  const leftArr = (refBaselineCode.value || '').split('\n')
  const rightArr = (newProg.value.c_code || '').split('\n')
  const rightSet = new Set(rightArr.map((l) => l.trim()).filter(Boolean))
  let changed = 0
  const maxLen = Math.max(leftArr.length, rightArr.length)
  for (let i = 0; i < maxLen; i++) {
    if ((leftArr[i] ?? '') !== (rightArr[i] ?? '')) changed++
  }
  const leftDecorated = leftArr.map((txt, idx) => ({
    num: idx + 1,
    text: txt,
    diff: (rightArr[idx] ?? '') !== txt,
    removed: Boolean(txt.trim()) && !rightSet.has(txt.trim()),
  }))
  return {
    leftDecorated,
    leftCount: leftArr.length,
    rightCount: rightArr.length,
    changedLines: changed,
  }
})

async function handleSaveCustomProg(returnAfterSave = false) {
  addErr.value = ''
  clampModalProgParams()
  const payload = {
    ...newProg.value,
    shared_resources: newProg.value.shared_resources,
    extra_tags: newProg.value.extra_tags_text,
    sensitivity_tags:
      newProg.value.shared_resources.length > 0
        ? newProg.value.shared_resources.join(' · ')
        : newProg.value.sensitivity_tags,
  }
  try {
    const res = editingProgId.value
      ? await contentionApi.updateCProgram(editingProgId.value, payload)
      : await contentionApi.addCProgram(payload)
    library.value = res.data.programs
    if (!selectedKeys.value.includes(res.data.key)) {
      selectedKeys.value.push(res.data.key)
    }
    const savedItem = library.value.find((p) => p.key === res.data.key)
    showAddModal.value = false
    editingProgId.value = null
    if (returnAfterSave) {
      jumpedFromOtherTab.value = false
      emit('return-from-edit', savedItem)
    }
  } catch (err: any) {
    addErr.value = err.response?.data?.detail || '保存程序失败'
  }
}

async function handleRemoveCustomProg(item: CProgramLibraryItem) {
  if (!item.id) return
  if (!confirm(`确定从程序库移除 "${item.name}" 吗？`)) return
  try {
    await contentionApi.deleteCProgram(item.id)
    library.value = library.value.filter((p) => p.key !== item.key)
    selectedKeys.value = selectedKeys.value.filter((k) => k !== item.key)
  } catch (err: any) {
    bannerError.value = err.response?.data?.detail || '移除失败'
  }
}

async function handleScanBoard() {
  if (!props.boardId) return
  scanErr.value = ''
  scanning.value = true
  scannedFiles.value = []
  try {
    const res = await contentionApi.scanBoardDir(props.boardId, scanDir.value)
    scannedFiles.value = res.data.files
  } catch (err: any) {
    scanErr.value = err.response?.data?.detail || '扫描目录失败（单次快速失败，未重试）'
  } finally {
    scanning.value = false
  }
}

async function adoptScannedFile(f: { name: string; path: string; source_type: string }) {
  try {
    const res = await contentionApi.addCProgram({
      name: f.name,
      category: '板端扫描导入',
      source_type: f.source_type,
      board_path: f.path,
      compile_flags: '-O2',
      working_set_kb: 1024,
      default_iters: 1,
      sensitivity_tags: f.source_type === 'full_c_file' ? '板端 .c 源码' : '板端二进制',
      description: `导入自开发板路径 ${f.path}`,
    })
    library.value = res.data.programs
    if (!selectedKeys.value.includes(res.data.key)) {
      selectedKeys.value.push(res.data.key)
    }
    scannedFiles.value = scannedFiles.value.filter((x) => x.path !== f.path)
  } catch (err: any) {
    scanErr.value = err.response?.data?.detail || '导入失败'
  }
}

function clampTuneParams() {
  const b = Number(budget.value)
  budget.value = Number.isFinite(b) ? Math.min(80, Math.max(6, Math.round(b))) : 12
  const k = Number(suiteSizeK.value)
  suiteSizeK.value = Number.isFinite(k)
    ? Math.min(20, budget.value, Math.max(2, Math.round(k)))
    : Math.min(6, budget.value)
  const r = Number(roundsPerEval.value)
  roundsPerEval.value = Number.isFinite(r) ? Math.min(6, Math.max(1, Math.round(r))) : 2
}

function clampModalProgParams() {
  const ws = Number(newProg.value.working_set_kb)
  newProg.value.working_set_kb = Number.isFinite(ws)
    ? Math.min(65536, Math.max(32, Math.round(ws)))
    : 1024
  const it = Number(newProg.value.default_iters)
  newProg.value.default_iters = Number.isFinite(it)
    ? Math.min(500, Math.max(1, Math.round(it)))
    : 4
}

const searchablePrimSpecs = computed(() =>
  [
    'cache',
    'memory',
    'row_buffer',
    'tlb',
    'ss_ptr_chase',
    'bus_coherency',
    'tim_duty_mixer',
    'asm_micro',
  ].map((k) => getPrimitiveParamSpec(k, props.llcKb)),
)

async function handleStartAutoTune() {
  if (!props.boardId) {
    bannerError.value = '请先选择目标开发板'
    return
  }
  if (selectedKeys.value.length === 0) {
    bannerError.value = '请至少勾选 1 款 C 程序基准作为调参目标'
    return
  }
  clampTuneParams()
  bannerError.value = ''
  starting.value = true
  try {
    const res = await contentionApi.startAutoTune({
      name: jobName.value.trim() || 'C程序库多核自动调参',
      board_id: props.boardId,
      program_keys: selectedKeys.value,
      mode: tuneMode.value,
      budget: budget.value,
      suite_size_k: Math.min(suiteSizeK.value, budget.value),
      rounds_per_eval: roundsPerEval.value,
      program_tag_overrides: programTagOverrides.value,
    })
    jobs.value.unshift(res.data)
    activeJob.value = res.data
    benchPickerCollapsed.value = true
    ensurePolling()
  } catch (err: any) {
    bannerError.value = `启动自动调参失败：${err.response?.data?.detail || err.message}`
  } finally {
    starting.value = false
  }
}

async function handleStopAutoTune() {
  if (!activeJob.value || activeJob.value.is_demo) return
  stopping.value = true
  try {
    const res = await contentionApi.stopAutoTune(activeJob.value.id)
    activeJob.value = res.data
    const idx = jobs.value.findIndex((j) => j.id === res.data.id)
    if (idx !== -1) jobs.value[idx] = res.data
  } catch (err: any) {
    bannerError.value = `停止失败：${err.response?.data?.detail || err.message}`
  } finally {
    stopping.value = false
  }
}

// 免硬件一键回放所选 C 程序库的批量注入与自动调参全过程（动态适配当前已勾选/自定义编辑的 C 程序）
function loadAutoTuneShowcaseDemo() {
  const chosen = library.value.filter((p) => selectedKeys.value.includes(p.key)).slice(0, 6)
  const fallbackProgs = [
    { key: 'builtin:disparity_sad', name: '双目视差滑窗计算 (disparity_sad)', category: '视觉与图像处理', working_set_kb: 1024, solo_ms: 11.73 },
    { key: 'builtin:kalman_gemm', name: '状态估计矩阵乘法 (kalman_gemm)', category: '控制与信号处理', working_set_kb: 768, solo_ms: 8.42 },
    { key: 'builtin:bfs_csr_traverse', name: '稀疏图广度遍历 (bfs_csr_traverse)', category: '图计算与指针寻址', working_set_kb: 2048, solo_ms: 15.6 },
    { key: 'builtin:hash_page_probe', name: '跨页哈希表随机探测 (hash_page_probe)', category: '数据库与页式存储', working_set_kb: 4096, solo_ms: 14.15 },
  ]
  const demoProgs =
    chosen.length > 0
      ? chosen.map((p, idx) => ({
          key: p.key,
          name: p.name,
          category: p.category,
          working_set_kb: p.working_set_kb,
          solo_ms: Number((9.2 + (p.working_set_kb / 512) * 1.65 + idx * 1.1).toFixed(2)),
        }))
      : fallbackProgs

  const mkCores = (p1: string, w1: number, s1: number, m1: string, p2?: string, w2?: number, s2?: number, m2?: string, p3?: string, w3?: number, s3?: number, m3?: string): CoreInterfererSpec[] => [
    { core_id: 1, enabled: true, primitive: p1, working_set_kb: w1, stride_bytes: s1, access_mode: m1, custom_c_code: '' },
    { core_id: 2, enabled: !!p2, primitive: p2 || 'cache', working_set_kb: w2 || 1024, stride_bytes: s2 || 64, access_mode: m2 || 'write', custom_c_code: '' },
    { core_id: 3, enabled: !!p3, primitive: p3 || 'tlb', working_set_kb: w3 || 2048, stride_bytes: s3 || 4096, access_mode: m3 || 'read_write', custom_c_code: '' },
  ]

  const primShortMap: Record<string, string> = {
    cache: '缓存写入',
    memory: '内存带宽',
    row_buffer: 'DRAM跨行',
    tlb: 'TLB跨页',
    ss_ptr_chase: '随机指针',
    bus_coherency: '原子锁争用',
    tim_duty_mixer: '占空比访存',
    asm_micro: '缓存行刷回',
  }

  const baseProfiles = [
    { pr: 'cache', act: 3, base: [1.74, 1.62, 1.38, 1.29, 1.68, 1.55], cores: mkCores('cache', 1024, 64, 'write', 'cache', 1024, 64, 'write', 'cache', 1024, 64, 'write'), st: '阶段1: 多通道分组演化' },
    { pr: 'memory', act: 3, base: [1.51, 1.35, 1.66, 1.44, 1.59, 1.48], cores: mkCores('memory', 2048, 64, 'write', 'memory', 2048, 64, 'write', 'memory', 2048, 64, 'read'), st: '阶段1: 多通道分组演化' },
    { pr: 'row_buffer', act: 3, base: [1.46, 1.28, 1.98, 1.61, 1.77, 1.63], cores: mkCores('row_buffer', 2048, 8192, 'random', 'row_buffer', 2048, 16384, 'random', 'row_buffer', 2048, 8192, 'random'), st: '阶段1: 多通道分组演化' },
    { pr: 'tlb', act: 3, base: [1.25, 1.19, 1.49, 2.08, 1.86, 1.52], cores: mkCores('tlb', 4096, 4096, 'read_write', 'tlb', 2048, 4096, 'write', 'tlb', 4096, 4096, 'read_write'), st: '阶段1: 多通道分组演化' },
    { pr: 'ss_ptr_chase', act: 3, base: [1.82, 1.69, 1.94, 1.88, 1.93, 1.79], cores: mkCores('ss_ptr_chase', 2048, 64, 'read_write', 'row_buffer', 2048, 8192, 'random', 'tlb', 2048, 4096, 'read_write'), st: '阶段1: 第 1 代交叉演化' },
    { pr: 'hetero', act: 3, base: [1.68, 1.54, 2.04, 1.79, 1.85, 1.71], cores: mkCores('bus_coherency', 512, 64, 'read_write', 'row_buffer', 2048, 16384, 'random', 'cache', 1024, 256, 'write'), st: '阶段1: 第 1 代交叉演化' },
    { pr: 'hetero', act: 3, base: [1.91, 1.77, 2.12, 2.05, 2.02, 1.89], cores: mkCores('cache', 1024, 64, 'write', 'row_buffer', 2048, 16384, 'random', 'tlb', 4096, 4096, 'write'), st: '阶段1: 第 2 代交叉演化' },
    { pr: 'tim_duty_mixer', act: 2, base: [1.42, 1.37, 1.31, 1.26, 1.44, 1.33], cores: mkCores('tim_duty_mixer', 2048, 4096, 'read_write', 'memory', 2048, 64, 'read'), st: '阶段1: 第 2 代交叉演化' },
    { pr: 'cache', act: 1, base: [1.19, 1.16, 1.12, 1.09, 1.22, 1.15], cores: mkCores('cache', 512, 64, 'write'), st: '阶段2: 未饱和单参数对比采样' },
    { pr: 'cache', act: 1, base: [1.34, 1.27, 1.29, 1.22, 1.37, 1.28], cores: mkCores('cache', 2048, 64, 'write'), st: '阶段2: 未饱和单参数对比采样' },
    { pr: 'row_buffer', act: 2, base: [1.38, 1.24, 1.76, 1.48, 1.62, 1.41], cores: mkCores('row_buffer', 2048, 8192, 'random', 'cache', 512, 64, 'write'), st: '阶段2: 未饱和单参数对比采样' },
    { pr: 'tlb', act: 2, base: [1.29, 1.21, 1.45, 1.84, 1.74, 1.49], cores: mkCores('tlb', 2048, 4096, 'read_write', 'cache', 512, 64, 'write'), st: '阶段2: 未饱和单参数对比采样' },
  ]

  let best = 1.0
  const history = baseProfiles.map((t, idx) => {
    const slows = demoProgs.map((_, pi) => t.base[pi % t.base.length])
    const logMean = slows.reduce((acc, v) => acc + Math.log(v), 0) / slows.length
    const geo = Number(Math.exp(logMean).toFixed(3))
    if (geo > best) best = geo
    const perProg = demoProgs.map((dp, pi) => {
      const sl = slows[pi]
      const corun = Number((dp.solo_ms * sl).toFixed(2))
      const net = Number((corun - dp.solo_ms - 0.1).toFixed(2))
      return {
        prog_key: dp.key,
        prog_name: dp.name,
        solo_ms: dp.solo_ms,
        corun_ms: corun,
        net_delay_ms: Math.max(0, net),
        slowdown: sl,
        net_pct: Number(((Math.max(0, net) / dp.solo_ms) * 100).toFixed(1)),
      }
    })
    const activeList = t.cores.filter((c) => c.enabled)
    const label =
      `[${activeList.length}核] ` +
      activeList.map((c) => `C${c.core_id}:${primShortMap[c.primitive] || c.primitive}(${c.working_set_kb}K/${c.stride_bytes}B/${c.access_mode})`).join(' + ')
    return {
      eval_index: idx + 1,
      stage: t.st,
      sig: `demo_${idx}`,
      label,
      active_cores: t.act,
      dominant_primitive: t.pr,
      interferers: t.cores,
      geo_slowdown: geo,
      best_so_far: best,
      mean_net_pct: Number(((geo - 1) * 100).toFixed(1)),
      max_temp_c: 48.6,
      per_program: perProg,
    }
  })

  const topSuite = [history[6], history[4], history[3], history[2], history[0], history[8]]

  const applyStep = (stepCount: number) => {
    const done = stepCount >= 12
    const slice = history.slice(0, stepCount)
    const curBest = slice.length ? slice[slice.length - 1].best_so_far : 1.0
    activeJob.value = {
      id: -201,
      user_id: 0,
      board_id: props.boardId || 1,
      name: `${jobName.value || '批量多核干扰调参'} (${demoProgs.length}款程序 · B=12)`,
      mode: tuneMode.value,
      status: done ? 'completed' : 'running',
      budget: 12,
      suite_size_k: 6,
      rounds_per_eval: roundsPerEval.value,
      programs: demoProgs,
      is_demo: true,
      log: '',
      error_reason: '',
      created_at: new Date().toISOString(),
      completed_at: done ? new Date().toISOString() : null,
      result: {
        phase:
          stepCount === 0
            ? `正在向 ${props.boardName || 'Pi4-CortexA72'} /dev/shm 注入并编译 ${demoProgs.length} 款 C 程序与多核批量引擎...`
            : !done
              ? `[批量干扰注入中] 已在板端完成 ${stepCount}/12 组多核配置配对测量 · 当前峰值减速 ${curBest}×`
              : `批量调参完成：已针对 ${demoProgs.length} 款 C 程序优选出 Top-6 异构干扰套件，峰值几何减速 ${best}×`,
        evaluated: stepCount,
        budget: 12,
        llc_kb: props.llcKb || 1024,
        bg_cores: Math.max(1, (props.totalCores || 4) - 1),
        programs: demoProgs,
        history: slice,
        top_suite: done ? topSuite : [],
        coverage: done
          ? {
              basic_eq_covered: 12,
              basic_eq_total: 12,
              syntactic_pairs: 6,
              observable_pairs: 6,
              syntactic_total_pct: 90.0,
              observable_total_pct: 90.0,
              masking_rate_pct: 0.0,
              primitive_entropy: 1.952,
              peak_geo_slowdown: best,
            }
          : {},
      },
    }
  }

  ;(window as any).__setDemoBatchStep = applyStep
  benchPickerCollapsed.value = true
  applyStep(0)
  setTimeout(() => { if (activeJob.value?.is_demo && activeJob.value.result.evaluated === 0) applyStep(4) }, 420)
  setTimeout(() => { if (activeJob.value?.is_demo && activeJob.value.result.evaluated === 4) applyStep(8) }, 880)
  setTimeout(() => { if (activeJob.value?.is_demo && activeJob.value.result.evaluated === 8) applyStep(12) }, 1350)
}

const SUITE_PRIM_CN: Record<string, string> = {
  cache: '缓存写',
  memory: '主存流',
  row_buffer: '跨行步长',
  tlb: '跨页步长',
  ss_ptr_chase: '随机指针',
  bus_coherency: '原子锁',
  tim_duty_mixer: '占空比流',
  asm_micro: '缓存刷回',
  real_prog: '真实程序',
  custom_c: '自定义C',
}

function formatSuiteCoreSlots(interferers: CoreInterfererSpec[] | undefined): Array<{ cid: number; text: string; active: boolean }> {
  const list = interferers || []
  return list.map((ic) => {
    if (!ic.enabled) {
      return { cid: ic.core_id, text: '静默', active: false }
    }
    const pName =
      ic.source_mode === 'real' || ic.primitive === 'real_prog'
        ? (ic.real_prog_label || '真实程序').slice(0, 6)
        : SUITE_PRIM_CN[ic.primitive] || ic.primitive
    const ws = ic.working_set_kb >= 1024 && ic.working_set_kb % 1024 === 0
      ? `${ic.working_set_kb / 1024}M`
      : `${ic.working_set_kb}K`
    const duty = ic.duty_pct && ic.duty_pct < 100 ? `@${ic.duty_pct}%` : ''
    return {
      cid: ic.core_id,
      text: `${pName} ${ws}${duty}`,
      active: true,
    }
  })
}

function suitePeakInfo(cfg: any): { maxIf: number; progShort: string } {
  const perProg = Array.isArray(cfg?.per_program) ? cfg.per_program : []
  if (!perProg.length) {
    return { maxIf: Number(cfg?.geo_slowdown || 1), progShort: '—' }
  }
  let best = perProg[0]
  for (const p of perProg) {
    if ((p.slowdown || 0) > (best.slowdown || 0)) best = p
  }
  return {
    maxIf: Number((best.slowdown || cfg.geo_slowdown || 1).toFixed(2)),
    progShort: String(best.prog_name || best.prog_key || '—').split(' ')[0].slice(0, 10),
  }
}

const suiteBarScaleMax = computed(() => {
  const list = activeJob.value?.result?.top_suite || []
  let mx = 2.0
  for (const c of list) {
    mx = Math.max(mx, Number(c.geo_slowdown || 1), suitePeakInfo(c).maxIf)
  }
  return mx * 1.06
})

function exportSuiteJson() {
  if (!activeJob.value?.result?.top_suite) return
  const payload = {
    job_name: activeJob.value.name,
    mode: activeJob.value.mode,
    llc_kb: activeJob.value.result.llc_kb,
    programs: activeJob.value.result.programs,
    coverage: activeJob.value.result.coverage,
    top_suite: activeJob.value.result.top_suite,
  }
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `autotuned_suite_${activeJob.value.id}.json`
  a.click()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <div class="autotune-wrap">
    <!-- 顶部单行自动调参策略与执行工具栏 -->
    <div class="at-top-bar card">
      <div class="atb-left">
        <label class="atb-field" :title="`当前调参实验名：${jobName}\n自动意图命名：${autoTuneJobName}`">
          <span>实验名</span>
          <input
            v-model="jobName"
            class="atb-name-inp"
            placeholder="自动跟随所选程序与策略"
            @input="tuneNameManuallyEdited = true"
          />
          <button
            v-if="tuneNameManuallyEdited || jobName !== autoTuneJobName"
            type="button"
            class="atb-resync-btn"
            :title="`恢复自动意图命名：${autoTuneJobName}`"
            @click="resyncTuneJobName"
          >
            ↻
          </button>
        </label>
        <label class="atb-field">
          <span>搜索目标</span>
          <select v-model="tuneMode" class="atb-mode-sel">
            <option value="mucotest_suite">多通道最坏干扰组合</option>
            <option value="tim_channel_mixer">单通道与多通道叠加对比</option>
            <option value="polyrhythm_ga">全核满载峰值干扰</option>
            <option value="slow_steady_sa">随机访存尾延迟干扰</option>
            <option value="peak_slowdown">最大减速比搜索</option>
          </select>
        </label>
        <label class="atb-field" title="自动在开发板上测试的候选干扰配置总次数 (6~80 次)">
          <span>测试次数</span>
          <input v-model.number="budget" type="number" min="6" max="80" step="1" class="atb-num" @blur="clampTuneParams" />
        </label>
        <label class="atb-field" title="搜索完成后保留前多少组高干扰配置 (2~20 组)">
          <span>保留前 K 组</span>
          <input v-model.number="suiteSizeK" type="number" min="2" :max="Math.min(20, budget)" step="1" class="atb-num" @blur="clampTuneParams" />
        </label>
        <label class="atb-field" title="每组候选配置重复采样轮数 (1~6 轮)">
          <span>轮次</span>
          <input v-model.number="roundsPerEval" type="number" min="1" max="6" step="1" class="atb-num" @blur="clampTuneParams" />
        </label>
      </div>
      <div class="atb-right">
        <button
          class="btn-start"
          :disabled="starting || !boardId || selectedKeys.length === 0"
          @click="handleStartAutoTune"
        >
          {{ starting ? '搜索测试中...' : `▶ 开始搜索 (${selectedKeys.length}款)` }}
        </button>
      </div>
    </div>

    <div v-if="bannerError" class="err-strip" style="margin: 0 0 8px 0">
      <span>[ERR] {{ bannerError }}</span>
      <button @click="bannerError = ''">✕</button>
    </div>

    <!-- 步骤 1：受测程序选配（默认仅列程序名，指向显示概况，点击 ▸ 或按 Alt+E 展开详情；启动后自动折叠） -->
    <div class="lib-card card" :class="{ collapsed: benchPickerCollapsed }">
      <div class="lib-head">
        <div class="lh-left">
          <strong>步骤 1 · 选择受测程序（已选 {{ selectedKeys.length }} 款）</strong>
          <span v-if="benchPickerCollapsed && selectedTuneProgShortNames.length > 0" class="at-collapsed-sum">
            {{ selectedTuneProgShortNames.slice(0, 5).join('、') }}{{ selectedTuneProgShortNames.length > 5 ? '…' : '' }}
          </span>
          <div v-if="!benchPickerCollapsed" class="cat-tabs inline-cats">
            <button
              type="button"
              :class="{ active: !onlyFavorites && activeCategory === '全部' }"
              @click="onlyFavorites = false; activeCategory = '全部'"
            >
              全部 ({{ library.length }})
            </button>
            <button
              type="button"
              class="fav-tab"
              :class="{ active: onlyFavorites }"
              @click="onlyFavorites = !onlyFavorites"
            >
              ★ 收藏 ({{ favoriteCount }})
            </button>
            <button
              v-for="cat in categories.filter((c) => c !== '全部')"
              :key="cat"
              type="button"
              :class="{ active: !onlyFavorites && activeCategory === cat }"
              @click="onlyFavorites = false; activeCategory = cat"
            >
              {{ cat }}
            </button>
          </div>
        </div>
        <div class="lib-btns">
          <button type="button" class="btn-pill" @click="benchPickerCollapsed = !benchPickerCollapsed">
            {{ benchPickerCollapsed ? '▸ 展开选配' : '▾ 收起选配' }}
          </button>
          <template v-if="!benchPickerCollapsed">
            <button
              v-if="favoriteCount > 0"
              type="button"
              class="btn-pill fav-act"
              @click="selectFavoritePrograms()"
            >
              ★ 选收藏({{ favoriteCount }})
            </button>
            <button class="btn-pill star" @click="selectRecommendedSet()">代表集(4)</button>
            <button class="btn-pill" @click="selectAllVisible()">全选</button>
            <button class="btn-pill" @click="selectedKeys = []">清空</button>
            <button
              type="button"
              class="btn-pill"
              @click="tuneFilterOpen = !tuneFilterOpen"
            >
              {{ tuneFilterOpen || hasActiveFilters ? '▾ 收起筛选' : '▸ 筛选/预检' }}
            </button>
            <button class="btn-pill dark" @click="openCreateProgModal">+ 新增程序</button>
          </template>
        </div>
      </div>

      <template v-if="!benchPickerCollapsed">
        <template v-if="tuneFilterOpen || hasActiveFilters">
          <BoardCompatGuideBar
            v-model:active-preset="compatPreset"
            compact
            :programs="library"
            :board-id="boardId"
            :board-name="boardName"
            :llc-kb="llcKb"
            :board-env="boardEnv"
            :compat-summary="compatSummary"
            :preflighting="preflighting"
            @run-preflight="handleRunPreflight()"
            @select-matching="applyGuidedSelection"
          />

          <div v-if="preflightToast" class="compat-toast-line">
            <span>{{ preflightToast }}</span>
          </div>

          <div class="prog-filter-bar">
            <div class="pfb-search">
              <input
                v-model="searchQuery"
                type="text"
                placeholder="搜索程序名称、作者、类型、参数个数(@3参)、共享资源..."
              />
              <button v-if="searchQuery" type="button" class="pfb-clear-x" title="清空关键词" @click="searchQuery = ''">✕</button>
            </div>

            <div class="pfb-selects">
              <select v-model="filterSharedRes" title="按影响共享硬件资源过滤">
                <option value="">共享资源: 全部</option>
                <option v-for="sr in SHARED_RESOURCE_OPTIONS" :key="sr" :value="sr">{{ sr }}</option>
              </select>

              <select v-model="filterProgType" title="按程序类型过滤">
                <option value="">程序类型: 全部</option>
                <option v-for="pt in uniqueProgTypes" :key="pt" :value="pt">{{ pt }}</option>
              </select>

              <select v-model="filterParamBucket" title="按 @param 参数个数过滤">
                <option value="">参数: 全部</option>
                <option value="3_plus">≥3 参</option>
                <option value="1_2">1~2 参</option>
                <option value="0">0 参</option>
              </select>

              <button type="button" class="btn-pill" @click="showScanModal = true; scanErr = ''">板端扫描</button>
              <button v-if="hasActiveFilters" type="button" class="pfb-reset" @click="resetAllFilters">
                重置筛选
              </button>
            </div>
          </div>
        </template>

        <div v-if="libLoading" class="loading-sm">正在加载 C 基准程序库...</div>
        <div v-else-if="filteredPrograms.length === 0" class="empty-filter-state">
          <span>未找到符合当前检索或标签条件的受测程序</span>
          <button type="button" class="pfb-reset" @click="resetAllFilters">清除筛选条件</button>
        </div>
        <div v-else class="at-clean-prog-list">
          <div
            v-for="p in filteredPrograms"
            :key="p.key"
            class="acpl-item"
            :class="{
              checked: selectedKeys.includes(p.key),
              favorited: p.is_favorite,
              expanded: expandedTuneProgKeys[p.key],
            }"
            :data-hover-tip="expandedTuneProgKeys[p.key] ? '' : formatCompatHoverTip(p)"
            data-hover-pos="left"
            @mouseenter="hoveredTuneTarget = 'prog:' + p.key"
            @mouseleave="hoveredTuneTarget = null"
            @click="toggleProgram(p.key)"
          >
            <div class="acpl-row">
              <input
                type="checkbox"
                :checked="selectedKeys.includes(p.key)"
                @click.stop="toggleProgram(p.key)"
              />
              <button
                type="button"
                class="btn-fav-star"
                :class="{ active: p.is_favorite }"
                :title="p.is_favorite ? '取消收藏' : '收藏常用程序'"
                @click.stop="toggleProgramFavorite(p)"
              >
                {{ p.is_favorite ? '★' : '☆' }}
              </button>
              <strong class="acpl-name">{{ p.name.split(' ')[0] }}</strong>
              <button
                type="button"
                class="acpl-exp-btn"
                :title="expandedTuneProgKeys[p.key] ? '收起详情 (Alt+E)' : '展开详情与编辑 (快捷键 Alt+E)'"
                @click.stop="toggleTuneProgDetail(p.key)"
              >
                {{ expandedTuneProgKeys[p.key] ? '▾ 详情' : '▸' }}
              </button>
            </div>

            <div v-if="expandedTuneProgKeys[p.key]" class="acpl-detail" @click.stop>
              <span class="acpl-desc">{{ p.name }} · {{ p.working_set_kb }} KiB</span>
              <span class="run-status-pill" :class="p.compat?.run_status || 'unverified'">
                {{ p.compat?.run_badge || '○ 本板未跑过' }}
              </span>
              <button
                v-if="boardId && p.compat?.run_status !== 'verified'"
                type="button"
                class="btn-mini-pf"
                :disabled="preflightingSingleKey === p.key || preflighting"
                @click="handleRunPreflight([p.key])"
              >
                {{ preflightingSingleKey === p.key ? '...' : '预检' }}
              </button>
              <button
                type="button"
                class="tag-link author"
                :class="{ active: filterAuthor === resolveProgramMeta(p).author }"
                @click="toggleTagFilter('author', resolveProgramMeta(p).author)"
              >
                {{ resolveProgramMeta(p).author }}
              </button>
              <button
                type="button"
                class="tag-link ptype"
                :class="{ active: filterProgType === resolveProgramMeta(p).progType }"
                @click="toggleTagFilter('type', resolveProgramMeta(p).progType)"
              >
                {{ resolveProgramMeta(p).progType }}
              </button>
              <button
                type="button"
                class="tag-link param"
                :class="{ active: filterParamBucket === `exact:${resolveProgramMeta(p).paramCount}` }"
                @click="toggleTagFilter('param', `exact:${resolveProgramMeta(p).paramCount}`)"
              >
                {{ resolveProgramMeta(p).paramLabel }}
              </button>
              <button
                v-for="sr in resolveProgramMeta(p).sharedResources"
                :key="sr"
                type="button"
                class="res-soft-tag"
                :class="[sharedResourceTone(sr), { active: filterSharedRes === sr }]"
                @click="toggleTagFilter('res', sr)"
              >
                {{ sr }}
              </button>
              <div class="acpl-acts">
                <button
                  type="button"
                  class="btn-edit-prog vis"
                  :class="{ active: inspectedLibProgKey === p.key }"
                  @click="toggleInspectLibProg(p.key)"
                >
                  {{ inspectedLibProgKey === p.key ? '收起图解' : '结构/调参' }}
                </button>
                <button
                  type="button"
                  class="btn-edit-prog"
                  @click="jumpedFromOtherTab = false; openEditProgModal(p)"
                >
                  编辑
                </button>
                <button v-if="!p.is_builtin" type="button" class="btn-rm" title="移除" @click="handleRemoveCustomProg(p)">✕</button>
              </div>
            </div>
          </div>
        </div>
      </template>

      <div v-if="inspectedLibProg" class="lib-diagram-drawer">
        <div class="ldd-bar">
          <span>程序结构与参数化复用检视：<strong>{{ inspectedLibProg.name }}</strong></span>
          <div class="ldd-actions">
            <button v-if="inspectedLibProg.c_code" type="button" class="btn-xs primary-act" @click="sendLibProgToCpu0(inspectedLibProg)">
              带当前 @param 参数载入 CPU 0 单测 →
            </button>
            <button v-if="getProgTags(inspectedLibProg).length > 0" type="button" class="btn-xs" @click="cloneProgWithCurrentTags(inspectedLibProg)">
              另存为参数化变体
            </button>
            <button type="button" class="btn-xs" @click="openEditProgModal(inspectedLibProg)">
              左右对照编辑代码/打标签
            </button>
            <button type="button" class="btn-xs" @click="inspectedLibProgKey = ''">▾ 收起</button>
          </div>
        </div>

        <CodeParamTagsBar
          v-if="inspectedLibProg.c_code"
          :c-code="inspectedLibProg.c_code"
          :model-value="getProgTagValues(inspectedLibProg)"
          :title="`${inspectedLibProg.name.split(' ')[0]} · @param 代码标签参数`"
          @update:model-value="(vals) => setProgTagValues(inspectedLibProg!, vals)"
        />

        <InterferenceCodeVisualizer
          primitive="victim_c"
          :core-label="inspectedLibProg.category"
          :program-title="inspectedLibProg.name"
          :working-set-kb="inspectedLibProg.working_set_kb"
          :iterations="inspectedLibProg.default_iters"
          :llc-kb="llcKb"
          :custom-c-code="inspectedLibProg.c_code || ''"
          :tag-values="getProgTagValues(inspectedLibProg)"
        />
      </div>
    </div>

    <!-- 3. 实时调参进度与可视化分析区 -->
    <div v-if="activeJob" class="tune-results">
      <!-- 运行中实时进度条 -->
      <div v-if="activeJob.status === 'running'" class="progress-card card">
        <div class="pc-top">
          <div class="pc-left">
            <span class="spin"></span>
            <div>
              <strong>[RUNNING] {{ activeJob.name }}</strong>
              <p>{{ activeJob.result?.phase || '正在受测节点执行批量评估...' }}</p>
            </div>
          </div>
          <button class="btn-stop" :disabled="stopping" @click="handleStopAutoTune">
            {{ stopping ? '中止中...' : '中止调参' }}
          </button>
        </div>
        <div class="pbar-track">
          <div
            class="pbar-fill"
            :style="{
              width: `${Math.min(100, Math.round(((activeJob.result?.evaluated || 0) / Math.max(1, activeJob.budget)) * 100))}%`,
            }"
          ></div>
        </div>
      </div>

      <!-- 失败直报 -->
      <div v-if="activeJob.status === 'failed'" class="fail-box card">
        <h4>[EXEC-FAILED] 自动调参未完成（单次快速失败，未重复重试）：</h4>
        <pre>{{ activeJob.error_reason || activeJob.log }}</pre>
      </div>

      <!-- 四项微架构通道覆盖与最坏实时减速包络指标（悬停查看子项明细） -->
      <div v-if="activeJob.result?.coverage?.peak_geo_slowdown" class="kpi-row">
        <div class="k-card peak" :data-hover-tip="`已完成 ${activeJob.result.evaluated} / ${activeJob.budget} 组多核存储配置实板评估`">
          <span class="kl">跨任务峰值几何减速比</span>
          <span class="kv">{{ activeJob.result.coverage.peak_geo_slowdown }}×</span>
        </div>
        <div
          class="k-card cov"
          :data-hover-tip="`微架构存储状态覆盖: ${activeJob.result.coverage.basic_eq_covered}/12\n可分辨单参数架构响应对: ${activeJob.result.coverage.observable_pairs}/${activeJob.result.coverage.syntactic_pairs}`"
        >
          <span class="kl">微架构存储通道覆盖率</span>
          <span class="kv">{{ activeJob.result.coverage.observable_total_pct }}%</span>
        </div>
        <div class="k-card mask" data-hover-tip="因内存控制器带宽队列打满导致单参数变化失去延迟区分度的比例，越低越好">
          <span class="kl">内存控制器饱和掩蔽率</span>
          <span class="kv">{{ activeJob.result.coverage.masking_rate_pct }}%</span>
        </div>
        <div class="k-card ent" data-hover-tip="衡量 Shared LLC、主存带宽流、DRAM 行缓冲与 dTLB 页表四类体系结构通道的均衡度（信息熵，满分 2.00）">
          <span class="kl">四类存储通道均衡熵</span>
          <span class="kv">{{ activeJob.result.coverage.primitive_entropy }} <small>/ 2.00</small></span>
        </div>
      </div>

      <!-- 搜索结果分层切换栏（无框页签） -->
      <div
        v-if="convergenceSvg || activeJob.result?.top_suite?.length"
        class="card"
        style="padding: 8px 22px; display: flex; align-items: center; gap: 10px; flex-wrap: wrap"
      >
        <span style="font-size: 11.5px; font-weight: 700; color: #64748b">结果视图</span>
        <div
          v-for="tb in [
            { key: 'top_suite' as TuneResultTab, label: `优选干扰配置集 (Top-${activeJob.result?.top_suite?.length || 0})`, show: Boolean(activeJob.result?.top_suite?.length) },
            { key: 'convergence' as TuneResultTab, label: '搜索收敛曲线', show: Boolean(convergenceSvg) },
            { key: 'heatmap' as TuneResultTab, label: '程序×配置减速矩阵', show: Boolean(activeJob.result?.top_suite?.length) },
          ].filter((x) => x.show)"
          :key="tb.key"
          style="display: inline-flex; align-items: center; gap: 2px"
        >
          <button
            type="button"
            :style="tuneResultTab === tb.key ? 'background: var(--rvs-accent-soft, #eaf3f0); color: var(--rvs-accent); border: none; border-radius: 3px; padding: 4px 10px; font-size: 12px; font-weight: 800; cursor: pointer' : 'background: transparent; color: #475569; border: none; border-radius: 3px; padding: 4px 10px; font-size: 12px; font-weight: 600; cursor: pointer'"
            @click="tuneResultTab = tb.key"
          >
            {{ tb.label }}
          </button>
          <button
            type="button"
            :title="isTuneTabPinned(tb.key) ? '取消固定对照' : '固定到下方同屏对照'"
            :style="isTuneTabPinned(tb.key) ? 'background: transparent; color: #b45309; border: none; padding: 2px 5px; font-size: 10.5px; font-weight: 700; cursor: pointer' : 'background: transparent; color: #94a3b8; border: none; padding: 2px 5px; font-size: 11px; cursor: pointer'"
            @click.stop="togglePinTuneTab(tb.key)"
          >
            {{ isTuneTabPinned(tb.key) ? '已钉' : '⊕' }}
          </button>
        </div>
        <button
          v-if="pinnedTuneTabs.length > 0"
          type="button"
          class="btn-xs"
          style="margin-left: auto"
          @click="pinnedTuneTabs = []"
        >
          清空固定 ({{ pinnedTuneTabs.length }})
        </button>
      </div>

      <!-- 视图 A：调参演化收敛曲线（按需切换或固定对照） -->
      <div
        class="card"
        v-if="convergenceSvg && (tuneResultTab === 'convergence' || isTuneTabPinned('convergence'))"
      >
        <div class="v-head">
          <h4>干扰配置搜索收敛曲线</h4>
          <button
            v-if="tuneResultTab !== 'convergence'"
            type="button"
            class="btn-xs"
            @click="togglePinTuneTab('convergence')"
          >
            ✕ 取消固定
          </button>
        </div>
        <div class="dot-legend">
          <span><i style="background:#386b5e"></i>多通道异构</span>
          <span><i style="background:#2f5568"></i>缓存写入</span>
          <span><i style="background:#4b768c"></i>内存带宽</span>
          <span><i style="background:#b8624b"></i>DRAM跨行</span>
          <span><i style="background:#675c87"></i>TLB跨页</span>
          <span><b class="env-line"></b>最优包络线</span>
        </div>

        <svg
          :viewBox="`0 0 ${convergenceSvg.W} ${convergenceSvg.H}`"
          class="conv-svg"
          style="cursor: crosshair; max-height: 290px"
          @mousemove="onConvMove"
          @mouseleave="onConvLeave"
        >
          <g v-for="(tk, i) in convergenceSvg.yTicks" :key="i">
            <line
              :x1="convergenceSvg.padL"
              :y1="tk.y"
              :x2="convergenceSvg.W - convergenceSvg.padR"
              :y2="tk.y"
              stroke="#e2e8f0"
            />
            <text :x="convergenceSvg.padL - 6" :y="tk.y + 4" text-anchor="end" fill="#64748b" font-size="10" font-family="Consolas, monospace">
              {{ tk.label }}
            </text>
          </g>

          <g v-if="convergenceSvg.splitX">
            <line
              :x1="convergenceSvg.splitX"
              :y1="convergenceSvg.padT"
              :x2="convergenceSvg.splitX"
              :y2="convergenceSvg.H - convergenceSvg.padB"
              stroke="#94a3b8"
              stroke-dasharray="4 3"
            />
            <text :x="convergenceSvg.splitX + 5" :y="convergenceSvg.padT + 11" fill="#64748b" font-size="9.5">
              第二阶段: 单参数敏感度采样 →
            </text>
          </g>

          <path :d="convergenceSvg.bestPath" fill="none" stroke="#0f172a" stroke-width="2.1" />

          <g v-for="d in convergenceSvg.dots" :key="d.eval_index">
            <circle :cx="d.cx" :cy="d.cy" r="4.2" :fill="d.color" stroke="#fff" stroke-width="1.1">
              <title>#{{ d.eval_index }} ({{ d.stage }}): {{ d.geo_slowdown }}× | {{ d.label }}</title>
            </circle>
          </g>

          <g v-if="convergenceSvg.crosshair" style="pointer-events: none">
            <line :x1="convergenceSvg.crosshair.cx" :y1="convergenceSvg.padT" :x2="convergenceSvg.crosshair.cx" :y2="convergenceSvg.H - convergenceSvg.padB" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
            <line :x1="convergenceSvg.padL" :y1="convergenceSvg.crosshair.cy" :x2="convergenceSvg.W - convergenceSvg.padR" :y2="convergenceSvg.crosshair.cy" :stroke="convergenceSvg.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
            <g v-for="pt in convergenceSvg.crosshair.points" :key="'cv-pt-' + pt.id">
              <circle :cx="convergenceSvg.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 4.2 : 3" :fill="pt.color" stroke="#ffffff" stroke-width="1" />
            </g>
            <rect :x="convergenceSvg.crosshair.boxX" :y="convergenceSvg.crosshair.boxY" :width="convergenceSvg.crosshair.boxW" :height="convergenceSvg.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
            <text :x="convergenceSvg.crosshair.boxX + 6" :y="convergenceSvg.crosshair.boxY + 13" font-size="8.9" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">{{ convergenceSvg.crosshair.xHeader }}</text>
            <g v-for="(pt, pi) in convergenceSvg.crosshair.points" :key="'cv-r-' + pt.id">
              <rect :x="convergenceSvg.crosshair.boxX + 6" :y="convergenceSvg.crosshair.boxY + 18.5 + pi * 13.5" width="6" height="6" rx="1" :fill="pt.color" />
              <text :x="convergenceSvg.crosshair.boxX + 15" :y="convergenceSvg.crosshair.boxY + 24.5 + pi * 13.5" font-size="8.7" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? pt.color : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
            </g>
          </g>

          <text
            :x="convergenceSvg.W / 2"
            :y="convergenceSvg.H - 6"
            text-anchor="middle"
            fill="#64748b"
            font-size="10"
            font-family="Consolas, 'Microsoft YaHei', sans-serif"
          >
            评估序号 (1 .. {{ convergenceSvg.totalB }})
          </text>
        </svg>
      </div>

      <!-- 视图 B：所选 C 程序库 × Top-K 优选配置减速热力矩阵（按需切换或固定对照） -->
      <div
        class="card"
        v-if="activeJob.result?.top_suite?.length && (tuneResultTab === 'heatmap' || isTuneTabPinned('heatmap'))"
      >
        <div class="v-head">
          <h4>被测 C 程序 × Top-{{ activeJob.result.top_suite.length }} 配置减速比矩阵</h4>
          <div style="display: inline-flex; gap: 6px">
            <button class="btn-xs" @click="exportSuiteJson">导出套件 JSON</button>
            <button
              v-if="tuneResultTab !== 'heatmap'"
              type="button"
              class="btn-xs"
              @click="togglePinTuneTab('heatmap')"
            >
              ✕ 取消固定
            </button>
          </div>
        </div>
        <div class="heatmap-scroll">
          <table class="hm-table">
            <thead>
              <tr>
                <th>受测 C 程序 (Solo 基线)</th>
                <th v-for="(_, ci) in activeJob.result.top_suite" :key="ci">
                  #{{ ci + 1 }}
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(prog, pi) in activeJob.result.programs" :key="prog.key">
                <td class="prog-cell">
                  <strong>{{ prog.name.split(' ')[0] }}</strong>
                  <small v-if="prog.solo_ms">{{ prog.solo_ms }} ms</small>
                </td>
                <td
                  v-for="(cfg, ci) in activeJob.result.top_suite"
                  :key="ci"
                  class="hm-val"
                  :style="heatCellStyle(cfg.per_program?.[pi]?.slowdown || 1)"
                  :title="`${prog.name}\n配置 #${ci + 1}: ${cfg.label}\nCo-run: ${cfg.per_program?.[pi]?.corun_ms}ms (净延迟 +${cfg.per_program?.[pi]?.net_delay_ms}ms)`"
                >
                  {{ cfg.per_program?.[pi]?.slowdown?.toFixed(2) }}×
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- 视图 C：Top-K 优选配置明细列表（默认主视图，支持一键回填到单次精测台或整套送入批量台批跑） -->
      <div
        class="card"
        v-if="activeJob.result?.top_suite?.length && (tuneResultTab === 'top_suite' || isTuneTabPinned('top_suite'))"
      >
        <div class="v-head">
          <h4>自动调参优选 Top-{{ activeJob.result.top_suite.length }} 多核干扰配置集</h4>
          <div style="display: flex; gap: 6px; flex-wrap: wrap">
            <button
              type="button"
              class="btn-apply"
              @click="
                emit('save-suite-scheme', {
                  suite: activeJob.result.top_suite.map((c: any) => ({
                    label: c.label,
                    interferers: c.interferers,
                  })),
                  jobName: activeJob.name,
                })
              "
            >
              保存并分享至平台
            </button>
            <button
              type="button"
              class="btn-apply"
              @click="
                emit('send-suite-to-batch', {
                  suite: activeJob.result.top_suite.map((c: any) => ({
                    label: c.label,
                    interferers: c.interferers,
                  })),
                  jobName: activeJob.name,
                })
              "
            >
              将 Top-{{ activeJob.result.top_suite.length }} 套件送入批量台全库批跑 →
            </button>
          </div>
        </div>
        <div class="suite-list">
          <div class="suite-head-row">
            <span>排名</span>
            <span>激活核数与逐核施压拓扑</span>
            <span>减速幅度包络 (几何均值 ── 峰值)</span>
            <span class="num">几何减速</span>
            <span class="num">单程序峰值</span>
            <span class="act">操作</span>
          </div>
          <div
            v-for="(cfg, idx) in activeJob.result.top_suite"
            :key="cfg.sig"
            class="suite-item-block"
            :class="{ champion: idx === 0, open: expandedSuiteSig === cfg.sig }"
            @mouseenter="hoveredTuneTarget = 'suite:' + cfg.sig"
            @mouseleave="hoveredTuneTarget = null"
          >
            <div
              class="suite-item"
              :data-hover-tip="expandedSuiteSig === cfg.sig ? '' : `完整配置: ${cfg.label}\n命中阶段: ${cfg.stage} (第 #${cfg.eval_index} 次评估)\n点击整行或右侧按钮展开逐核代码图解`"
              @click="toggleSuiteDiagram(cfg.sig, cfg.interferers)"
            >
              <div class="si-rank">
                <strong>#{{ idx + 1 }}</strong>
                <span v-if="idx === 0" class="si-top-mark" title="当前搜索命中的最坏减速配置">★</span>
              </div>

              <div class="si-topo">
                <span class="si-cores-cnt">{{ cfg.active_cores }}核</span>
                <div class="si-core-tokens">
                  <span
                    v-for="slot in formatSuiteCoreSlots(cfg.interferers)"
                    :key="slot.cid"
                    class="si-core-tok"
                    :class="{ idle: !slot.active }"
                  >
                    <b>C{{ slot.cid }}</b> {{ slot.text }}
                  </span>
                </div>
              </div>

              <div class="si-meter-col">
                <div class="si-bar-track">
                  <div
                    class="si-bar-geo"
                    :style="{ width: `${Math.min(100, (Number(cfg.geo_slowdown || 1) / suiteBarScaleMax) * 100)}%` }"
                  ></div>
                  <i
                    class="si-bar-peak"
                    :style="{ left: `${Math.min(99.5, (suitePeakInfo(cfg).maxIf / suiteBarScaleMax) * 100)}%` }"
                    :title="`单程序峰值 ${suitePeakInfo(cfg).maxIf}× (${suitePeakInfo(cfg).progShort})`"
                  ></i>
                </div>
              </div>

              <div class="si-num-col">
                <strong class="si-geo">{{ Number(cfg.geo_slowdown).toFixed(3) }}×</strong>
                <small v-if="cfg.mean_net_pct !== undefined">+{{ Number(cfg.mean_net_pct).toFixed(0) }}%</small>
              </div>

              <div class="si-peak-col">
                <strong class="si-peak-val">{{ suitePeakInfo(cfg).maxIf.toFixed(2) }}×</strong>
                <small :title="suitePeakInfo(cfg).progShort">{{ suitePeakInfo(cfg).progShort }}</small>
              </div>

              <div class="si-acts" @click.stop>
                <button
                  class="btn-apply"
                  @click="emit('apply-config', { interferers: cfg.interferers, label: `${activeJob.name} · 优选#${idx + 1}` })"
                >
                  单测 →
                </button>
                <button
                  type="button"
                  class="btn-suite-vis"
                  :class="{ open: expandedSuiteSig === cfg.sig }"
                  title="展开或收起各核代码详情 (Alt+E)"
                  @click="toggleSuiteDiagram(cfg.sig, cfg.interferers)"
                >
                  {{ expandedSuiteSig === cfg.sig ? '收起 ▾' : '图解 ▸' }}
                </button>
              </div>
            </div>

            <!-- 展开该优选配置下各活跃后台核的干扰代码直观图示 -->
            <div v-if="expandedSuiteSig === cfg.sig" class="suite-vis-drawer">
              <div class="svd-tabs">
                <span>按核心切换查看植入代码机理：</span>
                <button
                  v-for="ic in cfg.interferers"
                  :key="ic.core_id"
                  type="button"
                  class="svd-tab"
                  :class="{ active: expandedSuiteCoreId === ic.core_id, idle: !ic.enabled }"
                  @click="expandedSuiteCoreId = ic.core_id"
                >
                  CPU {{ ic.core_id }} ({{ ic.enabled ? ic.primitive : 'IDLE' }})
                </button>
              </div>
              <template v-for="ic in cfg.interferers" :key="'vis-' + ic.core_id">
                <template v-if="ic.core_id === expandedSuiteCoreId">
                  <InterferenceCodeVisualizer
                    v-if="ic.enabled"
                    :primitive="ic.primitive"
                    :core-label="`优选 #${idx + 1} · CPU ${ic.core_id}`"
                    :working-set-kb="ic.working_set_kb"
                    :llc-kb="activeJob.result.llc_kb || llcKb"
                    :stride-bytes="ic.stride_bytes"
                    :access-mode="ic.access_mode"
                    :duty-pct="ic.duty_pct || 100"
                    :custom-c-code="ic.custom_c_code || ''"
                  />
                  <div v-else class="svd-idle-note">
                    [IDLE] CPU {{ ic.core_id }} 在此配置中保持静默（构建未饱和对比工作点以抑制总线饱和掩蔽）。
                  </div>
                </template>
              </template>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- ===== 弹窗 A：开发板目录自动扫描导入 .c / 二进制 ===== -->
    <div v-if="showScanModal" class="modal-mask" @click.self="showScanModal = false">
      <div class="modal-box">
        <div class="mb-head">
          <h3>扫描受测节点目录导入 C 源码或可执行文件</h3>
          <button @click="showScanModal = false">✕</button>
        </div>
        <div class="scan-bar">
          <input v-model="scanDir" placeholder="输入开发板目录路径，如 ~ 或 /home/pxy/benchmarks" />
          <button class="btn-start" :disabled="scanning || !boardId" @click="handleScanBoard">
            {{ scanning ? '扫描中...' : 'SSH 扫描' }}
          </button>
        </div>
        <p v-if="scanErr" class="err-txt">[ERR] {{ scanErr }}</p>
        <div v-if="scannedFiles.length > 0" class="scan-results">
          <div v-for="f in scannedFiles" :key="f.path" class="sr-item">
            <div>
              <strong>{{ f.name }}</strong>
              <small>{{ f.path }} · {{ f.label }}</small>
            </div>
            <button class="btn-pill blue" @click="adoptScannedFile(f)">+ 导入基准库</button>
          </div>
        </div>
        <p v-else-if="!scanning" class="empty-tip">输入板端路径后点击扫描，自动检索最多 3 层子目录内的 <code>.c</code> 源码与 ELF 可执行文件。</p>
      </div>
    </div>

    <!-- ===== 弹窗 B：左右对照式 C 程序库新增 / 定制 / 编辑工作台 ===== -->
    <div v-if="showAddModal" class="modal-mask" @click.self="showAddModal = false">
      <div class="modal-box wide-diff-modal">
        <div class="mb-head">
          <div>
            <h3>{{ editingProgId ? '左右对照编辑被测 C 程序' : '左右对照定制 / 新增被测 C 程序' }}</h3>
            <small class="mb-sub">内置原版提炼自视觉感知、数值控制、图检索与页式存储核心访存循环；下方内置 GCC 多优化等级目标码与控制流对比</small>
          </div>
          <button @click="showAddModal = false">✕</button>
        </div>
        <div class="add-grid five-cols">
          <div class="tf-item">
            <label>程序名称 *</label>
            <input v-model="newProg.name" placeholder="如: 卡尔曼滤波矩阵乘 (my_kalman)" />
          </div>
          <div class="tf-item">
            <label>作者 / 来源</label>
            <input v-model="newProg.author" placeholder="如: 实验室成员 / 视觉感知组" />
          </div>
          <div class="tf-item">
            <label>程序类型</label>
            <input v-model="newProg.prog_type" list="prog-type-presets" placeholder="如: 2D 滑窗计算型" />
            <datalist id="prog-type-presets">
              <option v-for="pt in PROG_TYPE_PRESETS" :key="pt" :value="pt" />
            </datalist>
          </div>
          <div class="tf-item">
            <label>所属领域分类</label>
            <input v-model="newProg.category" placeholder="如: 控制与信号处理" />
          </div>
          <div class="tf-item">
            <label>程序来源方式</label>
            <select v-model="newProg.source_type">
              <option value="c_snippet">内嵌 C 核心循环片段 (左右对照编辑)</option>
              <option value="full_c_file">开发板上的完整 .c 源文件 (自动 gcc 编译)</option>
              <option value="board_binary">开发板上已编译好的可执行程序路径</option>
            </select>
          </div>
        </div>

        <div class="modal-tags-editor">
          <div class="mte-res">
            <span class="mte-lbl">影响共享资源 (多选)：</span>
            <button
              v-for="sr in SHARED_RESOURCE_OPTIONS"
              :key="sr"
              type="button"
              class="res-soft-tag selectable"
              :class="[sharedResourceTone(sr), { active: newProg.shared_resources.includes(sr) }]"
              @click="toggleModalSharedResource(sr)"
            >
              {{ newProg.shared_resources.includes(sr) ? '✓ ' : '' }}{{ sr }}
            </button>
          </div>
          <div class="mte-right">
            <label class="mte-inline">
              <span>工作集</span>
              <input
                v-model.number="newProg.working_set_kb"
                type="number"
                min="32"
                max="65536"
                step="32"
                class="mte-num"
                @blur="clampModalProgParams"
              />
              <small>KiB</small>
            </label>
            <label class="mte-inline">
              <span>迭代</span>
              <input
                v-model.number="newProg.default_iters"
                type="number"
                min="1"
                max="500"
                step="1"
                class="mte-num short"
                @blur="clampModalProgParams"
              />
              <small>次</small>
            </label>
            <label class="mte-inline">
              <span>GCC 优化</span>
              <select v-model="newProg.compile_flags" class="mte-opt-sel">
                <option value="-O0">-O0 (无优化)</option>
                <option value="-O1">-O1 (基础优化)</option>
                <option value="-O2">-O2 (标准优化)</option>
                <option value="-O3">-O3 (向量化+展开)</option>
                <option value="-Os">-Os (紧凑体积)</option>
                <option value="-Ofast">-Ofast (激进吞吐)</option>
                <option value="-O3 -fno-tree-vectorize">-O3 禁向量化</option>
                <option value="-O2 -funroll-loops">-O2 +循环展开</option>
              </select>
            </label>
            <label class="mte-inline">
              <span>附加标签</span>
              <input v-model="newProg.extra_tags_text" class="mte-extra" placeholder="逗号分隔, 如: 机器视觉, 脏写" />
            </label>
            <span class="mte-param-count" title="由右侧源码中 // @param 注释自动统计">
              参数个数: <strong>@{{ modalLiveParamCount }}参</strong>
            </span>
          </div>
        </div>

        <div v-if="newProg.source_type === 'c_snippet'" class="sbs-editor-wrap">
          <!-- 编辑器顶部实时板卡/OS 适配风险巡检条 (实时识别裸 malloc、地址映射 VA≠PA、物理地址硬编码、栈溢出与 ISA 冲突) -->
          <div class="live-compat-guard" style="grid-column: 1 / -1">
            <span class="lcg-head">
              目标板适配自检 ({{ boardEnv?.board_name || boardName || 'ARM64 Linux' }} · {{ Math.round((boardEnv?.page_size_b || 4096) / 1024) }}KB页)：
            </span>
            <template v-if="modalLiveCompatIssues.length === 0">
              <span class="lcg-pill clean">✓ 零裸 malloc 缺页隐患</span>
              <span class="lcg-pill clean">✓ 虚实地址映射安全 (vbuf 64B对齐预触页)</span>
              <span class="lcg-pill clean">✓ {{ boardEnv?.arch || 'aarch64' }} 指令兼容</span>
            </template>
            <template v-else>
              <span
                v-for="iss in modalLiveCompatIssues"
                :key="iss.code"
                class="lcg-pill"
                :class="iss.severity"
                :title="`${iss.why}\n建议: ${iss.fix}`"
              >
                <strong>{{ iss.short_tag }}：</strong>{{ iss.fix }}
              </span>
            </template>
          </div>
          <!-- 左栏：只读原版 / 参考模板代码（含 C 关键词与参数位高亮） -->
          <div class="sbs-pane left">
            <div class="sbs-bar">
              <span class="sbs-title">[REF] {{ refBaselineTitle }} (只读对照)</span>
              <select v-model="refTemplateSelect" class="ref-tpl-sel" @change="onSwitchRefTemplate">
                <option v-for="lp in library.filter((x) => x.c_code)" :key="lp.key" :value="lp.key">
                  切换对照: {{ lp.name.split(' ')[0] }}
                </option>
              </select>
            </div>
            <HighlightedCodePane
              :code="refBaselineCode"
              :compare-to="newProg.c_code"
              lang="c"
              :min-height="220"
              :max-height="260"
              :param-values="[newProg.working_set_kb, newProg.default_iters]"
              title-tag="REF C11"
            />
          </div>

          <!-- 右栏：可编辑修改稿（实时 C 关键词、汇编与参数槽位高亮） -->
          <div class="sbs-pane right">
            <div class="sbs-bar">
              <span class="sbs-title">
                [EDIT] 当前定制修改稿（参数槽位：<code>vbuf</code>, <code>vlen</code>, <code>checksum</code>）
              </span>
              <div class="sbs-right-tools">
                <span class="diff-pill" :class="{ active: sideBySideDiff.changedLines > 0 }">
                  {{ sideBySideDiff.changedLines > 0 ? `差异 ${sideBySideDiff.changedLines} 行` : '无差异' }}
                </span>
                <button type="button" class="btn-reset-code" @click="newProg.c_code = refBaselineCode">
                  还原为左侧代码
                </button>
              </div>
            </div>
            <HighlightedCodePane
              v-model="newProg.c_code"
              :compare-to="refBaselineCode"
              editable
              lang="c"
              :min-height="220"
              :max-height="260"
              :param-values="[newProg.working_set_kb, newProg.default_iters]"
              title-tag="EDIT C11"
            />
          </div>
        </div>

        <!-- 弹窗内实时解析 @param 标签动态控件 + 当前修改稿的 CFG 控制流与硬件交互图示 -->
        <div v-if="newProg.source_type === 'c_snippet'" class="modal-vis-block">
          <CodeParamTagsBar
            v-model="modalTagPreviewValues"
            :c-code="newProg.c_code"
            allow-insert-snippets
            title="源码 @param 参数标签实时解析与一键打标签"
            @insert-tag-line="insertTagSnippetToModal"
          />

          <div class="mvb-bar mvb-tabs-bar" style="margin-top: 10px">
            <div class="mvb-underline-tabs">
              <button
                type="button"
                class="mvb-utab"
                :class="{ active: modalVisTab === 'gcc_opt' }"
                @click="modalVisTab = 'gcc_opt'; showModalCodeDiagram = true"
              >
                GCC 优化等级与目标码行为对比 ({{ newProg.compile_flags || '-O2' }})
              </button>
              <button
                type="button"
                class="mvb-utab"
                :class="{ active: modalVisTab === 'cfg' }"
                @click="modalVisTab = 'cfg'; showModalCodeDiagram = true"
              >
                控制流与共享缓存复用图解
              </button>
            </div>
            <button type="button" class="btn-xs" @click="showModalCodeDiagram = !showModalCodeDiagram">
              {{ showModalCodeDiagram ? '▾ 收起分析区' : '▸ 展开分析区' }}
            </button>
          </div>
          <template v-if="showModalCodeDiagram">
            <GccOptInspector
              v-if="modalVisTab === 'gcc_opt'"
              v-model:active-flags="newProg.compile_flags"
              :board-id="boardId"
              :board-name="boardName"
              :program-name="newProg.name || 'custom_kernel'"
              :c-code="newProg.c_code"
              :ref-code="refBaselineCode"
              :ref-title="refBaselineTitle"
              :library-programs="library"
              :tag-params="modalTagPreviewValues"
              :working-set-kb="newProg.working_set_kb"
              :iterations="newProg.default_iters"
            />
            <InterferenceCodeVisualizer
              v-else
              primitive="victim_c"
              core-label="MODIFIED"
              :program-title="newProg.name || '自定义 C 基准'"
              :working-set-kb="newProg.working_set_kb"
              :iterations="newProg.default_iters"
              :llc-kb="llcKb"
              :custom-c-code="newProg.c_code"
              :tag-values="modalTagPreviewValues"
            />
          </template>
        </div>
        <div v-else class="add-grid" style="margin-top: 10px">
          <div class="tf-item">
            <label>板端文件绝对路径 *</label>
            <input v-model="newProg.board_path" placeholder="/home/pxy/bench/test.c 或 /home/pxy/bench/a.out" />
          </div>
          <div class="tf-item">
            <label>运行命令行参数（选填）</label>
            <input v-model="newProg.run_args" placeholder="如: /dev/shm/input.dat" />
          </div>
        </div>

        <p v-if="addErr" class="err-txt">[ERR] {{ addErr }}</p>
        <div class="mb-foot">
          <button
            v-if="jumpedFromOtherTab && returnTabLabel"
            type="button"
            class="btn-pill"
            @click="showAddModal = false; jumpedFromOtherTab = false; emit('return-from-edit')"
          >
            ← 返回{{ returnTabLabel }}
          </button>
          <button type="button" class="btn-pill" @click="showAddModal = false; jumpedFromOtherTab = false">取消</button>
          <button type="button" class="btn-pill blue" v-if="jumpedFromOtherTab && returnTabLabel" @click="handleSaveCustomProg(false)">
            仅保存至程序库
          </button>
          <button
            v-if="jumpedFromOtherTab && returnTabLabel"
            type="button"
            class="btn-start"
            @click="handleSaveCustomProg(true)"
          >
            保存并返回{{ returnTabLabel }}
          </button>
          <button v-else type="button" class="btn-start" @click="handleSaveCustomProg(false)">
            保存至 C 程序库
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.autotune-wrap { display: flex; flex-direction: column; gap: 0; background: #ffffff; }
.card {
  background: #ffffff;
  border: none;
  border-bottom: 1px solid #e4eaf0;
  border-radius: 0;
  padding: 16px 22px 20px;
  box-shadow: none;
  margin-bottom: 0;
}
.at-top-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  background: #f9fbfd;
  border: none;
  border-bottom: 1px solid #e4eaf0;
  padding: 10px 22px;
}
.atb-left, .atb-right { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.atb-field { display: inline-flex; align-items: center; gap: 6px; font-size: 11.8px; font-weight: 600; color: #475569; }
.atb-field select, .atb-field input {
  padding: 4px 8px;
  border: 1px solid transparent;
  border-radius: 4px;
  font-size: 12px;
  background: #edf2f7;
  color: #1e293b;
  transition: background 0.12s, border-color 0.12s;
}
.atb-field select:focus, .atb-field input:focus {
  background: #ffffff;
  border-color: var(--rvs-accent);
  outline: none;
}
.atb-mode-sel { max-width: 340px; }
.atb-num { width: 56px; font-family: 'Consolas', monospace; font-weight: 700; }
.lh-left { display: flex; align-items: baseline; gap: 20px; flex-wrap: wrap; font-size: 13.5px; color: #0f172a; }
.inline-cats { margin-bottom: 0 !important; }
.inline-cats button { padding: 4px 0 !important; font-size: 12px !important; }
.at-table-wrap {
  overflow-x: auto;
  border: none;
  border-top: 1.5px solid #334155;
  border-bottom: 1.5px solid #334155;
  border-radius: 0;
}
.at-lib-table { width: 100%; border-collapse: collapse; font-size: 12.2px; }
.at-lib-table th {
  text-align: left;
  padding: 8px 10px;
  background: #e8eef3;
  border-bottom: 1.5px solid #94a3b8;
  font-size: 11.4px;
  color: #1e293b;
  font-weight: 700;
}
.at-lib-table td {
  padding: 8px 10px;
  border-bottom: 1px solid #cbd5e1;
  vertical-align: middle;
  cursor: pointer;
}
.at-lib-table tbody tr:nth-child(even) { background: #f2f5f9; }
.at-lib-table tbody tr:last-child td { border-bottom: none; }
.at-lib-table tbody tr.checked { background: #e8f2ef; }
.at-lib-table tbody tr:hover { background: #dfeee8; box-shadow: inset 3px 0 0 var(--rvs-accent); }
.mono-td { font-family: 'Consolas', monospace; font-size: 11.8px; color: #334155; }
.compat-toast-line {
  margin: 0 0 8px 0;
  padding: 5px 10px;
  border-radius: 4px;
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  color: #065f46;
  font-size: 11.5px;
  font-weight: 600;
}
.compat-cell {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.cc-top,
.cc-sub {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
}
.run-status-pill {
  display: inline-block;
  padding: 1.5px 6px;
  border-radius: 2px;
  font-size: 10.8px;
  font-weight: 700;
}
.run-status-pill.verified {
  background: #dff7ee;
  color: #0f766e;
}
.run-status-pill.unverified {
  background: #f1f5f9;
  color: #64748b;
  font-weight: 500;
}
.run-status-pill.failed {
  background: #fee2e2;
  color: #b91c1c;
}
.btn-mini-pf {
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #0f766e;
  font-size: 10px;
  font-weight: 700;
  padding: 1px 5px;
  border-radius: 4px;
  cursor: pointer;
}
.btn-mini-pf:hover:not(:disabled) {
  background: #ecfdf5;
  border-color: #0d9488;
}
.llc-fit-chip {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 3px;
  background: #f1f5f9;
  color: #334155;
  font-family: 'Consolas', monospace;
}
.issue-micro-pill {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 3px;
  font-weight: 600;
}
.issue-micro-pill.clean {
  background: #f0fdf4;
  color: #15803d;
}
.issue-micro-pill.info {
  background: #eff6ff;
  color: #1d4ed8;
}
.issue-micro-pill.caution {
  background: #fffbeb;
  color: #b45309;
  border: 1px solid #fde68a;
}
.issue-micro-pill.blocker {
  background: #fef2f2;
  color: #b91c1c;
  border: 1px solid #fecaca;
}
.live-compat-guard {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  margin-bottom: 6px;
  border-radius: 5px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  font-size: 11px;
}
.lcg-head {
  font-weight: 700;
  color: #334155;
}
.lcg-pill {
  padding: 2px 7px;
  border-radius: 4px;
  font-size: 11px;
}
.lcg-pill.clean {
  background: #ecfdf5;
  color: #0f766e;
  font-weight: 600;
}
.lcg-pill.info {
  background: #eff6ff;
  color: #1e40af;
}
.lcg-pill.caution {
  background: #fffbeb;
  color: #92400e;
  border: 1px solid #fde68a;
}
.lcg-pill.blocker {
  background: #fef2f2;
  color: #991b1b;
  border: 1px solid #fecaca;
}
.sens-td { font-size: 11.4px; color: #566473; }
.muted-dash { color: #cbd5e1; }
.at-row-acts { display: flex; gap: 6px; align-items: center; }
.at-row-acts .btn-edit-prog.vis { margin-left: 0; }
.lib-head, .tc-head { display: flex; justify-content: space-between; align-items: center; gap: 14px; flex-wrap: wrap; margin-bottom: 10px; }
.lib-head h3, .tc-head h3 { font-size: 14px; color: #0f172a; margin-bottom: 0; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.lib-head p, .tc-head p { font-size: 12px; color: #566473; }
.tc-head code { background: #edf2f7; color: #1f2a36; padding: 1px 5px; border-radius: 3px; font-family: 'Consolas', monospace; }

.lib-btns, .tc-actions { display: flex; gap: 4px; flex-wrap: wrap; align-items: center; }
.btn-pill {
  background: transparent;
  border: none;
  padding: 5px 8px;
  border-radius: 4px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  color: #475569;
  transition: background 0.12s, color 0.12s;
}
.btn-pill:hover { background: #edf2f7; color: #0f172a; }
.btn-pill.star { color: var(--rvs-accent); font-weight: 700; }
.btn-pill.blue { color: var(--rvs-accent); }
.btn-pill.dark { background: #eaf1f6; color: var(--rvs-accent); font-weight: 700; }
.btn-pill.dark:hover { background: #dce8f0; }

.cat-tabs { display: inline-flex; gap: 16px; flex-wrap: wrap; margin-bottom: 10px; }
.cat-tabs button {
  padding: 4px 0;
  border-radius: 0;
  border: none;
  border-bottom: 2px solid transparent;
  background: none;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  color: #64748b;
}
.cat-tabs button:hover { color: #1e293b; }
.cat-tabs button.active { background: none; color: #1e293b; border-bottom-color: var(--rvs-accent); font-weight: 700; }
.cat-tabs button.fav-tab { color: #8c621f; }
.cat-tabs button.fav-tab.active { color: #7a5212; border-bottom-color: #b88028; }
.btn-pill.fav-act { color: #8c621f; font-weight: 700; }
.btn-pill.fav-act:hover { background: #fbf4e6; color: #6e480d; }

/* 无框多维标签搜索与过滤条 */
.prog-filter-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.pfb-search {
  position: relative;
  flex: 1;
  min-width: 280px;
  display: flex;
  align-items: center;
}
.pfb-search input {
  width: 100%;
  background: #edf2f7;
  border: 1px solid transparent;
  border-radius: 4px;
  padding: 5px 26px 5px 10px;
  font-size: 12px;
  color: #1e293b;
  transition: background 0.12s, border-color 0.12s;
}
.pfb-search input:focus {
  background: #ffffff;
  border-color: var(--rvs-accent);
  outline: none;
}
.pfb-clear-x {
  position: absolute;
  right: 6px;
  background: none;
  border: none;
  color: #64748b;
  cursor: pointer;
  font-size: 11px;
  padding: 2px 4px;
}
.pfb-selects {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.pfb-selects select {
  background: #edf2f7;
  border: 1px solid transparent;
  border-radius: 4px;
  padding: 5px 8px;
  font-size: 11.8px;
  color: #334155;
  font-weight: 600;
  cursor: pointer;
}
.pfb-selects select:focus {
  background: #ffffff;
  border-color: var(--rvs-accent);
  outline: none;
}
.pfb-count {
  font-size: 11.5px;
  color: #64748b;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.pfb-reset {
  background: none;
  border: none;
  color: var(--rvs-accent);
  font-size: 11.8px;
  font-weight: 700;
  cursor: pointer;
  padding: 2px 4px;
}
.pfb-reset:hover { text-decoration: underline; }

.empty-filter-state {
  padding: 22px 12px;
  text-align: center;
  font-size: 12.5px;
  color: #64748b;
  border-top: 1px solid #e4eaf0;
  border-bottom: 1px solid #e4eaf0;
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 10px;
}

.btn-fav-star {
  background: none;
  border: none;
  font-size: 15px;
  line-height: 1;
  color: #c5d0dc;
  cursor: pointer;
  padding: 2px 4px;
  transition: color 0.12s, transform 0.12s;
}
.btn-fav-star:hover { color: #c48b2c; transform: scale(1.1); }
.btn-fav-star.active { color: #c48b2c; }
.at-lib-table tr.favorited td:first-child { box-shadow: inset 2.5px 0 0 #d6a146; }

.prog-name-cell {
  display: flex;
  align-items: baseline;
  gap: 7px;
  flex-wrap: wrap;
}
.extra-micro-tag {
  font-size: 10.5px;
  color: #64748b;
  background: #f1f5f9;
  padding: 1px 5px;
  border-radius: 3px;
  cursor: pointer;
}
.extra-micro-tag:hover { background: #e2e8f0; color: #1e293b; }

.tag-link {
  background: none;
  border: none;
  padding: 2px 5px;
  border-radius: 3px;
  font-size: 11.6px;
  color: #475569;
  cursor: pointer;
  text-align: left;
  font-family: inherit;
}
.tag-link:hover { background: #edf2f7; color: #0f172a; }
.tag-link.author { color: #526273; }
.tag-link.ptype { color: #334155; font-weight: 500; }
.tag-link.param {
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  color: var(--rvs-accent);
  font-weight: 700;
}
.tag-link.active {
  background: var(--rvs-accent);
  color: #ffffff !important;
  font-weight: 700;
}

.res-tag-group {
  display: flex;
  gap: 5px;
  flex-wrap: wrap;
}
.res-soft-tag {
  border: none;
  padding: 2px 7px;
  border-radius: 3px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  transition: opacity 0.12s, box-shadow 0.12s;
}
.res-soft-tag.llc { background: #eaf1f6; color: #2a4e61; }
.res-soft-tag.dram { background: #f8eee9; color: #8f4331; }
.res-soft-tag.tlb { background: #efeef7; color: #524775; }
.res-soft-tag.bw { background: #ebf4f1; color: #2a5c50; }
.res-soft-tag.bus { background: #f4f1e8; color: #6e572b; }
.res-soft-tag:hover { opacity: 0.86; }
.res-soft-tag.active {
  box-shadow: inset 0 0 0 1.5px currentColor;
  font-weight: 700;
}

.modal-tags-editor {
  margin-top: 10px;
  padding: 9px 12px;
  background: #f8fafc;
  border-radius: 4px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.mte-res, .mte-right {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.mte-lbl { font-size: 11.5px; font-weight: 700; color: #475569; }
.res-soft-tag.selectable { opacity: 0.55; }
.res-soft-tag.selectable.active { opacity: 1; }
.mte-inline {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11.5px;
  color: #475569;
  font-weight: 600;
}
.mte-num {
  width: 66px;
  padding: 4px 6px;
  border: 1px solid transparent;
  border-radius: 4px;
  background: #edf2f7;
  font-family: 'Consolas', monospace;
  font-weight: 700;
  font-size: 12px;
}
.mte-num.short { width: 52px; }
.mte-extra {
  width: 148px;
  padding: 4px 8px;
  border: 1px solid transparent;
  border-radius: 4px;
  background: #edf2f7;
  font-size: 11.8px;
}
.mte-param-count {
  font-size: 11.5px;
  color: #475569;
  margin-left: 4px;
}
.mte-param-count strong {
  color: var(--rvs-accent);
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}

.btn-edit-prog {
  background: transparent;
  border: none;
  color: var(--rvs-accent);
  font-size: 11.5px;
  font-weight: 600;
  padding: 2px 6px;
  border-radius: 3px;
  cursor: pointer;
  white-space: nowrap;
}
.btn-edit-prog:hover { background: #edf2f7; color: #0f172a; }
.btn-edit-prog.vis { margin-left: auto; color: #526273; }
.btn-edit-prog.vis.active { background: #eaf1f6; color: var(--rvs-accent); font-weight: 700; }
.lib-diagram-drawer { margin-top: 14px; padding-top: 12px; border-top: 1px solid #e4eaf0; }
.ldd-bar { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12.2px; color: #1f2a36; margin-bottom: 8px; }
.ldd-actions { display: flex; gap: 4px; flex-wrap: wrap; }

.btn-rm { background: none; border: none; color: #94a3b8; cursor: pointer; font-size: 13px; }
.btn-rm:hover { color: #991b1b; }
.cat-chip { font-size: 11.5px; background: none; border: none; color: #526273; padding: 0; font-weight: 500; }
.ws-chip { font-size: 11px; background: none; border: none; color: #334155; padding: 0; font-family: 'Consolas', monospace; }
.tag-count-chip { font-size: 11.5px; background: none; border: none; color: var(--rvs-accent); padding: 0; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; font-weight: 700; white-space: nowrap; }
.btn-xs.primary-act { background: #eaf1f6; color: var(--rvs-accent); font-weight: 700; }
.btn-xs.primary-act:hover { background: #dce8f0; }

.btn-demo { background: transparent; color: #475569; border: none; padding: 6px 10px; border-radius: 4px; font-size: 12px; font-weight: 600; cursor: pointer; }
.btn-start { background: var(--rvs-accent); color: #fff; border: none; padding: 6px 14px; border-radius: 4px; font-size: 12.5px; font-weight: 700; cursor: pointer; }
.btn-start:hover:not(:disabled) { background: var(--rvs-accent-hover); }
.btn-start:disabled { background: #9aa7b5; cursor: not-allowed; }

.tc-form { display: grid; grid-template-columns: 2fr 1fr 1fr 1fr; gap: 10px; align-items: start; }
.tf-item { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.tf-item label { font-size: 11.5px; color: #475569; font-weight: 600; }
.tf-lbl-row { display: flex; justify-content: space-between; align-items: center; gap: 4px; flex-wrap: wrap; }
.range-tag { font-family: 'Consolas', 'Microsoft YaHei', sans-serif; font-size: 10.5px; font-weight: 600; color: #64748b; font-variant-numeric: tabular-nums; }
.tf-item select, .tf-item input { padding: 6px 10px; border: 1px solid transparent; border-radius: 4px; font-size: 12.5px; background: #edf2f7; font-variant-numeric: tabular-nums; }
.tf-item select:focus, .tf-item input:focus { background: #ffffff; border-color: var(--rvs-accent); outline: none; }

.err-strip { background: #fdf3f1; color: #8f3d2b; border-bottom: 1px solid #eccbc3; padding: 8px 22px; font-size: 12.5px; display: flex; justify-content: space-between; }
.err-strip button { background: none; border: none; color: #8f3d2b; cursor: pointer; }

.tune-results { display: flex; flex-direction: column; gap: 0; background: #ffffff; }
.progress-card { background: #f8fbfe; border-bottom: 1px solid #e4eaf0; padding: 12px 22px; }
.pc-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.pc-left { display: flex; align-items: center; gap: 10px; }
.pc-left p { font-size: 12px; color: var(--rvs-accent); }
.spin { width: 16px; height: 16px; border: 2.5px solid #c5d6e2; border-top-color: var(--rvs-accent); border-radius: 50%; animation: sp 0.8s linear infinite; }
@keyframes sp { to { transform: rotate(360deg); } }
.pbar-track { height: 5px; background: #e2e8f0; border-radius: 2px; overflow: hidden; }
.pbar-fill { height: 100%; background: var(--rvs-accent); transition: width 0.3s; }
.btn-stop { background: #a8513c; color: #fff; border: none; padding: 5px 12px; border-radius: 4px; font-size: 12px; font-weight: 600; cursor: pointer; }

.fail-box { background: #fdf3f1; border-bottom: 1px solid #eccbc3; color: #991b1b; }
.fail-box pre { margin-top: 6px; background: #0f172a; color: #fca5a5; padding: 10px; border-radius: 4px; font-size: 12px; white-space: pre-wrap; }

.kpi-row {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 0;
  margin-bottom: 0;
  padding: 14px 22px;
  border-bottom: 1px solid #e4eaf0;
  background: #ffffff;
}
.k-card {
  background: transparent;
  border: none;
  border-right: 1px solid #eef2f7;
  border-radius: 0;
  padding: 2px 18px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.k-card:first-child { padding-left: 0; }
.k-card:last-child { border-right: none; }
.kl { font-size: 11px; color: #64748b; font-weight: 600; }
.kv { font-size: 21px; font-weight: 700; color: #0f172a; font-family: 'Consolas', monospace; font-variant-numeric: tabular-nums; }
.k-card.peak .kv { color: var(--rvs-accent); }
.k-card.cov .kv { color: #2d6658; }
.kv small { font-size: 13px; color: #64748b; font-weight: 500; }
.ks { font-size: 11px; color: #64748b; }

.vis-grid {
  display: grid;
  grid-template-columns: 1.05fr 1fr;
  gap: 0;
  border-bottom: 1px solid #e4eaf0;
}
.vis-grid > .card {
  border-bottom: none;
}
.vis-grid > .card:first-child {
  border-right: 1px solid #e4eaf0;
}
.v-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.v-head h4 { font-size: 13.8px; color: #0f172a; font-weight: 700; }
.dot-legend { display: flex; gap: 12px; flex-wrap: wrap; font-size: 11px; color: #475569; margin-bottom: 8px; }
.dot-legend i { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 4px; vertical-align: middle; }
.env-line { display: inline-block; width: 14px; height: 2px; background: #0f172a; vertical-align: middle; margin-right: 4px; }
.conv-svg { width: 100%; height: auto; display: block; }

.heatmap-scroll {
  overflow-x: auto;
  border-top: 1.5px solid #334155;
  border-bottom: 1.5px solid #334155;
}
.hm-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.hm-table th, .hm-table td { border-bottom: 1px solid #cbd5e1; padding: 8px 9px; text-align: center; }
.hm-table th { background: #e8eef3; border-bottom: 1.5px solid #94a3b8; color: #1e293b; font-weight: 700; }
.hm-table tbody tr:nth-child(even) td.prog-cell { background: #f2f5f9; }
.hm-table tbody tr:hover td.prog-cell { background: #dfeee8; box-shadow: inset 3px 0 0 var(--rvs-accent); }
.prog-cell { text-align: left !important; white-space: nowrap; }
.prog-cell small { display: block; color: #64748b; font-size: 10.5px; font-family: 'Consolas', monospace; }
.hm-val { font-family: 'Consolas', monospace; cursor: help; }
.hm-hint { font-size: 11.2px; color: #64748b; margin-top: 8px; }

.suite-list {
  display: flex;
  flex-direction: column;
  gap: 0;
  border-top: 1.5px solid #334155;
  border-bottom: 1.5px solid #334155;
}
.suite-head-row {
  display: grid;
  grid-template-columns: 54px minmax(230px, 1.55fr) minmax(140px, 1fr) 96px 106px 132px;
  align-items: center;
  gap: 14px;
  padding: 8px 12px;
  background: #e8eef3;
  border-bottom: 1.5px solid #94a3b8;
  font-size: 11.3px;
  font-weight: 700;
  color: #334155;
}
.suite-head-row .num { text-align: right; }
.suite-head-row .act { text-align: right; padding-right: 4px; }

.suite-item-block {
  border: none;
  border-bottom: 1px solid #cbd5e1;
  background: #ffffff;
}
.suite-item-block:nth-child(odd) {
  /* 注意第1个子元素是 suite-head-row，故第2、4、6个数据行为 odd -> 斑马条纹交替 */
  background: #f2f5f9;
}
.suite-item-block.champion {
  box-shadow: inset 3px 0 0 var(--rvs-accent);
}
.suite-item-block:last-child { border-bottom: none; }

.suite-item {
  display: grid;
  grid-template-columns: 54px minmax(230px, 1.55fr) minmax(140px, 1fr) 96px 106px 132px;
  align-items: center;
  gap: 14px;
  padding: 10px 12px;
  cursor: pointer;
  transition: background 0.1s ease;
}
.suite-item:hover {
  background: #dfeee8 !important;
  box-shadow: inset 3px 0 0 var(--rvs-accent);
}
@media (max-width: 980px) {
  .suite-head-row { display: none; }
  .suite-item {
    grid-template-columns: 48px 1fr auto;
    row-gap: 6px;
  }
  .si-meter-col { display: none; }
}

.si-rank {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--rvs-accent);
  font-weight: 800;
  font-size: 13px;
  font-family: 'Consolas', monospace;
}
.si-top-mark {
  color: #b45309;
  font-size: 11px;
}

.si-topo {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.si-cores-cnt {
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 11.5px;
  font-weight: 800;
  color: #1e293b;
  white-space: nowrap;
}
.si-core-tokens {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  min-width: 0;
}
.si-core-tok {
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 12px;
  color: #0f172a;
  white-space: nowrap;
}
.si-core-tok b {
  color: #2b547e;
  font-weight: 800;
}
.si-core-tok.idle {
  color: #94a3b8;
}
.si-core-tok.idle b {
  color: #94a3b8;
}

.si-meter-col {
  display: flex;
  align-items: center;
}
.si-bar-track {
  position: relative;
  width: 100%;
  height: 10px;
  background: #dfe6ee;
  border-radius: 1.5px;
  overflow: visible;
}
.si-bar-geo {
  height: 100%;
  background: var(--rvs-accent);
  border-radius: 1.5px;
}
.si-bar-peak {
  position: absolute;
  top: -2px;
  bottom: -2px;
  width: 2.5px;
  background: #991b1b;
  border-radius: 1px;
}

.si-num-col,
.si-peak-col {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-variant-numeric: tabular-nums;
}
.si-geo {
  font-size: 13.5px;
  font-weight: 800;
  color: #0f172a;
}
.si-peak-val {
  font-size: 12.8px;
  font-weight: 800;
  color: #991b1b;
}
.si-num-col small,
.si-peak-col small {
  font-size: 10.4px;
  color: #64748b;
  max-width: 102px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.si-acts {
  display: inline-flex;
  justify-content: flex-end;
  align-items: center;
  gap: 6px;
}
.btn-suite-vis { background: transparent; color: #475569; border: none; padding: 4px 7px; border-radius: 3px; font-size: 11.6px; font-weight: 600; cursor: pointer; white-space: nowrap; }
.btn-suite-vis:hover { background: rgba(255, 255, 255, 0.75); color: #0f172a; }
.btn-suite-vis.open { background: #ffffff; color: var(--rvs-accent); font-weight: 700; }
.suite-vis-drawer { padding: 12px 14px 14px; border-top: 1px solid #cbd5e1; background: #f8fafc; }
.svd-tabs { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; font-size: 11.5px; color: #475569; font-weight: 600; border-bottom: 1px solid #e4eaf0; margin-bottom: 8px; }
.svd-tab { background: none; border: none; border-bottom: 2px solid transparent; color: #64748b; padding: 4px 0 6px; font-size: 11.5px; font-weight: 600; cursor: pointer; font-family: 'Consolas', monospace; }
.svd-tab.active { color: #0f172a; border-bottom-color: var(--rvs-accent); font-weight: 700; }
.svd-tab.idle { opacity: 0.72; }
.svd-idle-note { margin-top: 8px; padding: 8px 4px; font-size: 12px; color: #64748b; }
.modal-vis-block { margin-top: 12px; padding-top: 10px; border-top: 1px solid #e4eaf0; }
.mvb-bar { display: flex; justify-content: space-between; align-items: center; font-size: 12.5px; font-weight: 700; color: #0f172a; }
.mvb-tabs-bar { border-bottom: 1px solid #e4eaf0; margin-bottom: 8px; }
.mvb-underline-tabs { display: flex; align-items: center; gap: 18px; flex-wrap: wrap; }
.mvb-utab {
  background: none;
  border: none;
  border-bottom: 2px solid transparent;
  padding: 5px 2px 7px;
  font-size: 12.5px;
  font-weight: 600;
  color: #64748b;
  cursor: pointer;
}
.mvb-utab:hover { color: #0f172a; }
.mvb-utab.active { color: #0f172a; font-weight: 700; border-bottom-color: var(--rvs-accent); }
.mte-opt-sel {
  border: none;
  background: #edf2f7;
  color: #1e3a4c;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.8px;
  font-weight: 600;
  padding: 3px 7px;
  border-radius: 4px;
  outline: none;
}
.opt-flag-chip {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10.8px;
  font-weight: 700;
  background: #e6eff3;
  color: #244454;
  padding: 1px 6px;
  border-radius: 3px;
  margin-left: 5px;
}
.atb-name-inp {
  width: 215px;
  padding: 4px 8px;
  border: 1px solid var(--rvs-border, #cfd9d5);
  border-radius: 4px;
  font-size: 12px;
  color: var(--rvs-text-main, #182622);
}
.atb-resync-btn {
  background: none;
  border: none;
  color: var(--rvs-accent);
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
  padding: 0 3px;
}
.at-collapsed-sum {
  font-size: 12px;
  color: #526660;
  margin-left: 8px;
}
.at-clean-prog-list {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 0 18px;
  padding: 0;
  border-top: 1.5px solid #334155;
  border-bottom: 1.5px solid #334155;
  max-height: 310px;
  overflow-y: auto;
}
@media (max-width: 960px) {
  .at-clean-prog-list {
    grid-template-columns: 1fr;
  }
}
.acpl-item {
  border-bottom: 1px solid #cbd5e1;
  padding: 7px 8px;
  cursor: pointer;
}
@media (min-width: 961px) {
  .acpl-item:nth-child(6n + 4),
  .acpl-item:nth-child(6n + 5),
  .acpl-item:nth-child(6n + 6) {
    background: #f2f5f9;
  }
}
@media (max-width: 960px) {
  .acpl-item:nth-child(even) {
    background: #f2f5f9;
  }
}
.acpl-item:hover {
  background: #dfeee8 !important;
  box-shadow: inset 3px 0 0 var(--rvs-accent);
}
.acpl-item.checked {
  background: #e9f5f0;
  box-shadow: inset 3px 0 0 var(--rvs-accent);
}
.acpl-item.expanded {
  grid-column: 1 / -1;
  background: #f7faf9;
  padding: 7px 10px;
}
.acpl-row {
  display: flex;
  align-items: center;
  gap: 7px;
}
.acpl-name {
  flex: 1;
  font-size: 12.5px;
  color: var(--rvs-text-main, #182622);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.acpl-exp-btn {
  background: none;
  border: none;
  color: #64748b;
  font-size: 11.5px;
  padding: 2px 6px;
  border-radius: 3px;
  cursor: pointer;
}
.acpl-exp-btn:hover {
  color: var(--rvs-accent);
  background: var(--rvs-accent-soft, #eaf7f4);
}
.acpl-detail {
  margin-top: 6px;
  padding-top: 6px;
  border-top: 1px dashed #d5e0dc;
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  font-size: 11.5px;
}
.acpl-desc {
  color: #475569;
  font-weight: 600;
}
.acpl-acts {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.btn-apply { background: transparent; color: var(--rvs-accent); border: none; padding: 4px 8px; border-radius: 4px; font-size: 11.8px; font-weight: 700; cursor: pointer; }
.btn-apply:hover { background: #eaf1f6; color: #1e293b; }
.btn-xs { background: transparent; border: none; padding: 4px 8px; border-radius: 4px; font-size: 11.5px; font-weight: 600; cursor: pointer; color: #526273; }
.btn-xs:hover { background: #edf2f7; color: #0f172a; }

/* 弹窗 */
.modal-mask { position: fixed; inset: 0; background: rgba(24, 34, 46, 0.48); display: flex; justify-content: center; align-items: center; z-index: 400; }
.modal-box { background: #ffffff; border-top: 3px solid var(--rvs-accent); border-radius: 4px; width: 640px; max-width: 94vw; max-height: 88vh; overflow-y: auto; padding: 18px 22px; box-shadow: 0 16px 40px rgba(15, 23, 42, 0.2); }
.modal-box.wide-diff-modal { width: 1080px; }
.mb-head { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 14px; }
.mb-sub { display: block; font-size: 12px; color: #64748b; margin-top: 2px; }
.mb-head button { background: none; border: none; font-size: 18px; cursor: pointer; color: #64748b; }
.scan-bar { display: flex; gap: 8px; margin-bottom: 10px; }
.scan-bar input { flex: 1; padding: 7px 10px; border: 1px solid transparent; background: #edf2f7; border-radius: 4px; font-size: 13px; }
.scan-results { display: flex; flex-direction: column; max-height: 300px; overflow-y: auto; }
.sr-item { display: flex; justify-content: space-between; align-items: center; padding: 8px 4px; border-bottom: 1px solid #eef2f7; font-size: 12.5px; }
.sr-item small { display: block; color: #64748b; font-family: 'Consolas', monospace; font-size: 11px; }
.add-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.add-grid.four-cols { grid-template-columns: 1.3fr 1fr 1.3fr 0.8fr; }
.add-grid.five-cols { grid-template-columns: 1.2fr 0.95fr 1.25fr 0.78fr 0.72fr; }

/* 左右对照代码编辑区 */
.sbs-editor-wrap { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 12px; align-items: stretch; }
.sbs-pane { border: 1px solid #334155; border-radius: 6px; overflow: hidden; background: #0f172a; display: flex; flex-direction: column; }
.sbs-bar { background: #1e293b; color: #e2e8f0; padding: 7px 11px; display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; border-bottom: 1px solid #334155; }
.sbs-title { font-size: 12px; font-weight: 700; color: #f1f5f9; }
.sbs-title code { background: #0f172a; color: #38bdf8; padding: 1px 5px; border-radius: 4px; font-size: 11px; }
.ref-tpl-sel { background: #0f172a; color: #cbd5e1; border: 1px solid #475569; border-radius: 4px; padding: 3px 7px; font-size: 11.5px; }
.sbs-right-tools { display: flex; align-items: center; gap: 7px; }
.diff-pill { font-size: 11px; padding: 2px 7px; border-radius: 2px; background: #334155; color: #cbd5e1; font-weight: 600; }
.diff-pill.active { background: rgba(245, 158, 11, 0.22); color: #fcd34d; }
.btn-reset-code { background: transparent; color: #93c5fd; border: none; padding: 2px 6px; font-size: 11px; cursor: pointer; font-weight: 600; }
.btn-reset-code:hover { color: #ffffff; text-decoration: underline; }

.err-txt { color: #dc2626; font-size: 12px; margin: 8px 0; }
.empty-tip, .loading-sm { font-size: 12.5px; color: #64748b; padding: 12px 0; }
.mb-foot {
  position: sticky;
  bottom: -18px;
  background: #ffffff;
  border-top: 1px solid #e4eaf0;
  padding: 10px 0 4px;
  margin-top: 14px;
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  z-index: 5;
}

@media (max-width: 960px) {
  .tc-form, .vis-grid, .kpi-row, .add-grid, .add-grid.four-cols, .add-grid.five-cols, .sbs-editor-wrap { grid-template-columns: 1fr; }
  .vis-grid > .card:first-child { border-right: none; border-bottom: 1px solid #e4eaf0; }
  .k-card { border-right: none; border-bottom: 1px solid #eef2f7; padding: 8px 0; }
}
</style>
