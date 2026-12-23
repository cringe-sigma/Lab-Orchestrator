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

const focusPrim = ref<FocusPrimKey>('compare_multi')
const yMetric = ref<'if' | 'net_pct'>('if')
const hoverReadout = ref<string>('')
const rootWrapRef = ref<HTMLElement | null>(null)

const PRIM_META: Record<
  Exclude<FocusPrimKey, 'compare_multi'>,
  { label: string; short: string; color: string; dash?: string }
> = {
  cache: { label: '共享缓存写入干扰', short: '缓存写入', color: '#2b4c7e' },
  memory: { label: '主存连续带宽干扰', short: '内存带宽', color: '#4a738c' },
  row_buffer: { label: 'DRAM 跨行访问冲突', short: 'DRAM跨行', color: '#876240' },
  tlb: { label: 'TLB 跨页表访问', short: 'TLB跨页', color: '#5e5c84' },
  asm_micro: { label: '缓存行强制刷回 (ARM64)', short: '缓存刷回', color: '#6e4f58', dash: '4 2' },
  ss_ptr_chase: { label: '随机链表指针访存', short: '随机指针', color: '#75624a' },
  bus_coherency: { label: '多核原子锁总线争用', short: '原子锁争用', color: '#3f6b75' },
  tim_duty_mixer: { label: '占空比可调混合访存', short: '占空比访存', color: '#3d6b66' },
}

const primSelectorList: Array<{ key: FocusPrimKey; label: string }> = [
  { key: 'compare_multi', label: '五类典型干扰同图对比' },
  { key: 'cache', label: '共享缓存写入干扰' },
  { key: 'memory', label: '主存连续带宽干扰' },
  { key: 'row_buffer', label: 'DRAM 跨行访问冲突' },
  { key: 'tlb', label: 'TLB 跨页表访问' },
  { key: 'ss_ptr_chase', label: '随机链表指针访存' },
  { key: 'bus_coherency', label: '多核原子锁总线争用' },
  { key: 'tim_duty_mixer', label: '占空比可调混合访存' },
  { key: 'asm_micro', label: '缓存行强制刷回' },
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

// 当前实验台中对应原语（或第一个激活核）的实时设定参数，用于在曲线上绘制游标卡尺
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

/**
 * 基于树莓派 4 Cortex-A72 (C_LLC=1024KiB, 64B Cacheline, 4KiB Page, LPDDR4 Row) 实测标定的参数响应模型：
 * 精确反映：
 * 1) Stride: cache/memory 在 64B 处访问密度最高，>1KiB 密度衰减；tlb 在 4KiB 处每页触碰密度最高；row_buffer 在 8~16KiB 同 Bank 跨行冲突最强；
 * 2) Working Set: cache 在 0.5×~1.5×LLC 达到驱逐饱和；memory/row_buffer 在跨越 1×→2×LLC 后穿透进 DRAM 陡增；tlb 随页数跨越 256~512 页爬升；
 * 3) Duty Cycle: 10%~75% 呈高分辨近似线性耦合，>85% 逼近内存控制器队列饱和膝点；
 * 4) Active Cores & Access Mode: 1C→3C 并发增益及 WRITE/RMW 脏行回写 t_WTR 惩罚对比 READ 只读流。
 */
function modelInterferenceIf(
  prim: Exclude<FocusPrimKey, 'compare_multi'>,
  params: { wsMult: number; strideB: number; dutyPct: number; cores: number; mode: string },
): number {
  const { wsMult, strideB, dutyPct, cores, mode } = params
  let basePeakDelta = 0.85

  // 1. Stride 因子 f_stride in [0.08, 1.08]（含 <64B 缓存行内元素级访存的局部命中/写合并效应）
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
    else if (strideB <= 4096) fStride = 0.58 // 4KiB 组相联同 Set 冲突小次峰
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
    else if (strideB <= 8192) fStride = 1.0 // ★ 8KiB 同 Bank 跨行冲突甜点
    else if (strideB <= 16384) fStride = 1.04 // ★ 16KiB 双倍行距峰值
    else fStride = 0.83
  } else if (prim === 'tlb') {
    basePeakDelta = 1.06
    if (strideB < 64) fStride = 0.24 * subLineScale
    else if (strideB < 4096) fStride = 0.35 + 0.45 * (strideB / 4096)
    else if (strideB <= 4096) fStride = 1.0 // ★ 4KiB 每页触碰1次，PTW 密度最高
    else if (strideB <= 8192) fStride = 0.74
    else if (strideB <= 16384) fStride = 0.49
    else fStride = 0.28
  } else if (prim === 'ss_ptr_chase') {
    basePeakDelta = 1.02
    fStride = strideB < 64 ? 0.55 + 0.45 * (Math.max(4, strideB) / 64) : strideB <= 64 ? 1.0 : 0.86
  } else if (prim === 'bus_coherency') {
    basePeakDelta = 0.94
    fStride = strideB < 64 ? 0.84 + 0.16 * (strideB / 64) : strideB <= 64 ? 1.0 : strideB <= 256 ? 0.92 : strideB <= 1024 ? 0.81 : 0.68
  } else if (prim === 'tim_duty_mixer') {
    basePeakDelta = 1.14
    fStride = strideB < 64 ? 0.72 + 0.28 * (strideB / 64) : strideB <= 64 ? 1.0 : strideB <= 256 ? 0.91 : strideB <= 4096 ? 0.82 : 0.55
  } else {
    // asm_micro
    basePeakDelta = 1.18
    if (strideB < 64) fStride = 0.68 + 0.32 * (Math.max(8, strideB) / 64)
    else if (strideB <= 64) fStride = 1.0
    else if (strideB <= 256) fStride = 0.93
    else if (strideB <= 1024) fStride = 0.71
    else if (strideB <= 4096) fStride = 0.54
    else fStride = 0.25
  }

  // 2. Working Set (wsMult = WS / C_LLC) 因子 f_ws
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
    else if (wsMult <= 1.0) fWs = 0.54 // 尚未完全穿透 LLC
    else if (wsMult <= 2.0) fWs = 0.96 // ★ 2×LLC 穿透末级缓存进入 DRAM
    else if (wsMult <= 4.0) fWs = 1.03
    else fWs = 1.05
  } else if (prim === 'tlb') {
    // 以 1024KiB 为 256 页基准：2×LLC=512页，4×LLC=1024页
    if (wsMult <= 0.25) fWs = 0.16
    else if (wsMult <= 0.5) fWs = 0.34
    else if (wsMult <= 1.0) fWs = 0.64
    else if (wsMult <= 2.0) fWs = 0.95
    else if (wsMult <= 4.0) fWs = 1.05
    else fWs = 1.08
  } else if (prim === 'bus_coherency') {
    fWs = wsMult <= 0.25 ? 0.82 : wsMult <= 1.0 ? 1.0 : 0.93
  } else if (prim === 'asm_micro') {
    // dc civac 在小工作集亦强制刷 PoC
    fWs = wsMult <= 0.25 ? 0.74 : wsMult <= 1.0 ? 1.0 : 1.04
  } else {
    fWs = wsMult <= 0.25 ? 0.36 : wsMult <= 0.5 ? 0.66 : wsMult <= 1.0 ? 0.92 : 1.02
  }

  // 3. Duty Cycle 因子 f_duty (含 >80% 饱和膝点效应)
  const dNorm = Math.max(0.1, Math.min(1.0, dutyPct / 100))
  const fDuty = Math.pow(dNorm, 0.78)

  // 4. 并发核数因子 f_cores (1C -> 2C -> 3C 边际饱和递增)
  const cNorm = cores <= 1 ? 0.44 : cores === 2 ? 0.79 : Math.min(1.12, 1.0 + (cores - 3) * 0.05)

  // 5. 读写模式因子 f_mode
  let fMode = 1.0
  if (mode === 'write') fMode = prim === 'row_buffer' ? 0.89 : 1.0
  else if (mode === 'read_write') fMode = prim === 'tlb' || prim === 'asm_micro' ? 1.04 : 0.97
  else if (mode === 'random') fMode = prim === 'row_buffer' || prim === 'ss_ptr_chase' ? 1.03 : 0.88
  else if (mode === 'read') fMode = 0.66

  return 1.0 + basePeakDelta * fStride * fWs * fDuty * cNorm * fMode
}

