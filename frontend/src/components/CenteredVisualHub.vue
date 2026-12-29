<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import type {
  BoardData,
  ContentionSchemeItem,
  CoreInterfererSpec,
  CProgramLibraryItem,
  VictimWorkloadSpec,
} from '../api/client'
import { getPrimitiveParamSpec } from '../utils/primitiveRanges'
import { buildDefaultTagValues, parseCodeParamTags, type CodeParamTag } from '../utils/codeParamTags'
import { resolveProgramMeta } from '../utils/programLibraryFilter'
import { matchesSemanticSearch } from '../utils/semanticSearch'
import VisioSchematics from './VisioSchematics.vue'
import VictimCodeCfgDrawer from './VictimCodeCfgDrawer.vue'

export type HubNodeKey = 'rig' | 'victim' | 'cores' | 'schemes'

const props = defineProps<{
  hubNode: HubNodeKey
  activeSchemeKey?: string | null
  runName?: string
  autoRunName?: string
  runNameEdited?: boolean
  board: BoardData | null
  boardCores: number
  llcKb: number
  rounds: number
  collectPmu: boolean
  victim: VictimWorkloadSpec
  victimTitle: string
  interferers: CoreInterfererSpec[]
  primitives: Array<{ key: string; label: string; color: string; target_hw: string; desc: string }>
  cLibraryPrograms: CProgramLibraryItem[]
  savedSchemes: ContentionSchemeItem[]
  schemeTotalCount: number
  launching: boolean
  hasResults: boolean
}>()

const emit = defineEmits<{
  (e: 'update:hubNode', node: HubNodeKey): void
  (e: 'update:activeSchemeKey', key: string | null): void
  (e: 'update:runName', v: string): void
  (e: 'resync-run-name'): void
  (e: 'update:rounds', r: number): void
  (e: 'update:collectPmu', v: boolean): void
  (e: 'apply-visual-scheme', schemeKey: string): void
  (e: 'clear-scheme'): void
  (e: 'set-solo-only'): void
  (e: 'apply-saved-scheme', sc: ContentionSchemeItem): void
  (e: 'open-scheme-drawer'): void
  (e: 'save-current-scheme'): void
  (e: 'pick-victim-real', progKey: string): void
  (e: 'pick-victim-synthetic', primKey: string): void
  (e: 'set-victim-opt', flag: string): void
  (e: 'set-victim-core', coreId: number): void
  (e: 'toggle-core-enabled', coreId: number): void
  (e: 'set-core-source-mode', payload: { coreId: number; sourceMode: 'real' | 'synthetic' }): void
  (e: 'apply-role-template', tplKey: 'std_1v3i' | 'unsat_1v1i' | 'unsat_1v2i' | 'swap_v_i'): void
  (e: 'apply-param-scale', payload: { param: 'ws' | 'stride' | 'duty' | 'mode'; value: number | string }): void
  (e: 'inject-workload-prim', primKey: string): void
  (e: 'launch-sequence-scheme', schemeKey: string): void
  (e: 'edit-program-code', progKey?: string): void
  (e: 'inspect-core-code', coreId: number | 'gcc_opt'): void
  (e: 'jump-view', view: 'timing' | 'code_cfg' | 'topology' | 'charts' | 'cli'): void
  (e: 'jump-tab', tab: 'batch' | 'autotune' | 'multiboard' | 'analytics' | 'workbook'): void
  (e: 'enqueue-batch'): void
  (e: 'launch-run'): void
}>()

const schemeGalleryTab = ref<'recommended' | 'all' | 'custom'>('recommended')
const victimGalleryTab = ref<'all' | 'synthetic' | 'real'>('all')
const victimSearch = ref('')
const localActiveSchemeKey = ref<string | null>(null)
const activeSelectedSchemeKey = computed<string | null>({
  get: () => (props.activeSchemeKey !== undefined ? props.activeSchemeKey : localActiveSchemeKey.value),
  set: (v) => {
    localActiveSchemeKey.value = v
    emit('update:activeSchemeKey', v)
  },
})
const expandedCardRemarks = ref<Record<string, boolean>>({})
const hoveredCardKey = ref<string | null>(null)
const jumpMenuOpen = ref(false)

function toggleRemark(key: string) {
  expandedCardRemarks.value = {
    ...expandedCardRemarks.value,
    [key]: !expandedCardRemarks.value[key],
  }
}

function onGlobalKeydown(ev: KeyboardEvent) {
  const tag = (ev.target as HTMLElement | null)?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return
  if (ev.altKey && ev.code === 'KeyE' && hoveredCardKey.value) {
    ev.preventDefault()
    toggleRemark(hoveredCardKey.value)
  }
}

onMounted(() => window.addEventListener('keydown', onGlobalKeydown))
onUnmounted(() => window.removeEventListener('keydown', onGlobalKeydown))

const halfLlc = computed(() => Math.max(64, Math.round(props.llcKb * 0.5)))
const twoLlc = computed(() => Math.max(256, Math.round(props.llcKb * 2)))
const victimCid = computed(() => Math.max(0, Math.min(props.boardCores - 1, Number(props.victim.core_id ?? 0))))

const PRIM_SHORT_CN: Record<string, string> = {
  cache: '缓存写原语',
  memory: '主存连续流原语',
  row_buffer: '跨行步长原语',
  tlb: '跨页步长原语',
  ss_ptr_chase: '指针链原语',
  bus_coherency: '原子锁原语',
  tim_duty_mixer: '占空比流原语',
  asm_micro: '缓存刷回原语',
  custom_c: '自定义C原语',
}

const PRIM_TINY_CN: Record<string, string> = {
  cache: '缓存写原语',
  memory: '主存流原语',
  row_buffer: '跨行步长原语',
  tlb: '跨页步长原语',
  ss_ptr_chase: '指针链原语',
  bus_coherency: '原子锁原语',
  tim_duty_mixer: '占空比流原语',
  asm_micro: '缓存刷回原语',
  custom_c: '自定义C原语',
}

interface FeaturedVisualScheme {
  key: string
  title: string
  stepTag?: string
  stepCount?: number
  recommended?: boolean
  hoverSummary: string
  detailDesc: string
}

const FEATURED_SCHEMES = computed<FeaturedVisualScheme[]>(() => [
  {
    key: 'paired_3phase',
    title: '三阶段配对基准',
    recommended: true,
    hoverSummary: '单核基线 → 空载同步校准 → 多核并发施压，自动扣除屏障开销',
    detailDesc: '按「单核独立运行 → 空载屏障开销校准 → 多核并发施压」三阶段循环配对采样，扣除同步自身开销。',
  },
  {
    key: 'channel_isolation',
    title: '四类原语单独排查',
    stepTag: '4步序列',
    stepCount: 4,
    recommended: true,
    hoverSummary: '依次单独运行缓存写原语 → 主存流原语 → 跨行步长原语 → 跨页步长原语',
    detailDesc: '拆分为 4 个独立顺序步骤依次执行，每步仅开启一类干扰原语，便于同程序同核数横向对比。',
  },
  {
    key: 'core_scaling',
    title: '干扰核数阶梯递增',
    stepTag: '1→2→3核',
    stepCount: 3,
    recommended: true,
    hoverSummary: '保持施压程序不变，按 1核 → 2核 → 3核阶梯递增运行',
    detailDesc: '固定被测程序与单核施压参数，按 1C → 2C → 3C 顺序分步加压测量耗时拐点。',
  },
  {
    key: 'duty_sweep',
    title: '占空比梯度加压',
    stepTag: '25→100%',
    stepCount: 4,
    hoverSummary: '按 25% → 50% → 75% → 100% 四个占空比梯度依次测试',
    detailDesc: '通过访存突发与空转留白控制施压占空比，由轻到重测量未饱和区响应斜率。',
  },
  {
    key: 'hetero_parallel',
    title: '三核异构混合 + PMU',
    stepTag: '含 perf',
    hoverSummary: '三颗后台核分别运行缓存写 + 跨行步长 + 跨页步长，并开启 perf 计数',
    detailDesc: '在 3 颗干扰核上并行运行不同类型施压程序，并在计时结束后独立采集 Linux perf 硬件计数器。',
  },
  {
    key: 'steady_loop',
    title: '12轮稳态收敛采样',
    stepTag: '12轮',
    hoverSummary: '预热后连续 12 轮交替配对采样，收窄 95% 置信区间',
    detailDesc: '执行 12 轮单核与并发交替配对采样，抑制冷缓存与偶发抖动，检验高分位耗时收敛性。',
  },
  {
    key: 'real_corun_verify',
    title: '真实多业务共跑验收',
    recommended: true,
    hoverSummary: '后台核并发挂载真实 C 业务程序共跑，检验混部时限余量',
    detailDesc: '在其余 CPU 核心同时运行真实 C 业务程序（图遍历、日志提交、连续流），直接检验混部耗时上界。',
  },
])

const recommendedSchemes = computed(() => FEATURED_SCHEMES.value.filter((s) => s.recommended))
const displayedBuiltinSchemes = computed(() =>
  schemeGalleryTab.value === 'recommended' ? recommendedSchemes.value : FEATURED_SCHEMES.value,
)
const customSchemeCount = computed(() => props.savedSchemes.length || props.schemeTotalCount)
const totalLibraryCount = computed(() => FEATURED_SCHEMES.value.length + customSchemeCount.value)

const activeSchemeObj = computed(() =>
  activeSelectedSchemeKey.value
    ? FEATURED_SCHEMES.value.find((s) => s.key === activeSelectedSchemeKey.value) || null
    : null,
)
const detectedActiveSchemeKey = computed(() => activeSelectedSchemeKey.value)

const activeInterfererList = computed(() =>
  props.interferers.filter((c) => c.enabled && c.core_id !== victimCid.value),
)

const totalBgWsKb = computed(() =>
  activeInterfererList.value.reduce((acc, c) => acc + Math.max(4, Number(c.working_set_kb) || 0), 0),
)

const totalAllWsKb = computed(
  () => Math.max(4, Number(props.victim.working_set_kb) || 0) + totalBgWsKb.value,
)

// 可视化工作集比例尺（相对板载 LLC 容量，1×LLC 处标刻度线）
const wsRulerModel = computed(() => {
  const llc = Math.max(128, props.llcKb || 1024)
  const scaleMax = Math.max(llc * 2, totalAllWsKb.value * 1.08)
  const llcTickPct = Number(((llc / scaleMax) * 100).toFixed(2))
  const vicWs = Math.max(4, Number(props.victim.working_set_kb) || 0)
  const segs: Array<{ id: string; label: string; kb: number; widthPct: number; color: string }> = [
    {
      id: `c${victimCid.value}`,
      label: `★C${victimCid.value}`,
      kb: vicWs,
      widthPct: Number(((vicWs / scaleMax) * 100).toFixed(2)),
      color: '#157f68',
    },
  ]
  const bgPalette = ['#2b547e', '#43698d', '#5c7c99', '#6e88a1']
  activeInterfererList.value.forEach((c, idx) => {
    const kb = Math.max(4, Number(c.working_set_kb) || 0)
    const isSpill = totalBgWsKb.value > llc
    segs.push({
      id: `c${c.core_id}`,
      label: `C${c.core_id}`,
      kb,
      widthPct: Number(((kb / scaleMax) * 100).toFixed(2)),
      color: isSpill ? '#9e3b33' : bgPalette[idx % bgPalette.length],
    })
  })
  return {
    llc,
    scaleMax,
    llcTickPct,
    segs,
    bgRatio: Number((totalBgWsKb.value / llc).toFixed(2)),
    allRatio: Number((totalAllWsKb.value / llc).toFixed(2)),
    spillsLlc: totalBgWsKb.value > llc,
  }
})

