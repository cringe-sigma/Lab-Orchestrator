<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { useUserStore } from '../store'
import {
  boardApi,
  bookingApi,
  contentionApi,
  type AutoTuneJobData,
  type BatchJobData,
  type BoardData,
  type BookingData,
  type CProgramLibraryItem,
  type ContentionPreset,
  type ContentionRunData,
  type ContentionSchemeItem,
  type CoreInterfererSpec,
  type MultiBoardRunResponse,
  type MultiBoardScenarioTemplate,
  type VictimWorkloadSpec,
} from '../api/client'

const emit = defineEmits<{
  (e: 'switch-desktop'): void
  (e: 'open-access'): void
  (e: 'open-theme'): void
}>()

const router = useRouter()
const user = useUserStore()

type MobileTab = 'status' | 'launch' | 'results' | 'booking'
const activeTab = ref<MobileTab>('status')

// 全局状态与通知条
const loading = ref(true)
const refreshingBoardId = ref<number | null>(null)
const lockingBoardId = ref<number | null>(null)
const powerExpandedBoardId = ref<number | null>(null)
const powerBusyBoardId = ref<number | null>(null)
const toastMsg = ref('')
const errorMsg = ref('')

// 核心业务数据
const boards = ref<BoardData[]>([])
const bookings = ref<BookingData[]>([])
const runs = ref<ContentionRunData[]>([])
const batchJobs = ref<BatchJobData[]>([])
const tuneJobs = ref<AutoTuneJobData[]>([])
const schemes = ref<ContentionSchemeItem[]>([])
const presets = ref<ContentionPreset[]>([])
const cPrograms = ref<CProgramLibraryItem[]>([])
const multiScenarios = ref<MultiBoardScenarioTemplate[]>([])

// 方案启动器状态（纯按钮选择，免输参数/免改代码）
type SchemeCategory = 'saved' | 'preset' | 'multiboard'
const selectedBoardId = ref<number | null>(null)
const schemeCategory = ref<SchemeCategory>('preset')
const selectedSchemeId = ref<number | null>(null)
const selectedPresetKey = ref<string>('')
const selectedVictimKey = ref<string>('lib_bfs')
const selectedMultiKey = ref<string>('')
const selectedRounds = ref<number>(6)
const launching = ref(false)
const lastMultiResult = ref<MultiBoardRunResponse | null>(null)

// 结果页状态
type ResultCategory = 'single' | 'batch' | 'autotune'
const resultCategory = ref<ResultCategory>('single')
const expandedRunId = ref<number | null>(null)
const expandedBatchId = ref<number | null>(null)
const expandedTuneId = ref<number | null>(null)

// 手机端渐进披露：方案卡片默认仅展示名称，点击右侧 ▸ 或按 Alt+E 展开详情
const expandedMobileKeys = ref<Record<string, boolean>>({})
const hoveredMobileKey = ref<string | null>(null)

function toggleMobileDetail(key: string) {
  expandedMobileKeys.value = {
    ...expandedMobileKeys.value,
    [key]: !expandedMobileKeys.value[key],
  }
}

function onMobileKeydown(ev: KeyboardEvent) {
  if (ev.altKey && ev.code === 'KeyE' && hoveredMobileKey.value) {
    ev.preventDefault()
    toggleMobileDetail(hoveredMobileKey.value)
  }
}

const bookingBusy = ref(false)

let pollTimer: number | null = null

function showToast(msg: string) {
  toastMsg.value = msg
  errorMsg.value = ''
  window.setTimeout(() => {
    if (toastMsg.value === msg) toastMsg.value = ''
  }, 3200)
}

function showError(msg: string) {
  errorMsg.value = msg
}

const onlineBoards = computed(() =>
  boards.value.filter((b) => b.status === 'online' || b.status === 'busy'),
)

const selectedBoard = computed(
  () => boards.value.find((b) => b.id === selectedBoardId.value) || onlineBoards.value[0] || boards.value[0] || null,
)

const activeRunningRun = computed(() => runs.value.find((r) => r.status === 'running') || null)
const activeRunningBatch = computed(() => batchJobs.value.find((j) => j.status === 'running') || null)
const activeRunningTune = computed(() => tuneJobs.value.find((t) => t.status === 'running') || null)
const hasAnyRunningTask = computed(
  () => !!(activeRunningRun.value || activeRunningBatch.value || activeRunningTune.value),
)

const latestCompletedRun = computed(
  () => runs.value.find((r) => r.status === 'completed' && r.metrics?.summary) || null,
)

const activeBookings = computed(() =>
  bookings.value.filter((bk) => bk.status === 'active' || bk.status === 'pending'),
)

// 精选适合手机一键点选的受测基准按钮（优先展示收藏/实板验证通过的真实 C 程序 + 2 个经典合成基准）
interface QuickVictimOption {
  key: string
  label: string
  tag: string
  buildVictim: () => VictimWorkloadSpec
}

const quickVictimOptions = computed<QuickVictimOption[]>(() => {
  const opts: QuickVictimOption[] = []
  const preferredProgKeys = ['bfs', 'disparity', 'mshr', 'sorting', 'crc32', 'dijkstra']
  const sortedProgs = [...cPrograms.value].sort((a, b) => {
    const ai = preferredProgKeys.findIndex((k) => a.key.toLowerCase().includes(k))
    const bi = preferredProgKeys.findIndex((k) => b.key.toLowerCase().includes(k))
    const scoreA = (a.is_favorite ? -20 : 0) + (ai >= 0 ? ai : 50)
    const scoreB = (b.is_favorite ? -20 : 0) + (bi >= 0 ? bi : 50)
    return scoreA - scoreB
  })

  for (const p of sortedProgs.slice(0, 5)) {
    const shortName = p.name.split('(')[0].split('（')[0].trim()
    const defaultTags: Record<string, number | string> = {}
    for (const pt of p.param_tags || []) {
      defaultTags[pt.name] = pt.recommended ?? pt.default
    }
    opts.push({
      key: `prog:${p.key}`,
      label: shortName,
      tag: (p.shared_resources && p.shared_resources[0]) || p.category || '实板基准',
      buildVictim: () =>
        p.source_type === 'board_cmd' && p.board_path
          ? {
              core_id: 0,
              source_mode: 'real',
              kind: 'shell_cmd',
              prog_key: p.key,
              prog_label: shortName,
              working_set_kb: p.working_set_kb || 1024,
              iterations: p.default_iters || 4,
              compile_flags: p.compile_flags || '-O2',
              custom_c_code: '',
              shell_command: `${p.board_path} ${p.run_args || ''}`.trim(),
              tag_params: defaultTags,
            }
          : {
              core_id: 0,
              source_mode: 'real',
              kind: 'custom_c',
              prog_key: p.key,
              prog_label: shortName,
              working_set_kb: p.working_set_kb || 1024,
              iterations: p.default_iters || 4,
              compile_flags: p.compile_flags || '-O2',
              custom_c_code: p.c_code,
              shell_command: '',
              tag_params: defaultTags,
            },
    })
  }

  opts.push(
    {
      key: 'tpl:sliding_window_2d',
      label: '二维滑窗访存',
      tag: 'LLC 缓存敏感',
      buildVictim: () => ({
        core_id: 0,
        source_mode: 'synthetic',
        kind: 'sliding_window_2d',
        prog_key: '',
        prog_label: '二维滑窗访存',
        working_set_kb: 1024,
        iterations: 6,
        stride_bytes: 64,
        access_mode: 'write',
        duty_pct: 100,
        compile_flags: '-O2',
        custom_c_code: '',
        shell_command: '',
      }),
    },
    {
      key: 'tpl:pointer_chase_lat',
      label: '随机链表追逐',
      tag: 'DRAM 延迟敏感',
      buildVictim: () => ({
        core_id: 0,
        source_mode: 'synthetic',
        kind: 'pointer_chase_lat',
        prog_key: '',
        prog_label: '随机链表追逐',
        working_set_kb: 2048,
        iterations: 10,
        stride_bytes: 64,
        access_mode: 'read',
        duty_pct: 100,
        compile_flags: '-O2',
        custom_c_code: '',
        shell_command: '',
      }),
    },
  )
  return opts
})

const PRIMITIVE_SHORT: Record<string, string> = {
  idle: '静默',
  l2_thrash: 'LLC缓存抖动',
  stream_bw: '内存带宽流',
  row_buffer: 'DRAM行冲突',
  tlb: 'dTLB页表争用',
  ss_ptr_chase: 'MSHR指针追逐',
  bus_coherency: '总线原子争用',
  tim_duty_mixer: '占空比带宽混合',
  asm_micro: '缓存行刷新',
  custom_c: '自定义内核',
}

function summarizeInterferers(list: CoreInterfererSpec[] | undefined): string[] {
  if (!list || list.length === 0) return ['无后台干扰 (独立基线)']
  const active = list.filter((c) => c.enabled && c.primitive !== 'idle')
  if (active.length === 0) return ['后台核全静默 (独立基线)']
  return active.map((c) => {
    const lbl =
      c.source_mode === 'real' && c.real_prog_label
        ? c.real_prog_label
        : PRIMITIVE_SHORT[c.primitive] || c.primitive
    return `C${c.core_id}: ${lbl}`
  })
}

function formatSlowdown(run: ContentionRunData | null | undefined): string {
  const ratio = run?.metrics?.summary?.slowdown_ratio
  if (!ratio || !Number.isFinite(ratio)) return '—'
  return `${ratio.toFixed(2)}×`
}

