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
  (e: 'load-demo'): void
  (e: 'launch-run'): void
}>()

const schemeGalleryTab = ref<'recommended' | 'all' | 'custom'>('recommended')
const victimGalleryTab = ref<'all' | 'synthetic' | 'real'>('all')
const victimSearch = ref('')
// 默认不强制锁定任何预设方案：进入实验台即为自由配置模式，方案完全作为可选快捷模板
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
const rigToolsExpanded = ref(false)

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
  cache: '共享缓存写入',
  memory: '主存连续带宽',
  row_buffer: 'DRAM 跨行冲突',
  tlb: 'TLB 跨页表访问',
  ss_ptr_chase: '随机链表指针',
  bus_coherency: '原子锁总线争用',
  tim_duty_mixer: '占空比混合访存',
  asm_micro: '缓存行强制刷回',
  custom_c: '自定义干扰程序',
}

const PRIM_TINY_CN: Record<string, string> = {
  cache: '缓存写入',
  memory: '主存带宽',
  row_buffer: 'DRAM跨行',
  tlb: 'TLB跨页',
  ss_ptr_chase: '随机指针',
  bus_coherency: '原子锁',
  tim_duty_mixer: '占空比流',
  asm_micro: '缓存刷回',
  custom_c: '自定义C',
}

interface FeaturedVisualScheme {
  key: string
  title: string
  badge: string
  stepCount?: number
  recommended?: boolean
  hoverSummary: string
  detailDesc: string
  remark: string
}

