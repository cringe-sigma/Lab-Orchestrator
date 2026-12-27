<script setup lang="ts">
import { ref, computed, watch, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import MultiChartGallery from './MultiChartGallery.vue'
import MulticoreAttributionPanel from './MulticoreAttributionPanel.vue'
import AvionicsComplianceReportPanel from './AvionicsComplianceReportPanel.vue'
import { matchesSemanticSearch } from '../utils/semanticSearch'
import {
  contentionApi,
  type DataLedgerBatchCatalogItem,
  type DataLedgerBoardCatalogItem,
  type DataLedgerRow,
  type CoreInterfererSpec,
} from '../api/client'

const props = defineProps<{
  boardId: number
  boardName: string
}>()

const emit = defineEmits<{
  (e: 'apply-config', payload: { interferers: CoreInterfererSpec[]; label: string }): void
  (e: 'enqueue-batch', payload: { interferers: CoreInterfererSpec[]; label: string }): void
}>()

// ===== 数据源与原始台账（默认仅展示开发板真实测量数据，不混入内置示例集） =====
const loading = ref(false)
const includeReference = ref(false)
const serverRows = ref<DataLedgerRow[]>([])
const importedRows = ref<DataLedgerRow[]>([])
const boardsCatalog = ref<DataLedgerBoardCatalogItem[]>([])
const experimentBatches = ref<DataLedgerBatchCatalogItem[]>([])
const liveCount = ref(0)
const errMsg = ref('')
const okToast = ref('')
const importInputRef = ref<HTMLInputElement | null>(null)

const route = useRoute()
const router = useRouter()

type WbViewKey = 'attribution' | 'grid' | 'charts' | 'pivot' | 'diff' | 'explorer' | 'avionics'
function resolveWbViewFromQuery(q: unknown): WbViewKey {
  if (
    q === 'attribution' ||
    q === 'grid' ||
    q === 'charts' ||
    q === 'pivot' ||
    q === 'diff' ||
    q === 'explorer' ||
    q === 'avionics'
  ) {
    return q
  }
  return 'charts'
}

// ===== 工作簿子视图（支持 URL ?tab=workbook&wb=... 直达） =====
const wbView = ref<WbViewKey>(resolveWbViewFromQuery(route.query.wb))

watch(
  () => route.query.wb,
  (q) => {
    const next = resolveWbViewFromQuery(q)
    if (wbView.value !== next) wbView.value = next
  },
)

function switchWbView(k: WbViewKey) {
  wbView.value = k
  if (route.path === '/contention' && route.query.tab === 'workbook' && route.query.wb !== k) {
    router.replace({ path: '/contention', query: { ...route.query, tab: 'workbook', wb: k } })
  }
}

// ===== 跨板 + 批次 + 通道家族 + 多维分类筛选状态 =====
const filterBoardId = ref<string>('ALL')
const filterBatchKey = ref<string>('ALL')
const filterChannelFamily = ref<string>('ALL')
const filterSource = ref<string>('ALL')
const filterProgram = ref<string>('ALL')
const filterChannel = ref<string>('ALL')
const filterCores = ref<string>('ALL')
const filterIfBand = ref<string>('ALL')
const filterGroup = ref<string>('ALL')
const filterCuration = ref<'NORMAL' | 'STARRED' | 'SIG_ONLY' | 'MASKED_ONLY' | 'ARCHIVED'>('NORMAL')
const searchKeyword = ref<string>('')

// ===== 表格排序、自定义列开关与批量勾选整理 =====
type SortField =
  | 'program_name'
  | 'config_label'
  | 'rounds_n'
  | 'active_cores'
  | 'total_ws_kb'
  | 'solo_ms'
  | 'min_ms'
  | 'mean_ms'
  | 'p95_ms'
  | 'hwm_ms'
  | 'net_delay_ms'
  | 'net_pct'
  | 'if_trim'
  | 'hwm_if'
  | 'cv_pct'
  | 'temp_c'

const sortBy = ref<SortField>('hwm_if')
const sortDir = ref<'asc' | 'desc'>('desc')

const colGroups = ref({
  baseTime: true,
  quantilesHwm: true,
  netSlowdown: true,
  stabilityTemp: false,
  coreSummary: false,
  curationNote: false,
})

const selectedUids = ref<string[]>([])
const batchGroupInput = ref<string>('多通道对比')
const batchNoteInput = ref<string>('')

// 单行详情/批注编辑抽屉
const detailRow = ref<DataLedgerRow | null>(null)
const editGroupVal = ref('')
const editNoteVal = ref('')

// ===== A/B 差分对比篮 =====
const compareUids = ref<string[]>([])
const baselineUid = ref<string>('')

// ===== 多维透视表配置 =====
const pivotDim = ref<'program_name' | 'dominant_channel' | 'active_cores' | 'dataset_group' | 'source_title'>('program_name')
const crossRowDim = ref<'program_name' | 'dataset_group' | 'source_title'>('program_name')
const crossColDim = ref<'dominant_channel' | 'active_cores' | 'dataset_group'>('dominant_channel')
const crossMetric = ref<'geo_if' | 'max_hwm_if' | 'mean_net_pct' | 'count'>('geo_if')

// ===== 双轴关联探索与五格式导出配置 =====
type NumericFieldKey = 'total_ws_kb' | 'active_cores' | 'solo_ms' | 'net_delay_ms' | 'net_pct' | 'if_trim' | 'hwm_if' | 'p95_ms' | 'cv_pct'
const scatterX = ref<NumericFieldKey>('total_ws_kb')
const scatterY = ref<NumericFieldKey>('hwm_if')
const scatterColorBy = ref<'channel' | 'cores' | 'starred'>('channel')

const exportScope = ref<'filtered' | 'starred' | 'selected' | 'pivot'>('filtered')
const exportFormat = ref<'csv' | 'latex' | 'markdown' | 'python' | 'json'>('latex')

const channelLabels: Record<string, string> = {
  hetero: '多类型混合施压测试',
  cache: '共享缓存写入测试',
  memory: '主存连续流测试',
  row_buffer: '跨行步长访存测试',
  tlb: '跨页步长访存测试',
  ss_ptr_chase: '随机指针链测试',
  bus_coherency: '原子锁争用测试',
  tim_duty_mixer: '占空比混合访存测试',
  asm_micro: '缓存行刷回测试 (ARM64)',
  custom_c: '自定义 C 施压程序',
  idle: '无后台干扰基线',
}

function sourceKindLabel(kind: string): string {
  if (kind === 'SINGLE') return '实板单测'
  if (kind === 'BATCH') return '实板批跑'
  if (kind === 'AUTOTUNE') return '实板调参'
  if (kind === 'IMPORT') return '外部导入'
  if (kind === 'REF') return '内置示例'
  return kind
}

const numericAxisMeta: Record<NumericFieldKey, string> = {
  total_ws_kb: '后台活跃总工作集 (KiB)',
  active_cores: '激活干扰核数 (Cores)',
  solo_ms: '单核隔离基线 T_solo (ms)',
  net_delay_ms: '净争用延迟 ΔT (ms)',
  net_pct: '净争用延迟增幅 ΔT (%)',
  if_trim: '平均减速比 IF (×)',
  hwm_if: '高水位上界减速比 HWM_IF (×)',
  p95_ms: 'P95 分位耗时 (ms)',
  cv_pct: '运行抖动变异系数 CV (%)',
}

function notifyOk(msg: string) {
  okToast.value = msg
  setTimeout(() => {
    if (okToast.value === msg) okToast.value = ''
  }, 4000)
}

async function loadLedger() {
  loading.value = true
  errMsg.value = ''
  try {
    // 默认拉取全平台所有开发板的实测数据，防止切换到新接入开发板 (如 pi5) 时其它开发板的已有实测记录被静默隐藏
    const res = await contentionApi.getDataLedger(undefined, includeReference.value)
    serverRows.value = res.data.rows
    boardsCatalog.value = res.data.boards_catalog || []
    experimentBatches.value = res.data.experiment_batches || []
    liveCount.value = res.data.live_count
    // 默认预装两条同程序不同干扰的对比项供 A/B 差分视图开箱检视
    if (compareUids.value.length === 0 && res.data.rows.length >= 2) {
      const firstProg = res.data.rows[0].program_name
      const sameProg = res.data.rows.filter((r) => r.program_name === firstProg).slice(0, 3)
      if (sameProg.length >= 2) {
        compareUids.value = sameProg.map((r) => r.uid)
        baselineUid.value = sameProg[0].uid
      }
    }
  } catch (err: any) {
    errMsg.value = `加载实验数据总库失败：${err.response?.data?.detail || err.message}`
  } finally {
    loading.value = false
  }
}

watch(
  () => includeReference.value,
  () => {
    loadLedger()
  },
)

onMounted(() => {
  loadLedger()
})

const allRows = computed<DataLedgerRow[]>(() => [...importedRows.value, ...serverRows.value])

function resolveRowChannelFamily(r: DataLedgerRow): string {
  const llc = Math.max(128, r.board_llc_kb || 1024)
  if (r.channel_family && r.channel_family !== 'IDLE_BASE') {
    if (r.channel_family === 'LLC_CACHE' && r.total_ws_kb > llc) return 'CACHE_SPILL'
    return r.channel_family
  }
  const p = (r.dominant_channel || '').toLowerCase()
  if (p === 'hetero') return 'HETERO_MULTI'
  if (p === 'row_buffer') return 'DRAM_ROW'
  if (p === 'tlb') return 'MMU_TLB'
  if (p === 'bus_coherency') return 'BUS_COH'
  if (p === 'cache' || p === 'asm_micro') return r.total_ws_kb > llc ? 'CACHE_SPILL' : 'LLC_CACHE'
  if (p === 'idle') return 'IDLE_BASE'
  return 'MEM_BW'
}

const CHANNEL_FAMILY_PILLS: Array<{ key: string; label: string }> = [
  { key: 'ALL', label: '全部施压测试类型' },
  { key: 'LLC_CACHE', label: '缓存写入测试(≤LLC)' },
  { key: 'CACHE_SPILL', label: '缓存溢出测试(>LLC)' },
  { key: 'MEM_BW', label: '主存连续流测试' },
  { key: 'DRAM_ROW', label: '跨行步长测试' },
  { key: 'MMU_TLB', label: '跨页步长测试' },
  { key: 'BUS_COH', label: '原子锁争用测试' },
  { key: 'HETERO_MULTI', label: '多类型混合测试' },
]

const channelFamilyCounts = computed(() => {
  const m: Record<string, number> = { ALL: 0 }
  for (const r of allRows.value) {
    if (r.archived) continue
    if (filterBoardId.value !== 'ALL' && String(r.board_id) !== filterBoardId.value) continue
    if (filterBatchKey.value !== 'ALL' && r.batch_key !== filterBatchKey.value) continue
    m.ALL = (m.ALL || 0) + 1
    const fam = resolveRowChannelFamily(r)
    m[fam] = (m[fam] || 0) + 1
  }
  return m
})

const boardFilterPills = computed(() => {
  const counts = new Map<number, { id: number; name: string; count: number }>()
  for (const b of boardsCatalog.value) {
    counts.set(b.id, { id: b.id, name: b.name, count: 0 })
  }
  for (const r of allRows.value) {
    if (r.archived) continue
    const cur = counts.get(r.board_id)
    if (cur) cur.count++
    else counts.set(r.board_id, { id: r.board_id, name: r.board_name, count: 1 })
  }
  return Array.from(counts.values())
})

const visibleBatchesForBoard = computed(() => {
  if (filterBoardId.value === 'ALL') return experimentBatches.value
  return experimentBatches.value.filter((b) => String(b.board_id) === filterBoardId.value)
})

const hasActiveFilters = computed(
  () =>
    filterBoardId.value !== 'ALL' ||
    filterBatchKey.value !== 'ALL' ||
    filterChannelFamily.value !== 'ALL' ||
    filterSource.value !== 'ALL' ||
    filterProgram.value !== 'ALL' ||
    filterChannel.value !== 'ALL' ||
    filterCores.value !== 'ALL' ||
    filterIfBand.value !== 'ALL' ||
    filterGroup.value !== 'ALL' ||
    filterCuration.value !== 'NORMAL' ||
    Boolean(searchKeyword.value.trim()),
)

const facetPrograms = computed(() =>
  Array.from(new Set(allRows.value.map((r) => r.program_name))).sort(),
)
const facetChannels = computed(() =>
  Array.from(new Set(allRows.value.map((r) => r.dominant_channel))).sort(),
)
const facetGroups = computed(() =>
  Array.from(new Set(allRows.value.map((r) => r.dataset_group).filter(Boolean))).sort(),
)

const filteredRows = computed<DataLedgerRow[]>(() => {
  const kw = searchKeyword.value.trim().toLowerCase()
  const list = allRows.value.filter((r) => {
    if (filterCuration.value === 'ARCHIVED') {
      if (!r.archived) return false
    } else {
      if (r.archived) return false
      if (filterCuration.value === 'STARRED' && !r.starred) return false
      if (filterCuration.value === 'SIG_ONLY' && !r.significant_3pct) return false
      if (filterCuration.value === 'MASKED_ONLY' && r.significant_3pct) return false
    }

    if (filterBoardId.value !== 'ALL' && String(r.board_id) !== filterBoardId.value) return false
    if (filterBatchKey.value !== 'ALL' && r.batch_key !== filterBatchKey.value) return false
    if (filterChannelFamily.value !== 'ALL' && resolveRowChannelFamily(r) !== filterChannelFamily.value) return false
    if (filterSource.value !== 'ALL' && r.source_kind !== filterSource.value) return false
    if (filterProgram.value !== 'ALL' && r.program_name !== filterProgram.value) return false
    if (filterChannel.value !== 'ALL' && r.dominant_channel !== filterChannel.value) return false

    if (filterCores.value === '1' && r.active_cores !== 1) return false
    if (filterCores.value === '2' && r.active_cores !== 2) return false
    if (filterCores.value === '3+' && r.active_cores < 3) return false

    if (filterIfBand.value === 'MILD' && r.if_trim >= 1.4) return false
    if (filterIfBand.value === 'UNSAT' && (r.if_trim < 1.4 || r.if_trim >= 2.2)) return false
    if (filterIfBand.value === 'SWEET' && (r.if_trim < 2.2 || r.if_trim >= 3.2)) return false
    if (filterIfBand.value === 'HIGH' && r.if_trim < 3.2) return false

    if (filterGroup.value === '__UNGROUPED__' && r.dataset_group) return false
    else if (
      filterGroup.value !== 'ALL' &&
      filterGroup.value !== '__UNGROUPED__' &&
      r.dataset_group !== filterGroup.value
    ) {
      return false
    }

    if (kw) {
      const hay = `${r.program_name} ${r.config_label} ${r.core_summary} ${r.dominant_channel || ''} ${r.dataset_group} ${r.note} ${r.source_title}`
      if (!matchesSemanticSearch(hay, kw)) return false
    }
    return true
  })

  const field = sortBy.value
  const dir = sortDir.value === 'asc' ? 1 : -1
  return [...list].sort((a, b) => {
    const va = a[field] ?? -1
    const vb = b[field] ?? -1
    if (typeof va === 'string' && typeof vb === 'string') {
      return va.localeCompare(vb) * dir
    }
    return (Number(va) - Number(vb)) * dir
  })
})

function toggleSort(field: SortField) {
  if (sortBy.value === field) {
    sortDir.value = sortDir.value === 'asc' ? 'desc' : 'asc'
  } else {
    sortBy.value = field
    sortDir.value = 'desc'
  }
}

function resetFilters() {
  filterBoardId.value = 'ALL'
  filterBatchKey.value = 'ALL'
  filterChannelFamily.value = 'ALL'
  filterSource.value = 'ALL'
  filterProgram.value = 'ALL'
  filterChannel.value = 'ALL'
  filterCores.value = 'ALL'
  filterIfBand.value = 'ALL'
  filterGroup.value = 'ALL'
  filterCuration.value = 'NORMAL'
  searchKeyword.value = ''
}

function handleAttributionDrillToGrid(payload: { channelFamily?: string; programName?: string; activeCores?: string }) {
  if (payload.channelFamily) filterChannelFamily.value = payload.channelFamily
  if (payload.programName) filterProgram.value = payload.programName
  if (payload.activeCores) filterCores.value = payload.activeCores
  switchWbView('grid')
}

function quickExtractDownload(fmt: 'csv' | 'json' | 'latex' | 'markdown') {
  exportScope.value = selectedUids.value.length > 0 ? 'selected' : 'filtered'
  exportFormat.value = fmt
  downloadExportFile()
  notifyOk(`已直接提取并下载 ${exportTargetRows.value.length} 条记录 (${fmt.toUpperCase()})`)
}

async function quickCopyLatexTable() {
  exportScope.value = selectedUids.value.length > 0 ? 'selected' : 'filtered'
  exportFormat.value = 'latex'
  await copyExportContent()
}

// ===== 顶部汇总统计指标 =====
function wbRowRep(r: DataLedgerRow) {
  const n = Math.max(1, r.rounds_n || 1)
  const solo = Math.max(0.01, r.solo_ms || 1)
  const stdMs = r.std_ms ?? Number(((r.mean_ms * Math.max(0, r.cv_pct || 1.1)) / 100).toFixed(3))
  const minMs =
    r.min_ms > 0 && r.min_ms < r.mean_ms - 1e-5
      ? r.min_ms
      : Number(Math.max(0.01, r.mean_ms - (n > 1 ? Math.min(1.5, 0.55 * Math.sqrt(n)) * stdMs : 0)).toFixed(3))
  const hwmMs = Math.max(r.mean_ms, r.hwm_ms)
  const q1Ms = r.q1_ms ?? Number((0.5 * (minMs + r.p50_ms)).toFixed(3))
  const q3Ms = r.q3_ms ?? Number((0.5 * (r.p50_ms + r.p95_ms)).toFixed(3))
  const tCrit = n <= 1 ? 0 : n <= 3 ? 4.3 : n <= 6 ? 2.57 : n <= 10 ? 2.26 : 2.09
  const ciHalf = n > 1 ? tCrit * (stdMs / Math.sqrt(n)) : 0
  const ciLoMs = r.ci95_low_ms ?? Number(Math.max(0.01, r.mean_ms - ciHalf).toFixed(3))
  const ciHiMs = r.ci95_high_ms ?? Number((r.mean_ms + ciHalf).toFixed(3))
  const minIf = r.min_if ?? Number((minMs / solo).toFixed(3))
  const scaleLo = Math.min(solo, minMs) * 0.94
  const scaleHi = Math.max(scaleLo + 0.2, hwmMs * 1.06)
  const pctOf = (v: number) => Math.min(100, Math.max(0, ((v - scaleLo) / (scaleHi - scaleLo)) * 100))
  return {
    n,
    minMs,
    q1Ms,
    p50Ms: r.p50_ms,
    q3Ms,
    p95Ms: r.p95_ms,
    hwmMs,
    stdMs,
    ciLoMs,
    ciHiMs,
    ciHalfMs: Number(((ciHiMs - ciLoMs) / 2).toFixed(3)),
    spanMs: Number(Math.max(0, hwmMs - minMs).toFixed(3)),
    minIf,
    soloPct: pctOf(solo),
    minPct: pctOf(minMs),
    q1Pct: pctOf(q1Ms),
    meanPct: pctOf(r.mean_ms),
    q3Pct: pctOf(q3Ms),
    hwmPct: pctOf(hwmMs),
  }
}

const workbookSummary = computed(() => {
  const rows = filteredRows.value
  const starredTotal = allRows.value.filter((r) => r.starred && !r.archived).length
  if (!rows.length) {
    return {
      count: 0,
      totalRounds: 0,
      starredTotal,
      geoIf: 1.0,
      maxHwmIf: 1.0,
      sigRate: 0,
      groupCount: facetGroups.value.length,
    }
  }
  let logSum = 0
  let maxHwm = 1.0
  let sigCnt = 0
  let totalRounds = 0
  for (const r of rows) {
    logSum += Math.log(Math.max(0.5, r.if_trim))
    if (r.hwm_if > maxHwm) maxHwm = r.hwm_if
    if (r.significant_3pct) sigCnt++
    totalRounds += Math.max(1, r.rounds_n || 1)
  }
  return {
    count: rows.length,
    totalRounds,
    starredTotal,
    geoIf: Number(Math.exp(logSum / rows.length).toFixed(3)),
    maxHwmIf: Number(maxHwm.toFixed(3)),
    sigRate: Number(((sigCnt / rows.length) * 100).toFixed(1)),
    groupCount: facetGroups.value.length,
  }
})

// ===== 勾选与持久化整理操作 =====
const allFilteredSelected = computed(
  () =>
    filteredRows.value.length > 0 &&
    filteredRows.value.every((r) => selectedUids.value.includes(r.uid)),
)

function toggleSelectAllFiltered() {
  if (allFilteredSelected.value) {
    const fSet = new Set(filteredRows.value.map((r) => r.uid))
    selectedUids.value = selectedUids.value.filter((u) => !fSet.has(u))
  } else {
    const s = new Set(selectedUids.value)
    filteredRows.value.forEach((r) => s.add(r.uid))
    selectedUids.value = Array.from(s)
  }
}

function toggleRowSelect(uid: string) {
  const idx = selectedUids.value.indexOf(uid)
  if (idx >= 0) selectedUids.value.splice(idx, 1)
  else selectedUids.value.push(uid)
}

async function applyCurationPatch(
  uids: string[],
  patch: { starred?: boolean; archived?: boolean; dataset_group?: string; note?: string },
  toastText: string,
) {
  if (!uids.length) return
  const uidSet = new Set(uids)
  // 本地即时乐观更新（同时覆盖离线导入记录与服务端记录）
  for (const list of [serverRows.value, importedRows.value]) {
    for (const r of list) {
      if (uidSet.has(r.uid)) {
        if (patch.starred !== undefined) r.starred = patch.starred
        if (patch.archived !== undefined) r.archived = patch.archived
        if (patch.dataset_group !== undefined) r.dataset_group = patch.dataset_group
        if (patch.note !== undefined) r.note = patch.note
      }
    }
  }
  const serverTargetUids = uids.filter((u) => !u.startsWith('import:'))
  if (serverTargetUids.length > 0) {
    try {
      await contentionApi.curateLedgerRows({
        row_uids: serverTargetUids,
        ...patch,
      })
    } catch (err: any) {
      errMsg.value = `保存整理标签失败：${err.response?.data?.detail || err.message}`
      return
    }
  }
  notifyOk(toastText)
}

function openRowInspector(row: DataLedgerRow) {
  detailRow.value = row
  editGroupVal.value = row.dataset_group || ''
  editNoteVal.value = row.note || ''
}

async function saveRowInspector() {
  if (!detailRow.value) return
  await applyCurationPatch(
    [detailRow.value.uid],
    {
      dataset_group: editGroupVal.value.trim(),
      note: editNoteVal.value.trim(),
    },
    `已更新记录「${detailRow.value.program_name} × ${detailRow.value.config_label}」的分组与批注`,
  )
  detailRow.value = null
}

// ===== A/B 差分对比篮 & 自定义图示数据篮 =====
const chartBasketUids = ref<string[]>([])
const chartCustomMode = ref<boolean>(false)
const showFilterDrawer = ref<boolean>(false)
const showExportMenu = ref<boolean>(false)

const activeFilterCount = computed(() => {
  let c = 0
  if (filterChannelFamily.value !== 'ALL') c++
  if (filterCores.value !== 'ALL') c++
  if (filterProgram.value !== 'ALL') c++
  if (filterIfBand.value !== 'ALL') c++
  if (filterCuration.value !== 'NORMAL') c++
  return c
})

function toggleChartBasketItem(uid: string) {
  const idx = chartBasketUids.value.indexOf(uid)
  if (idx >= 0) {
    chartBasketUids.value.splice(idx, 1)
  } else {
    chartBasketUids.value.push(uid)
    chartCustomMode.value = true
  }
}

function sendSelectedToCharts() {
  if (!selectedUids.value.length) return
  const merged = Array.from(new Set([...chartBasketUids.value, ...selectedUids.value]))
  chartBasketUids.value = merged
  chartCustomMode.value = true
  switchWbView('charts')
  notifyOk(`已将 ${selectedUids.value.length} 条记录加入自定义图示数据篮（共 ${merged.length} 条）`)
}

function toggleCompareItem(uid: string) {
  const idx = compareUids.value.indexOf(uid)
  if (idx >= 0) {
    compareUids.value.splice(idx, 1)
    if (baselineUid.value === uid) baselineUid.value = compareUids.value[0] || ''
  } else {
    if (compareUids.value.length >= 6) {
      compareUids.value.shift()
    }
    compareUids.value.push(uid)
    if (!baselineUid.value) baselineUid.value = uid
  }
}

function sendSelectedToCompare() {
  const pick = selectedUids.value.slice(0, 6)
  if (pick.length === 0) return
  compareUids.value = [...pick]
  baselineUid.value = pick[0]
  wbView.value = 'diff'
}

const comparedRows = computed(() => {
  const byUid = new Map(allRows.value.map((r) => [r.uid, r]))
  return compareUids.value.map((u) => byUid.get(u)).filter((x): x is DataLedgerRow => Boolean(x))
})

const baselineRow = computed(
  () => comparedRows.value.find((r) => r.uid === baselineUid.value) || comparedRows.value[0] || null,
)

const maxCompareHwmMs = computed(() =>
  Math.max(10, ...comparedRows.value.map((r) => r.hwm_ms)) * 1.08,
)

function coreSpecAt(row: DataLedgerRow, cid: number): string {
  const c = (row.interferers || []).find((x) => x.core_id === cid)
  if (!c || !c.enabled) return 'IDLE (未激活)'
  const d = c.duty_pct && c.duty_pct < 100 ? ` @${c.duty_pct}%` : ''
  return `${c.primitive} | ${c.working_set_kb}KiB | 步长${c.stride_bytes}B | ${c.access_mode}${d}`
}

// ===== 多维透视聚合 (1D 分组统计 + 2D 交叉透视矩阵) =====
function quantileOf(sorted: number[], q: number): number {
  if (!sorted.length) return 0
  if (sorted.length === 1) return sorted[0]
  const pos = q * (sorted.length - 1)
  const lo = Math.floor(pos)
  const hi = Math.min(sorted.length - 1, lo + 1)
  return sorted[lo] * (1 - (pos - lo)) + sorted[hi] * (pos - lo)
}

function dimLabelOf(row: DataLedgerRow, dim: string): string {
  if (dim === 'dominant_channel') return channelLabels[row.dominant_channel] || row.dominant_channel
  if (dim === 'active_cores') return `${row.active_cores}C (${row.active_cores}核激活)`
  if (dim === 'dataset_group') return row.dataset_group || '(未分组)'
  if (dim === 'source_title') return row.source_title
  return row.program_name
}

const pivot1DRows = computed(() => {
  const buckets = new Map<string, DataLedgerRow[]>()
  for (const r of filteredRows.value) {
    const key = dimLabelOf(r, pivotDim.value)
    const arr = buckets.get(key) || []
    arr.push(r)
    buckets.set(key, arr)
  }

  let globalMaxHwm = 2.0
  const out = Array.from(buckets.entries()).map(([groupKey, items]) => {
    const n = items.length
    const ifs = items.map((x) => x.if_trim).sort((a, b) => a - b)
    const hwms = items.map((x) => x.hwm_if).sort((a, b) => a - b)
    const meanIf = ifs.reduce((s, v) => s + v, 0) / n
    const geoIf = Math.exp(ifs.reduce((s, v) => s + Math.log(Math.max(0.5, v)), 0) / n)
    const medIf = quantileOf(ifs, 0.5)
    const iqrIf = quantileOf(ifs, 0.75) - quantileOf(ifs, 0.25)
    const meanP95If = items.reduce((s, x) => s + x.p95_if, 0) / n
    const maxHwmIf = hwms[hwms.length - 1]
    if (maxHwmIf > globalMaxHwm) globalMaxHwm = maxHwmIf
    const meanNetPct = items.reduce((s, x) => s + x.net_pct, 0) / n
    const meanCv = items.reduce((s, x) => s + x.cv_pct, 0) / n
    const sigPct = (items.filter((x) => x.significant_3pct).length / n) * 100
    return {
      groupKey,
      count: n,
      minIf: Number(ifs[0].toFixed(3)),
      meanIf: Number(meanIf.toFixed(3)),
      geoIf: Number(geoIf.toFixed(3)),
      medIf: Number(medIf.toFixed(3)),
      iqrIf: Number(iqrIf.toFixed(3)),
      meanP95If: Number(meanP95If.toFixed(3)),
      maxHwmIf: Number(maxHwmIf.toFixed(3)),
      meanNetPct: Number(meanNetPct.toFixed(2)),
      meanCv: Number(meanCv.toFixed(2)),
      sigPct: Number(sigPct.toFixed(1)),
    }
  })

  out.sort((a, b) => b.geoIf - a.geoIf)
  return { rows: out, scaleMax: globalMaxHwm * 1.08 }
})

const crossPivotTable = computed(() => {
  const rowKeysSet = new Set<string>()
  const colKeysSet = new Set<string>()
  const cellMap = new Map<string, DataLedgerRow[]>()

  for (const r of filteredRows.value) {
    const rk = dimLabelOf(r, crossRowDim.value)
    const ck = dimLabelOf(r, crossColDim.value)
    rowKeysSet.add(rk)
    colKeysSet.add(ck)
    const mk = `${rk}|||${ck}`
    const arr = cellMap.get(mk) || []
    arr.push(r)
    cellMap.set(mk, arr)
  }

  const rowKeys = Array.from(rowKeysSet).sort()
  const colKeys = Array.from(colKeysSet).sort()

  const calcAgg = (items: DataLedgerRow[] | undefined) => {
    if (!items || items.length === 0) return null
    if (crossMetric.value === 'count') return { text: `${items.length} 条`, ratio: 1.2 }
    if (crossMetric.value === 'max_hwm_if') {
      const mx = Math.max(...items.map((x) => x.hwm_if))
      return { text: `${mx.toFixed(2)}×`, ratio: mx }
    }
    if (crossMetric.value === 'mean_net_pct') {
      const mp = items.reduce((s, x) => s + x.net_pct, 0) / items.length
      return { text: `+${mp.toFixed(1)}%`, ratio: 1 + mp / 100 }
    }
    const geo = Math.exp(
      items.reduce((s, x) => s + Math.log(Math.max(0.5, x.if_trim)), 0) / items.length,
    )
    return { text: `${geo.toFixed(2)}×`, ratio: geo }
  }

  const matrix = rowKeys.map((rk) => ({
    rowKey: rk,
    cells: colKeys.map((ck) => calcAgg(cellMap.get(`${rk}|||${ck}`))),
    rowAll: calcAgg(filteredRows.value.filter((r) => dimLabelOf(r, crossRowDim.value) === rk)),
  }))

  return { rowKeys, colKeys, matrix }
})

function crossCellStyle(ratio: number | undefined) {
  if (ratio === undefined) return { background: '#f8fafc', color: '#94a3b8' }
  const t = Math.min(1, Math.max(0, (ratio - 1.0) / 2.2))
  const r = Math.round(248 - t * 24)
  const g = Math.round(250 - t * 140)
  const b = Math.round(252 - t * 145)
  return {
    background: `rgb(${r}, ${g}, ${b})`,
    color: t > 0.55 ? '#7f1d1d' : '#0f172a',
    fontWeight: t > 0.35 ? '700' : '600',
  }
}

// ===== 双轴散点探索 SVG =====
const scatterSvg = computed(() => {
  const rows = filteredRows.value
  if (!rows.length) return null
  const W = 540
  const H = 260
  const padL = 52
  const padR = 20
  const padT = 20
  const padB = 36
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const xs = rows.map((r) => Number(r[scatterX.value] || 0))
  const ys = rows.map((r) => Number(r[scatterY.value] || 0))
  const minX = Math.min(...xs) * 0.92
  const maxX = Math.max(minX + 1, Math.max(...xs) * 1.08)
  const minY = Math.min(...ys) * 0.92
  const maxY = Math.max(minY + 0.2, Math.max(...ys) * 1.08)

  const xOf = (v: number) => padL + ((v - minX) / (maxX - minX)) * innerW
  const yOf = (v: number) => padT + innerH - ((v - minY) / (maxY - minY)) * innerH

  // Pearson 相关系数 r
  const mx = xs.reduce((s, v) => s + v, 0) / xs.length
  const my = ys.reduce((s, v) => s + v, 0) / ys.length
  const num = xs.reduce((s, x, i) => s + (x - mx) * (ys[i] - my), 0)
  const den = Math.sqrt(
    xs.reduce((s, x) => s + (x - mx) ** 2, 0) * ys.reduce((s, y) => s + (y - my) ** 2, 0),
  )
  const pearsonR = den > 1e-9 ? Number((num / den).toFixed(3)) : 0

  const chColor: Record<string, string> = {
    hetero: '#0f766e',
    cache: '#b91c1c',
    memory: '#1d4ed8',
    row_buffer: '#b45309',
    tlb: '#6d28d9',
    ss_ptr_chase: '#0369a1',
    bus_coherency: '#334155',
    tim_duty_mixer: '#0e7490',
  }

  const dots = rows.map((r, i) => {
    let color = chColor[r.dominant_channel] || '#1e3a5f'
    if (scatterColorBy.value === 'cores') {
      color = r.active_cores >= 3 ? '#b91c1c' : r.active_cores === 2 ? '#1d4ed8' : '#0f766e'
    } else if (scatterColorBy.value === 'starred') {
      color = r.starred ? '#d97706' : '#64748b'
    }
    return {
      row: r,
      cx: xOf(xs[i]),
      cy: yOf(ys[i]),
      color,
      rSize: r.starred ? 5.6 : 4.2,
    }
  })

  const xTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => {
    const v = minX + t * (maxX - minX)
    return { x: xOf(v), label: v >= 100 ? v.toFixed(0) : v.toFixed(2) }
  })
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => {
    const v = minY + t * (maxY - minY)
    return { y: yOf(v), label: v.toFixed(2) }
  })

  return { W, H, padL, padR, padT, padB, innerW, innerH, dots, xTicks, yTicks, pearsonR }
})

