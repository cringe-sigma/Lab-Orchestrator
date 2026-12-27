<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted, defineAsyncComponent } from 'vue'
import { useRoute, useRouter } from 'vue-router'
const AutoTunePanel = defineAsyncComponent(() => import('../components/AutoTunePanel.vue'))
const BatchRunnerPanel = defineAsyncComponent(() => import('../components/BatchRunnerPanel.vue'))
const MultiBoardScenarioPanel = defineAsyncComponent(() => import('../components/MultiBoardScenarioPanel.vue'))
const DataWorkbookPanel = defineAsyncComponent(() => import('../components/DataWorkbookPanel.vue'))
const MultiChartGallery = defineAsyncComponent(() => import('../components/MultiChartGallery.vue'))
const PaperAnalyticsPanel = defineAsyncComponent(() => import('../components/PaperAnalyticsPanel.vue'))
import PmuResourceDiagram from '../components/PmuResourceDiagram.vue'
import PmuCounterChartsPanel from '../components/PmuCounterChartsPanel.vue'
const InterferenceCodeVisualizer = defineAsyncComponent(() => import('../components/InterferenceCodeVisualizer.vue'))
import HighlightedCodePane from '../components/HighlightedCodePane.vue'
import CodeParamTagsBar from '../components/CodeParamTagsBar.vue'
const GccOptInspector = defineAsyncComponent(() => import('../components/GccOptInspector.vue'))
const LinuxCliConsole = defineAsyncComponent(() => import('../components/LinuxCliConsole.vue'))
const ParamImpactExplorer = defineAsyncComponent(() => import('../components/ParamImpactExplorer.vue'))
const SchemeLibraryDrawer = defineAsyncComponent(() => import('../components/SchemeLibraryDrawer.vue'))
import CenteredVisualHub, { type HubNodeKey } from '../components/CenteredVisualHub.vue'
import { getPrimitiveParamSpec, type PrimitiveParamSpec } from '../utils/primitiveRanges'
import { synthesizePrimitiveCCode } from '../utils/cCfgAnalyzer'
import { buildDefaultTagValues, parseCodeParamTags } from '../utils/codeParamTags'
import {
  appendSingleValueToCustomText,
  extractMeasuredInterferenceAnchors,
  generateRangeValues,
  loadPrimCustomSpace,
  parseCustomDiscreteValues,
  savePrimCustomSpace,
  type MeasuredParamAnchor,
  type PrimCustomSpaceStore,
  type SavedSynthSnapshot,
  type SynthParamFieldKey,
} from '../utils/customParamSpace'
import {
  SHARED_RESOURCE_OPTIONS,
  filterAndSortPrograms,
  formatCompatHoverTip,
  matchesCompatPreset,
  resolveProgramMeta,
  sharedResourceTone,
  type CompatFilterPreset,
} from '../utils/programLibraryFilter'
import {
  boardApi,
  contentionApi,
  type BoardData,
  type BoardMemoryTopology,
  type LanDeviceCandidate,
  type LocalSerialCandidate,
  type CoreInterfererSpec,
  type VictimWorkloadSpec,
  type ContentionRunData,
  type ContentionPreset,
  type PmuResourceTopology,
  type BatchQueuedConfig,
  type DataLedgerRow,
  type ContentionSchemeItem,
  type CProgramLibraryItem,
} from '../api/client'

const route = useRoute()
const router = useRouter()
type StudioTabKey = 'manual' | 'batch' | 'autotune' | 'multiboard' | 'analytics' | 'workbook' | 'cli'
function resolveTabFromQuery(q: unknown): StudioTabKey {
  if (q === 'batch') return 'batch'
  if (q === 'autotune') return 'autotune'
  if (q === 'multiboard') return 'multiboard'
  if (q === 'analytics') return 'analytics'
  if (q === 'workbook') return 'workbook'
  if (q === 'cli') return 'cli'
  return 'manual'
}
const studioTab = ref<StudioTabKey>(
  resolveTabFromQuery(route.query.tab),
)
const hubNode = ref<HubNodeKey>('rig')
const activeVisualSchemeKey = ref<string | null>(null)
const toastJumpLinks = ref<Array<{ label: string; node: HubNodeKey }>>([])
interface GuideStepItem {
  num: number
  key: string
  title: string
  liveMeta: string
  state: string
  brief: string
  actions: Array<{ id: string; label: string; primary?: boolean }>
}

function applyRouteStageQuery(qStep: unknown, qView: unknown, qInspect: unknown) {
  if (typeof qView === 'string' && qView) {
    if (qView === 'code_cfg') {
      if (qInspect === 'gcc_opt') {
        openCodeStageForCore('gcc_opt', false)
      } else if (qInspect === 'atlas' || qInspect === 'synth') {
        openCodeStageForCore('atlas', false)
      } else {
        stageView.value = 'code_cfg'
      }
    } else {
      stageView.value = qView as StageViewKey
    }
    return
  }
  if (qStep !== undefined) {
    const sNum = Math.min(7, Math.max(1, Number(qStep) || 1))
    manualStep.value = sNum
    if (sNum === 4) {
      hubNode.value = 'victim'
      stageView.value = 'env_proto'
    } else if (sNum === 3 || sNum === 5 || sNum === 6) {
      hubNode.value = 'cores'
      stageView.value = 'env_proto'
    } else if (sNum === 1) {
      hubNode.value = 'schemes'
      stageView.value = 'env_proto'
    } else if (sNum === 7) {
      stageView.value = 'timing'
    } else {
      hubNode.value = 'rig'
      stageView.value = 'env_proto'
    }
    return
  }
  // 无额外查询参数直达 /contention：默认进入无强制步骤的中心实验台
  manualStep.value = 1
  hubNode.value = 'rig'
  stageView.value = 'env_proto'
}

watch(
  () => [route.query.tab, route.query.step, route.query.view, route.query.inspect] as const,
  ([qTab, qStep, qView, qInspect]) => {
    const next = resolveTabFromQuery(qTab)
    if (studioTab.value !== next) studioTab.value = next
    if (next === 'manual') {
      applyRouteStageQuery(qStep, qView, qInspect)
    }
  },
)

function switchStageView(nextView: StageViewKey, extraQuery?: Record<string, string>) {
  stageView.value = nextView
  if (studioTab.value === 'manual') {
    const q: Record<string, string> = {}
    if (nextView === 'env_proto') {
      if (hubNode.value === 'victim') q.step = '4'
      else if (hubNode.value === 'cores') q.step = '5'
      else if (hubNode.value === 'schemes') q.step = '1'
    } else {
      q.view = nextView
      if (extraQuery) Object.assign(q, extraQuery)
    }
    router.replace({ path: '/contention', query: q })
  }
}
watch(studioTab, (tab) => {
  const curQ = resolveTabFromQuery(route.query.tab)
  if (tab !== curQ) {
    router.replace({
      path: '/contention',
      query: tab === 'manual' ? {} : tab === 'analytics' && route.query.layer ? { tab, layer: String(route.query.layer) } : { tab },
    })
  }
})
const batchQueue = ref<BatchQueuedConfig[]>([])
const selectedAutoTuneMode = ref<string>('mucotest_suite')
const manualChartMode = ref<'split' | 'standard' | 'gallery'>('split')
const singleRoundSubChart = ref<'trace' | 'ecdf' | 'box'>('trace')
const splitInspectorTab = ref<'etp' | 'ecdf_overlay' | 'ccdf_overlay' | 'dumbbell_overlay' | 'trace_overlay' | 'decomp'>('etp')
const splitEtpMode = ref<'hist' | 'kde' | 'cdf'>('hist')
const splitZoomKey = ref<'full' | 'solo' | 'corun'>('full')
const splitDecompNorm = ref<boolean>(false)
const studioFullscreenChart = ref<boolean>(false)
const overlayRunIds = ref<number[]>([])
const etpHoverMs = ref<number | null>(null)
const cursorAMs = ref<number | null>(null)
const cursorBMs = ref<number | null>(null)
const OVERLAY_PALETTE = ['#2f5568', '#b8624b', '#386b5e', '#675c87', '#87653e', '#4b768c', '#526071']
const collectPmu = ref(false)
const appliedTuneToast = ref('')

const boards = ref<BoardData[]>([])
const selectedBoardId = ref<number>(0)
const runName = ref('二维滑窗(C0) · 独立基线')
const runNameManuallyEdited = ref(false)
const schemeNameLock = ref<{ name: string; sig: string } | null>(null)
const rounds = ref<number>(6)

// 目录与自适应预设（提供前端内置兜底，保证即使后端重启瞬间或离线时各下拉框与各核卡片也绝不为空）
const FALLBACK_PRIMITIVES = [
  { key: 'cache', label: '共享缓存写入干扰', color: '#b91c1c', target_hw: '共享末级缓存 (LLC)', desc: '按缓存行步长持续写入工作集，替换共享末级缓存' },
  { key: 'memory', label: '主存连续带宽干扰', color: '#1d4ed8', target_hw: '片上内存总线与内存控制器', desc: '以 ≥2×C_LLC 大工作集顺序连续读写占满内存控制器队列' },
  { key: 'row_buffer', label: 'DRAM 跨行访问冲突', color: '#b45309', target_hw: 'DRAM 存储体与行缓冲', desc: '跨越 DRAM 行边界交替读写同一存储体不同行' },
  { key: 'tlb', label: 'TLB 跨页表访问', color: '#6d28d9', target_hw: 'MMU / TLB 页表缓存', desc: '以 4KiB 页面步长跨越数百个内存页触发页表遍历' },
  { key: 'ss_ptr_chase', label: '随机链表指针访存', color: '#92400e', target_hw: '共享缓存缺失队列', desc: '构造随机单环链表依序解引用抑制硬件预取器' },
  { key: 'bus_coherency', label: '多核原子锁总线争用', color: '#0369a1', target_hw: '多核缓存一致性互连总线', desc: '多核对共享缓存行并发执行原子读改写' },
  { key: 'tim_duty_mixer', label: '占空比可调混合访存', color: '#0f766e', target_hw: '共享缓存与内存带宽', desc: '通过占空比 (10%~100%) 调节共享内存带宽占用比例' },
  { key: 'asm_micro', label: '缓存行强制刷回 (ARM64)', color: '#be185d', target_hw: '缓存刷新与内存屏障队列', desc: '通过 ARM64 缓存清理失效与内存屏障指令强制刷回' },
  { key: 'custom_c', label: '自定义 C 干扰程序', color: '#334155', target_hw: '自定义访存与汇编循环', desc: '直接为该后台核心编写 C11 或内联汇编循环体' },
]

const FALLBACK_VICTIMS = [
  { key: 'sliding_window_2d', label: '二维滑窗图像规约 (共享缓存敏感)', default_kb: 1024, default_iters: 4, channels: ['共享末级缓存容量', '脏缓存行写回'] },
  { key: 'pointer_chase_lat', label: '随机链表指针访存 (行缓冲与延迟敏感)', default_kb: 2048, default_iters: 12, channels: ['DRAM 行缓冲', '缓存缺失延迟'] },
  { key: 'stream_triad', label: '连续数组流式读写 (主存带宽敏感)', default_kb: 4096, default_iters: 16, channels: ['片上内存总线带宽', 'DRAM 读写队列'] },
  { key: 'page_table_walk', label: '跨页稀疏内存访问 (TLB页表敏感)', default_kb: 4096, default_iters: 45, channels: ['TLB 页表缓存', '硬件页表遍历'] },
  { key: 'custom_c', label: '自定义被测 C 程序', default_kb: 1024, default_iters: 15, channels: ['用户自定义访存循环'] },
  { key: 'shell_cmd', label: '板端可执行程序', default_kb: 1024, default_iters: 1, channels: ['外部应用程序端到端耗时'] },
]

const primitives = ref<Array<{ key: string; label: string; color: string; target_hw: string; desc: string }>>([...FALLBACK_PRIMITIVES])
const victimTemplates = ref<Array<{ key: string; label: string; default_kb: number; default_iters: number; channels: string[] }>>([...FALLBACK_VICTIMS])
const presets = ref<ContentionPreset[]>([])
const cLibraryPrograms = ref<CProgramLibraryItem[]>([])
const quickLibImportKey = ref<string>('')
const importedVictimTitle = ref<string>('')

// 被测计时核配置（支持任意物理核 core_id = 0..N-1，支持真实程序或合成原语探针）
const frameworkProfile = ref<'mucotest' | 'tim' | 'polyrhythm' | 'slow_steady' | 'real_corun'>('mucotest')

const victim = ref<VictimWorkloadSpec>({
  core_id: 0,
  source_mode: 'real',
  kind: 'sliding_window_2d',
  prog_key: '',
  prog_label: '',
  working_set_kb: 1024,
  iterations: 4,
  stride_bytes: 64,
  access_mode: 'write',
  duty_pct: 100,
  compile_flags: '-O2',
  custom_c_code: `#define WIN_STEP 64 // @param enum(32,64,128,256) default=64 unit="B" label="滑动步长" desc="控制缓存行空间局部性访问步幅"
#define NEIGHBOR_OFF 32 // @param [8..128] step=8 unit="B" label="邻域复用偏移" desc="窗口内二次读取偏移"
/* vbuf: 已对齐内存指针, vlen: 字节长度, checksum: 防止编译器死代码消除 */
for (size_t i = 0; i + 128 < vlen; i += WIN_STEP) {
    vbuf[i] = (uint8_t)(vbuf[i] + vbuf[i + NEIGHBOR_OFF] + 1);
    checksum += vbuf[i];
}`,
  shell_command: '',
  tag_params: { WIN_STEP: 64, NEIGHBOR_OFF: 32 },
})

// Core 1..N-1 后台干扰核配置
const interferers = ref<CoreInterfererSpec[]>([])

// 完整 C11 源码 / ARM64 汇编左右对照预览与内嵌 Linux CLI 抽屉开关
const showCodeDrawer = ref(false)
const codeDrawerMode = ref<'c_asm' | 'c_diff'>('c_asm')
const showInlineCli = ref(false)
const generatedBaselineCode = ref('')
const previewCode = ref('')
const asmPreviewCode = ref('')
const asmArchLabel = ref('ARMv8-A AArch64 (Cortex-A72 -O2)')
const asmLiveOnBoard = ref(false)
const useCustomFullSource = ref(false)
const loadingCode = ref(false)
const loadingAsm = ref(false)

// 各干扰核与被测核的可展开代码机理直观图示开关 (默认收起保持首屏四核总览紧凑，按需一键展开)
// 右侧主观测舞台无框标签页 ('env_proto' | 'timing' | 'code_cfg' | 'topology' | 'charts' | 'cli')
type StageViewKey = 'env_proto' | 'timing' | 'code_cfg' | 'topology' | 'charts' | 'cli'
const stageView = ref<StageViewKey>('env_proto')
const envProtoFocus = ref<'env' | 'launch'>('env')
const probingBoardTelemetry = ref(false)

// 非强制目录步骤引导状态（支持任意步骤随时自由点击跳转、也可一键收起操作条）
const manualStep = ref<number>(1)
const subTabStep = ref<Record<string, number>>({
  autotune: 1,
  batch: 1,
  multiboard: 1,
})
const guideDetailExpanded = ref<boolean>(
  typeof localStorage !== 'undefined' ? localStorage.getItem('lo_step_guide_open') === '1' : false,
)

function toggleGuideDetail() {
  guideDetailExpanded.value = !guideDetailExpanded.value
  try {
    localStorage.setItem('lo_step_guide_open', guideDetailExpanded.value ? '1' : '0')
  } catch {}
}
const inspectedCoreId = ref<number | 'gcc_opt' | 'full_asm' | 'full_c' | 'atlas'>(0)

// ==================== 无核化『程序与干扰原语库（代码与控制流图）』独立状态 ====================
type CodeLibrarySection = 'real_lib' | 'synth_lib' | 'gcc_cfg'
const codeLibSection = ref<CodeLibrarySection>('real_lib')
const codeLibSearch = ref<string>('')
const codeLibSelectedKey = ref<string>('builtin:disparity_sad')
const codeLibTagValues = ref<Record<string, number | string>>({})
const codeLibShowRawSource = ref<boolean>(false)

const synthPreviewWsKb = ref<number>(1024)
const synthPreviewStrideB = ref<number>(64)
const synthPreviewMode = ref<string>('write')
const synthPreviewDuty = ref<number>(100)
const synthPreviewIters = ref<number>(4)

// 动态参数空间（自定义范围 + 自定义离散取值 + 自定义快照 + 实板测量最坏干扰极值提取）
const primCustomSpace = ref<PrimCustomSpaceStore>(loadPrimCustomSpace(1024))
const showSynthCustomDrawer = ref<boolean>(false)
const synthSnapshotNameDraft = ref<string>('')
const measuredLedgerRows = ref<DataLedgerRow[]>([])
const loadingMeasuredAnchors = ref<boolean>(false)
const selectedMeasuredAnchorUid = ref<string>('')

watch(
  primCustomSpace,
  (val) => {
    savePrimCustomSpace(val)
  },
  { deep: true },
)

async function refreshMeasuredParamAnchors() {
  loadingMeasuredAnchors.value = true
  try {
    // 跨开发板拉取全平台实板测量记录，确保切换到新板卡 (如 pi5) 时已有历史实测数据依然可在图示库中查看与挑选
    const res = await contentionApi.getDataLedger(undefined, false)
    if (res.data.rows && res.data.rows.length > 0) {
      measuredLedgerRows.value = res.data.rows
    } else {
      const refRes = await contentionApi.getDataLedger(undefined, true)
      measuredLedgerRows.value = refRes.data.rows || []
    }
  } catch {
    // 保持已有内存 runs / savedSchemes 兜底可用
  } finally {
    loadingMeasuredAnchors.value = false
  }
}

const activeSynthPrimKey = computed(() =>
  atlasPrimitiveKey.value === 'custom_c' ? 'cache' : atlasPrimitiveKey.value,
)

const synthPreviewSpec = computed(() =>
  getPrimitiveParamSpec(activeSynthPrimKey.value, boardLlcKb.value || 1024, {
    workingSetKb: synthPreviewWsKb.value,
    strideBytes: synthPreviewStrideB.value,
    accessMode: synthPreviewMode.value,
    dutyPct: synthPreviewDuty.value,
    iterations: synthPreviewIters.value,
  }),
)

const allMeasuredAnchors = computed<MeasuredParamAnchor[]>(() =>
  extractMeasuredInterferenceAnchors({
    ledgerRows: measuredLedgerRows.value,
    runs: runs.value,
    savedSchemes: savedSchemesList.value,
    includeRefBaselines: primCustomSpace.value.includeRefBaselines,
  }),
)

const primMeasuredAnchors = computed<MeasuredParamAnchor[]>(() =>
  allMeasuredAnchors.value.filter((a) => a.primitive === activeSynthPrimKey.value),
)

const globalWorstMeasuredAnchors = computed<MeasuredParamAnchor[]>(() =>
  allMeasuredAnchors.value.filter((a) => a.sourceKind !== 'SCHEME').slice(0, 8),
)

const primWorstAnchor = computed<MeasuredParamAnchor | null>(() => {
  const live = primMeasuredAnchors.value.filter((a) => a.isLiveMeasured)
  return live[0] || primMeasuredAnchors.value.find((a) => a.sourceKind !== 'SCHEME') || null
})

const primHighJitterAnchor = computed<MeasuredParamAnchor | null>(() => {
  const cands = primMeasuredAnchors.value.filter(
    (a) => a.sourceKind !== 'SCHEME' && a.uid !== primWorstAnchor.value?.uid && a.cvPct > 0,
  )
  if (!cands.length) return null
  return [...cands].sort((a, b) => b.cvPct - a.cvPct)[0]
})

const primMildBaselineAnchor = computed<MeasuredParamAnchor | null>(() => {
  const cands = primMeasuredAnchors.value.filter(
    (a) => a.sourceKind !== 'SCHEME' && a.uid !== primWorstAnchor.value?.uid,
  )
  if (!cands.length) return null
  return [...cands].sort((a, b) => a.wcetSlowdown - b.wcetSlowdown)[0]
})

const activeCustomRuleCount = computed(() => {
  const ax = primCustomSpace.value.axes
  let cnt = 0
  for (const k of ['ws', 'stride', 'duty', 'iters'] as SynthParamFieldKey[]) {
    if (ax[k].rangeEnabled || ax[k].customValuesText.trim()) cnt++
  }
  return cnt + primCustomSpace.value.snapshots.length
})

function getAxisCustomDiscrete(field: SynthParamFieldKey): number[] {
  const hardMax = field === 'duty' ? 100 : field === 'iters' ? 500 : 65536
  const hardMin = field === 'ws' ? 4 : 1
  return parseCustomDiscreteValues(primCustomSpace.value.axes[field].customValuesText, hardMin, hardMax)
}

function getAxisCustomRangeSeq(field: SynthParamFieldKey): number[] {
  const cfg = primCustomSpace.value.axes[field]
  if (!cfg.rangeEnabled) return []
  const hardMax = field === 'duty' ? 100 : field === 'iters' ? 500 : 65536
  const hardMin = field === 'ws' ? 4 : 1
  return generateRangeValues(cfg, hardMin, hardMax)
}

function pinCurrentSynthValueToCustom(field: SynthParamFieldKey) {
  const valMap: Record<SynthParamFieldKey, number> = {
    ws: synthPreviewWsKb.value,
    stride: synthPreviewStrideB.value,
    duty: synthPreviewDuty.value,
    iters: synthPreviewIters.value,
  }
  const hardMax = field === 'duty' ? 100 : field === 'iters' ? 500 : 65536
  const hardMin = field === 'ws' ? 4 : 1
  const ax = primCustomSpace.value.axes[field]
  ax.customValuesText = appendSingleValueToCustomText(ax.customValuesText, valMap[field], hardMin, hardMax)
}

function stepSynthAxisInCustomRange(field: SynthParamFieldKey, dir: -1 | 1) {
  const seq = getAxisCustomRangeSeq(field)
  if (!seq.length) return
  const cur =
    field === 'ws'
      ? synthPreviewWsKb.value
      : field === 'stride'
        ? synthPreviewStrideB.value
        : field === 'duty'
          ? synthPreviewDuty.value
          : synthPreviewIters.value
  let idx = seq.findIndex((v) => v >= cur)
  if (idx === -1) idx = seq.length - 1
  const nextIdx = Math.max(
    0,
    Math.min(seq.length - 1, seq[idx] === cur ? idx + dir : dir > 0 ? idx : Math.max(0, idx - 1)),
  )
  setSynthAxisValue(field, seq[nextIdx])
}

function setSynthAxisValue(field: SynthParamFieldKey, val: number) {
  if (field === 'ws') synthPreviewWsKb.value = Math.max(4, Math.min(65536, Math.round(val)))
  else if (field === 'stride') synthPreviewStrideB.value = Math.max(1, Math.min(65536, Math.round(val)))
  else if (field === 'duty') synthPreviewDuty.value = Math.max(1, Math.min(100, Math.round(val)))
  else synthPreviewIters.value = Math.max(1, Math.min(500, Math.round(val)))
}

function applyMeasuredAnchorToPreview(anchor: MeasuredParamAnchor) {
  if (anchor.primitive && anchor.primitive !== activeSynthPrimKey.value) {
    const found = atlasPrimList.find((x) => x.key === anchor.primitive && x.key !== 'custom_c')
    if (found) atlasPrimitiveKey.value = found.key
  }
  synthPreviewWsKb.value = anchor.workingSetKb
  synthPreviewStrideB.value = anchor.strideBytes
  synthPreviewMode.value = anchor.accessMode
  synthPreviewDuty.value = anchor.dutyPct
  selectedMeasuredAnchorUid.value = anchor.uid
}

function onSelectMeasuredAnchorDropdown(uid: string) {
  if (!uid) return
  if (uid.startsWith('snap:')) {
    const snapId = uid.slice(5)
    const hitSnap = primCustomSpace.value.snapshots.find((s) => s.id === snapId)
    if (hitSnap) applySavedSynthSnapshot(hitSnap)
    return
  }
  const hit = allMeasuredAnchors.value.find((a) => a.uid === uid)
  if (hit) applyMeasuredAnchorToPreview(hit)
}

function saveCurrentSynthSnapshot() {
  const primLbl =
    atlasPrimList.find((x) => x.key === activeSynthPrimKey.value)?.label || activeSynthPrimKey.value
  const label =
    synthSnapshotNameDraft.value.trim() ||
    `${primLbl.slice(0, 6)} ${synthPreviewWsKb.value}K/+${synthPreviewStrideB.value}B/${synthPreviewDuty.value}%`
  const snap: SavedSynthSnapshot = {
    id: `sp_${Date.now()}`,
    label,
    primitive: activeSynthPrimKey.value,
    wsKb: synthPreviewWsKb.value,
    strideB: synthPreviewStrideB.value,
    mode: synthPreviewMode.value,
    dutyPct: synthPreviewDuty.value,
    iters: synthPreviewIters.value,
    createdAt: new Date().toISOString(),
  }
  primCustomSpace.value.snapshots = [snap, ...primCustomSpace.value.snapshots].slice(0, 20)
  synthSnapshotNameDraft.value = ''
}

function applySavedSynthSnapshot(snap: SavedSynthSnapshot) {
  if (snap.primitive && snap.primitive !== activeSynthPrimKey.value) {
    const found = atlasPrimList.find((x) => x.key === snap.primitive && x.key !== 'custom_c')
    if (found) atlasPrimitiveKey.value = found.key
  }
  synthPreviewWsKb.value = snap.wsKb
  synthPreviewStrideB.value = snap.strideB
  synthPreviewMode.value = snap.mode
  synthPreviewDuty.value = snap.dutyPct
  synthPreviewIters.value = snap.iters || 4
}

function removeSavedSynthSnapshot(id: string) {
  primCustomSpace.value.snapshots = primCustomSpace.value.snapshots.filter((s) => s.id !== id)
}

function enqueueCustomAxisSweepToBatch(field: SynthParamFieldKey) {
  const ax = primCustomSpace.value.axes[field]
  const rangeVals = ax.rangeEnabled
    ? getAxisCustomRangeSeq(field)
    : generateRangeValues(ax, field === 'ws' ? 4 : 1, field === 'duty' ? 100 : 65536)
  const discreteVals = getAxisCustomDiscrete(field)
  const merged = Array.from(new Set([...rangeVals, ...discreteVals])).sort((a, b) => a - b)
  if (!merged.length) return

  const pKey = activeSynthPrimKey.value
  const pName = atlasPrimList.find((x) => x.key === pKey)?.label || pKey
  const fieldNameMap: Record<SynthParamFieldKey, string> = {
    ws: '工作集',
    stride: '步长',
    duty: '占空比',
    iters: '轮数',
  }
  const unitMap: Record<SynthParamFieldKey, string> = {
    ws: 'KiB',
    stride: 'B',
    duty: '%',
    iters: '轮',
  }

  const newConfigs: BatchQueuedConfig[] = merged.slice(0, 32).map((val, idx) => {
    const ws = field === 'ws' ? val : synthPreviewWsKb.value
    const st = field === 'stride' ? val : synthPreviewStrideB.value
    const duty = field === 'duty' ? val : synthPreviewDuty.value
    const bgCores = interferers.value
      .filter((ic) => ic.core_id !== victimCoreId.value)
      .map((ic) => ({
        ...ic,
        enabled: true,
        source_mode: 'synthetic' as const,
        primitive: pKey,
        working_set_kb: ws,
        stride_bytes: st,
        access_mode: synthPreviewMode.value,
        duty_pct: duty,
      }))
    return {
      id: `custom_sweep_${field}_${Date.now()}_${idx}`,
      label: `${pName} · 自定义${fieldNameMap[field]} ${val}${unitMap[field]}`,
      source_tag: 'CUSTOM_RANGE',
      summary: `${bgCores.length}核 · ${pKey}(${ws}K/+${st}B/${synthPreviewMode.value}/${duty}%)`,
      interferers: bgCores,
    }
  })

  batchQueue.value = [...batchQueue.value, ...newConfigs]
  appliedTuneToast.value = `已根据你的自定义${fieldNameMap[field]}集合生成 ${newConfigs.length} 组压测配置并加入批量队列`
  studioTab.value = 'batch'
}

const synthPreviewWsGroups = computed(() => {
  const llc = Math.max(128, boardLlcKb.value || 1024)
  const fmtRatio = (kb: number) => {
    const r = kb / llc
    if (Math.abs(r - Math.round(r)) < 0.02 && r >= 1) return `${Math.round(r)}×LLC`
    return `${Number(r.toFixed(2))}×LLC`
  }
  const recWs = synthPreviewSpec.value.wsDefault
  const buildOpt = (kb: number, hint: string) => ({
    kb,
    label: `${kb} KiB (${hint})${kb === recWs ? ' ★推荐' : ''}`,
  })

  // 1) 实板测量极值工作集（按最坏减速比排序）
  const measuredMap = new Map<number, MeasuredParamAnchor>()
  for (const a of primMeasuredAnchors.value) {
    const prev = measuredMap.get(a.workingSetKb)
    if (!prev || a.wcetSlowdown > prev.wcetSlowdown) measuredMap.set(a.workingSetKb, a)
  }
  const gMeasured = Array.from(measuredMap.values())
    .sort((a, b) => b.wcetSlowdown - a.wcetSlowdown)
    .map((a) => ({
      kb: a.workingSetKb,
      label:
        a.sourceKind === 'SCHEME'
          ? `${a.workingSetKb} KiB (已存方案: ${a.configLabel.slice(0, 12)})`
          : `${a.workingSetKb} KiB (🔥实测 ${a.wcetSlowdown}× · ${a.sourceBadge})`,
    }))

  // 2) 用户自定义离散取值与自定义范围生成序列
  const gCustomDiscrete = getAxisCustomDiscrete('ws').map((kb) => ({
    kb,
    label: `★ ${kb} KiB (自定义取值 · ${fmtRatio(kb)})`,
  }))
  const gCustomRange = getAxisCustomRangeSeq('ws').map((kb) => ({
    kb,
    label: `${kb} KiB (自定义范围 · ${fmtRatio(kb)})`,
  }))

  const l1Kb = Math.max(16, currentBoard.value?.hw_info?.memory_topology?.l1d_kb || 32)
  const l1l2Raw = [Math.max(8, Math.round(l1Kb * 0.5)), l1Kb, l1Kb * 2, 128, Math.max(64, Math.round(llc * 0.25))]
  const llcRaw = [
    Math.max(128, Math.round(llc * 0.5)),
    Math.max(192, Math.round(llc * 0.75)),
    llc,
    Math.round(llc * 1.5),
  ]
  const dramRaw = [llc * 2, llc * 3, llc * 4, llc * 8, 16384, 32768, 65536]

  const seen = new Set<number>()
  const dedup = (arr: number[], minV = 4, maxV = 65536) =>
    arr
      .map((x) => Math.max(minV, Math.min(maxV, Math.round(x))))
      .filter((x) => {
        if (seen.has(x)) return false
        seen.add(x)
        return true
      })
      .sort((a, b) => a - b)

  const hideBuiltins = primCustomSpace.value.hideBuiltinPresets
  const g1 = hideBuiltins
    ? []
    : dedup(l1l2Raw).map((kb) =>
        buildOpt(kb, kb <= l1Kb ? `≤L1d(${l1Kb}K) 私有缓存内` : kb <= l1Kb * 2 ? '2×L1d 小工作集' : fmtRatio(kb)),
      )
  const g2 = hideBuiltins
    ? []
    : dedup(llcRaw).map((kb) => buildOpt(kb, kb === llc ? '1×LLC 容量边界' : fmtRatio(kb)))
  const g3 = hideBuiltins
    ? []
    : dedup(dramRaw).map((kb) =>
        buildOpt(kb, kb >= 16384 ? `${Math.round(kb / 1024)} MiB 主存流` : `${fmtRatio(kb)} 穿透缓存`),
      )

  const allKnown = new Set<number>([
    ...gMeasured.map((x) => x.kb),
    ...gCustomDiscrete.map((x) => x.kb),
    ...gCustomRange.map((x) => x.kb),
    ...seen,
  ])
  const cur = Math.max(4, Math.round(synthPreviewWsKb.value || llc))
  const customOpt = !allKnown.has(cur) ? [{ kb: cur, label: `${cur} KiB (当前输入 ${fmtRatio(cur)})` }] : []

  return { gMeasured, gCustomDiscrete, gCustomRange, g1, g2, g3, customOpt }
})

const synthPreviewStrideGroups = computed(() => {
  const recSt = synthPreviewSpec.value.strideDefault
  const lineB = Math.max(32, currentBoard.value?.hw_info?.memory_topology?.line_size_b || 64)
  const pageB = Math.max(4096, currentBoard.value?.hw_info?.memory_topology?.page_size_b || 4096)
  const tagRec = (b: number, desc: string) => `${b} B (${desc})${b === recSt ? ' ★推荐' : ''}`

  // 1) 实板测量极值步长
  const measuredMap = new Map<number, MeasuredParamAnchor>()
  for (const a of primMeasuredAnchors.value) {
    const prev = measuredMap.get(a.strideBytes)
    if (!prev || a.wcetSlowdown > prev.wcetSlowdown) measuredMap.set(a.strideBytes, a)
  }
  const gMeasured = Array.from(measuredMap.values())
    .sort((a, b) => b.wcetSlowdown - a.wcetSlowdown)
    .map((a) => ({
      b: a.strideBytes,
      label:
        a.sourceKind === 'SCHEME'
          ? `${a.strideBytes} B (已存方案: ${a.configLabel.slice(0, 12)})`
          : `${a.strideBytes} B (🔥实测 ${a.wcetSlowdown}× · ${a.sourceBadge})`,
    }))

  // 2) 用户自定义离散步长与自定义范围序列
  const gCustomDiscrete = getAxisCustomDiscrete('stride').map((b) => ({
    b,
    label: `★ ${b} B (自定义取值)`,
  }))
  const gCustomRange = getAxisCustomRangeSeq('stride').map((b) => ({
    b,
    label: `${b} B (自定义范围)`,
  }))

  const hideBuiltins = primCustomSpace.value.hideBuiltinPresets
  const gElem = hideBuiltins
    ? []
    : [
        { b: 1, label: tagRec(1, `uint8/char · 行内${lineB}次命中`) },
        { b: 2, label: tagRec(2, `uint16/short · 行内${Math.round(lineB / 2)}次`) },
        { b: 4, label: tagRec(4, `int32/float · 行内${Math.round(lineB / 4)}次`) },
        { b: 8, label: tagRec(8, `int64/double/指针 · 行内${Math.round(lineB / 8)}次`) },
        { b: 16, label: tagRec(16, `128b SIMD/结构体 · 行内${Math.max(1, Math.round(lineB / 16))}次`) },
        { b: 32, label: tagRec(32, '半缓存行 · 行内2次') },
      ]
  const gLine = hideBuiltins
    ? []
    : [
        { b: lineB, label: tagRec(lineB, '1条缓存行 · 逐行边界') },
        { b: lineB * 2, label: tagRec(lineB * 2, '2条缓存行 · 跨相邻预取') },
        { b: lineB * 3, label: tagRec(lineB * 3, '3条缓存行') },
        { b: lineB * 4, label: tagRec(lineB * 4, '4条缓存行 · 抑制流预取') },
        { b: 512, label: tagRec(512, '8条缓存行') },
        { b: 1024, label: tagRec(1024, '1 KiB · 16条缓存行') },
        { b: 2048, label: tagRec(2048, '2 KiB · 半物理页') },
      ]
  const gPageRow = hideBuiltins
    ? []
    : [
        { b: pageB, label: tagRec(pageB, `${Math.round(pageB / 1024)} KiB · 1张物理页 / dTLB`) },
        { b: 8192, label: tagRec(8192, '8 KiB · DRAM跨行冲突') },
        { b: 16384, label: tagRec(16384, '16 KiB · 同Bank跨行') },
        { b: 32768, label: tagRec(32768, '32 KiB · 大跨度多存储体') },
        { b: 65536, label: tagRec(65536, '64 KiB · 同Set跨页别名') },
      ]

  const allPresetSet = new Set([
    ...gMeasured.map((x) => x.b),
    ...gCustomDiscrete.map((x) => x.b),
    ...gCustomRange.map((x) => x.b),
    ...gElem.map((x) => x.b),
    ...gLine.map((x) => x.b),
    ...gPageRow.map((x) => x.b),
  ])
  const cur = Math.max(1, Math.round(synthPreviewStrideB.value || 64))
  const customOpt = !allPresetSet.has(cur) ? [{ b: cur, label: `${cur} B (当前输入)` }] : []

  return { gMeasured, gCustomDiscrete, gCustomRange, gElem, gLine, gPageRow, customOpt }
})

const synthPreviewModeList = computed(() => {
  const sp = synthPreviewSpec.value
  const mapByVal = new Map(sp.modeOptions.map((o) => [o.value, o]))
  // 统计当前原语在实测中各访存模式的最高最坏减速倍数
  const modePeakIf = new Map<string, number>()
  for (const a of primMeasuredAnchors.value) {
    if (a.sourceKind === 'SCHEME') continue
    const prev = modePeakIf.get(a.accessMode) || 0
    if (a.wcetSlowdown > prev) modePeakIf.set(a.accessMode, a.wcetSlowdown)
  }
  const baseFour = [
    { value: 'write', fallback: 'WRITE (连续/跨步写入 · 置脏行)' },
    { value: 'read_write', fallback: 'RMW (读改写 · 双重端口+回写)' },
    { value: 'read', fallback: 'READ (纯只读加载 · 无脏回写)' },
    { value: 'random', fallback: 'RANDOM (伪随机索引 · 反预取)' },
  ]
  return baseFour.map((item) => {
    const hit = mapByVal.get(item.value)
    const isRec = sp.modeDefault === item.value
    const peak = modePeakIf.get(item.value)
    const rawLbl = hit ? hit.label.replace(/^★\s*/, '') : item.fallback
    return {
      value: item.value,
      label: `${isRec ? '★ ' : ''}${rawLbl}${peak ? ` [🔥实测峰值 ${peak}×]` : ''}`,
    }
  })
})

const synthPreviewDutyGroups = computed(() => {
  const measuredMap = new Map<number, MeasuredParamAnchor>()
  for (const a of primMeasuredAnchors.value) {
    if (a.sourceKind === 'SCHEME') continue
    const prev = measuredMap.get(a.dutyPct)
    if (!prev || a.wcetSlowdown > prev.wcetSlowdown) measuredMap.set(a.dutyPct, a)
  }
  const gMeasured = Array.from(measuredMap.values())
    .sort((a, b) => b.wcetSlowdown - a.wcetSlowdown)
    .map((a) => ({ d: a.dutyPct, label: `${a.dutyPct}% (🔥实测 ${a.wcetSlowdown}×)` }))

  const gCustomDiscrete = getAxisCustomDiscrete('duty').map((d) => ({ d, label: `★ ${d}% (自定义取值)` }))
  const gCustomRange = getAxisCustomRangeSeq('duty').map((d) => ({ d, label: `${d}% (自定义范围)` }))
  const gBuiltin = primCustomSpace.value.hideBuiltinPresets
    ? []
    : [100, 95, 90, 80, 75, 67, 60, 50, 40, 33, 25, 15, 10, 5].map((d) => ({
        d,
        label: `${d}%${d === synthPreviewSpec.value.dutyDefault ? ' ★推荐' : ''}`,
      }))

  const known = new Set([
    ...gMeasured.map((x) => x.d),
    ...gCustomDiscrete.map((x) => x.d),
    ...gCustomRange.map((x) => x.d),
    ...gBuiltin.map((x) => x.d),
  ])
  const cur = Math.max(1, Math.min(100, Math.round(synthPreviewDuty.value || 100)))
  const customOpt = !known.has(cur) ? [{ d: cur, label: `${cur}% (当前输入)` }] : []
  return { gMeasured, gCustomDiscrete, gCustomRange, gBuiltin, customOpt }
})

const synthPreviewIterGroups = computed(() => {
  const gCustomDiscrete = getAxisCustomDiscrete('iters').map((it) => ({ it, label: `★ ${it} 轮 (自定义取值)` }))
  const gCustomRange = getAxisCustomRangeSeq('iters').map((it) => ({ it, label: `${it} 轮 (自定义范围)` }))
  const gBuiltin = primCustomSpace.value.hideBuiltinPresets
    ? []
    : [1, 2, 4, 8, 16, 32, 64, 128, 256].map((it) => ({
        it,
        label: `${it} 轮${it === 4 ? ' ★推荐' : ''}`,
      }))
  const known = new Set([
    ...gCustomDiscrete.map((x) => x.it),
    ...gCustomRange.map((x) => x.it),
    ...gBuiltin.map((x) => x.it),
  ])
  const cur = Math.max(1, Math.min(500, Math.round(synthPreviewIters.value || 4)))
  const customOpt = !known.has(cur) ? [{ it: cur, label: `${cur} 轮 (当前输入)` }] : []
  return { gCustomDiscrete, gCustomRange, gBuiltin, customOpt }
})

const activeProgMeasuredWorst = computed<MeasuredParamAnchor | null>(() => {
  const prog = activeCodeLibProg.value
  if (!prog) return null
  const shortName = prog.name.split(' ')[0]
  const hits = allMeasuredAnchors.value.filter(
    (a) =>
      a.sourceKind !== 'SCHEME' &&
      (a.victimKey === prog.key ||
        a.victimKey === prog.key.replace('builtin:', '') ||
        (shortName && a.victimName.includes(shortName))),
  )
  return hits[0] || null
})

function inspectMeasuredWorstInSynthLib(anchor: MeasuredParamAnchor) {
  codeLibSection.value = 'synth_lib'
  applyMeasuredAnchorToPreview(anchor)
}

const synthPreviewIsModified = computed(() => {
  const sp = synthPreviewSpec.value
  return (
    synthPreviewWsKb.value !== sp.wsDefault ||
    synthPreviewStrideB.value !== sp.strideDefault ||
    synthPreviewMode.value !== sp.modeDefault ||
    synthPreviewDuty.value !== sp.dutyDefault ||
    synthPreviewIters.value !== 4
  )
})

const synthPreviewLiveSummary = computed(() => {
  const ws = Math.max(4, synthPreviewWsKb.value || 1024)
  const st = Math.max(1, synthPreviewStrideB.value || 64)
  const llc = Math.max(128, boardLlcKb.value || 1024)
  const bytes = ws * 1024
  const lines = st <= 64 ? Math.max(1, Math.ceil(bytes / 64)) : Math.max(1, Math.ceil(bytes / st))
  const pages = st <= 4096 ? Math.max(1, Math.ceil(bytes / 4096)) : Math.max(1, Math.ceil(bytes / st))
  const intra = st < 64 ? ` · 行内复用~${Math.max(1, Math.round(64 / st))}次/行` : ''
  return `${(ws / llc).toFixed(2)}×LLC · 单趟触达 ${lines.toLocaleString()} 缓存行${intra} · ${pages.toLocaleString()} 页`
})

function resetSynthPreviewRecommended() {
  const sp = synthPreviewSpec.value
  synthPreviewWsKb.value = sp.wsDefault
  synthPreviewStrideB.value = sp.strideDefault
  synthPreviewMode.value = sp.modeDefault
  synthPreviewDuty.value = sp.dutyDefault
  synthPreviewIters.value = 4
}

function applySynthPreviewToInterfererCores() {
  const pKey = activeSynthPrimKey.value
  let appliedCount = 0
  interferers.value.forEach((ic) => {
    if (ic.core_id === victimCoreId.value) return
    ic.enabled = true
    ic.source_mode = 'synthetic'
    ic.primitive = pKey
    ic.working_set_kb = Math.max(4, Math.min(65536, Math.round(synthPreviewWsKb.value || 1024)))
    ic.stride_bytes = Math.max(1, Math.min(65536, Math.round(synthPreviewStrideB.value || 64)))
    ic.access_mode = synthPreviewMode.value || 'write'
    ic.duty_pct = Math.max(1, Math.min(100, Math.round(synthPreviewDuty.value || 100)))
    appliedCount++
  })
  if (appliedCount > 0) {
    appliedTuneToast.value = `已将当前预览原语参数（${synthPreviewWsKb.value} KiB / +${synthPreviewStrideB.value} B / ${synthPreviewMode.value} / ${synthPreviewDuty.value}%）同步填入 ${appliedCount} 个并发干扰核`
  }
}

const filteredCodeLibPrograms = computed(() => {
  const list = cLibraryPrograms.value || []
  const kw = codeLibSearch.value.trim().toLowerCase()
  if (!kw) return list
  return list.filter((p) => {
    const hay = `${p.name} ${p.category} ${(p.shared_resources || []).join(' ')} ${p.sensitivity_tags || ''}`.toLowerCase()
    return hay.includes(kw)
  })
})

const activeCodeLibProg = computed(() => {
  const list = cLibraryPrograms.value || []
  if (!list.length) return null
  return list.find((p) => p.key === codeLibSelectedKey.value) || list[0]
})

watch(
  activeCodeLibProg,
  (prog) => {
    if (!prog) return
    if (codeLibSelectedKey.value !== prog.key) {
      codeLibSelectedKey.value = prog.key
    }
    const defaults: Record<string, number | string> = {}
    for (const t of prog.param_tags || []) {
      defaults[t.name] = t.default
    }
    codeLibTagValues.value = defaults
  },
  { immediate: true },
)

function selectSynthLibraryPrimitive(primKey: string) {
  const found = atlasPrimList.find((x) => x.key === primKey && x.key !== 'custom_c') || atlasPrimList[0]
  atlasPrimitiveKey.value = found.key
  const sp = getPrimitiveParamSpec(found.key, boardLlcKb.value || 1024)
  synthPreviewWsKb.value = sp.wsDefault
  synthPreviewStrideB.value = sp.strideDefault
  synthPreviewMode.value = sp.modeDefault
  synthPreviewDuty.value = sp.dutyDefault
  synthPreviewIters.value = 4
}

// ==================== 板卡搜索/探测驱动的『硬件共享存储拓扑』自动补全与静态探索状态 ====================
type HwArchPatternKey = 'all_arch' | 'l1_private' | 'llc_64b' | 'tlb_4k' | 'coherency_bus' | 'dram_row_8k'
const hwArchPattern = ref<HwArchPatternKey>('all_arch')

interface DiscoveredTopoCandidate {
  key: string
  label: string
  kind: 'ssh' | 'serial'
  subtitle: string
  topo: BoardMemoryTopology
  rawSsh?: LanDeviceCandidate
  rawSerial?: LocalSerialCandidate
}

const discoveringTopoBoards = ref(false)
const discoveredTopoCandidates = ref<DiscoveredTopoCandidate[]>([])
const previewCandidateKey = ref<string>('')
const adoptingTopoCandidate = ref(false)
const showTopoOverrideEditor = ref(false)
const savingTopoOverride = ref(false)
const topoOverrideDraft = ref<{
  cpu_cores: number
  uarch: string
  l1i_kb: number
  l1d_kb: number
  private_l2_kb: number
  llc_level: string
  llc_kb: number
  llc_ways: number
  line_size_b: number
  page_size_b: number
  dram_total_mb: number
  dram_type: string
  l2_tlb_spec: string
  coherency_protocol: string
}>({
  cpu_cores: 4,
  uarch: 'Cortex-A72',
  l1i_kb: 48,
  l1d_kb: 32,
  private_l2_kb: 0,
  llc_level: 'L2',
  llc_kb: 1024,
  llc_ways: 16,
  line_size_b: 64,
  page_size_b: 4096,
  dram_total_mb: 4096,
  dram_type: 'LPDDR4-3200',
  l2_tlb_spec: '共享 L2 Unified TLB 1024项 · 4路组相联',
  coherency_protocol: 'MOESI 嗅探一致性 + MSHR / WBQ',
})

const activePreviewCandidate = computed(
  () => discoveredTopoCandidates.value.find((c) => c.key === previewCandidateKey.value) || null,
)

const activeBoardMemTopo = computed<BoardMemoryTopology>(() => {
  if (activePreviewCandidate.value?.topo) {
    return activePreviewCandidate.value.topo
  }
  const b = currentBoard.value
  const fromHw = b?.hw_info?.memory_topology
  if (fromHw && fromHw.cpu_cores > 0) {
    return fromHw
  }
  const n = Math.max(1, boardCores.value || 4)
  const llc = Math.max(64, boardLlcKb.value || 1024)
  const uarch = b?.hw_info?.cpu_name || 'Cortex-A72'
  return {
    profile_id: 'fallback_multicore',
    board_model: b?.hw_info?.model || b?.name || 'ARM 多核嵌入式开发板',
    soc_name: b?.hw_info?.cpu_name ? `${b.hw_info.cpu_name} SoC` : 'ARMv8-A 多核 SoC',
    isa_arch: b?.hw_info?.arch ? `ARMv8-A (${b.hw_info.arch})` : 'ARMv8-A (aarch64)',
    uarch,
    has_mmu: b?.board_type !== 'mcu',
    is_heterogeneous: false,
    cpu_cores: n,
    freq_mhz: b?.hw_info?.freq_mhz || 0,
    max_freq_mhz: b?.hw_info?.max_freq_mhz || b?.hw_info?.freq_mhz || 0,
    numa_nodes: 1,
    l1i_kb: 48,
    l1i_ways: 3,
    l1d_kb: 32,
    l1d_ways: 2,
    line_size_b: 64,
    has_private_l2: false,
    private_l2_kb: 0,
    private_l2_ways: 0,
    llc_level: 'L2',
    llc_kb: llc,
    llc_ways: 16,
    llc_sets: 0,
    llc_shared_scope: `CPU 0 ~ CPU ${Math.max(0, n - 1)} 全片共享`,
    page_size_b: b?.hw_info?.page_size_b || 4096,
    hugepage_kb: 2048,
    l1_tlb_spec: '私有 L1 iTLB / L1 dTLB',
    l2_tlb_spec: '共享 L2 Unified TLB · 硬件页表遍历器 (PTW)',
    interconnect_name: '片上缓存一致性互连总线 & 内存控制器队列',
    coherency_protocol: 'MOESI 嗅探广播 · 脏行写回队列 (WBQ) · 读写切换仲裁',
    dram_total_mb: b?.hw_info?.mem_total_mb || 0,
    dram_type: 'LPDDR4 SDRAM',
    dram_geometry: '多 Bank 并行 · 每 Bank 唯一激活行缓冲 Sense-Amp (4~8 KiB)',
    cores: Array.from({ length: n }, (_, idx) => ({
      core_id: idx,
      uarch,
      l1i_kb: 48,
      l1d_kb: 32,
      private_l2_kb: 0,
    })),
    provenance: {},
    stats: {
      probed_count: 0,
      datasheet_count: 0,
      override_count: 0,
      default_count: 10,
      total_fields: 10,
      completion_pct: 60,
      mode_label: '离线基线规格（点击「探测板卡补全」获取实测层次）',
    },
  }
})

const dramCapacityLabel = computed(() => {
  const mb = activeBoardMemTopo.value.dram_total_mb || 0
  if (mb <= 0) return activeBoardMemTopo.value.dram_type
  if (mb >= 1024) {
    return `${(mb / 1024).toFixed(1)} GiB (${mb} MiB) · ${activeBoardMemTopo.value.dram_type}`
  }
  return `${mb} MiB · ${activeBoardMemTopo.value.dram_type}`
})

// 自适应核心框几何计算：支持 1 / 2 / 4 / 6 核逐核平铺，以及 ≥8 核 (如 RK3588 4×A55+4×A76) 按簇双核合并，永不溢出画布
const topoCoreBoxes = computed(() => {
  const t = activeBoardMemTopo.value
  const cores = t.cores?.length
    ? t.cores
    : Array.from({ length: Math.max(1, t.cpu_cores) }, (_, i) => ({
        core_id: i,
        uarch: t.uarch,
        l1i_kb: t.l1i_kb,
        l1d_kb: t.l1d_kb,
        private_l2_kb: t.private_l2_kb,
      }))
  const n = cores.length
  const groupSize = n <= 6 ? 1 : Math.ceil(n / 4)
  const groups: Array<{
    key: string
    title: string
    uarchShort: string
    l1Line: string
    subLine: string
    hasPrivL2: boolean
    x: number
    w: number
    cx: number
    tlbEntryX: number
    llcEntryX: number
  }> = []

  const rawGroups: (typeof cores)[] = []
  for (let i = 0; i < n; i += groupSize) {
    rawGroups.push(cores.slice(i, i + groupSize))
  }
  const gCount = rawGroups.length
  const canvasLeft = 16
  const usableW = 428
  const gap = gCount === 1 ? 0 : gCount <= 4 ? 10 : 6
  const boxW = gCount === 1 ? 210 : Number(((usableW - (gCount - 1) * gap) / gCount).toFixed(1))
  const startX = gCount === 1 ? Number((canvasLeft + (usableW - boxW) / 2).toFixed(1)) : canvasLeft

  rawGroups.forEach((grp, idx) => {
    const first = grp[0]
    const last = grp[grp.length - 1]
    const x = Number((startX + idx * (boxW + gap)).toFixed(1))
    const shortUarch = (first.uarch || t.uarch || 'CPU')
      .replace(/^ARM\s+/i, '')
      .replace(/^RISC-V\s+/i, '')
      .slice(0, 11)
    const compactUarch = grp.length > 1 ? shortUarch.replace(/^Cortex-/i, '') : shortUarch
    const coreRange = grp.length === 1 ? `CPU ${first.core_id}` : `CPU ${first.core_id}~${last.core_id}`
    const title = gCount <= 4 ? `${coreRange} · ${compactUarch}` : coreRange
    const l1Line =
      first.l1d_kb > 0
        ? `私有 L1I ${first.l1i_kb}K / L1D ${first.l1d_kb}K`
        : `私有 I-Cache ${first.l1i_kb}K`
    const subLine =
      first.private_l2_kb > 0
        ? `私有 L2 ${first.private_l2_kb}K · L1 TLB`
        : !t.has_mmu
          ? 'MPU 物理直映 (无页表)'
          : gCount > 4
            ? `${shortUarch} · L1 TLB`
            : '私有 L1 iTLB / dTLB'
    const ratio = gCount <= 1 ? 0.5 : idx / (gCount - 1)
    groups.push({
      key: `cg-${idx}`,
      title,
      uarchShort: shortUarch,
      l1Line,
      subLine,
      hasPrivL2: first.private_l2_kb > 0,
      x,
      w: boxW,
      cx: Number((x + boxW / 2).toFixed(1)),
      tlbEntryX: Number((42 + ratio * 84).toFixed(1)),
      llcEntryX: Number((198 + ratio * 210).toFixed(1)),
    })
  })
  return groups
})

const hwArchPatterns = computed<
  Array<{
    key: HwArchPatternKey
    label: string
    touched: HwLayerKey[]
    summary: string
  }>
>(() => {
  const t = activeBoardMemTopo.value
  const privCapKb = t.has_private_l2 ? t.private_l2_kb : Math.max(8, t.l1d_kb || 32)
  const privTierName = t.has_private_l2 ? `私有 L1D (${t.l1d_kb}K) + 私有 L2 (${t.private_l2_kb}K)` : `私有 L1D (${t.l1d_kb} KiB)`
  const pageB = t.page_size_b || 4096
  const lineB = t.line_size_b || 64
  const llcName = t.llc_level === 'SRAM' ? '片上共享 SRAM' : `Shared ${t.llc_level}`
  return [
    {
      key: 'all_arch',
      label: `${t.cpu_cores}核存储拓扑全貌`,
      touched: ['tlb', 'llc', 'bus', 'dram'],
      summary: `${t.board_model}（${t.soc_name}）：${t.cpu_cores} 个 ${t.uarch} 核心各自拥有 ${privTierName}，向下共享 ${t.has_mmu ? `${Math.round(pageB / 1024)}KiB 页表 TLB、` : ''}${llcName} (${t.llc_kb} KiB)、一致性互连总线与 ${dramCapacityLabel.value}。`,
    },
    {
      key: 'l1_private',
      label: `核内私有命中 (≤${privCapKb}K)`,
      touched: [],
      summary: `工作集完全驻留于各核 ${privTierName} 以内时，访存流量不穿出核心私有边界，多核并发几乎零共享存储争用。`,
    },
    {
      key: 'llc_64b',
      label: `共享 ${t.llc_level} 缓存行 (${lineB}B)`,
      touched: ['llc', 'bus'],
      summary: `工作集处于 0.5×~1× ${t.llc_kb} KiB 且按 ${lineB}B 缓存行步进读写时，多核流量在 ${t.llc_ways} 路组相联 ${llcName} 与一致性总线上交汇替换。`,
    },
    {
      key: 'tlb_4k',
      label: t.has_mmu ? `跨页地址转换 (+${pageB}B)` : '跨区 MPU/Flash 映射',
      touched: ['tlb', 'llc', 'bus', 'dram'],
      summary: t.has_mmu
        ? `按 +${pageB}B (${Math.round(pageB / 1024)} KiB 页大小) 跨越数百个虚拟页时击穿二级 TLB，触发硬件 MMU 页表遍历器 (PTW) 发起多级页表内存读取。`
        : '无虚拟页表 MMU，跨越片外 QSPI Flash 缓存窗口时触发指令/常量预取总线仲裁。',
    },
    {
      key: 'coherency_bus',
      label: '跨核共享行原子同步',
      touched: ['llc', 'bus'],
      summary: `对跨核共享 ${lineB}B 缓存行执行原子读改写或缓存刷回指令时，持续占用 ${t.interconnect_name} 的一致性嗅探与写回队列仲裁周期。`,
    },
    {
      key: 'dram_row_8k',
      label: `超 ${t.llc_level} 跨行访存 (≥8192B)`,
      touched: ['llc', 'bus', 'dram'],
      summary: `工作集超出 ${t.llc_kb} KiB 且以 ≥8192B 步长交替访问同 Bank 不同行时，穿透片上缓存并在 ${t.dram_type} 行缓冲器上触发预充电冲突。`,
    },
  ]
})

const currentHwPatternMeta = computed(
  () => hwArchPatterns.value.find((p) => p.key === hwArchPattern.value) || hwArchPatterns.value[0],
)

function isStaticHwLayerActive(layer: HwLayerKey): boolean {
  if (selectedTopoNode.value !== 'all' && ['tlb', 'llc', 'bus', 'dram'].includes(selectedTopoNode.value)) {
    return selectedTopoNode.value === layer
  }
  return currentHwPatternMeta.value.touched.includes(layer)
}

function provenanceBadgeMeta(src?: string): { label: string; cls: string } {
  if (src === 'probed') return { label: '实板探测', cls: 'prov-probed' }
  if (src === 'override') return { label: '手动校订', cls: 'prov-override' }
  if (src === 'datasheet') return { label: '型号规格补全', cls: 'prov-datasheet' }
  return { label: '通用基线', cls: 'prov-default' }
}

const staticHwLayerSpecs = computed(() => {
  const t = activeBoardMemTopo.value
  const pv = t.provenance || {}
  const pageKb = t.page_size_b ? `${Math.round(t.page_size_b / 1024)} KiB` : '无 MMU'
  const privDesc = t.has_private_l2
    ? `L1I ${t.l1i_kb}K${t.l1i_ways ? ` (${t.l1i_ways}路)` : ''} · L1D ${t.l1d_kb}K${t.l1d_ways ? ` (${t.l1d_ways}路)` : ''} + 私有 L2 ${t.private_l2_kb}K${t.private_l2_ways ? ` (${t.private_l2_ways}路)` : ''}`
    : `L1I ${t.l1i_kb}K${t.l1i_ways ? ` (${t.l1i_ways}路)` : ''} · L1D ${t.l1d_kb}K${t.l1d_ways ? ` (${t.l1d_ways}路)` : ''} · ${t.line_size_b}B 行`

  return [
    {
      rowKey: 'cores_priv',
      key: 'all' as TopoSelectKey,
      layerKey: null as HwLayerKey | null,
      name: `${t.is_heterogeneous ? '异构多簇' : '对称物理'}核心与私有缓存`,
      spec: `${t.cpu_cores}× ${t.uarch}${t.freq_mhz ? ` @ ${t.freq_mhz} MHz` : ''} · ${privDesc}`,
      shareScope: `${t.isa_arch} · 各核独占私有缓存与 ${t.l1_tlb_spec}`,
      trigger: `工作集 ≤ ${t.has_private_l2 ? t.private_l2_kb : t.l1d_kb} KiB 时在核内私有层命中，不产生跨核争用`,
      prov: provenanceBadgeMeta(pv.l1d_kb || pv.cpu_cores),
    },
    {
      rowKey: 'tlb',
      key: 'tlb' as TopoSelectKey,
      layerKey: 'tlb' as HwLayerKey,
      name: t.has_mmu ? 'MMU / 二级页表缓存' : 'MPU / Flash 映射缓冲',
      spec: t.has_mmu ? `${pageKb} 页大小 · ${t.l2_tlb_spec}` : t.l2_tlb_spec,
      shareScope: t.has_mmu
        ? `CPU 0 ~ CPU ${Math.max(0, t.cpu_cores - 1)} 地址转换与硬件页表遍历`
        : '物理地址直映保护（无多级页表遍历）',
      trigger: t.has_mmu
        ? `步长 ≥ ${t.page_size_b || 4096}B 跨大量虚拟页随机或跳跃访问`
        : '跨片外 QSPI Flash 缓存行随机跳转取指',
      prov: provenanceBadgeMeta(pv.page_size_b === 'probed' && pv.l2_tlb_spec !== 'override' ? 'probed' : pv.l2_tlb_spec),
    },
    {
      rowKey: 'llc',
      key: 'llc' as TopoSelectKey,
      layerKey: 'llc' as HwLayerKey,
      name: t.llc_level === 'SRAM' ? '片上共享 SRAM 阵列' : `Shared ${t.llc_level} 共享末级缓存`,
      spec: `${t.llc_kb} KiB · ${t.line_size_b}B 缓存行 · ${t.llc_ways} 路组相联${t.llc_sets ? ` (${t.llc_sets} Sets)` : ''}`,
      shareScope: t.llc_shared_scope,
      trigger: `工作集 0.5× ~ 1.5× ${t.llc_kb} KiB、${t.line_size_b}B 步长密集缓存行替换与脏写`,
      prov: provenanceBadgeMeta(pv.llc_kb),
    },
    {
      rowKey: 'bus',
      key: 'bus' as TopoSelectKey,
      layerKey: 'bus' as HwLayerKey,
      name: '一致性互连总线 & MC',
      spec: t.coherency_protocol,
      shareScope: t.interconnect_name,
      trigger: '跨核共享缓存行原子锁、dc civac 显式刷回、脏行驱逐突发与读写切换',
      prov: provenanceBadgeMeta(pv.coherency_protocol),
    },
    {
      rowKey: 'dram',
      key: 'dram' as TopoSelectKey,
      layerKey: 'dram' as HwLayerKey,
      name: t.has_mmu ? '片外 DRAM 存储体与行缓冲' : '主存储阵列与总线端口',
      spec: `${dramCapacityLabel.value}${t.numa_nodes > 1 ? ` · ${t.numa_nodes} NUMA 节点` : ' · 单节点 UMA'}`,
      shareScope: t.dram_geometry,
      trigger: `工作集 > ${t.llc_kb} KiB 的连续带宽流或 ≥ 8192B 同 Bank 跨行冲突`,
      prov: provenanceBadgeMeta(pv.dram_total_mb === 'probed' && pv.dram_type !== 'override' ? 'probed' : pv.dram_type),
    },
  ]
})

// 纯静态对称主从互连总线框图数据（由探测到的板卡信息驱动，剥离运行时被测/干扰角色）
const staticBoardMasterSlaveTopology = computed<PmuResourceTopology>(() => {
  const t = activeBoardMemTopo.value
  const nShow = Math.min(4, Math.max(1, t.cpu_cores))
  const inits: PmuResourceTopology['initiators'] = []
  const txs: PmuResourceTopology['transactions'] = []
  for (let cid = 0; cid < nShow; cid++) {
    const c = t.cores?.[cid]
    const label = t.cpu_cores > 4 && cid === nShow - 1 ? `CPU ${cid}..${t.cpu_cores - 1}` : `CPU ${cid}`
    const compactCoreSub = `${(c?.uarch || t.uarch).replace(/^(ARM|Cortex-)/gi, 'A').replace(/^AA/, 'A')} · L1 ${c?.l1i_kb || t.l1i_kb}K/${c?.l1d_kb || t.l1d_kb}K`
    inits.push({
      id: `cpu${cid}`,
      label,
      sub: compactCoreSub.slice(0, 18),
      kind: 'SI',
      active: true,
      workload: 'symmetric_core',
      target_summary: 'tlb+llc+dram',
    })
    txs.push({
      initiator: `cpu${cid}`,
      kind: 'SI',
      nodes: t.has_mmu ? ['tlb', 'bus1', 'llc', 'bus2', 'mem1'] : ['bus1', 'llc', 'bus2', 'mem1'],
      expr: `cpu${cid}.(${t.has_mmu ? 'tlb.' : ''}bus1.${t.llc_level.toLowerCase()}.bus2.dram)`,
    })
  }
  inits.push({
    id: 'dma0',
    label: 'DMA / 外设 I/O',
    sub: '非对称外设主端口 (NSI)',
    kind: 'NSI',
    active: true,
    workload: 'dma_io',
    target_summary: 'bus2+mem2',
  })
  txs.push({
    initiator: 'dma0',
    kind: 'NSI',
    nodes: ['bus2', 'mem2'],
    expr: 'dma0.(bus2.dram_io)',
  })

  const siIds = inits.filter((x) => x.kind === 'SI').map((x) => x.id)
  const mkStaticRes = (id: string, name: string, role: 'O' | 'T', specNote: string, visitorsList: string[]) => ({
    id,
    name,
    role,
    usage_pct: 20,
    visitors: visitorsList,
    is_contended: visitorsList.length >= 2,
    is_first_bottleneck: id === 'bus1',
    severity: 'tolerable',
    severity_label: '共享硬件层',
    metric_summary: specNote,
  })

  return {
    pmu_mode: 'model_calibrated',
    pmu_mode_label: `${t.board_model}（${t.soc_name}）静态对称主从共享互连架构（由板卡探测与规格库自动补全）`,
    initiators: inits,
    resources: {
      bus1: mkStaticRes('bus1', `bus₁ · ${t.interconnect_name}`, 'O', t.coherency_protocol, siIds),
      bus2: mkStaticRes('bus2', 'bus₂ · 主存控制器队列总线', 'O', `${t.dram_type} 读写仲裁`, [...siIds, 'dma0']),
      tlb: mkStaticRes(
        'tlb',
        t.has_mmu ? `MMU / TLB (${Math.round((t.page_size_b || 4096) / 1024)}KiB 页)` : 'MPU / Flash 预取',
        'T',
        t.l2_tlb_spec,
        siIds,
      ),
      llc: mkStaticRes(
        'llc',
        t.llc_level === 'SRAM' ? `共享 SRAM (${t.llc_kb}KiB)` : `Shared ${t.llc_level} (${t.llc_kb}KiB)`,
        'T',
        `${t.llc_ways}路组相联 · ${t.line_size_b}B 缓存行`,
        siIds,
      ),
      mem1: mkStaticRes('mem1', `DRAM 存储体阵列 (${t.dram_type})`, 'T', dramCapacityLabel.value, siIds),
      mem2: mkStaticRes('mem2', 'DRAM 页表与 DMA 外设共享区', 'T', t.dram_geometry, [...siIds, 'dma0']),
    },
    transactions: txs,
    contended_components: ['tlb', 'bus1', 'llc', 'bus2', 'mem1', 'mem2'],
    first_bottleneck: 'bus1',
    channel_classification: `${t.cpu_cores} 核对称主端口 (SI) + 外设 DMA (NSI) 静态互连拓扑`,
    pmu_table: [],
  }
})

function openTopoOverrideEditor() {
  const t = activeBoardMemTopo.value
  topoOverrideDraft.value = {
    cpu_cores: t.cpu_cores,
    uarch: t.uarch,
    l1i_kb: t.l1i_kb,
    l1d_kb: t.l1d_kb,
    private_l2_kb: t.private_l2_kb,
    llc_level: t.llc_level,
    llc_kb: t.llc_kb,
    llc_ways: t.llc_ways,
    line_size_b: t.line_size_b,
    page_size_b: t.page_size_b,
    dram_total_mb: t.dram_total_mb,
    dram_type: t.dram_type,
    l2_tlb_spec: t.l2_tlb_spec,
    coherency_protocol: t.coherency_protocol,
  }
  showTopoOverrideEditor.value = !showTopoOverrideEditor.value
}

async function handleSaveTopoOverrides(reset = false) {
  if (!selectedBoardId.value) return
  savingTopoOverride.value = true
  try {
    const res = await boardApi.saveTopologyOverrides(
      selectedBoardId.value,
      reset ? {} : { ...topoOverrideDraft.value },
      reset,
    )
    const idx = boards.value.findIndex((x) => x.id === res.data.id)
    if (idx !== -1) boards.value[idx] = res.data
    previewCandidateKey.value = ''
    showTopoOverrideEditor.value = false
    appliedTuneToast.value = reset
      ? `✓ 已恢复 ${res.data.name} 的自动探测与芯片手册补全规格`
      : `✓ 已保存 ${res.data.name} 的存储拓扑校订参数`
  } catch (err: any) {
    errorBanner.value = `保存存储拓扑校订失败：${err.response?.data?.detail || err.message}`
  } finally {
    savingTopoOverride.value = false
  }
}

function ingestAutoDetectedCandidates(
  sshList: LanDeviceCandidate[] | undefined,
  serialList: LocalSerialCandidate[] | undefined,
) {
  const cands: DiscoveredTopoCandidate[] = []
  for (const d of sshList || []) {
    if (!d.already_managed && d.inferred_topology) {
      cands.push({
        key: `ssh:${d.ip}:${d.port}`,
        label: `${d.vendor || 'SSH 开发板'} (${d.ip}${d.port !== 22 ? `:${d.port}` : ''})`,
        kind: 'ssh',
        subtitle: d.hostname || d.interface,
        topo: d.inferred_topology,
        rawSsh: d,
      })
    }
  }
  for (const s of serialList || []) {
    if (!s.already_managed && s.category === 'usb_board' && s.inferred_topology) {
      cands.push({
        key: `serial:${s.device}`,
        label: `${s.board_hint} (${s.device})`,
        kind: 'serial',
        subtitle: s.chip_vendor,
        topo: s.inferred_topology,
        rawSerial: s,
      })
    }
  }
  discoveredTopoCandidates.value = cands
  return cands
}

async function loadBackgroundAutoDetectedForTopology() {
  try {
    const res = await boardApi.autoDetected()
    ingestAutoDetectedCandidates(res.data.unmanaged_ssh, res.data.unmanaged_usb_serial)
  } catch {
    // ignore silent check
  }
}

async function handleDiscoverBoardsForTopology() {
  discoveringTopoBoards.value = true
  try {
    const res = await boardApi.discoverLocal(true, true)
    if (Array.isArray(res.data.boards) && res.data.boards.length > 0) {
      boards.value = res.data.boards
      if (!selectedBoardId.value || !boards.value.some((b) => b.id === selectedBoardId.value)) {
        const onlineFirst = boards.value.find((b) => b.status === 'online') || boards.value[0]
        if (onlineFirst) selectedBoardId.value = onlineFirst.id
      }
    }
    const cands = ingestAutoDetectedCandidates(res.data.ssh_devices, res.data.serial_ports)
    previewCandidateKey.value = ''
    const syncedMsg = `已纳管板卡 ${boards.value.length} 台`
    const candMsg =
      cands.length > 0
        ? `，另发现 ${cands.length} 台未纳管候选板可一键预览/纳管`
        : '（已按搜索与实板探测信息自动补全当前拓扑）'
    appliedTuneToast.value = `✓ 板卡搜索与拓扑补全完成：${syncedMsg}${candMsg}`
  } catch (err: any) {
    errorBanner.value = `搜索本机与局域网板卡失败：${err.response?.data?.detail || err.message}`
  } finally {
    discoveringTopoBoards.value = false
  }
}

async function handleAdoptPreviewCandidate() {
  const cand = activePreviewCandidate.value
  if (!cand) return
  adoptingTopoCandidate.value = true
  try {
    let created: BoardData
    if (cand.kind === 'ssh' && cand.rawSsh) {
      const r = await boardApi.adoptLan({
        ip: cand.rawSsh.ip,
        port: cand.rawSsh.port,
        username: cand.rawSsh.suggested_user || 'pi',
        name:
          cand.rawSsh.hostname ||
          `${(cand.rawSsh.vendor || 'SSH-Board').replace(/\s+/g, '-')}-${cand.rawSsh.ip.split('.').pop()}`,
      })
      created = r.data
    } else if (cand.kind === 'serial' && cand.rawSerial) {
      const r = await boardApi.adoptSerial({
        serial_port: cand.rawSerial.device,
        serial_baud: cand.rawSerial.suggested_baud || 115200,
        board_type: 'mcu',
        name: cand.rawSerial.suggested_name,
      })
      created = r.data
    } else {
      return
    }
    const existingIdx = boards.value.findIndex((b) => b.id === created.id)
    if (existingIdx >= 0) boards.value[existingIdx] = created
    else boards.value.push(created)
    selectedBoardId.value = created.id
    discoveredTopoCandidates.value = discoveredTopoCandidates.value.filter((c) => c.key !== cand.key)
    previewCandidateKey.value = ''
    appliedTuneToast.value = `✓ 已纳管并补全「${created.name}」的硬件共享存储拓扑`
  } catch (err: any) {
    errorBanner.value = `纳管候选开发板失败：${err.response?.data?.detail || err.message}`
  } finally {
    adoptingTopoCandidate.value = false
  }
}

function openCodeStageForCore(target: number | 'gcc_opt' | 'full_asm' | 'full_c' | 'atlas', syncRoute = true) {
  inspectedCoreId.value = target
  stageView.value = 'code_cfg'
  if (target === 'gcc_opt' || target === 'full_asm') {
    codeLibSection.value = 'gcc_cfg'
  } else if (target === 'atlas') {
    codeLibSection.value = 'synth_lib'
    selectSynthLibraryPrimitive(atlasPrimitiveKey.value || 'cache')
  } else if (typeof target === 'number') {
    if (target === victimCoreId.value) {
      if (victimIsSyntheticMode.value) {
        codeLibSection.value = 'synth_lib'
        selectSynthLibraryPrimitive(victim.value.kind || 'cache')
      } else {
        codeLibSection.value = 'real_lib'
        if (victim.value.prog_key && cLibraryPrograms.value.some((p) => p.key === victim.value.prog_key)) {
          codeLibSelectedKey.value = victim.value.prog_key
        }
      }
    } else {
      const ic = getInterfererForCore(target)
      if (ic && isInterfererRealMode(ic) && ic.real_prog_key) {
        codeLibSection.value = 'real_lib'
        codeLibSelectedKey.value = ic.real_prog_key
      } else {
        codeLibSection.value = 'synth_lib'
        selectSynthLibraryPrimitive(ic?.primitive || 'cache')
      }
    }
  }
  if (syncRoute && studioTab.value === 'manual') {
    if (route.query.view !== 'code_cfg') {
      router.replace({ path: '/contention', query: { view: 'code_cfg' } })
    }
  }
}

watch(stageView, (v) => {
  if (v === 'topology') {
    loadBackgroundAutoDetectedForTopology()
  }
  if (studioTab.value !== 'manual') return
  if (v === 'topology' && route.query.view !== 'topology') {
    router.replace({ path: '/contention', query: { view: 'topology' } })
  } else if (v === 'charts' && route.query.view !== 'charts') {
    router.replace({ path: '/contention', query: { view: 'charts' } })
  }
})

const expandedCoreVisuals = ref<Record<number, boolean>>({})
// 左栏逐核手风琴聚焦：按配置步骤自动收起非当前关注的核心与底部指示条，避免同屏堆叠凌乱
const focusedLeftCoreId = ref<number | null>(null)
const leftMetersExpanded = ref(false)
const topbarMoreOpen = ref(false)
const expandedInlineProgKeys = ref<Record<string, boolean>>({})
const hoveredStudioTarget = ref<string | null>(null)

function toggleFocusLeftCore(cid: number) {
  focusedLeftCoreId.value = focusedLeftCoreId.value === cid ? null : cid
}

function toggleInlineProgDetail(progKey: string) {
  expandedInlineProgKeys.value = {
    ...expandedInlineProgKeys.value,
    [progKey]: !expandedInlineProgKeys.value[progKey],
  }
}

function onStudioGlobalKeydown(ev: KeyboardEvent) {
  const tag = (ev.target as HTMLElement | null)?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return
  if (ev.altKey && ev.code === 'KeyE' && hoveredStudioTarget.value) {
    const tgt = hoveredStudioTarget.value
    if (tgt.startsWith('core:')) {
      ev.preventDefault()
      toggleFocusLeftCore(Number(tgt.slice(5)))
    } else if (tgt.startsWith('lprog:')) {
      ev.preventDefault()
      toggleInlineProgDetail(tgt.slice(6))
    }
  }
}
const showTopologyDrawer = ref(false)
const benchLeftTab = ref<'rounds' | 'runs'>('rounds')
const showPrimitiveAtlas = ref(false)
const showParamImpactCharts = ref(false)
const chartsStageLayer = ref<'param_explorer' | 'ledger_gallery'>('param_explorer')
const showPmuDiagram = ref(false)
const showSchemeDrawer = ref(false)
const schemeDrawerRef = ref<InstanceType<typeof SchemeLibraryDrawer> | null>(null)
const schemeCounts = ref({ all: 0, mine: 0, shared_to_me: 0, platform: 0 })
const savedSchemesList = ref<ContentionSchemeItem[]>([])
const atlasPrimitiveKey = ref<string>('cache')

// 左侧多核共享存储层次拓扑交互选中状态 ('all' | 'cpu0'..'cpu3' | 'tlb' | 'llc' | 'bus' | 'dram')
type TopoSelectKey = 'all' | 'cpu0' | 'cpu1' | 'cpu2' | 'cpu3' | 'tlb' | 'llc' | 'bus' | 'dram'
const selectedTopoNode = ref<TopoSelectKey>('all')

function selectTopoNode(key: TopoSelectKey) {
  selectedTopoNode.value = selectedTopoNode.value === key ? 'all' : key
}

function handleSchemesSynced(payload: {
  counts: { all: number; mine: number; shared_to_me: number; platform: number }
  schemes: ContentionSchemeItem[]
}) {
  schemeCounts.value = payload.counts
  savedSchemesList.value = payload.schemes
}

function openSaveCurrentSingleScheme() {
  schemeDrawerRef.value?.openSaveDialog({
    name: runName.value || '自定义多核争用方案',
    schemeType: 'single',
    refLlcKb: boardLlcKb.value,
    refCores: boardCores.value,
    rounds: rounds.value,
    collectPmu: collectPmu.value,
    payload: {
      victim: JSON.parse(JSON.stringify(victim.value)),
      interferers: JSON.parse(JSON.stringify(interferers.value)),
      override_full_c_source: useCustomFullSource.value ? previewCode.value : '',
    },
  })
}

function handleSaveBatchQueueScheme() {
  if (!batchQueue.value.length) return
  schemeDrawerRef.value?.openSaveDialog({
    name: `自定义批量争用套件 (${batchQueue.value.length}组)`,
    tags: '批量套件,自定义队列',
    schemeType: 'suite',
    refLlcKb: boardLlcKb.value,
    refCores: boardCores.value,
    rounds: rounds.value,
    payload: {
      configs: batchQueue.value.map((c) => ({
        id: c.id,
        label: c.label,
        source_tag: c.source_tag || 'SAVED',
        interferers: JSON.parse(JSON.stringify(c.interferers)),
      })),
    },
  })
}

function handleSaveAutoTuneSuiteScheme(payload: {
  suite: Array<{ label: string; interferers: CoreInterfererSpec[] }>
  jobName: string
}) {
  schemeDrawerRef.value?.openSaveDialog({
    name: `${payload.jobName} · 优选套件 (${payload.suite.length}组)`,
    tags: '自动调参,优选套件',
    schemeType: 'suite',
    refLlcKb: boardLlcKb.value,
    refCores: boardCores.value,
    rounds: rounds.value,
    payload: {
      configs: payload.suite.map((c, idx) => ({
        id: `autotune_${idx + 1}`,
        label: c.label,
        source_tag: 'AUTOTUNE',
        interferers: JSON.parse(JSON.stringify(c.interferers)),
      })),
    },
  })
}

function handleApplySavedSingleScheme(payload: {
  name: string
  rounds: number
  collectPmu: boolean
  victim?: VictimWorkloadSpec
  interferers: CoreInterfererSpec[]
  overrideFullCSource?: string
}) {
  rounds.value = payload.rounds || 6
  collectPmu.value = Boolean(payload.collectPmu)
  if (payload.victim && payload.victim.kind) {
    victim.value = {
      ...victim.value,
      ...payload.victim,
      custom_c_code: payload.victim.custom_c_code || victim.value.custom_c_code,
    }
  }
  if (payload.interferers?.length) {
    interferers.value = payload.interferers.map((it) => ({
      ...it,
      custom_c_code:
        it.custom_c_code ||
        `for (size_t i = 0; i < len; i += 64) {\n    buf[i] = (uint8_t)(buf[i] + 1);\n    sink += buf[i];\n}`,
    }))
  }
  if (payload.overrideFullCSource) {
    previewCode.value = payload.overrideFullCSource
    useCustomFullSource.value = true
  } else {
    useCustomFullSource.value = false
    if (showCodeDrawer.value) refreshCodePreview()
  }
  runNameManuallyEdited.value = false
  schemeNameLock.value = { name: payload.name, sig: currentConfigIntentSig.value }
  runName.value = payload.name
  showSchemeDrawer.value = false
  studioTab.value = 'manual'
  appliedTuneToast.value = `已载入争用方案「${payload.name}」`
}

function handleEnqueueSavedScheme(payload: {
  schemeName: string
  configs: BatchQueuedConfig[]
}) {
  batchQueue.value = [...batchQueue.value, ...payload.configs]
  studioTab.value = 'batch'
  appliedTuneToast.value = `已将方案「${payload.schemeName}」(${payload.configs.length} 组配置) 导入批量干扰测试队列`
}

function selectPathNode(node: 'rig' | 'schemes' | 'victim' | 'cores' | 'timing') {
  studioTab.value = 'manual'
  if (node === 'timing') {
    manualStep.value = 7
    stageView.value = 'timing'
    router.replace({ path: '/contention', query: { view: 'timing' } })
    return
  }
  hubNode.value = node
  stageView.value = 'env_proto'
  manualStep.value = node === 'victim' ? 4 : node === 'cores' ? 5 : 1
  const q: Record<string, string> =
    node === 'rig' ? {} : node === 'schemes' ? { step: '1' } : { step: String(manualStep.value) }
  router.replace({ path: '/contention', query: q })
}

function handleSetSoloOnly() {
  interferers.value.forEach((ic) => {
    ic.enabled = false
  })
  activeVisualSchemeKey.value = null
  schemeNameLock.value = null
  if (!runNameManuallyEdited.value) {
    runName.value = autoIntentRunName.value
  }
  toastJumpLinks.value = [{ label: '选程序 →', node: 'victim' }]
  appliedTuneToast.value = `✓ 已切换为纯单核基线模式（后台核全部静默，仅测量 ★CPU ${victimCoreId.value}）`
}

function handleClearScheme() {
  activeVisualSchemeKey.value = null
  schemeNameLock.value = null
  if (!runNameManuallyEdited.value) {
    runName.value = autoIntentRunName.value
  }
  if (hubNode.value === 'schemes') {
    selectPathNode('rig')
  }
  toastJumpLinks.value = [
    { label: '配干扰 →', node: 'cores' },
    { label: '选程序 →', node: 'victim' },
  ]
  appliedTuneToast.value = '✓ 已切换为自由测试模式'
}

function handleApplyVisualScheme(schemeKey: string) {
  const llc = boardLlcKb.value || 1024
  if (schemeKey === 'paired_3phase') {
    rounds.value = 6
    interferers.value.forEach((ic) => {
      ic.enabled = true
      if (ic.primitive === 'real_prog' || ic.primitive === 'shell_cmd') {
        ic.source_mode = 'synthetic'
        ic.primitive = 'cache'
        ic.working_set_kb = llc
        ic.stride_bytes = 64
        ic.access_mode = 'write'
        ic.duty_pct = 100
      }
    })
    schemeNameLock.value = { name: `${victimShortDisplay.value} · 三阶段配对基准测试`, sig: currentConfigIntentSig.value }
    runName.value = `${victimShortDisplay.value} · 三阶段配对基准测试`
    appliedTuneToast.value = '✓ 已选方案：三阶段配对基准方案（单核基线 → 同步开销校准 → 多核并发 → 净延时）'
  } else if (schemeKey === 'channel_isolation') {
    rounds.value = 6
    interferers.value.forEach((ic, idx) => {
      ic.source_mode = 'synthetic'
      ic.enabled = idx === 0
      ic.primitive = 'cache'
      ic.working_set_kb = llc
      ic.stride_bytes = 64
      ic.access_mode = 'write'
      ic.duty_pct = 100
    })
    schemeNameLock.value = { name: `${victimShortDisplay.value} · 逐通道单独排查 (4步)`, sig: currentConfigIntentSig.value }
    runName.value = `${victimShortDisplay.value} · 逐通道单独排查 (4步)`
    appliedTuneToast.value = '✓ 已选方案：逐通道单独排查方案（缓存 → 主存 → DRAM跨行 → TLB页表，共4步顺序排查）'
  } else if (schemeKey === 'core_scaling') {
    rounds.value = 6
    interferers.value.forEach((ic, idx) => {
      ic.enabled = idx === 0
    })
    schemeNameLock.value = { name: `${victimShortDisplay.value} · 干扰核数递增 (1→3核)`, sig: currentConfigIntentSig.value }
    runName.value = `${victimShortDisplay.value} · 干扰核数递增 (1→3核)`
    appliedTuneToast.value = '✓ 已选方案：干扰核数递增方案（按 +1核 → +2核 → +3核 阶梯顺序加压）'
  } else if (schemeKey === 'duty_sweep') {
    rounds.value = 6
    interferers.value.forEach((ic) => {
      ic.enabled = true
      ic.source_mode = 'synthetic'
      ic.primitive = 'tim_duty_mixer'
      ic.working_set_kb = llc * 2
      ic.stride_bytes = 64
      ic.access_mode = 'write'
      ic.duty_pct = 25
    })
    schemeNameLock.value = { name: `${victimShortDisplay.value} · 占空比梯度加压 (25%→100%)`, sig: currentConfigIntentSig.value }
    runName.value = `${victimShortDisplay.value} · 占空比梯度加压 (25%→100%)`
    appliedTuneToast.value = '✓ 已选方案：占空比梯度加压方案（按 25% → 50% → 75% → 100% 顺序步进加压）'
  } else if (schemeKey === 'hetero_parallel') {
    collectPmu.value = true
    handleApplyFramework('mucotest')
  } else if (schemeKey === 'steady_loop') {
    handleApplyFramework('slow_steady')
    rounds.value = 12
    appliedTuneToast.value = '✓ 已选方案：多轮循环稳态统计方案（预热轮 + 12轮单核⇄并发交替循环 + P95收敛检验）'
  } else if (schemeKey === 'real_corun_verify') {
    handleApplyFramework('real_corun')
  }
  toastJumpLinks.value = [
    { label: '配干扰 →', node: 'cores' },
    { label: '换方案 →', node: 'schemes' },
  ]
  if (hubNode.value === 'schemes') {
    selectPathNode('rig')
  }
}

function handleLaunchSequenceScheme(schemeKey: string) {
  const llc = boardLlcKb.value || 1024
  const baseIfs = interferers.value.map((c) => ({ ...c }))
  const mkStep = (idx: number, label: string, mutator: (list: CoreInterfererSpec[]) => void): BatchQueuedConfig => {
    const cloned = baseIfs.map((c) => ({ ...c }))
    mutator(cloned)
    return {
      id: `seq_${schemeKey}_${Date.now()}_${idx}`,
      label,
      source_tag: 'SCHEME_SEQ',
      interferers: cloned,
    }
  }

  let seq: BatchQueuedConfig[] = []
  if (schemeKey === 'channel_isolation') {
    const chs = [
      { label: '步骤1 · 仅开启共享缓存写入', prim: 'cache', ws: llc, st: 64, md: 'write' },
      { label: '步骤2 · 仅开启主存连续带宽', prim: 'memory', ws: llc * 2, st: 64, md: 'write' },
      { label: '步骤3 · 仅开启 DRAM 跨行冲突', prim: 'row_buffer', ws: llc * 2, st: 8192, md: 'random' },
      { label: '步骤4 · 仅开启 TLB 跨页表访问', prim: 'tlb', ws: Math.max(2048, llc * 2), st: 4096, md: 'read_write' },
    ]
    seq = chs.map((ch, i) =>
      mkStep(i + 1, ch.label, (list) => {
        list.forEach((ic, cIdx) => {
          ic.enabled = cIdx === 0
          ic.source_mode = 'synthetic'
          ic.primitive = ch.prim
          ic.working_set_kb = ch.ws
          ic.stride_bytes = ch.st
          ic.access_mode = ch.md
          ic.duty_pct = 100
        })
      }),
    )
  } else if (schemeKey === 'core_scaling') {
    seq = [1, 2, 3].map((nCores) =>
      mkStep(nCores, `步骤${nCores} · +${nCores}核并发干扰`, (list) => {
        list.forEach((ic, cIdx) => {
          ic.enabled = cIdx < nCores
          if (ic.primitive === 'real_prog' || ic.primitive === 'shell_cmd') {
            ic.source_mode = 'synthetic'
            ic.primitive = 'cache'
            ic.working_set_kb = llc
            ic.stride_bytes = 64
          }
        })
      }),
    )
  } else if (schemeKey === 'duty_sweep') {
    seq = [25, 50, 75, 100].map((dt, i) =>
      mkStep(i + 1, `步骤${i + 1} · ${dt}% 占空比带宽注入`, (list) => {
        list.forEach((ic) => {
          ic.enabled = true
          ic.source_mode = 'synthetic'
          ic.primitive = 'tim_duty_mixer'
          ic.working_set_kb = llc * 2
          ic.stride_bytes = 64
          ic.access_mode = 'write'
          ic.duty_pct = dt
        })
      }),
    )
  }

  if (seq.length > 0) {
    batchQueue.value = seq
    studioTab.value = 'batch'
    appliedTuneToast.value = `✓ 已载入 ${seq.length} 步顺序测试方案，点击「开始批量测试」即可按序自动执行`
  }
}

function handleApplySavedSchemeFromCard(sc: ContentionSchemeItem) {
  toastJumpLinks.value = [
    { label: '配干扰 →', node: 'cores' },
    { label: '换方案 →', node: 'schemes' },
  ]
  if (sc.scheme_type === 'suite') {
    const cfgs = Array.isArray(sc.payload?.configs) ? sc.payload.configs : []
    if (cfgs.length > 0 && Array.isArray(cfgs[0].interferers)) {
      handleApplySavedSingleScheme({
        name: sc.name,
        rounds: sc.rounds || 6,
        collectPmu: Boolean(sc.collect_pmu),
        interferers: cfgs[0].interferers,
      })
      if (cfgs.length > 1) {
        appliedTuneToast.value = `✓ 已载入套件「${sc.name}」首组配置（共 ${cfgs.length} 组）`
      }
    }
    if (hubNode.value === 'schemes') selectPathNode('rig')
    return
  }
  handleApplySavedSingleScheme({
    name: sc.name,
    rounds: sc.rounds || 6,
    collectPmu: Boolean(sc.collect_pmu),
    victim: sc.payload?.victim,
    interferers: sc.payload?.interferers || [],
    overrideFullCSource: sc.payload?.override_full_c_source,
  })
  if (hubNode.value === 'schemes') selectPathNode('rig')
}

const SUB_TAB_DISPLAY_TITLE: Record<StudioTabKey, string> = {
  manual: '干扰方案中心',
  batch: '批量干扰测试',
  autotune: '最坏干扰搜索与程序库',
  multiboard: '多板协同测试',
  analytics: '执行耗时分布',
  workbook: '历史数据与图表',
  cli: '板端命令行',
}

onMounted(() => {
  if (studioTab.value === 'manual' && (route.query.view || route.query.step)) {
    applyRouteStageQuery(route.query.step, route.query.view, route.query.inspect)
  }
})

function toggleOrJumpParamImpact() {
  if (!showParamImpactCharts.value) {
    showParamImpactCharts.value = true
    setTimeout(() => {
      document.getElementById('param-impact-zone')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }, 40)
  } else {
    showParamImpactCharts.value = false
  }
}

const atlasPrimList = [
  { key: 'cache', label: 'Cache 缓存写替换', wsMult: 1, stride: 64, mode: 'write', duty: 100 },
  { key: 'memory', label: 'Memory 内存带宽流', wsMult: 2, stride: 64, mode: 'write', duty: 100 },
  { key: 'row_buffer', label: 'DRAM 行缓冲冲突', wsMult: 2, stride: 8192, mode: 'random', duty: 100 },
  { key: 'tlb', label: 'TLB 跨页访问', wsMult: 2, stride: 4096, mode: 'read_write', duty: 100 },
  { key: 'ss_ptr_chase', label: '随机指针追逐', wsMult: 1, stride: 64, mode: 'random', duty: 100 },
  { key: 'bus_coherency', label: '缓存一致性原子锁', wsMult: 1, stride: 64, mode: 'read_write', duty: 100 },
  { key: 'tim_duty_mixer', label: '访存占空比调节', wsMult: 2, stride: 64, mode: 'write', duty: 75 },
  { key: 'asm_micro', label: 'ARM64 缓存刷新汇编', wsMult: 1, stride: 64, mode: 'write', duty: 100 },
  { key: 'custom_c', label: '自定义 C 代码', wsMult: 1, stride: 64, mode: 'write', duty: 100 },
]

function toggleCoreVisual(coreId: number) {
  expandedCoreVisuals.value[coreId] = !expandedCoreVisuals.value[coreId]
}

function openAtlasForPrimitive(pKey: string) {
  atlasPrimitiveKey.value = pKey
  showPrimitiveAtlas.value = true
}

// 被测程序与逐核干扰函数的左右对照参考模板（原生内置 @param 代码标签示范）
const victimRefKey = ref<'sliding' | 'ptr' | 'stream'>('sliding')
const victimRefMap: Record<string, { title: string; code: string }> = {
  sliding: {
    title: '标准 2D 滑动窗口局部复用基准 (@param)',
    code: `#define WIN_STEP 64 // @param enum(32,64,128,256) default=64 unit="B" label="滑动步长"
#define NEIGHBOR_OFF 32 // @param [8..128] step=8 unit="B" label="邻域复用偏移"
/* vbuf: 已对齐内存指针, vlen: 字节长度, checksum: 防死代码消除 */
for (size_t i = 0; i + 128 < vlen; i += WIN_STEP) {
    vbuf[i] = (uint8_t)(vbuf[i] + vbuf[i + NEIGHBOR_OFF] + 1);
    checksum += vbuf[i];
}`,
  },
  ptr: {
    title: '跨缓存行间接寻址延迟探针 (@param)',
    code: `#define HASH_PRIME 7919 // @param [131..16381] step=256 label="散列跳步素数"
/* 模拟稀疏指针跳跃访存 */
size_t slots = vlen / 64;
for (size_t s = 0; s < slots; ++s) {
    size_t off = ((s * (size_t)HASH_PRIME) % slots) * 64;
    checksum += vbuf[off];
}`,
  },
  stream: {
    title: '连续大块顺序流读写探针 (@param)',
    code: `#define STREAM_GAIN 3 // @param [1..15] step=1 label="乘加系数"
/* 模拟连续带宽敏感读写流 */
for (size_t i = 0; i + 128 < vlen; i += 64) {
    vbuf[i] = (uint8_t)(vbuf[i + 64] * (uint8_t)STREAM_GAIN + 1u);
    checksum += vbuf[i];
}`,
  },
}

const interfererRefKey = ref<'cache_w' | 'dual_row' | 'ptr_ring' | 'page_walk' | 'asm_civac' | 'asm_llsc'>('cache_w')
const interfererRefMap: Record<string, { title: string; code: string }> = {
  cache_w: {
    title: '缓存行连续脏写驱逐模板 (@param)',
    code: `#define LINE_STEP 64 // @param enum(64,128,256,512) default=64 unit="B" label="脏写步长"
/* buf: 该核独占缓冲区, len: 字节数, sink: 防优化累加器 */
for (size_t i = 0; i < len; i += LINE_STEP) {
    buf[i] = (uint8_t)(buf[i] + 1);
    sink += buf[i];
}`,
  },
  dual_row: {
    title: '双数组同 Bank 跨行交换模板 (@param)',
    code: `#define ROW_GAP 8192 // @param enum(4096,8192,16384,32768) default=8192 unit="B" label="跨行间距"
/* 前后半区双数组跨行交换改写，触发高频行预充电 */
size_t half = len / 2;
for (size_t off = 0; off + 64 < half; off += ROW_GAP) {
    uint8_t tmp = buf[off];
    buf[off] = (uint8_t)(buf[half + off] + 1u);
    buf[half + off] = tmp;
    sink += tmp;
}`,
  },
  ptr_ring: {
    title: '反预取伪随机跨集读写模板',
    code: `/* 伪随机跨步跳跃，规避硬件步长预取器 */
uint32_t r = 0x9E3779B9u;
size_t slots = len / 64;
for (size_t s = 0; s < 2048 && slots > 1; ++s) {
    r ^= r << 13; r ^= r >> 17; r ^= r << 5;
    size_t idx = (r % slots) * 64;
    buf[idx] ^= 0x5Au;
    sink += buf[idx];
}`,
  },
  page_walk: {
    title: '4KiB 跨物理页页表压力模板',
    code: `/* 跨越数百物理页触发高频页表遍历 */
for (size_t off = 0; off + 64 < len; off += 4096) {
    buf[off] ^= 0x3Cu;
    sink += buf[off];
}`,
  },
  asm_civac: {
    title: '[ARM64 ASM] dc civac + dsb ish 强制 PoC 回写',
    code: `/* [PARAM] 步长 64B 置脏后直接发射 ARMv8 dc civac 刷出至全局一致性点 */
for (size_t off = 0; off + 64 <= len; off += 64) {
    uint8_t *ptr = buf + off;
#if defined(__aarch64__)
    uint64_t val = sink + 1ULL;
    __asm__ volatile("str %0, [%1]\\n\\tdc civac, %1\\n\\tdsb ish" : : "r"(val), "r"(ptr) : "memory");
    sink = val;
#else
    __atomic_fetch_add((uint64_t *)ptr, 1ULL, __ATOMIC_SEQ_CST);
#endif
}`,
  },
  asm_llsc: {
    title: '[ARM64 ASM] ldaxr / stlxr 独占监视器总线争用',
    code: `/* [PARAM] ARMv8 LL/SC 独占加载-存储循环，压测窥探过滤器与 bus1 仲裁 */
for (size_t s = 0; s < 512; ++s) {
#if defined(__aarch64__)
    uint64_t tmp_v = 0; uint32_t st_ok = 0;
    __asm__ volatile("1:\\n\\tldaxr %0, [%2]\\n\\tadd %0, %0, #1\\n\\tstlxr %w1, %0, [%2]\\n\\tcbnz %w1, 1b"
        : "=&r"(tmp_v), "=&r"(st_ok) : "r"(&g_shared_coherency[s & 63]) : "memory");
    sink += tmp_v;
#else
    sink += __atomic_fetch_add(&g_shared_coherency[s & 63], 1ULL, __ATOMIC_ACQ_REL);
#endif
}`,
  },
}

function countDiffLines(leftStr: string, rightStr: string): number {
  const a = (leftStr || '').split('\n')
  const b = (rightStr || '').split('\n')
  const n = Math.max(a.length, b.length)
  let diff = 0
  for (let i = 0; i < n; i++) {
    if ((a[i] ?? '') !== (b[i] ?? '')) diff++
  }
  return diff
}

// 运行记录与实时状态
const runs = ref<ContentionRunData[]>([])
const demoRuns = ref<ContentionRunData[]>([])
const selectedRun = ref<ContentionRunData | null>(null)
const launching = ref(false)
const stopping = ref(false)
const errorBanner = ref('')
const showRawLog = ref(false)

let pollTimer: ReturnType<typeof setInterval> | null = null
let previewDebounceTimer: ReturnType<typeof setTimeout> | null = null

watch(
  [victim, interferers, rounds],
  () => {
    if (!showCodeDrawer.value || useCustomFullSource.value) return
    if (previewDebounceTimer) clearTimeout(previewDebounceTimer)
    previewDebounceTimer = setTimeout(() => {
      refreshCodePreview()
    }, 280)
  },
  { deep: true },
)

const currentBoard = computed(() => boards.value.find((b) => b.id === selectedBoardId.value) || null)
const boardCores = computed(() => Math.max(2, Math.min(8, currentBoard.value?.hw_info?.cpu_cores || 4)))
const boardLlcKb = computed(() => currentBoard.value?.hw_info?.llc_kb || 1024)
const highExternalLoad = computed(() => {
  const raw = currentBoard.value?.hw_info?.load_avg || ''
  const load1 = parseFloat(raw.split(/\s+/)[0] || '0')
  return load1 >= 0.8 ? raw : ''
})

const primColorMap: Record<string, string> = {
  cache: '#2f5568',
  memory: '#4b768c',
  row_buffer: '#b8624b',
  tlb: '#675c87',
  ss_ptr_chase: '#87653e',
  bus_coherency: '#3d6d78',
  tim_duty_mixer: '#386b5e',
  asm_micro: '#4b5a6a',
  custom_c: '#386b5e',
  real_prog: '#6b21a8',
  shell_cmd: '#334155',
}

const primShortLabel: Record<string, string> = {
  cache: '共享缓存写入',
  memory: '主存连续带宽',
  row_buffer: 'DRAM 跨行冲突',
  tlb: 'TLB 跨页访问',
  ss_ptr_chase: '随机指针访存',
  bus_coherency: '原子锁总线争用',
  tim_duty_mixer: '占空比混合访存',
  asm_micro: '缓存行强制刷回',
  custom_c: '自定义 C 程序',
  real_prog: '真实被测程序',
  shell_cmd: '板端可执行进程',
}

const SYNTHETIC_PRIM_KEYS = [
  'cache',
  'memory',
  'row_buffer',
  'tlb',
  'ss_ptr_chase',
  'bus_coherency',
  'tim_duty_mixer',
  'asm_micro',
]

const victimCoreId = computed(() =>
  Math.max(0, Math.min(boardCores.value - 1, Number(victim.value.core_id ?? 0))),
)

// ===== 动态意图同步实验命名：实时根据当前受测核程序与激活干扰核生成符合直觉的实验名称 =====
const INTENT_PRIM_SHORT: Record<string, string> = {
  cache: '缓存写入',
  memory: '内存带宽',
  row_buffer: 'DRAM跨行',
  tlb: 'TLB跨页',
  ss_ptr_chase: '随机指针',
  bus_coherency: '原子锁争用',
  tim_duty_mixer: '占空比访存',
  asm_micro: '缓存行刷回',
  custom_c: '自定义程序',
}

const INTENT_VICTIM_TPL_SHORT: Record<string, string> = {
  sliding_window_2d: '二维滑窗',
  pointer_chase_lat: '随机指针访存',
  stream_triad: '连续流读写',
  page_table_walk: '跨页稀疏访存',
  custom_c: '自定义程序',
}

function shortInterfererIntentTag(ic: CoreInterfererSpec): string {
  if (ic.source_mode === 'real' || ic.primitive === 'real_prog' || ic.primitive === 'shell_cmd') {
    if (ic.primitive === 'shell_cmd') {
      const bin = (ic.shell_command || '').trim().split(/\s+/)[0].split('/').pop()
      return bin || '板端进程'
    }
    return (ic.real_prog_label || '真实程序').split(' ')[0]
  }
  if (ic.primitive === 'tim_duty_mixer' && ic.duty_pct && ic.duty_pct !== 100) {
    return `${ic.duty_pct}%占空比`
  }
  return INTENT_PRIM_SHORT[ic.primitive] || ic.primitive
}

const conciseVictimIntentTag = computed(() => {
  if (victim.value.source_mode === 'synthetic') {
    return INTENT_PRIM_SHORT[victim.value.kind] || primShortLabel[victim.value.kind] || victim.value.kind
  }
  if (victim.value.kind === 'shell_cmd') {
    const bin = (victim.value.shell_command || '').trim().split(/\s+/)[0].split('/').pop()
    return bin || '板端程序'
  }
  if (victim.value.kind === 'custom_c') {
    return (importedVictimTitle.value || victim.value.prog_label || '自定义程序').split(' ')[0]
  }
  return INTENT_VICTIM_TPL_SHORT[victim.value.kind] || victim.value.prog_label || victim.value.kind
})

const currentConfigIntentSig = computed(() => {
  const vcid = victimCoreId.value
  const act = interferers.value
    .filter((c) => c.enabled && c.core_id !== vcid)
    .map((c) => `${c.core_id}:${c.source_mode || 'syn'}:${c.primitive}:${c.real_prog_key || ''}:${c.duty_pct || 100}`)
    .join('|')
  return `V${vcid}:${victim.value.source_mode}:${victim.value.kind}:${victim.value.prog_key || ''}:${importedVictimTitle.value}||${act}`
})

const autoIntentRunName = computed(() => {
  const vcid = victimCoreId.value
  const vTag = conciseVictimIntentTag.value
  const act = interferers.value.filter((c) => c.enabled && c.core_id !== vcid)
  if (act.length === 0) {
    return `${vTag}(C${vcid}) · 独立基线`
  }
  if (act.length === 1) {
    return `${vTag}(C${vcid}) × ${shortInterfererIntentTag(act[0])}(C${act[0].core_id})`
  }
  const tags = act.map(shortInterfererIntentTag)
  const uniq = Array.from(new Set(tags))
  if (uniq.length === 1) {
    return `${vTag}(C${vcid}) × ${act.length}核${uniq[0]}`
  }
  return `${vTag}(C${vcid}) × ${act.length}核(${tags.join('+')})`
})

function resyncRunNameToIntent() {
  runNameManuallyEdited.value = false
  schemeNameLock.value = null
  runName.value = autoIntentRunName.value
}

watch(
  [autoIntentRunName, currentConfigIntentSig],
  ([nextAuto, nextSig]) => {
    if (schemeNameLock.value && schemeNameLock.value.sig !== nextSig) {
      schemeNameLock.value = null
    }
    if (!runNameManuallyEdited.value && !schemeNameLock.value) {
      runName.value = nextAuto
    }
  },
  { immediate: true },
)

// 全核共享程序库无框内联多维检索与收藏选择器（提前声明以避免 manualStep immediate watcher 触发 TDZ ReferenceError）
const openLibPickerCoreId = ref<number | null>(null)

// 按当前配置步骤自动折叠左栏不相关的 CPU 核表单与底部通道条
watch(
  manualStep,
  (step) => {
    openLibPickerCoreId.value = null
    topbarMoreOpen.value = false
    if (step === 4) {
      focusedLeftCoreId.value = victimCoreId.value
      leftMetersExpanded.value = false
    } else if (step === 5 || step === 6) {
      const firstBg = interferers.value.find((c) => c.enabled && c.core_id !== victimCoreId.value)
      focusedLeftCoreId.value = firstBg ? firstBg.core_id : null
      leftMetersExpanded.value = step === 6
    } else {
      focusedLeftCoreId.value = null
      leftMetersExpanded.value = false
    }
  },
  { immediate: true },
)

function buildCollapsedCoreSummary(cid: number): { label: string; tip: string } {
  if (cid === victimCoreId.value) {
    const modeTxt = victim.value.source_mode === 'synthetic' ? '合成探针' : '真实被测'
    return {
      label: conciseVictimIntentTag.value,
      tip: `CPU ${cid} (★被测计时核 · ${modeTxt})\n负载: ${conciseVictimIntentTag.value} · ${victim.value.working_set_kb}KiB · ${victim.value.compile_flags || '-O2'}\n点击或按 Alt+E 展开该核详细参数`,
    }
  }
  const ic = interferers.value.find((c) => c.core_id === cid)
  if (!ic || !ic.enabled) {
    return {
      label: '静默空闲',
      tip: `CPU ${cid}: 当前未启用干扰\n勾选复选框可启用，点击或按 Alt+E 展开配置`,
    }
  }
  const tag = shortInterfererIntentTag(ic)
  return {
    label: tag,
    tip: `CPU ${cid} (并发干扰核)\n负载: ${tag} · ${ic.working_set_kb}KiB / +${ic.stride_bytes}B / ${(ic.access_mode || 'write').toUpperCase()} / ${ic.duty_pct ?? 100}%\n点击或按 Alt+E 展开该核详细参数`,
  }
}
const physicalCoreIds = computed(() =>
  Array.from({ length: boardCores.value }, (_, idx) => idx),
)
const victimIsSyntheticMode = computed(
  () => victim.value.source_mode === 'synthetic' || SYNTHETIC_PRIM_KEYS.includes(victim.value.kind),
)

function isInterfererRealMode(ic: CoreInterfererSpec | undefined | null): boolean {
  if (!ic) return false
  return ic.source_mode === 'real' || ic.primitive === 'real_prog' || ic.primitive === 'shell_cmd'
}

function getInterfererForCore(cid: number): CoreInterfererSpec | undefined {
  return interferers.value.find((c) => c.core_id === cid)
}

const studioParamHighlightValues = computed(() => {
  const vals: Array<number | string> = [
    victim.value.working_set_kb,
    victim.value.working_set_kb * 1024,
    victim.value.iterations,
    rounds.value,
    ...Object.values(victim.value.tag_params || {}),
  ]
  for (const ic of interferers.value) {
    vals.push(
      ic.working_set_kb,
      ic.working_set_kb * 1024,
      ic.stride_bytes,
      ic.duty_pct || 100,
      ...Object.values(ic.tag_params || {}),
    )
  }
  return vals
})

const firstActiveCoRunnerPrim = computed(() => {
  const act = interferers.value.find((c) => c.enabled)
  return act?.primitive || 'row_buffer'
})

function handleApplyVictimFromLibrary(payload: {
  key?: string
  name: string
  cCode: string
  workingSetKb: number
  iterations: number
  compileFlags?: string
  tagParams: Record<string, number | string>
}) {
  victim.value.source_mode = 'real'
  victim.value.kind = 'custom_c'
  victim.value.prog_key = payload.key || ''
  const shortName = payload.name.split(' ')[0]
  victim.value.prog_label = shortName
  victim.value.custom_c_code = payload.cCode
  victim.value.working_set_kb = payload.workingSetKb
  victim.value.iterations = payload.iterations
  victim.value.compile_flags = payload.compileFlags || '-O2'
  victim.value.tag_params = { ...payload.tagParams }
  expandedCoreVisuals.value[victimCoreId.value] = true
  studioTab.value = 'manual'
  if (payload.key) quickLibImportKey.value = payload.key
  importedVictimTitle.value = shortName
  schemeNameLock.value = null
  toastJumpLinks.value =
    hubNode.value === 'victim'
      ? [
          { label: '回实验台 →', node: 'rig' },
          { label: '配干扰 →', node: 'cores' },
        ]
      : [{ label: '配干扰 →', node: 'cores' }]
  appliedTuneToast.value = `✓ 已选真实程序「${shortName}」载入 ★CPU ${victimCoreId.value}`
}

// 全核共享程序库无框内联多维检索与收藏选择器（支持任意 CPU 作为被测或干扰时直接选程序！）
const showCpu0LibPicker = computed({
  get: () => openLibPickerCoreId.value === victimCoreId.value,
  set: (v: boolean) => {
    openLibPickerCoreId.value = v ? victimCoreId.value : null
  },
})
const cpu0LibQuery = ref('')
const cpu0OnlyFavs = ref(false)
const cpu0ResFilter = ref('')
const cpu0CompatPreset = ref<CompatFilterPreset>('')

const studioFavCount = computed(() => cLibraryPrograms.value.filter((p) => p.is_favorite).length)
const studioVerifiedCount = computed(
  () => cLibraryPrograms.value.filter((p) => matchesCompatPreset(p, 'verified')).length,
)
const cpu0FilteredLibrary = computed(() =>
  filterAndSortPrograms(cLibraryPrograms.value, {
    query: cpu0LibQuery.value,
    onlyFavorites: cpu0OnlyFavs.value,
    sharedResource: cpu0ResFilter.value,
    compatPreset: cpu0CompatPreset.value,
    favoritesFirst: true,
  }),
)

const activeCpu0LibItem = computed(
  () => cLibraryPrograms.value.find((p) => p.key === quickLibImportKey.value) || null,
)

const cpu0ActiveTagSummary = computed(() => {
  if (activeCpu0LibItem.value && victim.value.kind === 'custom_c') {
    const m = resolveProgramMeta(activeCpu0LibItem.value)
    return {
      prog: activeCpu0LibItem.value,
      author: m.author,
      progType: m.progType,
      paramLabel: `@${parseCodeParamTags(victim.value.custom_c_code || '').length}参`,
      sharedResources: m.sharedResources,
    }
  }
  const tplMetaMap: Record<string, { author: string; progType: string; res: string[] }> = {
    sliding_window_2d: { author: '内置模板', progType: '2D 滑窗计算型', res: ['Shared LLC', '总线一致性'] },
    pointer_chase_lat: { author: '内置模板', progType: '随机指针追踪型', res: ['DRAM 行缓冲', 'Shared LLC'] },
    stream_triad: { author: '内置模板', progType: '顺序带宽流密集型', res: ['主存带宽', 'Shared LLC'] },
    page_table_walk: { author: '内置模板', progType: '跨页随机探测型', res: ['dTLB 页表', 'DRAM 行缓冲'] },
    cache: { author: '合成程序', progType: '共享缓存循环微基准', res: ['Shared LLC', '脏行回写'] },
    row_buffer: { author: '合成程序', progType: 'DRAM 跨行冲突微基准', res: ['DRAM 行缓冲', '主存带宽'] },
    tlb: { author: '合成程序', progType: 'TLB 跨页跳跃微基准', res: ['dTLB 页表', 'DRAM 行缓冲'] },
    ss_ptr_chase: { author: '合成程序', progType: '反预取随机指针微基准', res: ['Shared LLC', 'DRAM 行缓冲'] },
    memory: { author: '合成程序', progType: '超缓存连续带宽微基准', res: ['主存带宽', 'Shared LLC'] },
    bus_coherency: { author: '合成程序', progType: '跨核原子锁一致性微基准', res: ['总线一致性', 'Shared LLC'] },
    tim_duty_mixer: { author: '合成程序', progType: '受控占空比混合微基准', res: ['主存带宽', 'DRAM 行缓冲'] },
    asm_micro: { author: '合成程序', progType: 'ARM64 缓存行强制刷回', res: ['总线一致性', 'Shared LLC'] },
    custom_c: { author: '用户定制', progType: '自定义 C 片段', res: ['Shared LLC'] },
    shell_cmd: { author: '板端目标', progType: '板端可执行程序', res: ['Shared LLC', '主存带宽'] },
  }
  const tm = tplMetaMap[victim.value.kind] || { author: '内置模板', progType: '受测负载', res: ['Shared LLC'] }
  const pCnt = victim.value.kind === 'custom_c' ? parseCodeParamTags(victim.value.custom_c_code || '').length : 0
  return {
    prog: null,
    author: tm.author,
    progType: tm.progType,
    paramLabel: pCnt > 0 ? `@${pCnt}参` : '2项基础参数',
    sharedResources: tm.res,
  }
})

function loadLibraryProgramOntoInterferer(ic: CoreInterfererSpec, prog: CProgramLibraryItem) {
  ic.enabled = true
  ic.source_mode = 'real'
  const shortName = prog.name.split(' ')[0]
  ic.real_prog_key = prog.key
  ic.real_prog_label = shortName
  if (prog.c_code) {
    const tags = parseCodeParamTags(prog.c_code)
    ic.primitive = 'real_prog'
    ic.custom_c_code = prog.c_code
    ic.working_set_kb = prog.working_set_kb || boardLlcKb.value
    ic.tag_params = buildDefaultTagValues(tags)
  } else if (prog.board_path) {
    ic.primitive = 'shell_cmd'
    ic.shell_command = `${prog.board_path} ${prog.run_args || ''}`.trim()
  }
}

function pickLibraryProgramForCore(cid: number, prog: CProgramLibraryItem) {
  if (cid === victimCoreId.value) {
    quickLibImportKey.value = prog.key
    onQuickImportCLibraryToCpu0()
  } else {
    const ic = getInterfererForCore(cid)
    if (ic) {
      loadLibraryProgramOntoInterferer(ic, prog)
      appliedTuneToast.value = `✓ 已将真实基准程序「${prog.name.split(' ')[0]}」作为并发干扰注入源载入 CPU ${cid}`
    }
  }
  openLibPickerCoreId.value = null
}

function pickCpu0LibraryProgram(prog: CProgramLibraryItem) {
  pickLibraryProgramForCore(victimCoreId.value, prog)
}

function toggleLibPickerForCore(cid: number) {
  openLibPickerCoreId.value = openLibPickerCoreId.value === cid ? null : cid
}

function onInterfererRealSelectChange(ic: CoreInterfererSpec, selectedKey: string) {
  if (selectedKey === '__shell__') {
    ic.source_mode = 'real'
    ic.primitive = 'shell_cmd'
    ic.real_prog_key = ''
    ic.real_prog_label = '板端进程'
    if (!ic.shell_command) ic.shell_command = '/bin/true'
    return
  }
  const prog = cLibraryPrograms.value.find((p) => p.key === selectedKey)
  if (prog) {
    loadLibraryProgramOntoInterferer(ic, prog)
  }
}

function applyVictimSyntheticProbe(primKey: string) {
  const sp = getPrimitiveParamSpec(primKey, boardLlcKb.value)
  victim.value.source_mode = 'synthetic'
  victim.value.kind = primKey
  victim.value.prog_key = ''
  victim.value.prog_label = primShortLabel[primKey] || primKey
  importedVictimTitle.value = ''
  victim.value.working_set_kb = sp.wsDefault
  victim.value.stride_bytes = sp.strideDefault
  victim.value.access_mode = sp.modeDefault
  victim.value.duty_pct = sp.dutyDefault
  victim.value.iterations = primKey === 'tlb' || primKey === 'bus_coherency' ? 4 : 8
  schemeNameLock.value = null
  toastJumpLinks.value =
    hubNode.value === 'victim'
      ? [
          { label: '回实验台 →', node: 'rig' },
          { label: '配干扰 →', node: 'cores' },
        ]
      : [{ label: '配干扰 →', node: 'cores' }]
  appliedTuneToast.value = `✓ 已选合成程序「${primShortLabel[primKey] || primKey}」载入 ★CPU ${victimCoreId.value}`
}

function setVictimCore(targetCid: number) {
  const n = boardCores.value
  if (targetCid < 0 || targetCid >= n || targetCid === victimCoreId.value) return
  const oldCid = victimCoreId.value
  const prevOnTarget = interferers.value.find((c) => c.core_id === targetCid)
  const rebuilt: CoreInterfererSpec[] = []
  for (let cid = 0; cid < n; cid++) {
    if (cid === targetCid) continue
    if (cid === oldCid) {
      if (prevOnTarget) {
        rebuilt.push({ ...JSON.parse(JSON.stringify(prevOnTarget)), core_id: oldCid })
      } else {
        rebuilt.push(buildDefaultInterferers(n, boardLlcKb.value, targetCid)[0])
      }
    } else {
      const keep = interferers.value.find((c) => c.core_id === cid)
      if (keep) rebuilt.push(keep)
    }
  }
  interferers.value = rebuilt.sort((a, b) => a.core_id - b.core_id)
  victim.value.core_id = targetCid
  if (inspectedCoreId.value === oldCid) {
    inspectedCoreId.value = targetCid
  }
  appliedTuneToast.value = `✓ 已将 ★被测计时核迁移至 CPU ${targetCid}（CPU ${oldCid} 已自动转为后台干扰核）`
}

function toggleCoreEnabledById(cid: number) {
  if (cid === victimCoreId.value) return
  const ic = getInterfererForCore(cid)
  if (ic) ic.enabled = !ic.enabled
}

function setCoreSourceMode(cid: number, sourceMode: 'real' | 'synthetic') {
  if (cid === victimCoreId.value) {
    if (sourceMode === 'synthetic') {
      if (!SYNTHETIC_PRIM_KEYS.includes(victim.value.kind)) {
        applyVictimSyntheticProbe('ss_ptr_chase')
      } else {
        victim.value.source_mode = 'synthetic'
      }
      appliedTuneToast.value = `✓ ★CPU ${cid} 被测核已切换为「合成原语探针」模式 (${victim.value.kind})`
    } else {
      victim.value.source_mode = 'real'
      if (SYNTHETIC_PRIM_KEYS.includes(victim.value.kind)) {
        if (quickLibImportKey.value && cLibraryPrograms.value.some((p) => p.key === quickLibImportKey.value)) {
          onQuickImportCLibraryToCpu0()
        } else if (cLibraryPrograms.value.length > 0) {
          quickLibImportKey.value = cLibraryPrograms.value[0].key
          onQuickImportCLibraryToCpu0()
        } else {
          victim.value.kind = 'sliding_window_2d'
          onVictimKindChange()
        }
      }
      appliedTuneToast.value = `✓ ★CPU ${cid} 被测核已切换为「真实基准程序」模式`
    }
    return
  }

  const ic = getInterfererForCore(cid)
  if (!ic) return
  ic.enabled = true
  ic.source_mode = sourceMode
  if (sourceMode === 'real') {
    if (ic.primitive !== 'real_prog' && ic.primitive !== 'shell_cmd') {
      const pool = cLibraryPrograms.value
      if (pool.length > 0) {
        const prog = pool[cid % pool.length]
        loadLibraryProgramOntoInterferer(ic, prog)
      } else {
        ic.primitive = 'real_prog'
        ic.real_prog_label = 'sliding_win'
      }
    }
    appliedTuneToast.value = `✓ CPU ${cid} 干扰核已切换为「真实程序并发共运行」(${ic.real_prog_label || '真实程序'})`
  } else {
    if (ic.primitive === 'real_prog' || ic.primitive === 'shell_cmd') {
      const fallbackPrims = ['cache', 'row_buffer', 'tlb', 'memory']
      ic.primitive = fallbackPrims[cid % fallbackPrims.length]
      applyCoreRecommended(ic)
    }
    appliedTuneToast.value = `✓ CPU ${cid} 干扰核已切换为「合成干扰原语」(${ic.primitive})`
  }
}

function handleApplyRoleTemplate(
  tplKey: 'std_1v3i' | 'unsat_1v1i' | 'unsat_1v2i' | 'cpu2_victim' | 'swap_v_i',
) {
  if (tplKey === 'std_1v3i') {
    setVictimCore(0)
    interferers.value.forEach((ic) => {
      ic.enabled = true
    })
    appliedTuneToast.value = '✓ 已设置：CPU 0 被测 + 其余全部核心并发干扰'
  } else if (tplKey === 'unsat_1v1i') {
    interferers.value.forEach((ic, idx) => {
      ic.enabled = idx === 0
    })
    appliedTuneToast.value = `✓ 已设置：1被测 (CPU ${victimCoreId.value}) + 1干扰单通道隔离模式`
  } else if (tplKey === 'unsat_1v2i') {
    interferers.value.forEach((ic, idx) => {
      ic.enabled = idx < 2
    })
    appliedTuneToast.value = `✓ 已设置：1被测 (CPU ${victimCoreId.value}) + 2干扰未饱和高区分度模式`
  } else if (tplKey === 'cpu2_victim') {
    const target = Math.min(2, boardCores.value - 1)
    setVictimCore(target)
    interferers.value.forEach((ic) => {
      ic.enabled = true
    })
  } else if (tplKey === 'swap_v_i') {
    const partner = interferers.value.find((c) => c.enabled) || interferers.value[0]
    if (!partner) return
    const oldVic = JSON.parse(JSON.stringify(victim.value)) as VictimWorkloadSpec
    const oldVicCid = victimCoreId.value
    const oldVicEffectiveC = victimEffectiveCode.value
    const oldVicTitle = importedVictimTitle.value || victimShortDisplay.value
    const partnerSnap = JSON.parse(JSON.stringify(partner)) as CoreInterfererSpec
    const newVicCid = partnerSnap.core_id

    // 1) 原 partner 晋升为新的被测核
    if (isInterfererRealMode(partnerSnap)) {
      victim.value = {
        ...victim.value,
        core_id: newVicCid,
        source_mode: 'real',
        kind: partnerSnap.primitive === 'shell_cmd' ? 'shell_cmd' : 'custom_c',
        prog_key: partnerSnap.real_prog_key || '',
        prog_label: partnerSnap.real_prog_label || '真实程序',
        working_set_kb: partnerSnap.working_set_kb || boardLlcKb.value,
        iterations: 6,
        custom_c_code: partnerSnap.custom_c_code || victim.value.custom_c_code,
        shell_command: partnerSnap.shell_command || '',
        tag_params: { ...(partnerSnap.tag_params || {}) },
      }
      importedVictimTitle.value = partnerSnap.real_prog_label || '真实程序'
      if (partnerSnap.real_prog_key) quickLibImportKey.value = partnerSnap.real_prog_key
    } else {
      victim.value = {
        ...victim.value,
        core_id: newVicCid,
        source_mode: 'synthetic',
        kind: partnerSnap.primitive === 'custom_c' ? 'custom_c' : partnerSnap.primitive,
        prog_key: '',
        prog_label: primShortLabel[partnerSnap.primitive] || partnerSnap.primitive,
        working_set_kb: partnerSnap.working_set_kb || boardLlcKb.value,
        stride_bytes: partnerSnap.stride_bytes || 64,
        access_mode: partnerSnap.access_mode || 'write',
        duty_pct: partnerSnap.duty_pct ?? 100,
        iterations: 8,
        custom_c_code: partnerSnap.custom_c_code || victim.value.custom_c_code,
      }
      importedVictimTitle.value = ''
    }

    // 2) 原被测核降为 oldVicCid 上的干扰注入核并保留其原有真实/合成负载
    const demotedIf: CoreInterfererSpec =
      oldVic.source_mode === 'synthetic' || SYNTHETIC_PRIM_KEYS.includes(oldVic.kind)
        ? {
            core_id: oldVicCid,
            enabled: true,
            source_mode: 'synthetic',
            primitive: SYNTHETIC_PRIM_KEYS.includes(oldVic.kind) ? oldVic.kind : 'cache',
            working_set_kb: oldVic.working_set_kb || boardLlcKb.value,
            stride_bytes: oldVic.stride_bytes || 64,
            access_mode: oldVic.access_mode || 'write',
            duty_pct: oldVic.duty_pct ?? 100,
            custom_c_code: oldVic.custom_c_code || partnerSnap.custom_c_code,
            tag_params: { ...(oldVic.tag_params || {}) },
          }
        : {
            core_id: oldVicCid,
            enabled: true,
            source_mode: 'real',
            primitive: oldVic.kind === 'shell_cmd' ? 'shell_cmd' : 'real_prog',
            working_set_kb: oldVic.working_set_kb || boardLlcKb.value,
            stride_bytes: 64,
            access_mode: 'write',
            duty_pct: 100,
            real_prog_key: oldVic.prog_key || quickLibImportKey.value || '',
            real_prog_label: oldVicTitle,
            custom_c_code: oldVicEffectiveC,
            shell_command: oldVic.shell_command || '',
            tag_params: { ...(oldVic.tag_params || {}) },
          }

    interferers.value = interferers.value
      .map((c) => (c.core_id === newVicCid ? demotedIf : c))
      .sort((a, b) => a.core_id - b.core_id)

    appliedTuneToast.value = `✓ 已互换角色与负载：★CPU ${newVicCid} 现为被测核，CPU ${oldVicCid} 现作为并发干扰核运行原被测负载`
  }
}

function handleApplyFramework(
  fwKey: 'mucotest' | 'tim' | 'polyrhythm' | 'slow_steady' | 'real_corun',
) {
  frameworkProfile.value = fwKey
  const llc = boardLlcKb.value || 1024
  if (fwKey === 'mucotest') {
    rounds.value = 6
    const triad = [
      { prim: 'cache', ws: llc, st: 64, md: 'write', dt: 100 },
      { prim: 'row_buffer', ws: llc * 2, st: 8192, md: 'random', dt: 100 },
      { prim: 'tlb', ws: Math.max(2048, llc * 2), st: 4096, md: 'read_write', dt: 100 },
    ]
    interferers.value.forEach((ic, idx) => {
      const t = triad[idx % triad.length]
      ic.enabled = true
      ic.source_mode = 'synthetic'
      ic.primitive = t.prim
      ic.working_set_kb = t.ws
      ic.stride_bytes = t.st
      ic.access_mode = t.md
      ic.duty_pct = t.dt
    })
    schemeNameLock.value = null
    appliedTuneToast.value = '✓ 已套用多通道异构混合干扰：缓存写入 + DRAM跨行 + TLB跨页 · 6轮配对检验'
  } else if (fwKey === 'tim') {
    rounds.value = 6
    interferers.value.forEach((ic, idx) => {
      ic.source_mode = 'synthetic'
      if (idx === 0) {
        ic.enabled = true
        ic.primitive = 'tim_duty_mixer'
        ic.working_set_kb = llc * 2
        ic.stride_bytes = 64
        ic.access_mode = 'write'
        ic.duty_pct = 75
      } else if (idx === 1) {
        ic.enabled = true
        ic.primitive = 'bus_coherency'
        ic.working_set_kb = Math.max(256, Math.round(llc * 0.5))
        ic.stride_bytes = 64
        ic.access_mode = 'read_write'
        ic.duty_pct = 75
      } else {
        ic.enabled = false
      }
    })
    schemeNameLock.value = null
    appliedTuneToast.value = '✓ 已套用单通道隔离与占空比测试：75% 占空比混合访存 + 原子锁争用 + 空闲核防堵死'
  } else if (fwKey === 'polyrhythm') {
    rounds.value = 6
    interferers.value.forEach((ic) => {
      ic.enabled = true
      ic.source_mode = 'synthetic'
      ic.primitive = 'row_buffer'
      ic.working_set_kb = llc * 2
      ic.stride_bytes = 8192
      ic.access_mode = 'random'
      ic.duty_pct = 100
    })
    schemeNameLock.value = null
    appliedTuneToast.value = '✓ 已套用全核同构满载极限压测：全后台核 100% DRAM 跨行冲突冲击最坏耗时上界'
  } else if (fwKey === 'slow_steady') {
    rounds.value = 10
    interferers.value.forEach((ic, idx) => {
      ic.enabled = true
      ic.source_mode = 'synthetic'
      ic.primitive = idx < 2 ? 'ss_ptr_chase' : 'bus_coherency'
      ic.working_set_kb = idx === 0 ? llc * 2 : llc
      ic.stride_bytes = 64
      ic.access_mode = idx === 0 ? 'random' : 'read_write'
      ic.duty_pct = 100
    })
    schemeNameLock.value = null
    appliedTuneToast.value = '✓ 已套用随机指针与长尾延迟测试：随机单环链表访存 + 10 轮采样检验 P95 置信区间'
  } else if (fwKey === 'real_corun') {
    rounds.value = 6
    const lib = cLibraryPrograms.value
    if (lib.length > 0) {
      const vicProg = lib.find((p) => p.key === 'builtin:disparity_sad') || lib[0]
      pickLibraryProgramForCore(victimCoreId.value, vicProg)
      const bgKeys = ['builtin:wal_page_commit', 'builtin:bfs_csr_traverse', 'builtin:packet_dma_stream']
      interferers.value.forEach((ic, idx) => {
        const bgProg = lib.find((p) => p.key === bgKeys[idx % bgKeys.length]) || lib[(idx + 1) % lib.length]
        loadLibraryProgramOntoInterferer(ic, bgProg)
      })
    }
    schemeNameLock.value = null
    appliedTuneToast.value = '✓ 已套用真实多任务混部模式：被测核与全部并发干扰核均运行真实 C 基准程序'
  }
}

function handleInjectInterfererPrim(payload: { primKey: string; scope: 'one' | 'all' }) {
  if (payload.scope === 'all') {
    interferers.value.forEach((ic) => {
      ic.enabled = true
      ic.source_mode = 'synthetic'
      ic.primitive = payload.primKey
      applyCoreRecommended(ic)
    })
    appliedTuneToast.value = `✓ 已将全部干扰核设为合成原语「${primShortLabel[payload.primKey] || payload.primKey}」`
  } else {
    const target =
      interferers.value.find((c) => !c.enabled) ||
      interferers.value[0]
    if (target) {
      target.enabled = true
      target.source_mode = 'synthetic'
      target.primitive = payload.primKey
      applyCoreRecommended(target)
      appliedTuneToast.value = `✓ 已在 CPU ${target.core_id} 注入合成干扰原语「${primShortLabel[payload.primKey] || payload.primKey}」`
    }
  }
}

function handleInjectInterfererReal(payload: { progKey: string; scope: 'one' | 'all' }) {
  const prog = cLibraryPrograms.value.find((p) => p.key === payload.progKey)
  if (!prog) return
  if (payload.scope === 'all') {
    interferers.value.forEach((ic) => {
      loadLibraryProgramOntoInterferer(ic, prog)
    })
    appliedTuneToast.value = `✓ 已将全部干扰核设为真实并发程序「${prog.name.split(' ')[0]}」`
  } else {
    const target =
      interferers.value.find((c) => !c.enabled) ||
      interferers.value.find((c) => !isInterfererRealMode(c)) ||
      interferers.value[0]
    if (target) {
      loadLibraryProgramOntoInterferer(target, prog)
      appliedTuneToast.value = `✓ 已在 CPU ${target.core_id} 注入真实并发干扰程序「${prog.name.split(' ')[0]}」`
    }
  }
}

function handleApplyParamScale(payload: { param: 'ws' | 'stride' | 'duty' | 'mode'; value: number | string }) {
  let count = 0
  interferers.value.forEach((ic) => {
    if (!ic.enabled) return
    if (payload.param === 'ws') {
      ic.working_set_kb = Number(payload.value)
      count++
    } else if (!isInterfererRealMode(ic)) {
      if (payload.param === 'stride') ic.stride_bytes = Number(payload.value)
      else if (payload.param === 'duty') ic.duty_pct = Number(payload.value)
      else if (payload.param === 'mode') ic.access_mode = String(payload.value)
      count++
    }
  })
  if (count === 0 && interferers.value[0]) {
    interferers.value[0].enabled = true
    if (payload.param === 'ws') interferers.value[0].working_set_kb = Number(payload.value)
    else if (payload.param === 'stride') interferers.value[0].stride_bytes = Number(payload.value)
    else if (payload.param === 'duty') interferers.value[0].duty_pct = Number(payload.value)
    else if (payload.param === 'mode') interferers.value[0].access_mode = String(payload.value)
  }
  appliedTuneToast.value = `✓ 已按标尺同步激活干扰核参数 (${payload.param.toUpperCase()} = ${payload.value})`
}

// 从任意受测程序一键跳转至程序库左右对照编辑器（并支持保存后一键返回原工作面）
const pendingEditProgKey = ref<string>('')
const editReturnFromTab = ref<StudioTabKey | null>(null)

const editReturnTabLabel = computed(() => {
  if (editReturnFromTab.value === 'manual') return '逐核实测'
  if (editReturnFromTab.value === 'batch') return '批量扫描'
  return ''
})

function resolveCurrentCpu0LibraryKey(): string {
  if (quickLibImportKey.value && cLibraryPrograms.value.some((p) => p.key === quickLibImportKey.value)) {
    return quickLibImportKey.value
  }
  const tplToLibMap: Record<string, string> = {
    sliding_window_2d: 'builtin:disparity_sad',
    pointer_chase_lat: 'builtin:bfs_csr_traverse',
    stream_triad: 'builtin:packet_dma_stream',
    page_table_walk: 'builtin:hash_page_probe',
  }
  return tplToLibMap[victim.value.kind] || cLibraryPrograms.value[0]?.key || '__new__'
}

function jumpToEditProgramInLibrary(progKey?: string) {
  const targetKey = progKey || resolveCurrentCpu0LibraryKey()
  if (studioTab.value !== 'autotune') {
    editReturnFromTab.value = studioTab.value
  }
  showCpu0LibPicker.value = false
  pendingEditProgKey.value = targetKey
  studioTab.value = 'autotune'
  router.replace({ path: '/contention', query: { tab: 'autotune' } })
}

function editCpu0CodeOnRightStage() {
  if (victim.value.kind !== 'custom_c' && victim.value.kind !== 'shell_cmd') {
    const code = victimEffectiveCode.value
    if (code) victim.value.custom_c_code = code
    victim.value.kind = 'custom_c'
  }
  openCodeStageForCore(0)
}

function handleReturnFromProgramEdit(savedProgram?: CProgramLibraryItem) {
  contentionApi
    .listCLibrary(selectedBoardId.value || undefined)
    .then((r) => {
      cLibraryPrograms.value = r.data.programs || []
      if (savedProgram) {
        const latest = cLibraryPrograms.value.find((x) => x.key === savedProgram.key) || savedProgram
        if (editReturnFromTab.value === 'manual' && latest.c_code) {
          quickLibImportKey.value = latest.key
          onQuickImportCLibraryToCpu0()
        }
      }
    })
    .catch(() => {})

  const backTab = editReturnFromTab.value || 'manual'
  editReturnFromTab.value = null
  studioTab.value = backTab
  router.replace({
    path: '/contention',
    query: backTab === 'manual' ? {} : { tab: backTab },
  })
}

async function toggleStudioProgFavorite(prog: CProgramLibraryItem) {
  const prev = Boolean(prog.is_favorite)
  const next = !prev
  prog.is_favorite = next
  try {
    const res = await contentionApi.toggleCProgramFavorite(prog.key, next)
    const favSet = new Set(res.data.favorite_keys || [])
    cLibraryPrograms.value.forEach((item) => {
      item.is_favorite = favSet.has(item.key)
    })
  } catch (err: any) {
    prog.is_favorite = prev
    errorBanner.value = `更新程序收藏失败：${err.response?.data?.detail || err.message}`
  }
}

watch(studioTab, (tab) => {
  if (tab === 'manual') {
    contentionApi
      .listCLibrary(selectedBoardId.value || undefined)
      .then((r) => {
        cLibraryPrograms.value = r.data.programs || []
      })
      .catch(() => {})
  }
})

function onQuickImportCLibraryToCpu0() {
  const prog = cLibraryPrograms.value.find((p) => p.key === quickLibImportKey.value)
  if (!prog) return
  if (prog.c_code) {
    const tags = parseCodeParamTags(prog.c_code)
    handleApplyVictimFromLibrary({
      key: prog.key,
      name: prog.name,
      cCode: prog.c_code,
      workingSetKb: prog.working_set_kb,
      iterations: prog.default_iters,
      compileFlags: prog.compile_flags || '-O2',
      tagParams: buildDefaultTagValues(tags),
    })
  } else if (prog.board_path) {
    victim.value.kind = 'shell_cmd'
    victim.value.shell_command = `${prog.board_path} ${prog.run_args || ''}`.trim()
    appliedTuneToast.value = `已载入板端程序「${prog.name}」至 CPU 0`
  }
}

function insertTagLineToVictim(line: string) {
  const cur = victim.value.custom_c_code || ''
  victim.value.custom_c_code = cur.trim() ? `${line}\n${cur}` : line
}

function insertTagLineToInterferer(ic: CoreInterfererSpec, line: string) {
  const cur = ic.custom_c_code || ''
  ic.custom_c_code = cur.trim() ? `${line}\n${cur}` : line
}

const victimEffectiveCode = computed(() => {
  if (victim.value.kind === 'custom_c') return victim.value.custom_c_code
  if (victim.value.source_mode === 'synthetic' || SYNTHETIC_PRIM_KEYS.includes(victim.value.kind)) {
    return synthesizePrimitiveCCode(victim.value.kind, {
      workingSetKb: victim.value.working_set_kb,
      strideBytes: victim.value.stride_bytes,
      accessMode: victim.value.access_mode,
      dutyPct: victim.value.duty_pct,
      iterations: victim.value.iterations,
    })
  }
  if (victim.value.kind === 'sliding_window_2d') {
    return `size_t width = 256, rows = (vlen / 2) / width;
for (size_t r = 1; r + 2 < rows; ++r) {
    for (size_t c = 1; c + 16 < width; c += 2) {
        vbuf[r * width + c] ^= vbuf[(r - 1) * width + c + 4];
        checksum += vbuf[r * width + c];
    }
}`
  }
  if (victim.value.kind === 'pointer_chase_lat') {
    return `uint32_t *adj = (uint32_t *)vbuf;
size_t slots = vlen / 64;
uint32_t cur = 0;
for (size_t step = 0; step < slots; ++step) {
    cur = adj[(cur * 16) % (vlen / 4)]; // 随机单环跨缓存行解引用
    checksum += cur;
}`
  }
  if (victim.value.kind === 'page_table_walk') {
    return `for (size_t off = 0; off + 64 < vlen; off += 4096) {
    vbuf[off] = (uint8_t)(vbuf[off] + 1u);
    checksum += vbuf[off];
}`
  }
  return `for (size_t i = 0; i + 128 < vlen; i += 64) {
    vbuf[i] = (uint8_t)(vbuf[i + 64] * 3u + 1u);
    checksum += vbuf[i];
}`
})

const allActiveCoresExpanded = computed(() => {
  const active = interferers.value.filter((c) => c.enabled)
  return active.length > 0 && active.every((c) => Boolean(expandedCoreVisuals.value[c.core_id]))
})

function toggleAllCoreVisuals() {
  const target = !allActiveCoresExpanded.value
  expandedCoreVisuals.value[0] = target
  interferers.value.forEach((c) => {
    if (c.enabled) expandedCoreVisuals.value[c.core_id] = target
  })
}

function applyAtlasToCore(coreId: number) {
  const item = interferers.value.find((c) => c.core_id === coreId)
  const tpl = atlasPrimList.find((a) => a.key === atlasPrimitiveKey.value)
  if (!item || !tpl) return
  item.enabled = true
  item.primitive = tpl.key
  item.working_set_kb = Math.max(64, Math.round(boardLlcKb.value * tpl.wsMult))
  item.stride_bytes = tpl.stride
  item.access_mode = tpl.mode
  item.duty_pct = tpl.duty
  expandedCoreVisuals.value[coreId] = true
}

// 当前激活了哪些片上共享硬件通道 + 逐核访存路径与四层实时资源使用率（随左侧参数实时联动，区分五级资源使用强度）
type HwLayerKey = 'tlb' | 'llc' | 'bus' | 'dram'
type UsageDegreeTier = 't1' | 't2' | 't3' | 't4' | 't5'

function tierOfUsagePct(pct: number) {
  if (pct >= 80) {
    return {
      level: 't5' as UsageDegreeTier,
      levelText: '重度饱和',
      barColor: '#a84a38',
      boxFill: '#faf1ef',
      boxStroke: '#a84a38',
      strokeW: 2.0,
      dash: 'none',
      textColor: '#8c3727',
    }
  }
  if (pct >= 60) {
    return {
      level: 't4' as UsageDegreeTier,
      levelText: '高度争用',
      barColor: '#b3823e',
      boxFill: '#faf5ec',
      boxStroke: '#b3823e',
      strokeW: 1.7,
      dash: 'none',
      textColor: '#875d21',
    }
  }
  if (pct >= 35) {
    return {
      level: 't3' as UsageDegreeTier,
      levelText: '中度使用',
      barColor: '#2f5568',
      boxFill: '#edf2f7',
      boxStroke: '#2f5568',
      strokeW: 1.45,
      dash: 'none',
      textColor: '#244354',
    }
  }
  if (pct >= 15) {
    return {
      level: 't2' as UsageDegreeTier,
      levelText: '轻度使用',
      barColor: '#6c8ca1',
      boxFill: '#f4f7fa',
      boxStroke: '#93aab9',
      strokeW: 1.2,
      dash: 'none',
      textColor: '#476275',
    }
  }
  return {
    level: 't1' as UsageDegreeTier,
    levelText: '微弱空闲',
    barColor: '#94a3b8',
    boxFill: '#f9fbfd',
    boxStroke: '#cbd5e1',
    strokeW: 1.0,
    dash: '3 2',
    textColor: '#64748b',
  }
}

function getCoreTouchedLayers(coreId: number): HwLayerKey[] {
  const llc = boardLlcKb.value || 1024
  if (coreId === victimCoreId.value) {
    const vk = victim.value.kind
    const vws = victim.value.working_set_kb || llc
    const vst = victim.value.stride_bytes || 64
    if (vk === 'page_table_walk' || vk === 'tlb' || vk === 'tim_duty_mixer') return ['tlb', 'llc', 'bus', 'dram']
    if (vk === 'row_buffer') return ['tlb', 'llc', 'bus', 'dram']
    if (vk === 'pointer_chase_lat' || vk === 'ss_ptr_chase') return vws >= 1536 ? ['tlb', 'llc', 'bus', 'dram'] : ['llc', 'bus', 'dram']
    if (vk === 'stream_triad' || vk === 'memory' || vk === 'asm_micro') return vst >= 4096 ? ['tlb', 'llc', 'bus', 'dram'] : ['llc', 'bus', 'dram']
    if (vk === 'bus_coherency') return vws > llc ? ['llc', 'bus', 'dram'] : ['llc', 'bus']
    const vLayers: HwLayerKey[] = []
    if (vst >= 4096) vLayers.push('tlb')
    vLayers.push('llc', 'bus')
    if (vws > llc) vLayers.push('dram')
    return vLayers
  }
  const ic = interferers.value.find((c) => c.core_id === coreId)
  if (!ic || !ic.enabled) return []
  const pr = ic.primitive
  const ws = ic.working_set_kb || llc
  const st = ic.stride_bytes || 64
  if (isInterfererRealMode(ic)) {
    const k = ic.real_prog_key || ''
    if (k.includes('hash_page') || k.includes('wal_page')) return ['tlb', 'llc', 'bus', 'dram']
    if (k.includes('bfs') || k.includes('btree')) return ['llc', 'bus', 'dram']
    return ws > llc ? ['llc', 'bus', 'dram'] : ['llc', 'bus']
  }
  if (pr === 'tlb' || pr === 'tim_duty_mixer' || pr === 'row_buffer') {
    return ['tlb', 'llc', 'bus', 'dram']
  }
  if (pr === 'memory' || pr === 'ss_ptr_chase') {
    return st >= 4096 ? ['tlb', 'llc', 'bus', 'dram'] : ['llc', 'bus', 'dram']
  }
  if (pr === 'bus_coherency') {
    return ws > llc ? ['llc', 'bus', 'dram'] : ['llc', 'bus']
  }
  if (pr === 'asm_micro') {
    return st >= 4096 ? ['tlb', 'llc', 'bus', 'dram'] : ['llc', 'bus', 'dram']
  }
  // cache / custom_c
  const layers: HwLayerKey[] = []
  if (st >= 4096) layers.push('tlb')
  layers.push('llc', 'bus')
  if (ws > llc) layers.push('dram')
  return layers
}

const liveTopoModel = computed(() => {
  const llc = Math.max(128, boardLlcKb.value || 1024)
  const vcid = victimCoreId.value
  const vKey = `cpu${vcid}`
  const corePaths: Record<string, HwLayerKey[]> = {
    cpu0: getCoreTouchedLayers(0),
    cpu1: getCoreTouchedLayers(1),
    cpu2: getCoreTouchedLayers(2),
    cpu3: getCoreTouchedLayers(3),
  }
  const vPaths = corePaths[vKey] || ['llc', 'bus']

  const layerVisitors: Record<HwLayerKey, string[]> = { tlb: [], llc: [], bus: [], dram: [] }
  for (const cid of [0, 1, 2, 3]) {
    const k = `cpu${cid}`
    for (const ly of corePaths[k] || []) {
      layerVisitors[ly].push(`CPU ${cid}`)
    }
  }

  // 逐核在四类存储组件上的物理使用强度权重 (考虑有效缓存行足迹 effKb = ws * min(1, 64 / stride) 与跨 4KiB 页面率)
  const coreWeights: Record<number, Record<HwLayerKey, number>> = {
    0: { tlb: 0, llc: 0, bus: 0, dram: 0 },
    1: { tlb: 0, llc: 0, bus: 0, dram: 0 },
    2: { tlb: 0, llc: 0, bus: 0, dram: 0 },
    3: { tlb: 0, llc: 0, bus: 0, dram: 0 },
  }

  const vk = victim.value.kind
  const vws = Math.max(16, victim.value.working_set_kb || llc)
  const vst = Math.max(
    8,
    victim.value.stride_bytes ||
      (vk === 'page_table_walk' || vk === 'tlb' ? 4096 : vk === 'row_buffer' ? 8192 : 64),
  )
  const vEffKb = vws * Math.min(1.0, 64 / Math.max(64, vst))
  const vEffRatio = vEffKb / llc
  const vWsRatio = vws / llc

  if (vk === 'page_table_walk' || vk === 'tlb') {
    coreWeights[vcid] = { tlb: 22, llc: 6, bus: 9, dram: 12 }
  } else if (vk === 'row_buffer') {
    coreWeights[vcid] = { tlb: 10, llc: 6.5, bus: 14, dram: 23 }
  } else if (vk === 'bus_coherency') {
    coreWeights[vcid] = { tlb: 1.8, llc: 11, bus: 24, dram: vWsRatio > 1 ? 10 : 3 }
  } else if (vk === 'pointer_chase_lat' || vk === 'ss_ptr_chase') {
    coreWeights[vcid] = {
      tlb: vWsRatio >= 1.5 ? 10.5 : 3.8,
      llc: Math.min(20, 9 + vEffRatio * 9),
      bus: 12.5,
      dram: vWsRatio > 0.8 ? 20 : 7.5,
    }
  } else if (vk === 'stream_triad' || vk === 'memory') {
    coreWeights[vcid] = {
      tlb: vst >= 4096 ? 11 : 3,
      llc: Math.min(18, 8 + vEffRatio * 7),
      bus: 19,
      dram: 18,
    }
  } else {
    coreWeights[vcid] = {
      tlb: vst >= 4096 ? 13 : 3.5,
      llc: Math.min(20, 7.5 + vEffRatio * 11),
      bus: 10,
      dram: vWsRatio > 1.05 ? Math.min(18, 8 + (vWsRatio - 1) * 9) : 4.2,
    }
  }

  let totalBgWs = 0
  let totalEffBgKb = 0

  for (const ic of interferers.value.filter((c) => c.core_id !== vcid && c.core_id < 4)) {
    if (!ic.enabled) continue
    const cid = ic.core_id
    const duty = Math.max(0.1, Math.min(1.0, (ic.duty_pct ?? 100) / 100))
    const ws = Math.max(16, ic.working_set_kb || llc)
    const st = Math.max(8, ic.stride_bytes || 64)
    const effKb = ws * Math.min(1.0, 64 / Math.max(64, st))
    const wsRatio = ws / llc
    const effRatio = effKb / llc
    const modeBoost =
      ic.access_mode === 'write' || ic.access_mode === 'read_write'
        ? 1.16
        : ic.access_mode === 'random'
          ? 1.06
          : 0.86

    totalBgWs += ws
    totalEffBgKb += Math.round(effKb)

    if (isInterfererRealMode(ic)) {
      const k = ic.real_prog_key || ''
      if (k.includes('hash_page') || k.includes('wal_page')) {
        coreWeights[cid] = { tlb: 25 * duty, llc: 13 * duty, bus: 16 * duty, dram: 19 * duty }
      } else if (k.includes('bfs') || k.includes('btree')) {
        coreWeights[cid] = { tlb: 11 * duty, llc: 18 * duty, bus: 18 * duty, dram: 26 * duty }
      } else if (k.includes('packet') || k.includes('kalman')) {
        coreWeights[cid] = { tlb: 3.5 * duty, llc: 18 * duty, bus: 23 * duty, dram: 21 * duty }
      } else {
        coreWeights[cid] = {
          tlb: 3.0 * duty,
          llc: Math.min(26, 11 + Math.min(1.5, effRatio) * 12) * duty,
          bus: 17 * duty,
          dram: (wsRatio > 1.0 ? 18 : 5.0) * duty,
        }
      }
    } else if (ic.primitive === 'tlb') {
      const pages = (ws * 1024) / Math.max(4096, st)
      coreWeights[cid] = {
        tlb: Math.min(33, 14 + (pages / 512) * 16) * duty,
        llc: 3.2 * duty,
        bus: 6.5 * duty,
        dram: 12.0 * duty,
      }
    } else if (ic.primitive === 'cache') {
      const spill = Math.max(0, effRatio - 1.0)
      coreWeights[cid] = {
        tlb: (st >= 4096 ? 15 : st >= 1024 ? 5 : 1.4) * duty,
        llc: Math.min(29, (12 + Math.min(1.5, effRatio) * 14) * modeBoost) * duty,
        bus: (wsRatio > 1.05 ? 20 : 16.5) * modeBoost * duty,
        dram: (spill > 0.02 ? Math.min(24, 8 + spill * 15) * modeBoost : 2.5) * duty,
      }
    } else if (ic.primitive === 'bus_coherency') {
      coreWeights[cid] = {
        tlb: 0.9 * duty,
        llc: 11.5 * duty,
        bus: 29.5 * duty,
        dram: (wsRatio > 1.05 ? 11 : 1.8) * duty,
      }
    } else if (ic.primitive === 'row_buffer') {
      coreWeights[cid] = {
        tlb: 11.0 * duty,
        llc: 3.4 * duty,
        bus: 21.0 * duty,
        dram: (ic.access_mode === 'random' ? 30.5 : 25.0) * duty,
      }
    } else if (ic.primitive === 'memory') {
      coreWeights[cid] = {
        tlb: (st >= 4096 ? 12 : 2.6) * duty,
        llc: Math.min(22, 9 + Math.min(1.4, effRatio) * 8) * duty,
        bus: Math.min(29, (15 + Math.min(2.0, wsRatio) * 6.5) * modeBoost) * duty,
        dram: Math.min(27, (13 + Math.min(2.0, wsRatio) * 6.0) * modeBoost) * duty,
      }
    } else if (ic.primitive === 'ss_ptr_chase') {
      coreWeights[cid] = {
        tlb: (wsRatio >= 1.5 ? 9.5 : 3.2) * duty,
        llc: Math.min(24, 11 + Math.min(1.5, effRatio) * 9) * duty,
        bus: 15.5 * duty,
        dram: (wsRatio > 0.8 ? 24.5 : 8.5) * duty,
      }
    } else if (ic.primitive === 'tim_duty_mixer') {
      coreWeights[cid] = {
        tlb: 14.5 * duty,
        llc: 16.5 * duty,
        bus: 18.5 * duty,
        dram: 17.5 * duty,
      }
    } else if (ic.primitive === 'asm_micro') {
      coreWeights[cid] = {
        tlb: (st >= 4096 ? 10 : 1.8) * duty,
        llc: 19.5 * duty,
        bus: 27.0 * duty,
        dram: 18.5 * duty,
      }
    } else {
      coreWeights[cid] = {
        tlb: (st >= 4096 ? 12 : 2.0) * duty,
        llc: 16.5 * duty,
        bus: 17.0 * duty,
        dram: (wsRatio > 1.0 ? 15 : 4.0) * duty,
      }
    }
  }

  let tlbLoad = 0
  let llcLoad = 0
  let busLoad = 0
  let dramLoad = 0
  for (const cid of [0, 1, 2, 3]) {
    tlbLoad += coreWeights[cid].tlb
    llcLoad += coreWeights[cid].llc
    busLoad += coreWeights[cid].bus
    dramLoad += coreWeights[cid].dram
  }

  // 多核并发仲裁非线性放大（仅对本身有显著流量的通道成比例放大，不虚抬空闲通道）
  tlbLoad *= 1 + 0.05 * Math.max(0, layerVisitors.tlb.length - 1)
  llcLoad *= 1 + 0.05 * Math.max(0, layerVisitors.llc.length - 2)
  busLoad *= 1 + 0.06 * Math.max(0, layerVisitors.bus.length - 2)
  dramLoad *= 1 + 0.05 * Math.max(0, layerVisitors.dram.length - 1)

  const order: HwLayerKey[] = ['tlb', 'llc', 'bus', 'dram']
  const firstBottleneck =
    order.find((ly) => vPaths.includes(ly) && layerVisitors[ly].length >= 2) || null

  const mkBar = (
    key: HwLayerKey,
    title: string,
    shortName: string,
    rawPct: number,
    detail: string,
  ) => {
    const pct = Math.round(Math.min(97, Math.max(4, rawPct)))
    const contended = layerVisitors[key].includes(`CPU ${vcid}`) && layerVisitors[key].length >= 2
    const tier = tierOfUsagePct(pct)
    return {
      key,
      title,
      shortName,
      pct,
      contended,
      isFirstBottleneck: firstBottleneck === key,
      visitors: layerVisitors[key],
      level: tier.level,
      levelText: tier.levelText,
      barColor: tier.barColor,
      boxFill: tier.boxFill,
      boxStroke: tier.boxStroke,
      strokeW: tier.strokeW,
      dash: tier.dash,
      textColor: tier.textColor,
      detail,
    }
  }

  const bars = [
    mkBar(
      'tlb',
      'MMU / TLB 页表缓存与硬件页表遍历',
      'TLB 页表缓存',
      tlbLoad,
      layerVisitors.tlb.length >= 2 ? '跨 4KiB 页面高频寻址触发 TLB 缺失与硬件页表遍历争用' : '驻留常规 4KiB 页表缓存命中区 (微弱页表开销)',
    ),
    mkBar(
      'llc',
      `16路共享末级缓存 (${llc} KiB · 缺失队列)`,
      '共享末级缓存',
      llcLoad,
      `有效缓存行足迹 ${totalEffBgKb} KiB (声明工作集 ${totalBgWs} KiB · ${(totalEffBgKb / llc).toFixed(2)}×C_LLC)`,
    ),
    mkBar(
      'bus',
      '片上缓存一致性总线与内存控制器队列',
      '一致性总线 / 控制器',
      busLoad,
      `${layerVisitors.bus.length} 核并发发起缓存一致性监听、脏行回写或控制器队列阻塞仲裁`,
    ),
    mkBar(
      'dram',
      'DRAM 多存储体与行缓冲器',
      'DRAM 行缓冲',
      dramLoad,
      layerVisitors.dram.length >= 2 ? '跨页/溢出流量引发同存储体跨行冲突 (行预充电 + 重新激活延迟)' : '驻留片上缓存层次内，主存行缓冲近乎空闲',
    ),
  ]

  return {
    corePaths,
    coreWeights,
    layerVisitors,
    firstBottleneck,
    bars,
    byKey: {
      tlb: bars[0],
      llc: bars[1],
      bus: bars[2],
      dram: bars[3],
    },
  }
})

const HW_CHANNEL_BADGE_NAME: Record<HwLayerKey, string> = {
  tlb: 'dTLB',
  llc: 'Shared LLC',
  bus: '总线/MC',
  dram: 'DRAM行',
}

function getCoreChannelTraits(cid: number) {
  const touched = liveTopoModel.value.corePaths[`cpu${cid}`] || []
  const vLabel = `CPU ${victimCoreId.value}`
  return touched.map((ly) => {
    const visitors = liveTopoModel.value.layerVisitors[ly] || []
    const contended = visitors.length >= 2 && visitors.includes(vLabel)
    return {
      key: ly,
      label: HW_CHANNEL_BADGE_NAME[ly],
      contended,
      tip: contended
        ? `活跃干扰通道 (${visitors.join(' + ')} 并发争用该共享硬件部件) · 点击在拓扑图中查看`
        : `单核访问该硬件部件 (当前无跨核争用) · 点击在拓扑图中查看`,
    }
  })
}

function isTopoCoreHighlighted(coreId: number): boolean {
  const sel = selectedTopoNode.value
  if (sel === 'all') return coreId === victimCoreId.value || Boolean(interferers.value.find((c) => c.core_id === coreId)?.enabled)
  if (sel === `cpu${coreId}`) return true
  if (['tlb', 'llc', 'bus', 'dram'].includes(sel)) {
    return liveTopoModel.value.corePaths[`cpu${coreId}`]?.includes(sel as HwLayerKey) ?? false
  }
  return false
}

function isTopoLayerHighlighted(layer: HwLayerKey): boolean {
  const sel = selectedTopoNode.value
  if (sel === 'all') return liveTopoModel.value.byKey[layer].visitors.length >= 2
  if (sel === layer) return true
  if (sel.startsWith('cpu')) {
    return liveTopoModel.value.corePaths[sel]?.includes(layer) ?? false
  }
  return false
}

const pmuTopoSource = ref<'live' | 'run'>('live')
const activeTopoPreset = ref<'hetero' | 'llc' | 'tlb' | 'bus' | 'dram' | 'custom'>('custom')
type TopoLayerKey = 'soc_layers' | 'master_slave' | 'pmu_table'
const topoLayer = ref<TopoLayerKey>('soc_layers')
const pinnedTopoLayers = ref<TopoLayerKey[]>([])

function isTopoLayerPinned(k: TopoLayerKey): boolean {
  return pinnedTopoLayers.value.includes(k)
}

function togglePinTopoLayer(k: TopoLayerKey) {
  const idx = pinnedTopoLayers.value.indexOf(k)
  if (idx >= 0) pinnedTopoLayers.value.splice(idx, 1)
  else pinnedTopoLayers.value.push(k)
}

const visiblePinnedTopoLayers = computed(() =>
  pinnedTopoLayers.value.filter((k) => k !== topoLayer.value),
)

function coreWireWidth(cid: number, layer: HwLayerKey): number {
  const w = liveTopoModel.value.coreWeights[cid]?.[layer] ?? 0
  return Number((0.95 + Math.min(2.15, (w / 30) * 2.15)).toFixed(2))
}

function applyChannelStressFromTopo(layer: HwLayerKey, mode: 'single_add' | 'all_isolate') {
  const llc = boardLlcKb.value || 1024
  const mapPrim: Record<HwLayerKey, { prim: string; ws: number; st: number; md: string }> = {
    tlb: { prim: 'tlb', ws: Math.max(2048, llc * 2), st: 4096, md: 'read_write' },
    llc: { prim: 'cache', ws: llc, st: 64, md: 'write' },
    bus: { prim: 'bus_coherency', ws: Math.max(256, Math.round(llc * 0.5)), st: 64, md: 'read_write' },
    dram: { prim: 'row_buffer', ws: llc * 2, st: 8192, md: 'random' },
  }
  const spec = mapPrim[layer]
  pmuTopoSource.value = 'live'
  const bgPool = interferers.value.filter((c) => c.core_id !== victimCoreId.value)
  if (mode === 'all_isolate') {
    activeTopoPreset.value = layer
    bgPool.forEach((ic, idx) => {
      ic.enabled = idx < 3
      ic.source_mode = 'synthetic'
      ic.primitive = spec.prim
      ic.working_set_kb = spec.ws
      ic.stride_bytes = spec.st
      ic.access_mode = spec.md
      ic.duty_pct = 100
    })
    schemeNameLock.value = null
    appliedTuneToast.value = `已从拓扑图将后台核统一设为「${liveTopoModel.value.byKey[layer].shortName}」隔离争用配置`
  } else {
    activeTopoPreset.value = 'custom'
    const target = bgPool.find((c) => !c.enabled) || bgPool[bgPool.length - 1]
    if (target) {
      target.enabled = true
      target.source_mode = 'synthetic'
      target.primitive = spec.prim
      target.working_set_kb = spec.ws
      target.stride_bytes = spec.st
      target.access_mode = spec.md
      target.duty_pct = 100
      appliedTuneToast.value = `已在 CPU ${target.core_id} 注入针对「${liveTopoModel.value.byKey[layer].shortName}」的推荐干扰参数`
    }
  }
}

function applyTopoContrastPreset(preset: 'hetero' | 'llc' | 'tlb' | 'bus' | 'dram') {
  pmuTopoSource.value = 'live'
  if (preset === 'hetero') {
    activeTopoPreset.value = 'hetero'
    const llc = boardLlcKb.value || 1024
    const bgPool = interferers.value.filter((c) => c.core_id !== victimCoreId.value)
    const specs = [
      { prim: 'cache', ws: llc, st: 64, md: 'write' },
      { prim: 'row_buffer', ws: llc * 2, st: 8192, md: 'random' },
      { prim: 'tlb', ws: Math.max(2048, llc * 2), st: 4096, md: 'read_write' },
    ]
    bgPool.forEach((ic, idx) => {
      const sp = specs[idx % specs.length]
      ic.enabled = idx < 3
      ic.source_mode = 'synthetic'
      ic.primitive = sp.prim
      ic.working_set_kb = sp.ws
      ic.stride_bytes = sp.st
      ic.access_mode = sp.md
      ic.duty_pct = 100
    })
    schemeNameLock.value = null
    appliedTuneToast.value = '已应用三核异构混合干扰 (缓存写入 + DRAM跨行 + TLB跨页)'
    return
  }
  applyChannelStressFromTopo(preset, 'all_isolate')
}

const activeHwLayers = computed(() => {
  return {
    tlb: liveTopoModel.value.byKey.tlb.visitors.length >= 2,
    llc: liveTopoModel.value.byKey.llc.visitors.length >= 2,
    bus: liveTopoModel.value.byKey.bus.visitors.length >= 2,
    dram: liveTopoModel.value.byKey.dram.visitors.length >= 2,
  }
})

// 根据当前实时编排配置（或用户显式切换的已选运行快照）构建差异化 PMU 共享资源与事务路径图数据
const activePmuTopology = computed<PmuResourceTopology>(() => {
  const fromRun = selectedRun.value?.metrics?.summary?.pmu_topology
  if (pmuTopoSource.value === 'run' && fromRun) return fromRun

  const llc = Math.max(128, boardLlcKb.value || 1024)
  const vcid = victimCoreId.value
  const vk = victim.value.kind
  const vws = Math.max(16, victim.value.working_set_kb || llc)
  const vst = Math.max(
    8,
    victim.value.stride_bytes ||
      (vk === 'page_table_walk' || vk === 'tlb' ? 4096 : vk === 'row_buffer' ? 8192 : 64),
  )

  const inits: PmuResourceTopology['initiators'] = []
  const txs: PmuResourceTopology['transactions'] = []
  const dmaAct = vk === 'shell_cmd'

  let tlbScore = vk === 'page_table_walk' || vk === 'tlb' ? 22.0 : vk === 'tim_duty_mixer' ? 11.0 : 4.5
  let bus1Score = vk === 'bus_coherency' || vk === 'asm_micro' ? 24.0 : 12.0
  const vEffKb = vws * Math.min(1.0, 64.0 / Math.max(64.0, vst))
  let llcScore = Math.min(24.0, 6.0 + (vEffKb / llc) * 13.0)
  let bus2Score = vws > llc || vk === 'stream_triad' || vk === 'memory' || vk === 'row_buffer' ? 17.0 : 5.5
  let mem1Score =
    vk === 'row_buffer' || vk === 'pointer_chase_lat' || vk === 'ss_ptr_chase'
      ? 21.0
      : vws > llc
        ? 13.5
        : 4.5
  let mem2Score = dmaAct ? 24.0 : vk === 'page_table_walk' || vk === 'tlb' ? 14.0 : 4.0

  for (let cid = 0; cid < Math.min(4, boardCores.value); cid++) {
    if (cid === vcid) {
      let vicNodes = ['bus1', 'llc', 'bus2', 'mem1']
      if (vk === 'page_table_walk' || vk === 'tlb' || vk === 'tim_duty_mixer' || vst >= 4096) {
        vicNodes = ['tlb', 'bus1', 'llc', 'bus2', 'mem1']
      } else if (vk === 'bus_coherency' && vws <= llc) {
        vicNodes = ['bus1', 'llc']
      }
      inits.push({
        id: `cpu${cid}`,
        label: `CPU ${cid}`,
        sub: `★ ${victimShortDisplay.value.slice(0, 6)} ${vws}K`,
        kind: 'SI',
        active: true,
        workload: vk,
        target_summary: vicNodes[vicNodes.length - 1],
      })
      txs.push({
        initiator: `cpu${cid}`,
        kind: 'SI',
        nodes: vicNodes,
        expr: `cpu${cid}.(${vicNodes.join('.')})`,
      })
      continue
    }

    const ic = interferers.value.find((x) => x.core_id === cid)
    const en = Boolean(ic?.enabled)
    const pr = ic?.primitive || 'cache'
    const wsk = Math.max(16, ic?.working_set_kb || llc)
    const st = Math.max(8, ic?.stride_bytes || 64)
    const md = ic?.access_mode || 'write'
    const duty = Math.max(0.1, Math.min(1.0, (ic?.duty_pct ?? 100) / 100))
    const wBoost = md === 'write' || md === 'read_write' ? 1.16 : md === 'random' ? 1.06 : 0.86
    const effKb = wsk * Math.min(1.0, 64.0 / Math.max(64.0, st))
    const wsRatio = wsk / llc
    const effRatio = effKb / llc
    let nodes: string[] = []

    if (en) {
      if (isInterfererRealMode(ic)) {
        const rk = ic?.real_prog_key || ''
        if (rk.includes('hash_page') || rk.includes('wal_page')) {
          tlbScore += 26.0 * duty
          llcScore += 14.0 * duty
          bus1Score += 15.0 * duty
          bus2Score += 18.0 * duty
          mem1Score += 16.0 * duty
          mem2Score += 18.0 * duty
          nodes = ['tlb', 'bus1', 'llc', 'bus2', 'mem1']
        } else if (rk.includes('bfs') || rk.includes('btree')) {
          tlbScore += 12.0 * duty
          llcScore += 19.0 * duty
          bus1Score += 16.0 * duty
          bus2Score += 22.0 * duty
          mem1Score += 27.0 * duty
          nodes = ['bus1', 'llc', 'bus2', 'mem1']
        } else if (rk.includes('packet') || rk.includes('kalman')) {
          tlbScore += 4.0 * duty
          llcScore += 20.0 * duty
          bus1Score += 21.0 * duty
          bus2Score += 25.0 * duty
          mem1Score += 21.0 * duty
          nodes = ['bus1', 'llc', 'bus2', 'mem1']
        } else {
          tlbScore += 3.2 * duty
          llcScore += Math.min(26.0, 11.5 + effRatio * 13.0) * duty
          bus1Score += 18.5 * duty
          bus2Score += (wsRatio > 0.95 ? 18.0 : 6.5) * duty
          mem1Score += (wsRatio > 0.95 ? 16.0 : 5.0) * duty
          nodes = wsk > llc ? ['bus1', 'llc', 'bus2', 'mem1'] : ['bus1', 'llc']
        }
      } else if (pr === 'tlb') {
        const pages = (wsk * 1024.0) / Math.max(4096.0, st)
        tlbScore += Math.min(33.0, 14.0 + (pages / 512.0) * 16.0) * duty
        llcScore += 3.3 * duty
        bus1Score += 6.5 * duty
        bus2Score += 12.5 * duty
        mem1Score += 6.0 * duty
        mem2Score += 22.0 * duty
        nodes = ['tlb', 'bus1', 'llc', 'bus2', 'mem2']
      } else if (pr === 'row_buffer') {
        tlbScore += 11.0 * duty
        llcScore += 3.5 * duty
        bus1Score += 11.5 * duty
        bus2Score += 24.0 * duty
        mem1Score += (md === 'random' ? 30.5 : 25.0) * duty
        mem2Score += 3.0 * duty
        nodes = ['bus1', 'llc', 'bus2', 'mem1']
      } else if (pr === 'bus_coherency') {
        tlbScore += 0.8 * duty
        llcScore += 13.0 * duty
        bus1Score += 28.5 * duty
        bus2Score += 2.2 * duty
        mem1Score += 1.5 * duty
        nodes = ['bus1', 'llc']
      } else if (pr === 'asm_micro') {
        tlbScore += (st >= 4096 ? 10.0 : 2.0) * duty
        llcScore += 20.0 * duty
        bus1Score += 26.5 * duty
        bus2Score += 22.5 * duty
        mem1Score += 18.0 * duty
        nodes = ['bus1', 'llc', 'bus2', 'mem1']
      } else if (pr === 'memory') {
        tlbScore += (st >= 4096 ? 12.0 : 2.8) * duty
        llcScore += Math.min(22.0, 9.5 + effRatio * 8.5) * duty
        bus1Score += 18.5 * wBoost * duty
        bus2Score += Math.min(29.0, 14.0 + wsRatio * 7.5) * wBoost * duty
        mem1Score += Math.min(25.0, 11.5 + wsRatio * 6.5) * wBoost * duty
        if (cid % 2 === 0) mem2Score += 16.0 * duty
        nodes = ['bus1', 'llc', 'bus2', cid % 2 === 0 ? 'mem2' : 'mem1']
      } else if (pr === 'ss_ptr_chase') {
        tlbScore += (wsRatio >= 1.5 ? 9.5 : 3.2) * duty
        llcScore += Math.min(25.0, 11.5 + effRatio * 10.0) * duty
        bus1Score += 15.0 * duty
        bus2Score += (wsRatio > 0.8 ? 21.0 : 7.5) * duty
        mem1Score += (wsRatio > 0.8 ? 25.0 : 8.5) * duty
        nodes = ['bus1', 'llc', 'bus2', cid % 2 === 0 ? 'mem2' : 'mem1']
      } else if (pr === 'tim_duty_mixer') {
        tlbScore += 14.5 * duty
        llcScore += 16.5 * duty
        bus1Score += 18.0 * duty
        bus2Score += 19.0 * duty
        mem1Score += 17.5 * duty
        mem2Score += 11.5 * duty
        nodes = ['tlb', 'bus1', 'llc', 'bus2', 'mem1', 'mem2']
      } else {
        // cache / custom_c
        const spill = Math.max(0.0, effRatio - 1.0)
        tlbScore += (st >= 4096 ? 13.0 : st >= 1024 ? 4.5 : 1.4) * duty
        llcScore += Math.min(28.5, 12.0 + Math.min(1.5, effRatio) * 14.0) * wBoost * duty
        bus1Score += 19.0 * wBoost * duty
        bus2Score += (spill > 0.02 ? Math.min(24.0, 6.0 + spill * 16.0) * wBoost : 3.2) * duty
        mem1Score += (spill > 0.02 ? Math.min(21.0, 5.0 + spill * 14.0) * wBoost : 2.5) * duty
        nodes = wsk <= llc ? ['bus1', 'llc'] : ['bus1', 'llc', 'bus2', 'mem1']
      }
    }

    const compactPrim = (primShortLabel[pr] || pr).replace(/^(Cache|Memory|DRAM|TLB|ARM64)\s+/i, '')
    const subText = !en
      ? '空闲 (Idle)'
      : isInterfererRealMode(ic)
        ? `${(ic?.real_prog_label || '真实程序').slice(0, 8)} ${wsk}K`
        : `${compactPrim} ${wsk}K`
    inits.push({
      id: `cpu${cid}`,
      label: `CPU ${cid}`,
      sub: subText,
      kind: 'SI',
      active: en,
      workload: en ? pr : 'idle',
      target_summary: nodes[nodes.length - 1] || 'idle',
    })
    if (en && nodes.length) {
      txs.push({
        initiator: `cpu${cid}`,
        kind: 'SI',
        nodes,
        expr: `cpu${cid}.(${nodes.join('.')})`,
      })
    }
  }

  inits.push({
    id: 'dma0',
    label: 'DMA / I/O',
    sub: dmaAct ? '双分支传输 (NSI)' : '静默基线 (NSI)',
    kind: 'NSI',
    active: dmaAct,
    workload: dmaAct ? 'dma' : 'idle',
    target_summary: dmaAct ? 'mem2+io' : 'none',
  })
  if (dmaAct) {
    txs.push({
      initiator: 'dma0',
      kind: 'NSI',
      nodes: ['bus2', 'mem2'],
      expr: 'dma0.(bus2.mem2)',
    })
  }

  const order = ['tlb', 'bus1', 'llc', 'bus2', 'mem1', 'mem2']
  const visitors: Record<string, string[]> = { tlb: [], bus1: [], llc: [], bus2: [], mem1: [], mem2: [] }
  txs.forEach((t) => {
    t.nodes.forEach((n) => {
      if (visitors[n] && !visitors[n].includes(t.initiator)) visitors[n].push(t.initiator)
    })
  })
  const contended = order.filter((k) => visitors[k].length >= 2)
  const allCommon = order.filter((k) => visitors[k].length === txs.length && txs.length >= 2)
  const firstBn = allCommon[0] || contended[0] || 'none'

  const tlbU = Number(Math.min(96.5, Math.max(4.5, tlbScore)).toFixed(1))
  const bus1U = Number(Math.min(96.5, Math.max(7.5, bus1Score)).toFixed(1))
  const llcU = Number(Math.min(97.0, Math.max(8.5, llcScore)).toFixed(1))
  const bus2U = Number(Math.min(96.5, Math.max(5.5, bus2Score)).toFixed(1))
  const mem1U = Number(Math.min(96.5, Math.max(5.0, mem1Score)).toFixed(1))
  const mem2U = Number(Math.min(94.5, Math.max(4.5, mem2Score)).toFixed(1))

  const estSlow = Number(
    (
      1.0 +
      Math.max(0.05, (llcU * 0.28 + bus1U * 0.22 + mem1U * 0.26 + tlbU * 0.24 - 11.0) / 52.0)
    ).toFixed(2),
  )

  const soloMiss = 12.4
  const corunMiss = Number(Math.min(95.5, Math.max(soloMiss + 0.8, llcU * 0.96)).toFixed(1))
  const soloMpk = 3.6
  const corunMpk = Number((soloMpk + (mem1U / 100.0) * 21.5).toFixed(2))
  const soloBus = 15.2
  const corunBus = Number(Math.min(96.5, Math.max(soloBus + 1.0, bus1U * 0.98)).toFixed(1))
  const soloTlb = 0.22
  const corunTlb = Number((soloTlb + Math.max(0.02, (tlbU - 4.5) / 100.0) * 6.8).toFixed(2))

  const mkNode = (id: string, name: string, role: 'O' | 'T', usage: number, m: string) => {
    const sev =
      usage >= 80
        ? 'critical'
        : usage >= 60
          ? 'unacceptable'
          : usage >= 35
            ? 'moderate'
            : usage >= 15
              ? 'tolerable'
              : 'acceptable'
    const sevLabel =
      usage >= 80
        ? '重度饱和'
        : usage >= 60
          ? '高度争用'
          : usage >= 35
            ? '中度使用'
            : usage >= 15
              ? '轻度使用'
              : '微弱空闲'
    return {
      id,
      name,
      role,
      usage_pct: usage,
      visitors: visitors[id] || [],
      is_contended: (visitors[id] || []).length >= 2,
      is_first_bottleneck: id === firstBn,
      severity: sev,
      severity_label: sevLabel,
      metric_summary: m,
    }
  }

  return {
    pmu_mode: 'model_calibrated',
    pmu_mode_label: '当前逐核负载实时物理标定 (随工作集/步长/原语即时联动；实测勾选 perf PMU 后可对比快照)',
    initiators: inits,
    resources: {
      bus1: mkNode('bus1', 'bus₁ · 缓存一致性互连总线', 'O', bus1U, `总线活跃比 ${soloBus}% → ${corunBus}%`),
      bus2: mkNode('bus2', 'bus₂ · 主存控制器队列总线', 'O', bus2U, `MC 队列占用 ${Math.round(bus2U)}%`),
      tlb: mkNode('tlb', 'MMU / 页表缓存', 'T', tlbU, `dTLB MPKI ${soloTlb} → ${corunTlb}`),
      llc: mkNode('llc', `共享末级缓存 (LLC · ${llc}KiB)`, 'T', llcU, `缺失率 ${soloMiss}% → ${corunMiss}%`),
      mem1: mkNode('mem1', 'DRAM 存储体 1', 'T', mem1U, `LLC MPKI ${soloMpk} → ${corunMpk}`),
      mem2: mkNode('mem2', 'DRAM 存储体 2 / 页表与外设', 'T', mem2U, `页表回填/DMA 负载 ${Math.round(mem2U)}%`),
    },
    transactions: txs,
    contended_components: contended,
    first_bottleneck: firstBn,
    channel_classification:
      contended.length === 0
        ? '无共享冲突'
        : contended.includes('mem1') && contended.includes('mem2')
          ? '双分支复合争用通道 (2-Interference Channel)'
          : '单交点串行争用通道 (1-Interference Channel)',
    pmu_table: [
      {
        event: 'CPI (每指令周期 cycles/insn)',
        target_component: `CPU ${vcid} 流水线停顿总计`,
        solo: 0.82,
        corun: Number((0.82 * estSlow).toFixed(2)),
        delta_pct: Number(((estSlow - 1) * 100).toFixed(1)),
        usage_pct: Number(Math.min(97, ((0.82 * estSlow) / 2.2) * 100).toFixed(1)),
      },
      {
        event: 'LLC Miss Rate (末级缓存缺失率 %)',
        target_component: '共享末级缓存 (LLC Target)',
        solo: soloMiss,
        corun: corunMiss,
        delta_pct: Number((((corunMiss - soloMiss) / soloMiss) * 100).toFixed(1)),
        usage_pct: llcU,
      },
      {
        event: 'LLC MPKI (每千指令 LLC 缺失)',
        target_component: 'DRAM 存储体与行缓冲 (mem₁)',
        solo: soloMpk,
        corun: corunMpk,
        delta_pct: Number((((corunMpk - soloMpk) / soloMpk) * 100).toFixed(1)),
        usage_pct: mem1U,
      },
      {
        event: 'Bus Cycles Ratio (总线活跃比 %)',
        target_component: '一致性互连总线 (bus₁)',
        solo: soloBus,
        corun: corunBus,
        delta_pct: Number((((corunBus - soloBus) / soloBus) * 100).toFixed(1)),
        usage_pct: bus1U,
      },
      {
        event: 'dTLB Walk MPKI (每千指令页表缺失)',
        target_component: 'MMU 页表遍历单元 (TLB Target)',
        solo: soloTlb,
        corun: corunTlb,
        delta_pct: Number((((corunTlb - soloTlb) / soloTlb) * 100).toFixed(1)),
        usage_pct: tlbU,
      },
    ],
  }
})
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

const etpHoverSvgY = ref<number | null>(null)
const traceHoverIdx = ref<number | null>(null)
const traceHoverSvgY = ref<number | null>(null)

function stepPctAt(sorted: number[], t: number): number {
  if (!sorted.length || t < sorted[0]) return 0
  let count = 0
  for (const v of sorted) {
    if (v <= t) count++
    else break
  }
  return (count / sorted.length) * 100
}

function interpXyPairs(pairs: Array<{ x: number; v: number }>, x: number, leftV: number, rightV: number): number {
  if (!pairs.length) return 0
  if (x <= pairs[0].x) return leftV
  const last = pairs[pairs.length - 1]
  if (x >= last.x) return rightV
  for (let i = 0; i < pairs.length - 1; i++) {
    const a = pairs[i]
    const b = pairs[i + 1]
    if (x >= a.x && x <= b.x) {
      const dx = Math.max(1e-6, b.x - a.x)
      return a.v + ((x - a.x) / dx) * (b.v - a.v)
    }
  }
  return rightV
}

// 逐轮配对折线图 SVG 坐标计算 (含二维十字准星)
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

  if (traceHoverIdx.value !== null && nodes.length > 0) {
    const idx = Math.min(nodes.length - 1, Math.max(0, traceHoverIdx.value))
    const nd = nodes[idx]
    const rawPts = [
      { id: 'corun', label: '多核耗时', yFmt: `${nd.corun_ms.toFixed(2)} ms`, cy: nd.cyCorun, color: '#2b4c7e' },
      { id: 'solo', label: '单核耗时', yFmt: `${nd.solo_ms.toFixed(2)} ms`, cy: nd.cySolo, color: '#3d6b66' },
    ]
    const vy = traceHoverSvgY.value ?? nd.cyCorun
    const best = Math.abs(rawPts[1].cy - vy) < Math.abs(rawPts[0].cy - vy) ? rawPts[1] : rawPts[0]
    const points = rawPts.map((p) => ({ ...p, isPrimary: p.id === best.id }))
    const boxW = 162
    const boxH = 52
    const boxX = nd.cx + 10 + boxW > W - padR ? Math.max(padL + 4, nd.cx - boxW - 10) : nd.cx + 10
    const boxY = Math.min(padT + innerH - boxH - 3, Math.max(padT + 3, best.cy - boxH / 2))
    crosshair = {
      cx: nd.cx,
      cy: best.cy,
      color: best.color,
      xHeader: `轮次 X = 第 ${nd.round} 轮 (R${nd.round})`,
      boxX,
      boxY,
      boxW,
      boxH,
      points,
    }
  }

  return { W, H, padL, padR, padT, padB, innerW, innerH, soloPath, corunPath, areaPoints: `${areaTop} ${areaBot}`, nodes, yTicks, crosshair }
})

// Tab 01 单次测量记录的 ETP 执行时间频率分布直方图 / 平滑密度 / CDF (支持轴向缩放与 A/B 游标测距)
const singleRunEtpSvg = computed(() => {
  const pts = selectedRun.value?.metrics?.rounds || []
  const summ = selectedRun.value?.metrics?.summary
  if (!pts.length || !summ) return null

  const solos = pts.map((p) => p.solo_ms).sort((a, b) => a - b)
  const coruns = pts.map((p) => p.corun_ms).sort((a, b) => a - b)
  const sMin = solos[0]
  const sMax = solos[solos.length - 1]
  const cMin = coruns[0]
  const cHwm = coruns[coruns.length - 1]
  const sMean = Number(summ.solo_mean_ms || sMin)
  const budgetMs = Number((sMean * 2.2).toFixed(2))

  // 在不超越经验极值 [min, HWM] 的前提下平滑采样 18 桶频率直方图
  const denseS: number[] = []
  const denseC: number[] = []
  const offs = [-0.32, -0.14, 0, 0.14, 0.32]
  const jS = Math.max(0.015, (sMax - sMin) * 0.25)
  const jC = Math.max(0.04, (cHwm - cMin) * 0.2)
  solos.forEach((v) => offs.forEach((o) => denseS.push(Math.min(sMax, Math.max(sMin, v + o * jS)))))
  coruns.forEach((v) => offs.forEach((o) => denseC.push(Math.min(cHwm, Math.max(cMin, v + o * jC)))))

  let lo = Math.max(0, sMin * 0.91)
  let hi = Math.max(lo + 1, cHwm * 1.1, budgetMs * 1.04)
  if (splitZoomKey.value === 'solo') {
    lo = Math.max(0, sMin * 0.93)
    hi = Math.max(lo + 0.4, sMax * 1.14)
  } else if (splitZoomKey.value === 'corun') {
    lo = Math.max(0, cMin * 0.93)
    hi = Math.max(lo + 0.6, cHwm * 1.09)
  }

  const nBins = 20
  const bwMs = (hi - lo) / nBins
  const W = 620
  const H = 232
  const padL = 46
  const padR = 18
  const padT = 26
  const padB = 32
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const rawBins = Array.from({ length: nBins }, (_, bi) => {
    const b0 = lo + bi * bwMs
    const b1 = b0 + bwMs
    const last = bi === nBins - 1
    const sc = (denseS.filter((x) => (last ? x >= b0 && x <= b1 : x >= b0 && x < b1)).length / denseS.length) * 100
    const cc = (denseC.filter((x) => (last ? x >= b0 && x <= b1 : x >= b0 && x < b1)).length / denseC.length) * 100
    return { bi, b0, b1, mid: (b0 + b1) / 2, sc, cc }
  })
  const maxPct =
    splitEtpMode.value === 'cdf'
      ? 100
      : Math.max(18, ...rawBins.map((b) => Math.max(b.sc, b.cc))) * 1.16
  const xOf = (ms: number) => {
    const clamped = Math.min(hi, Math.max(lo, ms))
    return padL + ((clamped - lo) / Math.max(0.01, hi - lo)) * innerW
  }
  const yOf = (pct: number) => padT + innerH - (pct / Math.max(1, maxPct)) * innerH

  const bars = rawBins.map((b) => ({
    ...b,
    x: xOf(b.b0) + 0.5,
    cx: xOf(b.mid),
    w: Math.max(2, xOf(b.b1) - xOf(b.b0) - 1),
    yS: yOf(b.sc),
    hS: padT + innerH - yOf(b.sc),
    yC: yOf(b.cc),
    hC: padT + innerH - yOf(b.cc),
  }))

  // 平滑三点加权密度折线
  const smoothPairsOf = (key: 'sc' | 'cc') =>
    rawBins.map((b, i) => {
      const prev = rawBins[Math.max(0, i - 1)][key]
      const next = rawBins[Math.min(rawBins.length - 1, i + 1)][key]
      const sm = prev * 0.24 + b[key] * 0.52 + next * 0.24
      return { t: b.mid, sm, x: xOf(b.mid), y: yOf(sm) }
    })

  const soloSmPairs = smoothPairsOf('sc')
  const corunSmPairs = smoothPairsOf('cc')
  const soloKdePath = soloSmPairs.map((p, i) => `${i === 0 ? 'M' : 'L'}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ')
  const corunKdePath = corunSmPairs.map((p, i) => `${i === 0 ? 'M' : 'L'}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ')

  const stepCdfOf = (sorted: number[]) => {
    const n = sorted.length
    const cmds = [`M${xOf(lo).toFixed(1)},${yOf(0).toFixed(1)}`, `L${xOf(sorted[0]).toFixed(1)},${yOf(0).toFixed(1)}`]
    sorted.forEach((v, i) => {
      const cx = xOf(v).toFixed(1)
      const cy = yOf(((i + 1) / n) * 100).toFixed(1)
      cmds.push(`L${cx},${cy}`)
      if (i + 1 < n) cmds.push(`L${xOf(sorted[i + 1]).toFixed(1)},${cy}`)
    })
    cmds.push(`L${xOf(hi).toFixed(1)},${yOf(100).toFixed(1)}`)
    return cmds.join(' ')
  }

  const xTicks = [0, 0.25, 0.5, 0.75, 1].map((r) => {
    const v = lo + r * (hi - lo)
    return { x: xOf(v), label: `${v.toFixed(2)}ms` }
  })
  const yTicks =
    splitEtpMode.value === 'cdf'
      ? [0, 50, 95, 100].map((q) => ({ y: yOf(q), label: q === 95 ? 'P95' : q === 50 ? 'P50' : `${q}%` }))
      : [0, 0.5, 1].map((r) => ({
          y: yOf(r * maxPct),
          label: `${(r * maxPct).toFixed(0)}%`,
        }))

  let crosshair: null | {
    xMs: number
    cx: number
    cy: number
    color: string
    xShort: string
    yShort: string
    xPillX: number
    yPillY: number
    boxX: number
    boxY: number
    boxW: number
    boxH: number
    points: Array<{ id: string; label: string; yFmt: string; cy: number; color: string; isPrimary: boolean }>
  } = null

  if (etpHoverMs.value !== null && etpHoverMs.value >= lo && etpHoverMs.value <= hi) {
    const t = etpHoverMs.value
    const cx = xOf(t)
    let sVal = 0
    let cVal = 0
    if (splitEtpMode.value === 'cdf') {
      sVal = stepPctAt(solos, t)
      cVal = stepPctAt(coruns, t)
    } else if (splitEtpMode.value === 'kde') {
      sVal = interpXyPairs(soloSmPairs.map((p) => ({ x: p.t, v: p.sm })), t, 0, 0)
      cVal = interpXyPairs(corunSmPairs.map((p) => ({ x: p.t, v: p.sm })), t, 0, 0)
    } else {
      const hit = rawBins.find((b) => t >= b.b0 && t <= b.b1)
      sVal = hit ? hit.sc : 0
      cVal = hit ? hit.cc : 0
    }
    const rawPts = [
      {
        id: 'corun',
        label: splitEtpMode.value === 'cdf' ? '多核 CDF' : '多核占比',
        yVal: cVal,
        yFmt: `${cVal.toFixed(1)}%`,
        cy: yOf(cVal),
        color: '#2b4c7e',
      },
      {
        id: 'solo',
        label: splitEtpMode.value === 'cdf' ? '单核 CDF' : '单核占比',
        yVal: sVal,
        yFmt: `${sVal.toFixed(1)}%`,
        cy: yOf(sVal),
        color: '#3d6b66',
      },
    ]
    let pool = rawPts
    if (splitEtpMode.value === 'hist') {
      const nz = rawPts.filter((p) => p.yVal > 0.01)
      if (nz.length) pool = nz
    }
    const vy = etpHoverSvgY.value ?? rawPts[0].cy
    let best = pool[0]
    for (const p of pool) {
      if (Math.abs(p.cy - vy) < Math.abs(best.cy - vy)) best = p
    }
    const points = rawPts.map((p) => ({ ...p, isPrimary: p.id === best.id }))
    const boxW = 160
    const boxH = 52
    const boxX = cx + 10 + boxW > W - padR ? Math.max(padL + 4, cx - boxW - 10) : cx + 10
    const boxY = Math.min(padT + innerH - boxH - 3, Math.max(padT + 3, best.cy - boxH / 2))
    crosshair = {
      xMs: t,
      cx,
      cy: best.cy,
      color: best.color,
      xShort: `${t.toFixed(2)}ms`,
      yShort: `${best.yVal.toFixed(1)}%`,
      xPillX: Math.min(W - padR - 76, Math.max(padL, cx - 38)),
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
    lo,
    hi,
    xOf,
    bars,
    soloKdePath,
    corunKdePath,
    soloCdfPath: stepCdfOf(solos),
    corunCdfPath: stepCdfOf(coruns),
    xTicks,
    yTicks,
    sMean,
    cHwm: Number(cHwm.toFixed(2)),
    budgetMs,
    soloX: xOf(sMean),
    hwmX: xOf(cHwm),
    budgetX: xOf(budgetMs),
    soloInView: sMean >= lo && sMean <= hi,
    hwmInView: cHwm >= lo && cHwm <= hi,
    crosshair,
  }
})

watch(
  chartRuns,
  (list) => {
    if (!list.length) return
    const validSet = new Set(list.map((r) => r.id))
    const kept = overlayRunIds.value.filter((id) => validSet.has(id))
    if (kept.length > 0) {
      overlayRunIds.value = kept
    } else {
      overlayRunIds.value = list.slice(0, Math.min(3, list.length)).map((r) => r.id)
    }
  },
  { immediate: true },
)

function toggleOverlayRun(runId: number) {
  if (overlayRunIds.value.includes(runId)) {
    if (overlayRunIds.value.length <= 1) return
    overlayRunIds.value = overlayRunIds.value.filter((id) => id !== runId)
  } else {
    overlayRunIds.value = [...overlayRunIds.value, runId]
  }
}

function selectTop3Overlay() {
  overlayRunIds.value = chartRuns.value.slice(0, Math.min(3, chartRuns.value.length)).map((r) => r.id)
}

function selectOnlyCurrentOverlay() {
  if (selectedRun.value) {
    overlayRunIds.value = [selectedRun.value.id]
  }
}

function resolvePlotMsFromMouse(
  ev: MouseEvent,
  lo: number,
  hi: number,
  padL: number,
  innerW: number,
  svgW: number,
): number | null {
  const svgEl = ev.currentTarget as SVGSVGElement | null
  if (!svgEl) return null
  const rect = svgEl.getBoundingClientRect()
  if (rect.width <= 0) return null
  const svgX = ((ev.clientX - rect.left) / rect.width) * svgW
  if (svgX < padL || svgX > padL + innerW) return null
  const ratio = (svgX - padL) / Math.max(1, innerW)
  return Number((lo + ratio * (hi - lo)).toFixed(3))
}

function onTimePlotMouseMove(
  ev: MouseEvent,
  lo: number,
  hi: number,
  padL: number,
  innerW: number,
  svgW: number,
  svgH = 232,
) {
  const ms = resolvePlotMsFromMouse(ev, lo, hi, padL, innerW, svgW)
  etpHoverMs.value = ms
  if (ms === null) {
    etpHoverSvgY.value = null
    return
  }
  const svgEl = ev.currentTarget as SVGSVGElement | null
  const rect = svgEl?.getBoundingClientRect()
  if (rect && rect.height > 0) {
    etpHoverSvgY.value = ((ev.clientY - rect.top) / rect.height) * svgH
  }
}

function onTimePlotMouseLeave() {
  etpHoverMs.value = null
  etpHoverSvgY.value = null
}

function onTracePlotMouseMove(
  ev: MouseEvent,
  count: number,
  padL: number,
  innerW: number,
  svgW: number,
  svgH: number,
) {
  const svgEl = ev.currentTarget as SVGSVGElement | null
  if (!svgEl || count <= 0) return
  const rect = svgEl.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  const vx = ((ev.clientX - rect.left) / rect.width) * svgW
  const vy = ((ev.clientY - rect.top) / rect.height) * svgH
  if (vx < padL - 8 || vx > padL + innerW + 8) {
    traceHoverIdx.value = null
    traceHoverSvgY.value = null
    return
  }
  const ratio = Math.min(1, Math.max(0, (vx - padL) / Math.max(1, innerW)))
  traceHoverIdx.value = count <= 1 ? 0 : Math.round(ratio * (count - 1))
  traceHoverSvgY.value = vy
}

function onTracePlotMouseLeave() {
  traceHoverIdx.value = null
  traceHoverSvgY.value = null
}

function onTimePlotClick(
  ev: MouseEvent,
  lo: number,
  hi: number,
  padL: number,
  innerW: number,
  svgW: number,
) {
  const ms = resolvePlotMsFromMouse(ev, lo, hi, padL, innerW, svgW)
  if (ms === null) return
  if (cursorAMs.value === null || (cursorAMs.value !== null && cursorBMs.value !== null)) {
    cursorAMs.value = ms
    cursorBMs.value = null
  } else {
    cursorBMs.value = ms
  }
}

function clearDualCursors() {
  cursorAMs.value = null
  cursorBMs.value = null
}

const caliperSummary = computed(() => {
  if (cursorAMs.value === null && cursorBMs.value === null) return null
  const a = cursorAMs.value
  const b = cursorBMs.value
  if (a !== null && b === null) {
    return { text: `游标 A = ${a.toFixed(3)} ms（在画布再次点击放置游标 B 计算时差 Δt）` }
  }
  if (a !== null && b !== null) {
    const dt = b - a
    const pct = a > 0.001 ? ((dt / a) * 100).toFixed(1) : '0.0'
    const ratio = a > 0.001 ? (b / a).toFixed(3) : '1.000'
    return {
      text: `A = ${a.toFixed(3)} ms | B = ${b.toFixed(3)} ms | Δt = ${dt >= 0 ? '+' : ''}${dt.toFixed(3)} ms (${Number(pct) >= 0 ? '+' : ''}${pct}% · ${ratio}×)`,
    }
  }
  return null
})

// 多方案经验累积分布 ECDF 同图叠绘 (支持勾选 2~6 组实验方案同轴对比)
const multiRunOverlayEcdfSvg = computed(() => {
  const activeList = chartRuns.value.filter(
    (r) => overlayRunIds.value.includes(r.id) && (r.metrics?.rounds?.length || 0) > 0,
  )
  const list = activeList.length > 0 ? activeList : selectedRun.value ? [selectedRun.value] : []
  if (!list.length) return null

  const W = 620
  const H = 232
  const padL = 46
  const padR = 18
  const padT = 26
  const padB = 32
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const allTimes: number[] = []
  list.forEach((r) => {
    ;(r.metrics.rounds || []).forEach((pt) => {
      allTimes.push(pt.solo_ms, pt.corun_ms)
    })
  })
  if (!allTimes.length) return null
  const lo = Math.max(0, Math.min(...allTimes) * 0.92)
  const hi = Math.max(lo + 0.8, Math.max(...allTimes) * 1.07)
  const xOf = (ms: number) => {
    const clamped = Math.min(hi, Math.max(lo, ms))
    return padL + ((clamped - lo) / Math.max(0.01, hi - lo)) * innerW
  }
  const yOf = (q: number) => padT + innerH - q * innerH

  const stepOf = (sorted: number[]) => {
    const n = sorted.length
    const cmds = [`M${xOf(sorted[0]).toFixed(1)},${yOf(0).toFixed(1)}`]
    sorted.forEach((v, i) => {
      const cx = xOf(v).toFixed(1)
      const cy = yOf((i + 1) / n).toFixed(1)
      cmds.push(`L${cx},${cy}`)
      if (i + 1 < n) cmds.push(`L${xOf(sorted[i + 1]).toFixed(1)},${cy}`)
    })
    return cmds.join(' ')
  }

  const baseRun = selectedRun.value && (selectedRun.value.metrics?.rounds?.length || 0) > 0 ? selectedRun.value : list[0]
  const baseSolos = (baseRun.metrics.rounds || []).map((p) => p.solo_ms).sort((a, b) => a - b)

  const curves = list.map((r) => {
    const idxInAll = Math.max(0, chartRuns.value.findIndex((x) => x.id === r.id))
    const color = OVERLAY_PALETTE[idxInAll % OVERLAY_PALETTE.length]
    const coruns = (r.metrics.rounds || []).map((p) => p.solo_ms !== undefined ? p.corun_ms : 0).sort((a, b) => a - b)
    const hwm = coruns[coruns.length - 1] || 0
    return {
      id: r.id,
      label: r.name.replace(/^\[演示\]\s*/, '').slice(0, 22),
      color,
      isPrimary: selectedRun.value?.id === r.id,
      coruns,
      path: stepOf(coruns),
      hwm,
      hwmX: xOf(hwm),
    }
  })

  const xTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => {
    const v = lo + t * (hi - lo)
    return { x: xOf(v), label: `${v.toFixed(2)}ms` }
  })

  let crosshair: null | {
    xMs: number
    cx: number
    cy: number
    color: string
    xShort: string
    yShort: string
    xPillX: number
    yPillY: number
    boxX: number
    boxY: number
    boxW: number
    boxH: number
    points: Array<{ id: string | number; label: string; yFmt: string; cy: number; color: string; isPrimary: boolean }>
  } = null

  if (etpHoverMs.value !== null && etpHoverMs.value >= lo && etpHoverMs.value <= hi) {
    const t = etpHoverMs.value
    const cx = xOf(t)
    const rawPts: Array<{ id: string | number; label: string; yVal: number; yFmt: string; cy: number; color: string }> = curves.slice(0, 4).map((cv) => {
      const pct = stepPctAt(cv.coruns, t)
      return {
        id: cv.id,
        label: cv.label.slice(0, 12),
        yVal: pct,
        yFmt: `${pct.toFixed(0)}%`,
        cy: yOf(pct / 100),
        color: cv.color,
      }
    })
    if (baseSolos.length) {
      const sPct = stepPctAt(baseSolos, t)
      rawPts.push({
        id: 'base_solo',
        label: '单核基线',
        yVal: sPct,
        yFmt: `${sPct.toFixed(0)}%`,
        cy: yOf(sPct / 100),
        color: '#3d6b66',
      })
    }
    const vy = etpHoverSvgY.value ?? rawPts[0].cy
    let best = rawPts[0]
    for (const p of rawPts) {
      if (Math.abs(p.cy - vy) < Math.abs(best.cy - vy)) best = p
    }
    const points = rawPts.map((p) => ({ ...p, isPrimary: p.id === best.id }))
    const boxW = 172
    const boxH = 22 + points.length * 13.5
    const boxX = cx + 10 + boxW > W - padR ? Math.max(padL + 4, cx - boxW - 10) : cx + 10
    const boxY = Math.min(padT + innerH - boxH - 3, Math.max(padT + 3, best.cy - boxH / 2))
    crosshair = {
      xMs: t,
      cx,
      cy: best.cy,
      color: best.color,
      xShort: `${t.toFixed(2)}ms`,
      yShort: `${best.yVal.toFixed(0)}%`,
      xPillX: Math.min(W - padR - 76, Math.max(padL, cx - 38)),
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
    lo,
    hi,
    xOf,
    soloPath: baseSolos.length ? stepOf(baseSolos) : '',
    curves,
    xTicks,
    yP50: yOf(0.5),
    yP95: yOf(0.95),
    crosshair,
  }
})

// 多方案对数尾部超越概率叠绘 (Log10 CCDF: P(T > t) = 1 - F(t))
const multiRunOverlayCcdfSvg = computed(() => {
  const base = multiRunOverlayEcdfSvg.value
  if (!base) return null
  const { W, H, padL, padR, padT, padB, innerW, innerH, lo, hi, xOf, xTicks } = base
  const pMin = 0.02
  const lgMin = Math.log10(pMin)
  const lgMax = 0
  const yOfP = (p: number) => {
    const cl = Math.min(1, Math.max(pMin, p))
    return padT + innerH - ((Math.log10(cl) - lgMin) / (lgMax - lgMin)) * innerH
  }
  const buildSurvPath = (sorted: number[]) => {
    if (!sorted.length) return ''
    const n = sorted.length
    const cmds = [`M${xOf(lo).toFixed(1)},${yOfP(1.0).toFixed(1)}`]
    sorted.forEach((v, i) => {
      const pPrev = i === 0 ? 1.0 : Math.max(pMin, (n - i) / n)
      const pNext = Math.max(pMin, (n - i - 0.5) / n)
      const cx = xOf(v).toFixed(1)
      cmds.push(`L${cx},${yOfP(pPrev).toFixed(1)}`)
      cmds.push(`L${cx},${yOfP(pNext).toFixed(1)}`)
    })
    return cmds.join(' ')
  }
  const baseRun =
    selectedRun.value && (selectedRun.value.metrics?.rounds?.length || 0) > 0
      ? selectedRun.value
      : chartRuns.value[0]
  const baseSolos = (baseRun?.metrics?.rounds || []).map((p) => p.solo_ms).sort((a, b) => a - b)
  const curves = base.curves.map((cv) => ({
    ...cv,
    ccdfPath: buildSurvPath(cv.coruns),
  }))
  const yTicks = [
    { y: yOfP(1.0), label: '100%' },
    { y: yOfP(0.5), label: '50%' },
    { y: yOfP(0.1), label: '10%(P90)' },
    { y: yOfP(0.05), label: '5%(P95)' },
  ]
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
    xOf,
    xTicks,
    yTicks,
    soloPath: baseSolos.length ? buildSurvPath(baseSolos) : '',
    curves,
  }
})

// 多方案 Solo → Mean → P95 → Max 哑铃分位区间对照 SVG
const multiRunDumbbellSvg = computed(() => {
  const rows = studioLedgerRows.value.slice(0, 10)
  if (!rows.length) return null
  const W = 620
  const rowH = 22
  const padL = 176
  const padR = 72
  const padT = 20
  const padB = 26
  const H = padT + padB + rows.length * rowH
  const innerW = W - padL - padR
  const minMs = Math.max(0, Math.min(...rows.map((r) => r.solo_ms)) * 0.88)
  const maxMs = Math.max(minMs + 0.5, Math.max(...rows.map((r) => r.hwm_ms)) * 1.08)
  const xOf = (ms: number) => padL + ((ms - minMs) / (maxMs - minMs)) * innerW

  const items = rows.map((r, idx) => {
    const cy = padT + idx * rowH + rowH / 2
    return {
      uid: r.uid,
      sourceId: r.source_id,
      label: r.config_label.slice(0, 21),
      cy,
      xSolo: xOf(r.solo_ms),
      xMean: xOf(Math.max(r.solo_ms, r.mean_ms)),
      xP95: xOf(Math.max(r.mean_ms, r.p95_ms)),
      xHwm: xOf(Math.max(r.p95_ms, r.hwm_ms)),
      hwmText: `${r.hwm_ms.toFixed(1)}ms (${r.hwm_if.toFixed(2)}×)`,
      isSelected: selectedRun.value?.id === r.source_id,
    }
  })

  const xTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => {
    const v = minMs + t * (maxMs - minMs)
    return { x: xOf(v), label: `${v.toFixed(1)}ms` }
  })

  return { W, H, padL, padR, padT, padB, innerW, items, xTicks }
})

// 多方案逐轮配对轨迹折线叠绘 (对比各方案轮间稳定性与极值毛刺)
const multiRunOverlayTraceSvg = computed(() => {
  const activeList = chartRuns.value.filter(
    (r) => overlayRunIds.value.includes(r.id) && (r.metrics?.rounds?.length || 0) > 0,
  )
  const list = activeList.length > 0 ? activeList : selectedRun.value ? [selectedRun.value] : []
  if (!list.length) return null

  const W = 620
  const H = 232
  const padL = 46
  const padR = 18
  const padT = 24
  const padB = 32
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  let maxRounds = 1
  let minMs = Infinity
  let maxMs = 1
  list.forEach((r) => {
    const rds = r.metrics.rounds || []
    maxRounds = Math.max(maxRounds, rds.length)
    rds.forEach((pt) => {
      minMs = Math.min(minMs, pt.solo_ms, pt.corun_ms)
      maxMs = Math.max(maxMs, pt.solo_ms, pt.corun_ms)
    })
  })
  const loY = Math.max(0, (isFinite(minMs) ? minMs : 0) * 0.88)
  const hiY = Math.max(loY + 1, maxMs * 1.12)
  const xOf = (idx: number) =>
    maxRounds <= 1 ? padL + innerW / 2 : padL + (idx / (maxRounds - 1)) * innerW
  const yOf = (ms: number) => padT + innerH - ((ms - loY) / (hiY - loY)) * innerH

  const baseRun = selectedRun.value && (selectedRun.value.metrics?.rounds?.length || 0) > 0 ? selectedRun.value : list[0]
  const soloPath = (baseRun.metrics.rounds || [])
    .map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(p.solo_ms).toFixed(1)}`)
    .join(' ')

  const series = list.map((r) => {
    const idxInAll = Math.max(0, chartRuns.value.findIndex((x) => x.id === r.id))
    const color = OVERLAY_PALETTE[idxInAll % OVERLAY_PALETTE.length]
    const dropped = new Set(r.metrics.summary?.dropped_round_numbers || [])
    const rds = r.metrics.rounds || []
    const path = rds
      .map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(p.corun_ms).toFixed(1)}`)
      .join(' ')
    const nodes = rds.map((p, i) => ({
      round: p.round,
      cx: xOf(i),
      cy: yOf(p.corun_ms),
      corunMs: p.corun_ms,
      netMs: p.net_delay_ms,
      trimmed: dropped.has(p.round),
    }))
    return {
      id: r.id,
      label: r.name.replace(/^\[演示\]\s*/, '').slice(0, 22),
      color,
      isPrimary: selectedRun.value?.id === r.id,
      path,
      nodes,
    }
  })

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => {
    const v = loY + t * (hiY - loY)
    return { y: yOf(v), label: `${v.toFixed(1)}ms` }
  })
  const roundTicks = Array.from({ length: maxRounds }, (_, i) => ({
    x: xOf(i),
    label: `R${i + 1}`,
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
    points: Array<{ id: string | number; label: string; yFmt: string; cy: number; color: string; isPrimary: boolean }>
  } = null

  if (traceHoverIdx.value !== null && maxRounds > 0) {
    const idx = Math.min(maxRounds - 1, Math.max(0, traceHoverIdx.value))
    const cx = xOf(idx)
    const rawPts: Array<{ id: string | number; label: string; yFmt: string; cy: number; color: string }> = []
    for (const sr of series.slice(0, 4)) {
      const nd = sr.nodes[idx]
      if (nd) {
        rawPts.push({
          id: sr.id,
          label: sr.label.slice(0, 11),
          yFmt: `${nd.corunMs.toFixed(2)} ms`,
          cy: nd.cy,
          color: sr.color,
        })
      }
    }
    const baseRd = (baseRun.metrics.rounds || [])[idx]
    if (baseRd) {
      rawPts.push({
        id: 'solo',
        label: '单核基线',
        yFmt: `${baseRd.solo_ms.toFixed(2)} ms`,
        cy: yOf(baseRd.solo_ms),
        color: '#3d6b66',
      })
    }
    if (rawPts.length) {
      const vy = traceHoverSvgY.value ?? rawPts[0].cy
      let best = rawPts[0]
      for (const p of rawPts) {
        if (Math.abs(p.cy - vy) < Math.abs(best.cy - vy)) best = p
      }
      const points = rawPts.map((p) => ({ ...p, isPrimary: p.id === best.id }))
      const boxW = 172
      const boxH = 22 + points.length * 13.5
      const boxX = cx + 10 + boxW > W - padR ? Math.max(padL + 4, cx - boxW - 10) : cx + 10
      const boxY = Math.min(padT + innerH - boxH - 3, Math.max(padT + 3, best.cy - boxH / 2))
      crosshair = {
        cx,
        cy: best.cy,
        color: best.color,
        xHeader: `轮次 X = R${idx + 1}`,
        boxX,
        boxY,
        boxW,
        boxH,
        points,
      }
    }
  }

  return { W, H, padL, padR, padT, padB, innerW, innerH, maxRounds, soloPath, series, yTicks, roundTicks, crosshair }
})

// 单次配对运行逐轮采样的 ECDF 阶梯曲线与双箱线散点 SVG 坐标
const singleRoundDistSvg = computed(() => {
  const pts = selectedRun.value?.metrics?.rounds || []
  if (!pts.length) return null
  const solos = pts.map((p) => p.solo_ms).sort((a, b) => a - b)
  const coruns = pts.map((p) => p.corun_ms).sort((a, b) => a - b)
  const W = 560
  const H = 200
  const padL = 48
  const padR = 20
  const padT = 20
  const padB = 32
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const loX = Math.max(0, solos[0] * 0.9)
  const hiX = Math.max(loX + 1, coruns[coruns.length - 1] * 1.08)
  const xOf = (ms: number) => padL + ((ms - loX) / (hiX - loX)) * innerW
  const yCdf = (q: number) => padT + innerH - q * innerH

  const stepOf = (arr: number[]) => {
    const n = arr.length
    const cmds = [`M${xOf(arr[0]).toFixed(1)},${yCdf(0).toFixed(1)}`]
    arr.forEach((v, i) => {
      const cx = xOf(v).toFixed(1)
      const cy = yCdf((i + 1) / n).toFixed(1)
      cmds.push(`L${cx},${cy}`)
      if (i + 1 < n) cmds.push(`L${xOf(arr[i + 1]).toFixed(1)},${cy}`)
    })
    return cmds.join(' ')
  }

  const qOf = (arr: number[], q: number) => {
    const pos = q * (arr.length - 1)
    const lo = Math.floor(pos)
    const hi = Math.min(arr.length - 1, lo + 1)
    return arr[lo] * (1 - (pos - lo)) + arr[hi] * (pos - lo)
  }

  const mkBox = (arr: number[], cy: number, label: string, color: string) => ({
    label,
    color,
    cy,
    xMin: xOf(arr[0]),
    xQ1: xOf(qOf(arr, 0.25)),
    xMed: xOf(qOf(arr, 0.5)),
    xQ3: xOf(qOf(arr, 0.75)),
    xMax: xOf(arr[arr.length - 1]),
    dots: arr.map((v, i) => ({ x: xOf(v), y: cy + (((i % 5) - 2) * 3.2), val: v })),
  })

  const xTicks = [0, 0.25, 0.5, 0.75, 1].map((r) => {
    const v = loX + r * (hiX - loX)
    return { x: xOf(v), label: `${v.toFixed(1)}ms` }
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
    soloEcdf: stepOf(solos),
    corunEcdf: stepOf(coruns),
    yP50: yCdf(0.5),
    yP95: yCdf(0.95),
    boxes: [
      mkBox(solos, padT + innerH * 0.32, 'Solo 隔离采样', '#3d6b66'),
      mkBox(coruns, padT + innerH * 0.72, 'Co-Run 受扰采样', '#2b4c7e'),
    ],
    xTicks,
  }
})

// 将当前单测页全部已完成方案转换为 MultiChartGallery 通用数据结构
const studioLedgerRows = computed<DataLedgerRow[]>(() => {
  return chartRuns.value.map((r) => {
    const s = r.metrics.summary!
    const ss = s.slow_and_steady
    const rds = r.metrics.rounds || []
    const cores: CoreInterfererSpec[] = (r.config as any)?.interferers || []
    const act = cores.filter((c) => c.enabled)
    const prims = new Set(act.map((c) => c.primitive))
    const dom =
      act.length === 0
        ? r.name.includes('Cache') && r.name.includes('TLB')
          ? 'hetero'
          : r.name.includes('Cache')
            ? 'cache'
            : r.name.includes('DRAM') || r.name.includes('Row')
              ? 'row_buffer'
              : 'hetero'
        : prims.size >= 2
          ? 'hetero'
          : act[0].primitive
    const solo = Math.max(0.01, Number(s.solo_mean_ms || 10))
    const mean = Number(s.corun_mean_ms || solo)
    const p95 = Number(ss?.corun_p95_ms || mean * 1.02)
    const hwm =
      Number(ss?.corun_max_ms || 0) ||
      (rds.length ? Math.max(...rds.map((pt) => pt.corun_ms)) : p95)
    return {
      uid: `studio:${r.id}`,
      source_kind: r.is_demo ? 'REF' : 'SINGLE',
      source_id: r.id,
      source_title: r.name,
      board_id: r.board_id,
      board_name: currentBoard.value?.name || 'ARM64',
      program_key: (r.config as any)?.victim?.kind || 'sliding_window_2d',
      program_name: (r.config as any)?.victim?.kind || 'CPU 0 受测程序',
      config_label: r.name.replace(/^\[演示\]\s*/, ''),
      dominant_channel: dom,
      active_cores: act.length || (r.name.includes('单核') || r.name.includes('1C') ? 1 : 3),
      total_ws_kb: act.reduce((acc, c) => acc + (c.working_set_kb || 0), 0) || boardLlcKb.value * 2,
      core_summary: '',
      interferers: cores,
      rounds_n: Number(s.total_rounds || rds.length || 6),
      solo_ms: solo,
      overhead_ms: Number(s.overhead_mean_ms || 0),
      min_ms: rds.length ? Math.min(...rds.map((pt) => pt.corun_ms)) : mean,
      mean_ms: mean,
      p50_ms: Number(ss?.corun_p50_ms || mean),
      p95_ms: p95,
      hwm_ms: hwm,
      net_delay_ms: Number(s.net_delay_mean_ms || 0),
      net_pct: Number(s.net_delay_pct || 0),
      if_trim: Number(s.slowdown_ratio || 1),
      p95_if: Number((p95 / solo).toFixed(3)),
      hwm_if: Number((hwm / solo).toFixed(3)),
      cv_pct: Number(ss?.cv_pct || 1.2),
      p_value: Number(s.p_value || 0),
      significant_3pct: Boolean(s.significant_3pct),
      temp_c: s.max_temp_c ?? null,
      created_at: r.created_at,
      starred: false,
      archived: false,
      dataset_group: r.is_demo ? '标准参考集' : '实板精测集',
      note: '',
    }
  })
})

const studioGalleryRows = computed<DataLedgerRow[]>(() =>
  studioLedgerRows.value.length > 0 ? studioLedgerRows.value : measuredLedgerRows.value,
)

const allStudioChartCandidates = computed<DataLedgerRow[]>(() => {
  const seen = new Set<string>()
  const out: DataLedgerRow[] = []
  for (const r of [...studioLedgerRows.value, ...measuredLedgerRows.value]) {
    if (!seen.has(r.uid)) {
      seen.add(r.uid)
      out.push(r)
    }
  }
  return out
})

function buildDefaultInterferers(totalCores: number, llcKb: number, vicCid = 0): CoreInterfererSpec[] {
  const bgIds: number[] = []
  for (let cid = 0; cid < Math.max(2, totalCores); cid++) {
    if (cid !== vicCid) bgIds.push(cid)
  }
  const count = bgIds.length
  const defaults: Array<Partial<CoreInterfererSpec>> = [
    { primitive: 'cache', working_set_kb: llcKb, stride_bytes: 64, access_mode: 'write', enabled: true },
    { primitive: 'row_buffer', working_set_kb: llcKb * 2, stride_bytes: 8192, access_mode: 'random', enabled: count >= 2 },
    { primitive: 'tlb', working_set_kb: 2048, stride_bytes: 4096, access_mode: 'read_write', enabled: count >= 3 },
  ]
  const list: CoreInterfererSpec[] = []
  bgIds.forEach((cid, idx) => {
    const tpl = defaults[idx] || {
      primitive: 'memory',
      working_set_kb: llcKb * 2,
      stride_bytes: 64,
      access_mode: 'write',
      enabled: false,
    }
    list.push({
      core_id: cid,
      enabled: tpl.enabled ?? false,
      source_mode: 'synthetic',
      primitive: tpl.primitive || 'cache',
      working_set_kb: tpl.working_set_kb || llcKb,
      stride_bytes: tpl.stride_bytes || 64,
      access_mode: tpl.access_mode || 'write',
      duty_pct: 100,
      real_prog_key: '',
      real_prog_label: '',
      shell_command: '',
      custom_c_code: `#define LINE_STEP 64 // @param enum(64,128,256,512) default=64 unit="B" label="脏写步长"
/* buf: 该核独占缓冲区, len: 字节数, sink: 防优化累加器 */
for (size_t i = 0; i < len; i += LINE_STEP) {
    buf[i] = (uint8_t)(buf[i] + 1);
    sink += buf[i];
}`,
      tag_params: { LINE_STEP: 64 },
    })
  })
  return list
}

async function reloadCatalogForBoard() {
  if (interferers.value.length === 0) {
    interferers.value = buildDefaultInterferers(boardCores.value, boardLlcKb.value, victimCoreId.value)
  }
  contentionApi
    .listCLibrary(selectedBoardId.value || undefined)
    .then((r) => {
      cLibraryPrograms.value = r.data.programs || []
    })
    .catch(() => {})
  try {
    const res = await contentionApi.catalog(boardLlcKb.value, boardCores.value)
    if (res.data.primitives?.length) primitives.value = res.data.primitives
    if (res.data.victim_templates?.length) victimTemplates.value = res.data.victim_templates
    presets.value = res.data.presets || []
    interferers.value = buildDefaultInterferers(boardCores.value, boardLlcKb.value, victimCoreId.value)
    victim.value.working_set_kb = boardLlcKb.value
  } catch (err: any) {
    if (interferers.value.length === 0) {
      interferers.value = buildDefaultInterferers(boardCores.value, boardLlcKb.value, victimCoreId.value)
    }
    errorBanner.value = `加载多核干扰原语目录失败：${err.response?.data?.detail || err.message}`
  }
}

async function initStudioBoardAndCatalog() {
  errorBanner.value = ''
  if (interferers.value.length === 0) {
    interferers.value = buildDefaultInterferers(4, 1024)
  }
  try {
    const bRes = await boardApi.list()
    boards.value = bRes.data
    if (boards.value.length > 0) {
      const online = boards.value.find((b) => b.status === 'online' || b.status === 'busy') || boards.value[0]
      if (selectedBoardId.value === online.id) {
        await reloadCatalogForBoard()
        await loadRuns()
      } else {
        selectedBoardId.value = online.id
      }
    } else {
      await reloadCatalogForBoard()
    }
  } catch (err: any) {
    await reloadCatalogForBoard()
    errorBanner.value = `加载开发板列表失败：${err.response?.data?.detail || err.message}`
  }
}

async function loadRuns() {
  refreshMeasuredParamAnchors()
  try {
    const res = await contentionApi.listRuns(selectedBoardId.value || undefined)
    runs.value = res.data
    if (!selectedRun.value && runs.value.length > 0) {
      const detail = await contentionApi.getRun(runs.value[0].id)
      selectedRun.value = detail.data
    }
    if (overlayRunIds.value.length === 0 && runs.value.length > 0) {
      overlayRunIds.value = runs.value.slice(0, 3).map((r) => r.id)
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
  window.addEventListener('keydown', onStudioGlobalKeydown)
  await initStudioBoardAndCatalog()
  if (studioTab.value === 'manual') {
    applyRouteStageQuery(route.query.step, route.query.view, route.query.inspect)
  }
})

onUnmounted(() => {
  window.removeEventListener('keydown', onStudioGlobalKeydown)
  stopPolling()
  if (previewDebounceTimer) {
    clearTimeout(previewDebounceTimer)
    previewDebounceTimer = null
  }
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
  schemeNameLock.value = null
  const vcid = victimCoreId.value
  const bgIds = physicalCoreIds.value.filter((c) => c !== vcid)
  interferers.value = bgIds.map((cid, idx) => {
    const item = p.interferers[idx] || p.interferers[0]
    return {
      ...item,
      core_id: cid,
      source_mode: item.source_mode || 'synthetic',
      custom_c_code:
        item.custom_c_code ||
        `for (size_t i = 0; i < len; i += 64) {\n    buf[i] = (uint8_t)(buf[i] + 1);\n    sink += buf[i];\n}`,
    }
  })
  if (showCodeDrawer.value && !useCustomFullSource.value) {
    refreshCodePreview()
  }
}

function onVictimKindChange() {
  importedVictimTitle.value = ''
  const tpl = victimTemplates.value.find((t) => t.key === victim.value.kind)
  if (tpl) {
    victim.value.working_set_kb = tpl.default_kb
    victim.value.iterations = tpl.default_iters
  }
}

const victimParamSpec = computed<PrimitiveParamSpec>(() =>
  getPrimitiveParamSpec('victim_c', boardLlcKb.value, {
    workingSetKb: victim.value.working_set_kb,
    iterations: victim.value.iterations,
  }),
)

function specOfCore(ic: CoreInterfererSpec): PrimitiveParamSpec {
  return getPrimitiveParamSpec(ic.primitive, boardLlcKb.value, {
    workingSetKb: ic.working_set_kb,
    strideBytes: ic.stride_bytes,
    accessMode: ic.access_mode,
    dutyPct: ic.duty_pct ?? 100,
  })
}

function clampCoreParams(ic: CoreInterfererSpec) {
  const sp = specOfCore(ic)
  const ws = Number(ic.working_set_kb)
  ic.working_set_kb = Number.isFinite(ws)
    ? Math.min(sp.wsMax, Math.max(sp.wsMin, Math.round(ws)))
    : boardLlcKb.value
  if (sp.strideFixed) {
    ic.stride_bytes = sp.strideMin
  } else if (ic.primitive !== 'custom_c') {
    const st = Number(ic.stride_bytes)
    ic.stride_bytes = Number.isFinite(st)
      ? Math.min(sp.strideMax, Math.max(sp.strideMin, Math.round(st)))
      : sp.strideMin
  }
  const dt = Number(ic.duty_pct ?? 100)
  ic.duty_pct = Number.isFinite(dt)
    ? Math.min(sp.dutyMax, Math.max(sp.dutyMin, Math.round(dt)))
    : 100
  if (!sp.modeOptions.some((m) => m.value === ic.access_mode)) {
    ic.access_mode = sp.modeOptions[0]?.value || 'write'
  }
}

function applyCoreRecommended(ic: CoreInterfererSpec) {
  const sp = specOfCore(ic)
  ic.working_set_kb = sp.wsDefault
  ic.stride_bytes = sp.strideDefault
  ic.access_mode = sp.modeDefault
  ic.duty_pct = sp.dutyDefault
}

function onCorePrimitiveChange(ic: CoreInterfererSpec) {
  applyCoreRecommended(ic)
}

function handleApplyRecommendedFromChart(primKey: string) {
  const sp = getPrimitiveParamSpec(primKey, boardLlcKb.value)
  let touched = 0
  interferers.value.forEach((ic) => {
    if (ic.enabled) {
      ic.primitive = primKey
      applyCoreRecommended(ic)
      touched++
    }
  })
  if (touched === 0 && interferers.value[0]) {
    interferers.value[0].enabled = true
    interferers.value[0].primitive = primKey
    applyCoreRecommended(interferers.value[0])
  }
  appliedTuneToast.value = `已将「${sp.title}」的 ★ 推荐参数载入激活后台核（${sp.wsDefault}KiB / ${sp.strideDefault}B / ${sp.modeDefault} / ${sp.dutyDefault}%）`
}

async function handleSendParamSweepToBatch(payload: {
  primitive: string
  sweepType: 'stride_sweep' | 'ws_llc_sweep' | 'duty_sweep' | 'core_scaling' | 'mode_sweep'
}) {
  try {
    const res = await contentionApi.generateBatchSweep({
      sweep_type: payload.sweepType,
      llc_kb: boardLlcKb.value,
      total_cores: boardCores.value,
      base_primitive: payload.primitive,
      active_cores: Math.max(1, boardCores.value - 1),
    })
    const incoming = res.data.configs.map((c, idx) => ({
      ...c,
      id: `${c.id || payload.sweepType}_${Date.now()}_${idx}`,
    }))
    batchQueue.value = [...batchQueue.value, ...incoming]
    studioTab.value = 'batch'
  } catch (err: any) {
    errorBanner.value = `生成参数扫描队列失败：${err.response?.data?.detail || err.message}`
  }
}

function clampVictimParams() {
  const ws = Number(victim.value.working_set_kb)
  victim.value.working_set_kb = Number.isFinite(ws)
    ? Math.min(32768, Math.max(32, Math.round(ws)))
    : boardLlcKb.value
  const it = Number(victim.value.iterations)
  victim.value.iterations = Number.isFinite(it)
    ? Math.min(500, Math.max(1, Math.round(it)))
    : 4
}

function clampRounds() {
  const r = Number(rounds.value)
  rounds.value = Number.isFinite(r) ? Math.min(20, Math.max(3, Math.round(r))) : 6
}

async function refreshCodePreview() {
  loadingCode.value = true
  try {
    const payload = {
      name: runName.value,
      board_id: selectedBoardId.value || 1,
      rounds: rounds.value,
      victim: victim.value,
      interferers: interferers.value,
      override_full_c_source: '',
    }
    const [cRes, asmRes] = await Promise.all([
      contentionApi.previewCode(payload),
      contentionApi.inspectAsm(payload, false),
    ])
    generatedBaselineCode.value = cRes.data.c_source
    previewCode.value = cRes.data.c_source
    asmPreviewCode.value = asmRes.data.asm_source
    asmArchLabel.value = asmRes.data.arch
    asmLiveOnBoard.value = false
    useCustomFullSource.value = false
  } catch (err: any) {
    errorBanner.value = `生成源码/汇编预览失败：${err.response?.data?.detail || err.message}`
  } finally {
    loadingCode.value = false
  }
}

async function fetchLiveBoardAsm() {
  if (!selectedBoardId.value) {
    errorBanner.value = '请先选择在线开发板再提取实板 gcc -O2 -S 汇编'
    return
  }
  loadingAsm.value = true
  errorBanner.value = ''
  try {
    const res = await contentionApi.inspectAsm(
      {
        name: runName.value,
        board_id: selectedBoardId.value,
        rounds: rounds.value,
        victim: victim.value,
        interferers: interferers.value,
        override_full_c_source: useCustomFullSource.value ? previewCode.value : '',
      },
      true,
    )
    asmPreviewCode.value = res.data.asm_source
    asmArchLabel.value = res.data.arch
    asmLiveOnBoard.value = res.data.mode === 'board_gcc_live'
    codeDrawerMode.value = 'c_asm'
  } catch (err: any) {
    errorBanner.value = `实板 gcc -O2 -S 汇编提取失败（零重试快速返回）：${err.response?.data?.detail || err.message}`
  } finally {
    loadingAsm.value = false
  }
}

async function toggleCodeDrawer(mode?: 'c_asm' | 'c_diff') {
  if (mode && showCodeDrawer.value && codeDrawerMode.value !== mode) {
    codeDrawerMode.value = mode
    if (!previewCode.value || !asmPreviewCode.value) {
      await refreshCodePreview()
    }
    return
  }
  if (mode) {
    codeDrawerMode.value = mode
  }
  showCodeDrawer.value = !showCodeDrawer.value
  if (showCodeDrawer.value && (!previewCode.value || !asmPreviewCode.value)) {
    await refreshCodePreview()
  }
}

async function launchOnBoard() {
  if (!selectedBoardId.value) {
    errorBanner.value = '请先选择一块在线的 Linux 开发板'
    return
  }
  clampRounds()
  if (victim.value.kind !== 'shell_cmd') clampVictimParams()
  interferers.value.forEach((ic) => {
    if (ic.enabled && !isInterfererRealMode(ic)) clampCoreParams(ic)
  })
  errorBanner.value = ''
  launching.value = true
  try {
    const res = await contentionApi.startRun({
      name: runName.value.trim() || '多核争用实测',
      board_id: selectedBoardId.value,
      rounds: rounds.value,
      collect_pmu: collectPmu.value,
      victim: { ...victim.value, core_id: victimCoreId.value },
      interferers: interferers.value.filter((c) => c.core_id !== victimCoreId.value),
      override_full_c_source: useCustomFullSource.value ? previewCode.value : '',
    })
    runs.value.unshift(res.data)
    selectedRun.value = res.data
    stageView.value = 'timing'
    manualStep.value = 7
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
          trimmed_rounds: rds.length,
          dropped_round_numbers: [],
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
          slow_and_steady: {
            sample_n: rds.length,
            solo_p50_ms: soloBase,
            solo_p95_ms: Number((soloBase + 0.06).toFixed(3)),
            corun_p50_ms: corunMean,
            corun_p90_ms: Number((corunMean + 0.25).toFixed(3)),
            corun_p95_ms: Number((corunMean + 0.42).toFixed(3)),
            corun_p99_ms: Number((corunMean + 0.51).toFixed(3)),
            corun_max_ms: Number((corunMean + 0.54).toFixed(3)),
            corun_iqr_ms: 0.16,
            cv_pct: 1.24,
            slowdown_p50: Number((corunMean / soloBase).toFixed(3)),
            slowdown_p90: Number(((corunMean + 0.25) / soloBase).toFixed(3)),
            slowdown_p95: Number(((corunMean + 0.42) / soloBase).toFixed(3)),
            slowdown_p99: Number(((corunMean + 0.51) / soloBase).toFixed(3)),
            slowdown_max: Number(((corunMean + 0.54) / soloBase).toFixed(3)),
            median_ci95: [
              Number(((corunMean - 0.18) / soloBase).toFixed(3)),
              Number(((corunMean + 0.19) / soloBase).toFixed(3)),
            ],
            p95_ci95: [
              Number(((corunMean + 0.15) / soloBase).toFixed(3)),
              Number(((corunMean + 0.52) / soloBase).toFixed(3)),
            ],
            median_ci_var_pct: 0.95,
            p95_ci_var_pct: 1.52,
            is_steady_ci_5pct: true,
            wilcoxon_p: 0.00781,
            solo_ecdf: [],
            corun_ecdf: [],
          },
        },
      },
    }
  }

  demoRuns.value = [
    mkDemo(-101, '[参考样本] 三核异构混合干扰 (缓存+跨行+TLB)', 11.73, 0.14, 7.62, [0.05, -0.48, 0.08, -0.04, 0.11, -0.02, 0.54, 0.03]),
    mkDemo(-102, '[参考样本] 三核共享缓存连续写入 (3×1024KiB)', 11.73, 0.14, 6.18, [0.04, -0.39, 0.09, -0.06, 0.02, 0.05, 0.44, -0.01]),
    mkDemo(-103, '[参考样本] 双核未饱和对照 (半缓存+主存只读)', 11.73, 0.11, 3.45, [0.02, -0.26, 0.06, -0.03, 0.04, 0.01, 0.31, -0.02]),
    mkDemo(-104, '[参考样本] 单核轻量缓存写入 (512KiB)', 11.73, 0.07, 1.52, [0.01, -0.18, 0.04, -0.02, 0.03, -0.01, 0.21, 0.02]),
  ]
  selectedRun.value = demoRuns.value[0]
  overlayRunIds.value = demoRuns.value.slice(0, 3).map((r) => r.id)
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
    duty_pct: Number(ic.duty_pct || 100),
    custom_c_code: ic.custom_c_code || defaultSnippet,
  }))
  schemeNameLock.value = null
  if (!runNameManuallyEdited.value) {
    runName.value = autoIntentRunName.value
  }
  useCustomFullSource.value = false
  studioTab.value = 'manual'
  appliedTuneToast.value = `已将自动调参优选配置「${payload.label}」载入逐核编排器，可直接预览 C11 源码或启动多轮配对精测`
}

function handleLaunchFrameworkAutoTune(mode: string) {
  selectedAutoTuneMode.value = mode
  studioTab.value = 'autotune'
}

function enqueueCurrentConfigToBatch() {
  const cloned = interferers.value.map((ic) => ({ ...ic }))
  const active = cloned.filter((c) => c.enabled)
  const sumStr =
    active.length === 0
      ? '0C (无干扰)'
      : `${active.length}C · ` +
        active
          .map((c) => `C${c.core_id}:${c.primitive}(${c.working_set_kb}K/${c.stride_bytes}B)`)
          .join(' + ')
  batchQueue.value = [
    ...batchQueue.value,
    {
      id: `manual_${Date.now()}_${batchQueue.value.length + 1}`,
      label: runName.value.trim() || `手工编排干扰 #${batchQueue.value.length + 1}`,
      source_tag: 'MANUAL',
      summary: sumStr,
      interferers: cloned,
    },
  ]
  appliedTuneToast.value = `已将当前干扰配置加入批量测试队列（当前共 ${batchQueue.value.length} 组），可前往「批量干扰测试」一键运行`
}

function handleSendSuiteToBatch(payload: {
  suite: Array<{ label: string; interferers: CoreInterfererSpec[] }>
  jobName: string
}) {
  const mapped: BatchQueuedConfig[] = payload.suite.map((item, idx) => ({
    id: `tune_suite_${Date.now()}_${idx}`,
    label: `${payload.jobName} · #${idx + 1} ${item.label}`,
    source_tag: 'AUTOTUNE',
    interferers: item.interferers.map((ic) => ({ ...ic })),
  }))
  batchQueue.value = mapped
  studioTab.value = 'batch'
  appliedTuneToast.value = `已将自动调参优选套件（共 ${mapped.length} 组配置）载入批量批跑队列，勾选全量受测程序即可一键启动板端批跑`
}

function handleEnqueueFromWorkbook(payload: {
  interferers: CoreInterfererSpec[]
  label: string
}) {
  batchQueue.value = [
    ...batchQueue.value,
    {
      id: `wb_${Date.now()}_${batchQueue.value.length + 1}`,
      label: payload.label,
      source_tag: 'WORKBOOK',
      interferers: payload.interferers.map((ic) => ({ ...ic })),
    },
  ]
  appliedTuneToast.value = `已从实验数据总库将配置「${payload.label}」压入批量批跑队列（当前共 ${batchQueue.value.length} 组）`
}

// 三相同步配对时序与高水位 (HWM) 阻塞延长剖面计算
const phaseTimelineData = computed(() => {
  const s = selectedRun.value?.metrics?.summary
  if (!s || !s.corun_mean_ms) return null
  const rds = selectedRun.value?.metrics?.rounds || []
  const solo = Number(s.solo_mean_ms || 1)
  const ovh = Number(s.overhead_mean_ms || 0)
  const net = Number(s.net_delay_mean_ms || 0)
  const corunMean = Number(s.corun_mean_ms || solo + ovh + net)
  const hwmRaw =
    Number(s.slow_and_steady?.corun_max_ms || 0) ||
    (rds.length ? Math.max(...rds.map((x) => x.corun_ms)) : corunMean)
  const hwm = Math.max(corunMean, Number(hwmRaw.toFixed(3)))
  const p95 = Number(s.slow_and_steady?.corun_p95_ms || corunMean)
  const scaleMax = Math.max(hwm * 1.12, 1)

  const pct = (v: number) => Number(Math.min(100, Math.max(0, (v / scaleMax) * 100)).toFixed(2))
  const ticks = [0, 0.25, 0.5, 0.75, 1.0].map((r) => ({
    pct: r * 100,
    ms: (scaleMax * r).toFixed(2),
  }))

  const activeDaemons = interferers.value.slice(0, 3).map((ic) => ({
    coreId: ic.core_id,
    enabled: ic.enabled,
    label: ic.enabled ? `${primShortLabel[ic.primitive] || ic.primitive} (${ic.working_set_kb}KiB)` : 'IDLE',
  }))

  return {
    solo,
    ovh,
    net,
    corunMean,
    p95,
    hwm,
    hwmIf: Number((hwm / Math.max(0.001, solo)).toFixed(3)),
    soloW: pct(solo),
    ovhW: pct(ovh),
    netW: pct(net),
    p95X: pct(p95),
    hwmX: pct(hwm),
    ticks,
    activeDaemons,
  }
})

// 端到端执行时间剖面与高水位 (HWM) 数据总表
const timingProfileRows = computed(() => {
  let maxGlobalHwm = 0.01
  const pre = chartRuns.value.map((r, idx) => {
    const s = r.metrics.summary!
    const ss = s.slow_and_steady
    const rds = r.metrics.rounds || []
    const solo = Number(s.solo_mean_ms || 0)
    const meanNum = Number(s.corun_mean_ms || 0)
    const ovhNum = Number(s.overhead_mean_ms || 0)
    const netNum = Number(s.net_delay_mean_ms || 0)
    const hwm =
      Number(ss?.corun_max_ms || 0) ||
      (rds.length ? Math.max(...rds.map((pt) => pt.corun_ms)) : meanNum)
    if (hwm > maxGlobalHwm) maxGlobalHwm = hwm
    const minCorun = rds.length ? Math.min(...rds.map((pt) => pt.corun_ms)) : meanNum
    const tailNum = Math.max(0, hwm - solo - ovhNum - netNum)
    return {
      run: r,
      id: r.id,
      color: OVERLAY_PALETTE[idx % OVERLAY_PALETTE.length],
      isOverlay: overlayRunIds.value.includes(r.id),
      name: r.name.replace(/^\[演示\]\s*/, ''),
      isDemo: Boolean(r.is_demo),
      nLabel: `${s.trimmed_rounds}/${s.total_rounds}`,
      soloNum: solo,
      ovhNum,
      netNum,
      tailNum,
      hwmNum: hwm,
      soloMs: solo.toFixed(3),
      ovhMs: ovhNum.toFixed(3),
      minMs: minCorun.toFixed(3),
      meanMs: meanNum.toFixed(3),
      p50Ms: Number(ss?.corun_p50_ms || meanNum).toFixed(3),
      p95Ms: Number(ss?.corun_p95_ms || meanNum).toFixed(3),
      p95Ci: ss?.p95_ci95 ? `[${ss.p95_ci95[0]}×, ${ss.p95_ci95[1]}×]` : '—',
      hwmMs: hwm.toFixed(3),
      hwmIf: (hwm / Math.max(0.001, solo)).toFixed(3),
      netMs: netNum.toFixed(3),
      netPct: Number(s.net_delay_pct || 0).toFixed(2),
      ifTrim: Number(s.slowdown_ratio || 1).toFixed(3),
      cvPct: ss?.cv_pct !== undefined ? `${ss.cv_pct}%` : `±${s.net_delay_std_ms}ms`,
      pVal: Number(s.p_value || 0).toFixed(4),
      sig: Boolean(s.significant_3pct),
      highJitter: !s.significant_3pct && Math.abs(Number(s.net_delay_pct || 0)) >= 3.0,
    }
  })
  return pre.map((item) => {
    const tot = Math.max(0.01, item.soloNum + item.ovhNum + item.netNum + item.tailNum)
    const denom = splitDecompNorm.value ? tot : maxGlobalHwm * 1.04
    return {
      ...item,
      hwmBarPct: Number(Math.min(100, Math.max(5, (item.hwmNum / maxGlobalHwm) * 100)).toFixed(1)),
      wSoloPct: Number(((item.soloNum / denom) * 100).toFixed(2)),
      wOvhPct: Number(((item.ovhNum / denom) * 100).toFixed(2)),
      wNetPct: Number(((item.netNum / denom) * 100).toFixed(2)),
      wTailPct: Number(((item.tailNum / denom) * 100).toFixed(2)),
      netShareOfHwm: Number(((item.netNum / tot) * 100).toFixed(1)),
    }
  })
})

function clearDemoRuns() {
  demoRuns.value = []
  if (selectedRun.value?.is_demo) {
    selectedRun.value = runs.value[0] || null
  }
  overlayRunIds.value = runs.value.slice(0, 3).map((r) => r.id)
}

function selectRunById(ev: Event) {
  const targetId = Number((ev.target as HTMLSelectElement).value)
  const hit = allDisplayRuns.value.find((r) => r.id === targetId)
  if (hit) selectHistoryRun(hit)
}

const rtDeadlineMult = ref<number>(2.0)

// 目标开发板处理器微架构与嵌入式实时运行环境画像
const boardMicroarchProfile = computed(() => {
  const b = currentBoard.value
  const hw = b?.hw_info
  const llc = boardLlcKb.value || 1024
  const rawDesc = `${b?.name || ''} ${hw?.cpu_name || ''} ${hw?.model || ''}`.toLowerCase()

  let uarch = 'ARMv8-A Cortex-A72 (3-Wide 乱序超标量 OoO · 高 MLP)'
  let l1Spec = 'L1I 48KiB + L1D 32KiB (64B Line)'
  let llcSpec = `共享 L2/LLC ${llc}KiB (16-Way 组相联 · MSHR)`
  let tlbSpec = 'L1 dTLB 32项 + L2 TLB 1024项 (4KiB Page)'
  let memSpec = 'MOESI 嗅探互连 + LPDDR4 Bank 行缓冲'

  if (rawDesc.includes('a76') || rawDesc.includes('pi 5') || rawDesc.includes('pi5') || llc >= 2048) {
    uarch = 'ARMv8.2-A Cortex-A76 (4-Wide 乱序超标量 OoO)'
    l1Spec = 'L1I 64KiB + L1D 64KiB (64B Line)'
    llcSpec = `私有 L2 512KiB + 共享 L3/LLC ${llc}KiB (16-Way · MSHR)`
    tlbSpec = 'L1 dTLB 48项 + L2 TLB 1280项 (4KiB Page)'
    memSpec = 'MOESI 一致性互连 + LPDDR4X 多 Bank 行缓冲'
  } else if (rawDesc.includes('a53') || rawDesc.includes('pi 3') || rawDesc.includes('pi3') || llc <= 512) {
    uarch = 'ARMv8-A Cortex-A53 (2-Wide 顺序双发射 In-Order)'
    l1Spec = 'L1I 32KiB + L1D 32KiB (64B Line)'
    llcSpec = `共享 L2/LLC ${llc}KiB (16-Way 组相联)`
    tlbSpec = 'L1 dTLB 10项 + L2 TLB 512项 (4KiB Page)'
    memSpec = 'ACE/AXI 一致性互连 + LPDDR2 存储体行缓冲'
  }

  const gov = hw?.governor || 'performance'
  const freq = hw?.freq_mhz ? `${hw.freq_mhz}MHz` : '锁频运行'
  const temp = hw?.temp_c ? `${hw.temp_c}°C` : '<65°C 无热降频'
  const rtEnv = hw?.is_rt_kernel
    ? `PREEMPT_RT · ${gov} (${freq}) · ${temp}`
    : `SCHED_RR 绑核隔离 · ${gov} (${freq}) · ${temp}`

  return {
    uarch,
    l1Spec,
    llcSpec,
    tlbSpec,
    memSpec,
    rtEnv,
    tipArch: `处理器流水线: ${uarch}\n私有缓存层次: ${l1Spec}\n共享末级缓存: ${llcSpec}\n虚实地址转换: ${tlbSpec}\n片上互连与主存: ${memSpec}`,
    tipRt: `实时调度隔离: CPU 0 独占绑定受测任务，pthread_barrier 纳秒级同步起跑\nDVFS 定频控制: CPUFreq=${gov} (${freq})，消除动态变频周期漂移\n热节流保护: 当前 SoC 结温 ${temp}，运行于 /dev/shm 内存盘零外存 I/O 抖动`,
  }
})

// 选中实验记录的「嵌入式实时性 (WCET / Deadline / Jitter)」与「计算机体系结构瓶颈」联合指标解算
const rtArchSummary = computed(() => {
  const r = selectedRun.value
  const s = r?.metrics?.summary
  if (!r || !s || !s.corun_mean_ms) return null
  const rds = r.metrics?.rounds || []
  const ss = s.slow_and_steady
  const soloMean = Number(s.solo_mean_ms || 1)
  const soloBcet = rds.length ? Math.min(...rds.map((p) => Number(p.solo_ms))) : soloMean
  const ovhMean = Number(s.overhead_mean_ms || 0)
  const corunMean = Number(s.corun_mean_ms || soloMean)
  const corunBcet = rds.length ? Math.min(...rds.map((p) => Number(p.corun_ms))) : corunMean
  const wcetObs = Math.max(
    corunMean,
    Number(ss?.corun_max_ms || 0) || (rds.length ? Math.max(...rds.map((p) => Number(p.corun_ms))) : corunMean),
  )
  const p50 = Number(ss?.corun_p50_ms || corunMean)
  const p95 = Number(ss?.corun_p95_ms || wcetObs)
  const jitterMs = Math.max(0, wcetObs - corunBcet)
  const tailSpreadMs = Math.max(0, wcetObs - p50)
  const wcetSlowdown = wcetObs / Math.max(0.001, soloMean)
  const meanSlowdown = Number(s.slowdown_ratio || corunMean / Math.max(0.001, soloMean))
  const deadlineMs = Number((soloMean * rtDeadlineMult.value).toFixed(2))
  const slackMs = Number((deadlineMs - wcetObs).toFixed(2))
  const deadlineMet = slackMs >= 0

  // 推断本次实验配置主导的体系结构共享硬件争用机理
  const cfg = (r.config || {}) as Record<string, any>
  const activeIfs: Array<Record<string, any>> = (Array.isArray(cfg.interferers) ? cfg.interferers : []).filter(
    (c) => c.enabled,
  )
  const primSet = new Set(activeIfs.map((c) => String(c.primitive || 'cache')))
  const llc = boardLlcKb.value || 1024
  let archMechanism = '16-Way Shared LLC 组相联冲突驱逐与脏缓存行回写争用'
  let archShort = 'Shared LLC 驱逐与写回队列'
  if (activeIfs.length === 0 && !r.is_demo) {
    archMechanism = '单核隔离无后台跨核存储争用'
    archShort = '无跨核争用'
  } else if (primSet.size >= 2 || primSet.has('tim_duty_mixer')) {
    archMechanism = '多通道异构耦合争用 (Shared LLC + MSHR 队列 + dTLB 页表遍历 + DRAM 行缓冲)'
    archShort = '跨层异构存储通道耦合'
  } else if (primSet.has('row_buffer')) {
    archMechanism = 'DRAM 同 Bank 跨行冲突 (高频预充电 t_RP + 行激活 t_RCD 时序惩罚)'
    archShort = 'DRAM 同 Bank 行缓冲冲突'
  } else if (primSet.has('tlb')) {
    archMechanism = 'MMU dTLB 容量溢出与硬件多级页表遍历 (Page-Table Walk) 访存争用'
    archShort = 'MMU dTLB 与页表遍历争用'
  } else if (primSet.has('bus_coherency') || primSet.has('asm_micro')) {
    archMechanism = 'MOESI 缓存一致性嗅探互连仲裁与显式脏行刷回 (dc civac) 流量阻塞'
    archShort = 'MOESI 一致性嗅探与写回总线'
  } else if (primSet.has('ss_ptr_chase')) {
    archMechanism = '反硬件预取串行随机指针追逐引发的 LLC MSHR 与 DRAM 随机行延迟'
    archShort = '非流水化 MSHR 与随机行延迟'
  } else if (
    primSet.has('memory') ||
    activeIfs.some((c) => Number(c.working_set_kb || 0) >= llc * 1.5)
  ) {
    archMechanism = '超 C_LLC 流式请求穿透缓存，引发内存控制器队列饱和与读写切换 (t_WTR) 惩罚'
    archShort = '内存控制器带宽饱和 & t_WTR'
  }

  let wcetRound = 1
  let bestCorun = -1
  for (const pt of rds) {
    if (Number(pt.corun_ms) > bestCorun) {
      bestCorun = Number(pt.corun_ms)
      wcetRound = pt.round
    }
  }

  return {
    soloMean: soloMean.toFixed(2),
    soloBcet: soloBcet.toFixed(2),
    ovhMean: ovhMean.toFixed(2),
    corunMean: corunMean.toFixed(2),
    corunBcet: corunBcet.toFixed(2),
    wcetObs: wcetObs.toFixed(2),
    wcetObsNum: wcetObs,
    wcetRound,
    p50: p50.toFixed(2),
    p95: p95.toFixed(2),
    jitterMs: jitterMs.toFixed(2),
    tailSpreadMs: tailSpreadMs.toFixed(2),
    wcetSlowdown: wcetSlowdown.toFixed(2),
    meanSlowdown: meanSlowdown.toFixed(2),
    deadlineMs: deadlineMs.toFixed(2),
    deadlineMsNum: deadlineMs,
    slackMs: slackMs >= 0 ? `+${slackMs.toFixed(2)}` : slackMs.toFixed(2),
    deadlineMet,
    archMechanism,
    archShort,
  }
})

const selectedRunConfigEcho = computed(() => {
  const r = selectedRun.value
  if (!r) return null
  const cfg = (r.config || {}) as Record<string, any>
  const vic = cfg.victim || {}
  const vicCid = Number(vic.core_id ?? 0)
  const ifs: Array<Record<string, any>> = Array.isArray(cfg.interferers) ? cfg.interferers : []
  const vicTpl = victimTemplates.value.find((t) => t.key === vic.kind)
  const vicName = vic.prog_label || (vicTpl ? vicTpl.label.split(' (')[0] : primShortLabel[vic.kind] || vic.kind || '二维滑动窗口计算')
  const vicLabel = `★CPU ${vicCid}: ${vicName} (${vic.working_set_kb || 1024} KiB)`
  const activeIfs = ifs.filter((c) => c.enabled)
  const bgLabel = activeIfs.length
    ? activeIfs
        .map(
          (c) =>
            `CPU ${c.core_id}: ${c.real_prog_label || primShortLabel[c.primitive] || c.primitive} (${c.working_set_kb}K${c.duty_pct && c.duty_pct < 100 ? '/' + c.duty_pct + '%' : ''})`,
        )
        .join(' + ')
    : r.is_demo
      ? '内置教学演示参数'
      : '无后台核干扰 (单核运行)'
  const boardObj = boards.value.find((b) => b.id === r.board_id) || currentBoard.value
  const boardLabel = boardObj
    ? `${boardObj.name}${boardObj.host ? ' (' + boardObj.host + ')' : ''}`
    : `板卡 #${r.board_id}`
  const timeStr = r.completed_at || r.created_at
    ? new Date(r.completed_at || r.created_at).toLocaleString('zh-CN', { hour12: false })
    : ''
  return {
    vicLabel,
    bgLabel,
    boardLabel,
    timeStr,
  }
})

const showStepDirectory = computed(() =>
  (studioTab.value === 'manual' && (stageView.value === 'env_proto' || stageView.value === 'timing')) ||
  ['autotune', 'batch', 'multiboard'].includes(studioTab.value),
)

const activeStepNum = computed(() =>
  studioTab.value === 'manual' ? manualStep.value : subTabStep.value[studioTab.value] || 1,
)

const victimShortDisplay = computed(() => {
  if (victimIsSyntheticMode.value) {
    return primShortLabel[victim.value.kind] || victim.value.kind
  }
  if (victim.value.kind === 'custom_c' && importedVictimTitle.value) {
    return importedVictimTitle.value.split(' ')[0]
  }
  const tpl = victimTemplates.value.find((x) => x.key === victim.value.kind)
  return tpl ? tpl.label.split(' (')[0] : victim.value.kind
})

const currentDirectorySteps = computed<GuideStepItem[]>(() => {
  const b = currentBoard.value
  const boardReady = Boolean(b && (b.status === 'online' || b.status === 'busy'))
  const boardMeta = b ? `${b.name} · ${boardLlcKb.value}K` : '待选开发板'

  if (studioTab.value === 'manual') {
    const activeIfs = interferers.value.filter((c) => c.enabled && c.core_id !== victimCoreId.value)
    const realIfCnt = activeIfs.filter((c) => isInterfererRealMode(c)).length
    const synIfCnt = activeIfs.length - realIfCnt
    const fwLabels: Record<string, string> = {
      mucotest: '多通道混合',
      tim: '单通道与占空比',
      polyrhythm: '全核峰值压力',
      slow_steady: '随机访存稳态',
      real_corun: '真实程序共跑',
    }
    const firstIf = activeIfs[0]
    const hasResult = allDisplayRuns.value.length > 0
    return [
      {
        num: 1,
        key: 'm_fw',
        title: '测试方法',
        liveMeta: fwLabels[frameworkProfile.value] || '多通道混合',
        state: 'done',
        brief: '选择本次多核干扰测试方法（多通道混合 / 单通道隔离 / 全核峰值 / 随机访存 / 真实程序共跑）',
        actions: [
          { id: 'fw_mucotest', label: '多通道混合' },
          { id: 'fw_tim', label: '占空比调节' },
          { id: 'fw_polyrhythm', label: '全核峰值' },
          { id: 'fw_real', label: '真实程序共跑' },
        ],
      },
      {
        num: 2,
        key: 'm_env',
        title: '板卡环境',
        liveMeta: boardMeta,
        state: !boardReady ? 'warn' : highExternalLoad.value ? 'warn' : 'done',
        brief: '确认开发板连通状态、CPU 定频模式、温度与末级缓存容量',
        actions: [
          { id: 'probe_board', label: '↻ 刷新状态' },
          { id: 'open_cli_view', label: '板端命令行' },
        ],
      },
      {
        num: 3,
        key: 'm_roles',
        title: '核心分配',
        liveMeta: `★C${victimCoreId.value}被测+${activeIfs.length}干扰`,
        state: 'done',
        brief: '指定哪颗 CPU 运行被测程序、哪些 CPU 运行并发干扰负载',
        actions: [
          { id: 'role_cpu0', label: 'CPU0被测+3干扰' },
          { id: 'role_cpu2', label: '迁至CPU2被测' },
          { id: 'role_swap', label: '⇄ 角色互换' },
        ],
      },
      {
        num: 4,
        key: 'm_victim',
        title: '被测程序',
        liveMeta: `${victimIsSyntheticMode.value ? '探针' : '真实'}:${victimShortDisplay.value.slice(0, 8)}`,
        state: 'done',
        brief: `为被测核 ★CPU ${victimCoreId.value} 选择真实测试程序或访存探针`,
        actions: [
          { id: 'toggle_cpu0_lib', label: '选测试程序 ▾' },
          { id: 'vic_to_syn', label: '切为访存探针' },
          { id: 'open_gcc_opt', label: '编译优化对比' },
        ],
      },
      {
        num: 5,
        key: 'm_lib',
        title: '干扰负载',
        liveMeta: activeIfs.length === 0 ? '0核启用' : `${synIfCnt}合成+${realIfCnt}真实`,
        state: activeIfs.length > 0 ? 'done' : 'idle',
        brief: '为干扰核选择目标共享资源（LLC缓存 / 内存带宽 / DRAM行 / TLB / 总线）的干扰程序',
        actions: [
          { id: 'apply_hetero_preset', label: '★三核混合干扰' },
          { id: 'open_topo_view', label: '查看共享存储拓扑' },
        ],
      },
      {
        num: 6,
        key: 'm_range',
        title: '干扰参数',
        liveMeta: firstIf ? `${firstIf.working_set_kb}K/+${firstIf.stride_bytes}B/${firstIf.duty_pct || 100}%` : '待设参数',
        state: activeIfs.length > 0 ? 'done' : 'idle',
        brief: `结合板卡 LLC=${boardLlcKb.value}K 设置干扰工作集大小、访问步长与占空比`,
        actions: [
          { id: 'apply_all_rec', label: '恢复推荐参数' },
          { id: 'open_charts_view', label: '查看参数影响曲线' },
        ],
      },
      {
        num: 7,
        key: 'm_launch',
        title: '运行测试',
        liveMeta: launching.value
          ? '● 测试中...'
          : runs.value.length > 0
            ? `✓ 已测 ${runs.value.length} 组`
            : `${rounds.value}轮待运行`,
        state: hasResult ? 'done' : 'idle',
        brief: '运行单核基线与多核并发对比测试，查看执行时间与 WCET 变化',
        actions: [
          { id: 'open_timing_cdf', label: '查看测试结果' },
          { id: 'enqueue_to_batch', label: '+加入批量测试' },
          { id: 'launch_now', label: `▶ 开始测试 (${rounds.value}轮)`, primary: true },
        ],
      },
    ]
  }

  if (studioTab.value === 'autotune') {
    return [
      {
        num: 1,
        key: 'at_1',
        title: '选择被测程序',
        liveMeta: `${cLibraryPrograms.value.length} 款程序库`,
        state: boardReady ? 'done' : 'warn',
        brief: '勾选需要评估最坏多核干扰延时的被测 C 程序（也可在此新增或编辑测试程序）',
        actions: [{ id: 'scroll_top', label: '定位至测试程序库' }],
      },
      {
        num: 2,
        key: 'at_2',
        title: '设置搜索参数',
        liveMeta: '搜索目标 · 测试次数',
        state: 'done',
        brief: '选择干扰搜索方式，设定自动测试总次数与保留前 K 组最坏干扰配置',
        actions: [{ id: 'scroll_top', label: '定位至搜索设置栏' }],
      },
      {
        num: 3,
        key: 'at_3',
        title: '运行干扰搜索',
        liveMeta: boardReady ? '板卡就绪' : '可看参考样本',
        state: 'idle',
        brief: '在开发板上自动迭代测试不同多核干扰参数组合，寻找最坏减速情况',
        actions: [{ id: 'scroll_top', label: '回到启动栏' }],
      },
      {
        num: 4,
        key: 'at_4',
        title: '查看最坏干扰组合',
        liveMeta: '收敛过程 · 减速对比',
        state: 'idle',
        brief: '查看搜索到的前 K 组高干扰配置，支持一键载入单次测试或送入批量测试',
        actions: [
          { id: 'scroll_results', label: '查看搜索结果' },
          { id: 'go_batch_tab', label: '前往批量干扰测试 →' },
        ],
      },
    ]
  }

  if (studioTab.value === 'batch') {
    return [
      {
        num: 1,
        key: 'bt_1',
        title: '选择被测程序',
        liveMeta: '支持多选',
        state: 'done',
        brief: '勾选多个需要批量测试的 C 程序，或添加开发板上的可执行程序路径',
        actions: [{ id: 'scroll_top', label: '定位至步骤 1' }],
      },
      {
        num: 2,
        key: 'bt_2',
        title: '配置干扰列表',
        liveMeta: `已排 ${batchQueue.value.length} 组`,
        state: batchQueue.value.length > 0 ? 'done' : 'idle',
        brief: '向队列添加不同核数、工作集、步长、占空比的干扰配置，或从方案库导入',
        actions: [{ id: 'open_scheme_drawer', label: `从方案库导入 (${schemeCounts.value.all})` }],
      },
      {
        num: 3,
        key: 'bt_3',
        title: '开始批量测试',
        liveMeta: boardReady ? `${b!.name} 就绪` : '可看参考样本',
        state: boardReady ? 'done' : 'warn',
        brief: '设置每组采样轮次与组间散热间隔，自动依次完成所有组合测试',
        actions: [{ id: 'scroll_top', label: '定位至启动栏' }],
      },
      {
        num: 4,
        key: 'bt_4',
        title: '对比测试结果',
        liveMeta: '减速对比表 · 箱线图',
        state: 'idle',
        brief: '对比各被测程序在不同干扰下的平均减速比、最大耗时与截止期余量，并支持导出 CSV',
        actions: [
          { id: 'scroll_results', label: '查看结果图表' },
          { id: 'go_workbook_tab', label: '打开历史数据与图表 →' },
        ],
      },
    ]
  }

  return [
    {
      num: 1,
      key: 'mb_1',
      title: '选择行业协同场景',
      liveMeta: 'SLAM / 舱驾一体 / VIO',
      state: 'done',
      brief: '选择基于公开数据集校准的多阶段实时任务链（激光视觉 SLAM / 车载舱驾一体 / 双机 VIO）',
      actions: [{ id: 'scroll_top', label: '查看场景模板栏' }],
    },
    {
      num: 2,
      key: 'mb_2',
      title: '阶段映射与背景负载',
      liveMeta: `${boards.value.filter((x) => x.status === 'online').length} 块在线板卡`,
      state: boardReady ? 'done' : 'idle',
      brief: '为各流水线阶段分配开发板（单板自动走时分复用硬件在环 HIL）并调节各节点背景干扰强度',
      actions: [{ id: 'scroll_top', label: '定位至节点编排表' }],
    },
    {
      num: 3,
      key: 'mb_3',
      title: '启动链路协同实测',
      liveMeta: '跨板并行 / 时分在环',
      state: 'idle',
      brief: '采集各阶段单核基线、并发均值与最坏 WCET，叠加跨节点网络/IPC 传输开销合成端到端延迟',
      actions: [{ id: 'scroll_top', label: '定位至启动按钮' }],
    },
    {
      num: 4,
      key: 'mb_4',
      title: '因果 DAG 与双轨甘特图',
      liveMeta: '端到端 Deadline 诊断',
      state: 'idle',
      brief: '对比无干扰基线轨与多核争用膨胀轨甘特瀑布图，定位导致端到端超限的首要瓶颈阶段',
      actions: [{ id: 'scroll_results', label: '查看 DAG 与甘特瀑布图' }],
    },
  ]
})

async function handleProbeSelectedBoard() {
  if (!selectedBoardId.value) return
  probingBoardTelemetry.value = true
  try {
    const res = await boardApi.check(selectedBoardId.value)
    const idx = boards.value.findIndex((x) => x.id === res.data.id)
    if (idx !== -1) boards.value[idx] = res.data
    appliedTuneToast.value = `✓ 已刷新 ${res.data.name} 实时硬件遥测 (${res.data.status})`
  } catch (err: any) {
    errorBanner.value = `刷新板卡遥测失败：${err.response?.data?.detail || err.message}`
  } finally {
    probingBoardTelemetry.value = false
  }
}

function handleSelectDirectoryStep(stepNum: number) {
  if (studioTab.value !== 'manual') {
    subTabStep.value = { ...subTabStep.value, [studioTab.value]: stepNum }
    if (stepNum <= 2) {
      window.scrollTo({ top: 0, behavior: 'smooth' })
    } else if (stepNum === 4) {
      window.scrollTo({ top: 380, behavior: 'smooth' })
    }
    return
  }

  manualStep.value = stepNum
  if (stepNum >= 1 && stepNum <= 6) {
    stageView.value = 'env_proto'
  } else if (stepNum === 7) {
    if (selectedRun.value?.status === 'running') {
      stageView.value = 'timing'
    } else {
      stageView.value = 'env_proto'
    }
  }
}

function handleDirectoryAction(actionId: string) {
  if (actionId === 'fw_mucotest') {
    handleApplyFramework('mucotest')
  } else if (actionId === 'fw_tim') {
    handleApplyFramework('tim')
  } else if (actionId === 'fw_polyrhythm') {
    handleApplyFramework('polyrhythm')
  } else if (actionId === 'fw_real') {
    handleApplyFramework('real_corun')
  } else if (actionId === 'role_cpu0') {
    handleApplyRoleTemplate('std_1v3i')
  } else if (actionId === 'role_cpu2') {
    handleApplyRoleTemplate('cpu2_victim')
  } else if (actionId === 'role_swap') {
    handleApplyRoleTemplate('swap_v_i')
  } else if (actionId === 'vic_to_syn') {
    setCoreSourceMode(victimCoreId.value, 'synthetic')
  } else if (actionId === 'probe_board') {
    handleProbeSelectedBoard()
  } else if (actionId === 'open_env_view') {
    stageView.value = 'env_proto'
  } else if (actionId === 'open_cli_view') {
    stageView.value = 'cli'
  } else if (actionId === 'toggle_cpu0_lib') {
    toggleLibPickerForCore(victimCoreId.value)
  } else if (actionId === 'open_cpu0_cfg') {
    openCodeStageForCore(victimCoreId.value)
  } else if (actionId === 'open_gcc_opt') {
    openCodeStageForCore('gcc_opt')
  } else if (actionId === 'apply_hetero_preset') {
    handleApplyFramework('mucotest')
  } else if (actionId === 'apply_all_rec') {
    interferers.value.forEach((ic) => {
      if (ic.enabled && !isInterfererRealMode(ic)) applyCoreRecommended(ic)
    })
    appliedTuneToast.value = '✓ 已将所有激活合成干扰核恢复为 ★推荐甜点参数'
  } else if (actionId === 'open_topo_view') {
    stageView.value = 'topology'
  } else if (actionId === 'open_proto_view') {
    manualStep.value = 7
    stageView.value = 'env_proto'
  } else if (actionId === 'load_demo_run') {
    loadPi4ShowcaseDemo()
    stageView.value = 'timing'
    manualStep.value = 7
  } else if (actionId === 'launch_now') {
    launchOnBoard()
  } else if (actionId === 'open_timing_cdf') {
    if (allDisplayRuns.value.length === 0) loadPi4ShowcaseDemo()
    stageView.value = 'timing'
    splitInspectorTab.value = 'ecdf_overlay'
  } else if (actionId === 'open_charts_view') {
    stageView.value = 'charts'
  } else if (actionId === 'enqueue_to_batch') {
    enqueueCurrentConfigToBatch()
  } else if (actionId === 'save_scheme_now') {
    openSaveCurrentSingleScheme()
  } else if (actionId === 'open_scheme_drawer') {
    showSchemeDrawer.value = true
  } else if (actionId === 'go_batch_tab') {
    studioTab.value = 'batch'
  } else if (actionId === 'go_workbook_tab') {
    studioTab.value = 'workbook'
  } else if (actionId === 'scroll_top') {
    window.scrollTo({ top: 0, behavior: 'smooth' })
  } else if (actionId === 'scroll_results') {
    window.scrollTo({ top: 440, behavior: 'smooth' })
  }
}

function handleSwitchMacroTab(tab: 'manual' | 'autotune' | 'batch' | 'multiboard') {
  studioTab.value = tab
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
  <div class="sl-studio-shell">
    <!-- 多邻国式极简中心路径顶栏：左板卡胶囊 · 中四节点跳板 · 右实验名/返回挑方案 -->
    <header class="duo-path-topbar">
      <div class="dpt-left">
        <div class="dpt-board-pill" :title="`${boardMicroarchProfile.tipArch}\n\n${boardMicroarchProfile.tipRt}`">
          <span
            class="dpt-board-dot"
            :class="currentBoard?.status === 'online' ? 'online' : currentBoard?.status === 'busy' ? 'busy' : 'offline'"
          ></span>
          <select v-model.number="selectedBoardId" class="dpt-board-sel" title="切换目标嵌入式开发板">
            <option :value="0" disabled>选择开发板</option>
            <option v-for="b in boards" :key="b.id" :value="b.id">
              {{ b.name }}
            </option>
          </select>
          <span class="dpt-hw-chip">
            {{ boardCores }}核 · {{ boardLlcKb }}K
            <template v-if="currentBoard?.hw_info?.temp_c"> · {{ currentBoard.hw_info.temp_c }}°C</template>
          </span>
        </div>

        <router-link
          v-if="highExternalLoad"
          to="/ai-agent"
          class="sl-load-link"
          :title="`当前开发板存在外部进程负载 (LoadAvg: ${highExternalLoad})，点击排查`"
        >
          <span class="sl-load-dot"></span>
          负载 {{ Number(String(highExternalLoad).split(' ')[0] || 0).toFixed(1) }}
        </router-link>
      </div>

      <!-- 中心并列无编号自由跳板（无 1-2-3-4 强制步骤感；方案明确作为非必选模板，随时可切任意维度） -->
      <nav
        v-if="studioTab === 'manual' && (stageView === 'env_proto' || stageView === 'timing')"
        class="dpt-center-track"
        aria-label="实验台并列视图切换"
      >
        <button
          type="button"
          class="dpt-step-node"
          :class="{ active: stageView === 'env_proto' && hubNode === 'rig' }"
          @click="selectPathNode('rig')"
        >
          <span>实验台</span>
        </button>
        <button
          type="button"
          class="dpt-step-node"
          :class="{ active: stageView === 'env_proto' && hubNode === 'victim' }"
          @click="selectPathNode('victim')"
        >
          <span>被测程序</span>
        </button>
        <button
          type="button"
          class="dpt-step-node"
          :class="{ active: stageView === 'env_proto' && hubNode === 'cores' }"
          @click="selectPathNode('cores')"
        >
          <span>干扰配置</span>
        </button>
        <button
          type="button"
          class="dpt-step-node"
          :class="{ active: stageView === 'env_proto' && hubNode === 'schemes' }"
          @click="selectPathNode('schemes')"
        >
          <span>快捷方案</span>
          <small class="dpt-opt-tag">可选</small>
        </button>
        <button
          type="button"
          class="dpt-step-node"
          :class="{ active: stageView === 'timing', 'has-data': allDisplayRuns.length > 0 }"
          @click="selectPathNode('timing')"
        >
          <span v-if="allDisplayRuns.length > 0" class="dpt-data-dot"></span>
          <span>实测结果</span>
        </button>
      </nav>
      <nav
        v-else-if="studioTab === 'manual' && (stageView === 'code_cfg' || stageView === 'topology')"
        class="dpt-deep-jumps"
        aria-label="程序库与硬件存储拓扑切换"
      >
        <button
          type="button"
          :class="{ active: stageView === 'code_cfg' }"
          @click="switchStageView('code_cfg')"
        >
          代码与控制流图
        </button>
        <button
          type="button"
          :class="{ active: stageView === 'topology' }"
          @click="switchStageView('topology')"
        >
          硬件共享存储拓扑
        </button>
      </nav>
      <nav
        v-else-if="studioTab === 'manual' && stageView === 'charts'"
        class="dpt-deep-jumps"
        aria-label="测试结果与数据视图切换"
      >
        <button
          type="button"
          @click="router.push({ path: '/contention', query: { tab: 'analytics', layer: 'wcet_timing' } })"
        >
          执行耗时分布
        </button>
        <button
          type="button"
          @click="router.push({ path: '/contention', query: { tab: 'analytics', layer: 'pmu_attribution' } })"
        >
          PMU 性能计数
        </button>
        <button
          type="button"
          class="active"
          @click="switchStageView('charts')"
        >
          参数影响分析
        </button>
        <button
          type="button"
          @click="router.push({ path: '/contention', query: { tab: 'workbook' } })"
        >
          历史数据与图表
        </button>
      </nav>
      <div
        v-else-if="studioTab === 'manual' && stageView === 'cli'"
        class="dpt-subtab-badge"
      >
        <strong>板端命令行</strong>
      </div>
      <div v-else class="dpt-subtab-badge">
        <strong>{{
          studioTab === 'analytics' && route.query.layer === 'pmu_attribution'
            ? 'PMU 性能计数'
            : SUB_TAB_DISPLAY_TITLE[studioTab]
        }}</strong>
      </div>

      <div class="dpt-right">
        <template v-if="studioTab === 'manual' && stageView === 'env_proto'">
          <div class="sl-name-sync-wrap">
            <input
              v-model="runName"
              class="dpt-name-inp"
              placeholder="实验名称（自动跟随所选方案）"
              :title="`当前实验名称：${runName}\n自动意图命名：${autoIntentRunName}`"
              @input="runNameManuallyEdited = true"
            />
            <button
              v-if="runNameManuallyEdited || runName !== autoIntentRunName"
              type="button"
              class="sl-resync-btn"
              :title="`恢复自动意图命名：${autoIntentRunName}`"
              @click="resyncRunNameToIntent"
            >
              ↻
            </button>
          </div>
          <button
            type="button"
            class="dpt-pill-btn"
            :class="{ active: showSchemeDrawer }"
            title="管理自定义保存与团队共享方案（分享 / 克隆 / 删除）"
            @click="showSchemeDrawer = !showSchemeDrawer"
          >
            自定义管理({{ schemeCounts.all }})
          </button>
        </template>

        <template v-else-if="studioTab === 'manual' && stageView === 'timing'">
          <button
            type="button"
            class="dpt-run-pill"
            :disabled="launching || !selectedBoardId"
            @click="launchOnBoard"
          >
            {{ launching ? '测试中...' : '▶ 开始测试' }}
          </button>
          <button type="button" class="dpt-back-btn" @click="selectPathNode('rig')">
            ← 返回实验台
          </button>
        </template>

        <template v-else-if="studioTab === 'manual'">
          <button type="button" class="dpt-back-btn" @click="selectPathNode('rig')">
            ← 前往多核实验台
          </button>
        </template>

        <template v-else>
          <button
            v-if="batchQueue.length > 0 && studioTab !== 'batch'"
            type="button"
            class="dpt-pill-btn"
            @click="studioTab = 'batch'"
          >
            批量队列({{ batchQueue.length }})
          </button>
          <button type="button" class="dpt-back-btn" @click="selectPathNode('rig')">
            ← 返回实验台
          </button>
        </template>
      </div>
    </header>

    <div v-if="appliedTuneToast" class="sl-notice ok">
      <div class="sl-notice-main">
        <span>{{ appliedTuneToast }}</span>
        <div v-if="toastJumpLinks.length > 0" class="sl-notice-jumps">
          <button
            v-for="jl in toastJumpLinks"
            :key="jl.node"
            type="button"
            class="sl-notice-jump-btn"
            @click="selectPathNode(jl.node); toastJumpLinks = []"
          >
            {{ jl.label }}
          </button>
        </div>
      </div>
      <button type="button" @click="appliedTuneToast = ''; toastJumpLinks = []">✕</button>
    </div>
    <div v-if="errorBanner" class="sl-notice err">
      <span>{{ errorBanner }}</span>
      <button type="button" @click="errorBanner = ''">✕</button>
    </div>

    <SchemeLibraryDrawer
      ref="schemeDrawerRef"
      v-model:expanded="showSchemeDrawer"
      :current-board-llc-kb="boardLlcKb"
      :current-board-cores="boardCores"
      @apply-single="handleApplySavedSingleScheme"
      @enqueue-batch="handleEnqueueSavedScheme"
      @request-save-current="openSaveCurrentSingleScheme"
      @schemes-synced="handleSchemesSynced"
      @toast="(m) => (appliedTuneToast = m)"
    />

    <!-- ==================== 主模块：多邻国式中心示例图直选 + 按需自由跳转画布 ==================== -->
    <div v-if="studioTab === 'manual'" class="sl-workbench">
      <section class="sl-main-stage" :class="{ 'is-hub-canvas': stageView === 'env_proto' }">
        <CenteredVisualHub
          v-if="stageView === 'env_proto'"
          :hub-node="hubNode"
          v-model:active-scheme-key="activeVisualSchemeKey"
          :board="currentBoard"
          :board-cores="boardCores"
          :llc-kb="boardLlcKb"
          :rounds="rounds"
          :collect-pmu="collectPmu"
          :victim="victim"
          :victim-title="victimShortDisplay"
          :interferers="interferers"
          :primitives="primitives"
          :c-library-programs="cLibraryPrograms"
          :saved-schemes="savedSchemesList"
          :scheme-total-count="schemeCounts.all"
          :launching="launching"
          :has-results="allDisplayRuns.length > 0"
          @update:hub-node="(n) => selectPathNode(n)"
          @update:rounds="(r) => { rounds = r; clampRounds() }"
          @update:collect-pmu="(v) => (collectPmu = v)"
          @apply-visual-scheme="handleApplyVisualScheme"
          @clear-scheme="handleClearScheme"
          @set-solo-only="handleSetSoloOnly"
          @apply-saved-scheme="handleApplySavedSchemeFromCard"
          @open-scheme-drawer="showSchemeDrawer = true"
          @save-current-scheme="openSaveCurrentSingleScheme"
          @pick-victim-real="(progKey) => { const p = cLibraryPrograms.find((x) => x.key === progKey); if (p) pickLibraryProgramForCore(victimCoreId, p) }"
          @pick-victim-synthetic="applyVictimSyntheticProbe"
          @set-victim-opt="(flg) => (victim.compile_flags = flg)"
          @set-victim-core="setVictimCore"
          @toggle-core-enabled="toggleCoreEnabledById"
          @set-core-source-mode="({ coreId, sourceMode }) => setCoreSourceMode(coreId, sourceMode)"
          @apply-role-template="handleApplyRoleTemplate"
          @apply-param-scale="handleApplyParamScale"
          @inject-workload-prim="(pk) => handleInjectInterfererPrim({ primKey: pk, scope: 'all' })"
          @launch-sequence-scheme="handleLaunchSequenceScheme"
          @edit-program-code="jumpToEditProgramInLibrary"
          @inspect-core-code="(target) => openCodeStageForCore(target)"
          @jump-view="(v) => { if (v === 'timing') selectPathNode('timing'); else if (v === 'code_cfg') openCodeStageForCore(inspectedCoreId); else switchStageView(v) }"
          @jump-tab="(t) => (studioTab = t)"
          @enqueue-batch="enqueueCurrentConfigToBatch"
          @load-demo="loadPi4ShowcaseDemo(); selectPathNode('timing')"
          @launch-run="launchOnBoard"
        />

        <!-- ===== 舞台视图 1：时序与数据（日常实验主工作面，0 卡片框） ===== -->
        <div v-else-if="stageView === 'timing'" class="sl-timing-stage">
          <div v-if="selectedRun?.status === 'running'" class="sl-run-banner">
            <span class="spinner"></span>
            <div>
              <strong>正在实板测量：{{ selectedRun.name }}</strong>
              <span>{{ selectedRun.metrics?.phase || '正在执行三相同步配对计时...' }}</span>
            </div>
            <button type="button" class="btn-stop" :disabled="stopping" @click="handleStopRun">
              {{ stopping ? '中止中...' : '中止' }}
            </button>
          </div>

          <div v-if="selectedRun?.status === 'failed'" class="sl-fail-banner">
            <strong>测量未完成：</strong>
            <pre>{{ selectedRun.error_reason || selectedRun.log || '未知错误' }}</pre>
          </div>

          <div v-if="!selectedRun && allDisplayRuns.length === 0" class="sl-empty-stage">
            <p>左侧已就绪 {{ boardCores }} 个 CPU 核心负载部署，点击右上角 <strong>「▶ 下发实测」</strong> 获取实板时序，或先载入</p>
            <button type="button" class="sl-link-btn" @click="loadPi4ShowcaseDemo">标准实测样本数据</button>
          </div>

          <template v-else>
            <!-- 1) 无框大字号排版指标带（用字号层级与留白替代方框） -->
            <div
              v-if="selectedRun?.status === 'completed' && selectedRun.metrics?.summary && rtArchSummary"
              class="sl-metrics-band"
            >
              <div class="smb-context">
                <div class="smbc-left">
                  <span class="smbc-dot" :class="selectedRun.is_demo ? 'demo' : 'live'"></span>
                  <span class="smbc-tag">{{ selectedRun.is_demo ? '样本' : '实板' }}</span>
                  <select
                    v-if="allDisplayRuns.length > 1"
                    :value="selectedRun.id"
                    class="sl-run-picker"
                    @change="selectRunById"
                  >
                    <option v-for="item in allDisplayRuns" :key="item.id" :value="item.id">
                      {{ item.name }}
                    </option>
                  </select>
                  <strong v-else class="smbc-name">{{ selectedRun.name }}</strong>
                  <span v-if="selectedRunConfigEcho" class="smbc-echo">
                    {{ selectedRunConfigEcho.vicLabel }} · {{ selectedRunConfigEcho.bgLabel }}
                  </span>
                </div>

                <div class="smbc-right">
                  <button
                    v-if="demoRuns.length > 0 && runs.length > 0"
                    type="button"
                    class="sl-link-btn muted"
                    @click="clearDemoRuns"
                  >
                    仅看实板
                  </button>
                  <button
                    v-if="!selectedRun.is_demo"
                    type="button"
                    class="sl-link-btn muted"
                    @click="showRawLog = !showRawLog"
                  >
                    {{ showRawLog ? '收起日志' : '日志' }}
                  </button>
                  <button
                    v-if="selectedRun.metrics?.rounds?.length"
                    type="button"
                    class="sl-link-btn muted"
                    @click="exportSelectedCsv"
                  >
                    导出 CSV
                  </button>
                </div>
              </div>

              <div class="smb-numbers">
                <div class="smbn-col" :title="`最短 BCET: ${rtArchSummary.soloBcet} ms · 同步开销: ${rtArchSummary.ovhMean} ms`">
                  <span class="smbn-lbl">单核基线 T<sub>solo</sub></span>
                  <div class="smbn-val">{{ rtArchSummary.soloMean }}<small>ms</small></div>
                </div>

                <div class="smbn-col" :title="`P95: ${rtArchSummary.p95} ms`">
                  <span class="smbn-lbl">并发均值 T<sub>corun</sub></span>
                  <div class="smbn-val">
                    {{ rtArchSummary.corunMean }}<small>ms</small>
                    <em class="smbn-sub">{{ rtArchSummary.meanSlowdown }}×</em>
                  </div>
                </div>

                <div class="smbn-col" :title="`出现在第 ${rtArchSummary.wcetRound} 轮（实测观测极大值）`">
                  <span class="smbn-lbl">实测最大耗时 T<sub>max</sub></span>
                  <div class="smbn-val warn">
                    {{ rtArchSummary.wcetObs }}<small>ms</small>
                    <em class="smbn-sub warn">{{ rtArchSummary.wcetSlowdown }}×</em>
                  </div>
                </div>

                <div class="smbn-col" :title="rtArchSummary.archMechanism">
                  <span class="smbn-lbl">净争用延迟 ΔT</span>
                  <div class="smbn-val danger">
                    +{{ selectedRun.metrics.summary.net_delay_mean_ms }}<small>ms</small>
                    <em class="smbn-sub danger">+{{ selectedRun.metrics.summary.net_delay_pct }}%</em>
                  </div>
                </div>

                <div class="smbn-col">
                  <span class="smbn-lbl">分位数 P50 / P95</span>
                  <div class="smbn-val">
                    {{ rtArchSummary.p95 }}<small>ms (P95)</small>
                  </div>
                </div>

                <div class="smbn-col grow" :title="rtArchSummary.archMechanism">
                  <span class="smbn-lbl">峰峰值抖动 / 主导瓶颈</span>
                  <div class="smbn-mech">
                    <strong>{{ rtArchSummary.jitterMs }} ms</strong>
                    <span>· {{ rtArchSummary.archShort }}</span>
                  </div>
                </div>
              </div>

              <pre v-if="showRawLog && selectedRun" class="raw-log" style="margin-top: 10px">{{ selectedRun.log || '(暂无日志)' }}</pre>
            </div>

            <!-- 2) 开阔无框时序画布（纯文字模式切换，无满排按钮框） -->
            <div
              v-if="chartRuns.length > 0"
              class="sl-plot-section"
              :class="{ 'is-fullscreen': studioFullscreenChart }"
            >
              <div class="sps-head">
                <div class="sps-modes">
                  <button type="button" :class="{ active: splitInspectorTab === 'etp' }" @click="splitInspectorTab = 'etp'">
                    分布直方图
                  </button>
                  <button type="button" :class="{ active: splitInspectorTab === 'trace_overlay' }" @click="splitInspectorTab = 'trace_overlay'">
                    逐轮折线
                  </button>
                  <button type="button" :class="{ active: splitInspectorTab === 'ecdf_overlay' }" @click="splitInspectorTab = 'ecdf_overlay'">
                    累积 CDF
                  </button>
                  <button type="button" :class="{ active: splitInspectorTab === 'ccdf_overlay' }" @click="splitInspectorTab = 'ccdf_overlay'" title="嵌入式实时性专家常用：对数尾部超越概率 P(T > t) = 1 - F(t)">
                    尾部超越 1-CDF
                  </button>
                  <button type="button" :class="{ active: splitInspectorTab === 'dumbbell_overlay' }" @click="splitInspectorTab = 'dumbbell_overlay'" title="单核基线 Solo → 并发均值 Mean → P95 → 单轮最大 Max 四锚点哑铃区间图">
                    哑铃分位区间
                  </button>
                  <button type="button" :class="{ active: splitInspectorTab === 'decomp' }" @click="splitInspectorTab = 'decomp'">
                    耗时构成
                  </button>
                </div>

                <div class="sps-opts">
                  <template v-if="splitInspectorTab === 'etp'">
                    <button type="button" :class="{ active: splitEtpMode === 'hist' }" @click="splitEtpMode = 'hist'">直方+密度</button>
                    <button type="button" :class="{ active: splitEtpMode === 'kde' }" @click="splitEtpMode = 'kde'">平滑包络</button>
                    <button type="button" :class="{ active: splitEtpMode === 'cdf' }" @click="splitEtpMode = 'cdf'">单次CDF</button>
                    <span class="sps-dot">·</span>
                    <button type="button" :class="{ active: splitZoomKey === 'full' }" @click="splitZoomKey = 'full'">全域</button>
                    <button type="button" :class="{ active: splitZoomKey === 'solo' }" @click="splitZoomKey = 'solo'">Solo</button>
                    <button type="button" :class="{ active: splitZoomKey === 'corun' }" @click="splitZoomKey = 'corun'">争用峰</button>
                  </template>
                  <template v-else-if="splitInspectorTab === 'ccdf_overlay' && multiRunOverlayCcdfSvg">
                  <svg
                    :viewBox="`0 0 ${multiRunOverlayCcdfSvg.W} ${multiRunOverlayCcdfSvg.H}`"
                    class="sl-clean-svg rvs-interactive-svg"
                  >
                    <g v-for="(yt, yi) in multiRunOverlayCcdfSvg.yTicks" :key="'cy-' + yi">
                      <line :x1="multiRunOverlayCcdfSvg.padL" :y1="yt.y" :x2="multiRunOverlayCcdfSvg.W - multiRunOverlayCcdfSvg.padR" :y2="yt.y" stroke="#e2e8f0" stroke-dasharray="3 3" />
                      <text :x="multiRunOverlayCcdfSvg.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9" fill="#64748b" font-family="Consolas, monospace">{{ yt.label }}</text>
                    </g>
                    <line
                      :x1="multiRunOverlayCcdfSvg.padL"
                      :y1="multiRunOverlayCcdfSvg.padT + multiRunOverlayCcdfSvg.innerH"
                      :x2="multiRunOverlayCcdfSvg.W - multiRunOverlayCcdfSvg.padR"
                      :y2="multiRunOverlayCcdfSvg.padT + multiRunOverlayCcdfSvg.innerH"
                      stroke="#cbd5e1"
                    />
                    <g v-for="(xt, xi) in multiRunOverlayCcdfSvg.xTicks" :key="'cx-' + xi">
                      <text :x="xt.x" :y="multiRunOverlayCcdfSvg.H - 8" text-anchor="middle" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ xt.label }}</text>
                    </g>
                    <path v-if="multiRunOverlayCcdfSvg.soloPath" :d="multiRunOverlayCcdfSvg.soloPath" fill="none" stroke="#386b5e" stroke-width="1.8" stroke-dasharray="4 3" />
                    <g v-for="cv in multiRunOverlayCcdfSvg.curves" :key="cv.id">
                      <path :d="cv.ccdfPath" fill="none" :stroke="cv.color" :stroke-width="cv.isPrimary ? 2.4 : 1.8" />
                    </g>
                  </svg>
                </template>

                <template v-else-if="splitInspectorTab === 'dumbbell_overlay' && multiRunDumbbellSvg">
                  <svg
                    :viewBox="`0 0 ${multiRunDumbbellSvg.W} ${multiRunDumbbellSvg.H}`"
                    class="sl-clean-svg"
                  >
                    <g v-for="(xt, xi) in multiRunDumbbellSvg.xTicks" :key="'dx-' + xi">
                      <line :x1="xt.x" :y1="multiRunDumbbellSvg.padT" :x2="xt.x" :y2="multiRunDumbbellSvg.H - multiRunDumbbellSvg.padB" stroke="#edf2f7" />
                      <text :x="xt.x" :y="multiRunDumbbellSvg.H - 7" text-anchor="middle" font-size="9.2" fill="#475569" font-family="Consolas, monospace">{{ xt.label }}</text>
                    </g>
                    <g v-for="it in multiRunDumbbellSvg.items" :key="it.uid">
                      <text :x="multiRunDumbbellSvg.padL - 8" :y="it.cy + 3.5" text-anchor="end" font-size="9.4" :font-weight="it.isSelected ? '700' : '600'" fill="#1e293b" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ it.label }}</text>
                      <line :x1="it.xSolo" :y1="it.cy" :x2="it.xMean" :y2="it.cy" stroke="#2b4c7e" stroke-width="3.2" stroke-linecap="round" />
                      <line :x1="it.xMean" :y1="it.cy" :x2="it.xP95" :y2="it.cy" stroke="#b07d3b" stroke-width="2.2" />
                      <line :x1="it.xP95" :y1="it.cy" :x2="it.xHwm" :y2="it.cy" stroke="#8c3f39" stroke-width="1.5" stroke-dasharray="3 2" />
                      <circle :cx="it.xSolo" :cy="it.cy" r="3.2" fill="#386b5e" />
                      <rect :x="it.xMean - 2.6" :y="it.cy - 2.6" width="5.2" height="5.2" fill="#2b4c7e" />
                      <polygon :points="`${it.xHwm},${it.cy - 4.2} ${it.xHwm + 4.2},${it.cy} ${it.xHwm},${it.cy + 4.2} ${it.xHwm - 4.2},${it.cy}`" fill="#8c3f39" />
                      <text :x="multiRunDumbbellSvg.W - multiRunDumbbellSvg.padR + 6" :y="it.cy + 3.5" font-size="8.8" font-weight="700" fill="#334155" font-family="Consolas, monospace">{{ it.hwmText }}</text>
                    </g>
                  </svg>
                </template>

                <template v-else-if="splitInspectorTab === 'decomp'">
                    <label class="sps-chk">
                      <input v-model="splitDecompNorm" type="checkbox" />
                      100% 占比
                    </label>
                  </template>

                  <button
                    v-if="cursorAMs !== null || cursorBMs !== null"
                    type="button"
                    class="sl-link-btn muted"
                    @click="clearDualCursors"
                  >
                    清除游标
                  </button>

                  <span class="sps-readout">
                    <template v-if="caliperSummary">{{ caliperSummary.text }}</template>
                    <template v-else-if="splitInspectorTab === 'etp' && singleRunEtpSvg?.crosshair">
                      X={{ singleRunEtpSvg.crosshair.xMs.toFixed(2) }}ms · {{ singleRunEtpSvg.crosshair.points[0]?.label }}={{ singleRunEtpSvg.crosshair.points[0]?.yFmt }}
                    </template>
                    <template v-else-if="splitInspectorTab === 'ecdf_overlay' && multiRunOverlayEcdfSvg?.crosshair">
                      X={{ multiRunOverlayEcdfSvg.crosshair.xMs.toFixed(2) }}ms · Y={{ multiRunOverlayEcdfSvg.crosshair.points[0]?.yFmt }}
                    </template>
                    <template v-else-if="splitInspectorTab === 'trace_overlay' && multiRunOverlayTraceSvg?.crosshair">
                      {{ multiRunOverlayTraceSvg.crosshair.xHeader }} · {{ multiRunOverlayTraceSvg.crosshair.points[0]?.yFmt }}
                    </template>
                  </span>

                  <button
                    type="button"
                    class="sl-link-btn"
                    title="打开包含折线图、饼图、小提琴图、热力图、热点图及 19 类图示的完整分析台，并自由挑选/添加对比数据"
                    @click="router.push({ path: '/contention', query: { tab: 'workbook', wb: 'charts' } })"
                  >
                    📊 更多图示与自定义选数据 →
                  </button>
                  <button
                    type="button"
                    class="sl-link-btn muted"
                    @click="studioFullscreenChart = !studioFullscreenChart"
                  >
                    {{ studioFullscreenChart ? '退出全屏' : '全屏' }}
                  </button>
                </div>
              </div>

              <div class="sps-canvas">
                <template v-if="splitInspectorTab === 'etp' && singleRunEtpSvg && selectedRun">
                  <svg
                    :viewBox="`0 0 ${singleRunEtpSvg.W} ${singleRunEtpSvg.H}`"
                    class="sl-clean-svg rvs-interactive-svg"
                    @mousemove="onTimePlotMouseMove($event, singleRunEtpSvg.lo, singleRunEtpSvg.hi, singleRunEtpSvg.padL, singleRunEtpSvg.innerW, singleRunEtpSvg.W, singleRunEtpSvg.H)"
                    @mouseleave="onTimePlotMouseLeave"
                    @click="onTimePlotClick($event, singleRunEtpSvg.lo, singleRunEtpSvg.hi, singleRunEtpSvg.padL, singleRunEtpSvg.innerW, singleRunEtpSvg.W)"
                  >
                    <g v-for="(yt, yi) in singleRunEtpSvg.yTicks" :key="'ey-' + yi">
                      <line :x1="singleRunEtpSvg.padL" :y1="yt.y" :x2="singleRunEtpSvg.W - singleRunEtpSvg.padR" :y2="yt.y" stroke="#edf2f7" />
                      <text :x="singleRunEtpSvg.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#64748b" font-family="Consolas, monospace">{{ yt.label }}</text>
                    </g>
                    <line
                      :x1="singleRunEtpSvg.padL"
                      :y1="singleRunEtpSvg.padT + singleRunEtpSvg.innerH"
                      :x2="singleRunEtpSvg.W - singleRunEtpSvg.padR"
                      :y2="singleRunEtpSvg.padT + singleRunEtpSvg.innerH"
                      stroke="#cbd5e1"
                    />
                    <g v-for="(xt, xi) in singleRunEtpSvg.xTicks" :key="'ex-' + xi">
                      <text :x="xt.x" :y="singleRunEtpSvg.H - 8" text-anchor="middle" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ xt.label }}</text>
                    </g>
                    <template v-if="splitEtpMode === 'hist'">
                      <g v-for="b in singleRunEtpSvg.bars" :key="b.bi">
                        <rect v-if="b.sc > 0" :x="b.x" :y="b.yS" :width="b.w" :height="b.hS" fill="rgba(56, 107, 94, 0.45)" />
                        <rect v-if="b.cc > 0" :x="b.x" :y="b.yC" :width="b.w" :height="b.hC" fill="rgba(47, 85, 104, 0.48)" />
                      </g>
                    </template>
                    <template v-if="splitEtpMode === 'hist' || splitEtpMode === 'kde'">
                      <path :d="singleRunEtpSvg.soloKdePath" fill="none" stroke="#386b5e" stroke-width="1.8" />
                      <path :d="singleRunEtpSvg.corunKdePath" fill="none" stroke="#2f5568" stroke-width="2" />
                    </template>
                    <template v-if="splitEtpMode === 'cdf'">
                      <path :d="singleRunEtpSvg.soloCdfPath" fill="none" stroke="#386b5e" stroke-width="2" stroke-dasharray="4 2" />
                      <path :d="singleRunEtpSvg.corunCdfPath" fill="none" stroke="#2f5568" stroke-width="2.2" />
                    </template>
                    <g v-if="singleRunEtpSvg.soloInView">
                      <line :x1="singleRunEtpSvg.soloX" :y1="singleRunEtpSvg.padT" :x2="singleRunEtpSvg.soloX" :y2="singleRunEtpSvg.padT + singleRunEtpSvg.innerH" stroke="#386b5e" stroke-width="1.3" stroke-dasharray="3 2" />
                      <text :x="singleRunEtpSvg.soloX + 4" :y="singleRunEtpSvg.padT - 5" font-size="9" fill="#386b5e" font-weight="700" font-family="Consolas, monospace">Solo {{ singleRunEtpSvg.sMean }}ms</text>
                    </g>
                    <g v-if="singleRunEtpSvg.hwmInView">
                      <line :x1="singleRunEtpSvg.hwmX" :y1="singleRunEtpSvg.padT - 2" :x2="singleRunEtpSvg.hwmX" :y2="singleRunEtpSvg.padT + singleRunEtpSvg.innerH" stroke="#b8624b" stroke-width="1.6" />
                      <text :x="singleRunEtpSvg.hwmX - 4" :y="singleRunEtpSvg.padT - 5" text-anchor="end" font-size="9" fill="#9e4736" font-weight="700" font-family="Consolas, monospace">Max {{ singleRunEtpSvg.cHwm }}ms</text>
                    </g>
                    <rect
                      v-if="cursorAMs !== null && cursorBMs !== null"
                      :x="Math.min(singleRunEtpSvg.xOf(cursorAMs), singleRunEtpSvg.xOf(cursorBMs))"
                      :y="singleRunEtpSvg.padT"
                      :width="Math.abs(singleRunEtpSvg.xOf(cursorBMs) - singleRunEtpSvg.xOf(cursorAMs))"
                      :height="singleRunEtpSvg.innerH"
                      fill="rgba(47, 85, 104, 0.08)"
                    />
                    <line v-if="cursorAMs !== null" :x1="singleRunEtpSvg.xOf(cursorAMs)" :y1="singleRunEtpSvg.padT" :x2="singleRunEtpSvg.xOf(cursorAMs)" :y2="singleRunEtpSvg.padT + singleRunEtpSvg.innerH" stroke="#2f5568" stroke-width="1.5" />
                    <line v-if="cursorBMs !== null" :x1="singleRunEtpSvg.xOf(cursorBMs)" :y1="singleRunEtpSvg.padT" :x2="singleRunEtpSvg.xOf(cursorBMs)" :y2="singleRunEtpSvg.padT + singleRunEtpSvg.innerH" stroke="#b8624b" stroke-width="1.5" />
                    <g v-if="singleRunEtpSvg.crosshair" style="pointer-events: none">
                      <line :x1="singleRunEtpSvg.crosshair.cx" :y1="singleRunEtpSvg.padT" :x2="singleRunEtpSvg.crosshair.cx" :y2="singleRunEtpSvg.padT + singleRunEtpSvg.innerH" stroke="#64748b" stroke-width="1" stroke-dasharray="3 2" />
                      <line :x1="singleRunEtpSvg.padL" :y1="singleRunEtpSvg.crosshair.cy" :x2="singleRunEtpSvg.W - singleRunEtpSvg.padR" :y2="singleRunEtpSvg.crosshair.cy" :stroke="singleRunEtpSvg.crosshair.color" stroke-width="1" stroke-dasharray="3 2" />
                      <g v-for="pt in singleRunEtpSvg.crosshair.points" :key="'sre-pt-' + pt.id">
                        <circle :cx="singleRunEtpSvg.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 3.6 : 2.6" :fill="pt.color" stroke="#ffffff" stroke-width="1" />
                      </g>
                    </g>
                  </svg>
                </template>

                <template v-else-if="splitInspectorTab === 'ecdf_overlay' && multiRunOverlayEcdfSvg">
                  <svg
                    :viewBox="`0 0 ${multiRunOverlayEcdfSvg.W} ${multiRunOverlayEcdfSvg.H}`"
                    class="sl-clean-svg rvs-interactive-svg"
                    @mousemove="onTimePlotMouseMove($event, multiRunOverlayEcdfSvg.lo, multiRunOverlayEcdfSvg.hi, multiRunOverlayEcdfSvg.padL, multiRunOverlayEcdfSvg.innerW, multiRunOverlayEcdfSvg.W, multiRunOverlayEcdfSvg.H)"
                    @mouseleave="onTimePlotMouseLeave"
                    @click="onTimePlotClick($event, multiRunOverlayEcdfSvg.lo, multiRunOverlayEcdfSvg.hi, multiRunOverlayEcdfSvg.padL, multiRunOverlayEcdfSvg.innerW, multiRunOverlayEcdfSvg.W)"
                  >
                    <line :x1="multiRunOverlayEcdfSvg.padL" :y1="multiRunOverlayEcdfSvg.yP50" :x2="multiRunOverlayEcdfSvg.W - multiRunOverlayEcdfSvg.padR" :y2="multiRunOverlayEcdfSvg.yP50" stroke="#e2e8f0" stroke-dasharray="3 3" />
                    <text :x="multiRunOverlayEcdfSvg.padL - 6" :y="multiRunOverlayEcdfSvg.yP50 + 3.5" text-anchor="end" font-size="9.5" fill="#64748b" font-family="Consolas, monospace">P50</text>
                    <line :x1="multiRunOverlayEcdfSvg.padL" :y1="multiRunOverlayEcdfSvg.yP95" :x2="multiRunOverlayEcdfSvg.W - multiRunOverlayEcdfSvg.padR" :y2="multiRunOverlayEcdfSvg.yP95" stroke="#dfd2c3" stroke-dasharray="4 2" />
                    <text :x="multiRunOverlayEcdfSvg.padL - 6" :y="multiRunOverlayEcdfSvg.yP95 + 3.5" text-anchor="end" font-size="9.5" fill="#865f2d" font-family="Consolas, monospace">P95</text>
                    <line
                      :x1="multiRunOverlayEcdfSvg.padL"
                      :y1="multiRunOverlayEcdfSvg.padT + multiRunOverlayEcdfSvg.innerH"
                      :x2="multiRunOverlayEcdfSvg.W - multiRunOverlayEcdfSvg.padR"
                      :y2="multiRunOverlayEcdfSvg.padT + multiRunOverlayEcdfSvg.innerH"
                      stroke="#cbd5e1"
                    />
                    <g v-for="(xt, xi) in multiRunOverlayEcdfSvg.xTicks" :key="'ox-' + xi">
                      <text :x="xt.x" :y="multiRunOverlayEcdfSvg.H - 8" text-anchor="middle" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ xt.label }}</text>
                    </g>
                    <path v-if="multiRunOverlayEcdfSvg.soloPath" :d="multiRunOverlayEcdfSvg.soloPath" fill="none" stroke="#386b5e" stroke-width="1.8" stroke-dasharray="4 3" />
                    <g v-for="cv in multiRunOverlayEcdfSvg.curves" :key="cv.id">
                      <path :d="cv.path" fill="none" :stroke="cv.color" :stroke-width="cv.isPrimary ? 2.4 : 1.8" />
                    </g>
                  </svg>
                </template>

                <template v-else-if="splitInspectorTab === 'trace_overlay' && multiRunOverlayTraceSvg">
                  <svg
                    :viewBox="`0 0 ${multiRunOverlayTraceSvg.W} ${multiRunOverlayTraceSvg.H}`"
                    class="sl-clean-svg rvs-interactive-svg"
                    @mousemove="onTracePlotMouseMove($event, multiRunOverlayTraceSvg.maxRounds, multiRunOverlayTraceSvg.padL, multiRunOverlayTraceSvg.innerW, multiRunOverlayTraceSvg.W, multiRunOverlayTraceSvg.H)"
                    @mouseleave="onTracePlotMouseLeave"
                  >
                    <g v-for="(yt, yi) in multiRunOverlayTraceSvg.yTicks" :key="'ty-' + yi">
                      <line :x1="multiRunOverlayTraceSvg.padL" :y1="yt.y" :x2="multiRunOverlayTraceSvg.W - multiRunOverlayTraceSvg.padR" :y2="yt.y" stroke="#edf2f7" />
                      <text :x="multiRunOverlayTraceSvg.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#64748b" font-family="Consolas, monospace">{{ yt.label }}</text>
                    </g>
                    <g v-for="(rt, ri) in multiRunOverlayTraceSvg.roundTicks" :key="'tr-' + ri">
                      <text :x="rt.x" :y="multiRunOverlayTraceSvg.H - 8" text-anchor="middle" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ rt.label }}</text>
                    </g>
                    <path v-if="multiRunOverlayTraceSvg.soloPath" :d="multiRunOverlayTraceSvg.soloPath" fill="none" stroke="#386b5e" stroke-width="1.8" stroke-dasharray="4 3" />
                    <g v-for="sr in multiRunOverlayTraceSvg.series" :key="sr.id">
                      <path :d="sr.path" fill="none" :stroke="sr.color" :stroke-width="sr.isPrimary ? 2.4 : 1.7" />
                      <circle
                        v-for="nd in sr.nodes"
                        :key="nd.round"
                        :cx="nd.cx"
                        :cy="nd.cy"
                        :r="nd.trimmed ? 4.4 : 3"
                        :fill="nd.trimmed ? '#ffffff' : sr.color"
                        :stroke="nd.trimmed ? '#865f2d' : '#ffffff'"
                        :stroke-width="nd.trimmed ? 1.7 : 1"
                      />
                    </g>
                  </svg>
                </template>

                <template v-else-if="splitInspectorTab === 'ccdf_overlay' && multiRunOverlayCcdfSvg">
                  <svg
                    :viewBox="`0 0 ${multiRunOverlayCcdfSvg.W} ${multiRunOverlayCcdfSvg.H}`"
                    class="sl-clean-svg rvs-interactive-svg"
                  >
                    <g v-for="(yt, yi) in multiRunOverlayCcdfSvg.yTicks" :key="'cy-' + yi">
                      <line :x1="multiRunOverlayCcdfSvg.padL" :y1="yt.y" :x2="multiRunOverlayCcdfSvg.W - multiRunOverlayCcdfSvg.padR" :y2="yt.y" stroke="#e2e8f0" stroke-dasharray="3 3" />
                      <text :x="multiRunOverlayCcdfSvg.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9" fill="#64748b" font-family="Consolas, monospace">{{ yt.label }}</text>
                    </g>
                    <line
                      :x1="multiRunOverlayCcdfSvg.padL"
                      :y1="multiRunOverlayCcdfSvg.padT + multiRunOverlayCcdfSvg.innerH"
                      :x2="multiRunOverlayCcdfSvg.W - multiRunOverlayCcdfSvg.padR"
                      :y2="multiRunOverlayCcdfSvg.padT + multiRunOverlayCcdfSvg.innerH"
                      stroke="#cbd5e1"
                    />
                    <g v-for="(xt, xi) in multiRunOverlayCcdfSvg.xTicks" :key="'cx-' + xi">
                      <text :x="xt.x" :y="multiRunOverlayCcdfSvg.H - 8" text-anchor="middle" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ xt.label }}</text>
                    </g>
                    <path v-if="multiRunOverlayCcdfSvg.soloPath" :d="multiRunOverlayCcdfSvg.soloPath" fill="none" stroke="#386b5e" stroke-width="1.8" stroke-dasharray="4 3" />
                    <g v-for="cv in multiRunOverlayCcdfSvg.curves" :key="cv.id">
                      <path :d="cv.ccdfPath" fill="none" :stroke="cv.color" :stroke-width="cv.isPrimary ? 2.4 : 1.8" />
                    </g>
                  </svg>
                </template>

                <template v-else-if="splitInspectorTab === 'dumbbell_overlay' && multiRunDumbbellSvg">
                  <svg
                    :viewBox="`0 0 ${multiRunDumbbellSvg.W} ${multiRunDumbbellSvg.H}`"
                    class="sl-clean-svg"
                  >
                    <g v-for="(xt, xi) in multiRunDumbbellSvg.xTicks" :key="'dx-' + xi">
                      <line :x1="xt.x" :y1="multiRunDumbbellSvg.padT" :x2="xt.x" :y2="multiRunDumbbellSvg.H - multiRunDumbbellSvg.padB" stroke="#edf2f7" />
                      <text :x="xt.x" :y="multiRunDumbbellSvg.H - 7" text-anchor="middle" font-size="9.2" fill="#475569" font-family="Consolas, monospace">{{ xt.label }}</text>
                    </g>
                    <g v-for="it in multiRunDumbbellSvg.items" :key="it.uid">
                      <text :x="multiRunDumbbellSvg.padL - 8" :y="it.cy + 3.5" text-anchor="end" font-size="9.4" :font-weight="it.isSelected ? '700' : '600'" fill="#1e293b" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ it.label }}</text>
                      <line :x1="it.xSolo" :y1="it.cy" :x2="it.xMean" :y2="it.cy" stroke="#2b4c7e" stroke-width="3.2" stroke-linecap="round" />
                      <line :x1="it.xMean" :y1="it.cy" :x2="it.xP95" :y2="it.cy" stroke="#b07d3b" stroke-width="2.2" />
                      <line :x1="it.xP95" :y1="it.cy" :x2="it.xHwm" :y2="it.cy" stroke="#8c3f39" stroke-width="1.5" stroke-dasharray="3 2" />
                      <circle :cx="it.xSolo" :cy="it.cy" r="3.2" fill="#386b5e" />
                      <rect :x="it.xMean - 2.6" :y="it.cy - 2.6" width="5.2" height="5.2" fill="#2b4c7e" />
                      <polygon :points="`${it.xHwm},${it.cy - 4.2} ${it.xHwm + 4.2},${it.cy} ${it.xHwm},${it.cy + 4.2} ${it.xHwm - 4.2},${it.cy}`" fill="#8c3f39" />
                      <text :x="multiRunDumbbellSvg.W - multiRunDumbbellSvg.padR + 6" :y="it.cy + 3.5" font-size="8.8" font-weight="700" fill="#334155" font-family="Consolas, monospace">{{ it.hwmText }}</text>
                    </g>
                  </svg>
                </template>

                <template v-else-if="splitInspectorTab === 'decomp'">
                  <div class="sl-decomp-list">
                    <div
                      v-for="row in timingProfileRows"
                      :key="'dc-' + row.id"
                      class="sdl-row"
                      :class="{ active: selectedRun?.id === row.id }"
                      @click="selectHistoryRun(row.run)"
                    >
                      <div class="sdl-meta">
                        <span>{{ row.name }}</span>
                        <code>Max {{ row.hwmMs }}ms ({{ row.hwmIf }}×) · ΔT +{{ row.netMs }}ms</code>
                      </div>
                      <div class="bar-track">
                        <div class="seg solo" :style="{ width: `${row.wSoloPct}%` }"></div>
                        <div class="seg ovh" :style="{ width: `${row.wOvhPct}%` }"></div>
                        <div class="seg net" :style="{ width: `${row.wNetPct}%` }"></div>
                        <div class="seg tail" :style="{ width: `${row.wTailPct}%` }"></div>
                      </div>
                    </div>
                  </div>
                </template>
              </div>
            </div>

            <!-- 3) 无外框学术三线/横线明细表 -->
            <div v-if="chartRuns.length > 0" class="sl-table-section">
              <div class="sts-head">
                <div class="sts-tabs">
                  <button
                    type="button"
                    :class="{ active: benchLeftTab === 'rounds' }"
                    @click="benchLeftTab = 'rounds'"
                  >
                    逐轮采样明细 ({{ selectedRun?.metrics?.rounds?.length || 0 }})
                  </button>
                  <button
                    type="button"
                    :class="{ active: benchLeftTab === 'runs' }"
                    @click="benchLeftTab = 'runs'"
                  >
                    多组记录对比 ({{ timingProfileRows.length }})
                  </button>
                </div>
                <div v-if="benchLeftTab === 'runs'" class="sts-actions">
                  <button type="button" class="sl-link-btn muted" @click="selectTop3Overlay">叠绘前3</button>
                  <button type="button" class="sl-link-btn muted" @click="selectOnlyCurrentOverlay">仅当前</button>
                </div>
              </div>

              <table
                v-if="benchLeftTab === 'rounds' && selectedRun?.metrics?.rounds?.length && rtArchSummary"
                class="sl-clean-table"
              >
                <thead>
                  <tr>
                    <th>轮次</th>
                    <th class="num">单核基线 T<sub>solo</sub></th>
                    <th class="num">同步开销 O<sub>sync</sub></th>
                    <th class="num">并发耗时 T<sub>corun</sub></th>
                    <th class="num">净争用 ΔT</th>
                    <th class="num">减速比</th>
                    <th class="num">单轮净增幅</th>
                    <th class="num">结温</th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="pt in selectedRun.metrics.rounds"
                    :key="pt.round"
                  >
                    <td>
                      <strong>R{{ pt.round }}</strong>
                      <span v-if="pt.round === rtArchSummary.wcetRound" class="sl-inline-mark warn">★最大</span>
                    </td>
                    <td class="num">{{ Number(pt.solo_ms).toFixed(2) }} ms</td>
                    <td class="num">{{ Number(pt.overhead_ms).toFixed(2) }} ms</td>
                    <td class="num"><strong>{{ Number(pt.corun_ms).toFixed(2) }} ms</strong></td>
                    <td class="num accent">+{{ Number(pt.net_delay_ms).toFixed(2) }} ms</td>
                    <td class="num">{{ Number(pt.slowdown).toFixed(2) }}×</td>
                    <td class="num accent">
                      +{{ ((Number(pt.net_delay_ms) / Math.max(0.001, Number(pt.solo_ms))) * 100).toFixed(1) }}%
                    </td>
                    <td class="num">{{ pt.temp_c ? `${pt.temp_c}°C` : '—' }}</td>
                  </tr>
                </tbody>
              </table>

              <table v-else class="sl-clean-table">
                <thead>
                  <tr>
                    <th style="width: 38px">叠绘</th>
                    <th>实验方案</th>
                    <th class="num">单核 T<sub>solo</sub></th>
                    <th class="num">并发均值</th>
                    <th class="num">实测最大耗时</th>
                    <th class="num">净争用增幅</th>
                    <th>判定</th>
                    <th style="width: 28px"></th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="row in timingProfileRows"
                    :key="row.id"
                    :class="{ selected: selectedRun?.id === row.id }"
                    @click="selectHistoryRun(row.run)"
                  >
                    <td @click.stop>
                      <input type="checkbox" :checked="row.isOverlay" @change="toggleOverlayRun(row.id)" />
                    </td>
                    <td>
                      <i class="run-swatch" :style="{ background: row.color }"></i>
                      <strong>{{ row.name }}</strong>
                      <span v-if="row.isDemo" class="sl-inline-mark">样本</span>
                    </td>
                    <td class="num">{{ row.soloMs }} ms</td>
                    <td class="num">{{ row.meanMs }} ms</td>
                    <td class="num"><strong>{{ row.hwmMs }} ms</strong> ({{ row.hwmIf }}×)</td>
                    <td class="num accent">+{{ row.netPct }}%</td>
                    <td>
                      <span :class="row.sig ? 'ok-txt' : 'muted-txt'">
                        {{ row.sig ? '显著 (≥3%)' : row.highJitter ? '波动较大' : '微弱' }}
                      </span>
                    </td>
                    <td @click.stop>
                      <button class="btn-del-xs" @click="removeRun(row.run)">✕</button>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </template>
        </div>

        <!-- ===== 舞台视图 2：纯静态『程序与干扰原语库（代码与控制流图）』（与具体 CPU 核心解耦、不混入测试结果） ===== -->
        <div v-else-if="stageView === 'code_cfg'" class="sl-padded-stage">
          <div class="code-lib-header">
            <div class="clh-tabs" role="tablist" aria-label="程序库与编译结构分类">
              <button
                type="button"
                class="clh-tab"
                :class="{ active: codeLibSection === 'real_lib' }"
                @click="codeLibSection = 'real_lib'"
              >
                真实 C 程序库 ({{ cLibraryPrograms.length }})
              </button>
              <button
                type="button"
                class="clh-tab"
                :class="{ active: codeLibSection === 'synth_lib' }"
                @click="codeLibSection = 'synth_lib'; selectSynthLibraryPrimitive(atlasPrimitiveKey || 'cache')"
              >
                合成干扰原语库 ({{ atlasPrimList.filter((x) => x.key !== 'custom_c').length }})
              </button>
              <button
                type="button"
                class="clh-tab"
                :class="{ active: codeLibSection === 'gcc_cfg' }"
                @click="codeLibSection = 'gcc_cfg'"
              >
                编译优化与汇编 CFG
              </button>
            </div>
            <span class="clh-note">
              静态程序库结构检视：源码、<code>@param</code> 标签与控制流图（CFG）均属于程序自身属性，与运行在哪个 CPU 核无关
            </span>
          </div>

          <!-- 1) 真实 C 程序库：任选程序查看源码、@param 宏参数与 CFG 控制流图 -->
          <div v-if="codeLibSection === 'real_lib'" class="code-lib-panel">
            <div class="clp-toolbar">
              <input
                v-model="codeLibSearch"
                type="text"
                class="clp-search"
                placeholder="筛选程序名 / 算法类别 / 涉及共享资源（如 LLC、TLB、行缓冲）..."
              />
              <button
                type="button"
                class="sl-link-btn"
                @click="codeLibShowRawSource = !codeLibShowRawSource"
              >
                {{ codeLibShowRawSource ? '▾ 收起 C11 源码' : '▸ 查看 C11 源码' }}
              </button>
              <button
                type="button"
                class="sl-link-btn"
                @click="jumpToEditProgramInLibrary(activeCodeLibProg?.key)"
              >
                在程序库中编辑 / 新增程序 →
              </button>
            </div>

            <div class="clp-prog-pills">
              <button
                v-for="prog in filteredCodeLibPrograms"
                :key="prog.key"
                type="button"
                class="clp-pill"
                :class="{ active: activeCodeLibProg?.key === prog.key }"
                @click="codeLibSelectedKey = prog.key"
              >
                <strong>{{ prog.name.split(' ')[0] }}</strong>
                <small>{{ (prog.shared_resources || [])[0] || prog.category }}</small>
              </button>
            </div>

            <template v-if="activeCodeLibProg">
              <div class="clp-meta-strip">
                <span><strong>{{ activeCodeLibProg.name }}</strong></span>
                <span>类别：{{ activeCodeLibProg.category }}</span>
                <span>默认工作集：<code>{{ activeCodeLibProg.working_set_kb }} KiB</code></span>
                <span v-if="activeCodeLibProg.shared_resources?.length">
                  涉及共享存储层：<code>{{ activeCodeLibProg.shared_resources.join(' · ') }}</code>
                </span>
              </div>

              <!-- 该程序在当前开发板上测得的最坏干扰锚点联动（一键跳至原语库查看触发最坏减速的干扰代码） -->
              <div v-if="activeProgMeasuredWorst" class="clp-worst-link-strip">
                <span>
                  🔥 <strong>{{ activeProgMeasuredWorst.sourceBadge }}最坏干扰参数</strong>：最大减速
                  <code>{{ activeProgMeasuredWorst.wcetSlowdown }}×</code>
                  <template v-if="activeProgMeasuredWorst.hwmMs > 0">
                    (T<sub>max</sub>={{ activeProgMeasuredWorst.hwmMs }}ms · 净增 +{{ activeProgMeasuredWorst.netPct }}%)
                  </template>
                  — 干扰源
                  <code>
                    {{ atlasPrimList.find((x) => x.key === activeProgMeasuredWorst?.primitive)?.label || activeProgMeasuredWorst.primitive }}
                    ({{ activeProgMeasuredWorst.workingSetKb }}KiB / +{{ activeProgMeasuredWorst.strideBytes }}B / {{ activeProgMeasuredWorst.accessMode }} / {{ activeProgMeasuredWorst.dutyPct }}%)
                  </code>
                </span>
                <button
                  type="button"
                  class="sl-link-btn"
                  @click="inspectMeasuredWorstInSynthLib(activeProgMeasuredWorst)"
                >
                  在原语库预览该最坏干扰代码 →
                </button>
              </div>

              <div v-if="codeLibShowRawSource" style="margin-bottom: 10px">
                <HighlightedCodePane
                  :code="activeCodeLibProg.c_code"
                  lang="c"
                  :min-height="150"
                  :max-height="240"
                  :param-values="[activeCodeLibProg.working_set_kb, ...Object.values(codeLibTagValues)]"
                  :title-tag="activeCodeLibProg.key.replace('builtin:', '').toUpperCase()"
                />
              </div>

              <CodeParamTagsBar
                v-if="activeCodeLibProg.param_tags?.length"
                v-model="codeLibTagValues"
                :c-code="activeCodeLibProg.c_code"
                compact
                :title="`${activeCodeLibProg.name.split(' ')[0]} · @param 可调宏参数预览`"
              />

              <InterferenceCodeVisualizer
                primitive="victim_c"
                core-label=""
                :program-title="activeCodeLibProg.name"
                :working-set-kb="activeCodeLibProg.working_set_kb"
                :iterations="activeCodeLibProg.default_iters || 4"
                :llc-kb="boardLlcKb"
                :custom-c-code="activeCodeLibProg.c_code"
                :tag-values="codeLibTagValues"
              />
            </template>
          </div>

          <!-- 2) 合成干扰原语库：独立检视 8 类访存干扰原语的参数化代码、CFG 与硬件触达机理 -->
          <div v-else-if="codeLibSection === 'synth_lib'" class="code-lib-panel">
            <div class="clp-prog-pills">
              <button
                v-for="ap in atlasPrimList.filter((x) => x.key !== 'custom_c')"
                :key="ap.key"
                type="button"
                class="clp-pill"
                :class="{ active: atlasPrimitiveKey === ap.key }"
                @click="selectSynthLibraryPrimitive(ap.key)"
              >
                <strong>{{ ap.label }}</strong>
              </button>
            </div>

            <div class="clp-synth-params">
              <div class="csp-top-row">
                <span class="csp-lbl">原语代码参数预览（支持实测极值回填 · 自定义范围 · 自定义取值）：</span>
                <span class="csp-live-pill mono">{{ synthPreviewLiveSummary }}</span>
                <div class="csp-act-group">
                  <button
                    type="button"
                    class="csp-act-btn custom-toggle"
                    :class="{ active: showSynthCustomDrawer || activeCustomRuleCount > 0 }"
                    title="自定义每个参数的取值范围 [Min~Max, 步进/等比/均分]、添加任意离散取值，或隐藏内置写死档位"
                    @click="showSynthCustomDrawer = !showSynthCustomDrawer"
                  >
                    ⚙ 自定义范围/取值<template v-if="activeCustomRuleCount > 0"> ({{ activeCustomRuleCount }})</template>
                  </button>
                  <button
                    v-if="synthPreviewIsModified"
                    type="button"
                    class="csp-act-btn reset"
                    :title="synthPreviewSpec.recMultilineTip"
                    @click="resetSynthPreviewRecommended"
                  >
                    ★ 恢复推荐
                  </button>
                  <button
                    type="button"
                    class="csp-act-btn apply"
                    title="将当前预览的原语类型及工作集、步长、访存方式、占空比一键应用到实验台并发干扰核"
                    @click="applySynthPreviewToInterfererCores"
                  >
                    填入实验台干扰核 →
                  </button>
                </div>
              </div>

              <!-- 实板测量最坏干扰 / 极值点 / 自定义快照 一键载入条 -->
              <div class="csp-measured-row">
                <span class="cmr-title">参数来源快选：</span>

                <button
                  v-if="primWorstAnchor"
                  type="button"
                  class="cmr-chip worst"
                  :title="primWorstAnchor.detailTip"
                  @click="applyMeasuredAnchorToPreview(primWorstAnchor)"
                >
                  🔥 当前原语最坏实测 ({{ primWorstAnchor.wcetSlowdown }}× · {{ primWorstAnchor.workingSetKb }}K/+{{ primWorstAnchor.strideBytes }}B)
                </button>

                <button
                  v-if="primHighJitterAnchor"
                  type="button"
                  class="cmr-chip jitter"
                  :title="primHighJitterAnchor.detailTip"
                  @click="applyMeasuredAnchorToPreview(primHighJitterAnchor)"
                >
                  📊 高抖动拐点 (CV {{ primHighJitterAnchor.cvPct }}% · {{ primHighJitterAnchor.workingSetKb }}K/+{{ primHighJitterAnchor.strideBytes }}B)
                </button>

                <button
                  v-if="primMildBaselineAnchor"
                  type="button"
                  class="cmr-chip mild"
                  :title="primMildBaselineAnchor.detailTip"
                  @click="applyMeasuredAnchorToPreview(primMildBaselineAnchor)"
                >
                  🟢 最低干扰对照 ({{ primMildBaselineAnchor.wcetSlowdown }}× · {{ primMildBaselineAnchor.workingSetKb }}K/+{{ primMildBaselineAnchor.strideBytes }}B)
                </button>

                <select
                  class="cmr-sel"
                  :value="selectedMeasuredAnchorUid"
                  @change="onSelectMeasuredAnchorDropdown(($event.target as HTMLSelectElement).value)"
                >
                  <option value="">
                    从实测最坏干扰 / 方案库 / 自定义快照载入 ({{ allMeasuredAnchors.length + primCustomSpace.snapshots.length }} 项)...
                  </option>
                  <optgroup v-if="primMeasuredAnchors.filter((x) => x.sourceKind !== 'SCHEME').length" label="🔥 当前原语 · 实测干扰记录 (按最坏减速降序)">
                    <option
                      v-for="ma in primMeasuredAnchors.filter((x) => x.sourceKind !== 'SCHEME').slice(0, 12)"
                      :key="ma.uid"
                      :value="ma.uid"
                    >
                      [{{ ma.sourceBadge }} {{ ma.wcetSlowdown }}×] {{ ma.workingSetKb }}KiB / +{{ ma.strideBytes }}B / {{ ma.accessMode }} / {{ ma.dutyPct }}% ({{ ma.victimName }})
                    </option>
                  </optgroup>
                  <optgroup v-if="globalWorstMeasuredAnchors.length" label="⚡ 全库跨原语 · 实测最坏干扰 Top-8 (自动切换对应原语)">
                    <option
                      v-for="(ga, gi) in globalWorstMeasuredAnchors"
                      :key="'g-' + ga.uid"
                      :value="ga.uid"
                    >
                      Top#{{ gi + 1 }} {{ ga.wcetSlowdown }}× · {{ atlasPrimList.find((x) => x.key === ga.primitive)?.label || ga.primitive }} ({{ ga.workingSetKb }}K/+{{ ga.strideBytes }}B/{{ ga.accessMode }}/{{ ga.dutyPct }}%)
                    </option>
                  </optgroup>
                  <optgroup v-if="primCustomSpace.snapshots.length" label="★ 我的自定义参数组合快照">
                    <option v-for="sn in primCustomSpace.snapshots" :key="sn.id" :value="`snap:${sn.id}`">
                      ★ {{ sn.label }} ({{ sn.wsKb }}K / +{{ sn.strideB }}B / {{ sn.mode }} / {{ sn.dutyPct }}%)
                    </option>
                  </optgroup>
                  <optgroup v-if="allMeasuredAnchors.filter((x) => x.sourceKind === 'SCHEME').length" label="📁 已保存自定义测试方案">
                    <option
                      v-for="sc in allMeasuredAnchors.filter((x) => x.sourceKind === 'SCHEME')"
                      :key="sc.uid"
                      :value="sc.uid"
                    >
                      {{ sc.configLabel }} ({{ sc.primitive }} · {{ sc.workingSetKb }}K/+{{ sc.strideBytes }}B)
                    </option>
                  </optgroup>
                </select>

                <button
                  type="button"
                  class="cmr-icon-btn"
                  :disabled="loadingMeasuredAnchors"
                  title="重新从后端实验台账同步最新单测、批量扫描与最坏干扰搜索结果"
                  @click="refreshMeasuredParamAnchors"
                >
                  {{ loadingMeasuredAnchors ? '...' : '↻' }}
                </button>

                <button
                  type="button"
                  class="cmr-link-btn"
                  title="前往最坏干扰搜索模块在开发板上自动寻优最大减速参数"
                  @click="studioTab = 'autotune'"
                >
                  去搜索最坏干扰 →
                </button>
              </div>

              <!-- 用户保存的自定义参数组合快照快捷胶囊 -->
              <div v-if="primCustomSpace.snapshots.length > 0" class="csp-snap-strip">
                <span class="cmr-title">自定义快照：</span>
                <span
                  v-for="sn in primCustomSpace.snapshots"
                  :key="sn.id"
                  class="csp-snap-pill"
                  :title="`${sn.primitive} · ${sn.wsKb} KiB / +${sn.strideB} B / ${sn.mode} / ${sn.dutyPct}% / ${sn.iters}轮`"
                >
                  <button type="button" class="ssp-main" @click="applySavedSynthSnapshot(sn)">
                    ★ {{ sn.label }}
                  </button>
                  <button type="button" class="ssp-del" title="删除此快照" @click="removeSavedSynthSnapshot(sn.id)">×</button>
                </span>
              </div>

              <!-- 按需展开：自定义范围 [Min~Max + 等差/等比/均分] 与自定义离散取值编辑器 -->
              <div v-if="showSynthCustomDrawer" class="csp-custom-drawer">
                <div class="scd-header">
                  <strong>自定义参数范围与自定义离散取值（脱离固定预设限制 · 自动保存至本地）</strong>
                  <div class="scd-toggles">
                    <label class="scd-chk" title="勾选后下拉框仅展示你的「自定义取值」「自定义范围序列」与「实板测量极值」，彻底隐藏系统内置默认档位">
                      <input v-model="primCustomSpace.hideBuiltinPresets" type="checkbox" />
                      <span>仅显示自定义与实测项（隐藏内置写死档位）</span>
                    </label>
                    <label class="scd-chk">
                      <input v-model="primCustomSpace.includeRefBaselines" type="checkbox" />
                      <span>含板卡参考基线</span>
                    </label>
                    <button type="button" class="scd-close-btn" @click="showSynthCustomDrawer = false">收起 ▴</button>
                  </div>
                </div>

                <div class="scd-axis-list">
                  <div
                    v-for="axMeta in ([
                      { key: 'ws', title: '工作集容量', unit: 'KiB', ph: '如: 48, 96, 384, 768, 1536 或 128..2048:+128' },
                      { key: 'stride', title: '访问步长', unit: 'B', ph: '如: 3, 12, 24, 48, 72, 320 或 4..1024:*2' },
                      { key: 'duty', title: '注入占空比', unit: '%', ph: '如: 12, 28, 45, 62, 88 或 10..100:+15' },
                      { key: 'iters', title: '外层循环轮数', unit: '轮', ph: '如: 3, 5, 10, 20, 50 或 2..64:*2' },
                    ] as Array<{ key: SynthParamFieldKey; title: string; unit: string; ph: string }>)"
                    :key="axMeta.key"
                    class="scd-axis-row"
                  >
                    <label class="scd-chk axis-name">
                      <input v-model="primCustomSpace.axes[axMeta.key].rangeEnabled" type="checkbox" />
                      <strong>{{ axMeta.title }} ({{ axMeta.unit }})</strong>
                    </label>

                    <div class="scd-range-inputs">
                      <span class="scd-sub">自定义范围</span>
                      <input
                        v-model.number="primCustomSpace.axes[axMeta.key].min"
                        type="number"
                        class="scd-num"
                        title="自定义范围起点 Min"
                      />
                      <span>~</span>
                      <input
                        v-model.number="primCustomSpace.axes[axMeta.key].max"
                        type="number"
                        class="scd-num"
                        title="自定义范围终点 Max"
                      />
                      <select v-model="primCustomSpace.axes[axMeta.key].mode" class="scd-sel">
                        <option value="linear">等差 +步长</option>
                        <option value="geom">等比 ×倍率</option>
                        <option value="linspace">均分 N 档</option>
                      </select>
                      <input
                        v-if="primCustomSpace.axes[axMeta.key].mode === 'linear'"
                        v-model.number="primCustomSpace.axes[axMeta.key].step"
                        type="number"
                        min="1"
                        class="scd-num sm"
                        title="等差步长"
                      />
                      <input
                        v-else-if="primCustomSpace.axes[axMeta.key].mode === 'geom'"
                        v-model.number="primCustomSpace.axes[axMeta.key].ratio"
                        type="number"
                        min="1.1"
                        step="0.5"
                        class="scd-num sm"
                        title="等比递增倍率（如 2 表示每次 ×2）"
                      />
                      <input
                        v-else
                        v-model.number="primCustomSpace.axes[axMeta.key].count"
                        type="number"
                        min="2"
                        max="64"
                        class="scd-num sm"
                        title="均分档位数"
                      />
                    </div>

                    <div class="scd-discrete-inputs">
                      <span class="scd-sub">自定义取值</span>
                      <input
                        v-model="primCustomSpace.axes[axMeta.key].customValuesText"
                        type="text"
                        class="scd-txt mono"
                        :placeholder="axMeta.ph"
                      />
                      <button
                        v-if="primCustomSpace.axes[axMeta.key].customValuesText"
                        type="button"
                        class="scd-mini-btn"
                        @click="primCustomSpace.axes[axMeta.key].customValuesText = ''"
                      >
                        清空
                      </button>
                      <button
                        v-if="axMeta.key !== 'iters'"
                        type="button"
                        class="scd-mini-btn accent"
                        title="按此项设定的自定义范围与自定义取值一键生成多组配置送入「批量干扰测试」"
                        @click="enqueueCustomAxisSweepToBatch(axMeta.key)"
                      >
                        批量扫此项 →
                      </button>
                    </div>
                  </div>
                </div>

                <div class="scd-footer">
                  <div class="scd-snap-maker">
                    <span>保存当前五维参数组合为快捷快照：</span>
                    <input
                      v-model="synthSnapshotNameDraft"
                      type="text"
                      class="scd-txt"
                      placeholder="可选快照名（如：树莓派跨行最坏点 / L1行内4B测试）"
                      @keydown.enter.prevent="saveCurrentSynthSnapshot"
                    />
                    <button type="button" class="scd-mini-btn accent" @click="saveCurrentSynthSnapshot">
                      + 保存组合快照
                    </button>
                  </div>
                </div>
              </div>

              <div class="csp-controls-grid">
                <div class="csp-field" :title="synthPreviewSpec.wsHoverTip">
                  <span class="csp-f-title">
                    工作集
                    <em>({{ primCustomSpace.axes.ws.rangeEnabled ? `自定义 ${primCustomSpace.axes.ws.min}~${primCustomSpace.axes.ws.max}` : '4~65536' }} KiB)</em>
                  </span>
                  <div class="csp-combo">
                    <select v-model.number="synthPreviewWsKb" class="clp-sel mono">
                      <optgroup v-if="synthPreviewWsGroups.customOpt.length" label="当前手输值">
                        <option v-for="o in synthPreviewWsGroups.customOpt" :key="'cws-' + o.kb" :value="o.kb">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewWsGroups.gMeasured.length" label="🔥 实板测量的最坏/历史工作集">
                        <option v-for="o in synthPreviewWsGroups.gMeasured" :key="'mws-' + o.kb" :value="o.kb">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewWsGroups.gCustomDiscrete.length" label="★ 我的自定义取值">
                        <option v-for="o in synthPreviewWsGroups.gCustomDiscrete" :key="'dws-' + o.kb" :value="o.kb">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewWsGroups.gCustomRange.length" :label="`📐 自定义范围序列 (${primCustomSpace.axes.ws.min}~${primCustomSpace.axes.ws.max} KiB)`">
                        <option v-for="o in synthPreviewWsGroups.gCustomRange" :key="'rws-' + o.kb" :value="o.kb">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewWsGroups.g1.length" label="L1 / L2 私有缓存内小工作集">
                        <option v-for="o in synthPreviewWsGroups.g1" :key="'ws1-' + o.kb" :value="o.kb">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewWsGroups.g2.length" :label="`共享末级缓存临界区 (板端 LLC = ${boardLlcKb} KiB)`">
                        <option v-for="o in synthPreviewWsGroups.g2" :key="'ws2-' + o.kb" :value="o.kb">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewWsGroups.g3.length" label="超 LLC 容量 · 穿透主存 DRAM 区">
                        <option v-for="o in synthPreviewWsGroups.g3" :key="'ws3-' + o.kb" :value="o.kb">{{ o.label }}</option>
                      </optgroup>
                    </select>
                    <input
                      :value="synthPreviewWsKb"
                      type="number"
                      :min="primCustomSpace.axes.ws.rangeEnabled ? primCustomSpace.axes.ws.min : 4"
                      :max="primCustomSpace.axes.ws.rangeEnabled ? primCustomSpace.axes.ws.max : 65536"
                      :step="primCustomSpace.axes.ws.rangeEnabled && primCustomSpace.axes.ws.mode === 'linear' ? primCustomSpace.axes.ws.step : 1"
                      class="clp-num-inp mono"
                      title="自由输入任意工作集大小 (KiB)"
                      @change="setSynthAxisValue('ws', Number(($event.target as HTMLInputElement).value) || boardLlcKb)"
                    />
                    <button
                      type="button"
                      class="csp-pin-btn"
                      title="将当前工作集数值收藏到「自定义取值」"
                      @click="pinCurrentSynthValueToCustom('ws')"
                    >
                      +
                    </button>
                    <small class="csp-unit">KiB</small>
                  </div>
                  <div v-if="primCustomSpace.axes.ws.rangeEnabled && synthPreviewWsGroups.gCustomRange.length > 1" class="csp-range-bar">
                    <button type="button" @click="stepSynthAxisInCustomRange('ws', -1)">◀</button>
                    <input
                      type="range"
                      :min="0"
                      :max="synthPreviewWsGroups.gCustomRange.length - 1"
                      :value="Math.max(0, synthPreviewWsGroups.gCustomRange.findIndex((x) => x.kb >= synthPreviewWsKb))"
                      @input="setSynthAxisValue('ws', synthPreviewWsGroups.gCustomRange[Number(($event.target as HTMLInputElement).value)].kb)"
                    />
                    <button type="button" @click="stepSynthAxisInCustomRange('ws', 1)">▶</button>
                  </div>
                </div>

                <div class="csp-field" :title="synthPreviewSpec.strideHoverTip">
                  <span class="csp-f-title">
                    访问步长
                    <em>({{ primCustomSpace.axes.stride.rangeEnabled ? `自定义 ${primCustomSpace.axes.stride.min}~${primCustomSpace.axes.stride.max}` : '1~65536' }} B)</em>
                  </span>
                  <div class="csp-combo">
                    <select v-model.number="synthPreviewStrideB" class="clp-sel mono">
                      <optgroup v-if="synthPreviewStrideGroups.customOpt.length" label="当前手输步长">
                        <option v-for="o in synthPreviewStrideGroups.customOpt" :key="'cst-' + o.b" :value="o.b">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewStrideGroups.gMeasured.length" label="🔥 实板测量的最坏/历史步长">
                        <option v-for="o in synthPreviewStrideGroups.gMeasured" :key="'mst-' + o.b" :value="o.b">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewStrideGroups.gCustomDiscrete.length" label="★ 我的自定义取值">
                        <option v-for="o in synthPreviewStrideGroups.gCustomDiscrete" :key="'dst-' + o.b" :value="o.b">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewStrideGroups.gCustomRange.length" :label="`📐 自定义范围序列 (${primCustomSpace.axes.stride.min}~${primCustomSpace.axes.stride.max} B)`">
                        <option v-for="o in synthPreviewStrideGroups.gCustomRange" :key="'rst-' + o.b" :value="o.b">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewStrideGroups.gElem.length" label="缓存行内元素级 (<64B · 含行内局部复用)">
                        <option v-for="o in synthPreviewStrideGroups.gElem" :key="'ste-' + o.b" :value="o.b">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewStrideGroups.gLine.length" label="缓存行边界与反预取跨步 (64B ~ 2KiB)">
                        <option v-for="o in synthPreviewStrideGroups.gLine" :key="'stl-' + o.b" :value="o.b">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewStrideGroups.gPageRow.length" label="MMU 物理页与 DRAM 同 Bank 跨行 (4KiB ~ 64KiB)">
                        <option v-for="o in synthPreviewStrideGroups.gPageRow" :key="'stp-' + o.b" :value="o.b">{{ o.label }}</option>
                      </optgroup>
                    </select>
                    <input
                      :value="synthPreviewStrideB"
                      type="number"
                      :min="primCustomSpace.axes.stride.rangeEnabled ? primCustomSpace.axes.stride.min : 1"
                      :max="primCustomSpace.axes.stride.rangeEnabled ? primCustomSpace.axes.stride.max : 65536"
                      :step="primCustomSpace.axes.stride.rangeEnabled && primCustomSpace.axes.stride.mode === 'linear' ? primCustomSpace.axes.stride.step : 1"
                      class="clp-num-inp mono"
                      title="自由输入任意字节步长 (B)"
                      @change="setSynthAxisValue('stride', Number(($event.target as HTMLInputElement).value) || 64)"
                    />
                    <button
                      type="button"
                      class="csp-pin-btn"
                      title="将当前步长数值收藏到「自定义取值」"
                      @click="pinCurrentSynthValueToCustom('stride')"
                    >
                      +
                    </button>
                    <small class="csp-unit">B</small>
                  </div>
                  <div v-if="primCustomSpace.axes.stride.rangeEnabled && synthPreviewStrideGroups.gCustomRange.length > 1" class="csp-range-bar">
                    <button type="button" @click="stepSynthAxisInCustomRange('stride', -1)">◀</button>
                    <input
                      type="range"
                      :min="0"
                      :max="synthPreviewStrideGroups.gCustomRange.length - 1"
                      :value="Math.max(0, synthPreviewStrideGroups.gCustomRange.findIndex((x) => x.b >= synthPreviewStrideB))"
                      @input="setSynthAxisValue('stride', synthPreviewStrideGroups.gCustomRange[Number(($event.target as HTMLInputElement).value)].b)"
                    />
                    <button type="button" @click="stepSynthAxisInCustomRange('stride', 1)">▶</button>
                  </div>
                </div>

                <div class="csp-field" :title="synthPreviewSpec.modeHoverTip">
                  <span class="csp-f-title">访存方式 / 指令序列</span>
                  <select v-model="synthPreviewMode" class="clp-sel">
                    <option v-for="mo in synthPreviewModeList" :key="mo.value" :value="mo.value">
                      {{ mo.label }}
                    </option>
                  </select>
                </div>

                <div class="csp-field compact" :title="synthPreviewSpec.dutyHoverTip">
                  <span class="csp-f-title">
                    注入占空比
                    <em>({{ primCustomSpace.axes.duty.rangeEnabled ? `${primCustomSpace.axes.duty.min}~${primCustomSpace.axes.duty.max}` : '1~100' }}%)</em>
                  </span>
                  <div class="csp-combo">
                    <select v-model.number="synthPreviewDuty" class="clp-sel mono">
                      <optgroup v-if="synthPreviewDutyGroups.customOpt.length" label="当前手输">
                        <option v-for="o in synthPreviewDutyGroups.customOpt" :key="'cd0-' + o.d" :value="o.d">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewDutyGroups.gMeasured.length" label="🔥 实板测量占空比">
                        <option v-for="o in synthPreviewDutyGroups.gMeasured" :key="'md-' + o.d" :value="o.d">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewDutyGroups.gCustomDiscrete.length" label="★ 自定义取值">
                        <option v-for="o in synthPreviewDutyGroups.gCustomDiscrete" :key="'dd-' + o.d" :value="o.d">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewDutyGroups.gCustomRange.length" label="📐 自定义范围">
                        <option v-for="o in synthPreviewDutyGroups.gCustomRange" :key="'rd-' + o.d" :value="o.d">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewDutyGroups.gBuiltin.length" label="参考占空比">
                        <option v-for="o in synthPreviewDutyGroups.gBuiltin" :key="'bd-' + o.d" :value="o.d">{{ o.label }}</option>
                      </optgroup>
                    </select>
                    <input
                      :value="synthPreviewDuty"
                      type="number"
                      min="1"
                      max="100"
                      step="1"
                      class="clp-num-inp mono narrow"
                      title="自由输入 1% ~ 100% 占空比"
                      @change="setSynthAxisValue('duty', Number(($event.target as HTMLInputElement).value) || 100)"
                    />
                    <button
                      type="button"
                      class="csp-pin-btn"
                      title="收藏当前占空比到「自定义取值」"
                      @click="pinCurrentSynthValueToCustom('duty')"
                    >
                      +
                    </button>
                  </div>
                  <div v-if="primCustomSpace.axes.duty.rangeEnabled && synthPreviewDutyGroups.gCustomRange.length > 1" class="csp-range-bar">
                    <button type="button" @click="stepSynthAxisInCustomRange('duty', -1)">◀</button>
                    <input
                      type="range"
                      :min="0"
                      :max="synthPreviewDutyGroups.gCustomRange.length - 1"
                      :value="Math.max(0, synthPreviewDutyGroups.gCustomRange.findIndex((x) => x.d >= synthPreviewDuty))"
                      @input="setSynthAxisValue('duty', synthPreviewDutyGroups.gCustomRange[Number(($event.target as HTMLInputElement).value)].d)"
                    />
                    <button type="button" @click="stepSynthAxisInCustomRange('duty', 1)">▶</button>
                  </div>
                </div>

                <div class="csp-field compact" title="外层重复扫掠轮数（联动更新控制流图外层循环回边 δ₁ 倍率）">
                  <span class="csp-f-title">
                    外层轮数
                    <em>({{ primCustomSpace.axes.iters.rangeEnabled ? `${primCustomSpace.axes.iters.min}~${primCustomSpace.axes.iters.max}` : '1~500' }})</em>
                  </span>
                  <div class="csp-combo">
                    <select v-model.number="synthPreviewIters" class="clp-sel mono">
                      <optgroup v-if="synthPreviewIterGroups.customOpt.length" label="当前手输">
                        <option v-for="o in synthPreviewIterGroups.customOpt" :key="'ci0-' + o.it" :value="o.it">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewIterGroups.gCustomDiscrete.length" label="★ 自定义取值">
                        <option v-for="o in synthPreviewIterGroups.gCustomDiscrete" :key="'di-' + o.it" :value="o.it">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewIterGroups.gCustomRange.length" label="📐 自定义范围">
                        <option v-for="o in synthPreviewIterGroups.gCustomRange" :key="'ri-' + o.it" :value="o.it">{{ o.label }}</option>
                      </optgroup>
                      <optgroup v-if="synthPreviewIterGroups.gBuiltin.length" label="参考轮数">
                        <option v-for="o in synthPreviewIterGroups.gBuiltin" :key="'bi-' + o.it" :value="o.it">{{ o.label }}</option>
                      </optgroup>
                    </select>
                    <input
                      :value="synthPreviewIters"
                      type="number"
                      min="1"
                      max="500"
                      step="1"
                      class="clp-num-inp mono narrow"
                      title="自由输入外层循环迭代次数"
                      @change="setSynthAxisValue('iters', Number(($event.target as HTMLInputElement).value) || 4)"
                    />
                    <button
                      type="button"
                      class="csp-pin-btn"
                      title="收藏当前轮数到「自定义取值」"
                      @click="pinCurrentSynthValueToCustom('iters')"
                    >
                      +
                    </button>
                  </div>
                  <div v-if="primCustomSpace.axes.iters.rangeEnabled && synthPreviewIterGroups.gCustomRange.length > 1" class="csp-range-bar">
                    <button type="button" @click="stepSynthAxisInCustomRange('iters', -1)">◀</button>
                    <input
                      type="range"
                      :min="0"
                      :max="synthPreviewIterGroups.gCustomRange.length - 1"
                      :value="Math.max(0, synthPreviewIterGroups.gCustomRange.findIndex((x) => x.it >= synthPreviewIters))"
                      @input="setSynthAxisValue('iters', synthPreviewIterGroups.gCustomRange[Number(($event.target as HTMLInputElement).value)].it)"
                    />
                    <button type="button" @click="stepSynthAxisInCustomRange('iters', 1)">▶</button>
                  </div>
                </div>
              </div>
            </div>

            <InterferenceCodeVisualizer
              :primitive="atlasPrimitiveKey === 'custom_c' ? 'cache' : atlasPrimitiveKey"
              core-label="合成访存原语"
              :working-set-kb="synthPreviewWsKb"
              :llc-kb="boardLlcKb"
              :stride-bytes="synthPreviewStrideB"
              :access-mode="synthPreviewMode"
              :duty-pct="synthPreviewDuty"
              :iterations="synthPreviewIters"
              :custom-c-code="interfererRefMap[interfererRefKey].code"
            />
          </div>

          <!-- 3) 编译优化与汇编 CFG：纯静态对比不同 GCC 编译等级生成的指令与汇编控制流图（不掺杂实测结果表） -->
          <div v-else class="code-lib-panel">
            <div class="clp-toolbar">
              <label style="display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 600">
                <span>选择检视程序：</span>
                <select v-model="codeLibSelectedKey" class="clp-sel">
                  <option v-for="p in cLibraryPrograms" :key="p.key" :value="p.key">
                    {{ p.name }}
                  </option>
                </select>
              </label>
              <span class="clh-note">仅对比编译器生成的静态目标码与汇编基本块 CFG；运行耗时分布请前往左侧「测试结果与数据」</span>
            </div>

            <GccOptInspector
              v-if="activeCodeLibProg"
              static-code-only
              :board-id="selectedBoardId || null"
              :board-name="currentBoard?.name || ''"
              :program-name="activeCodeLibProg.name.split(' ')[0]"
              :c-code="activeCodeLibProg.c_code"
              :ref-code="activeCodeLibProg.c_code"
              :ref-title="activeCodeLibProg.name"
              :library-programs="cLibraryPrograms"
              :tag-params="codeLibTagValues"
              :working-set-kb="activeCodeLibProg.working_set_kb"
              :iterations="activeCodeLibProg.default_iters || 4"
            />
          </div>
        </div>

        <!-- ===== 舞台视图 3：由板卡搜索/探测自动补全的『硬件共享存储拓扑』（剥离运行时绑核与 PMU 结果表） ===== -->
        <div v-else-if="stageView === 'topology'" class="sl-padded-stage">
          <div class="sl-topo-container">
            <div class="sl-topo-tierbar">
              <div class="stt-tier-tabs">
                <span class="stt-lbl">架构视图</span>
                <button
                  type="button"
                  class="stt-pill"
                  :class="{ active: topoLayer !== 'master_slave' }"
                  @click="topoLayer = 'soc_layers'"
                >
                  多核共享存储层次图
                </button>
                <button
                  type="button"
                  class="stt-pill"
                  :class="{ active: topoLayer === 'master_slave' }"
                  @click="topoLayer = 'master_slave'"
                >
                  主从互连总线框图
                </button>
              </div>
              <div class="stt-tier-meta">
                <button
                  type="button"
                  class="topo-act-btn"
                  :disabled="probingBoardTelemetry || !selectedBoardId || Boolean(activePreviewCandidate)"
                  title="通过只读 SSH 探测当前开发板的 sysfs / getconf / device-tree 缓存与页表规格并自动补全拓扑"
                  @click="handleProbeSelectedBoard"
                >
                  {{ probingBoardTelemetry ? '探测中...' : '🔄 探测当前板卡补全' }}
                </button>
                <button
                  type="button"
                  class="topo-act-btn"
                  :disabled="discoveringTopoBoards"
                  title="自动搜索本机 ~/.ssh/config、直连局域网/mDNS SSH 开发板与 USB 串口开发板并补全存储拓扑"
                  @click="handleDiscoverBoardsForTopology"
                >
                  {{ discoveringTopoBoards ? '搜索中...' : '📡 搜索本机/网段板卡' }}
                </button>
                <button
                  type="button"
                  class="topo-act-btn muted"
                  :class="{ active: showTopoOverrideEditor }"
                  :disabled="!selectedBoardId || Boolean(activePreviewCandidate)"
                  title="查看或手动校订/补全未能自动暴露的自定义硬件规格"
                  @click="openTopoOverrideEditor"
                >
                  ✏️ 校订规格
                </button>
              </div>
            </div>

            <!-- 板卡自动识别与双源补全画像条 -->
            <div class="topo-autofill-bar">
              <div class="tab-main">
                <span class="tab-chip-title">
                  {{ activePreviewCandidate ? `[搜索候选预览] ${activePreviewCandidate.label}` : (currentBoard?.name || activeBoardMemTopo.board_model) }}
                </span>
                <span class="tab-soc-summary">
                  {{ activeBoardMemTopo.board_model }} · <strong>{{ activeBoardMemTopo.soc_name }}</strong> ·
                  {{ activeBoardMemTopo.cpu_cores }}× {{ activeBoardMemTopo.uarch }}
                  <template v-if="activeBoardMemTopo.freq_mhz"> @ {{ activeBoardMemTopo.freq_mhz }} MHz</template>
                  · Shared {{ activeBoardMemTopo.llc_level }} {{ activeBoardMemTopo.llc_kb }} KiB · {{ dramCapacityLabel }}
                </span>
              </div>
              <div class="tab-badges">
                <span
                  v-if="activeBoardMemTopo.stats?.probed_count"
                  class="topo-prov-pill prov-probed"
                  title="直接从开发板 Linux sysfs / getconf / procfs / device-tree 实测读取的硬件参数项数"
                >
                  ● 实板探测 {{ activeBoardMemTopo.stats.probed_count }} 项
                </span>
                <span
                  v-if="activeBoardMemTopo.stats?.datasheet_count"
                  class="topo-prov-pill prov-datasheet"
                  title="根据搜索/探测到的芯片型号 (MIDR / SoC Compatible / OUI / VID:PID) 查微架构手册自动补全的项数"
                >
                  ◐ 型号规格补全 {{ activeBoardMemTopo.stats.datasheet_count }} 项
                </span>
                <span
                  v-if="activeBoardMemTopo.stats?.override_count"
                  class="topo-prov-pill prov-override"
                  title="由用户手动校订覆盖的参数项数"
                >
                  ✎ 手动校订 {{ activeBoardMemTopo.stats.override_count }} 项
                </span>
              </div>
            </div>

            <!-- 若本机搜索发现尚未纳管的候选开发板，支持直接点击预览其自动补全拓扑或一键纳管 -->
            <div v-if="discoveredTopoCandidates.length > 0" class="topo-candidates-strip">
              <span class="tcs-lbl">搜索发现候选板卡：</span>
              <button
                type="button"
                class="tcs-chip"
                :class="{ active: !previewCandidateKey }"
                @click="previewCandidateKey = ''"
              >
                当前已选板 ({{ currentBoard?.name || '默认' }})
              </button>
              <button
                v-for="cand in discoveredTopoCandidates"
                :key="cand.key"
                type="button"
                class="tcs-chip"
                :class="{ active: previewCandidateKey === cand.key }"
                @click="previewCandidateKey = cand.key"
              >
                {{ cand.label }} · {{ cand.topo.uarch }}
              </button>
              <button
                v-if="activePreviewCandidate"
                type="button"
                class="topo-act-btn primary"
                :disabled="adoptingTopoCandidate"
                @click="handleAdoptPreviewCandidate"
              >
                {{ adoptingTopoCandidate ? '纳管探测中...' : '＋ 纳管该候选板并实测探测' }}
              </button>
            </div>

            <!-- 折叠式硬件规格手动校订抽屉（默认收起，保持主界面清爽） -->
            <div v-if="showTopoOverrideEditor" class="topo-override-drawer">
              <div class="tod-hd">
                <strong>校订 / 补全「{{ currentBoard?.name }}」存储层次规格</strong>
                <span class="tod-sub">适用于 sysfs 未完整暴露缓存拓扑的定制内核、FPGA 软核或新型 RISC-V/ARM 开发板</span>
              </div>
              <div class="tod-grid">
                <label>物理核数 <input v-model.number="topoOverrideDraft.cpu_cores" type="number" min="1" max="32" /></label>
                <label>核心微架构 <input v-model="topoOverrideDraft.uarch" type="text" /></label>
                <label>L1I (KiB) <input v-model.number="topoOverrideDraft.l1i_kb" type="number" min="0" /></label>
                <label>L1D (KiB) <input v-model.number="topoOverrideDraft.l1d_kb" type="number" min="0" /></label>
                <label>核私有 L2 (KiB, 无填0) <input v-model.number="topoOverrideDraft.private_l2_kb" type="number" min="0" /></label>
                <label>
                  共享末级层级
                  <select v-model="topoOverrideDraft.llc_level">
                    <option value="L2">Shared L2</option>
                    <option value="L3">Shared L3</option>
                    <option value="SRAM">片上 SRAM</option>
                  </select>
                </label>
                <label>共享 LLC (KiB) <input v-model.number="topoOverrideDraft.llc_kb" type="number" min="16" /></label>
                <label>LLC 相联路数 <input v-model.number="topoOverrideDraft.llc_ways" type="number" min="1" /></label>
                <label>缓存行 (Bytes) <input v-model.number="topoOverrideDraft.line_size_b" type="number" min="16" /></label>
                <label>页大小 (Bytes) <input v-model.number="topoOverrideDraft.page_size_b" type="number" min="0" step="4096" /></label>
                <label>主存容量 (MiB) <input v-model.number="topoOverrideDraft.dram_total_mb" type="number" min="0" /></label>
                <label>主存颗粒类型 <input v-model="topoOverrideDraft.dram_type" type="text" /></label>
              </div>
              <div class="tod-actions">
                <button
                  type="button"
                  class="topo-act-btn primary"
                  :disabled="savingTopoOverride"
                  @click="handleSaveTopoOverrides(false)"
                >
                  保存校订参数
                </button>
                <button
                  type="button"
                  class="topo-act-btn muted"
                  :disabled="savingTopoOverride"
                  @click="handleSaveTopoOverrides(true)"
                >
                  恢复自动探测与手册补全
                </button>
                <button type="button" class="sl-link-btn muted" @click="showTopoOverrideEditor = false">收起</button>
              </div>
            </div>

            <div class="sl-topo-toolbar">
              <div class="stt-left">
                <span class="stt-lbl">访存路径演示</span>
                <button
                  v-for="pat in hwArchPatterns"
                  :key="pat.key"
                  type="button"
                  class="stt-pill"
                  :class="{ active: hwArchPattern === pat.key }"
                  @click="hwArchPattern = pat.key; selectedTopoNode = 'all'"
                >
                  {{ pat.label }}
                </button>
              </div>
            </div>

            <div class="hw-pattern-note">
              <strong>路径说明：</strong>{{ currentHwPatternMeta.summary }}
            </div>

            <div v-if="topoLayer !== 'master_slave'" class="sl-topo-layer-block">
              <div class="sl-topo-grid">
                <div class="sl-topo-svg-col">
                  <svg viewBox="0 0 460 318" class="soc-svg interactive-topo-svg">
                    <rect
                      x="4"
                      y="4"
                      width="452"
                      height="310"
                      rx="3"
                      fill="var(--rvs-bg-panel, #fbfcfd)"
                      stroke="var(--rvs-border, #dce4ec)"
                      stroke-width="1"
                      @click.self="selectedTopoNode = 'all'"
                    />
                    <text x="16" y="21" fill="var(--rvs-text-muted, #64748b)" font-size="9.5" font-weight="600" font-family="Consolas, 'Microsoft YaHei', monospace">
                      {{ activeBoardMemTopo.soc_name }} · {{ activeBoardMemTopo.cpu_cores }}核私有缓存与共享存储拓扑（点击硬件层聚焦）
                    </text>

                    <!-- 顶排：按探测板卡实际核数与微架构自适应生成的物理核心框 -->
                    <template v-for="cb in topoCoreBoxes" :key="cb.key">
                      <g :transform="`translate(${cb.x}, 32)`" class="topo-node">
                        <rect
                          :width="cb.w"
                          height="60"
                          rx="3"
                          :fill="cb.hasPrivL2 ? '#eef6f4' : '#f4f8f7'"
                          stroke="var(--rvs-accent, #1e6f5c)"
                          stroke-width="1.35"
                        />
                        <text :x="cb.w / 2" y="17" text-anchor="middle" fill="var(--rvs-accent, #1e6f5c)" :font-size="topoCoreBoxes.length > 4 ? 9.1 : 10.0" font-weight="700" font-family="Consolas, 'Microsoft YaHei', monospace">
                          {{ cb.title }}
                        </text>
                        <text :x="cb.w / 2" y="33" text-anchor="middle" fill="#1e293b" :font-size="topoCoreBoxes.length > 4 ? 8.1 : 8.8" font-weight="600">
                          {{ cb.l1Line }}
                        </text>
                        <text :x="cb.w / 2" y="48" text-anchor="middle" :fill="cb.hasPrivL2 ? '#1e6f5c' : '#64748b'" :font-size="topoCoreBoxes.length > 4 ? 7.8 : 8.3" font-family="Consolas, 'Microsoft YaHei', monospace">
                          {{ cb.subLine }}
                        </text>
                      </g>

                      <!-- 核心到共享二级 TLB 的地址转换通路 -->
                      <path
                        :d="`M ${cb.cx} 92 L ${cb.cx} 111 L ${cb.tlbEntryX} 111 L ${cb.tlbEntryX} 142`"
                        :stroke="isStaticHwLayerActive('tlb') ? '#2f5568' : '#cbd5e1'"
                        stroke-dasharray="3 2"
                        :stroke-width="isStaticHwLayerActive('tlb') ? 1.55 : 1.0"
                        :opacity="isStaticHwLayerActive('tlb') ? 0.9 : 0.35"
                        fill="none"
                      />
                      <!-- 核心到共享末级缓存 (Shared L2 / L3 / SRAM) 的缓存行通路 -->
                      <path
                        :d="`M ${cb.cx} 92 L ${cb.cx} 125 L ${cb.llcEntryX} 125 L ${cb.llcEntryX} 142`"
                        :stroke="isStaticHwLayerActive('llc') ? 'var(--rvs-accent, #1e6f5c)' : '#cbd5e1'"
                        :stroke-width="isStaticHwLayerActive('llc') ? 1.85 : 1.0"
                        :opacity="isStaticHwLayerActive('llc') ? 0.95 : 0.35"
                        fill="none"
                      />
                    </template>

                    <!-- 1. MMU / 共享二级 TLB（或无 MMU 板卡的 MPU / Flash 预取） -->
                    <g
                      transform="translate(16, 142)"
                      class="topo-node"
                      :opacity="isStaticHwLayerActive('tlb') ? 1 : 0.4"
                      @click="selectTopoNode(selectedTopoNode === 'tlb' ? 'all' : 'tlb')"
                    >
                      <rect
                        width="136"
                        height="44"
                        rx="3"
                        :fill="isStaticHwLayerActive('tlb') ? '#eaf2f8' : '#f8fafc'"
                        :stroke="isStaticHwLayerActive('tlb') ? '#2f5568' : '#cbd5e1'"
                        :stroke-width="isStaticHwLayerActive('tlb') ? 1.8 : 1.1"
                      />
                      <text x="68" y="18" text-anchor="middle" fill="#1e293b" font-size="9.9" font-weight="700">
                        {{ activeBoardMemTopo.has_mmu ? 'MMU / 共享二级 TLB' : 'MPU / Flash 预取缓存' }}
                      </text>
                      <text x="68" y="34" text-anchor="middle" fill="#475569" font-size="8.5" font-family="Consolas, 'Microsoft YaHei', monospace">
                        {{
                          activeBoardMemTopo.has_mmu
                            ? `${Math.round((activeBoardMemTopo.page_size_b || 4096) / 1024)}KiB 页映射 · 硬件 PTW`
                            : '物理直映 · 无虚拟页表'
                        }}
                      </text>
                    </g>

                    <!-- 2. Shared L2 / L3 / SRAM 共享末级缓存 -->
                    <g
                      transform="translate(162, 142)"
                      class="topo-node"
                      :opacity="isStaticHwLayerActive('llc') ? 1 : 0.4"
                      @click="selectTopoNode(selectedTopoNode === 'llc' ? 'all' : 'llc')"
                    >
                      <rect
                        width="282"
                        height="44"
                        rx="3"
                        :fill="isStaticHwLayerActive('llc') ? '#e8f4f0' : '#f8fafc'"
                        :stroke="isStaticHwLayerActive('llc') ? 'var(--rvs-accent, #1e6f5c)' : '#cbd5e1'"
                        :stroke-width="isStaticHwLayerActive('llc') ? 1.9 : 1.1"
                      />
                      <text x="141" y="18" text-anchor="middle" fill="#0f172a" font-size="10.2" font-weight="700">
                        {{
                          activeBoardMemTopo.llc_level === 'SRAM'
                            ? `片上共享 SRAM (${activeBoardMemTopo.llc_kb} KiB)`
                            : `Shared ${activeBoardMemTopo.llc_level} 共享末级缓存 (${activeBoardMemTopo.llc_kb} KiB)`
                        }}
                      </text>
                      <text x="141" y="34" text-anchor="middle" fill="#1e6f5c" font-size="8.7" font-weight="600" font-family="Consolas, 'Microsoft YaHei', monospace">
                        {{ activeBoardMemTopo.llc_shared_scope }} · {{ activeBoardMemTopo.line_size_b }}B 缓存行 · {{ activeBoardMemTopo.llc_ways }} 路组相联
                      </text>
                    </g>

                    <line
                      x1="84"
                      y1="186"
                      x2="84"
                      y2="204"
                      :stroke="isStaticHwLayerActive('tlb') && isStaticHwLayerActive('bus') ? '#2f5568' : '#cbd5e1'"
                      :stroke-width="isStaticHwLayerActive('bus') ? 1.8 : 1.0"
                    />
                    <line
                      x1="286"
                      y1="186"
                      x2="286"
                      y2="204"
                      :stroke="isStaticHwLayerActive('bus') ? 'var(--rvs-accent, #1e6f5c)' : '#cbd5e1'"
                      :stroke-width="isStaticHwLayerActive('bus') ? 2.0 : 1.0"
                    />

                    <!-- 3. 片上一致性互连总线 & 控制器队列 -->
                    <g
                      transform="translate(16, 204)"
                      class="topo-node"
                      :opacity="isStaticHwLayerActive('bus') ? 1 : 0.4"
                      @click="selectTopoNode(selectedTopoNode === 'bus' ? 'all' : 'bus')"
                    >
                      <rect
                        width="428"
                        height="42"
                        rx="3"
                        :fill="isStaticHwLayerActive('bus') ? '#eef3f7' : '#f8fafc'"
                        :stroke="isStaticHwLayerActive('bus') ? '#2f5568' : '#cbd5e1'"
                        :stroke-width="isStaticHwLayerActive('bus') ? 1.8 : 1.1"
                      />
                      <text x="214" y="17" text-anchor="middle" fill="#0f172a" font-size="10.0" font-weight="700">
                        {{ activeBoardMemTopo.interconnect_name }}
                      </text>
                      <text x="214" y="33" text-anchor="middle" fill="#475569" font-size="8.6" font-family="Consolas, 'Microsoft YaHei', monospace">
                        {{ activeBoardMemTopo.coherency_protocol }}
                      </text>
                    </g>

                    <line
                      x1="230"
                      y1="246"
                      x2="230"
                      y2="264"
                      :stroke="isStaticHwLayerActive('dram') ? '#8c5332' : '#cbd5e1'"
                      :stroke-width="isStaticHwLayerActive('dram') ? 2.1 : 1.0"
                    />

                    <!-- 4. 片外 DRAM 多存储体与行缓冲 -->
                    <g
                      transform="translate(16, 264)"
                      class="topo-node"
                      :opacity="isStaticHwLayerActive('dram') ? 1 : 0.4"
                      @click="selectTopoNode(selectedTopoNode === 'dram' ? 'all' : 'dram')"
                    >
                      <rect
                        width="428"
                        height="42"
                        rx="3"
                        :fill="isStaticHwLayerActive('dram') ? '#fbf3ee' : '#f8fafc'"
                        :stroke="isStaticHwLayerActive('dram') ? '#9c5a3c' : '#cbd5e1'"
                        :stroke-width="isStaticHwLayerActive('dram') ? 1.8 : 1.1"
                      />
                      <text x="214" y="17" text-anchor="middle" fill="#0f172a" font-size="10.0" font-weight="700">
                        {{ activeBoardMemTopo.has_mmu ? `片外 DRAM (${dramCapacityLabel})` : `主存储阵列 (${dramCapacityLabel})` }}
                      </text>
                      <text x="214" y="33" text-anchor="middle" fill="#7c4329" font-size="8.6" font-family="Consolas, 'Microsoft YaHei', monospace">
                        {{ activeBoardMemTopo.dram_geometry }}
                      </text>
                    </g>
                  </svg>
                </div>

                <!-- 右侧：由探测与芯片规格库补全的硬件层次表（标注数据来源，不混入实测结果） -->
                <div class="sl-topo-side">
                  <div class="sts-subhd">
                    <strong>板卡存储层次硬件规格与跨核交汇机理（自动补全）</strong>
                    <button
                      v-if="selectedTopoNode !== 'all' || hwArchPattern !== 'all_arch'"
                      type="button"
                      class="sl-link-btn muted"
                      @click="selectedTopoNode = 'all'; hwArchPattern = 'all_arch'"
                    >
                      显示全部层级
                    </button>
                  </div>

                  <table class="sl-topo-matrix">
                    <thead>
                      <tr>
                        <th style="width: 158px">存储层次与数据来源</th>
                        <th>微架构规格与共享范围</th>
                        <th>触发跨核争用的访存特征</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr
                        v-for="ly in staticHwLayerSpecs"
                        :key="ly.rowKey"
                        class="sl-topo-row"
                        :class="{ active: ly.layerKey ? isStaticHwLayerActive(ly.layerKey) : hwArchPattern === 'l1_private' }"
                        @click="
                          ly.layerKey
                            ? selectTopoNode(selectedTopoNode === ly.layerKey ? 'all' : ly.layerKey)
                            : (hwArchPattern = hwArchPattern === 'l1_private' ? 'all_arch' : 'l1_private')
                        "
                      >
                        <td>
                          <strong class="stm-title">{{ ly.name }}</strong>
                          <span class="topo-prov-tag" :class="ly.prov.cls">{{ ly.prov.label }}</span>
                        </td>
                        <td>
                          <div style="font-size: 11.5px; color: #1e293b; font-weight: 600">{{ ly.spec }}</div>
                          <div style="font-size: 10.8px; color: #64748b">{{ ly.shareScope }}</div>
                        </td>
                        <td style="font-size: 11.3px; color: #334155; line-height: 1.45">
                          {{ ly.trigger }}
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            <div v-else class="sl-topo-layer-block">
              <PmuResourceDiagram
                static-arch-only
                :topology="staticBoardMasterSlaveTopology"
                :title="`${activeBoardMemTopo.board_model} (${activeBoardMemTopo.soc_name}) · 主从互连总线架构框图`"
              />
            </div>
          </div>
        </div>

        <!-- ===== 舞台视图 4：参数影响分析（一级切换：参数响应规律 vs 历史实测图表库） ===== -->
        <div v-else-if="stageView === 'charts'" class="sl-padded-stage">
          <div class="charts-stage-tierbar">
            <div class="cst-tabs" role="tablist" aria-label="参数分析与历史图表切换">
              <button
                type="button"
                class="cst-tab"
                :class="{ active: chartsStageLayer === 'param_explorer' }"
                @click="chartsStageLayer = 'param_explorer'"
              >
                参数响应规律
              </button>
              <button
                type="button"
                class="cst-tab"
                :class="{ active: chartsStageLayer === 'ledger_gallery' }"
                @click="chartsStageLayer = 'ledger_gallery'"
              >
                多维图示与选数据
                <span v-if="studioGalleryRows.length > 0" class="cst-badge">{{ studioGalleryRows.length }}</span>
              </button>
            </div>
            <span
              class="rvs-info-dot"
              data-hover-tip="支持折线图、饼图、小提琴图、热力图、热点图等 19 类图示，并可自由勾选或手动录入对比数据。"
            >
              分层说明
            </span>
          </div>

          <ParamImpactExplorer
            v-if="chartsStageLayer === 'param_explorer'"
            :llc-kb="boardLlcKb"
            :bg-cores="Math.max(1, boardCores - 1)"
            :active-interferers="interferers"
            :measured-rows="studioGalleryRows"
            @apply-recommended="handleApplyRecommendedFromChart"
            @send-param-sweep="handleSendParamSweepToBatch"
          />
          <MultiChartGallery
            v-else
            :rows="studioGalleryRows"
            :all-candidate-rows="allStudioChartCandidates"
            initial-chart="scaling_line"
            compact
            title="历史实测图示库（支持自定义挑选与手动添加对比数据）"
          />
        </div>

        <!-- ===== 舞台视图 5：板端命令行 ===== -->
        <div v-else class="sl-padded-stage">
          <LinuxCliConsole
            :board="currentBoard"
            :board-id="selectedBoardId"
            :rounds="rounds"
            :collect-pmu="collectPmu"
            :victim="victim"
            :interferers="interferers"
            @run-triggered="reloadCatalogForBoard"
          />
        </div>
      </section>
    </div>

    <!-- ==================== 其余子模块：全幅连续工作区容器 ==================== -->
    <div v-else class="sl-subpage-wrap">
      <BatchRunnerPanel
        v-if="studioTab === 'batch'"
        v-model:queued-configs="batchQueue"
        :board-id="selectedBoardId"
        :board-name="currentBoard?.name || '嵌入式开发板'"
        :llc-kb="boardLlcKb"
        :total-cores="boardCores"
        :saved-schemes="savedSchemesList"
        @apply-config="handleApplyTunedConfig"
        @open-workbook="studioTab = 'workbook'"
        @save-queue-scheme="handleSaveBatchQueueScheme"
        @open-scheme-library="showSchemeDrawer = !showSchemeDrawer"
        @edit-program="jumpToEditProgramInLibrary"
      />

      <AutoTunePanel
        v-else-if="studioTab === 'autotune'"
        :board-id="selectedBoardId"
        :board-name="currentBoard?.name || '嵌入式开发板'"
        :llc-kb="boardLlcKb"
        :total-cores="boardCores"
        :initial-mode="selectedAutoTuneMode"
        :initial-edit-prog-key="pendingEditProgKey"
        :return-tab-label="editReturnTabLabel"
        @clear-edit-prog="pendingEditProgKey = ''"
        @return-from-edit="handleReturnFromProgramEdit"
        @apply-config="handleApplyTunedConfig"
        @send-suite-to-batch="handleSendSuiteToBatch"
        @save-suite-scheme="handleSaveAutoTuneSuiteScheme"
        @apply-victim-program="handleApplyVictimFromLibrary"
      />

      <MultiBoardScenarioPanel
        v-else-if="studioTab === 'multiboard'"
        :boards="boards"
        :default-board-id="selectedBoardId"
        :programs="cLibraryPrograms"
      />

      <PaperAnalyticsPanel
        v-else-if="studioTab === 'analytics'"
        :board-id="selectedBoardId"
        :board-name="currentBoard?.name || '嵌入式开发板'"
        @launch-framework-autotune="handleLaunchFrameworkAutoTune"
      />

      <DataWorkbookPanel
        v-else-if="studioTab === 'workbook'"
        :board-id="selectedBoardId"
        :board-name="currentBoard?.name || '嵌入式开发板'"
        @apply-config="handleApplyTunedConfig"
        @enqueue-batch="handleEnqueueFromWorkbook"
      />

      <LinuxCliConsole
        v-else
        :board="currentBoard"
        :board-id="selectedBoardId"
        :rounds="rounds"
        :collect-pmu="collectPmu"
        :victim="victim"
        :interferers="interferers"
        @run-triggered="reloadCatalogForBoard"
      />
    </div>
  </div>
</template>

<style scoped>
.card { background: var(--rvs-bg-panel); border-radius: var(--rvs-radius, 5px); padding: 16px 18px; box-shadow: var(--rvs-card-shadow, none); border: 1px solid var(--rvs-border); margin-bottom: 16px; }
.studio-hero { background: var(--rvs-bg-panel); border-top: 2px solid var(--rvs-accent); padding: 15px 18px; }
.inst-eyebrow { font-family: 'Consolas', monospace; font-size: 10px; font-weight: 700; letter-spacing: 0.5px; color: var(--rvs-text-muted); margin-bottom: 2px; }
.hero-top { display: flex; justify-content: space-between; align-items: center; gap: 14px; flex-wrap: wrap; }
.hero-top h2 { font-size: 18px; color: var(--rvs-text-main); margin: 0; font-weight: 700; }
.hero-actions { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }

.rvs-tab-strip { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 12px; background: var(--rvs-bg-sub); border: 1px solid var(--rvs-border); padding: 4px 5px 0 5px; border-radius: 5px; }
.rvs-tab-btn { background: transparent; border: 1px solid transparent; border-bottom: none; padding: 7px 14px; font-size: 13px; font-weight: 600; color: var(--rvs-text-muted); cursor: pointer; border-radius: 4px 4px 0 0; display: inline-flex; align-items: center; gap: 5px; }
.rvs-tab-btn:hover { background: var(--rvs-accent-soft); color: var(--rvs-accent); }
.rvs-tab-btn.active { background: var(--rvs-bg-panel); border-color: var(--rvs-border); border-top: 2px solid var(--rvs-accent); color: var(--rvs-accent); font-weight: 700; margin-bottom: -1px; padding-bottom: 8px; }

.quick-utility-bar { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; padding: 11px 16px; background: #f4f7fa; }
.qu-presets { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }

.verdict-tag.noisy { background: #f5f1e8; color: #6e522c; border: 1px solid #d5c6a9; }
.btn-cli-toggle { background: #f2f5f9; color: #2b3440; border: 1px solid #bcc6d4; padding: 5px 10px; border-radius: 2px; font-size: 11.5px; font-weight: 700; cursor: pointer; font-family: 'Consolas', 'Microsoft YaHei', monospace; }
.btn-cli-toggle.active { background: #364152; color: #f8fafc; border-color: #364152; }
.inline-cli-card { padding: 10px 12px; background: #262c35; border-color: #3a4350; }
.drawer-mode-switch { display: inline-flex; border: 1px solid #4b5563; border-radius: 2px; overflow: hidden; }
.dm-btn { font-family: 'Consolas', 'Microsoft YaHei', sans-serif; font-size: 11px; font-weight: 700; padding: 4px 9px; background: #262c35; color: #cbd5e1; border: 0; cursor: pointer; }
.dm-btn.active { background: #4a6585; color: #ffffff; }
.asm-live-btn { border-color: #7c93b0 !important; color: #dbe5f0 !important; }
.q-badge { font-style: normal; font-size: 10px; background: var(--rvs-accent); color: #ffffff; padding: 0 5px; border-radius: 2px; font-family: 'Consolas', monospace; }
.btn-queue { background: #f2f5f9; color: var(--rvs-accent); border: 1px solid #b8c7db; padding: 5px 10px; border-radius: 2px; font-size: 11.5px; font-weight: 700; cursor: pointer; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.btn-queue:hover { background: #e6edf5; border-color: var(--rvs-accent); }
.pmu-chk { display: inline-flex; align-items: center; gap: 5px; font-size: 11.5px; color: #2b3440; font-weight: 600; cursor: pointer; background: #f4f6f9; border: 1px solid #c8d1dd; padding: 4px 8px; border-radius: 2px; }
.paper-sub-strip { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; padding: 8px 13px; font-size: 11.5px; color: #2b3440; background: #f4f6f9; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.pss-tag { background: #e2e7ee; color: #2b3440; font-weight: 700; padding: 2px 7px; border-radius: 2px; font-size: 10px; font-family: 'Consolas', monospace; letter-spacing: 0.4px; }
.pss-tag.pmu { background: #e4ebf4; color: var(--rvs-accent); }
.steady-chip { font-size: 10.5px; font-weight: 700; padding: 2px 7px; border-radius: 2px; background: #f3e9e8; color: #7f2d2a; border: 1px solid #dfc5c2; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.steady-chip.pass { background: #ebf3f1; color: #2d5e56; border-color: #bfd6d1; }

.cs-hw-summary { display: flex; gap: 16px; flex-wrap: wrap; font-size: 11.5px; color: #374151; }
.cs-hw-summary code { background: #f2f5f9; border: 1px solid #cbd5e1; color: #1f2937; padding: 1px 6px; border-radius: 2px; font-weight: 600; font-family: 'Consolas', monospace; }
.ok-toast-box { margin-top: 9px; background: #eef3f2; color: #2d5450; border: 1px solid #bed2ce; padding: 6px 11px; border-radius: 2px; font-size: 12px; display: flex; justify-content: space-between; align-items: center; }
.ok-toast-box button { background: none; border: none; color: #2d5450; cursor: pointer; font-size: 13px; }

.btn-demo { background: #f4f6f9; color: #2b3440; border: 1px solid #bcc6d4; padding: 5px 10px; border-radius: 2px; font-size: 11.5px; font-weight: 600; cursor: pointer; }
.btn-demo:hover { background: #e8edf3; }
.btn-code { background: #fbfcfd; color: #2b3440; border: 1px solid #bcc6d4; padding: 5px 10px; border-radius: 2px; font-size: 11.5px; font-weight: 600; cursor: pointer; }
.btn-code:hover { background: #f1f4f8; }
.btn-launch { background: var(--rvs-accent); color: #ffffff; border: 1px solid var(--rvs-accent); padding: 5px 13px; border-radius: 4px; font-size: 11.5px; font-weight: 700; cursor: pointer; }
.btn-launch:hover:not(:disabled) { background: var(--rvs-accent-hover); border-color: var(--rvs-accent-hover); }
.btn-launch:disabled { background: #9aa5b4; border-color: #9aa5b4; cursor: not-allowed; }

.config-strip { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-top: 9px; padding-top: 9px; border-top: 1px solid #dde3ec; }
.cs-field { display: flex; align-items: center; gap: 6px; font-size: 12px; color: #374151; font-weight: 600; }
.cs-field.grow { flex: 1; min-width: 210px; }
.cs-field.grow input { flex: 1; }
.cs-field select, .cs-field input { padding: 4px 8px; border: 1px solid #c5cedb; border-radius: 2px; font-size: 12px; background: #ffffff; color: #1f2937; }

.err-box { margin-top: 9px; background: #f6eceb; color: #7f2d2a; border: 1px solid #ddbdbc; padding: 7px 11px; border-radius: 2px; font-size: 12px; display: flex; justify-content: space-between; align-items: center; }
.load-warn-box { margin-top: 9px; background: #f5f2eb; color: #5c4b2e; border: 1px solid #d8ceb8; padding: 7px 11px; border-radius: 2px; font-size: 11.5px; line-height: 1.5; }
.load-warn-box a { color: var(--rvs-accent); font-weight: 700; }
.err-box button { background: none; border: none; color: #7f2d2a; cursor: pointer; font-size: 13px; }

.presets-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 8px 13px; background: #f4f6f9; }
.p-title { font-size: 11.5px; color: #374151; font-weight: 700; }
.p-title code { background: #fbfcfd; border: 1px solid #c8d1dd; color: #1f2937; padding: 1px 5px; border-radius: 2px; font-family: 'Consolas', monospace; }
.p-list { display: flex; gap: 5px; flex-wrap: wrap; }
.preset-btn { background: #fbfcfd; border: 1px solid #c5cedb; padding: 3px 9px; border-radius: 2px; font-size: 11px; cursor: pointer; color: #2b3440; font-weight: 500; transition: all 0.12s; }
.preset-btn:hover { background: var(--rvs-accent); color: #ffffff; border-color: var(--rvs-accent); }

/* 可展开的干扰代码机理图解库 */
.atlas-card { padding: 9px 13px; background: #fbfcfd; }
.atlas-bar { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
.atlas-left { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.atlas-title { font-size: 11.5px; color: #1f2937; font-weight: 700; }
.atlas-pills { display: flex; gap: 4px; flex-wrap: wrap; }
.atlas-pill { background: #f4f6f9; border: 1px solid #c8d1dd; color: #374151; font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: 2px; cursor: pointer; transition: all 0.12s; }
.atlas-pill:hover { border-color: var(--rvs-accent); color: var(--rvs-accent); }
.atlas-right-btns { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.btn-atlas-toggle { background: #f2f5f9; border: 1px solid #b8c2cf; color: #2b3440; font-size: 11px; font-weight: 700; padding: 3px 9px; border-radius: 2px; cursor: pointer; white-space: nowrap; }
.btn-atlas-toggle:hover { background: #e5ebf2; }
.btn-atlas-toggle.impact { background: #eaeff6; border-color: #b8c7db; color: var(--rvs-accent); }
.btn-atlas-toggle.impact.active { background: var(--rvs-accent); border-color: var(--rvs-accent); color: #ffffff; }
.atlas-body { margin-top: 9px; padding-top: 9px; border-top: 1px solid #dde3ec; }
.atlas-apply-strip { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 11.5px; color: #374151; background: #f4f6f9; border: 1px solid #d5dde7; padding: 6px 10px; border-radius: 2px; }
.atlas-spec-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.atlas-rec-inline { font-family: 'Consolas', 'Microsoft YaHei', sans-serif; font-size: 10.5px; font-weight: 700; color: var(--rvs-accent); background: #eaeff6; border: 1px solid #b9c8dc; padding: 1px 7px; border-radius: 2px; font-variant-numeric: tabular-nums; }
.atlas-range-inline { font-family: 'Consolas', 'Microsoft YaHei', sans-serif; font-size: 10.5px; color: #2b3440; background: #e8ecf2; border: 1px solid #cbd5e1; padding: 1px 7px; border-radius: 2px; font-variant-numeric: tabular-nums; }
.rounds-num-inp { width: 62px; font-family: 'Consolas', monospace; font-weight: 700; font-variant-numeric: tabular-nums; }
.atlas-apply-btns { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.btn-apply-core { background: var(--rvs-accent); color: #ffffff; border: none; border-radius: 2px; padding: 3px 9px; font-size: 11px; font-weight: 700; cursor: pointer; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.btn-apply-core:hover { background: var(--rvs-accent-hover); }

.composer-grid { display: grid; grid-template-columns: 430px 1fr; gap: 12px; align-items: start; }
.sec-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 9px; gap: 8px; flex-wrap: wrap; }
.sec-head h3 { font-size: 13.5px; color: #1f2937; font-weight: 700; }
.hw-tag { font-size: 10.5px; background: #f2f5f9; border: 1px solid #c8d1dd; color: #2b3440; padding: 2px 7px; border-radius: 2px; font-weight: 600; font-family: 'Consolas', monospace; }

.soc-svg { width: 100%; height: auto; display: block; border-radius: 2px; }
.interactive-topo-svg .topo-node { cursor: pointer; transition: opacity 0.14s ease; }
.interactive-topo-svg .topo-node:hover rect { stroke-width: 2.3; }
.btn-topo-reset {
  background: #eaeff6;
  border: 1px solid #b8c8dd;
  color: var(--rvs-accent);
  font-size: 11px;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 2px;
  cursor: pointer;
}
.btn-topo-reset:hover { background: var(--rvs-accent); color: #ffffff; }
.topo-guide-strip {
  background: #eef2f7;
  border: 1px solid #d4dde8;
  border-radius: 2px;
  padding: 5px 9px;
  margin-bottom: 7px;
  font-size: 11.5px;
  color: #334155;
}
.topo-action-box {
  margin-top: 8px;
  background: #eef3f9;
  border: 1px solid #b8c9e0;
  border-left: 3px solid var(--rvs-accent);
  border-radius: 2px;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.topo-action-box .tab-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  font-size: 11.8px;
  color: #1f2937;
}
.topo-action-box .tab-sub {
  font-size: 11.3px;
  color: #475569;
}
.topo-action-box .tab-btns {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.topo-action-box .btn-xs.primary {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}
.topo-res-bars {
  margin-top: 10px;
  padding-top: 9px;
  border-top: 1px solid #d5dde8;
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.trb-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 11.5px;
  color: #334155;
}
.trb-header span {
  font-size: 10.5px;
  color: #64748b;
}
.trb-item {
  background: #f5f7fa;
  border: 1px solid #d4dde8;
  border-radius: 2px;
  padding: 6px 8px;
  cursor: pointer;
  transition: background 0.12s ease, border-color 0.12s ease;
}
.trb-item:hover,
.trb-item.active {
  background: #eaf0f8;
  border-color: var(--rvs-accent);
}
.trb-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
  margin-bottom: 4px;
  font-size: 11.3px;
}
.trb-name {
  font-weight: 700;
  color: #1f2937;
}
.trb-first-tag {
  font-style: normal;
  font-size: 10px;
  background: #f5eceb;
  color: #7f3b36;
  border: 1px solid #dfc2bf;
  padding: 0 5px;
  border-radius: 2px;
  margin-left: 5px;
}
.trb-meta {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 11px;
}
.trb-meta small {
  color: #64748b;
  font-size: 10.2px;
}
.trb-meta strong.low { color: #2e6258; }
.trb-meta strong.mid { color: #7c5829; }
.trb-meta strong.high { color: #7f3b36; }
.trb-track {
  height: 7px;
  background: #e2e8f0;
  border-radius: 2px;
  overflow: hidden;
}
.trb-fill {
  height: 100%;
  border-radius: 2px;
  transition: width 0.2s ease;
}
.trb-fill.low { background: #3d6b66; }
.trb-fill.mid { background: #876240; }
.trb-fill.high { background: #7f3b36; }
.core0-box.topo-focused,
.ic-card.topo-focused {
  box-shadow: 0 0 0 2px rgba(43, 76, 126, 0.28);
  border-color: var(--rvs-accent);
}
.formula-tip { margin-top: 9px; background: #f4f6f9; border: 1px solid #d2dae5; border-left: 3px solid #4a6585; border-radius: 2px; padding: 7px 10px; font-size: 11px; color: #374151; display: flex; flex-direction: column; gap: 2px; }
.math-line { font-family: 'Consolas', monospace; font-weight: 700; color: #1f2937; }
.formula-tip small { color: #64748b; }

/* 逐核编排器：增大字号与留白，减少挤压感 */
.core0-box { background: #f5f8f9; border: 1px solid #c7d3dd; border-left: 3px solid #386b5e; border-radius: 3px; padding: 12px 14px; margin-bottom: 12px; }
.c-head { margin-bottom: 9px; display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
.c0-lib-import-sel {
  margin-left: auto;
  padding: 3px 8px;
  border: 1px solid #b5cbc5;
  border-radius: 2px;
  background: #ffffff;
  color: #264d43;
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
}
.c0-lib-import-sel:hover { border-color: #386b5e; }
.btn-vis-all { background: #f4f7f9; border: 1px solid #b8c4d0; color: #2b3440; font-size: 12px; font-weight: 600; padding: 4px 10px; border-radius: 2px; cursor: pointer; }
.btn-vis-all:hover { background: #e7eef3; }
.btn-vis-toggle { background: #f4f7f9; border: 1px solid #b8c4d0; color: #2b3440; font-size: 11.5px; font-weight: 600; padding: 3px 9px; border-radius: 2px; cursor: pointer; white-space: nowrap; }
.btn-vis-toggle.open { background: var(--rvs-accent); border-color: var(--rvs-accent); color: #ffffff; }
.btn-vis-toggle.victim { background: #ecf4f1; border-color: #b7cec8; color: #295248; }
.btn-vis-toggle.victim.open { background: #386b5e; border-color: #386b5e; color: #ffffff; }
.core-pill { display: inline-block; font-size: 12px; font-weight: 700; padding: 3px 10px; border-radius: 2px; background: var(--rvs-accent); color: #ffffff; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.core-pill.victim { background: #386b5e; color: #ffffff; }
.core-pill.off { background: #e2e7ee; color: #64748b; }

.c0-grid { display: grid; grid-template-columns: 1.35fr 1fr 0.8fr; gap: 12px; align-items: start; }
.fg { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
.fg label { font-size: 12px; color: #334155; font-weight: 600; display: flex; justify-content: space-between; align-items: center; gap: 4px; flex-wrap: wrap; }
.fg select, .fg input { padding: 6px 9px; border: 1px solid #c5cedb; border-radius: 2px; font-size: 12.8px; background: #ffffff; color: #1f2937; font-variant-numeric: tabular-nums; }
.fg select:disabled, .fg input:disabled, .param-disabled-inp { background: #eef1f5; color: #64748b; cursor: not-allowed; }
.param-chip-pair { display: inline-flex; align-items: center; gap: 3px; flex-wrap: wrap; }
.param-rec-chip { font-family: 'Consolas', 'Microsoft YaHei', sans-serif; font-size: 10.5px; font-weight: 600; color: var(--rvs-accent); background: #eaeff6; border: 1px solid #c7d5e8; padding: 0 6px; border-radius: 2px; white-space: nowrap; font-variant-numeric: tabular-nums; }
.param-range-chip { font-family: 'Consolas', 'Microsoft YaHei', sans-serif; font-size: 10.5px; font-weight: 600; color: #475569; background: #ebeef3; border: 1px solid #cfd6e0; padding: 0 6px; border-radius: 2px; white-space: nowrap; font-variant-numeric: tabular-nums; }
.btn-rec-reset { background: #eaeff6; border: 1px solid #bccbe0; color: var(--rvs-accent); font-size: 11.5px; font-weight: 600; padding: 3px 9px; border-radius: 2px; cursor: pointer; white-space: nowrap; }
.btn-rec-reset:hover { background: var(--rvs-accent); border-color: var(--rvs-accent); color: #ffffff; }
.param-sub-row { display: flex; align-items: center; justify-content: space-between; gap: 5px; flex-wrap: wrap; margin-top: 3px; }
.param-rec-hint { font-size: 10.5px; color: #64748b; line-height: 1.4; font-variant-numeric: tabular-nums; }

.bg-cores-list { display: flex; flex-direction: column; gap: 10px; }
.ic-card { border: 1px solid #cfd6e0; border-left: 3px solid var(--rvs-accent); border-radius: 3px; padding: 11px 14px; background: #fbfcfd; }
.ic-card.disabled { background: #f4f6f9; border-left-color: #c5cedb; opacity: 0.82; }
.ic-top { display: flex; justify-content: space-between; align-items: center; gap: 9px; flex-wrap: wrap; }
.ic-switch { display: flex; align-items: center; gap: 7px; cursor: pointer; }
.prim-select { flex: 1; min-width: 210px; padding: 6px 10px; border: 1px solid #c5cedb; border-radius: 2px; font-size: 12.8px; font-weight: 600; background: #ffffff; color: #1f2937; }

.ic-params { display: grid; grid-template-columns: 1.2fr 1.1fr 1fr; gap: 12px; margin-top: 10px; }
.ic-params.ic-params-4col { grid-template-columns: 1.15fr 1.15fr 1.05fr 0.95fr; align-items: start; }
@media (max-width: 1360px) {
  .ic-params.ic-params-4col { grid-template-columns: 1fr 1fr; }
}
.quick-mults { display: inline-flex; gap: 3px; flex-wrap: wrap; }
.quick-mults button { background: #f2f5f9; color: #374151; border: 1px solid #cbd5e1; border-radius: 2px; font-size: 9.5px; padding: 1px 5px; cursor: pointer; font-family: 'Consolas', monospace; }
.quick-mults button.rec { border-color: #b9c8dc; background: #eaeff6; color: var(--rvs-accent); font-weight: 700; }
.quick-mults button:hover, .quick-mults button.active { background: var(--rvs-accent); color: #ffffff; border-color: var(--rvs-accent); }
.ic-range-summary { margin-top: 6px; padding: 4px 8px; background: #f4f6f9; border: 1px solid #dde3ec; border-left: 2px solid #4a6585; border-radius: 2px; font-size: 10px; color: #374151; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; font-variant-numeric: tabular-nums; }
.irs-rec-pill { color: var(--rvs-accent); font-weight: 700; }
.irs-bounds-txt { color: #526071; }

.inline-code-box { margin-top: 8px; display: flex; flex-direction: column; gap: 5px; }
.inline-code-box label { font-size: 11px; color: #374151; }
.inline-code-box textarea { width: 100%; background: #232830; color: #d5dce4; border: none; padding: 8px 10px; font-family: 'Consolas', monospace; font-size: 11.5px; line-height: 1.55; resize: vertical; min-height: 120px; outline: none; }
.shell-inp { width: 100%; padding: 5px 9px; border: 1px solid #b8c2cf; border-radius: 2px; font-family: 'Consolas', monospace; font-size: 11.5px; }

/* 左右对照代码编辑器 */
.sbs-bar { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 11px; color: #374151; }
.sbs-bar code { background: #e8ecf2; color: #1f2937; padding: 1px 5px; border-radius: 2px; font-family: 'Consolas', monospace; }
.sbs-tools { display: flex; align-items: center; gap: 6px; }
.sbs-diff-pill { font-size: 10px; font-weight: 700; padding: 2px 7px; border-radius: 2px; background: #f2f5f9; color: #64748b; border: 1px solid #cbd5e1; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.sbs-diff-pill.changed { background: #f5f1e8; color: #6e522c; border-color: #d5c6a9; }
.sbs-diff-pill.dark { background: #313844; color: #cbd5e1; border-color: #475569; }
.sbs-diff-pill.dark.changed { background: #3f382c; color: #e6d0a8; border-color: #8c734b; }
.sbs-reset-btn { background: #fbfcfd; color: #374151; border: 1px solid #c5cedb; border-radius: 2px; padding: 2px 8px; font-size: 10.5px; font-weight: 600; cursor: pointer; }
.sbs-reset-btn:hover { border-color: var(--rvs-accent); color: var(--rvs-accent); }

.sbs-panes { display: grid; grid-template-columns: 1fr 1fr; border: 1px solid #3c4452; border-radius: 2px; overflow: hidden; background: #232830; }
.sbs-pane { display: flex; flex-direction: column; min-width: 0; }
.sbs-pane.ref { border-right: 1px solid #353c48; background: #21262e; }
.sbs-pane.edit { background: #252b34; }
.sbs-pane-hd { display: flex; justify-content: space-between; align-items: center; gap: 6px; padding: 5px 10px; background: #2d343f; color: #d0d7e0; font-size: 10.5px; font-weight: 600; border-bottom: 1px solid #3d4654; }
.sbs-ref-sel { background: #22272f; color: #d5dce4; border: 1px solid #4b5563; border-radius: 2px; padding: 1px 6px; font-size: 10.5px; max-width: 195px; }
.sbs-live-tag { font-size: 9.5px; background: #324a46; color: #c7dfd9; padding: 1px 6px; border-radius: 2px; font-weight: 700; font-family: 'Consolas', monospace; }
.sbs-ro-tag { font-size: 9.5px; background: #3b4452; color: #cbd5e1; padding: 1px 6px; border-radius: 2px; font-family: 'Consolas', monospace; }

.sbs-ref-lines { padding: 6px 0; font-family: 'Consolas', monospace; font-size: 11.5px; line-height: 1.55; color: #9aa5b4; overflow-x: auto; overflow-y: auto; max-height: 165px; }
.sbs-ref-lines.tall { max-height: 400px; }
.sbs-line { display: flex; padding: 0 8px 0 0; white-space: pre; }
.sbs-line.diff { background: rgba(207, 178, 132, 0.14); color: #e8d5b0; }
.ln-no { width: 32px; flex-shrink: 0; text-align: right; padding-right: 8px; color: #64748b; user-select: none; border-right: 1px solid #353c48; margin-right: 8px; }
.ln-tx { flex: 1; }

.code-drawer { background: #262c35; color: #d5dce4; border-color: #3a4350; }
.cd-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 9px; flex-wrap: wrap; }
.cd-head h3 { color: #f1f5f9; font-size: 13.5px; margin-bottom: 2px; }
.cd-head p { font-size: 11px; color: #a3afbf; }
.cd-head code { background: #323a46; padding: 1px 5px; border-radius: 2px; color: #b9cde5; font-family: 'Consolas', monospace; }
.cd-btns { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.edit-toggle { font-size: 11.5px; color: #cbd5e1; display: flex; align-items: center; gap: 5px; cursor: pointer; }
.full-c-editor { width: 100%; height: 400px; background: #20252d; color: #d5dce4; border: none; padding: 8px 12px; font-family: 'Consolas', monospace; font-size: 11.5px; line-height: 1.55; resize: vertical; outline: none; }

/* 运行中与低眩光仪器读数栏 */
.running-banner { display: flex; justify-content: space-between; align-items: center; background: #f4f6f9; border-left: 3px solid var(--rvs-accent); }
.rb-left { display: flex; align-items: center; gap: 12px; }
.rb-left p { font-size: 11.5px; color: #475569; margin-top: 2px; }
.spinner { width: 15px; height: 15px; border: 2px solid #cbd5e1; border-top-color: var(--rvs-accent); border-radius: 50%; animation: spin 0.9s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.btn-stop { background: #7f2d2a; color: #ffffff; border: none; padding: 5px 11px; border-radius: 2px; font-weight: 600; cursor: pointer; font-size: 11.5px; }

.fail-card { background: #f6eceb; border-color: #ddbdbc; color: #7f2d2a; }
.fail-card pre { margin-top: 7px; background: #262c35; color: #e8c5c3; padding: 9px 11px; border-radius: 2px; font-size: 11px; white-space: pre-wrap; word-break: break-all; }

.kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 0; margin-bottom: 11px; background: #f2f5f9; border: 1px solid #c8d1dd; border-top: 2px solid var(--rvs-accent); border-radius: 2px; overflow: hidden; }
@media (max-width: 980px) { .kpi-grid { grid-template-columns: repeat(2, 1fr); } }
.kpi-card { background: transparent; border: none; border-right: 1px solid #d5dde7; border-radius: 0; padding: 9px 13px; display: flex; flex-direction: column; gap: 2px; }
.kpi-card:last-child { border-right: none; }
.kpi-card.ok { background: #eef4f3; }
.kpi-lbl { font-size: 9.5px; color: #526071; font-weight: 700; font-family: 'Consolas', monospace; letter-spacing: 0.4px; }
.kpi-val { font-size: 18px; font-weight: 700; color: #1f2937; font-family: 'Consolas', monospace; display: flex; align-items: baseline; gap: 6px; font-variant-numeric: tabular-nums; }
.kpi-val small { font-size: 11px; font-weight: 600; color: #64748b; }
.kpi-val.sig-text { font-size: 12px; font-family: 'Consolas', monospace; padding: 3px 0; color: #2d5e56; }
.badge-slow { font-style: normal; font-size: 10px; background: #eaeff6; border: 1px solid #b8c7db; color: var(--rvs-accent); padding: 1px 5px; border-radius: 2px; }
.badge-pct { font-style: normal; font-size: 10px; background: #f3e9e8; border: 1px solid #dbbebe; color: #7f2d2a; padding: 1px 5px; border-radius: 2px; }
.kpi-sub { font-size: 10px; color: #64748b; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }

/* 三相同步并发时序与 HWM 阻塞延长剖面 */
.phase-trace-card { background: #fbfcfd; }
.trace-sub { display: block; font-size: 11px; color: #64748b; margin-top: 2px; }
.trace-lanes { border: 1px solid #cfd6e0; border-radius: 2px; overflow: hidden; background: #f6f8fb; }
.trace-ruler, .trace-row { display: grid; grid-template-columns: 180px 1fr; border-bottom: 1px solid #e1e6ee; align-items: stretch; }
.trace-row:last-child { border-bottom: none; }
.trace-row.highlight { background: #f2f6fa; }
.lane-meta { padding: 6px 10px; border-right: 1px solid #cfd6e0; background: #eef2f6; display: flex; flex-direction: column; justify-content: center; }
.lane-meta strong { font-family: 'Consolas', monospace; font-size: 10.5px; color: #1f2937; }
.lane-meta small { font-size: 10px; color: #64748b; }
.trace-ruler .lane-meta { font-family: 'Consolas', monospace; font-size: 9.5px; font-weight: 700; color: #526071; padding: 4px 10px; }
.lane-canvas { position: relative; padding: 6px 14px; display: flex; align-items: center; min-height: 34px; background-image: linear-gradient(to right, rgba(195, 205, 218, 0.45) 1px, transparent 1px); background-size: 25% 100%; }
.ruler-canvas { min-height: 22px; padding: 0 14px; }
.ruler-tick { position: absolute; top: 4px; transform: translateX(-50%); font-family: 'Consolas', monospace; font-size: 9.5px; color: #526071; }
.ruler-tick:first-child { transform: none; }
.ruler-tick:last-child { transform: translateX(-100%); }
.tbar { height: 19px; display: inline-flex; align-items: center; padding: 0 6px; font-family: 'Consolas', monospace; font-size: 10px; font-weight: 700; color: #ffffff; white-space: nowrap; overflow: hidden; }
.tbar.solo { background: var(--rvs-accent); }
.tbar.ovh { background: #7b8794; }
.tbar.net { background: repeating-linear-gradient(135deg, #c46d56, #c46d56 6px, #d4826c 6px, #d4826c 12px); }
.tbar-note { margin-left: 8px; font-family: 'Consolas', monospace; font-size: 10px; color: #526071; }
.caliper { position: absolute; top: 2px; bottom: 2px; width: 2px; pointer-events: auto; }
.caliper.p95 { border-left: 1.5px dashed #85603f; }
.caliper.hwm { background: #7f2d2a; }
.caliper.hwm span { position: absolute; right: 4px; top: 0; background: #7f2d2a; color: #ffffff; font-family: 'Consolas', monospace; font-size: 9px; font-weight: 700; padding: 1px 5px; border-radius: 2px; white-space: nowrap; }
.daemon-stack { flex-direction: column; align-items: flex-start; gap: 3px; padding: 5px 14px; }
.daemon-bar { height: 14px; background: #465466; border-left: 3px solid var(--rvs-accent); color: #f1f5f9; font-family: 'Consolas', monospace; font-size: 9.5px; padding: 0 6px; display: flex; align-items: center; white-space: nowrap; }
.daemon-bar.off { background: #e5e9f0; border-left-color: #9aa5b4; color: #64748b; }

/* 图表区 */
.charts-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.studio-chart-mode-bar { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; background: #f2f5f9; border: 1px solid #c8d1dd; padding: 5px 10px; border-radius: 2px; margin-bottom: 11px; }
.scm-lbl { font-family: 'Consolas', monospace; font-size: 10px; font-weight: 700; color: #374151; margin-right: 4px; }
.scm-btn { background: #fbfcfd; border: 1px solid #c5cedb; color: #2b3440; padding: 4px 10px; border-radius: 2px; font-size: 11px; font-weight: 700; cursor: pointer; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.scm-btn.active { background: var(--rvs-accent); border-color: var(--rvs-accent); color: #ffffff; }
.mini-subchart-tabs { display: flex; gap: 4px; flex-wrap: wrap; align-items: center; }
.mini-subchart-tabs button { background: #f4f6f9; border: 1px solid #c8d1dd; color: #374151; padding: 2px 8px; border-radius: 2px; font-size: 10.5px; font-weight: 700; cursor: pointer; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.mini-subchart-tabs button.active { background: var(--rvs-accent); border-color: var(--rvs-accent); color: #ffffff; }
.legend-row { display: flex; gap: 14px; font-size: 11px; color: #475569; margin-bottom: 9px; flex-wrap: wrap; }
.legend-row.compact { margin-bottom: 0; }
.lg { display: inline-block; width: 10px; height: 10px; border-radius: 1px; vertical-align: middle; margin-right: 4px; }
.lg.solo { background: var(--rvs-accent); }
.lg.ovh { background: #7b8794; }
.lg.net { background: #c46d56; }
.lg.hwm-mark { width: 3px; height: 11px; background: #9e4736; }
.lg.corun-line { background: var(--rvs-contention); height: 2.5px; }
.lg.solo-line { background: var(--rvs-accent); height: 2.5px; }
.lg.trim-dot { width: 9px; height: 9px; border-radius: 50%; border: 2px solid #85603f; background: #fcfdfd; }

.stacked-bars { display: flex; flex-direction: column; gap: 7px; }
.bar-row { padding: 6px 9px; border-radius: 2px; border: 1px solid #d5dde7; cursor: pointer; background: #fcfdfd; }
.bar-row:hover { background: #f4f7f9; }
.bar-row.active { border-color: var(--rvs-accent); background: #edf3f7; }
.bar-title { display: flex; justify-content: space-between; font-size: 11.5px; margin-bottom: 4px; gap: 8px; flex-wrap: wrap; }
.mono-num { font-family: 'Consolas', monospace; color: #374151; }
.bar-title em { font-style: normal; font-weight: 700; color: #a8513c; }
.bar-track { height: 14px; background: #e5e9f0; border-radius: 2px; overflow: hidden; display: flex; }
.seg { height: 100%; transition: width 0.25s ease; }
.seg.solo { background: var(--rvs-accent); }
.seg.ovh { background: #8592a0; }
.seg.net { background: #c97861; }
.seg.tail { background: #9e4736; }

/* RVS 工业停靠式 [左表右图同步分屏] 工作台 */
.studio-fs-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(30, 41, 59, 0.48);
  z-index: 940;
}
.rvs-studio-split {
  display: grid;
  grid-template-columns: 470px minmax(0, 1fr);
  gap: 11px;
  align-items: stretch;
  margin-bottom: 12px;
}
.rvs-studio-split.is-fullscreen {
  position: fixed;
  inset: 20px;
  z-index: 950;
  background: #e8ecf1;
  padding: 12px;
  border: 1px solid #9aa7b8;
  box-shadow: 0 12px 36px rgba(15, 23, 42, 0.28);
  overflow: auto;
}
@media (max-width: 1220px) {
  .rvs-studio-split { grid-template-columns: 1fr; }
}
.rvs-dock-pane {
  background: #fbfcfd;
  border: 1px solid #c3cdd9;
  border-top: 2px solid var(--rvs-accent);
  border-radius: 2px;
  display: flex;
  flex-direction: column;
  min-width: 0;
  overflow: hidden;
}
.rvs-dock-hd {
  background: #dfe5ee;
  border-bottom: 1px solid #c3cdd9;
  padding: 5px 9px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.rvs-dock-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  color: #1e293b;
}
.rvs-dock-badge {
  font-family: 'Consolas', monospace;
  font-size: 9.5px;
  font-weight: 700;
  background: var(--rvs-accent);
  color: #ffffff;
  padding: 1px 5px;
  border-radius: 2px;
}
.rvs-dock-tools { display: flex; gap: 4px; align-items: center; flex-wrap: wrap; }
.btn-dock-xs {
  background: #f8fafc;
  border: 1px solid #9aa7b8;
  color: #1e293b;
  font-size: 10.5px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 2px;
  cursor: pointer;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.btn-dock-xs:hover { background: #e6ecf3; }
.btn-dock-xs.primary { background: var(--rvs-accent); border-color: var(--rvs-accent); color: #ffffff; }
.btn-dock-xs.primary:hover { background: #1e3a5f; }

.rvs-chart-tabs { display: flex; gap: 3px; flex-wrap: wrap; }
.rvs-chart-tabs button {
  background: #eef2f7;
  border: 1px solid #bcc7d6;
  color: #334155;
  font-size: 10.8px;
  font-weight: 700;
  padding: 3px 8px;
  border-radius: 2px;
  cursor: pointer;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.rvs-chart-tabs button:hover { background: #f8fafc; }
.rvs-chart-tabs button.active {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}

.rvs-sub-toolbar {
  background: #f0f4f8;
  border-bottom: 1px solid #d5dde8;
  padding: 5px 9px;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.rvs-seg-group {
  display: inline-flex;
  border: 1px solid #b8c4d4;
  border-radius: 2px;
  overflow: hidden;
  background: #ffffff;
}
.rvs-seg-group button {
  background: transparent;
  border: none;
  border-right: 1px solid #cfd8e3;
  padding: 2px 7px;
  font-size: 10.5px;
  font-weight: 700;
  color: #334155;
  cursor: pointer;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.rvs-seg-group button:last-child { border-right: none; }
.rvs-seg-group button.active { background: #364152; color: #ffffff; }
.rvs-chk-lbl { display: inline-flex; align-items: center; gap: 5px; font-size: 11px; font-weight: 700; color: #334155; cursor: pointer; }
.rvs-hint-txt { font-size: 10.8px; color: #475569; font-weight: 600; }
.rvs-cursor-readout {
  margin-left: auto;
  background: #e4ebf3;
  border: 1px solid #bcc8d8;
  color: #1e293b;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-size: 10.5px;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 2px;
  font-variant-numeric: tabular-nums;
}

.rvs-chart-body {
  padding: 9px 11px;
  flex: 1;
  display: flex;
  flex-direction: column;
  justify-content: center;
}
.rvs-interactive-svg { cursor: crosshair; }

.rvs-split-table-wrap {
  flex: 1;
  max-height: 335px;
  overflow: auto;
}
.rvs-studio-split.is-fullscreen .rvs-split-table-wrap { max-height: calc(100vh - 160px); }
.rvs-split-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}
.rvs-split-table th,
.rvs-split-table td {
  border-bottom: 1px solid #dce3ec;
  border-right: 1px solid #e6ebf2;
  padding: 4px 6px;
  text-align: left;
}
.rvs-split-table th:last-child,
.rvs-split-table td:last-child { border-right: none; }
.rvs-split-table th {
  background: #eef2f7;
  color: #334155;
  font-size: 10px;
  font-weight: 700;
  white-space: nowrap;
  position: sticky;
  top: 0;
  z-index: 1;
}
.rvs-split-table tbody tr { cursor: pointer; background: #fbfcfd; }
.rvs-split-table tbody tr:nth-child(even) { background: #f3f6fa; }
.rvs-split-table tbody tr:hover { background: #eaf0f8; }
.rvs-split-table tbody tr.selected { background: #dfe8f4; }
.rvs-split-table td.num { text-align: right; font-family: 'Consolas', monospace; white-space: nowrap; color: #1e293b; }
.chk-col { text-align: center !important; }
.split-name-col {
  display: flex;
  align-items: center;
  gap: 5px;
  max-width: 155px;
}
.run-swatch { width: 8px; height: 8px; border-radius: 1px; flex-shrink: 0; display: inline-block; }
.rname-txt {
  font-weight: 700;
  color: #1e293b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hwm-meter-cell { min-width: 102px; }
.rvs-inline-bar {
  position: relative;
  height: 15px;
  background: #e6ecf2;
  border: 1px solid #cfd8e3;
  border-radius: 1px;
  overflow: hidden;
  display: flex;
  align-items: center;
}
.rvs-inline-fill {
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  opacity: 0.26;
}
.rvs-inline-txt {
  position: relative;
  z-index: 1;
  width: 100%;
  text-align: right;
  padding: 0 4px;
  font-family: 'Consolas', monospace;
  font-size: 10px;
  font-weight: 700;
  color: #7f2d2a;
  white-space: nowrap;
}
.rvs-dock-foot {
  background: #eef2f7;
  border-top: 1px solid #d5dde8;
  padding: 5px 9px;
  font-size: 10.5px;
  color: #334155;
  display: flex;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.split-log { margin: 6px; max-height: 140px; }

.line-svg { width: 100%; height: auto; display: block; }

/* HWM 精密数据表 */
.hwm-table-wrap { overflow-x: auto; }
.hwm-table { width: 100%; border-collapse: collapse; font-size: 11.5px; }
.hwm-table th, .hwm-table td { border: 1px solid #cfd6e0; padding: 5px 8px; text-align: left; }
.hwm-table th { background: #eef2f6; color: #2b3440; font-weight: 700; font-size: 10.5px; white-space: nowrap; }
.hwm-table tbody tr { cursor: pointer; background: #fbfcfd; }
.hwm-table tbody tr:hover { background: #f4f6f9; }
.hwm-table tbody tr.selected { background: #eaeff6; }
.hwm-table td.num { text-align: right; font-family: 'Consolas', monospace; white-space: nowrap; color: #1f2937; font-variant-numeric: tabular-nums; }
.hwm-table td.hwm-col { color: #7f2d2a; font-weight: 700; background: #faf5f5; }
.hwm-table td.delta-col { color: var(--rvs-accent); font-weight: 600; }
.name-col { display: flex; align-items: center; gap: 6px; white-space: nowrap; }
.demo-chip { font-size: 9px; background: #e5e9f0; color: #475569; padding: 1px 5px; border-radius: 2px; font-family: 'Consolas', monospace; font-weight: 700; }
.verdict-tag { font-family: 'Consolas', monospace; font-size: 9.5px; font-weight: 700; padding: 1px 6px; border-radius: 2px; background: #f2f5f9; color: #64748b; border: 1px solid #cfd6e0; }
.verdict-tag.sig { background: #ebf3f1; color: #2d5e56; border-color: #bfd6d1; }

.raw-log { background: #232830; color: #d0d7e0; padding: 9px 11px; border-radius: 2px; font-size: 11px; max-height: 220px; overflow-y: auto; margin-bottom: 9px; white-space: pre-wrap; font-family: 'Consolas', monospace; }

.run-digest-card {
  margin-bottom: 12px;
  padding: 12px 14px;
  border-left: 3px solid var(--rvs-accent);
}
.rd-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.rd-badges {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.origin-pill {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 2px;
  font-size: 11.5px;
  font-weight: 700;
}
.origin-pill.live {
  background: #e6f2ef;
  color: #1f5c52;
  border: 1px solid #a7d0c8;
}
.origin-pill.demo {
  background: #f5efe4;
  color: #7c5829;
  border: 1px solid #d9c5a0;
}
.rd-title {
  font-size: 14px;
  color: #1f2937;
}
.rd-time {
  font-size: 11.5px;
  color: #64748b;
}
.rd-tools {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.rd-switch-lbl {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11.5px;
  color: #475569;
}
.rd-switch-lbl select {
  padding: 2px 6px;
  font-size: 11.5px;
  border: 1px solid #c5ceda;
  border-radius: 2px;
  background: #ffffff;
}
.rd-config-line {
  background: #f1f5f9;
  border: 1px solid #d5dde8;
  border-radius: 2px;
  padding: 6px 10px;
  font-size: 12px;
  color: #334155;
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.rd-sep {
  color: #94a3b8;
}
.rd-plain-verdict {
  margin: 0;
  font-size: 13px;
  line-height: 1.65;
  color: #1f2937;
}
.rd-warn-note {
  display: block;
  margin-top: 4px;
  font-size: 12px;
  color: #7c5829;
}
.round-raw-card {
  margin-bottom: 12px;
  padding: 10px 14px;
}
.rrc-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.rrc-head strong {
  font-size: 13px;
  color: #1f2937;
}
.rrc-hint {
  margin-left: 10px;
  font-size: 11.5px;
  color: #64748b;
}
.rrc-trim-note {
  font-size: 11.5px;
  color: #7c5829;
}
.trimmed-row {
  opacity: 0.76;
}
.arch-rt-strip {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 8px;
  padding: 6px 10px;
  background: #f1f5f9;
  border: 1px solid #d3dce8;
  border-radius: 2px;
  font-size: 11.3px;
  color: #1f2937;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.ars-group {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  cursor: help;
}
.ars-sep {
  color: #94a3b8;
}
.ars-badge {
  font-size: 10px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 2px;
  letter-spacing: 0.3px;
}
.ars-badge.arch {
  background: #e2eaf5;
  color: var(--rvs-accent);
  border: 1px solid #b9cae0;
}
.ars-badge.rt {
  background: #e4f0ed;
  color: #2d5e56;
  border: 1px solid #b7d3cd;
}
.rt-dl-ctrl {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11.5px;
  font-weight: 700;
  color: #1f2937;
  background: #eef2f7;
  border: 1px solid #c5d0de;
  padding: 2px 7px;
  border-radius: 2px;
}
.rt-dl-ctrl select {
  border: 1px solid #b8c4d4;
  border-radius: 2px;
  background: #ffffff;
  font-size: 11px;
  padding: 1px 5px;
  color: #1f2937;
  font-weight: 600;
}
.badge-ok {
  font-style: normal;
  font-size: 11px;
  font-weight: 700;
  background: #e4f0ed;
  color: #2d5e56;
  border: 1px solid #b7d3cd;
  padding: 1px 6px;
  border-radius: 2px;
  margin-left: 6px;
}
.wcet-peak-chip {
  display: inline-block;
  margin-left: 5px;
  padding: 0 5px;
  font-size: 10px;
  font-weight: 700;
  background: #f5e9e8;
  color: #7f2d2a;
  border: 1px solid #dfc2bf;
  border-radius: 2px;
}

.btn-sm { background: #364152; color: #ffffff; border: 1px solid #4b5563; padding: 4px 9px; border-radius: 2px; font-size: 11px; cursor: pointer; }
.btn-xs { background: #f4f6f9; border: 1px solid #c8d1dd; padding: 2px 8px; border-radius: 2px; font-size: 11px; cursor: pointer; font-weight: 600; color: #2b3440; }
.btn-del-xs { background: none; border: none; color: #94a3b8; cursor: pointer; font-size: 12.5px; }
.btn-del-xs:hover { color: #7f2d2a; }

/* ===== 扁平高密度实验仪器工作台布局 (无巨型装饰框) ===== */
.wb-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  background: #fcfdfd;
  border: 1px solid #c9d4df;
  border-top: 2px solid var(--rvs-accent);
  border-radius: 3px;
  padding: 7px 12px;
  margin-bottom: 8px;
}
.wbt-left,
.wbt-right {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}
.wbt-field {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11.8px;
  font-weight: 600;
  color: #334155;
}
.wbt-field select,
.wbt-field input {
  padding: 3px 7px;
  border: 1px solid #c0ccd8;
  border-radius: 2px;
  font-size: 12px;
  background: #ffffff;
  color: #1f2a36;
}
.wbt-board-sel {
  max-width: 196px;
  font-weight: 600;
}
.wbt-name-inp {
  width: 132px;
}
.wsb-preset-sel {
  padding: 2px 7px;
  border: 1px solid #bfcCD8;
  border-radius: 2px;
  font-size: 11.2px;
  font-weight: 600;
  background: #ffffff;
  color: #263849;
  cursor: pointer;
}
.wbt-rounds-inp {
  width: 52px;
  font-family: 'Consolas', monospace;
  font-weight: 700;
}
.wbt-hw-pill {
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 11px;
  font-weight: 600;
  color: #2c4a5b;
  background: #edf3f7;
  border: 1px solid #c6d5e0;
  padding: 2px 8px;
  border-radius: 2px;
  cursor: help;
}
.wbt-load-pill {
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 10.8px;
  font-weight: 700;
  color: #7c5422;
  background: #f8f1e4;
  border: 1px solid #dfd0b4;
  padding: 2px 7px;
  border-radius: 2px;
  text-decoration: none;
}
.wbt-load-pill:hover {
  background: #f0e4cd;
}
.wbt-sep {
  width: 1px;
  height: 16px;
  background: #d0dae4;
}
.wbt-pmu-chk {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11.5px;
  font-weight: 600;
  color: #334155;
  cursor: pointer;
  padding: 2px 6px;
  background: #f4f7fa;
  border: 1px solid #c7d2dd;
  border-radius: 2px;
}
.btn-wbt {
  background: #f4f7fa;
  border: 1px solid #becbd7;
  color: #283645;
  padding: 4px 10px;
  border-radius: 2px;
  font-size: 11.8px;
  font-weight: 600;
  cursor: pointer;
}
.btn-wbt:hover {
  background: #e6eef4;
}
.btn-wbt.queue {
  color: var(--rvs-accent);
  border-color: #aac0cf;
  background: #edf4f8;
}
.compact-banner {
  margin-top: 0 !important;
  margin-bottom: 8px !important;
  padding: 6px 12px !important;
}

/* 4 行逐核负载配置表 */
.wb-core-sheet {
  background: #fcfdfd;
  border: 1px solid #c9d4df;
  border-radius: 3px;
  margin-bottom: 9px;
  overflow: hidden;
}
.wb-sheet-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 6px 11px;
  background: #eef3f7;
  border-bottom: 1px solid #cfd9e3;
}
.wsb-left,
.wsb-presets,
.wsb-tools {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
}
.wsb-title {
  font-size: 12.5px;
  color: #1f2a36;
  margin-right: 4px;
}
.wsb-lbl {
  font-size: 11px;
  color: #566473;
  font-weight: 600;
}
.wsb-preset-pill {
  background: #ffffff;
  border: 1px solid #c3cfd9;
  color: #2c3b4a;
  padding: 2px 7px;
  border-radius: 2px;
  font-size: 11px;
  font-weight: 500;
  cursor: pointer;
}
.wsb-preset-pill:hover {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}
.btn-wsb-tool {
  background: #ffffff;
  border: 1px solid #bfcCD8;
  color: #2e3d4c;
  padding: 2px 8px;
  border-radius: 2px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}
.btn-wsb-tool:hover {
  background: #e5eef4;
}
.btn-wsb-tool.active {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}

.wb-table-wrap {
  overflow-x: auto;
}
.wb-core-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.wb-core-table th {
  text-align: left;
  padding: 5px 10px;
  background: #f5f8fa;
  border-bottom: 1px solid #d4dde6;
  font-size: 11px;
  font-weight: 700;
  color: #4a5968;
  white-space: nowrap;
}
.wb-core-table td {
  padding: 5px 10px;
  border-bottom: 1px solid #e4ebf1;
  vertical-align: middle;
}
.wb-victim-tr {
  background: #f6faf9;
}
.wb-idle-tr {
  background: #f8fafb;
  opacity: 0.72;
}
.row-focused {
  background: #edf4f9 !important;
}
.wb-core-chk {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}
.wb-core-badge {
  display: inline-block;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-size: 11.2px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 2px;
  background: var(--rvs-accent);
  color: #ffffff;
  white-space: nowrap;
}
.wb-core-badge.victim {
  background: #386b5e;
  cursor: pointer;
}
.wb-core-badge.off {
  background: #dce3ea;
  color: #64748b;
}
.wb-prog-cell {
  display: flex;
  gap: 5px;
  align-items: center;
}
.wb-sel {
  padding: 4px 7px;
  border: 1px solid #c4d0dc;
  border-radius: 2px;
  font-size: 12px;
  background: #ffffff;
  color: #1f2a36;
}
.wb-sel.grow {
  flex: 1;
  min-width: 180px;
}
.wb-sel.full {
  width: 100%;
}
.wb-sel.lib-mini {
  width: 112px;
  background: #f2f8f6;
  border-color: #b5cec7;
  color: #264f44;
  font-weight: 600;
  font-size: 11.2px;
}
.wb-sel:disabled {
  background: #eff3f6;
  color: #7c8b9a;
}
.wb-unit-inp {
  display: inline-flex;
  align-items: center;
  border: 1px solid #c4d0dc;
  border-radius: 2px;
  background: #ffffff;
  overflow: hidden;
  width: 100%;
}
.wb-unit-inp input {
  width: 100%;
  min-width: 0;
  border: none;
  padding: 4px 6px;
  font-family: 'Consolas', monospace;
  font-size: 12px;
  font-weight: 600;
  color: #1f2a36;
  outline: none;
}
.wb-unit-inp input:disabled {
  background: #eff3f6;
  color: #7c8b9a;
}
.wb-unit-inp span {
  padding: 0 5px;
  font-size: 10.5px;
  color: #64748b;
  background: #f3f6f9;
  border-left: 1px solid #dde5ed;
  line-height: 24px;
}
.wb-ro-txt {
  font-size: 11.3px;
  color: #566473;
  font-weight: 600;
}
.wb-idle-dash {
  font-size: 11.2px;
  color: #8c9bab;
}
.wb-row-btns {
  display: flex;
  gap: 4px;
  align-items: center;
}
.btn-tbl-xs {
  background: #f3f6f9;
  border: 1px solid #c1ceda;
  color: #2b3c4d;
  padding: 2px 7px;
  border-radius: 2px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}
.btn-tbl-xs:hover,
.btn-tbl-xs.active {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}
.wb-detail-tr > td {
  background: #f6f9fb;
  padding: 8px 12px;
}
.wb-quick-strip {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
  font-size: 11px;
  color: #4a5968;
  margin-bottom: 6px;
}
.wb-chip-btn {
  background: #ffffff;
  border: 1px solid #c3cfd9;
  color: #2f4050;
  padding: 1px 7px;
  border-radius: 2px;
  font-size: 10.8px;
  font-family: 'Consolas', monospace;
  cursor: pointer;
}
.wb-chip-btn.active {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}
.wqs-sep {
  color: #b8c4d0;
  margin: 0 3px;
}
.wb-shell-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 11.8px;
}
.wb-shell-row .shell-inp {
  flex: 1;
  padding: 4px 8px;
  border: 1px solid #c3cfd9;
  border-radius: 2px;
  font-family: 'Consolas', monospace;
}

/* 单行共享通道压力底栏 */
.wb-channel-footer {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 4px 11px;
  background: #f3f6f9;
  font-size: 11px;
}
.wcf-lbl {
  color: #566473;
  font-weight: 600;
}
.wcf-meters {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  flex: 1;
}
.wcf-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  background: #ffffff;
  border: 1px solid #cbd6e0;
  padding: 1px 7px;
  border-radius: 2px;
  font-size: 10.8px;
  color: #334155;
  cursor: pointer;
}
.wcf-pill.mid strong {
  color: #865f2d;
}
.wcf-pill.high {
  border-color: #d9b6ad;
  background: #fdf6f4;
}
.wcf-pill.high strong {
  color: #9e4736;
}
.wcf-pill.low strong {
  color: #386b5e;
}
.wcf-pill em {
  font-style: normal;
  font-size: 10px;
  color: #9e4736;
  font-weight: 700;
}
.wcf-toggle {
  background: none;
  border: none;
  color: var(--rvs-accent);
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}

/* 按需展开的双栏存储拓扑抽屉 */
.wb-topo-drawer {
  display: grid;
  grid-template-columns: 420px 1fr;
  gap: 12px;
  background: #fcfdfd;
  border: 1px solid #c9d4df;
  border-radius: 3px;
  padding: 10px 12px;
  margin-bottom: 9px;
  align-items: start;
}
.wtd-hd {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  margin-bottom: 6px;
}

/* 同屏实测读数带与空态条 */
.wb-empty-bench {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  background: #fcfdfd;
  border: 1px dashed #c4d0dc;
  border-radius: 3px;
  padding: 10px 14px;
  font-size: 12px;
  color: #4a5968;
}
.wb-readout-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  background: #fcfdfd;
  border: 1px solid #c9d4df;
  border-left: 3px solid var(--rvs-accent);
  border-radius: 3px;
  padding: 6px 11px;
  margin-bottom: 8px;
}
.wrs-picker {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.wrs-origin {
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 2px;
  white-space: nowrap;
}
.wrs-origin.live {
  background: #e7f3ef;
  color: #29594d;
}
.wrs-origin.demo {
  background: #eef2f6;
  color: #4a5968;
}
.wrs-run-sel {
  max-width: 220px;
  padding: 3px 6px;
  border: 1px solid #c2cfd9;
  border-radius: 2px;
  font-size: 11.8px;
  font-weight: 600;
  color: #1f2a36;
}
.wrs-run-title {
  font-size: 12.2px;
  color: #1f2a36;
}
.wrs-metrics {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  flex: 1;
}
.wrs-cell {
  display: flex;
  flex-direction: column;
  padding-left: 10px;
  border-left: 1px solid #dfe6ed;
}
.wrs-k {
  font-size: 10.5px;
  color: #5a6978;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.wrs-v {
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-size: 13px;
  color: #1f2a36;
  margin-top: 1px;
}
.wrs-v small {
  font-size: 10.8px;
  font-weight: 500;
  color: #566473;
  margin-left: 1px;
}
.wrs-v em {
  font-style: normal;
  font-size: 10.8px;
  padding: 0 4px;
  border-radius: 2px;
  background: #edf2f7;
  color: var(--rvs-accent);
  margin-left: 3px;
}
.wrs-cell.warn .wrs-v {
  color: #7d4e1d;
}
.wrs-cell.danger .wrs-v {
  color: #963f2e;
}
.wrs-cell.danger .wrs-v em {
  background: #f9ece8;
  color: #963f2e;
}
.wrs-v em.met {
  background: #e6f3ef;
  color: #285d4f;
}
.wrs-v em.miss {
  background: #f9ece8;
  color: #963f2e;
}
.wrs-dl-sel {
  border: 1px solid #c5d1dc;
  border-radius: 2px;
  font-size: 10px;
  padding: 0 2px;
  background: #ffffff;
}
.wrs-actions {
  display: flex;
  gap: 5px;
  align-items: center;
}
.wb-pmu-inline {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  padding: 5px 10px;
  background: #f3f6f9;
  border: 1px solid #d1dce6;
  border-radius: 2px;
  font-size: 11.2px;
  margin-bottom: 8px;
}
.wb-split-bench {
  margin-bottom: 8px;
}

/* ==================== 全幅无框双栏实验台 (左控右显 · 0 悬浮卡片框) ==================== */
.sl-studio-shell {
  min-height: calc(100vh - 40px);
  display: flex;
  flex-direction: column;
  background: #ffffff;
}

.sl-topbar {
  height: 44px;
  padding: 0 18px;
  background: #f8fafc;
  border-bottom: 1px solid #e3e9f0;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}

.slt-left,
.slt-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.sl-run-cluster {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  background: #ffffff;
  border: 1px solid #dbe3ec;
  border-radius: 4px;
  padding: 2px 3px 2px 8px;
}

.sl-sec-cluster {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  background: #eef2f7;
  padding: 2px 4px;
  border-radius: 4px;
}

.sl-board-sel {
  border: none;
  background: transparent;
  font-size: 13px;
  font-weight: 700;
  color: #1e293b;
  cursor: pointer;
  padding: 4px 2px;
  outline: none;
}
.sl-board-sel:hover {
  color: var(--rvs-accent);
}

.sl-hw-meta {
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 11.5px;
  color: #64748b;
  cursor: help;
}

.sl-load-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11.2px;
  font-weight: 600;
  color: var(--rvs-text-muted);
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  padding: 3px 9px;
  border-radius: 999px;
  white-space: nowrap;
  text-decoration: none;
}
.sl-load-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #d97706;
}
.sl-load-link:hover {
  text-decoration: underline;
}

.sl-top-inp {
  background: #edf2f6;
  border: 1px solid transparent;
  border-radius: 4px;
  padding: 4px 8px;
  font-size: 12px;
  color: #1e293b;
  outline: none;
}
.sl-top-inp:focus {
  background: #ffffff;
  border-color: #9cb3c5;
}
.sl-top-inp.name {
  width: 268px;
}
.sl-name-sync-wrap {
  position: relative;
  display: inline-flex;
  align-items: center;
}
.sl-name-sync-wrap .sl-top-inp.name {
  padding-right: 24px;
}
.sl-resync-btn {
  position: absolute;
  right: 4px;
  background: none;
  border: none;
  color: var(--rvs-accent);
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
  padding: 1px 3px;
  line-height: 1;
}
.sl-resync-btn:hover {
  background: var(--rvs-accent-soft, #eaf7f4);
  border-radius: 3px;
}

.sl-more-menu-wrap {
  position: relative;
}
.sl-more-dropdown {
  position: absolute;
  right: 0;
  top: calc(100% + 4px);
  min-width: 185px;
  background: #ffffff;
  border: 1px solid var(--rvs-border, #cfd9d5);
  border-radius: 4px;
  box-shadow: 0 8px 22px rgba(15, 23, 42, 0.14);
  padding: 4px;
  display: flex;
  flex-direction: column;
  z-index: 520;
}
.sl-more-dropdown button {
  background: none;
  border: none;
  text-align: left;
  padding: 7px 10px;
  font-size: 12px;
  color: #1e293b;
  border-radius: 3px;
  cursor: pointer;
}
.sl-more-dropdown button:hover {
  background: var(--rvs-accent-soft, #eaf7f4);
  color: var(--rvs-accent);
}

.sl-ghost-btn.active {
  background: var(--rvs-accent-soft, #eaf7f4);
  color: var(--rvs-accent);
}

.sl-top-inp.num {
  width: 44px;
  font-family: 'Consolas', monospace;
  font-weight: 700;
  text-align: center;
}

.sl-top-inline {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  color: #475569;
}
.sl-top-inline.chk {
  cursor: pointer;
}

.sl-vsep {
  width: 1px;
  height: 16px;
  background: #dbe3ec;
  margin: 0 2px;
}

.sl-ghost-btn {
  background: transparent;
  border: none;
  color: #475569;
  font-size: 12px;
  font-weight: 600;
  padding: 5px 8px;
  border-radius: 4px;
  cursor: pointer;
}
.sl-ghost-btn:hover {
  background: #eaeff5;
  color: #1e293b;
}

.sl-primary-btn {
  background: var(--rvs-accent);
  border: none;
  color: #ffffff;
  font-size: 12.2px;
  font-weight: 700;
  padding: 6px 14px;
  border-radius: 4px;
  cursor: pointer;
}
.sl-primary-btn:hover:not(:disabled) {
  background: var(--rvs-accent-hover);
}
.sl-primary-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.sl-notice {
  padding: 7px 18px;
  font-size: 12px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  border-bottom: 1px solid #e3e9f0;
}
.sl-notice.ok {
  background: var(--rvs-accent-soft, #eef6f4);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
}
.sl-notice-main {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.sl-notice-jumps {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.sl-notice button.sl-notice-jump-btn {
  background: var(--rvs-bg-panel, #ffffff);
  border: 1px solid var(--rvs-accent-border, #b7d7c8);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
  font-size: 11.4px;
  font-weight: 700;
  padding: 2px 9px;
  border-radius: 999px;
}
.sl-notice button.sl-notice-jump-btn:hover {
  border-color: var(--rvs-accent);
}
.sl-notice.err {
  background: #fbf0ee;
  color: #933c2c;
}
.sl-notice button {
  background: none;
  border: none;
  color: inherit;
  cursor: pointer;
}

/* 主工作区：全幅居中流式画布（消除固定双栏挤压，中心展示示例图，深层视图居中展开） */
.sl-workbench {
  flex: 1;
  display: flex;
  flex-direction: column;
  background: var(--rvs-bg-page, #f4f7f5);
}
.sl-main-stage {
  flex: 1;
  width: 100%;
  background: var(--rvs-bg-panel, #ffffff);
}
.sl-main-stage.is-hub-canvas {
  background: var(--rvs-bg-page, #f4f7f5);
}
.sl-timing-stage,
.sl-padded-stage {
  max-width: 1240px;
  margin: 0 auto;
  width: 100%;
}

.sl-channel-pane {
  background: #f9fbfd;
  border-right: 1px solid #e3e9f0;
  display: flex;
  flex-direction: column;
}

.slc-head {
  padding: 11px 16px 8px;
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.slc-title {
  font-size: 11.5px;
  font-weight: 700;
  color: #64748b;
  letter-spacing: 0.3px;
  white-space: nowrap;
}

.sl-ghost-sel {
  border: none;
  background: transparent;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--rvs-accent);
  cursor: pointer;
  outline: none;
  max-width: 108px;
}
.sl-ghost-sel.mini {
  max-width: 78px;
}

.sl-core-strip {
  padding: 9px 14px;
  border-bottom: 1px solid #eaeff5;
  display: flex;
  flex-direction: column;
  gap: 5px;
  transition: background-color 0.14s ease, padding 0.14s ease;
}
.sl-core-strip.collapsed {
  padding: 7px 14px;
}
.sl-core-strip.collapsed .scs-row1 {
  cursor: pointer;
}
.sl-core-strip.collapsed:hover {
  background: var(--rvs-accent-soft, #eaf7f4);
}
.scs-collapsed-sum {
  margin-left: 4px;
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11.8px;
  font-weight: 600;
  color: #334155;
}
.sl-core-strip.idle .scs-collapsed-sum {
  color: #7c8b99;
  font-weight: 500;
}
.scs-fold-btn {
  margin-left: auto;
  background: none;
  border: 1px solid transparent;
  color: #64748b;
  font-size: 11.5px;
  line-height: 1;
  padding: 2px 5px;
  border-radius: 3px;
  cursor: pointer;
  flex-shrink: 0;
}
.scs-fold-btn:hover,
.scs-fold-btn.open {
  color: var(--rvs-accent);
  background: var(--rvs-accent-soft, #eaf7f4);
}
.clp-exp-btn {
  background: none;
  border: none;
  color: #64748b;
  font-size: 11px;
  padding: 1px 5px;
  border-radius: 3px;
  cursor: pointer;
}
.clp-exp-btn:hover {
  color: var(--rvs-accent);
  background: var(--rvs-accent-soft, #eaf7f4);
}
.smz-hd.clickable {
  cursor: pointer;
  user-select: none;
}
.smz-hd.clickable:hover {
  color: var(--rvs-accent);
}
.sl-meters-zone.collapsed {
  padding: 9px 16px;
}
.sl-core-strip.victim {
  background: #f4f9f7;
}
.sl-core-strip.idle {
  opacity: 0.65;
}
.sl-core-strip.focused {
  background: #edf4f9;
}

.scs-row1 {
  display: flex;
  align-items: center;
  gap: 7px;
}
.scs-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #386b5e;
}
.scs-chk {
  cursor: pointer;
}
.scs-name {
  font-family: 'Consolas', monospace;
  font-size: 12.5px;
  color: #1e293b;
  cursor: pointer;
}
.scs-role {
  font-size: 11px;
  color: #64748b;
}
.scs-links {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 8px;
}

.sl-link-btn {
  background: none;
  border: none;
  color: var(--rvs-accent);
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
  padding: 0;
}
.sl-link-btn:hover {
  text-decoration: underline;
}
.sl-link-btn.muted {
  color: #64748b;
  font-weight: 500;
}
.sl-link-btn.muted:hover {
  color: #1e293b;
}
.sl-link-btn.fav-active {
  color: #1e293b;
  text-decoration: underline;
}

.cpu0-meta-line {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
  font-size: 10.8px;
  color: #5b6b7c;
  line-height: 1.35;
}
.cml-param {
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  color: var(--rvs-accent);
}
.cml-edit-jump {
  background: none;
  border: none;
  color: var(--rvs-accent);
  font-size: 10.8px;
  font-weight: 700;
  cursor: pointer;
  padding: 0 2px;
  margin-left: auto;
}
.cml-edit-jump:hover {
  text-decoration: underline;
}
.clp-top-right {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.clp-edit-btn {
  background: none;
  border: none;
  color: var(--rvs-accent);
  font-size: 10.8px;
  font-weight: 700;
  cursor: pointer;
  padding: 0 2px;
}
.clp-edit-btn:hover {
  text-decoration: underline;
}

.cpu0-lib-picker {
  background: #ffffff;
  border-radius: 4px;
  padding: 8px;
  box-shadow: 0 4px 16px rgba(15, 23, 42, 0.08);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.clp-search {
  position: relative;
  display: flex;
  align-items: center;
}
.clp-search input {
  width: 100%;
  background: #edf2f7;
  border: 1px solid transparent;
  border-radius: 4px;
  padding: 4px 22px 4px 8px;
  font-size: 11.5px;
  color: #1e293b;
  outline: none;
}
.clp-search input:focus {
  background: #ffffff;
  border-color: var(--rvs-accent);
}
.clp-clear {
  position: absolute;
  right: 5px;
  background: none;
  border: none;
  color: #64748b;
  cursor: pointer;
  font-size: 11px;
}
.clp-quick-tags {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  border-bottom: 1px solid #eef2f7;
  padding-bottom: 4px;
}
.clp-quick-tags button {
  background: none;
  border: none;
  border-bottom: 2px solid transparent;
  padding: 2px 1px;
  font-size: 10.8px;
  font-weight: 600;
  color: #64748b;
  cursor: pointer;
}
.clp-quick-tags button.fav { color: #8c621f; }
.clp-quick-tags button.active {
  color: #1e293b;
  border-bottom-color: var(--rvs-accent);
}
.clp-quick-tags button.fav.active {
  color: #7a5212;
  border-bottom-color: #b88028;
}
.clp-list {
  max-height: 210px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
}
.clp-empty {
  padding: 12px 4px;
  text-align: center;
  font-size: 11.5px;
  color: #94a3b8;
}
.clp-item {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 5px 4px;
  border-bottom: 1px solid #f1f5f9;
  cursor: pointer;
}
.clp-item:last-child { border-bottom: none; }
.clp-item:hover { background: #f8fafc; }
.clp-item.active { background: #eef5f3; }
.clp-star {
  background: none;
  border: none;
  color: #c5d0dc;
  font-size: 13.5px;
  line-height: 1.1;
  cursor: pointer;
  padding: 1px 2px;
}
.clp-star.inline { padding: 0; font-size: 13px; }
.clp-star:hover,
.clp-star.active { color: #c48b2c; }
.clp-body { flex: 1; min-width: 0; }
.clp-top {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  font-size: 11.8px;
  color: #0f172a;
}
.clp-top span {
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 10.5px;
  color: var(--rvs-accent);
  font-weight: 600;
}
.clp-meta {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
  font-size: 10.4px;
  color: #64748b;
  margin-top: 2px;
}
.clp-res {
  font-style: normal;
  padding: 0 5px;
  border-radius: 2px;
  font-size: 10px;
  font-weight: 600;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.clp-res.llc { background: #eaf1f6; color: #2a4e61; }
.clp-res.dram { background: #f8eee9; color: #8f4331; }
.clp-res.tlb { background: #efeef7; color: #524775; }
.clp-res.bw { background: #ebf4f1; color: #2a5c50; }
.clp-res.bus { background: #f4f1e8; color: #6e572b; }

.sl-soft-sel {
  width: 100%;
  background: #edf2f7;
  border: 1px solid transparent;
  border-radius: 4px;
  padding: 5px 8px;
  font-size: 12.2px;
  color: #1e293b;
  outline: none;
  cursor: pointer;
}
.sl-core-strip.victim .sl-soft-sel {
  background: #e6f0ed;
}
.sl-soft-sel:focus {
  background: #ffffff;
  border-color: #9cb3c5;
}

.scs-params {
  display: grid;
  grid-template-columns: minmax(0, 1.05fr) minmax(0, 1.05fr) minmax(0, 1.12fr) minmax(0, 0.9fr);
  gap: 5px;
  align-items: center;
}
.scs-params label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: #edf2f7;
  border: 1px solid transparent;
  border-radius: 3px;
  padding: 0 5px 0 2px;
  height: 26px;
  min-width: 0;
}
.sl-core-strip.victim .scs-params label {
  background: #e6f0ed;
}
.scs-params label:focus-within {
  background: #ffffff;
  border-color: #9cb3c5;
}
.scs-params small {
  font-family: 'Consolas', monospace;
  font-size: 10px;
  color: #64748b;
  flex-shrink: 0;
}

.sl-soft-num {
  width: 100%;
  min-width: 0;
  background: transparent;
  border: none;
  padding: 2px 3px;
  font-family: 'Consolas', monospace;
  font-size: 11.8px;
  font-weight: 600;
  color: #1e293b;
  outline: none;
}
.sl-core-strip.victim .sl-soft-num {
  background: transparent;
}
.sl-soft-num.short,
.sl-soft-num.tiny {
  width: 100%;
}

.sl-soft-mode {
  width: 100%;
  height: 26px;
  min-width: 0;
  background: #edf2f7;
  border: 1px solid transparent;
  border-radius: 3px;
  padding: 0 4px;
  font-family: 'Consolas', monospace;
  font-size: 11px;
  font-weight: 600;
  color: #334155;
  outline: none;
}
.sl-core-strip.victim .sl-soft-mode {
  background: #e6f0ed;
}

.scs-grid-btn {
  width: 100%;
  height: 26px;
  border: 1px solid #cdd8e3;
  background: #ffffff;
  border-radius: 3px;
  font-size: 10.8px;
  font-weight: 600;
  color: var(--rvs-accent);
  cursor: pointer;
  white-space: nowrap;
}
.scs-grid-btn:hover {
  background: #f1f5f9;
}

.sl-soft-txt {
  width: 100%;
  background: #e6f0ed;
  border: 1px solid transparent;
  border-radius: 4px;
  padding: 5px 8px;
  font-family: 'Consolas', monospace;
  font-size: 11.5px;
  outline: none;
}

.sl-custom-hint {
  background: none;
  border: none;
  text-align: left;
  font-size: 11px;
  color: var(--rvs-accent);
  cursor: pointer;
  padding: 0;
}

.sl-meters-zone {
  padding: 13px 16px 16px;
  display: flex;
  flex-direction: column;
  gap: 9px;
}
.smz-hd {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 11px;
  font-weight: 700;
  color: #64748b;
}
.smz-item {
  cursor: pointer;
}
.smz-lbl {
  display: flex;
  justify-content: space-between;
  font-size: 11.2px;
  color: #475569;
  margin-bottom: 3px;
}
.smz-lbl em {
  font-style: normal;
  color: var(--rvs-contention);
  font-size: 10px;
  margin-left: 4px;
}
.smz-lbl strong {
  font-family: 'Consolas', monospace;
  font-size: 11px;
}
.smz-lbl strong.t1 { color: #64748b; }
.smz-lbl strong.low,
.smz-lbl strong.t2 { color: #476275; }
.smz-lbl strong.t3 { color: #244354; }
.smz-lbl strong.mid,
.smz-lbl strong.t4 { color: #875d21; }
.smz-lbl strong.high,
.smz-lbl strong.t5 { color: #8c3727; }

.smz-line {
  height: 3.5px;
  background: #e6ecf2;
  border-radius: 2px;
  overflow: hidden;
}
.smz-fill {
  height: 100%;
  transition: width 0.22s ease, background-color 0.22s ease;
}
.smz-fill.t1 { background: #94a3b8; }
.smz-fill.low,
.smz-fill.t2 { background: #6c8ca1; }
.smz-fill.t3 { background: var(--rvs-accent); }
.smz-fill.mid,
.smz-fill.t4 { background: #b3823e; }
.smz-fill.high,
.smz-fill.t5 { background: #a84a38; }

/* 右侧主观测舞台 */
.sl-main-stage {
  background: #ffffff;
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.sl-stage-tabs {
  display: flex;
  gap: 24px;
  padding: 0 24px;
  border-bottom: 1px solid #e5ebf1;
}
.sl-stage-tabs button {
  background: none;
  border: none;
  border-bottom: 2px solid transparent;
  padding: 11px 2px 9px;
  font-size: 13px;
  font-weight: 600;
  color: #64748b;
  cursor: pointer;
}
.sl-stage-tabs button:hover {
  color: #1e293b;
}
.sl-stage-tabs button.active {
  color: #1e293b;
  border-bottom-color: var(--rvs-accent);
  font-weight: 700;
}

.sl-timing-stage {
  display: flex;
  flex-direction: column;
}

.sl-run-banner {
  padding: 10px 24px;
  background: #f3f7fa;
  border-bottom: 1px solid #e3ebf2;
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 12.5px;
}
.sl-run-banner span {
  margin-left: 8px;
  color: #64748b;
}
.sl-run-banner .btn-stop {
  margin-left: auto;
}

.sl-fail-banner {
  padding: 12px 24px;
  background: #fcf2f0;
  border-bottom: 1px solid #edd3ce;
  color: #8f3a2c;
  font-size: 12px;
}
.sl-fail-banner pre {
  margin-top: 6px;
  white-space: pre-wrap;
  font-family: 'Consolas', monospace;
}

.sl-empty-stage {
  padding: 48px 24px;
  display: flex;
  align-items: center;
  gap: 8px;
  color: #64748b;
  font-size: 13px;
}

/* 1) 无框排版式核心指标读数带 */
.sl-metrics-band {
  padding: 14px 24px 14px;
  border-bottom: 1px solid #edf2f7;
}
.smb-context {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.smbc-left,
.smbc-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.smbc-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #386b5e;
}
.smbc-dot.demo {
  background: #94a3b8;
}
.smbc-tag {
  font-size: 11.5px;
  font-weight: 600;
  color: #566473;
}
.sl-run-picker {
  border: none;
  background: transparent;
  font-size: 13.5px;
  font-weight: 700;
  color: #1e293b;
  cursor: pointer;
  outline: none;
}
.smbc-name {
  font-size: 13.5px;
  color: #1e293b;
}
.smbc-echo {
  font-size: 11.5px;
  color: #7b8a9a;
}
.smbc-dl {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11.5px;
  color: #64748b;
}
.smbc-dl select {
  border: none;
  background: #eff3f7;
  border-radius: 3px;
  padding: 2px 6px;
  font-size: 11.2px;
  font-weight: 600;
  color: #334155;
}

.smb-numbers {
  margin-top: 12px;
  display: flex;
  align-items: flex-end;
  gap: 20px;
  flex-wrap: nowrap;
}
@media (max-width: 1260px) {
  .smb-numbers {
    flex-wrap: wrap;
    row-gap: 12px;
  }
}
.smbn-col {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}
.smbn-col.grow {
  margin-left: auto;
  flex-shrink: 1;
}
.smbn-lbl {
  font-size: 11px;
  color: #64748b;
  font-weight: 500;
  white-space: nowrap;
}
.smbn-val {
  font-family: 'Consolas', monospace;
  font-size: 19.5px;
  font-weight: 700;
  color: #1e293b;
  line-height: 1.15;
  display: flex;
  align-items: baseline;
  gap: 3px;
  white-space: nowrap;
}
.smbn-val small {
  font-size: 12px;
  font-weight: 500;
  color: #64748b;
}
.smbn-val.warn { color: #865f2d; }
.smbn-val.danger { color: #a34836; }
.smbn-val.ok { color: #2d6658; }

.smbn-sub {
  font-style: normal;
  font-size: 12px;
  font-weight: 600;
  color: var(--rvs-accent);
  margin-left: 4px;
}
.smbn-sub.warn { color: #865f2d; }
.smbn-sub.danger { color: #a34836; }
.smbn-sub.ok { color: #2d6658; }

.smbn-mech {
  font-size: 13px;
  color: #334155;
  line-height: 1.35;
}
.smbn-mech span {
  font-size: 12px;
  color: #64748b;
  margin-left: 4px;
}

/* 2) 无框纯白图表区 */
.sl-plot-section {
  padding: 12px 24px 10px;
  border-bottom: 1px solid #edf2f7;
}
.sl-plot-section.is-fullscreen {
  position: fixed;
  inset: 16px;
  z-index: 960;
  background: #ffffff;
  box-shadow: 0 12px 40px rgba(15, 23, 42, 0.25);
  overflow: auto;
}
.sps-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 6px;
}
.sps-modes,
.sps-opts {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}
.sps-modes button {
  background: none;
  border: none;
  padding: 3px 0;
  font-size: 12.2px;
  font-weight: 600;
  color: #64748b;
  cursor: pointer;
  border-bottom: 2px solid transparent;
}
.sps-modes button.active {
  color: #1e293b;
  border-bottom-color: var(--rvs-accent);
}
.sps-opts button {
  background: none;
  border: none;
  padding: 2px 4px;
  font-size: 11.2px;
  color: #7b8a9a;
  cursor: pointer;
}
.sps-opts button.active {
  color: #1e293b;
  font-weight: 700;
}
.sps-dot {
  color: #cbd5e1;
}
.sps-chk {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11.2px;
  color: #475569;
}
.sps-readout {
  font-family: 'Consolas', monospace;
  font-size: 11px;
  color: #475569;
}
.sl-clean-svg {
  width: 100%;
  max-height: 230px;
  display: block;
}

.sl-decomp-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 6px 0 8px;
}
.sdl-row {
  cursor: pointer;
}
.sdl-meta {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  color: #334155;
  margin-bottom: 4px;
}
.sdl-meta code {
  font-family: 'Consolas', monospace;
  color: #64748b;
}

/* 3) 无框学术三线/横线表 */
.sl-table-section {
  padding: 10px 24px 24px;
}
.sts-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
}
.sts-tabs {
  display: flex;
  gap: 18px;
}
.sts-tabs button {
  background: none;
  border: none;
  padding: 4px 0;
  font-size: 12.5px;
  font-weight: 600;
  color: #64748b;
  cursor: pointer;
  border-bottom: 2px solid transparent;
}
.sts-tabs button.active {
  color: #1e293b;
  border-bottom-color: var(--rvs-accent);
}
.sts-actions {
  display: flex;
  gap: 12px;
}

.sl-clean-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
}
.sl-clean-table th {
  text-align: left;
  padding: 7px 10px;
  font-size: 11.2px;
  font-weight: 600;
  color: #64748b;
  border-bottom: 1px solid #d8e1ea;
}
.sl-clean-table th.num,
.sl-clean-table td.num {
  text-align: right;
  font-family: 'Consolas', monospace;
}
.sl-clean-table td {
  padding: 7px 10px;
  border-bottom: 1px solid #f0f4f8;
  color: #1e293b;
}
.sl-clean-table tbody tr:hover {
  background: #f8fafc;
}
.sl-clean-table tr.selected {
  background: #f2f7fa;
}
.sl-clean-table tr.muted {
  opacity: 0.65;
}
.sl-clean-table td.accent {
  color: #a34836;
}
.ok-txt {
  color: #2d6658;
  font-weight: 600;
}
.err-txt {
  color: #a34836;
  font-weight: 600;
}
.muted-txt {
  color: #94a3b8;
}
.sl-inline-mark {
  font-size: 10.5px;
  color: #64748b;
  margin-left: 6px;
  font-weight: 600;
}
.sl-inline-mark.warn {
  color: #a34836;
}

/* 右侧其他舞台页 */
.sl-padded-stage {
  padding: 16px 24px 28px;
}
.sl-sub-tabs {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
  margin-bottom: 14px;
  border-bottom: 1px solid #edf2f7;
}
.sl-sub-tabs button {
  background: none;
  border: none;
  padding: 6px 2px 8px;
  font-size: 12.2px;
  font-weight: 600;
  color: #64748b;
  cursor: pointer;
  border-bottom: 2px solid transparent;
}
.sl-sub-tabs button.active {
  color: #1e293b;
  border-bottom-color: var(--rvs-accent);
}
.sl-stage-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10px;
  font-size: 12.5px;
}
.sl-topo-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  padding: 0 0 10px;
  margin-bottom: 16px;
  border-bottom: 1px solid #edf2f7;
}
.stt-left,
.stt-right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}
.stt-lbl {
  font-size: 11.5px;
  font-weight: 700;
  color: #64748b;
  margin-right: 2px;
}
.stt-pill {
  border: none;
  border-bottom: 2px solid transparent;
  background: transparent;
  color: #526071;
  font-size: 12px;
  font-weight: 600;
  padding: 3px 2px 5px;
  cursor: pointer;
  transition: color 0.14s ease, border-color 0.14s ease;
}
.stt-pill:hover {
  color: #1e293b;
}
.stt-pill.active {
  color: #1e293b;
  border-bottom-color: var(--rvs-accent);
  font-weight: 700;
}
.stt-legend {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  font-size: 10.8px;
  color: #526071;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.stt-legend span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  white-space: nowrap;
}
.stt-legend i {
  width: 8px;
  height: 8px;
  border-radius: 1.5px;
  display: inline-block;
}
.stt-src-switch {
  display: inline-flex;
  background: #edf2f7;
  padding: 2px;
  border-radius: 3px;
  gap: 2px;
}
.stt-src-switch button {
  border: none;
  background: transparent;
  color: #526071;
  font-size: 10.8px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 2px;
  cursor: pointer;
}
.stt-src-switch button.active {
  background: #ffffff;
  color: #1e293b;
  font-weight: 700;
}
.sl-topo-container {
  max-width: 1140px;
  display: flex;
  flex-direction: column;
}
.sl-topo-grid {
  display: grid;
  grid-template-columns: 452px minmax(0, 1fr);
  gap: 28px;
  align-items: start;
}
.sts-subhd {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
  font-size: 12.5px;
  color: #1e293b;
}
.sl-topo-matrix {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.sl-topo-matrix th {
  text-align: left;
  padding: 7px 8px;
  font-size: 11px;
  font-weight: 600;
  color: #64748b;
  background: #fafbfc;
  border-top: 1px solid #dfe6ee;
  border-bottom: 1px solid #dfe6ee;
}
.sl-topo-row {
  border-bottom: 1px solid #eef2f7;
  cursor: pointer;
  transition: background-color 0.12s ease;
}
.sl-topo-row td {
  padding: 11px 8px;
  vertical-align: middle;
}
.sl-topo-row:hover,
.sl-topo-row.active {
  background: #f6f9fc;
}
.stm-title {
  display: block;
  font-size: 12.2px;
  color: #1e293b;
  white-space: nowrap;
}
.stm-sub {
  display: block;
  font-size: 10.4px;
  color: #64748b;
  margin-top: 1px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 210px;
}
.stm-meter-cell {
  display: flex;
  align-items: center;
  gap: 10px;
}
.stm-bar {
  flex: 1;
  height: 5px;
  min-width: 84px;
}
.stm-cores {
  font-family: 'Consolas', monospace;
  font-size: 11.2px;
  color: #526071;
  white-space: nowrap;
}
.stm-acts {
  text-align: right;
  white-space: nowrap;
}
.stm-acts .sct-dot {
  margin: 0 4px;
}
.str-tier-badge {
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-size: 11.2px;
  font-weight: 700;
  white-space: nowrap;
  min-width: 64px;
  text-align: right;
}
.str-tier-badge.t1 { color: #64748b; }
.str-tier-badge.t2 { color: #476275; }
.str-tier-badge.t3 { color: #244354; }
.str-tier-badge.t4 { color: #875d21; }
.str-tier-badge.t5 { color: #8c3727; }

.sl-topo-tierbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 6px 10px;
  margin-bottom: 10px;
  background: #f8fafc;
  border: 1px solid #dce4ec;
  border-radius: 3px;
}
.stt-tier-tabs {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.stt-chip {
  display: inline-flex;
  align-items: stretch;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  background: #ffffff;
  overflow: hidden;
}
.stt-chip.active { border-color: var(--rvs-accent); }
.stt-chip-btn {
  background: transparent;
  border: none;
  padding: 4px 10px;
  font-size: 12px;
  font-weight: 700;
  color: #1e293b;
  cursor: pointer;
}
.stt-chip-btn:hover { background: #f1f5f9; }
.stt-chip-btn.active { background: var(--rvs-accent); color: #ffffff; }
.stt-chip-pin {
  background: #f8fafc;
  border: none;
  border-left: 1px solid #e2e8f0;
  padding: 2px 6px;
  font-size: 10px;
  color: #64748b;
  cursor: pointer;
}
.stt-chip-pin:hover { color: var(--rvs-accent); background: #ffffff; }
.stt-chip-pin.on { background: #eaf3f0; color: var(--rvs-accent); font-weight: 700; }
.stt-tier-meta {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.sl-topo-layer-block.is-pinned-dock {
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid #e2e8f0;
}
.sl-topo-pin-banner {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10px;
  font-size: 12px;
  color: #1e293b;
}
.sl-topo-bottom-dock {
  margin-top: 22px;
  padding-top: 16px;
  border-top: 1px solid #e6ecf2;
}
.stbd-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.stbd-tabs {
  display: inline-flex;
  gap: 18px;
}
.stbd-tabs button {
  background: none;
  border: none;
  border-bottom: 2px solid transparent;
  padding: 4px 2px 6px;
  font-size: 12.5px;
  font-weight: 600;
  color: #64748b;
  cursor: pointer;
}
.stbd-tabs button:hover {
  color: #1e293b;
}
.stbd-tabs button.active {
  color: #1e293b;
  border-bottom-color: var(--rvs-accent);
  font-weight: 700;
}
.stbd-meta {
  font-size: 11.2px;
  color: #64748b;
}
.stbd-meta code {
  font-family: 'Consolas', monospace;
  color: #8c3727;
  font-weight: 700;
}
.pmu-summary-tbl .muted-cell {
  color: #64748b;
  font-size: 11.5px;
}

.sl-subpage-wrap {
  flex: 1;
  background: #ffffff;
}
.sl-core-strip.step-highlight {
  box-shadow: inset 2px 0 0 var(--rvs-accent);
}
.slc-head-tools {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  white-space: nowrap;
}
.scs-role.victim-badge {
  color: #386b5e;
  font-weight: 700;
  font-size: 10.5px;
}
.scs-promote-btn {
  border: none;
  background: transparent;
  color: #94a3b8;
  font-size: 10px;
  font-weight: 600;
  padding: 0 2px;
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.14s ease, color 0.14s ease;
}
.sl-core-strip:hover .scs-promote-btn {
  opacity: 1;
}
.scs-promote-btn:hover {
  color: var(--rvs-accent);
  text-decoration: underline;
}
.scs-mode-toggle {
  display: inline-flex;
  background: #edf2f7;
  padding: 1.5px;
  border-radius: 3px;
  gap: 1px;
}
.scs-mode-toggle button {
  border: none;
  background: transparent;
  font-size: 10px;
  font-weight: 600;
  color: #64748b;
  padding: 1px 5px;
  border-radius: 2px;
  cursor: pointer;
}
.scs-mode-toggle button.active {
  background: #ffffff;
  color: #1e293b;
}
.scs-real-tag {
  font-size: 10.2px;
  color: #386b5e;
  font-weight: 600;
}
.scs-ch-traits {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
  padding-top: 1px;
  font-size: 10.2px;
}
.sct-lbl {
  font-size: 10px;
  color: #94a3b8;
  cursor: help;
}
.sct-dot {
  color: #cbd5e1;
  font-size: 10px;
}
.sct-chip {
  border: none;
  background: transparent;
  color: #64748b;
  font-size: 10px;
  font-weight: 600;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  padding: 0;
  cursor: pointer;
}
.sct-chip.contended {
  color: var(--rvs-accent);
  font-weight: 700;
}
.sct-chip:hover {
  color: #0f172a;
  text-decoration: underline;
}
.clp-name-wrap {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}
.clp-compat-chip {
  font-size: 9.5px;
  padding: 0.5px 5px;
  border-radius: 999px;
  font-weight: 700;
}
.clp-compat-chip.verified {
  background: #dff7ee;
  color: #0f766e;
}
.clp-compat-chip.unverified {
  background: #f1f5f9;
  color: #64748b;
}
.clp-compat-chip.failed {
  background: #fee2e2;
  color: #b91c1c;
}
.clp-issue-chip {
  font-size: 9.5px;
  padding: 0.5px 4px;
  border-radius: 3px;
  font-weight: 600;
}
.clp-issue-chip.info {
  background: #eff6ff;
  color: #1d4ed8;
}
.clp-issue-chip.caution {
  background: #fffbeb;
  color: #b45309;
}
.clp-issue-chip.blocker {
  background: #fef2f2;
  color: #b91c1c;
}

/* ==================== 多邻国式极简中心路径顶栏 ==================== */
.duo-path-topbar {
  min-height: 54px;
  padding: 6px 18px;
  background: var(--rvs-bg-panel, #ffffff);
  border-bottom: 1px solid var(--rvs-border, #d8e2dc);
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  position: sticky;
  top: 0;
  z-index: 90;
}
.dpt-left {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.dpt-right {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  flex-shrink: 0;
}
.dpt-run-pill {
  background: var(--rvs-accent, #1f6f54);
  border: none;
  color: #ffffff;
  font-size: 12.2px;
  font-weight: 700;
  padding: 6px 14px;
  border-radius: 999px;
  cursor: pointer;
  white-space: nowrap;
  flex-shrink: 0;
}
.dpt-run-pill:hover:not(:disabled) {
  background: var(--rvs-accent-hover, #175942);
}
.dpt-run-pill:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.dpt-board-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  background: var(--rvs-bg-sub, #eff4f1);
  border: 1px solid var(--rvs-border, #d6e1db);
  padding: 4px 11px;
  border-radius: 999px;
  cursor: help;
}
.dpt-board-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #94a3b8;
  flex-shrink: 0;
}
.dpt-board-dot.online {
  background: var(--rvs-ok, #1e7f5c);
  box-shadow: 0 0 0 3px rgba(30, 127, 92, 0.14);
}
.dpt-board-dot.busy {
  background: #d97706;
}
.dpt-board-sel {
  border: none;
  background: transparent;
  font-size: 12.8px;
  font-weight: 700;
  color: var(--rvs-text-main, #182a23);
  cursor: pointer;
  outline: none;
  max-width: 145px;
}
.dpt-hw-chip {
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 11.2px;
  color: var(--rvs-text-muted, #5c7167);
  white-space: nowrap;
}

.dpt-center-track {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: var(--rvs-bg-sub, #f0f5f2);
  border: 1px solid var(--rvs-border, #d8e2dc);
  padding: 4px 8px;
  border-radius: 999px;
}
.dpt-track-line {
  width: 14px;
  height: 2px;
  background: var(--rvs-border-strong, #c5d3cb);
  border-radius: 2px;
}
.dpt-step-node {
  border: none;
  background: transparent;
  color: var(--rvs-text-muted);
  padding: 5px 13px;
  border-radius: 999px;
  font-size: 12.6px;
  font-weight: 600;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  transition: all 0.14s ease;
  white-space: nowrap;
}
.dpt-opt-tag {
  font-size: 10px;
  font-weight: 600;
  opacity: 0.78;
  padding: 0 5px;
  border-radius: 999px;
  border: 1px solid currentColor;
}
.dpt-data-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--rvs-ok);
}
.dpt-step-node:hover {
  color: var(--rvs-accent);
  background: var(--rvs-accent-soft);
}
.dpt-step-idx {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--rvs-bg-panel, #ffffff);
  border: 1.5px solid var(--rvs-border-strong);
  color: var(--rvs-text-muted);
  font-family: 'Consolas', monospace;
  font-size: 11px;
  font-weight: 800;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.dpt-step-node.has-data .dpt-step-idx {
  border-color: var(--rvs-ok);
  color: var(--rvs-ok);
}
.dpt-step-node.active {
  background: var(--rvs-accent);
  color: #ffffff;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.14);
}
.dpt-step-node.active .dpt-step-idx {
  background: rgba(255, 255, 255, 0.2);
  border-color: rgba(255, 255, 255, 0.55);
  color: #ffffff;
}

.dpt-subtab-badge {
  justify-self: center;
  background: var(--rvs-accent-soft, #e8f3ee);
  color: var(--rvs-accent, #1f6f54);
  border: 1px solid var(--rvs-accent-border, #bdd7cb);
  padding: 5px 16px;
  border-radius: 999px;
  font-size: 13px;
}

.dpt-name-inp {
  width: 192px;
  background: var(--rvs-bg-sub, #eff4f1);
  border: 1px solid var(--rvs-border, #d6e1db);
  border-radius: 999px;
  padding: 5px 24px 5px 12px;
  font-size: 12px;
  color: var(--rvs-text-main, #182a23);
  outline: none;
}
.dpt-name-inp:focus {
  background: var(--rvs-bg-panel, #ffffff);
  border-color: var(--rvs-accent, #1f6f54);
}
.dpt-pill-btn {
  background: var(--rvs-bg-sub, #eff4f1);
  border: 1px solid var(--rvs-border, #d6e1db);
  color: var(--rvs-text-main, #253830);
  padding: 5px 12px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
}
.dpt-pill-btn:hover,
.dpt-pill-btn.active {
  background: var(--rvs-accent-soft, #e8f3ee);
  border-color: var(--rvs-accent, #1f6f54);
  color: var(--rvs-accent, #1f6f54);
}
.dpt-back-btn {
  background: var(--rvs-bg-panel, #ffffff);
  border: 1.5px solid var(--rvs-accent, #1f6f54);
  color: var(--rvs-accent, #1f6f54);
  padding: 5px 13px;
  border-radius: 999px;
  font-size: 12.2px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
}
.dpt-back-btn:hover {
  background: var(--rvs-accent-soft, #e8f3ee);
}
.dpt-deep-jumps {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  background: var(--rvs-bg-sub, #eff4f1);
  border: 1px solid var(--rvs-border, #d6e1db);
  padding: 2px 4px;
  border-radius: 999px;
}
.dpt-deep-jumps button {
  border: none;
  background: transparent;
  color: var(--rvs-text-muted, #586d63);
  font-size: 11.8px;
  font-weight: 600;
  padding: 4px 10px;
  border-radius: 999px;
  cursor: pointer;
  white-space: nowrap;
}
.dpt-deep-jumps button:hover {
  color: var(--rvs-text-main, #182a23);
}
.dpt-deep-jumps button.active {
  background: var(--rvs-bg-panel, #ffffff);
  color: var(--rvs-accent, #1f6f54);
  font-weight: 700;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
}

.charts-stage-tierbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
}
.cst-tabs {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px;
  background: var(--rvs-bg-sub, #f4f6f8);
  border: 1px solid var(--rvs-border, #d8e0e8);
  border-radius: 6px;
}
.cst-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: none;
  background: transparent;
  color: var(--rvs-text-muted, #526071);
  padding: 5px 13px;
  border-radius: 4px;
  font-size: 12.5px;
  font-weight: 700;
  cursor: pointer;
}
.cst-tab.active {
  background: var(--rvs-bg-panel, #ffffff);
  color: var(--rvs-accent, #1f6f54);
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.07);
}
.cst-badge {
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  padding: 0 6px;
  border-radius: 999px;
  background: var(--rvs-accent-soft, #e8f3ee);
  color: var(--rvs-accent, #1f6f54);
}

:global(html[data-lab-dark='1']) .sl-studio-shell,
:global(html[data-lab-dark='1']) .sl-subpage-wrap {
  background: var(--rvs-bg-page);
}
:global(html[data-lab-dark='1']) .duo-path-topbar {
  background: var(--rvs-bg-panel);
  border-bottom-color: var(--rvs-border);
}

@media (max-width: 1120px) {
  .duo-path-topbar {
    grid-template-columns: 1fr;
    justify-items: center;
    padding: 8px 14px;
  }
  .dpt-left,
  .dpt-right {
    width: 100%;
    justify-content: space-between;
  }
  .sl-topo-grid,
  .sbs-panes {
    grid-template-columns: 1fr;
  }
}

/* ==================== 无核化程序与干扰原语库 (代码/CFG) & 纯对称存储拓扑样式 ==================== */
.code-lib-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding-bottom: 10px;
  margin-bottom: 12px;
  border-bottom: 1px solid #dce4ec;
}

.clh-tabs {
  display: inline-flex;
  background: #eff4f2;
  border: 1px solid #cbd9d3;
  border-radius: 5px;
  padding: 2px;
  gap: 2px;
}

.clh-tab {
  border: none;
  background: transparent;
  padding: 5px 13px;
  border-radius: 4px;
  font-size: 12.2px;
  font-weight: 600;
  color: #334155;
  cursor: pointer;
}

.clh-tab:hover {
  color: #0f172a;
}

.clh-tab.active {
  background: #ffffff;
  color: var(--rvs-accent, #1e6f5c);
  font-weight: 700;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}

.clh-note {
  font-size: 11.4px;
  color: #64748b;
}

.clh-note code {
  background: #f1f5f9;
  padding: 0 4px;
  border-radius: 3px;
  font-family: 'Consolas', monospace;
  color: #334155;
}

.code-lib-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.clp-toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}

.clp-search {
  flex: 1;
  min-width: 240px;
  max-width: 440px;
  border: 1px solid #cbd5e1;
  border-radius: 4px;
  padding: 5px 10px;
  font-size: 12px;
  background: #ffffff;
  color: #1e293b;
}

.clp-prog-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.clp-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: #f8fafc;
  border: 1px solid #d5dfe8;
  border-radius: 4px;
  padding: 5px 10px;
  font-size: 12px;
  color: #334155;
  cursor: pointer;
}

.clp-pill:hover {
  border-color: var(--rvs-accent, #1e6f5c);
  background: #f2f8f6;
}

.clp-pill.active {
  background: #e7f3ef;
  border-color: var(--rvs-accent, #1e6f5c);
  color: #0f3d32;
}

.clp-pill small {
  font-size: 10.5px;
  color: #64748b;
  background: rgba(255, 255, 255, 0.78);
  padding: 0 5px;
  border-radius: 3px;
}

.clp-meta-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  align-items: center;
  padding: 7px 11px;
  background: #f5f9f7;
  border-left: 3px solid var(--rvs-accent, #1e6f5c);
  border-radius: 3px;
  font-size: 11.8px;
  color: #334155;
}

.clp-meta-strip code {
  font-family: 'Consolas', monospace;
  font-weight: 700;
  color: #0f3d32;
}

.clp-worst-link-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 6px 10px;
  margin-bottom: 8px;
  background: #fdf6f3;
  border: 1px solid #e6c6bb;
  border-left: 3px solid #b85c44;
  border-radius: 3px;
  font-size: 11.5px;
  color: #3f241c;
}
.clp-worst-link-strip code {
  font-family: 'Consolas', monospace;
  font-weight: 700;
  background: #f9ebe6;
  padding: 1px 5px;
  border-radius: 2px;
  color: #8f3722;
}

.csp-act-btn.custom-toggle.active {
  background: #e7f1ee;
  border-color: var(--rvs-accent, #1e6f5c);
  color: var(--rvs-accent, #1e6f5c);
}

.csp-measured-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding: 5px 8px;
  background: #ffffff;
  border: 1px solid #dfe7ef;
  border-radius: 3px;
}

.cmr-title {
  font-size: 11px;
  font-weight: 700;
  color: #475569;
  white-space: nowrap;
}

.cmr-chip {
  padding: 2px 8px;
  font-size: 11px;
  font-weight: 700;
  border-radius: 3px;
  cursor: pointer;
  border: 1px solid #cbd5e1;
  background: #f8fafc;
  color: #1e293b;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.cmr-chip.worst {
  background: #fdf2ee;
  border-color: #e4b6a8;
  color: #963923;
}
.cmr-chip.worst:hover {
  background: #fae4dc;
}
.cmr-chip.jitter {
  background: #fbf5e8;
  border-color: #dec99b;
  color: #7c581e;
}
.cmr-chip.mild {
  background: #ecf6f2;
  border-color: #b7d9cb;
  color: #1f5e4b;
}

.cmr-sel {
  flex: 1 1 250px;
  min-width: 190px;
  max-width: 440px;
  padding: 3px 7px;
  font-size: 11.2px;
  border: 1px solid #cbd5e1;
  border-radius: 3px;
  background: #f8fafc;
  color: #1e293b;
}

.cmr-icon-btn {
  padding: 2px 7px;
  border: 1px solid #cbd5e1;
  border-radius: 3px;
  background: #ffffff;
  color: #334155;
  font-size: 12px;
  cursor: pointer;
}
.cmr-link-btn {
  border: none;
  background: transparent;
  color: var(--rvs-accent, #1e6f5c);
  font-size: 11.2px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
}
.cmr-link-btn:hover {
  text-decoration: underline;
}

.csp-snap-strip {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
}
.csp-snap-pill {
  display: inline-flex;
  align-items: center;
  border: 1px solid #bdd4cb;
  background: #eef6f3;
  border-radius: 3px;
  overflow: hidden;
}
.csp-snap-pill .ssp-main {
  border: none;
  background: transparent;
  padding: 2px 7px;
  font-size: 11px;
  font-weight: 700;
  color: #164e3f;
  cursor: pointer;
}
.csp-snap-pill .ssp-del {
  border: none;
  border-left: 1px solid #bdd4cb;
  background: transparent;
  padding: 2px 5px;
  font-size: 11px;
  color: #64748b;
  cursor: pointer;
}
.csp-snap-pill .ssp-del:hover {
  background: #f8e4e0;
  color: #991b1b;
}

.csp-custom-drawer {
  background: #ffffff;
  border: 1px solid #c6d5e2;
  border-radius: 4px;
  padding: 9px 11px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.scd-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 11.6px;
  color: #0f172a;
}
.scd-toggles {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.scd-chk {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11.2px;
  color: #334155;
  cursor: pointer;
}
.scd-chk.axis-name {
  min-width: 126px;
}
.scd-close-btn {
  padding: 2px 8px;
  border: 1px solid #cbd5e1;
  border-radius: 3px;
  background: #f8fafc;
  font-size: 11px;
  cursor: pointer;
}
.scd-axis-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.scd-axis-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 5px 8px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 3px;
}
.scd-sub {
  font-size: 10.6px;
  font-weight: 700;
  color: #64748b;
}
.scd-range-inputs {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.scd-num {
  width: 68px;
  padding: 3px 5px;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  font-family: 'Consolas', monospace;
  font-size: 11.2px;
}
.scd-num.sm {
  width: 52px;
}
.scd-sel {
  padding: 3px 5px;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  font-size: 11px;
  background: #ffffff;
}
.scd-discrete-inputs {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex: 1 1 260px;
}
.scd-txt {
  flex: 1 1 180px;
  padding: 3px 7px;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  font-size: 11.2px;
}
.scd-mini-btn {
  padding: 3px 8px;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  background: #ffffff;
  color: #334155;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
}
.scd-mini-btn.accent {
  background: #eaf4f0;
  border-color: #a9cfc0;
  color: var(--rvs-accent, #1e6f5c);
}
.scd-mini-btn.accent:hover {
  background: var(--rvs-accent, #1e6f5c);
  color: #ffffff;
}
.scd-footer {
  padding-top: 5px;
  border-top: 1px dashed #dce4ec;
}
.scd-snap-maker {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 11.2px;
  color: #334155;
}
.csp-pin-btn {
  padding: 3px 6px;
  border: 1px solid #cbd5e1;
  border-radius: 3px;
  background: #ffffff;
  color: var(--rvs-accent, #1e6f5c);
  font-weight: 800;
  font-size: 12px;
  cursor: pointer;
  flex-shrink: 0;
}
.csp-pin-btn:hover {
  background: var(--rvs-accent, #1e6f5c);
  color: #ffffff;
}
.csp-range-bar {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-top: 2px;
}
.csp-range-bar button {
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #334155;
  font-size: 9.5px;
  padding: 1px 5px;
  border-radius: 2px;
  cursor: pointer;
}
.csp-range-bar input[type='range'] {
  flex: 1;
  height: 4px;
  accent-color: var(--rvs-accent, #1e6f5c);
}

.clp-synth-params {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 9px 12px;
  background: #f8fafc;
  border: 1px solid #dce4ec;
  border-left: 3px solid var(--rvs-accent, #1e6f5c);
  border-radius: 4px;
  font-size: 11.8px;
  margin-bottom: 10px;
}

.csp-top-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.csp-lbl {
  font-weight: 700;
  color: #1e293b;
}

.csp-live-pill {
  font-size: 11px;
  font-weight: 700;
  color: var(--rvs-accent, #1e6f5c);
  background: #eaf4f0;
  border: 1px solid #bddbce;
  padding: 2px 8px;
  border-radius: 3px;
}

.csp-act-group {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-left: auto;
}

.csp-act-btn {
  padding: 3px 9px;
  font-size: 11.2px;
  font-weight: 700;
  border-radius: 3px;
  cursor: pointer;
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #1e293b;
}

.csp-act-btn.reset {
  background: #f7f1e6;
  border-color: #d8c29d;
  color: #7a5625;
}
.csp-act-btn.reset:hover {
  background: #efe2cb;
}

.csp-act-btn.apply {
  background: var(--rvs-accent, #1e6f5c);
  border-color: var(--rvs-accent, #1e6f5c);
  color: #ffffff;
}
.csp-act-btn.apply:hover {
  opacity: 0.92;
}

.csp-controls-grid {
  display: grid;
  grid-template-columns: minmax(215px, 1.35fr) minmax(225px, 1.45fr) minmax(180px, 1.15fr) minmax(145px, 0.85fr) minmax(135px, 0.8fr);
  gap: 8px 10px;
  align-items: end;
}

@media (max-width: 1180px) {
  .csp-controls-grid {
    grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  }
}

.csp-field {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  color: #475569;
}

.csp-f-title {
  font-size: 11px;
  font-weight: 700;
  color: #334155;
  white-space: nowrap;
}

.csp-f-title em {
  font-style: normal;
  font-weight: 500;
  color: #64748b;
  font-family: 'Consolas', monospace;
  font-size: 10.2px;
}

.csp-combo {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
}

.csp-combo .clp-sel {
  flex: 1 1 0;
  min-width: 0;
}

.clp-sel {
  border: 1px solid #cbd5e1;
  border-radius: 3px;
  background: #ffffff;
  padding: 4px 6px;
  font-size: 11.5px;
  font-weight: 600;
  color: #0f172a;
  width: 100%;
}

.clp-num-inp {
  width: 70px;
  flex: 0 0 auto;
  border: 1px solid #cbd5e1;
  border-radius: 3px;
  background: #ffffff;
  padding: 4px 6px;
  font-size: 11.5px;
  font-weight: 700;
  color: #0f172a;
  font-variant-numeric: tabular-nums;
}

.clp-num-inp.narrow {
  width: 54px;
}

.csp-unit {
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  color: #64748b;
  white-space: nowrap;
}

.hw-pattern-note {
  padding: 7px 11px;
  background: #f4f8f6;
  border-left: 3px solid var(--rvs-accent, #1e6f5c);
  border-radius: 3px;
  font-size: 11.8px;
  color: #334155;
  margin-bottom: 6px;
}

.topo-act-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 10px;
  font-size: 11.5px;
  font-weight: 700;
  color: #0f3d32;
  background: #eef6f3;
  border: 1px solid #b8d8cc;
  border-radius: 4px;
  cursor: pointer;
  transition: all 0.14s ease;
}
.topo-act-btn:hover:not(:disabled) {
  background: #dff0ea;
  border-color: var(--rvs-accent, #1e6f5c);
}
.topo-act-btn.primary {
  background: var(--rvs-accent, #1e6f5c);
  border-color: var(--rvs-accent, #1e6f5c);
  color: #ffffff;
}
.topo-act-btn.muted {
  background: #ffffff;
  border-color: #cbd5e1;
  color: #475569;
}
.topo-act-btn.muted.active {
  background: #eef6f3;
  border-color: var(--rvs-accent, #1e6f5c);
  color: #0f3d32;
}
.topo-act-btn:disabled {
  opacity: 0.52;
  cursor: not-allowed;
}

.topo-autofill-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding: 8px 12px;
  margin-bottom: 8px;
  background: linear-gradient(90deg, #f3f9f6 0%, #f8fafc 100%);
  border: 1px solid #cfe2da;
  border-radius: 4px;
}
.tab-main {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 12px;
  color: #1e293b;
}
.tab-chip-title {
  padding: 2px 8px;
  border-radius: 3px;
  background: var(--rvs-accent, #1e6f5c);
  color: #ffffff;
  font-size: 11.2px;
  font-weight: 700;
}
.tab-soc-summary {
  color: #334155;
}
.tab-badges {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.topo-prov-pill,
.topo-prov-tag {
  display: inline-block;
  font-size: 10.4px;
  font-weight: 700;
  padding: 1.5px 6px;
  border-radius: 3px;
  line-height: 1.35;
}
.topo-prov-tag {
  margin-top: 4px;
}
.prov-probed {
  background: #e6f5ef;
  color: #14634f;
  border: 1px solid #b5decb;
}
.prov-datasheet {
  background: #eaf1f8;
  color: #264b66;
  border: 1px solid #c3d7ea;
}
.prov-override {
  background: #fbf1e6;
  color: #8a4f21;
  border: 1px solid #e7c9a9;
}
.prov-default {
  background: #f1f5f9;
  color: #64748b;
  border: 1px solid #cbd5e1;
}

.topo-candidates-strip {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding: 6px 10px;
  margin-bottom: 8px;
  background: #f8fafc;
  border: 1px dashed #b8cbd8;
  border-radius: 4px;
  font-size: 11.5px;
}
.tcs-lbl {
  font-weight: 700;
  color: #334155;
}
.tcs-chip {
  padding: 3px 9px;
  font-size: 11.3px;
  font-weight: 600;
  border: 1px solid #cbd5e1;
  border-radius: 999px;
  background: #ffffff;
  color: #334155;
  cursor: pointer;
}
.tcs-chip.active {
  background: #e8f4f0;
  border-color: var(--rvs-accent, #1e6f5c);
  color: #0f3d32;
  font-weight: 700;
}

.topo-override-drawer {
  padding: 10px 12px;
  margin-bottom: 10px;
  background: #fbfcfd;
  border: 1px solid #cbd5e1;
  border-radius: 4px;
}
.tod-hd {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
  font-size: 12px;
  color: #0f172a;
}
.tod-sub {
  font-size: 11px;
  color: #64748b;
}
.tod-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 8px 10px;
  margin-bottom: 10px;
}
.tod-grid label {
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 11px;
  font-weight: 600;
  color: #475569;
}
.tod-grid input,
.tod-grid select {
  padding: 4px 6px;
  font-size: 11.5px;
  border: 1px solid #cbd5e1;
  border-radius: 3px;
  background: #ffffff;
  color: #0f172a;
}
.tod-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
</style>