// 处境式启动状态文案（Rule 12：写出用户当前真实处境）
const runSituationCopy = computed(() => {
  if (!props.board) {
    return {
      tone: 'warn',
      text: '尚未选中开发板 — 请先在左上角选择在线板卡，或前往开发板管理接入 SSH',
    }
  }
  if (props.board.status !== 'online' && props.board.status !== 'busy') {
    return {
      tone: 'warn',
      text: `${props.board.name} 当前离线 — 请检查电源与网络连接后再下发实测`,
    }
  }
  if (activeInterfererList.value.length === 0) {
    return {
      tone: 'solo',
      text: `后台核已全部静默 — 本次将测量 ★CPU${victimCid.value} 单核无干扰基线 (${props.rounds} 轮)`,
    }
  }
  if (totalBgWsKb.value > props.llcKb) {
    return {
      tone: 'spill',
      text: `${activeInterfererList.value.length} 核并发施压 · 后台总工作集 ${totalBgWsKb.value} KiB 已超出板载 LLC (${wsRulerModel.value.bgRatio}×)`,
    }
  }
  return {
    tone: 'ready',
    text: `${activeInterfererList.value.length} 核并发施压 · 后台总工作集 ${totalBgWsKb.value} KiB 位于板载 LLC 容量内`,
  }
})

const liveInterfererVisualModel = computed(() =>
  props.interferers
    .filter((c) => c.core_id !== victimCid.value)
    .slice(0, 3)
    .map((ic) => {
      const isReal = ic.source_mode === 'real' || ic.primitive === 'real_prog'
      const short = !ic.enabled
        ? '静默'
        : isReal
          ? (ic.real_prog_label || '真实程序').replace(/[（(].*?[）)]/g, '').slice(0, 5)
          : PRIM_TINY_CN[ic.primitive] || (PRIM_SHORT_CN[ic.primitive] || ic.primitive).slice(0, 5)
      return {
        cid: ic.core_id,
        enabled: Boolean(ic.enabled),
        short,
        target: ic.primitive || 'cache',
      }
    }),
)

const liveInterfererSummary = computed(() => {
  const act = activeInterfererList.value
  if (act.length === 0) return '0 干扰核（单核基线）'
  const names = act.map((c) =>
    c.source_mode === 'real' || c.primitive === 'real_prog'
      ? c.real_prog_label || '真实程序'
      : PRIM_SHORT_CN[c.primitive] || c.primitive,
  )
  const uniq = Array.from(new Set(names))
  return `${act.length}C · ${uniq.slice(0, 2).join(' + ')}${uniq.length > 2 ? ' 等' : ''}`
})

const activeSchemeDisplayTitle = computed(() => {
  if (activeSchemeObj.value) return activeSchemeObj.value.title
  if (activeSelectedSchemeKey.value?.startsWith('saved:')) return '自定义方案'
  return liveInterfererSummary.value
})

function selectFeaturedScheme(key: string) {
  if (activeSelectedSchemeKey.value === key) {
    clearActiveScheme(true)
    return
  }
  activeSelectedSchemeKey.value = key
  emit('apply-visual-scheme', key)
  if (props.hubNode === 'schemes') {
    emit('update:hubNode', 'rig')
  }
}

function selectSavedScheme(sc: ContentionSchemeItem) {
  const k = `saved:${sc.id}`
  if (activeSelectedSchemeKey.value === k) {
    clearActiveScheme(true)
    return
  }
  activeSelectedSchemeKey.value = k
  emit('apply-saved-scheme', sc)
  if (props.hubNode === 'schemes') {
    emit('update:hubNode', 'rig')
  }
}

function clearActiveScheme(autoJump = true) {
  activeSelectedSchemeKey.value = null
  emit('clear-scheme')
  if (autoJump && props.hubNode === 'schemes') {
    emit('update:hubNode', 'rig')
  }
}

function handleToggleSoloOrCorun(mode: 'solo' | 'corun') {
  if (mode === 'solo') {
    activeSelectedSchemeKey.value = null
    emit('set-solo-only')
  } else if (activeInterfererList.value.length === 0) {
    emit('apply-role-template', 'std_1v3i')
  }
}

function savedSchemeVisualModel(sc: ContentionSchemeItem) {
  const rawIfs: CoreInterfererSpec[] =
    sc.scheme_type === 'suite'
      ? sc.payload?.configs?.[0]?.interferers || []
      : sc.payload?.interferers || []
  return [1, 2, 3].map((cid) => {
    const found = rawIfs.find((x) => Number(x.core_id) === cid)
    const en = Boolean(found && found.enabled !== false)
    const prim = found?.primitive || 'cache'
    const target =
      prim === 'tlb'
        ? 'tlb'
        : prim === 'row_buffer' || prim === 'memory'
          ? 'dram'
          : prim === 'bus_coherency'
            ? 'bus'
            : 'llc'
    return {
      cid,
      enabled: en,
      short: en ? PRIM_TINY_CN[prim] || (PRIM_SHORT_CN[prim] || prim).slice(0, 4) : '静默',
      target,
    }
  })
}

const filteredRealPrograms = computed(() => {
  const kw = victimSearch.value.trim().toLowerCase()
  const list = [...props.cLibraryPrograms]
  list.sort((a, b) => {
    const fa = Number(Boolean(a.is_favorite))
    const fb = Number(Boolean(b.is_favorite))
    if (fa !== fb) return fb - fa
    const va = a.compat?.run_status === 'verified' ? 1 : 0
    const vb = b.compat?.run_status === 'verified' ? 1 : 0
    return vb - va
  })
  if (!kw) return list
  return list.filter((p) => {
    const meta = resolveProgramMeta(p)
    const primaryHay = `${p.name} ${p.key} ${p.category} ${meta.progType} ${meta.author} ${meta.sharedResources.join(' ')} ${p.sensitivity_tags || ''}`
    return matchesSemanticSearch(primaryHay, kw) || (p.description || '').toLowerCase().includes(kw)
  })
})

interface SyntheticVictimItem {
  key: string
  name: string
  resources: string[]
  desc: string
}

const SYNTHETIC_VICTIM_PROBES: SyntheticVictimItem[] = [
  {
    key: 'cache',
    name: '缓存写原语',
    resources: ['Shared LLC'],
    desc: '按 64B 缓存行步长循环扫描可调工作集',
  },
  {
    key: 'row_buffer',
    name: '跨行步长原语',
    resources: ['DRAM Bank'],
    desc: '前后双半区 ≥8KiB 大步长交替读写',
  },
  {
    key: 'tlb',
    name: '跨页步长原语',
    resources: ['dTLB / PTW'],
    desc: '固定以 4KiB 物理页步长跨页跳跃访存',
  },
  {
    key: 'ss_ptr_chase',
    name: '指针链原语',
    resources: ['反预取延迟'],
    desc: '单环指针解引用，规避硬件顺序预取',
  },
  {
    key: 'memory',
    name: '主存连续流原语',
    resources: ['主存连续流'],
    desc: '超 LLC 大数组连续突发读写',
  },
  {
    key: 'bus_coherency',
    name: '原子锁原语',
    resources: ['原子读改写'],
    desc: '跨核共享缓存行高频原子累加',
  },
  {
    key: 'tim_duty_mixer',
    name: '占空比流原语',
    resources: ['可调占空比'],
    desc: '按设定占空比交替执行访存突发与空转',
  },
  {
    key: 'asm_micro',
    name: '缓存刷回原语',
    resources: ['ARM64 civac'],
    desc: '执行底层缓存清理失效指令刷回脏行',
  },
]

const filteredSyntheticPrograms = computed(() => {
  const kw = victimSearch.value.trim().toLowerCase()
  if (!kw) return SYNTHETIC_VICTIM_PROBES
  return SYNTHETIC_VICTIM_PROBES.filter((pb) => {
    const primaryHay = `${pb.name} ${pb.key} ${pb.resources.join(' ')} 合成`
    return matchesSemanticSearch(primaryHay, kw) || pb.desc.toLowerCase().includes(kw)
  })
})

function syntheticDefaultSpec(primKey: string) {
  return getPrimitiveParamSpec(primKey, props.llcKb)
}

function isSyntheticItemSelected(primKey: string): boolean {
  return victimIsSynthetic.value && props.victim.kind === primKey
}

function onUpdateSyntheticVictimParam(
  primKey: string,
  payload: {
    field: 'working_set_kb' | 'stride_bytes' | 'access_mode' | 'duty_pct' | 'iterations'
    value: number | string
  },
) {
  if (!isSyntheticItemSelected(primKey)) {
    emit('pick-victim-synthetic', primKey)
  }
  ;(props.victim as any)[payload.field] = payload.value
}

function openVictimSelector(tab: 'all' | 'synthetic' | 'real' = 'all') {
  victimGalleryTab.value = tab
  emit('update:hubNode', 'victim')
}

const victimIsSynthetic = computed(
  () =>
    props.victim.source_mode === 'synthetic' ||
    SYNTHETIC_VICTIM_PROBES.some((x) => x.key === props.victim.kind),
)

function isVictimProgramSelected(prog: CProgramLibraryItem): boolean {
  if (victimIsSynthetic.value) return false
  if (props.victim.prog_key && props.victim.prog_key === prog.key) return true
  const shortName = prog.name.split(' ')[0]
  return props.victimTitle === shortName
}

const physicalCoreList = computed(() => Array.from({ length: props.boardCores }, (_, i) => i))

function getCoreInterferer(cid: number): CoreInterfererSpec | undefined {
  return props.interferers.find((c) => c.core_id === cid)
}

function coreWorkloadShort(cid: number): string {
  const ic = getCoreInterferer(cid)
  if (!ic || !ic.enabled) return '休眠静默'
  if (isCoreRealMode(ic)) return ic.real_prog_label || '真实程序'
  return PRIM_SHORT_CN[ic.primitive] || ic.primitive
}

function isCoreRealMode(ic: CoreInterfererSpec | undefined): boolean {
  if (!ic) return false
  return ic.source_mode === 'real' || ic.primitive === 'real_prog' || ic.primitive === 'shell_cmd'
}

function applyCoreRecommendedParams(ic: CoreInterfererSpec) {
  const sp = getPrimitiveParamSpec(ic.primitive, props.llcKb)
  ic.working_set_kb = sp.wsDefault
  ic.stride_bytes = sp.strideDefault
  ic.access_mode = sp.modeDefault
  ic.duty_pct = sp.dutyDefault
}

function onInterfererRealProgChange(ic: CoreInterfererSpec, progKey: string) {
  const found = props.cLibraryPrograms.find((p) => p.key === progKey)
  if (!found) return
  ic.enabled = true
  ic.source_mode = 'real'
  ic.primitive = 'real_prog'
  ic.real_prog_key = found.key
  ic.real_prog_label = found.name.split(' ')[0]
  ic.working_set_kb = found.working_set_kb || props.llcKb
  if (found.c_code) {
    ic.custom_c_code = found.c_code
    const tags = parseCodeParamTags(found.c_code)
    ic.tag_params = buildDefaultTagValues(tags)
  }
}

function formatStrideMicroTag(strideB: number | undefined): string {
  const st = Math.max(1, Math.round(Number(strideB) || 64))
  if (st < 64) return `${st}B行内`
  if (st === 64) return '64B行'
  if (st === 4096) return '4K页'
  return st >= 1024 && st % 1024 === 0 ? `${st / 1024}K跨步` : `${st}B`
}

