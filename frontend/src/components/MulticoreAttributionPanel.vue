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
const selectedMultiRowUid = ref<string>('')
const drillFilter = ref<{ label: string; channelFamily?: string; programName?: string } | null>(null)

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
    key: 'DRAM_ROW',
    label: 'DRAM 存储体行缓冲冲突',
    short: 'DRAM 行缓冲',
    color: '#9e3b33',
    hwUnit: 'DRAM Bank Sense-Amp 行缓冲器',
    mitigation: '建议启用 OS 页着色 (DRAM Bank Coloring) 将关键核与干扰核隔离至不同物理 Bank，并配合 MemGuard 限制后台核带宽。',
  },
  {
    key: 'MMU_TLB',
    label: 'MMU / Shared TLB 页表遍历',
    short: 'MMU/TLB 页表',
    color: '#7a4b8c',
    hwUnit: 'Shared L2 Unified TLB · 硬件 PTW',
    mitigation: '建议为关键实时任务启用 2MB 静态大页 (Static HugePages) + mlockall 锁存，彻底消除跨页 TLB Miss 引发的多级页表访存。',
  },
  {
    key: 'LLC_CACHE',
    label: '共享末级缓存驱逐与脏写回',
    short: 'Shared LLC 缓存',
    color: '#1e6f5c',
    hwUnit: 'Shared L2/L3 Cache · MSHR & WBQ',
    mitigation: '建议采用缓存路分区 / 页着色 (Cache Coloring) 隔离关键任务热工作集，或将高写回后台任务限制在独立簇核心。',
  },
  {
    key: 'MEM_BW',
    label: '主存控制器带宽队列饱和',
    short: '主存带宽队列',
    color: '#2b547e',
    hwUnit: 'Memory Controller 读写调度队列',
    mitigation: '建议采用基于 PMU 缓存缺失计数的带宽节流机制 (MemGuard / QoS 权重) 限制非关键核突发写流占空比。',
  },
  {
    key: 'BUS_COH',
    label: '一致性嗅探互连与原子锁总线',
    short: '一致性嗅探总线',
    color: '#b06a27',
    hwUnit: 'DSU / CCI 一致性互连与独占监视器',
    mitigation: '建议按 64B 缓存行对齐核间状态变量消除伪共享 (False Sharing)，用无锁单写者环形队列替代跨核高频原子锁。',
  },
  {
    key: 'HETERO_MULTI',
    label: '多通道异构级联耦合组合',
    short: '多通道异构耦合',
    color: '#374151',
    hwUnit: 'LLC 驱逐 → TLB PTW → DRAM 行冲突级联',
    mitigation: '存在跨层超线性联动效应，需组合「2MB 大页 + 缓存/Bank 分区 + 后台核内存带宽预算门控」实施纵深隔离。',
  },
]

function resolveRowFamily(r: DataLedgerRow): string {
  if (r.channel_family && r.channel_family !== 'IDLE_BASE') return r.channel_family
  const p = (r.dominant_channel || '').toLowerCase()
  if (p === 'hetero') return 'HETERO_MULTI'
  if (p === 'row_buffer') return 'DRAM_ROW'
  if (p === 'tlb') return 'MMU_TLB'
  if (p === 'bus_coherency') return 'BUS_COH'
  if (p === 'cache' || p === 'asm_micro') return 'LLC_CACHE'
  if (p === 'idle') return 'IDLE_BASE'
  return 'MEM_BW'
}

