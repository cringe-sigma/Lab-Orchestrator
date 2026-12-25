/**
 * 动态参数空间引擎：自定义范围 (Custom Range)、自定义离散取值 (Custom Discrete Values) 与实测最坏干扰锚点提取
 *
 * 彻底解除参数预览与配置只能依赖源码写死预设的限制：
 * 1. 自定义范围：支持 [min .. max] + 等差步进 (+step) / 等比倍增 (×ratio) / 区间均分 (linspace N 档) 动态生成候选序列与滑块边界；
 * 2. 自定义取值：支持任意逗号/空格分隔数值（如 "48, 96, 384, 1536"）及内联区间简写（如 "16..128:+16"、"4..1024:*2"），并持久化保存；
 * 3. 实测最坏干扰联动：从当前开发板的「最坏干扰搜索 (AutoTune)」、「批量压测 (Batch)」、「单组实测 (Single)」与「自定义方案库」中
 *    动态提取真实测得的最坏干扰峰值 (WCET T_max 减速最大)、P95 尾部高抖动拐点与最低干扰对照基线参数。
 */
import type {
  ContentionRunData,
  ContentionSchemeItem,
  CoreInterfererSpec,
  DataLedgerRow,
} from '../api/client'

export type RangeGenMode = 'linear' | 'geom' | 'linspace'
export type SynthParamFieldKey = 'ws' | 'stride' | 'duty' | 'iters'

export interface CustomAxisConfig {
  rangeEnabled: boolean
  min: number
  max: number
  mode: RangeGenMode
  step: number
  ratio: number
  count: number
  customValuesText: string
}

export interface SavedSynthSnapshot {
  id: string
  label: string
  primitive: string
  wsKb: number
  strideB: number
  mode: string
  dutyPct: number
  iters: number
  createdAt: string
}

export interface PrimCustomSpaceStore {
  hideBuiltinPresets: boolean
  includeRefBaselines: boolean
  axes: Record<SynthParamFieldKey, CustomAxisConfig>
  snapshots: SavedSynthSnapshot[]
}

export interface TagCustomOverride {
  enabled: boolean
  min: number
  max: number
  mode: RangeGenMode
  step: number
  ratio: number
  count: number
  customValuesText: string
  hideOriginalOptions: boolean
}

const PRIM_SPACE_STORAGE_KEY = 'lo_custom_prim_param_space_v1'
const TAG_SPACE_STORAGE_KEY = 'lo_custom_tag_param_space_v1'

export function buildDefaultPrimCustomSpace(llcKb = 1024): PrimCustomSpaceStore {
  const llc = Math.max(128, llcKb || 1024)
  return {
    hideBuiltinPresets: false,
    includeRefBaselines: true,
    axes: {
      ws: {
        rangeEnabled: false,
        min: Math.max(32, Math.round(llc * 0.25)),
        max: llc * 4,
        mode: 'geom',
        step: Math.max(64, Math.round(llc * 0.25)),
        ratio: 2,
        count: 8,
        customValuesText: '',
      },
      stride: {
        rangeEnabled: false,
        min: 4,
        max: 16384,
        mode: 'geom',
        step: 64,
        ratio: 2,
        count: 10,
        customValuesText: '',
      },
      duty: {
        rangeEnabled: false,
        min: 10,
        max: 100,
        mode: 'linear',
        step: 15,
        ratio: 1.5,
        count: 7,
        customValuesText: '',
      },
      iters: {
        rangeEnabled: false,
        min: 1,
        max: 64,
        mode: 'geom',
        step: 4,
        ratio: 2,
        count: 7,
        customValuesText: '',
      },
    },
    snapshots: [],
  }
}

export function loadPrimCustomSpace(llcKb = 1024): PrimCustomSpaceStore {
  const fallback = buildDefaultPrimCustomSpace(llcKb)
  if (typeof localStorage === 'undefined') return fallback
  try {
    const raw = localStorage.getItem(PRIM_SPACE_STORAGE_KEY)
    if (!raw) return fallback
    const parsed = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object') return fallback
    return {
      hideBuiltinPresets: Boolean(parsed.hideBuiltinPresets),
      includeRefBaselines: parsed.includeRefBaselines !== false,
      axes: {
        ws: { ...fallback.axes.ws, ...(parsed.axes?.ws || {}) },
        stride: { ...fallback.axes.stride, ...(parsed.axes?.stride || {}) },
        duty: { ...fallback.axes.duty, ...(parsed.axes?.duty || {}) },
        iters: { ...fallback.axes.iters, ...(parsed.axes?.iters || {}) },
      },
      snapshots: Array.isArray(parsed.snapshots) ? parsed.snapshots.slice(0, 24) : [],
    }
  } catch {
    return fallback
  }
}

