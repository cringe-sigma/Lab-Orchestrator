<script setup lang="ts">
import { ref, computed } from 'vue'
import type { CoreInterfererSpec, DataLedgerRow } from '../api/client'
import { getPrimitiveParamSpec } from '../utils/primitiveRanges'

const props = defineProps<{
  llcKb: number
  bgCores: number
  activeInterferers?: CoreInterfererSpec[]
  measuredRows?: DataLedgerRow[]
}>()

const emit = defineEmits<{
  (e: 'apply-recommended', primitiveKey: string): void
  (
    e: 'send-param-sweep',
    payload: {
      primitive: string
      sweepType: 'stride_sweep' | 'ws_llc_sweep' | 'duty_sweep' | 'core_scaling' | 'mode_sweep'
    },
  ): void
}>()

type FocusPrimKey =
  | 'compare_multi'
  | 'cache'
  | 'memory'
  | 'row_buffer'
  | 'tlb'
  | 'ss_ptr_chase'
  | 'bus_coherency'
  | 'tim_duty_mixer'
  | 'asm_micro'

type SingleDimKey = 'stride' | 'ws' | 'duty' | 'cores' | 'mode'
type HierarchyTabKey = 'overview' | SingleDimKey

const focusPrim = ref<FocusPrimKey>('compare_multi')
const yMetric = ref<'if' | 'net_pct'>('if')
const viewLayout = ref<'single' | 'quad'>('single')
const activeDimTab = ref<HierarchyTabKey>('overview')
const pinnedDims = ref<SingleDimKey[]>([])
const pinnedCols = ref<1 | 2>(2)
const ovHover = ref<{ vx: number; vy: number } | null>(null)
const hoverReadout = ref<string>('')
const rootWrapRef = ref<HTMLElement | null>(null)

function isDimPinned(dim: SingleDimKey): boolean {
  return pinnedDims.value.includes(dim)
}

function togglePinDim(dim: SingleDimKey) {
  const idx = pinnedDims.value.indexOf(dim)
  if (idx >= 0) {
    pinnedDims.value.splice(idx, 1)
  } else {
    pinnedDims.value.push(dim)
  }
}

const visiblePinnedDims = computed<SingleDimKey[]>(() =>
  pinnedDims.value.filter((d) => !(viewLayout.value === 'single' && activeDimTab.value === d)),
)

const PRIM_META: Record<
  Exclude<FocusPrimKey, 'compare_multi'>,
  { label: string; short: string; color: string; dash?: string }
> = {
  cache: { label: '共享缓存写入干扰', short: '共享缓存', color: '#2b4c7e', dash: '4 3' },
  memory: { label: '主存连续带宽干扰', short: '主存带宽', color: '#4a738c', dash: '4 3' },
  row_buffer: { label: 'DRAM 跨行访问冲突', short: 'DRAM跨行', color: '#876240', dash: '4 3' },
  tlb: { label: 'TLB 跨页表访问', short: 'TLB跨页', color: '#5e5c84', dash: '4 3' },
  asm_micro: { label: '缓存行强制刷回 (ARM64)', short: '强制刷回', color: '#6e4f58', dash: '2.2 2.4' },
  ss_ptr_chase: { label: '随机链表指针访存', short: '随机指针', color: '#75624a', dash: '4 3' },
  bus_coherency: { label: '多核原子锁总线争用', short: '原子锁', color: '#3f6b75', dash: '4 3' },
  tim_duty_mixer: { label: '占空比可调混合访存', short: '占空比流', color: '#3d6b66', dash: '4 3' },
}

const primSelectorList: Array<{ key: FocusPrimKey; label: string }> = [
  { key: 'compare_multi', label: '多类对比' },
  { key: 'cache', label: '共享缓存' },
  { key: 'memory', label: '主存带宽' },
  { key: 'row_buffer', label: 'DRAM跨行' },
  { key: 'tlb', label: 'TLB跨页' },
  { key: 'ss_ptr_chase', label: '随机指针' },
  { key: 'bus_coherency', label: '原子锁' },
  { key: 'tim_duty_mixer', label: '占空比流' },
  { key: 'asm_micro', label: '强制刷回' },
]

const dimTabDefs: Array<{ key: SingleDimKey; label: string; rangeTag: string }> = [
  { key: 'stride', label: '访问步长', rangeTag: '1B~32K' },
  { key: 'ws', label: '工作集容量', rangeTag: '0.12~8×LLC' },
  { key: 'duty', label: '注入占空比', rangeTag: '10%~100%' },
  { key: 'cores', label: '并发核数', rangeTag: '1~N核' },
  { key: 'mode', label: '读写模式', rangeTag: '4种模式' },
]

const visiblePrims = computed<Array<Exclude<FocusPrimKey, 'compare_multi'>>>(() => {
  if (focusPrim.value === 'compare_multi') {
    return ['cache', 'memory', 'row_buffer', 'tlb', 'asm_micro']
  }
  return [focusPrim.value]
})

const singleSpec = computed(() =>
  focusPrim.value === 'compare_multi'
    ? null
    : getPrimitiveParamSpec(focusPrim.value, props.llcKb || 1024),
)

const currentCoreConfig = computed(() => {
  const list = (props.activeInterferers || []).filter((c) => c.enabled)
  if (!list.length) return null
  if (focusPrim.value !== 'compare_multi') {
    return list.find((c) => c.primitive === focusPrim.value) || null
  }
  return list[0]
})

function toDisplayVal(ifVal: number): number {
  return yMetric.value === 'if' ? Number(ifVal.toFixed(2)) : Number(((ifVal - 1) * 100).toFixed(1))
}

function fmtY(v: number): string {
  return yMetric.value === 'if' ? `${v.toFixed(2)}×` : `+${v.toFixed(0)}%`
}

function modelInterferenceIf(
  prim: Exclude<FocusPrimKey, 'compare_multi'>,
  params: { wsMult: number; strideB: number; dutyPct: number; cores: number; mode: string },
): number {
  const { wsMult, strideB, dutyPct, cores, mode } = params
  let basePeakDelta = 0.85

  const subLineScale = strideB < 64 ? 0.44 + 0.56 * Math.pow(Math.max(1, strideB) / 64, 0.42) : 1.0
  let fStride = 1.0
  if (prim === 'cache') {
    basePeakDelta = 0.88
    if (strideB < 64) fStride = subLineScale
    else if (strideB <= 64) fStride = 1.0
    else if (strideB <= 128) fStride = 0.91
    else if (strideB <= 256) fStride = 0.84
    else if (strideB <= 512) fStride = 0.68
    else if (strideB <= 1024) fStride = 0.52
    else if (strideB <= 4096) fStride = 0.58
    else if (strideB <= 8192) fStride = 0.28
    else fStride = 0.14
  } else if (prim === 'memory') {
    basePeakDelta = 0.96
    if (strideB < 64) fStride = 0.52 + 0.48 * Math.pow(Math.max(1, strideB) / 64, 0.36)
    else if (strideB <= 64) fStride = 1.0
    else if (strideB <= 128) fStride = 0.88
    else if (strideB <= 256) fStride = 0.72
    else if (strideB <= 512) fStride = 0.51
    else if (strideB <= 1024) fStride = 0.32
    else if (strideB <= 4096) fStride = 0.21
    else fStride = 0.11
  } else if (prim === 'row_buffer') {
    basePeakDelta = 1.28
    if (strideB < 64) fStride = 0.32 * subLineScale
    else if (strideB < 4096) fStride = 0.42 + 0.26 * (Math.log2(strideB) / 12)
    else if (strideB <= 4096) fStride = 0.72
    else if (strideB <= 8192) fStride = 1.0
    else if (strideB <= 16384) fStride = 1.04
    else fStride = 0.83
  } else if (prim === 'tlb') {
    basePeakDelta = 1.06
    if (strideB < 64) fStride = 0.24 * subLineScale
    else if (strideB < 4096) fStride = 0.35 + 0.45 * (strideB / 4096)
    else if (strideB <= 4096) fStride = 1.0
    else if (strideB <= 8192) fStride = 0.74
    else if (strideB <= 16384) fStride = 0.49
    else fStride = 0.28
  } else if (prim === 'ss_ptr_chase') {
    basePeakDelta = 1.02
    fStride = strideB < 64 ? 0.55 + 0.45 * (Math.max(4, strideB) / 64) : strideB <= 64 ? 1.0 : 0.86
  } else if (prim === 'bus_coherency') {
    basePeakDelta = 0.94
    fStride =
      strideB < 64
        ? 0.84 + 0.16 * (strideB / 64)
        : strideB <= 64
          ? 1.0
          : strideB <= 256
            ? 0.92
            : strideB <= 1024
              ? 0.81
              : 0.68
  } else if (prim === 'tim_duty_mixer') {
    basePeakDelta = 1.14
    fStride =
      strideB < 64
        ? 0.72 + 0.28 * (strideB / 64)
        : strideB <= 64
          ? 1.0
          : strideB <= 256
            ? 0.91
            : strideB <= 4096
              ? 0.82
              : 0.55
  } else {
    basePeakDelta = 1.18
    if (strideB < 64) fStride = 0.68 + 0.32 * (Math.max(8, strideB) / 64)
    else if (strideB <= 64) fStride = 1.0
    else if (strideB <= 256) fStride = 0.93
    else if (strideB <= 1024) fStride = 0.71
    else if (strideB <= 4096) fStride = 0.54
    else fStride = 0.25
  }

  let fWs = 1.0
  if (prim === 'cache') {
    if (wsMult <= 0.125) fWs = 0.28
    else if (wsMult <= 0.25) fWs = 0.52
    else if (wsMult <= 0.5) fWs = 0.82
    else if (wsMult <= 1.0) fWs = 1.0
    else if (wsMult <= 2.0) fWs = 1.03
    else fWs = 0.98
  } else if (prim === 'memory' || prim === 'row_buffer') {
    if (wsMult <= 0.25) fWs = 0.18
    else if (wsMult <= 0.5) fWs = 0.29
    else if (wsMult <= 1.0) fWs = 0.54
    else if (wsMult <= 2.0) fWs = 0.96
    else if (wsMult <= 4.0) fWs = 1.03
    else fWs = 1.05
  } else if (prim === 'tlb') {
    if (wsMult <= 0.25) fWs = 0.16
    else if (wsMult <= 0.5) fWs = 0.34
    else if (wsMult <= 1.0) fWs = 0.64
    else if (wsMult <= 2.0) fWs = 0.95
    else if (wsMult <= 4.0) fWs = 1.05
    else fWs = 1.08
  } else if (prim === 'bus_coherency') {
    fWs = wsMult <= 0.25 ? 0.82 : wsMult <= 1.0 ? 1.0 : 0.93
  } else if (prim === 'asm_micro') {
    fWs = wsMult <= 0.25 ? 0.74 : wsMult <= 1.0 ? 1.0 : 1.04
  } else {
    fWs = wsMult <= 0.25 ? 0.36 : wsMult <= 0.5 ? 0.66 : wsMult <= 1.0 ? 0.92 : 1.02
  }

  const dNorm = Math.max(0.1, Math.min(1.0, dutyPct / 100))
  const fDuty = Math.pow(dNorm, 0.78)
  const cNorm = cores <= 1 ? 0.44 : cores === 2 ? 0.79 : Math.min(1.12, 1.0 + (cores - 3) * 0.05)

  let fMode = 1.0
  if (mode === 'write') fMode = prim === 'row_buffer' ? 0.89 : 1.0
  else if (mode === 'read_write') fMode = prim === 'tlb' || prim === 'asm_micro' ? 1.04 : 0.97
  else if (mode === 'random') fMode = prim === 'row_buffer' || prim === 'ss_ptr_chase' ? 1.03 : 0.88
  else if (mode === 'read') fMode = 0.66

  return 1.0 + basePeakDelta * fStride * fWs * fDuty * cNorm * fMode
}

const empiricalOverlay = computed(() => {
  const rows = props.measuredRows || []
  const pts: Array<{
    prim: Exclude<FocusPrimKey, 'compare_multi'>
    primShort: string
    wsMult: number
    wsKb: number
    strideB: number
    dutyPct: number
    cores: number
    mode: string
    val: number
    progName: string
    cfgLabel: string
    label: string
  }> = []
  const llc = Math.max(128, props.llcKb || 1024)
  for (const r of rows) {
    const act = (r.interferers || []).filter((c) => c.enabled)
    if (!act.length) continue
    const p0 = act[0].primitive
    if (!act.every((c) => c.primitive === p0)) continue
    if (!(p0 in PRIM_META)) continue
    const pk = p0 as Exclude<FocusPrimKey, 'compare_multi'>
    if (focusPrim.value !== 'compare_multi' && pk !== focusPrim.value) continue
    const ifVal = Number(r.if_trim || r.hwm_if || 1)
    pts.push({
      prim: pk,
      primShort: PRIM_META[pk].short,
      wsMult: act[0].working_set_kb / llc,
      wsKb: Math.round(act[0].working_set_kb),
      strideB: act[0].stride_bytes || 64,
      dutyPct: act[0].duty_pct || 100,
      cores: act.length,
      mode: act[0].access_mode || 'write',
      val: yMetric.value === 'if' ? ifVal : (ifVal - 1) * 100,
      progName: r.program_name,
      cfgLabel: r.config_label,
      label: `${r.program_name} · ${r.config_label}`,
    })
  }
  return pts.slice(0, 28)
})

// ================================================================
//  第一层（总览层）：五维参数干扰强度分布箱线图 (5-Dimension Boxplot + 锚点 ○ + 实测 ◆)
// ================================================================
function quantileOfSorted(sorted: number[], q: number): number {
  if (!sorted.length) return 0
  if (sorted.length === 1) return sorted[0]
  const pos = (sorted.length - 1) * q
  const base = Math.floor(pos)
  const rest = pos - base
  const next = sorted[Math.min(sorted.length - 1, base + 1)]
  return sorted[base] + rest * (next - sorted[base])
}

const sensitivityRanking = computed(() => {
  const targetPrims = visiblePrims.value
  const llc = Math.max(128, props.llcKb || 1024)
  const cMax = Math.max(2, Math.min(4, props.bgCores || 3))

  const calcBoxStats = (
    evaluator: (p: Exclude<FocusPrimKey, 'compare_multi'>, sp: ReturnType<typeof getPrimitiveParamSpec>) => number[],
  ) => {
    const allVals: number[] = []
    for (const p of targetPrims) {
      const sp = getPrimitiveParamSpec(p, llc)
      for (const rawIf of evaluator(p, sp)) {
        allVals.push(toDisplayVal(rawIf))
      }
    }
    const sorted = [...allVals].sort((a, b) => a - b)
    const minV = Number(quantileOfSorted(sorted, 0).toFixed(2))
    const q1V = Number(quantileOfSorted(sorted, 0.25).toFixed(2))
    const medV = Number(quantileOfSorted(sorted, 0.5).toFixed(2))
    const q3V = Number(quantileOfSorted(sorted, 0.75).toFixed(2))
    const maxV = Number(quantileOfSorted(sorted, 1).toFixed(2))
    // 去重采样点用于箱线轨道叠绘 ○
    const uniqAnchors: number[] = []
    for (const v of sorted) {
      if (!uniqAnchors.length || Math.abs(v - uniqAnchors[uniqAnchors.length - 1]) >= (yMetric.value === 'if' ? 0.04 : 4)) {
        uniqAnchors.push(v)
      }
    }
    return { minV, q1V, medV, q3V, maxV, iqr: Number((q3V - q1V).toFixed(2)), anchors: uniqAnchors }
  }

  type BoxDimRawItem = {
    key: SingleDimKey
    name: string
    shortName: string
    sweepType: 'stride_sweep' | 'ws_llc_sweep' | 'duty_sweep' | 'core_scaling' | 'mode_sweep'
    stats: ReturnType<typeof calcBoxStats>
    peakHint: string
    mechanism: string
  }

  const rawItems: BoxDimRawItem[] = [
    {
      key: 'ws',
      name: '工作集容量 (0.12× ~ 8×LLC)',
      shortName: '工作集容量',
      sweepType: 'ws_llc_sweep',
      stats: calcBoxStats((p, sp) =>
        [0.125, 0.25, 0.5, 1, 2, 4, 8].map((m) =>
          modelInterferenceIf(p, {
            wsMult: m,
            strideB: sp.strideDefault,
            dutyPct: sp.dutyDefault,
            cores: cMax,
            mode: sp.modeDefault,
          }),
        ),
      ),
      peakHint: '★ 1×~2×LLC 缓存溢出边界',
      mechanism: '决定访存驻留 L1/LLC 还是溢出穿透至 DRAM 主存控制器与多页表项',
    },
    {
      key: 'stride',
      name: '访问步长 (1B ~ 32KiB)',
      shortName: '访问步长',
      sweepType: 'stride_sweep',
      stats: calcBoxStats((p, sp) =>
        [1, 4, 8, 16, 32, 64, 256, 1024, 4096, 8192, 16384, 32768].map((st) =>
          modelInterferenceIf(p, {
            wsMult: sp.wsDefault / llc,
            strideB: st,
            dutyPct: sp.dutyDefault,
            cores: cMax,
            mode: sp.modeDefault,
          }),
        ),
      ),
      peakHint: '★ 64B行 / 4K页 / 8K跨行',
      mechanism: '控制缓存行内合并 (<64B)、逐行触达密度 (64B)、跨页密度 (4KiB) 与同 Bank 行冲突 (8~16KiB)',
    },
    {
      key: 'duty',
      name: '注入占空比 (10% ~ 100%)',
      shortName: '注入占空比',
      sweepType: 'duty_sweep',
      stats: calcBoxStats((p, sp) =>
        [10, 25, 50, 75, 90, 100].map((dt) =>
          modelInterferenceIf(p, {
            wsMult: sp.wsDefault / llc,
            strideB: sp.strideDefault,
            dutyPct: dt,
            cores: cMax,
            mode: sp.modeDefault,
          }),
        ),
      ),
      peakHint: '★ 75% 高区分 / >85% 饱和',
      mechanism: '调节共享通道占用时长；25%~75% 高区分度，>85% 逼近内存队列饱和膝点',
    },
    {
      key: 'cores',
      name: `并发干扰核数 (1C ~ ${cMax}C)`,
      shortName: '并发核数',
      sweepType: 'core_scaling',
      stats: calcBoxStats((p, sp) =>
        Array.from({ length: cMax }, (_, i) => i + 1).map((nc) =>
          modelInterferenceIf(p, {
            wsMult: sp.wsDefault / llc,
            strideB: sp.strideDefault,
            dutyPct: sp.dutyDefault,
            cores: nc,
            mode: sp.modeDefault,
          }),
        ),
      ),
      peakHint: `★ ${cMax}核并发上界`,
      mechanism: '决定并发请求占满 MSHR 缺失队列与内存控制器仲裁槽位的速度及饱和度',
    },
    {
      key: 'mode',
      name: '访存读写模式 (4种模式)',
      shortName: '读写模式',
      sweepType: 'mode_sweep',
      stats: calcBoxStats((p, sp) =>
        sp.modeOptions.map((mo) =>
          modelInterferenceIf(p, {
            wsMult: sp.wsDefault / llc,
            strideB: sp.strideDefault,
            dutyPct: sp.dutyDefault,
            cores: cMax,
            mode: mo.value,
          }),
        ),
      ),
      peakHint: '★ WRITE / RMW 脏行回写',
      mechanism: 'WRITE/RMW 置缓存脏位触发回写队列与 DRAM t_WTR 读写切换惩罚，显著高于纯 READ',
    },
  ]

  // 按最坏实时减速上界 (maxV) 与四分位宽度排序，突出 WCET 包络主控因子
  const items = [...rawItems].sort((a, b) => b.stats.maxV - a.stats.maxV || b.stats.iqr - a.stats.iqr)

  return items.map((x, idx) => ({
    ...x,
    rank: idx + 1,
    ...x.stats,
    summaryText: `P50 ${fmtY(x.stats.medV)} · 上界 ${fmtY(x.stats.maxV)}`,
  }))
})

const rankByDim = computed<Record<SingleDimKey, number>>(() => {
  const out: Record<SingleDimKey, number> = { stride: 1, ws: 2, duty: 3, cores: 4, mode: 5 }
  for (const it of sensitivityRanking.value) {
    out[it.key] = it.rank
  }
  return out
})

function onOverviewSvgMove(ev: MouseEvent, W: number, H: number) {
  const svg = ev.currentTarget as SVGSVGElement
  const rect = svg.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  ovHover.value = {
    vx: ((ev.clientX - rect.left) / rect.width) * W,
    vy: ((ev.clientY - rect.top) / rect.height) * H,
  }
}

