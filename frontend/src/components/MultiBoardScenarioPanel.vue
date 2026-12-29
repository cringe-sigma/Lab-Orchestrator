<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  contentionApi,
  type BoardData,
  type CProgramLibraryItem,
  type CoreInterfererSpec,
  type MultiBoardBgMode,
  type MultiBoardLinkSpec,
  type MultiBoardRunResponse,
  type MultiBoardScenarioTemplate,
  type MultiBoardStageResult,
  type MultiBoardStageSpec,
  type MultiBoardWorstSearchOption,
  type PublicDatasetMeta,
} from '../api/client'

const props = defineProps<{
  boards: BoardData[]
  defaultBoardId?: number
  programs?: CProgramLibraryItem[]
}>()

const router = useRouter()
const scenarios = ref<MultiBoardScenarioTemplate[]>([])
const publicDatasets = ref<PublicDatasetMeta[]>([])
const worstSearchOptions = ref<MultiBoardWorstSearchOption[]>([])
const activeScenarioKey = ref<string>('autoware_slam_pipeline')

const editableDeadlineMs = ref<number>(50)
const editableRounds = ref<number>(3)
const stages = ref<MultiBoardStageSpec[]>([])
const links = ref<MultiBoardLinkSpec[]>([])
const selectedStageId = ref<string>('')

const running = ref(false)
const comparingDual = ref(false)
const calibratingWorkload = ref(false)
const showBudgetCalibBar = ref(false)
const budgetRuleMode = ref<'crit_tiered' | 'uniform_k'>('crit_tiered')
const uniformBudgetFactor = ref<number>(1.65)
const targetSoloBudgetPct = ref<number>(55)
const calibNotice = ref('')
const errorMsg = ref('')
const runResult = ref<MultiBoardRunResponse | null>(null)
const dualCompare = ref<{
  realApps: MultiBoardRunResponse
  worstSearch: MultiBoardRunResponse
} | null>(null)

const showDatasetsDrawer = ref(false)
type MbViewLayer = 'topology' | 'gantt' | 'table'
const mbViewLayer = ref<MbViewLayer>('topology')
const pinnedMbLayers = ref<MbViewLayer[]>([])

function isMbLayerPinned(k: MbViewLayer): boolean {
  return pinnedMbLayers.value.includes(k)
}

function togglePinMbLayer(k: MbViewLayer) {
  const idx = pinnedMbLayers.value.indexOf(k)
  if (idx >= 0) pinnedMbLayers.value.splice(idx, 1)
  else pinnedMbLayers.value.push(k)
}

const onlineBoards = computed(() =>
  (props.boards || []).filter((b) => b.status === 'online' || b.status === 'busy'),
)

const PROG_SHORT_CN: Record<string, string> = {
  idle: '空闲隔离',
  'builtin:disparity_sad': '双目视差滑窗',
  'builtin:stencil_conv2d': '二维图像卷积',
  'builtin:kalman_gemm': '状态矩阵乘法',
  'builtin:fft_butterfly': 'FFT频谱变换',
  'builtin:bfs_csr_traverse': '稀疏图广度遍历',
  'builtin:btree_cursor_scan': 'B树索引查找',
  'builtin:hash_page_probe': '跨页哈希探测',
  'builtin:wal_page_commit': '日志页批量拷贝',
  'builtin:lz_ring_compress': '环形缓冲压缩',
  'builtin:packet_dma_stream': '传感器数据流',
}

const PRIM_SHORT_CN: Record<string, string> = {
  cache: '缓存写',
  memory: '主存流',
  row_buffer: '跨行冲突',
  tlb: 'TLB跨页',
  ss_ptr_chase: '随机指针',
  bus_coherency: '原子总线',
  asm_micro: '微架构指令',
}

function progShortTitle(progKey: string): string {
  if (!progKey || progKey === 'idle') return '空闲隔离'
  const found = (props.programs || []).find((p) => p.key === progKey)
  if (found) return found.name.split(' ')[0]
  return PROG_SHORT_CN[progKey] || progKey.replace('builtin:', '')
}

function progCompactChip(progKey: string): string {
  const full = progShortTitle(progKey)
  return full.length > 5 ? full.slice(0, 5) : full
}

const allProgOptions = computed(() => {
  const list = props.programs || []
  if (list.length) return list
  return [
    { key: 'builtin:disparity_sad', name: '双目视差滑窗计算', is_builtin: true },
    { key: 'builtin:stencil_conv2d', name: '二维图像卷积滤波', is_builtin: true },
    { key: 'builtin:kalman_gemm', name: '状态估计矩阵乘法', is_builtin: true },
    { key: 'builtin:fft_butterfly', name: 'FFT频谱蝶形变换', is_builtin: true },
    { key: 'builtin:bfs_csr_traverse', name: '稀疏图广度遍历', is_builtin: true },
    { key: 'builtin:btree_cursor_scan', name: 'B树索引随机查找', is_builtin: true },
    { key: 'builtin:hash_page_probe', name: '跨页哈希表随机探测', is_builtin: true },
    { key: 'builtin:wal_page_commit', name: '日志页批量内存拷贝', is_builtin: true },
    { key: 'builtin:lz_ring_compress', name: '环形缓冲滑动压缩', is_builtin: true },
    { key: 'builtin:packet_dma_stream', name: '传感器连续数据流合成', is_builtin: true },
  ] as CProgramLibraryItem[]
})

const autotuneJobOptions = computed(() =>
  worstSearchOptions.value.filter((o) => o.source_type === 'autotune_job'),
)
const archEnvelopeOptions = computed(() =>
  worstSearchOptions.value.filter((o) => o.source_type !== 'autotune_job'),
)

const currentScenarioTpl = computed(
  () => scenarios.value.find((s) => s.key === activeScenarioKey.value) || scenarios.value[0] || null,
)

/**
 * 为指定节点与 C0 受测程序自动匹配最佳的「最坏干扰搜索」结果：
 * 优先选同一开发板且对该 C0 程序实测减速比最高的 AutoTune 候选；若无则选全局最高减速比候选
 */
function pickBestWorstOptionForStage(
  boardId: number | null | undefined,
  progKey: string,
): MultiBoardWorstSearchOption | null {
  const opts = worstSearchOptions.value
  if (!opts.length) return null
  const jobOpts = opts.filter((o) => o.source_type === 'autotune_job')
  const pool = jobOpts.length > 0 ? jobOpts : opts

  let best = pool[0]
  let bestScore = -1
  for (const cand of pool) {
    const boardBonus = boardId && cand.board_id === boardId ? 10 : 0
    const progIf = cand.per_program_slowdown?.[progKey]
    const ifScore = progIf ? progIf * 2.0 : cand.geo_slowdown
    const total = boardBonus + ifScore
    if (total > bestScore) {
      bestScore = total
      best = cand
    }
  }
  return best
}

function applyWorstOptionToStage(st: MultiBoardStageSpec, opt: MultiBoardWorstSearchOption | null) {
  if (!opt) return
  st.selected_worst_opt_id = opt.option_id
  st.bg_interferers = opt.interferers.map((c) => ({ ...c }))
  const progSpecIf = opt.per_program_slowdown?.[st.prog_key]
  st.bg_search_label = progSpecIf
    ? `${opt.short_tag.split(' (')[0]} (${progSpecIf.toFixed(2)}×)`
    : opt.short_tag
}

function normalizeStageOnLoad(st: MultiBoardStageSpec, boardId: number | null): MultiBoardStageSpec {
  const reals = [...(st.bg_real_progs || ['builtin:stencil_conv2d', 'builtin:packet_dma_stream', 'idle'])]
  while (reals.length < 3) reals.push('idle')
  const copy: MultiBoardStageSpec = {
    ...st,
    board_id: boardId,
    bg_mode: (st.bg_mode === 'worst_search' ? 'worst_search' : 'real_apps') as MultiBoardBgMode,
    bg_real_progs: reals.slice(0, 3),
    bg_interferers: (st.bg_interferers || []).map((c) => ({ ...c })),
    bg_search_label: st.bg_search_label || '最坏干扰搜索',
  }
  const bestOpt = pickBestWorstOptionForStage(boardId, copy.prog_key)
  if (bestOpt) {
    applyWorstOptionToStage(copy, bestOpt)
  }
  return copy
}

function loadScenarioTemplate(tpl: MultiBoardScenarioTemplate, autoBindOnline = true) {
  activeScenarioKey.value = tpl.key
  editableDeadlineMs.value = tpl.e2e_deadline_ms
  dualCompare.value = null
  calibNotice.value = ''
  const online = onlineBoards.value
  stages.value = tpl.stages.map((st, idx) => {
    const bId = autoBindOnline && online.length > 0 ? online[idx % online.length].id : null
    return normalizeStageOnLoad(st, bId)
  })
  links.value = tpl.links.map((lk) => ({ ...lk }))
  selectedStageId.value = stages.value[0]?.stage_id || ''
  triggerRun(false)
}

// 当前整条链路的模式分布状态（全真实应用 / 全最坏搜索 / 节点混搭）
const globalPipelineModeState = computed<'all_real' | 'all_worst' | 'mixed'>(() => {
  if (!stages.value.length) return 'all_real'
  const allReal = stages.value.every((s) => (s.bg_mode || 'real_apps') === 'real_apps')
  if (allReal) return 'all_real'
  const allWorst = stages.value.every((s) => s.bg_mode === 'worst_search')
  if (allWorst) return 'all_worst'
  return 'mixed'
})

function setPipelineBgStrategy(strategy: 'all_real' | 'all_worst' | 'mixed_by_crit') {
  for (const st of stages.value) {
    if (strategy === 'all_real') {
      st.bg_mode = 'real_apps'
    } else if (strategy === 'all_worst') {
      st.bg_mode = 'worst_search'
      if (!st.selected_worst_opt_id) {
        applyWorstOptionToStage(st, pickBestWorstOptionForStage(st.board_id, st.prog_key))
      }
    } else {
      // 按安全关键级混搭：高安全隔离控制节点 (ASIL-D) 保持真实轻载/隔离，共享感知/座舱节点注入最坏搜索包络
      st.bg_mode = st.criticality === 'ASIL-D' ? 'real_apps' : 'worst_search'
      if (st.bg_mode === 'worst_search' && !st.selected_worst_opt_id) {
        applyWorstOptionToStage(st, pickBestWorstOptionForStage(st.board_id, st.prog_key))
      }
    }
  }
  triggerRun(false)
}

function switchStageBgMode(st: MultiBoardStageSpec, mode: MultiBoardBgMode) {
  st.bg_mode = mode
  if (mode === 'worst_search' && !st.selected_worst_opt_id) {
    applyWorstOptionToStage(st, pickBestWorstOptionForStage(st.board_id, st.prog_key))
  }
  triggerRun(false)
}

function onSelectWorstOption(st: MultiBoardStageSpec, optId: string) {
  const found = worstSearchOptions.value.find((o) => o.option_id === optId) || null
  if (found) {
    applyWorstOptionToStage(st, found)
    triggerRun(false)
  }
}

function autoMatchStageWorstOption(st: MultiBoardStageSpec) {
  const best = pickBestWorstOptionForStage(st.board_id, st.prog_key)
  if (best) {
    applyWorstOptionToStage(st, best)
    triggerRun(false)
  }
}

function resetStageDefaultRealApps(st: MultiBoardStageSpec) {
  const tplStage = currentScenarioTpl.value?.stages.find((x) => x.stage_id === st.stage_id)
  const defs = tplStage?.bg_real_progs || ['builtin:stencil_conv2d', 'builtin:packet_dma_stream', 'idle']
  st.bg_real_progs = [defs[0] || 'idle', defs[1] || 'idle', defs[2] || 'idle']
  triggerRun(false)
}

function setStageAllBgIdle(st: MultiBoardStageSpec) {
  st.bg_real_progs = ['idle', 'idle', 'idle']
  triggerRun(false)
}

function bindAllStagesToOnlineBoards() {
  const online = onlineBoards.value
  if (!online.length) {
    errorMsg.value = '当前无在线物理开发板，已保持公开数据集孪生模式。'
    return
  }
  stages.value = stages.value.map((st, idx) => ({
    ...st,
    board_id: online[idx % online.length].id,
  }))
}