const FEATURED_SCHEMES = computed<FeaturedVisualScheme[]>(() => [
  {
    key: 'paired_3phase',
    title: '三阶段配对基准方案',
    badge: '单次标准流程 · 推荐首选',
    recommended: true,
    hoverSummary:
      '执行顺序：① 单核独立测基线 → ② 空载同步测屏障开销 → ③ 多核并发跑干扰 → ④ 扣除开销算净延时\n干扰核具体跑哪类干扰负载，可按需点下方「选干扰负载」自由切换',
    detailDesc:
      '严格按「单核独立运行 → 空载屏障同步开销校准 → 多核并发施压」三阶段顺序配对循环采样，自动扣除线程同步自身开销，得出纯净的多核共享资源争用延时。',
    remark: '备注：适合绝大多数日常单组干扰测量；默认运行 6 轮三阶段配对',
  },
  {
    key: 'channel_isolation',
    title: '逐通道单独排查方案',
    badge: '4步顺序序列 · 定位主因',
    stepCount: 4,
    recommended: true,
    hoverSummary:
      '执行顺序：① 仅开启共享缓存干扰 → ② 仅开启主存带宽干扰 → ③ 仅开启 DRAM 跨行 → ④ 仅开启 TLB 页表\n每次只激活一类共享硬件通道，按序跑完自动对比谁是最大减速主因',
    detailDesc:
      '将多类共享资源拆分为 4 个独立顺序步骤依次执行，每一步只单独注入一种硬件通道干扰（缓存 / 主存带宽 / DRAM 行缓冲 / TLB 页表），排除多通道同时开启的交叉混淆。',
    remark: '备注：点击右下角按钮将自动生成 4 步有序排查队列执行',
  },
  {
    key: 'core_scaling',
    title: '干扰核数递增方案',
    badge: '3步阶梯序列 · 1→2→3核',
    stepCount: 3,
    recommended: true,
    hoverSummary:
      '执行顺序：① 0核单核基线 → ② +1核并发干扰 → ③ +2核并发干扰 → ④ +3核全满载干扰\n保持干扰类型不变，按并发核数阶梯递增执行，观察耗时非线性拐点',
    detailDesc:
      '固定被测程序与单核干扰参数，按「1 核干扰 → 2 核干扰 → 3 核满载」顺序分步加压测试，直观描绘共享缓存或内存控制器随并发核心数增加的饱和拐点。',
    remark: '备注：可在「选干扰负载」中指定阶梯递增所使用的干扰类型',
  },
  {
    key: 'duty_sweep',
    title: '占空比梯度加压方案',
    badge: '4步带宽序列 · 25%→100%',
    stepCount: 4,
    hoverSummary:
      '执行顺序：① 25% 轻度占空比 → ② 50% 中度占空比 → ③ 75% 高压占空比 → ④ 100% 持续满载\n由轻到重逐步提高共享总线占用率，精准定位未堵死区间的敏感阈值',
    detailDesc:
      '通过周期性「访存突发 + 静默留白」控制后台干扰带宽比例，按 25% → 50% → 75% → 100% 四个梯度依次运行，避免一上来 100% 满载掩盖中间耦合细节。',
    remark: '备注：自动配置 4 组占空比梯度序列依次测试对比',
  },
  {
    key: 'hetero_parallel',
    title: '多通道异构并行方案',
    badge: '三核异构分流 + PMU归因',
    hoverSummary:
      '执行顺序：① 单核测基线 → ② 三颗后台核同步分流施压（核1缓存 + 核2主存 + 核3页表）→ ③ 独立采集 PMU 计数\n一次运行同时覆盖三类共享瓶颈，且避免单一队列过早堵死',
    detailDesc:
      '先完成单核基线计时，随后在 3 颗干扰核上同步并行注入不同通道负载（缓存 + 主存跨行 + 页表），并在计时结束后独立运行硬件性能计数器归因分析。',
    remark: '备注：自动勾选 PMU 硬件计数器采集，适合快速综合摸底',
  },
  {
    key: 'steady_loop',
    title: '多轮循环稳态统计方案',
    badge: '预热 + 12轮交替循环',
    hoverSummary:
      '执行顺序：① 预热轮清冷启动抖动 → ② 连续 12 轮「单核 ⇄ 多核」交替循环采样 → ③ 统计 P95 与最坏耗时收敛性\n专门用于抑制随机波动、获取高置信度的最坏执行时间边界',
    detailDesc:
      '先运行预热轮消除指令与数据冷缓存偏差，再执行 12 轮单核与并发交替配对循环，配合反硬件预取访存检验 P95 分位数与最坏耗时上界是否稳定收敛。',
    remark: '备注：默认自动将配对循环轮次设为 12 轮',
  },
  {
    key: 'real_corun_verify',
    title: '真实多业务共跑验收方案',
    badge: '真实程序混部 + 时限判定',
    recommended: true,
    hoverSummary:
      '执行顺序：① 被测业务单核计时 → ② 其余核心并发挂载真实业务程序共跑 → ③ 校验最坏耗时是否满足实时截止期\n面向真实车载/机器人多任务同板部署前的时限达标验收',
    detailDesc:
      '先测量目标业务程序单核独立耗时，再在其余 CPU 核心同时运行真实 C 业务程序（图遍历、日志提交、连续数据流），直接检验混部后的截止期余量（Deadline Slack）。',
    remark: '备注：可在「选干扰负载」中为各核自由指定任意真实业务程序',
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
  if (act.length === 0) return '无后台干扰（纯单核基线）'
  const names = act.map((c) =>
    c.source_mode === 'real' || c.primitive === 'real_prog'
      ? c.real_prog_label || '真实业务'
      : PRIM_SHORT_CN[c.primitive] || c.primitive,
  )
  const uniq = Array.from(new Set(names))
  return `${act.length}核并发 · ${uniq.slice(0, 2).join(' + ')}${uniq.length > 2 ? ' 等' : ''}`
})

const currentVictimVisualVariant = computed(() => {
  if (props.victim.source_mode === 'synthetic') return props.victim.kind || 'cache'
  if (props.victim.prog_key) return progVisualKind(props.victim.prog_key)
  if (props.victim.kind === 'pointer_chase_lat') return 'graph'
  if (props.victim.kind === 'page_table_walk') return 'page_hash'
  if (props.victim.kind === 'stream_triad') return 'stream'
  return 'sliding2d'
})

const activeSchemeDisplayTitle = computed(() => {
  if (activeSchemeObj.value) return activeSchemeObj.value.title
  if (activeSelectedSchemeKey.value?.startsWith('saved:')) return '已套用自定义方案'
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

// 为平台已保存方案动态提取 4 核到硬件块的示意连线
function savedSchemeVisualModel(sc: ContentionSchemeItem) {
  const rawIfs: CoreInterfererSpec[] =
    sc.scheme_type === 'suite'
      ? sc.payload?.configs?.[0]?.interferers || []
      : sc.payload?.interferers || []
  const cores = [1, 2, 3].map((cid) => {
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
      short: en ? PRIM_TINY_CN[prim] || (PRIM_SHORT_CN[prim] || prim).slice(0, 4) : '空闲',
      target,
    }
  })
  return cores
}

// 被测程序库过滤与排序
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

function progVisualKind(key: string): string {
  if (key.includes('disparity')) return 'sliding2d'
  if (key.includes('stencil') || key.includes('conv')) return 'stencil'
  if (key.includes('kalman') || key.includes('gemm')) return 'matrix'
  if (key.includes('fft')) return 'fft'
  if (key.includes('bfs') || key.includes('graph')) return 'graph'
  if (key.includes('btree')) return 'btree'
  if (key.includes('hash') || key.includes('probe')) return 'page_hash'
  if (key.includes('wal') || key.includes('commit')) return 'wal_copy'
  if (key.includes('lz') || key.includes('ring')) return 'ring'
  if (key.includes('packet') || key.includes('stream')) return 'stream'
  return 'custom'
}

interface SyntheticVictimItem {
  key: string
  name: string
  badge: string
  resources: string[]
  desc: string
}

const SYNTHETIC_VICTIM_PROBES: SyntheticVictimItem[] = [
  {
    key: 'cache',
    name: '共享缓存写入',
    badge: '64B 步长读写',
    resources: ['Shared LLC', '脏行回写'],
    desc: '按 64B 缓存行步长循环扫描可调工作集，可控测试共享末级缓存替换敏感度',
  },
  {
    key: 'row_buffer',
    name: 'DRAM 跨行冲突',
    badge: '≥8KiB 双区跨行',
    resources: ['DRAM 行缓冲', '主存控制器'],
    desc: '将缓冲区拆分为前后双半区交替读写，直测同存储体 DRAM 行激活与预充电惩罚',
  },
  {
    key: 'tlb',
    name: 'TLB 跨页访问',
    badge: '4096B 跨页步进',
    resources: ['dTLB 页表', 'MMU 遍历'],
    desc: '固定以 4KiB 物理页步长跨数百页跳跃访存，直测页表缓存击穿与多级页表遍历延迟',
  },
  {
    key: 'ss_ptr_chase',
    name: '随机链表指针',
    badge: '单环解引用 · 反预取',
    resources: ['Shared LLC', '缺失延迟'],
    desc: '前后访存存在严格指针数据依赖，彻底规避硬件顺序预取器，纯净测量各级存储真实延迟',
  },
  {
    key: 'memory',
    name: '主存连续带宽',
    badge: '超 LLC 流式读写',
    resources: ['主存带宽', '片上总线'],
    desc: '以超末级缓存容量的大数组连续突发读写，测试内存控制器请求队列排队延迟',
  },
  {
    key: 'bus_coherency',
    name: '原子锁总线争用',
    badge: '跨核原子读改写',
    resources: ['总线一致性', 'Shared LLC'],
    desc: '高频执行跨核共享缓存行原子累加操作，测量片上一致性窥探仲裁延迟',
  },
  {
    key: 'tim_duty_mixer',
    name: '占空比混合访存',
    badge: '突发 + 静默可调',
    resources: ['主存带宽', 'DRAM 行缓冲'],
    desc: '按设定占空比交替执行跨行访存突发与空转留白，用于受控带宽比例下的实时响应测量',
  },
  {
    key: 'asm_micro',
    name: '缓存行强制刷回',
    badge: 'ARM64 dc civac',
    resources: ['总线一致性', '回写队列'],
    desc: '直接通过底层缓存清理失效指令将脏缓存行强制推向全局一致性点，测试确定性写回阻塞',
  },
]

const filteredSyntheticPrograms = computed(() => {
  const kw = victimSearch.value.trim().toLowerCase()
  if (!kw) return SYNTHETIC_VICTIM_PROBES
  return SYNTHETIC_VICTIM_PROBES.filter((pb) => {
    const primaryHay = `${pb.name} ${pb.key} ${pb.resources.join(' ')} 合成`
    return (
      matchesSemanticSearch(primaryHay, kw) ||
      pb.badge.toLowerCase().includes(kw) ||
      pb.desc.toLowerCase().includes(kw)
    )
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

// 节点 3：逐核微调辅助
const physicalCoreList = computed(() => Array.from({ length: props.boardCores }, (_, i) => i))

function getCoreInterferer(cid: number): CoreInterfererSpec | undefined {
  return props.interferers.find((c) => c.core_id === cid)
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
  if (st === 1) return '1B元素·64/行'
  if (st === 2) return '2B元素·32/行'
  if (st === 4) return '4B元素·16/行'
  if (st === 8) return '8B元素·8/行'
  if (st === 16) return '16B元素·4/行'
  if (st === 32) return '32B元素·2/行'
  if (st < 64) return `行内·~${Math.max(1, Math.floor(64 / st))}/行`
  if (st === 64) return '1缓存行'
  if (st < 4096) return st % 64 === 0 ? `${st / 64}缓存行` : `${st}B跨步`
  if (st === 4096) return '1物理页(4K)'
  return st % 1024 === 0 ? `${st / 1024}K跨行` : `${st}B跨行`
}

const syncRefCore = computed(() => activeInterfererList.value[0] || props.interferers[0] || null)
const syncWsVal = computed(() => Math.max(4, Math.round(Number(syncRefCore.value?.working_set_kb || props.llcKb))))
const syncStrideVal = computed(() => Math.max(1, Math.round(Number(syncRefCore.value?.stride_bytes || 64))))
const syncDutyVal = computed(() => Math.max(1, Math.min(100, Math.round(Number(syncRefCore.value?.duty_pct ?? 100)))))

// 对数连续滑块映射：让 <64B 元素级 (1/2/4/8/16/32B) 与 64B~16KB 均拥有宽裕平滑的拖动区间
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
  <div class="duo-hub-stage" :class="{ 'is-rig-home': hubNode === 'rig' }">
    <!-- ==================== 默认中心首屏：非线性三模块就绪实验台 ==================== -->
    <section v-if="hubNode === 'rig'" class="duo-center-container rig-home">
      <header class="duo-hero-head">
        <h1>实时多核干扰实验台</h1>
        <div class="duo-pill-tabs">
          <button
            type="button"
            :class="{ active: activeInterfererList.length === 0 }"
            title="关闭全部后台干扰核，仅纯净测量被测程序单核独立执行时间"
            @click="handleToggleSoloOrCorun('solo')"
          >
            单核基线
          </button>
          <button
            type="button"
            :class="{ active: activeInterfererList.length > 0 }"
            title="开启后台核心并发注入共享资源干扰"
            @click="handleToggleSoloOrCorun('corun')"
          >
            多核并发
          </button>
          <button type="button" class="ghost-act" @click="emit('save-current-scheme')">
            保存方案
          </button>
        </div>
      </header>

      <!-- 三张并列平级的中心模块卡：1.被测任务  2.并发干扰  3.快捷方案模板(可选) -->
      <div class="rig-cards-grid">
        <!-- 模块 A：被测任务 -->
        <article
          class="rig-facet-card"
          :data-hover-tip="`被测核 ★CPU ${victimCid}：可选受控合成程序或真实业务程序\n当前工作集 ${victim.working_set_kb} KiB`"
          @click="openVictimSelector('all')"
        >
          <div class="rfc-top">
            <span class="rfc-badge primary">★ CPU {{ victimCid }} · 被测</span>
            <div class="rfc-mini-seg" @click.stop>
              <button
                type="button"
                :class="{ on: victimIsSynthetic }"
                title="选择合成被测程序"
                @click="openVictimSelector('synthetic')"
              >
                合成
              </button>
              <button
                type="button"
                :class="{ on: !victimIsSynthetic }"
                title="选择真实被测程序"
                @click="openVictimSelector('real')"
              >
                真实
              </button>
            </div>
          </div>
          <div class="dsc-diagram-box">
            <VisioSchematics
              mode="program"
              :variant="currentVictimVisualVariant"
              :workset-kb="victim.working_set_kb"
            />
          </div>
          <div class="rfc-body">
            <strong>{{ victimTitle }}</strong>
            <span class="rfc-pill-meta">
              {{ victim.working_set_kb }} KiB ·
              <template v-if="victimIsSynthetic">步长 {{ victim.stride_bytes || 64 }}B</template>
              <template v-else>{{ victim.iterations }} 次迭代</template>
            </span>
          </div>
          <div class="rfc-actions" @click.stop>
            <button type="button" class="rfc-link-btn" @click="openVictimSelector('all')">
              选程序 →
            </button>
            <button type="button" class="rfc-sub-btn" @click="emit('jump-view', 'code_cfg')">
              代码结构
            </button>
          </div>
        </article>

        <!-- 模块 B：并发干扰 -->
        <article
          class="rig-facet-card"
          :data-hover-tip="
            activeInterfererList.length === 0
              ? '后台核全部休眠，仅测量被测程序独立运行基线耗时'
              : '点击可自由修改各后台核干扰类型（缓存 / 主存 / TLB）与参数'
          "
          @click="emit('update:hubNode', 'cores')"
        >
          <div class="rfc-top">
            <span class="rfc-badge" :class="{ primary: activeInterfererList.length > 0 }">
              干扰核 (CPU 1~{{ boardCores - 1 }})
            </span>
            <div class="rfc-mini-seg" @click.stop>
              <button
                type="button"
                :class="{ on: activeInterfererList.length === 0 }"
                @click="handleToggleSoloOrCorun('solo')"
              >
                无干扰
              </button>
              <button
                type="button"
                :class="{ on: activeInterfererList.length > 0 }"
                @click="handleToggleSoloOrCorun('corun')"
              >
                并发
              </button>
            </div>
          </div>
          <div class="dsc-diagram-box">
            <VisioSchematics
              mode="rig"
              variant="live_cores"
              :saved-cores="liveInterfererVisualModel"
            />
          </div>
          <div class="rfc-body">
            <strong>{{ liveInterfererSummary }}</strong>
            <span class="rfc-pill-meta">
              {{ activeInterfererList.length === 0 ? '后台核静默' : `${activeInterfererList.length} 核激活` }}
            </span>
          </div>
          <div class="rfc-actions" @click.stop>
            <button type="button" class="rfc-link-btn" @click="emit('update:hubNode', 'cores')">
              配干扰 →
            </button>
            <button type="button" class="rfc-sub-btn" @click="emit('jump-view', 'topology')">
              存储拓扑
            </button>
          </div>
        </article>

        <!-- 模块 C：测试方案模板（可选） -->
        <article
          class="rig-facet-card"
          :class="{ 'scheme-applied': Boolean(activeSelectedSchemeKey) }"
          :data-hover-tip="
            activeSchemeObj
              ? activeSchemeObj.hoverSummary
              : `不选方案可直接自由测试；需要多步顺序排查或核数递增时可从方案库 (${totalLibraryCount}) 一键套用`
          "
          @click="emit('update:hubNode', 'schemes')"
        >
          <div class="rfc-top">
            <span class="rfc-badge" :class="{ primary: Boolean(activeSelectedSchemeKey) }">
              {{ activeSelectedSchemeKey ? '已用方案' : '快捷方案' }}
            </span>
            <button
              v-if="activeSelectedSchemeKey"
              type="button"
              class="rfc-clear-btn"
              title="取消套用方案，恢复自由配置"
              @click.stop="clearActiveScheme(true)"
            >
              ✕ 取消
            </button>
            <span v-else class="rfc-meta">可选</span>
          </div>
          <div class="dsc-diagram-box">
            <VisioSchematics
              v-if="activeSchemeObj"
              mode="scheme"
              :variant="activeSchemeObj.key"
              :llc-kb="llcKb"
            />
            <VisioSchematics
              v-else
              mode="rig"
              variant="scheme_optional"
            />
          </div>
          <div class="rfc-body">
            <strong>
              {{ activeSelectedSchemeKey ? activeSchemeDisplayTitle : '未用方案（自由测试）' }}
            </strong>
            <span class="rfc-pill-meta">
              {{ activeSchemeObj ? activeSchemeObj.badge : `方案库 ${totalLibraryCount} 套` }}
            </span>
          </div>
          <div class="rfc-actions" @click.stop>
            <button type="button" class="rfc-link-btn" @click="emit('update:hubNode', 'schemes')">
              {{ activeSelectedSchemeKey ? '换方案 →' : '选方案 →' }}
            </button>
          </div>
        </article>
      </div>

      <!-- 居中主启动栏 + 默认收起的更多工具抽屉 -->
      <div class="rig-launch-panel">
        <div class="rlp-left">
          <span class="rlp-tag">就绪</span>
          <strong>★CPU{{ victimCid }} {{ victimTitle }}</strong>
          <span class="dbd-times">×</span>
          <strong>{{ activeSelectedSchemeKey ? activeSchemeDisplayTitle : liveInterfererSummary }}</strong>
        </div>

        <div class="rlp-right">
          <button
            type="button"
            class="rlp-more-btn"
            :class="{ open: rigToolsExpanded }"
            @click="rigToolsExpanded = !rigToolsExpanded"
          >
            更多工具 {{ rigToolsExpanded ? '▴' : '▾' }}
          </button>
          <label class="dbd-rounds" title="配对重复测量轮次 (3~20轮)">
            <input
              :value="rounds"
              type="number"
              min="3"
              max="20"
              @input="emit('update:rounds', Number(($event.target as HTMLInputElement).value) || 6)"
            />
            <span>轮</span>
          </label>
          <label class="dbd-pmu" title="计时结束后独立采集硬件性能计数器">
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
            class="dbd-run-btn"
            @click="emit('launch-sequence-scheme', activeSchemeObj.key)"
          >
            ▶ 按序执行 ({{ activeSchemeObj.stepCount }}步)
          </button>
          <button
            v-else
            type="button"
            class="dbd-run-btn"
            :disabled="launching || !board"
            @click="emit('launch-run')"
          >
            {{ launching ? '测试中...' : '▶ 开始测试' }}
          </button>
        </div>
      </div>

      <!-- 默认收起：仅在点击「更多工具 ▾」时展开 -->
      <div v-if="rigToolsExpanded" class="rig-quick-jumps">
        <button type="button" @click="emit('jump-view', 'code_cfg')">代码与控制流</button>
        <button type="button" @click="emit('jump-view', 'topology')">存储拓扑与 PMU</button>
        <button type="button" @click="emit('jump-view', 'charts')">参数影响规律</button>
        <button type="button" @click="emit('jump-view', 'cli')">板端命令行</button>
        <button type="button" @click="emit('enqueue-batch'); emit('jump-tab', 'batch')">批量测试</button>
        <button type="button" @click="emit('jump-tab', 'autotune')">最坏干扰搜索</button>
        <button type="button" @click="emit('load-demo')">实测参考结果</button>
      </div>
    </section>

    <!-- ==================== 并列选配页：可选测试方案库 ==================== -->
    <section v-else-if="hubNode === 'schemes'" class="duo-center-container">
      <header class="duo-hero-head">
        <h1>测试方案库（可选）</h1>
        <div class="duo-pill-tabs">
          <button
            type="button"
            :class="{ active: activeSelectedSchemeKey === null }"
            title="不套用任何固定方案模板，立即返回实验台按自由配置测试"
            @click="clearActiveScheme(true)"
          >
            {{ activeSelectedSchemeKey === null ? '✓ 不选方案 (回实验台)' : '✕ 取消方案' }}
          </button>
          <button
            type="button"
            :class="{ active: schemeGalleryTab === 'recommended' }"
            title="精选 4 套高频常用方案（推荐 ⊂ 全部）"
            @click="schemeGalleryTab = 'recommended'"
          >
            推荐 ({{ recommendedSchemes.length }})
          </button>
          <button
            type="button"
            :class="{ active: schemeGalleryTab === 'all' }"
            title="包含全部内置标准方案与自定义方案"
            @click="schemeGalleryTab = 'all'"
          >
            全部 ({{ totalLibraryCount }})
          </button>
          <button
            type="button"
            :class="{ active: schemeGalleryTab === 'custom' }"
            title="自己保存或团队共享的方案"
            @click="schemeGalleryTab = 'custom'"
          >
            自定义 ({{ customSchemeCount }})
          </button>
          <button type="button" class="ghost-act" @click="emit('update:hubNode', 'rig')">
            ← 返回
          </button>
        </div>
      </header>

      <!-- A: 推荐子集 (4套，2×2宽敞排布) 或 全部方案库 (内置7套 + 自定义方案同台展示) -->
      <div
        v-if="schemeGalleryTab === 'recommended' || schemeGalleryTab === 'all'"
        class="duo-visual-grid"
        :class="{ 'two-col': schemeGalleryTab === 'recommended' }"
      >
        <article
          v-for="sc in displayedBuiltinSchemes"
          :key="sc.key"
          class="duo-scheme-card"
          :class="{
            selected: detectedActiveSchemeKey === sc.key,
            expanded: !!expandedCardRemarks[`sc:${sc.key}`],
          }"
          :data-hover-tip="expandedCardRemarks[`sc:${sc.key}`] ? '' : sc.hoverSummary"
          @mouseenter="hoveredCardKey = `sc:${sc.key}`"
          @mouseleave="hoveredCardKey = null"
          @click="selectFeaturedScheme(sc.key)"
        >
          <div class="dsc-diagram-box">
            <VisioSchematics mode="scheme" :variant="sc.key" :llc-kb="llcKb" />
          </div>

          <div class="dsc-footer">
            <div class="dsc-title-row">
              <span class="dsc-check" :class="{ on: detectedActiveSchemeKey === sc.key }">
                {{ detectedActiveSchemeKey === sc.key ? '✓' : '' }}
              </span>
              <strong class="dsc-name">{{ sc.title }}</strong>
              <button
                type="button"
                class="dsc-exp-btn"
                :title="expandedCardRemarks[`sc:${sc.key}`] ? '收起说明 (Alt+E)' : '展开详情备注 (Alt+E)'"
                @click.stop="toggleRemark(`sc:${sc.key}`)"
              >
                {{ expandedCardRemarks[`sc:${sc.key}`] ? '▾' : '▸' }}
              </button>
            </div>
            <div class="dsc-pill-row">
              <span class="dsc-sub-pill">{{ sc.badge }}</span>
              <span v-if="schemeGalleryTab === 'all'" class="dsc-origin-tag">内置标准</span>
            </div>

            <div v-if="expandedCardRemarks[`sc:${sc.key}`]" class="dsc-remark-box" @click.stop>
              <p>{{ sc.detailDesc }}</p>
              <small v-if="sc.remark">{{ sc.remark }}</small>
            </div>
          </div>
        </article>

        <!-- 在「全部方案库」视图下，一并展示用户自定义与团队共享方案，构成真正的总库全集 -->
        <template v-if="schemeGalleryTab === 'all'">
          <article
            v-for="sc in savedSchemes"
            :key="'all-sv-' + sc.id"
            class="duo-scheme-card"
            :class="{
              selected: activeSelectedSchemeKey === `saved:${sc.id}`,
              expanded: !!expandedCardRemarks[`sv:${sc.id}`],
            }"
            :data-hover-tip="expandedCardRemarks[`sv:${sc.id}`] ? '' : `${sc.summary_line}\n${sc.description || ''}`"
            @mouseenter="hoveredCardKey = `sv:${sc.id}`"
            @mouseleave="hoveredCardKey = null"
            @click="selectSavedScheme(sc)"
          >
            <div class="dsc-diagram-box">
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
            <div class="dsc-footer">
              <div class="dsc-title-row">
                <span class="dsc-check" :class="{ on: activeSelectedSchemeKey === `saved:${sc.id}` }">
                  {{ activeSelectedSchemeKey === `saved:${sc.id}` ? '✓' : '' }}
                </span>
                <strong class="dsc-name">{{ sc.name }}</strong>
                <button
                  type="button"
                  class="dsc-exp-btn"
                  @click.stop="toggleRemark(`sv:${sc.id}`)"
                >
                  {{ expandedCardRemarks[`sv:${sc.id}`] ? '▾' : '▸' }}
                </button>
              </div>
              <div class="dsc-pill-row">
                <span class="dsc-sub-pill">
                  {{ sc.scheme_type === 'suite' ? `多步序列 (${sc.config_count}步)` : '单次方案' }}
                </span>
                <span class="dsc-origin-tag custom">自定义保存</span>
              </div>
              <div v-if="expandedCardRemarks[`sv:${sc.id}`]" class="dsc-remark-box" @click.stop>
                <p>{{ sc.description || sc.summary_line }}</p>
              </div>
            </div>
          </article>
        </template>
      </div>

      <!-- B: 平台已保存与团队共享方案视觉网格 -->
      <div v-else class="duo-saved-wrap">
        <div v-if="savedSchemes.length === 0" class="duo-empty-saved">
          <p>当前暂无已保存方案，可点击右上角「+ 保存当前方案」或打开完整方案库管理。</p>
          <button type="button" class="duo-pill-btn" @click="emit('open-scheme-drawer')">打开方案库管理</button>
        </div>
        <template v-else>
          <div class="duo-visual-grid">
            <article
              v-for="sc in savedSchemes"
              :key="sc.id"
              class="duo-scheme-card"
              :class="{
                selected: activeSelectedSchemeKey === `saved:${sc.id}`,
                expanded: !!expandedCardRemarks[`sv:${sc.id}`],
              }"
              :data-hover-tip="expandedCardRemarks[`sv:${sc.id}`] ? '' : `${sc.summary_line}\n${sc.description || ''}`"
              @mouseenter="hoveredCardKey = `sv:${sc.id}`"
              @mouseleave="hoveredCardKey = null"
              @click="selectSavedScheme(sc)"
            >
              <div class="dsc-diagram-box">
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
              <div class="dsc-footer">
                <div class="dsc-title-row">
                  <strong class="dsc-name">{{ sc.name }}</strong>
                  <button
                    type="button"
                    class="dsc-exp-btn"
                    @click.stop="toggleRemark(`sv:${sc.id}`)"
                  >
                    {{ expandedCardRemarks[`sv:${sc.id}`] ? '▾' : '▸' }}
                  </button>
                </div>
                <span class="dsc-sub-pill">
                  {{ sc.scheme_type === 'suite' ? `多组套件 (${sc.config_count}组)` : '单次方案' }}
                </span>
                <div v-if="expandedCardRemarks[`sv:${sc.id}`]" class="dsc-remark-box" @click.stop>
                  <p>{{ sc.description || sc.summary_line }}</p>
                </div>
              </div>
            </article>
          </div>
          <div style="text-align: center; margin-top: 14px">
            <button type="button" class="duo-pill-btn" @click="emit('open-scheme-drawer')">
              管理分享 / 克隆 / 删除已存方案 →
            </button>
          </div>
        </template>
      </div>
    </section>

    <!-- ==================== 并列选配页：选择被测核程序（单行极简列表 + 悬停简介 + 按需展开结构图） ==================== -->
    <section v-else-if="hubNode === 'victim'" class="duo-center-container">
      <header class="duo-hero-head">
        <h1>选择被测核 (★CPU {{ victimCid }}) 程序</h1>
        <div class="duo-pill-tabs">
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
            合成 ({{ SYNTHETIC_VICTIM_PROBES.length }})
          </button>
          <button
            type="button"
            :class="{ active: victimGalleryTab === 'real' }"
            @click="victimGalleryTab = 'real'"
          >
            真实 ({{ cLibraryPrograms.length }})
          </button>
          <button type="button" class="ghost-act" @click="emit('update:hubNode', 'rig')">
            ← 返回
          </button>
        </div>
      </header>

      <div class="duo-search-row">
        <input
          v-model="victimSearch"
          type="text"
          class="duo-search-inp"
          placeholder="搜索程序名称或影响资源（如：跨行、TLB、指针、滑窗、图遍历）..."
        />
        <button type="button" class="duo-pill-btn" @click="emit('edit-program-code')">
          源码编辑器
        </button>
      </div>

      <!-- 单行极简列表：灰色说明全部收起，鼠标指向显示概括提示，点「结构图 ▸」或 Alt+E 展开论文代码块与控制流图 -->
      <div class="victim-list-wrap">
        <!-- 分组一：合成程序列表 -->
        <div
          v-if="(victimGalleryTab === 'all' || victimGalleryTab === 'synthetic') && filteredSyntheticPrograms.length > 0"
          class="vlist-group"
        >
          <div class="vlist-group-hd">
            <strong>合成程序 ({{ filteredSyntheticPrograms.length }})</strong>
          </div>

          <div class="vlist-rows">
            <article
              v-for="pb in filteredSyntheticPrograms"
              :key="'syn-' + pb.key"
              class="vlist-item"
              :class="{
                selected: isSyntheticItemSelected(pb.key),
                expanded: !!expandedCardRemarks[`syn:${pb.key}`],
              }"
              :data-hover-tip="expandedCardRemarks[`syn:${pb.key}`] ? '' : `${pb.name}\n${pb.desc}`"
              @mouseenter="hoveredCardKey = `syn:${pb.key}`"
              @mouseleave="hoveredCardKey = null"
            >
              <div class="vli-main-row" @click="emit('pick-victim-synthetic', pb.key)">
                <span class="dsc-check" :class="{ on: isSyntheticItemSelected(pb.key) }">
                  {{ isSyntheticItemSelected(pb.key) ? '✓' : '' }}
                </span>

                <div class="vli-name-line">
                  <strong class="vli-name">{{ pb.name }}</strong>
                  <span class="vli-kind-tag synth">合成</span>
                  <span class="vli-spec-pill">
                    {{
                      isSyntheticItemSelected(pb.key)
                        ? `${victim.working_set_kb}K · +${victim.stride_bytes || 64}B`
                        : `${syntheticDefaultSpec(pb.key).wsDefault}K · +${syntheticDefaultSpec(pb.key).strideDefault}B`
                    }}
                  </span>
                </div>

                <div class="vli-res-col">
                  <span v-for="res in pb.resources" :key="res" class="vli-res-chip">{{ res }}</span>
                </div>

                <div class="vli-act-col" @click.stop>
                  <button
                    type="button"
                    class="vli-cfg-btn"
                    :class="{ open: !!expandedCardRemarks[`syn:${pb.key}`] }"
                    title="展开代码与控制流结构图 (Alt+E)"
                    @click="toggleRemark(`syn:${pb.key}`)"
                  >
                    {{ expandedCardRemarks[`syn:${pb.key}`] ? '收起 ▾' : '结构图 ▸' }}
                  </button>
                  <button
                    type="button"
                    class="vli-edit-btn"
                    title="编辑源码"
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
            </article>
          </div>
        </div>

        <!-- 分组二：真实测试程序列表 -->
        <div
          v-if="(victimGalleryTab === 'all' || victimGalleryTab === 'real') && filteredRealPrograms.length > 0"
          class="vlist-group"
        >
          <div class="vlist-group-hd">
            <strong>真实程序 ({{ filteredRealPrograms.length }})</strong>
          </div>

          <div class="vlist-rows">
            <article
              v-for="lp in filteredRealPrograms"
              :key="'real-' + lp.key"
              class="vlist-item"
              :class="{
                selected: isVictimProgramSelected(lp),
                expanded: !!expandedCardRemarks[`vp:${lp.key}`],
              }"
              :data-hover-tip="expandedCardRemarks[`vp:${lp.key}`] ? '' : `${lp.name}\n${lp.description || ''}`"
              @mouseenter="hoveredCardKey = `vp:${lp.key}`"
              @mouseleave="hoveredCardKey = null"
            >
              <div class="vli-main-row" @click="emit('pick-victim-real', lp.key)">
                <span class="dsc-check" :class="{ on: isVictimProgramSelected(lp) }">
                  {{ isVictimProgramSelected(lp) ? '✓' : '' }}
                </span>

                <div class="vli-name-line">
                  <strong class="vli-name">{{ lp.name.split(' ')[0] }}</strong>
                  <span class="vli-kind-tag real">真实</span>
                  <span class="vli-spec-pill">
                    {{ lp.working_set_kb }}K · {{ lp.default_iters || 4 }}轮
                  </span>
                  <span v-if="lp.compat?.run_status === 'verified'" class="vli-verified-tag">
                    ✓ 已实测
                  </span>
                </div>

                <div class="vli-res-col">
                  <span
                    v-for="res in resolveProgramMeta(lp).sharedResources.slice(0, 2)"
                    :key="res"
                    class="vli-res-chip"
                  >
                    {{ res }}
                  </span>
                </div>

                <div class="vli-act-col" @click.stop>
                  <button
                    type="button"
                    class="vli-cfg-btn"
                    :class="{ open: !!expandedCardRemarks[`vp:${lp.key}`] }"
                    title="展开代码与控制流结构图 (Alt+E)"
                    @click="toggleRemark(`vp:${lp.key}`)"
                  >
                    {{ expandedCardRemarks[`vp:${lp.key}`] ? '收起 ▾' : '结构图 ▸' }}
                  </button>
                  <button
                    type="button"
                    class="vli-edit-btn"
                    title="编辑源码"
                    @click="emit('edit-program-code', lp.key)"
                  >
                    编辑
                  </button>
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
            </article>
          </div>
        </div>
      </div>
    </section>

    <!-- ==================== 并列选配页：干扰配置 ==================== -->
    <section v-else class="duo-center-container">
      <header class="duo-hero-head">
        <h1>并发干扰配置</h1>
        <div class="duo-pill-tabs">
          <button type="button" @click="handleToggleSoloOrCorun('solo')">无干扰</button>
          <button type="button" @click="emit('apply-role-template', 'std_1v3i')">1+3满核</button>
          <button type="button" @click="emit('apply-role-template', 'unsat_1v1i')">1+1单核</button>
          <button type="button" @click="emit('apply-role-template', 'swap_v_i')">⇄ 换核</button>
          <button type="button" class="ghost-act" @click="emit('update:hubNode', 'rig')">
            ← 返回
          </button>
        </div>
      </header>

      <!-- 批量同步控制条：连续滑块 + 任意数值自由输入框 + 常用微架构锚点（含 <64B 元素级步长） -->
      <div class="cores-sync-panel">
        <div class="csp-prim-row">
          <span class="csp-lbl">统一负载</span>
          <div class="csp-chips">
            <button
              v-for="wp in [
                { key: 'cache', label: '共享缓存' },
                { key: 'memory', label: '主存带宽' },
                { key: 'row_buffer', label: 'DRAM跨行' },
                { key: 'tlb', label: 'TLB跨页' },
                { key: 'ss_ptr_chase', label: '随机指针' },
                { key: 'bus_coherency', label: '原子锁' },
                { key: 'tim_duty_mixer', label: '占空比流' },
                { key: 'asm_micro', label: '强制刷回' },
              ]"
              :key="wp.key"
              type="button"
              :class="{ active: activeInterfererList.length > 0 && activeInterfererList.every((c) => c.primitive === wp.key && !isCoreRealMode(c)) }"
              @click="emit('inject-workload-prim', wp.key)"
            >
              {{ wp.label }}
            </button>
          </div>
        </div>

        <div class="csp-sliders-grid">
          <!-- 1. 工作集自由连续调节 -->
          <div class="csp-ctrl-box">
            <div class="ccb-head">
              <span class="ccb-name">工作集 (KiB)</span>
              <div class="ccb-num-wrap">
                <input
                  :value="syncWsVal"
                  type="number"
                  min="4"
                  max="65536"
                  step="1"
                  list="lo-ws-suggestions"
                  title="自由输入 4 ~ 65536 KiB 任意工作集容量"
                  @change="emit('apply-param-scale', { param: 'ws', value: Math.max(4, Number(($event.target as HTMLInputElement).value) || llcKb) })"
                />
                <small>KiB</small>
              </div>
            </div>
            <input
              :value="syncWsLog"
              type="range"
              min="2"
              max="14"
              step="0.05"
              class="ccb-range"
              @input="onSyncWsSlider(Number(($event.target as HTMLInputElement).value))"
            />
            <div class="ccb-anchors">
              <button
                v-for="ak in [
                  { kb: 16, t: '16K(L1)' },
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

          <!-- 2. 访问步长自由连续调节（完整涵盖 1B~32B 行内元素级 + 64B 缓存行 + 4K/8K 跨页/行） -->
          <div class="csp-ctrl-box stride-box">
            <div class="ccb-head">
              <span class="ccb-name">
                步长 (B)
                <em class="ccb-micro-tag">{{ formatStrideMicroTag(syncStrideVal) }}</em>
              </span>
              <div class="ccb-num-wrap">
                <input
                  :value="syncStrideVal"
                  type="number"
                  min="1"
                  max="65536"
                  step="1"
                  list="lo-stride-suggestions"
                  title="自由输入 1 ~ 65536 B 任意步长（1~32B 为单缓存行内元素步进，64B 为缓存行边界，4096B 跨页，8192B 跨 DRAM 行）"
                  @change="emit('apply-param-scale', { param: 'stride', value: Math.max(1, Number(($event.target as HTMLInputElement).value) || 64) })"
                />
                <small>B</small>
              </div>
            </div>
            <input
              :value="syncStrideLog"
              type="range"
              min="0"
              max="14"
              step="0.05"
              class="ccb-range"
              @input="onSyncStrideSlider(Number(($event.target as HTMLInputElement).value))"
            />
            <div class="ccb-anchors">
              <button
                v-for="sb in [
                  { b: 1, t: '1B', tip: '1字节元素 (uint8 · 每行64次)' },
                  { b: 4, t: '4B', tip: '4字节元素 (int/float · 每行16次)' },
                  { b: 8, t: '8B', tip: '8字节元素 (int64/double · 每行8次)' },
                  { b: 16, t: '16B', tip: '16字节元素 (每行4次)' },
                  { b: 32, t: '32B', tip: '半缓存行 (每行2次)' },
                ]"
                :key="sb.b"
                type="button"
                :title="sb.tip"
                :class="{ on: syncStrideVal === sb.b }"
                @click="emit('apply-param-scale', { param: 'stride', value: sb.b })"
              >
                {{ sb.t }}
              </button>
              <i class="ccb-sep" />
              <button
                v-for="sb in [
                  { b: 64, t: '64B行', tip: '1条缓存行边界 (无行内复用)' },
                  { b: 256, t: '256B', tip: '跨相邻行预取' },
                  { b: 4096, t: '4K页', tip: '跨 4KiB 物理页' },
                  { b: 8192, t: '8K行', tip: '跨 DRAM 行缓冲' },
                ]"
                :key="sb.b"
                type="button"
                :title="sb.tip"
                :class="{ on: syncStrideVal === sb.b }"
                @click="emit('apply-param-scale', { param: 'stride', value: sb.b })"
              >
                {{ sb.t }}
              </button>
            </div>
          </div>

          <!-- 3. 占空比自由连续调节 -->
          <div class="csp-ctrl-box">
            <div class="ccb-head">
              <span class="ccb-name">占空比 (%)</span>
              <div class="ccb-num-wrap">
                <input
                  :value="syncDutyVal"
                  type="number"
                  min="1"
                  max="100"
                  step="1"
                  title="自由输入 1% ~ 100% 任意注入占空比"
                  @change="emit('apply-param-scale', { param: 'duty', value: Math.max(1, Math.min(100, Number(($event.target as HTMLInputElement).value) || 100)) })"
                />
                <small>%</small>
              </div>
            </div>
            <input
              :value="syncDutyVal"
              type="range"
              min="1"
              max="100"
              step="1"
              class="ccb-range"
              @input="emit('apply-param-scale', { param: 'duty', value: Number(($event.target as HTMLInputElement).value) })"
            />
            <div class="ccb-anchors">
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

      <!-- 居中的四核独立可调卡片网格（每颗核均可单独输入任意工作集、任意 <64B / ≥64B 步长、模式与占空比） -->
      <div class="duo-cores-grid">
        <div
          v-for="cid in physicalCoreList"
          :key="cid"
          class="duo-core-card"
          :class="{
            victim: cid === victimCid,
            idle: cid !== victimCid && !getCoreInterferer(cid)?.enabled,
          }"
        >
          <div class="dcc-top">
            <strong class="dcc-cid">CPU {{ cid }}</strong>
            <div class="dcc-role-seg">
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
                干扰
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
            <button
              type="button"
              class="dcc-code-link"
              @click="emit('inspect-core-code', cid)"
            >
              结构/代码 →
            </button>
          </div>

          <!-- A: 被测核独立参数表单 -->
          <div v-if="cid === victimCid" class="dcc-body">
            <div class="dcc-row">
              <span class="vli-kind-tag" :class="victimIsSynthetic ? 'synth' : 'real'">
                {{ victimIsSynthetic ? '合成' : '真实' }}
              </span>
              <strong>{{ victimTitle }}</strong>
              <button type="button" class="dsc-inline-link" style="margin-left: auto" @click="emit('update:hubNode', 'victim')">
                选程序 →
              </button>
            </div>

            <div class="dcc-inputs" :class="{ four: victimIsSynthetic }">
              <label>
                <span>工作集(KiB)</span>
                <input
                  v-model.number="victim.working_set_kb"
                  type="number"
                  min="4"
                  max="65536"
                  step="1"
                  list="lo-ws-suggestions"
                />
              </label>
              <label v-if="victimIsSynthetic">
                <span>步长(B) <em>{{ formatStrideMicroTag(victim.stride_bytes) }}</em></span>
                <input
                  v-model.number="victim.stride_bytes"
                  type="number"
                  min="1"
                  max="65536"
                  step="1"
                  list="lo-stride-suggestions"
                />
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

            <div v-if="victimIsSynthetic" class="dcc-mini-strides">
              <button
                v-for="sb in [1, 4, 8, 16, 32, 64, 256, 4096, 8192]"
                :key="sb"
                type="button"
                :class="{ on: (victim.stride_bytes || 64) === sb }"
                @click="victim.stride_bytes = sb"
              >
                {{ sb >= 1024 ? `${sb / 1024}K` : `${sb}B` }}
              </button>
            </div>

            <!-- 真实被测程序的 @param 可调参数 -->
            <div v-if="victimParamTags.length > 0" class="dcc-inputs">
              <label v-for="tg in victimParamTags" :key="tg.name" :title="tg.desc || tg.name">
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

          <!-- B: 干扰核独立参数表单 -->
          <div v-else-if="getCoreInterferer(cid)?.enabled" class="dcc-body">
            <div class="dcc-mode-bar">
              <button
                type="button"
                :class="{ active: !isCoreRealMode(getCoreInterferer(cid)) }"
                @click="emit('set-core-source-mode', { coreId: cid, sourceMode: 'synthetic' })"
              >
                合成干扰程序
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
                class="dcc-sel"
                @change="applyCoreRecommendedParams(getCoreInterferer(cid)!)"
              >
                <option v-for="pm in primitives" :key="pm.key" :value="pm.key">
                  {{ pm.label }}
                </option>
              </select>
              <div class="dcc-inputs four">
                <label>
                  <span>工作集(K)</span>
                  <input
                    v-model.number="getCoreInterferer(cid)!.working_set_kb"
                    type="number"
                    min="4"
                    max="65536"
                    step="1"
                    list="lo-ws-suggestions"
                  />
                </label>
                <label>
                  <span>步长(B) <em>{{ formatStrideMicroTag(getCoreInterferer(cid)!.stride_bytes) }}</em></span>
                  <input
                    v-model.number="getCoreInterferer(cid)!.stride_bytes"
                    type="number"
                    min="1"
                    max="65536"
                    step="1"
                    list="lo-stride-suggestions"
                  />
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
                  <input
                    v-model.number="getCoreInterferer(cid)!.duty_pct"
                    type="number"
                    min="1"
                    max="100"
                    step="1"
                  />
                </label>
              </div>
              <div class="dcc-mini-strides">
                <button
                  v-for="sb in [1, 4, 8, 16, 32, 64, 256, 4096, 8192]"
                  :key="sb"
                  type="button"
                  :class="{ on: getCoreInterferer(cid)!.stride_bytes === sb }"
                  @click="getCoreInterferer(cid)!.stride_bytes = sb"
                >
                  {{ sb >= 1024 ? `${sb / 1024}K` : `${sb}B` }}
                </button>
              </div>
            </template>

            <template v-else>
              <select
                class="dcc-sel"
                :value="getCoreInterferer(cid)!.real_prog_key || cLibraryPrograms[0]?.key || ''"
                @change="onInterfererRealProgChange(getCoreInterferer(cid)!, ($event.target as HTMLSelectElement).value)"
              >
                <option v-for="lp in cLibraryPrograms" :key="lp.key" :value="lp.key">
                  {{ lp.name.split(' ')[0] }} ({{ lp.working_set_kb }}KiB)
                </option>
              </select>
              <div class="dcc-inputs">
                <label>
                  <span>工作集(KiB)</span>
                  <input
                    v-model.number="getCoreInterferer(cid)!.working_set_kb"
                    type="number"
                    min="4"
                    max="65536"
                    step="1"
                    list="lo-ws-suggestions"
                  />
                </label>
                <label
                  v-for="tg in getCoreRealParamTags(getCoreInterferer(cid))"
                  :key="tg.name"
                  :title="tg.desc || tg.name"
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

          <div v-else class="dcc-idle-msg">
            休眠静默
          </div>
        </div>
      </div>
    </section>

    <!-- ==================== 子页面底部悬浮主控坞（仅在三个子选配页显示；实验台首页已内置居中启动栏，零遮挡） ==================== -->
    <footer v-if="hubNode !== 'rig'" class="duo-bottom-dock">
      <div class="dbd-inner">
        <div class="dbd-summary">
          <button
            type="button"
            class="dbd-summary-chip"
            title="点击更换被测程序"
            @click="emit('update:hubNode', 'victim')"
          >
            <span class="dbd-k">★C{{ victimCid }}</span>
            <strong>{{ victimTitle }}</strong>
          </button>
          <span class="dbd-times">×</span>
          <button
            type="button"
            class="dbd-summary-chip"
            title="点击调整并发干扰或可选方案"
            @click="emit('update:hubNode', activeSelectedSchemeKey ? 'schemes' : 'cores')"
          >
            <strong>{{ activeSchemeDisplayTitle }}</strong>
          </button>
        </div>

        <!-- 并列自由跳转选项 -->
        <div class="dbd-jumps">
          <button
            type="button"
            class="dbd-jump-btn"
            @click="emit('update:hubNode', 'rig')"
          >
            ← 实验台
          </button>
          <button
            type="button"
            class="dbd-jump-btn"
            :class="{ active: hubNode === 'victim' }"
            @click="emit('update:hubNode', 'victim')"
          >
            被测程序
          </button>
          <button
            type="button"
            class="dbd-jump-btn"
            :class="{ active: hubNode === 'cores' }"
            @click="emit('update:hubNode', 'cores')"
          >
            干扰配置
          </button>
          <button
            type="button"
            class="dbd-jump-btn"
            :class="{ active: hubNode === 'schemes' }"
            @click="emit('update:hubNode', 'schemes')"
          >
            快捷方案(可选)
          </button>

          <div class="dbd-more-wrap">
            <button
              type="button"
              class="dbd-jump-btn"
              :class="{ active: jumpMenuOpen }"
              @click="jumpMenuOpen = !jumpMenuOpen"
            >
              更多工具 {{ jumpMenuOpen ? '▾' : '▴' }}
            </button>
            <div v-if="jumpMenuOpen" class="dbd-more-pop" @mouseleave="jumpMenuOpen = false">
              <button type="button" @click="jumpMenuOpen = false; emit('jump-view', 'code_cfg')">
                代码与汇编控制流 →
              </button>
              <button type="button" @click="jumpMenuOpen = false; emit('jump-view', 'topology')">
                共享存储拓扑与 PMU →
              </button>
              <button type="button" @click="jumpMenuOpen = false; emit('jump-view', 'charts')">
                参数影响响应曲线 →
              </button>
              <button type="button" @click="jumpMenuOpen = false; emit('jump-view', 'cli')">
                开发板命令行与汇编 →
              </button>
              <button type="button" @click="jumpMenuOpen = false; emit('enqueue-batch'); emit('jump-tab', 'batch')">
                带当前配置去批量测试 →
              </button>
              <button type="button" @click="jumpMenuOpen = false; emit('jump-tab', 'autotune')">
                去最坏干扰自动搜索 →
              </button>
              <button type="button" @click="jumpMenuOpen = false; emit('jump-tab', 'multiboard')">
                多板协同流水线测试 →
              </button>
              <button type="button" @click="jumpMenuOpen = false; emit('load-demo')">
                先看实测参考结果图表 →
              </button>
            </div>
          </div>
        </div>

        <!-- 主启动动作 -->
        <div class="dbd-launch">
          <label class="dbd-rounds" title="配对重复测量轮次">
            <input
              :value="rounds"
              type="number"
              min="3"
              max="20"
              @input="emit('update:rounds', Number(($event.target as HTMLInputElement).value) || 6)"
            />
            <span>轮</span>
          </label>
          <label class="dbd-pmu" title="同时采集 Linux perf 硬件性能计数器">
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
            class="dbd-run-btn"
            @click="emit('launch-sequence-scheme', activeSchemeObj.key)"
          >
            ▶ 按序执行方案 ({{ activeSchemeObj.stepCount }}步)
          </button>
          <button
            v-else
            type="button"
            class="dbd-run-btn"
            :disabled="launching || !board"
            @click="emit('launch-run')"
          >
            {{ launching ? '实板测试中...' : '▶ 开始实板测试' }}
          </button>
        </div>
      </div>
    </footer>
  </div>