function formatBoardName(boardId: number): string {
  return boards.value.find((b) => b.id === boardId)?.name || `板卡 #${boardId}`
}

function formatShortTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const mm = String(d.getMonth() + 1).padStart(2, '0')
  const dd = String(d.getDate()).padStart(2, '0')
  const hh = String(d.getHours()).padStart(2, '0')
  const mi = String(d.getMinutes()).padStart(2, '0')
  return `${mm}-${dd} ${hh}:${mi}`
}

async function loadAll(silent = false) {
  if (!silent) loading.value = true
  try {
    const [bRes, bkRes, rRes, batRes, tRes, schRes] = await Promise.all([
      boardApi.list(),
      bookingApi.list().catch(() => ({ data: [] as BookingData[] })),
      contentionApi.listRuns().catch(() => ({ data: [] as ContentionRunData[] })),
      contentionApi.listBatchJobs().catch(() => ({ data: [] as BatchJobData[] })),
      contentionApi.listAutoTuneJobs().catch(() => ({ data: [] as AutoTuneJobData[] })),
      contentionApi.listSchemes('all').catch(() => ({ data: { counts: { all: 0, mine: 0, shared_to_me: 0, platform: 0 }, schemes: [] as ContentionSchemeItem[] } })),
    ])

    boards.value = bRes.data
    bookings.value = bkRes.data
    runs.value = rRes.data
    batchJobs.value = batRes.data
    tuneJobs.value = tRes.data
    schemes.value = schRes.data.schemes || []

    if (!selectedBoardId.value || !boards.value.some((b) => b.id === selectedBoardId.value)) {
      const preferred = onlineBoards.value[0] || boards.value[0]
      selectedBoardId.value = preferred ? preferred.id : null
    }

    const llcKb = selectedBoard.value?.hw_info?.llc_kb || 1024
    const cores = selectedBoard.value?.hw_info?.cpu_cores || 4

    const [catRes, libRes, mbRes] = await Promise.all([
      contentionApi.catalog(llcKb, cores).catch(() => ({ data: { primitives: [], victim_templates: [], presets: [] as ContentionPreset[] } })),
      contentionApi.listCLibrary(selectedBoardId.value).catch(() => ({ data: { programs: [] as CProgramLibraryItem[] } })),
      contentionApi.getMultiBoardCatalog().catch(() => ({ data: { scenarios: [] as MultiBoardScenarioTemplate[], public_datasets: [] } })),
    ])

    presets.value = catRes.data.presets || []
    cPrograms.value = libRes.data.programs || []
    multiScenarios.value = mbRes.data.scenarios || []

    // 默认选中首个可用项
    if (schemes.value.length > 0 && !selectedSchemeId.value) {
      selectedSchemeId.value = schemes.value[0].id
      if (!silent) schemeCategory.value = 'saved'
    }
    if (!selectedPresetKey.value && presets.value.length > 0) {
      const nonSolo = presets.value.find((p) => p.interferers.some((c) => c.enabled && c.primitive !== 'idle'))
      selectedPresetKey.value = (nonSolo || presets.value[0]).key
    }
    if (quickVictimOptions.value.length > 0 && !quickVictimOptions.value.some((o) => o.key === selectedVictimKey.value)) {
      selectedVictimKey.value = quickVictimOptions.value[0].key
    }
    if (!selectedMultiKey.value && multiScenarios.value.length > 0) {
      selectedMultiKey.value = multiScenarios.value[0].key
    }
    if (!expandedRunId.value && runs.value.length > 0) {
      expandedRunId.value = runs.value[0].id
    }

    syncPolling()
  } catch (err: any) {
    if (!silent) {
      showError(err.response?.data?.detail || err.message || '加载平台状态失败')
    }
  } finally {
    if (!silent) loading.value = false
  }
}

function syncPolling() {
  if (hasAnyRunningTask.value) {
    if (pollTimer === null) {
      pollTimer = window.setInterval(() => {
        loadAll(true)
      }, 2500)
    }
  } else if (pollTimer !== null) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
}

async function handleMobilePower(
  b: BoardData,
  action: 'on' | 'off' | 'cycle' | 'button_short' | 'soft_reboot',
) {
  const confirmMap: Record<string, string> = {
    off: `确定远程关闭/断电 "${b.name}" 吗？`,
    cycle: `确定对 "${b.name}" 执行断电硬重启吗？`,
    soft_reboot: `确定对 "${b.name}" 执行 SSH 软重启吗？`,
  }
  if (confirmMap[action] && !window.confirm(confirmMap[action])) return
  powerBusyBoardId.value = b.id
  try {
    const res = await boardApi.powerAction(b.id, action)
    showToast(res.data.message || '远程开关指令已执行')
    await loadAll(true)
  } catch (err: any) {
    showError(err.response?.data?.detail || err.message || '远程开关操作失败')
  } finally {
    powerBusyBoardId.value = null
  }
}

async function handleCheckBoard(b: BoardData) {
  refreshingBoardId.value = b.id
  try {
    const res = await boardApi.check(b.id)
    const idx = boards.value.findIndex((x) => x.id === b.id)
    if (idx >= 0) boards.value[idx] = res.data
    showToast(`已刷新 ${b.name} 遥测 (${res.data.hw_info?.temp_c ?? '—'}°C)`)
  } catch (err: any) {
    showError(err.response?.data?.detail || '刷新开发板遥测失败')
  } finally {
    refreshingBoardId.value = null
  }
}

async function handleToggleBoardLock(b: BoardData) {
  lockingBoardId.value = b.id
  try {
    const res = b.locked_by ? await boardApi.unlock(b.id, user.isAdmin) : await boardApi.lock(b.id)
    const idx = boards.value.findIndex((x) => x.id === b.id)
    if (idx >= 0) boards.value[idx] = res.data
    showToast(b.locked_by ? `已释放 ${b.name} 独占锁` : `已锁定独占 ${b.name}`)
  } catch (err: any) {
    showError(err.response?.data?.detail || '切换板卡锁定状态失败')
  } finally {
    lockingBoardId.value = null
  }
}

function jumpToLaunchForBoard(boardId: number) {
  selectedBoardId.value = boardId
  activeTab.value = 'launch'
}

async function handleLaunchSelected() {
  if (!selectedBoard.value) {
    showError('当前没有可用开发板')
    return
  }
  errorMsg.value = ''
  launching.value = true
  lastMultiResult.value = null
  try {
    const boardId = selectedBoard.value.id
    const totalCores = selectedBoard.value.hw_info?.cpu_cores || 4

    if (schemeCategory.value === 'saved') {
      const sch = schemes.value.find((s) => s.id === selectedSchemeId.value)
      if (!sch) {
        showError('请先点选一个已保存方案')
        return
      }
      if (sch.scheme_type === 'suite' && sch.payload.configs && sch.payload.configs.length > 0) {
        const progKeys = cPrograms.value.slice(0, 2).map((p) => p.key)
        const res = await contentionApi.startBatchJob({
          name: sch.name,
          board_id: boardId,
          program_keys: progKeys.length > 0 ? progKeys : ['bfs'],
          configs: sch.payload.configs,
          rounds_per_pair: selectedRounds.value,
          cooldown_ms: 150,
        })
        batchJobs.value.unshift(res.data)
        contentionApi.markSchemeUsed(sch.id).catch(() => {})
        showToast(`已下发批量套件「${sch.name}」`)
        syncPolling()
        return
      }

      const fallbackVictim =
        quickVictimOptions.value[0]?.buildVictim() || {
          core_id: 0,
          source_mode: 'synthetic',
          kind: 'sliding_window_2d',
          working_set_kb: 1024,
          iterations: 6,
          custom_c_code: '',
          shell_command: '',
        }
      const victimSpec: VictimWorkloadSpec = sch.payload.victim
        ? { ...sch.payload.victim, core_id: sch.payload.victim.core_id ?? 0 }
        : fallbackVictim
      const vCore = victimSpec.core_id ?? 0
      const rawIfs = sch.payload.interferers || []
      const interferers: CoreInterfererSpec[] = []
      for (let cid = 0; cid < totalCores; cid++) {
        if (cid === vCore) continue
        const found = rawIfs.find((x) => x.core_id === cid) || rawIfs[interferers.length]
        if (found) {
          interferers.push({ ...found, core_id: cid })
        }
      }
      const res = await contentionApi.startRun({
        name: sch.name,
        board_id: boardId,
        rounds: selectedRounds.value,
        collect_pmu: sch.collect_pmu ?? true,
        victim: victimSpec,
        interferers,
        override_full_c_source: sch.payload.override_full_c_source || '',
      })
      runs.value.unshift(res.data)
      expandedRunId.value = res.data.id
      contentionApi.markSchemeUsed(sch.id).catch(() => {})
      showToast(`已下发方案「${sch.name}」至 ${selectedBoard.value.name}`)
      syncPolling()
      return
    }

    if (schemeCategory.value === 'preset') {
      const preset = presets.value.find((p) => p.key === selectedPresetKey.value)
      if (!preset) {
        showError('请先点选一个标准争用预设')
        return
      }
      const victimOpt =
        quickVictimOptions.value.find((o) => o.key === selectedVictimKey.value) ||
        quickVictimOptions.value[0]
      const victimSpec = victimOpt.buildVictim()
      const interferers: CoreInterfererSpec[] = []
      for (let cid = 1; cid < totalCores; cid++) {
        const src = preset.interferers[cid - 1] || preset.interferers[0]
        if (src) {
          interferers.push({
            ...src,
            core_id: cid,
            source_mode: src.source_mode || 'synthetic',
            custom_c_code:
              src.custom_c_code ||
              'for (size_t i = 0; i < len; i += 64) { buf[i] = (uint8_t)(buf[i] + 1); sink += buf[i]; }',
          })
        }
      }
      const cleanPresetTitle = preset.name.split('(')[0].trim()
      const res = await contentionApi.startRun({
        name: `${victimOpt.label}(C0) × ${cleanPresetTitle}`,
        board_id: boardId,
        rounds: selectedRounds.value,
        collect_pmu: true,
        victim: victimSpec,
        interferers,
      })
      runs.value.unshift(res.data)
      expandedRunId.value = res.data.id
      showToast(`已启动「${victimOpt.label} · ${cleanPresetTitle}」`)
      syncPolling()
      return
    }

    if (schemeCategory.value === 'multiboard') {
      const sc = multiScenarios.value.find((s) => s.key === selectedMultiKey.value)
      if (!sc) {
        showError('请先点选一个多板协同场景')
        return
      }
      const stages = sc.stages.map((st, idx) => ({
        ...st,
        board_id: idx === 0 && selectedBoard.value?.status === 'online' ? boardId : st.board_id ?? null,
      }))
      const res = await contentionApi.runMultiBoardScenario({
        scenario_key: sc.key,
        scenario_name: sc.name,
        topology_kind: sc.topology_kind,
        e2e_deadline_ms: sc.e2e_deadline_ms,
        rounds: selectedRounds.value,
        stages,
        links: sc.links,
      })
      lastMultiResult.value = res.data
      showToast(`已完成多板场景「${sc.name}」端到端时限评估`)
    }
  } catch (err: any) {
    showError(err.response?.data?.detail || err.message || '下发方案失败')
  } finally {
    launching.value = false
  }
}