function setAllStagesDatasetTwin() {
  stages.value = stages.value.map((st) => ({ ...st, board_id: null }))
  triggerRun(false)
}

async function triggerRun(usePhysicalBoards: boolean) {
  if (!stages.value.length) return
  errorMsg.value = ''
  running.value = true
  try {
    const payloadStages = stages.value.map((st) => ({
      ...st,
      board_id: usePhysicalBoards ? st.board_id || null : null,
    }))
    const { data } = await contentionApi.runMultiBoardScenario({
      scenario_key: activeScenarioKey.value,
      scenario_name: currentScenarioTpl.value?.name || '',
      topology_kind: currentScenarioTpl.value?.topology_kind || 'pipeline',
      e2e_deadline_ms: editableDeadlineMs.value,
      rounds: editableRounds.value,
      stages: payloadStages,
      links: links.value,
    })
    runResult.value = data
  } catch (err: any) {
    errorMsg.value = err?.response?.data?.detail || err?.message || '多板场景调度执行失败'
  } finally {
    running.value = false
  }
}

/**
 * 一键同屏对照：对比当前拓扑在『全节点固定真实应用组』与『全节点最坏干扰搜索上界』下的端到端时延差异
 */
async function runDualModeComparison(usePhysicalBoards = false) {
  if (!stages.value.length) return
  errorMsg.value = ''
  comparingDual.value = true
  try {
    const realStages = stages.value.map((st) => ({
      ...st,
      board_id: usePhysicalBoards ? st.board_id || null : null,
      bg_mode: 'real_apps' as MultiBoardBgMode,
    }))
    const worstStages = stages.value.map((st) => {
      const clone: MultiBoardStageSpec = {
        ...st,
        board_id: usePhysicalBoards ? st.board_id || null : null,
        bg_mode: 'worst_search' as MultiBoardBgMode,
      }
      if (!clone.bg_interferers?.length) {
        applyWorstOptionToStage(clone, pickBestWorstOptionForStage(st.board_id, st.prog_key))
      }
      return clone
    })

    const basePayload = {
      scenario_key: activeScenarioKey.value,
      scenario_name: currentScenarioTpl.value?.name || '',
      topology_kind: currentScenarioTpl.value?.topology_kind || 'pipeline',
      e2e_deadline_ms: editableDeadlineMs.value,
      rounds: editableRounds.value,
      links: links.value,
    }

    // 若走物理板卡则顺序执行两次以防同一块板并发争抢互斥锁；孪生推演则直接并行秒回
    if (usePhysicalBoards && stages.value.some((s) => s.board_id)) {
      const r1 = await contentionApi.runMultiBoardScenario({ ...basePayload, stages: realStages })
      const r2 = await contentionApi.runMultiBoardScenario({ ...basePayload, stages: worstStages })
      dualCompare.value = { realApps: r1.data, worstSearch: r2.data }
    } else {
      const [r1, r2] = await Promise.all([
        contentionApi.runMultiBoardScenario({ ...basePayload, stages: realStages }),
        contentionApi.runMultiBoardScenario({ ...basePayload, stages: worstStages }),
      ])
      dualCompare.value = { realApps: r1.data, worstSearch: r2.data }
    }
  } catch (err: any) {
    errorMsg.value = err?.response?.data?.detail || err?.message || '双模式对比执行失败'
  } finally {
    comparingDual.value = false
  }
}

const activeStageEdit = computed(
  () => stages.value.find((s) => s.stage_id === selectedStageId.value) || stages.value[0] || null,
)

/**
 * 按节点混合关键级返回推荐安全裕度倍数（Solo -> 阶段预算）
 */
function stageHeadroomFactor(st: MultiBoardStageSpec): number {
  if (budgetRuleMode.value === 'uniform_k') {
    return Math.max(1.1, Math.min(5.0, Number(uniformBudgetFactor.value) || 1.65))
  }
  if (st.criticality === 'ASIL-D') return 1.35
  if (st.criticality === 'ASIL-B') return 1.75
  return 2.1
}

/**
 * 基于当前 DAG 拓扑（串行流水线或分支汇聚）由各阶段预算 + 板间通信耗时汇总端到端总时限
 */
function computeCriticalPathBudgetSum(
  stageList: MultiBoardStageSpec[],
  linkList: MultiBoardLinkSpec[],
): number {
  const incoming = new Map<string, MultiBoardLinkSpec[]>()
  for (const st of stageList) incoming.set(st.stage_id, [])
  for (const lk of linkList) {
    if (incoming.has(lk.to_stage)) incoming.get(lk.to_stage)!.push(lk)
  }
  const finish = new Map<string, number>()
  for (const st of stageList) {
    const inc = incoming.get(st.stage_id) || []
    const start = inc.length
      ? Math.max(...inc.map((lk) => (finish.get(lk.from_stage) || 0) + (Number(lk.ipc_ms) || 0)))
      : 0
    finish.set(st.stage_id, start + Math.max(0.1, Number(st.stage_budget_ms) || 0))
  }
  const maxEnd = finish.size ? Math.max(...Array.from(finish.values())) : 10
  return Number((maxEnd * 1.03).toFixed(1))
}

function applyBudgetsToResponse(resp: MultiBoardRunResponse | null) {
  if (!resp) return
  const dl = Math.max(0.5, Number(editableDeadlineMs.value) || resp.e2e_deadline_ms)
  resp.e2e_deadline_ms = dl
  for (const sr of resp.stages) {
    const cfg = stages.value.find((x) => x.stage_id === sr.stage_id)
    if (cfg) {
      const b = Math.max(0.1, Number(cfg.stage_budget_ms) || sr.stage_budget_ms)
      sr.stage_budget_ms = b
      sr.budget_met = sr.hwm_ms <= b
    }
  }
  resp.e2e_slack_ms = Number((dl - resp.e2e_hwm_ms).toFixed(3))
  resp.deadline_met = resp.e2e_slack_ms >= 0
}

/**
 * 手改阶段预算或总截止期时，0ms 本地同步刷新达标判定、甘特图红线与双模式余量（无需重跑板卡编译）
 */
function syncResultBudgetsInPlace() {
  applyBudgetsToResponse(runResult.value)
  if (dualCompare.value) {
    applyBudgetsToResponse(dualCompare.value.realApps)
    applyBudgetsToResponse(dualCompare.value.worstSearch)
  }
}

function syncDeadlineFromStageBudgets() {
  editableDeadlineMs.value = computeCriticalPathBudgetSum(stages.value, links.value)
  syncResultBudgetsInPlace()
  calibNotice.value = `已按各节点阶段预算与板间通信关键路径汇总更新总时限 = ${editableDeadlineMs.value} ms`
}

/**
 * 能力 1：按单核基线 Solo 自动标定阶段预算与端到端总时限
 * - ensurePhysicalFirst=true 时若绑定了物理板且尚未实测，先自动执行一次真机测量再按真机 Solo 标定
 */
async function calibrateBudgetsFromSolo(ensurePhysicalFirst = false, onlyStageId = '') {
  if (!stages.value.length) return
  const targetStages = onlyStageId
    ? stages.value.filter((s) => s.stage_id === onlyStageId)
    : stages.value
  const needLiveMeasure =
    ensurePhysicalFirst &&
    targetStages.some(
      (s) => Boolean(s.board_id) && stageResultMap.value.get(s.stage_id)?.exec_source !== 'live_board',
    )
  if (needLiveMeasure) {
    await triggerRun(true)
    if (errorMsg.value) return
  }

  const parts: string[] = []
  for (const st of targetStages) {
    const res = stageResultMap.value.get(st.stage_id)
    const solo = res ? res.solo_ms : st.ref_solo_ms
    const factor = stageHeadroomFactor(st)
    const nextBudget = Number(Math.max(0.2, solo * factor).toFixed(2))
    st.stage_budget_ms = nextBudget
    parts.push(`${st.stage_id}: Solo ${solo.toFixed(2)}ms × ${factor.toFixed(2)} → ${nextBudget}ms`)
  }
  editableDeadlineMs.value = computeCriticalPathBudgetSum(stages.value, links.value)
  syncResultBudgetsInPlace()
  calibNotice.value = `已按单核 Solo 标定预算（${parts.join(' · ')}），总时限 = ${editableDeadlineMs.value} ms`
}

/**
 * 能力 2：固定（或手填）阶段预算，反向自动校准开发板单帧循环迭代次数 iterations，
 * 使真机（或孪生）单核 Solo 耗时落在「阶段预算 × 目标占比（默认 55%）」的真实帧耗时量级
 */
async function calibrateIterationsToMatchBudget(onlyStageId = '') {
  if (!stages.value.length) return
  errorMsg.value = ''
  calibratingWorkload.value = true
  try {
    const targetStages = onlyStageId
      ? stages.value.filter((s) => s.stage_id === onlyStageId)
      : stages.value
    const hasAnyBoundBoard = stages.value.some((s) => Boolean(s.board_id))

    // 若目标节点绑定了物理开发板但尚未拿到真机 live_board 耗时，先做一次 2 轮快速真机探针获取每轮单核耗时
    const missingLive = targetStages.some(
      (s) => Boolean(s.board_id) && stageResultMap.value.get(s.stage_id)?.exec_source !== 'live_board',
    )
    if (missingLive) {
      const probeStages = stages.value.map((st) => ({
        ...st,
        board_id: st.board_id || null,
      }))
      const { data: probeData } = await contentionApi.runMultiBoardScenario({
        scenario_key: activeScenarioKey.value,
        scenario_name: currentScenarioTpl.value?.name || '',
        topology_kind: currentScenarioTpl.value?.topology_kind || 'pipeline',
        e2e_deadline_ms: editableDeadlineMs.value,
        rounds: 2,
        stages: probeStages,
        links: links.value,
      })
      runResult.value = probeData
    }

    const ratio = Math.max(20, Math.min(90, Number(targetSoloBudgetPct.value) || 55)) / 100
    const summaryParts: string[] = []
    for (const st of targetStages) {
      const curRes = stageResultMap.value.get(st.stage_id)
      const curSolo = curRes ? curRes.solo_ms : st.ref_solo_ms
      const curIters = Math.max(1, Number(st.iterations) || 2)
      const msPerIter = Math.max(0.015, curSolo / curIters)
      const targetSoloMs = Math.max(0.2, (Number(st.stage_budget_ms) || 10) * ratio)
      const nextIters = Math.max(1, Math.min(500, Math.round(targetSoloMs / msPerIter)))
      st.iterations = nextIters
      summaryParts.push(`${st.stage_id}: ${curIters}→${nextIters}轮 (目标Solo≈${targetSoloMs.toFixed(1)}ms)`)
    }

    await triggerRun(hasAnyBoundBoard)
    calibNotice.value = `已按预算 ${(ratio * 100).toFixed(0)}% 反推校准单帧负载并完成重测（${summaryParts.join(' · ')}）`
  } catch (err: any) {
    errorMsg.value = err?.response?.data?.detail || err?.message || '反推校准单帧迭代数失败'
  } finally {
    calibratingWorkload.value = false
  }
}

function resetTemplateBudgetsAndIters() {
  const tpl = currentScenarioTpl.value
  if (!tpl) return
  editableDeadlineMs.value = tpl.e2e_deadline_ms
  for (const st of stages.value) {
    const tSt = tpl.stages.find((x) => x.stage_id === st.stage_id)
    if (tSt) {
      st.stage_budget_ms = tSt.stage_budget_ms
      st.iterations = tSt.iterations
      st.working_set_kb = tSt.working_set_kb
    }
  }
  calibNotice.value = '已恢复场景模板默认阶段预算、端到端总时限与单帧迭代次数'
  triggerRun(false)
}

function onStageIterationsEdited() {
  const hasLive = runResult.value?.stages?.some((r) => r.exec_source === 'live_board')
  if (!hasLive) {
    triggerRun(false)
  } else {
    calibNotice.value = '已修改单帧迭代轮数，点击右上「▶ 执行多板协同实测」即可按新负载量在开发板上重测'
  }
}

