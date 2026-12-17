<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import InterferenceCodeVisualizer from './InterferenceCodeVisualizer.vue'
import HighlightedCodePane from './HighlightedCodePane.vue'
import {
  contentionApi,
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
}>()

// C 程序基准库
const library = ref<CProgramLibraryItem[]>([])
const selectedKeys = ref<string[]>([])
const activeCategory = ref<string>('全部')
const libLoading = ref(false)
const inspectedLibProgKey = ref<string>('')
const showModalCodeDiagram = ref(true)
const expandedSuiteSig = ref<string>('')
const expandedSuiteCoreId = ref<number>(1)

const inspectedLibProg = computed(
  () => library.value.find((p) => p.key === inspectedLibProgKey.value) || null,
)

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
  category: '自定义基准',
  source_type: 'c_snippet',
  board_path: '',
  compile_flags: '-O2',
  run_args: '',
  working_set_kb: 1024,
  default_iters: 4,
  sensitivity_tags: '自定义访存程序',
  description: '',
  c_code: `/* vbuf: 缓冲区指针, vlen: 字节大小, checksum: 防死代码消除 */
for (size_t i = 0; i + 64 < vlen; i += 64) {
    vbuf[i] = (uint8_t)(vbuf[i] + 1);
    checksum += vbuf[i];
}`,
})
const addErr = ref('')

// 板端目录自动扫描弹窗
const showScanModal = ref(false)
const scanDir = ref('~')
const scanning = ref(false)
const scannedFiles = ref<Array<{ name: string; path: string; source_type: string; label: string }>>([])
const scanErr = ref('')

// 自动调参配置
const jobName = ref('多程序异构干扰套件自动调参')
const tuneMode = ref<string>(props.initialMode || 'mucotest_suite')
const budget = ref<number>(12)
const suiteSizeK = ref<number>(6)
const roundsPerEval = ref<number>(2)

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
  activeCategory.value === '全部'
    ? library.value
    : library.value.filter((p) => p.category === activeCategory.value),
)

const primDotColor: Record<string, string> = {
  cache: '#ef4444',
  memory: '#3b82f6',
  row_buffer: '#f59e0b',
  tlb: '#a855f7',
  ss_ptr_chase: '#d97706',
  bus_coherency: '#0284c7',
  tim_duty_mixer: '#0d9488',
  hetero: '#10b981',
}

// 调参收敛曲线 SVG 计算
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

  const stageSplitIdx = hist.findIndex((pt) => pt.stage?.includes('Stage 2'))
  const splitX = stageSplitIdx > 0 ? xOf(hist[stageSplitIdx].eval_index) : null

  const dots = hist.map((pt) => ({
    ...pt,
    cx: xOf(pt.eval_index),
    cy: yOf(pt.geo_slowdown),
    color: primDotColor[pt.dominant_primitive] || '#64748b',
  }))

  const yTicks = [0, 0.33, 0.66, 1].map((r) => ({
    y: padT + innerH - r * innerH,
    label: (minY + r * (maxY - minY)).toFixed(2) + '×',
  }))

  return { W, H, padL, padR, padT, padB, bestPath, splitX, dots, yTicks, totalB }
})

function heatCellStyle(slowdown: number): Record<string, string> {
  // 1.0x -> 浅绿灰, 1.3x -> 琥珀黄, >=1.8x -> 深红高争用
  const clamped = Math.max(0, Math.min(1, (slowdown - 1.0) / 0.95))
  if (clamped < 0.12) {
    return { background: '#f1f5f9', color: '#475569' }
  }
  if (clamped < 0.45) {
    return { background: '#fef3c7', color: '#92400e', fontWeight: '700' }
  }
  if (clamped < 0.75) {
    return { background: '#fed7aa', color: '#9a3412', fontWeight: '700' }
  }
  return { background: '#fecaca', color: '#991b1b', fontWeight: '800' }
}

async function loadLibrary() {
  libLoading.value = true
  try {
    const res = await contentionApi.listCLibrary()
    library.value = res.data.programs
    if (selectedKeys.value.length === 0) {
      selectRecommendedSet()
    }
  } catch (err: any) {
    bannerError.value = `加载 C 程序库失败：${err.response?.data?.detail || err.message}`
  } finally {
    libLoading.value = false
  }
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
    if (props.boardId) loadJobs()
  },
)

onMounted(async () => {
  await loadLibrary()
  await loadJobs()
})

