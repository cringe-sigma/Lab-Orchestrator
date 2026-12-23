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
import { resolveProgramMeta } from '../utils/programLibraryFilter'
import VisioSchematics from './VisioSchematics.vue'
import VictimCodeCfgDrawer from './VictimCodeCfgDrawer.vue'

export type HubNodeKey = 'rig' | 'victim' | 'cores' | 'schemes'

const props = defineProps<{
  hubNode: HubNodeKey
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
const activeSelectedSchemeKey = ref<string | null>(null)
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
    clearActiveScheme()
    return
  }
  activeSelectedSchemeKey.value = key
  emit('apply-visual-scheme', key)
}

function clearActiveScheme() {
  activeSelectedSchemeKey.value = null
  emit('clear-scheme')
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
  return list.filter((p) =>
    `${p.name} ${p.category} ${p.prog_type || ''} ${(p.shared_resources || []).join(' ')}`
      .toLowerCase()
      .includes(kw),
  )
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
    name: '共享缓存写入合成程序',
    badge: '64B 步长循环读写',
    resources: ['Shared LLC', '脏行回写'],
    desc: '按 64B 缓存行步长循环扫描可调工作集，可控测试共享末级缓存替换敏感度',
  },
  {
    key: 'row_buffer',
    name: 'DRAM 跨行冲突合成程序',
    badge: '≥8KiB 双区乒乓跨行',
    resources: ['DRAM 行缓冲', '主存控制器'],
    desc: '将缓冲区拆分为前后双半区交替读写，直测同存储体 DRAM 行激活与预充电惩罚',
  },
  {
    key: 'tlb',
    name: 'TLB 跨页表跳跃合成程序',
    badge: '4096B 跨物理页步进',
    resources: ['dTLB 页表', 'MMU 页表遍历'],
    desc: '固定以 4KiB 物理页步长跨数百页跳跃访存，直测页表缓存击穿与多级页表遍历延迟',
  },
  {
    key: 'ss_ptr_chase',
    name: '随机链表指针追逐合成程序',
    badge: '单环依赖解引用 · 反预取',
    resources: ['Shared LLC', '缓存缺失延迟'],
    desc: '前后访存存在严格指针数据依赖，彻底规避硬件顺序预取器，纯净测量各级存储真实延迟',
  },
  {
    key: 'memory',
    name: '主存连续带宽流合成程序',
    badge: '超 LLC 连续流式读写',
    resources: ['主存带宽', '片上总线'],
    desc: '以超末级缓存容量的大数组连续突发读写，测试内存控制器请求队列排队延迟',
  },
  {
    key: 'bus_coherency',
    name: '多核原子锁总线争用合成程序',
    badge: '原子读改写一致性请求',
    resources: ['总线一致性', 'Shared LLC'],
    desc: '高频执行跨核共享缓存行原子累加操作，测量片上一致性窥探仲裁延迟',
  },
  {
    key: 'tim_duty_mixer',
    name: '占空比受控混合访存合成程序',
    badge: '突发访存 + 静默周期可调',
    resources: ['主存带宽', 'DRAM 行缓冲'],
    desc: '按设定占空比交替执行跨行访存突发与空转留白，用于受控带宽比例下的实时响应测量',
  },
  {
    key: 'asm_micro',
    name: '缓存行强制刷回合成程序',
    badge: 'ARM64 dc civac + dsb',
    resources: ['总线一致性', '回写队列'],
    desc: '直接通过底层缓存清理失效指令将脏缓存行强制推向全局一致性点，测试确定性写回阻塞',
  },
]