function formatInterfererChip(c: CoreInterfererSpec): string {
  if (!c.enabled) return `C${c.core_id}: 空闲隔离`
  const pName = PRIM_SHORT_CN[c.primitive] || c.primitive
  const ws =
    c.working_set_kb >= 1024 && c.working_set_kb % 1024 === 0
      ? `${c.working_set_kb / 1024}MiB`
      : `${c.working_set_kb}KiB`
  const md = c.access_mode === 'write' ? '写' : c.access_mode === 'rmw' ? '读写' : '读'
  return `C${c.core_id}: ${pName} (${ws} · ${c.stride_bytes}B · ${md})`
}

function stageCoreChipLabels(st: MultiBoardStageSpec, res: MultiBoardStageResult | null): Array<{ label: string; idle: boolean }> {
  if (res?.bg_core_labels?.length === 3 && res.bg_mode === st.bg_mode) {
    return res.bg_core_labels.map((lbl) => ({
      label: lbl.length > 5 ? lbl.slice(0, 5) : lbl,
      idle: lbl === '空闲隔离' || lbl === '空闲',
    }))
  }
  if ((st.bg_mode || 'real_apps') === 'real_apps') {
    const reals = st.bg_real_progs || ['idle', 'idle', 'idle']
    return [0, 1, 2].map((i) => {
      const pk = reals[i] || 'idle'
      return {
        label: pk === 'idle' ? '空闲隔离' : progCompactChip(pk),
        idle: pk === 'idle',
      }
    })
  }
  const ifs = st.bg_interferers || []
  return [1, 2, 3].map((cid) => {
    const found = ifs.find((x) => Number(x.core_id) === cid)
    if (!found || !found.enabled) return { label: '空闲隔离', idle: true }
    const pName = PRIM_SHORT_CN[found.primitive] || found.primitive
    const wsLabel =
      found.working_set_kb >= 1024 && found.working_set_kb % 1024 === 0
        ? `${found.working_set_kb / 1024}M`
        : `${found.working_set_kb}K`
    return { label: `${pName}${wsLabel}`, idle: false }
  })
}

const stageResultMap = computed(() => {
  const m = new Map<string, MultiBoardStageResult>()
  for (const r of runResult.value?.stages || []) {
    m.set(r.stage_id, r)
  }
  return m
})

// ==================== 1. SVG 多板硬件与因果链 DAG 几何布局 ====================
interface DagNodeBox {
  st: MultiBoardStageSpec
  res: MultiBoardStageResult | null
  x: number
  y: number
  w: number
  h: number
  boardLabel: string
  isLive: boolean
  isBottleneck: boolean
  isWorstMode: boolean
  bgCores: Array<{ label: string; idle: boolean }>
  soloPct: number
  netPct: number
}

interface DagEdgeArrow {
  lk: MultiBoardLinkSpec
  d: string
  mx: number
  my: number
}

const dagScene = computed(() => {
  const list = stages.value
  const isForkJoin = currentScenarioTpl.value?.topology_kind === 'fork_join' && list.length >= 3
  const W = 1040
  const H = isForkJoin ? 266 : 200
  const nodeW = isForkJoin ? 264 : 258
  const nodeH = isForkJoin ? 108 : 140

  const coords: Array<{ x: number; y: number }> = isForkJoin
    ? [
        { x: 46, y: 16 },
        { x: 46, y: 140 },
        { x: 598, y: 78 },
      ]
    : [
        { x: 12, y: 30 },
        { x: 391, y: 30 },
        { x: 770, y: 30 },
      ]

  const nodes: DagNodeBox[] = list.slice(0, 3).map((st, idx) => {
    const pos = coords[idx] || { x: 24 + idx * 320, y: 30 }
    const res = stageResultMap.value.get(st.stage_id) || null
    const bFound = st.board_id ? props.boards.find((b) => b.id === st.board_id) : null
    const solo = res ? res.solo_ms : st.ref_solo_ms
    const net = res ? res.net_delay_ms : Math.max(0, st.ref_corun_ms - st.ref_solo_ms)
    const denom = Math.max(st.stage_budget_ms * 1.15, solo + net, 1)
    const isWorstMode = (st.bg_mode || 'real_apps') === 'worst_search'
    return {
      st,
      res,
      x: pos.x,
      y: pos.y,
      w: nodeW,
      h: nodeH,
      boardLabel: bFound ? bFound.name : '基准孪生节点',
      isLive: Boolean(bFound),
      isBottleneck: runResult.value?.bottleneck_stage_id === st.stage_id,
      isWorstMode,
      bgCores: stageCoreChipLabels(st, res),
      soloPct: Math.min(100, Math.round((solo / denom) * 100)),
      netPct: Math.min(100 - Math.min(95, Math.round((solo / denom) * 100)), Math.round((net / denom) * 100)),
    }
  })

  const byId = new Map(nodes.map((n) => [n.st.stage_id, n]))
  const edges: DagEdgeArrow[] = []
  for (const lk of links.value) {
    const a = byId.get(lk.from_stage)
    const b = byId.get(lk.to_stage)
    if (!a || !b) continue
    const sx = a.x + a.w
    const sy = a.y + a.h / 2
    const tx = b.x
    const ty = b.y + b.h / 2
    const c1x = sx + (tx - sx) * 0.48
    const c2x = sx + (tx - sx) * 0.52
    edges.push({
      lk,
      d: `M ${sx} ${sy} C ${c1x} ${sy}, ${c2x} ${ty}, ${tx} ${ty}`,
      mx: (sx + tx) / 2,
      my: (sy + ty) / 2 - 8,
    })
  }

  return { W, H, nodes, edges }
})

// ==================== 2. SVG 端到端因果链双轨时序甘特瀑布图 ====================
const ganttScene = computed(() => {
  const res = runResult.value
  if (!res || !res.stages.length) return null
  const W = 960
  const padL = 136
  const padR = 36
  const innerW = W - padL - padR
  const maxMs = Math.max(res.e2e_deadline_ms, res.e2e_hwm_ms, res.e2e_corun_ms, 10) * 1.14
  const xOf = (ms: number) => padL + (Math.max(0, ms) / maxMs) * innerW

  const isForkJoin = res.topology_kind === 'fork_join' && res.stages.length >= 3
  const H = isForkJoin ? 168 : 132

  const ticks = [0, 0.25, 0.5, 0.75, 1].map((r) => {
    const v = maxMs * r
    return { x: xOf(v), label: `${v.toFixed(1)} ms` }
  })

  const bars = res.stages.map((st, idx) => {
    const laneOffset = isForkJoin && idx === 1 ? 24 : 0
    return {
      st,
      laneOffset,
      sX: xOf(st.start_solo_ms),
      sW: Math.max(3, xOf(st.end_solo_ms) - xOf(st.start_solo_ms)),
      cBaseX: xOf(st.start_corun_ms),
      cBaseW: Math.max(3, xOf(st.start_corun_ms + st.solo_ms) - xOf(st.start_corun_ms)),
      cNetX: xOf(st.start_corun_ms + st.solo_ms),
      cNetW: Math.max(0, xOf(st.end_corun_ms) - xOf(st.start_corun_ms + st.solo_ms)),
      hwmEndX: xOf(st.end_hwm_ms),
    }
  })

  return {
    W,
    H,
    padL,
    padR,
    isForkJoin,
    ticks,
    bars,
    deadlineX: xOf(res.e2e_deadline_ms),
    soloEndX: xOf(res.e2e_solo_ms),
    corunEndX: xOf(res.e2e_corun_ms),
    hwmEndX: xOf(res.e2e_hwm_ms),
  }
})

function critColor(c: string): string {
  if (c === 'ASIL-D') return '#8b3a3a'
  if (c === 'ASIL-B') return '#2f5568'
  return '#64748b'
}

onMounted(async () => {
  try {
    const { data } = await contentionApi.getMultiBoardCatalog()
    scenarios.value = data.scenarios || []
    publicDatasets.value = data.public_datasets || []
    worstSearchOptions.value = data.worst_search_options || []
    if (scenarios.value.length > 0) {
      loadScenarioTemplate(scenarios.value[0], true)
    }
  } catch (err: any) {
    errorMsg.value = err?.response?.data?.detail || err?.message || '加载多板场景目录失败'
  }
})

watch(editableDeadlineMs, () => {
  syncResultBudgetsInPlace()
})

watch(
  () => props.boards.length,
  () => {
    if (stages.value.length && stages.value.every((s) => !s.board_id) && onlineBoards.value.length > 0) {
      bindAllStagesToOnlineBoards()
    }
  },
)
</script>