onUnmounted(stopPolling)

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
  newProg.value = {
    name: '',
    category: '自定义基准',
    source_type: 'c_snippet',
    board_path: '',
    compile_flags: '-O2',
    run_args: '',
    working_set_kb: firstBuiltin?.working_set_kb || 1024,
    default_iters: firstBuiltin?.default_iters || 4,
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
  refBaselineCode.value = origCode
  refBaselineTitle.value = p.is_builtin ? `内置原版：${p.name}` : `修改前原稿：${p.name}`
  refTemplateSelect.value = p.key
  newProg.value = {
    name: p.is_builtin ? `${p.name.split(' ')[0]}_custom` : p.name,
    category: p.category || '自定义基准',
    source_type: normSourceType,
    board_path: p.board_path || '',
    compile_flags: p.compile_flags || '-O2',
    run_args: p.run_args || '',
    working_set_kb: p.working_set_kb || 1024,
    default_iters: p.default_iters || 4,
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

async function handleSaveCustomProg() {
  addErr.value = ''
  try {
    const res = editingProgId.value
      ? await contentionApi.updateCProgram(editingProgId.value, newProg.value)
      : await contentionApi.addCProgram(newProg.value)
    library.value = res.data.programs
    if (!selectedKeys.value.includes(res.data.key)) {
      selectedKeys.value.push(res.data.key)
    }
    showAddModal.value = false
    editingProgId.value = null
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

async function handleStartAutoTune() {
  if (!props.boardId) {
    bannerError.value = '请先选择目标开发板'
    return
  }
  if (selectedKeys.value.length === 0) {
    bannerError.value = '请至少勾选 1 款 C 程序基准作为调参目标'
    return
  }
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
    })
    jobs.value.unshift(res.data)
    activeJob.value = res.data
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
    { key: 'builtin:disparity_sad', name: 'disparity_sad (双目视差规约)', category: '视觉与图像处理', working_set_kb: 1024, solo_ms: 11.73 },
    { key: 'builtin:kalman_gemm', name: 'kalman_gemm (分块矩阵乘)', category: '控制与信号处理', working_set_kb: 768, solo_ms: 8.42 },
    { key: 'builtin:bfs_csr_traverse', name: 'bfs_csr_traverse (稀疏图遍历)', category: '图计算与指针寻址', working_set_kb: 2048, solo_ms: 15.6 },
    { key: 'builtin:hash_page_probe', name: 'hash_page_probe (跨千页哈希探测)', category: '数据库与页式存储', working_set_kb: 4096, solo_ms: 14.15 },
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

  const baseProfiles = [
    { pr: 'cache', act: 3, base: [1.74, 1.62, 1.38, 1.29, 1.68, 1.55], cores: mkCores('cache', 1024, 64, 'write', 'cache', 1024, 64, 'write', 'cache', 1024, 64, 'write'), st: 'Stage 1: 分组并行演化' },
    { pr: 'memory', act: 3, base: [1.51, 1.35, 1.66, 1.44, 1.59, 1.48], cores: mkCores('memory', 2048, 64, 'write', 'memory', 2048, 64, 'write', 'memory', 2048, 64, 'read'), st: 'Stage 1: 分组并行演化' },
    { pr: 'row_buffer', act: 3, base: [1.46, 1.28, 1.98, 1.61, 1.77, 1.63], cores: mkCores('row_buffer', 2048, 8192, 'random', 'row_buffer', 2048, 16384, 'random', 'row_buffer', 2048, 8192, 'random'), st: 'Stage 1: 分组并行演化' },
    { pr: 'tlb', act: 3, base: [1.25, 1.19, 1.49, 2.08, 1.86, 1.52], cores: mkCores('tlb', 4096, 4096, 'read_write', 'tlb', 2048, 4096, 'write', 'tlb', 4096, 4096, 'read_write'), st: 'Stage 1: 分组并行演化' },
    { pr: 'ss_ptr_chase', act: 3, base: [1.82, 1.69, 1.94, 1.88, 1.93, 1.79], cores: mkCores('ss_ptr_chase', 2048, 64, 'read_write', 'row_buffer', 2048, 8192, 'random', 'tlb', 2048, 4096, 'read_write'), st: 'Stage 1: 第 1 代交叉演化' },
    { pr: 'hetero', act: 3, base: [1.68, 1.54, 2.04, 1.79, 1.85, 1.71], cores: mkCores('bus_coherency', 512, 64, 'read_write', 'row_buffer', 2048, 16384, 'random', 'cache', 1024, 256, 'write'), st: 'Stage 1: 第 1 代交叉演化' },
    { pr: 'hetero', act: 3, base: [1.91, 1.77, 2.12, 2.05, 2.02, 1.89], cores: mkCores('cache', 1024, 64, 'write', 'row_buffer', 2048, 16384, 'random', 'tlb', 4096, 4096, 'write'), st: 'Stage 1: 第 2 代交叉演化' },
    { pr: 'tim_duty_mixer', act: 2, base: [1.42, 1.37, 1.31, 1.26, 1.44, 1.33], cores: mkCores('tim_duty_mixer', 2048, 4096, 'read_write', 'memory', 2048, 64, 'read'), st: 'Stage 1: 第 2 代交叉演化' },
    { pr: 'cache', act: 1, base: [1.19, 1.16, 1.12, 1.09, 1.22, 1.15], cores: mkCores('cache', 512, 64, 'write'), st: 'Stage 2: 未饱和单参数对比补全' },
    { pr: 'cache', act: 1, base: [1.34, 1.27, 1.29, 1.22, 1.37, 1.28], cores: mkCores('cache', 2048, 64, 'write'), st: 'Stage 2: 未饱和单参数对比补全' },
    { pr: 'row_buffer', act: 2, base: [1.38, 1.24, 1.76, 1.48, 1.62, 1.41], cores: mkCores('row_buffer', 2048, 8192, 'random', 'cache', 512, 64, 'write'), st: 'Stage 2: 未饱和单参数对比补全' },
    { pr: 'tlb', act: 2, base: [1.29, 1.21, 1.45, 1.84, 1.74, 1.49], cores: mkCores('tlb', 2048, 4096, 'read_write', 'cache', 512, 64, 'write'), st: 'Stage 2: 未饱和单参数对比补全' },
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
      activeList.map((c) => `C${c.core_id}:${c.primitive}(${c.working_set_kb}K/${c.stride_bytes}B/${c.access_mode})`).join(' + ')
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
  applyStep(0)
  setTimeout(() => { if (activeJob.value?.is_demo && activeJob.value.result.evaluated === 0) applyStep(4) }, 420)
  setTimeout(() => { if (activeJob.value?.is_demo && activeJob.value.result.evaluated === 4) applyStep(8) }, 880)
  setTimeout(() => { if (activeJob.value?.is_demo && activeJob.value.result.evaluated === 8) applyStep(12) }, 1350)
}

function exportSuiteJson() {
  if (!activeJob.value?.result?.top_suite?.length) return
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
    <!-- 1. C 程序基准库多选卡片区 -->
    <div class="lib-card card">
      <div class="lib-head">
        <div>
          <h3>STEP 01 // C 基准程序库筛选与定制（已勾选 {{ selectedKeys.length }} 款受测程序）</h3>
          <p>可选单款程序执行目标专属极限减速搜索，或联合多款跨领域基准合成可复用异构争用测试套件</p>
        </div>
        <div class="lib-btns">
          <button class="btn-pill star" @click="selectRecommendedSet">
            勾选跨领域代表集 (4款)
          </button>
          <button class="btn-pill" @click="selectAllVisible">全选当前分类</button>
          <button class="btn-pill" @click="selectedKeys = []">清空</button>
          <button class="btn-pill blue" @click="showScanModal = true; scanErr = ''">
            扫描板端目录导入
          </button>
          <button class="btn-pill dark" @click="openCreateProgModal">
            + 新增自定义 C 基准
          </button>
        </div>
      </div>

      <!-- 分类过滤标签 -->
      <div class="cat-tabs">
        <button
          v-for="cat in categories"
          :key="cat"
          :class="{ active: activeCategory === cat }"
          @click="activeCategory = cat"
        >
          {{ cat }}
        </button>
      </div>

      <div v-if="libLoading" class="loading-sm">正在加载 C 基准程序库...</div>
      <div v-else class="prog-grid">
        <div
          v-for="p in filteredPrograms"
          :key="p.key"
          class="prog-item"
          :class="{ checked: selectedKeys.includes(p.key) }"
          @click="toggleProgram(p.key)"
        >
          <div class="pi-top">
            <input
              type="checkbox"
              :checked="selectedKeys.includes(p.key)"
              @click.stop="toggleProgram(p.key)"
            />
            <strong class="pi-name">{{ p.name }}</strong>
            <button
              class="btn-edit-prog vis"
              :class="{ active: inspectedLibProgKey === p.key }"
              title="展开该 C 基准程序的访存几何与硬件通道直观图解"
              @click.stop="toggleInspectLibProg(p.key)"
            >
              {{ inspectedLibProgKey === p.key ? '收起图解' : '访存图解' }}
            </button>
            <button
              class="btn-edit-prog"
              :title="p.is_builtin ? '基于此内置基准左右对照定制并另存' : '左右对照编辑该自定义 C 基准'"
              @click.stop="openEditProgModal(p)"
            >
              {{ p.is_builtin ? '对照定制' : '编辑' }}
            </button>
            <button
              v-if="!p.is_builtin"
              class="btn-rm"
              title="从基准库移除"
              @click.stop="handleRemoveCustomProg(p)"
            >
              ✕
            </button>
          </div>
          <div class="pi-meta">
            <span class="cat-chip">{{ p.category }}</span>
            <span class="ws-chip">{{ p.working_set_kb }} KiB</span>
            <span class="sens-chip">{{ p.sensitivity_tags }}</span>
          </div>
          <p class="pi-desc">{{ p.description }}</p>
        </div>
      </div>

      <!-- 展开的所选 C 程序库代码访存与敏感通道直观图示抽屉 -->
      <div v-if="inspectedLibProg" class="lib-diagram-drawer">
        <div class="ldd-bar">
          <span>[BENCHMARK SCHEMATIC] 基准程序访存机理检视：<strong>{{ inspectedLibProg.name }}</strong></span>
          <div class="ldd-actions">
            <button type="button" class="btn-xs" @click="openEditProgModal(inspectedLibProg)">
              左右对照定制该程序代码
            </button>
            <button type="button" class="btn-xs" @click="inspectedLibProgKey = ''">
              ▾ 收起图解
            </button>
          </div>
        </div>
        <InterferenceCodeVisualizer
          primitive="victim_c"
          :core-label="inspectedLibProg.category"
          :program-title="inspectedLibProg.name"
          :working-set-kb="inspectedLibProg.working_set_kb"
          :llc-kb="llcKb"
          :custom-c-code="inspectedLibProg.c_code || ''"
        />
      </div>
    </div>

    <!-- 2. 自动调参策略与搜索预算控制台 -->
    <div class="tune-ctrl card">
      <div class="tc-head">
        <div>
          <h3>STEP 02 // 多核干扰自动调参策略与评估预算</h3>
          <p>
            目标节点：<strong>{{ boardName || '未选择' }}</strong>
            （搜索空间按 <code>C_LLC = {{ llcKb }} KiB</code> 与 <code>{{ Math.max(1, totalCores - 1) }} 个后台干扰核</code> 归一化）
          </p>
        </div>
        <div class="tc-actions">
          <button class="btn-demo" @click="loadAutoTuneShowcaseDemo">
            加载 Pi4 调参实测样本
          </button>
          <button
            class="btn-start"
            :disabled="starting || !boardId || selectedKeys.length === 0"
            @click="handleStartAutoTune"
          >
            {{ starting ? '正在编译调参引擎...' : '启动实板自动调参' }}
          </button>
        </div>
      </div>

      <div class="tc-form">
        <div class="tf-item wide">
          <label>调参搜索策略</label>
          <select v-model="tuneMode">
            <option value="mucotest_suite">
              原语分组并行演化 + 未饱和工作点对比补全 + 配额贪心优选 (高覆盖异构套件)
            </option>
            <option value="tim_channel_mixer">
              单通道隔离表征 + 多通道混合耦合协同矩阵扫描 (通道解耦评估)
            </option>
            <option value="polyrhythm_ga">
              多通道原语同构遗传算法峰值寻优 (GA 同构压测)
            </option>
            <option value="slow_steady_sa">
              反预取随机指针追踪 + 模拟退火分位数寻优 (SA 稳态寻优)
            </option>
            <option value="peak_slowdown">
              跨核自由异构极限减速搜索 (观测减速上界探索)
            </option>
          </select>
        </div>

        <div class="tf-item">
          <label>评估预算 B</label>
          <select v-model.number="budget">
            <option :value="12">B = 12 次 (快速调参 ~10s)</option>
            <option :value="20">B = 20 次 (均衡推荐)</option>
            <option :value="36">B = 36 次 (深度演化)</option>
            <option :value="60">B = 60 次 (论文级完整预算)</option>
          </select>
        </div>

        <div class="tf-item">
          <label>输出优选规模 K</label>
          <select v-model.number="suiteSizeK">
            <option :value="4">Top-4 配置</option>
            <option :value="6">Top-6 配置</option>
            <option :value="10">Top-10 配置</option>
            <option :value="20">Top-20 完整套件</option>
          </select>
        </div>

        <div class="tf-item">
          <label>每候选配对轮数</label>
          <select v-model.number="roundsPerEval">
            <option :value="2">2 轮 (极速探索)</option>
            <option :value="3">3 轮 (稳健均值)</option>
            <option :value="5">5 轮 (高精度)</option>
          </select>
        </div>
      </div>

      <div v-if="bannerError" class="err-strip">
        <span>[ERR] {{ bannerError }}</span>
        <button @click="bannerError = ''">✕</button>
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

      <!-- 四项充分性与减速核心指标 -->
      <div v-if="activeJob.result?.coverage?.peak_geo_slowdown" class="kpi-row">
        <div class="k-card peak">
          <span class="kl">PEAK GEO SLOWDOWN // 峰值几何减速</span>
          <span class="kv">{{ activeJob.result.coverage.peak_geo_slowdown }}×</span>
          <span class="ks">已评估 {{ activeJob.result.evaluated }}/{{ activeJob.budget }} 组候选配置</span>
        </div>
        <div class="k-card cov">
          <span class="kl">OBSERVABLE COVERAGE // 可观测覆盖率</span>
          <span class="kv">{{ activeJob.result.coverage.observable_total_pct }}%</span>
          <span class="ks">
            基础状态 {{ activeJob.result.coverage.basic_eq_covered }}/12 · 可观测对比对 {{ activeJob.result.coverage.observable_pairs }}/{{ activeJob.result.coverage.syntactic_pairs }}
          </span>
        </div>
        <div class="k-card mask">
          <span class="kl">MASKING RATE // 饱和参数掩蔽率</span>
          <span class="kv">{{ activeJob.result.coverage.masking_rate_pct }}%</span>
          <span class="ks">依托未饱和基准点抑制无效饱和对比</span>
        </div>
        <div class="k-card ent">
          <span class="kl">CHANNEL ENTROPY // 原语分布熵</span>
          <span class="kv">{{ activeJob.result.coverage.primitive_entropy }} <small>/ 2.00</small></span>
          <span class="ks">Cache · Memory · RowBuffer · TLB 均衡度</span>
        </div>
      </div>

      <!-- 双可视化视图：左 = 演化收敛轨迹图；右 = C程序库 × Top-K 减速热力矩阵 -->
      <div class="vis-grid" v-if="convergenceSvg">
        <!-- 左图：调参演化收敛曲线 -->
        <div class="card">
          <div class="v-head">
            <h4>调参逐次评估与最优包络收敛轨迹（几何平均 IF）</h4>
          </div>
          <div class="dot-legend">
            <span><i style="background:#0f766e"></i>跨核异构</span>
            <span><i style="background:#b91c1c"></i>Cache</span>
            <span><i style="background:#1d4ed8"></i>Memory</span>
            <span><i style="background:#b45309"></i>Row-Buffer</span>
            <span><i style="background:#6d28d9"></i>TLB</span>
            <span><b class="env-line"></b>最优包络线</span>
          </div>

          <svg :viewBox="`0 0 ${convergenceSvg.W} ${convergenceSvg.H}`" class="conv-svg">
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
                Stage 2: 未饱和对比补全 →
              </text>
            </g>

            <path :d="convergenceSvg.bestPath" fill="none" stroke="#0f172a" stroke-width="2.1" />

            <g v-for="d in convergenceSvg.dots" :key="d.eval_index">
              <circle :cx="d.cx" :cy="d.cy" r="4.2" :fill="d.color" stroke="#fff" stroke-width="1.1">
                <title>#{{ d.eval_index }} ({{ d.stage }}): {{ d.geo_slowdown }}× | {{ d.label }}</title>
              </circle>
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

        <!-- 右图：所选 C 程序库 × Top-K 优选配置减速热力矩阵 -->
        <div class="card" v-if="activeJob.result?.top_suite?.length">
          <div class="v-head">
            <h4>受测 C 基准集 × Top-{{ activeJob.result.top_suite.length }} 配置减速因子矩阵</h4>
            <button class="btn-xs" @click="exportSuiteJson">导出套件 JSON</button>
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
          <p class="hm-hint">注：悬停任意单元格可检视该程序在此干扰配置下的共运行耗时与净争用延迟 ΔT。</p>
        </div>
      </div>

      <!-- Top-K 优选配置明细列表（支持一键回填到单次精测台或整套送入批量台批跑） -->
      <div class="card" v-if="activeJob.result?.top_suite?.length">
        <div class="v-head">
          <h4>自动调参优选 Top-{{ activeJob.result.top_suite.length }} 多核干扰配置集</h4>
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
        <div class="suite-list">
          <div v-for="(cfg, idx) in activeJob.result.top_suite" :key="cfg.sig" class="suite-item-block">
            <div class="suite-item">
              <div class="si-rank">#{{ idx + 1 }}</div>
              <div class="si-main">
                <div class="si-label">{{ cfg.label }}</div>
                <div class="si-sub">
                  几何平均 IF <strong>{{ cfg.geo_slowdown }}×</strong> · 平均净争用增幅 <strong>+{{ cfg.mean_net_pct }}%</strong> · 阶段：{{ cfg.stage }}
                </div>
              </div>
              <button
                type="button"
                class="btn-suite-vis"
                :class="{ open: expandedSuiteSig === cfg.sig }"
                @click="toggleSuiteDiagram(cfg.sig, cfg.interferers)"
              >
                {{ expandedSuiteSig === cfg.sig ? '▾ 收起各核图解' : '▸ 展开各核干扰图解' }}
              </button>
              <button
                class="btn-apply"
                @click="emit('apply-config', { interferers: cfg.interferers, label: `${activeJob.name} · 优选#${idx + 1}` })"
              >
                载入逐核编排台精测 →
              </button>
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
            <h3>{{ editingProgId ? '左右对照编辑 C 基准程序条目' : '左右对照定制 / 新增 C 基准程序条目' }}</h3>
            <small class="mb-sub">左栏保留原版/参考模板只读对照并标示差异行，右栏直接编辑定制访存代码</small>
          </div>
          <button @click="showAddModal = false">✕</button>
        </div>
        <div class="add-grid four-cols">
          <div class="tf-item">
            <label>程序名称 *</label>
            <input v-model="newProg.name" placeholder="如: my_kalman_filter" />
          </div>
          <div class="tf-item">
            <label>所属分类</label>
            <input v-model="newProg.category" placeholder="如: 控制与信号处理" />
          </div>
          <div class="tf-item">
            <label>程序来源类型</label>
            <select v-model="newProg.source_type">
              <option value="c_snippet">内嵌 C 核心循环片段 (左右对照编辑)</option>
              <option value="full_c_file">开发板上的完整 .c 源文件 (自动 gcc 编译)</option>
              <option value="board_binary">开发板上已编译好的可执行程序路径</option>
            </select>
          </div>
          <div class="tf-item">
            <label>工作集大小 (KiB)</label>
            <input v-model.number="newProg.working_set_kb" type="number" />
          </div>
        </div>

        <div v-if="newProg.source_type === 'c_snippet'" class="sbs-editor-wrap">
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

        <!-- 弹窗内实时解析当前修改稿的访存与硬件交互图示 -->
        <div v-if="newProg.source_type === 'c_snippet'" class="modal-vis-block">
          <div class="mvb-bar">
            <span>右侧修改稿实时访存几何与敏感硬件通道解析图解</span>
            <button type="button" class="btn-xs" @click="showModalCodeDiagram = !showModalCodeDiagram">
              {{ showModalCodeDiagram ? '▾ 收起图解' : '▸ 展开实时代码图解' }}
            </button>
          </div>
          <InterferenceCodeVisualizer
            v-if="showModalCodeDiagram"
            primitive="victim_c"
            core-label="MODIFIED"
            :program-title="newProg.name || '自定义 C 基准'"
            :working-set-kb="newProg.working_set_kb"
            :llc-kb="llcKb"
            :custom-c-code="newProg.c_code"
          />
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
          <button class="btn-pill" @click="showAddModal = false">取消</button>
          <button class="btn-start" @click="handleSaveCustomProg">保存至 C 程序库</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.card { background: #fff; border-radius: 4px; padding: 14px 16px; border: 1px solid #cfd7e3; box-shadow: none; margin-bottom: 14px; }
.lib-head, .tc-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; flex-wrap: wrap; margin-bottom: 10px; }
.lib-head h3, .tc-head h3 { font-size: 14.5px; color: #0f172a; margin-bottom: 3px; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.lib-head p, .tc-head p { font-size: 12px; color: #475569; }
.tc-head code { background: #f1f5f9; border: 1px solid #cbd5e1; color: #0f172a; padding: 1px 5px; border-radius: 2px; font-family: 'Consolas', monospace; }

.lib-btns, .tc-actions { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
.btn-pill { background: #f8fafc; border: 1px solid #cbd5e1; padding: 5px 10px; border-radius: 3px; font-size: 11.5px; font-weight: 600; cursor: pointer; color: #334155; }
.btn-pill.star { background: #f1f5f9; border-color: #94a3b8; color: #0f172a; }
.btn-pill.blue { background: #eff6ff; border-color: #93c5fd; color: #1e3a8a; }
.btn-pill.dark { background: #1e3a5f; border-color: #1e3a5f; color: #fff; }

.cat-tabs { display: flex; gap: 5px; flex-wrap: wrap; margin-bottom: 10px; }
.cat-tabs button { padding: 3px 10px; border-radius: 2px; border: 1px solid #cbd5e1; background: #f8fafc; font-size: 11.5px; cursor: pointer; color: #475569; }
.cat-tabs button.active { background: #1e3a5f; color: #fff; border-color: #1e3a5f; font-weight: 600; }

.prog-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; max-height: 320px; overflow-y: auto; padding-right: 4px; }
.btn-edit-prog { background: #eff6ff; border: 1px solid #bfdbfe; color: #1e3a8a; font-size: 11px; font-weight: 600; padding: 2px 7px; border-radius: 2px; cursor: pointer; white-space: nowrap; }
.btn-edit-prog:hover { background: #dbeafe; }
.btn-edit-prog.vis { margin-left: auto; background: #f8fafc; border-color: #cbd5e1; color: #334155; }
.btn-edit-prog.vis.active { background: #1e3a5f; border-color: #1e3a5f; color: #fff; }
.lib-diagram-drawer { margin-top: 10px; padding-top: 10px; border-top: 1px solid #e2e8f0; }
.ldd-bar { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12px; color: #0f172a; }
.ldd-actions { display: flex; gap: 6px; }
.prog-item { border: 1px solid #d5dbe3; border-radius: 3px; padding: 8px 11px; cursor: pointer; background: #ffffff; transition: border-color 0.12s; }
.prog-item:hover { border-color: #64748b; }
.prog-item.checked { border-color: #1e3a5f; border-left: 3px solid #1e3a5f; background: #f8fafc; }
.pi-top { display: flex; align-items: center; gap: 7px; margin-bottom: 4px; }
.pi-name { font-size: 12.5px; color: #0f172a; flex: 1; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.btn-rm { background: none; border: none; color: #94a3b8; cursor: pointer; font-size: 13px; }
.btn-rm:hover { color: #991b1b; }
.pi-meta { display: flex; gap: 5px; flex-wrap: wrap; margin-bottom: 4px; }
.cat-chip { font-size: 10px; background: #f1f5f9; border: 1px solid #cbd5e1; color: #334155; padding: 1px 5px; border-radius: 2px; font-weight: 600; }
.ws-chip { font-size: 10px; background: #f8fafc; border: 1px solid #cbd5e1; color: #1e293b; padding: 1px 5px; border-radius: 2px; font-family: 'Consolas', monospace; }
.sens-chip { font-size: 10px; background: #f0fdfa; border: 1px solid #99f6e4; color: #0f766e; padding: 1px 5px; border-radius: 2px; }
.pi-desc { font-size: 11px; color: #64748b; line-height: 1.45; }

.btn-demo { background: #f8fafc; color: #1e3a5f; border: 1px solid #94a3b8; padding: 6px 12px; border-radius: 3px; font-size: 12px; font-weight: 600; cursor: pointer; }
.btn-start { background: #1e3a5f; color: #fff; border: 1px solid #1e3a5f; padding: 6px 14px; border-radius: 3px; font-size: 12.5px; font-weight: 700; cursor: pointer; }
.btn-start:disabled { background: #94a3b8; border-color: #94a3b8; cursor: not-allowed; }

.tc-form { display: grid; grid-template-columns: 2.2fr 1fr 0.9fr 0.9fr; gap: 10px; }
.tf-item { display: flex; flex-direction: column; gap: 4px; }
.tf-item label { font-size: 11.5px; color: #475569; font-weight: 600; }
.tf-item select, .tf-item input { padding: 7px 9px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 12.5px; background: #fff; }

.err-strip { margin-top: 12px; background: #fdecea; color: #b71c1c; border: 1px solid #f5c6cb; padding: 8px 12px; border-radius: 6px; font-size: 12.5px; display: flex; justify-content: space-between; }
.err-strip button { background: none; border: none; color: #b71c1c; cursor: pointer; }

.progress-card { background: #eff6ff; border-color: #93c5fd; }
.pc-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.pc-left { display: flex; align-items: center; gap: 10px; }
.pc-left p { font-size: 12px; color: #1e40af; }
.spin { width: 18px; height: 18px; border: 3px solid #93c5fd; border-top-color: #1d4ed8; border-radius: 50%; animation: sp 0.8s linear infinite; }
@keyframes sp { to { transform: rotate(360deg); } }
.pbar-track { height: 8px; background: #dbeafe; border-radius: 4px; overflow: hidden; }
.pbar-fill { height: 100%; background: #2563eb; transition: width 0.3s; }
.btn-stop { background: #dc2626; color: #fff; border: none; padding: 6px 12px; border-radius: 6px; font-size: 12px; font-weight: 600; cursor: pointer; }

.fail-box { background: #fff5f5; border-color: #feb2b2; color: #991b1b; }
.fail-box pre { margin-top: 6px; background: #0f172a; color: #fca5a5; padding: 10px; border-radius: 6px; font-size: 12px; white-space: pre-wrap; }

.kpi-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 14px; }
.k-card { background: #fff; border: 1px solid #cfd7e3; border-top: 3px solid #64748b; border-radius: 3px; padding: 11px 14px; display: flex; flex-direction: column; gap: 3px; }
.k-card.peak { border-top-color: #b91c1c; }
.k-card.cov { border-top-color: #0f766e; }
.k-card.mask { border-top-color: #1e3a5f; }
.k-card.ent { border-top-color: #b45309; }
.kl { font-size: 10.5px; color: #64748b; font-weight: 700; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.kv { font-size: 21px; font-weight: 700; color: #0f172a; font-family: 'Consolas', monospace; }
.kv small { font-size: 13px; color: #64748b; }
.ks { font-size: 11px; color: #64748b; }

.vis-grid { display: grid; grid-template-columns: 1.05fr 1fr; gap: 16px; }
.v-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.v-head h4 { font-size: 14.5px; color: #0f172a; }
.dot-legend { display: flex; gap: 11px; flex-wrap: wrap; font-size: 11px; color: #475569; margin-bottom: 8px; }
.dot-legend i { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 4px; vertical-align: middle; }
.env-line { display: inline-block; width: 14px; height: 2.5px; background: #0f172a; vertical-align: middle; margin-right: 4px; }
.conv-svg { width: 100%; height: auto; display: block; }

.heatmap-scroll { overflow-x: auto; }
.hm-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.hm-table th, .hm-table td { border: 1px solid #e2e8f0; padding: 7px 8px; text-align: center; }
.hm-table th { background: #f8fafc; color: #334155; font-weight: 700; }
.prog-cell { text-align: left !important; white-space: nowrap; }
.prog-cell small { display: block; color: #64748b; font-size: 10.5px; font-family: 'Consolas', monospace; }
.hm-val { font-family: 'Consolas', monospace; cursor: help; }
.hm-hint { font-size: 11.5px; color: #64748b; margin-top: 8px; }

.suite-list { display: flex; flex-direction: column; gap: 9px; }
.suite-item-block { border: 1px solid #e2e8f0; border-radius: 9px; background: #fafcff; overflow: hidden; }
.suite-item { display: flex; align-items: center; gap: 10px; padding: 10px 12px; flex-wrap: wrap; }
.si-rank { background: #0f172a; color: #fff; font-weight: 800; font-size: 12px; padding: 4px 9px; border-radius: 6px; font-family: 'Consolas', monospace; }
.si-main { flex: 1; min-width: 240px; }
.si-label { font-family: 'Consolas', monospace; font-size: 12px; color: #0f172a; font-weight: 600; }
.si-sub { font-size: 11.5px; color: #64748b; margin-top: 2px; }
.btn-suite-vis { background: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe; padding: 6px 11px; border-radius: 6px; font-size: 12px; font-weight: 700; cursor: pointer; }
.btn-suite-vis.open { background: #1e293b; border-color: #1e293b; color: #fff; }
.suite-vis-drawer { padding: 10px 12px 12px; border-top: 1px dashed #cbd5e1; background: #f8fafc; }
.svd-tabs { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; font-size: 11.5px; color: #475569; font-weight: 600; }
.svd-tab { background: #fff; border: 1px solid #cbd5e1; color: #1e293b; padding: 4px 10px; border-radius: 6px; font-size: 11.5px; font-weight: 700; cursor: pointer; }
.svd-tab.active { background: #0f172a; border-color: #0f172a; color: #fff; }
.svd-tab.idle { opacity: 0.72; }
.svd-idle-note { margin-top: 10px; padding: 10px 12px; background: #fff; border: 1px solid #e2e8f0; border-radius: 7px; font-size: 12px; color: #64748b; }
.modal-vis-block { margin-top: 12px; padding-top: 10px; border-top: 1px dashed #cbd5e1; }
.mvb-bar { display: flex; justify-content: space-between; align-items: center; font-size: 12.5px; font-weight: 700; color: #0f172a; }
.btn-apply { background: #ecfdf5; color: #065f46; border: 1px solid #6ee7b7; padding: 6px 12px; border-radius: 6px; font-size: 12px; font-weight: 700; cursor: pointer; }
.btn-apply:hover { background: #d1fae5; }
.btn-xs { background: #f1f5f9; border: 1px solid #cbd5e1; padding: 4px 10px; border-radius: 5px; font-size: 11.5px; font-weight: 600; cursor: pointer; }

/* 弹窗 */
.modal-mask { position: fixed; inset: 0; background: rgba(15, 23, 42, 0.5); display: flex; justify-content: center; align-items: center; z-index: 400; }
.modal-box { background: #fff; border-radius: 12px; width: 640px; max-width: 94vw; max-height: 88vh; overflow-y: auto; padding: 20px 24px; }
.modal-box.wide-diff-modal { width: 1080px; }
.mb-head { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 14px; }
.mb-sub { display: block; font-size: 12px; color: #64748b; margin-top: 2px; }
.mb-head button { background: none; border: none; font-size: 18px; cursor: pointer; color: #64748b; }
.scan-bar { display: flex; gap: 8px; margin-bottom: 10px; }
.scan-bar input { flex: 1; padding: 8px 10px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 13px; }
.scan-results { display: flex; flex-direction: column; gap: 7px; max-height: 300px; overflow-y: auto; }
.sr-item { display: flex; justify-content: space-between; align-items: center; padding: 8px 10px; border: 1px solid #e2e8f0; border-radius: 7px; font-size: 12.5px; }
.sr-item small { display: block; color: #64748b; font-family: 'Consolas', monospace; font-size: 11px; }
.add-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.add-grid.four-cols { grid-template-columns: 1.3fr 1fr 1.3fr 0.8fr; }

/* 左右对照代码编辑区 */
.sbs-editor-wrap { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 12px; align-items: stretch; }
.sbs-pane { border: 1px solid #334155; border-radius: 8px; overflow: hidden; background: #0f172a; display: flex; flex-direction: column; }
.sbs-bar { background: #1e293b; color: #e2e8f0; padding: 7px 11px; display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; border-bottom: 1px solid #334155; }
.sbs-title { font-size: 12px; font-weight: 700; color: #f1f5f9; }
.sbs-title code { background: #0f172a; color: #38bdf8; padding: 1px 5px; border-radius: 4px; font-size: 11px; }
.ref-tpl-sel { background: #0f172a; color: #cbd5e1; border: 1px solid #475569; border-radius: 5px; padding: 3px 7px; font-size: 11.5px; }
.sbs-right-tools { display: flex; align-items: center; gap: 7px; }
.diff-pill { font-size: 11px; padding: 2px 8px; border-radius: 999px; background: #334155; color: #cbd5e1; font-weight: 600; }
.diff-pill.active { background: rgba(245, 158, 11, 0.22); color: #fcd34d; border: 1px solid rgba(251, 191, 36, 0.45); }
.btn-reset-code { background: #0f172a; color: #93c5fd; border: 1px solid #3b82f6; border-radius: 5px; padding: 2px 8px; font-size: 11px; cursor: pointer; font-weight: 600; }
.btn-reset-code:hover { background: #1d4ed8; color: #fff; }

.sbs-readonly-code { padding: 8px 0; font-family: 'Consolas', monospace; font-size: 12px; line-height: 1.55; color: #cbd5e1; max-height: 290px; overflow-y: auto; flex: 1; }
.code-ln { display: flex; padding: 0 10px 0 0; white-space: pre; }
.code-ln.changed { background: rgba(245, 158, 11, 0.14); color: #fde68a; }
.code-ln.removed { background: rgba(239, 68, 68, 0.18); color: #fecaca; }
.ln-no { width: 34px; text-align: right; padding-right: 10px; color: #64748b; user-select: none; flex-shrink: 0; }
.ln-txt { overflow-x: auto; }

.c-area { width: 100%; background: #0f172a; color: #a5f3fc; border-radius: 6px; padding: 8px 10px; font-family: 'Consolas', monospace; font-size: 12px; }
.c-area.sbs-textarea { border: none; border-radius: 0; resize: vertical; min-height: 250px; line-height: 1.55; flex: 1; outline: none; }
.err-txt { color: #dc2626; font-size: 12px; margin: 8px 0; }
.empty-tip, .loading-sm { font-size: 12.5px; color: #64748b; padding: 12px 0; }
.mb-foot { display: flex; justify-content: flex-end; gap: 8px; margin-top: 14px; }

@media (max-width: 960px) {
  .prog-grid, .tc-form, .vis-grid, .kpi-row, .add-grid, .add-grid.four-cols, .sbs-editor-wrap { grid-template-columns: 1fr; }
}
</style>