const syncRefCore = computed(() => activeInterfererList.value[0] || props.interferers[0] || null)
const syncWsVal = computed(() => Math.max(4, Math.round(Number(syncRefCore.value?.working_set_kb || props.llcKb))))
const syncStrideVal = computed(() => Math.max(1, Math.round(Number(syncRefCore.value?.stride_bytes || 64))))
const syncDutyVal = computed(() => Math.max(1, Math.min(100, Math.round(Number(syncRefCore.value?.duty_pct ?? 100)))))

const syncWsLog = computed(() => Math.min(14, Math.max(2, Number(Math.log2(syncWsVal.value).toFixed(2)))))
const syncStrideLog = computed(() => Math.min(14, Math.max(0, Number(Math.log2(syncStrideVal.value).toFixed(2)))))

function onSyncWsSlider(logVal: number) {
  const kb = Math.max(4, Math.round(Math.pow(2, logVal)))
  emit('apply-param-scale', { param: 'ws', value: kb })
}

function onSyncStrideSlider(logVal: number) {
  const b = Math.max(1, Math.round(Math.pow(2, logVal)))
  emit('apply-param-scale', { param: 'stride', value: b })
}

const victimParamTags = computed<CodeParamTag[]>(() => {
  if (victimIsSynthetic.value || !props.victim.custom_c_code) return []
  return parseCodeParamTags(props.victim.custom_c_code).slice(0, 4)
})

function getCoreRealParamTags(ic: CoreInterfererSpec | undefined): CodeParamTag[] {
  if (!ic || !ic.custom_c_code) return []
  return parseCodeParamTags(ic.custom_c_code).slice(0, 3)
}

function setTagParamVal(
  holder: { tag_params?: Record<string, number | string> },
  tag: CodeParamTag,
  rawVal: string,
) {
  if (!holder.tag_params) holder.tag_params = {}
  holder.tag_params[tag.name] =
    tag.kind === 'enum' ? rawVal : tag.kind === 'float' ? Number.parseFloat(rawVal) || 0 : Math.round(Number(rawVal) || 0)
}
</script>