<template>
  <div class="mb-orchestrator">
    <!-- 1. 顶部无框场景切换与一键调度控制栏 -->
    <div class="mb-topbar">
      <div class="mbt-scenarios">
        <button
          v-for="sc in scenarios"
          :key="sc.key"
          type="button"
          class="mb-sc-tab"
          :class="{ active: activeScenarioKey === sc.key }"
          @click="loadScenarioTemplate(sc, true)"
        >
          {{ sc.name }}
        </button>
      </div>

      <div class="mbt-controls">
        <button
          type="button"
          class="mb-btn ghost"
          title="查看公开场景数据集与备注"
          @click="showDatasetsDrawer = !showDatasetsDrawer"
        >
          {{ showDatasetsDrawer ? '▾ 收起备注' : '▸ 数据集备注' }}
        </button>
        <button
          type="button"
          class="mb-btn ghost"
          title="将各阶段自动分配至当前在线物理开发板（单板自动启用分时 HIL，多板启用并发 SSH 实测）"
          @click="bindAllStagesToOnlineBoards"
        >
          绑定在线板 ({{ onlineBoards.length }})
        </button>
        <button
          type="button"
          class="mb-btn ghost"
          @click="setAllStagesDatasetTwin"
        >
          公开基准推演
        </button>
        <label
          class="mb-dl-inp"
          title="端到端总时限：一帧数据从入口板卡经所有节点计算与板间通信到末尾板卡输出的总耗时红线 (ms)，可直接手改立即刷新达标判定"
        >
          <span>总时限</span>
          <input v-model.number="editableDeadlineMs" type="number" min="0.5" max="5000" step="0.5" />
          <small>ms</small>
        </label>
        <button
          type="button"
          class="mb-btn ghost"
          :class="{ 'is-open': showBudgetCalibBar }"
          title="展开或收起：按真机实测 Solo 自动标定预算 / 按阶段预算反推校准单帧迭代数"
          @click="showBudgetCalibBar = !showBudgetCalibBar"
        >
          {{ showBudgetCalibBar ? '▾ 预算标定' : '预算标定' }}
        </button>
        <button
          type="button"
          class="mb-btn outline"
          :disabled="comparingDual || running"
          title="同屏对比『固定真实应用组』与『最坏干扰搜索上界』两条端到端链路的耗时差距"
          @click="runDualModeComparison(false)"
        >
          {{ comparingDual ? '双模式对比中...' : '⇄ 双模式对比' }}
        </button>
        <button
          type="button"
          class="mb-btn primary"
          :disabled="running"
          @click="triggerRun(true)"
        >
          {{ running ? '多节点调度实测中...' : '▶ 执行多板协同实测' }}
        </button>
      </div>
    </div>

    <!-- 全链路背景负载策略一键切换条（同时支持在下方点击单个节点独立切换） -->
    <div class="mb-mode-strip">
      <div class="mms-left">
        <span class="mms-lbl">背景负载来源：</span>
        <div class="mms-seg">
          <button
            type="button"
            :class="{ active: globalPipelineModeState === 'all_real' }"
            @click="setPipelineBgStrategy('all_real')"
          >
            全节点：固定真实应用组（实际部署工况）
          </button>
          <button
            type="button"
            :class="{ active: globalPipelineModeState === 'all_worst' }"
            @click="setPipelineBgStrategy('all_worst')"
          >
            全节点：最坏干扰搜索结果（安全上界包络）
          </button>
          <button
            type="button"
            :class="{ active: globalPipelineModeState === 'mixed' }"
            title="ASIL-D 控制/安全节点保持真实轻载或隔离，非关键/共享感知节点注入最坏搜索包络"
            @click="setPipelineBgStrategy('mixed_by_crit')"
          >
            按安全等级混搭（推荐）
          </button>
        </div>
      </div>

      <div class="mms-right">
        <span v-if="autotuneJobOptions.length > 0" class="mms-tag ok">
          ● 已接入「最坏干扰搜索」实板候选 {{ autotuneJobOptions.length }} 组（最高 {{ Math.max(...autotuneJobOptions.map((o) => o.geo_slowdown)).toFixed(2) }}×）
        </span>
        <span v-else class="mms-tag">
          当前使用通用三通道最坏包络（可在「最坏干扰搜索」生成板卡专属结果）
        </span>
      </div>
    </div>

    <!-- 按需展开：全链路时限预算标定 & 单帧负载迭代反推校准工具条（默认折叠不占屏） -->
    <div v-if="showBudgetCalibBar" class="mb-calib-drawer">
      <div class="mcd-row">
        <span class="mcd-badge">方式 1 · 按单核 Solo 定预算</span>
        <select v-model="budgetRuleMode" class="mb-sel">
          <option value="crit_tiered">按关键级差异化裕度 (ASIL-D 1.35× / ASIL-B 1.75× / 其余 2.1×)</option>
          <option value="uniform_k">统一安全裕度倍数 (k × Solo)</option>
        </select>
        <label v-if="budgetRuleMode === 'uniform_k'" class="mcd-num-lbl">
          <span>倍数 k</span>
          <input v-model.number="uniformBudgetFactor" type="number" min="1.1" max="5" step="0.05" class="mb-num-inp xs" />
          <small>×</small>
        </label>
        <button
          type="button"
          class="mrs-link-btn accent"
          :disabled="running || calibratingWorkload"
          title="若已绑定开发板且尚未真机实测，先自动跑一次真机 Solo，再按 Solo×安全裕度设定各节点预算与端到端总时限"
          @click="calibrateBudgetsFromSolo(true)"
        >
          按真机 Solo 一键标定全链路预算
        </button>

        <span class="mcd-sep">|</span>

        <span class="mcd-badge alt">方式 2 · 按预算反推单帧迭代</span>
        <label class="mcd-num-lbl" title="使各节点单核 Solo 耗时校准到该节点阶段预算的指定百分比（默认 55%，预留 45% 争用空间）">
          <span>目标单核占预算</span>
          <input v-model.number="targetSoloBudgetPct" type="number" min="25" max="85" step="5" class="mb-num-inp xs" />
          <small>%</small>
        </label>
        <button
          type="button"
          class="mrs-link-btn accent"
          :disabled="running || calibratingWorkload"
          title="保持当前各节点预算不变，根据各开发板实际算力自动倍增/缩放循环迭代次数 iterations 并重新实测"
          @click="calibrateIterationsToMatchBudget()"
        >
          {{ calibratingWorkload ? '校准实测中...' : '⚖ 按预算自动校准全节点迭代数' }}
        </button>

        <button
          type="button"
          class="mrs-link-btn"
          :disabled="running || calibratingWorkload"
          title="恢复当前场景模板原始的阶段预算、总截止期与默认迭代次数"
          @click="resetTemplateBudgetsAndIters"
        >
          ↺ 恢复模板默认
        </button>
      </div>
      <div v-if="calibNotice" class="mcd-notice">{{ calibNotice }}</div>
    </div>

    <div v-if="calibNotice && !showBudgetCalibBar" class="mcd-notice inline-strip">
      <span>{{ calibNotice }}</span>
      <button type="button" class="mbl-clr" @click="calibNotice = ''">✕</button>
    </div>

    <div v-if="errorMsg" class="mb-err">
      <strong>提示：</strong>{{ errorMsg }}
    </div>

    <!-- 双模式同屏对比摘要条（点击「⇄ 双模式对比」后展开） -->
    <div v-if="dualCompare" class="mb-dual-compare-card">
      <div class="mdcc-head">
        <strong>端到端双模式对照（实际部署真实应用组 vs 最坏干扰搜索安全上界 · 总时限 {{ editableDeadlineMs }} ms）</strong>
        <button type="button" class="mbl-clr" @click="dualCompare = null">✕ 收起对比</button>
      </div>
      <div class="mdcc-grid">
        <div class="mdcc-col real">
          <span class="mdcc-tag real">模式 1 · 固定真实应用组</span>
          <div class="mdcc-val mono">
            均值 <strong>{{ dualCompare.realApps.e2e_corun_ms.toFixed(2) }} ms</strong>
            · 最坏 <strong>{{ dualCompare.realApps.e2e_hwm_ms.toFixed(2) }} ms</strong>
          </div>
          <div class="mdcc-sub" :class="dualCompare.realApps.deadline_met ? 'ok' : 'danger'">
            余量 {{ dualCompare.realApps.e2e_slack_ms >= 0 ? '+' : '' }}{{ dualCompare.realApps.e2e_slack_ms.toFixed(2) }} ms
            ({{ dualCompare.realApps.deadline_met ? '常态达标 ✓' : '常态即超时 ✗' }})
          </div>
        </div>

        <div class="mdcc-col worst">
          <span class="mdcc-tag worst">模式 2 · 最坏干扰搜索上界</span>
          <div class="mdcc-val mono">
            均值 <strong>{{ dualCompare.worstSearch.e2e_corun_ms.toFixed(2) }} ms</strong>
            · 最坏 <strong>{{ dualCompare.worstSearch.e2e_hwm_ms.toFixed(2) }} ms</strong>
          </div>
          <div class="mdcc-sub" :class="dualCompare.worstSearch.deadline_met ? 'ok' : 'danger'">
            余量 {{ dualCompare.worstSearch.e2e_slack_ms >= 0 ? '+' : '' }}{{ dualCompare.worstSearch.e2e_slack_ms.toFixed(2) }} ms
            ({{ dualCompare.worstSearch.deadline_met ? '极限上界仍达标 ✓' : '极端争用下存在超时风险 ✗' }})
          </div>
        </div>

        <div class="mdcc-col delta">
          <span class="mdcc-tag delta">安全包络差值 (最坏搜索 − 真实应用)</span>
          <div class="mdcc-val mono warn">
            +{{ Math.max(0, dualCompare.worstSearch.e2e_hwm_ms - dualCompare.realApps.e2e_hwm_ms).toFixed(2) }} ms
            <em>(最坏端到端增量)</em>
          </div>
          <div class="mdcc-sub">
            瓶颈节点：{{ dualCompare.worstSearch.bottleneck_stage_id }}（建议对该板做核心隔离或带宽限流）
          </div>
        </div>
      </div>
    </div>

    <!-- 可选展开：真实公开数据集名录三线表 (默认折叠，不占视觉面积) -->
    <div v-if="showDatasetsDrawer" class="mb-datasets-drawer">
      <table class="mb-clean-table">
        <thead>
          <tr>
            <th>公开基准 / 数据集</th>
            <th>发布机构</th>
            <th>覆盖场景</th>
            <th>核心实时与争用指标</th>
            <th>开源地址</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="ds in publicDatasets" :key="ds.id">
            <td><strong>{{ ds.name }}</strong></td>
            <td>{{ ds.org }}</td>
            <td>{{ ds.domain }}</td>
            <td>{{ ds.metrics }}</td>
            <td><a :href="ds.url" target="_blank" rel="noopener">{{ ds.url }}</a></td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 2. 无框单行数字指标带 -->
    <div v-if="runResult" class="mb-kpi-band">
      <div class="mbk-item">
        <span>任务拓扑</span>
        <strong :title="currentScenarioTpl?.dataset_source">
          {{ currentScenarioTpl?.topology_kind === 'fork_join' ? '跨域分支汇聚' : '三级串行流水线' }}
        </strong>
      </div>
      <div class="mbk-item">
        <span>运行方式</span>
        <strong class="teal">{{ runResult.exec_mode_label }}</strong>
      </div>
      <div class="mbk-item">
        <span>单核端到端基线</span>
        <strong class="mono">{{ runResult.e2e_solo_ms.toFixed(2) }} ms</strong>
      </div>
      <div class="mbk-item">
        <span>并发端到端均值</span>
        <strong class="mono">
          {{ runResult.e2e_corun_ms.toFixed(2) }} ms
          <em>({{ runResult.e2e_if_ratio }}×)</em>
        </strong>
      </div>
      <div class="mbk-item">
        <span>最坏端到端耗时</span>
        <strong class="mono">{{ runResult.e2e_hwm_ms.toFixed(2) }} ms</strong>
      </div>
      <div class="mbk-item">
        <span>时限余量 ({{ editableDeadlineMs }} ms)</span>
        <strong class="mono" :class="runResult.deadline_met ? 'ok' : 'danger'">
          {{ runResult.e2e_slack_ms >= 0 ? '+' : '' }}{{ runResult.e2e_slack_ms.toFixed(2) }} ms
          {{ runResult.deadline_met ? '✓ 达标' : '✗ 超时' }}
        </strong>
      </div>
      <div class="mbk-item">
        <span>主要瓶颈节点</span>
        <strong class="warn">{{ runResult.bottleneck_stage_id }} (+{{
          stageResultMap.get(runResult.bottleneck_stage_id)?.net_delay_ms.toFixed(2) || '0'
        }} ms)</strong>
      </div>
    </div>

    <!-- 多板协同分层视图切换条 -->
    <div class="mb-layer-bar">
      <span class="mbl-lbl">视图层级：</span>
      <div
        v-for="tb in [
          { key: 'topology' as MbViewLayer, label: '节点拓扑与配板', show: true },
          { key: 'gantt' as MbViewLayer, label: '端到端时序甘特图', show: Boolean(ganttScene && runResult) },
          { key: 'table' as MbViewLayer, label: '阶段时限汇总表', show: Boolean(runResult?.stages?.length) },
        ].filter((x) => x.show)"
        :key="tb.key"
        class="mbl-chip"
        :class="{ active: mbViewLayer === tb.key, pinned: isMbLayerPinned(tb.key) }"
      >
        <button
          type="button"
          class="mbl-btn"
          :class="{ active: mbViewLayer === tb.key }"
          @click="mbViewLayer = tb.key"
        >
          {{ tb.label }}
        </button>
        <button
          type="button"
          class="mbl-pin"
          :class="{ on: isMbLayerPinned(tb.key) }"
          :title="isMbLayerPinned(tb.key) ? '取消固定对照' : '固定到下方同屏对照'"
          @click.stop="togglePinMbLayer(tb.key)"
        >
          {{ isMbLayerPinned(tb.key) ? '已钉' : '⊕' }}
        </button>
      </div>
      <button
        v-if="pinnedMbLayers.length > 0"
        type="button"
        class="mbl-clr"
        @click="pinnedMbLayers = []"
      >
        清空固定 ({{ pinnedMbLayers.length }})
      </button>
    </div>

    <!-- 3. 图示一：交互式多板架构与跨域因果链 DAG 拓扑图 -->
    <div v-if="mbViewLayer === 'topology' || isMbLayerPinned('topology')" class="mb-diagram-zone">
      <div class="mbd-head">
        <strong>多板节点映射与因果链拓扑图</strong>
        <button
          v-if="mbViewLayer !== 'topology'"
          type="button"
          class="mbl-clr"
          @click="togglePinMbLayer('topology')"
        >
          ✕ 取消固定
        </button>
      </div>

      <!-- 高可读性原生 HTML 板卡节点 + 矢量通信链路拓扑（彻底消除 SVG 缩放导致的微缩模糊小字） -->
      <div
        class="mb-board-topo"
        :class="{ 'is-fork-join': currentScenarioTpl?.topology_kind === 'fork_join' && dagScene.nodes.length >= 3 }"
      >
        <!-- 模式 A：三级串行流水线 (S1 -> S2 -> S3) -->
        <template v-if="!(currentScenarioTpl?.topology_kind === 'fork_join' && dagScene.nodes.length >= 3)">
          <template v-for="(nd, nIdx) in dagScene.nodes" :key="nd.st.stage_id">
            <div
              class="mb-board-card"
              :class="{
                selected: selectedStageId === nd.st.stage_id,
                bottleneck: nd.isBottleneck,
              }"
              :style="{ '--crit-color': critColor(nd.st.criticality) }"
              @click="selectedStageId = nd.st.stage_id"
            >
              <div class="mbc-head">
                <strong class="mbc-title">{{ nd.st.stage_id }} · {{ nd.st.role_code }}</strong>
                <div class="mbc-badges">
                  <span class="mbc-crit-pill" :style="{ background: critColor(nd.st.criticality) }">
                    {{ nd.st.criticality }}
                  </span>
                  <span class="mbc-hz">{{ nd.st.rate_hz }}Hz</span>
                </div>
              </div>

              <div class="mbc-board-row">
                <span class="mbc-board-name" :class="{ live: nd.isLive }">
                  <i class="mbc-dot" />{{ nd.boardLabel }}
                </span>
                <span class="mbc-mode-pill" :class="nd.isWorstMode ? 'worst' : 'real'">
                  {{ nd.isWorstMode ? '最坏搜索' : '真实应用' }}
                </span>
              </div>

              <div class="mbc-victim-row">
                <span class="mbc-victim-name">
                  ★C0 {{ progShortTitle(nd.st.prog_key) }}
                  <code class="mbc-opt">{{ nd.st.compile_flags }}</code>
                </span>
              </div>

              <!-- 2x2 四核负载排布：零截断、单行紧凑清晰 -->
              <div class="mbc-cores-grid">
                <div class="mbc-core-chip victim">
                  <span class="mc-id">C0</span>
                  <span class="mc-lbl">★被测核</span>
                </div>
                <div
                  v-for="(bc, ci) in nd.bgCores"
                  :key="ci"
                  class="mbc-core-chip"
                  :class="{
                    idle: bc.idle,
                    worst: !bc.idle && nd.isWorstMode,
                    real: !bc.idle && !nd.isWorstMode,
                  }"
                >
                  <span class="mc-id">C{{ ci + 1 }}</span>
                  <span class="mc-lbl">{{ bc.label }}</span>
                </div>
              </div>

              <div class="mbc-meter-wrap">
                <div class="mbc-bar-track">
                  <div class="mbc-bar-solo" :style="{ width: `${nd.soloPct}%` }" />
                  <div
                    class="mbc-bar-net"
                    :class="{ worst: nd.isWorstMode }"
                    :style="{ width: `${nd.netPct}%` }"
                  />
                </div>
                <div class="mbc-lat-row">
                  <span class="mbc-lat-val">
                    单核 <strong>{{ (nd.res?.solo_ms ?? nd.st.ref_solo_ms).toFixed(1) }}</strong> → 并发 <strong>{{ (nd.res?.corun_ms ?? nd.st.ref_corun_ms).toFixed(1) }}ms</strong>
                  </span>
                  <span
                    class="mbc-budget-val"
                    :class="{
                      over: nd.res ? !nd.res.budget_met : (nd.st.ref_corun_ms > nd.st.stage_budget_ms),
                      tight:
                        (nd.res?.corun_ms ?? nd.st.ref_corun_ms) >= nd.st.stage_budget_ms * 0.88 &&
                        (nd.res ? nd.res.budget_met : nd.st.ref_corun_ms <= nd.st.stage_budget_ms),
                    }"
                  >
                    预算 {{ nd.st.stage_budget_ms }}ms
                  </span>
                </div>
              </div>
            </div>

            <!-- 串行板间通信紧凑桥（上协议 · 中箭头 · 下耗时，节省横向空间防溢出） -->
            <div v-if="nIdx < dagScene.nodes.length - 1" class="mb-link-bridge">
              <span class="mlb-proto">{{ (links[nIdx]?.protocol || 'DDS').split(' ')[0] }}</span>
              <svg viewBox="0 0 64 14" class="mlb-arrow-svg" aria-hidden="true">
                <line x1="2" y1="7" x2="54" y2="7" stroke="#2f5568" stroke-width="2" />
                <path d="M52,2.5 L61,7 L52,11.5 Z" fill="#2f5568" />
              </svg>
              <span class="mlb-ms">{{ links[nIdx]?.ipc_ms ?? 1.0 }}ms</span>
            </div>
          </template>
        </template>

        <!-- 模式 B：跨域分支汇聚 (Fork-Join: S1 + S2 => S3) -->
        <template v-else>
          <div class="mbfj-left-col">
            <div
              v-for="nd in dagScene.nodes.slice(0, 2)"
              :key="nd.st.stage_id"
              class="mb-board-card"
              :class="{
                selected: selectedStageId === nd.st.stage_id,
                bottleneck: nd.isBottleneck,
              }"
              :style="{ '--crit-color': critColor(nd.st.criticality) }"
              @click="selectedStageId = nd.st.stage_id"
            >
              <div class="mbc-head">
                <strong class="mbc-title">{{ nd.st.stage_id }} · {{ nd.st.role_code }}</strong>
                <div class="mbc-badges">
                  <span class="mbc-crit-pill" :style="{ background: critColor(nd.st.criticality) }">
                    {{ nd.st.criticality }}
                  </span>
                  <span class="mbc-hz">{{ nd.st.rate_hz }}Hz</span>
                </div>
              </div>
              <div class="mbc-board-row">
                <span class="mbc-board-name" :class="{ live: nd.isLive }">
                  <i class="mbc-dot" />{{ nd.boardLabel }}
                </span>
                <span class="mbc-mode-pill" :class="nd.isWorstMode ? 'worst' : 'real'">
                  {{ nd.isWorstMode ? '最坏搜索' : '真实应用' }}
                </span>
              </div>
              <div class="mbc-victim-row">
                <span class="mbc-victim-name">
                  ★C0 {{ progShortTitle(nd.st.prog_key) }}
                  <code class="mbc-opt">{{ nd.st.compile_flags }}</code>
                </span>
              </div>
              <div class="mbc-cores-grid">
                <div class="mbc-core-chip victim">
                  <span class="mc-id">C0</span>
                  <span class="mc-lbl">★被测核</span>
                </div>
                <div
                  v-for="(bc, ci) in nd.bgCores"
                  :key="ci"
                  class="mbc-core-chip"
                  :class="{
                    idle: bc.idle,
                    worst: !bc.idle && nd.isWorstMode,
                    real: !bc.idle && !nd.isWorstMode,
                  }"
                >
                  <span class="mc-id">C{{ ci + 1 }}</span>
                  <span class="mc-lbl">{{ bc.label }}</span>
                </div>
              </div>
              <div class="mbc-meter-wrap">
                <div class="mbc-bar-track">
                  <div class="mbc-bar-solo" :style="{ width: `${nd.soloPct}%` }" />
                  <div
                    class="mbc-bar-net"
                    :class="{ worst: nd.isWorstMode }"
                    :style="{ width: `${nd.netPct}%` }"
                  />
                </div>
                <div class="mbc-lat-row">
                  <span class="mbc-lat-val">
                    单核 <strong>{{ (nd.res?.solo_ms ?? nd.st.ref_solo_ms).toFixed(1) }}</strong> → 并发 <strong>{{ (nd.res?.corun_ms ?? nd.st.ref_corun_ms).toFixed(1) }}ms</strong>
                  </span>
                  <span
                    class="mbc-budget-val"
                    :class="{
                      over: nd.res ? !nd.res.budget_met : (nd.st.ref_corun_ms > nd.st.stage_budget_ms),
                      tight:
                        (nd.res?.corun_ms ?? nd.st.ref_corun_ms) >= nd.st.stage_budget_ms * 0.88 &&
                        (nd.res ? nd.res.budget_met : nd.st.ref_corun_ms <= nd.st.stage_budget_ms),
                    }"
                  >
                    预算 {{ nd.st.stage_budget_ms }}ms
                  </span>
                </div>
              </div>
            </div>
          </div>

          <div class="mbfj-mid-bridge">
            <svg viewBox="0 0 130 260" class="mbfj-svg" preserveAspectRatio="none" aria-hidden="true">
              <path d="M 2 62 C 66 62, 64 124, 120 126" fill="none" stroke="#2f5568" stroke-width="2.2" />
              <path d="M 2 198 C 66 198, 64 136, 120 134" fill="none" stroke="#2f5568" stroke-width="2.2" />
              <path d="M117,124 L128,130 L117,136 Z" fill="#2f5568" />
            </svg>
            <span v-if="links[0]" class="mlb-pill fj-top">
              {{ links[0].protocol.split(' ')[0] }} · {{ links[0].ipc_ms }}ms
            </span>
            <span v-if="links[1]" class="mlb-pill fj-bot">
              {{ links[1].protocol.split(' ')[0] }} · {{ links[1].ipc_ms }}ms
            </span>
          </div>

          <div class="mbfj-right-col">
            <div
              v-for="nd in dagScene.nodes.slice(2, 3)"
              :key="nd.st.stage_id"
              class="mb-board-card"
              :class="{
                selected: selectedStageId === nd.st.stage_id,
                bottleneck: nd.isBottleneck,
              }"
              :style="{ '--crit-color': critColor(nd.st.criticality) }"
              @click="selectedStageId = nd.st.stage_id"
            >
              <div class="mbc-head">
                <strong class="mbc-title">{{ nd.st.stage_id }} · {{ nd.st.role_code }}</strong>
                <div class="mbc-badges">
                  <span class="mbc-crit-pill" :style="{ background: critColor(nd.st.criticality) }">
                    {{ nd.st.criticality }}
                  </span>
                  <span class="mbc-hz">{{ nd.st.rate_hz }}Hz</span>
                </div>
              </div>
              <div class="mbc-board-row">
                <span class="mbc-board-name" :class="{ live: nd.isLive }">
                  <i class="mbc-dot" />{{ nd.boardLabel }}
                </span>
                <span class="mbc-mode-pill" :class="nd.isWorstMode ? 'worst' : 'real'">
                  {{ nd.isWorstMode ? '最坏搜索' : '真实应用' }}
                </span>
              </div>
              <div class="mbc-victim-row">
                <span class="mbc-victim-name">
                  ★C0 {{ progShortTitle(nd.st.prog_key) }}
                  <code class="mbc-opt">{{ nd.st.compile_flags }}</code>
                </span>
              </div>
              <div class="mbc-cores-grid">
                <div class="mbc-core-chip victim">
                  <span class="mc-id">C0</span>
                  <span class="mc-lbl">★被测核</span>
                </div>
                <div
                  v-for="(bc, ci) in nd.bgCores"
                  :key="ci"
                  class="mbc-core-chip"
                  :class="{
                    idle: bc.idle,
                    worst: !bc.idle && nd.isWorstMode,
                    real: !bc.idle && !nd.isWorstMode,
                  }"
                >
                  <span class="mc-id">C{{ ci + 1 }}</span>
                  <span class="mc-lbl">{{ bc.label }}</span>
                </div>
              </div>
              <div class="mbc-meter-wrap">
                <div class="mbc-bar-track">
                  <div class="mbc-bar-solo" :style="{ width: `${nd.soloPct}%` }" />
                  <div
                    class="mbc-bar-net"
                    :class="{ worst: nd.isWorstMode }"
                    :style="{ width: `${nd.netPct}%` }"
                  />
                </div>
                <div class="mbc-lat-row">
                  <span class="mbc-lat-val">
                    单核 <strong>{{ (nd.res?.solo_ms ?? nd.st.ref_solo_ms).toFixed(1) }}</strong> → 并发 <strong>{{ (nd.res?.corun_ms ?? nd.st.ref_corun_ms).toFixed(1) }}ms</strong>
                  </span>
                  <span
                    class="mbc-budget-val"
                    :class="{
                      over: nd.res ? !nd.res.budget_met : (nd.st.ref_corun_ms > nd.st.stage_budget_ms),
                      tight:
                        (nd.res?.corun_ms ?? nd.st.ref_corun_ms) >= nd.st.stage_budget_ms * 0.88 &&
                        (nd.res ? nd.res.budget_met : nd.st.ref_corun_ms <= nd.st.stage_budget_ms),
                    }"
                  >
                    预算 {{ nd.st.stage_budget_ms }}ms
                  </span>
                </div>
              </div>
            </div>
          </div>
        </template>
      </div>

      <!-- 选中节点的双模式无框参数编辑面板 -->
      <div v-if="activeStageEdit" class="mb-node-editor-card">
        <div class="mne-row-top">
          <span class="mne-badge">{{ activeStageEdit.stage_id }} · {{ activeStageEdit.title }}</span>

          <label>
            <span>执行节点</span>
            <select v-model="activeStageEdit.board_id" class="mb-sel" @change="triggerRun(false)">
              <option :value="null">公开数据集孪生基线</option>
              <option v-for="b in boards" :key="b.id" :value="b.id">
                {{ b.name }} ({{ b.status }})
              </option>
            </select>
          </label>

          <label>
            <span>★C0 被测程序</span>
            <select
              v-model="activeStageEdit.prog_key"
              class="mb-sel"
              @change="() => { if (activeStageEdit?.bg_mode === 'worst_search') autoMatchStageWorstOption(activeStageEdit); else triggerRun(false) }"
            >
              <option v-for="p in allProgOptions" :key="p.key" :value="p.key">
                {{ p.name.split(' ')[0] }}
              </option>
            </select>
          </label>

          <label>
            <span>编译</span>
            <select v-model="activeStageEdit.compile_flags" class="mb-sel mono" @change="triggerRun(false)">
              <option value="-O0">-O0</option>
              <option value="-O1">-O1</option>
              <option value="-O2">-O2</option>
              <option value="-O3">-O3</option>
              <option value="-Os">-Os</option>
            </select>
          </label>

          <label title="直接手改当前节点的阶段时限预算 (ms)，立即刷新卡片进度条与超限判定">
            <span>阶段预算</span>
            <input
              v-model.number="activeStageEdit.stage_budget_ms"
              type="number"
              min="0.2"
              max="2000"
              step="0.5"
              class="mb-num-inp"
              @input="syncResultBudgetsInPlace"
            />
            <small class="mono">ms</small>
          </label>

          <label title="当前节点被测程序单帧执行的循环迭代次数 (1~500 轮)，增大可拉长真机单帧计算耗时以贴合真实控制周期">
            <span>单帧迭代</span>
            <input
              v-model.number="activeStageEdit.iterations"
              type="number"
              min="1"
              max="500"
              step="1"
              class="mb-num-inp xs"
              @change="onStageIterationsEdited"
            />
            <small>轮</small>
          </label>

          <div class="mne-calib-pills">
            <button
              type="button"
              class="mrs-link-btn accent"
              :disabled="running || calibratingWorkload"
              :title="`按当前节点单核 Solo × ${stageHeadroomFactor(activeStageEdit)}× 安全裕度自动设定本节点预算并同步端到端总时限`"
              @click="calibrateBudgetsFromSolo(true, activeStageEdit.stage_id)"
            >
              按Solo定预算
            </button>
            <button
              type="button"
              class="mrs-link-btn"
              :disabled="running || calibratingWorkload"
              :title="`按本节点预算 (${activeStageEdit.stage_budget_ms}ms × ${targetSoloBudgetPct}%) 自动反推本板所需的循环迭代轮数并实测`"
              @click="calibrateIterationsToMatchBudget(activeStageEdit.stage_id)"
            >
              {{ calibratingWorkload ? '校准中...' : '⚖ 按预算校迭代' }}
            </button>
            <button
              type="button"
              class="mrs-link-btn"
              title="按各阶段当前预算与板间通信关键路径重新汇总顶部端到端总时限"
              @click="syncDeadlineFromStageBudgets"
            >
              ∑ 汇总总时限
            </button>
          </div>

          <!-- 单节点背景负载双模式切换开关 -->
          <div class="mne-mode-switch">
            <span class="mms-sub-lbl">本板后台核 (CPU 1~3) 模式：</span>
            <div class="mne-seg">
              <button
                type="button"
                :class="{ active: (activeStageEdit.bg_mode || 'real_apps') === 'real_apps' }"
                @click="switchStageBgMode(activeStageEdit, 'real_apps')"
              >
                固定真实应用组
              </button>
              <button
                type="button"
                :class="{ active: activeStageEdit.bg_mode === 'worst_search' }"
                @click="switchStageBgMode(activeStageEdit, 'worst_search')"
              >
                最坏干扰搜索结果
              </button>
            </div>
          </div>
        </div>

        <!-- 子视图 A：固定真实应用组共跑 (为 CPU 1 / CPU 2 / CPU 3 各自指定真实业务 C 程序或空闲隔离) -->
        <div
          v-if="(activeStageEdit.bg_mode || 'real_apps') === 'real_apps' && activeStageEdit.bg_real_progs"
          class="mne-row-sub real"
        >
          <span class="mrs-tag real">实际部署共跑应用</span>
          <label v-for="cIdx in [0, 1, 2]" :key="'rc-' + cIdx" class="mrs-core-pick">
            <span class="cp-badge">CPU {{ cIdx + 1 }}</span>
            <select
              v-model="activeStageEdit.bg_real_progs[cIdx]"
              class="mb-sel"
              @change="triggerRun(false)"
            >
              <option value="idle">空闲隔离（不跑后台程序）</option>
              <option v-for="p in allProgOptions" :key="p.key" :value="p.key">
                {{ p.name.split(' ')[0] }}{{ p.is_builtin ? '' : ' [自定义]' }}
              </option>
            </select>
          </label>

          <div class="mrs-quick-btns">
            <button type="button" class="mrs-link-btn" @click="resetStageDefaultRealApps(activeStageEdit)">
              恢复场景默认组
            </button>
            <button type="button" class="mrs-link-btn" @click="setStageAllBgIdle(activeStageEdit)">
              全部设为空闲
            </button>
          </div>
        </div>

        <!-- 子视图 B：导入「最坏干扰搜索 (AutoTune)」搜出的最坏干扰组合 -->
        <div v-else class="mne-row-sub worst">
          <span class="mrs-tag worst">最坏搜索安全包络</span>
          <label class="mrs-search-pick">
            <span>选择搜索结果</span>
            <select
              :value="activeStageEdit.selected_worst_opt_id || ''"
              class="mb-sel wide"
              @change="onSelectWorstOption(activeStageEdit, ($event.target as HTMLSelectElement).value)"
            >
              <optgroup
                v-if="autotuneJobOptions.length > 0"
                label="本平台「最坏干扰搜索」实板搜出结果"
              >
                <option
                  v-for="opt in autotuneJobOptions"
                  :key="opt.option_id"
                  :value="opt.option_id"
                >
                  {{ opt.title }}
                  {{
                    opt.per_program_slowdown?.[activeStageEdit.prog_key]
                      ? ` · 对当前C0程序 ${opt.per_program_slowdown[activeStageEdit.prog_key].toFixed(2)}×`
                      : ''
                  }}
                </option>
              </optgroup>
              <optgroup label="体系结构标准三通道最坏包络模板">
                <option
                  v-for="opt in archEnvelopeOptions"
                  :key="opt.option_id"
                  :value="opt.option_id"
                >
                  {{ opt.title }}
                </option>
              </optgroup>
            </select>
          </label>

          <button
            type="button"
            class="mrs-link-btn"
            title="从历史搜索记录中自动挑选使当前 C0 程序减速最大的候选配置"
            @click="autoMatchStageWorstOption(activeStageEdit)"
          >
            自动匹配当前C0最坏项
          </button>

          <button
            type="button"
            class="mrs-link-btn accent"
            title="前往『最坏干扰搜索』为目标开发板运行新一轮自动搜索"
            @click="router.push({ path: '/contention', query: { tab: 'autotune' } })"
          >
            去跑新搜索 →
          </button>

          <div v-if="activeStageEdit.bg_interferers?.length" class="mrs-if-chips">
            <span
              v-for="c in activeStageEdit.bg_interferers"
              :key="'ifc-' + c.core_id"
              class="if-chip"
              :class="{ idle: !c.enabled }"
            >
              {{ formatInterfererChip(c) }}
            </span>
          </div>
        </div>
      </div>
    </div>

    <!-- 4. 图示二：端到端因果链双轨时序甘特瀑布图与截止期红线 -->
    <div
      v-if="ganttScene && runResult && (mbViewLayer === 'gantt' || isMbLayerPinned('gantt'))"
      class="mb-diagram-zone"
    >
      <div class="mbd-head">
        <strong>端到端因果链时序甘特图</strong>
        <div class="mb-gantt-legend">
          <span><i class="g-sw solo" />单核计算耗时</span>
          <span><i class="g-sw net" />同板多核争用延时 (+ΔT)</span>
          <span><i class="g-sw hwm" />最坏抖动上界</span>
          <span><i class="g-sw dl" />端到端总时限</span>
          <button
            v-if="mbViewLayer !== 'gantt'"
            type="button"
            class="mbl-clr"
            @click="togglePinMbLayer('gantt')"
          >
            ✕ 取消固定
          </button>
        </div>
      </div>

      <svg :viewBox="`0 0 ${ganttScene.W} ${ganttScene.H}`" class="mb-gantt-svg">
        <defs>
          <pattern id="mb-hatch" width="6" height="6" patternTransform="rotate(45 0 0)" patternUnits="userSpaceOnUse">
            <rect width="6" height="6" fill="#c46d56" />
            <line x1="0" y1="0" x2="0" y2="6" stroke="#d98a74" stroke-width="3" />
          </pattern>
        </defs>

        <g v-for="(tk, ti) in ganttScene.ticks" :key="ti">
          <line :x1="tk.x" y1="14" :x2="tk.x" :y2="ganttScene.H - 22" stroke="#edf2f7" stroke-width="1" />
          <text :x="tk.x" :y="ganttScene.H - 6" text-anchor="middle" class="svg-axis-txt">
            {{ tk.label }}
          </text>
        </g>

        <text x="10" y="39" class="svg-track-lbl">单核理想链路</text>
        <text x="10" :y="ganttScene.isForkJoin ? 94 : 84" class="svg-track-lbl">多核并发链路</text>

        <g v-for="b in ganttScene.bars" :key="'gs-' + b.st.stage_id">
          <rect
            :x="b.sX"
            :y="24 + (b.laneOffset ? 13 : 0)"
            :width="b.sW"
            :height="b.laneOffset ? 12 : 20"
            rx="2"
            fill="#3d6b66"
            fill-opacity="0.86"
          />
          <text
            v-if="b.sW > 30"
            :x="b.sX + b.sW / 2"
            :y="37 + (b.laneOffset ? 11 : 0)"
            text-anchor="middle"
            class="svg-bar-lbl"
          >
            {{ b.st.stage_id }} {{ b.st.solo_ms.toFixed(1) }}ms
          </text>
        </g>

        <g v-for="b in ganttScene.bars" :key="'gc-' + b.st.stage_id">
          <rect
            :x="b.cBaseX"
            :y="68 + b.laneOffset"
            :width="b.cBaseW"
            height="20"
            rx="2"
            fill="#2f5568"
          />
          <rect
            v-if="b.cNetW > 0.5"
            :x="b.cNetX"
            :y="68 + b.laneOffset"
            :width="b.cNetW"
            height="20"
            fill="url(#mb-hatch)"
          />
          <line
            :x1="b.cNetX + b.cNetW"
            :y1="78 + b.laneOffset"
            :x2="b.hwmEndX"
            :y2="78 + b.laneOffset"
            stroke="#8b3a3a"
            stroke-width="1.8"
          />
          <line
            :x1="b.hwmEndX"
            :y1="72 + b.laneOffset"
            :x2="b.hwmEndX"
            :y2="84 + b.laneOffset"
            stroke="#8b3a3a"
            stroke-width="2"
          />
          <text
            v-if="b.cBaseW + b.cNetW > 42"
            :x="b.cBaseX + (b.cBaseW + b.cNetW) / 2"
            :y="81.5 + b.laneOffset"
            text-anchor="middle"
            class="svg-bar-lbl"
          >
            {{ b.st.stage_id }} {{ b.st.corun_ms.toFixed(1) }}ms (+{{ b.st.net_delay_ms.toFixed(1) }})
          </text>
        </g>

        <line
          :x1="ganttScene.deadlineX"
          y1="12"
          :x2="ganttScene.deadlineX"
          :y2="ganttScene.H - 22"
          stroke="#991b1b"
          stroke-width="2"
          stroke-dasharray="5 3"
        />
        <rect
          :x="ganttScene.deadlineX - 46"
          y="4"
          width="92"
          height="15"
          rx="2.5"
          fill="#991b1b"
        />
        <text :x="ganttScene.deadlineX" y="14.5" text-anchor="middle" class="svg-dl-tag">
          总时限 {{ editableDeadlineMs }}ms
        </text>
      </svg>
    </div>

    <!-- 5. 紧凑三线表：各节点实板/孪生指标汇总 -->
    <div
      v-if="runResult?.stages?.length && (mbViewLayer === 'table' || isMbLayerPinned('table'))"
      class="mb-table-zone"
    >
      <div
        v-if="mbViewLayer !== 'table'"
        style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; font-size: 12px; color: #1e293b"
      >
        <strong>阶段时限与争用延时汇总表</strong>
        <button type="button" class="mbl-clr" @click="togglePinMbLayer('table')">✕ 取消固定</button>
      </div>
      <table class="mb-clean-table">
        <thead>
          <tr>
            <th>节点</th>
            <th>关键级 / 频率</th>
            <th>绑定节点来源</th>
            <th>★C0 被测程序</th>
            <th>后台核负载模式与配置 (CPU 1~3)</th>
            <th>单核基线</th>
            <th>并发耗时</th>
            <th>争用延时 +ΔT</th>
            <th>最坏耗时</th>
            <th>阶段预算</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="st in runResult.stages"
            :key="st.stage_id"
            :class="{ selected: selectedStageId === st.stage_id }"
            @click="selectedStageId = st.stage_id"
          >
            <td class="mono"><strong>{{ st.stage_id }}</strong> · {{ st.role_code }}</td>
            <td class="mono">{{ st.criticality }} · {{ st.rate_hz }}Hz</td>
            <td>
              <span :class="st.exec_source === 'live_board' ? 'ok' : 'muted'">
                {{ st.exec_source === 'live_board' ? `● ${st.board_name}` : '○ 公开基准孪生' }}
              </span>
            </td>
            <td>{{ progShortTitle(st.prog_key) }} <code class="mono">{{ st.compile_flags }}</code></td>
            <td>
              <span class="tbl-mode-badge" :class="st.bg_mode === 'worst_search' ? 'worst' : 'real'">
                {{ st.bg_mode === 'worst_search' ? '最坏搜索' : '真实应用' }}
              </span>
              <span class="tbl-bg-desc">{{ st.bg_summary }}</span>
            </td>
            <td class="mono">{{ st.solo_ms.toFixed(2) }} ms</td>
            <td class="mono">{{ st.corun_ms.toFixed(2) }} ms ({{ st.if_ratio }}×)</td>
            <td class="mono warn">+{{ st.net_delay_ms.toFixed(2) }} ms</td>
            <td class="mono"><strong>{{ st.hwm_ms.toFixed(2) }} ms</strong></td>
            <td class="mono" :class="st.budget_met ? 'ok' : 'danger'">
              {{ st.stage_budget_ms }} ms {{ st.budget_met ? '✓' : '✗ 超限' }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.mb-orchestrator {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 14px 22px 24px;
  background: #ffffff;
  color: #1e293b;
}

.mb-mode-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 7px 12px;
  background: #f4f8f6;
  border: 1px solid #d5e3de;
  border-radius: 5px;
}