export function savePrimCustomSpace(store: PrimCustomSpaceStore): void {
  if (typeof localStorage === 'undefined') return
  try {
    localStorage.setItem(PRIM_SPACE_STORAGE_KEY, JSON.stringify(store))
  } catch {}
}

export function loadTagCustomOverrides(): Record<string, TagCustomOverride> {
  if (typeof localStorage === 'undefined') return {}
  try {
    const raw = localStorage.getItem(TAG_SPACE_STORAGE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw)
    return parsed && typeof parsed === 'object' ? parsed : {}
  } catch {
    return {}
  }
}

export function saveTagCustomOverrides(map: Record<string, TagCustomOverride>): void {
  if (typeof localStorage === 'undefined') return
  try {
    localStorage.setItem(TAG_SPACE_STORAGE_KEY, JSON.stringify(map))
  } catch {}
}

/** 根据自定义范围规则动态生成离散候选序列（上限 64 项防 DOM 卡顿） */
export function generateRangeValues(
  cfg: Pick<CustomAxisConfig, 'min' | 'max' | 'mode' | 'step' | 'ratio' | 'count'>,
  hardMin = 1,
  hardMax = 65536,
  isFloat = false,
): number[] {
  const lo = Math.max(hardMin, Math.min(hardMax, Number(cfg.min) || hardMin))
  const hi = Math.max(lo, Math.min(hardMax, Number(cfg.max) || lo))
  const fmt = (v: number) => (isFloat ? Number(v.toFixed(4)) : Math.round(v))
  if (hi <= lo) return [fmt(lo)]

  const out: number[] = []
  const MAX_PTS = 64

  if (cfg.mode === 'geom') {
    const r = Math.max(1.1, Number(cfg.ratio) || 2)
    let cur = Math.max(isFloat ? 0.0001 : 1, lo)
    let guard = 0
    while (cur <= hi + 1e-9 && guard < MAX_PTS) {
      out.push(fmt(cur))
      const next = cur * r
      if (!isFloat && Math.round(next) <= Math.round(cur)) {
        cur = Math.round(cur) + 1
      } else {
        cur = next
      }
      guard++
    }
    if (out[out.length - 1] !== fmt(hi) && out.length < MAX_PTS) {
      out.push(fmt(hi))
    }
  } else if (cfg.mode === 'linspace') {
    const cnt = Math.max(2, Math.min(MAX_PTS, Math.round(Number(cfg.count) || 8)))
    for (let i = 0; i < cnt; i++) {
      const v = lo + ((hi - lo) * i) / (cnt - 1)
      out.push(fmt(v))
    }
  } else {
    let st = Math.max(isFloat ? 0.0001 : 1, Number(cfg.step) || 1)
    if ((hi - lo) / st > MAX_PTS) {
      st = (hi - lo) / (MAX_PTS - 1)
    }
    let cur = lo
    let guard = 0
    while (cur <= hi + 1e-9 && guard < MAX_PTS) {
      out.push(fmt(cur))
      cur += st
      guard++
    }
    if (out[out.length - 1] !== fmt(hi) && out.length <= MAX_PTS) {
      out.push(fmt(hi))
    }
  }

  return Array.from(new Set(out.filter((x) => Number.isFinite(x) && x >= hardMin && x <= hardMax))).sort(
    (a, b) => a - b,
  )
}

/**
 * 解析用户输入的自定义取值字符串：
 * - 支持逗号/中文逗号/分号/空格分隔离散值：`48, 96, 384, 768, 1536`
 * - 支持内联等差区间简写：`16..128:+16` 或 `10-100:15`
 * - 支持内联等比区间简写：`4..1024:*2` 或 `1..4096:x4`
 */