</template>

<style scoped>
.duo-hub-stage {
  min-height: calc(100vh - 98px);
  background: var(--rvs-bg-canvas);
  padding: 22px 24px 104px;
  display: flex;
  flex-direction: column;
}
.duo-hub-stage.is-rig-home {
  padding-bottom: 36px;
}

/* ===== 默认中心实验台三模块并列卡片 ===== */
.rig-cards-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
}
@media (max-width: 980px) {
  .rig-cards-grid {
    grid-template-columns: 1fr;
  }
}
.rig-facet-card {
  background: var(--rvs-bg-panel);
  border: 1.5px solid var(--rvs-border);
  border-radius: 12px;
  padding: 15px;
  display: flex;
  flex-direction: column;
  gap: 11px;
  cursor: pointer;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.03);
  transition: border-color 0.14s ease, box-shadow 0.14s ease, transform 0.12s ease;
}
.rig-facet-card:hover {
  border-color: var(--rvs-accent-bright);
  box-shadow: 0 6px 18px rgba(15, 23, 42, 0.06);
  transform: translateY(-1px);
}
.rig-facet-card.scheme-applied {
  border-color: var(--rvs-accent-bright);
  box-shadow: 0 0 0 3px var(--rvs-accent-soft);
}
.rfc-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.rfc-badge {
  font-size: 11.5px;
  font-weight: 700;
  color: var(--rvs-text-muted);
  background: var(--rvs-bg-sub);
  padding: 3px 9px;
  border-radius: 999px;
}
.rfc-badge.primary {
  background: var(--rvs-accent-soft);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
}
.rfc-meta {
  font-size: 11.2px;
  font-weight: 600;
  color: var(--rvs-text-muted);
}
.rfc-clear-btn {
  border: 1px solid var(--rvs-border-strong);
  background: var(--rvs-bg-panel);
  color: var(--rvs-text-muted);
  font-size: 11px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
  cursor: pointer;
}
.rfc-clear-btn:hover {
  color: var(--rvs-danger);
  border-color: var(--rvs-danger);
}
.rfc-mini-seg {
  display: inline-flex;
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  border-radius: 999px;
  padding: 1.5px;
  gap: 2px;
}
.rfc-mini-seg button {
  border: none;
  background: transparent;
  color: var(--rvs-text-muted);
  font-size: 10.8px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
  cursor: pointer;
}
.rfc-mini-seg button.on {
  background: var(--rvs-bg-panel);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
  font-weight: 700;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.06);
}
.rfc-body {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.rfc-body strong {
  font-size: 14.6px;
  font-weight: 800;
  color: var(--rvs-text-main);
}
.rfc-pill-meta {
  font-size: 11.2px;
  font-weight: 600;
  color: var(--rvs-text-muted);
  background: var(--rvs-bg-sub);
  padding: 2px 8px;
  border-radius: 999px;
}
.rfc-actions {
  margin-top: auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--rvs-border);
}
.rfc-link-btn {
  border: none;
  background: transparent;
  color: var(--rvs-ramp-darker, var(--rvs-accent));
  font-size: 12.4px;
  font-weight: 700;
  cursor: pointer;
  padding: 0;
}
.rfc-link-btn:hover {
  text-decoration: underline;
}
.rfc-sub-btn {
  border: 1px solid var(--rvs-border);
  background: var(--rvs-bg-sub);
  color: var(--rvs-text-muted);
  font-size: 11.4px;
  font-weight: 600;
  padding: 3px 9px;
  border-radius: 999px;
  cursor: pointer;
}
.rfc-sub-btn:hover {
  border-color: var(--rvs-accent-bright);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
}

