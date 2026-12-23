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

export type HubNodeKey = 'schemes' | 'victim' | 'cores'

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
  (e: 'edit-program-code', progKey?: string): void
  (e: 'inspect-core-code', coreId: number | 'gcc_opt'): void
  (e: 'jump-view', view: 'timing' | 'code_cfg' | 'topology' | 'charts' | 'cli'): void
  (e: 'jump-tab', tab: 'batch' | 'autotune' | 'multiboard' | 'analytics' | 'workbook'): void
  (e: 'enqueue-batch'): void
  (e: 'load-demo'): void
  (e: 'launch-run'): void
}>()

const schemeGalleryTab = ref<'featured' | 'saved'>('featured')
const victimGalleryTab = ref<'real' | 'synthetic'>('real')
const victimSearch = ref('')
const activeSelectedSchemeKey = ref<string>('hetero_triad')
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

interface FeaturedVisualScheme {
  key: string
  title: string
  badge: string
  recommended?: boolean
  hoverSummary: string
  detailDesc: string
  remark: string
}

const FEATURED_SCHEMES = computed<FeaturedVisualScheme[]>(() => [
  {
    key: 'hetero_triad',
    title: '多通道异构混合干扰',
    badge: '3核分流 · 推荐首选',
    recommended: true,
    hoverSummary: `CPU1 共享缓存写入 (${props.llcKb}K) + CPU2 DRAM 跨行冲突 (${twoLlc.value}K) + CPU3 TLB 跨页访问\n同时覆盖三类共享存储瓶颈，且避免单一内存队列过早堵死`,
    detailDesc: `3 颗干扰核分别向共享末级缓存 (${props.llcKb}KiB)、DRAM 存储体行缓冲 (8KiB 跨行) 与 TLB 页表缓存 (512 页) 施压，一次测试即可暴露多维共享存储敏感度。`,
    remark: '备注：跨通道异构防带宽饱和测试思路（参考 MuCoTest 方法）',
  },
  {
    key: 'single_llc',
    title: '单核共享缓存写入',
    badge: '单通道隔离 · LLC',
    hoverSummary: `仅开启 CPU1 对 ${props.llcKb}KiB 共享缓存连续写入，其余后台核静默休眠\n用于单独量化共享末级缓存容量替换与脏行写回对被测程序的影响`,
    detailDesc: `仅激活 1 颗干扰核按 64B 缓存行步长持续写入 1×LLC (${props.llcKb}KiB)，其余核心保持静默，纯净隔离共享末级缓存争用延时。`,
    remark: '备注：单通道独立隔离表征基线',
  },
  {
    key: 'dram_row_storm',
    title: 'DRAM 跨行访问冲突',
    badge: '全核满载 · 最坏耗时',
    hoverSummary: `3 颗后台核以 2×LLC (${twoLlc.value}K) 大工作集按 8KiB 步长跨行交替读写\n高频触发同存储体行预充电与重新激活，冲击实测最坏执行时间 (WCET)`,
    detailDesc: `全部后台干扰核穿透片上缓存，在同一 DRAM 存储体的不同物理行之间高频乒乓切换，测量受测任务在极端行冲突下的最坏耗时边界。`,
    remark: '备注：全核同构峰值压力测试思路（参考 PolyRhythm 方法）',
  },
  {
    key: 'tlb_page_walk',
    title: 'TLB 跨页表访问干扰',
    badge: '512~1024页 · 地址转换',
    hoverSummary: `以 4096B 页面步长跨越数百张物理内存页高频读写\n制造大量 TLB 缺失并激活硬件多级页表遍历争用`,
    detailDesc: `每步跳过整张 4KiB 页面触碰首条缓存行，击穿二阶 TLB 页表缓存容量并产生持续的 MMU 硬件页表遍历流量。`,
    remark: '备注：面向页表敏感型与稀疏跨页寻址任务的专项压测',
  },
  {
    key: 'duty_coherency',
    title: '75% 占空比与原子锁干扰',
    badge: '占空比可控 · 总线监听',
    hoverSummary: `CPU1 75% 占空比混合访存 + CPU2 多核原子锁一致性争用 + CPU3 留白\n可控带宽注入比例，精准观察未死锁区间的耦合减速拐点`,
    detailDesc: `以 75% 突发脉冲 + 25% 静默窗口控制共享带宽占用比例，叠加跨核共享缓存行原子锁监听广播，避免 100% 满载掩蔽细节。`,
    remark: '备注：单/多通道占空比耦合评估思路（参考 TIM 方法）',
  },
  {
    key: 'ptr_chase_tail',
    title: '随机链表指针长尾压测',
    badge: '抑制预取 · 10轮稳态',
    hoverSummary: `后台核运行随机单环链表指针解引用，彻底绕过硬件步长预取器\n自动采用 10 轮配对采样检验 P95 长尾延迟与置信区间收敛性`,
    detailDesc: `通过洗牌单环指针链使下一次访存地址严格依赖当前读取结果，硬件顺序预取完全失效，专门暴露缓存缺失队列与长尾抖动。`,
    remark: '备注：反预取随机访存与分位数稳态检验思路（参考 Slow & Steady 方法）',
  },
  {
    key: 'real_corun',
    title: '多核真实业务程序共跑',
    badge: '全核真实 C 程序',
    hoverSummary: `被测核与全部后台核心均运行真实嵌入式 C 程序（视差滑窗 + 稀疏图 + 日志拷贝 + 数据流）\n模拟真实车载/机器人多任务同板混部场景`,
    detailDesc: `将视觉感知、图遍历、数据库日志拷贝与传感器流合成四类真实嵌入式任务同时部署在 CPU 0~3 上，评估实际业务混部下的截止期余量。`,
    remark: '备注：支持在「逐核微调」中为每个核心自由更换任意真实程序',
  },
])