export function parseCustomDiscreteValues(
  text: string,
  hardMin = 1,
  hardMax = 65536,
  isFloat = false,
): number[] {
  if (!text || !text.trim()) return []
  const tokens = text
    .split(/[,，;；\s]+/)
    .map((s) => s.trim())
    .filter(Boolean)

  const fmt = (v: number) => (isFloat ? Number(v.toFixed(4)) : Math.round(v))
  const set = new Set<number>()

  for (const tok of tokens) {
    // Match range shorthand: a..b:+s, a..b:*r, a..b:x2, a..b:s
    const m = /^(\d+(?:\.\d+)?)(?:\.\.|-|~)(\d+(?:\.\d+)?)(?::([+*xX×]?)(\d+(?:\.\d+)?))?$/.exec(tok)
    if (m) {
      const a = Number(m[1])
      const b = Number(m[2])
      const op = (m[3] || '+').toLowerCase()
      const param = Number(m[4] || (op === '*' || op === 'x' || op === '×' ? 2 : 1))
      const vals =
        op === '*' || op === 'x' || op === '×'
          ? generateRangeValues(
              { min: Math.min(a, b), max: Math.max(a, b), mode: 'geom', step: 1, ratio: Math.max(1.1, param), count: 8 },
              hardMin,
              hardMax,
              isFloat,
            )
          : generateRangeValues(
              { min: Math.min(a, b), max: Math.max(a, b), mode: 'linear', step: Math.max(isFloat ? 0.01 : 1, param), ratio: 2, count: 8 },
              hardMin,
              hardMax,
              isFloat,
            )
      vals.forEach((v) => set.add(v))
      continue
    }

    const cleaned = tok.replace(/(kib|kb|b|%|轮|x)$/i, '')
    const num = Number(cleaned)
    if (Number.isFinite(num)) {
      const clamped = Math.max(hardMin, Math.min(hardMax, fmt(num)))
      set.add(clamped)
    }
  }

  return Array.from(set).sort((a, b) => a - b)
}

export function appendSingleValueToCustomText(
  existingText: string,
  val: number,
  hardMin = 1,
  hardMax = 65536,
  isFloat = false,
): string {
  const cur = parseCustomDiscreteValues(existingText, hardMin, hardMax, isFloat)
  const target = isFloat ? Number(val.toFixed(4)) : Math.round(val)
  if (!cur.includes(target)) cur.push(target)
  cur.sort((a, b) => a - b)
  return cur.join(', ')
}

// ==================== 实板测量最坏干扰与极值参数提取 ====================

export interface MeasuredParamAnchor {
  uid: string
  category: 'worst_wcet' | 'high_jitter' | 'mild_baseline' | 'starred' | 'saved_scheme'
  sourceKind: 'AUTOTUNE' | 'BATCH' | 'SINGLE' | 'IMPORT' | 'SCHEME' | 'REF'
  sourceBadge: string
  isLiveMeasured: boolean
  primitive: string
  workingSetKb: number
  strideBytes: number
  accessMode: string
  dutyPct: number
  activeCores: number
  wcetSlowdown: number    // T_max / T_solo (最坏减速倍数)
  meanSlowdown: number    // T_mean / T_solo
  netPct: number          // ΔT%
  hwmMs: number           // 实测最大耗时 T_max (ms)
  cvPct: number           // 变异系数 / 抖动率
  victimKey: string
  victimName: string
  configLabel: string
  shortLabel: string
  detailTip: string
}

const SOURCE_BADGE_MAP: Record<string, string> = {
  AUTOTUNE: '最坏搜索实测',
  BATCH: '批量矩阵实测',
  SINGLE: '单次配对实测',
  IMPORT: '导入实测集',
  SCHEME: '自定义方案',
  REF: '板卡参考基线',
}

function pickRepresentativeCore(
  interferers: CoreInterfererSpec[] | undefined,
  preferPrimitive?: string,
): { core: CoreInterfererSpec; activeCount: number } | null {
  if (!Array.isArray(interferers) || !interferers.length) return null
  const active = interferers.filter(
    (c) =>
      c &&
      c.enabled !== false &&
      c.primitive &&
      c.primitive !== 'idle' &&
      c.primitive !== 'real_prog' &&
      c.primitive !== 'shell_cmd',
  )
  if (!active.length) return null
  if (preferPrimitive) {
    const matched = active.find((c) => c.primitive === preferPrimitive)
    if (matched) return { core: matched, activeCount: active.length }
  }
  return { core: active[0], activeCount: active.length }
}