.rig-launch-panel {
  background: var(--rvs-bg-panel);
  border: 1.5px solid var(--rvs-border-strong);
  border-radius: 14px;
  padding: 13px 18px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  box-shadow: 0 4px 16px rgba(15, 23, 42, 0.04);
}
.rlp-left {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 13.2px;
  color: var(--rvs-text-main);
}
.rlp-tag {
  font-size: 11.2px;
  font-weight: 700;
  background: var(--rvs-accent-soft);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
  padding: 2px 9px;
  border-radius: 999px;
}
.rlp-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.rlp-more-btn {
  border: 1px solid var(--rvs-border);
  background: var(--rvs-bg-sub);
  color: var(--rvs-text-muted);
  font-size: 12px;
  font-weight: 600;
  padding: 6px 11px;
  border-radius: 8px;
  cursor: pointer;
}
.rlp-more-btn:hover,
.rlp-more-btn.open {
  border-color: var(--rvs-accent-bright);
  background: var(--rvs-accent-soft);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
}

.rig-quick-jumps {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  padding: 2px 4px;
}
.rqj-lbl {
  font-size: 12px;
  font-weight: 600;
  color: var(--rvs-text-muted);
  margin-right: 2px;
}
.rig-quick-jumps button {
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border);
  color: var(--rvs-text-muted);
  font-size: 12px;
  font-weight: 600;
  padding: 5px 11px;
  border-radius: 999px;
  cursor: pointer;
  transition: all 0.12s ease;
}
.rig-quick-jumps button:hover {
  border-color: var(--rvs-accent-bright);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
  background: var(--rvs-accent-soft);
}