<template>
  <div class="bench-stage" :class="{ 'is-rig-home': hubNode === 'rig' }">
    <!-- ==================== 首屏：单一视觉焦点 —— 无外框四核拓扑 + 总线直连 LLC 比例尺 + 无框运行轨 ==================== -->
    <section v-if="hubNode === 'rig'" class="rig-workspace">
      <!-- 左侧主焦点 (1.68fr)：零外框套框，四颗物理核直接连向共享 LLC 容量标尺 -->
      <div class="soc-die-bench">
        <div class="sdb-bar">
          <div class="sdb-heading">
            <strong>片上多核负载部署</strong>
            <span class="sdb-sub mono">{{ board?.name || '未选板卡' }} · {{ boardCores }} Cores</span>
          </div>
          <div class="sdb-mode-seg">
            <button
              type="button"
              :class="{ active: activeInterfererList.length === 0 }"
              @click="handleToggleSoloOrCorun('solo')"
            >
              单核基线
            </button>
            <button
              type="button"
              :class="{ active: activeInterfererList.length === 1 }"
              @click="emit('apply-role-template', 'unsat_1v1i')"
            >
              1+1 对照
            </button>
            <button
              type="button"
              :class="{ active: activeInterfererList.length >= 2 }"
              @click="handleToggleSoloOrCorun('corun')"
            >
              1+{{ Math.max(2, boardCores - 1) }} 并发
            </button>
          </div>
        </div>

        <!-- 四核物理排布：单层平面色块（内部零按钮边框、零虚线分割），被测主核 1.34fr 加宽突出 -->
        <div class="die-cores-strip">
          <div
            v-for="cid in physicalCoreList"
            :key="cid"
            class="die-core-slot"
            :class="{
              'is-victim': cid === victimCid,
              'is-active': cid !== victimCid && Boolean(getCoreInterferer(cid)?.enabled),
              'is-idle': cid !== victimCid && !getCoreInterferer(cid)?.enabled,
            }"
          >
            <template v-if="cid === victimCid">
              <div class="dcs-head">
                <span class="dcs-id victim">★ CPU {{ cid }}</span>
                <div class="dcs-inline-sw" @click.stop>
                  <button
                    type="button"
                    :class="{ on: victimIsSynthetic }"
                    @click="openVictimSelector('synthetic')"
                  >
                    合成
                  </button>
                  <i>/</i>
                  <button
                    type="button"
                    :class="{ on: !victimIsSynthetic }"
                    @click="openVictimSelector('real')"
                  >
                    真实
                  </button>
                </div>
              </div>
              <button type="button" class="dcs-main-pick" @click="openVictimSelector('all')">
                <strong>{{ victimTitle }}</strong>
                <span class="mono">
                  {{ victim.working_set_kb }} KiB ·
                  <template v-if="victimIsSynthetic">+{{ victim.stride_bytes || 64 }}B</template>
                  <template v-else>{{ victim.iterations }} iter</template>
                </span>
              </button>
              <div class="dcs-foot">
                <button type="button" @click="openVictimSelector('all')">换程序 →</button>
                <button type="button" class="muted" @click="emit('jump-view', 'code_cfg')">源码/CFG</button>
              </div>
            </template>

            <template v-else>
              <div class="dcs-head">
                <span class="dcs-id">CPU {{ cid }}</span>
                <button
                  type="button"
                  class="dcs-pwr-btn"
                  :class="{ on: Boolean(getCoreInterferer(cid)?.enabled) }"
                  :title="getCoreInterferer(cid)?.enabled ? '点击切换为休眠静默' : '点击激活此后台施压核'"
                  @click.stop="emit('toggle-core-enabled', cid)"
                >
                  {{ getCoreInterferer(cid)?.enabled ? '● 施压' : '○ 静默' }}
                </button>
              </div>
              <button
                type="button"
                class="dcs-main-pick"
                @click="emit('update:hubNode', 'cores')"
              >
                <strong>{{ coreWorkloadShort(cid) }}</strong>
                <span v-if="getCoreInterferer(cid)?.enabled" class="mono">
                  {{ getCoreInterferer(cid)!.working_set_kb }}K · +{{ getCoreInterferer(cid)!.stride_bytes }}B · {{ getCoreInterferer(cid)!.duty_pct || 100 }}%
                </span>
                <span v-else class="mono muted">不产生共享访存</span>
              </button>
              <div class="dcs-foot">
                <button type="button" @click="emit('update:hubNode', 'cores')">调参 →</button>
                <button
                  type="button"
                  class="muted"
                  title="将此核切换为被测主核"
                  @click="emit('set-victim-core', cid)"
                >
                  设为被测
                </button>
              </div>
            </template>
          </div>
        </div>

        <!-- 纯线条片上互连汇流总线（零外框：直接把上方 4 颗物理核心汇入下方共享 LLC 容量尺） -->
        <svg viewBox="0 0 600 32" class="soc-bus-connector" aria-hidden="true">
          <line x1="88" y1="0" x2="88" y2="16" class="sbc-tap active victim" />
          <line
            v-for="(tapX, idx) in [252, 393, 534].slice(0, Math.max(0, physicalCoreList.length - 1))"
            :key="tapX"
            :x1="tapX"
            y1="0"
            :x2="tapX"
            y2="16"
            class="sbc-tap"
            :class="{ active: Boolean(getCoreInterferer(physicalCoreList[idx + 1])?.enabled) }"
          />
          <line x1="88" y1="16" x2="534" y2="16" class="sbc-rail" />
          <line x1="300" y1="16" x2="300" y2="27" class="sbc-drop" />
          <polygon points="295.5,25 304.5,25 300,31" class="sbc-arrow" />
        </svg>

        <!-- 共享末级缓存工作集比例尺（无外框，直接用视觉堆叠条表达是否溢出 LLC） -->
        <div class="llc-ruler-block">
          <div class="lrb-top">
            <span class="lrb-title">共享 LLC 工作集占比 ({{ llcKb }} KiB)</span>
            <div class="lrb-nums mono">
              <span>被测 {{ victim.working_set_kb }}K</span>
              <template v-if="activeInterfererList.length > 0">
                <span>+ 后台 {{ totalBgWsKb }}K ({{ wsRulerModel.bgRatio }}×LLC)</span>
              </template>
              <strong v-if="wsRulerModel.spillsLlc" class="spill-flag">溢出 LLC</strong>
            </div>
          </div>
          <div class="lrb-track">
            <div
              v-for="seg in wsRulerModel.segs"
              :key="seg.id"
              class="lrb-seg"
              :style="{ width: `${seg.widthPct}%`, background: seg.color }"
              :title="`${seg.label}: ${seg.kb} KiB`"
            >
              <span v-if="seg.widthPct >= 10">{{ seg.label }} {{ seg.kb }}K</span>
            </div>
            <div
              class="lrb-llc-tick"
              :style="{ left: `${wsRulerModel.llcTickPct}%` }"
              :title="`板载共享末级缓存边界 1×LLC = ${llcKb} KiB`"
            >
              <span>1×LLC</span>
            </div>
          </div>
        </div>

        <div class="sdbs-links">
          <button type="button" @click="emit('jump-view', 'topology')">硬件共享存储拓扑 →</button>
          <button type="button" @click="emit('jump-view', 'charts')">参数影响分析 →</button>
          <button type="button" @click="emit('jump-view', 'cli')">板端命令行 →</button>
        </div>
      </div>

      <!-- 右侧控制与可选方案轨 (1fr)：仅用单根竖向细分割线分隔，零外框卡片、零彩色警告框 -->
      <aside class="rig-control-rail">
        <div class="rcr-launch-zone">
          <div v-if="runName !== undefined" class="rcr-title-row">
            <input
              :value="runName"
              class="rcr-name-inp"
              placeholder="输入实验记录名称..."
              :title="`实验记录名：${runName}`"
              @input="emit('update:runName', ($event.target as HTMLInputElement).value)"
            />
            <button
              v-if="runNameEdited || (autoRunName && runName !== autoRunName)"
              type="button"
              class="rcr-resync"
              :title="`恢复自动命名：${autoRunName}`"
              @click="emit('resync-run-name')"
            >
              ↻
            </button>
          </div>

          <div class="rcr-situation" :class="runSituationCopy.tone">
            <i class="rcr-sit-dot"></i>
            <span>{{ runSituationCopy.text }}</span>
          </div>

          <div class="rcr-params-row">
            <label class="rcr-field" title="三相配对重复测量轮次 (3~20)">
              <span>重复</span>
              <input
                :value="rounds"
                type="number"
                min="3"
                max="20"
                class="mono"
                @input="emit('update:rounds', Number(($event.target as HTMLInputElement).value) || 6)"
              />
              <span>轮</span>
            </label>
            <label class="rcr-chk" title="主计时结束后独立运行一轮 Linux perf 采集硬件性能计数器">
              <input
                :checked="collectPmu"
                type="checkbox"
                @change="emit('update:collectPmu', ($event.target as HTMLInputElement).checked)"
              />
              <span>采集 perf PMU 计数</span>
            </label>
          </div>

          <button
            v-if="activeSchemeObj?.stepCount"
            type="button"
            class="rcr-run-btn"
            :disabled="launching || !board"
            @click="emit('launch-sequence-scheme', activeSchemeObj.key)"
          >
            ▶ 按序执行方案 ({{ activeSchemeObj.stepCount }} 步)
          </button>
          <button
            v-else
            type="button"
            class="rcr-run-btn"
            :disabled="launching || !board"
            @click="emit('launch-run')"
          >
            {{ launching ? '正在实板测量...' : `▶ 开始实板测试 (${rounds} 轮)` }}
          </button>

          <div class="rcr-sub-acts">
            <button type="button" @click="emit('save-current-scheme')">保存为方案</button>
            <button type="button" @click="emit('enqueue-batch'); emit('jump-tab', 'batch')">送入批量测试 →</button>
          </div>
        </div>

        <!-- 次级：可选测试方案无框列表（拉开间距区分层级，不再套卡片框） -->
        <div class="rcr-schemes-list">
          <div class="rsl-head">
            <span>可选测试流程模板</span>
            <button
              v-if="activeSelectedSchemeKey"
              type="button"
              class="rsl-link danger"
              @click="clearActiveScheme(false)"
            >
              取消模板
            </button>
            <button
              v-else
              type="button"
              class="rsl-link"
              @click="emit('update:hubNode', 'schemes')"
            >
              全部 ({{ totalLibraryCount }}) →
            </button>
          </div>
          <button
            v-for="sc in recommendedSchemes"
            :key="sc.key"
            type="button"
            class="rsl-row"
            :class="{ active: detectedActiveSchemeKey === sc.key }"
            :title="sc.hoverSummary"
            @click="selectFeaturedScheme(sc.key)"
          >
            <span class="rsl-name">{{ sc.title }}</span>
            <span v-if="sc.stepTag" class="rsl-step mono">{{ sc.stepTag }}</span>
          </button>
        </div>
      </aside>
    </section>

    <!-- ==================== 子视图：可选测试方案库 ==================== -->
    <section v-else-if="hubNode === 'schemes'" class="sub-container">
      <header class="sub-head">
        <h1>可选测试方案库</h1>
        <div class="sub-tabs">
          <button
            type="button"
            :class="{ active: activeSelectedSchemeKey === null }"
            @click="clearActiveScheme(true)"
          >
            {{ activeSelectedSchemeKey === null ? '✓ 自由配置模式' : '恢复自由配置' }}
          </button>
          <button
            type="button"
            :class="{ active: schemeGalleryTab === 'recommended' }"
            @click="schemeGalleryTab = 'recommended'"
          >
            常用 ({{ recommendedSchemes.length }})
          </button>
          <button
            type="button"
            :class="{ active: schemeGalleryTab === 'all' }"
            @click="schemeGalleryTab = 'all'"
          >
            全部 ({{ totalLibraryCount }})
          </button>
          <button
            type="button"
            :class="{ active: schemeGalleryTab === 'custom' }"
            @click="schemeGalleryTab = 'custom'"
          >
            自定义 ({{ customSchemeCount }})
          </button>
          <button type="button" class="back-btn" @click="emit('update:hubNode', 'rig')">
            ← 返回实验台
          </button>
        </div>
      </header>

      <div
        v-if="schemeGalleryTab === 'recommended' || schemeGalleryTab === 'all'"
        class="scheme-grid"
        :class="{ 'two-col': schemeGalleryTab === 'recommended' }"
      >
        <article
          v-for="sc in displayedBuiltinSchemes"
          :key="sc.key"
          class="scheme-tile"
          :class="{ selected: detectedActiveSchemeKey === sc.key }"
          :data-hover-tip="expandedCardRemarks[`sc:${sc.key}`] ? '' : sc.hoverSummary"
          @mouseenter="hoveredCardKey = `sc:${sc.key}`"
          @mouseleave="hoveredCardKey = null"
          @click="selectFeaturedScheme(sc.key)"
        >
          <div class="st-diagram">
            <VisioSchematics mode="scheme" :variant="sc.key" :llc-kb="llcKb" />
          </div>
          <div class="st-foot">
            <div class="st-row">
              <strong>{{ sc.title }}</strong>
              <!-- 标签只给特别的信息：仅多步序列或含 perf 贴标签 -->
              <code v-if="sc.stepTag" class="st-tag mono">{{ sc.stepTag }}</code>
              <button
                type="button"
                class="st-exp"
                :title="expandedCardRemarks[`sc:${sc.key}`] ? '收起详情' : '展开详情 (Alt+E)'"
                @click.stop="toggleRemark(`sc:${sc.key}`)"
              >
                {{ expandedCardRemarks[`sc:${sc.key}`] ? '▾' : '▸' }}
              </button>
            </div>
            <p v-if="expandedCardRemarks[`sc:${sc.key}`]" class="st-desc" @click.stop>
              {{ sc.detailDesc }}
            </p>
          </div>
        </article>

        <template v-if="schemeGalleryTab === 'all'">
          <article
            v-for="sc in savedSchemes"
            :key="'sv-' + sc.id"
            class="scheme-tile"
            :class="{ selected: activeSelectedSchemeKey === `saved:${sc.id}` }"
            @click="selectSavedScheme(sc)"
          >
            <div class="st-diagram">
              <VisioSchematics
                mode="saved"
                variant="saved"
                :llc-kb="sc.ref_llc_kb || llcKb"
                :saved-cores="savedSchemeVisualModel(sc)"
                :is-suite="sc.scheme_type === 'suite'"
                :suite-count="sc.config_count || 1"
                :rounds="sc.rounds || 6"
              />
            </div>
            <div class="st-foot">
              <div class="st-row">
                <strong>{{ sc.name }}</strong>
                <code class="st-tag custom mono">
                  {{ sc.scheme_type === 'suite' ? `${sc.config_count}步自定义` : '自定义' }}
                </code>
              </div>
            </div>
          </article>
        </template>
      </div>

      <div v-else class="saved-pane">
        <div v-if="savedSchemes.length === 0" class="empty-strip">
          <span>还没有保存过自定义测试方案 — 在实验台调好多核参数后点「保存为方案」即可沉淀复用。</span>
          <button type="button" class="flat-btn" @click="emit('open-scheme-drawer')">方案库管理</button>
        </div>
        <template v-else>
          <div class="scheme-grid">
            <article
              v-for="sc in savedSchemes"
              :key="sc.id"
              class="scheme-tile"
              :class="{ selected: activeSelectedSchemeKey === `saved:${sc.id}` }"
              @click="selectSavedScheme(sc)"
            >
              <div class="st-diagram">
                <VisioSchematics
                  mode="saved"
                  variant="saved"
                  :llc-kb="sc.ref_llc_kb || llcKb"
                  :saved-cores="savedSchemeVisualModel(sc)"
                  :is-suite="sc.scheme_type === 'suite'"
                  :suite-count="sc.config_count || 1"
                  :rounds="sc.rounds || 6"
                />
              </div>
              <div class="st-foot">
                <div class="st-row">
                  <strong>{{ sc.name }}</strong>
                  <code v-if="sc.scheme_type === 'suite'" class="st-tag mono">{{ sc.config_count }}组</code>
                </div>
              </div>
            </article>
          </div>
          <div style="margin-top: 12px">
            <button type="button" class="flat-btn" @click="emit('open-scheme-drawer')">
              管理分享 / 克隆 / 删除方案 →
            </button>
          </div>
        </template>
      </div>
    </section>

    <!-- ==================== 子视图：被测核程序选择（带工作集相对 LLC 可视化微条，只标特殊状态） ==================== -->
    <section v-else-if="hubNode === 'victim'" class="sub-container">
      <header class="sub-head">
        <h1>选择被测核 (★CPU {{ victimCid }}) 程序</h1>
        <div class="sub-tabs">
          <button
            type="button"
            :class="{ active: victimGalleryTab === 'all' }"
            @click="victimGalleryTab = 'all'"
          >
            全部 ({{ SYNTHETIC_VICTIM_PROBES.length + cLibraryPrograms.length }})
          </button>
          <button
            type="button"
            :class="{ active: victimGalleryTab === 'synthetic' }"
            @click="victimGalleryTab = 'synthetic'"
          >
            合成探针 ({{ SYNTHETIC_VICTIM_PROBES.length }})
          </button>
          <button
            type="button"
            :class="{ active: victimGalleryTab === 'real' }"
            @click="victimGalleryTab = 'real'"
          >
            真实 C 程序 ({{ cLibraryPrograms.length }})
          </button>
          <button type="button" class="back-btn" @click="emit('update:hubNode', 'rig')">
            ← 返回实验台
          </button>
        </div>
      </header>

      <div class="search-bar">
        <input
          v-model="victimSearch"
          type="text"
          placeholder="按程序名或敏感层级筛选（如：滑窗、FFT、图遍历、TLB、跨行）..."
        />
        <button type="button" class="flat-btn" @click="emit('edit-program-code')">
          源码编辑器
        </button>
      </div>

      <div class="prog-table-wrap">
        <div
          v-if="(victimGalleryTab === 'all' || victimGalleryTab === 'synthetic') && filteredSyntheticPrograms.length > 0"
          class="pt-section"
        >
          <div class="pt-sec-hd">合成访存探针 ({{ filteredSyntheticPrograms.length }})</div>
          <div class="pt-col-head">
            <span></span>
            <span>探针名称</span>
            <span>工作集 vs 板载 LLC</span>
            <span>敏感共享资源</span>
            <span class="act">操作</span>
          </div>
          <div
            v-for="pb in filteredSyntheticPrograms"
            :key="'syn-' + pb.key"
            class="pt-row-wrap"
            :class="{ selected: isSyntheticItemSelected(pb.key) }"
          >
            <div class="pt-row" @click="emit('pick-victim-synthetic', pb.key)">
              <span class="pt-sel-dot" :class="{ on: isSyntheticItemSelected(pb.key) }"></span>
              <strong class="pt-name">{{ pb.name }}</strong>
              <div class="pt-ws-meter" :title="`默认工作集相对板载 LLC (${llcKb} KiB)`">
                <div class="pwm-track">
                  <div
                    class="pwm-fill"
                    :style="{
                      width: `${Math.min(100, ((isSyntheticItemSelected(pb.key) ? victim.working_set_kb : syntheticDefaultSpec(pb.key).wsDefault) / Math.max(128, llcKb * 2)) * 100)}%`,
                    }"
                  ></div>
                  <i class="pwm-llc-line" style="left: 50%"></i>
                </div>
                <code class="mono">
                  {{ isSyntheticItemSelected(pb.key) ? victim.working_set_kb : syntheticDefaultSpec(pb.key).wsDefault }}K · +{{ isSyntheticItemSelected(pb.key) ? victim.stride_bytes || 64 : syntheticDefaultSpec(pb.key).strideDefault }}B
                </code>
              </div>
              <span class="pt-res">{{ pb.resources.join(' · ') }}</span>
              <div class="pt-acts" @click.stop>
                <button type="button" @click="toggleRemark(`syn:${pb.key}`)">
                  {{ expandedCardRemarks[`syn:${pb.key}`] ? '收起 ▾' : '代码/CFG ▸' }}
                </button>
                <button
                  type="button"
                  @click="emit('pick-victim-synthetic', pb.key); emit('inspect-core-code', victimCid)"
                >
                  编辑
                </button>
              </div>
            </div>

            <VictimCodeCfgDrawer
              v-if="expandedCardRemarks[`syn:${pb.key}`]"
              :uid-key="`syn-${pb.key}`"
              :program-title="pb.name"
              :program-desc="pb.desc"
              :is-synthetic="true"
              :synthetic-kind="pb.key"
              :working-set-kb="isSyntheticItemSelected(pb.key) ? victim.working_set_kb : syntheticDefaultSpec(pb.key).wsDefault"
              :stride-bytes="isSyntheticItemSelected(pb.key) ? victim.stride_bytes || 64 : syntheticDefaultSpec(pb.key).strideDefault"
              :access-mode="isSyntheticItemSelected(pb.key) ? victim.access_mode || 'write' : syntheticDefaultSpec(pb.key).modeDefault"
              :duty-pct="isSyntheticItemSelected(pb.key) ? victim.duty_pct || 100 : syntheticDefaultSpec(pb.key).dutyDefault"
              :iterations="isSyntheticItemSelected(pb.key) ? victim.iterations : 8"
              :llc-kb="llcKb"
              :is-selected="isSyntheticItemSelected(pb.key)"
              @select-program="emit('pick-victim-synthetic', pb.key)"
              @edit-code="emit('pick-victim-synthetic', pb.key); emit('inspect-core-code', victimCid)"
              @update-synthetic-param="(p) => onUpdateSyntheticVictimParam(pb.key, p)"
            />
          </div>
        </div>

        <div
          v-if="(victimGalleryTab === 'all' || victimGalleryTab === 'real') && filteredRealPrograms.length > 0"
          class="pt-section"
        >
          <div class="pt-sec-hd">真实 C 基准与业务程序 ({{ filteredRealPrograms.length }})</div>
          <div class="pt-col-head">
            <span></span>
            <span>程序名称与状态</span>
            <span>工作集 vs 板载 LLC</span>
            <span>敏感共享资源</span>
            <span class="act">操作</span>
          </div>
          <div
            v-for="lp in filteredRealPrograms"
            :key="'real-' + lp.key"
            class="pt-row-wrap"
            :class="{ selected: isVictimProgramSelected(lp) }"
          >
            <div class="pt-row" @click="emit('pick-victim-real', lp.key)">
              <span class="pt-sel-dot" :class="{ on: isVictimProgramSelected(lp) }"></span>
              <div class="pt-title-cell">
                <strong class="pt-name">{{ lp.name.split(' ')[0] }}</strong>
                <!-- 标签只给特别的信息：仅收藏、已实测或超出 LLC 时显示 -->
                <span v-if="lp.is_favorite" class="sp-badge star">★</span>
                <span v-if="lp.compat?.run_status === 'verified'" class="sp-badge ok">已实测</span>
                <span v-if="lp.working_set_kb > llcKb" class="sp-badge warn">&gt;LLC</span>
              </div>
              <div class="pt-ws-meter" :title="`工作集 ${lp.working_set_kb} KiB vs 板载 LLC ${llcKb} KiB`">
                <div class="pwm-track">
                  <div
                    class="pwm-fill"
                    :class="{ spill: lp.working_set_kb > llcKb }"
                    :style="{ width: `${Math.min(100, (lp.working_set_kb / Math.max(128, llcKb * 2)) * 100)}%` }"
                  ></div>
                  <i class="pwm-llc-line" style="left: 50%"></i>
                </div>
                <code class="mono">{{ lp.working_set_kb }}K · {{ lp.default_iters || 4 }}轮</code>
              </div>
              <span class="pt-res">{{ resolveProgramMeta(lp).sharedResources.slice(0, 2).join(' · ') }}</span>
              <div class="pt-acts" @click.stop>
                <button type="button" @click="toggleRemark(`vp:${lp.key}`)">
                  {{ expandedCardRemarks[`vp:${lp.key}`] ? '收起 ▾' : '代码/CFG ▸' }}
                </button>
                <button type="button" @click="emit('edit-program-code', lp.key)">编辑</button>
              </div>
            </div>

            <VictimCodeCfgDrawer
              v-if="expandedCardRemarks[`vp:${lp.key}`]"
              :uid-key="`real-${lp.key}`"
              :program-title="lp.name.split(' ')[0]"
              :program-desc="lp.description || lp.name"
              :is-synthetic="false"
              :c-code="lp.c_code || ''"
              :working-set-kb="isVictimProgramSelected(lp) ? victim.working_set_kb : lp.working_set_kb"
              :iterations="isVictimProgramSelected(lp) ? victim.iterations : lp.default_iters || 4"
              :llc-kb="llcKb"
              :is-selected="isVictimProgramSelected(lp)"
              :tag-values="isVictimProgramSelected(lp) ? victim.tag_params || null : null"
              @select-program="emit('pick-victim-real', lp.key)"
              @edit-code="emit('edit-program-code', lp.key)"
            />
          </div>
        </div>
      </div>
    </section>

    <!-- ==================== 子视图：并发干扰参数微调 ==================== -->
    <section v-else class="sub-container">
      <header class="sub-head">
        <h1>并发干扰核参数配置</h1>
        <div class="sub-tabs">
          <button type="button" @click="handleToggleSoloOrCorun('solo')">全静默 (0C)</button>
          <button type="button" @click="emit('apply-role-template', 'unsat_1v1i')">1+1 单核对照</button>
          <button type="button" @click="emit('apply-role-template', 'std_1v3i')">1+3 满核施压</button>
          <button type="button" @click="emit('apply-role-template', 'swap_v_i')">⇄ 换被测核</button>
          <button type="button" class="back-btn" @click="emit('update:hubNode', 'rig')">
            ← 返回实验台
          </button>
        </div>
      </header>

      <!-- 统一施压参数同步滑杆台（扁平无框套框） -->
      <div class="sync-strip">
        <div class="ss-prims">
          <span class="ss-lbl">同步测试负载</span>
          <button
            v-for="wp in [
              { key: 'cache', label: '共享缓存写' },
              { key: 'memory', label: '主存连续流' },
              { key: 'row_buffer', label: '跨行步长' },
              { key: 'tlb', label: '跨页步长' },
              { key: 'ss_ptr_chase', label: '随机指针' },
              { key: 'bus_coherency', label: '原子锁' },
              { key: 'tim_duty_mixer', label: '占空比流' },
              { key: 'asm_micro', label: '缓存刷回' },
            ]"
            :key="wp.key"
            type="button"
            :class="{ active: activeInterfererList.length > 0 && activeInterfererList.every((c) => c.primitive === wp.key && !isCoreRealMode(c)) }"
            @click="emit('inject-workload-prim', wp.key)"
          >
            {{ wp.label }}
          </button>
        </div>

        <div class="ss-sliders">
          <div class="ss-col">
            <div class="ssc-top">
              <span>工作集 (KiB)</span>
              <input
                :value="syncWsVal"
                type="number"
                min="4"
                max="65536"
                step="1"
                list="lo-ws-suggestions"
                class="mono"
                @change="emit('apply-param-scale', { param: 'ws', value: Math.max(4, Number(($event.target as HTMLInputElement).value) || llcKb) })"
              />
            </div>
            <input
              :value="syncWsLog"
              type="range"
              min="2"
              max="14"
              step="0.05"
              @input="onSyncWsSlider(Number(($event.target as HTMLInputElement).value))"
            />
            <div class="ssc-ticks">
              <button
                v-for="ak in [
                  { kb: 16, t: '16K' },
                  { kb: halfLlc, t: `${halfLlc}K` },
                  { kb: llcKb, t: `${llcKb}K(LLC)` },
                  { kb: twoLlc, t: `${twoLlc}K(2×)` },
                ]"
                :key="ak.kb"
                type="button"
                :class="{ on: syncWsVal === ak.kb }"
                @click="emit('apply-param-scale', { param: 'ws', value: ak.kb })"
              >
                {{ ak.t }}
              </button>
            </div>
          </div>

          <div class="ss-col wide">
            <div class="ssc-top">
              <span>步长 (B) <code class="mono">{{ formatStrideMicroTag(syncStrideVal) }}</code></span>
              <input
                :value="syncStrideVal"
                type="number"
                min="1"
                max="65536"
                step="1"
                list="lo-stride-suggestions"
                class="mono"
                @change="emit('apply-param-scale', { param: 'stride', value: Math.max(1, Number(($event.target as HTMLInputElement).value) || 64) })"
              />
            </div>
            <input
              :value="syncStrideLog"
              type="range"
              min="0"
              max="14"
              step="0.05"
              @input="onSyncStrideSlider(Number(($event.target as HTMLInputElement).value))"
            />
            <div class="ssc-ticks">
              <button
                v-for="sb in [1, 4, 8, 16, 32, 64, 256, 4096, 8192]"
                :key="sb"
                type="button"
                :class="{ on: syncStrideVal === sb }"
                @click="emit('apply-param-scale', { param: 'stride', value: sb })"
              >
                {{ sb >= 1024 ? `${sb / 1024}K` : `${sb}B` }}
              </button>
            </div>
          </div>

          <div class="ss-col">
            <div class="ssc-top">
              <span>占空比 (%)</span>
              <input
                :value="syncDutyVal"
                type="number"
                min="1"
                max="100"
                step="1"
                class="mono"
                @change="emit('apply-param-scale', { param: 'duty', value: Math.max(1, Math.min(100, Number(($event.target as HTMLInputElement).value) || 100)) })"
              />
            </div>
            <input
              :value="syncDutyVal"
              type="range"
              min="1"
              max="100"
              step="1"
              @input="emit('apply-param-scale', { param: 'duty', value: Number(($event.target as HTMLInputElement).value) })"
            />
            <div class="ssc-ticks">
              <button
                v-for="dt in [25, 50, 75, 100]"
                :key="dt"
                type="button"
                :class="{ on: syncDutyVal === dt }"
                @click="emit('apply-param-scale', { param: 'duty', value: dt })"
              >
                {{ dt }}%
              </button>
            </div>
          </div>
        </div>
      </div>

      <datalist id="lo-stride-suggestions">
        <option v-for="v in [1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024, 2048, 4096, 8192, 16384, 32768]" :key="v" :value="v" />
      </datalist>
      <datalist id="lo-ws-suggestions">
        <option v-for="v in [8, 16, 32, 64, 128, 256, 512, 1024, 2048, 4096, 8192, 16384]" :key="v" :value="v" />
      </datalist>

      <!-- 逐核参数台：无 16px 圆角、无渐变、无 4px 卡通底边 -->
      <div class="cores-bench-grid">
        <div
          v-for="cid in physicalCoreList"
          :key="cid"
          class="core-pane"
          :class="{
            victim: cid === victimCid,
            idle: cid !== victimCid && !getCoreInterferer(cid)?.enabled,
          }"
        >
          <div class="cp-top">
            <strong class="mono">CPU {{ cid }}</strong>
            <div class="cp-role-seg">
              <button
                type="button"
                :class="{ active: cid === victimCid }"
                @click="emit('set-victim-core', cid)"
              >
                ★被测
              </button>
              <button
                type="button"
                :disabled="cid === victimCid"
                :class="{ active: cid !== victimCid && !!getCoreInterferer(cid)?.enabled }"
                @click="cid !== victimCid && !getCoreInterferer(cid)?.enabled && emit('toggle-core-enabled', cid)"
              >
                施压
              </button>
              <button
                type="button"
                :disabled="cid === victimCid"
                :class="{ active: cid !== victimCid && !getCoreInterferer(cid)?.enabled }"
                @click="cid !== victimCid && getCoreInterferer(cid)?.enabled && emit('toggle-core-enabled', cid)"
              >
                静默
              </button>
            </div>
            <button type="button" class="cp-link" @click="emit('inspect-core-code', cid)">
              代码/CFG →
            </button>
          </div>

          <div v-if="cid === victimCid" class="cp-body">
            <div class="cp-prog-row">
              <strong>{{ victimTitle }}</strong>
              <button type="button" class="cp-link" @click="emit('update:hubNode', 'victim')">换程序 →</button>
            </div>
            <div class="cp-fields" :class="{ four: victimIsSynthetic }">
              <label>
                <span>工作集(K)</span>
                <input v-model.number="victim.working_set_kb" type="number" min="4" max="65536" step="1" list="lo-ws-suggestions" />
              </label>
              <label v-if="victimIsSynthetic">
                <span>步长(B)</span>
                <input v-model.number="victim.stride_bytes" type="number" min="1" max="65536" step="1" list="lo-stride-suggestions" />
              </label>
              <label v-if="victimIsSynthetic">
                <span>模式</span>
                <select v-model="victim.access_mode">
                  <option value="write">写入</option>
                  <option value="read_write">读改写</option>
                  <option value="read">只读</option>
                  <option value="random">随机</option>
                </select>
              </label>
              <label>
                <span>单轮迭代</span>
                <input v-model.number="victim.iterations" type="number" min="1" max="500" step="1" />
              </label>
            </div>
            <div v-if="victimParamTags.length > 0" class="cp-fields">
              <label v-for="tg in victimParamTags" :key="tg.name">
                <span>{{ tg.label || tg.name }}</span>
                <select
                  v-if="tg.kind === 'enum' && tg.options?.length"
                  :value="victim.tag_params?.[tg.name] ?? tg.defaultVal"
                  @change="setTagParamVal(victim, tg, ($event.target as HTMLSelectElement).value)"
                >
                  <option v-for="op in tg.options" :key="String(op)" :value="op">{{ op }}</option>
                </select>
                <input
                  v-else
                  :value="victim.tag_params?.[tg.name] ?? tg.defaultVal"
                  type="number"
                  :min="tg.min"
                  :max="tg.max"
                  :step="tg.step || 1"
                  @change="setTagParamVal(victim, tg, ($event.target as HTMLInputElement).value)"
                />
              </label>
            </div>
          </div>

          <div v-else-if="getCoreInterferer(cid)?.enabled" class="cp-body">
            <div class="cp-src-bar">
              <button
                type="button"
                :class="{ active: !isCoreRealMode(getCoreInterferer(cid)) }"
                @click="emit('set-core-source-mode', { coreId: cid, sourceMode: 'synthetic' })"
              >
                合成施压原语
              </button>
              <button
                type="button"
                :class="{ active: isCoreRealMode(getCoreInterferer(cid)) }"
                @click="emit('set-core-source-mode', { coreId: cid, sourceMode: 'real' })"
              >
                真实程序共跑
              </button>
            </div>

            <template v-if="!isCoreRealMode(getCoreInterferer(cid))">
              <select
                v-model="getCoreInterferer(cid)!.primitive"
                class="cp-sel"
                @change="applyCoreRecommendedParams(getCoreInterferer(cid)!)"
              >
                <option v-for="pm in primitives" :key="pm.key" :value="pm.key">
                  {{ pm.label }}
                </option>
              </select>
              <div class="cp-fields four">
                <label>
                  <span>工作集(K)</span>
                  <input v-model.number="getCoreInterferer(cid)!.working_set_kb" type="number" min="4" max="65536" step="1" list="lo-ws-suggestions" />
                </label>
                <label>
                  <span>步长(B)</span>
                  <input v-model.number="getCoreInterferer(cid)!.stride_bytes" type="number" min="1" max="65536" step="1" list="lo-stride-suggestions" />
                </label>
                <label>
                  <span>模式</span>
                  <select v-model="getCoreInterferer(cid)!.access_mode">
                    <option value="write">写入</option>
                    <option value="read_write">读改写</option>
                    <option value="read">只读</option>
                    <option value="random">随机</option>
                  </select>
                </label>
                <label>
                  <span>占空比(%)</span>
                  <input v-model.number="getCoreInterferer(cid)!.duty_pct" type="number" min="1" max="100" step="1" />
                </label>
              </div>
            </template>

            <template v-else>
              <select
                class="cp-sel"
                :value="getCoreInterferer(cid)!.real_prog_key || cLibraryPrograms[0]?.key || ''"
                @change="onInterfererRealProgChange(getCoreInterferer(cid)!, ($event.target as HTMLSelectElement).value)"
              >
                <option v-for="lp in cLibraryPrograms" :key="lp.key" :value="lp.key">
                  {{ lp.name.split(' ')[0] }} ({{ lp.working_set_kb }}KiB)
                </option>
              </select>
              <div class="cp-fields">
                <label>
                  <span>工作集(K)</span>
                  <input v-model.number="getCoreInterferer(cid)!.working_set_kb" type="number" min="4" max="65536" step="1" list="lo-ws-suggestions" />
                </label>
                <label
                  v-for="tg in getCoreRealParamTags(getCoreInterferer(cid))"
                  :key="tg.name"
                >
                  <span>{{ tg.label || tg.name }}</span>
                  <select
                    v-if="tg.kind === 'enum' && tg.options?.length"
                    :value="getCoreInterferer(cid)!.tag_params?.[tg.name] ?? tg.defaultVal"
                    @change="setTagParamVal(getCoreInterferer(cid)!, tg, ($event.target as HTMLSelectElement).value)"
                  >
                    <option v-for="op in tg.options" :key="String(op)" :value="op">{{ op }}</option>
                  </select>
                  <input
                    v-else
                    :value="getCoreInterferer(cid)!.tag_params?.[tg.name] ?? tg.defaultVal"
                    type="number"
                    :min="tg.min"
                    :max="tg.max"
                    :step="tg.step || 1"
                    @change="setTagParamVal(getCoreInterferer(cid)!, tg, ($event.target as HTMLInputElement).value)"
                  />
                </label>
              </div>
            </template>
          </div>

          <div v-else class="cp-idle">休眠静默</div>
        </div>
      </div>
    </section>

    <!-- 子视图底部扁平停靠条（无渐变、无大阴影、无伪数据按钮） -->
    <footer v-if="hubNode !== 'rig'" class="flat-bottom-dock">
      <div class="fbd-inner">
        <div class="fbd-summary mono">
          <button type="button" @click="emit('update:hubNode', 'victim')">
            ★C{{ victimCid }} {{ victimTitle }}
          </button>
          <span>×</span>
          <button type="button" @click="emit('update:hubNode', activeSelectedSchemeKey ? 'schemes' : 'cores')">
            {{ activeSchemeDisplayTitle }}
          </button>
        </div>

        <div class="fbd-jumps">
          <button type="button" @click="emit('update:hubNode', 'rig')">← 实验台</button>
          <button type="button" :class="{ active: hubNode === 'victim' }" @click="emit('update:hubNode', 'victim')">被测程序</button>
          <button type="button" :class="{ active: hubNode === 'cores' }" @click="emit('update:hubNode', 'cores')">干扰配置</button>
          <button type="button" :class="{ active: hubNode === 'schemes' }" @click="emit('update:hubNode', 'schemes')">方案库</button>
          <div class="fbd-more">
            <button type="button" @click="jumpMenuOpen = !jumpMenuOpen">更多 {{ jumpMenuOpen ? '▾' : '▴' }}</button>
            <div v-if="jumpMenuOpen" class="fbd-pop" @mouseleave="jumpMenuOpen = false">
              <button type="button" @click="jumpMenuOpen = false; emit('jump-view', 'code_cfg')">代码与控制流 →</button>
              <button type="button" @click="jumpMenuOpen = false; emit('jump-view', 'topology')">硬件存储拓扑 →</button>
              <button type="button" @click="jumpMenuOpen = false; emit('jump-view', 'charts')">参数影响分析 →</button>
              <button type="button" @click="jumpMenuOpen = false; emit('enqueue-batch'); emit('jump-tab', 'batch')">送入批量测试 →</button>
              <button type="button" @click="jumpMenuOpen = false; emit('jump-tab', 'autotune')">最坏干扰搜索 →</button>
            </div>
          </div>
        </div>

        <div class="fbd-launch">
          <label class="fbd-rds">
            <input
              :value="rounds"
              type="number"
              min="3"
              max="20"
              class="mono"
              @input="emit('update:rounds', Number(($event.target as HTMLInputElement).value) || 6)"
            />
            <span>轮</span>
          </label>
          <label class="fbd-pmu">
            <input
              :checked="collectPmu"
              type="checkbox"
              @change="emit('update:collectPmu', ($event.target as HTMLInputElement).checked)"
            />
            <span>PMU</span>
          </label>
          <button
            v-if="activeSchemeObj?.stepCount"
            type="button"
            class="rcr-run-btn sm"
            :disabled="launching || !board"
            @click="emit('launch-sequence-scheme', activeSchemeObj.key)"
          >
            ▶ 按序执行 ({{ activeSchemeObj.stepCount }}步)
          </button>
          <button
            v-else
            type="button"
            class="rcr-run-btn sm"
            :disabled="launching || !board"
            @click="emit('launch-run')"
          >
            {{ launching ? '测试中...' : '▶ 开始实板测试' }}
          </button>
        </div>
      </div>
    </footer>
  </div>
