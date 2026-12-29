<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type {
  CoreInterfererSpec,
  DataLedgerBoardCatalogItem,
  DataLedgerRow,
} from '../api/client'

const props = defineProps<{
  rows: DataLedgerRow[]
  boardsCatalog?: DataLedgerBoardCatalogItem[]
}>()

const emit = defineEmits<{
  (e: 'inspect-row', row: DataLedgerRow): void
  (e: 'apply-config', payload: { interferers: CoreInterfererSpec[]; label: string }): void
  (e: 'filter-category', payload: { channelFamily?: string; programName?: string; activeCores?: string }): void
  (e: 'open-avionics'): void
}>()

type AttrLayerKey = 'waterfall_channel' | 'core_scaling' | 'vuln_matrix'

const activeLayer = ref<AttrLayerKey>('waterfall_channel')
const pinnedLayers = ref<AttrLayerKey[]>([])
const focusProgram = ref<string>('ALL')
const focusCores = ref<'ALL' | '1' | '2' | '3+'>('ALL')
const rankSortBy = ref<'hwm' | 'geo'>('hwm')
const selectedMultiRowUid = ref<string>('')
const drillFilter = ref<{ label: string; channelFamily?: string; programName?: string; activeCores?: string } | null>(null)

function isPinned(k: AttrLayerKey): boolean {
  return pinnedLayers.value.includes(k)
}

function togglePin(k: AttrLayerKey) {
  const idx = pinnedLayers.value.indexOf(k)
  if (idx >= 0) pinnedLayers.value.splice(idx, 1)
  else pinnedLayers.value.push(k)
}

const CHANNEL_FAMILIES: Array<{
  key: string
  label: string
  short: string
  color: string
  hwUnit: string
  mitigation: string
}> = [
  {
    key: 'LLC_CACHE',
    label: '缓存写入测试 (WS≤LLC 缓存内工作集)',
    short: '缓存写入测试(≤LLC)',
    color: '#1e6f5c',
    hwUnit: '施压配置名 · 总工作集位于板载 LLC 容量内（非硬件通道占用率实测）',
    mitigation: '若经 perf cache-misses 证实为末级缓存替换导致，可考虑缓存路分区 / 页着色 (Cache Coloring) 隔离关键任务热数据。',
  },
  {
    key: 'CACHE_SPILL',
    label: '缓存溢出写入测试 (WS>LLC 超缓存工作集)',
    short: '缓存溢出测试(>LLC)',
    color: '#0f766e',
    hwUnit: '施压配置名 · 总工作集超出板载 LLC 容量（同时触发缓存替换与主存读写）',
    mitigation: '当前 cache 测试总工作集已超过板载 LLC 容量；若需单独观察缓存内争用，请将活跃核总工作集收窄至 ≤ 1×LLC 并勾选 perf 核实。',
  },
  {
    key: 'MEM_BW',
    label: '主存连续流测试 (Memory-Stream 测试名)',
    short: '主存连续流测试',
    color: '#2b547e',
    hwUnit: '施压配置名 · 大工作集连续流读写负载（非主存控制器带宽占用率实测）',
    mitigation: '建议勾选 perf 采集 cache-misses 与 bus-cycles 核实访存流量，必要时采用 MemGuard / QoS 节流非关键核突发写流。',
  },
  {
    key: 'DRAM_ROW',
    label: '跨行步长访存测试 (Row-Stride 测试名)',
    short: '跨行步长测试',
    color: '#9e3b33',
    hwUnit: '施压配置名 · 大步长跨行访存负载（非 DRAM 行缓冲硬件占用率实测）',
    mitigation: '建议在同程序、同核数下与 64B 连续流测试对照，若大步长显著更慢可评估 DRAM Bank 页着色隔离。',
  },
  {
    key: 'MMU_TLB',
    label: '跨页步长访存测试 (Page-Stride 测试名)',
    short: '跨页步长测试',
    color: '#7a4b8c',
    hwUnit: '施压配置名 · 4KiB 跨页步长负载（需 perf dTLB-load-misses 核实页表缺失）',
    mitigation: '建议勾选 perf 核实 dTLB-load-misses 增量；若受测程序页表敏感，可评估 2MB 静态大页 (HugePages) + mlockall。',
  },
  {
    key: 'BUS_COH',
    label: '原子锁争用测试 (Atomic-Lock 测试名)',
    short: '原子锁争用测试',
    color: '#b06a27',
    hwUnit: '施压配置名 · 跨核共享行原子读改写负载（非一致性总线占用率实测）',
    mitigation: '建议按 64B 缓存行对齐核间状态变量消除伪共享，用无锁单写者环形队列替代跨核高频原子锁。',
  },
  {
    key: 'HETERO_MULTI',
    label: '多类型混合施压测试 (Hetero-Mix 测试名)',
    short: '多类型混合测试',
    color: '#374151',
    hwUnit: '施压配置名 · 多核同时运行不同类型施压程序（组合耗时观测）',
    mitigation: '建议与同核数单类型施压测试在相同受测程序下对照，观察组合负载是否高于单类型测试上界。',
  },
]