.duo-center-container {
  width: 100%;
  max-width: 1040px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.duo-hero-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}
.duo-hero-head h1 {
  font-size: 21px;
  font-weight: 800;
  color: var(--rvs-text-main);
  letter-spacing: -0.2px;
}
.duo-hero-head p {
  margin-top: 4px;
  font-size: 13px;
  color: var(--rvs-text-muted);
}

.duo-pill-tabs {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.duo-pill-tabs button,
.duo-opt-sel {
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border-strong);
  color: var(--rvs-text-muted);
  font-size: 12.6px;
  font-weight: 600;
  padding: 6px 14px;
  border-radius: 999px;
  cursor: pointer;
  transition: all 0.14s ease;
}
.duo-pill-tabs button:hover,
.duo-opt-sel:hover {
  border-color: var(--rvs-accent-bright);
  color: var(--rvs-text-main);
}
.duo-pill-tabs button.active {
  background: var(--rvs-accent-soft);
  border-color: var(--rvs-accent-bright);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
  font-weight: 700;
}
.duo-pill-tabs button.ghost-act {
  color: var(--rvs-ramp-darker, var(--rvs-accent));
  border-style: dashed;
}

.duo-visual-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
}
.duo-visual-grid.two-col {
  grid-template-columns: repeat(2, minmax(0, 1fr));
  max-width: 920px;
}
@media (max-width: 1020px) {
  .duo-visual-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 680px) {
  .duo-visual-grid,
  .duo-visual-grid.two-col {
    grid-template-columns: 1fr;
  }
}