async function handleStopActiveTask() {
  try {
    if (activeRunningRun.value) {
      await contentionApi.stopRun(activeRunningRun.value.id)
      showToast('已发送停止单次实验指令')
    } else if (activeRunningBatch.value) {
      await contentionApi.stopBatchJob(activeRunningBatch.value.id)
      showToast('已发送停止批量扫描指令')
    } else if (activeRunningTune.value) {
      await contentionApi.stopAutoTune(activeRunningTune.value.id)
      showToast('已发送停止自动调参指令')
    }
    await loadAll(true)
  } catch (err: any) {
    showError(err.response?.data?.detail || '停止任务失败')
  }
}

async function handleRerunHistory(run: ContentionRunData) {
  const cfg = run.config || {}
  if (!cfg.victim || !cfg.interferers) {
    showError('该历史记录缺少完整重跑配置')
    return
  }
  launching.value = true
  try {
    const res = await contentionApi.startRun({
      name: `${run.name} (手机复测)`,
      board_id: selectedBoard.value?.id || run.board_id,
      rounds: Number(cfg.rounds) || 6,
      collect_pmu: cfg.collect_pmu ?? true,
      victim: cfg.victim,
      interferers: cfg.interferers,
      override_full_c_source: cfg.override_full_c_source || '',
    })
    runs.value.unshift(res.data)
    expandedRunId.value = res.data.id
    showToast(`已重新下发「${run.name}」`)
    syncPolling()
  } catch (err: any) {
    showError(err.response?.data?.detail || '重新下发实验失败')
  } finally {
    launching.value = false
  }
}

async function handleQuickBook(minutes: number) {
  if (!selectedBoard.value) {
    showError('请先选择要预约的开发板')
    return
  }
  bookingBusy.value = true
  try {
    const now = new Date()
    const end = new Date(now.getTime() + minutes * 60 * 1000)
    const label = minutes >= 60 ? `${minutes / 60}小时` : `${minutes}分钟`
    await bookingApi.create({
      board_id: selectedBoard.value.id,
      title: `移动端快捷实验占用 (${label})`,
      start_time: now.toISOString(),
      end_time: end.toISOString(),
    })
    await loadAll(true)
    showToast(`已成功预约 ${selectedBoard.value.name} (${label})`)
  } catch (err: any) {
    showError(err.response?.data?.detail || '预约时段冲突或创建失败')
  } finally {
    bookingBusy.value = false
  }
}

async function handleCancelBooking(bk: BookingData) {
  bookingBusy.value = true
  try {
    await bookingApi.cancel(bk.id)
    await loadAll(true)
    showToast('已释放该预约时段')
  } catch (err: any) {
    showError(err.response?.data?.detail || '取消预约失败')
  } finally {
    bookingBusy.value = false
  }
}

function topPmuResources(run: ContentionRunData) {
  const topo = run.metrics?.summary?.pmu_topology
  if (!topo || topo.pmu_mode !== 'hardware_perf' || !topo.resources) return []
  return Object.values(topo.resources)
    .filter((n) => n.severity !== 'unmeasured' && (n.usage_pct || 0) > 0)
    .sort((a, b) => (b.usage_pct || 0) - (a.usage_pct || 0))
    .slice(0, 4)
}

function maxRoundMs(run: ContentionRunData): number {
  const pts = run.metrics?.rounds || []
  let m = 1
  for (const p of pts) {
    if (p.corun_ms > m) m = p.corun_ms
    if (p.solo_ms > m) m = p.solo_ms
  }
  return m
}

const mobileSettingsOpen = ref(false)

function handleLogout() {
  mobileSettingsOpen.value = false
  user.logout()
  router.push('/login')
}

onMounted(() => {
  loadAll(false)
  window.addEventListener('keydown', onMobileKeydown)
})

onUnmounted(() => {
  window.removeEventListener('keydown', onMobileKeydown)
  if (pollTimer !== null) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
})
</script>