// 自动识别当前配置最匹配的方案卡片高亮状态
const detectedActiveSchemeKey = computed(() => {
  const act = props.interferers.filter((c) => c.enabled && c.core_id !== victimCid.value)
  if (act.length > 0 && act.every((c) => c.source_mode === 'real' || c.primitive === 'real_prog')) {
    return 'real_corun'
  }
  if (act.length === 1 && act[0].primitive === 'cache') return 'single_llc'
  if (act.length >= 2 && act.every((c) => c.primitive === 'row_buffer')) return 'dram_row_storm'
  if (act.length >= 1 && act.every((c) => c.primitive === 'tlb')) return 'tlb_page_walk'
  if (act.some((c) => c.primitive === 'tim_duty_mixer')) return 'duty_coherency'
  if (act.some((c) => c.primitive === 'ss_ptr_chase') && !act.some((c) => c.primitive === 'cache')) {
    return 'ptr_chase_tail'
  }
  const primSet = new Set(act.map((c) => c.primitive))
  if (primSet.has('cache') && primSet.has('row_buffer') && primSet.has('tlb')) {
    return 'hetero_triad'
  }
  return activeSelectedSchemeKey.value
})

const activeSchemeDisplayTitle = computed(() => {
  const found = FEATURED_SCHEMES.value.find((s) => s.key === detectedActiveSchemeKey.value)
  if (found) return found.title
  const act = props.interferers.filter((c) => c.enabled && c.core_id !== victimCid.value)
  if (act.length === 0) return '无干扰独立基线'
  return `${act.length}核自定义干扰`
})