export function extractMeasuredInterferenceAnchors(opts: {
  ledgerRows: DataLedgerRow[]
  runs: ContentionRunData[]
  savedSchemes: ContentionSchemeItem[]
  includeRefBaselines?: boolean
}): MeasuredParamAnchor[] {
  const { ledgerRows, runs, savedSchemes, includeRefBaselines = true } = opts
  const bySig = new Map<string, MeasuredParamAnchor>()

  const upsert = (cand: MeasuredParamAnchor) => {
    const sig = `${cand.primitive}|${cand.workingSetKb}|${cand.strideBytes}|${cand.accessMode}|${cand.dutyPct}`
    const prev = bySig.get(sig)
    if (!prev) {
      bySig.set(sig, cand)
      return
    }
    // 优先保留真板实测记录，以及更高最坏减速倍数的记录
    if (cand.isLiveMeasured && !prev.isLiveMeasured) {
      bySig.set(sig, cand)
    } else if (cand.isLiveMeasured === prev.isLiveMeasured && cand.wcetSlowdown > prev.wcetSlowdown) {
      bySig.set(sig, cand)
    }
  }

  // 1) 从统一实验台账 (AutoTune 最坏搜索 + Batch 批量扫描 + Single 单测) 提取
  for (const row of ledgerRows || []) {
    if (row.source_kind === 'REF' && !includeRefBaselines) continue
    const picked = pickRepresentativeCore(row.interferers)
    if (!picked) continue
    const ic = picked.core
    const ws = Math.max(4, Math.round(Number(ic.working_set_kb) || 1024))
    const st = Math.max(1, Math.round(Number(ic.stride_bytes) || 64))
    const mode = String(ic.access_mode || 'write')
    const duty = Math.max(1, Math.min(100, Math.round(Number(ic.duty_pct ?? 100))))
    const wcetIf = Number((Number(row.hwm_if || row.p95_if || row.if_trim || 1)).toFixed(2))
    const meanIf = Number((Number(row.if_trim || 1)).toFixed(2))
    const netPct = Number((Number(row.net_pct || 0)).toFixed(1))
    const hwmMs = Number((Number(row.hwm_ms || row.mean_ms || 0)).toFixed(2))
    const isLive = row.source_kind !== 'REF'
    const srcBadge = SOURCE_BADGE_MAP[row.source_kind] || row.source_kind
    const vShort = (row.program_name || '被测任务').split(' ')[0]

    upsert({
      uid: `ledger-${row.uid}`,
      category: row.starred ? 'starred' : 'worst_wcet',
      sourceKind: row.source_kind,
      sourceBadge: srcBadge,
      isLiveMeasured: isLive,
      primitive: ic.primitive,
      workingSetKb: ws,
      strideBytes: st,
      accessMode: mode,
      dutyPct: duty,
      activeCores: picked.activeCount,
      wcetSlowdown: wcetIf,
      meanSlowdown: meanIf,
      netPct,
      hwmMs,
      cvPct: Number((Number(row.cv_pct || 0)).toFixed(2)),
      victimKey: row.program_key || '',
      victimName: vShort,
      configLabel: row.config_label || '',
      shortLabel: `${ws}K / +${st}B / ${mode} / ${duty}% (${wcetIf}×)`,
      detailTip: [
        `[${srcBadge}] ${row.config_label || ic.primitive}`,
        `参数: 工作集 ${ws} KiB · 步长 +${st} B · 模式 ${mode} · 占空比 ${duty}% (${picked.activeCount}核并发)`,
        `实测最坏减速: ${wcetIf}× (T_max = ${hwmMs} ms, 均值 ${meanIf}×, 净增 +${netPct}%)`,
        `被测目标: ${vShort}`,
      ].join('\n'),
    })
  }

  // 2) 补充当前会话刚跑完但尚未刷新台账的单组实测 runs
  for (const run of runs || []) {
    if (run.status !== 'completed' || run.is_demo) continue
    const sum = run.metrics?.summary
    if (!sum) continue
    const picked = pickRepresentativeCore(run.config?.interferers)
    if (!picked) continue
    const ic = picked.core
    const ws = Math.max(4, Math.round(Number(ic.working_set_kb) || 1024))
    const st = Math.max(1, Math.round(Number(ic.stride_bytes) || 64))
    const mode = String(ic.access_mode || 'write')
    const duty = Math.max(1, Math.min(100, Math.round(Number(ic.duty_pct ?? 100))))
    const solo = Math.max(0.001, Number(sum.solo_mean_ms || 1))
    const hwmMs = Number((Number(sum.slow_and_steady?.corun_max_ms || sum.corun_mean_ms || solo)).toFixed(2))
    const wcetIf = Number((hwmMs / solo).toFixed(2))
    const meanIf = Number((Number(sum.slowdown_ratio || 1)).toFixed(2))
    const netPct = Number((Number(sum.net_delay_pct || 0)).toFixed(1))

    upsert({
      uid: `run-${run.id}`,
      category: 'worst_wcet',
      sourceKind: 'SINGLE',
      sourceBadge: '单次配对实测',
      isLiveMeasured: true,
      primitive: ic.primitive,
      workingSetKb: ws,
      strideBytes: st,
      accessMode: mode,
      dutyPct: duty,
      activeCores: picked.activeCount,
      wcetSlowdown: wcetIf,
      meanSlowdown: meanIf,
      netPct,
      hwmMs,
      cvPct: Number((Number(sum.slow_and_steady?.cv_pct || 0)).toFixed(2)),
      victimKey: run.config?.victim?.prog_key || run.config?.victim?.kind || '',
      victimName: run.config?.victim?.prog_label || run.name.split('·')[0].trim(),
      configLabel: run.name,
      shortLabel: `${ws}K / +${st}B / ${mode} / ${duty}% (${wcetIf}×)`,
      detailTip: [
        `[单次配对实测] ${run.name}`,
        `参数: 工作集 ${ws} KiB · 步长 +${st} B · 模式 ${mode} · 占空比 ${duty}%`,
        `实测最坏减速: ${wcetIf}× (T_max = ${hwmMs} ms, 净增 +${netPct}%)`,
      ].join('\n'),
    })
  }

  // 3) 补充用户已保存的自定义方案 / 自动调参套件 (savedSchemes)
  for (const sc of savedSchemes || []) {
    const configs: Array<{ label?: string; interferers?: CoreInterfererSpec[] }> =
      sc.scheme_type === 'suite' && Array.isArray(sc.payload?.configs)
        ? sc.payload.configs
        : Array.isArray(sc.payload?.interferers)
          ? [{ label: sc.name, interferers: sc.payload.interferers }]
          : []
    configs.slice(0, 6).forEach((cfg, idx) => {
      const picked = pickRepresentativeCore(cfg.interferers)
      if (!picked) return
      const ic = picked.core
      const ws = Math.max(4, Math.round(Number(ic.working_set_kb) || 1024))
      const st = Math.max(1, Math.round(Number(ic.stride_bytes) || 64))
      const mode = String(ic.access_mode || 'write')
      const duty = Math.max(1, Math.min(100, Math.round(Number(ic.duty_pct ?? 100))))
      upsert({
        uid: `scheme-${sc.id}-${idx}`,
        category: 'saved_scheme',
        sourceKind: 'SCHEME',
        sourceBadge: '已存方案',
        isLiveMeasured: false,
        primitive: ic.primitive,
        workingSetKb: ws,
        strideBytes: st,
        accessMode: mode,
        dutyPct: duty,
        activeCores: picked.activeCount,
        wcetSlowdown: 1,
        meanSlowdown: 1,
        netPct: 0,
        hwmMs: 0,
        cvPct: 0,
        victimKey: '',
        victimName: '',
        configLabel: cfg.label || sc.name,
        shortLabel: `${ws}K / +${st}B / ${mode} / ${duty}% [方案:${sc.name.slice(0, 10)}]`,
        detailTip: `[已保存自定义方案] ${sc.name}\n参数: ${ws} KiB · +${st} B · ${mode} · ${duty}%`,
      })
    })
  }

  return Array.from(bySig.values()).sort((a, b) => {
    if (a.isLiveMeasured !== b.isLiveMeasured) return a.isLiveMeasured ? -1 : 1
    return b.wcetSlowdown - a.wcetSlowdown
  })
}