<template>
  <div class="mpc-shell">
    <!-- 顶部紧凑移动状态头 -->
    <header class="mpc-topbar">
      <div class="mpc-brand">
        <span class="mpc-logo">LO</span>
        <div class="mpc-title-col">
          <strong>移动巡检与方案台</strong>
          <span class="mpc-online-sub">
            <i class="dot" :class="{ ok: onlineBoards.length > 0, busy: hasAnyRunningTask }"></i>
            {{
              hasAnyRunningTask
                ? '实板实验运行中'
                : `${onlineBoards.length}/${boards.length} 板在线`
            }}
          </span>
        </div>
      </div>

      <div class="mpc-top-actions">
        <button type="button" class="mpc-top-btn" title="刷新实时状态" @click="loadAll(false)">
          刷新
        </button>
        <div class="mpc-settings-wrap">
          <button
            type="button"
            class="mpc-top-btn"
            :class="{ accent: mobileSettingsOpen }"
            title="外观配色、切换桌面版、连接二维码与账号设置"
            @click="mobileSettingsOpen = !mobileSettingsOpen"
          >
            设置 {{ mobileSettingsOpen ? '▴' : '▾' }}
          </button>
          <div v-if="mobileSettingsOpen" class="mpc-settings-menu">
            <button type="button" @click="mobileSettingsOpen = false; emit('open-theme')">
              配色与排版外观
            </button>
            <button type="button" @click="mobileSettingsOpen = false; emit('switch-desktop')">
              切换为桌面完整版
            </button>
            <button type="button" @click="mobileSettingsOpen = false; emit('open-access')">
              跨端与公网连接
            </button>
            <div class="msm-sep"></div>
            <button type="button" class="danger" @click="handleLogout">
              退出登录
            </button>
          </div>
        </div>
      </div>
    </header>

    <!-- 实时反馈提示条 -->
    <div v-if="toastMsg" class="mpc-banner ok">{{ toastMsg }}</div>
    <div v-if="errorMsg" class="mpc-banner err" @click="errorMsg = ''">{{ errorMsg }} (轻触关闭)</div>

    <!-- 全局运行中实验实时横幅（任何标签页均可一键查看进度与急停） -->
    <div v-if="hasAnyRunningTask" class="mpc-running-strip">
      <div class="mrs-info">
        <span class="mrs-pulse"></span>
        <div>
          <strong>
            正在执行：{{
              activeRunningRun?.name || activeRunningBatch?.name || activeRunningTune?.name
            }}
          </strong>
          <span v-if="activeRunningRun">
            已完成 {{ activeRunningRun.metrics?.rounds?.length || 0 }} /
            {{ activeRunningRun.config?.rounds || '—' }} 轮配对测量
          </span>
          <span v-else-if="activeRunningBatch">批量干扰测试进行中...</span>
          <span v-else>最坏干扰自动搜索进行中...</span>
        </div>
      </div>
      <button type="button" class="btn-stop-sm" @click="handleStopActiveTask">■ 停止</button>
    </div>

    <!-- 主内容滚动区 -->
    <main class="mpc-main">
      <div v-if="loading" class="mpc-loading">正在同步开发板遥测与方案库...</div>

      <!-- ==================== Tab 1: 状态总览 ==================== -->
      <section v-else-if="activeTab === 'status'" class="mpc-page">
        <!-- 2x2 大字号核心指标卡 -->
        <div class="mpc-kpi-grid">
          <div class="mpc-kpi-card">
            <span>在线开发板</span>
            <strong>
              <em class="ok">{{ onlineBoards.length }}</em> / {{ boards.length }}
            </strong>
          </div>
          <div class="mpc-kpi-card" @click="activeTab = 'booking'">
            <span>当前预约排期</span>
            <strong>{{ activeBookings.length }} <small>项活跃</small></strong>
          </div>
          <div class="mpc-kpi-card" @click="activeTab = 'results'">
            <span>最新实测慢化比</span>
            <strong class="accent">{{ formatSlowdown(latestCompletedRun) }}</strong>
          </div>
          <div class="mpc-kpi-card" @click="activeTab = 'launch'">
            <span>一键可用方案</span>
            <strong>{{ schemes.length + presets.length + multiScenarios.length }} <small>套</small></strong>
          </div>
        </div>

        <!-- 开发板实时遥测与单手操作卡片 -->
        <div class="mpc-sec-head">
          <h2>开发板实时状态</h2>
          <button type="button" class="mpc-link-btn" @click="emit('open-access')">公网/扫码信息</button>
        </div>

        <div v-if="boards.length === 0" class="mpc-empty">暂无已登记开发板</div>

        <div v-for="b in boards" :key="b.id" class="mpc-board-card" :class="b.status">
          <div class="mbc-head">
            <div class="mbc-title">
              <span class="mbc-dot" :class="b.status"></span>
              <div>
                <h3>{{ b.name }}</h3>
                <code>{{ b.username ? `${b.username}@` : '' }}{{ b.host || b.serial_port }}</code>
              </div>
            </div>
            <span
              class="mbc-badge"
              :class="{
                ok: b.status === 'online' && !b.locked_by,
                warn: !!b.locked_by,
              }"
            >
              {{
                b.locked_by
                  ? `${b.locked_by_name || '成员'}占用中`
                  : b.status === 'online'
                    ? '在线空闲'
                    : '离线'
              }}
            </span>
          </div>

          <div class="mbc-telemetry">
            <div class="mbc-kv">
              <span>核心温度</span>
              <strong :class="{ hot: (b.hw_info?.temp_c || 0) >= 65 }">
                {{ b.hw_info?.temp_c !== undefined ? `${b.hw_info.temp_c} °C` : '—' }}
              </strong>
            </div>
            <div class="mbc-kv">
              <span>调频 / 主频</span>
              <strong :class="{ ok: b.hw_info?.governor === 'performance' }">
                {{ b.hw_info?.governor || '—' }}
                <template v-if="b.hw_info?.freq_mhz"> · {{ b.hw_info.freq_mhz }}MHz</template>
              </strong>
            </div>
            <div class="mbc-kv">
              <span>拓扑 / 共享 LLC</span>
              <strong>{{ b.hw_info?.cpu_cores || 4 }} 核 · {{ b.hw_info?.llc_kb || 1024 }} KiB</strong>
            </div>
            <div class="mbc-kv">
              <span>内核与负载</span>
              <strong>
                {{ b.hw_info?.is_rt_kernel ? 'PREEMPT_RT' : b.hw_info?.arch || 'Linux' }}
                <template v-if="b.hw_info?.load_avg"> ({{ b.hw_info.load_avg }})</template>
              </strong>
            </div>
          </div>

          <div class="mbc-actions">
            <button
              type="button"
              class="mpc-btn ghost"
              :disabled="refreshingBoardId === b.id"
              @click="handleCheckBoard(b)"
            >
              {{ refreshingBoardId === b.id ? '测温中...' : '刷新遥测' }}
            </button>
            <button
              type="button"
              class="mpc-btn ghost"
              :disabled="lockingBoardId === b.id"
              @click="handleToggleBoardLock(b)"
            >
              {{
                lockingBoardId === b.id
                  ? '处理中...'
                  : b.locked_by
                    ? '释放独占锁'
                    : '锁定独占'
              }}
            </button>
            <button
              type="button"
              class="mpc-btn ghost"
              @click="powerExpandedBoardId = powerExpandedBoardId === b.id ? null : b.id"
            >
              ⚡ {{ powerExpandedBoardId === b.id ? '收起电源' : '远程开关' }}
            </button>
            <button
              type="button"
              class="mpc-btn primary"
              :disabled="b.status !== 'online' && b.status !== 'busy'"
              @click="jumpToLaunchForBoard(b.id)"
            >
              选方案实测 →
            </button>
          </div>

          <div v-if="powerExpandedBoardId === b.id" class="mpc-power-strip">
            <button
              type="button"
              class="mpc-pbtn on"
              :disabled="powerBusyBoardId === b.id"
              @click="handleMobilePower(b, 'on')"
            >
              开机/上电
            </button>
            <button
              type="button"
              class="mpc-pbtn pulse"
              :disabled="powerBusyBoardId === b.id"
              @click="handleMobilePower(b, 'button_short')"
            >
              点按按键
            </button>
            <button
              type="button"
              class="mpc-pbtn cycle"
              :disabled="powerBusyBoardId === b.id"
              @click="handleMobilePower(b, 'cycle')"
            >
              硬重启
            </button>
            <button
              v-if="b.conn_type === 'ssh'"
              type="button"
              class="mpc-pbtn"
              :disabled="powerBusyBoardId === b.id || b.status !== 'online'"
              @click="handleMobilePower(b, 'soft_reboot')"
            >
              软重启
            </button>
            <button
              type="button"
              class="mpc-pbtn off"
              :disabled="powerBusyBoardId === b.id"
              @click="handleMobilePower(b, 'off')"
            >
              关机/断电
            </button>
          </div>
        </div>

        <!-- 最近一次实验结果快览卡 -->
        <div v-if="latestCompletedRun" class="mpc-latest-card" @click="activeTab = 'results'">
          <div class="mlc-top">
            <span>最近完成实测</span>
            <span class="mlc-more">查看全部结果 →</span>
          </div>
          <h4>{{ latestCompletedRun.name }}</h4>
          <div class="mlc-metrics">
            <div>
              <small>峰值慢化比</small>
              <strong class="accent">{{ formatSlowdown(latestCompletedRun) }}</strong>
            </div>
            <div>
              <small>独立基线</small>
              <strong>{{ latestCompletedRun.metrics.summary?.solo_mean_ms?.toFixed(2) || '—' }} ms</strong>
            </div>
            <div>
              <small>争用实测</small>
              <strong>{{ latestCompletedRun.metrics.summary?.corun_mean_ms?.toFixed(2) || '—' }} ms</strong>
            </div>
          </div>
        </div>

        <!-- 快捷查阅手册与演示视频入口 -->
        <router-link to="/manual" class="mpc-manual-strip">
          <span>查看功能操作手册与 1080p 树莓派实测演示视频</span>
          <span>→</span>
        </router-link>
      </section>

      <!-- ==================== Tab 2: 选方案跑（纯按钮 · 零代码零调参） ==================== -->
      <section v-else-if="activeTab === 'launch'" class="mpc-page">
        <div class="mpc-hint-box">
          移动端专注于<strong>点选成熟方案一键实测</strong>；底层 C/汇编编辑与细粒度参数标定请在电脑桌面端完成后保存至方案库。
        </div>

        <!-- 步骤 1：点选目标开发板 -->
        <div class="mpc-step-block">
          <div class="msb-title">1. 选择执行开发板</div>
          <div class="mpc-pill-row">
            <button
              v-for="b in boards"
              :key="b.id"
              type="button"
              class="mpc-board-pill"
              :class="{ active: selectedBoard?.id === b.id, offline: b.status !== 'online' && b.status !== 'busy' }"
              @click="selectedBoardId = b.id"
            >
              <span class="dot" :class="b.status"></span>
              <span>{{ b.name }}</span>
              <small v-if="b.hw_info?.temp_c !== undefined">{{ b.hw_info.temp_c }}°C</small>
            </button>
          </div>
        </div>

        <!-- 步骤 2：点选方案来源分类 -->
        <div class="mpc-step-block">
          <div class="msb-title">2. 选择争用压测方案</div>
          <div class="mpc-seg-bar">
            <button
              type="button"
              :class="{ active: schemeCategory === 'saved' }"
              @click="schemeCategory = 'saved'"
            >
              已保存方案 ({{ schemes.length }})
            </button>
            <button
              type="button"
              :class="{ active: schemeCategory === 'preset' }"
              @click="schemeCategory = 'preset'"
            >
              标准预设 ({{ presets.length }})
            </button>
            <button
              type="button"
              :class="{ active: schemeCategory === 'multiboard' }"
              @click="schemeCategory = 'multiboard'"
            >
              多板场景 ({{ multiScenarios.length }})
            </button>
          </div>

          <!-- 分支 A：电脑端保存/团队共享的自定义方案（默认仅展示方案名，点 ▸ 展开详情） -->
          <div v-if="schemeCategory === 'saved'" class="mpc-scheme-list">
            <div v-if="schemes.length === 0" class="mpc-empty">
              暂未保存自定义方案，可先切到右侧「标准预设」直接一键运行。
            </div>
            <div
              v-for="sch in schemes"
              :key="sch.id"
              class="mpc-scheme-btn"
              :class="{ selected: selectedSchemeId === sch.id }"
              :title="sch.summary_line || sch.description"
              @mouseenter="hoveredMobileKey = `sch:${sch.id}`"
              @mouseleave="hoveredMobileKey = null"
              @click="selectedSchemeId = sch.id"
            >
              <div class="msb-head">
                <strong>{{ sch.name }}</strong>
                <button
                  type="button"
                  class="mpc-exp-btn"
                  @click.stop="toggleMobileDetail(`sch:${sch.id}`)"
                >
                  {{ expandedMobileKeys[`sch:${sch.id}`] ? '▾ 收起' : '▸ 详情' }}
                </button>
              </div>
              <template v-if="expandedMobileKeys[`sch:${sch.id}`]">
                <p v-if="sch.summary_line || sch.description" class="msb-desc">
                  {{ sch.summary_line || sch.description }}
                </p>
                <div class="msb-chips">
                  <span v-for="ch in (sch.channels || []).slice(0, 4)" :key="ch" class="msb-chip">
                    {{ ch }}
                  </span>
                  <span class="msb-chip muted">{{ sch.active_cores }} 干扰核</span>
                </div>
              </template>
            </div>
          </div>

          <!-- 分支 B：内置标准争用预设 + 一键选受测程序按钮（默认仅名称） -->
          <template v-else-if="schemeCategory === 'preset'">
            <div class="mpc-sub-label">点选 Core 0 受测基准任务：</div>
            <div class="mpc-victim-grid">
              <button
                v-for="vo in quickVictimOptions"
                :key="vo.key"
                type="button"
                class="mpc-victim-btn"
                :class="{ selected: selectedVictimKey === vo.key }"
                :title="`${vo.label} (${vo.tag})`"
                @click="selectedVictimKey = vo.key"
              >
                <strong>{{ vo.label }}</strong>
              </button>
            </div>

            <div class="mpc-sub-label">点选后台多核干扰方案（点 ▸ 展开详情）：</div>
            <div class="mpc-scheme-list">
              <div
                v-for="pr in presets"
                :key="pr.key"
                class="mpc-scheme-btn"
                :class="{ selected: selectedPresetKey === pr.key }"
                :title="pr.desc"
                @mouseenter="hoveredMobileKey = `pr:${pr.key}`"
                @mouseleave="hoveredMobileKey = null"
                @click="selectedPresetKey = pr.key"
              >
                <div class="msb-head">
                  <strong>{{ pr.name.split(' (')[0] }}</strong>
                  <button
                    type="button"
                    class="mpc-exp-btn"
                    @click.stop="toggleMobileDetail(`pr:${pr.key}`)"
                  >
                    {{ expandedMobileKeys[`pr:${pr.key}`] ? '▾ 收起' : '▸ 详情' }}
                  </button>
                </div>
                <template v-if="expandedMobileKeys[`pr:${pr.key}`]">
                  <p class="msb-desc">{{ pr.desc }}</p>
                  <div class="msb-chips">
                    <span
                      v-for="chip in summarizeInterferers(pr.interferers)"
                      :key="chip"
                      class="msb-chip"
                    >
                      {{ chip }}
                    </span>
                  </div>
                </template>
              </div>
            </div>
          </template>

          <!-- 分支 C：多板协同实时场景（默认仅场景名，点 ▸ 展开流水详情） -->
          <div v-else class="mpc-scheme-list">
            <div
              v-for="sc in multiScenarios"
              :key="sc.key"
              class="mpc-scheme-btn"
              :class="{ selected: selectedMultiKey === sc.key }"
              :title="`${sc.domain_tag} · 截止时限 ${sc.e2e_deadline_ms}ms`"
              @mouseenter="hoveredMobileKey = `mb:${sc.key}`"
              @mouseleave="hoveredMobileKey = null"
              @click="selectedMultiKey = sc.key"
            >
              <div class="msb-head">
                <strong>{{ sc.name }}</strong>
                <button
                  type="button"
                  class="mpc-exp-btn"
                  @click.stop="toggleMobileDetail(`mb:${sc.key}`)"
                >
                  {{ expandedMobileKeys[`mb:${sc.key}`] ? '▾ 收起' : '▸ 详情' }}
                </button>
              </div>
              <template v-if="expandedMobileKeys[`mb:${sc.key}`]">
                <p class="msb-desc">
                  {{ sc.domain_tag }} · 截止时限 {{ sc.e2e_deadline_ms }} ms · {{ sc.stages.length }} 级节点
                </p>
                <div class="msb-chips">
                  <span v-for="st in sc.stages" :key="st.stage_id" class="msb-chip">
                    {{ st.role_code }}: {{ st.title }}
                  </span>
                </div>
              </template>
            </div>
          </div>
        </div>

        <!-- 步骤 3：轮次三档按钮 + 全宽大启动按钮 -->
        <div class="mpc-step-block">
          <div class="msb-title">3. 选择配对测量轮次并启动</div>
          <div class="mpc-seg-bar">
            <button type="button" :class="{ active: selectedRounds === 3 }" @click="selectedRounds = 3">
              快速 3 轮
            </button>
            <button type="button" :class="{ active: selectedRounds === 6 }" @click="selectedRounds = 6">
              标准 6 轮 (推荐)
            </button>
            <button type="button" :class="{ active: selectedRounds === 10 }" @click="selectedRounds = 10">
              稳态 10 轮
            </button>
          </div>

          <button
            v-if="!hasAnyRunningTask"
            type="button"
            class="mpc-launch-cta"
            :disabled="launching || !selectedBoard"
            @click="handleLaunchSelected"
          >
            {{ launching ? '正在下发至开发板...' : `▶ 立即在 ${selectedBoard?.name || '板卡'} 运行所选方案` }}
          </button>
          <button
            v-else
            type="button"
            class="mpc-launch-cta stop"
            @click="handleStopActiveTask"
          >
            ■ 实验正在运行中 · 点击紧急停止
          </button>
        </div>

        <!-- 多板场景运行完成即时结论卡 -->
        <div v-if="lastMultiResult" class="mpc-verdict-card">
          <div class="mvc-head">
            <strong>多板协同端到端评估结论</strong>
            <span class="mbc-badge" :class="lastMultiResult.deadline_met ? 'ok' : 'danger'">
              {{ lastMultiResult.deadline_met ? '满足截止期' : '截止期违约' }}
            </span>
          </div>
          <div class="mlc-metrics">
            <div>
              <small>端到端放大比</small>
              <strong class="accent">{{ lastMultiResult.e2e_if_ratio.toFixed(2) }}×</strong>
            </div>
            <div>
              <small>无争用 → 争用峰值</small>
              <strong>{{ lastMultiResult.e2e_solo_ms.toFixed(1) }} → {{ lastMultiResult.e2e_hwm_ms.toFixed(1) }} ms</strong>
            </div>
            <div>
              <small>时限余量 (Slack)</small>
              <strong :class="{ danger: lastMultiResult.e2e_slack_ms < 0 }">
                {{ lastMultiResult.e2e_slack_ms.toFixed(1) }} ms
              </strong>
            </div>
          </div>
        </div>
      </section>

      <!-- ==================== Tab 3: 结果速览 ==================== -->
      <section v-else-if="activeTab === 'results'" class="mpc-page">
        <div class="mpc-seg-bar">
          <button
            type="button"
            :class="{ active: resultCategory === 'single' }"
            @click="resultCategory = 'single'"
          >
            逐核实测 ({{ runs.length }})
          </button>
          <button
            type="button"
            :class="{ active: resultCategory === 'batch' }"
            @click="resultCategory = 'batch'"
          >
            批量矩阵 ({{ batchJobs.length }})
          </button>
          <button
            type="button"
            :class="{ active: resultCategory === 'autotune' }"
            @click="resultCategory = 'autotune'"
          >
            自动调参 ({{ tuneJobs.length }})
          </button>
        </div>

        <!-- 1) 逐核单次/多核实验结果卡片流 -->
        <template v-if="resultCategory === 'single'">
          <div v-if="runs.length === 0" class="mpc-empty">暂无实验记录，可在「选方案跑」一键发起</div>
          <div
            v-for="r in runs.slice(0, 15)"
            :key="r.id"
            class="mpc-result-card"
            :class="{ expanded: expandedRunId === r.id }"
          >
            <div
              class="mrc-header"
              @click="expandedRunId = expandedRunId === r.id ? null : r.id"
            >
              <div class="mrc-title-col">
                <strong>{{ r.name }}</strong>
                <span>{{ formatBoardName(r.board_id) }} · {{ formatShortTime(r.created_at) }}</span>
              </div>
              <div class="mrc-right">
                <strong class="mrc-ratio">{{ formatSlowdown(r) }}</strong>
                <span class="mrc-state" :class="r.status">
                  {{ r.status === 'completed' ? '完成' : r.status === 'running' ? '运行中' : r.status }}
                </span>
              </div>
            </div>

            <div v-if="r.metrics?.summary" class="mrc-kpis">
              <div>
                <small>独立基线</small>
                <strong>{{ r.metrics.summary.solo_mean_ms?.toFixed(2) ?? '—' }} ms</strong>
              </div>
              <div>
                <small>争用均值</small>
                <strong>{{ r.metrics.summary.corun_mean_ms?.toFixed(2) ?? '—' }} ms</strong>
              </div>
              <div>
                <small>p99 尾延迟</small>
                <strong>
                  {{
                    r.metrics.summary.slow_and_steady?.corun_p99_ms?.toFixed(2) ??
                    r.metrics.summary.corun_mean_ms?.toFixed(2) ??
                    '—'
                  }}
                  ms
                </strong>
              </div>
              <div>
                <small>净干扰增幅</small>
                <strong class="accent">
                  {{
                    r.metrics.summary.net_delay_pct !== undefined
                      ? `+${r.metrics.summary.net_delay_pct.toFixed(1)}%`
                      : '—'
                  }}
                </strong>
              </div>
            </div>

            <!-- 点开展开：仅在实测开启 perf 时展示硬件事件比率 + 逐轮耗时对比条 -->
            <div v-if="expandedRunId === r.id" class="mrc-detail">
              <div
                v-if="r.metrics?.summary?.max_temp_c"
                class="mrc-bottleneck-tag"
              >
                实测结温峰值：<strong>{{ r.metrics.summary.max_temp_c }}°C</strong>
                <span> · {{ r.metrics?.summary?.pmu_topology?.pmu_mode === 'hardware_perf' ? '已含 Linux perf 硬件计数' : '仅耗时测量 (未开 perf)' }}</span>
              </div>

              <div v-if="topPmuResources(r).length > 0" class="mrc-pmu-bars">
                <div v-for="node in topPmuResources(r)" :key="node.id" class="mpb-row">
                  <div class="mpb-lbl">
                    <span>{{ node.name }}</span>
                    <strong>{{ node.usage_pct.toFixed(0) }}%</strong>
                  </div>
                  <div class="mpb-track">
                    <div
                      class="mpb-fill"
                      :class="{ hot: node.usage_pct >= 65 }"
                      :style="{ width: `${Math.min(100, Math.max(4, node.usage_pct))}%` }"
                    ></div>
                  </div>
                </div>
              </div>

              <div v-if="r.metrics?.rounds && r.metrics.rounds.length > 0" class="mrc-rounds">
                <div class="mrc-sub-ttl">各轮次耗时对比（深蓝=独立基线 / 赭红=多核争用）：</div>
                <div
                  v-for="pt in r.metrics.rounds.slice(0, 8)"
                  :key="pt.round"
                  class="mrr-row"
                >
                  <span class="mrr-idx">R{{ pt.round }}</span>
                  <div class="mrr-bars">
                    <div
                      class="mrr-bar solo"
                      :style="{ width: `${Math.max(4, (pt.solo_ms / maxRoundMs(r)) * 100)}%` }"
                    ></div>
                    <div
                      class="mrr-bar corun"
                      :style="{ width: `${Math.max(4, (pt.corun_ms / maxRoundMs(r)) * 100)}%` }"
                    ></div>
                  </div>
                  <span class="mrr-val">{{ pt.slowdown.toFixed(2) }}×</span>
                </div>
              </div>

              <div v-if="r.error_reason" class="mrc-err">{{ r.error_reason }}</div>

              <button
                type="button"
                class="mpc-btn ghost full"
                :disabled="launching || hasAnyRunningTask"
                @click="handleRerunHistory(r)"
              >
                ↻ 用相同方案在当前板卡复测一次
              </button>
            </div>
          </div>
        </template>

        <!-- 2) 批量干扰测试任务卡片 -->
        <template v-else-if="resultCategory === 'batch'">
          <div v-if="batchJobs.length === 0" class="mpc-empty">暂无批量干扰测试记录</div>
          <div
            v-for="jb in batchJobs.slice(0, 12)"
            :key="jb.id"
            class="mpc-result-card"
            @click="expandedBatchId = expandedBatchId === jb.id ? null : jb.id"
          >
            <div class="mrc-header">
              <div class="mrc-title-col">
                <strong>{{ jb.name }}</strong>
                <span>
                  {{ jb.programs?.length || 0 }} 程序 × {{ jb.configs?.length || 0 }} 干扰配置 ·
                  {{ formatShortTime(jb.created_at) }}
                </span>
              </div>
              <span class="mrc-state" :class="jb.status">{{ jb.status }}</span>
            </div>
            <div v-if="expandedBatchId === jb.id && (jb.result as any)?.matrix_cells" class="mrc-detail">
              <div class="mrc-sub-ttl">峰值减速前 4 组配对结果：</div>
              <div
                v-for="cell in [...((jb.result as any).matrix_cells || [])]
                  .sort((a: any, b: any) => (b.if_trim || 0) - (a.if_trim || 0))
                  .slice(0, 4)"
                :key="cell.pair_seq"
                class="mpc-mini-row"
              >
                <span>{{ cell.prog_name }} × {{ cell.cfg_label }}</span>
                <strong>{{ Number(cell.if_trim || 1).toFixed(2) }}×</strong>
              </div>
            </div>
          </div>
        </template>

        <!-- 3) 最坏干扰搜索记录 -->
        <template v-else>
          <div v-if="tuneJobs.length === 0" class="mpc-empty">暂无最坏干扰搜索记录</div>
          <div
            v-for="tj in tuneJobs.slice(0, 12)"
            :key="tj.id"
            class="mpc-result-card"
            @click="expandedTuneId = expandedTuneId === tj.id ? null : tj.id"
          >
            <div class="mrc-header">
              <div class="mrc-title-col">
                <strong>{{ tj.name }}</strong>
                <span>预算 B={{ tj.budget }} · 套件 K={{ tj.suite_size_k }} · {{ formatShortTime(tj.created_at) }}</span>
              </div>
              <div class="mrc-right">
                <strong v-if="tj.result?.coverage?.peak_geo_slowdown" class="mrc-ratio">
                  {{ tj.result.coverage.peak_geo_slowdown.toFixed(2) }}×
                </strong>
                <span class="mrc-state" :class="tj.status">{{ tj.status }}</span>
              </div>
            </div>
            <div v-if="expandedTuneId === tj.id && tj.result?.top_suite" class="mrc-detail">
              <div class="mrc-sub-ttl">搜索产出的最坏争用包络套件 (Top-K)：</div>
              <div v-for="cand in tj.result.top_suite.slice(0, 5)" :key="cand.sig" class="mpc-mini-row">
                <span>{{ cand.label }}</span>
                <strong>{{ cand.geo_slowdown.toFixed(2) }}×</strong>
              </div>
            </div>
          </div>
        </template>
      </section>

      <!-- ==================== Tab 4: 排期预约 ==================== -->
      <section v-else-if="activeTab === 'booking'" class="mpc-page">
        <div class="mpc-step-block">
          <div class="msb-title">一键快捷占用开发板（免填时间表）</div>
          <div class="mpc-pill-row">
            <button
              v-for="b in boards"
              :key="b.id"
              type="button"
              class="mpc-board-pill"
              :class="{ active: selectedBoard?.id === b.id }"
              @click="selectedBoardId = b.id"
            >
              <span class="dot" :class="b.status"></span>
              <span>{{ b.name }}</span>
            </button>
          </div>

          <div class="mpc-quick-book-row">
            <button
              type="button"
              class="mpc-btn primary"
              :disabled="bookingBusy || !selectedBoard"
              @click="handleQuickBook(30)"
            >
              立即占用 30 分钟
            </button>
            <button
              type="button"
              class="mpc-btn primary"
              :disabled="bookingBusy || !selectedBoard"
              @click="handleQuickBook(60)"
            >
              占用 1 小时
            </button>
            <button
              type="button"
              class="mpc-btn primary"
              :disabled="bookingBusy || !selectedBoard"
              @click="handleQuickBook(120)"
            >
              占用 2 小时
            </button>
          </div>
        </div>

        <div class="mpc-sec-head">
          <h2>当前生效与待开始预约 ({{ activeBookings.length }})</h2>
        </div>

        <div v-if="activeBookings.length === 0" class="mpc-empty">
          当前没有活跃排期，所有在线板卡可随时预约使用。
        </div>

        <div v-for="bk in activeBookings" :key="bk.id" class="mpc-booking-card">
          <div class="mbk-info">
            <strong>{{ bk.title || '开发板实验预约' }}</strong>
            <span>{{ formatBoardName(bk.board_id) }}</span>
            <code>{{ formatShortTime(bk.start_time) }} → {{ formatShortTime(bk.end_time) }}</code>
          </div>
          <div class="mbk-side">
            <span class="mbc-badge" :class="bk.status === 'active' ? 'ok' : 'warn'">
              {{ bk.status === 'active' ? '生效中' : '待开始' }}
            </span>
            <button
              v-if="bk.user_id === user.userInfo?.id || user.isAdmin"
              type="button"
              class="mpc-btn ghost sm"
              :disabled="bookingBusy"
              @click="handleCancelBooking(bk)"
            >
              提前释放
            </button>
          </div>
        </div>
      </section>
    </main>

    <!-- 底部固定四格拇指导航栏（适配全面屏安全区） -->
    <nav class="mpc-tabbar" aria-label="移动端主导航">
      <button
        type="button"
        class="mpc-tab-item"
        :class="{ active: activeTab === 'status' }"
        @click="activeTab = 'status'"
      >
        <span class="mti-ico">◉</span>
        <span class="mti-txt">状态总览</span>
      </button>
      <button
        type="button"
        class="mpc-tab-item"
        :class="{ active: activeTab === 'launch' }"
        @click="activeTab = 'launch'"
      >
        <span class="mti-ico">▶</span>
        <span class="mti-txt">选方案跑</span>
      </button>
      <button
        type="button"
        class="mpc-tab-item"
        :class="{ active: activeTab === 'results' }"
        @click="activeTab = 'results'"
      >
        <span class="mti-ico">▤</span>
        <span class="mti-txt">结果速览</span>
      </button>
      <button
        type="button"
        class="mpc-tab-item"
        :class="{ active: activeTab === 'booking' }"
        @click="activeTab = 'booking'"
      >
        <span class="mti-ico">◷</span>
        <span class="mti-txt">排期占用</span>
      </button>
    </nav>
  </div>