function resolveRowFamily(r: DataLedgerRow): string {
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

function familyMetaOf(fam: string) {
  return CHANNEL_FAMILIES.find((f) => f.key === fam) || CHANNEL_FAMILIES[0]
}

const programOptions = computed(() => {
  const s = new Set<string>()
  for (const r of props.rows) s.add(r.program_name)
  return Array.from(s).sort()
})

watch(programOptions, (opts) => {
  if (focusProgram.value !== 'ALL' && !opts.includes(focusProgram.value)) {
    focusProgram.value = 'ALL'
  }
})

function matchesCoreFilter(activeCores: number, filterVal: 'ALL' | '1' | '2' | '3+'): boolean {
  if (filterVal === 'ALL') return true
  if (filterVal === '1') return activeCores === 1
  if (filterVal === '2') return activeCores === 2
  return activeCores >= 3
}

const isControlledComparison = computed(
  () => focusProgram.value !== 'ALL' && focusCores.value !== 'ALL',
)

// 一键对齐到覆盖测试类型最丰富的「同程序 + 同干扰核数」切片
function alignControlledSlice() {
  const valid = props.rows.filter((r) => !r.archived && r.active_cores >= 1)
  if (!valid.length) return
  const buckets = new Map<string, { prog: string; cores: '1' | '2' | '3+'; fams: Set<string>; cnt: number }>()
  for (const r of valid) {
    const ck: '1' | '2' | '3+' = r.active_cores === 1 ? '1' : r.active_cores === 2 ? '2' : '3+'
    const key = `${r.program_name}||${ck}`
    if (!buckets.has(key)) {
      buckets.set(key, { prog: r.program_name, cores: ck, fams: new Set(), cnt: 0 })
    }
    const b = buckets.get(key)!
    b.fams.add(resolveRowFamily(r))
    b.cnt++
  }
  const best = Array.from(buckets.values()).sort(
    (a, b) => b.fams.size - a.fams.size || b.cnt - a.cnt,
  )[0]
  if (best) {
    focusProgram.value = best.prog
    focusCores.value = best.cores
  }
}

const scopedRows = computed(() => {
  const base = props.rows.filter((r) => !r.archived && r.active_cores >= 1)
  return base.filter(
    (r) =>
      (focusProgram.value === 'ALL' || r.program_name === focusProgram.value) &&
      matchesCoreFilter(r.active_cores, focusCores.value),
  )
})

// ==================== 1. 各类施压测试致慢对比（严格按测试名分组，零虚构硬件占用权重） ====================
const channelAttributionStats = computed(() => {
  const byFam = new Map<string, DataLedgerRow[]>()
  for (const r of scopedRows.value) {
    const fam = resolveRowFamily(r)
    if (fam === 'IDLE_BASE') continue
    if (!byFam.has(fam)) byFam.set(fam, [])
    byFam.get(fam)!.push(r)
  }

  const items = CHANNEL_FAMILIES.map((fm) => {
    const list = byFam.get(fm.key) || []
    if (!list.length) {
      return {
        ...fm,
        count: 0,
        pmuCount: 0,
        geoIf: 1.0,
        maxHwmIf: 1.0,
        meanNetMs: 0,
        worstNetMs: 0,
        meanNetPct: 0,
        maxNetPct: 0,
        coresSetLabel: '',
        worstRow: null as DataLedgerRow | null,
      }
    }
    const n = list.length
    const pmuCount = list.filter((x) => x.has_pmu).length
    const coresSet = Array.from(new Set(list.map((x) => `${x.active_cores}C`))).sort()
    const geoIf = Math.exp(list.reduce((acc, x) => acc + Math.log(Math.max(0.2, x.if_trim)), 0) / n)
    let maxHwmIf = -1
    let worstRow = list[0]
    let sumNetMs = 0
    let sumNetPct = 0
    let maxNetPct = 0
    for (const x of list) {
      sumNetMs += x.net_delay_ms
      sumNetPct += x.net_pct
      if (x.net_pct > maxNetPct) maxNetPct = x.net_pct
      if (x.hwm_if > maxHwmIf) {
        maxHwmIf = x.hwm_if
        worstRow = x
      }
    }
    return {
      ...fm,
      count: n,
      pmuCount,
      geoIf: Number(geoIf.toFixed(3)),
      maxHwmIf: Number(maxHwmIf.toFixed(3)),
      meanNetMs: Number((sumNetMs / n).toFixed(3)),
      // 严格绑定产生该峰值 HWM× 的同一条记录的净增耗时，杜绝跨记录混拼
      worstNetMs: Number((worstRow?.net_delay_ms ?? 0).toFixed(3)),
      meanNetPct: Number((sumNetPct / n).toFixed(1)),
      maxNetPct: Number(maxNetPct.toFixed(1)),
      coresSetLabel: coresSet.join('/'),
      worstRow,
    }
  }).filter((x) => x.count > 0)

  items.sort((a, b) =>
    rankSortBy.value === 'geo' ? b.geoIf - a.geoIf : b.maxHwmIf - a.maxHwmIf,
  )
  return items
})

const primaryChannel = computed(() => {
  const phys = channelAttributionStats.value.filter((x) => x.key !== 'HETERO_MULTI')
  return phys[0] || channelAttributionStats.value[0] || null
})

const secondaryChannel = computed(() => {
  const phys = channelAttributionStats.value.filter((x) => x.key !== 'HETERO_MULTI')
  return phys[1] || null
})

// ==================== 2. 最坏耗时 WCET 四段瀑布分解图 ====================
const waterfallModel = computed(() => {
  const list = scopedRows.value
  if (!list.length) return null
  // 取当前范围内最坏减速比代表记录（或聚焦程序的极值记录）进行物理四段瀑布分解
  let worst = list[0]
  for (const r of list) {
    if (r.hwm_if > worst.hwm_if) worst = r
  }
  const solo = Math.max(0.01, worst.solo_ms)
  const syncOvh = Math.max(0, worst.overhead_ms || 0)
  const steadyNet = Math.max(0, worst.net_delay_ms)
  const tailJitter = Math.max(0, worst.hwm_ms - (solo + syncOvh + steadyNet))
  const totalHwm = Math.max(worst.hwm_ms, solo + syncOvh + steadyNet + tailJitter)

  const stages = [
    {
      key: 'solo',
      label: '① 单核基线 T_solo',
      sub: '纯指令执行 + 私有 L1 访存',
      startMs: 0,
      durMs: solo,
      endMs: solo,
      pct: Number(((solo / totalHwm) * 100).toFixed(1)),
      color: '#1e6f5c',
    },
    {
      key: 'sync',
      label: '② 同步本底 O_sync',
      sub: '核间屏障与计时器开销',
      startMs: solo,
      durMs: syncOvh,
      endMs: solo + syncOvh,
      pct: Number(((syncOvh / totalHwm) * 100).toFixed(1)),
      color: '#64748b',
    },
    {
      key: 'steady',
      label: '③ 稳态多核争用 +ΔT',
      sub: familyMetaOf(resolveRowFamily(worst)).short,
      startMs: solo + syncOvh,
      durMs: steadyNet,
      endMs: solo + syncOvh + steadyNet,
      pct: Number(((steadyNet / totalHwm) * 100).toFixed(1)),
      color: '#c26a2d',
    },
    {
      key: 'tail',
      label: '④ 最坏长尾抖动 ΔT_tail',
      sub: 'HWM − Mean 极端队列碰撞',
      startMs: solo + syncOvh + steadyNet,
      durMs: tailJitter,
      endMs: totalHwm,
      pct: Number(((tailJitter / totalHwm) * 100).toFixed(1)),
      color: '#991b1b',
    },
  ]

  const W = 550
  const H = 216
  const padL = 132
  const padR = 128
  const padT = 18
  const innerW = W - padL - padR
  const scaleMax = totalHwm * 1.08
  const xOf = (ms: number) => padL + (ms / scaleMax) * innerW

  return {
    worst,
    totalHwm: Number(totalHwm.toFixed(3)),
    soloPct: stages[0].pct,
    contentionTotalPct: Number((((steadyNet + tailJitter) / totalHwm) * 100).toFixed(1)),
    W,
    H,
    padL,
    bars: stages.map((s, idx) => ({
      ...s,
      y: padT + idx * 42,
      x: xOf(s.startMs),
      w: Math.max(2.5, xOf(s.endMs) - xOf(s.startMs)),
      nextX: xOf(s.endMs),
    })),
    totalBarY: padT + 4 * 42,
    totalBarW: Math.max(4, xOf(totalHwm) - padL),
  }
})

// ==================== 3. 核数扩展标度 (1C -> 2C -> 3C) 与耦合协同分析 ====================
const coreScalingModel = computed(() => {
  const baseForScaling = props.rows.filter(
    (r) =>
      !r.archived &&
      r.active_cores >= 1 &&
      (focusProgram.value === 'ALL' || r.program_name === focusProgram.value),
  )
  const buckets: Record<number, DataLedgerRow[]> = { 1: [], 2: [], 3: [] }
  for (const r of baseForScaling) {
    const c = r.active_cores >= 3 ? 3 : r.active_cores
    if (c >= 1 && c <= 3) buckets[c].push(r)
  }

  const points = [1, 2, 3].map((c) => {
    const list = buckets[c]
    if (!list.length) {
      return { cores: c, count: 0, meanNetPct: null as number | null, maxHwmIf: null as number | null, geoIf: null as number | null }
    }
    const meanNetPct = list.reduce((a, b) => a + b.net_pct, 0) / list.length
    const maxHwmIf = Math.max(...list.map((x) => x.hwm_if))
    const geoIf = Math.exp(list.reduce((a, b) => a + Math.log(Math.max(0.2, b.if_trim)), 0) / list.length)
    return {
      cores: c,
      count: list.length,
      meanNetPct: Number(meanNetPct.toFixed(1)),
      maxHwmIf: Number(maxHwmIf.toFixed(3)),
      geoIf: Number(geoIf.toFixed(3)),
    }
  })

  // 计算跨通道耦合系数 η_synergy：对比 3C 异构峰值 ΔT% 与单通道 3C 均值预期
  const hetero3 = scopedRows.value.filter((r) => resolveRowFamily(r) === 'HETERO_MULTI' && r.active_cores >= 2)
  const homo3 = scopedRows.value.filter((r) => resolveRowFamily(r) !== 'HETERO_MULTI' && r.active_cores >= 2)
  let etaSynergy: number | null = null
  let regimeLabel = '单工作点观测（补充 1C/2C/3C 梯度可解耦饱和斜率）'
  let regimeTone: 'super' | 'linear' | 'sub' | 'info' = 'info'

  const p1 = points[0].meanNetPct
  const p3 = points[2].meanNetPct
  if (hetero3.length > 0 && homo3.length > 0) {
    const hetMax = Math.max(...hetero3.map((x) => x.net_pct))
    const homoMean = homo3.reduce((a, b) => a + b.net_pct, 0) / homo3.length
    if (homoMean > 1) {
      etaSynergy = Number((hetMax / homoMean).toFixed(2))
    }
  }

  if (etaSynergy !== null && etaSynergy >= 1.12) {
    regimeLabel = `跨通道超线性耦合放大 (η = ${etaSynergy}× > 1.10)`
    regimeTone = 'super'
  } else if (p1 !== null && p3 !== null && p1 > 1) {
    const gain3to1 = p3 / p1
    if (gain3to1 < 1.85) {
      regimeLabel = `早饱和带宽/队列受限型 (3核/1核增益 = ${gain3to1.toFixed(2)}× < 2.0×)`
      regimeTone = 'sub'
    } else if (gain3to1 <= 3.15) {
      regimeLabel = `近似线性累加扩展 (3核/1核增益 = ${gain3to1.toFixed(2)}×)`
      regimeTone = 'linear'
    } else {
      regimeLabel = `多核争用超线性陡增 (3核/1核增益 = ${gain3to1.toFixed(2)}× > 3.1×)`
      regimeTone = 'super'
    }
  }

  return {
    points,
    etaSynergy,
    regimeLabel,
    regimeTone,
  }
})

// 单条多核记录的逐核归因检视器
const multiCoreCandidates = computed(() => {
  const list = [...scopedRows.value].sort((a, b) => b.hwm_if - a.hwm_if)
  return list.slice(0, 40)
})

watch(
  multiCoreCandidates,
  (list) => {
    if (!list.length) {
      selectedMultiRowUid.value = ''
      return
    }
    if (!list.some((x) => x.uid === selectedMultiRowUid.value)) {
      selectedMultiRowUid.value = list[0].uid
    }
  },
  { immediate: true },
)

const inspectedMultiRow = computed(
  () => multiCoreCandidates.value.find((x) => x.uid === selectedMultiRowUid.value) || multiCoreCandidates.value[0] || null,
)

const inspectedCoreShares = computed(() => {
  const r = inspectedMultiRow.value
  if (!r) return []
  if (r.per_core_shares && r.per_core_shares.length > 0) {
    return r.per_core_shares
  }
  const active = (r.interferers || []).filter((c) => c.enabled)
  if (!active.length) return []
  const eqPct = Number((100 / active.length).toFixed(1))
  const eqMs = Number((r.net_delay_ms / active.length).toFixed(3))
  const llc = r.board_llc_kb || 1024
  return active.map((c) => {
    const fam = resolveRowFamily({
      ...r,
      dominant_channel: c.primitive,
      total_ws_kb: c.working_set_kb,
      channel_family: undefined,
    })
    const fm = familyMetaOf(fam)
    return {
      core_id: c.core_id,
      primitive: c.primitive,
      channel_family: fam,
      channel_cn: fm.short,
      hw_unit: fm.hwUnit,
      working_set_kb: c.working_set_kb,
      ws_vs_llc_ratio: Number((c.working_set_kb / llc).toFixed(2)),
      stride_bytes: c.stride_bytes,
      access_mode: c.access_mode,
      duty_pct: c.duty_pct || 100,
      mechanism_note: `施压参数: ${c.primitive} · WS=${c.working_set_kb}KiB · 步长=${c.stride_bytes}B`,
      measured_1c_net_ms: null,
      is_estimated: active.length > 1,
      estimation_basis: active.length > 1 ? '等权参数估算（非硬件测量）' : '单干扰核实测 (1C)',
      share_pct: eqPct,
      est_delay_ms: eqMs,
    }
  })
})

// ==================== 4. 受测程序 × 干扰通道 脆弱性热力矩阵 ====================
const vulnerabilityMatrix = computed(() => {
  const activeFams = CHANNEL_FAMILIES.filter((fm) =>
    props.rows.some((r) => !r.archived && resolveRowFamily(r) === fm.key),
  )
  const progs = programOptions.value
  let globalMaxIf = 1.5
  const rowsOut = progs.map((pname) => {
    const pRows = props.rows.filter((r) => !r.archived && r.program_name === pname && r.active_cores >= 1)
    let bestFam = ''
    let bestIf = 1.0
    const cells = activeFams.map((fm) => {
      const matched = pRows.filter((r) => resolveRowFamily(r) === fm.key)
      if (!matched.length) return null
      const maxIf = Math.max(...matched.map((x) => x.hwm_if))
      const meanNetPct = matched.reduce((a, b) => a + b.net_pct, 0) / matched.length
      if (maxIf > globalMaxIf) globalMaxIf = maxIf
      if (fm.key !== 'HETERO_MULTI' && maxIf > bestIf) {
        bestIf = maxIf
        bestFam = fm.key
      }
      return {
        famKey: fm.key,
        count: matched.length,
        maxIf: Number(maxIf.toFixed(2)),
        meanNetPct: Number(meanNetPct.toFixed(1)),
      }
    })
    if (!bestFam) {
      for (const c of cells) {
        if (c && c.maxIf > bestIf) {
          bestIf = c.maxIf
          bestFam = c.famKey
        }
      }
    }
    return {
      programName: pname,
      primaryFam: bestFam,
      primaryFamLabel: bestFam ? familyMetaOf(bestFam).short : '—',
      peakIf: Number(bestIf.toFixed(2)),
      cells,
    }
  })

  return {
    columns: activeFams,
    rows: rowsOut,
    globalMaxIf,
  }
})

function heatCellStyle(maxIf: number | undefined, globalMax: number) {
  if (!maxIf) return {}
  const ratio = Math.min(1, Math.max(0, (maxIf - 1.0) / Math.max(0.4, globalMax - 1.0)))
  const alpha = (0.08 + ratio * 0.36).toFixed(2)
  return {
    background: ratio >= 0.65 ? `rgba(158, 59, 51, ${alpha})` : `rgba(30, 111, 92, ${alpha})`,
    color: ratio >= 0.72 ? '#7f1d1d' : '#0f172a',
    fontWeight: ratio >= 0.5 ? '700' : '600',
  }
}

// ==================== 5. 点击图表元素联动下钻数据明细与一键提取 ====================
const drilledRows = computed(() => {
  if (!drillFilter.value) return []
  return props.rows
    .filter((r) => {
      if (r.archived) return false
      if (drillFilter.value?.channelFamily && resolveRowFamily(r) !== drillFilter.value.channelFamily) return false
      if (drillFilter.value?.programName && r.program_name !== drillFilter.value.programName) return false
      if (
        drillFilter.value?.activeCores &&
        !matchesCoreFilter(r.active_cores, drillFilter.value.activeCores as '1' | '2' | '3+')
      ) {
        return false
      }
      return true
    })
    .sort((a, b) => b.hwm_if - a.hwm_if)
})

function triggerDrillByChannel(famKey: string, famLabel: string) {
  const pPart = focusProgram.value !== 'ALL' ? `${focusProgram.value} × ` : ''
  const cPart = focusCores.value !== 'ALL' ? ` [${focusCores.value}C]` : ''
  drillFilter.value = {
    label: `${pPart}${famLabel}${cPart}`,
    channelFamily: famKey,
    programName: focusProgram.value !== 'ALL' ? focusProgram.value : undefined,
    activeCores: focusCores.value !== 'ALL' ? focusCores.value : undefined,
  }
}

function triggerDrillMatrixCell(programName: string, famKey: string, famLabel: string) {
  drillFilter.value = {
    label: `${programName} × ${famLabel}`,
    channelFamily: famKey,
    programName,
  }
}

function downloadDrilledCsv() {
  const list = drilledRows.value
  if (!list.length) return
  const esc = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""')}"`
  const header =
    'uid,board_name,source_kind,program_name,config_label,channel_family,active_cores,total_ws_kb,solo_ms,overhead_ms,mean_ms,p95_ms,hwm_ms,net_delay_ms,net_pct,if_trim,hwm_if,core_summary\n'
  const body = list
    .map((r) =>
      [
        esc(r.uid),
        esc(r.board_name),
        r.source_kind,
        esc(r.program_name),
        esc(r.config_label),
        resolveRowFamily(r),
        r.active_cores,
        r.total_ws_kb,
        r.solo_ms,
        r.overhead_ms,
        r.mean_ms,
        r.p95_ms,
        r.hwm_ms,
        r.net_delay_ms,
        r.net_pct,
        r.if_trim,
        r.hwm_if,
        esc(r.core_summary),
      ].join(','),
    )
    .join('\n')
  const blob = new Blob(['\uFEFF' + header + body], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `multicore_attribution_subset_${Date.now()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <div class="mca-root">
    <!-- Rapita RVS 单行紧凑对比控制条（取消外层框套框） -->
    <div class="mca-rvs-bar">
        <div class="mrb-tabs">
          <div
            v-for="tab in [
              { key: 'waterfall_channel' as AttrLayerKey, label: '瀑布与测试对比' },
              { key: 'core_scaling' as AttrLayerKey, label: '核数与配置拆解' },
              { key: 'vuln_matrix' as AttrLayerKey, label: '程序×测试矩阵' },
            ]"
            :key="tab.key"
            class="mlb-chip"
            :class="{ active: activeLayer === tab.key, pinned: isPinned(tab.key) }"
          >
            <button
              type="button"
              class="mlb-btn"
              :class="{ active: activeLayer === tab.key }"
              @click="activeLayer = tab.key"
            >
              {{ tab.label }}
            </button>
            <button
              type="button"
              class="mlb-pin"
              :class="{ on: isPinned(tab.key) }"
              :title="isPinned(tab.key) ? '取消固定' : '固定到同屏对照'"
              @click.stop="togglePin(tab.key)"
            >
              {{ isPinned(tab.key) ? '已钉' : '⊕' }}
            </button>
          </div>
          <button v-if="pinnedLayers.length" type="button" class="mlb-clear" @click="pinnedLayers = []">
            ✕ 固定({{ pinnedLayers.length }})
          </button>
        </div>

        <label class="mrb-prog" title="控制变量 1：固定被测程序以进行公平横向对比">
          <span>程序</span>
          <select v-model="focusProgram">
            <option value="ALL">全部 ({{ programOptions.length }})</option>
            <option v-for="pn in programOptions" :key="pn" :value="pn">{{ pn }}</option>
          </select>
        </label>

        <label class="mrb-prog" title="控制变量 2：对齐激活干扰核数 (避免 3C 与 1C 混排)">
          <span>核数</span>
          <select v-model="focusCores">
            <option value="ALL">全部核数</option>
            <option value="1">仅 1C 对照</option>
            <option value="2">仅 2C 对照</option>
            <option value="3+">仅 3C+ 对照</option>
          </select>
        </label>

        <button
          v-if="!isControlledComparison"
          type="button"
          class="mca-xs-btn warn-chip"
          title="当前混合了不同受测程序或不同干扰核数；点击自动对齐到覆盖最全的『同程序 + 同核数』对照组"
          @click="alignControlledSlice"
        >
          ⚠ 含混排 · 一键对齐变量
        </button>
        <span v-else class="mrb-pill ok-chip" title="已固定同一受测程序与相同干扰核数，可横向对比各施压测试">
          ✓ 已对齐控制变量
        </span>

        <div v-if="scopedRows.length > 0" class="mrb-telemetry">
          <span v-if="primaryChannel" class="mrb-pill">
            最慢测试 <b class="danger">{{ primaryChannel.short }} {{ primaryChannel.maxHwmIf }}×</b>
          </span>
          <span v-if="waterfallModel" class="mrb-pill">
            构成 <b>Solo {{ waterfallModel.soloPct }}% / 并发增量 {{ waterfallModel.contentionTotalPct }}%</b>
          </span>
          <span
            v-if="primaryChannel"
            class="mrb-pill rx-tip"
            :title="`排查与隔离参考：${primaryChannel.mitigation}${secondaryChannel ? `\n次高测试类型：${secondaryChannel.short}` : ''}`"
          >
            排查参考 ⓘ
          </span>
        </div>

        <button type="button" class="mca-btn-outline" style="margin-left: auto" @click="emit('open-avionics')">
          适航报告 →
        </button>
      </div>

      <div v-if="scopedRows.length === 0" class="mca-empty">
        暂无多核实测记录
      </div>

      <template v-else>
        <!-- ==================== 视角 1：最坏耗时四段瀑布分解 + 各类施压测试致慢对比 ==================== -->
        <div
          v-if="activeLayer === 'waterfall_channel' || isPinned('waterfall_channel')"
          class="mca-split-two"
        >
          <!-- 左：WCET 四段耗时瀑布分解 SVG -->
          <div class="mca-panel" v-if="waterfallModel">
            <div class="mp-head">
              <strong>WCET 四段瀑布分解</strong>
              <span class="mp-sub mono">{{ waterfallModel.worst.program_name }} · {{ waterfallModel.worst.board_name }}</span>
            </div>
            <svg :viewBox="`0 0 ${waterfallModel.W} ${waterfallModel.H}`" class="mca-svg">
              <g v-for="(b, bi) in waterfallModel.bars" :key="b.key">
                <text x="6" :y="b.y + 13" font-size="11" font-weight="700" fill="#0f172a">{{ b.label }}</text>
                <text x="6" :y="b.y + 26" font-size="9.5" fill="#64748b">{{ b.sub }}</text>
                <rect
                  :x="b.x"
                  :y="b.y + 4"
                  :width="b.w"
                  height="22"
                  rx="2.5"
                  :fill="b.color"
                />
                <line
                  v-if="bi < waterfallModel.bars.length - 1"
                  :x1="b.nextX"
                  :y1="b.y + 26"
                  :x2="b.nextX"
                  :y2="b.y + 46"
                  stroke="#94a3b8"
                  stroke-width="1.2"
                  stroke-dasharray="3 2"
                />
                <text
                  :x="b.x + b.w + 6"
                  :y="b.y + 19"
                  font-size="10.5"
                  font-weight="700"
                  :fill="b.color"
                  font-family="Consolas, monospace"
                >
                  +{{ b.durMs.toFixed(2) }}ms ({{ b.pct }}%)
                </text>
              </g>
              <!-- 底部总计条 -->
              <line x1="6" :y1="waterfallModel.totalBarY - 5" :x2="waterfallModel.W - 8" :y2="waterfallModel.totalBarY - 5" stroke="#cbd5e1" />
              <text x="6" :y="waterfallModel.totalBarY + 15" font-size="11.2" font-weight="700" fill="#7f1d1d">
                ∑ 实测高水位 HWM
              </text>
              <rect
                :x="waterfallModel.padL"
                :y="waterfallModel.totalBarY + 2"
                :width="waterfallModel.totalBarW"
                height="18"
                rx="2.5"
                fill="#1e293b"
              />
              <text
                :x="waterfallModel.padL + waterfallModel.totalBarW + 6"
                :y="waterfallModel.totalBarY + 15"
                font-size="11"
                font-weight="700"
                fill="#0f172a"
                font-family="Consolas, monospace"
              >
                {{ waterfallModel.totalHwm }}ms ({{ waterfallModel.worst.hwm_if.toFixed(2) }}×)
              </text>
            </svg>
          </div>

          <!-- 右：各类施压测试致慢对比（测试负载名称分组，特殊状态才贴标签） -->
          <div class="mca-panel">
            <div class="mp-head">
              <strong title="此处名称仅代表施压测试负载类型，非物理硬件通道实际占用率">各类施压测试致慢对比</strong>
              <div class="mp-head-right">
                <select v-model="rankSortBy" class="mp-sel-xs" title="排序口径">
                  <option value="hwm">按峰值 HWM×</option>
                  <option value="geo">按几何均值×</option>
                </select>
              </div>
            </div>
            <div class="ch-rank-list">
              <div
                v-for="ch in channelAttributionStats"
                :key="ch.key"
                class="chr-row"
                :class="{ active: drillFilter?.channelFamily === ch.key }"
                @click="triggerDrillByChannel(ch.key, ch.short)"
              >
                <div class="chr-top">
                  <div class="chr-title">
                    <i class="chr-dot" :style="{ background: ch.color }" />
                    <strong>{{ ch.label }}</strong>
                    <span class="chr-cnt">{{ ch.count }}组 · {{ ch.coresSetLabel }}</span>
                    <span v-if="ch.pmuCount > 0" class="chr-share pmu">perf ×{{ ch.pmuCount }}</span>
                  </div>
                  <div class="chr-metrics mono">
                    <span>均值 {{ ch.geoIf.toFixed(2) }}×</span>
                    <strong class="danger">峰值 {{ ch.maxHwmIf.toFixed(2) }}× (+{{ ch.worstNetMs.toFixed(2) }}ms)</strong>
                  </div>
                </div>
                <div class="chr-bar-track">
                  <div
                    class="chr-bar-mean"
                    :style="{
                      width: `${Math.min(100, (ch.geoIf / Math.max(1.5, channelAttributionStats[0]?.maxHwmIf || 2)) * 100)}%`,
                      background: ch.color,
                      opacity: 0.45,
                    }"
                  />
                  <div
                    class="chr-bar-max"
                    :style="{
                      width: `${Math.min(100, (ch.maxHwmIf / Math.max(1.5, channelAttributionStats[0]?.maxHwmIf || 2)) * 100)}%`,
                      borderColor: ch.color,
                    }"
                  />
                </div>
                <div v-if="ch.worstRow" class="chr-hw">
                  <span>
                    {{ ch.worstRow.program_name }} · {{ ch.worstRow.active_cores }}C · {{ ch.worstRow.total_ws_kb }}KiB ({{ (ch.worstRow.total_ws_kb / Math.max(128, ch.worstRow.board_llc_kb || 1024)).toFixed(1) }}×LLC)
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- ==================== 视角 2：1C->3C 核数扩展标度 + 单条记录逐核贡献拆解 ==================== -->
        <div
          v-if="activeLayer === 'core_scaling' || isPinned('core_scaling')"
          class="mca-split-two"
        >
          <!-- 左：1C -> 2C -> 3C 核数梯度与边际争用增量 -->
          <div class="mca-panel">
            <div class="mp-head">
              <strong>核数扩展标度 (1C → 2C → 3C+)</strong>
              <span class="mp-sub">{{ coreScalingModel.regimeLabel }}</span>
            </div>
            <div class="cs-cards">
              <div v-for="pt in coreScalingModel.points" :key="pt.cores" class="csc-item">
                <div class="csc-hd">
                  <strong>{{ pt.cores === 3 ? '3+ 并发干扰核' : `${pt.cores} 个并发干扰核` }}</strong>
                  <span>样本 {{ pt.count }} 条</span>
                </div>
                <template v-if="pt.count > 0">
                  <div class="csc-nums mono">
                    <span>几何均值 <b>{{ pt.geoIf?.toFixed(2) }}×</b></span>
                    <span>平均净增 <b>+{{ pt.meanNetPct }}%</b></span>
                    <span class="danger">峰值 <b>{{ pt.maxHwmIf?.toFixed(2) }}×</b></span>
                  </div>
                  <div class="chr-bar-track">
                    <div
                      class="chr-bar-mean"
                      :style="{
                        width: `${Math.min(100, ((pt.meanNetPct || 0) / Math.max(40, coreScalingModel.points[2].meanNetPct || 100)) * 100)}%`,
                        background: pt.cores === 1 ? '#3b7a6b' : pt.cores === 2 ? '#2b547e' : '#9e3b33',
                      }"
                    />
                  </div>
                </template>
                <div v-else class="csc-empty">暂无 {{ pt.cores }} 核激活实测记录（可在批量干扰测试一键生成核数梯度）</div>
              </div>
            </div>
          </div>

          <!-- 右：具体实验记录的 CPU 1 / CPU 2 / CPU 3 施压配置与单核对照拆解检视器 -->
          <div class="mca-panel">
            <div class="mp-head">
              <strong>多核施压配置拆解 (CPU 1..N)</strong>
              <select v-model="selectedMultiRowUid" class="mp-sel">
                <option v-for="cand in multiCoreCandidates" :key="cand.uid" :value="cand.uid">
                  [{{ cand.hwm_if.toFixed(2) }}× · {{ cand.active_cores }}C] {{ cand.program_name }} · {{ cand.config_label.slice(0, 24) }}
                </option>
              </select>
            </div>

            <div v-if="inspectedMultiRow" class="pcore-box">
              <div class="pcb-meta">
                <span>★CPU 0：<strong>{{ inspectedMultiRow.program_name }}</strong> · 重复 <b>×{{ Math.max(1, inspectedMultiRow.rounds_n || 1) }}轮</b> · Solo {{ inspectedMultiRow.solo_ms }}ms → 并发区间 [{{ (inspectedMultiRow.min_ms || inspectedMultiRow.mean_ms).toFixed(2) }}, {{ inspectedMultiRow.hwm_ms.toFixed(2) }}]ms (Mean {{ inspectedMultiRow.mean_ms }}ms)</span>
                <div class="pcb-btns">
                  <button
                    type="button"
                    class="mca-xs-btn"
                    @click="emit('inspect-row', inspectedMultiRow)"
                  >
                    详情/批注
                  </button>
                  <button
                    v-if="inspectedMultiRow.interferers?.length"
                    type="button"
                    class="mca-xs-btn primary"
                    @click="emit('apply-config', { interferers: inspectedMultiRow.interferers, label: inspectedMultiRow.config_label })"
                  >
                    载入实验台复测
                  </button>
                </div>
              </div>

              <!-- 逐核参数权重估算比例条（明确标明非硬件直接测量） -->
              <div class="pcb-stack-bar" v-if="inspectedCoreShares.length">
                <div
                  v-for="cs in inspectedCoreShares"
                  :key="'sb-' + cs.core_id"
                  class="pcb-seg"
                  :style="{
                    width: `${Math.max(8, cs.share_pct)}%`,
                    background: familyMetaOf(cs.channel_family).color,
                  }"
                  :title="`CPU ${cs.core_id}: ${cs.channel_cn} · ${cs.is_estimated ? '参数估算份额' : '1C实测'} ${cs.share_pct}% (≈ +${cs.est_delay_ms}ms)`"
                >
                  C{{ cs.core_id }} {{ cs.is_estimated ? '估算' : '1C' }} {{ cs.share_pct }}%
                </div>
              </div>

              <div class="pcb-core-list">
                <div v-for="cs in inspectedCoreShares" :key="cs.core_id" class="pcb-core-item">
                  <div class="pci-top">
                    <span class="pci-cid">CPU {{ cs.core_id }}</span>
                    <strong>{{ cs.channel_cn }}</strong>
                    <code class="mono">{{ cs.primitive }} · {{ cs.working_set_kb }}KiB ({{ cs.ws_vs_llc_ratio }}×LLC) · 步长 {{ cs.stride_bytes }}B · {{ cs.duty_pct }}%</code>
                    <span v-if="cs.measured_1c_net_ms != null" class="pci-ctrl mono" title="同程序单干扰核 (1C) 实测平均净延迟">
                      同程序1C实测 +{{ cs.measured_1c_net_ms.toFixed(2) }}ms
                    </span>
                    <span class="pci-est mono">
                      {{ cs.is_estimated ? '参数估算' : '1C实测' }} <b>{{ cs.share_pct }}%</b> (≈ +{{ cs.est_delay_ms }}ms)
                    </span>
                  </div>
                  <div class="pci-note">{{ cs.mechanism_note }} · <em>{{ cs.estimation_basis || (cs.is_estimated ? '参数权重估算（非硬件测量）' : '1C直接观测') }}</em></div>
                </div>
              </div>

              <!-- 若该单测记录带有实板 Linux perf PMU 硬件计数器证据，同步展示互证 -->
              <div v-if="inspectedMultiRow.has_pmu && inspectedMultiRow.pmu_summary" class="pcb-pmu-proof">
                <strong>Linux perf 硬件计数器实测佐证：</strong>
                <span v-if="inspectedMultiRow.pmu_summary.cache_misses_delta_pct !== null">
                  Cache Misses <b>{{ inspectedMultiRow.pmu_summary.cache_misses_delta_pct >= 0 ? '+' : '' }}{{ inspectedMultiRow.pmu_summary.cache_misses_delta_pct }}%</b>
                </span>
                <span v-if="inspectedMultiRow.pmu_summary.bus_cycles_delta_pct !== null">
                  Bus Cycles <b>{{ inspectedMultiRow.pmu_summary.bus_cycles_delta_pct >= 0 ? '+' : '' }}{{ inspectedMultiRow.pmu_summary.bus_cycles_delta_pct }}%</b>
                </span>
                <span v-if="inspectedMultiRow.pmu_summary.dtlb_misses_delta_pct !== null">
                  dTLB Misses <b>{{ inspectedMultiRow.pmu_summary.dtlb_misses_delta_pct >= 0 ? '+' : '' }}{{ inspectedMultiRow.pmu_summary.dtlb_misses_delta_pct }}%</b>
                </span>
              </div>
            </div>
          </div>
        </div>

        <!-- ==================== 视角 3：受测程序 × 施压测试类型 致慢热力矩阵 ==================== -->
        <div
          v-if="activeLayer === 'vuln_matrix' || isPinned('vuln_matrix')"
          class="mca-panel"
        >
          <div class="mp-head">
            <strong>受测程序 × 施压测试类型 致慢矩阵</strong>
            <span class="mp-sub">HWM× / ΔT% · 列名为施压测试类型（点击单元格下钻）</span>
          </div>
          <div class="vm-table-wrap">
            <table class="vm-tbl">
              <thead>
                <tr>
                  <th>受测程序 (CPU 0)</th>
                  <th>★ 最慢单类施压测试</th>
                  <th v-for="col in vulnerabilityMatrix.columns" :key="col.key" class="num">
                    {{ col.short }}
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="vr in vulnerabilityMatrix.rows" :key="vr.programName">
                  <td><strong>{{ vr.programName }}</strong></td>
                  <td>
                    <span class="vm-prim-badge">{{ vr.primaryFamLabel }} ({{ vr.peakIf }}×)</span>
                  </td>
                  <td
                    v-for="(cell, ci) in vr.cells"
                    :key="ci"
                    class="num vm-cell"
                    :style="heatCellStyle(cell?.maxIf, vulnerabilityMatrix.globalMaxIf)"
                    @click="cell && triggerDrillMatrixCell(vr.programName, vulnerabilityMatrix.columns[ci].key, vulnerabilityMatrix.columns[ci].short)"
                  >
                    <template v-if="cell">
                      <div>{{ cell.maxIf.toFixed(2) }}×</div>
                      <small>+{{ cell.meanNetPct }}% (N={{ cell.count }})</small>
                    </template>
                    <span v-else class="muted">—</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <!-- ==================== 点击图表自动展开的分类数据明细下钻与一键提取栏 ==================== -->
        <div v-if="drillFilter" class="mca-drill-card">
          <div class="mdc-head">
            <div>
              <strong>下钻明细：{{ drillFilter.label }}</strong>
              <span class="mdc-cnt">{{ drilledRows.length }} 条</span>
            </div>
            <div class="mdc-actions">
              <button type="button" class="mca-xs-btn primary" @click="downloadDrilledCsv">
                导出此子集 CSV ({{ drilledRows.length }}条)
              </button>
              <button
                type="button"
                class="mca-xs-btn"
                @click="emit('filter-category', { channelFamily: drillFilter.channelFamily, programName: drillFilter.programName, activeCores: drillFilter.activeCores })"
              >
                在完整记录表中筛选查看 →
              </button>
              <button type="button" class="mca-xs-btn" @click="drillFilter = null">✕ 收起</button>
            </div>
          </div>
          <div class="vm-table-wrap" style="max-height: 230px">
            <table class="vm-tbl compact">
              <thead>
                <tr>
                  <th>开发板 / 来源</th>
                  <th>受测程序</th>
                  <th>干扰配置</th>
                  <th class="num">轮次</th>
                  <th class="num">Solo</th>
                  <th class="num">并发区间 [Min ~ HWM]</th>
                  <th class="num">Mean</th>
                  <th class="num">减速区间 (×)</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="dr in drilledRows.slice(0, 25)" :key="dr.uid">
                  <td>{{ dr.board_name }} · {{ dr.source_kind }}</td>
                  <td><strong>{{ dr.program_name }}</strong></td>
                  <td class="mono-xs">{{ dr.config_label }} ({{ dr.core_summary }})</td>
                  <td class="num mono"><b>×{{ Math.max(1, dr.rounds_n || 1) }}</b></td>
                  <td class="num mono">{{ dr.solo_ms.toFixed(2) }}ms</td>
                  <td class="num mono">[{{ (dr.min_ms || dr.mean_ms).toFixed(2) }}, <b class="danger">{{ dr.hwm_ms.toFixed(2) }}</b>]ms</td>
                  <td class="num mono">{{ dr.mean_ms.toFixed(2) }}ms</td>
                  <td class="num mono"><strong>{{ dr.if_trim.toFixed(2) }}×</strong> <small>[{{ (dr.min_if || dr.min_ms / Math.max(0.01, dr.solo_ms)).toFixed(2) }}~<b class="danger">{{ dr.hwm_if.toFixed(2) }}×</b>]</small></td>
                  <td>
                    <button type="button" class="mca-xs-btn" @click="emit('inspect-row', dr)">详情</button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </template>
  </div>
</template>

<style scoped>
.mca-root { display: flex; flex-direction: column; gap: 20px; }
.mca-rvs-bar { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; padding: 2px 0 10px; background: transparent; border: none; border-bottom: 1px solid var(--rvs-border, #e5e9ef); min-height: 34px; }
.mrb-tabs { display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.mrb-prog { display: inline-flex; align-items: center; gap: 4px; font-size: 11.2px; font-weight: 600; color: #64748b; background: var(--rvs-bg-sub, #f2f5f8); border: none; border-radius: 3px; padding: 3px 7px; }
.mrb-prog select { border: none; background: transparent; font-size: 11.4px; font-weight: 700; color: #0f172a; cursor: pointer; }
.mrb-telemetry { display: inline-flex; align-items: center; gap: 12px; flex-wrap: wrap; font-family: Consolas, 'Microsoft YaHei', monospace; font-size: 11.3px; }
.mrb-pill { background: transparent; border: none; padding: 0; color: #475569; white-space: nowrap; }
.mrb-pill b { color: #0f172a; }
.mrb-pill b.super { color: #991b1b; }
.mrb-pill b.sub { color: #1e3a8a; }
.mrb-pill b.linear { color: #166534; }
.mrb-pill.rx-tip { color: var(--rvs-accent, #165645); font-weight: 700; cursor: help; }
.mrb-pill.ok-chip { color: #166534; font-weight: 700; }
.warn-chip { background: #fef3c7; border: none; color: #92400e; font-weight: 700; }
.mp-head-right { display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.mp-sel-xs { padding: 2px 6px; border: none; border-radius: 3px; font-size: 11.2px; font-weight: 600; background: var(--rvs-bg-sub, #f2f5f8); color: #0f172a; }
.chr-share.pmu { color: #166534; font-weight: 700; font-size: 10.6px; }
.pci-ctrl { color: #1e40af; font-size: 10.8px; font-weight: 600; }
.mp-sel { padding: 4px 8px; border: none; border-radius: 3px; font-size: 11.5px; font-weight: 600; background: var(--rvs-bg-sub, #f2f5f8); color: #0f172a; }
.mca-btn-outline { background: transparent; border: none; color: var(--rvs-accent, #1e6f5c); padding: 3px 4px; font-size: 12px; font-weight: 700; cursor: pointer; }
.mca-btn-outline:hover { text-decoration: underline; }

.mca-empty { padding: 24px; text-align: center; color: #64748b; font-size: 12.5px; background: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 4px; }

.mca-kpi-grid { display: grid; grid-template-columns: 1fr 1fr 1.05fr 1.35fr; gap: 9px; }
@media (max-width: 1120px) { .mca-kpi-grid { grid-template-columns: repeat(2, 1fr); } }
@media (max-width: 680px) { .mca-kpi-grid { grid-template-columns: 1fr; } }
.mca-kpi { background: #f4f7fa; border: 1px solid #d5dde7; border-left: 3px solid #2f5568; border-radius: 4px; padding: 8px 10px; display: flex; flex-direction: column; gap: 3px; }
.mca-kpi.rx { background: #f3faf7; border-left-color: var(--rvs-accent, #1e6f5c); }
.mk-lbl { font-size: 11px; font-weight: 700; color: #526071; }
.mk-val { font-size: 13.8px; color: #0f172a; }
.mk-val.super, .danger { color: #991b1b; }
.mk-val.sub { color: #1e3a8a; }
.mk-val.linear { color: #166534; }
.mca-kpi small { font-size: 11px; color: #475569; }
.mk-rx-txt { margin: 0; font-size: 11.6px; line-height: 1.45; color: #1e3a32; }

.mca-layer-bar { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; padding: 6px 10px; background: #f1f5f9; border: 1px solid #cbd5e1; border-radius: 4px; }
.mlb-prefix { font-size: 11.8px; font-weight: 700; color: #334155; }
.mlb-chip { display: inline-flex; align-items: center; border: none; border-radius: 3px; background: transparent; }
.mlb-btn { border: none; background: transparent; padding: 4px 9px; font-size: 12.2px; font-weight: 600; color: #475569; border-radius: 3px 0 0 3px; cursor: pointer; }
.mlb-btn:hover { background: var(--rvs-bg-sub, #f2f5f8); color: #0f172a; }
.mlb-btn.active { background: var(--rvs-accent-soft, #e8f3ee); color: var(--rvs-accent, #1e6f5c); font-weight: 800; }
.mlb-pin { border: none; background: transparent; padding: 4px 5px; font-size: 11px; cursor: pointer; color: #94a3b8; }
.mlb-pin:hover { color: var(--rvs-accent, #1e6f5c); }
.mlb-pin.on { color: #b45309; font-weight: 700; }
.mlb-clear { margin-left: auto; background: none; border: none; color: #64748b; font-size: 11px; padding: 2px 6px; cursor: pointer; }

.mca-split-two { display: grid; grid-template-columns: 0.92fr 1.25fr; gap: 32px; align-items: start; }
@media (max-width: 1100px) { .mca-split-two { grid-template-columns: 1fr; gap: 24px; } }
.mca-split-two > .mca-panel:first-child { padding-right: 28px; border-right: 1px solid var(--rvs-border, #e5e9ef); }
@media (max-width: 1100px) { .mca-split-two > .mca-panel:first-child { padding-right: 0; border-right: none; } }
.mca-panel { background: transparent; border: none; padding: 2px 0; display: flex; flex-direction: column; gap: 10px; }
.mp-head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap; padding-bottom: 7px; border-bottom: 1px solid var(--rvs-border, #e5e9ef); }
.mp-head strong { font-size: 14px; font-weight: 800; color: #0f172a; }
.mp-sub { font-size: 11px; color: #64748b; }
.mca-svg { width: 100%; height: auto; display: block; }

.ch-rank-list { display: flex; flex-direction: column; border-bottom: 1.5px solid #334155; }
.chr-row { padding: 10px 8px; border-bottom: 1px solid #cbd5e1; background: #ffffff; cursor: pointer; }
.chr-row:nth-child(even) { background: #f2f5f9; }
.chr-row:last-child { border-bottom: none; }
.chr-row:hover, .chr-row.active { background: #dfeee8 !important; box-shadow: inset 3px 0 0 var(--rvs-accent); }
.chr-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12px; }
.chr-title { display: inline-flex; align-items: center; gap: 6px; }
.chr-dot { width: 8px; height: 8px; border-radius: 2px; display: inline-block; }
.chr-cnt { font-size: 10.8px; color: #64748b; font-family: Consolas, monospace; }
.chr-metrics { display: inline-flex; gap: 10px; font-size: 11.5px; color: #334155; }
.chr-bar-track { position: relative; height: 9px; background: #edf2f7; border-radius: 2px; margin: 5px 0 4px; overflow: hidden; }
.chr-bar-mean { position: absolute; left: 0; top: 0; bottom: 0; border-radius: 2px; }
.chr-bar-max { position: absolute; left: 0; top: 0; bottom: 0; border-right: 3px solid #991b1b; pointer-events: none; }
.chr-hw { display: flex; justify-content: space-between; font-size: 10.8px; color: #64748b; }
.chr-share { font-weight: 700; color: #1e3a5f; }

.cs-cards { display: flex; flex-direction: column; border-bottom: 1.5px solid #334155; }
.csc-item { border: none; border-bottom: 1px solid #cbd5e1; padding: 10px 8px; background: #ffffff; }
.csc-item:nth-child(even) { background: #f2f5f9; }
.csc-item:last-child { border-bottom: none; }
.csc-hd { display: flex; justify-content: space-between; font-size: 12px; margin-bottom: 4px; color: #0f172a; }
.csc-hd span { font-size: 11px; color: #64748b; }
.csc-nums { display: flex; justify-content: space-between; font-size: 11.5px; color: #334155; }
.csc-empty { font-size: 11.5px; color: #94a3b8; padding: 4px 0; }

.pcore-box { display: flex; flex-direction: column; gap: 8px; }
.pcb-meta { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 11.8px; color: #1e293b; padding-bottom: 7px; border-bottom: 1px solid #e5eaf0; }
.pcb-btns { display: inline-flex; gap: 5px; }
.pcb-stack-bar { display: flex; height: 18px; border-radius: 2px; overflow: hidden; font-size: 10.5px; font-weight: 700; color: #fff; font-family: Consolas, monospace; }
.pcb-seg { display: flex; align-items: center; justify-content: center; white-space: nowrap; overflow: hidden; border-right: 1px solid rgba(255,255,255,0.5); }
.pcb-core-list { display: flex; flex-direction: column; border-top: 1px solid #94a3b8; border-bottom: 1.5px solid #334155; }
.pcb-core-item { border-bottom: 1px solid #cbd5e1; padding: 9px 8px; background: #ffffff; }
.pcb-core-item:nth-child(even) { background: #f2f5f9; }
.pcb-core-item:last-child { border-bottom: none; }
.pci-top { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; font-size: 11.8px; }
.pci-cid { background: #1e293b; color: #fff; font-size: 10.5px; font-weight: 700; padding: 1px 6px; border-radius: 3px; font-family: Consolas, monospace; }
.pci-top code { font-size: 11px; color: #475569; background: #f1f5f9; padding: 1px 5px; border-radius: 3px; }
.pci-est { margin-left: auto; color: #1e3a5f; }
.pci-note { font-size: 11px; color: #526071; margin-top: 3px; }
.pcb-pmu-proof { display: flex; gap: 12px; flex-wrap: wrap; font-size: 11.3px; background: #eff6ff; border: 1px solid #bfdbfe; color: #1e3a8a; padding: 6px 9px; border-radius: 4px; }

.vm-table-wrap { overflow-x: auto; border: none; border-top: 1.5px solid #334155; border-bottom: 1.5px solid #334155; }
.vm-tbl { width: 100%; border-collapse: collapse; font-size: 12px; }
.vm-tbl th, .vm-tbl td { border-bottom: 1px solid #cbd5e1; border-right: none; padding: 8px 9px; }
.vm-tbl thead th { background: #e8eef3; border-bottom: 1.5px solid #94a3b8; color: #0f172a; font-weight: 700; text-align: left; white-space: nowrap; }
.vm-tbl tbody tr:nth-child(even) td:first-child,
.vm-tbl tbody tr:nth-child(even) td:nth-child(2) { background: #f2f5f9; }
.vm-tbl tbody tr:hover td:first-child { background: #dfeee8; box-shadow: inset 3px 0 0 var(--rvs-accent); }
.vm-tbl .num { text-align: right; }
.vm-cell { cursor: pointer; transition: outline 0.12s; }
.vm-cell:hover { outline: 2px solid var(--rvs-accent, #1e6f5c); outline-offset: -2px; }
.vm-cell small { display: block; font-size: 10px; opacity: 0.85; font-weight: 500; }
.vm-prim-badge { display: inline-block; background: #eef6f2; border: 1px solid #9bd0bc; color: #165645; font-size: 11px; font-weight: 700; padding: 1px 7px; border-radius: 3px; }

.mca-drill-card { background: #f4faf7; border: 1px solid #9bd0bc; border-left: 4px solid var(--rvs-accent, #1e6f5c); border-radius: 4px; padding: 9px 11px; display: flex; flex-direction: column; gap: 7px; }
.mdc-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12.5px; }
.mdc-cnt { margin-left: 8px; font-size: 11.5px; color: #165645; font-weight: 700; }
.mdc-actions { display: inline-flex; gap: 6px; flex-wrap: wrap; }
.mca-xs-btn { background: #fff; border: 1px solid #cbd5e1; color: #1e293b; padding: 3px 9px; border-radius: 3px; font-size: 11.5px; font-weight: 600; cursor: pointer; }
.mca-xs-btn.primary { background: var(--rvs-accent, #1e6f5c); border-color: var(--rvs-accent, #1e6f5c); color: #fff; }
.mono { font-family: Consolas, ui-monospace, monospace; }
.mono-xs { font-family: Consolas, ui-monospace, monospace; font-size: 11px; color: #334155; }
.muted { color: #94a3b8; }
</style>