.duo-scheme-card {
  background: var(--rvs-bg-panel);
  border: 1.5px solid var(--rvs-border);
  border-radius: 12px;
  padding: 14px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 11px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
  transition: border-color 0.14s ease, box-shadow 0.14s ease, transform 0.12s ease;
}
.duo-scheme-card:hover {
  transform: translateY(-1px);
  border-color: var(--rvs-border-strong);
  box-shadow: 0 6px 16px rgba(15, 23, 42, 0.06);
}
.duo-scheme-card.selected {
  border-color: var(--rvs-accent-bright);
  background: var(--rvs-bg-panel);
  box-shadow: 0 0 0 3px var(--rvs-accent-soft), 0 6px 16px rgba(15, 23, 42, 0.05);
}

.dsc-diagram-box {
  width: 100%;
  border-radius: 6px;
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
}
.dsc-diagram-box.sm {
  width: 100%;
}

.dsc-footer {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.dsc-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
}
.dsc-check {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  border: 2px solid var(--rvs-border-strong);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 11.5px;
  font-weight: 800;
  color: #ffffff;
  flex-shrink: 0;
}
.dsc-check.on {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
}
.dsc-name {
  flex: 1;
  font-size: 15px;
  font-weight: 800;
  color: var(--rvs-text-main);
}
.dsc-exp-btn {
  border: none;
  background: var(--rvs-bg-sub);
  color: var(--rvs-text-muted);
  width: 24px;
  height: 24px;
  border-radius: 7px;
  cursor: pointer;
  font-size: 12px;
}
.dsc-exp-btn:hover {
  background: var(--rvs-accent-soft);
  color: var(--rvs-accent);
}
.dsc-pill-row {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-left: 28px;
  flex-wrap: wrap;
}
.dsc-sub-pill {
  align-self: flex-start;
  font-size: 11.4px;
  font-weight: 500;
  color: var(--rvs-text-muted);
  background: var(--rvs-bg-sub);
  padding: 2px 9px;
  border-radius: 999px;
}
.dsc-pill-row + .dsc-remark-box,
.dsc-sub-pill {
  margin-left: 0;
}
.dsc-footer > .dsc-sub-pill {
  margin-left: 28px;
}
.dsc-origin-tag {
  font-size: 10.8px;
  font-weight: 600;
  color: var(--rvs-text-muted);
  border: 1px solid var(--rvs-border);
  padding: 1px 7px;
  border-radius: 999px;
}
.dsc-origin-tag.custom {
  color: var(--rvs-ramp-darker, var(--rvs-accent));
  background: var(--rvs-accent-soft);
  border-color: var(--rvs-accent-border);
}
.duo-scheme-card.selected .dsc-sub-pill {
  background: var(--rvs-accent-soft);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
  font-weight: 600;
}