</template>

<style scoped>
.bench-stage {
  min-height: calc(100vh - 88px);
  background: var(--rvs-bg-panel);
  padding: 28px 30px 76px;
}
.bench-stage.is-rig-home {
  padding-bottom: 36px;
}

/* ===== 首屏：零框套框非对称主从工作台 (1.68fr : 1fr) ===== */
.rig-workspace {
  max-width: 1220px;
  margin: 0 auto;
  display: grid;
  grid-template-columns: 1.68fr 1fr;
  gap: 38px;
  align-items: start;
}
@media (max-width: 1020px) {
  .rig-workspace {
    grid-template-columns: 1fr;
    gap: 28px;
  }
}

.soc-die-bench {
  display: flex;
  flex-direction: column;
}

.sdb-bar {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}
.sdb-heading {
  display: flex;
  align-items: baseline;
  gap: 10px;
}
.sdb-heading strong {
  font-size: 16px;
  font-weight: 800;
  color: var(--rvs-text-main);
  letter-spacing: -0.2px;
}
.sdb-sub {
  font-size: 12px;
  color: var(--rvs-text-muted);
}
.sdb-mode-seg {
  display: inline-flex;
  gap: 2px;
  padding: 2px;
  border-radius: 3px;
  background: var(--rvs-bg-sub);
}
.sdb-mode-seg button {
  border: none;
  background: transparent;
  color: var(--rvs-text-muted);
  font-size: 12px;
  font-weight: 700;
  padding: 4px 11px;
  border-radius: 2px;
  cursor: pointer;
}
.sdb-mode-seg button:hover {
  color: var(--rvs-text-main);
}
.sdb-mode-seg button.active {
  background: var(--rvs-bg-panel);
  color: var(--rvs-accent);
}