const filteredSyntheticPrograms = computed(() => {
  const kw = victimSearch.value.trim().toLowerCase()
  if (!kw) return SYNTHETIC_VICTIM_PROBES
  return SYNTHETIC_VICTIM_PROBES.filter((pb) =>
    `${pb.name} ${pb.key} ${pb.badge} ${pb.desc} ${pb.resources.join(' ')} 合成`
      .toLowerCase()
      .includes(kw),
  )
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
  if (found.c_code) ic.custom_c_code = found.c_code
}
</script>

<template>
  <div class="duo-hub-stage" :class="{ 'is-rig-home': hubNode === 'rig' }">
    <!-- ==================== 默认中心首屏：非线性三模块就绪实验台（方案完全可选，随时一键开测） ==================== -->
    <section v-if="hubNode === 'rig'" class="duo-center-container rig-home">
      <header class="duo-hero-head">
        <div>
          <h1>实时多核干扰实验台</h1>
          <p>当前配置已就绪，可随时直接开始测试；下方三项无先后顺序限制，不选任何预设方案也可直接测单核基线或自由配核</p>
        </div>
        <div class="duo-pill-tabs">
          <button
            type="button"
            :class="{ active: activeInterfererList.length === 0 }"
            title="关闭全部后台干扰核，仅纯净测量被测程序单核执行时间与 BCET/WCET"
            @click="handleToggleSoloOrCorun('solo')"
          >
            纯单核基线 (0干扰)
          </button>
          <button
            type="button"
            :class="{ active: activeInterfererList.length > 0 }"
            title="开启后台核心并发注入共享资源干扰"
            @click="handleToggleSoloOrCorun('corun')"
          >
            多核并发压测 ({{ activeInterfererList.length || boardCores - 1 }}核)
          </button>
          <button type="button" class="ghost-act" @click="emit('save-current-scheme')">
            + 保存当前配置为方案
          </button>
        </div>
      </header>

      <!-- 三张并列平级的中心模块卡：1.被测任务  2.并发干扰(可0干扰)  3.快捷方案模板(完全可选) -->
      <div class="rig-cards-grid">
        <!-- 模块 A：被测任务（支持合成程序与真实测试程序） -->
        <article class="rig-facet-card" @click="openVictimSelector('all')">
          <div class="rfc-top">
            <span class="rfc-badge primary">★ CPU {{ victimCid }} · 被测任务</span>
            <div class="rfc-mini-seg" @click.stop>
              <button
                type="button"
                :class="{ on: victimIsSynthetic }"
                title="点击从合成程序列表中选择被测任务"
                @click="openVictimSelector('synthetic')"
              >
                合成程序
              </button>
              <button
                type="button"
                :class="{ on: !victimIsSynthetic }"
                title="点击从真实业务程序列表中选择被测任务"
                @click="openVictimSelector('real')"
              >
                真实程序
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
            <span>
              {{ victimIsSynthetic ? '合成程序' : '真实程序' }} · 工作集 {{ victim.working_set_kb }} KiB ·
              <template v-if="victimIsSynthetic">步长 {{ victim.stride_bytes || 64 }} B</template>
              <template v-else>每轮 {{ victim.iterations }} 次迭代</template>
              · GCC {{ victim.compile_flags || '-O2' }}
            </span>
          </div>
          <div class="rfc-actions" @click.stop>
            <button type="button" class="rfc-link-btn" @click="openVictimSelector('all')">
              选合成 / 真实程序 →
            </button>
            <button type="button" class="rfc-sub-btn" @click="emit('jump-view', 'code_cfg')">
              源码与控制流
            </button>
          </div>
        </article>

        <!-- 模块 B：并发干扰（支持 0 干扰单核基线 或 自由逐核配置） -->
        <article class="rig-facet-card" @click="emit('update:hubNode', 'cores')">
          <div class="rfc-top">
            <span class="rfc-badge" :class="{ primary: activeInterfererList.length > 0 }">
              并发干扰 (CPU 1~{{ boardCores - 1 }})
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
            <span>
              {{
                activeInterfererList.length === 0
                  ? '后台核全部休眠，仅测量被测程序独立运行耗时'
                  : '点击可自由修改各核干扰类型（缓存 / 主存 / TLB）与步长'
              }}
            </span>
          </div>
          <div class="rfc-actions" @click.stop>
            <button type="button" class="rfc-link-btn" @click="emit('update:hubNode', 'cores')">
              自由配置各核负载 →
            </button>
            <button type="button" class="rfc-sub-btn" @click="emit('jump-view', 'topology')">
              共享存储拓扑
            </button>
          </div>
        </article>

        <!-- 模块 C：测试方案模板（明确标注为可选快捷项，可随时取消） -->
        <article
          class="rig-facet-card"
          :class="{ 'scheme-applied': Boolean(activeSelectedSchemeKey) }"
          @click="emit('update:hubNode', 'schemes')"
        >
          <div class="rfc-top">
            <span class="rfc-badge" :class="{ primary: Boolean(activeSelectedSchemeKey) }">
              {{ activeSelectedSchemeKey ? '已套用方案模板' : '测试方案模板（可选）' }}
            </span>
            <button
              v-if="activeSelectedSchemeKey"
              type="button"
              class="rfc-clear-btn"
              title="取消套用方案，恢复自由配置"
              @click.stop="clearActiveScheme"
            >
              ✕ 取消方案
            </button>
            <span v-else class="rfc-meta">非必选</span>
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
              {{ activeSelectedSchemeKey ? activeSchemeDisplayTitle : '未套用预设方案（自由测试）' }}
            </strong>
            <span>
              {{
                activeSchemeObj
                  ? activeSchemeObj.badge
                  : `直接测试即可；需要逐通道排查或核数递增时可从方案库 (${totalLibraryCount}) 套用`
              }}
            </span>
          </div>
          <div class="rfc-actions" @click.stop>
            <button type="button" class="rfc-link-btn" @click="emit('update:hubNode', 'schemes')">
              {{ activeSelectedSchemeKey ? '切换或取消方案 →' : `浏览可选方案库 (${totalLibraryCount}) →` }}
            </button>
          </div>
        </article>
      </div>

      <!-- 居中主启动栏（紧随三张核心卡片下方，视线集中、无需跨屏寻找） -->
      <div class="rig-launch-panel">
        <div class="rlp-left">
          <span class="rlp-tag">当前就绪</span>
          <strong>★CPU{{ victimCid }} {{ victimTitle }}</strong>
          <span class="dbd-times">×</span>
          <strong>{{ activeSelectedSchemeKey ? activeSchemeDisplayTitle : liveInterfererSummary }}</strong>
        </div>

        <div class="rlp-right">
          <label class="dbd-rounds" title="配对重复测量轮次 (3~20轮)">
            <span>采样</span>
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
            <span>采集 PMU</span>
          </label>
          <button
            v-if="activeSchemeObj?.stepCount"
            type="button"
            class="dbd-run-btn"
            @click="emit('launch-sequence-scheme', activeSchemeObj.key)"
          >
            ▶ 按方案顺序执行 ({{ activeSchemeObj.stepCount }}步)
          </button>
          <button
            v-else
            type="button"
            class="dbd-run-btn"
            :disabled="launching || !board"
            @click="emit('launch-run')"
          >
            {{
              launching
                ? '实板测试中...'
                : activeInterfererList.length === 0
                  ? '▶ 开始单核基线实测'
                  : '▶ 开始实板测试'
            }}
          </button>
        </div>
      </div>

      <!-- 其它分析与批量工具：平铺轻量快捷入口，按需自由直达 -->
      <div class="rig-quick-jumps">
        <span class="rqj-lbl">按需直达工具：</span>
        <button type="button" @click="emit('jump-view', 'code_cfg')">代码与汇编控制流</button>
        <button type="button" @click="emit('jump-view', 'topology')">共享存储拓扑与 PMU</button>
        <button type="button" @click="emit('jump-view', 'charts')">参数影响规律</button>
        <button type="button" @click="emit('jump-view', 'cli')">板端命令行</button>
        <button type="button" @click="emit('enqueue-batch'); emit('jump-tab', 'batch')">送入批量测试</button>
        <button type="button" @click="emit('jump-tab', 'autotune')">最坏干扰自动搜索</button>
        <button type="button" @click="emit('load-demo')">查看实测参考结果</button>
      </div>
    </section>

    <!-- ==================== 并列选配页：可选测试方案库（随时可套用，也随时可点「不使用方案」退出） ==================== -->
    <section v-else-if="hubNode === 'schemes'" class="duo-center-container">
      <header class="duo-hero-head">
        <div>
          <h1>可选测试方案库（非必选快捷模板）</h1>
          <p>不想手动配置或多步排查时可一键套用方案；再次点击已选卡片或点「不使用方案」即可恢复自由配置</p>
        </div>
        <div class="duo-pill-tabs">
          <button
            type="button"
            :class="{ active: activeSelectedSchemeKey === null }"
            title="不套用任何固定方案模板，按自己的单核/多核配置自由测试"
            @click="clearActiveScheme"
          >
            {{ activeSelectedSchemeKey === null ? '✓ 当前未用方案 (自由模式)' : '✕ 不使用方案' }}
          </button>
          <button
            type="button"
            :class="{ active: schemeGalleryTab === 'recommended' }"
            title="从方案总库中精选的 4 套最高频常用方案（推荐方案 ⊂ 全部方案库）"
            @click="schemeGalleryTab = 'recommended'"
          >
            推荐方案 ({{ recommendedSchemes.length }})
          </button>
          <button
            type="button"
            :class="{ active: schemeGalleryTab === 'all' }"
            title="方案总库全集：包含全部 7 套系统内置标准方案 + 用户保存与团队共享方案"
            @click="schemeGalleryTab = 'all'"
          >
            全部方案库 ({{ totalLibraryCount }})
          </button>
          <button
            type="button"
            :class="{ active: schemeGalleryTab === 'custom' }"
            title="仅查看自己保存或团队成员共享的自定义方案"
            @click="schemeGalleryTab = 'custom'"
          >
            自定义与共享 ({{ customSchemeCount }})
          </button>
          <button type="button" class="ghost-act" @click="emit('update:hubNode', 'rig')">
            ← 返回实验台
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
            @click="activeSelectedSchemeKey = `saved:${sc.id}`; emit('apply-saved-scheme', sc)"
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
              :class="{ expanded: !!expandedCardRemarks[`sv:${sc.id}`] }"
              :data-hover-tip="expandedCardRemarks[`sv:${sc.id}`] ? '' : `${sc.summary_line}\n${sc.description || ''}`"
              @mouseenter="hoveredCardKey = `sv:${sc.id}`"
              @mouseleave="hoveredCardKey = null"
              @click="emit('apply-saved-scheme', sc)"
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

    <!-- ==================== 并列选配页：选择被测核程序（简洁列表 + 按需展开论文代码块与控制流结构图） ==================== -->
    <section v-else-if="hubNode === 'victim'" class="duo-center-container">
      <header class="duo-hero-head">
        <div>
          <h1>选择被测核 (★CPU {{ victimCid }}) 程序</h1>
          <p>可选合成程序（微基准控制变量）或真实业务程序；点击行即可选中，点右侧「代码结构图 ▸」按需展开论文级代码块与循环控制流图</p>
        </div>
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
            合成程序 ({{ SYNTHETIC_VICTIM_PROBES.length }})
          </button>
          <button
            type="button"
            :class="{ active: victimGalleryTab === 'real' }"
            @click="victimGalleryTab = 'real'"
          >
            真实程序 ({{ cLibraryPrograms.length }})
          </button>
          <select
            :value="victim.compile_flags || '-O2'"
            class="duo-opt-sel"
            title="被测程序 GCC 编译优化等级"
            @change="emit('set-victim-opt', ($event.target as HTMLSelectElement).value)"
          >
            <option value="-O0">GCC -O0</option>
            <option value="-O1">GCC -O1</option>
            <option value="-O2">GCC -O2</option>
            <option value="-O3">GCC -O3</option>
          </select>
          <button type="button" class="ghost-act" @click="emit('update:hubNode', 'rig')">
            ← 返回实验台
          </button>
        </div>
      </header>

      <div class="duo-search-row">
        <input
          v-model="victimSearch"
          type="text"
          class="duo-search-inp"
          placeholder="搜索合成程序或真实程序名称、访存特征、敏感硬件资源（如：合成、跨行、TLB、指针、滑窗、图遍历）..."
        />
        <button type="button" class="duo-pill-btn" @click="emit('edit-program-code')">
          对照编辑源码 →
        </button>
      </div>

      <!-- 简洁统一列表：不预铺大图，点击行选中，按需展开论文级代码块 + Fig.1 控制流与缓存块复用结构图 -->
      <div class="victim-list-wrap">
        <!-- 分组一：合成程序列表 (8项微基准受控程序) -->
        <div
          v-if="(victimGalleryTab === 'all' || victimGalleryTab === 'synthetic') && filteredSyntheticPrograms.length > 0"
          class="vlist-group"
        >
          <div class="vlist-group-hd">
            <strong>合成程序（受控微基准 · {{ filteredSyntheticPrograms.length }} 项）</strong>
            <span>单变量精准控制工作集、步长与读写方式，适合定性/定量剥离单类共享资源延迟</span>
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
              @mouseenter="hoveredCardKey = `syn:${pb.key}`"
              @mouseleave="hoveredCardKey = null"
            >
              <div class="vli-main-row" @click="emit('pick-victim-synthetic', pb.key)">
                <span class="dsc-check" :class="{ on: isSyntheticItemSelected(pb.key) }">
                  {{ isSyntheticItemSelected(pb.key) ? '✓' : '' }}
                </span>

                <div class="vli-title-col">
                  <div class="vli-name-line">
                    <strong class="vli-name">{{ pb.name }}</strong>
                    <span class="vli-kind-tag synth">合成程序</span>
                    <span class="vli-spec-pill">
                      {{
                        isSyntheticItemSelected(pb.key)
                          ? `${victim.working_set_kb} KiB · 步长 ${victim.stride_bytes || 64}B`
                          : `默认 ${syntheticDefaultSpec(pb.key).wsDefault} KiB · 步长 ${syntheticDefaultSpec(pb.key).strideDefault}B`
                      }}
                    </span>
                  </div>
                  <span class="vli-desc">{{ pb.desc }}</span>
                </div>

                <div class="vli-res-col">
                  <span v-for="res in pb.resources" :key="res" class="vli-res-chip">{{ res }}</span>
                </div>

                <div class="vli-act-col" @click.stop>
                  <button
                    type="button"
                    class="vli-cfg-btn"
                    :class="{ open: !!expandedCardRemarks[`syn:${pb.key}`] }"
                    title="展开或收起论文级 C 代码块与循环控制流结构图 (Alt+E)"
                    @click="toggleRemark(`syn:${pb.key}`)"
                  >
                    {{ expandedCardRemarks[`syn:${pb.key}`] ? '收起结构图 ▾' : '代码结构图 ▸' }}
                  </button>
                  <button
                    type="button"
                    class="vli-edit-btn"
                    title="将该合成程序载入被测核并打开源码编辑器自定义修改"
                    @click="emit('pick-victim-synthetic', pb.key); emit('inspect-core-code', victimCid)"
                  >
                    改代码
                  </button>
                </div>
              </div>

              <!-- 按需展开：论文级带 U_x / b_i 标注代码块 + Fig. 1 控制流与数据块复用结构图 -->
              <VictimCodeCfgDrawer
                v-if="expandedCardRemarks[`syn:${pb.key}`]"
                :uid-key="`syn-${pb.key}`"
                :program-title="pb.name"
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

        <!-- 分组二：真实测试程序列表 (业务算法与基准库) -->
        <div
          v-if="(victimGalleryTab === 'all' || victimGalleryTab === 'real') && filteredRealPrograms.length > 0"
          class="vlist-group"
        >
          <div class="vlist-group-hd">
            <strong>真实测试程序（业务与算法基准库 · {{ filteredRealPrograms.length }} 项）</strong>
            <span>包含图像滑窗、矩阵运算、图遍历、页表散列等真实 C 程序，支持 @param 标签扩展参数</span>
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
              @mouseenter="hoveredCardKey = `vp:${lp.key}`"
              @mouseleave="hoveredCardKey = null"
            >
              <div class="vli-main-row" @click="emit('pick-victim-real', lp.key)">
                <span class="dsc-check" :class="{ on: isVictimProgramSelected(lp) }">
                  {{ isVictimProgramSelected(lp) ? '✓' : '' }}
                </span>

                <div class="vli-title-col">
                  <div class="vli-name-line">
                    <strong class="vli-name">{{ lp.name.split(' ')[0] }}</strong>
                    <span class="vli-kind-tag real">真实程序</span>
                    <span class="vli-spec-pill">
                      {{ lp.working_set_kb }} KiB · {{ lp.default_iters || 4 }} 次迭代
                    </span>
                    <span v-if="lp.compat?.run_status === 'verified'" class="vli-verified-tag">
                      ✓ 已实板验证
                    </span>
                  </div>
                  <span class="vli-desc">{{ lp.description || lp.name }}</span>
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
                    title="展开或收起论文级 C 代码块与循环控制流结构图 (Alt+E)"
                    @click="toggleRemark(`vp:${lp.key}`)"
                  >
                    {{ expandedCardRemarks[`vp:${lp.key}`] ? '收起结构图 ▾' : '代码结构图 ▸' }}
                  </button>
                  <button
                    type="button"
                    class="vli-edit-btn"
                    title="打开左右对照源码编辑器修改此程序或添加 @param 参数标签"
                    @click="emit('edit-program-code', lp.key)"
                  >
                    改代码
                  </button>
                </div>
              </div>

              <!-- 按需展开：真实 C 程序的论文级代码块 + Fig. 1 控制流与缓存块复用结构图 -->
              <VictimCodeCfgDrawer
                v-if="expandedCardRemarks[`vp:${lp.key}`]"
                :uid-key="`real-${lp.key}`"
                :program-title="lp.name.split(' ')[0]"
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

    <!-- ==================== 节点 ③：干扰负载选择与逐核参数微调（TLB跨页/缓存写入/DRAM跨行等具体干扰负载归口于此） ==================== -->
    <section v-else class="duo-center-container">
      <header class="duo-hero-head">
        <div>
          <h1>选择具体干扰负载与逐核参数</h1>
          <p>在这里指定干扰核具体注入哪类共享资源负载（如缓存写入、DRAM 跨行、TLB 跨页表访问）及各核参数</p>
        </div>
        <div class="duo-pill-tabs">
          <button type="button" @click="handleToggleSoloOrCorun('solo')">无干扰单核基线</button>
          <button type="button" @click="emit('apply-role-template', 'std_1v3i')">1被测+3干扰</button>
          <button type="button" @click="emit('apply-role-template', 'unsat_1v1i')">1+1单核干扰</button>
          <button type="button" @click="emit('apply-role-template', 'swap_v_i')">⇄ 角色互换</button>
          <button type="button" class="ghost-act" @click="emit('update:hubNode', 'rig')">
            ← 返回实验台
          </button>
        </div>
      </header>

      <!-- 一键切换具体干扰负载类型（原先误放在方案层的具体硬件干扰项归口到这里） -->
      <div class="duo-quick-rulers">
        <div class="dqr-group">
          <span>一键设干扰负载</span>
          <button
            v-for="wp in [
              { key: 'cache', label: '共享缓存写入' },
              { key: 'memory', label: '主存连续带宽' },
              { key: 'row_buffer', label: 'DRAM 跨行冲突' },
              { key: 'tlb', label: 'TLB 跨页表访问' },
              { key: 'ss_ptr_chase', label: '随机链表指针' },
              { key: 'bus_coherency', label: '原子锁总线争用' },
            ]"
            :key="wp.key"
            type="button"
            @click="emit('inject-workload-prim', wp.key)"
          >
            {{ wp.label }}
          </button>
        </div>
      </div>

      <!-- 快捷全局干扰强度标尺 -->
      <div class="duo-quick-rulers">
        <div class="dqr-group">
          <span>干扰工作集</span>
          <button type="button" @click="emit('apply-param-scale', { param: 'ws', value: halfLlc })">0.5×LLC ({{ halfLlc }}K)</button>
          <button type="button" @click="emit('apply-param-scale', { param: 'ws', value: llcKb })">★1×LLC ({{ llcKb }}K)</button>
          <button type="button" @click="emit('apply-param-scale', { param: 'ws', value: twoLlc })">★2×LLC ({{ twoLlc }}K)</button>
        </div>
        <div class="dqr-group">
          <span>步长</span>
          <button type="button" @click="emit('apply-param-scale', { param: 'stride', value: 64 })">64B 缓存行</button>
          <button type="button" @click="emit('apply-param-scale', { param: 'stride', value: 4096 })">4KB 跨页</button>
          <button type="button" @click="emit('apply-param-scale', { param: 'stride', value: 8192 })">8KB 跨DRAM行</button>
        </div>
        <div class="dqr-group">
          <span>占空比</span>
          <button type="button" @click="emit('apply-param-scale', { param: 'duty', value: 50 })">50%</button>
          <button type="button" @click="emit('apply-param-scale', { param: 'duty', value: 75 })">75%</button>
          <button type="button" @click="emit('apply-param-scale', { param: 'duty', value: 100 })">100%</button>
        </div>
      </div>

      <!-- 居中的四核芯片可视化卡片网格 -->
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
              代码/控制流 →
            </button>
          </div>

          <!-- A: 被测核表单 -->
          <div v-if="cid === victimCid" class="dcc-body">
            <div class="dcc-row">
              <span>当前被测负载</span>
              <strong>{{ victimTitle }}</strong>
              <button type="button" class="dsc-inline-link" @click="emit('update:hubNode', 'victim')">
                更换程序 →
              </button>
            </div>
            <div class="dcc-inputs">
              <label>
                <span>工作集 (KiB)</span>
                <input v-model.number="victim.working_set_kb" type="number" min="32" max="32768" step="64" />
              </label>
              <label>
                <span>单轮迭代</span>
                <input v-model.number="victim.iterations" type="number" min="1" max="500" step="1" />
              </label>
              <label>
                <span>GCC 优化</span>
                <select v-model="victim.compile_flags">
                  <option value="-O0">-O0</option>
                  <option value="-O1">-O1</option>
                  <option value="-O2">-O2</option>
                  <option value="-O3">-O3</option>
                </select>
              </label>
            </div>
          </div>

          <!-- B: 干扰核表单 -->
          <div v-else-if="getCoreInterferer(cid)?.enabled" class="dcc-body">
            <div class="dcc-mode-bar">
              <button
                type="button"
                :class="{ active: !isCoreRealMode(getCoreInterferer(cid)) }"
                @click="emit('set-core-source-mode', { coreId: cid, sourceMode: 'synthetic' })"
              >
                内置干扰程序
              </button>
              <button
                type="button"
                :class="{ active: isCoreRealMode(getCoreInterferer(cid)) }"
                @click="emit('set-core-source-mode', { coreId: cid, sourceMode: 'real' })"
              >
                真实测试程序共跑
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
                  <input v-model.number="getCoreInterferer(cid)!.working_set_kb" type="number" min="32" max="16384" step="64" />
                </label>
                <label>
                  <span>步长(B)</span>
                  <input v-model.number="getCoreInterferer(cid)!.stride_bytes" type="number" min="64" max="32768" step="64" />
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
                  <input v-model.number="getCoreInterferer(cid)!.duty_pct" type="number" min="10" max="100" step="5" />
                </label>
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
                  <span>共跑缓冲区 (KiB)</span>
                  <input v-model.number="getCoreInterferer(cid)!.working_set_kb" type="number" min="64" max="16384" step="64" />
                </label>
              </div>
            </template>
          </div>

          <div v-else class="dcc-idle-msg">
            当前核心保持休眠静默，不注入共享存储流量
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
  flex-direction: column;
  gap: 4px;
  flex: 1;
}
.rfc-body strong {
  font-size: 14.8px;
  font-weight: 800;
  color: var(--rvs-text-main);
}
.rfc-body span {
  font-size: 12px;
  color: var(--rvs-text-muted);
  line-height: 1.45;
}
.rfc-actions {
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
  gap: 12px;
  flex-wrap: wrap;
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
  padding: 10px 14px;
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
.vli-title-col {
  flex: 1;
  min-width: 220px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.vli-name-line {
  display: flex;
  align-items: center;
  gap: 7px;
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

/* 节点 3：四核可视化微调卡片 */
.duo-quick-rulers {
  background: var(--rvs-bg-panel);
  border: 1.5px solid var(--rvs-border);
  border-radius: 14px;
  padding: 10px 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.dqr-group {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.dqr-group span {
  font-size: 12px;
  font-weight: 700;
  color: var(--rvs-text-muted);
  margin-right: 2px;
}
.dqr-group button {
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  border-radius: 8px;
  padding: 4px 10px;
  font-size: 12px;
  font-weight: 700;
  color: var(--rvs-text-main);
  cursor: pointer;
}
.dqr-group button:hover {
  border-color: var(--rvs-accent);
  color: var(--rvs-accent);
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
.dcc-inputs input,
.dcc-inputs select {
  padding: 6px 8px;
  border-radius: 8px;
  border: 1px solid var(--rvs-border-strong);
  font-size: 12.5px;
  font-weight: 700;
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