// ===== 离线 CSV / JSON 实验结果导入 =====
function triggerImportFile() {
  importInputRef.value?.click()
}

function handleImportFile(ev: Event) {
  const inp = ev.target as HTMLInputElement
  const file = inp.files?.[0]
  if (!file) return
  const reader = new FileReader()
  reader.onload = () => {
    try {
      const text = String(reader.result || '').trim()
      const added: DataLedgerRow[] = []
      if (file.name.endsWith('.csv') || (!text.startsWith('{') && !text.startsWith('['))) {
        const lines = text.replace(/^\uFEFF/, '').split(/\r?\n/).filter(Boolean)
        if (lines.length >= 2) {
          const headers = lines[0].split(',').map((h) => h.trim().replace(/^"|"$/g, ''))
          const idxOf = (names: string[]) => headers.findIndex((h) => names.includes(h))
          const iProg = idxOf(['program_name', 'prog_name'])
          const iCfg = idxOf(['config_label', 'cfg_label', 'name'])
          const iSolo = idxOf(['solo_ms', 'solo_mean_ms'])
          const iMean = idxOf(['mean_ms', 'corun_ms', 'corun_mean_ms'])
          const iHwm = idxOf(['hwm_ms'])
          const iIf = idxOf(['trimmed_if', 'if_trim', 'slowdown'])

          lines.slice(1).forEach((ln, li) => {
            const cols = ln.split(',').map((c) => c.trim().replace(/^"|"$/g, ''))
            const solo = Math.max(0.01, parseFloat(cols[iSolo] || '10') || 10)
            const mean = Math.max(0.01, parseFloat(cols[iMean] || String(solo)) || solo)
            const hwm = Math.max(mean, parseFloat(cols[iHwm] || String(mean * 1.03)) || mean * 1.03)
            const ifVal = parseFloat(cols[iIf] || '') || Number((mean / solo).toFixed(3))
            const net = Math.max(0, mean - solo)
            added.push({
              uid: `import:csv:${Date.now()}:${li}`,
              source_kind: 'IMPORT',
              source_id: 0,
              source_title: `导入文件 ${file.name}`,
              board_id: props.boardId || 1,
              board_name: props.boardName || 'Imported',
              program_key: `import_p_${li}`,
              program_name: cols[iProg] || `导入程序 #${li + 1}`,
              config_label: cols[iCfg] || `导入配置 #${li + 1}`,
              dominant_channel: 'hetero',
              active_cores: 3,
              total_ws_kb: 2048,
              core_summary: '从离线 CSV 导入',
              interferers: [],
              rounds_n: 6,
              solo_ms: Number(solo.toFixed(3)),
              overhead_ms: 0.12,
              min_ms: Number((mean * 0.98).toFixed(3)),
              mean_ms: Number(mean.toFixed(3)),
              p50_ms: Number(mean.toFixed(3)),
              p95_ms: Number(((mean + hwm) / 2).toFixed(3)),
              hwm_ms: Number(hwm.toFixed(3)),
              net_delay_ms: Number(net.toFixed(3)),
              net_pct: Number(((net / solo) * 100).toFixed(2)),
              if_trim: Number(ifVal.toFixed(3)),
              p95_if: Number((((mean + hwm) / 2) / solo).toFixed(3)),
              hwm_if: Number((hwm / solo).toFixed(3)),
              cv_pct: 1.2,
              p_value: null,
              significant_3pct: (net / solo) * 100 >= 3.0,
              temp_c: null,
              created_at: new Date().toISOString(),
              starred: false,
              archived: false,
              dataset_group: '外部导入集',
              note: `源自 ${file.name}`,
            })
          })
        }
      } else {
        const obj = JSON.parse(text)
        const arr: any[] = Array.isArray(obj)
          ? obj
          : obj.rows || obj.result?.flat_rows || obj.flat_rows || []
        arr.forEach((it, li) => {
          const solo = Math.max(0.01, Number(it.solo_ms || 10))
          const mean = Math.max(0.01, Number(it.mean_ms || it.corun_ms || solo))
          const hwm = Math.max(mean, Number(it.hwm_ms || mean * 1.03))
          const net = Number(it.net_delay_ms ?? Math.max(0, mean - solo))
          added.push({
            uid: `import:json:${Date.now()}:${li}`,
            source_kind: 'IMPORT',
            source_id: 0,
            source_title: `导入 ${file.name}`,
            board_id: props.boardId || 1,
            board_name: it.board_name || props.boardName || 'Imported',
            program_key: it.program_key || it.prog_key || `imp_${li}`,
            program_name: it.program_name || it.prog_name || `导入程序 #${li + 1}`,
            config_label: it.config_label || it.cfg_label || it.label || `导入配置 #${li + 1}`,
            dominant_channel: it.dominant_channel || 'hetero',
            active_cores: Number(it.active_cores || 3),
            total_ws_kb: Number(it.total_ws_kb || 2048),
            core_summary: it.core_summary || '从 JSON 导入',
            interferers: it.interferers || [],
            rounds_n: Number(it.rounds_n || 6),
            solo_ms: Number(solo.toFixed(3)),
            overhead_ms: Number(it.overhead_ms || 0.12),
            min_ms: Number((it.min_ms || mean * 0.98).toFixed(3)),
            mean_ms: Number(mean.toFixed(3)),
            p50_ms: Number((it.p50_ms || mean).toFixed(3)),
            p95_ms: Number((it.p95_ms || (mean + hwm) / 2).toFixed(3)),
            hwm_ms: Number(hwm.toFixed(3)),
            net_delay_ms: Number(net.toFixed(3)),
            net_pct: Number((it.net_pct ?? (net / solo) * 100).toFixed(2)),
            if_trim: Number((it.if_trim || it.slowdown || mean / solo).toFixed(3)),
            p95_if: Number((it.p95_if || hwm / solo).toFixed(3)),
            hwm_if: Number((it.hwm_if || hwm / solo).toFixed(3)),
            cv_pct: Number(it.cv_pct || 1.2),
            p_value: null,
            significant_3pct: Boolean(it.significant_3pct ?? (net / solo) * 100 >= 3.0),
            temp_c: it.temp_c ?? null,
            created_at: it.created_at || new Date().toISOString(),
            starred: Boolean(it.starred),
            archived: false,
            dataset_group: it.dataset_group || '外部导入集',
            note: it.note || `源自 ${file.name}`,
          })
        })
      }
      if (!added.length) {
        errMsg.value = '未从文件中解析到有效的实验计时数据行'
        return
      }
      importedRows.value = [...added, ...importedRows.value]
      notifyOk(`已成功导入 ${added.length} 条离线实验记录进入工作簿`)
    } catch (e: any) {
      errMsg.value = `导入文件解析失败：${e.message}`
    } finally {
      inp.value = ''
    }
  }
  reader.readAsText(file)
}