.dsc-remark-box {
  margin-top: 6px;
  padding: 9px 11px;
  border-radius: 10px;
  background: var(--rvs-bg-sub);
  font-size: 12px;
  line-height: 1.55;
  color: var(--rvs-text-main);
  cursor: default;
}
.dsc-remark-box small {
  display: block;
  margin-top: 4px;
  color: var(--rvs-text-muted);
  font-size: 11.2px;
}
.dsc-inline-link {
  border: none;
  background: none;
  color: var(--rvs-accent);
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}
.dsc-inline-link:hover {
  text-decoration: underline;
}

.dsc-probe-desc {
  margin: 4px 0 0 28px;
  font-size: 12px;
  color: var(--rvs-text-muted);
  line-height: 1.5;
}

.duo-search-row {
  display: flex;
  gap: 10px;
  align-items: center;
}

/* 被测核程序统一简洁列表（支持合成程序与真实程序同列浏览 + 按需展开论文代码块与控制流图） */
.victim-list-wrap {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.vlist-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.vlist-group-hd {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 0 4px;
}
.vlist-group-hd strong {
  font-size: 13.4px;
  font-weight: 800;
  color: var(--rvs-text-main);
}
.vlist-group-hd span {
  font-size: 11.8px;
  color: var(--rvs-text-muted);
}
.vlist-rows {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.vlist-item {
  background: var(--rvs-bg-panel);
  border: 1.5px solid var(--rvs-border);
  border-radius: 10px;
  padding: 8px 13px;
  transition: border-color 0.14s ease, box-shadow 0.14s ease;
}
.vlist-item:hover {
  border-color: var(--rvs-accent-bright);
}
.vlist-item.selected {
  border-color: var(--rvs-accent-bright);
  box-shadow: 0 0 0 3px var(--rvs-accent-soft);
}
.vli-main-row {
  display: flex;
  align-items: center;
  gap: 12px;
  cursor: pointer;
}
@media (max-width: 900px) {
  .vli-main-row {
    flex-wrap: wrap;
  }
}
.vli-name-line {
  flex: 1;
  min-width: 200px;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.vli-name {
  font-size: 14.2px;
  font-weight: 800;
  color: var(--rvs-text-main);
}
.vli-kind-tag {
  font-size: 10.8px;
  font-weight: 700;
  padding: 1.5px 7px;
  border-radius: 999px;
}
.vli-kind-tag.synth {
  background: var(--rvs-accent-soft);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
  border: 1px solid var(--rvs-accent-border);
}
.vli-kind-tag.real {
  background: var(--rvs-bg-sub);
  color: var(--rvs-text-muted);
  border: 1px solid var(--rvs-border);
}
.vli-spec-pill {
  font-size: 11.2px;
  font-family: Consolas, 'Microsoft YaHei', sans-serif;
  color: var(--rvs-text-muted);
  background: var(--rvs-bg-sub);
  padding: 1.5px 8px;
  border-radius: 999px;
}
.vli-verified-tag {
  font-size: 10.8px;
  font-weight: 700;
  color: var(--rvs-ramp-darker, var(--rvs-accent));
}
.vli-desc {
  font-size: 12px;
  color: var(--rvs-text-muted);
  line-height: 1.4;
}
.vli-res-col {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
}
.vli-res-chip {
  font-size: 11px;
  font-weight: 600;
  color: var(--rvs-text-muted);
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  padding: 2px 8px;
  border-radius: 6px;
  white-space: nowrap;
}
.vli-act-col {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}
.vli-cfg-btn {
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border-strong);
  color: var(--rvs-text-main);
  font-size: 11.8px;
  font-weight: 700;
  padding: 5px 10px;
  border-radius: 7px;
  cursor: pointer;
  white-space: nowrap;
}
.vli-cfg-btn:hover,
.vli-cfg-btn.open {
  background: var(--rvs-accent-soft);
  border-color: var(--rvs-accent-bright);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
}
.vli-edit-btn {
  background: transparent;
  border: 1px solid var(--rvs-border);
  color: var(--rvs-text-muted);
  font-size: 11.6px;
  font-weight: 600;
  padding: 5px 9px;
  border-radius: 7px;
  cursor: pointer;
  white-space: nowrap;
}
.vli-edit-btn:hover {
  border-color: var(--rvs-accent-bright);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
}
.duo-search-inp {
  flex: 1;
  padding: 10px 14px;
  border-radius: 12px;
  border: 1.5px solid var(--rvs-border);
  background: var(--rvs-bg-panel);
  font-size: 13.5px;
}
.duo-pill-btn {
  background: var(--rvs-bg-panel);
  border: 1.5px solid var(--rvs-border-strong);
  border-bottom-width: 3px;
  color: var(--rvs-accent);
  font-size: 13px;
  font-weight: 700;
  padding: 8px 16px;
  border-radius: 12px;
  cursor: pointer;
}
.duo-empty-saved {
  background: var(--rvs-bg-panel);
  border: 2px dashed var(--rvs-border-strong);
  border-radius: 16px;
  padding: 36px 20px;
  text-align: center;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  color: var(--rvs-text-muted);
}

/* 节点 3：连续自由输入 + 滑块 + 常用锚点同步面板 & 四核独立卡片 */
.cores-sync-panel {
  background: var(--rvs-bg-panel);
  border: 1.5px solid var(--rvs-border);
  border-radius: 12px;
  padding: 11px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.csp-prim-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-bottom: 9px;
  border-bottom: 1px solid var(--rvs-border);
}
.csp-lbl {
  font-size: 12px;
  font-weight: 700;
  color: var(--rvs-text-muted);
}
.csp-chips {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.csp-chips button {
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  border-radius: 7px;
  padding: 4px 10px;
  font-size: 12px;
  font-weight: 700;
  color: var(--rvs-text-main);
  cursor: pointer;
}
.csp-chips button:hover,
.csp-chips button.active {
  background: var(--rvs-accent-soft);
  border-color: var(--rvs-accent-bright);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
}

.csp-sliders-grid {
  display: grid;
  grid-template-columns: 1fr 1.48fr 0.85fr;
  gap: 10px;
}
@media (max-width: 980px) {
  .csp-sliders-grid {
    grid-template-columns: 1fr;
  }
}
.csp-ctrl-box {
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  border-radius: 9px;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.ccb-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}
.ccb-name {
  font-size: 11.8px;
  font-weight: 700;
  color: var(--rvs-text-main);
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.ccb-micro-tag {
  font-style: normal;
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--rvs-accent-soft);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
}
.ccb-num-wrap {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.ccb-num-wrap input {
  width: 72px;
  padding: 3px 6px;
  border-radius: 6px;
  border: 1px solid var(--rvs-border-strong);
  background: var(--rvs-bg-panel);
  color: var(--rvs-text-main);
  font-family: Consolas, monospace;
  font-size: 12.2px;
  font-weight: 700;
  text-align: right;
}
.ccb-num-wrap small {
  font-size: 11px;
  color: var(--rvs-text-muted);
  font-weight: 600;
}
.ccb-range {
  width: 100%;
  accent-color: var(--rvs-accent);
  cursor: pointer;
  height: 5px;
}
.ccb-anchors {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}
.ccb-anchors button {
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border);
  border-radius: 5px;
  padding: 2px 6px;
  font-size: 10.8px;
  font-weight: 700;
  font-family: Consolas, 'Microsoft YaHei', sans-serif;
  color: var(--rvs-text-muted);
  cursor: pointer;
}
.ccb-anchors button:hover,
.ccb-anchors button.on {
  background: var(--rvs-accent-soft);
  border-color: var(--rvs-accent-bright);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
}
.ccb-sep {
  width: 1px;
  height: 12px;
  background: var(--rvs-border-strong);
  margin: 0 2px;
}

.duo-cores-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
@media (max-width: 780px) {
  .duo-cores-grid {
    grid-template-columns: 1fr;
  }
}
.duo-core-card {
  background: var(--rvs-bg-panel);
  border: 2px solid var(--rvs-border);
  border-bottom-width: 4px;
  border-radius: 16px;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.duo-core-card.victim {
  border-color: var(--rvs-accent);
  background: linear-gradient(180deg, var(--rvs-bg-panel), var(--rvs-accent-soft));
}
.duo-core-card.idle {
  opacity: 0.76;
}
.dcc-top {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.dcc-cid {
  font-size: 15px;
  font-weight: 800;
}
.dcc-role-seg {
  display: inline-flex;
  background: var(--rvs-bg-sub);
  padding: 2px;
  border-radius: 9px;
  gap: 2px;
}
.dcc-role-seg button {
  border: none;
  background: transparent;
  padding: 4px 10px;
  border-radius: 7px;
  font-size: 12px;
  font-weight: 700;
  color: var(--rvs-text-muted);
  cursor: pointer;
}
.dcc-role-seg button.active {
  background: var(--rvs-accent);
  color: #ffffff;
}
.dcc-code-link {
  margin-left: auto;
  border: none;
  background: none;
  color: var(--rvs-accent);
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}
.dcc-body {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.dcc-row {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 13px;
}
.dcc-mode-bar {
  display: flex;
  gap: 6px;
}
.dcc-mode-bar button {
  flex: 1;
  padding: 5px 8px;
  border-radius: 8px;
  border: 1px solid var(--rvs-border);
  background: var(--rvs-bg-sub);
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}
.dcc-mode-bar button.active {
  border-color: var(--rvs-accent);
  background: var(--rvs-accent-soft);
  color: var(--rvs-accent);
}
.dcc-sel {
  width: 100%;
  padding: 7px 10px;
  border-radius: 9px;
  border: 1.5px solid var(--rvs-border);
  font-size: 13px;
  font-weight: 700;
}
.dcc-inputs {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}
.dcc-inputs.four {
  grid-template-columns: repeat(4, minmax(0, 1fr));
}
.dcc-inputs label {
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 11.2px;
  color: var(--rvs-text-muted);
  font-weight: 600;
}
.dcc-inputs label span {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 3px;
  white-space: nowrap;
}
.dcc-inputs label em {
  font-style: normal;
  font-size: 10px;
  font-weight: 700;
  color: var(--rvs-ramp-darker, var(--rvs-accent));
}
.dcc-inputs input,
.dcc-inputs select {
  padding: 6px 8px;
  border-radius: 8px;
  border: 1px solid var(--rvs-border-strong);
  background: var(--rvs-bg-panel);
  color: var(--rvs-text-main);
  font-size: 12.5px;
  font-weight: 700;
  width: 100%;
  box-sizing: border-box;
}
.dcc-mini-strides {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}
.dcc-mini-strides button {
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  border-radius: 5px;
  padding: 1.5px 6px;
  font-size: 10.6px;
  font-weight: 700;
  font-family: Consolas, monospace;
  color: var(--rvs-text-muted);
  cursor: pointer;
}
.dcc-mini-strides button:hover,
.dcc-mini-strides button.on {
  background: var(--rvs-accent-soft);
  border-color: var(--rvs-accent-bright);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
}
.dcc-idle-msg {
  padding: 18px 8px;
  text-align: center;
  font-size: 12.5px;
  color: var(--rvs-text-muted);
}

/* 底部悬浮主控与自由跳转坞 */
.duo-bottom-dock {
  position: fixed;
  left: 208px;
  right: 0;
  bottom: 0;
  z-index: 95;
  padding: 10px 20px 14px;
  background: linear-gradient(180deg, rgba(242, 245, 243, 0) 0%, var(--rvs-bg-canvas) 28%);
  pointer-events: none;
}
@media (max-width: 1024px) {
  .duo-bottom-dock {
    left: 0;
  }
}
.dbd-inner {
  pointer-events: auto;
  max-width: 1120px;
  margin: 0 auto;
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border-strong);
  border-radius: 14px;
  padding: 8px 14px;
  box-shadow: 0 8px 24px rgba(15, 23, 42, 0.08);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: nowrap;
}
@media (max-width: 1200px) {
  .dbd-inner {
    flex-wrap: wrap;
  }
}

.dbd-summary {
  display: flex;
  align-items: center;
  gap: 5px;
  min-width: 0;
  overflow: hidden;
}
.dbd-summary-chip {
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  border-radius: 10px;
  padding: 5px 9px;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  cursor: pointer;
  white-space: nowrap;
  min-width: 0;
  overflow: hidden;
}
.dbd-summary-chip:hover {
  border-color: var(--rvs-accent);
}
.dbd-k {
  font-size: 11px;
  color: var(--rvs-text-muted);
  font-weight: 700;
}
.dbd-summary-chip strong {
  font-size: 12.2px;
  color: var(--rvs-accent);
  max-width: 140px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dbd-times {
  font-weight: 800;
  color: var(--rvs-text-muted);
}

.dbd-jumps {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: nowrap;
}
.dbd-jump-btn {
  background: transparent;
  border: 1.5px solid var(--rvs-border);
  color: var(--rvs-text-main);
  font-size: 11.8px;
  font-weight: 700;
  padding: 5px 9px;
  border-radius: 10px;
  cursor: pointer;
  white-space: nowrap;
}
.dbd-jump-btn:hover,
.dbd-jump-btn.active {
  background: var(--rvs-accent-soft);
  border-color: var(--rvs-accent);
  color: var(--rvs-accent);
}

.dbd-more-wrap {
  position: relative;
}
.dbd-more-pop {
  position: absolute;
  right: 0;
  bottom: calc(100% + 8px);
  width: 214px;
  background: var(--rvs-bg-panel);
  border: 1.5px solid var(--rvs-border-strong);
  border-radius: 12px;
  box-shadow: 0 12px 28px rgba(15, 23, 42, 0.18);
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.dbd-more-pop button {
  border: none;
  background: transparent;
  text-align: left;
  padding: 8px 10px;
  border-radius: 8px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--rvs-text-main);
  cursor: pointer;
}
.dbd-more-pop button:hover {
  background: var(--rvs-accent-soft);
  color: var(--rvs-accent);
}

.dbd-launch {
  display: flex;
  align-items: center;
  gap: 8px;
}
.dbd-rounds {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 12px;
  font-weight: 700;
  color: var(--rvs-text-muted);
}
.dbd-rounds input {
  width: 42px;
  padding: 4px 5px;
  border-radius: 8px;
  border: 1px solid var(--rvs-border-strong);
  text-align: center;
  font-weight: 700;
}
.dbd-pmu {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  font-weight: 700;
  color: var(--rvs-text-muted);
  cursor: pointer;
}
.dbd-run-btn {
  background: var(--rvs-accent);
  color: #ffffff;
  border: none;
  padding: 8px 16px;
  border-radius: 10px;
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.14s ease, transform 0.1s ease;
}
.dbd-run-btn:hover:not(:disabled) {
  background: var(--rvs-accent-hover);
  transform: translateY(-1px);
}
.dbd-run-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
</style>