/* 四核物理排布：唯一的一层浅色面块，内部零小框 */
.die-cores-strip {
  display: grid;
  grid-template-columns: 1.34fr repeat(3, 1fr);
  gap: 12px;
}
@media (max-width: 820px) {
  .die-cores-strip {
    grid-template-columns: repeat(2, 1fr);
  }
}
.die-core-slot {
  padding: 13px 14px 12px;
  background: var(--rvs-bg-sub);
  border: none;
  border-top: 2.5px solid #3c6388;
  border-radius: 0 0 3px 3px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}
.die-core-slot.is-victim {
  background: var(--rvs-accent-soft);
  border-top-color: var(--rvs-accent);
}
.die-core-slot.is-idle {
  background: #fafbfc;
  border-top-color: #dce3ea;
  opacity: 0.72;
}
.dcs-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
}
.dcs-id {
  font-family: Consolas, monospace;
  font-size: 11.8px;
  font-weight: 800;
  color: var(--rvs-text-muted);
}
.dcs-id.victim {
  color: var(--rvs-accent);
}
.dcs-inline-sw {
  display: inline-flex;
  align-items: center;
  gap: 3px;
}
.dcs-inline-sw i {
  font-style: normal;
  font-size: 10.5px;
  color: var(--rvs-border-strong);
}
.dcs-inline-sw button {
  border: none;
  background: transparent;
  font-size: 11px;
  font-weight: 600;
  padding: 0 2px;
  color: var(--rvs-text-muted);
  cursor: pointer;
}
.dcs-inline-sw button.on {
  color: var(--rvs-accent);
  font-weight: 800;
  text-decoration: underline;
  text-underline-offset: 3px;
}
.dcs-pwr-btn {
  border: none;
  background: transparent;
  color: var(--rvs-text-muted);
  font-size: 11.2px;
  font-weight: 700;
  padding: 0;
  cursor: pointer;
}
.dcs-pwr-btn.on {
  color: #264d73;
}
.dcs-pwr-btn:hover {
  color: var(--rvs-accent);
}
.dcs-main-pick {
  border: none;
  background: transparent;
  text-align: left;
  padding: 2px 0;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.dcs-main-pick strong {
  font-size: 14px;
  color: var(--rvs-text-main);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.die-core-slot.is-victim .dcs-main-pick strong {
  font-size: 15px;
}
.dcs-main-pick span {
  font-size: 11.2px;
  color: var(--rvs-text-muted);
}
.dcs-foot {
  margin-top: auto;
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding-top: 4px;
}
.dcs-foot button {
  border: none;
  background: transparent;
  font-size: 11.2px;
  font-weight: 700;
  color: var(--rvs-accent);
  cursor: pointer;
  padding: 0;
}
.dcs-foot button.muted {
  color: var(--rvs-text-muted);
  font-weight: 500;
  opacity: 0.82;
}
.dcs-foot button:hover {
  opacity: 1;
  text-decoration: underline;
}

/* 纯线条片上互连汇流总线（连接 4 核与下方共享 LLC 标尺） */
.soc-bus-connector {
  width: 100%;
  height: 30px;
  display: block;
  margin-bottom: 6px;
}
.sbc-tap {
  stroke: #d6dee6;
  stroke-width: 1.4;
  stroke-dasharray: 2.5 2.5;
}
.sbc-tap.active {
  stroke: #56799c;
  stroke-dasharray: none;
}
.sbc-tap.victim {
  stroke: var(--rvs-accent);
  stroke-width: 1.8;
}
.sbc-rail,
.sbc-drop {
  stroke: #7a90a6;
  stroke-width: 1.5;
}
.sbc-arrow {
  fill: #7a90a6;
}

/* 工作集相对 LLC 可视化比例尺（无外框，1×LLC 刻度置于条下方绝不遮挡标题） */
.llc-ruler-block {
  padding: 2px 0 12px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.lrb-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 12px;
}
.lrb-title {
  font-weight: 700;
  color: var(--rvs-text-main);
}
.lrb-nums {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: var(--rvs-text-muted);
}
.spill-flag {
  color: #9e3b33;
  font-weight: 800;
}
.lrb-track {
  position: relative;
  height: 16px;
  background: #edf1f5;
  border-radius: 2px;
  display: flex;
  overflow: visible;
}
.lrb-seg {
  height: 100%;
  border-right: 1.5px solid #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #ffffff;
  font-family: Consolas, monospace;
  font-size: 10px;
  font-weight: 700;
  overflow: hidden;
  white-space: nowrap;
}
.lrb-llc-tick {
  position: absolute;
  top: -2px;
  bottom: -4px;
  width: 0;
  border-left: 2px solid #0f172a;
  pointer-events: none;
}
.lrb-llc-tick span {
  position: absolute;
  bottom: -15px;
  left: -17px;
  font-family: Consolas, monospace;
  font-size: 9.5px;
  font-weight: 800;
  color: #0f172a;
  white-space: nowrap;
}

.sdbs-links {
  margin-top: 30px;
  padding-top: 14px;
  border-top: 1px solid var(--rvs-border);
  display: flex;
  gap: 20px;
  flex-wrap: wrap;
}
.sdbs-links button {
  border: none;
  background: transparent;
  color: var(--rvs-text-muted);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  padding: 0;
}
.sdbs-links button:hover {
  color: var(--rvs-accent);
}

/* 右侧运行与可选模板轨：仅单根竖细线分隔，零外框卡片 */
.rig-control-rail {
  padding-left: 34px;
  border-left: 1px solid var(--rvs-border);
  display: flex;
  flex-direction: column;
  gap: 32px;
}
@media (max-width: 1020px) {
  .rig-control-rail {
    padding-left: 0;
    border-left: none;
    padding-top: 22px;
    border-top: 1px solid var(--rvs-border);
  }
}

.rcr-launch-zone {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.rcr-title-row {
  display: flex;
  align-items: center;
  gap: 6px;
  border-bottom: 1px solid var(--rvs-border);
  padding-bottom: 5px;
}
.rcr-title-row:focus-within {
  border-bottom-color: var(--rvs-accent);
}
.rcr-name-inp {
  flex: 1;
  border: none;
  background: transparent;
  font-size: 14px;
  font-weight: 700;
  color: var(--rvs-text-main);
  outline: none;
  padding: 2px 0;
}
.rcr-resync {
  border: none;
  background: transparent;
  color: var(--rvs-accent);
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
  padding: 0 4px;
}

.rcr-situation {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 12.4px;
  line-height: 1.5;
  color: var(--rvs-text-main);
}
.rcr-sit-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--rvs-accent);
  margin-top: 6px;
  flex-shrink: 0;
}
.rcr-situation.warn {
  color: #8a4408;
}
.rcr-situation.warn .rcr-sit-dot {
  background: var(--rvs-warn);
}
.rcr-situation.spill {
  color: #8b261d;
}
.rcr-situation.spill .rcr-sit-dot {
  background: #b83b31;
}
.rcr-situation.solo .rcr-sit-dot {
  background: #64748b;
}

.rcr-params-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.rcr-field {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12.2px;
  font-weight: 600;
  color: var(--rvs-text-muted);
}
.rcr-field input {
  width: 44px;
  padding: 3px 4px;
  border: none;
  border-bottom: 1.5px solid var(--rvs-border-strong);
  background: transparent;
  text-align: center;
  font-size: 13px;
  font-weight: 800;
  color: var(--rvs-text-main);
  outline: none;
}
.rcr-field input:focus {
  border-bottom-color: var(--rvs-accent);
}
.rcr-chk {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12.2px;
  font-weight: 600;
  color: var(--rvs-text-muted);
  cursor: pointer;
}

.rcr-run-btn {
  width: 100%;
  background: var(--rvs-accent);
  border: none;
  color: #ffffff;
  font-size: 13.8px;
  font-weight: 800;
  padding: 11px 16px;
  border-radius: 3px;
  cursor: pointer;
}
.rcr-run-btn.sm {
  width: auto;
  padding: 6px 14px;
  font-size: 12.5px;
}
.rcr-run-btn:hover:not(:disabled) {
  background: var(--rvs-accent-hover);
}
.rcr-run-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.rcr-sub-acts {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.rcr-sub-acts button {
  border: none;
  background: transparent;
  color: var(--rvs-text-muted);
  font-size: 11.8px;
  font-weight: 600;
  cursor: pointer;
  padding: 0;
}
.rcr-sub-acts button:hover {
  color: var(--rvs-accent);
}

.rcr-schemes-list {
  display: flex;
  flex-direction: column;
  gap: 0;
}
.rsl-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0 0 8px;
  border-bottom: 1.5px solid #475569;
  font-size: 11.8px;
  font-weight: 800;
  color: var(--rvs-text-main);
}
.rsl-link {
  border: none;
  background: transparent;
  color: var(--rvs-accent);
  font-size: 11.8px;
  font-weight: 700;
  cursor: pointer;
  padding: 0;
}
.rsl-link.danger {
  color: var(--rvs-danger);
}
.rsl-row {
  border: none;
  border-bottom: 1px solid #cbd5e1;
  background: #ffffff;
  padding: 9px 10px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  text-align: left;
  cursor: pointer;
  font-size: 12.8px;
  color: var(--rvs-text-main);
}
.rsl-row:nth-child(odd) {
  /* 第1个子元素是 rsl-head，故第2、4个模板行为 odd -> 交替底色 */
  background: #f3f6f9;
}
.rsl-row:hover {
  background: #dfeee8 !important;
  box-shadow: inset 3px 0 0 var(--rvs-accent);
}
.rsl-row.active {
  background: var(--rvs-accent-soft);
  box-shadow: inset 3px 0 0 var(--rvs-accent);
  font-weight: 700;
  color: var(--rvs-accent);
}
.rsl-step {
  font-size: 11px;
  color: var(--rvs-text-muted);
}

/* ===== 子选配视图通用容器：开放留白、无外框套内框 ===== */
.sub-container {
  max-width: 1140px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.sub-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 14px;
  flex-wrap: wrap;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--rvs-border);
}
.sub-head h1 {
  font-size: 17.5px;
  font-weight: 800;
  color: var(--rvs-text-main);
}
.sub-tabs {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}
.sub-tabs button {
  background: transparent;
  border: none;
  color: var(--rvs-text-muted);
  font-size: 12.2px;
  font-weight: 700;
  padding: 5px 10px;
  border-radius: 3px;
  cursor: pointer;
}
.sub-tabs button:hover {
  background: var(--rvs-bg-sub);
  color: var(--rvs-text-main);
}
.sub-tabs button.active {
  background: var(--rvs-accent-soft);
  color: var(--rvs-accent);
}
.sub-tabs button.back-btn {
  color: var(--rvs-accent);
  margin-left: 6px;
}