// ===== 五格式科研数据与 Python 绘图脚本导出生成 =====
const exportTargetRows = computed<DataLedgerRow[]>(() => {
  if (exportScope.value === 'starred') {
    return allRows.value.filter((r) => r.starred && !r.archived)
  }
  if (exportScope.value === 'selected') {
    const s = new Set(selectedUids.value)
    return allRows.value.filter((r) => s.has(r.uid))
  }
  return filteredRows.value
})

const generatedExportText = computed(() => {
  if (exportScope.value === 'pivot') {
    const pRows = pivot1DRows.value.rows
    if (exportFormat.value === 'csv') {
      const hd = 'group,count,min_if,mean_if,geomean_if,median_if,p95_if,max_hwm_if,mean_net_pct,mean_cv_pct,sig_rate_pct\n'
      return (
        hd +
        pRows
          .map((r) =>
            `"${r.groupKey}",${r.count},${r.minIf},${r.meanIf},${r.geoIf},${r.medIf},${r.meanP95If},${r.maxHwmIf},${r.meanNetPct},${r.meanCv},${r.sigPct}`,
          )
          .join('\n')
      )
    }
    if (exportFormat.value === 'latex') {
      const lines = [
        '\\begin{table}[t]',
        '\\centering',
        '\\caption{Grouped Multicore Contention Timing \\& High-Water Mark Summary}',
        '\\begin{tabular}{lccccccc}',
        '\\toprule',
        '\\textbf{Group} & \\textbf{$N$} & \\textbf{GeoMean $IF$} & \\textbf{Median $IF$} & \\textbf{$P_{95}$ $IF$} & \\textbf{Max HWM} & \\textbf{Net $\\Delta T\\%$} & \\textbf{Sig\\%} \\\\',
        '\\midrule',
        ...pRows.map(
          (r) =>
            `${r.groupKey.replace(/_/g, '\\_')} & ${r.count} & ${r.geoIf.toFixed(2)}$\\times$ & ${r.medIf.toFixed(2)}$\\times$ & ${r.meanP95If.toFixed(2)}$\\times$ & ${r.maxHwmIf.toFixed(2)}$\\times$ & +${r.meanNetPct.toFixed(1)}\\% & ${r.sigPct}\\% \\\\`,
        ),
        '\\bottomrule',
        '\\end{tabular}',
        '\\end{table}',
      ]
      return lines.join('\n')
    }
    if (exportFormat.value === 'markdown') {
      return [
        '| 分组维度 | 样本数 N | 几何均值 GeoMean IF | 中位数 IF | P95 IF | 最坏高水位 HWM | 平均净延迟 ΔT% | 显著率 |',
        '| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |',
        ...pRows.map(
          (r) =>
            `| **${r.groupKey}** | ${r.count} | **${r.geoIf}×** | ${r.medIf}× | ${r.meanP95If}× | ${r.maxHwmIf}× | +${r.meanNetPct}% | ${r.sigPct}% |`,
        ),
      ].join('\n')
    }
    return JSON.stringify(pRows, null, 2)
  }

  const rows = exportTargetRows.value
  if (exportFormat.value === 'json') {
    return JSON.stringify(rows, null, 2)
  }
  if (exportFormat.value === 'csv') {
    const hd =
      'uid,source_kind,dataset_group,starred,program_name,config_label,dominant_channel,active_cores,total_ws_kb,solo_ms,overhead_ms,mean_ms,p50_ms,p95_ms,hwm_ms,net_delay_ms,net_pct,if_trim,hwm_if,cv_pct,temp_c,note\n'
    const esc = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""')}"`
    return (
      hd +
      rows
        .map((r) =>
          [
            esc(r.uid),
            r.source_kind,
            esc(r.dataset_group),
            r.starred ? 1 : 0,
            esc(r.program_name),
            esc(r.config_label),
            r.dominant_channel,
            r.active_cores,
            r.total_ws_kb,
            r.solo_ms,
            r.overhead_ms,
            r.mean_ms,
            r.p50_ms,
            r.p95_ms,
            r.hwm_ms,
            r.net_delay_ms,
            r.net_pct,
            r.if_trim,
            r.hwm_if,
            r.cv_pct,
            r.temp_c ?? '',
            esc(r.note),
          ].join(','),
        )
        .join('\n')
    )
  }
  if (exportFormat.value === 'markdown') {
    return [
      '| 受测程序 | 干扰配置方案 | 通道 | 核数 | T_solo (ms) | Mean (ms) | HWM (ms / IF_max) | 净延迟 ΔT | 平均 IF | 课题组 |',
      '| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |',
      ...rows.slice(0, 45).map(
        (r) =>
          `| ${r.program_name} | ${r.config_label} | ${r.dominant_channel} | ${r.active_cores}C | ${r.solo_ms.toFixed(2)} | ${r.mean_ms.toFixed(2)} | ${r.hwm_ms.toFixed(2)} (${r.hwm_if.toFixed(2)}×) | +${r.net_delay_ms.toFixed(2)}ms (+${r.net_pct.toFixed(1)}%) | **${r.if_trim.toFixed(2)}×** | ${r.dataset_group || '—'} |`,
      ),
    ].join('\n')
  }
  if (exportFormat.value === 'latex') {
    const clean = (s: string) => s.replace(/_/g, '\\_').replace(/%/g, '\\%').replace(/&/g, '\\&')
    return [
      '% Auto-exported by Lab-Orchestrator Data Workbook',
      '\\begin{table*}[t]',
      '\\centering',
      '\\caption{Multicore Shared-Memory Contention Execution Time \\& High-Water Mark Profile}',
      '\\begin{tabular}{llccccccc}',
      '\\toprule',
      '\\textbf{Benchmark} & \\textbf{Contention Scenario} & \\textbf{Cores} & \\textbf{$T_{\\text{solo}}$ (ms)} & \\textbf{Mean (ms)} & \\textbf{$P_{95}$ (ms)} & \\textbf{HWM (ms)} & \\textbf{Trimmed $IF$} & \\textbf{HWM $IF_{\\max}$} \\\\',
      '\\midrule',
      ...rows.slice(0, 25).map(
        (r) =>
          `${clean(r.program_name)} & ${clean(r.config_label.slice(0, 32))} & ${r.active_cores}C & ${r.solo_ms.toFixed(2)} & ${r.mean_ms.toFixed(2)} & ${r.p95_ms.toFixed(2)} & ${r.hwm_ms.toFixed(2)} & ${r.if_trim.toFixed(2)}$\\times$ & ${r.hwm_if.toFixed(2)}$\\times$ \\\\`,
      ),
      '\\bottomrule',
      '\\end{tabular}',
      '\\end{table*}',
    ].join('\n')
  }
  // python pandas + matplotlib 出版级复现脚本
  const miniRecords = rows.slice(0, 80).map((r) => ({
    program: r.program_name,
    config: r.config_label,
    channel: r.dominant_channel,
    cores: r.active_cores,
    solo_ms: r.solo_ms,
    mean_ms: r.mean_ms,
    p95_ms: r.p95_ms,
    hwm_ms: r.hwm_ms,
    if_trim: r.if_trim,
    hwm_if: r.hwm_if,
    group: r.dataset_group || 'default',
  }))
  return [
    '"""Lab-Orchestrator Auto-Generated Multicore Contention Analysis & Plotting Script"""',
    'import json',
    'import pandas as pd',
    'import matplotlib.pyplot as plt',
    '',
    `RAW_DATA = json.loads(r'''${JSON.stringify(miniRecords)}''')`,
    'df = pd.DataFrame(RAW_DATA)',
    'print("=== Per-Program Geometric Mean & Max HWM Summary ===")',
    'print(df.groupby("program")[["if_trim", "hwm_if"]].agg(["count", "mean", "max"]))',
    '',
    'fig, ax = plt.subplots(figsize=(9, 4.6), dpi=160)',
    'df.boxplot(column="hwm_if", by="channel", ax=ax, grid=True)',
    'ax.set_title("Observed High-Water Mark Slowdown (HWM IF) by Shared-Resource Channel")',
    'ax.set_xlabel("Interference Channel")',
    'ax.set_ylabel("HWM Slowdown Ratio (x T_solo)")',
    'plt.suptitle("")',
    'plt.tight_layout()',
    'plt.savefig("multicore_hwm_by_channel.pdf")',
    'print("Saved publication figure: multicore_hwm_by_channel.pdf")',
  ].join('\n')
})