.mms-left {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.mms-lbl {
  font-size: 12px;
  font-weight: 700;
  color: #1e293b;
}

.mms-seg {
  display: inline-flex;
  background: #ffffff;
  border: 1px solid #c5d6d0;
  border-radius: 4px;
  overflow: hidden;
}

.mms-seg button {
  background: transparent;
  border: none;
  border-right: 1px solid #dce7e3;
  padding: 4px 11px;
  font-size: 11.8px;
  font-weight: 600;
  color: #334155;
  cursor: pointer;
}

.mms-seg button:last-child {
  border-right: none;
}

.mms-seg button:hover {
  background: #eef5f2;
}

.mms-seg button.active {
  background: var(--rvs-accent, #1e6f5c);
  color: #ffffff;
  font-weight: 700;
}

.mms-right {
  font-size: 11.3px;
}

.mms-tag {
  color: #64748b;
}

.mms-tag.ok {
  color: #1f5447;
  font-weight: 600;
}

.mb-dual-compare-card {
  background: #fbfdfc;
  border: 1px solid #c8dad3;
  border-left: 3.5px solid var(--rvs-accent, #1e6f5c);
  border-radius: 5px;
  padding: 9px 13px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.mdcc-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12.2px;
  color: #0f172a;
}

.mdcc-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 10px;
}

.mdcc-col {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 4px;
  padding: 7px 10px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.mdcc-tag {
  display: inline-block;
  align-self: flex-start;
  font-size: 10.8px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 3px;
}

.mdcc-tag.real {
  background: #e6f4f0;
  color: #1e6f5c;
}

.mdcc-tag.worst {
  background: #fef3c7;
  color: #92400e;
}

.mdcc-tag.delta {
  background: #f1f5f9;
  color: #334155;
}

.mdcc-val {
  font-size: 12.5px;
  color: #0f172a;
}

.mdcc-val em {
  font-style: normal;
  font-size: 11px;
  color: #64748b;
}

.mdcc-sub {
  font-size: 11.3px;
  color: #475569;
}

.mb-layer-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  padding: 6px 10px;
  background: #f8fafc;
  border: 1px solid #dce4ec;
  border-radius: 3px;
}
.mbl-lbl {
  font-size: 11.5px;
  font-weight: 700;
  color: #475569;
}
.mbl-chip {
  display: inline-flex;
  align-items: stretch;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  background: #ffffff;
  overflow: hidden;
}
.mbl-chip.active { border-color: var(--rvs-accent, #2f5568); }
.mbl-btn {
  background: transparent;
  border: none;
  padding: 4px 10px;
  font-size: 12px;
  font-weight: 700;
  color: #1e293b;
  cursor: pointer;
}
.mbl-btn:hover { background: #f1f5f9; }
.mbl-btn.active { background: var(--rvs-accent, #2f5568); color: #ffffff; }
.mbl-pin {
  background: #f8fafc;
  border: none;
  border-left: 1px solid #e2e8f0;
  padding: 2px 6px;
  font-size: 10px;
  color: #64748b;
  cursor: pointer;
}
.mbl-pin:hover { color: var(--rvs-accent, #2f5568); background: #ffffff; }
.mbl-pin.on { background: #eaf3f0; color: var(--rvs-accent, #2f5568); font-weight: 700; }
.mbl-clr {
  margin-left: auto;
  background: #ffffff;
  border: 1px solid #cbd5e1;
  color: #475569;
  padding: 3px 8px;
  border-radius: 2px;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}

.mb-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  border-bottom: 1px solid #e2e8f0;
  padding-bottom: 8px;
}

.mbt-scenarios {
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
}

.mb-sc-tab {
  border: none;
  background: transparent;
  border-bottom: 2px solid transparent;
  padding: 5px 2px 8px;
  font-size: 13px;
  font-weight: 600;
  color: #64748b;
  cursor: pointer;
}

.mb-sc-tab:hover {
  color: #0f172a;
}

.mb-sc-tab.active {
  color: #0f172a;
  font-weight: 700;
  border-bottom-color: var(--rvs-accent);
}

.mbt-controls {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
}

.mb-btn {
  border: none;
  border-radius: 4px;
  font-size: 12px;
  font-weight: 600;
  padding: 5px 11px;
  cursor: pointer;
}

.mb-btn.ghost {
  background: #edf2f7;
  color: #334155;
}

.mb-btn.ghost:hover {
  background: #e2e8f0;
}

.mb-btn.outline {
  background: #ffffff;
  color: var(--rvs-accent, #1e6f5c);
  border: 1px solid var(--rvs-accent, #1e6f5c);
}

.mb-btn.outline:hover {
  background: #f0f7f4;
}

.mb-btn.primary {
  background: var(--rvs-accent);
  color: #ffffff;
}

.mb-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.mb-dl-inp {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  background: #edf2f7;
  padding: 3px 8px;
  border-radius: 4px;
  font-size: 11.8px;
  font-weight: 600;
}

.mb-dl-inp input {
  width: 54px;
  border: none;
  background: transparent;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-weight: 700;
  color: #0f172a;
  text-align: right;
  outline: none;
}

.mb-btn.ghost.is-open {
  background: #e6f4f0;
  border-color: #1e6f5c;
  color: #185c4b;
  font-weight: 700;
}

.mb-calib-drawer {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px 12px;
  background: #f4faf7;
  border: 1px solid #c7dfd4;
  border-left: 3.5px solid #1e6f5c;
  border-radius: 5px;
  font-size: 12px;
}

.mcd-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.mcd-badge {
  font-size: 11.2px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 3px;
  background: #dff2ea;
  color: #155342;
  white-space: nowrap;
}

.mcd-badge.alt {
  background: #e8eef6;
  color: #1e3a5f;
}

.mcd-sep {
  color: #cbd5e1;
  padding: 0 2px;
}

.mcd-num-lbl {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: #334155;
  font-weight: 600;
}

.mcd-notice {
  font-size: 11.5px;
  font-weight: 600;
  color: #155342;
  background: #e9f7f1;
  padding: 4px 8px;
  border-radius: 4px;
}

.mcd-notice.inline-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  border: 1px solid #bce3d3;
}

.mb-num-inp {
  width: 64px;
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #0f172a;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12.4px;
  font-weight: 700;
  padding: 3.5px 6px;
  border-radius: 4px;
  text-align: right;
}

.mb-num-inp.xs {
  width: 54px;
}

.mne-calib-pills {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
}

.mb-err {
  padding: 6px 10px;
  background: #fef2f2;
  border-left: 3px solid #b91c1c;
  color: #991b1b;
  font-size: 12px;
}

.mb-kpi-band {
  display: flex;
  flex-wrap: wrap;
  gap: 0;
  padding: 4px 0 8px;
  border-bottom: 1px solid #e2e8f0;
}

.mbk-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-right: 16px;
  margin-right: 16px;
  border-right: 1px solid #e2e8f0;
}

.mbk-item:last-child {
  border-right: none;
  margin-right: 0;
}

.mbk-item span {
  font-size: 10.8px;
  color: #64748b;
}

.mbk-item strong {
  font-size: 13px;
  color: #0f172a;
}

.mbk-item em {
  font-style: normal;
  font-size: 11.5px;
  color: #64748b;
}

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.teal,
.ok {
  color: #2e6b5e !important;
}

.warn {
  color: #b45309 !important;
}

.danger {
  color: #b91c1c !important;
}

.muted {
  color: #64748b;
}

.mb-diagram-zone {
  container-type: inline-size;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-bottom: 10px;
  border-bottom: 1px solid #e2e8f0;
}

.mbd-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 13.8px;
  color: #0f172a;
}

.mb-gantt-svg {
  width: 100%;
  height: auto;
  background: #fbfdff;
  border-radius: 6px;
}

/* ==================== 原生高清晰度多板节点与因果链拓扑卡 ==================== */
.mb-board-topo {
  display: flex;
  align-items: stretch;
  gap: 6px;
  padding: 10px;
  background: #f9fcfa;
  border: 1px solid #e2ece7;
  border-radius: 8px;
  box-sizing: border-box;
  width: 100%;
  overflow: hidden;
}

.mb-board-topo.is-fork-join {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 108px minmax(0, 1fr);
  align-items: center;
  gap: 0;
  padding: 10px;
}

.mbfj-left-col {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}

.mbfj-right-col {
  display: flex;
  align-items: center;
  min-width: 0;
}

.mbfj-right-col .mb-board-card {
  width: 100%;
}

.mbfj-mid-bridge {
  position: relative;
  height: 250px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.mbfj-svg {
  width: 100%;
  height: 100%;
}

.mb-board-card {
  flex: 1 1 0;
  min-width: 0;
  background: #ffffff;
  border: 1.5px solid #cbd5e1;
  border-left: 4.5px solid var(--crit-color, #2f5568);
  border-radius: 7px;
  padding: 10px 11px;
  display: flex;
  flex-direction: column;
  gap: 7px;
  cursor: pointer;
  box-sizing: border-box;
  transition: border-color 0.15s ease, box-shadow 0.15s ease, background 0.15s ease;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
}

.mb-board-card:hover {
  border-color: #649b88;
  box-shadow: 0 4px 12px rgba(30, 111, 92, 0.08);
}

.mb-board-card.bottleneck {
  border-color: #c96b53;
}

.mb-board-card.selected {
  background: #f5fbf8;
  border-color: #1e6f5c;
  box-shadow: 0 0 0 2px rgba(30, 111, 92, 0.14);
}

.mbc-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  min-width: 0;
}

.mbc-title {
  font-size: 14.5px;
  font-weight: 700;
  color: #0f172a;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.mbc-badges {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex-shrink: 0;
}

.mbc-mode-pill {
  font-size: 11.5px;
  font-weight: 700;
  padding: 1.5px 6px;
  border-radius: 4px;
  line-height: 1.3;
  white-space: nowrap;
  flex-shrink: 0;
}

.mbc-mode-pill.real {
  background: #e6f4f0;
  border: 1px solid #99cfc2;
  color: #185c4b;
}

.mbc-mode-pill.worst {
  background: #fef3c7;
  border: 1px solid #f5b942;
  color: #8a4b08;
}

.mbc-crit-pill {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.2px;
  font-weight: 700;
  color: #ffffff;
  padding: 1.5px 6px;
  border-radius: 4px;
  line-height: 1.3;
  white-space: nowrap;
}

.mbc-hz {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  font-weight: 600;
  color: #475569;
  white-space: nowrap;
}

.mbc-board-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  min-width: 0;
}

.mbc-board-name {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12.6px;
  font-weight: 600;
  color: #64748b;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.mbc-board-name.live {
  color: #1c5848;
  font-weight: 700;
}

.mbc-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #94a3b8;
  display: inline-block;
  flex-shrink: 0;
}

.mbc-board-name.live .mbc-dot {
  background: #227860;
}

.mbc-victim-row {
  display: flex;
  align-items: center;
  min-width: 0;
}

.mbc-victim-name {
  font-size: 12.8px;
  font-weight: 600;
  color: #1e293b;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.mbc-opt {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.6px;
  color: #475569;
  background: #f1f5f9;
  padding: 1px 4px;
  border-radius: 3px;
  margin-left: 3px;
}

/* 2x2 四核网格：精简内边距让 5 字核心名在 880px 容器中也完整显示无省略号 */
.mbc-cores-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 5px;
}

.mbc-core-chip {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px 6px;
  border-radius: 4px;
  font-size: 12.2px;
  font-weight: 600;
  line-height: 1.25;
  min-width: 0;
}

.mbc-core-chip .mc-id {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.4px;
  font-weight: 700;
  padding: 0.5px 4px;
  border-radius: 3px;
  flex-shrink: 0;
}

.mbc-core-chip .mc-lbl {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.mbc-core-chip.victim {
  background: #2a4f5e;
  border: 1px solid #234350;
  color: #ffffff;
}

.mbc-core-chip.victim .mc-id {
  background: rgba(255, 255, 255, 0.18);
  color: #ffffff;
}

.mbc-core-chip.real {
  background: #e7f4ef;
  border: 1px solid #a3cfc2;
  color: #16493b;
}

.mbc-core-chip.real .mc-id {
  background: #cce6dc;
  color: #134638;
}

.mbc-core-chip.worst {
  background: #fef0e6;
  border: 1px solid #e5a385;
  color: #7c2d12;
}

.mbc-core-chip.worst .mc-id {
  background: #fbd9c4;
  color: #7c2d12;
}

.mbc-core-chip.idle {
  background: #f3f6f9;
  border: 1px solid #d7e0ea;
  color: #64748b;
}

.mbc-core-chip.idle .mc-id {
  background: #e2e8f0;
  color: #475569;
}

.mbc-meter-wrap {
  display: flex;
  flex-direction: column;
  gap: 5px;
  margin-top: auto;
}

.mbc-bar-track {
  height: 9px;
  background: #ebf0f5;
  border-radius: 4px;
  overflow: hidden;
  display: flex;
}

.mbc-bar-solo {
  height: 100%;
  background: #2f5568;
}

.mbc-bar-net {
  height: 100%;
  background: #35846f;
}

.mbc-bar-net.worst {
  background: #c46d56;
}

.mbc-lat-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: 12.2px;
  color: #334155;
  white-space: nowrap;
}

.mbc-lat-val {
  white-space: nowrap;
}

.mbc-lat-val strong {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12.6px;
  font-weight: 700;
  color: #0f172a;
}

.mbc-budget-val {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12.2px;
  font-weight: 700;
  color: #334155;
  white-space: nowrap;
  flex-shrink: 0;
}

.mbc-budget-val.tight {
  color: #b45309;
}

.mbc-budget-val.over {
  color: #b91c1c;
}

/* 紧凑三段式通信桥（上协议 · 中箭头 · 下延迟），仅占 66px 避免挤压板卡宽度 */
.mb-link-bridge {
  flex: 0 0 66px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
}

.mlb-proto {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.4px;
  font-weight: 700;
  color: #1c5848;
  background: #eef6f2;
  border: 1px solid #bcd9ce;
  border-radius: 3px;
  padding: 1px 5px;
  white-space: nowrap;
}

.mlb-ms {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.4px;
  font-weight: 700;
  color: #475569;
  white-space: nowrap;
}

.mlb-arrow-svg {
  width: 60px;
  height: 14px;
}

.mlb-pill {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.4px;
  font-weight: 700;
  color: #1c5848;
  background: #eef6f2;
  border: 1px solid #bcd9ce;
  border-radius: 4px;
  padding: 2px 6px;
  white-space: nowrap;
}

.mlb-pill.fj-top {
  position: absolute;
  top: 44px;
  left: 50%;
  transform: translateX(-50%);
}

.mlb-pill.fj-bot {
  position: absolute;
  bottom: 44px;
  left: 50%;
  transform: translateX(-50%);
}

@container (max-width: 780px) {
  .mb-board-topo {
    flex-direction: column;
  }
  .mb-link-bridge {
    flex: 0 0 auto;
    flex-direction: row;
    gap: 8px;
    padding: 2px 0;
  }
  .mlb-arrow-svg {
    transform: rotate(90deg);
    width: 28px;
  }
  .mb-board-topo.is-fork-join {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .mbfj-mid-bridge {
    height: auto;
    gap: 8px;
    padding: 4px 0;
  }
  .mbfj-svg {
    display: none;
  }
  .mlb-pill.fj-top,
  .mlb-pill.fj-bot {
    position: static;
    transform: none;
  }
}

.mb-node-editor-card {
  display: flex;
  flex-direction: column;
  gap: 9px;
  padding: 11px 14px;
  background: #f8fafc;
  border: 1px solid #dbe4ec;
  border-left: 3.5px solid var(--rvs-accent, #1e6f5c);
  border-radius: 5px;
  font-size: 13px;
}

.mne-row-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.mne-badge {
  font-weight: 700;
  color: #1e3a4c;
  margin-right: 2px;
}

.mne-row-top label,
.mne-row-sub label {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: #475569;
}

.mne-mode-switch {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.mms-sub-lbl {
  font-size: 11.5px;
  font-weight: 600;
  color: #334155;
}

.mne-seg {
  display: inline-flex;
  background: #ffffff;
  border: 1px solid #cbd5e1;
  border-radius: 4px;
  overflow: hidden;
}

.mne-seg button {
  background: transparent;
  border: none;
  border-right: 1px solid #e2e8f0;
  padding: 4px 10px;
  font-size: 11.5px;
  font-weight: 600;
  color: #334155;
  cursor: pointer;
}

.mne-seg button:last-child {
  border-right: none;
}

.mne-seg button.active {
  background: var(--rvs-accent, #1e6f5c);
  color: #ffffff;
  font-weight: 700;
}

.mne-row-sub {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding-top: 7px;
  border-top: 1px dashed #cbd5e1;
}

.mrs-tag {
  font-size: 10.8px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 3px;
}

.mrs-tag.real {
  background: #e6f4f0;
  color: #1e6f5c;
}

.mrs-tag.worst {
  background: #fef3c7;
  color: #92400e;
}

.cp-badge {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
  font-weight: 700;
  color: #334155;
  background: #e2e8f0;
  padding: 1px 5px;
  border-radius: 3px;
}

.mb-sel {
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #0f172a;
  font-size: 12.6px;
  font-weight: 600;
  padding: 4px 8px;
  border-radius: 4px;
}

.mb-sel.wide {
  min-width: 280px;
  max-width: 440px;
}

.mrs-quick-btns {
  margin-left: auto;
  display: inline-flex;
  gap: 6px;
}

.mrs-link-btn {
  background: #ffffff;
  border: 1px solid #cbd5e1;
  color: #334155;
  border-radius: 3px;
  padding: 3px 8px;
  font-size: 11.2px;
  font-weight: 600;
  cursor: pointer;
}

.mrs-link-btn:hover {
  background: #f1f5f9;
}

.mrs-link-btn.accent {
  border-color: var(--rvs-accent, #1e6f5c);
  color: var(--rvs-accent, #1e6f5c);
}

.mrs-if-chips {
  width: 100%;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 2px;
}

.if-chip {
  font-family: "Microsoft YaHei", "PingFang SC", ui-monospace, SFMono-Regular, Menlo, Consolas, sans-serif;
  font-size: 12.2px;
  background: #fff8ed;
  border: 1px solid #fed7aa;
  color: #7c2d12;
  padding: 3px 8px;
  border-radius: 4px;
}

.if-chip.idle {
  background: #f1f5f9;
  border-color: #cbd5e1;
  color: #64748b;
}

.tbl-mode-badge {
  display: inline-block;
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 5px;
  border-radius: 3px;
  margin-right: 5px;
}

.tbl-mode-badge.real {
  background: #e6f4f0;
  color: #1e6f5c;
}

.tbl-mode-badge.worst {
  background: #fef3c7;
  color: #92400e;
}

.tbl-bg-desc {
  font-size: 11.2px;
  color: #334155;
}

.mb-gantt-legend {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 11.2px;
  color: #475569;
}

.g-sw {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 2px;
  margin-right: 4px;
  vertical-align: middle;
}

.g-sw.solo {
  background: var(--rvs-accent);
}

.g-sw.net {
  background: #c46d56;
}

.g-sw.hwm {
  width: 3px;
  background: #8b3a3a;
}

.g-sw.dl {
  width: 2px;
  border-left: 2px dashed #991b1b;
}

.svg-track-lbl {
  font-family: "Microsoft YaHei", "PingFang SC", "Segoe UI", sans-serif;
  font-size: 12.5px;
  font-weight: 700;
  fill: #1e293b;
}

.svg-bar-lbl {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.6px;
  font-weight: 700;
  fill: #ffffff;
}

.svg-axis-txt {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.2px;
  fill: #475569;
}

.svg-dl-tag {
  font-family: "Microsoft YaHei", "PingFang SC", ui-monospace, sans-serif;
  font-size: 11.2px;
  font-weight: 700;
  fill: #ffffff;
}

.mb-clean-table {
  width: 100%;
  border-collapse: collapse;
  border-top: 1.5px solid #334155;
  border-bottom: 1.5px solid #334155;
  font-size: 12.6px;
}

.mb-clean-table thead th {
  text-align: left;
  padding: 8px 9px;
  font-weight: 700;
  background: #e8eef3;
  color: #1e293b;
  border-bottom: 1.5px solid #94a3b8;
  white-space: nowrap;
}

.mb-clean-table tbody td {
  padding: 8px 9px;
  border-bottom: 1px solid #cbd5e1;
}

.mb-clean-table tbody tr:nth-child(even) {
  background: #f2f5f9;
}

.mb-clean-table tbody tr:hover {
  background: #dfeee8;
  box-shadow: inset 3px 0 0 var(--rvs-accent);
}

.mb-clean-table tbody tr {
  cursor: pointer;
}

.mb-clean-table tbody tr.selected {
  background: #f1f6f9;
}

.mb-clean-table a {
  color: var(--rvs-accent);
  font-size: 11px;
}
</style>