function selectFeaturedScheme(key: string) {
  activeSelectedSchemeKey.value = key
  emit('apply-visual-scheme', key)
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
      short: en ? (PRIM_SHORT_CN[prim] || prim).slice(0, 4) : '空闲',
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

const SYNTHETIC_VICTIM_PROBES = [
  { key: 'ss_ptr_chase', name: '随机链表指针探针', badge: '缺失延迟敏感', desc: '单环随机指针解引用，绕过硬件顺序预取，直测缓存与主存访问延迟' },
  { key: 'cache', name: '共享缓存写入探针', badge: 'LLC 容量敏感', desc: '按 64B 步长循环读写工作集，精确测量共享末级缓存替换影响' },
  { key: 'row_buffer', name: 'DRAM 跨行延迟探针', badge: '行缓冲冲突敏感', desc: '按 8KiB 跨行步长交替访存，测量 DRAM 同存储体行激活争用' },
  { key: 'tlb', name: 'TLB 跨页访问探针', badge: '页表缓存敏感', desc: '按 4KiB 页面步长跳跃访问数百页，测量页表缓存替换与遍历延迟' },
  { key: 'memory', name: '主存连续带宽探针', badge: '总线带宽敏感', desc: '超 LLC 大工作集连续流式访存，测量片上内存控制器队列阻塞' },
  { key: 'asm_micro', name: '缓存行强制刷回探针', badge: '一致性刷回敏感', desc: 'ARM64 显式缓存清理失效指令序列，测量总线写回通路延迟' },
]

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
  <div class="duo-hub-stage">
    <!-- ==================== 节点 ①：中心方案示例图直选台（默认首屏） ==================== -->
    <section v-if="hubNode === 'schemes'" class="duo-center-container">
      <header class="duo-hero-head">
        <div>
          <h1>挑选多核干扰测试方案</h1>
          <p>点击中心示例图即可选定方案；可直接开始测试，也可通过下方选项按需换程序、改单核参数或跳转代码与拓扑</p>
        </div>
        <div class="duo-pill-tabs">
          <button
            type="button"
            :class="{ active: schemeGalleryTab === 'featured' }"
            @click="schemeGalleryTab = 'featured'"
          >
            推荐方案 ({{ FEATURED_SCHEMES.length }})
          </button>
          <button
            type="button"
            :class="{ active: schemeGalleryTab === 'saved' }"
            @click="schemeGalleryTab = 'saved'"
          >
            方案库 ({{ savedSchemes.length || schemeTotalCount }})
          </button>
          <button type="button" class="ghost-act" @click="emit('save-current-scheme')">
            + 保存当前方案
          </button>
        </div>
      </header>

      <!-- A: 推荐方案视觉示例图网格 -->
      <div v-if="schemeGalleryTab === 'featured'" class="duo-visual-grid">
        <article
          v-for="sc in FEATURED_SCHEMES"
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
          <!-- 卡片中心：Visio 工程级微架构争用框图（自动跟随网页当前配色方案） -->
          <div class="dsc-diagram-box">
            <VisioSchematics mode="scheme" :variant="sc.key" :llc-kb="llcKb" />
          </div>

          <!-- 卡片底部：仅保留清晰方案名 + 可选展开键 -->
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
            <span class="dsc-sub-pill">{{ sc.badge }}</span>

            <div v-if="expandedCardRemarks[`sc:${sc.key}`]" class="dsc-remark-box" @click.stop>
              <p>{{ sc.detailDesc }}</p>
              <small v-if="sc.remark">{{ sc.remark }}</small>
            </div>
          </div>
        </article>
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

    <!-- ==================== 节点 ②：中心被测程序示例图选择台（按需跳转） ==================== -->
    <section v-else-if="hubNode === 'victim'" class="duo-center-container">
      <header class="duo-hero-head">
        <div>
          <h1>选择被测核 (★CPU {{ victimCid }}) 程序</h1>
          <p>点击中心访存结构示例图即可切换被测任务；需要修改源码或打 @param 标签可一键跳至对照编辑器</p>
        </div>
        <div class="duo-pill-tabs">
          <button
            type="button"
            :class="{ active: victimGalleryTab === 'real' }"
            @click="victimGalleryTab = 'real'"
          >
            真实测试程序 ({{ cLibraryPrograms.length }})
          </button>
          <button
            type="button"
            :class="{ active: victimGalleryTab === 'synthetic' }"
            @click="victimGalleryTab = 'synthetic'"
          >
            合成硬件探针 ({{ SYNTHETIC_VICTIM_PROBES.length }})
          </button>
          <select
            :value="victim.compile_flags || '-O2'"
            class="duo-opt-sel"
            title="被测程序 GCC 编译优化等级"
            @change="emit('set-victim-opt', ($event.target as HTMLSelectElement).value)"
          >
            <option value="-O0">GCC -O0</option>
            <option value="-O2">GCC -O2</option>
            <option value="-O3">GCC -O3</option>
          </select>
          <button type="button" class="ghost-act" @click="emit('edit-program-code')">
            对照改源码 →
          </button>
        </div>
      </header>

      <div v-if="victimGalleryTab === 'real'" class="duo-search-row">
        <input
          v-model="victimSearch"
          type="text"
          class="duo-search-inp"
          placeholder="搜索被测程序名称、分类或敏感硬件资源（如：滑窗、图遍历、TLB、DRAM）..."
        />
        <button type="button" class="duo-pill-btn" @click="emit('update:hubNode', 'schemes')">
          ← 选好返回方案页
        </button>
      </div>

      <!-- 真实程序示例图卡片 -->
      <div v-if="victimGalleryTab === 'real'" class="duo-visual-grid">
        <article
          v-for="lp in filteredRealPrograms"
          :key="lp.key"
          class="duo-scheme-card compact"
          :class="{
            selected: isVictimProgramSelected(lp),
            expanded: !!expandedCardRemarks[`vp:${lp.key}`],
          }"
          :data-hover-tip="expandedCardRemarks[`vp:${lp.key}`] ? '' : `${lp.name}\n工作集 ${lp.working_set_kb}KiB · 影响资源: ${resolveProgramMeta(lp).sharedResources.join(' / ')}`"
          @mouseenter="hoveredCardKey = `vp:${lp.key}`"
          @mouseleave="hoveredCardKey = null"
          @click="emit('pick-victim-real', lp.key)"
        >
          <div class="dsc-diagram-box sm">
            <VisioSchematics
              mode="program"
              :variant="progVisualKind(lp.key)"
              :workset-kb="lp.working_set_kb"
            />
          </div>

          <div class="dsc-footer">
            <div class="dsc-title-row">
              <span class="dsc-check" :class="{ on: isVictimProgramSelected(lp) }">
                {{ isVictimProgramSelected(lp) ? '✓' : '' }}
              </span>
              <strong class="dsc-name">{{ lp.name.split(' ')[0] }}</strong>
              <button
                type="button"
                class="dsc-exp-btn"
                @click.stop="toggleRemark(`vp:${lp.key}`)"
              >
                {{ expandedCardRemarks[`vp:${lp.key}`] ? '▾' : '▸' }}
              </button>
            </div>
            <span class="dsc-sub-pill">
              {{ lp.working_set_kb }}KiB · {{ resolveProgramMeta(lp).sharedResources.slice(0, 2).join(' / ') }}
            </span>

            <div v-if="expandedCardRemarks[`vp:${lp.key}`]" class="dsc-remark-box" @click.stop>
              <p>{{ lp.description || lp.name }}</p>
              <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 6px">
                <small>{{ resolveProgramMeta(lp).author }} · {{ resolveProgramMeta(lp).progType }}</small>
                <button type="button" class="dsc-inline-link" @click="emit('edit-program-code', lp.key)">
                  编辑代码 →
                </button>
              </div>
            </div>
          </div>
        </article>
      </div>

      <!-- 合成微基准探针网格（同步配备 Visio 硬件探针框图） -->
      <div v-else class="duo-visual-grid">
        <article
          v-for="pb in SYNTHETIC_VICTIM_PROBES"
          :key="pb.key"
          class="duo-scheme-card compact"
          :class="{ selected: victimIsSynthetic && victim.kind === pb.key }"
          :data-hover-tip="pb.desc"
          @click="emit('pick-victim-synthetic', pb.key)"
        >
          <div class="dsc-diagram-box sm">
            <VisioSchematics mode="probe" :variant="pb.key" :workset-kb="llcKb" />
          </div>
          <div class="dsc-footer">
            <div class="dsc-title-row">
              <span class="dsc-check" :class="{ on: victimIsSynthetic && victim.kind === pb.key }">
                {{ victimIsSynthetic && victim.kind === pb.key ? '✓' : '' }}
              </span>
              <strong class="dsc-name">{{ pb.name }}</strong>
            </div>
            <span class="dsc-sub-pill">{{ pb.badge }}</span>
          </div>
        </article>
      </div>
    </section>

    <!-- ==================== 节点 ③：中心四核可视化微调面板（按需打开，平时不占视野） ==================== -->
    <section v-else class="duo-center-container">
      <header class="duo-hero-head">
        <div>
          <h1>逐核负载与访存参数微调</h1>
          <p>仅在需要单独调整某颗 CPU 核心的角色、工作集、步长或占空比时使用；改完可随时返回或直接开始测试</p>
        </div>
        <div class="duo-pill-tabs">
          <button type="button" @click="emit('apply-role-template', 'std_1v3i')">1被测+3干扰</button>
          <button type="button" @click="emit('apply-role-template', 'unsat_1v1i')">1+1单通道</button>
          <button type="button" @click="emit('apply-role-template', 'swap_v_i')">⇄ 角色互换</button>
          <button type="button" class="ghost-act" @click="emit('update:hubNode', 'schemes')">
            ← 返回方案示例图
          </button>
        </div>
      </header>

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

    <!-- ==================== 底部居中悬浮主控与自由跳转坞 ==================== -->
    <footer class="duo-bottom-dock">
      <div class="dbd-inner">
        <div class="dbd-summary">
          <button
            type="button"
            class="dbd-summary-chip"
            title="点击更换被测程序"
            @click="emit('update:hubNode', hubNode === 'victim' ? 'schemes' : 'victim')"
          >
            <span class="dbd-k">★C{{ victimCid }}</span>
            <strong>{{ victimTitle }}</strong>
          </button>
          <span class="dbd-times">×</span>
          <button
            type="button"
            class="dbd-summary-chip"
            title="点击切换干扰方案"
            @click="emit('update:hubNode', 'schemes')"
          >
            <strong>{{ activeSchemeDisplayTitle }}</strong>
          </button>
        </div>

        <!-- 按需修改与跳转选项 -->
        <div class="dbd-jumps">
          <button
            type="button"
            class="dbd-jump-btn"
            :class="{ active: hubNode === 'victim' }"
            @click="emit('update:hubNode', hubNode === 'victim' ? 'schemes' : 'victim')"
          >
            换被测程序
          </button>
          <button
            type="button"
            class="dbd-jump-btn"
            :class="{ active: hubNode === 'cores' }"
            @click="emit('update:hubNode', hubNode === 'cores' ? 'schemes' : 'cores')"
          >
            逐核改参数
          </button>
          <button type="button" class="dbd-jump-btn" @click="emit('jump-view', 'code_cfg')">
            代码与控制流
          </button>
          <button type="button" class="dbd-jump-btn" @click="emit('jump-view', 'topology')">
            共享存储拓扑
          </button>

          <div class="dbd-more-wrap">
            <button
              type="button"
              class="dbd-jump-btn"
              :class="{ active: jumpMenuOpen }"
              @click="jumpMenuOpen = !jumpMenuOpen"
            >
              更多跳转 {{ jumpMenuOpen ? '▾' : '▴' }}
            </button>
            <div v-if="jumpMenuOpen" class="dbd-more-pop" @mouseleave="jumpMenuOpen = false">
              <button type="button" @click="jumpMenuOpen = false; emit('jump-view', 'charts')">
                参数影响响应曲线 →
              </button>
              <button type="button" @click="jumpMenuOpen = false; emit('jump-view', 'cli')">
                开发板命令行与汇编 →
              </button>
              <button type="button" @click="jumpMenuOpen = false; emit('enqueue-batch'); emit('jump-tab', 'batch')">
                带当前方案去批量测试 →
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
  border: 1.5px solid var(--rvs-border);
  border-bottom-width: 3px;
  color: var(--rvs-text-main);
  font-size: 12.8px;
  font-weight: 700;
  padding: 7px 14px;
  border-radius: 12px;
  cursor: pointer;
  transition: all 0.14s ease;
}
.duo-pill-tabs button:hover,
.duo-opt-sel:hover {
  border-color: var(--rvs-accent-bright);
}
.duo-pill-tabs button.active {
  background: var(--rvs-accent-soft);
  border-color: var(--rvs-accent);
  color: var(--rvs-accent);
}
.duo-pill-tabs button.ghost-act {
  color: var(--rvs-accent);
  border-style: dashed;
  border-bottom-style: solid;
}