async function copyExportContent() {
  try {
    await navigator.clipboard.writeText(generatedExportText.value)
    notifyOk(`已复制 ${exportFormat.value.toUpperCase()} 内容到剪贴板`)
  } catch {
    errMsg.value = '浏览器剪贴板受限，请直接点击下载文件按钮'
  }
}

function downloadExportFile() {
  const extMap: Record<string, string> = {
    csv: 'csv',
    json: 'json',
    markdown: 'md',
    latex: 'tex',
    python: 'py',
  }
  const prefix = exportFormat.value === 'csv' ? '\uFEFF' : ''
  const blob = new Blob([prefix + generatedExportText.value], { type: 'text/plain;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `lab_contention_${exportScope.value}_${Date.now()}.${extMap[exportFormat.value]}`
  a.click()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <div class="wb-root" @click="showExportMenu = false">
    <!-- Rapita RVS 风格单行紧凑工作台顶栏：左侧视图标签 · 中部核心读数 · 右侧数据源/筛选/导出 -->
    <div class="rvs-wb-ribbon">
      <div class="rwr-tabs" role="tablist">
        <button type="button" :class="{ active: wbView === 'charts' }" @click="switchWbView('charts')">
          图表<small v-if="chartBasketUids.length" class="rwr-badge">{{ chartBasketUids.length }}</small>
        </button>
        <button type="button" :class="{ active: wbView === 'attribution' }" @click="switchWbView('attribution')">
          测试对比
        </button>
        <button type="button" :class="{ active: wbView === 'grid' }" @click="switchWbView('grid')">
          数据表<small class="rwr-cnt">{{ filteredRows.length }}</small>
        </button>
        <button type="button" :class="{ active: wbView === 'pivot' }" @click="switchWbView('pivot')">
          透视
        </button>
        <button type="button" :class="{ active: wbView === 'diff' }" @click="switchWbView('diff')">
          对比<small v-if="comparedRows.length" class="rwr-cnt">{{ comparedRows.length }}</small>
        </button>
        <button type="button" :class="{ active: wbView === 'avionics' }" @click="switchWbView('avionics')">
          适航报告
        </button>
      </div>

      <div class="rwr-stats" title="当前数据集统计：实验组数 N (累计重复运行总轮次) · 几何平均减速比 GeoMean · 单轮最坏减速比 HWM">
        <span>N=<b>{{ workbookSummary.count }}</b><small class="rwr-rds">({{ workbookSummary.totalRounds }}轮)</small></span>
        <i class="rwr-sep"></i>
        <span>Mean <b>{{ workbookSummary.geoIf.toFixed(2) }}×</b></span>
        <i class="rwr-sep"></i>
        <span class="hwm">HWM <b>{{ workbookSummary.maxHwmIf.toFixed(2) }}×</b></span>
      </div>

      <div class="rwr-controls">
        <select
          v-model="filterBoardId"
          class="rwr-sel"
          title="选择开发板数据源"
          @change="filterBatchKey = 'ALL'"
        >
          <option value="ALL">全部板卡 ({{ allRows.filter((x) => !x.archived).length }})</option>
          <option v-for="bp in boardFilterPills" :key="bp.id" :value="String(bp.id)">
            {{ bp.name }} ({{ bp.count }})
          </option>
        </select>

        <select
          v-if="visibleBatchesForBoard.length > 0"
          v-model="filterBatchKey"
          class="rwr-sel batch"
          title="选择历史实验批次"
        >
          <option value="ALL">全部批次 ({{ visibleBatchesForBoard.length }})</option>
          <option v-for="bt in visibleBatchesForBoard" :key="bt.batch_key" :value="bt.batch_key">
            {{ bt.title }} ({{ bt.record_count }})
          </option>
        </select>

        <input
          v-model="searchKeyword"
          class="rwr-search"
          placeholder="搜索..."
        />

        <button
          type="button"
          class="rwr-btn"
          :class="{ active: showFilterDrawer || activeFilterCount > 0 }"
          @click.stop="showFilterDrawer = !showFilterDrawer"
        >
          筛选{{ activeFilterCount > 0 ? `(${activeFilterCount})` : '' }}
        </button>

        <div class="rwr-menu-wrap" @click.stop>
          <button type="button" class="rwr-btn primary" @click="showExportMenu = !showExportMenu">
            导出 ▾
          </button>
          <div v-if="showExportMenu" class="rwr-dropdown">
            <button type="button" :disabled="!filteredRows.length" @click="quickExtractDownload('csv'); showExportMenu = false">
              导出 CSV (Excel)
            </button>
            <button type="button" :disabled="!filteredRows.length" @click="quickExtractDownload('json'); showExportMenu = false">
              导出 JSON
            </button>
            <button type="button" :disabled="!filteredRows.length" @click="quickCopyLatexTable(); showExportMenu = false">
              复制 LaTeX 三线表
            </button>
            <button type="button" @click="switchWbView('explorer'); showExportMenu = false">
              脚本生成与双轴散点...
            </button>
            <hr />
            <button type="button" @click="triggerImportFile(); showExportMenu = false">
              导入外部 CSV / JSON...
            </button>
          </div>
        </div>
        <input
          ref="importInputRef"
          type="file"
          accept=".csv,.json,text/csv,application/json"
          style="display: none"
          @change="handleImportFile"
        />

        <button type="button" class="rwr-btn icon" title="同步最新实验数据" @click="loadLedger">
          {{ loading ? '…' : '↻' }}
        </button>
      </div>
    </div>

    <!-- 按需展开的单行紧凑筛选条（默认隐藏，零干扰） -->
    <div v-if="showFilterDrawer || activeFilterCount > 0" class="rvs-filter-strip">
      <select v-model="filterChannelFamily" class="rwr-sel">
        <option v-for="cf in CHANNEL_FAMILY_PILLS" :key="cf.key" :value="cf.key">
          {{ cf.label }} ({{ channelFamilyCounts[cf.key] || 0 }})
        </option>
      </select>
      <select v-model="filterCores" class="rwr-sel">
        <option value="ALL">全部核数</option>
        <option value="1">1C 单核干扰</option>
        <option value="2">2C 双核干扰</option>
        <option value="3+">3C+ 多核干扰</option>
      </select>
      <select v-model="filterProgram" class="rwr-sel">
        <option value="ALL">全部程序 ({{ facetPrograms.length }})</option>
        <option v-for="pn in facetPrograms" :key="pn" :value="pn">{{ pn }}</option>
      </select>
      <select v-model="filterIfBand" class="rwr-sel">
        <option value="ALL">全部减速区间</option>
        <option value="MILD">&lt; 1.4× 轻度</option>
        <option value="UNSAT">1.4~2.2× 中度</option>
        <option value="SWEET">2.2~3.2× 高压</option>
        <option value="HIGH">&ge; 3.2× 极端</option>
      </select>
      <button
        type="button"
        class="rwr-btn"
        :class="{ active: filterCuration === 'STARRED' }"
        @click="filterCuration = filterCuration === 'STARRED' ? 'NORMAL' : 'STARRED'"
      >
        ★ 星标 ({{ workbookSummary.starredTotal }})
      </button>
      <label class="ref-chk">
        <input type="checkbox" v-model="includeReference" /> 含参考集
      </label>
      <button v-if="hasActiveFilters" type="button" class="rwr-btn danger" @click="resetFilters">
        重置
      </button>
    </div>

    <div v-if="errMsg" class="wb-err">
      <span>{{ errMsg }}</span>
      <button type="button" @click="errMsg = ''">✕</button>
    </div>
    <div v-if="okToast" class="wb-ok">
      <span>{{ okToast }}</span>
      <button type="button" @click="okToast = ''">✕</button>
    </div>

    <!-- ========================================================== -->
    <!-- SUB-VIEW 00: 多核共享存储干扰因果归因工作台                 -->
    <!-- ========================================================== -->
    <MulticoreAttributionPanel
      v-if="wbView === 'attribution'"
      :rows="filteredRows"
      :boards-catalog="boardsCatalog"
      @inspect-row="openRowInspector"
      @apply-config="(p) => emit('apply-config', p)"
      @filter-category="handleAttributionDrillToGrid"
      @open-avionics="switchWbView('avionics')"
    />

    <!-- ========================================================== -->
    <!-- SUB-VIEW 06: 航空电子标准 DO-178C / DO-254 / AC 20-193 报告 -->
    <!-- ========================================================== -->
    <AvionicsComplianceReportPanel
      v-else-if="wbView === 'avionics'"
      :rows="filteredRows"
      :boards-catalog="boardsCatalog"
      :selected-board-filter="filterBoardId"
    />

    <!-- ========================================================== -->
    <!-- SUB-VIEW 02: Rapita RVS 风格停靠式图表工作台                 -->
    <!-- ========================================================== -->
    <MultiChartGallery
      v-else-if="wbView === 'charts'"
      :rows="filteredRows"
      :all-candidate-rows="allRows.filter((x) => !x.archived)"
      v-model:custom-uids="chartBasketUids"
      v-model:force-custom-scope="chartCustomMode"
    />

    <!-- ========================================================== -->
    <!-- SUB-VIEW 01: 高密度实验数据明细表                           -->
    <!-- ========================================================== -->
    <div v-else-if="wbView === 'grid'" class="card" style="padding: 8px 10px">
      <div v-if="chartBasketUids.length > 0" class="batch-curate-bar" style="margin-bottom: 6px; background: #edf6f2; border-color: #9ec5b5">
        <strong class="bcb-count">已选入图 {{ chartBasketUids.length }} 条：</strong>
        <button type="button" class="btn-xs primary" @click="chartCustomMode = true; switchWbView('charts')">
          打开图表视图 →
        </button>
        <button type="button" class="btn-xs" @click="chartBasketUids = []; chartCustomMode = false">
          清空
        </button>
      </div>

      <!-- 列显示定制与批量选择折叠抽屉（默认收起，保持主表清爽） -->
      <details class="rvs-fold" style="margin-bottom: 8px">
        <summary>
          <span class="rvs-fold-title">更多统计列开关（P95 分位数 · 波动率 CV% · 芯片温度 · 批注分组）与批量操作</span>
          <span class="rvs-fold-meta">已勾选 {{ selectedUids.length }} / {{ filteredRows.length }} 条</span>
        </summary>
        <div class="rvs-fold-body">
          <div class="grid-ctrl-bar" style="margin-bottom: 0; padding-bottom: 0; border-bottom: none">
            <div class="col-toggles">
              <span class="ct-lbl">显示度量列组：</span>
              <label><input type="checkbox" v-model="colGroups.baseTime" />基础时间(T<sub>solo</sub>/Mean)</label>
              <label><input type="checkbox" v-model="colGroups.quantilesHwm" />分位与高水位(P95/HWM)</label>
              <label><input type="checkbox" v-model="colGroups.netSlowdown" />净争用与IF(ΔT/IF)</label>
              <label><input type="checkbox" v-model="colGroups.stabilityTemp" />抖动与温度(CV%/°C)</label>
              <label><input type="checkbox" v-model="colGroups.coreSummary" />逐核参数摘要</label>
              <label><input type="checkbox" v-model="colGroups.curationNote" />课题组与批注</label>
            </div>
            <div class="quick-sel-btns">
              <button type="button" class="btn-xs" @click="toggleSelectAllFiltered">
                {{ allFilteredSelected ? '取消全选' : `全选当前 (${filteredRows.length})` }}
              </button>
              <button v-if="selectedUids.length > 0" type="button" class="btn-xs" @click="selectedUids = []">
                清空 ({{ selectedUids.length }})
              </button>
            </div>
          </div>
        </div>
      </details>

      <!-- 勾选行激活的批量数据整理栏 -->
      <div v-if="selectedUids.length > 0" class="batch-curate-bar">
        <strong class="bcb-count">已勾选 {{ selectedUids.length }} 条记录：</strong>
        <button type="button" class="btn-xs primary" @click="sendSelectedToCharts">
          📊 添加到图示分析 (折线/饼图/小提琴/热力/热点) →
        </button>
        <button
          type="button"
          class="btn-xs"
          @click="applyCurationPatch(selectedUids, { starred: true }, `已将 ${selectedUids.length} 条记录加入 ★ 论文精选集`)"
        >
          ★ 批量标为论文精选
        </button>
        <button
          type="button"
          class="btn-xs"
          @click="applyCurationPatch(selectedUids, { starred: false }, `已取消 ${selectedUids.length} 条记录的星标`)"
        >
          取消星标
        </button>

        <div class="bcb-inline">
          <input
            v-model="batchGroupInput"
            list="preset-rq-groups"
            placeholder="输入课题分组名 (如 RQ1-核数梯度)"
          />
          <datalist id="preset-rq-groups">
            <option value="RQ1-核数梯度" />
            <option value="RQ2-通道正交" />
            <option value="RQ3-异构耦合" />
            <option value="RQ4-代码退化验证" />
            <option value="主论文精选表" />
          </datalist>
          <button
            type="button"
            class="btn-xs primary"
            @click="applyCurationPatch(selectedUids, { dataset_group: batchGroupInput }, `已将 ${selectedUids.length} 条记录归入「${batchGroupInput || '未分组'}」`)"
          >
            批量归入课题组
          </button>
        </div>

        <div class="bcb-inline">
          <input v-model="batchNoteInput" placeholder="输入统一批注说明..." />
          <button
            type="button"
            class="btn-xs"
            @click="applyCurationPatch(selectedUids, { note: batchNoteInput }, `已为 ${selectedUids.length} 条记录写入实验批注`)"
          >
            批量写批注
          </button>
        </div>

        <button type="button" class="btn-xs primary" @click="sendSelectedToCompare">
          送入 A/B 差分对比篮 (取前6条) →
        </button>
        <button
          v-if="filterCuration !== 'ARCHIVED'"
          type="button"
          class="btn-xs danger"
          @click="applyCurationPatch(selectedUids, { archived: true }, `已将 ${selectedUids.length} 条记录归档隐藏`); selectedUids = []"
        >
          归档隐藏异常项
        </button>
        <button
          v-else
          type="button"
          class="btn-xs"
          @click="applyCurationPatch(selectedUids, { archived: false }, `已从归档恢复 ${selectedUids.length} 条记录`); selectedUids = []"
        >
          恢复正常显示
        </button>
      </div>

      <div v-if="filteredRows.length === 0" class="wb-empty-box">
        <strong>当前没有匹配的实板测量数据（已默认隐藏内置示例数据，避免与真机结果混淆）。</strong>
        <p>您可以前往「逐核干扰实测」或「批量矩阵批跑」在开发板上运行实验，或临时开启示例数据体验多维图表：</p>
        <button type="button" class="btn-xs primary" @click="includeReference = true">
          临时显示 24 条内置示例数据
        </button>
      </div>

      <!-- 主实验数据表 -->
      <div v-else class="ledger-table-wrap">
        <table class="ledger-tbl">
          <thead>
            <tr>
              <th class="w-chk">
                <input type="checkbox" :checked="allFilteredSelected" @change="toggleSelectAllFiltered" />
              </th>
              <th class="w-star">★</th>
              <th>来源</th>
              <th class="sortable" @click="toggleSort('program_name')">
                受测程序 {{ sortBy === 'program_name' ? (sortDir === 'asc' ? '▲' : '▼') : '' }}
              </th>
              <th class="sortable" @click="toggleSort('config_label')">
                并发配置 {{ sortBy === 'config_label' ? (sortDir === 'asc' ? '▲' : '▼') : '' }}
              </th>
              <th class="sortable num" title="每组实验配对重复运行轮次 n" @click="toggleSort('rounds_n')">
                轮次 {{ sortBy === 'rounds_n' ? (sortDir === 'asc' ? '▲' : '▼') : '' }}
              </th>
              <template v-if="colGroups.baseTime">
                <th class="sortable num" @click="toggleSort('solo_ms')">
                  Solo (ms) {{ sortBy === 'solo_ms' ? (sortDir === 'asc' ? '▲' : '▼') : '' }}
                </th>
                <th class="sortable num" title="多轮算术均值 ± Student-t 95% 置信半宽" @click="toggleSort('mean_ms')">
                  Mean ± 95%CI {{ sortBy === 'mean_ms' ? (sortDir === 'asc' ? '▲' : '▼') : '' }}
                </th>
              </template>
              <template v-if="colGroups.quantilesHwm">
                <th class="sortable num" title="多轮并发耗时实测全区间 [Min, HWM] 与极差 Δ" @click="toggleSort('hwm_ms')">
                  并发区间 [Min ~ HWM] {{ sortBy === 'hwm_ms' ? (sortDir === 'asc' ? '▲' : '▼') : '' }}
                </th>
                <th class="sortable num" @click="toggleSort('p95_ms')">
                  P50 / P95 {{ sortBy === 'p95_ms' ? (sortDir === 'asc' ? '▲' : '▼') : '' }}
                </th>
              </template>
              <template v-if="colGroups.netSlowdown">
                <th class="sortable num" @click="toggleSort('net_pct')">
                  ΔT {{ sortBy === 'net_pct' ? (sortDir === 'asc' ? '▲' : '▼') : '' }}
                </th>
                <th class="sortable num" title="平均减速比及多轮减速比区间 [Min× ~ HWM×]" @click="toggleSort('if_trim')">
                  IF 均值 [区间×] {{ sortBy === 'if_trim' ? (sortDir === 'asc' ? '▲' : '▼') : '' }}
                </th>
              </template>
              <template v-if="colGroups.stabilityTemp">
                <th class="sortable num" @click="toggleSort('cv_pct')">
                  波动率 CV% {{ sortBy === 'cv_pct' ? (sortDir === 'asc' ? '▲' : '▼') : '' }}
                </th>
                <th class="sortable num" @click="toggleSort('temp_c')">
                  温度 {{ sortBy === 'temp_c' ? (sortDir === 'asc' ? '▲' : '▼') : '' }}
                </th>
              </template>
              <th v-if="colGroups.coreSummary">完整核参数</th>
              <th v-if="colGroups.curationNote">课题分组 / 批注</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="r in filteredRows"
              :key="r.uid"
              :class="{ selected: selectedUids.includes(r.uid), starred: r.starred }"
            >
              <td>
                <input
                  type="checkbox"
                  :checked="selectedUids.includes(r.uid)"
                  @change="toggleRowSelect(r.uid)"
                />
              </td>
              <td>
                <button
                  type="button"
                  class="star-btn"
                  :class="{ on: r.starred }"
                  title="切换星标收藏"
                  @click="applyCurationPatch([r.uid], { starred: !r.starred }, r.starred ? '已取消星标' : '已加入星标收藏')"
                >
                  {{ r.starred ? '★' : '☆' }}
                </button>
              </td>
              <td>
                <span class="src-chip" :class="r.source_kind">{{ sourceKindLabel(r.source_kind) }}</span>
              </td>
              <td>
                <strong>{{ r.program_name }}</strong>
                <div style="font-size: 11px; color: #64748b">{{ r.board_name }}</div>
              </td>
              <td>
                <div>
                  <strong>{{ r.config_label }}</strong>
                  <span class="ch-chip" style="margin-left: 6px">{{ channelLabels[r.dominant_channel] || r.dominant_channel }}</span>
                </div>
                <div style="font-size: 11px; color: #526071; margin-top: 2px">
                  {{ r.active_cores }}C · {{ r.core_summary }}
                </div>
              </td>
              <td class="num">
                <button
                  type="button"
                  class="wb-rounds-badge"
                  :title="`重复测量 n=${wbRowRep(r).n} 轮 · 点击查看完整区间标尺与逐轮样本`"
                  @click="openRowInspector(r)"
                >
                  ×{{ wbRowRep(r).n }}轮
                </button>
              </td>
              <template v-if="colGroups.baseTime">
                <td class="num">{{ r.solo_ms.toFixed(2) }}</td>
                <td class="num" :title="`95% CI: [${wbRowRep(r).ciLoMs.toFixed(3)}, ${wbRowRep(r).ciHiMs.toFixed(3)}] ms · σ=${wbRowRep(r).stdMs.toFixed(3)}ms`">
                  <strong>{{ r.mean_ms.toFixed(2) }}</strong>
                  <small class="wb-ci-sub">±{{ wbRowRep(r).ciHalfMs.toFixed(2) }}</small>
                </td>
              </template>
              <template v-if="colGroups.quantilesHwm">
                <td class="num" :title="`Min=${wbRowRep(r).minMs.toFixed(3)}ms · Q1=${wbRowRep(r).q1Ms.toFixed(3)}ms · P50=${r.p50_ms.toFixed(3)}ms · Q3=${wbRowRep(r).q3Ms.toFixed(3)}ms · P95=${r.p95_ms.toFixed(3)}ms · HWM=${r.hwm_ms.toFixed(3)}ms`">
                  <div class="wb-span-cell">
                    <span>[{{ wbRowRep(r).minMs.toFixed(2) }}, <b class="hwm-td">{{ r.hwm_ms.toFixed(2) }}</b>]</span>
                    <div class="wb-mini-whisker">
                      <i class="wmw-solo" :style="{ left: `${wbRowRep(r).soloPct}%` }"></i>
                      <i
                        class="wmw-line"
                        :style="{
                          left: `${wbRowRep(r).minPct}%`,
                          width: `${Math.max(2, wbRowRep(r).hwmPct - wbRowRep(r).minPct)}%`,
                        }"
                      ></i>
                      <i
                        class="wmw-iqr"
                        :style="{
                          left: `${wbRowRep(r).q1Pct}%`,
                          width: `${Math.max(3, wbRowRep(r).q3Pct - wbRowRep(r).q1Pct)}%`,
                        }"
                      ></i>
                      <i class="wmw-mean" :style="{ left: `${wbRowRep(r).meanPct}%` }"></i>
                      <i class="wmw-hwm" :style="{ left: `${wbRowRep(r).hwmPct}%` }"></i>
                    </div>
                  </div>
                </td>
                <td class="num">{{ r.p50_ms.toFixed(2) }} / {{ r.p95_ms.toFixed(2) }}</td>
              </template>
              <template v-if="colGroups.netSlowdown">
                <td class="num delta-td">+{{ r.net_delay_ms.toFixed(2) }} (+{{ r.net_pct.toFixed(1) }}%)</td>
                <td class="num">
                  <strong>{{ r.if_trim.toFixed(2) }}×</strong>
                  <span style="font-size: 10.5px; color: #7f2d2a; display: block">
                    [{{ wbRowRep(r).minIf.toFixed(2) }}~{{ r.hwm_if.toFixed(2) }}×]
                  </span>
                </td>
              </template>
              <template v-if="colGroups.stabilityTemp">
                <td class="num">{{ r.cv_pct.toFixed(2) }}%</td>
                <td class="num">{{ r.temp_c ? `${r.temp_c}°C` : '—' }}</td>
              </template>
              <td v-if="colGroups.coreSummary" class="mono-sm" :title="r.core_summary">
                {{ r.core_summary.slice(0, 38) }}{{ r.core_summary.length > 38 ? '…' : '' }}
              </td>
              <td v-if="colGroups.curationNote">
                <span v-if="r.dataset_group" class="grp-tag">{{ r.dataset_group }}</span>
                <span v-if="r.note" class="note-preview" :title="r.note">{{ r.note.slice(0, 16) }}</span>
                <button type="button" class="btn-link-xs" @click="openRowInspector(r)">
                  {{ r.dataset_group || r.note ? '编辑' : '+分组/注' }}
                </button>
              </td>
              <td class="act-cell">
                <button
                  type="button"
                  class="btn-xs"
                  :class="{ primary: chartBasketUids.includes(r.uid) }"
                  title="将该条数据添加到自定义图示数据篮（折线图/饼图/小提琴图/热力图/热点图）"
                  @click="toggleChartBasketItem(r.uid)"
                >
                  {{ chartBasketUids.includes(r.uid) ? '✓已入图' : '+入图' }}
                </button>
                <button
                  type="button"
                  class="btn-xs"
                  title="查看完整逐核参数与编辑分组/批注"
                  @click="openRowInspector(r)"
                >
                  详情
                </button>
                <button
                  type="button"
                  class="btn-xs"
                  :class="{ active: compareUids.includes(r.uid) }"
                  @click="toggleCompareItem(r.uid)"
                >
                  {{ compareUids.includes(r.uid) ? '已对比' : '+对比' }}
                </button>
                <button
                  v-if="r.interferers?.length"
                  type="button"
                  class="btn-xs"
                  title="将该组背景核配置压入批量批跑队列"
                  @click="emit('enqueue-batch', { interferers: r.interferers, label: r.config_label })"
                >
                  +入队
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- ========================================================== -->
    <!-- SUB-VIEW 02: 多维分组透视与二维交叉汇总表 (Pivot Engine)   -->
    <!-- ========================================================== -->
    <div v-else-if="wbView === 'pivot'" class="pivot-zone">
      <div class="card">
        <div class="pv-head">
          <div>
            <h3>一维分组统计汇总表（{{ filteredRows.length }} 条记录）</h3>
          </div>
          <div class="pv-controls">
            <span>按维度聚合：</span>
            <select v-model="pivotDim">
              <option value="program_name">按受测程序汇总 (Victim Program)</option>
              <option value="dominant_channel">按主导干扰通道汇总 (Interference Channel)</option>
              <option value="active_cores">按激活后台核数汇总 (Active Cores 1C/2C/3C)</option>
              <option value="dataset_group">按自定义课题实验组汇总 (Dataset Group)</option>
              <option value="source_title">按实验批次来源汇总 (Source Batch)</option>
            </select>
            <button
              type="button"
              class="btn-xs primary"
              @click="exportScope = 'pivot'; wbView = 'explorer'"
            >
              导出此透视三线表 →
            </button>
          </div>
        </div>

        <div class="ledger-table-wrap">
          <table class="ledger-tbl">
            <thead>
              <tr>
                <th>聚合分组键</th>
                <th class="num">样本数 N</th>
                <th class="num">Min IF</th>
                <th class="num">算术均值 IF</th>
                <th class="num">几何均值 GeoMean IF</th>
                <th class="num">中位数 P50 (IQR)</th>
                <th class="num">平均 P95 IF</th>
                <th class="num">最坏高水位 Max HWM</th>
                <th class="num">平均净延迟 ΔT%</th>
                <th class="num">显著率 (≥3%)</th>
                <th>减速包络区间 [Min ── GeoMean ── ◆ HWM]</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="pr in pivot1DRows.rows" :key="pr.groupKey">
                <td><strong>{{ pr.groupKey }}</strong></td>
                <td class="num">{{ pr.count }}</td>
                <td class="num">{{ pr.minIf.toFixed(2) }}×</td>
                <td class="num">{{ pr.meanIf.toFixed(3) }}×</td>
                <td class="num"><strong>{{ pr.geoIf.toFixed(3) }}×</strong></td>
                <td class="num">{{ pr.medIf.toFixed(2) }}× ({{ pr.iqrIf.toFixed(2) }})</td>
                <td class="num">{{ pr.meanP95If.toFixed(2) }}×</td>
                <td class="num hwm-td">{{ pr.maxHwmIf.toFixed(3) }}×</td>
                <td class="num delta-td">+{{ pr.meanNetPct.toFixed(1) }}%</td>
                <td class="num">{{ pr.sigPct }}%</td>
                <td class="range-bar-td">
                  <div class="rb-track">
                    <div
                      class="rb-span"
                      :style="{
                        left: `${(pr.minIf / pivot1DRows.scaleMax) * 100}%`,
                        width: `${Math.max(2, ((pr.maxHwmIf - pr.minIf) / pivot1DRows.scaleMax) * 100)}%`,
                      }"
                    ></div>
                    <i
                      class="rb-geo"
                      :style="{ left: `${(pr.geoIf / pivot1DRows.scaleMax) * 100}%` }"
                      :title="`GeoMean ${pr.geoIf}×`"
                    ></i>
                    <i
                      class="rb-hwm"
                      :style="{ left: `${(pr.maxHwmIf / pivot1DRows.scaleMax) * 100}%` }"
                      :title="`Max HWM ${pr.maxHwmIf}×`"
                    ></i>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- 二维交叉透视矩阵（默认折叠，按需展开） -->
      <details class="rvs-fold">
        <summary>
          <span class="rvs-fold-title">展开二维交叉数据透视矩阵（行维度 × 列维度 × 聚合统计量）</span>
          <span class="rvs-fold-meta">{{ crossPivotTable.rowKeys.length }} × {{ crossPivotTable.colKeys.length }} 矩阵</span>
        </summary>
        <div class="rvs-fold-body">
          <div class="pv-head">
            <div>
              <h3>二维交叉数据透视矩阵</h3>
            </div>
          <div class="pv-controls">
            <label>
              行维度：
              <select v-model="crossRowDim">
                <option value="program_name">受测程序</option>
                <option value="dataset_group">课题实验组</option>
                <option value="source_title">实验批次</option>
              </select>
            </label>
            <label>
              列维度：
              <select v-model="crossColDim">
                <option value="dominant_channel">主导干扰通道</option>
                <option value="active_cores">激活后台核数</option>
                <option value="dataset_group">课题实验组</option>
              </select>
            </label>
            <label>
              单元格指标：
              <select v-model="crossMetric">
                <option value="geo_if">几何均值 GeoMean IF (×)</option>
                <option value="max_hwm_if">最坏高水位 Max HWM (×)</option>
                <option value="mean_net_pct">平均净延迟增幅 ΔT%</option>
                <option value="count">样本计数 Count (N)</option>
              </select>
            </label>
          </div>
        </div>

        <div class="ledger-table-wrap">
          <table class="ledger-tbl">
            <thead>
              <tr>
                <th>行维度 \ 列维度</th>
                <th v-for="ck in crossPivotTable.colKeys" :key="ck" class="num">{{ ck }}</th>
                <th class="num">行总计汇总</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="mr in crossPivotTable.matrix" :key="mr.rowKey">
                <td><strong>{{ mr.rowKey }}</strong></td>
                <td
                  v-for="(cell, ci) in mr.cells"
                  :key="ci"
                  class="num"
                  :style="crossCellStyle(cell?.ratio)"
                >
                  {{ cell ? cell.text : '—' }}
                </td>
                <td class="num"><strong>{{ mr.rowAll?.text || '—' }}</strong></td>
              </tr>
            </tbody>
          </table>
        </div>
        </div>
      </details>
    </div>

    <!-- ========================================================== -->
    <!-- SUB-VIEW 03: 多记录并排 A/B 差分与净干扰延迟增量 δI 对比篮 -->
    <!-- ========================================================== -->
    <div v-else-if="wbView === 'diff'" class="card">
      <div class="pv-head">
        <div style="display: flex; align-items: center; gap: 8px">
          <h3>多记录并排差分对比检视器</h3>
          <span class="rvs-info-dot" data-hover-tip="并排对比逐核植入参数、高水位偏移与净干扰延迟增量差 δI = ΔT_cand - ΔT_base。">计算说明</span>
        </div>
        <div class="pv-controls" v-if="comparedRows.length > 0">
          <label>
            基准对照项 (Baseline)：
            <select v-model="baselineUid">
              <option v-for="cr in comparedRows" :key="cr.uid" :value="cr.uid">
                {{ cr.program_name }} × {{ cr.config_label }} (IF={{ cr.if_trim }}×)
              </option>
            </select>
          </label>
          <button type="button" class="btn-xs danger" @click="compareUids = []; baselineUid = ''">
            清空对比篮
          </button>
        </div>
      </div>

      <div v-if="comparedRows.length === 0" class="empty-box">
        当前对比篮为空：请在「[01] 全量台账」中点击任意记录右侧的「+对比」按钮（或勾选多行后点击「送入 A/B 差分对比篮」），最多支持 6 条记录并排对比。
      </div>
      <div v-else class="ledger-table-wrap">
        <table class="ledger-tbl diff-tbl">
          <thead>
            <tr>
              <th style="min-width: 165px">对比属性 / 度量项</th>
              <th
                v-for="cr in comparedRows"
                :key="cr.uid"
                :class="{ 'base-col-hd': cr.uid === baselineRow?.uid }"
              >
                <div class="diff-hd-top">
                  <span class="src-chip" :class="cr.source_kind">{{ cr.source_kind }}</span>
                  <span v-if="cr.uid === baselineRow?.uid" class="base-pill">BASELINE 基准</span>
                  <button type="button" class="rm-cmp" @click="toggleCompareItem(cr.uid)">✕</button>
                </div>
                <div class="diff-hd-title">{{ cr.program_name }}</div>
                <div class="diff-hd-sub">{{ cr.config_label }}</div>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>主导通道 / 激活核数</strong></td>
              <td v-for="cr in comparedRows" :key="cr.uid">
                <span class="ch-chip">{{ cr.dominant_channel }}</span>
                <strong>{{ cr.active_cores }}C</strong> (总工作集 {{ cr.total_ws_kb }} KiB)
              </td>
            </tr>
            <tr v-for="cid in [1, 2, 3]" :key="'c-' + cid">
              <td><strong>CPU {{ cid }} 植入参数</strong></td>
              <td
                v-for="cr in comparedRows"
                :key="cr.uid"
                class="mono-sm"
                :class="{
                  'param-changed':
                    baselineRow &&
                    cr.uid !== baselineRow.uid &&
                    coreSpecAt(cr, cid) !== coreSpecAt(baselineRow, cid),
                }"
              >
                {{ coreSpecAt(cr, cid) }}
              </td>
            </tr>
            <tr>
              <td><strong>单核隔离基线 T<sub>solo</sub></strong></td>
              <td v-for="cr in comparedRows" :key="cr.uid" class="mono-num">
                {{ cr.solo_ms.toFixed(3) }} ms (O<sub>sched</sub>={{ cr.overhead_ms.toFixed(3) }} ms)
              </td>
            </tr>
            <tr>
              <td><strong>重复轮次 &amp; 均值 95% CI</strong></td>
              <td v-for="cr in comparedRows" :key="cr.uid" class="mono-num">
                <b>×{{ wbRowRep(cr).n }} 轮</b> · {{ cr.mean_ms.toFixed(3) }} ms
                (95%CI [{{ wbRowRep(cr).ciLoMs.toFixed(2) }}, {{ wbRowRep(cr).ciHiMs.toFixed(2) }}] · CV {{ cr.cv_pct.toFixed(2) }}%)
              </td>
            </tr>
            <tr>
              <td><strong>多轮实测区间 [Min, HWM]</strong></td>
              <td v-for="cr in comparedRows" :key="cr.uid" class="mono-num hwm-td">
                [{{ wbRowRep(cr).minMs.toFixed(3) }}, {{ cr.hwm_ms.toFixed(3) }}] ms
                (Δ={{ wbRowRep(cr).spanMs.toFixed(3) }}ms · [{{ wbRowRep(cr).minIf.toFixed(2) }}×~{{ cr.hwm_if.toFixed(2) }}×])
              </td>
            </tr>
            <tr>
              <td><strong>分位读数 P50 / P95</strong></td>
              <td v-for="cr in comparedRows" :key="cr.uid" class="mono-num">
                P50: {{ cr.p50_ms.toFixed(3) }} ms / P95: {{ cr.p95_ms.toFixed(3) }} ms
              </td>
            </tr>
            <tr>
              <td><strong>净多核争用延迟 ΔT</strong></td>
              <td v-for="cr in comparedRows" :key="cr.uid" class="mono-num delta-td">
                +{{ cr.net_delay_ms.toFixed(3) }} ms (+{{ cr.net_pct.toFixed(2) }}%) · IF={{ cr.if_trim.toFixed(3) }}×
              </td>
            </tr>
            <tr v-if="baselineRow">
              <td><strong>相对基准净干扰增量差 δI</strong></td>
              <td v-for="cr in comparedRows" :key="cr.uid" class="mono-num">
                <template v-if="cr.uid === baselineRow.uid">
                  <span class="muted">0.000 ms (基准项)</span>
                </template>
                <template v-else>
                  <strong
                    :class="
                      cr.net_delay_ms - baselineRow.net_delay_ms > 0 ? 'hwm-txt' : 'ok-txt'
                    "
                  >
                    {{
                      cr.net_delay_ms - baselineRow.net_delay_ms >= 0 ? '+' : ''
                    }}{{ (cr.net_delay_ms - baselineRow.net_delay_ms).toFixed(3) }} ms
                    ({{
                      (((cr.net_delay_ms - baselineRow.net_delay_ms) / Math.max(0.01, baselineRow.mean_ms)) * 100 >= 0
                        ? '+'
                        : '') +
                      (((cr.net_delay_ms - baselineRow.net_delay_ms) / Math.max(0.01, baselineRow.mean_ms)) * 100).toFixed(1)
                    }}%)
                  </strong>
                </template>
              </td>
            </tr>
            <tr>
              <td><strong>时序分解视觉条 (至 HWM)</strong></td>
              <td v-for="cr in comparedRows" :key="cr.uid">
                <div class="cmp-bar-stack">
                  <div
                    class="cbs solo"
                    :style="{ width: `${(cr.solo_ms / maxCompareHwmMs) * 100}%` }"
                    :title="`Solo ${cr.solo_ms}ms`"
                  ></div>
                  <div
                    class="cbs net"
                    :style="{ width: `${(cr.net_delay_ms / maxCompareHwmMs) * 100}%` }"
                    :title="`净争用 ΔT +${cr.net_delay_ms}ms`"
                  ></div>
                  <div
                    class="cbs tail"
                    :style="{ width: `${(Math.max(0, cr.hwm_ms - cr.mean_ms) / maxCompareHwmMs) * 100}%` }"
                    :title="`HWM 尾部 +${(cr.hwm_ms - cr.mean_ms).toFixed(2)}ms`"
                  ></div>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- ========================================================== -->
    <!-- SUB-VIEW 04: 双轴散点关联探索与五格式出版级导出工作台       -->
    <!-- ========================================================== -->
    <div v-else class="explorer-grid">
      <!-- 左：自定义 X×Y 双轴指标散点关联图 -->
      <div class="card">
        <div class="pv-head">
          <h3>双轴指标散点关联探索（Pearson r = {{ scatterSvg?.pearsonR ?? 0 }}）</h3>
        </div>

        <div class="xy-selectors">
          <label>
            X 轴指标：
            <select v-model="scatterX">
              <option v-for="(lbl, k) in numericAxisMeta" :key="k" :value="k">{{ lbl }}</option>
            </select>
          </label>
          <label>
            Y 轴指标：
            <select v-model="scatterY">
              <option v-for="(lbl, k) in numericAxisMeta" :key="k" :value="k">{{ lbl }}</option>
            </select>
          </label>
          <label>
            着色依据：
            <select v-model="scatterColorBy">
              <option value="channel">按主导干扰通道</option>
              <option value="cores">按激活后台核数 (1C/2C/3C)</option>
              <option value="starred">按 ★ 论文精选标记</option>
            </select>
          </label>
        </div>

        <svg v-if="scatterSvg" :viewBox="`0 0 ${scatterSvg.W} ${scatterSvg.H}`" class="sc-svg">
          <rect
            :x="scatterSvg.padL"
            :y="scatterSvg.padT"
            :width="scatterSvg.innerW"
            :height="scatterSvg.innerH"
            fill="#fbfdff"
            stroke="#cbd5e1"
          />
          <g v-for="(yt, yi) in scatterSvg.yTicks" :key="'sy-' + yi">
            <line :x1="scatterSvg.padL" :y1="yt.y" :x2="scatterSvg.W - scatterSvg.padR" :y2="yt.y" stroke="#e2e8f0" />
            <text :x="scatterSvg.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#475569" font-family="Consolas, monospace">
              {{ yt.label }}
            </text>
          </g>
          <g v-for="(xt, xi) in scatterSvg.xTicks" :key="'sx-' + xi">
            <line :x1="xt.x" :y1="scatterSvg.padT" :x2="xt.x" :y2="scatterSvg.padT + scatterSvg.innerH" stroke="#edf2f7" />
            <text :x="xt.x" :y="scatterSvg.H - 10" text-anchor="middle" font-size="9.5" fill="#334155" font-family="Consolas, monospace">
              {{ xt.label }}
            </text>
          </g>
          <g v-for="(d, di) in scatterSvg.dots" :key="di">
            <circle
              :cx="d.cx"
              :cy="d.cy"
              :r="d.rSize"
              :fill="d.color"
              stroke="#ffffff"
              stroke-width="1"
              style="cursor: pointer"
              @click="openRowInspector(d.row)"
            >
              <title>{{ d.row.program_name }} × {{ d.row.config_label }} | X={{ d.row[scatterX] }}, Y={{ d.row[scatterY] }} (点击编辑分组/批注)</title>
            </circle>
          </g>
        </svg>
        <p class="sc-hint">提示：点击图中任意数据点可弹出该记录的完整逐核配置与课题分组/批注编辑框。</p>
      </div>

      <!-- 右：五格式科研数据与 Python 绘图复现脚本导出器 -->
      <div class="card">
        <div class="pv-head">
          <h3>五格式科研数据与图表复现导出器</h3>
          <div class="pv-controls">
            <button type="button" class="btn-xs" @click="copyExportContent">复制到剪贴板</button>
            <button type="button" class="btn-xs primary" @click="downloadExportFile">
              下载导出文件
            </button>
          </div>
        </div>

        <div class="exp-options">
          <label>
            导出数据范围：
            <select v-model="exportScope">
              <option value="filtered">当前筛选结果集 ({{ filteredRows.length }} 条)</option>
              <option value="starred">★ 论文精选星标集 ({{ workbookSummary.starredTotal }} 条)</option>
              <option value="selected">当前勾选子集 ({{ selectedUids.length }} 条)</option>
              <option value="pivot">当前一维分组透视汇总表 ({{ pivot1DRows.rows.length }} 组)</option>
            </select>
          </label>
          <div class="fmt-tabs">
            <button type="button" :class="{ active: exportFormat === 'latex' }" @click="exportFormat = 'latex'">
              LaTeX 三线表
            </button>
            <button type="button" :class="{ active: exportFormat === 'csv' }" @click="exportFormat = 'csv'">
              CSV (Excel/R)
            </button>
            <button type="button" :class="{ active: exportFormat === 'markdown' }" @click="exportFormat = 'markdown'">
              Markdown 表
            </button>
            <button type="button" :class="{ active: exportFormat === 'python' }" @click="exportFormat = 'python'">
              Python 绘图脚本
            </button>
            <button type="button" :class="{ active: exportFormat === 'json' }" @click="exportFormat = 'json'">
              结构化 JSON
            </button>
          </div>
        </div>

        <pre class="exp-preview">{{ generatedExportText }}</pre>
      </div>
    </div>

    <!-- 单条记录详情检视与分组/批注编辑弹窗 -->
    <div v-if="detailRow" class="modal-mask" @click.self="detailRow = null">
      <div class="modal-box">
        <div class="mb-head">
          <h3>实验记录检视与整理批注 — {{ detailRow.program_name }}</h3>
          <button type="button" @click="detailRow = null">✕</button>
        </div>
        <div class="insp-meta">
          <div><strong>来源：</strong>{{ detailRow.source_title }} · <b>{{ detailRow.board_name }}</b> (<code>{{ detailRow.uid }}</code>)</div>
          <div><strong>配置：</strong>{{ detailRow.config_label }} ({{ detailRow.core_summary }})</div>

          <!-- Rapita RVS 多轮重复分布与区间标尺 -->
          <div class="insp-rep-box">
            <div class="irb-pills">
              <span class="irb-pill primary">重复 n = <b>{{ wbRowRep(detailRow).n }} 轮</b></span>
              <span class="irb-pill">并发区间 <b>[{{ wbRowRep(detailRow).minMs.toFixed(3) }}, {{ detailRow.hwm_ms.toFixed(3) }}] ms</b> (极差 Δ={{ wbRowRep(detailRow).spanMs.toFixed(3) }}ms)</span>
              <span class="irb-pill">Mean 95% CI <b>[{{ wbRowRep(detailRow).ciLoMs.toFixed(3) }}, {{ wbRowRep(detailRow).ciHiMs.toFixed(3) }}] ms</b></span>
              <span class="irb-pill">减速区间 <b>[{{ wbRowRep(detailRow).minIf.toFixed(3) }}×, {{ detailRow.hwm_if.toFixed(3) }}×]</b></span>
            </div>
            <div class="irb-quantiles">
              Solo={{ detailRow.solo_ms.toFixed(3) }}ms · Min={{ wbRowRep(detailRow).minMs.toFixed(3) }}ms · Q1={{ wbRowRep(detailRow).q1Ms.toFixed(3) }}ms · P50={{ detailRow.p50_ms.toFixed(3) }}ms · Mean={{ detailRow.mean_ms.toFixed(3) }}ms · Q3={{ wbRowRep(detailRow).q3Ms.toFixed(3) }}ms · P95={{ detailRow.p95_ms.toFixed(3) }}ms · HWM={{ detailRow.hwm_ms.toFixed(3) }}ms · σ={{ wbRowRep(detailRow).stdMs.toFixed(3) }}ms (CV={{ detailRow.cv_pct.toFixed(2) }}%)
            </div>
            <!-- 视觉区间箱须标尺 -->
            <div class="irb-ruler">
              <div class="irbr-track">
                <i class="wmw-solo" :style="{ left: `${wbRowRep(detailRow).soloPct}%` }" :title="`Solo ${detailRow.solo_ms}ms`"></i>
                <i
                  class="wmw-line"
                  :style="{
                    left: `${wbRowRep(detailRow).minPct}%`,
                    width: `${Math.max(1, wbRowRep(detailRow).hwmPct - wbRowRep(detailRow).minPct)}%`,
                  }"
                ></i>
                <i
                  class="wmw-iqr"
                  :style="{
                    left: `${wbRowRep(detailRow).q1Pct}%`,
                    width: `${Math.max(2, wbRowRep(detailRow).q3Pct - wbRowRep(detailRow).q1Pct)}%`,
                  }"
                ></i>
                <i class="wmw-mean" :style="{ left: `${wbRowRep(detailRow).meanPct}%` }" :title="`Mean ${detailRow.mean_ms}ms`"></i>
                <i class="wmw-hwm" :style="{ left: `${wbRowRep(detailRow).hwmPct}%` }" :title="`HWM ${detailRow.hwm_ms}ms`"></i>
              </div>
              <div class="irbr-legend">
                <span><b style="color:#1e6f5c">┃</b> Solo {{ detailRow.solo_ms.toFixed(2) }}ms</span>
                <span>┣ Min {{ wbRowRep(detailRow).minMs.toFixed(2) }}ms</span>
                <span>[Q1..Q3]</span>
                <span><b style="color:#1e3a8a">●</b> Mean {{ detailRow.mean_ms.toFixed(2) }}ms</span>
                <span><b style="color:#991b1b">◆</b> HWM {{ detailRow.hwm_ms.toFixed(2) }}ms</span>
              </div>
            </div>
            <!-- 若存在真实逐轮样本序列 R1..Rn，直接列出每轮精确读数 -->
            <div v-if="detailRow.has_raw_rounds && detailRow.round_samples?.length" class="irb-rounds-grid">
              <div v-for="rs in detailRow.round_samples" :key="rs.r" class="irbr-chip">
                <b>#{{ rs.r }}</b>
                <span>{{ rs.corun_ms.toFixed(3) }}ms</span>
                <small>({{ rs.if_val.toFixed(2) }}×)</small>
              </div>
            </div>
          </div>

          <div v-if="detailRow.per_core_shares?.length" class="insp-core-shares">
            <strong>多核施压参数拆解（注：多核百分比为参数权重估算，非硬件通道测量）：</strong>
            <div v-for="cs in detailRow.per_core_shares" :key="cs.core_id" class="ics-line">
              <code>CPU {{ cs.core_id }}</code> {{ cs.channel_cn }} ({{ cs.working_set_kb }}KiB / {{ cs.stride_bytes }}B) → {{ cs.is_estimated ? '参数估算' : '1C实测' }} <b>{{ cs.share_pct }}%</b> (≈ +{{ cs.est_delay_ms }}ms) · {{ cs.mechanism_note }}
            </div>
          </div>
        </div>
        <label class="insp-field">
          <span>所属课题实验分组标签（如 RQ1-核数梯度 / RQ2-通道正交 / 主表精选）：</span>
          <input v-model="editGroupVal" list="preset-rq-groups" placeholder="输入分组名称，留空表示未分组" />
        </label>
        <label class="insp-field">
          <span>研究员实验批注（记录环境条件、参数掩蔽现象或异常原因）：</span>
          <textarea v-model="editNoteVal" rows="3" placeholder="输入实验现象或复核备注..."></textarea>
        </label>
        <div class="mb-foot">
          <button type="button" class="btn-xs" @click="detailRow = null">取消</button>
          <button type="button" class="btn-xs primary" @click="saveRowInspector">保存分组与批注</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.wb-root { display: flex; flex-direction: column; gap: 10px; }