function familyMetaOf(fam: string) {
  return CHANNEL_FAMILIES.find((f) => f.key === fam) || CHANNEL_FAMILIES[2]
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

const scopedRows = computed(() => {
  const base = props.rows.filter((r) => !r.archived && r.active_cores >= 1)
  if (focusProgram.value === 'ALL') return base
  return base.filter((r) => r.program_name === focusProgram.value)
})

// ==================== 1. 五大物理干扰通道定量归因排行 ====================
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
        geoIf: 1.0,
        maxHwmIf: 1.0,
        meanNetMs: 0,
        maxNetMs: 0,
        meanNetPct: 0,
        maxNetPct: 0,
        worstRow: null as DataLedgerRow | null,
        pressureSharePct: 0,
      }
    }
    const n = list.length
    const geoIf = Math.exp(list.reduce((acc, x) => acc + Math.log(Math.max(0.2, x.if_trim)), 0) / n)
    let maxHwmIf = 1.0
    let worstRow = list[0]
    let sumNetMs = 0
    let maxNetMs = 0
    let sumNetPct = 0
    let maxNetPct = 0
    for (const x of list) {
      sumNetMs += x.net_delay_ms
      sumNetPct += x.net_pct
      if (x.net_delay_ms > maxNetMs) maxNetMs = x.net_delay_ms
      if (x.net_pct > maxNetPct) maxNetPct = x.net_pct
      if (x.hwm_if > maxHwmIf) {
        maxHwmIf = x.hwm_if
        worstRow = x
      }
    }
    return {
      ...fm,
      count: n,
      geoIf: Number(geoIf.toFixed(3)),
      maxHwmIf: Number(maxHwmIf.toFixed(3)),
      meanNetMs: Number((sumNetMs / n).toFixed(3)),
      maxNetMs: Number(maxNetMs.toFixed(3)),
      meanNetPct: Number((sumNetPct / n).toFixed(1)),
      maxNetPct: Number(maxNetPct.toFixed(1)),
      worstRow,
      pressureSharePct: 0,
    }
  }).filter((x) => x.count > 0)

  // 按各单物理通道峰值净增幅占比计算物理归因权重（排除异构混合项重复计入分母）
  const singlePhys = items.filter((x) => x.key !== 'HETERO_MULTI')
  const denom = singlePhys.reduce((a, b) => a + Math.max(0, b.maxNetPct), 0) || 1
  for (const it of items) {
    if (it.key !== 'HETERO_MULTI') {
      it.pressureSharePct = Number(((Math.max(0, it.maxNetPct) / denom) * 100).toFixed(1))
    }
  }

  items.sort((a, b) => b.maxHwmIf - a.maxHwmIf)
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

  const W = 500
  const H = 216
  const padL = 132
  const padR = 82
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
  const buckets: Record<number, DataLedgerRow[]> = { 1: [], 2: [], 3: [] }
  for (const r of scopedRows.value) {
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
    const fam = resolveRowFamily({ ...r, dominant_channel: c.primitive, channel_family: undefined })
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
      mechanism_note: `${fm.short} · WS=${c.working_set_kb}KiB · 步长=${c.stride_bytes}B`,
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
      return true
    })
    .sort((a, b) => b.hwm_if - a.hwm_if)
})