const overviewSvgData = computed(() => {
  const W = 780
  const H = 256
  const padL = 132
  const padR = 204
  const padT = 24
  const padB = 32
  const innerW = W - padL - padR
  const innerH = H - padT - padB
  const rows = sensitivityRanking.value
  const lo = yMetric.value === 'if' ? 1.0 : 0
  let hi = yMetric.value === 'if' ? 2.2 : 120
  for (const r of rows) hi = Math.max(hi, r.maxV * 1.08)
  for (const e of empiricalOverlay.value) hi = Math.max(hi, e.val * 1.08)

  const xOf = (v: number) => padL + ((Math.max(lo, Math.min(hi, v)) - lo) / Math.max(0.1, hi - lo)) * innerW
  const rowSlot = innerH / Math.max(1, rows.length)

  const boxes = rows.map((r, i) => {
    const cy = padT + i * rowSlot + rowSlot / 2
    const bh = Math.min(18, rowSlot * 0.48)
    const empPts = empiricalOverlay.value.map((e) => ({
      cx: xOf(e.val),
      cy,
      val: e.val,
      yFmt: fmtY(e.val),
      color: PRIM_META[e.prim]?.color || '#0f172a',
      label: e.label,
      primShort: e.primShort,
      paramNote:
        r.key === 'stride'
          ? `步长=${e.strideB}B`
          : r.key === 'ws'
            ? `工作集=${e.wsKb}K`
            : r.key === 'duty'
              ? `占空比=${e.dutyPct}%`
              : r.key === 'cores'
                ? `并发=${e.cores}核`
                : `模式=${e.mode.toUpperCase()}`,
    }))
    return {
      ...r,
      cy,
      bh,
      xMin: xOf(r.minV),
      xQ1: xOf(r.q1V),
      xMed: xOf(r.medV),
      xQ3: xOf(r.q3V),
      xMax: xOf(r.maxV),
      anchorXs: r.anchors.map((v) => xOf(v)),
      empPts,
    }
  })

  const xTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => {
    const v = lo + t * (hi - lo)
    return {
      x: xOf(v),
      label: fmtY(v),
    }
  })

  let crosshair: null | {
    cx: number
    cy: number
    isMeasured: boolean
    badgeText: string
    badgeFill: string
    badgeStroke: string
    badgeColor: string
    titleLine: string
    detailLine1: string
    detailLine2: string
    boxX: number
    boxY: number
    boxW: number
    boxH: number
  } = null

  if (ovHover.value && ovHover.value.vx >= padL && ovHover.value.vx <= padL + innerW && ovHover.value.vy >= padT && ovHover.value.vy <= padT + innerH) {
    const { vx, vy } = ovHover.value
    const rIdx = Math.min(boxes.length - 1, Math.max(0, Math.floor((vy - padT) / rowSlot)))
    const row = boxes[rIdx]
    // 优先检测该行上的 ◆ 实板实测点
    let hitEmp: (typeof row.empPts)[number] | null = null
    let bestDx = 11
    for (const ep of row.empPts) {
      const d = Math.hypot(ep.cx - vx, ep.cy - vy)
      if (d <= bestDx) {
        bestDx = d
        hitEmp = ep
      }
    }
    const boxW = 224
    const boxH = 60
    const cx = hitEmp ? hitEmp.cx : vx
    const boxX = cx + 12 + boxW > W - 12 ? Math.max(padL + 4, cx - boxW - 12) : cx + 12
    const boxY = Math.min(padT + innerH - boxH - 2, Math.max(padT + 2, row.cy - boxH / 2))
    if (hitEmp) {
      crosshair = {
        cx: hitEmp.cx,
        cy: row.cy,
        isMeasured: true,
        badgeText: '◆ 实板实测值',
        badgeFill: '#dcfce7',
        badgeStroke: '#15803d',
        badgeColor: '#14532d',
        titleLine: `${row.shortName} · ${hitEmp.paramNote} → ${hitEmp.yFmt}`,
        detailLine1: `通道: ${hitEmp.primShort} · 样本: ${hitEmp.label.slice(0, 18)}`,
        detailLine2: `该维预测分位: P50=${fmtY(row.medV)} | 上界=${fmtY(row.maxV)}`,
        boxX,
        boxY,
        boxW,
        boxH,
      }
    } else {
      const curVal = lo + ((vx - padL) / innerW) * (hi - lo)
      crosshair = {
        cx: vx,
        cy: row.cy,
        isMeasured: false,
        badgeText: '● 五维分布箱线（机理采样分位）',
        badgeFill: '#f1f5f9',
        badgeStroke: '#64748b',
        badgeColor: '#334155',
        titleLine: `#${row.rank} ${row.shortName} · 游标 X = ${fmtY(curVal)}`,
        detailLine1: `Min ${fmtY(row.minV)} | Q1 ${fmtY(row.q1V)} | P50 ${fmtY(row.medV)}`,
        detailLine2: `Q3 ${fmtY(row.q3V)} | 最坏上界 Max ${fmtY(row.maxV)}`,
        boxX,
        boxY,
        boxW,
        boxH,
      }
    }
  }

  return { W, H, padL, padR, padT, padB, innerW, innerH, soloX: xOf(lo), boxes, xTicks, crosshair }
})

// ================================================================
//  通用二维十字准星辅助状态与折线像素精确插值
// ================================================================
type PieChartKey = 'stride' | 'ws' | 'duty' | 'cores_only' | 'mode_only' | 'core_mode'
type CrosshairDataKind = 'measured' | 'interpolated' | 'model_anchor'
const pieHover = ref<{ chart: PieChartKey; vx: number; vy: number } | null>(null)

interface EmpPlotDot {
  cx: number
  cy: number
  color: string
  prim: Exclude<FocusPrimKey, 'compare_multi'>
  primShort: string
  val: number
  yFmt: string
  xHeader: string
  xShort: string
  sourceNote: string
}

interface PieCrosshairPoint {
  id: string
  label: string
  yFmt: string
  cy: number
  color: string
  isPrimary: boolean
  isDiamond?: boolean
}

interface PieCrosshairData {
  dataKind: CrosshairDataKind
  statusBadge: string
  badgeFill: string
  badgeStroke: string
  badgeText: string
  subNote?: string
  cx: number
  cy: number
  xStart: number
  xEnd: number
  yTop: number
  yBot: number
  xHeader: string
  xShort: string
  yShort: string
  color: string
  xPillX: number
  yPillY: number
  boxX: number
  boxY: number
  boxW: number
  boxH: number
  points: PieCrosshairPoint[]
}

function findHoveredEmpDot(dots: EmpPlotDot[], vx: number, vy: number, radius = 13): EmpPlotDot | null {
  let best: EmpPlotDot | null = null
  let bestD2 = radius * radius
  for (const d of dots) {
    const dx = d.cx - vx
    const dy = d.cy - vy
    const d2 = dx * dx + dy * dy
    if (d2 <= bestD2) {
      bestD2 = d2
      best = d
    }
  }
  return best
}

function interpPolylineAtCx(coords: Array<{ cx: number; cy: number; val: number }>, cx: number) {
  if (!coords.length) return { val: 0, cy: 0 }
  if (cx <= coords[0].cx) return { val: coords[0].val, cy: coords[0].cy }
  const last = coords[coords.length - 1]
  if (cx >= last.cx) return { val: last.val, cy: last.cy }
  for (let i = 0; i < coords.length - 1; i++) {
    const a = coords[i]
    const b = coords[i + 1]
    if (cx >= a.cx && cx <= b.cx) {
      const t = (cx - a.cx) / Math.max(1e-6, b.cx - a.cx)
      return {
        val: a.val + t * (b.val - a.val),
        cy: a.cy + t * (b.cy - a.cy),
      }
    }
  }
  return { val: last.val, cy: last.cy }
}

function getBadgeStyle(kind: CrosshairDataKind) {
  if (kind === 'measured') {
    return {
      statusBadge: '◆ 实板实测值',
      badgeFill: '#dcfce7',
      badgeStroke: '#15803d',
      badgeText: '#14532d',
    }
  }
  if (kind === 'interpolated') {
    return {
      statusBadge: '◌ 区间插值估算（未实测）',
      badgeFill: '#fef3c7',
      badgeStroke: '#d97706',
      badgeText: '#92400e',
    }
  }
  return {
    statusBadge: '● 模型特征锚点（未实测）',
    badgeFill: '#f1f5f9',
    badgeStroke: '#64748b',
    badgeText: '#334155',
  }
}

function buildPieCrosshair(opts: {
  dataKind?: CrosshairDataKind
  subNote?: string
  cx: number
  vy: number
  xStart: number
  xEnd: number
  yTop: number
  yBot: number
  padL: number
  W: number
  padR: number
  xHeader: string
  xShort: string
  rawPts: Array<{
    id: string
    label: string
    val: number
    yFmt: string
    cy: number
    color: string
    isDiamond?: boolean
    forcePrimary?: boolean
  }>
}): PieCrosshairData | null {
  if (!opts.rawPts.length) return null
  const kind: CrosshairDataKind = opts.dataKind || 'interpolated'
  const badge = getBadgeStyle(kind)

  let best = opts.rawPts.find((p) => p.forcePrimary) || opts.rawPts[0]
  if (!opts.rawPts.some((p) => p.forcePrimary)) {
    for (const p of opts.rawPts) {
      if (Math.abs(p.cy - opts.vy) < Math.abs(best.cy - opts.vy)) {
        best = p
      }
    }
  }
  const points = opts.rawPts.map((p) => ({
    id: p.id,
    label: p.label,
    yFmt: p.yFmt,
    cy: p.cy,
    color: p.color,
    isPrimary: p.id === best.id,
    isDiamond: p.isDiamond,
  }))
  const boxW = 216
  const extraSubH = opts.subNote ? 13 : 0
  const boxH = 38 + extraSubH + points.length * 13.5
  const boxX = opts.cx + 12 + boxW > opts.W - opts.padR ? Math.max(opts.padL + 3, opts.cx - boxW - 12) : opts.cx + 12
  const boxY = Math.min(opts.yBot - boxH - 2, Math.max(opts.yTop + 2, best.cy - boxH / 2))
  const xPillW = 76
  const xPillX = Math.min(opts.xEnd - xPillW, Math.max(opts.xStart, opts.cx - xPillW / 2))
  const yPillY = Math.min(opts.yBot - 14, Math.max(opts.yTop, best.cy - 7))
  return {
    dataKind: kind,
    ...badge,
    subNote: opts.subNote,
    cx: opts.cx,
    cy: best.cy,
    xStart: opts.xStart,
    xEnd: opts.xEnd,
    yTop: opts.yTop,
    yBot: opts.yBot,
    xHeader: opts.xHeader,
    xShort: opts.xShort,
    yShort: best.yFmt,
    color: best.color,
    xPillX,
    yPillY,
    boxX,
    boxY,
    boxW,
    boxH,
    points,
  }
}

function onPieSvgMove(chart: PieChartKey, ev: MouseEvent, W: number, H: number) {
  const svg = ev.currentTarget as SVGSVGElement
  const rect = svg.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  const vx = ((ev.clientX - rect.left) / rect.width) * W
  const vy = ((ev.clientY - rect.top) / rect.height) * H
  pieHover.value = { chart, vx, vy }
}

function onPieSvgLeave(chart: PieChartKey) {
  if (pieHover.value?.chart === chart) {
    pieHover.value = null
  }
}

const chartBoxDims = computed(() =>
  viewLayout.value === 'single' ? { W: 780, H: 268 } : { W: 500, H: 212 },
)

// ================================================================
//  单参维度 1：访问步长 Stride (1B 元素级 → 64B 缓存行 → 32KiB)
// ================================================================
const STRIDE_TICKS = [
  { b: 1, label: '1B' },
  { b: 4, label: '4B' },
  { b: 8, label: '8B' },
  { b: 16, label: '16B' },
  { b: 32, label: '32B' },
  { b: 64, label: '64B行' },
  { b: 256, label: '256B' },
  { b: 1024, label: '1K' },
  { b: 4096, label: '4K页' },
  { b: 8192, label: '8K行' },
  { b: 32768, label: '32K' },
]