/* 方案库网格：单层浅底面板，无双重边框 */
.scheme-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
}
.scheme-grid.two-col {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
@media (max-width: 860px) {
  .scheme-grid,
  .scheme-grid.two-col {
    grid-template-columns: 1fr;
  }
}
.scheme-tile {
  background: var(--rvs-bg-sub);
  border: none;
  border-top: 2px solid transparent;
  border-radius: 3px;
  padding: 14px 16px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.scheme-tile:hover {
  background: #edf2f0;
}
.scheme-tile.selected {
  border-top-color: var(--rvs-accent);
  background: var(--rvs-accent-soft);
}
.st-diagram {
  width: 100%;
  overflow: hidden;
  display: flex;
  justify-content: center;
}
.st-row {
  display: flex;
  align-items: center;
  gap: 7px;
}
.st-row strong {
  flex: 1;
  font-size: 13.8px;
  color: var(--rvs-text-main);
}
.st-tag {
  font-size: 11px;
  color: var(--rvs-text-muted);
}
.st-tag.custom {
  color: var(--rvs-accent);
}
.st-exp {
  border: none;
  background: transparent;
  color: var(--rvs-text-muted);
  width: 22px;
  height: 22px;
  cursor: pointer;
  font-size: 12px;
}
.st-desc {
  margin-top: 6px;
  font-size: 12px;
  line-height: 1.55;
  color: var(--rvs-text-muted);
}

.empty-strip {
  padding: 18px 0;
  border-bottom: 1px solid var(--rvs-border);
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  font-size: 13px;
  color: var(--rvs-text-muted);
}
.flat-btn {
  background: transparent;
  border: none;
  color: var(--rvs-accent);
  font-size: 12.4px;
  font-weight: 700;
  padding: 5px 8px;
  cursor: pointer;
  white-space: nowrap;
}
.flat-btn:hover {
  text-decoration: underline;
}

/* 被测程序：纯横线学术列表，零外框卡片、零行尾按钮框 */
.search-bar {
  display: flex;
  align-items: center;
  gap: 12px;
}
.search-bar input {
  flex: 1;
  padding: 8px 12px;
  border: none;
  border-radius: 3px;
  background: var(--rvs-bg-sub);
  font-size: 12.8px;
  color: var(--rvs-text-main);
  outline: none;
}
.search-bar input:focus {
  box-shadow: inset 0 -2px 0 var(--rvs-accent);
}
.prog-table-wrap {
  display: flex;
  flex-direction: column;
  gap: 24px;
}
.pt-section {
  display: flex;
  flex-direction: column;
  border-bottom: 1.5px solid #334155;
}
.pt-sec-hd {
  padding: 0 0 8px;
  border-bottom: 1.5px solid #334155;
  font-size: 12.5px;
  font-weight: 800;
  color: var(--rvs-text-main);
}
.pt-col-head {
  display: grid;
  grid-template-columns: 14px 1.35fr 1.1fr 0.9fr auto;
  align-items: center;
  gap: 14px;
  padding: 7px 10px;
  background: #e8eef3;
  border-bottom: 1.5px solid #94a3b8;
  font-size: 11.2px;
  font-weight: 700;
  color: #334155;
}
.pt-col-head .act {
  text-align: right;
  min-width: 96px;
}
@media (max-width: 860px) {
  .pt-col-head { display: none; }
}
.pt-row-wrap {
  border-bottom: 1px solid #cbd5e1;
  background: #ffffff;
}
.pt-row-wrap:nth-child(even) {
  background: #f2f5f9;
}
.pt-row-wrap:last-child {
  border-bottom: none;
}
.pt-row-wrap.selected {
  background: #eaf6f1;
  box-shadow: inset 3px 0 0 var(--rvs-accent);
}
.pt-row {
  display: grid;
  grid-template-columns: 14px 1.35fr 1.1fr 0.9fr auto;
  align-items: center;
  gap: 14px;
  padding: 10px 10px;
  cursor: pointer;
}
.pt-row:hover {
  background: #dfeee8 !important;
  box-shadow: inset 3px 0 0 var(--rvs-accent);
}
.pt-row-wrap.selected .pt-row:hover {
  background: #d8ece4 !important;
}
@media (max-width: 860px) {
  .pt-row {
    grid-template-columns: 14px 1fr auto;
  }
  .pt-ws-meter,
  .pt-res {
    display: none;
  }
}
.pt-sel-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #d0d8e0;
}
.pt-sel-dot.on {
  background: var(--rvs-accent);
}
.pt-title-cell {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}
.pt-name {
  font-size: 13.5px;
  color: var(--rvs-text-main);
}
.sp-badge {
  font-size: 10.6px;
  font-weight: 700;
}
.sp-badge.star {
  color: #b45309;
}
.sp-badge.ok {
  color: #14634f;
}
.sp-badge.warn {
  color: #9e3b33;
}
.pt-ws-meter {
  display: flex;
  align-items: center;
  gap: 9px;
}
.pwm-track {
  position: relative;
  width: 88px;
  height: 6px;
  background: #e7ecf2;
  border-radius: 1px;
  overflow: hidden;
}
.pwm-fill {
  height: 100%;
  background: var(--rvs-accent);
}
.pwm-fill.spill {
  background: #9e3b33;
}
.pwm-llc-line {
  position: absolute;
  top: 0;
  bottom: 0;
  width: 1px;
  background: #0f172a;
}
.pt-ws-meter code {
  font-size: 11.2px;
  color: var(--rvs-text-muted);
}
.pt-res {
  font-size: 11.6px;
  color: var(--rvs-text-muted);
}
.pt-acts {
  display: inline-flex;
  gap: 12px;
}
.pt-acts button {
  background: transparent;
  border: none;
  color: var(--rvs-text-muted);
  font-size: 11.8px;
  font-weight: 600;
  padding: 2px 0;
  cursor: pointer;
}
.pt-acts button:hover {
  color: var(--rvs-accent);
  text-decoration: underline;
}

/* 干扰配置：开放式顶带（无外框、无满屏刻度小方框） + 单层浅底核面板 */
.sync-strip {
  padding: 0 0 20px;
  border-bottom: 1px solid var(--rvs-border);
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.ss-prims {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}
.ss-lbl {
  font-size: 12px;
  font-weight: 700;
  color: var(--rvs-text-muted);
  margin-right: 8px;
}
.ss-prims button {
  background: transparent;
  border: none;
  border-radius: 3px;
  padding: 4px 10px;
  font-size: 12.2px;
  font-weight: 600;
  color: var(--rvs-text-muted);
  cursor: pointer;
}
.ss-prims button:hover {
  background: var(--rvs-bg-sub);
  color: var(--rvs-text-main);
}
.ss-prims button.active {
  background: var(--rvs-accent-soft);
  color: var(--rvs-accent);
  font-weight: 800;
}
.ss-sliders {
  display: grid;
  grid-template-columns: 1fr 1.45fr 0.85fr;
  gap: 28px;
}
@media (max-width: 920px) {
  .ss-sliders {
    grid-template-columns: 1fr;
    gap: 16px;
  }
}
.ss-col {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.ssc-top {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  font-size: 12px;
  font-weight: 700;
  color: var(--rvs-text-main);
}
.ssc-top code {
  font-size: 11px;
  color: var(--rvs-accent);
  margin-left: 4px;
}
.ssc-top input {
  width: 68px;
  padding: 2px 4px;
  border: none;
  border-bottom: 1px solid var(--rvs-border-strong);
  background: transparent;
  text-align: right;
  font-weight: 800;
  color: var(--rvs-text-main);
  outline: none;
}
.ssc-top input:focus {
  border-bottom-color: var(--rvs-accent);
}
.ss-col input[type='range'] {
  width: 100%;
  accent-color: var(--rvs-accent);
  height: 4px;
}
.ssc-ticks {
  display: flex;
  justify-content: space-between;
  gap: 2px;
  flex-wrap: wrap;
}
.ssc-ticks button {
  background: transparent;
  border: none;
  padding: 1px 3px;
  font-family: Consolas, monospace;
  font-size: 10.6px;
  font-weight: 600;
  color: var(--rvs-text-muted);
  cursor: pointer;
}
.ssc-ticks button:hover,
.ssc-ticks button.on {
  color: var(--rvs-accent);
  font-weight: 800;
  text-decoration: underline;
}

.cores-bench-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
@media (max-width: 780px) {
  .cores-bench-grid {
    grid-template-columns: 1fr;
  }
}
.core-pane {
  background: var(--rvs-bg-sub);
  border: none;
  border-top: 2.5px solid #3c6388;
  border-radius: 0 0 3px 3px;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 11px;
}
.core-pane.victim {
  background: var(--rvs-accent-soft);
  border-top-color: var(--rvs-accent);
}
.core-pane.idle {
  background: #fafbfc;
  border-top-color: #dce3ea;
  opacity: 0.72;
}
.cp-top {
  display: flex;
  align-items: center;
  gap: 10px;
}
.cp-role-seg {
  display: inline-flex;
  gap: 2px;
  background: rgba(255, 255, 255, 0.65);
  padding: 2px;
  border-radius: 2px;
}
.cp-role-seg button {
  border: none;
  background: transparent;
  padding: 2px 8px;
  font-size: 11.4px;
  font-weight: 700;
  color: var(--rvs-text-muted);
  border-radius: 2px;
  cursor: pointer;
}
.cp-role-seg button.active {
  background: var(--rvs-accent);
  color: #ffffff;
}
.cp-link {
  margin-left: auto;
  border: none;
  background: none;
  color: var(--rvs-accent);
  font-size: 11.6px;
  font-weight: 700;
  cursor: pointer;
}
.cp-body {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.cp-prog-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13.5px;
}
.cp-src-bar {
  display: inline-flex;
  gap: 12px;
}
.cp-src-bar button {
  padding: 2px 0;
  border: none;
  border-bottom: 2px solid transparent;
  background: transparent;
  font-size: 12px;
  font-weight: 700;
  color: var(--rvs-text-muted);
  cursor: pointer;
}
.cp-src-bar button.active {
  border-bottom-color: var(--rvs-accent);
  color: var(--rvs-accent);
}
.cp-sel {
  width: 100%;
  padding: 6px 8px;
  border: 1px solid var(--rvs-border);
  background: var(--rvs-bg-panel);
  border-radius: 2px;
  font-size: 12.5px;
  font-weight: 700;
}
.cp-fields {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
.cp-fields.four {
  grid-template-columns: repeat(4, minmax(0, 1fr));
}
.cp-fields label {
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 11px;
  color: var(--rvs-text-muted);
  font-weight: 600;
}
.cp-fields input,
.cp-fields select {
  padding: 5px 6px;
  border: 1px solid var(--rvs-border);
  background: var(--rvs-bg-panel);
  border-radius: 2px;
  font-size: 12px;
  font-weight: 700;
  width: 100%;
}
.cp-idle {
  padding: 16px 6px;
  text-align: center;
  font-size: 12px;
  color: var(--rvs-text-muted);
}

/* 底部停靠条：仅单根顶分割线与唯一实心主按钮，其余皆无边框文字动作 */
.flat-bottom-dock {
  position: fixed;
  left: 208px;
  right: 0;
  bottom: 0;
  z-index: 95;
  background: var(--rvs-bg-panel);
  border-top: 1px solid var(--rvs-border);
  padding: 8px 24px;
}
@media (max-width: 1024px) {
  .flat-bottom-dock {
    left: 0;
  }
}
.fbd-inner {
  max-width: 1160px;
  margin: 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.fbd-summary {
  display: flex;
  align-items: center;
  gap: 6px;
}
.fbd-summary button {
  background: transparent;
  border: none;
  padding: 3px 4px;
  font-size: 12.2px;
  font-weight: 700;
  color: var(--rvs-text-main);
  cursor: pointer;
}
.fbd-summary button:hover {
  color: var(--rvs-accent);
  text-decoration: underline;
}
.fbd-jumps {
  display: flex;
  align-items: center;
  gap: 4px;
}
.fbd-jumps > button,
.fbd-more > button {
  background: transparent;
  border: none;
  border-radius: 3px;
  padding: 4px 9px;
  font-size: 12px;
  font-weight: 600;
  color: var(--rvs-text-muted);
  cursor: pointer;
}
.fbd-jumps > button:hover,
.fbd-more > button:hover {
  color: var(--rvs-text-main);
  background: var(--rvs-bg-sub);
}
.fbd-jumps > button.active {
  background: var(--rvs-accent-soft);
  color: var(--rvs-accent);
  font-weight: 800;
}
.fbd-more {
  position: relative;
}
.fbd-pop {
  position: absolute;
  right: 0;
  bottom: calc(100% + 6px);
  width: 196px;
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border-strong);
  border-radius: 3px;
  padding: 4px;
  display: flex;
  flex-direction: column;
}
.fbd-pop button {
  border: none;
  background: transparent;
  text-align: left;
  padding: 6px 8px;
  font-size: 12px;
  font-weight: 600;
  color: var(--rvs-text-main);
  cursor: pointer;
}
.fbd-pop button:hover {
  background: var(--rvs-accent-soft);
  color: var(--rvs-accent);
}
.fbd-launch {
  display: flex;
  align-items: center;
  gap: 12px;
}
.fbd-rds,
.fbd-pmu {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  font-weight: 600;
  color: var(--rvs-text-muted);
}
.fbd-rds input {
  width: 38px;
  padding: 2px 3px;
  border: none;
  border-bottom: 1px solid var(--rvs-border-strong);
  background: transparent;
  text-align: center;
  font-weight: 800;
  color: var(--rvs-text-main);
}
.mono {
  font-family: Consolas, ui-monospace, monospace;
}
.muted {
  color: var(--rvs-text-muted);
}
</style>