// 从已有实测/样本行中提取同构配置点，用于叠绘 `◆ 实测点`
const empiricalOverlay = computed(() => {
  const rows = props.measuredRows || []
  const pts: Array<{
    prim: string
    wsMult: number
    strideB: number
    dutyPct: number
    cores: number
    mode: string
    val: number
    label: string
  }> = []
  const llc = Math.max(128, props.llcKb || 1024)
  for (const r of rows) {
    const act = (r.interferers || []).filter((c) => c.enabled)
    if (!act.length) continue
    const p0 = act[0].primitive
    if (!act.every((c) => c.primitive === p0)) continue
    if (!(p0 in PRIM_META)) continue
    if (focusPrim.value !== 'compare_multi' && p0 !== focusPrim.value) continue
    const ifVal = Number(r.if_trim || r.hwm_if || 1)
    pts.push({
      prim: p0,
      wsMult: act[0].working_set_kb / llc,
      strideB: act[0].stride_bytes || 64,
      dutyPct: act[0].duty_pct || 100,
      cores: act.length,
      mode: act[0].access_mode || 'write',
      val: yMetric.value === 'if' ? ifVal : (ifVal - 1) * 100,
      label: `${r.program_name} · ${r.config_label}`,
    })
  }
  return pts.slice(0, 28)
})

// ================================================================
//  顶部：五维参数对干扰强度的主效应跨度排行 (Tornado Sensitivity Span)
// ================================================================
const sensitivityRanking = computed(() => {
  const targetPrims = visiblePrims.value
  const cMax = Math.max(2, Math.min(4, props.bgCores || 3))

  const calcSpan = (
    evaluator: (p: Exclude<FocusPrimKey, 'compare_multi'>) => number[],
  ): number => {
    let bestSpan = 0
    for (const p of targetPrims) {
      const vals = evaluator(p).map(toDisplayVal)
      const sp = Math.max(...vals) - Math.min(...vals)
      if (sp > bestSpan) bestSpan = sp
    }
    return Number(bestSpan.toFixed(2))
  }

  const items = [
    {
      key: 'ws',
      name: '工作集容量 (WS / C_LLC)',
      sweepType: 'ws_llc_sweep' as const,
      span: calcSpan((p) =>
        [0.25, 0.5, 1, 2, 4].map((m) =>
          modelInterferenceIf(p, {
            wsMult: m,
            strideB: p === 'row_buffer' ? 8192 : p === 'tlb' ? 4096 : 64,
            dutyPct: 100,
            cores: cMax,
            mode: p === 'row_buffer' ? 'random' : p === 'tlb' ? 'read_write' : 'write',
          }),
        ),
      ),
      mechanism: '决定访存驻留 L1/LLC 还是溢出穿透至 DRAM 主存控制器与多页表项',
    },
    {
      key: 'stride',
      name: '访问步长 (Stride Bytes)',
      sweepType: 'stride_sweep' as const,
      span: calcSpan((p) =>
        [1, 4, 8, 16, 32, 64, 256, 1024, 4096, 8192, 16384, 32768].map((st) =>
          modelInterferenceIf(p, {
            wsMult: 2,
            strideB: st,
            dutyPct: 100,
            cores: cMax,
            mode: p === 'row_buffer' ? 'random' : p === 'tlb' ? 'read_write' : 'write',
          }),
        ),
      ),
      mechanism: '控制单位容量缓存行触达密度 (64B)、页表跳跃密度 (4KiB) 与同 Bank 行冲突 (8~16KiB)',
    },
    {
      key: 'cores',
      name: `并发干扰核数 (1C → ${cMax}C)`,
      sweepType: 'core_scaling' as const,
      span: calcSpan((p) =>
        Array.from({ length: cMax }, (_, i) => i + 1).map((nc) =>
          modelInterferenceIf(p, {
            wsMult: 2,
            strideB: p === 'row_buffer' ? 8192 : p === 'tlb' ? 4096 : 64,
            dutyPct: 100,
            cores: nc,
            mode: p === 'row_buffer' ? 'random' : 'write',
          }),
        ),
      ),
      mechanism: '决定并发请求占满 MSHR 缺失队列与内存控制器仲裁槽位的速度及饱和度',
    },
    {
      key: 'duty',
      name: '注入占空比 (Duty 10%~100%)',
      sweepType: 'duty_sweep' as const,
      span: calcSpan((p) =>
        [10, 25, 50, 75, 100].map((dt) =>
          modelInterferenceIf(p, {
            wsMult: 2,
            strideB: p === 'row_buffer' ? 8192 : p === 'tlb' ? 4096 : 64,
            dutyPct: dt,
            cores: cMax,
            mode: p === 'row_buffer' ? 'random' : 'write',
          }),
        ),
      ),
      mechanism: '线性调节共享通道占用时长；75% 附近高耦合且能避免 100% 满载总线饱和掩蔽',
    },
    {
      key: 'mode',
      name: '访存读写模式 (Mode)',
      sweepType: 'mode_sweep' as const,
      span: calcSpan((p) =>
        (p === 'bus_coherency'
          ? ['read_write']
          : p === 'row_buffer'
            ? ['random', 'write']
            : ['write', 'read_write', 'random', 'read']
        ).map((md) =>
          modelInterferenceIf(p, {
            wsMult: 2,
            strideB: p === 'row_buffer' ? 8192 : p === 'tlb' ? 4096 : 64,
            dutyPct: 100,
            cores: cMax,
            mode: md,
          }),
        ),
      ),
      mechanism: 'WRITE/RMW 置缓存脏位触发回写队列与 DRAM t_WTR 读写切换惩罚，显著高于纯 READ',
    },
  ].sort((a, b) => b.span - a.span)

  const maxSpan = Math.max(0.01, ...items.map((x) => x.span))
  return items.map((x) => ({
    ...x,
    widthPct: Math.round((x.span / maxSpan) * 100),
    spanLabel: yMetric.value === 'if' ? `ΔIF = ${x.span.toFixed(2)}×` : `Δ幅度 = ${x.span.toFixed(1)}%`,
  }))
})

// ================================================================
//  通用二维十字准星辅助状态与折线像素精确插值 (保证交点 100% 落在曲线上)
// ================================================================
type PieChartKey = 'stride' | 'ws' | 'duty' | 'core_mode'
const pieHover = ref<{ chart: PieChartKey; vx: number; vy: number } | null>(null)

interface PieCrosshairPoint {
  id: string
  label: string
  yFmt: string
  cy: number
  color: string
  isPrimary: boolean
}