const strideChart = computed(() => {
  const { W, H } = chartBoxDims.value
  const padL = 50
  const padR = 18
  const padT = 22
  const padB = 34
  const innerW = W - padL - padR
  const innerH = H - padT - padB
  const llc = Math.max(128, props.llcKb || 1024)
  const cMax = Math.max(2, Math.min(4, props.bgCores || 3))

  const logMin = Math.log2(1)
  const logMax = Math.log2(32768)
  const xOfB = (b: number) => {
    const cl = Math.max(1, Math.min(32768, b))
    return padL + ((Math.log2(cl) - logMin) / (logMax - logMin)) * innerW
  }

  let hi = yMetric.value === 'if' ? 2.2 : 120
  for (const e of empiricalOverlay.value) {
    hi = Math.max(hi, e.val * 1.08)
  }
  const rawSeries = visiblePrims.value.map((pk) => {
    const sp = getPrimitiveParamSpec(pk, llc)
    const pts = STRIDE_TICKS.map((tk) => {
      const val = toDisplayVal(
        modelInterferenceIf(pk, {
          wsMult: sp.wsDefault / llc,
          strideB: tk.b,
          dutyPct: sp.dutyDefault,
          cores: cMax,
          mode: sp.modeDefault,
        }),
      )
      hi = Math.max(hi, val * 1.08)
      return {
        b: tk.b,
        label: tk.label,
        val,
        isRec: tk.b === sp.strideDefault,
        inValidRange: tk.b >= sp.strideMin && tk.b <= sp.strideMax,
      }
    })
    return { pk, meta: PRIM_META[pk], sp, pts }
  })

  const lo = yMetric.value === 'if' ? 1.0 : 0
  const yOf = (v: number) => padT + innerH - ((v - lo) / Math.max(0.1, hi - lo)) * innerH

  const series = rawSeries.map((s) => {
    const coords = s.pts.map((p) => ({ ...p, cx: xOfB(p.b), cy: yOf(p.val) }))
    const path = coords.map((c, i) => `${i === 0 ? 'M' : 'L'}${c.cx.toFixed(1)},${c.cy.toFixed(1)}`).join(' ')
    return { ...s, coords, path }
  })

  let validBand: { x: number; w: number; recX: number; recLabel: string } | null = null
  if (singleSpec.value) {
    const x1 = xOfB(singleSpec.value.strideMin)
    const x2 = xOfB(Math.min(32768, singleSpec.value.strideMax))
    validBand = {
      x: x1,
      w: Math.max(6, x2 - x1),
      recX: xOfB(singleSpec.value.strideDefault),
      recLabel: `★推荐 ${singleSpec.value.strideDefault}B`,
    }
  }

  const curX = currentCoreConfig.value ? xOfB(currentCoreConfig.value.stride_bytes || 64) : null
  const yTicks = [0, 0.33, 0.66, 1].map((r) => {
    const v = lo + r * (hi - lo)
    return { y: yOf(v), label: fmtY(v) }
  })

  const empDots: EmpPlotDot[] = empiricalOverlay.value.map((e) => {
    const xShort = e.strideB >= 1024 ? `${e.strideB / 1024}KiB` : `${e.strideB}B`
    return {
      cx: xOfB(e.strideB),
      cy: yOf(Math.min(hi, Math.max(lo, e.val))),
      color: PRIM_META[e.prim]?.color || '#0f172a',
      prim: e.prim,
      primShort: e.primShort,
      val: e.val,
      yFmt: fmtY(e.val),
      xHeader: `步长 X = ${e.strideB} B (${xShort})`,
      xShort,
      sourceNote: `样本: ${e.label.slice(0, 24)}`,
    }
  })

  const xTicks = STRIDE_TICKS.map((t) => ({ x: xOfB(t.b), label: t.label, b: t.b }))
  let crosshair: PieCrosshairData | null = null
  if (pieHover.value?.chart === 'stride') {
    const { vx, vy } = pieHover.value
    if (vx >= padL && vx <= W - padR) {
      const hitEmp = findHoveredEmpDot(empDots, vx, vy)
      if (hitEmp) {
        const modelS = series.find((s) => s.pk === hitEmp.prim) || series[0]
        const modelHit = modelS ? interpPolylineAtCx(modelS.coords, hitEmp.cx) : null
        const rawPts: Parameters<typeof buildPieCrosshair>[0]['rawPts'] = [
          {
            id: 'emp_measured',
            label: `${hitEmp.primShort} [实测]`,
            val: hitEmp.val,
            yFmt: hitEmp.yFmt,
            cy: hitEmp.cy,
            color: hitEmp.color,
            isDiamond: true,
            forcePrimary: true,
          },
        ]
        if (modelHit) {
          rawPts.push({
            id: 'emp_model_ref',
            label: `${modelS.meta.short} [预测]`,
            val: modelHit.val,
            yFmt: fmtY(modelHit.val),
            cy: modelHit.cy,
            color: '#64748b',
          })
        }
        crosshair = buildPieCrosshair({
          dataKind: 'measured',
          subNote: hitEmp.sourceNote,
          cx: hitEmp.cx,
          vy: hitEmp.cy,
          xStart: padL,
          xEnd: W - padR,
          yTop: padT,
          yBot: padT + innerH,
          padL,
          W,
          padR,
          xHeader: hitEmp.xHeader,
          xShort: hitEmp.xShort,
          rawPts,
        })
      } else {
        let cx = vx
        let snappedB: number | null = null
        for (const tk of xTicks) {
          if (Math.abs(vx - tk.x) < 6.5) {
            cx = tk.x
            snappedB = tk.b
            break
          }
        }
        const ratio = (cx - padL) / innerW
        const bVal = snappedB ?? Math.round(Math.pow(2, logMin + ratio * (logMax - logMin)))
        const xShort = bVal >= 1024 ? `${(bVal / 1024).toFixed(bVal % 1024 === 0 ? 0 : 1)}KiB` : `${bVal}B`
        const rawPts = series.map((s) => {
          const hit = interpPolylineAtCx(s.coords, cx)
          return {
            id: s.pk,
            label: s.meta.short,
            val: hit.val,
            yFmt: fmtY(hit.val),
            cy: hit.cy,
            color: s.meta.color,
          }
        })
        crosshair = buildPieCrosshair({
          dataKind: snappedB !== null ? 'model_anchor' : 'interpolated',
          cx,
          vy,
          xStart: padL,
          xEnd: W - padR,
          yTop: padT,
          yBot: padT + innerH,
          padL,
          W,
          padR,
          xHeader: `步长 X = ${bVal} B (${xShort})`,
          xShort,
          rawPts,
        })
      }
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
    xTicks,
    yTicks,
    series,
    validBand,
    curX,
    curLabel: currentCoreConfig.value ? `当前 ${currentCoreConfig.value.stride_bytes}B` : '',
    empDots,
    crosshair,
  }
})

// ================================================================
//  单参维度 2：工作集容量 Working Set (0.125× → 8× C_LLC)
// ================================================================
const WS_MULTS = [
  { m: 0.125, label: '0.12×' },
  { m: 0.25, label: '0.25×' },
  { m: 0.5, label: '0.5×' },
  { m: 1.0, label: '1×LLC' },
  { m: 2.0, label: '2×LLC' },
  { m: 4.0, label: '4×LLC' },
  { m: 8.0, label: '8×LLC' },
]

const wsChart = computed(() => {
  const { W, H } = chartBoxDims.value
  const padL = 50
  const padR = 18
  const padT = 22
  const padB = 34
  const innerW = W - padL - padR
  const innerH = H - padT - padB
  const llc = Math.max(128, props.llcKb || 1024)
  const cMax = Math.max(2, Math.min(4, props.bgCores || 3))

  const logMin = Math.log2(0.125)
  const logMax = Math.log2(8.0)
  const xOfM = (m: number) => {
    const cl = Math.max(0.125, Math.min(8.0, m))
    return padL + ((Math.log2(cl) - logMin) / (logMax - logMin)) * innerW
  }

  let hi = yMetric.value === 'if' ? 2.2 : 120
  for (const e of empiricalOverlay.value) {
    hi = Math.max(hi, e.val * 1.08)
  }
  const rawSeries = visiblePrims.value.map((pk) => {
    const sp = getPrimitiveParamSpec(pk, llc)
    const recM = sp.wsDefault / llc
    const pts = WS_MULTS.map((wm) => {
      const val = toDisplayVal(
        modelInterferenceIf(pk, {
          wsMult: wm.m,
          strideB: sp.strideDefault,
          dutyPct: sp.dutyDefault,
          cores: cMax,
          mode: sp.modeDefault,
        }),
      )
      hi = Math.max(hi, val * 1.08)
      return {
        m: wm.m,
        kb: Math.round(wm.m * llc),
        label: wm.label,
        val,
        isRec: Math.abs(Math.log2(wm.m) - Math.log2(Math.max(0.125, recM))) < 0.35,
      }
    })
    return { pk, meta: PRIM_META[pk], sp, pts }
  })

  const lo = yMetric.value === 'if' ? 1.0 : 0
  const yOf = (v: number) => padT + innerH - ((v - lo) / Math.max(0.1, hi - lo)) * innerH

  const series = rawSeries.map((s) => {
    const coords = s.pts.map((p) => ({ ...p, cx: xOfM(p.m), cy: yOf(p.val) }))
    const path = coords.map((c, i) => `${i === 0 ? 'M' : 'L'}${c.cx.toFixed(1)},${c.cy.toFixed(1)}`).join(' ')
    return { ...s, coords, path }
  })

  const llcBoundaryX = xOfM(1.0)
  const curX = currentCoreConfig.value ? xOfM(currentCoreConfig.value.working_set_kb / llc) : null
  const yTicks = [0, 0.33, 0.66, 1].map((r) => {
    const v = lo + r * (hi - lo)
    return { y: yOf(v), label: fmtY(v) }
  })

  const empDots: EmpPlotDot[] = empiricalOverlay.value.map((e) => ({
    cx: xOfM(e.wsMult),
    cy: yOf(Math.min(hi, Math.max(lo, e.val))),
    color: PRIM_META[e.prim]?.color || '#0f172a',
    prim: e.prim,
    primShort: e.primShort,
    val: e.val,
    yFmt: fmtY(e.val),
    xHeader: `工作集 X = ${e.wsKb} KiB (${e.wsMult.toFixed(2)}×)`,
    xShort: `${e.wsKb}K`,
    sourceNote: `样本: ${e.label.slice(0, 24)}`,
  }))

  const xTicks = WS_MULTS.map((w) => ({ x: xOfM(w.m), label: w.label, kb: Math.round(w.m * llc), m: w.m }))
  let crosshair: PieCrosshairData | null = null
  if (pieHover.value?.chart === 'ws') {
    const { vx, vy } = pieHover.value
    if (vx >= padL && vx <= W - padR) {
      const hitEmp = findHoveredEmpDot(empDots, vx, vy)
      if (hitEmp) {
        const modelS = series.find((s) => s.pk === hitEmp.prim) || series[0]
        const modelHit = modelS ? interpPolylineAtCx(modelS.coords, hitEmp.cx) : null
        const rawPts: Parameters<typeof buildPieCrosshair>[0]['rawPts'] = [
          {
            id: 'emp_measured',
            label: `${hitEmp.primShort} [实测]`,
            val: hitEmp.val,
            yFmt: hitEmp.yFmt,
            cy: hitEmp.cy,
            color: hitEmp.color,
            isDiamond: true,
            forcePrimary: true,
          },
        ]
        if (modelHit) {
          rawPts.push({
            id: 'emp_model_ref',
            label: `${modelS.meta.short} [预测]`,
            val: modelHit.val,
            yFmt: fmtY(modelHit.val),
            cy: modelHit.cy,
            color: '#64748b',
          })
        }
        crosshair = buildPieCrosshair({
          dataKind: 'measured',
          subNote: hitEmp.sourceNote,
          cx: hitEmp.cx,
          vy: hitEmp.cy,
          xStart: padL,
          xEnd: W - padR,
          yTop: padT,
          yBot: padT + innerH,
          padL,
          W,
          padR,
          xHeader: hitEmp.xHeader,
          xShort: hitEmp.xShort,
          rawPts,
        })
      } else {
        let cx = vx
        let snappedM: number | null = null
        for (const tk of xTicks) {
          if (Math.abs(vx - tk.x) < 6.5) {
            cx = tk.x
            snappedM = tk.m
            break
          }
        }
        const ratio = (cx - padL) / innerW
        const mult = snappedM ?? Math.pow(2, logMin + ratio * (logMax - logMin))
        const wsKb = Math.round(mult * llc)
        const rawPts = series.map((s) => {
          const hit = interpPolylineAtCx(s.coords, cx)
          return {
            id: s.pk,
            label: s.meta.short,
            val: hit.val,
            yFmt: fmtY(hit.val),
            cy: hit.cy,
            color: s.meta.color,
          }
        })
        crosshair = buildPieCrosshair({
          dataKind: snappedM !== null ? 'model_anchor' : 'interpolated',
          cx,
          vy,
          xStart: padL,
          xEnd: W - padR,
          yTop: padT,
          yBot: padT + innerH,
          padL,
          W,
          padR,
          xHeader: `工作集 X = ${wsKb} KiB (${mult.toFixed(2)}×)`,
          xShort: `${wsKb}K`,
          rawPts,
        })
      }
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
    llc,
    llcBoundaryX,
    curX,
    curLabel: currentCoreConfig.value ? `当前 ${currentCoreConfig.value.working_set_kb}K` : '',
    xTicks,
    yTicks,
    series,
    empDots,
    crosshair,
  }
})

// ================================================================
//  单参维度 3：注入占空比 Duty Cycle (10% → 100%)
// ================================================================
const DUTY_STEPS = [10, 25, 50, 75, 90, 100]

const dutyChart = computed(() => {
  const { W, H } = chartBoxDims.value
  const padL = 50
  const padR = 18
  const padT = 22
  const padB = 34
  const innerW = W - padL - padR
  const innerH = H - padT - padB
  const llc = Math.max(128, props.llcKb || 1024)
  const cMax = Math.max(2, Math.min(4, props.bgCores || 3))

  const xOfD = (d: number) => padL + ((Math.max(10, Math.min(100, d)) - 10) / 90) * innerW

  let hi = yMetric.value === 'if' ? 2.2 : 120
  for (const e of empiricalOverlay.value) {
    hi = Math.max(hi, e.val * 1.08)
  }
  const rawSeries = visiblePrims.value.map((pk) => {
    const sp = getPrimitiveParamSpec(pk, llc)
    const pts = DUTY_STEPS.map((d) => {
      const val = toDisplayVal(
        modelInterferenceIf(pk, {
          wsMult: sp.wsDefault / llc,
          strideB: sp.strideDefault,
          dutyPct: d,
          cores: cMax,
          mode: sp.modeDefault,
        }),
      )
      hi = Math.max(hi, val * 1.08)
      return { d, val, isRec: d === sp.dutyDefault }
    })
    return { pk, meta: PRIM_META[pk], sp, pts }
  })

  const lo = yMetric.value === 'if' ? 1.0 : 0
  const yOf = (v: number) => padT + innerH - ((v - lo) / Math.max(0.1, hi - lo)) * innerH

  const series = rawSeries.map((s) => {
    const coords = s.pts.map((p) => ({ ...p, cx: xOfD(p.d), cy: yOf(p.val) }))
    const path = coords.map((c, i) => `${i === 0 ? 'M' : 'L'}${c.cx.toFixed(1)},${c.cy.toFixed(1)}`).join(' ')
    return { ...s, coords, path }
  })

  const satZoneX = xOfD(85)
  const curX = currentCoreConfig.value ? xOfD(currentCoreConfig.value.duty_pct || 100) : null
  const yTicks = [0, 0.33, 0.66, 1].map((r) => {
    const v = lo + r * (hi - lo)
    return { y: yOf(v), label: fmtY(v) }
  })

  const empDots: EmpPlotDot[] = empiricalOverlay.value.map((e) => ({
    cx: xOfD(e.dutyPct),
    cy: yOf(Math.min(hi, Math.max(lo, e.val))),
    color: PRIM_META[e.prim]?.color || '#0f172a',
    prim: e.prim,
    primShort: e.primShort,
    val: e.val,
    yFmt: fmtY(e.val),
    xHeader: `占空比 X = ${e.dutyPct}%`,
    xShort: `${e.dutyPct}%`,
    sourceNote: `样本: ${e.label.slice(0, 24)}`,
  }))

  const xTicks = DUTY_STEPS.map((d) => ({ x: xOfD(d), label: `${d}%`, d }))
  let crosshair: PieCrosshairData | null = null
  if (pieHover.value?.chart === 'duty') {
    const { vx, vy } = pieHover.value
    if (vx >= padL && vx <= W - padR) {
      const hitEmp = findHoveredEmpDot(empDots, vx, vy)
      if (hitEmp) {
        const modelS = series.find((s) => s.pk === hitEmp.prim) || series[0]
        const modelHit = modelS ? interpPolylineAtCx(modelS.coords, hitEmp.cx) : null
        const rawPts: Parameters<typeof buildPieCrosshair>[0]['rawPts'] = [
          {
            id: 'emp_measured',
            label: `${hitEmp.primShort} [实测]`,
            val: hitEmp.val,
            yFmt: hitEmp.yFmt,
            cy: hitEmp.cy,
            color: hitEmp.color,
            isDiamond: true,
            forcePrimary: true,
          },
        ]
        if (modelHit) {
          rawPts.push({
            id: 'emp_model_ref',
            label: `${modelS.meta.short} [预测]`,
            val: modelHit.val,
            yFmt: fmtY(modelHit.val),
            cy: modelHit.cy,
            color: '#64748b',
          })
        }
        crosshair = buildPieCrosshair({
          dataKind: 'measured',
          subNote: hitEmp.sourceNote,
          cx: hitEmp.cx,
          vy: hitEmp.cy,
          xStart: padL,
          xEnd: W - padR,
          yTop: padT,
          yBot: padT + innerH,
          padL,
          W,
          padR,
          xHeader: hitEmp.xHeader,
          xShort: hitEmp.xShort,
          rawPts,
        })
      } else {
        let cx = vx
        let snappedD: number | null = null
        for (const tk of xTicks) {
          if (Math.abs(vx - tk.x) < 6.5) {
            cx = tk.x
            snappedD = tk.d
            break
          }
        }
        const dVal = snappedD ?? Number((10 + ((cx - padL) / innerW) * 90).toFixed(1))
        const rawPts = series.map((s) => {
          const hit = interpPolylineAtCx(s.coords, cx)
          return {
            id: s.pk,
            label: s.meta.short,
            val: hit.val,
            yFmt: fmtY(hit.val),
            cy: hit.cy,
            color: s.meta.color,
          }
        })
        crosshair = buildPieCrosshair({
          dataKind: snappedD !== null ? 'model_anchor' : 'interpolated',
          cx,
          vy,
          xStart: padL,
          xEnd: W - padR,
          yTop: padT,
          yBot: padT + innerH,
          padL,
          W,
          padR,
          xHeader: `占空比 X = ${dVal}%`,
          xShort: `${dVal}%`,
          rawPts,
        })
      }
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
    satZoneX,
    curX,
    xTicks,
    yTicks,
    series,
    empDots,
    crosshair,
  }
})

// ================================================================
//  单参维度 4（单图全宽）：并发干扰核数梯度 (1C → N核)
// ================================================================
const coresOnlyChart = computed(() => {
  const W = 780
  const H = 268
  const padL = 52
  const padR = 24
  const padT = 22
  const padB = 34
  const innerW = W - padL - padR
  const innerH = H - padT - padB
  const llc = Math.max(128, props.llcKb || 1024)
  const cMax = Math.max(2, Math.min(4, props.bgCores || 3))
  const coreCounts = Array.from({ length: cMax }, (_, i) => i + 1)

  const xOfIdx = (idx: number) =>
    coreCounts.length <= 1 ? padL + innerW / 2 : padL + 44 + (idx / (coreCounts.length - 1)) * (innerW - 88)

  let hi = yMetric.value === 'if' ? 2.2 : 120
  for (const e of empiricalOverlay.value) {
    hi = Math.max(hi, e.val * 1.08)
  }
  const rawSeries = visiblePrims.value.map((pk) => {
    const sp = getPrimitiveParamSpec(pk, llc)
    const pts = coreCounts.map((nc) => {
      const val = toDisplayVal(
        modelInterferenceIf(pk, {
          wsMult: sp.wsDefault / llc,
          strideB: sp.strideDefault,
          dutyPct: sp.dutyDefault,
          cores: nc,
          mode: sp.modeDefault,
        }),
      )
      hi = Math.max(hi, val * 1.08)
      return { nc, val }
    })
    return { pk, meta: PRIM_META[pk], pts }
  })

  const lo = yMetric.value === 'if' ? 1.0 : 0
  const yOf = (v: number) => padT + innerH - ((v - lo) / Math.max(0.1, hi - lo)) * innerH

  const series = rawSeries.map((s) => {
    const coords = s.pts.map((p, idx) => ({ ...p, cx: xOfIdx(idx), cy: yOf(p.val) }))
    const path = coords.map((c, i) => `${i === 0 ? 'M' : 'L'}${c.cx.toFixed(1)},${c.cy.toFixed(1)}`).join(' ')
    return { ...s, coords, path }
  })

  const activeCount = (props.activeInterferers || []).filter((c) => c.enabled).length
  const curIdx = coreCounts.indexOf(activeCount)
  const curX = curIdx >= 0 ? xOfIdx(curIdx) : null

  const yTicks = [0, 0.33, 0.66, 1].map((r) => {
    const v = lo + r * (hi - lo)
    return { y: yOf(v), label: fmtY(v) }
  })
  const xTicks = coreCounts.map((nc, idx) => ({ x: xOfIdx(idx), label: `${nc} 核并发`, short: `${nc}C`, nc }))

  const empDots: EmpPlotDot[] = empiricalOverlay.value
    .filter((e) => coreCounts.includes(e.cores))
    .map((e) => ({
      cx: xOfIdx(coreCounts.indexOf(e.cores)),
      cy: yOf(Math.min(hi, Math.max(lo, e.val))),
      color: PRIM_META[e.prim]?.color || '#0f172a',
      prim: e.prim,
      primShort: e.primShort,
      val: e.val,
      yFmt: fmtY(e.val),
      xHeader: `并发核数 X = ${e.cores} 核`,
      xShort: `${e.cores}C`,
      sourceNote: `样本: ${e.label.slice(0, 24)}`,
    }))

  let crosshair: PieCrosshairData | null = null
  if (pieHover.value?.chart === 'cores_only') {
    const { vx, vy } = pieHover.value
    if (vx >= padL && vx <= W - padR) {
      const hitEmp = findHoveredEmpDot(empDots, vx, vy)
      if (hitEmp) {
        const modelS = series.find((s) => s.pk === hitEmp.prim) || series[0]
        const modelHit = modelS ? interpPolylineAtCx(modelS.coords, hitEmp.cx) : null
        const rawPts: Parameters<typeof buildPieCrosshair>[0]['rawPts'] = [
          {
            id: 'emp_measured',
            label: `${hitEmp.primShort} [实测]`,
            val: hitEmp.val,
            yFmt: hitEmp.yFmt,
            cy: hitEmp.cy,
            color: hitEmp.color,
            isDiamond: true,
            forcePrimary: true,
          },
        ]
        if (modelHit) {
          rawPts.push({
            id: 'emp_model_ref',
            label: `${modelS.meta.short} [预测]`,
            val: modelHit.val,
            yFmt: fmtY(modelHit.val),
            cy: modelHit.cy,
            color: '#64748b',
          })
        }
        crosshair = buildPieCrosshair({
          dataKind: 'measured',
          subNote: hitEmp.sourceNote,
          cx: hitEmp.cx,
          vy: hitEmp.cy,
          xStart: padL,
          xEnd: W - padR,
          yTop: padT,
          yBot: padT + innerH,
          padL,
          W,
          padR,
          xHeader: hitEmp.xHeader,
          xShort: hitEmp.xShort,
          rawPts,
        })
      } else {
        let cx = vx
        let snappedTick: (typeof xTicks)[number] | null = null
        for (const tk of xTicks) {
          if (Math.abs(vx - tk.x) < 10) {
            cx = tk.x
            snappedTick = tk
            break
          }
        }
        const xSpan = Math.max(1, xTicks[xTicks.length - 1].x - xTicks[0].x)
        const estCores =
          snappedTick !== null
            ? String(snappedTick.nc)
            : (1 + Math.max(0, Math.min(1, (cx - xTicks[0].x) / xSpan)) * (coreCounts.length - 1)).toFixed(2)
        const rawPts = series.map((s) => {
          const hit = interpPolylineAtCx(s.coords, cx)
          return {
            id: s.pk,
            label: s.meta.short,
            val: hit.val,
            yFmt: fmtY(hit.val),
            cy: hit.cy,
            color: s.meta.color,
          }
        })
        crosshair = buildPieCrosshair({
          dataKind: snappedTick !== null ? 'model_anchor' : 'interpolated',
          cx,
          vy,
          xStart: padL,
          xEnd: W - padR,
          yTop: padT,
          yBot: padT + innerH,
          padL,
          W,
          padR,
          xHeader: snappedTick !== null ? `并发核数 X = ${snappedTick.nc} 核` : `核数区间 X ≈ ${estCores}C`,
          xShort: snappedTick !== null ? snappedTick.short : `~${estCores}C`,
          rawPts,
        })
      }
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
    xTicks,
    yTicks,
    series,
    curX,
    activeCount,
    empDots,
    crosshair,
  }
})

// ================================================================
//  单参维度 5（单图全宽）：访存读写模式 (WRITE / RMW / RANDOM / READ)
// ================================================================
const modeOnlyChart = computed(() => {
  const W = 780
  const H = 268
  const padL = 52
  const padR = 24
  const padT = 24
  const padB = 34
  const innerW = W - padL - padR
  const innerH = H - padT - padB
  const llc = Math.max(128, props.llcKb || 1024)
  const cMax = Math.max(2, Math.min(4, props.bgCores || 3))

  const modes = [
    { key: 'write', label: 'WRITE (纯写刷脏行)' },
    { key: 'read_write', label: 'RMW (读-改-写)' },
    { key: 'random', label: 'RANDOM (随机寻址)' },
    { key: 'read', label: 'READ (连续只读)' },
  ]

  let hi = yMetric.value === 'if' ? 2.2 : 120
  for (const e of empiricalOverlay.value) {
    hi = Math.max(hi, e.val * 1.1)
  }
  const prims = visiblePrims.value

  const rawGroups = modes.map((m) => {
    const items = prims.map((pk) => {
      const sp = getPrimitiveParamSpec(pk, llc)
      const supported = sp.modeOptions.some((o) => o.value === m.key)
      const val = supported
        ? toDisplayVal(
            modelInterferenceIf(pk, {
              wsMult: sp.wsDefault / llc,
              strideB: sp.strideDefault,
              dutyPct: sp.dutyDefault,
              cores: cMax,
              mode: m.key,
            }),
          )
        : 0
      if (supported) hi = Math.max(hi, val * 1.1)
      return {
        pk,
        meta: PRIM_META[pk],
        supported,
        isRec: m.key === sp.modeDefault,
        val,
      }
    })
    return { ...m, items }
  })

  const lo = yMetric.value === 'if' ? 1.0 : 0
  const yOf = (v: number) => padT + innerH - ((v - lo) / Math.max(0.1, hi - lo)) * innerH
  const groupSlot = innerW / modes.length

  const groups = rawGroups.map((g, gi) => {
    const gx0 = padL + gi * groupSlot
    const clusterW = Math.min(groupSlot * 0.76, prims.length * 36)
    const startX = gx0 + (groupSlot - clusterW) / 2
    const barSlot = clusterW / Math.max(1, prims.length)
    const bw = Math.min(34, Math.max(12, barSlot - 4))
    const bars = g.items.map((it, bi) => {
      const x = startX + bi * barSlot + (barSlot - bw) / 2
      const y = it.supported ? yOf(it.val) : padT + innerH
      return {
        ...it,
        x,
        y,
        w: bw,
        h: it.supported ? Math.max(2, padT + innerH - y) : 0,
        cx: x + bw / 2,
      }
    })
    return {
      ...g,
      centerX: gx0 + groupSlot / 2,
      bars,
    }
  })

  const yTicks = [0, 0.33, 0.66, 1].map((r) => {
    const v = lo + r * (hi - lo)
    return { y: yOf(v), label: fmtY(v) }
  })

  const empDots: EmpPlotDot[] = []
  for (const e of empiricalOverlay.value) {
    const grp = groups.find((g) => g.key === e.mode)
    const bar = grp?.bars.find((b) => b.pk === e.prim && b.supported)
    if (grp && bar) {
      empDots.push({
        cx: bar.cx,
        cy: yOf(Math.min(hi, Math.max(lo, e.val))),
        color: PRIM_META[e.prim]?.color || '#0f172a',
        prim: e.prim,
        primShort: e.primShort,
        val: e.val,
        yFmt: fmtY(e.val),
        xHeader: `模式 X = ${grp.key.toUpperCase()}`,
        xShort: grp.key.toUpperCase(),
        sourceNote: `样本: ${e.label.slice(0, 24)}`,
      })
    }
  }

  let crosshair: PieCrosshairData | null = null
  if (pieHover.value?.chart === 'mode_only') {
    const { vx, vy } = pieHover.value
    if (vx >= padL && vx <= W - padR && groups.length) {
      const hitEmp = findHoveredEmpDot(empDots, vx, vy)
      if (hitEmp) {
        crosshair = buildPieCrosshair({
          dataKind: 'measured',
          subNote: hitEmp.sourceNote,
          cx: hitEmp.cx,
          vy: hitEmp.cy,
          xStart: padL,
          xEnd: W - padR,
          yTop: padT,
          yBot: padT + innerH,
          padL,
          W,
          padR,
          xHeader: hitEmp.xHeader,
          xShort: hitEmp.xShort,
          rawPts: [
            {
              id: 'emp_measured',
              label: `${hitEmp.primShort} [实测]`,
              val: hitEmp.val,
              yFmt: hitEmp.yFmt,
              cy: hitEmp.cy,
              color: hitEmp.color,
              isDiamond: true,
              forcePrimary: true,
            },
          ],
        })
      } else {
        let bestG = groups[0]
        for (const g of groups) {
          if (Math.abs(vx - g.centerX) < Math.abs(vx - bestG.centerX)) bestG = g
        }
        const supportedBars = bestG.bars.filter((b) => b.supported)
        if (supportedBars.length) {
          crosshair = buildPieCrosshair({
            dataKind: 'model_anchor',
            cx: bestG.centerX,
            vy,
            xStart: padL,
            xEnd: W - padR,
            yTop: padT,
            yBot: padT + innerH,
            padL,
            W,
            padR,
            xHeader: `模式 X = ${bestG.key.toUpperCase()}`,
            xShort: bestG.key.toUpperCase(),
            rawPts: supportedBars.map((b) => ({
              id: b.pk,
              label: b.meta.short,
              val: b.val,
              yFmt: fmtY(b.val),
              cy: b.y,
              color: b.meta.color,
            })),
          })
        }
      }
    }
  }

  return { W, H, padL, padR, padT, padB, innerW, innerH, groups, yTicks, prims, empDots, crosshair }
})

// ================================================================
//  四图并排模式下的图 D：核数 & 模式联合图
// ================================================================
const coresAndModeChart = computed(() => {
  const W = 500
  const H = 212
  const padL = 46
  const padR = 14
  const padT = 22
  const padB = 34
  const innerH = H - padT - padB
  const llc = Math.max(128, props.llcKb || 1024)
  const cMax = Math.max(2, Math.min(4, props.bgCores || 3))
  const coreCounts = Array.from({ length: cMax }, (_, i) => i + 1)

  const leftW = 182
  const rightX0 = 264
  const rightW = W - padR - rightX0

  const modes = [
    { key: 'write', label: 'WRITE' },
    { key: 'read_write', label: 'RMW' },
    { key: 'random', label: 'RANDOM' },
    { key: 'read', label: 'READ' },
  ]

  let hi = yMetric.value === 'if' ? 2.2 : 120
  const rawCoreSeries = visiblePrims.value.map((pk) => {
    const sp = getPrimitiveParamSpec(pk, llc)
    const pts = coreCounts.map((nc) => {
      const val = toDisplayVal(
        modelInterferenceIf(pk, {
          wsMult: sp.wsDefault / llc,
          strideB: sp.strideDefault,
          dutyPct: sp.dutyDefault,
          cores: nc,
          mode: sp.modeDefault,
        }),
      )
      hi = Math.max(hi, val * 1.08)
      return { nc, val }
    })
    return { pk, meta: PRIM_META[pk], pts }
  })

  const modePrim: Exclude<FocusPrimKey, 'compare_multi'> =
    focusPrim.value === 'compare_multi' ? 'cache' : focusPrim.value
  const modeSpec = getPrimitiveParamSpec(modePrim, llc)
  const rawModeBars = modes.map((m) => {
    const supported = modeSpec.modeOptions.some((o) => o.value === m.key)
    const val = supported
      ? toDisplayVal(
          modelInterferenceIf(modePrim, {
            wsMult: modeSpec.wsDefault / llc,
            strideB: modeSpec.strideDefault,
            dutyPct: modeSpec.dutyDefault,
            cores: cMax,
            mode: m.key,
          }),
        )
      : 0
    if (supported) hi = Math.max(hi, val * 1.08)
    return { ...m, supported, isRec: m.key === modeSpec.modeDefault, val }
  })

  const lo = yMetric.value === 'if' ? 1.0 : 0
  const yOf = (v: number) => padT + innerH - ((v - lo) / Math.max(0.1, hi - lo)) * innerH
  const xOfCore = (idx: number) =>
    coreCounts.length <= 1 ? padL + leftW / 2 : padL + 16 + (idx / (coreCounts.length - 1)) * (leftW - 32)

  const coreSeries = rawCoreSeries.map((s) => {
    const coords = s.pts.map((p, idx) => ({ ...p, cx: xOfCore(idx), cy: yOf(p.val) }))
    const path = coords.map((c, i) => `${i === 0 ? 'M' : 'L'}${c.cx.toFixed(1)},${c.cy.toFixed(1)}`).join(' ')
    return { ...s, coords, path }
  })

  const slotW = rightW / modes.length
  const modeBars = rawModeBars.map((b, bi) => {
    const bw = Math.min(28, slotW * 0.64)
    const bx = rightX0 + bi * slotW + (slotW - bw) / 2
    const by = b.supported ? yOf(b.val) : padT + innerH
    return {
      ...b,
      x: bx,
      y: by,
      w: bw,
      h: b.supported ? Math.max(2, padT + innerH - by) : 0,
      labelX: rightX0 + bi * slotW + slotW / 2,
    }
  })

  const yTicks = [0, 0.5, 1].map((r) => {
    const v = lo + r * (hi - lo)
    return { y: yOf(v), label: fmtY(v) }
  })

  const coreTicks = coreCounts.map((nc, idx) => ({ x: xOfCore(idx), label: `${nc}C`, nc }))
  let crosshair: PieCrosshairData | null = null
  if (pieHover.value?.chart === 'core_mode') {
    const { vx, vy } = pieHover.value
    if (vx >= padL && vx <= padL + leftW) {
      let bestTick = coreTicks[0]
      for (const tk of coreTicks) {
        if (Math.abs(vx - tk.x) < Math.abs(vx - bestTick.x)) bestTick = tk
      }
      const rawPts = coreSeries.map((s) => {
        const hit = interpPolylineAtCx(s.coords, bestTick.x)
        return {
          id: s.pk,
          label: s.meta.short,
          val: hit.val,
          yFmt: fmtY(hit.val),
          cy: hit.cy,
          color: s.meta.color,
        }
      })
      crosshair = buildPieCrosshair({
        cx: bestTick.x,
        vy,
        xStart: padL,
        xEnd: padL + leftW,
        yTop: padT,
        yBot: padT + innerH,
        padL,
        W,
        padR,
        xHeader: `并发核数 X = ${bestTick.nc} 核`,
        xShort: bestTick.label,
        rawPts,
      })
    } else if (vx >= rightX0 && vx <= rightX0 + rightW && modeBars.length) {
      let bestBar = modeBars[0]
      for (const mb of modeBars) {
        if (Math.abs(vx - mb.labelX) < Math.abs(vx - bestBar.labelX)) bestBar = mb
      }
      crosshair = buildPieCrosshair({
        cx: bestBar.labelX,
        vy,
        xStart: rightX0,
        xEnd: rightX0 + rightW,
        yTop: padT,
        yBot: padT + innerH,
        padL,
        W,
        padR,
        xHeader: `访存模式 X = ${bestBar.label}`,
        xShort: bestBar.label,
        rawPts: [
          {
            id: bestBar.key,
            label: PRIM_META[modePrim].short,
            val: bestBar.val,
            yFmt: bestBar.supported ? fmtY(bestBar.val) : '不支持',
            cy: bestBar.supported ? bestBar.y : padT + innerH - 8,
            color: PRIM_META[modePrim].color,
          },
        ],
      })
    }
  }

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerH,
    leftW,
    rightX0,
    rightW,
    coreTicks,
    coreSeries,
    modePrimLabel: PRIM_META[modePrim].short,
    modePrimColor: PRIM_META[modePrim].color,
    modeBars,
    yTicks,
    crosshair,
  }
})

function drillToDim(dim: SingleDimKey) {
  viewLayout.value = 'single'
  activeDimTab.value = dim
}

function exportExplorerPng() {
  const wrap = rootWrapRef.value
  if (!wrap) return
  const svgs = Array.from(wrap.querySelectorAll('svg.pie-svg')) as SVGSVGElement[]
  if (!svgs.length) return

  const scale = 2
  if (svgs.length === 1) {
    const svgEl = svgs[0]
    const vb = (svgEl.getAttribute('viewBox') || '0 0 780 268').split(/\s+/).map(Number)
    const w = vb[2] || 780
    const h = vb[3] || 268
    const clone = svgEl.cloneNode(true) as SVGSVGElement
    clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg')
    clone.setAttribute('width', String(w))
    clone.setAttribute('height', String(h))
    const xml = new XMLSerializer().serializeToString(clone)
    const url = URL.createObjectURL(new Blob([xml], { type: 'image/svg+xml;charset=utf-8' }))
    const img = new Image()
    img.onload = () => {
      const canvas = document.createElement('canvas')
      canvas.width = w * scale
      canvas.height = h * scale
      const ctx = canvas.getContext('2d')
      if (!ctx) return
      ctx.fillStyle = '#ffffff'
      ctx.fillRect(0, 0, canvas.width, canvas.height)
      ctx.scale(scale, scale)
      ctx.drawImage(img, 0, 0)
      URL.revokeObjectURL(url)
      const a = document.createElement('a')
      a.href = canvas.toDataURL('image/png')
      a.download = `param_${activeDimTab.value}_${focusPrim.value}_${Date.now()}.png`
      a.click()
    }
    img.src = url
    return
  }

  const cellW = 500
  const cellH = 212
  const canvas = document.createElement('canvas')
  canvas.width = cellW * 2 * scale
  canvas.height = cellH * 2 * scale
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, canvas.width, canvas.height)

  let loaded = 0
  const count = Math.min(4, svgs.length)
  svgs.slice(0, count).forEach((svgEl, idx) => {
    const clone = svgEl.cloneNode(true) as SVGSVGElement
    clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg')
    clone.setAttribute('width', String(cellW))
    clone.setAttribute('height', String(cellH))
    const xml = new XMLSerializer().serializeToString(clone)
    const url = URL.createObjectURL(new Blob([xml], { type: 'image/svg+xml;charset=utf-8' }))
    const img = new Image()
    img.onload = () => {
      const gx = (idx % 2) * cellW * scale
      const gy = Math.floor(idx / 2) * cellH * scale
      ctx.save()
      ctx.scale(scale, scale)
      ctx.drawImage(img, gx / scale, gy / scale)
      ctx.restore()
      URL.revokeObjectURL(url)
      loaded++
      if (loaded === count) {
        const a = document.createElement('a')
        a.href = canvas.toDataURL('image/png')
        a.download = `param_quad_${focusPrim.value}_${Date.now()}.png`
        a.click()
      }
    }
    img.src = url
  })
}
</script>

<template>
  <div ref="rootWrapRef" class="pie-root">
    <!-- 顶部紧凑控制栏 -->
    <div class="pie-toolbar">
      <div class="pie-title-block">
        <h4>
          五维参数对共享存储干扰的影响分析
          <span
            class="rvs-info-dot"
            :data-hover-tip="`基于 C_LLC = ${llcKb} KiB 归一化建模；先由「五维总览」定位主控参数，再点击进入单维响应曲线精读拐点与实测叠绘点 (◆)。`"
          >
            说明
          </span>
        </h4>
      </div>

      <div class="pie-ctrl-right">
        <div class="metric-toggle" role="group" aria-label="纵轴指标">
          <button type="button" :class="{ active: yMetric === 'if' }" @click="yMetric = 'if'">减速比 ×</button>
          <button type="button" :class="{ active: yMetric === 'net_pct' }" @click="yMetric = 'net_pct'">净增幅 %</button>
        </div>

        <div class="metric-toggle" role="group" aria-label="图表排布模式">
          <button
            type="button"
            :class="{ active: viewLayout === 'single' }"
            @click="viewLayout = 'single'"
          >
            分层单图
          </button>
          <button
            type="button"
            :class="{ active: viewLayout === 'quad' }"
            data-hover-tip="按需并排展开四张曲线图对比"
            @click="viewLayout = 'quad'"
          >
            四图并排
          </button>
        </div>

        <button type="button" class="btn-pie-exp" @click="exportExplorerPng">导出 PNG</button>
      </div>
    </div>

    <!-- 第一级筛选：干扰类型 -->
    <div class="pie-prim-bar">
      <div class="pie-pills">
        <button
          v-for="item in primSelectorList"
          :key="item.key"
          type="button"
          class="pie-pill"
          :class="{ active: focusPrim === item.key }"
          @click="focusPrim = item.key"
        >
          {{ item.label }}
        </button>
      </div>

      <div v-if="singleSpec" class="pie-rec-banner">
        <span class="rvs-info-dot" :data-hover-tip="singleSpec.recSummaryLine">推荐参数</span>
        <button
          type="button"
          class="btn-apply-rec"
          @click="emit('apply-recommended', singleSpec.key)"
        >
          ★ 载入推荐值
        </button>
      </div>
    </div>

    <!-- 第二级图表分层导航：总览 → 单参数深钻（支持按需 📌 固定关联图对照） -->
    <div v-if="viewLayout === 'single'" class="pie-dim-hierarchy" role="tablist" aria-label="参数维度层级">
      <button
        type="button"
        class="pdh-overview-btn"
        :class="{ active: activeDimTab === 'overview' }"
        @click="activeDimTab = 'overview'"
      >
        <span class="pdh-tier-tag">总览</span>
        <span>五维分布箱线图</span>
      </button>

      <span class="pdh-arrow" aria-hidden="true">▸</span>

      <div class="pdh-dim-list">
        <div
          v-for="dm in dimTabDefs"
          :key="dm.key"
          class="pdh-dim-group"
          :class="{ active: activeDimTab === dm.key, pinned: isDimPinned(dm.key) }"
        >
          <button
            type="button"
            class="pdh-dim-btn"
            :class="{ active: activeDimTab === dm.key }"
            :data-hover-tip="`上界排名 #${rankByDim[dm.key]} · 扫描范围 ${dm.rangeTag}`"
            @click="activeDimTab = dm.key"
          >
            <span class="pdh-rank">#{{ rankByDim[dm.key] }}</span>
            <span>{{ dm.label }}</span>
          </button>
          <button
            type="button"
            class="pdh-pin-btn"
            :class="{ on: isDimPinned(dm.key) }"
            :data-hover-tip="isDimPinned(dm.key) ? '取消固定此图' : '固定此图到下方对照区'"
            @click.stop="togglePinDim(dm.key)"
          >
            {{ isDimPinned(dm.key) ? '📌' : '⊕' }}
          </button>
        </div>
      </div>

      <button
        v-if="pinnedDims.length > 0"
        type="button"
        class="btn-clear-pins"
        @click="pinnedDims = []"
      >
        清空固定 ({{ pinnedDims.length }})
      </button>
    </div>

    <!-- ==================== 默认模式：分层单图聚焦（每次仅展示 1 张清晰主图） ==================== -->
    <div v-if="viewLayout === 'single'" class="pie-single-stage">
      <!-- [层级 1 · 总览图] 五维参数干扰强度分布箱线图 (Min / Q1 / P50 / Q3 / Max + 实测 ◆) -->
      <div v-if="activeDimTab === 'overview'" class="pie-card pie-card-single">
        <div class="pc-hd">
          <div class="pc-hd-left">
            <strong>五维参数干扰分布箱线总览</strong>
            <span
              class="rvs-info-dot"
              data-hover-tip="横轴为真实减速比/净增幅（左侧虚线为 1.00× 无争用单核基线）；箱体为 [Q1, Q3] 四分位区间，深色竖线为中位数 P50，左右须线为 [Min, 最坏上界 Max]，○ 为模型采样点，◆ 为实板实测值。"
            >
              读图说明
            </span>
          </div>
          <span class="pc-drill-hint">点击任一箱线行进入单维曲线，或点 ⊕ 固定多图对照 ▸</span>
        </div>

        <div class="pc-legend">
          <span class="lg-pred-rule">▭ 四分位箱 [Q1~Q3] + P50 中位线 + [Min~Max] 须线</span>
          <span class="lg-pred-rule">○ 机理采样锚点</span>
          <span class="lg-meas-rule">◆ 实板实测值 ({{ empiricalOverlay.length }})</span>
          <span class="lg-cur">┆ 1.00× 单核无争用基线</span>
        </div>

        <svg
          :viewBox="`0 0 ${overviewSvgData.W} ${overviewSvgData.H}`"
          class="pie-svg"
          style="cursor: crosshair"
          @mousemove="onOverviewSvgMove($event, overviewSvgData.W, overviewSvgData.H)"
          @mouseleave="ovHover = null"
        >
          <rect
            :x="overviewSvgData.padL"
            :y="overviewSvgData.padT"
            :width="overviewSvgData.innerW"
            :height="overviewSvgData.innerH"
            fill="#fbfdff"
            stroke="#d4dce6"
          />
          <g v-for="(xt, xi) in overviewSvgData.xTicks" :key="'ovx-' + xi">
            <line
              :x1="xt.x"
              :y1="overviewSvgData.padT"
              :x2="xt.x"
              :y2="overviewSvgData.H - overviewSvgData.padB"
              stroke="#e6ecf2"
            />
            <text
              :x="xt.x"
              :y="overviewSvgData.H - 10"
              text-anchor="middle"
              font-size="9.5"
              fill="#526071"
              font-family="Consolas, monospace"
            >
              {{ xt.label }}
            </text>
          </g>

          <!-- 1.00× 单核基线参考线 -->
          <line
            :x1="overviewSvgData.soloX"
            :y1="overviewSvgData.padT"
            :x2="overviewSvgData.soloX"
            :y2="overviewSvgData.H - overviewSvgData.padB"
            stroke="#0f766e"
            stroke-width="1.5"
            stroke-dasharray="4 2"
          />

          <g
            v-for="b in overviewSvgData.boxes"
            :key="'ovb-' + b.key"
            class="ov-bar-row"
            style="cursor: pointer"
            @click="drillToDim(b.key)"
          >
            <rect
              x="6"
              :y="b.cy - b.bh / 2 - 5"
              :width="overviewSvgData.W - 12"
              :height="b.bh + 10"
              rx="3"
              fill="transparent"
              class="ov-hit-bg"
            />
            <rect
              x="10"
              :y="b.cy - 9"
              width="22"
              height="18"
              rx="3"
              :fill="b.rank === 1 ? '#1f5f4b' : '#334155'"
            />
            <text
              x="21"
              :y="b.cy + 3.5"
              text-anchor="middle"
              font-size="9.5"
              font-weight="700"
              fill="#ffffff"
              font-family="Consolas, monospace"
            >
              #{{ b.rank }}
            </text>
            <text
              :x="overviewSvgData.padL - 10"
              :y="b.cy + 4"
              text-anchor="end"
              font-size="11"
              font-weight="700"
              fill="#1e293b"
              font-family="Consolas, 'Microsoft YaHei', sans-serif"
            >
              {{ b.shortName }}
            </text>

            <!-- Min -> Max 须线与端帽 -->
            <line :x1="b.xMin" :y1="b.cy" :x2="b.xMax" :y2="b.cy" stroke="#475569" stroke-width="1.35" stroke-dasharray="3 2" />
            <line :x1="b.xMin" :y1="b.cy - 5.5" :x2="b.xMin" :y2="b.cy + 5.5" stroke="#475569" stroke-width="1.4" />
            <line :x1="b.xMax" :y1="b.cy - 5.5" :x2="b.xMax" :y2="b.cy + 5.5" stroke="#7f2d2a" stroke-width="1.6" />

            <!-- Q1 ~ Q3 四分位箱体 -->
            <rect
              :x="b.xQ1"
              :y="b.cy - b.bh / 2"
              :width="Math.max(4, b.xQ3 - b.xQ1)"
              :height="b.bh"
              rx="2"
              :fill="b.rank === 1 ? 'rgba(31, 111, 84, 0.17)' : 'rgba(43, 76, 126, 0.15)'"
              :stroke="b.rank === 1 ? '#1f6f54' : '#2b4c7e'"
              stroke-width="1.45"
            />
            <!-- P50 中位数线 -->
            <line
              :x1="b.xMed"
              :y1="b.cy - b.bh / 2"
              :x2="b.xMed"
              :y2="b.cy + b.bh / 2"
              stroke="#0f172a"
              stroke-width="2.2"
            />

            <!-- 离散模型采样锚点 ○ -->
            <circle
              v-for="(ax, ai) in b.anchorXs"
              :key="'ova-' + b.key + '-' + ai"
              :cx="ax"
              :cy="b.cy"
              r="2.4"
              fill="#ffffff"
              :stroke="b.rank === 1 ? '#1f6f54' : '#2b4c7e'"
              stroke-width="1.1"
              opacity="0.82"
            />

            <!-- 实板实测叠绘点 ◆ -->
            <g v-for="(ep, epi) in b.empPts" :key="'ovep-' + b.key + '-' + epi">
              <polygon
                :points="`${ep.cx},${ep.cy - 5.4} ${ep.cx + 5.4},${ep.cy} ${ep.cx},${ep.cy + 5.4} ${ep.cx - 5.4},${ep.cy}`"
                fill="#ffffff"
                opacity="0.92"
              />
              <polygon
                :points="`${ep.cx},${ep.cy - 4.3} ${ep.cx + 4.3},${ep.cy} ${ep.cx},${ep.cy + 4.3} ${ep.cx - 4.3},${ep.cy}`"
                :fill="ep.color"
                stroke="#0f172a"
                stroke-width="1.2"
              />
            </g>

            <!-- 右侧中位数与上界摘要（无 Δ） -->
            <text
              :x="overviewSvgData.W - overviewSvgData.padR + 10"
              :y="b.cy + 4"
              font-size="9.6"
              font-weight="700"
              fill="#1e293b"
              font-family="Consolas, 'Microsoft YaHei', monospace"
            >
              {{ b.summaryText }}
            </text>

            <text
              :x="overviewSvgData.W - 10"
              :y="b.cy + 4"
              text-anchor="end"
              font-size="9.8"
              font-weight="700"
              fill="#1f5f4b"
              font-family="Consolas, 'Microsoft YaHei', sans-serif"
            >
              曲线 ▸
            </text>
          </g>

          <!-- 五维箱线图悬浮准星与分位/实测浮窗 -->
          <g v-if="overviewSvgData.crosshair" style="pointer-events: none">
            <line
              :x1="overviewSvgData.crosshair.cx"
              :y1="overviewSvgData.padT"
              :x2="overviewSvgData.crosshair.cx"
              :y2="overviewSvgData.padT + overviewSvgData.innerH"
              :stroke="overviewSvgData.crosshair.isMeasured ? '#15803d' : '#475569'"
              stroke-width="1.1"
              stroke-dasharray="3 2"
            />
            <circle
              v-if="overviewSvgData.crosshair.isMeasured"
              :cx="overviewSvgData.crosshair.cx"
              :cy="overviewSvgData.crosshair.cy"
              r="7.5"
              fill="none"
              stroke="#15803d"
              stroke-width="1.6"
            />
            <rect
              :x="overviewSvgData.crosshair.boxX"
              :y="overviewSvgData.crosshair.boxY"
              :width="overviewSvgData.crosshair.boxW"
              :height="overviewSvgData.crosshair.boxH"
              rx="3"
              fill="rgba(255,255,255,0.97)"
              :stroke="overviewSvgData.crosshair.badgeStroke"
              stroke-width="1.15"
            />
            <rect
              :x="overviewSvgData.crosshair.boxX + 5"
              :y="overviewSvgData.crosshair.boxY + 4"
              :width="overviewSvgData.crosshair.boxW - 10"
              height="14.5"
              rx="2"
              :fill="overviewSvgData.crosshair.badgeFill"
              :stroke="overviewSvgData.crosshair.badgeStroke"
              stroke-width="0.8"
            />
            <text
              :x="overviewSvgData.crosshair.boxX + 9"
              :y="overviewSvgData.crosshair.boxY + 14.5"
              font-size="8.4"
              font-weight="700"
              :fill="overviewSvgData.crosshair.badgeColor"
              font-family="Consolas, 'Microsoft YaHei', sans-serif"
            >
              {{ overviewSvgData.crosshair.badgeText }}
            </text>
            <text
              :x="overviewSvgData.crosshair.boxX + 7"
              :y="overviewSvgData.crosshair.boxY + 29"
              font-size="8.9"
              font-weight="700"
              fill="#0f172a"
              font-family="Consolas, 'Microsoft YaHei', monospace"
            >
              {{ overviewSvgData.crosshair.titleLine }}
            </text>
            <text
              :x="overviewSvgData.crosshair.boxX + 7"
              :y="overviewSvgData.crosshair.boxY + 42"
              font-size="8.4"
              fill="#334155"
              font-family="Consolas, 'Microsoft YaHei', monospace"
            >
              {{ overviewSvgData.crosshair.detailLine1 }}
            </text>
            <text
              :x="overviewSvgData.crosshair.boxX + 7"
              :y="overviewSvgData.crosshair.boxY + 54"
              font-size="8.4"
              font-weight="600"
              :fill="overviewSvgData.crosshair.isMeasured ? '#166534' : '#7f2d2a'"
              font-family="Consolas, 'Microsoft YaHei', monospace"
            >
              {{ overviewSvgData.crosshair.detailLine2 }}
            </text>
          </g>
        </svg>
      </div>

      <!-- [层级 2 · 单参图 1] 访问步长 Stride (1B ~ 32KiB) -->
      <div v-else-if="activeDimTab === 'stride'" class="pie-card pie-card-single">
        <div class="pc-hd">
          <div class="pc-hd-left">
            <strong>访问步长影响曲线 (1B 元素 ~ 32KiB)</strong>
            <span
              class="rvs-info-dot"
              data-hover-tip="1B~32B 同缓存行内连续命中或写合并；★64B 逐行扫掠达峰；★4KiB 跨页触发 TLB 缺失；★8~16KiB 同 Bank 跨行冲突达峰。"
            >
              机理
            </span>
          </div>
          <div class="pc-hd-actions">
            <button
              type="button"
              class="btn-pin-card"
              :class="{ on: isDimPinned('stride') }"
              @click="togglePinDim('stride')"
            >
              {{ isDimPinned('stride') ? '📌 已固定' : '⊕ 固定对照' }}
            </button>
            <button type="button" class="btn-back-ov" @click="activeDimTab = 'overview'">← 五维总览</button>
            <button
              type="button"
              class="btn-mini-sweep"
              @click="
                emit('send-param-sweep', {
                  primitive: focusPrim === 'compare_multi' ? 'cache' : focusPrim,
                  sweepType: 'stride_sweep',
                })
              "
            >
              步长批跑
            </button>
          </div>
        </div>

        <div class="pc-legend">
          <span v-for="s in strideChart.series" :key="s.pk">
            <i class="lg-dash-swatch" :style="{ borderColor: s.meta.color }"></i>{{ s.meta.short }} (★{{ s.sp.strideDefault }}B)
          </span>
          <span class="lg-pred-rule">┄ 细虚线=机理预测</span>
          <span class="lg-meas-rule">◆ 实板实测值 ({{ strideChart.empDots.length }})</span>
          <span v-if="strideChart.validBand" class="lg-band">■ 有效区间</span>
          <span v-if="strideChart.curX !== null" class="lg-cur">┆ {{ strideChart.curLabel }}</span>
        </div>

        <svg
          :viewBox="`0 0 ${strideChart.W} ${strideChart.H}`"
          class="pie-svg"
          style="cursor: crosshair"
          @mousemove="onPieSvgMove('stride', $event, strideChart.W, strideChart.H)"
          @mouseleave="onPieSvgLeave('stride')"
        >
          <rect
            :x="strideChart.padL"
            :y="strideChart.padT"
            :width="strideChart.innerW"
            :height="strideChart.innerH"
            fill="#fbfdff"
            stroke="#cbd5e1"
          />
          <rect
            v-if="strideChart.validBand"
            :x="strideChart.validBand.x"
            :y="strideChart.padT"
            :width="strideChart.validBand.w"
            :height="strideChart.innerH"
            fill="#eaeff6"
            opacity="0.72"
          />
          <g v-for="(yt, yi) in strideChart.yTicks" :key="'sy-' + yi">
            <line :x1="strideChart.padL" :y1="yt.y" :x2="strideChart.W - strideChart.padR" :y2="yt.y" stroke="#e2e8f0" />
            <text :x="strideChart.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="10" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
          </g>
          <g v-for="xt in strideChart.xTicks" :key="'sx-' + xt.b">
            <line
              :x1="xt.x"
              :y1="strideChart.padT"
              :x2="xt.x"
              :y2="strideChart.H - strideChart.padB"
              :stroke="xt.b === 64 || xt.b === 4096 || xt.b === 8192 ? '#cbd5e1' : '#f1f5f9'"
              :stroke-dasharray="xt.b === 4096 || xt.b === 8192 ? '3 2' : 'none'"
            />
            <text
              :x="xt.x"
              :y="strideChart.H - 12"
              text-anchor="middle"
              font-size="9.5"
              :fill="xt.b === 64 || xt.b === 4096 || xt.b === 8192 ? '#0f172a' : '#64748b'"
              :font-weight="xt.b === 64 || xt.b === 4096 || xt.b === 8192 ? '700' : '500'"
              font-family="Consolas, 'Microsoft YaHei', monospace"
            >
              {{ xt.label }}
            </text>
          </g>

          <line
            v-if="strideChart.curX !== null"
            :x1="strideChart.curX"
            :y1="strideChart.padT"
            :x2="strideChart.curX"
            :y2="strideChart.H - strideChart.padB"
            stroke="#0f766e"
            stroke-width="1.6"
            stroke-dasharray="4 2"
          />

          <g v-for="s in strideChart.series" :key="'sl-' + s.pk">
            <path :d="s.path" fill="none" :stroke="s.meta.color" stroke-width="1.65" :stroke-dasharray="s.meta.dash || '4 3'" />
            <g v-for="pt in s.coords" :key="s.pk + '-' + pt.b">
              <circle
                :cx="pt.cx"
                :cy="pt.cy"
                :r="pt.isRec ? 4.9 : 2.9"
                :fill="pt.isRec ? '#fef3c7' : '#ffffff'"
                :stroke="pt.inValidRange ? s.meta.color : '#94a3b8'"
                :stroke-width="pt.isRec ? 2.1 : 1.4"
              />
              <text
                v-if="pt.isRec"
                :x="pt.cx"
                :y="Math.max(strideChart.padT + 11, pt.cy - 8)"
                text-anchor="middle"
                font-size="9.2"
                font-weight="700"
                :fill="s.meta.color"
                font-family="Consolas, 'Microsoft YaHei', sans-serif"
              >
                ★{{ pt.b >= 1024 ? `${pt.b / 1024}K` : `${pt.b}B` }}
              </text>
            </g>
          </g>

          <g v-for="(ed, ei) in strideChart.empDots" :key="'sed-' + ei">
            <polygon
              :points="`${ed.cx},${ed.cy - 7} ${ed.cx + 7},${ed.cy} ${ed.cx},${ed.cy + 7} ${ed.cx - 7},${ed.cy}`"
              fill="#ffffff"
              opacity="0.92"
            />
            <polygon
              :points="`${ed.cx},${ed.cy - 5.6} ${ed.cx + 5.6},${ed.cy} ${ed.cx},${ed.cy + 5.6} ${ed.cx - 5.6},${ed.cy}`"
              :fill="ed.color"
              stroke="#0f172a"
              stroke-width="1.4"
            />
          </g>

          <g v-if="strideChart.crosshair" style="pointer-events: none">
            <line :x1="strideChart.crosshair.cx" :y1="strideChart.crosshair.yTop" :x2="strideChart.crosshair.cx" :y2="strideChart.crosshair.yBot" :stroke="strideChart.crosshair.dataKind === 'measured' ? '#15803d' : '#334155'" stroke-width="1.15" stroke-dasharray="3 2" />
            <line :x1="strideChart.crosshair.xStart" :y1="strideChart.crosshair.cy" :x2="strideChart.crosshair.xEnd" :y2="strideChart.crosshair.cy" :stroke="strideChart.crosshair.dataKind === 'measured' ? '#15803d' : strideChart.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
            <circle
              v-if="strideChart.crosshair.dataKind === 'measured'"
              :cx="strideChart.crosshair.cx"
              :cy="strideChart.crosshair.cy"
              r="9"
              fill="none"
              stroke="#15803d"
              stroke-width="1.7"
            />
            <template v-else>
              <g v-for="pt in strideChart.crosshair.points" :key="'sch-pt-' + pt.id">
                <circle v-if="pt.isPrimary" :cx="strideChart.crosshair.cx" :cy="pt.cy" r="5.2" fill="rgba(255,255,255,0.88)" :stroke="pt.color" stroke-width="1.5" />
                <circle :cx="strideChart.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 3.2 : 2.6" :fill="pt.color" stroke="#ffffff" stroke-width="0.9" />
              </g>
            </template>
            <rect :x="strideChart.crosshair.xPillX" :y="strideChart.crosshair.yBot + 2" width="76" height="14" rx="2" :fill="strideChart.crosshair.dataKind === 'measured' ? '#14532d' : '#1e293b'" />
            <text :x="strideChart.crosshair.xPillX + 38" :y="strideChart.crosshair.yBot + 12" text-anchor="middle" font-size="8.6" font-weight="700" fill="#f8fafc" font-family="Consolas, monospace">X={{ strideChart.crosshair.xShort }}</text>
            <rect x="2" :y="strideChart.crosshair.yPillY" :width="strideChart.padL - 4" height="14" rx="2" :fill="strideChart.crosshair.dataKind === 'measured' ? '#15803d' : strideChart.crosshair.color" />
            <text :x="2 + (strideChart.padL - 4) / 2" :y="strideChart.crosshair.yPillY + 10" text-anchor="middle" font-size="8.4" font-weight="700" fill="#ffffff" font-family="Consolas, monospace">{{ strideChart.crosshair.yShort }}</text>
            <rect :x="strideChart.crosshair.boxX" :y="strideChart.crosshair.boxY" :width="strideChart.crosshair.boxW" :height="strideChart.crosshair.boxH" rx="3" fill="rgba(255,255,255,0.97)" :stroke="strideChart.crosshair.badgeStroke" stroke-width="1.15" />
            <rect :x="strideChart.crosshair.boxX + 5" :y="strideChart.crosshair.boxY + 4.5" :width="strideChart.crosshair.boxW - 10" height="15" rx="2.5" :fill="strideChart.crosshair.badgeFill" :stroke="strideChart.crosshair.badgeStroke" stroke-width="0.85" />
            <text :x="strideChart.crosshair.boxX + 10" :y="strideChart.crosshair.boxY + 15" font-size="8.6" font-weight="700" :fill="strideChart.crosshair.badgeText" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ strideChart.crosshair.statusBadge }}</text>
            <text :x="strideChart.crosshair.boxX + 7" :y="strideChart.crosshair.boxY + 30" font-size="9" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">{{ strideChart.crosshair.xHeader }}</text>
            <text v-if="strideChart.crosshair.subNote" :x="strideChart.crosshair.boxX + 7" :y="strideChart.crosshair.boxY + 42.5" font-size="8.2" font-weight="600" fill="#166534" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ strideChart.crosshair.subNote }}</text>
            <g v-for="(pt, pi) in strideChart.crosshair.points" :key="'sch-r-' + pt.id">
              <polygon
                v-if="pt.isDiamond"
                :points="`${strideChart.crosshair.boxX + 10},${strideChart.crosshair.boxY + (strideChart.crosshair.subNote ? 49 : 36) - 1 + pi * 13.5} ${strideChart.crosshair.boxX + 14},${strideChart.crosshair.boxY + (strideChart.crosshair.subNote ? 49 : 36) + 3 + pi * 13.5} ${strideChart.crosshair.boxX + 10},${strideChart.crosshair.boxY + (strideChart.crosshair.subNote ? 49 : 36) + 7 + pi * 13.5} ${strideChart.crosshair.boxX + 6},${strideChart.crosshair.boxY + (strideChart.crosshair.subNote ? 49 : 36) + 3 + pi * 13.5}`"
                :fill="pt.color"
                stroke="#0f172a"
                stroke-width="0.9"
              />
              <rect v-else :x="strideChart.crosshair.boxX + 7" :y="strideChart.crosshair.boxY + (strideChart.crosshair.subNote ? 49 : 36) + pi * 13.5" width="6" height="6" rx="1" :fill="pt.color" />
              <text :x="strideChart.crosshair.boxX + 17" :y="strideChart.crosshair.boxY + (strideChart.crosshair.subNote ? 49 : 36) + 6 + pi * 13.5" font-size="8.7" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? (pt.isDiamond ? '#14532d' : pt.color) : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
            </g>
          </g>
        </svg>
      </div>

      <!-- [层级 2 · 单参图 2] 工作集容量 Working Set (0.12× ~ 8×C_LLC) -->
      <div v-else-if="activeDimTab === 'ws'" class="pie-card pie-card-single">
        <div class="pc-hd">
          <div class="pc-hd-left">
            <strong>工作集容量影响曲线 (0.12× ~ 8×C_LLC)</strong>
            <span
              class="rvs-info-dot"
              :data-hover-tip="`红色虚线为 1×C_LLC = ${llcKb} KiB 末级共享缓存边界；跨越 1×~2×C_LLC 后流量溢出至主存 DRAM 控制器，延时显著阶跃。`"
            >
              机理
            </span>
          </div>
          <div class="pc-hd-actions">
            <button
              type="button"
              class="btn-pin-card"
              :class="{ on: isDimPinned('ws') }"
              @click="togglePinDim('ws')"
            >
              {{ isDimPinned('ws') ? '📌 已固定' : '⊕ 固定对照' }}
            </button>
            <button type="button" class="btn-back-ov" @click="activeDimTab = 'overview'">← 五维总览</button>
            <button
              type="button"
              class="btn-mini-sweep"
              @click="
                emit('send-param-sweep', {
                  primitive: focusPrim === 'compare_multi' ? 'memory' : focusPrim,
                  sweepType: 'ws_llc_sweep',
                })
              "
            >
              工作集批跑
            </button>
          </div>
        </div>

        <div class="pc-legend">
          <span v-for="s in wsChart.series" :key="s.pk">
            <i class="lg-dash-swatch" :style="{ borderColor: s.meta.color }"></i>{{ s.meta.short }} (★{{ s.sp.wsDefault }}K)
          </span>
          <span class="lg-pred-rule">┄ 细虚线=机理预测</span>
          <span class="lg-meas-rule">◆ 实板实测值 ({{ wsChart.empDots.length }})</span>
          <span class="lg-llc">┆ 1×C_LLC ({{ llcKb }}KiB)</span>
          <span v-if="wsChart.curX !== null" class="lg-cur">┆ {{ wsChart.curLabel }}</span>
        </div>

        <svg
          :viewBox="`0 0 ${wsChart.W} ${wsChart.H}`"
          class="pie-svg"
          style="cursor: crosshair"
          @mousemove="onPieSvgMove('ws', $event, wsChart.W, wsChart.H)"
          @mouseleave="onPieSvgLeave('ws')"
        >
          <rect :x="wsChart.padL" :y="wsChart.padT" :width="wsChart.innerW" :height="wsChart.innerH" fill="#fbfdff" stroke="#cbd5e1" />
          <g v-for="(yt, yi) in wsChart.yTicks" :key="'wy-' + yi">
            <line :x1="wsChart.padL" :y1="yt.y" :x2="wsChart.W - wsChart.padR" :y2="yt.y" stroke="#e2e8f0" />
            <text :x="wsChart.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="10" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
          </g>
          <g v-for="xt in wsChart.xTicks" :key="'wx-' + xt.label">
            <line :x1="xt.x" :y1="wsChart.padT" :x2="xt.x" :y2="wsChart.H - wsChart.padB" stroke="#f1f5f9" />
            <text :x="xt.x" :y="wsChart.H - 16" text-anchor="middle" font-size="9.5" fill="#1e293b" font-weight="600" font-family="Consolas, monospace">{{ xt.label }}</text>
            <text :x="xt.x" :y="wsChart.H - 4" text-anchor="middle" font-size="8.6" fill="#64748b" font-family="Consolas, monospace">{{ xt.kb }}K</text>
          </g>

          <line :x1="wsChart.llcBoundaryX" :y1="wsChart.padT" :x2="wsChart.llcBoundaryX" :y2="wsChart.H - wsChart.padB" stroke="#7f3b36" stroke-width="1.5" stroke-dasharray="4 3" />
          <text :x="wsChart.llcBoundaryX + 6" :y="wsChart.padT + 13" font-size="9.2" font-weight="700" fill="#7f3b36" font-family="Consolas, 'Microsoft YaHei', sans-serif">
            1×C_LLC ({{ wsChart.llc }}KiB) → 溢出至 DRAM
          </text>

          <line
            v-if="wsChart.curX !== null"
            :x1="wsChart.curX"
            :y1="wsChart.padT"
            :x2="wsChart.curX"
            :y2="wsChart.H - wsChart.padB"
            stroke="#0f766e"
            stroke-width="1.6"
            stroke-dasharray="4 2"
          />

          <g v-for="s in wsChart.series" :key="'wl-' + s.pk">
            <path :d="s.path" fill="none" :stroke="s.meta.color" stroke-width="1.65" :stroke-dasharray="s.meta.dash || '4 3'" />
            <circle
              v-for="pt in s.coords"
              :key="s.pk + '-w-' + pt.m"
              :cx="pt.cx"
              :cy="pt.cy"
              :r="pt.isRec ? 4.9 : 2.9"
              :fill="pt.isRec ? '#fef3c7' : '#ffffff'"
              :stroke="s.meta.color"
              :stroke-width="pt.isRec ? 2.1 : 1.4"
            />
          </g>

          <g v-for="(ed, ei) in wsChart.empDots" :key="'wed-' + ei">
            <polygon
              :points="`${ed.cx},${ed.cy - 7} ${ed.cx + 7},${ed.cy} ${ed.cx},${ed.cy + 7} ${ed.cx - 7},${ed.cy}`"
              fill="#ffffff"
              opacity="0.92"
            />
            <polygon
              :points="`${ed.cx},${ed.cy - 5.6} ${ed.cx + 5.6},${ed.cy} ${ed.cx},${ed.cy + 5.6} ${ed.cx - 5.6},${ed.cy}`"
              :fill="ed.color"
              stroke="#0f172a"
              stroke-width="1.4"
            />
          </g>

          <g v-if="wsChart.crosshair" style="pointer-events: none">
            <line :x1="wsChart.crosshair.cx" :y1="wsChart.crosshair.yTop" :x2="wsChart.crosshair.cx" :y2="wsChart.crosshair.yBot" :stroke="wsChart.crosshair.dataKind === 'measured' ? '#15803d' : '#334155'" stroke-width="1.15" stroke-dasharray="3 2" />
            <line :x1="wsChart.crosshair.xStart" :y1="wsChart.crosshair.cy" :x2="wsChart.crosshair.xEnd" :y2="wsChart.crosshair.cy" :stroke="wsChart.crosshair.dataKind === 'measured' ? '#15803d' : wsChart.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
            <circle
              v-if="wsChart.crosshair.dataKind === 'measured'"
              :cx="wsChart.crosshair.cx"
              :cy="wsChart.crosshair.cy"
              r="9"
              fill="none"
              stroke="#15803d"
              stroke-width="1.7"
            />
            <template v-else>
              <g v-for="pt in wsChart.crosshair.points" :key="'wch-pt-' + pt.id">
                <circle v-if="pt.isPrimary" :cx="wsChart.crosshair.cx" :cy="pt.cy" r="5.2" fill="rgba(255,255,255,0.88)" :stroke="pt.color" stroke-width="1.5" />
                <circle :cx="wsChart.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 3.2 : 2.6" :fill="pt.color" stroke="#ffffff" stroke-width="0.9" />
              </g>
            </template>
            <rect :x="wsChart.crosshair.xPillX" :y="wsChart.crosshair.yBot + 2" width="76" height="14" rx="2" :fill="wsChart.crosshair.dataKind === 'measured' ? '#14532d' : '#1e293b'" />
            <text :x="wsChart.crosshair.xPillX + 38" :y="wsChart.crosshair.yBot + 12" text-anchor="middle" font-size="8.6" font-weight="700" fill="#f8fafc" font-family="Consolas, monospace">X={{ wsChart.crosshair.xShort }}</text>
            <rect x="2" :y="wsChart.crosshair.yPillY" :width="wsChart.padL - 4" height="14" rx="2" :fill="wsChart.crosshair.dataKind === 'measured' ? '#15803d' : wsChart.crosshair.color" />
            <text :x="2 + (wsChart.padL - 4) / 2" :y="wsChart.crosshair.yPillY + 10" text-anchor="middle" font-size="8.4" font-weight="700" fill="#ffffff" font-family="Consolas, monospace">{{ wsChart.crosshair.yShort }}</text>
            <rect :x="wsChart.crosshair.boxX" :y="wsChart.crosshair.boxY" :width="wsChart.crosshair.boxW" :height="wsChart.crosshair.boxH" rx="3" fill="rgba(255,255,255,0.97)" :stroke="wsChart.crosshair.badgeStroke" stroke-width="1.15" />
            <rect :x="wsChart.crosshair.boxX + 5" :y="wsChart.crosshair.boxY + 4.5" :width="wsChart.crosshair.boxW - 10" height="15" rx="2.5" :fill="wsChart.crosshair.badgeFill" :stroke="wsChart.crosshair.badgeStroke" stroke-width="0.85" />
            <text :x="wsChart.crosshair.boxX + 10" :y="wsChart.crosshair.boxY + 15" font-size="8.6" font-weight="700" :fill="wsChart.crosshair.badgeText" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ wsChart.crosshair.statusBadge }}</text>
            <text :x="wsChart.crosshair.boxX + 7" :y="wsChart.crosshair.boxY + 30" font-size="9" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">{{ wsChart.crosshair.xHeader }}</text>
            <text v-if="wsChart.crosshair.subNote" :x="wsChart.crosshair.boxX + 7" :y="wsChart.crosshair.boxY + 42.5" font-size="8.2" font-weight="600" fill="#166534" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ wsChart.crosshair.subNote }}</text>
            <g v-for="(pt, pi) in wsChart.crosshair.points" :key="'wch-r-' + pt.id">
              <polygon
                v-if="pt.isDiamond"
                :points="`${wsChart.crosshair.boxX + 10},${wsChart.crosshair.boxY + (wsChart.crosshair.subNote ? 49 : 36) - 1 + pi * 13.5} ${wsChart.crosshair.boxX + 14},${wsChart.crosshair.boxY + (wsChart.crosshair.subNote ? 49 : 36) + 3 + pi * 13.5} ${wsChart.crosshair.boxX + 10},${wsChart.crosshair.boxY + (wsChart.crosshair.subNote ? 49 : 36) + 7 + pi * 13.5} ${wsChart.crosshair.boxX + 6},${wsChart.crosshair.boxY + (wsChart.crosshair.subNote ? 49 : 36) + 3 + pi * 13.5}`"
                :fill="pt.color"
                stroke="#0f172a"
                stroke-width="0.9"
              />
              <rect v-else :x="wsChart.crosshair.boxX + 7" :y="wsChart.crosshair.boxY + (wsChart.crosshair.subNote ? 49 : 36) + pi * 13.5" width="6" height="6" rx="1" :fill="pt.color" />
              <text :x="wsChart.crosshair.boxX + 17" :y="wsChart.crosshair.boxY + (wsChart.crosshair.subNote ? 49 : 36) + 6 + pi * 13.5" font-size="8.7" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? (pt.isDiamond ? '#14532d' : pt.color) : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
            </g>
          </g>
        </svg>
      </div>

      <!-- [层级 2 · 单参图 3] 注入占空比 Duty (10% ~ 100%) -->
      <div v-else-if="activeDimTab === 'duty'" class="pie-card pie-card-single">
        <div class="pc-hd">
          <div class="pc-hd-left">
            <strong>注入占空比影响曲线 (10% ~ 100%)</strong>
            <span
              class="rvs-info-dot"
              data-hover-tip="25%~75% 呈近似线性高区分度响应；>85% 进入内存控制器队列饱和区，不同通道差异易被总线排队掩蔽。"
            >
              机理
            </span>
          </div>
          <div class="pc-hd-actions">
            <button
              type="button"
              class="btn-pin-card"
              :class="{ on: isDimPinned('duty') }"
              @click="togglePinDim('duty')"
            >
              {{ isDimPinned('duty') ? '📌 已固定' : '⊕ 固定对照' }}
            </button>
            <button type="button" class="btn-back-ov" @click="activeDimTab = 'overview'">← 五维总览</button>
            <button
              type="button"
              class="btn-mini-sweep"
              @click="
                emit('send-param-sweep', {
                  primitive: focusPrim === 'compare_multi' ? 'tim_duty_mixer' : focusPrim,
                  sweepType: 'duty_sweep',
                })
              "
            >
              占空比批跑
            </button>
          </div>
        </div>

        <div class="pc-legend">
          <span v-for="s in dutyChart.series" :key="s.pk">
            <i class="lg-dash-swatch" :style="{ borderColor: s.meta.color }"></i>{{ s.meta.short }} (★{{ s.sp.dutyDefault }}%)
          </span>
          <span class="lg-pred-rule">┄ 细虚线=机理预测</span>
          <span class="lg-meas-rule">◆ 实板实测值 ({{ dutyChart.empDots.length }})</span>
          <span class="lg-sat">■ &gt;85% 饱和区</span>
        </div>

        <svg
          :viewBox="`0 0 ${dutyChart.W} ${dutyChart.H}`"
          class="pie-svg"
          style="cursor: crosshair"
          @mousemove="onPieSvgMove('duty', $event, dutyChart.W, dutyChart.H)"
          @mouseleave="onPieSvgLeave('duty')"
        >
          <rect :x="dutyChart.padL" :y="dutyChart.padT" :width="dutyChart.innerW" :height="dutyChart.innerH" fill="#fbfdff" stroke="#cbd5e1" />
          <rect
            :x="dutyChart.satZoneX"
            :y="dutyChart.padT"
            :width="dutyChart.W - dutyChart.padR - dutyChart.satZoneX"
            :height="dutyChart.innerH"
            fill="#f3efe6"
            opacity="0.76"
          />
          <text :x="dutyChart.satZoneX + 6" :y="dutyChart.padT + 13" font-size="9" font-weight="700" fill="#6e522c" font-family="Consolas, 'Microsoft YaHei', sans-serif">
            &gt;85% 饱和区
          </text>

          <g v-for="(yt, yi) in dutyChart.yTicks" :key="'dy-' + yi">
            <line :x1="dutyChart.padL" :y1="yt.y" :x2="dutyChart.W - dutyChart.padR" :y2="yt.y" stroke="#e2e8f0" />
            <text :x="dutyChart.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="10" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
          </g>
          <g v-for="xt in dutyChart.xTicks" :key="'dx-' + xt.label">
            <line :x1="xt.x" :y1="dutyChart.padT" :x2="xt.x" :y2="dutyChart.H - dutyChart.padB" stroke="#f1f5f9" />
            <text :x="xt.x" :y="dutyChart.H - 12" text-anchor="middle" font-size="9.5" fill="#334155" font-weight="600" font-family="Consolas, monospace">{{ xt.label }}</text>
          </g>

          <line
            v-if="dutyChart.curX !== null"
            :x1="dutyChart.curX"
            :y1="dutyChart.padT"
            :x2="dutyChart.curX"
            :y2="dutyChart.H - dutyChart.padB"
            stroke="#0f766e"
            stroke-width="1.6"
            stroke-dasharray="4 2"
          />

          <g v-for="s in dutyChart.series" :key="'dl-' + s.pk">
            <path :d="s.path" fill="none" :stroke="s.meta.color" stroke-width="1.65" :stroke-dasharray="s.meta.dash || '4 3'" />
            <circle
              v-for="pt in s.coords"
              :key="s.pk + '-d-' + pt.d"
              :cx="pt.cx"
              :cy="pt.cy"
              :r="pt.isRec ? 4.9 : 2.9"
              :fill="pt.isRec ? '#fef3c7' : '#ffffff'"
              :stroke="s.meta.color"
              :stroke-width="pt.isRec ? 2.1 : 1.4"
            />
          </g>

          <g v-for="(ed, ei) in dutyChart.empDots" :key="'ded-' + ei">
            <polygon
              :points="`${ed.cx},${ed.cy - 7} ${ed.cx + 7},${ed.cy} ${ed.cx},${ed.cy + 7} ${ed.cx - 7},${ed.cy}`"
              fill="#ffffff"
              opacity="0.92"
            />
            <polygon
              :points="`${ed.cx},${ed.cy - 5.6} ${ed.cx + 5.6},${ed.cy} ${ed.cx},${ed.cy + 5.6} ${ed.cx - 5.6},${ed.cy}`"
              :fill="ed.color"
              stroke="#0f172a"
              stroke-width="1.4"
            />
          </g>

          <g v-if="dutyChart.crosshair" style="pointer-events: none">
            <line :x1="dutyChart.crosshair.cx" :y1="dutyChart.crosshair.yTop" :x2="dutyChart.crosshair.cx" :y2="dutyChart.crosshair.yBot" :stroke="dutyChart.crosshair.dataKind === 'measured' ? '#15803d' : '#334155'" stroke-width="1.15" stroke-dasharray="3 2" />
            <line :x1="dutyChart.crosshair.xStart" :y1="dutyChart.crosshair.cy" :x2="dutyChart.crosshair.xEnd" :y2="dutyChart.crosshair.cy" :stroke="dutyChart.crosshair.dataKind === 'measured' ? '#15803d' : dutyChart.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
            <circle
              v-if="dutyChart.crosshair.dataKind === 'measured'"
              :cx="dutyChart.crosshair.cx"
              :cy="dutyChart.crosshair.cy"
              r="9"
              fill="none"
              stroke="#15803d"
              stroke-width="1.7"
            />
            <template v-else>
              <g v-for="pt in dutyChart.crosshair.points" :key="'dch-pt-' + pt.id">
                <circle v-if="pt.isPrimary" :cx="dutyChart.crosshair.cx" :cy="pt.cy" r="5.2" fill="rgba(255,255,255,0.88)" :stroke="pt.color" stroke-width="1.5" />
                <circle :cx="dutyChart.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 3.2 : 2.6" :fill="pt.color" stroke="#ffffff" stroke-width="0.9" />
              </g>
            </template>
            <rect :x="dutyChart.crosshair.xPillX" :y="dutyChart.crosshair.yBot + 2" width="76" height="14" rx="2" :fill="dutyChart.crosshair.dataKind === 'measured' ? '#14532d' : '#1e293b'" />
            <text :x="dutyChart.crosshair.xPillX + 38" :y="dutyChart.crosshair.yBot + 12" text-anchor="middle" font-size="8.6" font-weight="700" fill="#f8fafc" font-family="Consolas, monospace">X={{ dutyChart.crosshair.xShort }}</text>
            <rect x="2" :y="dutyChart.crosshair.yPillY" :width="dutyChart.padL - 4" height="14" rx="2" :fill="dutyChart.crosshair.dataKind === 'measured' ? '#15803d' : dutyChart.crosshair.color" />
            <text :x="2 + (dutyChart.padL - 4) / 2" :y="dutyChart.crosshair.yPillY + 10" text-anchor="middle" font-size="8.4" font-weight="700" fill="#ffffff" font-family="Consolas, monospace">{{ dutyChart.crosshair.yShort }}</text>
            <rect :x="dutyChart.crosshair.boxX" :y="dutyChart.crosshair.boxY" :width="dutyChart.crosshair.boxW" :height="dutyChart.crosshair.boxH" rx="3" fill="rgba(255,255,255,0.97)" :stroke="dutyChart.crosshair.badgeStroke" stroke-width="1.15" />
            <rect :x="dutyChart.crosshair.boxX + 5" :y="dutyChart.crosshair.boxY + 4.5" :width="dutyChart.crosshair.boxW - 10" height="15" rx="2.5" :fill="dutyChart.crosshair.badgeFill" :stroke="dutyChart.crosshair.badgeStroke" stroke-width="0.85" />
            <text :x="dutyChart.crosshair.boxX + 10" :y="dutyChart.crosshair.boxY + 15" font-size="8.6" font-weight="700" :fill="dutyChart.crosshair.badgeText" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ dutyChart.crosshair.statusBadge }}</text>
            <text :x="dutyChart.crosshair.boxX + 7" :y="dutyChart.crosshair.boxY + 30" font-size="9" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">{{ dutyChart.crosshair.xHeader }}</text>
            <text v-if="dutyChart.crosshair.subNote" :x="dutyChart.crosshair.boxX + 7" :y="dutyChart.crosshair.boxY + 42.5" font-size="8.2" font-weight="600" fill="#166534" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ dutyChart.crosshair.subNote }}</text>
            <g v-for="(pt, pi) in dutyChart.crosshair.points" :key="'dch-r-' + pt.id">
              <polygon
                v-if="pt.isDiamond"
                :points="`${dutyChart.crosshair.boxX + 10},${dutyChart.crosshair.boxY + (dutyChart.crosshair.subNote ? 49 : 36) - 1 + pi * 13.5} ${dutyChart.crosshair.boxX + 14},${dutyChart.crosshair.boxY + (dutyChart.crosshair.subNote ? 49 : 36) + 3 + pi * 13.5} ${dutyChart.crosshair.boxX + 10},${dutyChart.crosshair.boxY + (dutyChart.crosshair.subNote ? 49 : 36) + 7 + pi * 13.5} ${dutyChart.crosshair.boxX + 6},${dutyChart.crosshair.boxY + (dutyChart.crosshair.subNote ? 49 : 36) + 3 + pi * 13.5}`"
                :fill="pt.color"
                stroke="#0f172a"
                stroke-width="0.9"
              />
              <rect v-else :x="dutyChart.crosshair.boxX + 7" :y="dutyChart.crosshair.boxY + (dutyChart.crosshair.subNote ? 49 : 36) + pi * 13.5" width="6" height="6" rx="1" :fill="pt.color" />
              <text :x="dutyChart.crosshair.boxX + 17" :y="dutyChart.crosshair.boxY + (dutyChart.crosshair.subNote ? 49 : 36) + 6 + pi * 13.5" font-size="8.7" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? (pt.isDiamond ? '#14532d' : pt.color) : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
            </g>
          </g>
        </svg>
      </div>

      <!-- [层级 2 · 单参图 4] 并发干扰核数 (1C ~ N核) 独立全宽图 -->
      <div v-else-if="activeDimTab === 'cores'" class="pie-card pie-card-single">
        <div class="pc-hd">
          <div class="pc-hd-left">
            <strong>并发干扰核数扩展曲线 (1 核 ~ {{ Math.max(2, bgCores) }} 核)</strong>
            <span
              class="rvs-info-dot"
              data-hover-tip="随后台施压核数增加，并发缺失请求加速填满共享 LLC MSHR 队列与 DRAM 控制器仲裁槽位，边际斜率反映带宽饱和度。"
            >
              机理
            </span>
          </div>
          <div class="pc-hd-actions">
            <button
              type="button"
              class="btn-pin-card"
              :class="{ on: isDimPinned('cores') }"
              @click="togglePinDim('cores')"
            >
              {{ isDimPinned('cores') ? '📌 已固定' : '⊕ 固定对照' }}
            </button>
            <button type="button" class="btn-back-ov" @click="activeDimTab = 'overview'">← 五维总览</button>
            <button
              type="button"
              class="btn-mini-sweep"
              @click="
                emit('send-param-sweep', {
                  primitive: focusPrim === 'compare_multi' ? 'cache' : focusPrim,
                  sweepType: 'core_scaling',
                })
              "
            >
              核数批跑
            </button>
          </div>
        </div>

        <div class="pc-legend">
          <span v-for="s in coresOnlyChart.series" :key="s.pk">
            <i class="lg-dash-swatch" :style="{ borderColor: s.meta.color }"></i>{{ s.meta.short }}
          </span>
          <span class="lg-pred-rule">┄ 细虚线=机理预测</span>
          <span class="lg-meas-rule">◆ 实板实测值 ({{ coresOnlyChart.empDots.length }})</span>
          <span v-if="coresOnlyChart.curX !== null" class="lg-cur">┆ 当前开启 {{ coresOnlyChart.activeCount }} 核</span>
        </div>

        <svg
          :viewBox="`0 0 ${coresOnlyChart.W} ${coresOnlyChart.H}`"
          class="pie-svg"
          style="cursor: crosshair"
          @mousemove="onPieSvgMove('cores_only', $event, coresOnlyChart.W, coresOnlyChart.H)"
          @mouseleave="onPieSvgLeave('cores_only')"
        >
          <rect :x="coresOnlyChart.padL" :y="coresOnlyChart.padT" :width="coresOnlyChart.innerW" :height="coresOnlyChart.innerH" fill="#fbfdff" stroke="#cbd5e1" />
          <g v-for="(yt, yi) in coresOnlyChart.yTicks" :key="'coy-' + yi">
            <line :x1="coresOnlyChart.padL" :y1="yt.y" :x2="coresOnlyChart.W - coresOnlyChart.padR" :y2="yt.y" stroke="#e2e8f0" />
            <text :x="coresOnlyChart.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="10" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
          </g>
          <g v-for="xt in coresOnlyChart.xTicks" :key="'cox-' + xt.nc">
            <line :x1="xt.x" :y1="coresOnlyChart.padT" :x2="xt.x" :y2="coresOnlyChart.H - coresOnlyChart.padB" stroke="#edf2f7" />
            <text :x="xt.x" :y="coresOnlyChart.H - 12" text-anchor="middle" font-size="10" font-weight="700" fill="#1e293b" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ xt.label }}</text>
          </g>

          <line
            v-if="coresOnlyChart.curX !== null"
            :x1="coresOnlyChart.curX"
            :y1="coresOnlyChart.padT"
            :x2="coresOnlyChart.curX"
            :y2="coresOnlyChart.H - coresOnlyChart.padB"
            stroke="#0f766e"
            stroke-width="1.6"
            stroke-dasharray="4 2"
          />

          <g v-for="s in coresOnlyChart.series" :key="'col-' + s.pk">
            <path :d="s.path" fill="none" :stroke="s.meta.color" stroke-width="1.65" :stroke-dasharray="s.meta.dash || '4 3'" />
            <circle
              v-for="pt in s.coords"
              :key="s.pk + '-co-' + pt.nc"
              :cx="pt.cx"
              :cy="pt.cy"
              r="3.8"
              fill="#ffffff"
              :stroke="s.meta.color"
              stroke-width="1.6"
            />
          </g>

          <g v-for="(ed, ei) in coresOnlyChart.empDots" :key="'coed-' + ei">
            <polygon
              :points="`${ed.cx},${ed.cy - 7} ${ed.cx + 7},${ed.cy} ${ed.cx},${ed.cy + 7} ${ed.cx - 7},${ed.cy}`"
              fill="#ffffff"
              opacity="0.92"
            />
            <polygon
              :points="`${ed.cx},${ed.cy - 5.6} ${ed.cx + 5.6},${ed.cy} ${ed.cx},${ed.cy + 5.6} ${ed.cx - 5.6},${ed.cy}`"
              :fill="ed.color"
              stroke="#0f172a"
              stroke-width="1.4"
            />
          </g>

          <g v-if="coresOnlyChart.crosshair" style="pointer-events: none">
            <line :x1="coresOnlyChart.crosshair.cx" :y1="coresOnlyChart.crosshair.yTop" :x2="coresOnlyChart.crosshair.cx" :y2="coresOnlyChart.crosshair.yBot" :stroke="coresOnlyChart.crosshair.dataKind === 'measured' ? '#15803d' : '#334155'" stroke-width="1.15" stroke-dasharray="3 2" />
            <line :x1="coresOnlyChart.crosshair.xStart" :y1="coresOnlyChart.crosshair.cy" :x2="coresOnlyChart.crosshair.xEnd" :y2="coresOnlyChart.crosshair.cy" :stroke="coresOnlyChart.crosshair.dataKind === 'measured' ? '#15803d' : coresOnlyChart.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
            <circle
              v-if="coresOnlyChart.crosshair.dataKind === 'measured'"
              :cx="coresOnlyChart.crosshair.cx"
              :cy="coresOnlyChart.crosshair.cy"
              r="9"
              fill="none"
              stroke="#15803d"
              stroke-width="1.7"
            />
            <template v-else>
              <g v-for="pt in coresOnlyChart.crosshair.points" :key="'coch-pt-' + pt.id">
                <circle :cx="coresOnlyChart.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 4.2 : 3.0" :fill="pt.color" stroke="#ffffff" stroke-width="1" />
              </g>
            </template>
            <rect :x="coresOnlyChart.crosshair.boxX" :y="coresOnlyChart.crosshair.boxY" :width="coresOnlyChart.crosshair.boxW" :height="coresOnlyChart.crosshair.boxH" rx="3" fill="rgba(255,255,255,0.97)" :stroke="coresOnlyChart.crosshair.badgeStroke" stroke-width="1.15" />
            <rect :x="coresOnlyChart.crosshair.boxX + 5" :y="coresOnlyChart.crosshair.boxY + 4.5" :width="coresOnlyChart.crosshair.boxW - 10" height="15" rx="2.5" :fill="coresOnlyChart.crosshair.badgeFill" :stroke="coresOnlyChart.crosshair.badgeStroke" stroke-width="0.85" />
            <text :x="coresOnlyChart.crosshair.boxX + 10" :y="coresOnlyChart.crosshair.boxY + 15" font-size="8.6" font-weight="700" :fill="coresOnlyChart.crosshair.badgeText" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ coresOnlyChart.crosshair.statusBadge }}</text>
            <text :x="coresOnlyChart.crosshair.boxX + 7" :y="coresOnlyChart.crosshair.boxY + 30" font-size="9" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">{{ coresOnlyChart.crosshair.xHeader }}</text>
            <text v-if="coresOnlyChart.crosshair.subNote" :x="coresOnlyChart.crosshair.boxX + 7" :y="coresOnlyChart.crosshair.boxY + 42.5" font-size="8.2" font-weight="600" fill="#166534" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ coresOnlyChart.crosshair.subNote }}</text>
            <g v-for="(pt, pi) in coresOnlyChart.crosshair.points" :key="'coch-r-' + pt.id">
              <polygon
                v-if="pt.isDiamond"
                :points="`${coresOnlyChart.crosshair.boxX + 10},${coresOnlyChart.crosshair.boxY + (coresOnlyChart.crosshair.subNote ? 49 : 36) - 1 + pi * 13.5} ${coresOnlyChart.crosshair.boxX + 14},${coresOnlyChart.crosshair.boxY + (coresOnlyChart.crosshair.subNote ? 49 : 36) + 3 + pi * 13.5} ${coresOnlyChart.crosshair.boxX + 10},${coresOnlyChart.crosshair.boxY + (coresOnlyChart.crosshair.subNote ? 49 : 36) + 7 + pi * 13.5} ${coresOnlyChart.crosshair.boxX + 6},${coresOnlyChart.crosshair.boxY + (coresOnlyChart.crosshair.subNote ? 49 : 36) + 3 + pi * 13.5}`"
                :fill="pt.color"
                stroke="#0f172a"
                stroke-width="0.9"
              />
              <rect v-else :x="coresOnlyChart.crosshair.boxX + 7" :y="coresOnlyChart.crosshair.boxY + (coresOnlyChart.crosshair.subNote ? 49 : 36) + pi * 13.5" width="6" height="6" rx="1" :fill="pt.color" />
              <text :x="coresOnlyChart.crosshair.boxX + 17" :y="coresOnlyChart.crosshair.boxY + (coresOnlyChart.crosshair.subNote ? 49 : 36) + 6 + pi * 13.5" font-size="8.7" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? (pt.isDiamond ? '#14532d' : pt.color) : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
            </g>
          </g>
        </svg>
      </div>

      <!-- [层级 2 · 单参图 5] 访存读写模式对比 (WRITE / RMW / RANDOM / READ) 独立全宽图 -->
      <div v-else class="pie-card pie-card-single">
        <div class="pc-hd">
          <div class="pc-hd-left">
            <strong>访存读写模式影响对比 (WRITE / RMW / RANDOM / READ)</strong>
            <span
              class="rvs-info-dot"
              data-hover-tip="WRITE 与 RMW 置位缓存脏行并触发回写队列及 DRAM t_WTR 写转读切换延迟；纯 READ 无脏行回写开销，干扰强度显著较低。"
            >
              机理
            </span>
          </div>
          <div class="pc-hd-actions">
            <button
              type="button"
              class="btn-pin-card"
              :class="{ on: isDimPinned('mode') }"
              @click="togglePinDim('mode')"
            >
              {{ isDimPinned('mode') ? '📌 已固定' : '⊕ 固定对照' }}
            </button>
            <button type="button" class="btn-back-ov" @click="activeDimTab = 'overview'">← 五维总览</button>
            <button
              type="button"
              class="btn-mini-sweep"
              @click="
                emit('send-param-sweep', {
                  primitive: focusPrim === 'compare_multi' ? 'cache' : focusPrim,
                  sweepType: 'mode_sweep',
                })
              "
            >
              模式批跑
            </button>
          </div>
        </div>

        <div class="pc-legend">
          <span v-for="pk in modeOnlyChart.prims" :key="'mlg-' + pk">
            <i :style="{ background: PRIM_META[pk].color }"></i>{{ PRIM_META[pk].short }}
          </span>
          <span class="lg-pred-rule">■ 柱形=机理预测</span>
          <span class="lg-meas-rule">◆ 实板实测值 ({{ modeOnlyChart.empDots.length }})</span>
          <span>★ 金色边框=首选模式</span>
        </div>

        <svg
          :viewBox="`0 0 ${modeOnlyChart.W} ${modeOnlyChart.H}`"
          class="pie-svg"
          style="cursor: crosshair"
          @mousemove="onPieSvgMove('mode_only', $event, modeOnlyChart.W, modeOnlyChart.H)"
          @mouseleave="onPieSvgLeave('mode_only')"
        >
          <rect :x="modeOnlyChart.padL" :y="modeOnlyChart.padT" :width="modeOnlyChart.innerW" :height="modeOnlyChart.innerH" fill="#fbfdff" stroke="#cbd5e1" />
          <g v-for="(yt, yi) in modeOnlyChart.yTicks" :key="'moy-' + yi">
            <line :x1="modeOnlyChart.padL" :y1="yt.y" :x2="modeOnlyChart.W - modeOnlyChart.padR" :y2="yt.y" stroke="#e2e8f0" />
            <text :x="modeOnlyChart.padL - 6" :y="yt.y + 3.5" text-anchor="end" font-size="10" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
          </g>

          <g v-for="grp in modeOnlyChart.groups" :key="'mog-' + grp.key">
            <text
              :x="grp.centerX"
              :y="modeOnlyChart.H - 12"
              text-anchor="middle"
              font-size="9.8"
              font-weight="700"
              fill="#1e293b"
              font-family="Consolas, 'Microsoft YaHei', sans-serif"
            >
              {{ grp.label }}
            </text>
            <g v-for="bar in grp.bars" :key="grp.key + '-' + bar.pk">
              <template v-if="bar.supported">
                <rect
                  :x="bar.x"
                  :y="bar.y"
                  :width="bar.w"
                  :height="bar.h"
                  :fill="bar.meta.color"
                  :opacity="bar.isRec ? 0.94 : 0.74"
                  :stroke="bar.isRec ? '#b08b46' : '#334155'"
                  :stroke-width="bar.isRec ? 2.1 : 0.7"
                />
                <text
                  v-if="modeOnlyChart.prims.length <= 2 || bar.isRec"
                  :x="bar.cx"
                  :y="Math.max(modeOnlyChart.padT + 11, bar.y - 4)"
                  text-anchor="middle"
                  font-size="8.6"
                  font-weight="700"
                  fill="#0f172a"
                  font-family="Consolas, monospace"
                >
                  {{ fmtY(bar.val) }}
                </text>
              </template>
            </g>
          </g>

          <g v-for="(ed, ei) in modeOnlyChart.empDots" :key="'moed-' + ei">
            <polygon
              :points="`${ed.cx},${ed.cy - 7} ${ed.cx + 7},${ed.cy} ${ed.cx},${ed.cy + 7} ${ed.cx - 7},${ed.cy}`"
              fill="#ffffff"
              opacity="0.92"
            />
            <polygon
              :points="`${ed.cx},${ed.cy - 5.6} ${ed.cx + 5.6},${ed.cy} ${ed.cx},${ed.cy + 5.6} ${ed.cx - 5.6},${ed.cy}`"
              :fill="ed.color"
              stroke="#0f172a"
              stroke-width="1.4"
            />
          </g>

          <g v-if="modeOnlyChart.crosshair" style="pointer-events: none">
            <line :x1="modeOnlyChart.crosshair.cx" :y1="modeOnlyChart.crosshair.yTop" :x2="modeOnlyChart.crosshair.cx" :y2="modeOnlyChart.crosshair.yBot" :stroke="modeOnlyChart.crosshair.dataKind === 'measured' ? '#15803d' : '#334155'" stroke-width="1.15" stroke-dasharray="3 2" />
            <circle
              v-if="modeOnlyChart.crosshair.dataKind === 'measured'"
              :cx="modeOnlyChart.crosshair.cx"
              :cy="modeOnlyChart.crosshair.cy"
              r="9"
              fill="none"
              stroke="#15803d"
              stroke-width="1.7"
            />
            <rect :x="modeOnlyChart.crosshair.boxX" :y="modeOnlyChart.crosshair.boxY" :width="modeOnlyChart.crosshair.boxW" :height="modeOnlyChart.crosshair.boxH" rx="3" fill="rgba(255,255,255,0.97)" :stroke="modeOnlyChart.crosshair.badgeStroke" stroke-width="1.15" />
            <rect :x="modeOnlyChart.crosshair.boxX + 5" :y="modeOnlyChart.crosshair.boxY + 4.5" :width="modeOnlyChart.crosshair.boxW - 10" height="15" rx="2.5" :fill="modeOnlyChart.crosshair.badgeFill" :stroke="modeOnlyChart.crosshair.badgeStroke" stroke-width="0.85" />
            <text :x="modeOnlyChart.crosshair.boxX + 10" :y="modeOnlyChart.crosshair.boxY + 15" font-size="8.6" font-weight="700" :fill="modeOnlyChart.crosshair.badgeText" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ modeOnlyChart.crosshair.statusBadge }}</text>
            <text :x="modeOnlyChart.crosshair.boxX + 7" :y="modeOnlyChart.crosshair.boxY + 30" font-size="9" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">{{ modeOnlyChart.crosshair.xHeader }}</text>
            <text v-if="modeOnlyChart.crosshair.subNote" :x="modeOnlyChart.crosshair.boxX + 7" :y="modeOnlyChart.crosshair.boxY + 42.5" font-size="8.2" font-weight="600" fill="#166534" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ modeOnlyChart.crosshair.subNote }}</text>
            <g v-for="(pt, pi) in modeOnlyChart.crosshair.points" :key="'moch-r-' + pt.id">
              <polygon
                v-if="pt.isDiamond"
                :points="`${modeOnlyChart.crosshair.boxX + 10},${modeOnlyChart.crosshair.boxY + (modeOnlyChart.crosshair.subNote ? 49 : 36) - 1 + pi * 13.5} ${modeOnlyChart.crosshair.boxX + 14},${modeOnlyChart.crosshair.boxY + (modeOnlyChart.crosshair.subNote ? 49 : 36) + 3 + pi * 13.5} ${modeOnlyChart.crosshair.boxX + 10},${modeOnlyChart.crosshair.boxY + (modeOnlyChart.crosshair.subNote ? 49 : 36) + 7 + pi * 13.5} ${modeOnlyChart.crosshair.boxX + 6},${modeOnlyChart.crosshair.boxY + (modeOnlyChart.crosshair.subNote ? 49 : 36) + 3 + pi * 13.5}`"
                :fill="pt.color"
                stroke="#0f172a"
                stroke-width="0.9"
              />
              <rect v-else :x="modeOnlyChart.crosshair.boxX + 7" :y="modeOnlyChart.crosshair.boxY + (modeOnlyChart.crosshair.subNote ? 49 : 36) + pi * 13.5" width="6" height="6" rx="1" :fill="pt.color" />
              <text :x="modeOnlyChart.crosshair.boxX + 17" :y="modeOnlyChart.crosshair.boxY + (modeOnlyChart.crosshair.subNote ? 49 : 36) + 6 + pi * 13.5" font-size="8.7" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? (pt.isDiamond ? '#14532d' : pt.color) : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
            </g>
          </g>
        </svg>
      </div>
    </div>

    <!-- ==================== 可选模式：四图并排总览（仅在用户主动切换「四图并排」时展开） ==================== -->
    <div v-else class="pie-quad-grid">
      <!-- 图 1: 访问步长 -->
      <div class="pie-card">
        <div class="pc-hd">
          <div class="pc-hd-left">
            <strong>访问步长 (1B ~ 32KiB)</strong>
            <button type="button" class="btn-focus-one" @click="drillToDim('stride')">单图放大</button>
          </div>
          <button
            type="button"
            class="btn-mini-sweep"
            @click="
              emit('send-param-sweep', {
                primitive: focusPrim === 'compare_multi' ? 'cache' : focusPrim,
                sweepType: 'stride_sweep',
              })
            "
          >
            步长批跑
          </button>
        </div>
        <svg
          :viewBox="`0 0 ${strideChart.W} ${strideChart.H}`"
          class="pie-svg"
          style="cursor: crosshair"
          @mousemove="onPieSvgMove('stride', $event, strideChart.W, strideChart.H)"
          @mouseleave="onPieSvgLeave('stride')"
        >
          <rect :x="strideChart.padL" :y="strideChart.padT" :width="strideChart.innerW" :height="strideChart.innerH" fill="#fbfdff" stroke="#cbd5e1" />
          <g v-for="(yt, yi) in strideChart.yTicks" :key="'qsy-' + yi">
            <line :x1="strideChart.padL" :y1="yt.y" :x2="strideChart.W - strideChart.padR" :y2="yt.y" stroke="#e2e8f0" />
            <text :x="strideChart.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
          </g>
          <g v-for="xt in strideChart.xTicks.filter((_, idx) => idx % 2 === 0 || _.b === 64 || _.b === 4096)" :key="'qsx-' + xt.b">
            <text :x="xt.x" :y="strideChart.H - 11" text-anchor="middle" font-size="8.5" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
          </g>
          <g v-for="s in strideChart.series" :key="'qsl-' + s.pk">
            <path :d="s.path" fill="none" :stroke="s.meta.color" stroke-width="1.5" :stroke-dasharray="s.meta.dash || '4 3'" />
          </g>
          <polygon
            v-for="(ed, ei) in strideChart.empDots"
            :key="'qsed-' + ei"
            :points="`${ed.cx},${ed.cy - 4.8} ${ed.cx + 4.8},${ed.cy} ${ed.cx},${ed.cy + 4.8} ${ed.cx - 4.8},${ed.cy}`"
            :fill="ed.color"
            stroke="#0f172a"
            stroke-width="1.1"
          />
        </svg>
      </div>

      <!-- 图 2: 工作集容量 -->
      <div class="pie-card">
        <div class="pc-hd">
          <div class="pc-hd-left">
            <strong>工作集容量 (0.12× ~ 8×LLC)</strong>
            <button type="button" class="btn-focus-one" @click="drillToDim('ws')">单图放大</button>
          </div>
          <button
            type="button"
            class="btn-mini-sweep"
            @click="
              emit('send-param-sweep', {
                primitive: focusPrim === 'compare_multi' ? 'memory' : focusPrim,
                sweepType: 'ws_llc_sweep',
              })
            "
          >
            工作集批跑
          </button>
        </div>
        <svg
          :viewBox="`0 0 ${wsChart.W} ${wsChart.H}`"
          class="pie-svg"
          style="cursor: crosshair"
          @mousemove="onPieSvgMove('ws', $event, wsChart.W, wsChart.H)"
          @mouseleave="onPieSvgLeave('ws')"
        >
          <rect :x="wsChart.padL" :y="wsChart.padT" :width="wsChart.innerW" :height="wsChart.innerH" fill="#fbfdff" stroke="#cbd5e1" />
          <g v-for="(yt, yi) in wsChart.yTicks" :key="'qwy-' + yi">
            <line :x1="wsChart.padL" :y1="yt.y" :x2="wsChart.W - wsChart.padR" :y2="yt.y" stroke="#e2e8f0" />
            <text :x="wsChart.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
          </g>
          <line :x1="wsChart.llcBoundaryX" :y1="wsChart.padT" :x2="wsChart.llcBoundaryX" :y2="wsChart.H - wsChart.padB" stroke="#7f3b36" stroke-width="1.3" stroke-dasharray="4 3" />
          <g v-for="xt in wsChart.xTicks" :key="'qwx-' + xt.label">
            <text :x="xt.x" :y="wsChart.H - 11" text-anchor="middle" font-size="8.5" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
          </g>
          <g v-for="s in wsChart.series" :key="'qwl-' + s.pk">
            <path :d="s.path" fill="none" :stroke="s.meta.color" stroke-width="1.5" :stroke-dasharray="s.meta.dash || '4 3'" />
          </g>
          <polygon
            v-for="(ed, ei) in wsChart.empDots"
            :key="'qwed-' + ei"
            :points="`${ed.cx},${ed.cy - 4.8} ${ed.cx + 4.8},${ed.cy} ${ed.cx},${ed.cy + 4.8} ${ed.cx - 4.8},${ed.cy}`"
            :fill="ed.color"
            stroke="#0f172a"
            stroke-width="1.1"
          />
        </svg>
      </div>

      <!-- 图 3: 注入占空比 -->
      <div class="pie-card">
        <div class="pc-hd">
          <div class="pc-hd-left">
            <strong>注入占空比 (10% ~ 100%)</strong>
            <button type="button" class="btn-focus-one" @click="drillToDim('duty')">单图放大</button>
          </div>
          <button
            type="button"
            class="btn-mini-sweep"
            @click="
              emit('send-param-sweep', {
                primitive: focusPrim === 'compare_multi' ? 'tim_duty_mixer' : focusPrim,
                sweepType: 'duty_sweep',
              })
            "
          >
            占空比批跑
          </button>
        </div>
        <svg
          :viewBox="`0 0 ${dutyChart.W} ${dutyChart.H}`"
          class="pie-svg"
          style="cursor: crosshair"
          @mousemove="onPieSvgMove('duty', $event, dutyChart.W, dutyChart.H)"
          @mouseleave="onPieSvgLeave('duty')"
        >
          <rect :x="dutyChart.padL" :y="dutyChart.padT" :width="dutyChart.innerW" :height="dutyChart.innerH" fill="#fbfdff" stroke="#cbd5e1" />
          <rect :x="dutyChart.satZoneX" :y="dutyChart.padT" :width="dutyChart.W - dutyChart.padR - dutyChart.satZoneX" :height="dutyChart.innerH" fill="#f3efe6" opacity="0.72" />
          <g v-for="(yt, yi) in dutyChart.yTicks" :key="'qdy-' + yi">
            <line :x1="dutyChart.padL" :y1="yt.y" :x2="dutyChart.W - dutyChart.padR" :y2="yt.y" stroke="#e2e8f0" />
            <text :x="dutyChart.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
          </g>
          <g v-for="xt in dutyChart.xTicks" :key="'qdx-' + xt.label">
            <text :x="xt.x" :y="dutyChart.H - 11" text-anchor="middle" font-size="8.5" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
          </g>
          <g v-for="s in dutyChart.series" :key="'qdl-' + s.pk">
            <path :d="s.path" fill="none" :stroke="s.meta.color" stroke-width="1.5" :stroke-dasharray="s.meta.dash || '4 3'" />
          </g>
          <polygon
            v-for="(ed, ei) in dutyChart.empDots"
            :key="'qded-' + ei"
            :points="`${ed.cx},${ed.cy - 4.8} ${ed.cx + 4.8},${ed.cy} ${ed.cx},${ed.cy + 4.8} ${ed.cx - 4.8},${ed.cy}`"
            :fill="ed.color"
            stroke="#0f172a"
            stroke-width="1.1"
          />
        </svg>
      </div>

      <!-- 图 4: 并发核数与读写模式 -->
      <div class="pie-card">
        <div class="pc-hd">
          <div class="pc-hd-left">
            <strong>并发核数与读写模式</strong>
            <button type="button" class="btn-focus-one" @click="drillToDim('cores')">核数图</button>
            <button type="button" class="btn-focus-one" @click="drillToDim('mode')">模式图</button>
          </div>
          <button
            type="button"
            class="btn-mini-sweep"
            @click="
              emit('send-param-sweep', {
                primitive: focusPrim === 'compare_multi' ? 'cache' : focusPrim,
                sweepType: 'mode_sweep',
              })
            "
          >
            模式批跑
          </button>
        </div>
        <svg :viewBox="`0 0 ${coresAndModeChart.W} ${coresAndModeChart.H}`" class="pie-svg">
          <rect :x="coresAndModeChart.padL" :y="coresAndModeChart.padT" :width="coresAndModeChart.leftW" :height="coresAndModeChart.innerH" fill="#fbfdff" stroke="#cbd5e1" />
          <rect :x="coresAndModeChart.rightX0" :y="coresAndModeChart.padT" :width="coresAndModeChart.rightW" :height="coresAndModeChart.innerH" fill="#fbfdff" stroke="#cbd5e1" />
          <g v-for="(yt, yi) in coresAndModeChart.yTicks" :key="'qcmy-' + yi">
            <line :x1="coresAndModeChart.padL" :y1="yt.y" :x2="coresAndModeChart.padL + coresAndModeChart.leftW" :y2="yt.y" stroke="#e2e8f0" />
            <line :x1="coresAndModeChart.rightX0" :y1="yt.y" :x2="coresAndModeChart.rightX0 + coresAndModeChart.rightW" :y2="yt.y" stroke="#e2e8f0" />
            <text :x="coresAndModeChart.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
          </g>
          <g v-for="ct in coresAndModeChart.coreTicks" :key="'qct-' + ct.label">
            <text :x="ct.x" :y="coresAndModeChart.H - 11" text-anchor="middle" font-size="8.8" font-weight="700" fill="#1e293b" font-family="Consolas, monospace">{{ ct.label }}</text>
          </g>
          <g v-for="s in coresAndModeChart.coreSeries" :key="'qcsl-' + s.pk">
            <path :d="s.path" fill="none" :stroke="s.meta.color" stroke-width="1.5" :stroke-dasharray="s.meta.dash || '4 3'" />
          </g>
          <g v-for="mb in coresAndModeChart.modeBars" :key="'qmb-' + mb.key">
            <text :x="mb.labelX" :y="coresAndModeChart.H - 11" text-anchor="middle" font-size="8.5" fill="#1e293b" font-weight="700" font-family="Consolas, monospace">{{ mb.label }}</text>
            <rect v-if="mb.supported" :x="mb.x" :y="mb.y" :width="mb.w" :height="mb.h" :fill="coresAndModeChart.modePrimColor" :opacity="mb.isRec ? 0.94 : 0.72" />
          </g>
        </svg>
      </div>
    </div>

    <!-- ==================== 按需固定对照区：用户自选 1~N 张关联参数图常驻展开对照 ==================== -->
    <div v-if="viewLayout === 'single' && visiblePinnedDims.length > 0" class="pie-pinned-tray">
      <div class="ppt-head">
        <div class="ppt-left">
          <strong>📌 已固定对照图表 ({{ visiblePinnedDims.length }})</strong>
        </div>
        <div class="ppt-right">
          <div class="metric-toggle">
            <button type="button" :class="{ active: pinnedCols === 2 }" @click="pinnedCols = 2">双列并排</button>
            <button type="button" :class="{ active: pinnedCols === 1 }" @click="pinnedCols = 1">单列宽图</button>
          </div>
          <button type="button" class="btn-back-ov" @click="pinnedDims = []">清空固定</button>
        </div>
      </div>

      <div class="ppt-grid" :class="{ 'one-col': pinnedCols === 1 || visiblePinnedDims.length === 1 }">
        <div v-for="pKey in visiblePinnedDims" :key="'pin-card-' + pKey" class="pie-card">
          <div class="pc-hd">
            <div class="pc-hd-left">
              <strong>📌 {{ dimTabDefs.find((d) => d.key === pKey)?.label }}</strong>
              <button type="button" class="btn-focus-one" @click="activeDimTab = pKey">设为主图</button>
            </div>
            <button type="button" class="btn-back-ov" @click="togglePinDim(pKey)">✕ 取消固定</button>
          </div>

          <!-- 固定: 访问步长 -->
          <svg v-if="pKey === 'stride'" :viewBox="`0 0 ${strideChart.W} ${strideChart.H}`" class="pie-svg">
            <rect :x="strideChart.padL" :y="strideChart.padT" :width="strideChart.innerW" :height="strideChart.innerH" fill="#fbfdff" stroke="#cbd5e1" />
            <g v-for="(yt, yi) in strideChart.yTicks" :key="'psy-' + yi">
              <line :x1="strideChart.padL" :y1="yt.y" :x2="strideChart.W - strideChart.padR" :y2="yt.y" stroke="#e2e8f0" />
              <text :x="strideChart.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="xt in strideChart.xTicks" :key="'psx-' + xt.b">
              <text :x="xt.x" :y="strideChart.H - 11" text-anchor="middle" font-size="8.8" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>
            <path v-for="s in strideChart.series" :key="'psl-' + s.pk" :d="s.path" fill="none" :stroke="s.meta.color" stroke-width="1.6" :stroke-dasharray="s.meta.dash || '4 3'" />
            <polygon v-for="(ed, ei) in strideChart.empDots" :key="'psed-' + ei" :points="`${ed.cx},${ed.cy - 5} ${ed.cx + 5},${ed.cy} ${ed.cx},${ed.cy + 5} ${ed.cx - 5},${ed.cy}`" :fill="ed.color" stroke="#0f172a" stroke-width="1.2" />
          </svg>

          <!-- 固定: 工作集容量 -->
          <svg v-else-if="pKey === 'ws'" :viewBox="`0 0 ${wsChart.W} ${wsChart.H}`" class="pie-svg">
            <rect :x="wsChart.padL" :y="wsChart.padT" :width="wsChart.innerW" :height="wsChart.innerH" fill="#fbfdff" stroke="#cbd5e1" />
            <g v-for="(yt, yi) in wsChart.yTicks" :key="'pwy-' + yi">
              <line :x1="wsChart.padL" :y1="yt.y" :x2="wsChart.W - wsChart.padR" :y2="yt.y" stroke="#e2e8f0" />
              <text :x="wsChart.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <line :x1="wsChart.llcBoundaryX" :y1="wsChart.padT" :x2="wsChart.llcBoundaryX" :y2="wsChart.H - wsChart.padB" stroke="#7f3b36" stroke-width="1.4" stroke-dasharray="4 3" />
            <g v-for="xt in wsChart.xTicks" :key="'pwx-' + xt.label">
              <text :x="xt.x" :y="wsChart.H - 12" text-anchor="middle" font-size="9" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>
            <path v-for="s in wsChart.series" :key="'pwl-' + s.pk" :d="s.path" fill="none" :stroke="s.meta.color" stroke-width="1.6" :stroke-dasharray="s.meta.dash || '4 3'" />
            <polygon v-for="(ed, ei) in wsChart.empDots" :key="'pwed-' + ei" :points="`${ed.cx},${ed.cy - 5} ${ed.cx + 5},${ed.cy} ${ed.cx},${ed.cy + 5} ${ed.cx - 5},${ed.cy}`" :fill="ed.color" stroke="#0f172a" stroke-width="1.2" />
          </svg>

          <!-- 固定: 注入占空比 -->
          <svg v-else-if="pKey === 'duty'" :viewBox="`0 0 ${dutyChart.W} ${dutyChart.H}`" class="pie-svg">
            <rect :x="dutyChart.padL" :y="dutyChart.padT" :width="dutyChart.innerW" :height="dutyChart.innerH" fill="#fbfdff" stroke="#cbd5e1" />
            <rect :x="dutyChart.satZoneX" :y="dutyChart.padT" :width="dutyChart.W - dutyChart.padR - dutyChart.satZoneX" :height="dutyChart.innerH" fill="#f3efe6" opacity="0.72" />
            <g v-for="(yt, yi) in dutyChart.yTicks" :key="'pdy-' + yi">
              <line :x1="dutyChart.padL" :y1="yt.y" :x2="dutyChart.W - dutyChart.padR" :y2="yt.y" stroke="#e2e8f0" />
              <text :x="dutyChart.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="xt in dutyChart.xTicks" :key="'pdx-' + xt.label">
              <text :x="xt.x" :y="dutyChart.H - 11" text-anchor="middle" font-size="9" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>
            <path v-for="s in dutyChart.series" :key="'pdl-' + s.pk" :d="s.path" fill="none" :stroke="s.meta.color" stroke-width="1.6" :stroke-dasharray="s.meta.dash || '4 3'" />
            <polygon v-for="(ed, ei) in dutyChart.empDots" :key="'pded-' + ei" :points="`${ed.cx},${ed.cy - 5} ${ed.cx + 5},${ed.cy} ${ed.cx},${ed.cy + 5} ${ed.cx - 5},${ed.cy}`" :fill="ed.color" stroke="#0f172a" stroke-width="1.2" />
          </svg>

          <!-- 固定: 并发核数 -->
          <svg v-else-if="pKey === 'cores'" :viewBox="`0 0 ${coresOnlyChart.W} ${coresOnlyChart.H}`" class="pie-svg">
            <rect :x="coresOnlyChart.padL" :y="coresOnlyChart.padT" :width="coresOnlyChart.innerW" :height="coresOnlyChart.innerH" fill="#fbfdff" stroke="#cbd5e1" />
            <g v-for="(yt, yi) in coresOnlyChart.yTicks" :key="'pcoy-' + yi">
              <line :x1="coresOnlyChart.padL" :y1="yt.y" :x2="coresOnlyChart.W - coresOnlyChart.padR" :y2="yt.y" stroke="#e2e8f0" />
              <text :x="coresOnlyChart.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="xt in coresOnlyChart.xTicks" :key="'pcox-' + xt.nc">
              <text :x="xt.x" :y="coresOnlyChart.H - 11" text-anchor="middle" font-size="9.5" font-weight="700" fill="#1e293b" font-family="Consolas, monospace">{{ xt.label }}</text>
            </g>
            <path v-for="s in coresOnlyChart.series" :key="'pcol-' + s.pk" :d="s.path" fill="none" :stroke="s.meta.color" stroke-width="1.6" :stroke-dasharray="s.meta.dash || '4 3'" />
            <polygon v-for="(ed, ei) in coresOnlyChart.empDots" :key="'pcoed-' + ei" :points="`${ed.cx},${ed.cy - 5} ${ed.cx + 5},${ed.cy} ${ed.cx},${ed.cy + 5} ${ed.cx - 5},${ed.cy}`" :fill="ed.color" stroke="#0f172a" stroke-width="1.2" />
          </svg>

          <!-- 固定: 读写模式 -->
          <svg v-else :viewBox="`0 0 ${modeOnlyChart.W} ${modeOnlyChart.H}`" class="pie-svg">
            <rect :x="modeOnlyChart.padL" :y="modeOnlyChart.padT" :width="modeOnlyChart.innerW" :height="modeOnlyChart.innerH" fill="#fbfdff" stroke="#cbd5e1" />
            <g v-for="(yt, yi) in modeOnlyChart.yTicks" :key="'pmoy-' + yi">
              <line :x1="modeOnlyChart.padL" :y1="yt.y" :x2="modeOnlyChart.W - modeOnlyChart.padR" :y2="yt.y" stroke="#e2e8f0" />
              <text :x="modeOnlyChart.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#475569" font-family="Consolas, monospace">{{ yt.label }}</text>
            </g>
            <g v-for="grp in modeOnlyChart.groups" :key="'pmog-' + grp.key">
              <text :x="grp.centerX" :y="modeOnlyChart.H - 11" text-anchor="middle" font-size="9" font-weight="700" fill="#1e293b" font-family="Consolas, monospace">{{ grp.key.toUpperCase() }}</text>
              <g v-for="bar in grp.bars" :key="grp.key + '-p-' + bar.pk">
                <rect v-if="bar.supported" :x="bar.x" :y="bar.y" :width="bar.w" :height="bar.h" :fill="bar.meta.color" :opacity="bar.isRec ? 0.94 : 0.74" />
              </g>
            </g>
          </svg>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.pie-root {
  background: var(--rvs-bg-panel, #ffffff);
  border: 1px solid var(--rvs-border, #d8dee6);
  border-top: 2px solid var(--rvs-accent, #1f6f54);
  border-radius: 6px;
  padding: 12px 15px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.pie-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.pie-title-block h4 {
  font-size: 14px;
  color: var(--rvs-text-main, #0f172a);
  font-weight: 700;
  margin: 0;
  display: inline-flex;
  align-items: center;
  gap: 7px;
}

.pie-ctrl-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.metric-toggle {
  display: inline-flex;
  border: 1px solid var(--rvs-border, #cbd5e1);
  border-radius: 4px;
  overflow: hidden;
  background: var(--rvs-bg-sub, #f6f7f9);
}
.metric-toggle button {
  background: transparent;
  border: none;
  color: var(--rvs-text-muted, #475569);
  padding: 4px 10px;
  font-size: 11.5px;
  font-weight: 700;
  cursor: pointer;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.metric-toggle button.active {
  background: var(--rvs-accent, #1f6f54);
  color: #ffffff;
}
.btn-pie-exp {
  background: var(--rvs-bg-panel, #ffffff);
  border: 1px solid var(--rvs-border, #cbd5e1);
  color: var(--rvs-text-main, #1e293b);
  padding: 4px 10px;
  border-radius: 4px;
  font-size: 11.5px;
  font-weight: 700;
  cursor: pointer;
}
.btn-pie-exp:hover {
  background: var(--rvs-bg-sub, #f1f5f9);
}

.pie-prim-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  background: var(--rvs-bg-sub, #f6f7f9);
  border: 1px solid var(--rvs-border, #e2e8f0);
  padding: 6px 9px;
  border-radius: 5px;
}
.pie-pills {
  display: flex;
  gap: 5px;
  flex-wrap: wrap;
}
.pie-pill {
  background: var(--rvs-bg-panel, #ffffff);
  border: 1px solid var(--rvs-border, #cbd5e1);
  color: var(--rvs-text-main, #334155);
  padding: 3px 9px;
  border-radius: 4px;
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
}
.pie-pill:hover {
  border-color: var(--rvs-accent, #1f6f54);
}
.pie-pill.active {
  background: var(--rvs-accent, #1f6f54);
  border-color: var(--rvs-accent, #1f6f54);
  color: #ffffff;
}
.pie-rec-banner {
  display: flex;
  align-items: center;
  gap: 7px;
}
.btn-apply-rec {
  background: var(--rvs-accent, #1f6f54);
  border: 1px solid var(--rvs-accent, #1f6f54);
  color: #ffffff;
  padding: 3px 9px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}
.btn-apply-rec:hover {
  opacity: 0.92;
}

/* 第二级图表分层级导航条：总览 ▸ 单参数曲线 */
.pie-dim-hierarchy {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 6px 10px;
  background: var(--rvs-bg-sub, #f6f7f9);
  border: 1px solid var(--rvs-border, #dfe5ec);
  border-radius: 5px;
}
.pdh-overview-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 11px;
  border-radius: 4px;
  border: 1px solid var(--rvs-border, #cbd5e1);
  background: var(--rvs-bg-panel, #ffffff);
  color: var(--rvs-text-main, #1e293b);
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}
.pdh-overview-btn.active {
  background: var(--rvs-accent, #1f6f54);
  border-color: var(--rvs-accent, #1f6f54);
  color: #ffffff;
}
.pdh-tier-tag {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 3px;
  background: rgba(15, 23, 42, 0.08);
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.pdh-overview-btn.active .pdh-tier-tag {
  background: rgba(255, 255, 255, 0.22);
  color: #ffffff;
}
.pdh-arrow {
  color: var(--rvs-text-muted, #64748b);
  font-size: 12px;
  font-weight: 700;
}
.pdh-dim-list {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.pdh-dim-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 10px;
  border-radius: 4px;
  border: 1px solid var(--rvs-border, #cbd5e1);
  background: var(--rvs-bg-panel, #ffffff);
  color: var(--rvs-text-main, #334155);
  font-size: 11.8px;
  font-weight: 600;
  cursor: pointer;
}
.pdh-dim-btn:hover {
  border-color: var(--rvs-accent, #1f6f54);
}
.pdh-dim-btn.active {
  background: var(--rvs-accent-soft, #e8f3ee);
  border-color: var(--rvs-accent, #1f6f54);
  color: var(--rvs-accent, #1f6f54);
  font-weight: 700;
}
.pdh-rank {
  font-family: 'Consolas', monospace;
  font-size: 10px;
  font-weight: 700;
  color: var(--rvs-text-muted, #64748b);
}
.pdh-dim-btn.active .pdh-rank {
  color: var(--rvs-accent, #1f6f54);
}

.pie-single-stage {
  display: block;
}
.pie-card {
  border: 1px solid var(--rvs-border, #d4dce6);
  border-radius: 5px;
  padding: 10px 12px;
  background: var(--rvs-bg-panel, #ffffff);
}
.pie-card-single {
  padding: 12px 14px;
}
.pc-hd {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 7px;
  flex-wrap: wrap;
}
.pc-hd-left {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}
.pc-hd strong {
  font-size: 13px;
  color: var(--rvs-text-main, #0f172a);
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.pc-hd-actions {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.pc-drill-hint {
  font-size: 11px;
  font-weight: 600;
  color: var(--rvs-accent, #1f6f54);
}
.btn-back-ov,
.btn-focus-one {
  background: var(--rvs-bg-sub, #f4f6f9);
  border: 1px solid var(--rvs-border, #cbd5e1);
  color: var(--rvs-text-main, #334155);
  padding: 3px 8px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}
.btn-back-ov:hover,
.btn-focus-one:hover {
  border-color: var(--rvs-accent, #1f6f54);
  color: var(--rvs-accent, #1f6f54);
}
.btn-mini-sweep {
  background: var(--rvs-accent-soft, #eaf2ef);
  border: 1px solid var(--rvs-accent, #1f6f54);
  color: var(--rvs-accent, #1f6f54);
  padding: 3px 9px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
}
.btn-mini-sweep:hover {
  background: var(--rvs-accent, #1f6f54);
  color: #ffffff;
}

.ov-bar-row:hover .ov-hit-bg {
  fill: rgba(31, 111, 84, 0.06);
}
.ov-quick-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--rvs-border, #e2e8f0);
}
.btn-ov-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 9px;
  border-radius: 4px;
  border: 1px solid var(--rvs-border, #d4dce6);
  background: var(--rvs-bg-sub, #f8fafc);
  color: var(--rvs-text-main, #1e293b);
  font-size: 11.2px;
  font-weight: 600;
  cursor: pointer;
}
.btn-ov-chip:hover {
  border-color: var(--rvs-accent, #1f6f54);
  background: var(--rvs-accent-soft, #eaf3ef);
}
.btn-ov-chip code {
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  font-weight: 700;
  color: var(--rvs-accent, #1f6f54);
}

.pc-legend {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 11px;
  color: var(--rvs-text-main, #334155);
  margin-bottom: 6px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.pc-legend i {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 2px;
  margin-right: 4px;
  vertical-align: middle;
}
.pc-legend i.lg-dash-swatch {
  width: 16px;
  height: 0;
  border-radius: 0;
  border-top: 2px dashed #334155;
  background: transparent !important;
  margin-right: 5px;
}
.lg-pred-rule {
  color: #475569;
  font-weight: 700;
  background: #f1f5f9;
  border: 1px dashed #94a3b8;
  padding: 0 6px;
  border-radius: 3px;
}
.lg-meas-rule {
  color: #14532d;
  font-weight: 700;
  background: #dcfce7;
  border: 1px solid #86efac;
  padding: 0 6px;
  border-radius: 3px;
}
.lg-band {
  color: #065f46;
  font-weight: 700;
}
.lg-cur {
  color: #0f766e;
  font-weight: 700;
}
.lg-llc {
  color: #b91c1c;
  font-weight: 700;
}
.lg-sat {
  color: #92400e;
  font-weight: 700;
}
.pie-svg {
  width: 100%;
  height: auto;
  display: block;
}

.pdh-dim-group {
  display: inline-flex;
  align-items: stretch;
  border: 1px solid var(--rvs-border, #cbd5e1);
  border-radius: 4px;
  overflow: hidden;
  background: var(--rvs-bg-panel, #ffffff);
}
.pdh-dim-group.active,
.pdh-dim-group.pinned {
  border-color: var(--rvs-accent, #1f6f54);
}
.pdh-dim-group .pdh-dim-btn {
  border: none;
  border-radius: 0;
}
.pdh-pin-btn {
  border: none;
  border-left: 1px solid var(--rvs-border, #e2e8f0);
  background: var(--rvs-bg-sub, #f8fafc);
  color: var(--rvs-text-muted, #64748b);
  padding: 0 7px;
  font-size: 11px;
  cursor: pointer;
}
.pdh-pin-btn:hover,
.pdh-pin-btn.on {
  background: var(--rvs-accent-soft, #e8f3ee);
  color: var(--rvs-accent, #1f6f54);
  font-weight: 700;
}
.btn-clear-pins {
  margin-left: auto;
  background: var(--rvs-bg-panel, #ffffff);
  border: 1px solid var(--rvs-border, #cbd5e1);
  color: var(--rvs-text-muted, #475569);
  padding: 4px 9px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}
.btn-pin-card {
  background: var(--rvs-bg-sub, #f8fafc);
  border: 1px solid var(--rvs-border, #cbd5e1);
  color: var(--rvs-text-main, #334155);
  padding: 3px 9px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}
.btn-pin-card.on {
  background: var(--rvs-accent-soft, #e8f3ee);
  border-color: var(--rvs-accent, #1f6f54);
  color: var(--rvs-accent, #1f6f54);
}
.pie-pinned-tray {
  margin-top: 4px;
  padding: 10px 12px;
  background: var(--rvs-bg-sub, #f6f8fa);
  border: 1px dashed var(--rvs-accent, #1f6f54);
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.ppt-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.ppt-left strong {
  font-size: 12.5px;
  color: var(--rvs-accent, #1f6f54);
}
.ppt-right {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.ppt-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.ppt-grid.one-col {
  grid-template-columns: 1fr;
}

.pie-quad-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}

@media (max-width: 1100px) {
  .pdh-dim-group {
  display: inline-flex;
  align-items: stretch;
  border: 1px solid var(--rvs-border, #cbd5e1);
  border-radius: 4px;
  overflow: hidden;
  background: var(--rvs-bg-panel, #ffffff);
}
.pdh-dim-group.active,
.pdh-dim-group.pinned {
  border-color: var(--rvs-accent, #1f6f54);
}
.pdh-dim-group .pdh-dim-btn {
  border: none;
  border-radius: 0;
}
.pdh-pin-btn {
  border: none;
  border-left: 1px solid var(--rvs-border, #e2e8f0);
  background: var(--rvs-bg-sub, #f8fafc);
  color: var(--rvs-text-muted, #64748b);
  padding: 0 7px;
  font-size: 11px;
  cursor: pointer;
}
.pdh-pin-btn:hover,
.pdh-pin-btn.on {
  background: var(--rvs-accent-soft, #e8f3ee);
  color: var(--rvs-accent, #1f6f54);
  font-weight: 700;
}
.btn-clear-pins {
  margin-left: auto;
  background: var(--rvs-bg-panel, #ffffff);
  border: 1px solid var(--rvs-border, #cbd5e1);
  color: var(--rvs-text-muted, #475569);
  padding: 4px 9px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}
.btn-pin-card {
  background: var(--rvs-bg-sub, #f8fafc);
  border: 1px solid var(--rvs-border, #cbd5e1);
  color: var(--rvs-text-main, #334155);
  padding: 3px 9px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}
.btn-pin-card.on {
  background: var(--rvs-accent-soft, #e8f3ee);
  border-color: var(--rvs-accent, #1f6f54);
  color: var(--rvs-accent, #1f6f54);
}
.pie-pinned-tray {
  margin-top: 4px;
  padding: 10px 12px;
  background: var(--rvs-bg-sub, #f6f8fa);
  border: 1px dashed var(--rvs-accent, #1f6f54);
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.ppt-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.ppt-left strong {
  font-size: 12.5px;
  color: var(--rvs-accent, #1f6f54);
}
.ppt-right {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.ppt-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.ppt-grid.one-col {
  grid-template-columns: 1fr;
}

.pie-quad-grid {
    grid-template-columns: 1fr;
  }
}
</style>