</template>

<style scoped>
.mpc-shell {
  min-height: 100vh;
  min-height: 100dvh;
  display: flex;
  flex-direction: column;
  background: var(--rvs-bg-canvas, #f4f7fc);
  color: var(--rvs-text-main, #0f1d33);
  padding-bottom: calc(64px + env(safe-area-inset-bottom, 0px));
}

.mpc-topbar {
  position: sticky;
  top: 0;
  z-index: 60;
  height: 50px;
  padding: 0 12px;
  background: var(--rvs-bg-topbar, #ffffff);
  border-bottom: 1px solid var(--rvs-topbar-border, #d8e3f2);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.mpc-brand {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.mpc-logo {
  width: 26px;
  height: 26px;
  border-radius: 5px;
  background: var(--rvs-accent, #0154d0);
  color: #ffffff;
  font-size: 12px;
  font-weight: 800;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.mpc-title-col {
  display: flex;
  flex-direction: column;
  line-height: 1.2;
  min-width: 0;
}
.mpc-title-col strong {
  font-size: 14px;
  color: var(--rvs-topbar-text, #0f1f38);
  white-space: nowrap;
}
.mpc-online-sub {
  font-size: 11px;
  color: var(--rvs-topbar-muted, #526580);
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #94a3b8;
  display: inline-block;
  flex-shrink: 0;
}
.dot.ok,
.dot.online {
  background: #386b5e;
}
.dot.busy {
  background: var(--rvs-contention);
}

.mpc-top-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.mpc-top-btn {
  height: 32px;
  padding: 0 8px;
  border-radius: 4px;
  border: 1px solid var(--rvs-topbar-btn-border, #c2d7f8);
  background: var(--rvs-topbar-btn-bg, #f2f7ff);
  color: var(--rvs-topbar-btn-text, #0154d0);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.mpc-top-btn.accent {
  background: var(--rvs-accent, #0154d0);
  border-color: var(--rvs-accent, #0154d0);
  color: #ffffff;
}
.mpc-top-btn.muted {
  background: transparent;
  color: var(--rvs-topbar-muted, #526580);
}

.mpc-settings-wrap {
  position: relative;
}
.mpc-settings-menu {
  position: absolute;
  right: 0;
  top: calc(100% + 6px);
  min-width: 172px;
  background: var(--rvs-bg-panel, #ffffff);
  border: 1px solid var(--rvs-border-strong, #b0c5be);
  border-radius: 6px;
  box-shadow: 0 10px 26px rgba(15, 23, 42, 0.18);
  padding: 5px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  z-index: 400;
}
.mpc-settings-menu button {
  background: transparent;
  border: none;
  border-radius: 4px;
  padding: 9px 11px;
  text-align: left;
  font-size: 13px;
  font-weight: 600;
  color: var(--rvs-text-main, #162925);
  cursor: pointer;
}
.mpc-settings-menu button:active,
.mpc-settings-menu button:hover {
  background: var(--rvs-accent-soft, #eaf7f4);
  color: var(--rvs-accent, #0f5c4d);
}
.mpc-settings-menu button.danger {
  color: var(--rvs-danger, #b9382c);
}
.msm-sep {
  height: 1px;
  background: var(--rvs-border, #cfddd8);
  margin: 3px 4px;
}

.mpc-banner {
  margin: 8px 12px 0;
  padding: 9px 12px;
  border-radius: 4px;
  font-size: 13px;
  font-weight: 600;
}
.mpc-banner.ok {
  background: #e7f3ef;
  border: 1px solid #abd0c4;
  color: #25584b;
}
.mpc-banner.err {
  background: #f8ece9;
  border: 1px solid #dfb9b0;
  color: #8f3d2b;
}

.mpc-running-strip {
  margin: 8px 12px 0;
  padding: 10px 12px;
  background: #f9eee9;
  border: 1px solid #dfb6a9;
  border-left: 4px solid var(--rvs-contention);
  border-radius: 4px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.mrs-info {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
}
.mrs-pulse {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: var(--rvs-contention);
  flex-shrink: 0;
}
.mrs-info strong {
  display: block;
  font-size: 13px;
  color: #5a271b;
}
.mrs-info span {
  display: block;
  font-size: 11.5px;
  color: #7c4234;
}
.btn-stop-sm {
  height: 36px;
  padding: 0 12px;
  border-radius: 4px;
  border: 1px solid #9e4736;
  background: #9e4736;
  color: #ffffff;
  font-size: 12.5px;
  font-weight: 700;
  flex-shrink: 0;
  cursor: pointer;
}

.mpc-main {
  flex: 1;
  width: 100%;
  max-width: 680px;
  margin: 0 auto;
  padding: 12px;
}

.mpc-loading,
.mpc-empty {
  background: #fcfdfd;
  border: 1px dashed #c4d0dc;
  border-radius: 6px;
  padding: 22px 14px;
  text-align: center;
  font-size: 13.5px;
  color: #566473;
}

.mpc-page {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.mpc-kpi-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.mpc-kpi-card {
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border);
  border-top: 2px solid var(--rvs-accent-bright, var(--rvs-accent));
  border-radius: var(--rvs-radius, 6px);
  padding: 11px 13px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.mpc-kpi-card span {
  font-size: 12px;
  color: var(--rvs-text-muted);
  font-weight: 600;
}
.mpc-kpi-card strong {
  font-size: 21px;
  font-weight: 700;
  color: var(--rvs-text-main);
  font-family: 'Consolas', 'Segoe UI', sans-serif;
}
.mpc-kpi-card strong em.ok {
  font-style: normal;
  color: var(--rvs-ok);
}
.mpc-kpi-card strong.accent {
  color: var(--rvs-contention);
}
.mpc-kpi-card strong small {
  font-size: 12px;
  font-weight: 600;
  color: #64748b;
}

.mpc-sec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 2px;
}
.mpc-sec-head h2 {
  font-size: 14.5px;
  font-weight: 700;
  color: #1f2a36;
}
.mpc-link-btn {
  background: none;
  border: none;
  color: var(--rvs-accent);
  font-size: 12.5px;
  font-weight: 700;
  cursor: pointer;
}

.mpc-board-card {
  background: #fcfdfd;
  border: 1px solid #cfd8e1;
  border-radius: 6px;
  padding: 13px;
  display: flex;
  flex-direction: column;
  gap: 11px;
}
.mbc-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 8px;
}
.mbc-title {
  display: flex;
  align-items: center;
  gap: 9px;
}
.mbc-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: #94a3b8;
  flex-shrink: 0;
}
.mbc-dot.online {
  background: #386b5e;
}
.mbc-title h3 {
  font-size: 15.5px;
  font-weight: 700;
  color: #1f2a36;
}
.mbc-title code {
  font-size: 11.5px;
  color: #566473;
  font-family: 'Consolas', monospace;
}

.mbc-badge {
  font-size: 11.5px;
  font-weight: 700;
  padding: 3px 8px;
  border-radius: 4px;
  background: #e8eef3;
  color: #495867;
  white-space: nowrap;
}
.mbc-badge.ok {
  background: #e6f3ef;
  color: #2c6254;
}
.mbc-badge.warn {
  background: #f6efe2;
  color: #825b28;
}
.mbc-badge.danger {
  background: #f8ece9;
  color: #9e4736;
}

.mbc-telemetry {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  background: #f3f6f8;
  border: 1px solid #dde5ec;
  border-radius: 4px;
  padding: 10px;
}
.mbc-kv {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.mbc-kv span {
  font-size: 11px;
  color: #64748b;
}
.mbc-kv strong {
  font-size: 13px;
  color: #1f2a36;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.mbc-kv strong.ok {
  color: #2c6254;
}
.mbc-kv strong.hot {
  color: #9e4736;
}

.mbc-actions {
  display: grid;
  grid-template-columns: 1fr 1fr 1.25fr;
  gap: 7px;
}

.mpc-btn {
  min-height: 42px;
  padding: 0 10px;
  border-radius: 5px;
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
  border: 1px solid #c2ced9;
  background: #f5f8fa;
  color: #253544;
}
.mpc-btn.primary {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}
.mpc-btn.full {
  width: 100%;
}
.mpc-btn.sm {
  min-height: 34px;
  font-size: 12px;
}
.mpc-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.mpc-latest-card,
.mpc-verdict-card {
  background: #fcfdfd;
  border: 1px solid #cfd8e1;
  border-left: 4px solid var(--rvs-accent);
  border-radius: 6px;
  padding: 12px 13px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.mlc-top,
.mvc-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  color: #566473;
}
.mlc-more {
  color: var(--rvs-accent);
  font-weight: 700;
}
.mpc-latest-card h4 {
  font-size: 14.5px;
  color: #1f2a36;
}
.mlc-metrics {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
  background: #f3f6f8;
  padding: 8px 10px;
  border-radius: 4px;
}
.mlc-metrics small {
  display: block;
  font-size: 11px;
  color: #64748b;
}
.mlc-metrics strong {
  font-size: 14px;
  color: #1f2a36;
  font-family: 'Consolas', sans-serif;
}
.mlc-metrics strong.accent {
  color: var(--rvs-contention);
}
.mlc-metrics strong.danger {
  color: #9e4736;
}

.mpc-manual-strip {
  background: #fcfdfd;
  border: 1px solid #cfd8e1;
  border-radius: 6px;
  padding: 12px 14px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  text-decoration: none;
  color: var(--rvs-accent);
  font-size: 13px;
  font-weight: 700;
}

/* ===== Tab 2: 选方案跑 ===== */
.mpc-hint-box {
  background: #e9f0f5;
  border: 1px solid #c5d5e2;
  border-radius: 5px;
  padding: 9px 11px;
  font-size: 12.2px;
  color: #294354;
  line-height: 1.45;
}

.mpc-step-block {
  background: #fcfdfd;
  border: 1px solid #cfd8e1;
  border-radius: 6px;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.msb-title {
  font-size: 13.5px;
  font-weight: 700;
  color: #1f2a36;
}
.mpc-sub-label {
  font-size: 12px;
  font-weight: 700;
  color: #4b5b6b;
  margin-top: 2px;
}

.mpc-pill-row {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.mpc-board-pill {
  min-height: 42px;
  padding: 0 13px;
  border-radius: 5px;
  border: 1px solid #c4d0dc;
  background: #f4f7f9;
  color: #1f2a36;
  font-size: 13.5px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  cursor: pointer;
}
.mpc-board-pill.active {
  background: var(--rvs-accent-soft);
  border: 2px solid var(--rvs-accent);
  color: var(--rvs-accent);
}
.mpc-board-pill small {
  font-size: 11.5px;
  color: #566473;
  font-weight: 600;
}

.mpc-seg-bar {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 6px;
  background: #e9eef3;
  padding: 4px;
  border-radius: 6px;
}
.mpc-seg-bar button {
  min-height: 38px;
  border: none;
  border-radius: 4px;
  background: transparent;
  color: #435364;
  font-size: 12.5px;
  font-weight: 700;
  cursor: pointer;
  padding: 0 4px;
}
.mpc-seg-bar button.active {
  background: var(--rvs-accent);
  color: #ffffff;
}

.mpc-victim-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
.mpc-victim-btn {
  min-height: 52px;
  padding: 8px 10px;
  border-radius: 5px;
  border: 1px solid #cdd7e1;
  background: #f7f9fb;
  text-align: left;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 2px;
  cursor: pointer;
}
.mpc-victim-btn.selected {
  background: var(--rvs-accent-soft);
  border: 2px solid var(--rvs-accent);
}
.mpc-victim-btn strong {
  font-size: 13px;
  color: #1f2a36;
}
.mpc-victim-btn span {
  font-size: 11px;
  color: #566473;
}

.mpc-scheme-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.mpc-scheme-btn {
  width: 100%;
  text-align: left;
  padding: 11px 12px;
  border-radius: 6px;
  border: 1px solid #cfd8e1;
  background: #f9fbfc;
  display: flex;
  flex-direction: column;
  gap: 6px;
  cursor: pointer;
}
.mpc-scheme-btn.selected {
  background: var(--rvs-accent-soft);
  border: 2px solid var(--rvs-accent);
}
.msb-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}
.msb-head strong {
  font-size: 14px;
  color: #1f2a36;
}
.msb-tag {
  font-size: 11px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 3px;
  background: #e2ebf2;
  color: var(--rvs-accent);
  white-space: nowrap;
}
.msb-check {
  font-size: 12px;
  font-weight: 800;
  color: #2c6254;
  white-space: nowrap;
}
.mpc-exp-btn {
  border: 1px solid var(--rvs-border);
  background: var(--rvs-bg-panel);
  color: var(--rvs-text-muted);
  font-size: 11px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 4px;
  cursor: pointer;
  white-space: nowrap;
}

.msb-desc {
  font-size: 12px;
  color: #566473;
  line-height: 1.4;
}
.msb-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.msb-chip {
  font-size: 11px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 3px;
  background: #ffffff;
  border: 1px solid #cbd6e0;
  color: #334354;
}
.msb-chip.muted {
  color: #64748b;
}

.mpc-launch-cta {
  min-height: 48px;
  width: 100%;
  border-radius: 6px;
  border: 1px solid var(--rvs-accent);
  background: var(--rvs-accent);
  color: #ffffff;
  font-size: 15px;
  font-weight: 700;
  cursor: pointer;
}
.mpc-launch-cta.stop {
  background: #9e4736;
  border-color: #883a2b;
}
.mpc-launch-cta:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

/* ===== Tab 3: 结果速览 ===== */
.mpc-result-card {
  background: #fcfdfd;
  border: 1px solid #cfd8e1;
  border-radius: 6px;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 9px;
}
.mrc-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
  cursor: pointer;
}
.mrc-title-col {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.mrc-title-col strong {
  font-size: 14px;
  color: #1f2a36;
  word-break: break-word;
}
.mrc-title-col span {
  font-size: 11.5px;
  color: #64748b;
}
.mrc-right {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 3px;
  flex-shrink: 0;
}
.mrc-ratio {
  font-size: 18px;
  font-weight: 800;
  color: var(--rvs-contention);
  font-family: 'Consolas', sans-serif;
}
.mrc-state {
  font-size: 11px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 3px;
  background: #e9eef3;
  color: #566473;
}
.mrc-state.completed {
  background: #e6f3ef;
  color: #2c6254;
}
.mrc-state.running {
  background: #f9eee9;
  color: var(--rvs-contention);
}

.mrc-kpis {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 6px;
  background: #f3f6f8;
  padding: 8px;
  border-radius: 4px;
}
.mrc-kpis small {
  display: block;
  font-size: 10.5px;
  color: #64748b;
}
.mrc-kpis strong {
  font-size: 12.5px;
  color: #1f2a36;
  font-family: 'Consolas', sans-serif;
}
.mrc-kpis strong.accent {
  color: var(--rvs-contention);
}

.mrc-detail {
  border-top: 1px dashed #d5dfe7;
  padding-top: 9px;
  display: flex;
  flex-direction: column;
  gap: 9px;
}
.mrc-bottleneck-tag {
  font-size: 12px;
  background: #f8f2ef;
  border: 1px solid #e4c8bd;
  color: #6e3526;
  padding: 6px 9px;
  border-radius: 4px;
}
.mrc-pmu-bars {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.mpb-lbl {
  display: flex;
  justify-content: space-between;
  font-size: 11.5px;
  color: #3a4a5a;
  margin-bottom: 2px;
}
.mpb-track {
  height: 7px;
  background: #e6ecf1;
  border-radius: 4px;
  overflow: hidden;
}
.mpb-fill {
  height: 100%;
  background: var(--rvs-accent);
}
.mpb-fill.hot {
  background: var(--rvs-contention);
}

.mrc-sub-ttl {
  font-size: 11.5px;
  font-weight: 700;
  color: #4b5b6b;
}
.mrc-rounds {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.mrr-row {
  display: grid;
  grid-template-columns: 28px 1fr 44px;
  align-items: center;
  gap: 7px;
  font-size: 11px;
}
.mrr-idx {
  color: #64748b;
  font-family: 'Consolas', monospace;
}
.mrr-bars {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.mrr-bar {
  height: 5px;
  border-radius: 2px;
}
.mrr-bar.solo {
  background: var(--rvs-accent);
}
.mrr-bar.corun {
  background: var(--rvs-contention);
}
.mrr-val {
  text-align: right;
  font-weight: 700;
  font-family: 'Consolas', monospace;
  color: #1f2a36;
}
.mrc-err {
  font-size: 12px;
  color: #9e4736;
  background: #f8ece9;
  padding: 6px 8px;
  border-radius: 4px;
}
.mpc-mini-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  padding: 5px 0;
  border-bottom: 1px solid #eef2f6;
}
.mpc-mini-row strong {
  color: var(--rvs-contention);
  font-family: 'Consolas', monospace;
}

/* ===== Tab 4: 排期预约 ===== */
.mpc-quick-book-row {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 7px;
}
.mpc-booking-card {
  background: #fcfdfd;
  border: 1px solid #cfd8e1;
  border-radius: 6px;
  padding: 12px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
}
.mbk-info {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.mbk-info strong {
  font-size: 14px;
  color: #1f2a36;
}
.mbk-info span {
  font-size: 12px;
  color: #4b5b6b;
}
.mbk-info code {
  font-size: 11.5px;
  color: #566473;
  font-family: 'Consolas', monospace;
}
.mbk-side {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 6px;
}

/* ===== 底部四格拇指导航栏 ===== */
.mpc-tabbar {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 70;
  height: calc(58px + env(safe-area-inset-bottom, 0px));
  padding-bottom: env(safe-area-inset-bottom, 0px);
  background: var(--rvs-bg-panel, #ffffff);
  border-top: 1px solid var(--rvs-border, #d8e2ef);
  display: grid;
  grid-template-columns: repeat(4, 1fr);
}
.mpc-tab-item {
  border: none;
  background: transparent;
  color: var(--rvs-text-muted);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  cursor: pointer;
}
.mpc-tab-item.active {
  color: var(--rvs-accent);
  background: var(--rvs-accent-soft);
  font-weight: 800;
}
.mti-ico {
  font-size: 16px;
  line-height: 1;
}
.mti-txt {
  font-size: 11.5px;
  font-weight: 700;
}
.mpc-power-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--rvs-border, #d8e2ef);
}
.mpc-pbtn {
  flex: 1 1 auto;
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #1e293b;
  font-size: 12px;
  font-weight: 700;
  padding: 6px 8px;
  border-radius: 6px;
  cursor: pointer;
}
.mpc-pbtn.on {
  background: #ecfdf5;
  border-color: #8cc9b0;
  color: #0f5132;
}
.mpc-pbtn.pulse {
  background: #eff6ff;
  border-color: #93c5fd;
  color: #1e40af;
}
.mpc-pbtn.cycle {
  background: #fffbeb;
  border-color: #fcd34d;
  color: #92400e;
}
.mpc-pbtn.off {
  background: #fef2f2;
  border-color: #fca5a5;
  color: #991b1b;
}
</style>