.card { background: #fbfcfd; border: 1px solid #cfd6e0; border-top: 2px solid var(--rvs-accent); border-radius: 2px; padding: 12px 14px; }
.eyebrow { font-family: 'Consolas', monospace; font-size: 9.5px; font-weight: 700; color: #64748b; letter-spacing: 0.5px; display: block; margin-bottom: 2px; }

/* 顶部低眩光灰蓝遥测栏 */
.wb-telemetry-bar {
  display: grid;
  grid-template-columns: repeat(6, 1fr);
  background: #f2f5f9;
  border: 1px solid #c8d1dd;
  border-top: 2px solid var(--rvs-accent);
  border-radius: 2px;
  color: #1f2937;
}
@media (max-width: 1160px) { .wb-telemetry-bar { grid-template-columns: repeat(3, 1fr); } }
@media (max-width: 680px) { .wb-telemetry-bar { grid-template-columns: 1fr; } }
.wt-cell { padding: 8px 11px; border-right: 1px solid #d5dde7; display: flex; flex-direction: column; gap: 2px; }
.wt-cell:last-child { border-right: none; }
.wt-lbl { font-family: 'Consolas', monospace; font-size: 9.5px; font-weight: 700; color: #526071; }
.wt-val { font-family: 'Consolas', monospace; font-size: 17px; font-weight: 700; color: #1f2937; font-variant-numeric: tabular-nums; }
.wt-val small { font-size: 11px; color: #64748b; }
.wt-sub { font-size: 10px; color: #64748b; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.wt-cell.star .wt-val { color: #7a5c2e; }
.wt-cell.hwm .wt-val { color: #7f2d2a; }

.wb-err { background: #fef2f2; border: 1px solid #fca5a5; color: #991b1b; padding: 7px 12px; border-radius: 3px; font-size: 12px; display: flex; justify-content: space-between; }
.wb-ok { background: #f0fdf4; border: 1px solid #86efac; color: #166534; padding: 7px 12px; border-radius: 3px; font-size: 12px; display: flex; justify-content: space-between; }
.wb-err button, .wb-ok button { background: none; border: none; cursor: pointer; color: inherit; }

/* 显式已有数据提取与可视化分类胶囊筛选舱 */
.extractor-band {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-bottom: 8px;
  margin-bottom: 8px;
  border-bottom: 1px dashed #cbd5e1;
}
.eb-left, .eb-right, .visual-facets-row {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}
.eb-tag {
  font-size: 11px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 3px;
  background: #dff2ea;
  color: #155342;
  white-space: nowrap;
}
.eb-tag.alt {
  background: #e8eef6;
  color: #1e3a5f;
}
.eb-export-lbl {
  font-size: 11.5px;
  font-weight: 700;
  color: #1e293b;
}
.pill-group {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}
.cat-pill {
  background: #ffffff;
  border: 1px solid #cbd5e1;
  color: #334155;
  padding: 3.5px 8.5px;
  border-radius: 12px;
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.12s;
}
.cat-pill:hover {
  border-color: var(--rvs-accent, #1e6f5c);
  color: var(--rvs-accent, #1e6f5c);
}
.cat-pill.active {
  background: var(--rvs-accent, #1e6f5c);
  border-color: var(--rvs-accent, #1e6f5c);
  color: #ffffff;
  font-weight: 700;
}
.cat-pill.star.active {
  background: #b45309;
  border-color: #b45309;
}
.batch-sel {
  max-width: 310px;
  font-weight: 600;
}
.insp-core-shares {
  margin-top: 4px;
  padding-top: 5px;
  border-top: 1px dashed #cbd5e1;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.ics-line {
  font-size: 11.2px;
  color: #1e293b;
}
.rwr-rds { font-size: 10px; color: #64748b; margin-left: 2px; font-weight: 600; }
.wb-rounds-badge {
  border: 1px solid #b8c9dc;
  background: #eaf1f8;
  color: #1e3a5f;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-size: 10.8px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 3px;
  cursor: pointer;
}
.wb-rounds-badge:hover { background: var(--rvs-accent, #1e6f5c); border-color: var(--rvs-accent, #1e6f5c); color: #fff; }
.wb-ci-sub { font-size: 10px; color: #64748b; margin-left: 2px; }
.wb-span-cell { display: flex; flex-direction: column; align-items: flex-end; gap: 2px; min-width: 118px; }
.wb-mini-whisker, .irbr-track {
  position: relative;
  width: 100%;
  height: 7px;
  background: #edf2f7;
  border-radius: 2px;
  overflow: hidden;
}
.irbr-track { height: 12px; border: 1px solid #cbd5e1; }
.wmw-solo { position: absolute; top: 0; bottom: 0; width: 2px; background: #1e6f5c; z-index: 2; }
.wmw-line { position: absolute; top: 50%; height: 2px; transform: translateY(-50%); background: #64748b; }
.wmw-iqr { position: absolute; top: 1px; bottom: 1px; background: rgba(43, 76, 126, 0.28); border: 1px solid #2b4c7e; border-radius: 1px; }
.wmw-mean { position: absolute; top: 1px; bottom: 1px; width: 2.5px; background: #1e3a8a; z-index: 3; }
.wmw-hwm { position: absolute; top: 0; bottom: 0; width: 3px; background: #991b1b; z-index: 4; }
.insp-rep-box {
  margin-top: 4px;
  padding: 8px 10px;
  background: #f4f8fb;
  border: 1px solid #cbd5e1;
  border-left: 3px solid var(--rvs-accent, #1e6f5c);
  border-radius: 3px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.irb-pills { display: flex; gap: 6px; flex-wrap: wrap; }
.irb-pill { background: #fff; border: 1px solid #cbd5e1; border-radius: 3px; padding: 2px 7px; font-size: 11px; font-family: 'Consolas', 'Microsoft YaHei', monospace; color: #334155; }
.irb-pill.primary { background: #eaf5f0; border-color: #9bd0bc; color: #165645; }
.irb-quantiles { font-family: 'Consolas', monospace; font-size: 10.8px; color: #475569; line-height: 1.45; }
.irb-ruler { display: flex; flex-direction: column; gap: 3px; }
.irbr-legend { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 6px; font-size: 10.4px; font-family: 'Consolas', 'Microsoft YaHei', monospace; color: #475569; }
.irb-rounds-grid { display: flex; gap: 5px; flex-wrap: wrap; padding-top: 4px; border-top: 1px dashed #cbd5e1; }
.irbr-chip { background: #fff; border: 1px solid #cbd5e1; border-radius: 3px; padding: 2px 6px; font-family: 'Consolas', monospace; font-size: 10.6px; display: inline-flex; gap: 4px; align-items: center; }
.irbr-chip b { color: var(--rvs-accent, #1e6f5c); }
.irbr-chip small { color: #64748b; }

/* 简洁单行筛选与高级分面筛选器 */
.fp-quick-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.fp-search-inp { flex: 1; min-width: 220px; padding: 6px 10px; border: 1px solid #cbd5e1; border-radius: 2px; font-size: 12.5px; color: #0f172a; background: #ffffff; }
.fp-sel { padding: 5px 9px; border: 1px solid #cbd5e1; border-radius: 2px; font-size: 12px; color: #0f172a; background: #ffffff; }
.fp-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.ref-chk { display: inline-flex; align-items: center; gap: 5px; font-size: 11.5px; font-weight: 600; color: #334155; cursor: pointer; }

.facet-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
.facet-grid.five-cols { grid-template-columns: repeat(5, 1fr); }
@media (max-width: 1080px) { .facet-grid, .facet-grid.five-cols { grid-template-columns: repeat(2, 1fr); } }
.facet-grid label { display: flex; flex-direction: column; gap: 3px; font-size: 11px; font-weight: 700; color: #475569; }
.facet-grid select, .facet-grid input { padding: 5px 8px; border: 1px solid #cbd5e1; border-radius: 2px; font-size: 12px; color: #0f172a; background: #fbfdff; }

.wb-subtabs { display: flex; gap: 5px; flex-wrap: wrap; background: #f1f5f9; border: 1px solid #cbd5e1; padding: 5px 8px; border-radius: 3px; }
.wb-subtabs button { background: #ffffff; border: 1px solid #cbd5e1; color: #1e293b; padding: 5px 11px; border-radius: 2px; font-size: 12px; font-weight: 700; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; cursor: pointer; }
.wb-subtabs button.active { background: var(--rvs-accent); border-color: var(--rvs-accent); color: #ffffff; }

.btn-xs { background: #f8fafc; border: 1px solid #cbd5e1; color: #1e293b; padding: 3px 9px; border-radius: 2px; font-size: 11.5px; font-weight: 600; cursor: pointer; white-space: nowrap; }
.btn-xs:hover { background: #eef2f6; border-color: #64748b; }
.btn-xs.primary, .btn-xs.active { background: #1e3a5f; border-color: #1e3a5f; color: #ffffff; }
.btn-xs.danger { background: #fff5f5; border-color: #fca5a5; color: #991b1b; }

.grid-ctrl-bar { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; padding-bottom: 8px; border-bottom: 1px solid #e2e8f0; }
.col-toggles { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 11.5px; color: #334155; }
.ct-lbl { font-weight: 700; color: #0f172a; }
.col-toggles label { display: inline-flex; align-items: center; gap: 4px; cursor: pointer; }
.quick-sel-btns { display: flex; gap: 6px; }

.batch-curate-bar { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; background: #eff6ff; border: 1px solid #93c5fd; border-left: 4px solid #1e3a8a; padding: 7px 10px; border-radius: 2px; margin-bottom: 8px; font-size: 12px; }
.bcb-count { color: #1e3a8a; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.bcb-inline { display: inline-flex; gap: 4px; align-items: center; }
.bcb-inline input { padding: 3px 7px; border: 1px solid #94a3b8; border-radius: 2px; font-size: 11.5px; width: 155px; background: #fff; }

.ledger-table-wrap { overflow-x: auto; max-height: 490px; overflow-y: auto; border: 1px solid #c5cfdc; border-radius: 2px; }
.ledger-tbl { width: 100%; border-collapse: collapse; font-size: 11.8px; font-variant-numeric: tabular-nums; }
.ledger-tbl th, .ledger-tbl td { border-bottom: 1px solid #e2e8f0; border-right: 1px solid #e2e8f0; padding: 5px 7px; }
.ledger-tbl thead th { position: sticky; top: 0; background: #f1f5f9; color: #0f172a; font-weight: 700; text-align: left; white-space: nowrap; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; z-index: 1; }
.sortable { cursor: pointer; user-select: none; }
.sortable:hover { background: #e2e8f0; }
.num, .mono-num { text-align: right; font-family: 'Consolas', monospace; white-space: nowrap; }
.mono-sm { font-family: 'Consolas', monospace; font-size: 11px; color: #334155; }
.ledger-tbl tr.selected { background: #eff6ff; }
.ledger-tbl tr.starred { background: #fffdf5; }

.star-btn { background: none; border: none; cursor: pointer; font-size: 14px; color: #94a3b8; padding: 0 2px; }
.star-btn.on { color: #d97706; }
.src-chip { font-family: 'Consolas', 'Microsoft YaHei', sans-serif; font-size: 11px; font-weight: 700; padding: 2px 7px; border-radius: 2px; background: #e8ecf2; color: #374151; white-space: nowrap; }
.src-chip.SINGLE { background: #e6f2ef; color: #1f5c52; border: 1px solid #a7d0c8; }
.src-chip.BATCH { background: #ebf3f1; color: #2d5e56; border: 1px solid #a7d0c8; }
.src-chip.AUTOTUNE { background: #eaeff6; color: var(--rvs-accent); border: 1px solid #b8c9e0; }
.src-chip.IMPORT { background: #ececf4; color: #4e4c73; }
.src-chip.REF { background: #f5efe4; color: #7c5829; border: 1px solid #d9c5a0; }
.wb-plain-guide {
  background: #f1f5f9;
  border: 1px solid #d5dde8;
  border-left: 3px solid var(--rvs-accent);
  border-radius: 2px;
  padding: 8px 12px;
  margin-bottom: 9px;
  font-size: 12px;
  line-height: 1.6;
  color: #1f2937;
  display: flex;
  flex-wrap: wrap;
  gap: 6px 12px;
}
.wb-empty-box {
  padding: 26px 18px;
  text-align: center;
  background: #f8fafc;
  border: 1px dashed #cbd5e1;
  border-radius: 2px;
}
.wb-empty-box strong {
  font-size: 13.5px;
  color: #1f2937;
}
.wb-empty-box p {
  margin: 8px 0 12px;
  font-size: 12px;
  color: #526071;
}
.ch-chip { font-family: 'Consolas', monospace; font-size: 10px; font-weight: 700; background: #f1f5f9; border: 1px solid #cbd5e1; color: #334155; padding: 0 4px; border-radius: 2px; margin-right: 4px; }
.hwm-td, .hwm-txt { color: #991b1b; font-weight: 700; }
.ok-txt { color: #166534; font-weight: 700; }
.delta-td { color: #1e3a8a; }
.grp-tag { background: #1e3a5f; color: #ffffff; font-size: 10px; font-weight: 700; padding: 1px 5px; border-radius: 2px; margin-right: 4px; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.note-preview { font-size: 11px; color: #475569; margin-right: 4px; }
.btn-link-xs { background: none; border: 1px dashed #94a3b8; color: #1e3a8a; font-size: 10.5px; padding: 1px 5px; border-radius: 2px; cursor: pointer; }
.act-cell { display: flex; gap: 4px; white-space: nowrap; }

/* 透视表与区间条 */
.pivot-zone { display: flex; flex-direction: column; gap: 10px; }
.pv-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; margin-bottom: 9px; padding-bottom: 7px; border-bottom: 1px solid #e2e8f0; }
.pv-head h3 { font-size: 13.5px; color: #0f172a; font-weight: 700; }
.pv-controls { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 11.5px; font-weight: 700; color: #334155; }
.pv-controls select { padding: 4px 7px; border: 1px solid #cbd5e1; border-radius: 2px; font-size: 11.5px; background: #fff; }
.range-bar-td { min-width: 150px; }
.rb-track { position: relative; height: 10px; background: #f1f5f9; border: 1px solid #cbd5e1; border-radius: 1px; }
.rb-span { position: absolute; top: 2px; height: 4px; background: #93c5fd; }
.rb-geo { position: absolute; top: 1px; width: 6px; height: 6px; background: #1e3a8a; transform: translateX(-3px); border-radius: 50%; }
.rb-hwm { position: absolute; top: 1px; width: 6px; height: 6px; background: #b91c1c; transform: translateX(-3px) rotate(45deg); }

/* A/B 差分对比表 */
.empty-box { padding: 24px; text-align: center; font-size: 12.5px; color: #64748b; background: #f8fafc; border: 1px dashed #cbd5e1; }
.base-col-hd { background: #eff6ff !important; border-top: 2px solid #1e3a8a; }
.diff-hd-top { display: flex; align-items: center; gap: 5px; margin-bottom: 3px; }
.base-pill { background: #1e3a8a; color: #fff; font-size: 9.5px; padding: 1px 5px; border-radius: 2px; font-family: 'Consolas', monospace; }
.rm-cmp { margin-left: auto; background: none; border: none; cursor: pointer; color: #64748b; }
.diff-hd-title { font-size: 12px; color: #0f172a; }
.diff-hd-sub { font-size: 11px; color: #475569; font-weight: 500; }
.param-changed { background: #fef3c7; color: #92400e; font-weight: 700; }
.muted { color: #94a3b8; }
.cmp-bar-stack { display: flex; height: 12px; background: #f1f5f9; border: 1px solid #cbd5e1; overflow: hidden; }
.cbs.solo { background: #0f766e; }
.cbs.net { background: #d97706; }
.cbs.tail { background: #991b1b; }

/* 散点探索与导出 */
.explorer-grid { display: grid; grid-template-columns: 1fr 1.12fr; gap: 10px; align-items: start; }
@media (max-width: 1120px) { .explorer-grid { grid-template-columns: 1fr; } }
.xy-selectors { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; font-size: 11.5px; font-weight: 700; color: #334155; }
.xy-selectors select { margin-left: 4px; padding: 3px 6px; border: 1px solid #cbd5e1; border-radius: 2px; font-size: 11.5px; }
.sc-svg { width: 100%; height: auto; display: block; }
.sc-hint { font-size: 11px; color: #64748b; margin-top: 6px; }

.exp-options { display: flex; flex-direction: column; gap: 8px; margin-bottom: 8px; font-size: 11.5px; font-weight: 700; color: #334155; }
.exp-options select { margin-left: 4px; padding: 4px 8px; border: 1px solid #cbd5e1; border-radius: 2px; font-size: 12px; }
.fmt-tabs { display: flex; gap: 4px; flex-wrap: wrap; }
.fmt-tabs button { background: #f8fafc; border: 1px solid #cbd5e1; color: #1e293b; padding: 4px 9px; border-radius: 2px; font-size: 11.5px; font-weight: 700; cursor: pointer; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.fmt-tabs button.active { background: var(--rvs-accent); border-color: var(--rvs-accent); color: #ffffff; }
.exp-preview { background: #232830; color: #d5dce4; padding: 10px 12px; border-radius: 2px; font-family: 'Consolas', monospace; font-size: 11px; line-height: 1.5; max-height: 255px; overflow: auto; white-space: pre; }

.modal-mask { position: fixed; inset: 0; background: rgba(15, 23, 42, 0.48); display: flex; align-items: center; justify-content: center; z-index: 1000; }
.modal-box { background: #ffffff; border: 1px solid #94a3b8; border-top: 3px solid #1e3a5f; border-radius: 3px; width: 560px; max-width: 94vw; padding: 15px 17px; display: flex; flex-direction: column; gap: 10px; }
.mb-head { display: flex; justify-content: space-between; align-items: center; }
.mb-head h3 { font-size: 14px; color: #0f172a; }
.mb-head button { background: none; border: none; font-size: 16px; cursor: pointer; }
.insp-meta { background: #f8fafc; border: 1px solid #cbd5e1; padding: 8px 10px; border-radius: 2px; font-size: 11.8px; color: #334155; display: flex; flex-direction: column; gap: 4px; line-height: 1.45; }
.insp-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; font-weight: 700; color: #1e293b; }
.insp-field input, .insp-field textarea { padding: 6px 8px; border: 1px solid #cbd5e1; border-radius: 2px; font-size: 12px; font-family: inherit; }
.mb-foot { display: flex; justify-content: flex-end; gap: 8px; }

/* Rapita RVS 单行紧凑工具带 */
.rvs-wb-ribbon {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  background: #e2e8f0;
  border: 1px solid #bdc8d6;
  border-top: 2px solid var(--rvs-accent, #1f6f54);
  border-radius: 2px;
  padding: 4px 8px;
  margin-bottom: 6px;
}
.rwr-tabs {
  display: inline-flex;
  align-items: center;
  gap: 2px;
}
.rwr-tabs button {
  border: 1px solid transparent;
  background: transparent;
  color: #334155;
  font-size: 12px;
  font-weight: 700;
  padding: 4px 10px;
  border-radius: 2px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.rwr-tabs button:hover {
  background: rgba(255, 255, 255, 0.55);
}
.rwr-tabs button.active {
  background: #ffffff;
  border-color: #b6c3d2;
  color: var(--rvs-accent, #1f6f54);
  box-shadow: 0 1px 1px rgba(15, 23, 42, 0.06);
}
.rwr-cnt {
  font-family: 'Consolas', monospace;
  font-size: 10px;
  color: #64748b;
  font-weight: 600;
}
.rwr-badge {
  font-family: 'Consolas', monospace;
  font-size: 10px;
  background: var(--rvs-accent, #1f6f54);
  color: #ffffff;
  padding: 0 4px;
  border-radius: 2px;
}
.rwr-stats {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-family: 'Consolas', monospace;
  font-size: 11.2px;
  color: #334155;
  background: #f1f5f9;
  border: 1px solid #cbd5e1;
  padding: 2px 9px;
  border-radius: 2px;
}
.rwr-stats b { color: #0f172a; }
.rwr-stats .hwm b { color: #8c3f39; }
.rwr-sep {
  width: 1px;
  height: 11px;
  background: #cbd5e1;
  display: inline-block;
}
.rwr-controls {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
}
.rwr-sel {
  height: 25px;
  padding: 0 6px;
  font-size: 11.2px;
  font-weight: 600;
  color: #1e293b;
  background: #ffffff;
  border: 1px solid #b6c3d2;
  border-radius: 2px;
}
.rwr-sel.batch { max-width: 185px; }
.rwr-search {
  height: 25px;
  width: 120px;
  padding: 0 7px;
  font-size: 11.2px;
  background: #ffffff;
  border: 1px solid #b6c3d2;
  border-radius: 2px;
}
.rwr-btn {
  height: 25px;
  padding: 0 8px;
  font-size: 11.2px;
  font-weight: 700;
  color: #1e293b;
  background: #f8fafc;
  border: 1px solid #adbac9;
  border-radius: 2px;
  cursor: pointer;
}
.rwr-btn:hover { background: #ffffff; }
.rwr-btn.active {
  background: #e6f0ec;
  border-color: var(--rvs-accent, #1f6f54);
  color: var(--rvs-accent, #1f6f54);
}
.rwr-btn.primary {
  background: var(--rvs-accent, #1f6f54);
  border-color: var(--rvs-accent, #1f6f54);
  color: #ffffff;
}
.rwr-btn.danger {
  color: #991b1b;
  border-color: #fca5a5;
  background: #fef2f2;
}
.rwr-btn.icon { padding: 0 7px; font-family: 'Consolas', monospace; }
.rwr-menu-wrap { position: relative; }
.rwr-dropdown {
  position: absolute;
  right: 0;
  top: 28px;
  z-index: 80;
  min-width: 165px;
  background: #ffffff;
  border: 1px solid #94a3b8;
  box-shadow: 0 6px 18px rgba(15, 23, 42, 0.16);
  border-radius: 2px;
  padding: 4px 0;
  display: flex;
  flex-direction: column;
}
.rwr-dropdown button {
  border: none;
  background: transparent;
  text-align: left;
  padding: 5px 11px;
  font-size: 11.5px;
  color: #1e293b;
  cursor: pointer;
}
.rwr-dropdown button:hover:not(:disabled) {
  background: #edf4f1;
  color: var(--rvs-accent, #1f6f54);
}
.rwr-dropdown hr {
  border: none;
  border-top: 1px solid #e2e8f0;
  margin: 3px 0;
}
.rvs-filter-strip {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  padding: 5px 8px;
  margin-bottom: 6px;
  background: #f1f5f9;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
}
</style>