.duo-visual-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 18px;
}
@media (max-width: 1020px) {
  .duo-visual-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 680px) {
  .duo-visual-grid {
    grid-template-columns: 1fr;
  }
}

.duo-scheme-card {
  background: var(--rvs-bg-panel);
  border: 2px solid var(--rvs-border);
  border-bottom-width: 4px;
  border-radius: 16px;
  padding: 14px 14px 13px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 11px;
  transition: transform 0.13s ease, border-color 0.13s ease, box-shadow 0.13s ease;
}
.duo-scheme-card:hover {
  transform: translateY(-2px);
  border-color: var(--rvs-accent-mid);
  box-shadow: 0 8px 20px rgba(15, 92, 77, 0.08);
}
.duo-scheme-card.selected {
  border-color: var(--rvs-accent);
  background: linear-gradient(180deg, var(--rvs-bg-panel) 0%, var(--rvs-accent-soft) 100%);
  box-shadow: 0 8px 22px rgba(15, 92, 77, 0.12);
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
.dsc-sub-pill {
  align-self: flex-start;
  margin-left: 28px;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--rvs-text-muted);
  background: var(--rvs-bg-sub);
  padding: 2px 9px;
  border-radius: 999px;
}
.duo-scheme-card.selected .dsc-sub-pill {
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-accent-border);
  color: var(--rvs-accent);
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
  border: 2px solid var(--rvs-border-strong);
  border-bottom-width: 4px;
  border-radius: 16px;
  padding: 8px 14px;
  box-shadow: 0 10px 28px rgba(15, 45, 38, 0.12);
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
  background: var(--rvs-accent-bright, #14846e);
  color: #ffffff;
  border: none;
  border-bottom: 3px solid var(--rvs-accent, #0f5c4d);
  padding: 7px 14px;
  border-radius: 12px;
  font-size: 13px;
  font-weight: 800;
  cursor: pointer;
  white-space: nowrap;
  transition: filter 0.12s ease, transform 0.1s ease;
}
.dbd-run-btn:hover:not(:disabled) {
  filter: brightness(1.05);
  transform: translateY(-1px);
}
.dbd-run-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
</style>