function triggerDrillByChannel(famKey: string, famLabel: string) {
  const pPart = focusProgram.value !== 'ALL' ? `${focusProgram.value} × ` : ''
  drillFilter.value = {
    label: `${pPart}${famLabel}`,
    channelFamily: famKey,
    programName: focusProgram.value !== 'ALL' ? focusProgram.value : undefined,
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
    <!-- 顶部聚焦程序切换与归因四宫格诊断结论带 -->
    <div class="mca-top-card">
      <div class="mca-top-head">
        <div class="mth-left">
          <strong>多核共享存储干扰因果归因工作台</strong>
          <label class="mth-prog-pick">
            <span>归因聚焦对象：</span>
            <select v-model="focusProgram">
              <option value="ALL">全部受测程序综合归因 ({{ programOptions.length }} 款)</option>
              <option v-for="pn in programOptions" :key="pn" :value="pn">{{ pn }}</option>
            </select>
          </label>
        </div>
        <div class="mth-right">
          <button type="button" class="mca-btn-outline" @click="emit('open-avionics')">
            ✈️ 生成 AC 20-193 / DO-178C 适航辅助报告 →
          </button>
        </div>
      </div>

      <div v-if="scopedRows.length === 0" class="mca-empty">
        当前筛选条件下暂无多核干扰实测记录。请切换上方开发板/分类筛选条件，或运行一次多核实测后查看归因分解。
      </div>

      <template v-else>
        <div class="mca-kpi-grid">
          <div class="mca-kpi">
            <span class="mk-lbl">首要致慢物理干扰通道</span>
            <strong class="mk-val danger">{{ primaryChannel?.short || '—' }}</strong>
            <small v-if="primaryChannel">
              峰值 <b>{{ primaryChannel.maxHwmIf }}×</b> (+{{ primaryChannel.maxNetMs }}ms) · 占单通道总压 {{ primaryChannel.pressureSharePct }}%
            </small>
          </div>
          <div class="mca-kpi">
            <span class="mk-lbl">最坏耗时 (WCET_obs) 四段构成</span>
            <strong class="mk-val">
              单核 {{ waterfallModel?.soloPct ?? 0 }}% · 争用+抖动 {{ waterfallModel?.contentionTotalPct ?? 0 }}%
            </strong>
            <small v-if="waterfallModel">
              极值样本：{{ waterfallModel.worst.program_name }} ({{ waterfallModel.totalHwm }} ms)
            </small>
          </div>
          <div class="mca-kpi">
            <span class="mk-lbl">多核扩展与跨通道耦合机制</span>
            <strong class="mk-val" :class="coreScalingModel.regimeTone">{{ coreScalingModel.regimeLabel }}</strong>
            <small>
              1C({{ coreScalingModel.points[0].count }}条) → 2C({{ coreScalingModel.points[1].count }}条) → 3C({{ coreScalingModel.points[2].count }}条)
            </small>
          </div>
          <div class="mca-kpi rx">
            <span class="mk-lbl">针对性硬件隔离与缓解建议</span>
            <p class="mk-rx-txt">
              {{ primaryChannel?.mitigation || '维持核心绑定与 performance 锁频隔离。' }}
              <template v-if="secondaryChannel">（次要关注：{{ secondaryChannel.short }}）</template>
            </p>
          </div>
        </div>

        <!-- 分层图表切换条（支持按需固定同屏对照，拒绝一次堆砌大量图） -->
        <div class="mca-layer-bar">
          <span class="mlb-prefix">归因分析视角：</span>
          <div
            v-for="tab in [
              { key: 'waterfall_channel' as AttrLayerKey, label: '① 耗时四段瀑布 & 五通道贡献排行' },
              { key: 'core_scaling' as AttrLayerKey, label: '② 逐核边际贡献拆解 & 1C→3C 核数扩展' },
              { key: 'vuln_matrix' as AttrLayerKey, label: '③ 程序 × 干扰通道 脆弱性归因矩阵' },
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
              :title="isPinned(tab.key) ? '取消固定对照' : '固定到下方同屏对照'"
              @click.stop="togglePin(tab.key)"
            >
              {{ isPinned(tab.key) ? '📌' : '⊕' }}
            </button>
          </div>
          <button v-if="pinnedLayers.length" type="button" class="mlb-clear" @click="pinnedLayers = []">
            清空固定 ({{ pinnedLayers.length }})
          </button>
        </div>

        <!-- ==================== 视角 1：最坏耗时四段瀑布分解 + 五大物理通道致慢排行 ==================== -->
        <div
          v-if="activeLayer === 'waterfall_channel' || isPinned('waterfall_channel')"
          class="mca-split-two"
        >
          <!-- 左：WCET 四段耗时瀑布分解 SVG -->
          <div class="mca-panel" v-if="waterfallModel">
            <div class="mp-head">
              <strong>最坏观测耗时 (WCET_obs) 四段物理瀑布分解</strong>
              <span class="mp-sub">{{ waterfallModel.worst.program_name }} · {{ waterfallModel.worst.board_name }}</span>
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

          <!-- 右：各共享硬件干扰通道致慢强度排行（点击任意通道直接下钻查看/提取对应数据） -->
          <div class="mca-panel">
            <div class="mp-head">
              <strong>共享存储硬件通道致慢排行（点击任意通道下钻提取数据）</strong>
              <span class="mp-sub">按实测最坏高水位倍数 HWM IF 排序</span>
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
                    <span class="chr-cnt">N={{ ch.count }}</span>
                  </div>
                  <div class="chr-metrics mono">
                    <span>几何均值 {{ ch.geoIf.toFixed(2) }}×</span>
                    <strong class="danger">峰值 {{ ch.maxHwmIf.toFixed(2) }}× (+{{ ch.maxNetMs.toFixed(2) }}ms)</strong>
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
                <div class="chr-hw">
                  <span>受争用硬件部件：{{ ch.hwUnit }}</span>
                  <span v-if="ch.pressureSharePct > 0" class="chr-share">单通道压力权重 {{ ch.pressureSharePct }}%</span>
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
              <strong>激活干扰核数扩展标度 (1核 → 2核 → 3核+)</strong>
              <span class="mp-sub">识别总线队列早饱和掩蔽 vs 多核叠加恶化</span>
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

          <!-- 右：具体实验记录的 CPU 1 / CPU 2 / CPU 3 逐核干扰贡献分摊检视器 -->
          <div class="mca-panel">
            <div class="mp-head">
              <strong>单次多核运行逐核干扰贡献度解耦 (CPU 1 ~ CPU N)</strong>
              <select v-model="selectedMultiRowUid" class="mp-sel">
                <option v-for="cand in multiCoreCandidates" :key="cand.uid" :value="cand.uid">
                  [{{ cand.hwm_if.toFixed(2) }}×] {{ cand.program_name }} · {{ cand.config_label.slice(0, 26) }}
                </option>
              </select>
            </div>

            <div v-if="inspectedMultiRow" class="pcore-box">
              <div class="pcb-meta">
                <span>★被测核 CPU 0：<strong>{{ inspectedMultiRow.program_name }}</strong> (单核 {{ inspectedMultiRow.solo_ms }}ms → 并发均值 {{ inspectedMultiRow.mean_ms }}ms / 最坏 {{ inspectedMultiRow.hwm_ms }}ms)</span>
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

              <!-- 逐核贡献堆叠比例条 -->
              <div class="pcb-stack-bar" v-if="inspectedCoreShares.length">
                <div
                  v-for="cs in inspectedCoreShares"
                  :key="'sb-' + cs.core_id"
                  class="pcb-seg"
                  :style="{
                    width: `${Math.max(8, cs.share_pct)}%`,
                    background: familyMetaOf(cs.channel_family).color,
                  }"
                  :title="`CPU ${cs.core_id}: ${cs.channel_cn} 贡献约 ${cs.share_pct}% (+${cs.est_delay_ms}ms)`"
                >
                  C{{ cs.core_id }} {{ cs.share_pct }}%
                </div>
              </div>

              <div class="pcb-core-list">
                <div v-for="cs in inspectedCoreShares" :key="cs.core_id" class="pcb-core-item">
                  <div class="pci-top">
                    <span class="pci-cid">CPU {{ cs.core_id }}</span>
                    <strong>{{ cs.channel_cn }}</strong>
                    <code class="mono">{{ cs.primitive }} · {{ cs.working_set_kb }}KiB ({{ cs.ws_vs_llc_ratio }}×LLC) · 步长 {{ cs.stride_bytes }}B · {{ cs.duty_pct }}%</code>
                    <span class="pci-est mono">贡献 <b>{{ cs.share_pct }}%</b> (≈ +{{ cs.est_delay_ms }}ms)</span>
                  </div>
                  <div class="pci-note">微架构机理：{{ cs.mechanism_note }}</div>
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

        <!-- ==================== 视角 3：受测程序 × 共享通道 脆弱性归因热力矩阵 ==================== -->
        <div
          v-if="activeLayer === 'vuln_matrix' || isPinned('vuln_matrix')"
          class="mca-panel"
        >
          <div class="mp-head">
            <strong>受测程序 × 物理干扰通道 脆弱性归因矩阵（点击任意单元格下钻提取原始记录）</strong>
            <span class="mp-sub">单元格数值：实测最坏高水位减速比 HWM IF (×) / 平均净增幅 ΔT%</span>
          </div>
          <div class="vm-table-wrap">
            <table class="vm-tbl">
              <thead>
                <tr>
                  <th>受测程序 (CPU 0)</th>
                  <th>★ 首要敏感瓶颈通道</th>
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
              <strong>🔍 归因下钻明细：{{ drillFilter.label }}</strong>
              <span class="mdc-cnt">匹配 {{ drilledRows.length }} 条实测记录</span>
            </div>
            <div class="mdc-actions">
              <button type="button" class="mca-xs-btn primary" @click="downloadDrilledCsv">
                📥 一键提取此归因子集 CSV ({{ drilledRows.length }}条)
              </button>
              <button
                type="button"
                class="mca-xs-btn"
                @click="emit('filter-category', { channelFamily: drillFilter.channelFamily, programName: drillFilter.programName })"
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
                  <th>干扰配置与逐核参数</th>
                  <th class="num">单核 T_solo</th>
                  <th class="num">并发均值</th>
                  <th class="num">最坏 HWM</th>
                  <th class="num">变慢倍数 (均值 / 最坏)</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="dr in drilledRows.slice(0, 25)" :key="dr.uid">
                  <td>{{ dr.board_name }} · {{ dr.source_kind }}</td>
                  <td><strong>{{ dr.program_name }}</strong></td>
                  <td class="mono-xs">{{ dr.config_label }} ({{ dr.core_summary }})</td>
                  <td class="num mono">{{ dr.solo_ms.toFixed(2) }}ms</td>
                  <td class="num mono">{{ dr.mean_ms.toFixed(2) }}ms</td>
                  <td class="num mono danger">{{ dr.hwm_ms.toFixed(2) }}ms</td>
                  <td class="num mono"><strong>{{ dr.if_trim.toFixed(2) }}×</strong> / <b class="danger">{{ dr.hwm_if.toFixed(2) }}×</b></td>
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
  </div>
</template>

<style scoped>
.mca-root { display: flex; flex-direction: column; gap: 10px; }
.mca-top-card { background: #fbfcfd; border: 1px solid #cfd6e0; border-top: 2.5px solid var(--rvs-accent, #1e6f5c); border-radius: 4px; padding: 12px 14px; display: flex; flex-direction: column; gap: 10px; }
.mca-top-head { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; }
.mth-left { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
.mth-left strong { font-size: 14.5px; color: #0f172a; }
.mth-prog-pick { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 600; color: #334155; }
.mth-prog-pick select, .mp-sel { padding: 4px 8px; border: 1px solid #cbd5e1; border-radius: 4px; font-size: 12px; font-weight: 600; background: #fff; color: #0f172a; }
.mca-btn-outline { background: #eef6f2; border: 1px solid var(--rvs-accent, #1e6f5c); color: var(--rvs-accent, #1e6f5c); padding: 5px 11px; border-radius: 4px; font-size: 12px; font-weight: 700; cursor: pointer; }
.mca-btn-outline:hover { background: var(--rvs-accent, #1e6f5c); color: #fff; }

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
.mlb-chip { display: inline-flex; align-items: center; border: 1px solid #cbd5e1; border-radius: 4px; overflow: hidden; background: #fff; }
.mlb-chip.active { border-color: var(--rvs-accent, #1e6f5c); }
.mlb-btn { border: none; background: transparent; padding: 4px 10px; font-size: 12px; font-weight: 700; color: #1e293b; cursor: pointer; }
.mlb-btn.active { background: var(--rvs-accent, #1e6f5c); color: #fff; }
.mlb-pin { border: none; border-left: 1px solid #e2e8f0; background: #f8fafc; padding: 4px 6px; font-size: 11px; cursor: pointer; color: #64748b; }
.mlb-pin.on { background: #fef3c7; color: #92400e; }
.mlb-clear { margin-left: auto; background: none; border: 1px dashed #94a3b8; color: #475569; font-size: 11px; padding: 2px 8px; border-radius: 3px; cursor: pointer; }

.mca-split-two { display: grid; grid-template-columns: 1fr 1.12fr; gap: 10px; align-items: stretch; }
@media (max-width: 1100px) { .mca-split-two { grid-template-columns: 1fr; } }
.mca-panel { background: #ffffff; border: 1px solid #d5dde7; border-radius: 4px; padding: 10px 12px; display: flex; flex-direction: column; gap: 8px; }
.mp-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; padding-bottom: 6px; border-bottom: 1px solid #e2e8f0; }
.mp-head strong { font-size: 13px; color: #0f172a; }
.mp-sub { font-size: 11px; color: #64748b; }
.mca-svg { width: 100%; height: auto; display: block; }

.ch-rank-list { display: flex; flex-direction: column; gap: 7px; }
.chr-row { padding: 7px 9px; border: 1px solid #e2e8f0; border-radius: 4px; background: #fafbfc; cursor: pointer; transition: border-color 0.14s, background 0.14s; }
.chr-row:hover, .chr-row.active { border-color: var(--rvs-accent, #1e6f5c); background: #f2faf6; }
.chr-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12px; }
.chr-title { display: inline-flex; align-items: center; gap: 6px; }
.chr-dot { width: 8px; height: 8px; border-radius: 2px; display: inline-block; }
.chr-cnt { font-size: 10.5px; color: #64748b; background: #e2e8f0; padding: 0 5px; border-radius: 3px; font-family: Consolas, monospace; }
.chr-metrics { display: inline-flex; gap: 10px; font-size: 11.5px; color: #334155; }
.chr-bar-track { position: relative; height: 9px; background: #edf2f7; border-radius: 2px; margin: 5px 0 4px; overflow: hidden; }
.chr-bar-mean { position: absolute; left: 0; top: 0; bottom: 0; border-radius: 2px; }
.chr-bar-max { position: absolute; left: 0; top: 0; bottom: 0; border-right: 3px solid #991b1b; pointer-events: none; }
.chr-hw { display: flex; justify-content: space-between; font-size: 10.8px; color: #64748b; }
.chr-share { font-weight: 700; color: #1e3a5f; }

.cs-cards { display: flex; flex-direction: column; gap: 8px; }
.csc-item { border: 1px solid #e2e8f0; border-radius: 4px; padding: 8px 10px; background: #fafbfc; }
.csc-hd { display: flex; justify-content: space-between; font-size: 12px; margin-bottom: 4px; color: #0f172a; }
.csc-hd span { font-size: 11px; color: #64748b; }
.csc-nums { display: flex; justify-content: space-between; font-size: 11.5px; color: #334155; }
.csc-empty { font-size: 11.5px; color: #94a3b8; padding: 4px 0; }

.pcore-box { display: flex; flex-direction: column; gap: 8px; }
.pcb-meta { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 11.8px; color: #1e293b; background: #f8fafc; padding: 6px 9px; border-radius: 4px; border: 1px solid #e2e8f0; }
.pcb-btns { display: inline-flex; gap: 5px; }
.pcb-stack-bar { display: flex; height: 18px; border-radius: 3px; overflow: hidden; font-size: 10.5px; font-weight: 700; color: #fff; font-family: Consolas, monospace; }
.pcb-seg { display: flex; align-items: center; justify-content: center; white-space: nowrap; overflow: hidden; border-right: 1px solid rgba(255,255,255,0.5); }
.pcb-core-list { display: flex; flex-direction: column; gap: 6px; }
.pcb-core-item { border: 1px solid #e2e8f0; border-radius: 4px; padding: 6px 9px; background: #fbfdff; }
.pci-top { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; font-size: 11.8px; }
.pci-cid { background: #1e293b; color: #fff; font-size: 10.5px; font-weight: 700; padding: 1px 6px; border-radius: 3px; font-family: Consolas, monospace; }
.pci-top code { font-size: 11px; color: #475569; background: #f1f5f9; padding: 1px 5px; border-radius: 3px; }
.pci-est { margin-left: auto; color: #1e3a5f; }
.pci-note { font-size: 11px; color: #526071; margin-top: 3px; }
.pcb-pmu-proof { display: flex; gap: 12px; flex-wrap: wrap; font-size: 11.3px; background: #eff6ff; border: 1px solid #bfdbfe; color: #1e3a8a; padding: 6px 9px; border-radius: 4px; }

.vm-table-wrap { overflow-x: auto; border: 1px solid #cbd5e1; border-radius: 3px; }
.vm-tbl { width: 100%; border-collapse: collapse; font-size: 11.8px; }
.vm-tbl th, .vm-tbl td { border-bottom: 1px solid #e2e8f0; border-right: 1px solid #e2e8f0; padding: 6px 8px; }
.vm-tbl thead th { background: #f1f5f9; color: #0f172a; font-weight: 700; text-align: left; white-space: nowrap; }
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