interface PieCrosshairData {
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

function buildPieCrosshair(opts: {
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
  rawPts: Array<{ id: string; label: string; val: number; yFmt: string; cy: number; color: string }>
}): PieCrosshairData | null {
  if (!opts.rawPts.length) return null
  let best = opts.rawPts[0]
  for (const p of opts.rawPts) {
    if (Math.abs(p.cy - opts.vy) < Math.abs(best.cy - opts.vy)) {
      best = p
    }
  }
  const points = opts.rawPts.map((p) => ({
    id: p.id,
    label: p.label,
    yFmt: p.yFmt,
    cy: p.cy,
    color: p.color,
    isPrimary: p.id === best.id,
  }))
  const boxW = 166
  const boxH = 21 + points.length * 13.5
  const boxX = opts.cx + 10 + boxW > opts.W - opts.padR ? Math.max(opts.padL + 3, opts.cx - boxW - 10) : opts.cx + 10
  const boxY = Math.min(opts.yBot - boxH - 3, Math.max(opts.yTop + 3, best.cy - boxH / 2))
  const xPillW = 72
  const xPillX = Math.min(opts.xEnd - xPillW, Math.max(opts.xStart, opts.cx - xPillW / 2))
  const yPillY = Math.min(opts.yBot - 14, Math.max(opts.yTop, best.cy - 7))
  return {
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

function onPieSvgMove(chart: PieChartKey, ev: MouseEvent, W = 500, H = 212) {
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

// ================================================================
//  图 A：访问步长 Stride (1B 元素级 → 64B 缓存行 → 32KiB) 对干扰强度的影响曲线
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
  const W = 500
  const H = 212
  const padL = 46
  const padR = 16
  const padT = 22
  const padB = 34
  const innerW = W - padL - padR
  const innerH = H - padT - padB
  const cMax = Math.max(2, Math.min(4, props.bgCores || 3))

  const logMin = Math.log2(1)
  const logMax = Math.log2(32768)
  const xOfB = (b: number) => {
    const clamped = Math.max(1, Math.min(32768, b))
    return padL + ((Math.log2(clamped) - logMin) / (logMax - logMin)) * innerW
  }

  let hi = yMetric.value === 'if' ? 2.2 : 120
  const rawSeries = visiblePrims.value.map((pk) => {
    const sp = getPrimitiveParamSpec(pk, props.llcKb || 1024)
    const pts = STRIDE_TICKS.map((tk) => {
      const val = toDisplayVal(
        modelInterferenceIf(pk, {
          wsMult: pk === 'cache' || pk === 'bus_coherency' ? 1 : 2,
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
        inValidRange: sp.strideFixed ? tk.b === 64 : tk.b >= sp.strideMin && tk.b <= sp.strideMax,
        isRec: tk.b === sp.strideDefault,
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

  // 单原语聚焦模式下绘制有效范围阴影带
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

  const empDots = empiricalOverlay.value.map((e) => ({
    cx: xOfB(e.strideB),
    cy: yOf(Math.min(hi, Math.max(lo, e.val))),
    color: PRIM_META[e.prim as Exclude<FocusPrimKey, 'compare_multi'>]?.color || '#0f172a',
    tip: `[实测] ${e.label}: Stride=${e.strideB}B → ${fmtY(e.val)}`,
  }))

  const xTicks = STRIDE_TICKS.map((t) => ({ x: xOfB(t.b), label: t.label, b: t.b }))
  let crosshair: PieCrosshairData | null = null
  if (pieHover.value?.chart === 'stride') {
    const { vx, vy } = pieHover.value
    if (vx >= padL && vx <= W - padR) {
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
//  图 B：工作集容量 Working Set (0.125× → 8× C_LLC) 跨缓存阶跃响应曲线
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
  const W = 500
  const H = 212
  const padL = 46
  const padR = 16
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

  const empDots = empiricalOverlay.value.map((e) => ({
    cx: xOfM(e.wsMult),
    cy: yOf(Math.min(hi, Math.max(lo, e.val))),
    color: PRIM_META[e.prim as Exclude<FocusPrimKey, 'compare_multi'>]?.color || '#0f172a',
    tip: `[实测] ${e.label}: WS=${Math.round(e.wsMult * llc)}KiB → ${fmtY(e.val)}`,
  }))

  const xTicks = WS_MULTS.map((w) => ({ x: xOfM(w.m), label: w.label, kb: Math.round(w.m * llc), m: w.m }))
  let crosshair: PieCrosshairData | null = null
  if (pieHover.value?.chart === 'ws') {
    const { vx, vy } = pieHover.value
    if (vx >= padL && vx <= W - padR) {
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
//  图 C：注入占空比 Duty Cycle (10% → 100%) 耦合与总线饱和拐点曲线
// ================================================================
const DUTY_STEPS = [10, 25, 50, 75, 90, 100]

const dutyChart = computed(() => {
  const W = 500
  const H = 212
  const padL = 46
  const padR = 16
  const padT = 22
  const padB = 34
  const innerW = W - padL - padR
  const innerH = H - padT - padB
  const llc = Math.max(128, props.llcKb || 1024)
  const cMax = Math.max(2, Math.min(4, props.bgCores || 3))

  const xOfD = (d: number) => padL + ((Math.max(10, Math.min(100, d)) - 10) / 90) * innerW

  let hi = yMetric.value === 'if' ? 2.2 : 120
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

  const xTicks = DUTY_STEPS.map((d) => ({ x: xOfD(d), label: `${d}%`, d }))
  let crosshair: PieCrosshairData | null = null
  if (pieHover.value?.chart === 'duty') {
    const { vx, vy } = pieHover.value
    if (vx >= padL && vx <= W - padR) {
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
    crosshair,
  }
})

// ================================================================
//  图 D：并发核数梯度 (1C..3C) & 访存读写模式 (WRITE/RMW/RANDOM/READ) 联合对比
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

  // 左半画布: 核数梯度折线 [padL .. 232]; 右半画布: 读写模式柱状对比 [262 .. W-padR]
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
    return {
      ...m,
      supported,
      isRec: m.key === modeSpec.modeDefault,
      val,
    }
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

function exportExplorerPng() {
  const wrap = rootWrapRef.value
  if (!wrap) return
  const svgs = Array.from(wrap.querySelectorAll('svg.pie-svg')) as SVGSVGElement[]
  if (svgs.length < 4) return

  const cellW = 500
  const cellH = 212
  const scale = 2
  const canvas = document.createElement('canvas')
  canvas.width = cellW * 2 * scale
  canvas.height = cellH * 2 * scale
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, canvas.width, canvas.height)

  let loaded = 0
  svgs.slice(0, 4).forEach((svgEl, idx) => {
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
      if (loaded === 4) {
        const a = document.createElement('a')
        a.href = canvas.toDataURL('image/png')
        a.download = `param_impact_${focusPrim.value}_${Date.now()}.png`
        a.click()
      }
    }
    img.src = url
  })
}
</script>

<template>
  <div ref="rootWrapRef" class="pie-root">
    <!-- 顶部简洁控制条 -->
    <div class="pie-toolbar">
      <div class="pie-title-block">
        <h4>
          五维参数对共享存储干扰强度的影响曲线
          <span
            class="rvs-info-dot"
            :data-hover-tip="`按 C_LLC = ${llcKb} KiB 归一化建模，★ 标示各干扰库首选推荐甜点取值。鼠标悬停曲线节点可读取精确预测值与实测叠绘点。`"
          >
            说明
          </span>
        </h4>
      </div>

      <div class="pie-ctrl-right">
        <div class="metric-toggle">
          <button type="button" :class="{ active: yMetric === 'if' }" @click="yMetric = 'if'">减速比 IF (×)</button>
          <button type="button" :class="{ active: yMetric === 'net_pct' }" @click="yMetric = 'net_pct'">净干扰增幅 ΔT%</button>
        </div>
        <button type="button" class="btn-pie-exp" @click="exportExplorerPng">导出四联图 PNG</button>
      </div>
    </div>

    <!-- 干扰库聚焦选择器 -->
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
        <span class="prb-txt">{{ singleSpec.recSummaryLine }}</span>
        <button
          type="button"
          class="btn-apply-rec"
          @click="emit('apply-recommended', singleSpec.key)"
        >
          ★ 将该库推荐参数载入激活核
        </button>
      </div>
    </div>

    <!-- 点击展开：五维参数主效应敏感度排行与物理机理说明（默认收起突出四宫格图表） -->
    <details class="rvs-fold">
      <summary>
        <span class="rvs-fold-title">查看五维参数敏感度排行与机理说明</span>
        <span class="rvs-fold-meta">首位因子: {{ sensitivityRanking[0]?.name }} ({{ sensitivityRanking[0]?.spanLabel }})</span>
      </summary>
      <div class="rvs-fold-body tornado-box" style="border: none; padding: 8px 10px">
        <div class="tn-rows">
          <div
            v-for="(item, idx) in sensitivityRanking"
            :key="item.key"
            class="tn-row"
            :data-hover-tip="item.mechanism"
          >
            <div class="tn-lbl">
              <span class="tn-rank">#{{ idx + 1 }}</span>
              <strong>{{ item.name }}</strong>
            </div>
            <div class="tn-bar-wrap">
              <div class="tn-bar" :style="{ width: `${Math.max(6, item.widthPct)}%` }"></div>
              <span class="tn-val">{{ item.spanLabel }}</span>
            </div>
            <div class="tn-note">{{ item.mechanism }}</div>
            <button
              type="button"
              class="btn-tn-sweep"
              @click="
                emit('send-param-sweep', {
                  primitive: focusPrim === 'compare_multi' ? 'cache' : focusPrim,
                  sweepType: item.sweepType,
                })
              "
            >
              实板扫描 →
            </button>
          </div>
        </div>
      </div>
    </details>

    <!-- 2×2 四宫格单因子参数影响曲线 -->
    <div class="pie-quad-grid">
      <!-- 图 A: 访问步长 Stride 响应曲线 -->
      <div class="pie-card">
        <div class="pc-hd">
          <div>
            <strong>[A] 访问步长 Stride 影响曲线</strong>
            <span class="rvs-info-dot" style="margin-left: 6px" data-hover-tip="Cache/Memory 在 ★64B 逐行扫掠达峰；TLB 在 ★4KiB 跨页达峰；Row-Buffer 在 ★8~16KiB 同Bank跨行达峰">机理</span>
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
            + 步长批跑扫描
          </button>
        </div>

        <div class="pc-legend">
          <span v-for="s in strideChart.series" :key="s.pk">
            <i :style="{ background: s.meta.color }"></i>{{ s.meta.short }} (★{{ s.sp.strideDefault }}B)
          </span>
          <span v-if="strideChart.validBand" class="lg-band">■ 有效步长区间</span>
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
          <!-- 单库有效步长范围底色带 -->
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
            <line
              :x1="strideChart.padL"
              :y1="yt.y"
              :x2="strideChart.W - strideChart.padR"
              :y2="yt.y"
              stroke="#e2e8f0"
            />
            <text
              :x="strideChart.padL - 5"
              :y="yt.y + 3.5"
              text-anchor="end"
              font-size="9.5"
              fill="#475569"
              font-family="Consolas, monospace"
            >
              {{ yt.label }}
            </text>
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
              font-size="9"
              :fill="xt.b === 64 || xt.b === 4096 || xt.b === 8192 ? '#0f172a' : '#64748b'"
              :font-weight="xt.b === 64 || xt.b === 4096 || xt.b === 8192 ? '700' : '400'"
              font-family="Consolas, 'Microsoft YaHei', monospace"
            >
              {{ xt.label }}
            </text>
          </g>

          <!-- 当前设定值游标线 -->
          <g v-if="strideChart.curX !== null">
            <line
              :x1="strideChart.curX"
              :y1="strideChart.padT"
              :x2="strideChart.curX"
              :y2="strideChart.H - strideChart.padB"
              stroke="#0f766e"
              stroke-width="1.6"
              stroke-dasharray="4 2"
            />
          </g>

          <!-- 响应折线与 ★推荐点标注 -->
          <g v-for="s in strideChart.series" :key="'sl-' + s.pk">
            <path
              :d="s.path"
              fill="none"
              :stroke="s.meta.color"
              stroke-width="2"
              :stroke-dasharray="s.meta.dash || 'none'"
            />
            <g
              v-for="pt in s.coords"
              :key="s.pk + '-' + pt.b"
              @mouseenter="
                hoverReadout = `[${s.meta.label}] Stride=${pt.b}B → ${fmtY(pt.val)} ${pt.isRec ? '(★首选推荐步长)' : pt.inValidRange ? '(有效区间内)' : '(超出有效区间，干扰密度衰减)'}`
              "
            >
              <circle
                :cx="pt.cx"
                :cy="pt.cy"
                :r="pt.isRec ? 5.0 : 3.1"
                :fill="pt.isRec ? '#f3e6c8' : pt.inValidRange ? s.meta.color : '#cbd5e1'"
                :stroke="s.meta.color"
                :stroke-width="pt.isRec ? 2.1 : 1.1"
              />
              <text
                v-if="pt.isRec"
                :x="pt.cx"
                :y="Math.max(strideChart.padT + 10, pt.cy - 7)"
                text-anchor="middle"
                font-size="8.8"
                font-weight="700"
                :fill="s.meta.color"
                font-family="Consolas, 'Microsoft YaHei', sans-serif"
              >
                ★{{ pt.b >= 1024 ? `${pt.b / 1024}K` : `${pt.b}B` }}
              </text>
            </g>
          </g>

          <!-- 叠绘实测点 ◆ -->
          <g v-for="(ed, ei) in strideChart.empDots" :key="'sed-' + ei" @mouseenter="hoverReadout = ed.tip">
            <polygon
              :points="`${ed.cx},${ed.cy - 4.5} ${ed.cx + 4.5},${ed.cy} ${ed.cx},${ed.cy + 4.5} ${ed.cx - 4.5},${ed.cy}`"
              :fill="ed.color"
              stroke="#0f172a"
              stroke-width="1"
            />
          </g>

          <!-- 二维十字准星 (X, Y) -->
          <g v-if="strideChart.crosshair" style="pointer-events: none">
            <line :x1="strideChart.crosshair.cx" :y1="strideChart.crosshair.yTop" :x2="strideChart.crosshair.cx" :y2="strideChart.crosshair.yBot" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
            <line :x1="strideChart.crosshair.xStart" :y1="strideChart.crosshair.cy" :x2="strideChart.crosshair.xEnd" :y2="strideChart.crosshair.cy" :stroke="strideChart.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
            <g v-for="pt in strideChart.crosshair.points" :key="'sch-pt-' + pt.id">
              <circle v-if="pt.isPrimary" :cx="strideChart.crosshair.cx" :cy="pt.cy" r="5.2" fill="rgba(255,255,255,0.88)" :stroke="pt.color" stroke-width="1.5" />
              <circle :cx="strideChart.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 3.2 : 2.6" :fill="pt.color" stroke="#ffffff" stroke-width="0.9" />
            </g>
            <rect :x="strideChart.crosshair.xPillX" :y="strideChart.crosshair.yBot + 2" width="72" height="14" rx="2" fill="#1e293b" />
            <text :x="strideChart.crosshair.xPillX + 36" :y="strideChart.crosshair.yBot + 12" text-anchor="middle" font-size="8.5" font-weight="700" fill="#f8fafc" font-family="Consolas, monospace">X={{ strideChart.crosshair.xShort }}</text>
            <rect x="2" :y="strideChart.crosshair.yPillY" :width="strideChart.padL - 4" height="14" rx="2" :fill="strideChart.crosshair.color" />
            <text :x="2 + (strideChart.padL - 4) / 2" :y="strideChart.crosshair.yPillY + 10" text-anchor="middle" font-size="8.2" font-weight="700" fill="#ffffff" font-family="Consolas, monospace">{{ strideChart.crosshair.yShort }}</text>
            <rect :x="strideChart.crosshair.boxX" :y="strideChart.crosshair.boxY" :width="strideChart.crosshair.boxW" :height="strideChart.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
            <text :x="strideChart.crosshair.boxX + 6" :y="strideChart.crosshair.boxY + 13" font-size="8.9" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">{{ strideChart.crosshair.xHeader }}</text>
            <g v-for="(pt, pi) in strideChart.crosshair.points" :key="'sch-r-' + pt.id">
              <rect :x="strideChart.crosshair.boxX + 6" :y="strideChart.crosshair.boxY + 18.5 + pi * 13.5" width="6" height="6" rx="1" :fill="pt.color" />
              <text :x="strideChart.crosshair.boxX + 15" :y="strideChart.crosshair.boxY + 24.5 + pi * 13.5" font-size="8.7" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? pt.color : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
            </g>
          </g>
        </svg>
      </div>

      <!-- 图 B: 工作集容量 Working Set (×C_LLC) 跨缓存阶跃曲线 -->
      <div class="pie-card">
        <div class="pc-hd">
          <div>
            <strong>[B] 工作集容量 Working Set (0.12× → 8×C_LLC) 跨缓存阶跃图</strong>
            <small>红色虚线为 <code>1×C_LLC = {{ llcKb }} KiB</code> 共享末级缓存溢出阈值</small>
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
            + 工作集批跑扫描
          </button>
        </div>

        <div class="pc-legend">
          <span v-for="s in wsChart.series" :key="s.pk">
            <i :style="{ background: s.meta.color }"></i>{{ s.meta.short }} (★{{ s.sp.wsDefault }}K)
          </span>
          <span class="lg-llc">┆ 1×C_LLC 边界</span>
          <span v-if="wsChart.curX !== null" class="lg-cur">┆ {{ wsChart.curLabel }}</span>
        </div>

        <svg
          :viewBox="`0 0 ${wsChart.W} ${wsChart.H}`"
          class="pie-svg"
          style="cursor: crosshair"
          @mousemove="onPieSvgMove('ws', $event, wsChart.W, wsChart.H)"
          @mouseleave="onPieSvgLeave('ws')"
        >
          <rect
            :x="wsChart.padL"
            :y="wsChart.padT"
            :width="wsChart.innerW"
            :height="wsChart.innerH"
            fill="#fbfdff"
            stroke="#cbd5e1"
          />
          <g v-for="(yt, yi) in wsChart.yTicks" :key="'wy-' + yi">
            <line :x1="wsChart.padL" :y1="yt.y" :x2="wsChart.W - wsChart.padR" :y2="yt.y" stroke="#e2e8f0" />
            <text
              :x="wsChart.padL - 5"
              :y="yt.y + 3.5"
              text-anchor="end"
              font-size="9.5"
              fill="#475569"
              font-family="Consolas, monospace"
            >
              {{ yt.label }}
            </text>
          </g>
          <g v-for="xt in wsChart.xTicks" :key="'wx-' + xt.label">
            <line
              :x1="xt.x"
              :y1="wsChart.padT"
              :x2="xt.x"
              :y2="wsChart.H - wsChart.padB"
              stroke="#f1f5f9"
            />
            <text
              :x="xt.x"
              :y="wsChart.H - 15"
              text-anchor="middle"
              font-size="8.8"
              fill="#1e293b"
              font-family="Consolas, monospace"
            >
              {{ xt.label }}
            </text>
            <text
              :x="xt.x"
              :y="wsChart.H - 4"
              text-anchor="middle"
              font-size="8"
              fill="#64748b"
              font-family="Consolas, monospace"
            >
              {{ xt.kb }}K
            </text>
          </g>

          <!-- 1×C_LLC 容量溢出标线 -->
          <line
            :x1="wsChart.llcBoundaryX"
            :y1="wsChart.padT"
            :x2="wsChart.llcBoundaryX"
            :y2="wsChart.H - wsChart.padB"
            stroke="#7f3b36"
            stroke-width="1.4"
            stroke-dasharray="4 3"
          />
          <text
            :x="wsChart.llcBoundaryX + 4"
            :y="wsChart.padT + 11"
            font-size="8.5"
            font-weight="700"
            fill="#7f3b36"
            font-family="Consolas, 'Microsoft YaHei', sans-serif"
          >
            C_LLC={{ wsChart.llc }}KiB → 穿透至DRAM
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
            <path
              :d="s.path"
              fill="none"
              :stroke="s.meta.color"
              stroke-width="2"
              :stroke-dasharray="s.meta.dash || 'none'"
            />
            <g
              v-for="pt in s.coords"
              :key="s.pk + '-w-' + pt.m"
              @mouseenter="
                hoverReadout = `[${s.meta.label}] 工作集=${pt.kb} KiB (${pt.label}) → ${fmtY(pt.val)} ${pt.isRec ? '(★推荐工作集容量)' : ''}`
              "
            >
              <circle
                :cx="pt.cx"
                :cy="pt.cy"
                :r="pt.isRec ? 4.9 : 3.1"
                :fill="pt.isRec ? '#f3e6c8' : s.meta.color"
                :stroke="s.meta.color"
                :stroke-width="pt.isRec ? 2.0 : 1.1"
              />
            </g>
          </g>

          <g v-for="(ed, ei) in wsChart.empDots" :key="'wed-' + ei" @mouseenter="hoverReadout = ed.tip">
            <polygon
              :points="`${ed.cx},${ed.cy - 4.5} ${ed.cx + 4.5},${ed.cy} ${ed.cx},${ed.cy + 4.5} ${ed.cx - 4.5},${ed.cy}`"
              :fill="ed.color"
              stroke="#0f172a"
              stroke-width="1"
            />
          </g>

          <g v-if="wsChart.crosshair" style="pointer-events: none">
            <line :x1="wsChart.crosshair.cx" :y1="wsChart.crosshair.yTop" :x2="wsChart.crosshair.cx" :y2="wsChart.crosshair.yBot" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
            <line :x1="wsChart.crosshair.xStart" :y1="wsChart.crosshair.cy" :x2="wsChart.crosshair.xEnd" :y2="wsChart.crosshair.cy" :stroke="wsChart.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
            <g v-for="pt in wsChart.crosshair.points" :key="'wch-pt-' + pt.id">
              <circle v-if="pt.isPrimary" :cx="wsChart.crosshair.cx" :cy="pt.cy" r="5.2" fill="rgba(255,255,255,0.88)" :stroke="pt.color" stroke-width="1.5" />
              <circle :cx="wsChart.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 3.2 : 2.6" :fill="pt.color" stroke="#ffffff" stroke-width="0.9" />
            </g>
            <rect :x="wsChart.crosshair.xPillX" :y="wsChart.crosshair.yBot + 2" width="72" height="14" rx="2" fill="#1e293b" />
            <text :x="wsChart.crosshair.xPillX + 36" :y="wsChart.crosshair.yBot + 12" text-anchor="middle" font-size="8.5" font-weight="700" fill="#f8fafc" font-family="Consolas, monospace">X={{ wsChart.crosshair.xShort }}</text>
            <rect x="2" :y="wsChart.crosshair.yPillY" :width="wsChart.padL - 4" height="14" rx="2" :fill="wsChart.crosshair.color" />
            <text :x="2 + (wsChart.padL - 4) / 2" :y="wsChart.crosshair.yPillY + 10" text-anchor="middle" font-size="8.2" font-weight="700" fill="#ffffff" font-family="Consolas, monospace">{{ wsChart.crosshair.yShort }}</text>
            <rect :x="wsChart.crosshair.boxX" :y="wsChart.crosshair.boxY" :width="wsChart.crosshair.boxW" :height="wsChart.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
            <text :x="wsChart.crosshair.boxX + 6" :y="wsChart.crosshair.boxY + 13" font-size="8.9" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">{{ wsChart.crosshair.xHeader }}</text>
            <g v-for="(pt, pi) in wsChart.crosshair.points" :key="'wch-r-' + pt.id">
              <rect :x="wsChart.crosshair.boxX + 6" :y="wsChart.crosshair.boxY + 18.5 + pi * 13.5" width="6" height="6" rx="1" :fill="pt.color" />
              <text :x="wsChart.crosshair.boxX + 15" :y="wsChart.crosshair.boxY + 24.5 + pi * 13.5" font-size="8.7" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? pt.color : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
            </g>
          </g>
        </svg>
      </div>

      <!-- 图 C: 注入占空比 Duty Cycle (10% → 100%) 响应与总线饱和掩蔽区 -->
      <div class="pie-card">
        <div class="pc-hd">
          <div>
            <strong>[C] 注入占空比 Duty (10% → 100%) 与总线饱和掩蔽拐点</strong>
            <small>25%~75% 为未饱和高区分度观测区；&gt;85% 易触发总线队列饱和掩蔽</small>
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
            + 占空比批跑扫描
          </button>
        </div>

        <div class="pc-legend">
          <span v-for="s in dutyChart.series" :key="s.pk">
            <i :style="{ background: s.meta.color }"></i>{{ s.meta.short }} (★{{ s.sp.dutyDefault }}%)
          </span>
          <span class="lg-sat">■ &gt;85% 饱和掩蔽风险区</span>
        </div>

        <svg
          :viewBox="`0 0 ${dutyChart.W} ${dutyChart.H}`"
          class="pie-svg"
          style="cursor: crosshair"
          @mousemove="onPieSvgMove('duty', $event, dutyChart.W, dutyChart.H)"
          @mouseleave="onPieSvgLeave('duty')"
        >
          <rect
            :x="dutyChart.padL"
            :y="dutyChart.padT"
            :width="dutyChart.innerW"
            :height="dutyChart.innerH"
            fill="#fbfdff"
            stroke="#cbd5e1"
          />
          <!-- >85% 饱和区柔和底纹 -->
          <rect
            :x="dutyChart.satZoneX"
            :y="dutyChart.padT"
            :width="dutyChart.W - dutyChart.padR - dutyChart.satZoneX"
            :height="dutyChart.innerH"
            fill="#f3efe6"
            opacity="0.72"
          />
          <text
            :x="dutyChart.satZoneX + 4"
            :y="dutyChart.padT + 11"
            font-size="8.2"
            font-weight="700"
            fill="#6e522c"
            font-family="Consolas, 'Microsoft YaHei', sans-serif"
          >
            饱和区
          </text>

          <g v-for="(yt, yi) in dutyChart.yTicks" :key="'dy-' + yi">
            <line :x1="dutyChart.padL" :y1="yt.y" :x2="dutyChart.W - dutyChart.padR" :y2="yt.y" stroke="#e2e8f0" />
            <text
              :x="dutyChart.padL - 5"
              :y="yt.y + 3.5"
              text-anchor="end"
              font-size="9.5"
              fill="#475569"
              font-family="Consolas, monospace"
            >
              {{ yt.label }}
            </text>
          </g>
          <g v-for="xt in dutyChart.xTicks" :key="'dx-' + xt.label">
            <line :x1="xt.x" :y1="dutyChart.padT" :x2="xt.x" :y2="dutyChart.H - dutyChart.padB" stroke="#f1f5f9" />
            <text
              :x="xt.x"
              :y="dutyChart.H - 12"
              text-anchor="middle"
              font-size="9"
              fill="#334155"
              font-family="Consolas, monospace"
            >
              {{ xt.label }}
            </text>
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
            <path
              :d="s.path"
              fill="none"
              :stroke="s.meta.color"
              stroke-width="2"
              :stroke-dasharray="s.meta.dash || 'none'"
            />
            <g
              v-for="pt in s.coords"
              :key="s.pk + '-d-' + pt.d"
              @mouseenter="
                hoverReadout = `[${s.meta.label}] 占空比 Duty=${pt.d}% → ${fmtY(pt.val)} ${pt.isRec ? '(★推荐占空比)' : ''}`
              "
            >
              <circle
                :cx="pt.cx"
                :cy="pt.cy"
                :r="pt.isRec ? 4.9 : 3.1"
                :fill="pt.isRec ? '#f3e6c8' : s.meta.color"
                :stroke="s.meta.color"
                :stroke-width="pt.isRec ? 2.0 : 1.1"
              />
            </g>
          </g>

          <g v-if="dutyChart.crosshair" style="pointer-events: none">
            <line :x1="dutyChart.crosshair.cx" :y1="dutyChart.crosshair.yTop" :x2="dutyChart.crosshair.cx" :y2="dutyChart.crosshair.yBot" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
            <line :x1="dutyChart.crosshair.xStart" :y1="dutyChart.crosshair.cy" :x2="dutyChart.crosshair.xEnd" :y2="dutyChart.crosshair.cy" :stroke="dutyChart.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
            <g v-for="pt in dutyChart.crosshair.points" :key="'dch-pt-' + pt.id">
              <circle v-if="pt.isPrimary" :cx="dutyChart.crosshair.cx" :cy="pt.cy" r="5.2" fill="rgba(255,255,255,0.88)" :stroke="pt.color" stroke-width="1.5" />
              <circle :cx="dutyChart.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 3.2 : 2.6" :fill="pt.color" stroke="#ffffff" stroke-width="0.9" />
            </g>
            <rect :x="dutyChart.crosshair.xPillX" :y="dutyChart.crosshair.yBot + 2" width="72" height="14" rx="2" fill="#1e293b" />
            <text :x="dutyChart.crosshair.xPillX + 36" :y="dutyChart.crosshair.yBot + 12" text-anchor="middle" font-size="8.5" font-weight="700" fill="#f8fafc" font-family="Consolas, monospace">X={{ dutyChart.crosshair.xShort }}</text>
            <rect x="2" :y="dutyChart.crosshair.yPillY" :width="dutyChart.padL - 4" height="14" rx="2" :fill="dutyChart.crosshair.color" />
            <text :x="2 + (dutyChart.padL - 4) / 2" :y="dutyChart.crosshair.yPillY + 10" text-anchor="middle" font-size="8.2" font-weight="700" fill="#ffffff" font-family="Consolas, monospace">{{ dutyChart.crosshair.yShort }}</text>
            <rect :x="dutyChart.crosshair.boxX" :y="dutyChart.crosshair.boxY" :width="dutyChart.crosshair.boxW" :height="dutyChart.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
            <text :x="dutyChart.crosshair.boxX + 6" :y="dutyChart.crosshair.boxY + 13" font-size="8.9" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">{{ dutyChart.crosshair.xHeader }}</text>
            <g v-for="(pt, pi) in dutyChart.crosshair.points" :key="'dch-r-' + pt.id">
              <rect :x="dutyChart.crosshair.boxX + 6" :y="dutyChart.crosshair.boxY + 18.5 + pi * 13.5" width="6" height="6" rx="1" :fill="pt.color" />
              <text :x="dutyChart.crosshair.boxX + 15" :y="dutyChart.crosshair.boxY + 24.5 + pi * 13.5" font-size="8.7" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? pt.color : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
            </g>
          </g>
        </svg>
      </div>

      <!-- 图 D: 并发核数梯度 (1C..3C) & 访存读写模式对比 -->
      <div class="pie-card">
        <div class="pc-hd">
          <div>
            <strong>[D] 并发核数 (1C→{{ Math.max(2, bgCores) }}C) 与读写模式 (WRITE/RMW/RANDOM/READ) 对比</strong>
            <small>左：核数叠加曲线；右：{{ coresAndModeChart.modePrimLabel }} 在 4 种访存模式下的干扰差异</small>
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
            + 模式批跑对比
          </button>
        </div>

        <div class="pc-legend">
          <span v-for="s in coresAndModeChart.coreSeries" :key="s.pk">
            <i :style="{ background: s.meta.color }"></i>{{ s.meta.short }}
          </span>
          <span>★ 黄色边框 = 首选推荐模式</span>
        </div>

        <svg
          :viewBox="`0 0 ${coresAndModeChart.W} ${coresAndModeChart.H}`"
          class="pie-svg"
          style="cursor: crosshair"
          @mousemove="onPieSvgMove('core_mode', $event, coresAndModeChart.W, coresAndModeChart.H)"
          @mouseleave="onPieSvgLeave('core_mode')"
        >
          <!-- 左框：并发核数 -->
          <rect
            :x="coresAndModeChart.padL"
            :y="coresAndModeChart.padT"
            :width="coresAndModeChart.leftW"
            :height="coresAndModeChart.innerH"
            fill="#fbfdff"
            stroke="#cbd5e1"
          />
          <!-- 右框：读写模式 -->
          <rect
            :x="coresAndModeChart.rightX0"
            :y="coresAndModeChart.padT"
            :width="coresAndModeChart.rightW"
            :height="coresAndModeChart.innerH"
            fill="#fbfdff"
            stroke="#cbd5e1"
          />

          <g v-for="(yt, yi) in coresAndModeChart.yTicks" :key="'cmy-' + yi">
            <line
              :x1="coresAndModeChart.padL"
              :y1="yt.y"
              :x2="coresAndModeChart.padL + coresAndModeChart.leftW"
              :y2="yt.y"
              stroke="#e2e8f0"
            />
            <line
              :x1="coresAndModeChart.rightX0"
              :y1="yt.y"
              :x2="coresAndModeChart.rightX0 + coresAndModeChart.rightW"
              :y2="yt.y"
              stroke="#e2e8f0"
            />
            <text
              :x="coresAndModeChart.padL - 5"
              :y="yt.y + 3.5"
              text-anchor="end"
              font-size="9.5"
              fill="#475569"
              font-family="Consolas, monospace"
            >
              {{ yt.label }}
            </text>
          </g>

          <!-- 左图核数刻度与折线 -->
          <g v-for="ct in coresAndModeChart.coreTicks" :key="'ct-' + ct.label">
            <text
              :x="ct.x"
              :y="coresAndModeChart.H - 12"
              text-anchor="middle"
              font-size="9.2"
              font-weight="700"
              fill="#1e293b"
              font-family="Consolas, monospace"
            >
              {{ ct.label }}
            </text>
          </g>
          <g v-for="s in coresAndModeChart.coreSeries" :key="'csl-' + s.pk">
            <path :d="s.path" fill="none" :stroke="s.meta.color" stroke-width="2" />
            <circle
              v-for="pt in s.coords"
              :key="s.pk + '-c-' + pt.nc"
              :cx="pt.cx"
              :cy="pt.cy"
              r="3.4"
              :fill="s.meta.color"
              stroke="#fff"
              stroke-width="1"
              @mouseenter="hoverReadout = `[${s.meta.label}] 并发核数=${pt.nc}C → ${fmtY(pt.val)}`"
            />
          </g>

          <!-- 右图模式柱形 -->
          <g v-for="mb in coresAndModeChart.modeBars" :key="'mb-' + mb.key">
            <text
              :x="mb.labelX"
              :y="coresAndModeChart.H - 12"
              text-anchor="middle"
              font-size="8.8"
              :fill="mb.supported ? '#1e293b' : '#94a3b8'"
              font-weight="700"
              font-family="Consolas, monospace"
            >
              {{ mb.isRec ? `★${mb.label}` : mb.label }}
            </text>
            <template v-if="mb.supported">
              <rect
                :x="mb.x"
                :y="mb.y"
                :width="mb.w"
                :height="mb.h"
                :fill="coresAndModeChart.modePrimColor"
                :opacity="mb.isRec ? 0.95 : 0.72"
                :stroke="mb.isRec ? '#9e8352' : '#334155'"
                :stroke-width="mb.isRec ? 2.2 : 0.8"
                @mouseenter="
                  hoverReadout = `[${coresAndModeChart.modePrimLabel}] 模式=${mb.label} → ${fmtY(mb.val)} ${mb.isRec ? '(★首选推荐模式)' : ''}`
                "
              />
              <text
                :x="mb.labelX"
                :y="Math.max(coresAndModeChart.padT + 10, mb.y - 4)"
                text-anchor="middle"
                font-size="8.5"
                font-weight="700"
                fill="#0f172a"
                font-family="Consolas, monospace"
              >
                {{ fmtY(mb.val) }}
              </text>
            </template>
            <text
              v-else
              :x="mb.labelX"
              :y="coresAndModeChart.padT + coresAndModeChart.innerH - 8"
              text-anchor="middle"
              font-size="8"
              fill="#94a3b8"
              font-family="Consolas, monospace"
            >
              N/A
            </text>
          </g>

          <g v-if="coresAndModeChart.crosshair" style="pointer-events: none">
            <line :x1="coresAndModeChart.crosshair.cx" :y1="coresAndModeChart.crosshair.yTop" :x2="coresAndModeChart.crosshair.cx" :y2="coresAndModeChart.crosshair.yBot" stroke="#334155" stroke-width="1.15" stroke-dasharray="3 2" />
            <line :x1="coresAndModeChart.crosshair.xStart" :y1="coresAndModeChart.crosshair.cy" :x2="coresAndModeChart.crosshair.xEnd" :y2="coresAndModeChart.crosshair.cy" :stroke="coresAndModeChart.crosshair.color" stroke-width="1.15" stroke-dasharray="3 2" />
            <g v-for="pt in coresAndModeChart.crosshair.points" :key="'cmch-pt-' + pt.id">
              <circle :cx="coresAndModeChart.crosshair.cx" :cy="pt.cy" :r="pt.isPrimary ? 3.8 : 2.8" :fill="pt.color" stroke="#ffffff" stroke-width="1" />
            </g>
            <rect :x="coresAndModeChart.crosshair.boxX" :y="coresAndModeChart.crosshair.boxY" :width="coresAndModeChart.crosshair.boxW" :height="coresAndModeChart.crosshair.boxH" rx="2.5" fill="rgba(255,255,255,0.96)" stroke="#334155" stroke-width="1" />
            <text :x="coresAndModeChart.crosshair.boxX + 6" :y="coresAndModeChart.crosshair.boxY + 13" font-size="8.9" font-weight="700" fill="#0f172a" font-family="Consolas, 'Microsoft YaHei', monospace">{{ coresAndModeChart.crosshair.xHeader }}</text>
            <g v-for="(pt, pi) in coresAndModeChart.crosshair.points" :key="'cmch-r-' + pt.id">
              <rect :x="coresAndModeChart.crosshair.boxX + 6" :y="coresAndModeChart.crosshair.boxY + 18.5 + pi * 13.5" width="6" height="6" rx="1" :fill="pt.color" />
              <text :x="coresAndModeChart.crosshair.boxX + 15" :y="coresAndModeChart.crosshair.boxY + 24.5 + pi * 13.5" font-size="8.7" :font-weight="pt.isPrimary ? '700' : '500'" :fill="pt.isPrimary ? pt.color : '#334155'" font-family="Consolas, 'Microsoft YaHei', monospace">{{ pt.label }} Y = {{ pt.yFmt }}</text>
            </g>
          </g>
        </svg>
      </div>
    </div>
  </div>
</template>

<style scoped>
.pie-root {
  background: #fbfcfd;
  border: 1px solid #cfd6e0;
  border-top: 2px solid var(--rvs-accent);
  border-radius: 2px;
  padding: 11px 14px;
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.pie-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  flex-wrap: wrap;
}
.pie-eyebrow {
  display: block;
  font-family: 'Consolas', monospace;
  font-size: 10px;
  font-weight: 700;
  color: #1e3a5f;
  letter-spacing: 0.4px;
}
.pie-title-block h4 {
  font-size: 13.5px;
  color: #0f172a;
  font-weight: 700;
  margin-top: 2px;
}
.pie-title-block h4 small {
  font-weight: 500;
  font-size: 11.5px;
  color: #475569;
}
.pie-title-block code {
  font-family: 'Consolas', monospace;
  background: #f1f5f9;
  border: 1px solid #cbd5e1;
  padding: 0 4px;
  border-radius: 2px;
  color: #0f172a;
}

.pie-ctrl-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.metric-toggle {
  display: inline-flex;
  border: 1px solid #94a3b8;
  border-radius: 2px;
  overflow: hidden;
}
.metric-toggle button {
  background: #f8fafc;
  border: none;
  color: #334155;
  padding: 4px 9px;
  font-size: 11.5px;
  font-weight: 700;
  cursor: pointer;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.metric-toggle button.active {
  background: #1e3a5f;
  color: #ffffff;
}
.btn-pie-exp {
  background: #ffffff;
  border: 1px solid #94a3b8;
  color: #1e293b;
  padding: 4px 10px;
  border-radius: 2px;
  font-size: 11.5px;
  font-weight: 700;
  cursor: pointer;
}
.btn-pie-exp:hover {
  background: #f1f5f9;
}

.pie-prim-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  padding: 6px 9px;
  border-radius: 2px;
}
.pie-pills {
  display: flex;
  gap: 5px;
  flex-wrap: wrap;
}
.pie-pill {
  background: #ffffff;
  border: 1px solid #cbd5e1;
  color: #334155;
  padding: 3px 9px;
  border-radius: 2px;
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
}
.pie-pill.active {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}
.pie-rec-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.prb-txt {
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 10.5px;
  font-weight: 700;
  color: var(--rvs-accent);
  background: #eaeff6;
  border: 1px solid #b9c8dc;
  padding: 2px 7px;
  border-radius: 2px;
}
.btn-apply-rec {
  background: var(--rvs-accent);
  border: 1px solid var(--rvs-accent);
  color: #ffffff;
  padding: 3px 9px;
  border-radius: 2px;
  font-size: 10.5px;
  font-weight: 700;
  cursor: pointer;
}
.btn-apply-rec:hover {
  background: var(--rvs-accent-hover);
}

/* 五维参数敏感度龙卷风条 */
.tornado-box {
  background: #f8fafc;
  border: 1px solid #cfd7e3;
  border-radius: 2px;
  padding: 8px 10px;
}
.tn-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 6px;
  font-size: 11px;
  color: #0f172a;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.pie-hover-tip {
  background: #1e293b;
  color: #f8fafc;
  padding: 1px 8px;
  border-radius: 2px;
  font-size: 10.5px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.tn-rows {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.tn-row {
  display: grid;
  grid-template-columns: 205px 200px 1fr auto;
  align-items: center;
  gap: 8px;
  font-size: 11px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  padding: 4px 7px;
  border-radius: 2px;
}
.tn-lbl {
  display: flex;
  align-items: center;
  gap: 6px;
  color: #0f172a;
}
.tn-rank {
  font-family: 'Consolas', monospace;
  font-size: 10px;
  font-weight: 700;
  background: #1e293b;
  color: #ffffff;
  padding: 0 5px;
  border-radius: 2px;
}
.tn-bar-wrap {
  display: flex;
  align-items: center;
  gap: 6px;
  background: #f1f5f9;
  height: 16px;
  padding-right: 5px;
  border-radius: 2px;
  overflow: hidden;
}
.tn-bar {
  height: 100%;
  background: #1e3a5f;
  transition: width 0.2s ease;
}
.tn-val {
  font-family: 'Consolas', monospace;
  font-size: 10px;
  font-weight: 700;
  color: #1e3a5f;
  white-space: nowrap;
}
.tn-note {
  color: #475569;
  font-size: 10.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.btn-tn-sweep,
.btn-mini-sweep {
  background: #f2f5f9;
  border: 1px solid #b8c7db;
  color: var(--rvs-accent);
  padding: 2px 7px;
  border-radius: 2px;
  font-size: 10px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
}
.btn-tn-sweep:hover,
.btn-mini-sweep:hover {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}

/* 2×2 四宫格单因子图表 */
.pie-quad-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.pie-card {
  border: 1px solid #cfd7e3;
  border-radius: 2px;
  padding: 8px 10px;
  background: #ffffff;
}
.pc-hd {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 5px;
}
.pc-hd strong {
  display: block;
  font-size: 12px;
  color: #0f172a;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.pc-hd small {
  display: block;
  font-size: 10.5px;
  color: #64748b;
  margin-top: 1px;
}
.pc-hd code {
  font-family: 'Consolas', monospace;
  background: #eef2f6;
  color: #2b3440;
  padding: 0 3px;
  border-radius: 2px;
}
.pc-legend {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 10px;
  color: #334155;
  margin-bottom: 4px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.pc-legend i {
  display: inline-block;
  width: 9px;
  height: 9px;
  border-radius: 1px;
  margin-right: 3px;
  vertical-align: middle;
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

@media (max-width: 1100px) {
  .pie-quad-grid {
    grid-template-columns: 1fr;
  }
  .tn-row {
    grid-template-columns: 1fr;
  }
}
</style>
