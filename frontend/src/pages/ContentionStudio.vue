<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import AutoTunePanel from '../components/AutoTunePanel.vue'
import BatchRunnerPanel from '../components/BatchRunnerPanel.vue'
import DataWorkbookPanel from '../components/DataWorkbookPanel.vue'
import MultiChartGallery from '../components/MultiChartGallery.vue'
import PaperAnalyticsPanel from '../components/PaperAnalyticsPanel.vue'
import PmuResourceDiagram from '../components/PmuResourceDiagram.vue'
import InterferenceCodeVisualizer from '../components/InterferenceCodeVisualizer.vue'
import HighlightedCodePane from '../components/HighlightedCodePane.vue'
import LinuxCliConsole from '../components/LinuxCliConsole.vue'
import {
  boardApi,
  contentionApi,
  type BoardData,
  type CoreInterfererSpec,
  type VictimWorkloadSpec,
  type ContentionRunData,
  type ContentionPreset,
  type PmuResourceTopology,
  type BatchQueuedConfig,
  type DataLedgerRow,
} from '../api/client'

const route = useRoute()
type StudioTabKey = 'manual' | 'batch' | 'autotune' | 'analytics' | 'workbook' | 'cli'
function resolveTabFromQuery(q: unknown): StudioTabKey {
  if (q === 'batch') return 'batch'
  if (q === 'autotune') return 'autotune'
  if (q === 'analytics') return 'analytics'
  if (q === 'workbook') return 'workbook'
  if (q === 'cli') return 'cli'
  return 'manual'
}
const studioTab = ref<StudioTabKey>(
  resolveTabFromQuery(route.query.tab),
)
watch(
  () => route.query.tab,
  (q) => {
    if (q) studioTab.value = resolveTabFromQuery(q)
  },
)
const batchQueue = ref<BatchQueuedConfig[]>([])
const selectedAutoTuneMode = ref<string>('mucotest_suite')
const manualChartMode = ref<'standard' | 'gallery'>('standard')
const singleRoundSubChart = ref<'trace' | 'ecdf' | 'box'>('trace')
const collectPmu = ref(false)
const appliedTuneToast = ref('')

const boards = ref<BoardData[]>([])
const selectedBoardId = ref<number>(0)
const runName = ref('RPi4 三核异构共享存储争用实测')
const rounds = ref<number>(6)

// 目录与自适应预设
const primitives = ref<Array<{ key: string; label: string; color: string; target_hw: string; desc: string }>>([])
const victimTemplates = ref<Array<{ key: string; label: string; default_kb: number; default_iters: number; channels: string[] }>>([])
const presets = ref<ContentionPreset[]>([])

// Core 0 被测程序配置
const victim = ref<VictimWorkloadSpec>({
  kind: 'sliding_window_2d',
  working_set_kb: 1024,
  iterations: 4,
  custom_c_code: `/* vbuf: 已对齐内存指针, vlen: 字节长度, checksum: 防止编译器死代码消除 */
for (size_t i = 0; i + 64 < vlen; i += 64) {
    vbuf[i] = (uint8_t)(vbuf[i] + vbuf[i + 32] + 1);
    checksum += vbuf[i];
}`,
  shell_command: '',
})

// Core 1..N-1 后台干扰核配置
const interferers = ref<CoreInterfererSpec[]>([])

// 完整 C11 源码 / ARM64 汇编左右对照预览与内嵌 Linux CLI 抽屉开关
const showCodeDrawer = ref(false)
const codeDrawerMode = ref<'c_asm' | 'c_diff'>('c_asm')
const showInlineCli = ref(false)
const generatedBaselineCode = ref('')
const previewCode = ref('')
const asmPreviewCode = ref('')
const asmArchLabel = ref('ARMv8-A AArch64 (Cortex-A72 -O2)')
const asmLiveOnBoard = ref(false)
const useCustomFullSource = ref(false)
const loadingCode = ref(false)
const loadingAsm = ref(false)

// 各干扰核与被测核的可展开代码机理直观图示开关 (默认展开 Core 1 便于直观查看)
const expandedCoreVisuals = ref<Record<number, boolean>>({ 1: true })
const showPrimitiveAtlas = ref(false)
const atlasPrimitiveKey = ref<string>('cache')

const atlasPrimList = [
  { key: 'cache', label: 'Cache 写驱逐', wsMult: 1, stride: 64, mode: 'write', duty: 100 },
  { key: 'memory', label: 'Memory 带宽流', wsMult: 2, stride: 64, mode: 'write', duty: 100 },
  { key: 'row_buffer', label: '双数组跨行冲突', wsMult: 2, stride: 8192, mode: 'random', duty: 100 },
  { key: 'tlb', label: 'TLB 页表驱逐', wsMult: 2, stride: 4096, mode: 'read_write', duty: 100 },
  { key: 'ss_ptr_chase', label: '反预取指针追踪', wsMult: 1, stride: 64, mode: 'random', duty: 100 },
  { key: 'bus_coherency', label: '一致性总线锁', wsMult: 1, stride: 64, mode: 'read_write', duty: 100 },
  { key: 'tim_duty_mixer', label: '占空比通道混合器', wsMult: 2, stride: 64, mode: 'write', duty: 75 },
  { key: 'asm_micro', label: 'ASM 内联汇编直驱', wsMult: 1, stride: 64, mode: 'write', duty: 100 },
  { key: 'custom_c', label: '自定义 C 解析', wsMult: 1, stride: 64, mode: 'write', duty: 100 },
]

function toggleCoreVisual(coreId: number) {
  expandedCoreVisuals.value[coreId] = !expandedCoreVisuals.value[coreId]
}

function openAtlasForPrimitive(pKey: string) {
  atlasPrimitiveKey.value = pKey
  showPrimitiveAtlas.value = true
}

// 被测程序与逐核干扰函数的左右对照参考模板
const victimRefKey = ref<'sliding' | 'ptr' | 'stream'>('sliding')
const victimRefMap: Record<string, { title: string; code: string }> = {
  sliding: {
    title: '标准 2D 滑动窗口局部复用基准',
    code: `/* vbuf: 已对齐内存指针, vlen: 字节长度, checksum: 防死代码消除 */
for (size_t i = 0; i + 64 < vlen; i += 64) {
    vbuf[i] = (uint8_t)(vbuf[i] + vbuf[i + 32] + 1);
    checksum += vbuf[i];
}`,
  },
  ptr: {
    title: '跨缓存行间接寻址延迟探针',
    code: `/* 模拟稀疏指针跳跃访存 */
size_t slots = vlen / 64;
for (size_t s = 0; s < slots; ++s) {
    size_t off = ((s * 7919u) % slots) * 64;
    checksum += vbuf[off];
}`,
  },
  stream: {
    title: '连续大块顺序流读写探针',
    code: `/* 模拟连续带宽敏感读写流 */
for (size_t i = 0; i + 128 < vlen; i += 64) {
    vbuf[i] = (uint8_t)(vbuf[i + 64] * 3u + 1u);
    checksum += vbuf[i];
}`,
  },
}

const interfererRefKey = ref<'cache_w' | 'dual_row' | 'ptr_ring' | 'page_walk' | 'asm_civac' | 'asm_llsc'>('cache_w')
const interfererRefMap: Record<string, { title: string; code: string }> = {
  cache_w: {
    title: '缓存行连续脏写驱逐模板',
    code: `/* buf: 该核独占缓冲区, len: 字节数, sink: 防优化累加器 */
for (size_t i = 0; i < len; i += 64) {
    buf[i] = (uint8_t)(buf[i] + 1);
    sink += buf[i];
}`,
  },
  dual_row: {
    title: '双数组同 Bank 跨行交换模板',
    code: `/* 前后半区双数组跨行交换改写，触发高频行预充电 */
size_t half = len / 2;
for (size_t off = 0; off + 64 < half; off += 8192) {
    uint8_t tmp = buf[off];
    buf[off] = (uint8_t)(buf[half + off] + 1u);
    buf[half + off] = tmp;
    sink += tmp;
}`,
  },
  ptr_ring: {
    title: '反预取伪随机跨集读写模板',
    code: `/* 伪随机跨步跳跃，规避硬件步长预取器 */
uint32_t r = 0x9E3779B9u;
size_t slots = len / 64;
for (size_t s = 0; s < 2048 && slots > 1; ++s) {
    r ^= r << 13; r ^= r >> 17; r ^= r << 5;
    size_t idx = (r % slots) * 64;
    buf[idx] ^= 0x5Au;
    sink += buf[idx];
}`,
  },
  page_walk: {
    title: '4KiB 跨物理页页表压力模板',
    code: `/* 跨越数百物理页触发高频页表遍历 */
for (size_t off = 0; off + 64 < len; off += 4096) {
    buf[off] ^= 0x3Cu;
    sink += buf[off];
}`,
  },
  asm_civac: {
    title: '[ARM64 ASM] dc civac + dsb ish 强制 PoC 回写',
    code: `/* [PARAM] 步长 64B 置脏后直接发射 ARMv8 dc civac 刷出至全局一致性点 */
for (size_t off = 0; off + 64 <= len; off += 64) {
    uint8_t *ptr = buf + off;
#if defined(__aarch64__)
    uint64_t val = sink + 1ULL;
    __asm__ volatile("str %0, [%1]\\n\\tdc civac, %1\\n\\tdsb ish" : : "r"(val), "r"(ptr) : "memory");
    sink = val;
#else
    __atomic_fetch_add((uint64_t *)ptr, 1ULL, __ATOMIC_SEQ_CST);
#endif
}`,
  },
  asm_llsc: {
    title: '[ARM64 ASM] ldaxr / stlxr 独占监视器总线争用',
    code: `/* [PARAM] ARMv8 LL/SC 独占加载-存储循环，压测窥探过滤器与 bus1 仲裁 */
for (size_t s = 0; s < 512; ++s) {
#if defined(__aarch64__)
    uint64_t tmp_v = 0; uint32_t st_ok = 0;
    __asm__ volatile("1:\\n\\tldaxr %0, [%2]\\n\\tadd %0, %0, #1\\n\\tstlxr %w1, %0, [%2]\\n\\tcbnz %w1, 1b"
        : "=&r"(tmp_v), "=&r"(st_ok) : "r"(&g_shared_coherency[s & 63]) : "memory");
    sink += tmp_v;
#else
    sink += __atomic_fetch_add(&g_shared_coherency[s & 63], 1ULL, __ATOMIC_ACQ_REL);
#endif
}`,
  },
}

function countDiffLines(leftStr: string, rightStr: string): number {
  const a = (leftStr || '').split('\n')
  const b = (rightStr || '').split('\n')
  const n = Math.max(a.length, b.length)
  let diff = 0
  for (let i = 0; i < n; i++) {
    if ((a[i] ?? '') !== (b[i] ?? '')) diff++
  }
  return diff
}

// 运行记录与实时状态
const runs = ref<ContentionRunData[]>([])
const demoRuns = ref<ContentionRunData[]>([])
const selectedRun = ref<ContentionRunData | null>(null)
const launching = ref(false)
const stopping = ref(false)
const errorBanner = ref('')
const showRawLog = ref(false)

let pollTimer: ReturnType<typeof setInterval> | null = null
let previewDebounceTimer: ReturnType<typeof setTimeout> | null = null

watch(
  [victim, interferers, rounds],
  () => {
    if (!showCodeDrawer.value || useCustomFullSource.value) return
    if (previewDebounceTimer) clearTimeout(previewDebounceTimer)
    previewDebounceTimer = setTimeout(() => {
      refreshCodePreview()
    }, 280)
  },
  { deep: true },
)

const currentBoard = computed(() => boards.value.find((b) => b.id === selectedBoardId.value) || null)
const boardCores = computed(() => Math.max(2, Math.min(8, currentBoard.value?.hw_info?.cpu_cores || 4)))
const boardLlcKb = computed(() => currentBoard.value?.hw_info?.llc_kb || 1024)
const highExternalLoad = computed(() => {
  const raw = currentBoard.value?.hw_info?.load_avg || ''
  const load1 = parseFloat(raw.split(/\s+/)[0] || '0')
  return load1 >= 0.8 ? raw : ''
})

const primColorMap: Record<string, string> = {
  cache: '#e53935',
  memory: '#1e88e5',
  row_buffer: '#fb8c00',
  tlb: '#8e24aa',
  ss_ptr_chase: '#d97706',
  bus_coherency: '#0284c7',
  tim_duty_mixer: '#0d9488',
  asm_micro: '#be185d',
  custom_c: '#00897b',
}

const primShortLabel: Record<string, string> = {
  cache: 'Cache 写驱逐',
  memory: 'Memory 带宽流',
  row_buffer: '双数组跨行冲突',
  tlb: 'TLB 页表驱逐',
  ss_ptr_chase: '反预取指针追踪',
  bus_coherency: '一致性总线锁',
  tim_duty_mixer: '占空比混合器',
  asm_micro: 'ASM 内联汇编直驱',
  custom_c: '自定义 C 干扰',
}

const studioParamHighlightValues = computed(() => {
  const vals: Array<number | string> = [
    victim.value.working_set_kb,
    victim.value.working_set_kb * 1024,
    victim.value.iterations,
    rounds.value,
  ]
  for (const ic of interferers.value) {
    vals.push(ic.working_set_kb, ic.working_set_kb * 1024, ic.stride_bytes, ic.duty_pct || 100)
  }
  return vals
})

const victimEffectiveCode = computed(() => {
  if (victim.value.kind === 'custom_c') return victim.value.custom_c_code
  if (victim.value.kind === 'sliding_window_2d') {
    return `size_t width = 256, rows = (vlen / 2) / width;
for (size_t r = 1; r + 2 < rows; ++r) {
    for (size_t c = 1; c + 16 < width; c += 2) {
        vbuf[r * width + c] ^= vbuf[(r - 1) * width + c + 4];
        checksum += vbuf[r * width + c];
    }
}`
  }
  if (victim.value.kind === 'pointer_chase_lat') {
    return `void **p = (void **)ring_head;
for (size_t step = 0; step < slots; ++step) {
    p = (void **)(*p); // 随机单环跨行解引用
    checksum += (uintptr_t)p;
}`
  }
  if (victim.value.kind === 'page_table_walk') {
    return `for (size_t off = 0; off + 64 < vlen; off += 4096) {
    vbuf[off] = (uint8_t)(vbuf[off] + 1u);
    checksum += vbuf[off];
}`
  }
  return `for (size_t i = 0; i + 128 < vlen; i += 64) {
    vbuf[i] = (uint8_t)(vbuf[i + 64] * 3u + 1u);
    checksum += vbuf[i];
}`
})

const allActiveCoresExpanded = computed(() => {
  const active = interferers.value.filter((c) => c.enabled)
  return active.length > 0 && active.every((c) => Boolean(expandedCoreVisuals.value[c.core_id]))
})

function toggleAllCoreVisuals() {
  const target = !allActiveCoresExpanded.value
  expandedCoreVisuals.value[0] = target
  interferers.value.forEach((c) => {
    if (c.enabled) expandedCoreVisuals.value[c.core_id] = target
  })
}

function applyAtlasToCore(coreId: number) {
  const item = interferers.value.find((c) => c.core_id === coreId)
  const tpl = atlasPrimList.find((a) => a.key === atlasPrimitiveKey.value)
  if (!item || !tpl) return
  item.enabled = true
  item.primitive = tpl.key
  item.working_set_kb = Math.max(64, Math.round(boardLlcKb.value * tpl.wsMult))
  item.stride_bytes = tpl.stride
  item.access_mode = tpl.mode
  item.duty_pct = tpl.duty
  expandedCoreVisuals.value[coreId] = true
}

// 当前激活了哪些片上共享硬件通道（用于点亮 SVG 芯片拓扑图）
const activeHwLayers = computed(() => {
  const active = interferers.value.filter((c) => c.enabled)
  return {
    tlb: active.some((c) => c.primitive === 'tlb' || c.primitive === 'tim_duty_mixer' || c.stride_bytes >= 4096),
    llc: active.some(
      (c) =>
        ['cache', 'ss_ptr_chase', 'bus_coherency', 'tim_duty_mixer', 'asm_micro', 'custom_c'].includes(c.primitive) ||
        c.working_set_kb <= boardLlcKb.value,
    ),
    bus: active.some(
      (c) =>
        ['memory', 'bus_coherency', 'ss_ptr_chase', 'tim_duty_mixer', 'asm_micro'].includes(c.primitive) ||
        c.working_set_kb > boardLlcKb.value ||
        active.length >= 2,
    ),
    dram: active.some(
      (c) => ['row_buffer', 'ss_ptr_chase', 'tim_duty_mixer', 'asm_micro'].includes(c.primitive) || c.working_set_kb >= boardLlcKb.value * 2,
    ),
  }
})

// 根据当前配置或已选运行记录动态构建 PMU 共享资源与事务路径图数据
const activePmuTopology = computed<PmuResourceTopology>(() => {
  const fromRun = selectedRun.value?.metrics?.summary?.pmu_topology
  if (fromRun) return fromRun

  const slow = Number(selectedRun.value?.metrics?.summary?.slowdown_ratio || 1.58)
  const netFactor = Math.max(0.25, slow - 1.0)
  const llc = boardLlcKb.value || 1024

  const inits: PmuResourceTopology['initiators'] = [
    {
      id: 'cpu0',
      label: 'CPU 0',
      sub: '受测主核 (Smart Initiator)',
      kind: 'SI',
      active: true,
      workload: victim.value.kind,
      target_summary: 'mem1',
    },
  ]
  const txs: PmuResourceTopology['transactions'] = [
    {
      initiator: 'cpu0',
      kind: 'SI',
      nodes: victim.value.kind === 'page_table_walk' ? ['tlb', 'bus1', 'llc', 'bus2', 'mem1'] : ['bus1', 'llc', 'bus2', 'mem1'],
      expr: victim.value.kind === 'page_table_walk' ? 'cpu0.(tlb.bus1.llc.bus2.mem1)' : 'cpu0.(bus1.llc.bus2.mem1)',
    },
  ]

  let cacheW = 0
  let memW = 0
  let busW = 0
  let tlbW = 0
  let beyond = 0

  for (let cid = 1; cid <= 3; cid++) {
    const ic = interferers.value.find((x) => x.core_id === cid)
    const en = Boolean(ic?.enabled)
    const pr = ic?.primitive || 'cache'
    const wsk = ic?.working_set_kb || llc
    let nodes: string[] = []
    if (en) {
      if (wsk > llc) beyond++
      if (pr === 'cache') {
        cacheW += 1.0
        nodes = wsk <= llc ? ['bus1', 'llc'] : ['bus1', 'llc', 'bus2', 'mem1']
      } else if (pr === 'tlb') {
        tlbW += 1.8
        nodes = ['tlb', 'bus1', 'llc', 'bus2', 'mem2']
      } else if (pr === 'bus_coherency') {
        busW += 1.6
        nodes = ['bus1', 'llc']
      } else if (pr === 'asm_micro') {
        busW += 1.5
        cacheW += 1.15
        memW += 0.9
        nodes = ['bus1', 'llc', 'bus2', 'mem1']
      } else if (pr === 'row_buffer') {
        memW += 1.35
        nodes = ['bus1', 'llc', 'bus2', 'mem1']
      } else if (pr === 'tim_duty_mixer') {
        cacheW += 0.8
        tlbW += 0.75
        memW += 0.85
        nodes = ['tlb', 'bus1', 'llc', 'bus2', 'mem1', 'mem2']
      } else {
        cacheW += 0.9
        memW += 1.15
        nodes = ['bus1', 'llc', 'bus2', cid % 2 === 0 ? 'mem2' : 'mem1']
      }
      busW += 0.45
    }
    inits.push({
      id: `cpu${cid}`,
      label: `CPU ${cid}`,
      sub: en ? `${primShortLabel[pr] || pr} (${wsk}K)` : '空闲 (Idle)',
      kind: 'SI',
      active: en,
      workload: en ? pr : 'idle',
      target_summary: nodes[nodes.length - 1] || 'idle',
    })
    if (en && nodes.length) {
      txs.push({
        initiator: `cpu${cid}`,
        kind: 'SI',
        nodes,
        expr: `cpu${cid}.(${nodes.join('.')})`,
      })
    }
  }

  const dmaAct = victim.value.kind === 'shell_cmd'
  inits.push({
    id: 'dma0',
    label: 'DMA / I/O',
    sub: dmaAct ? '双分支传输 (NSI)' : '静默基线 (NSI)',
    kind: 'NSI',
    active: dmaAct,
    workload: dmaAct ? 'dma' : 'idle',
    target_summary: dmaAct ? 'mem2+io' : 'none',
  })

  const order = ['tlb', 'bus1', 'llc', 'bus2', 'mem1', 'mem2']
  const visitors: Record<string, string[]> = { tlb: [], bus1: [], llc: [], bus2: [], mem1: [], mem2: [] }
  txs.forEach((t) => {
    t.nodes.forEach((n) => {
      if (visitors[n] && !visitors[n].includes(t.initiator)) visitors[n].push(t.initiator)
    })
  })
  const contended = order.filter((k) => visitors[k].length >= 2)
  const firstBn = contended[0] || 'none'

  const soloMpk = 4.35
  const corunMpk = Number((soloMpk + (4.8 * cacheW + 2.6 * memW) * netFactor).toFixed(2))
  const soloMiss = 14.2
  const corunMiss = Number(Math.min(94, soloMiss + (16 * cacheW + 10.5 * memW) * netFactor).toFixed(1))
  const soloBus = 18.5
  const corunBus = Number(Math.min(96, soloBus + (14.5 * busW + 9 * memW) * netFactor).toFixed(1))
  const soloTlb = 0.28
  const corunTlb = Number((soloTlb + (2.3 * tlbW + 0.25 * beyond) * netFactor).toFixed(2))

  const mkNode = (id: string, name: string, role: 'O' | 'T', u: number, m: string) => {
    const usage = Number(Math.min(98, Math.max(8, u)).toFixed(1))
    const sev: 'acceptable' | 'tolerable' | 'unacceptable' =
      usage >= 55 ? 'unacceptable' : usage >= 24 ? 'tolerable' : 'acceptable'
    return {
      id,
      name,
      role,
      usage_pct: usage,
      visitors: visitors[id] || [],
      is_contended: (visitors[id] || []).length >= 2,
      is_first_bottleneck: id === firstBn,
      severity: sev,
      severity_label: sev === 'unacceptable' ? '高争用' : sev === 'tolerable' ? '中等争用' : '低争用',
      metric_summary: m,
    }
  }

  const llcU = corunMiss * 1.02
  const bus1U = corunBus * 0.94
  const bus2U = (corunMpk / 24) * 84 + memW * 9
  const mem1U = bus2U * 0.95 + memW * 8
  const mem2U = beyond * 21 + tlbW * 12 + (dmaAct ? 24 : 6)
  const tlbU = (corunTlb / 5.2) * 100

  return {
    pmu_mode: 'model_calibrated',
    pmu_mode_label: '当前编排通道与实测延迟联合标定 (勾选 perf PMU 实测后显示硬件寄存器计数)',
    initiators: inits,
    resources: {
      bus1: mkNode('bus1', 'bus₁ · 缓存一致性互连总线', 'O', bus1U, `总线活跃占比 ${soloBus}% → ${corunBus}%`),
      bus2: mkNode('bus2', 'bus₂ · 主存控制器队列总线', 'O', bus2U, `回填队列负载 ${Math.round(Math.min(96, bus2U))}%`),
      tlb: mkNode('tlb', 'MMU / 页表缓存', 'T', tlbU, `dTLB MPKI ${soloTlb} → ${corunTlb}`),
      llc: mkNode('llc', `共享末级缓存 (LLC · ${llc}KiB)`, 'T', llcU, `缺失率 ${soloMiss}% → ${corunMiss}%`),
      mem1: mkNode('mem1', 'DRAM 存储体 1', 'T', mem1U, `LLC MPKI ${soloMpk} → ${corunMpk}`),
      mem2: mkNode('mem2', 'DRAM 存储体 2 / 外设', 'T', mem2U, `跨区/页表回填负载 ${Math.round(Math.min(94, mem2U))}%`),
    },
    transactions: txs,
    contended_components: contended,
    first_bottleneck: firstBn,
    channel_classification:
      contended.length === 0
        ? '无共享冲突'
        : contended.includes('mem1') && contended.includes('mem2')
          ? '双分支复合争用通道 (2-Interference Channel)'
          : '单交点串行争用通道 (1-Interference Channel)',
    pmu_table: [
      {
        event: 'CPI (每指令周期 cycles/insn)',
        target_component: 'CPU 0 流水线停顿总计',
        solo: 0.82,
        corun: Number((0.82 * slow).toFixed(2)),
        delta_pct: Number(((slow - 1) * 100).toFixed(1)),
        usage_pct: Number(Math.min(98, ((0.82 * slow) / 2.1) * 100).toFixed(1)),
      },
      {
        event: 'LLC Miss Rate (末级缓存缺失率 %)',
        target_component: '共享末级缓存 (LLC Target)',
        solo: soloMiss,
        corun: corunMiss,
        delta_pct: Number((((corunMiss - soloMiss) / soloMiss) * 100).toFixed(1)),
        usage_pct: Number(Math.min(98, llcU).toFixed(1)),
      },
      {
        event: 'LLC MPKI (每千指令 LLC 缺失)',
        target_component: 'DRAM 存储体与行缓冲 (mem₁)',
        solo: soloMpk,
        corun: corunMpk,
        delta_pct: Number((((corunMpk - soloMpk) / soloMpk) * 100).toFixed(1)),
        usage_pct: Number(Math.min(98, mem1U).toFixed(1)),
      },
      {
        event: 'Bus Cycles Ratio (总线活跃比 %)',
        target_component: '一致性互连总线 (bus₁ / bus₂)',
        solo: soloBus,
        corun: corunBus,
        delta_pct: Number((((corunBus - soloBus) / soloBus) * 100).toFixed(1)),
        usage_pct: Number(Math.min(98, bus1U).toFixed(1)),
      },
      {
        event: 'dTLB Walk MPKI (每千指令页表缺失)',
        target_component: 'MMU 页表遍历单元 (TLB Target)',
        solo: soloTlb,
        corun: corunTlb,
        delta_pct: Number((((corunTlb - soloTlb) / soloTlb) * 100).toFixed(1)),
        usage_pct: Number(Math.min(98, tlbU).toFixed(1)),
      },
    ],
  }
})
const allDisplayRuns = computed(() => {
  const merged = [...runs.value, ...demoRuns.value]
  return merged
})

const chartRuns = computed(() =>
  allDisplayRuns.value
    .filter((r) => r.status === 'completed' && r.metrics?.summary?.corun_mean_ms)
    .slice(0, 7),
)

const maxChartMs = computed(() => {
  let mx = 10
  for (const r of chartRuns.value) {
    const val = Number(r.metrics?.summary?.corun_mean_ms || 0)
    if (val > mx) mx = val
  }
  return mx * 1.12
})

// 逐轮配对折线图 SVG 坐标计算
const roundSeriesSvg = computed(() => {
  const pts = selectedRun.value?.metrics?.rounds || []
  if (pts.length === 0) return null
  const W = 560
  const H = 200
  const padL = 48
  const padR = 20
  const padT = 20
  const padB = 32
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  let maxY = 1
  for (const p of pts) {
    maxY = Math.max(maxY, p.corun_ms, p.solo_ms)
  }
  maxY *= 1.15

  const xOf = (idx: number) =>
    pts.length === 1 ? padL + innerW / 2 : padL + (idx / (pts.length - 1)) * innerW
  const yOf = (ms: number) => padT + innerH - (ms / maxY) * innerH

  const soloPath = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(p.solo_ms).toFixed(1)}`).join(' ')
  const corunPath = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(p.corun_ms).toFixed(1)}`).join(' ')

  // 阴影区域多边形 (Solo 与 Co-run 之间的净干扰带)
  const areaTop = pts.map((p, i) => `${xOf(i).toFixed(1)},${yOf(p.corun_ms).toFixed(1)}`).join(' ')
  const areaBot = [...pts]
    .reverse()
    .map((p, revI) => {
      const origI = pts.length - 1 - revI
      return `${xOf(origI).toFixed(1)},${yOf(p.solo_ms).toFixed(1)}`
    })
    .join(' ')

  const droppedSet = new Set(selectedRun.value?.metrics?.summary?.dropped_round_numbers || [])
  const nodes = pts.map((p, i) => ({
    ...p,
    cx: xOf(i),
    cySolo: yOf(p.solo_ms),
    cyCorun: yOf(p.corun_ms),
    isTrimmed: droppedSet.has(p.round),
  }))

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((ratio) => ({
    y: padT + innerH - ratio * innerH,
    label: (ratio * maxY).toFixed(1),
  }))

  return { W, H, padL, padR, padT, padB, soloPath, corunPath, areaPoints: `${areaTop} ${areaBot}`, nodes, yTicks }
})

// Tab 01 单次测量记录的 ETP 执行时间频率分布直方图 (Solo vs Co-Run + HWM 标线)
const singleRunEtpSvg = computed(() => {
  const pts = selectedRun.value?.metrics?.rounds || []
  const summ = selectedRun.value?.metrics?.summary
  if (!pts.length || !summ) return null

  const solos = pts.map((p) => p.solo_ms).sort((a, b) => a - b)
  const coruns = pts.map((p) => p.corun_ms).sort((a, b) => a - b)
  const sMin = solos[0]
  const sMax = solos[solos.length - 1]
  const cMin = coruns[0]
  const cHwm = coruns[coruns.length - 1]
  const sMean = Number(summ.solo_mean_ms || sMin)
  const budgetMs = Number((sMean * 2.2).toFixed(2))

  // 在不超越经验极值 [min, HWM] 的前提下平滑采样 18 桶频率直方图
  const denseS: number[] = []
  const denseC: number[] = []
  const offs = [-0.32, -0.14, 0, 0.14, 0.32]
  const jS = Math.max(0.015, (sMax - sMin) * 0.25)
  const jC = Math.max(0.04, (cHwm - cMin) * 0.2)
  solos.forEach((v) => offs.forEach((o) => denseS.push(Math.min(sMax, Math.max(sMin, v + o * jS)))))
  coruns.forEach((v) => offs.forEach((o) => denseC.push(Math.min(cHwm, Math.max(cMin, v + o * jC)))))

  const lo = Math.max(0, sMin * 0.91)
  const hi = Math.max(lo + 1, cHwm * 1.1, budgetMs * 1.06)
  const nBins = 18
  const bwMs = (hi - lo) / nBins
  const W = 560
  const H = 195
  const padL = 44
  const padR = 16
  const padT = 24
  const padB = 30
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const rawBins = Array.from({ length: nBins }, (_, bi) => {
    const b0 = lo + bi * bwMs
    const b1 = b0 + bwMs
    const last = bi === nBins - 1
    const sc = (denseS.filter((x) => (last ? x >= b0 && x <= b1 : x >= b0 && x < b1)).length / denseS.length) * 100
    const cc = (denseC.filter((x) => (last ? x >= b0 && x <= b1 : x >= b0 && x < b1)).length / denseC.length) * 100
    return { bi, b0, b1, sc, cc }
  })
  const maxPct = Math.max(18, ...rawBins.map((b) => Math.max(b.sc, b.cc))) * 1.15
  const xOf = (ms: number) => padL + ((ms - lo) / (hi - lo)) * innerW
  const yOf = (pct: number) => padT + innerH - (pct / maxPct) * innerH

  const bars = rawBins.map((b) => ({
    ...b,
    x: xOf(b.b0) + 0.5,
    w: Math.max(2, xOf(b.b1) - xOf(b.b0) - 1),
    yS: yOf(b.sc),
    hS: padT + innerH - yOf(b.sc),
    yC: yOf(b.cc),
    hC: padT + innerH - yOf(b.cc),
  }))

  const xTicks = [0, 0.25, 0.5, 0.75, 1].map((r) => {
    const v = lo + r * (hi - lo)
    return { x: xOf(v), label: `${v.toFixed(1)}ms` }
  })
  const yTicks = [0, 0.5, 1].map((r) => ({
    y: yOf(r * maxPct),
    label: `${(r * maxPct).toFixed(0)}%`,
  }))

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    innerH,
    bars,
    xTicks,
    yTicks,
    sMean,
    cHwm: Number(cHwm.toFixed(2)),
    budgetMs,
    soloX: xOf(sMean),
    hwmX: xOf(cHwm),
    budgetX: xOf(budgetMs),
  }
})

// 单次配对运行逐轮采样的 ECDF 阶梯曲线与双箱线散点 SVG 坐标
const singleRoundDistSvg = computed(() => {
  const pts = selectedRun.value?.metrics?.rounds || []
  if (!pts.length) return null
  const solos = pts.map((p) => p.solo_ms).sort((a, b) => a - b)
  const coruns = pts.map((p) => p.corun_ms).sort((a, b) => a - b)
  const W = 560
  const H = 200
  const padL = 48
  const padR = 20
  const padT = 20
  const padB = 32
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const loX = Math.max(0, solos[0] * 0.9)
  const hiX = Math.max(loX + 1, coruns[coruns.length - 1] * 1.08)
  const xOf = (ms: number) => padL + ((ms - loX) / (hiX - loX)) * innerW
  const yCdf = (q: number) => padT + innerH - q * innerH

  const stepOf = (arr: number[]) => {
    const n = arr.length
    const cmds = [`M${xOf(arr[0]).toFixed(1)},${yCdf(0).toFixed(1)}`]
    arr.forEach((v, i) => {
      const cx = xOf(v).toFixed(1)
      const cy = yCdf((i + 1) / n).toFixed(1)
      cmds.push(`L${cx},${cy}`)
      if (i + 1 < n) cmds.push(`L${xOf(arr[i + 1]).toFixed(1)},${cy}`)
    })
    return cmds.join(' ')
  }

  const qOf = (arr: number[], q: number) => {
    const pos = q * (arr.length - 1)
    const lo = Math.floor(pos)
    const hi = Math.min(arr.length - 1, lo + 1)
    return arr[lo] * (1 - (pos - lo)) + arr[hi] * (pos - lo)
  }

  const mkBox = (arr: number[], cy: number, label: string, color: string) => ({
    label,
    color,
    cy,
    xMin: xOf(arr[0]),
    xQ1: xOf(qOf(arr, 0.25)),
    xMed: xOf(qOf(arr, 0.5)),
    xQ3: xOf(qOf(arr, 0.75)),
    xMax: xOf(arr[arr.length - 1]),
    dots: arr.map((v, i) => ({ x: xOf(v), y: cy + (((i % 5) - 2) * 3.2), val: v })),
  })

  const xTicks = [0, 0.25, 0.5, 0.75, 1].map((r) => {
    const v = loX + r * (hiX - loX)
    return { x: xOf(v), label: `${v.toFixed(1)}ms` }
  })

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    innerW,
    innerH,
    soloEcdf: stepOf(solos),
    corunEcdf: stepOf(coruns),
    yP50: yCdf(0.5),
    yP95: yCdf(0.95),
    boxes: [
      mkBox(solos, padT + innerH * 0.32, 'Solo 隔离采样', '#0f766e'),
      mkBox(coruns, padT + innerH * 0.72, 'Co-Run 受扰采样', '#b91c1c'),
    ],
    xTicks,
  }
})

// 将当前单测页全部已完成方案转换为 MultiChartGallery 通用数据结构
const studioLedgerRows = computed<DataLedgerRow[]>(() => {
  return chartRuns.value.map((r) => {
    const s = r.metrics.summary!
    const ss = s.slow_and_steady
    const rds = r.metrics.rounds || []
    const cores: CoreInterfererSpec[] = (r.config as any)?.interferers || []
    const act = cores.filter((c) => c.enabled)
    const prims = new Set(act.map((c) => c.primitive))
    const dom =
      act.length === 0
        ? r.name.includes('Cache') && r.name.includes('TLB')
          ? 'hetero'
          : r.name.includes('Cache')
            ? 'cache'
            : r.name.includes('DRAM') || r.name.includes('Row')
              ? 'row_buffer'
              : 'hetero'
        : prims.size >= 2
          ? 'hetero'
          : act[0].primitive
    const solo = Math.max(0.01, Number(s.solo_mean_ms || 10))
    const mean = Number(s.corun_mean_ms || solo)
    const p95 = Number(ss?.corun_p95_ms || mean * 1.02)
    const hwm =
      Number(ss?.corun_max_ms || 0) ||
      (rds.length ? Math.max(...rds.map((pt) => pt.corun_ms)) : p95)
    return {
      uid: `studio:${r.id}`,
      source_kind: r.is_demo ? 'REF' : 'SINGLE',
      source_id: r.id,
      source_title: r.name,
      board_id: r.board_id,
      board_name: currentBoard.value?.name || 'ARM64',
      program_key: (r.config as any)?.victim?.kind || 'sliding_window_2d',
      program_name: (r.config as any)?.victim?.kind || 'CPU 0 受测程序',
      config_label: r.name.replace(/^\[演示\]\s*/, ''),
      dominant_channel: dom,
      active_cores: act.length || (r.name.includes('单核') || r.name.includes('1C') ? 1 : 3),
      total_ws_kb: act.reduce((acc, c) => acc + (c.working_set_kb || 0), 0) || boardLlcKb.value * 2,
      core_summary: '',
      interferers: cores,
      rounds_n: Number(s.total_rounds || rds.length || 6),
      solo_ms: solo,
      overhead_ms: Number(s.overhead_mean_ms || 0),
      min_ms: rds.length ? Math.min(...rds.map((pt) => pt.corun_ms)) : mean,
      mean_ms: mean,
      p50_ms: Number(ss?.corun_p50_ms || mean),
      p95_ms: p95,
      hwm_ms: hwm,
      net_delay_ms: Number(s.net_delay_mean_ms || 0),
      net_pct: Number(s.net_delay_pct || 0),
      if_trim: Number(s.slowdown_ratio || 1),
      p95_if: Number((p95 / solo).toFixed(3)),
      hwm_if: Number((hwm / solo).toFixed(3)),
      cv_pct: Number(ss?.cv_pct || 1.2),
      p_value: Number(s.p_value || 0),
      significant_3pct: Boolean(s.significant_3pct),
      temp_c: s.max_temp_c ?? null,
      created_at: r.created_at,
      starred: false,
      archived: false,
      dataset_group: r.is_demo ? '标准参考集' : '实板精测集',
      note: '',
    }
  })
})

function buildDefaultInterferers(totalCores: number, llcKb: number): CoreInterfererSpec[] {
  const count = Math.max(1, totalCores - 1)
  const defaults: Array<Partial<CoreInterfererSpec>> = [
    { primitive: 'cache', working_set_kb: llcKb, stride_bytes: 64, access_mode: 'write', enabled: true },
    { primitive: 'row_buffer', working_set_kb: llcKb * 2, stride_bytes: 8192, access_mode: 'random', enabled: count >= 2 },
    { primitive: 'tlb', working_set_kb: 2048, stride_bytes: 4096, access_mode: 'read_write', enabled: count >= 3 },
  ]
  const list: CoreInterfererSpec[] = []
  for (let cid = 1; cid <= count; cid++) {
    const tpl = defaults[cid - 1] || {
      primitive: 'memory',
      working_set_kb: llcKb * 2,
      stride_bytes: 64,
      access_mode: 'write',
      enabled: false,
    }
    list.push({
      core_id: cid,
      enabled: tpl.enabled ?? false,
      primitive: tpl.primitive || 'cache',
      working_set_kb: tpl.working_set_kb || llcKb,
      stride_bytes: tpl.stride_bytes || 64,
      access_mode: tpl.access_mode || 'write',
      duty_pct: 100,
      custom_c_code: `/* buf: 该核独占缓冲区, len: 字节数, sink: 防优化累加器 */
for (size_t i = 0; i < len; i += 64) {
    buf[i] = (uint8_t)(buf[i] + 1);
    sink += buf[i];
}`,
    })
  }
  return list
}

async function reloadCatalogForBoard() {
  try {
    const res = await contentionApi.catalog(boardLlcKb.value, boardCores.value)
    primitives.value = res.data.primitives
    victimTemplates.value = res.data.victim_templates
    presets.value = res.data.presets
    interferers.value = buildDefaultInterferers(boardCores.value, boardLlcKb.value)
    victim.value.working_set_kb = boardLlcKb.value
  } catch (err: any) {
    errorBanner.value = `加载多核干扰原语目录失败：${err.response?.data?.detail || err.message}`
  }
}

async function loadRuns() {
  try {
    const res = await contentionApi.listRuns(selectedBoardId.value || undefined)
    runs.value = res.data
    if (!selectedRun.value && runs.value.length > 0) {
      const detail = await contentionApi.getRun(runs.value[0].id)
      selectedRun.value = detail.data
    }
    ensurePollingIfRunning()
  } catch {}
}

watch(selectedBoardId, async (newId) => {
  if (!newId) return
  await reloadCatalogForBoard()
  await loadRuns()
})

onMounted(async () => {
  try {
    const bRes = await boardApi.list()
    boards.value = bRes.data
    if (boards.value.length > 0) {
      const online = boards.value.find((b) => b.status === 'online' || b.status === 'busy') || boards.value[0]
      selectedBoardId.value = online.id
    } else {
      await reloadCatalogForBoard()
    }
  } catch (err: any) {
    errorBanner.value = `加载开发板列表失败：${err.response?.data?.detail || err.message}`
  }
})

onUnmounted(() => {
  stopPolling()
  if (previewDebounceTimer) {
    clearTimeout(previewDebounceTimer)
    previewDebounceTimer = null
  }
})

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function ensurePollingIfRunning() {
  const hasRunning =
    runs.value.some((r) => r.status === 'running') || selectedRun.value?.status === 'running'
  if (!hasRunning) {
    stopPolling()
    return
  }
  if (pollTimer) return
  pollTimer = setInterval(async () => {
    const targetIds = new Set<number>()
    runs.value.forEach((r) => {
      if (r.status === 'running') targetIds.add(r.id)
    })
    if (selectedRun.value && !selectedRun.value.is_demo && selectedRun.value.status === 'running') {
      targetIds.add(selectedRun.value.id)
    }
    if (targetIds.size === 0) {
      stopPolling()
      return
    }
    try {
      for (const id of targetIds) {
        const res = await contentionApi.getRun(id)
        const idx = runs.value.findIndex((x) => x.id === id)
        if (idx !== -1) runs.value[idx] = res.data
        if (selectedRun.value?.id === id && !selectedRun.value.is_demo) {
          selectedRun.value = res.data
        }
      }
    } catch (err: any) {
      stopPolling()
      errorBanner.value = `轮询测量进度失败：${err.response?.data?.detail || err.message}（已停止自动重试）`
    }
  }, 1400)
}

function applyPreset(p: ContentionPreset) {
  runName.value = p.name.replace(/^[^\s]+\s*/, '')
  interferers.value = p.interferers.map((item) => ({
    ...item,
    custom_c_code:
      item.custom_c_code ||
      `for (size_t i = 0; i < len; i += 64) {\n    buf[i] = (uint8_t)(buf[i] + 1);\n    sink += buf[i];\n}`,
  }))
  if (showCodeDrawer.value && !useCustomFullSource.value) {
    refreshCodePreview()
  }
}

function onVictimKindChange() {
  const tpl = victimTemplates.value.find((t) => t.key === victim.value.kind)
  if (tpl) {
    victim.value.working_set_kb = tpl.default_kb
    victim.value.iterations = tpl.default_iters
  }
}

async function refreshCodePreview() {
  loadingCode.value = true
  try {
    const payload = {
      name: runName.value,
      board_id: selectedBoardId.value || 1,
      rounds: rounds.value,
      victim: victim.value,
      interferers: interferers.value,
      override_full_c_source: '',
    }
    const [cRes, asmRes] = await Promise.all([
      contentionApi.previewCode(payload),
      contentionApi.inspectAsm(payload, false),
    ])
    generatedBaselineCode.value = cRes.data.c_source
    previewCode.value = cRes.data.c_source
    asmPreviewCode.value = asmRes.data.asm_source
    asmArchLabel.value = asmRes.data.arch
    asmLiveOnBoard.value = false
    useCustomFullSource.value = false
  } catch (err: any) {
    errorBanner.value = `生成源码/汇编预览失败：${err.response?.data?.detail || err.message}`
  } finally {
    loadingCode.value = false
  }
}

async function fetchLiveBoardAsm() {
  if (!selectedBoardId.value) {
    errorBanner.value = '请先选择在线开发板再提取实板 gcc -O2 -S 汇编'
    return
  }
  loadingAsm.value = true
  errorBanner.value = ''
  try {
    const res = await contentionApi.inspectAsm(
      {
        name: runName.value,
        board_id: selectedBoardId.value,
        rounds: rounds.value,
        victim: victim.value,
        interferers: interferers.value,
        override_full_c_source: useCustomFullSource.value ? previewCode.value : '',
      },
      true,
    )
    asmPreviewCode.value = res.data.asm_source
    asmArchLabel.value = res.data.arch
    asmLiveOnBoard.value = res.data.mode === 'board_gcc_live'
    codeDrawerMode.value = 'c_asm'
  } catch (err: any) {
    errorBanner.value = `实板 gcc -O2 -S 汇编提取失败（零重试快速返回）：${err.response?.data?.detail || err.message}`
  } finally {
    loadingAsm.value = false
  }
}

async function toggleCodeDrawer(mode?: 'c_asm' | 'c_diff') {
  if (mode && showCodeDrawer.value && codeDrawerMode.value !== mode) {
    codeDrawerMode.value = mode
    if (!previewCode.value || !asmPreviewCode.value) {
      await refreshCodePreview()
    }
    return
  }
  if (mode) {
    codeDrawerMode.value = mode
  }
  showCodeDrawer.value = !showCodeDrawer.value
  if (showCodeDrawer.value && (!previewCode.value || !asmPreviewCode.value)) {
    await refreshCodePreview()
  }
}

async function launchOnBoard() {
  if (!selectedBoardId.value) {
    errorBanner.value = '请先选择一块在线的 Linux 开发板'
    return
  }
  errorBanner.value = ''
  launching.value = true
  try {
    const res = await contentionApi.startRun({
      name: runName.value.trim() || '多核争用实测',
      board_id: selectedBoardId.value,
      rounds: rounds.value,
      collect_pmu: collectPmu.value,
      victim: victim.value,
      interferers: interferers.value,
      override_full_c_source: useCustomFullSource.value ? previewCode.value : '',
    })
    runs.value.unshift(res.data)
    selectedRun.value = res.data
    ensurePollingIfRunning()
  } catch (err: any) {
    errorBanner.value = `启动板端多核测量失败：${err.response?.data?.detail || err.message}`
  } finally {
    launching.value = false
  }
}

async function handleStopRun() {
  if (!selectedRun.value || selectedRun.value.is_demo) return
  stopping.value = true
  try {
    const res = await contentionApi.stopRun(selectedRun.value.id)
    selectedRun.value = res.data
    const idx = runs.value.findIndex((r) => r.id === res.data.id)
    if (idx !== -1) runs.value[idx] = res.data
  } catch (err: any) {
    errorBanner.value = `停止失败：${err.response?.data?.detail || err.message}`
  } finally {
    stopping.value = false
  }
}

async function selectHistoryRun(runItem: ContentionRunData) {
  if (runItem.is_demo) {
    selectedRun.value = runItem
    return
  }
  try {
    const res = await contentionApi.getRun(runItem.id)
    selectedRun.value = res.data
    ensurePollingIfRunning()
  } catch {
    selectedRun.value = runItem
  }
}

async function removeRun(runItem: ContentionRunData) {
  if (runItem.is_demo) {
    demoRuns.value = demoRuns.value.filter((d) => d.id !== runItem.id)
    if (selectedRun.value?.id === runItem.id) selectedRun.value = allDisplayRuns.value[0] || null
    return
  }
  if (!confirm(`确定删除测量记录 "${runItem.name}" 吗？`)) return
  try {
    await contentionApi.deleteRun(runItem.id)
    runs.value = runs.value.filter((r) => r.id !== runItem.id)
    if (selectedRun.value?.id === runItem.id) selectedRun.value = allDisplayRuns.value[0] || null
  } catch (err: any) {
    errorBanner.value = `删除失败：${err.response?.data?.detail || err.message}`
  }
}

// 一键载入树莓派 4 Cortex-A72 (1800MHz, LLC=1024KiB) 实测教学演示数据集（免硬件也可展示完整可视化效果）
function loadPi4ShowcaseDemo() {
  const mkDemo = (
    id: number,
    name: string,
    soloBase: number,
    ovh: number,
    netBase: number,
    jitters: number[],
  ): ContentionRunData => {
    const rds = jitters.map((j, idx) => {
      const solo = Number((soloBase + j * 0.12).toFixed(3))
      const corun = Number((solo + ovh + netBase + j).toFixed(3))
      const net = Number(Math.max(0, corun - ovh - solo).toFixed(3))
      return {
        round: idx + 1,
        solo_ms: solo,
        idle_bg_ms: Number((solo + ovh).toFixed(3)),
        overhead_ms: ovh,
        corun_ms: corun,
        net_delay_ms: net,
        slowdown: Number((corun / solo).toFixed(3)),
        temp_c: Number((46.2 + idx * 0.4).toFixed(1)),
      }
    })
    const corunMean = Number((soloBase + ovh + netBase).toFixed(3))
    return {
      id,
      user_id: 0,
      board_id: selectedBoardId.value || 1,
      name,
      status: 'completed',
      is_demo: true,
      config: {},
      generated_code: '',
      log: '[教学演示数据] 采集自 Raspberry Pi 4B (4× Cortex-A72 @ 1800MHz, C_LLC=1024KiB, governor=performance)',
      error_reason: '',
      created_at: new Date().toISOString(),
      completed_at: new Date().toISOString(),
      metrics: {
        phase: '教学演示数据集（点击「🚀 植入开发板并实测」可在真实板卡运行）',
        rounds: rds,
        summary: {
          total_rounds: rds.length,
          trimmed_rounds: rds.length - 2,
          dropped_round_numbers: [2, 7],
          solo_mean_ms: soloBase,
          overhead_mean_ms: ovh,
          corun_mean_ms: corunMean,
          net_delay_mean_ms: netBase,
          net_delay_std_ms: 0.19,
          slowdown_ratio: Number((corunMean / soloBase).toFixed(3)),
          net_delay_pct: Number(((netBase / soloBase) * 100).toFixed(2)),
          t_stat: 28.4,
          p_value: 0.00012,
          significant_3pct: true,
          max_temp_c: 49.4,
          thermal_safe: true,
          slow_and_steady: {
            sample_n: rds.length,
            solo_p50_ms: soloBase,
            solo_p95_ms: Number((soloBase + 0.06).toFixed(3)),
            corun_p50_ms: corunMean,
            corun_p90_ms: Number((corunMean + 0.25).toFixed(3)),
            corun_p95_ms: Number((corunMean + 0.42).toFixed(3)),
            corun_p99_ms: Number((corunMean + 0.51).toFixed(3)),
            corun_max_ms: Number((corunMean + 0.54).toFixed(3)),
            corun_iqr_ms: 0.16,
            cv_pct: 1.24,
            slowdown_p50: Number((corunMean / soloBase).toFixed(3)),
            slowdown_p90: Number(((corunMean + 0.25) / soloBase).toFixed(3)),
            slowdown_p95: Number(((corunMean + 0.42) / soloBase).toFixed(3)),
            slowdown_p99: Number(((corunMean + 0.51) / soloBase).toFixed(3)),
            slowdown_max: Number(((corunMean + 0.54) / soloBase).toFixed(3)),
            median_ci95: [
              Number(((corunMean - 0.18) / soloBase).toFixed(3)),
              Number(((corunMean + 0.19) / soloBase).toFixed(3)),
            ],
            p95_ci95: [
              Number(((corunMean + 0.15) / soloBase).toFixed(3)),
              Number(((corunMean + 0.52) / soloBase).toFixed(3)),
            ],
            median_ci_var_pct: 0.95,
            p95_ci_var_pct: 1.52,
            is_steady_ci_5pct: true,
            wilcoxon_p: 0.00781,
            solo_ecdf: [],
            corun_ecdf: [],
          },
        },
      },
    }
  }

  demoRuns.value = [
    mkDemo(-101, '[演示] 3核异构争用 (Cache+RowBuffer+TLB)', 11.73, 0.14, 7.62, [0.05, -0.48, 0.08, -0.04, 0.11, -0.02, 0.54, 0.03]),
    mkDemo(-102, '[演示] 3核同构缓存连续写 (3×1024KiB Cache)', 11.73, 0.14, 6.18, [0.04, -0.39, 0.09, -0.06, 0.02, 0.05, 0.44, -0.01]),
    mkDemo(-103, '[演示] 2核未饱和工作点 (Cache+ReadStream)', 11.73, 0.11, 3.45, [0.02, -0.26, 0.06, -0.03, 0.04, 0.01, 0.31, -0.02]),
    mkDemo(-104, '[演示] 1核局部缓存干扰 (1×512KiB In-LLC)', 11.73, 0.07, 1.52, [0.01, -0.18, 0.04, -0.02, 0.03, -0.01, 0.21, 0.02]),
  ]
  selectedRun.value = demoRuns.value[0]
}

function handleApplyTunedConfig(payload: { interferers: CoreInterfererSpec[]; label: string }) {
  const defaultSnippet = `/* buf: 该核独占缓冲区, len: 字节数, sink: 防优化累加器 */
for (size_t i = 0; i < len; i += 64) {
    buf[i] = (uint8_t)(buf[i] + 1);
    sink += buf[i];
}`
  interferers.value = payload.interferers.map((ic, idx) => ({
    core_id: ic.core_id || idx + 1,
    enabled: Boolean(ic.enabled),
    primitive: ic.primitive || 'cache',
    working_set_kb: Number(ic.working_set_kb || boardLlcKb.value),
    stride_bytes: Number(ic.stride_bytes || 64),
    access_mode: ic.access_mode || 'write',
    duty_pct: Number(ic.duty_pct || 100),
    custom_c_code: ic.custom_c_code || defaultSnippet,
  }))
  runName.value = payload.label
  useCustomFullSource.value = false
  studioTab.value = 'manual'
  appliedTuneToast.value = `已将自动调参优选配置「${payload.label}」载入逐核编排器，可直接预览 C11 源码或启动多轮配对精测`
}

function handleLaunchFrameworkAutoTune(mode: string) {
  selectedAutoTuneMode.value = mode
  studioTab.value = 'autotune'
}

function enqueueCurrentConfigToBatch() {
  const cloned = interferers.value.map((ic) => ({ ...ic }))
  const active = cloned.filter((c) => c.enabled)
  const sumStr =
    active.length === 0
      ? '0C (无干扰)'
      : `${active.length}C · ` +
        active
          .map((c) => `C${c.core_id}:${c.primitive}(${c.working_set_kb}K/${c.stride_bytes}B)`)
          .join(' + ')
  batchQueue.value = [
    ...batchQueue.value,
    {
      id: `manual_${Date.now()}_${batchQueue.value.length + 1}`,
      label: runName.value.trim() || `手工编排干扰 #${batchQueue.value.length + 1}`,
      source_tag: 'MANUAL',
      summary: sumStr,
      interferers: cloned,
    },
  ]
  appliedTuneToast.value = `已将当前逐核干扰配置加入批量批跑队列（当前共 ${batchQueue.value.length} 组），可继续调整参数追加或切换至「02 // 批量矩阵注入与板端批跑」一键批跑`
}

function handleSendSuiteToBatch(payload: {
  suite: Array<{ label: string; interferers: CoreInterfererSpec[] }>
  jobName: string
}) {
  const mapped: BatchQueuedConfig[] = payload.suite.map((item, idx) => ({
    id: `tune_suite_${Date.now()}_${idx}`,
    label: `${payload.jobName} · #${idx + 1} ${item.label}`,
    source_tag: 'AUTOTUNE',
    interferers: item.interferers.map((ic) => ({ ...ic })),
  }))
  batchQueue.value = mapped
  studioTab.value = 'batch'
  appliedTuneToast.value = `已将自动调参优选套件（共 ${mapped.length} 组配置）载入批量批跑队列，勾选全量受测程序即可一键启动板端批跑`
}

function handleEnqueueFromWorkbook(payload: {
  interferers: CoreInterfererSpec[]
  label: string
}) {
  batchQueue.value = [
    ...batchQueue.value,
    {
      id: `wb_${Date.now()}_${batchQueue.value.length + 1}`,
      label: payload.label,
      source_tag: 'WORKBOOK',
      interferers: payload.interferers.map((ic) => ({ ...ic })),
    },
  ]
  appliedTuneToast.value = `已从实验数据总库将配置「${payload.label}」压入批量批跑队列（当前共 ${batchQueue.value.length} 组）`
}

// 三相同步配对时序与高水位 (HWM) 阻塞延长剖面计算
const phaseTimelineData = computed(() => {
  const s = selectedRun.value?.metrics?.summary
  if (!s || !s.corun_mean_ms) return null
  const rds = selectedRun.value?.metrics?.rounds || []
  const solo = Number(s.solo_mean_ms || 1)
  const ovh = Number(s.overhead_mean_ms || 0)
  const net = Number(s.net_delay_mean_ms || 0)
  const corunMean = Number(s.corun_mean_ms || solo + ovh + net)
  const hwmRaw =
    Number(s.slow_and_steady?.corun_max_ms || 0) ||
    (rds.length ? Math.max(...rds.map((x) => x.corun_ms)) : corunMean)
  const hwm = Math.max(corunMean, Number(hwmRaw.toFixed(3)))
  const p95 = Number(s.slow_and_steady?.corun_p95_ms || corunMean)
  const scaleMax = Math.max(hwm * 1.12, 1)

  const pct = (v: number) => Number(Math.min(100, Math.max(0, (v / scaleMax) * 100)).toFixed(2))
  const ticks = [0, 0.25, 0.5, 0.75, 1.0].map((r) => ({
    pct: r * 100,
    ms: (scaleMax * r).toFixed(2),
  }))

  const activeDaemons = interferers.value.slice(0, 3).map((ic) => ({
    coreId: ic.core_id,
    enabled: ic.enabled,
    label: ic.enabled ? `${primShortLabel[ic.primitive] || ic.primitive} (${ic.working_set_kb}KiB)` : 'IDLE',
  }))

  return {
    solo,
    ovh,
    net,
    corunMean,
    p95,
    hwm,
    hwmIf: Number((hwm / Math.max(0.001, solo)).toFixed(3)),
    soloW: pct(solo),
    ovhW: pct(ovh),
    netW: pct(net),
    p95X: pct(p95),
    hwmX: pct(hwm),
    ticks,
    activeDaemons,
  }
})

// 端到端执行时间剖面与高水位 (HWM) 数据总表
const timingProfileRows = computed(() => {
  return chartRuns.value.map((r) => {
    const s = r.metrics.summary!
    const ss = s.slow_and_steady
    const rds = r.metrics.rounds || []
    const solo = Number(s.solo_mean_ms || 0)
    const hwm =
      Number(ss?.corun_max_ms || 0) ||
      (rds.length ? Math.max(...rds.map((pt) => pt.corun_ms)) : Number(s.corun_mean_ms || 0))
    const minCorun = rds.length ? Math.min(...rds.map((pt) => pt.corun_ms)) : Number(s.corun_mean_ms || 0)
    return {
      run: r,
      id: r.id,
      name: r.name.replace(/^\[演示\]\s*/, ''),
      isDemo: Boolean(r.is_demo),
      nLabel: `${s.trimmed_rounds}/${s.total_rounds}`,
      soloMs: solo.toFixed(3),
      ovhMs: Number(s.overhead_mean_ms || 0).toFixed(3),
      minMs: minCorun.toFixed(3),
      meanMs: Number(s.corun_mean_ms || 0).toFixed(3),
      p50Ms: Number(ss?.corun_p50_ms || s.corun_mean_ms || 0).toFixed(3),
      p95Ms: Number(ss?.corun_p95_ms || s.corun_mean_ms || 0).toFixed(3),
      p95Ci: ss?.p95_ci95 ? `[${ss.p95_ci95[0]}×, ${ss.p95_ci95[1]}×]` : '—',
      hwmMs: hwm.toFixed(3),
      hwmIf: (hwm / Math.max(0.001, solo)).toFixed(3),
      netMs: Number(s.net_delay_mean_ms || 0).toFixed(3),
      netPct: Number(s.net_delay_pct || 0).toFixed(2),
      ifTrim: Number(s.slowdown_ratio || 1).toFixed(3),
      cvPct: ss?.cv_pct !== undefined ? `${ss.cv_pct}%` : `±${s.net_delay_std_ms}ms`,
      pVal: Number(s.p_value || 0).toFixed(4),
      sig: Boolean(s.significant_3pct),
      highJitter: !s.significant_3pct && Math.abs(Number(s.net_delay_pct || 0)) >= 3.0,
    }
  })
})

function exportSelectedCsv() {
  const r = selectedRun.value
  if (!r || !r.metrics?.rounds?.length) return
  const header = 'round,solo_ms,idle_bg_ms,overhead_ms,corun_ms,net_delay_ms,slowdown,temp_c\n'
  const body = r.metrics.rounds
    .map(
      (pt) =>
        `${pt.round},${pt.solo_ms},${pt.idle_bg_ms},${pt.overhead_ms},${pt.corun_ms},${pt.net_delay_ms},${pt.slowdown},${pt.temp_c}`,
    )
    .join('\n')
  const blob = new Blob([header + body], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `contention_run_${r.id}_${r.name.replace(/\s+/g, '_')}.csv`
  a.click()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <div class="studio-page">
    <!-- 顶部实验仪器主控栏 -->
    <div class="studio-hero card">
      <div class="hero-top">
        <div>
          <div class="inst-eyebrow">MULTICORE SHARED-MEMORY INTERFERENCE &amp; TIMING WORKBENCH</div>
          <h2>多核共享存储争用注入、计时剖面与自动调参实验台</h2>
          <p class="hero-sub">
            支持逐核独立配置访存干扰原语或自定义 C11 循环、三相同步配对测量（剥离调度开销 <code>O</code> 提取净争用延迟 <code>ΔT</code>）、观测高水位上界（<code>HWM</code>）分析及跨基准库自动调参。
          </p>
        </div>
        <div class="hero-actions" v-if="studioTab === 'manual'">
          <button class="btn-demo" @click="loadPi4ShowcaseDemo" title="载入 Cortex-A72 标准配对实测样本集">
            加载 Pi4 实测样本
          </button>
          <button class="btn-code" @click="toggleCodeDrawer('c_asm')">
            {{ showCodeDrawer && codeDrawerMode === 'c_asm' ? '收起 C11/汇编对照' : 'C11 ↔ ARM64 汇编对照' }}
          </button>
          <button class="btn-code" @click="toggleCodeDrawer('c_diff')">
            {{ showCodeDrawer && codeDrawerMode === 'c_diff' ? '收起 C11 编辑' : 'C11 源码定制' }}
          </button>
          <button
            type="button"
            class="btn-cli-toggle"
            :class="{ active: showInlineCli }"
            @click="showInlineCli = !showInlineCli"
          >
            {{ showInlineCli ? '收起 Linux CLI' : 'Linux CLI 终端' }}
          </button>
          <button
            type="button"
            class="btn-queue"
            title="将当前逐核干扰配置（含自定义 C 循环）压入批量实验队列"
            @click="enqueueCurrentConfigToBatch"
          >
            + 加入批跑队列 ({{ batchQueue.length }})
          </button>
          <button
            class="btn-launch"
            :disabled="launching || !selectedBoardId"
            @click="launchOnBoard"
          >
            {{ launching ? '正在下发测量...' : '下发板端执行测量' }}
          </button>
        </div>
      </div>

      <!-- 四工作流模式切换标签栏 -->
      <div class="mode-tabs">
        <button
          type="button"
          class="mode-tab-btn"
          :class="{ active: studioTab === 'manual' }"
          @click="studioTab = 'manual'"
        >
          <span class="mt-title">01 // 逐核干扰注入与配对精测</span>
          <span class="mt-desc">原语图解 · 左右对照 C11 编辑 · 三相时序与高水位 (HWM) 剖面</span>
        </button>
        <button
          type="button"
          class="mode-tab-btn"
          :class="{ active: studioTab === 'batch' }"
          @click="studioTab = 'batch'"
        >
          <span class="mt-title">
            02 // 批量矩阵注入与板端批跑
            <em v-if="batchQueue.length > 0" class="q-badge">{{ batchQueue.length }}组待跑</em>
          </span>
          <span class="mt-desc">M 款程序 × N 组参数扫描/正交套件 · 单次编译无人值守连续批跑</span>
        </button>
        <button
          type="button"
          class="mode-tab-btn"
          :class="{ active: studioTab === 'autotune' }"
          @click="studioTab = 'autotune'"
        >
          <span class="mt-title">03 // C 基准程序库与多核自动调参</span>
          <span class="mt-desc">基准代码左右对照定制 · 异构覆盖套件合成 / 通道扫描 / 演化寻优</span>
        </button>
        <button
          type="button"
          class="mode-tab-btn"
          :class="{ active: studioTab === 'analytics' }"
          @click="studioTab = 'analytics'"
        >
          <span class="mt-title">04 // 多核时序剖面与 HEM 报告</span>
          <span class="mt-desc">ETP 频率直方图 · 场景箱线 HWM 包络 · 四核泳道与总线负载轨</span>
        </button>
        <button
          type="button"
          class="mode-tab-btn"
          :class="{ active: studioTab === 'workbook' }"
          @click="studioTab = 'workbook'"
        >
          <span class="mt-title">05 // 实验数据总库与透视整理</span>
          <span class="mt-desc">8维筛选 · 星标课题归组 · 二维交叉透视 · A/B 差分与五格式导出</span>
        </button>
        <button
          type="button"
          class="mode-tab-btn"
          :class="{ active: studioTab === 'cli' }"
          @click="studioTab = 'cli'"
        >
          <span class="mt-title">06 // Linux CLI 命令行接口</span>
          <span class="mt-desc">lab-ctl POSIX 命令 · 等价 gcc/taskset/perf 命令栏 · ARM64 反汇编</span>
        </button>
      </div>

      <!-- 目标板卡与轮次参数栏 -->
      <div class="config-strip">
        <div class="cs-field">
          <label>受测硬件节点：</label>
          <select v-model.number="selectedBoardId">
            <option :value="0" disabled>请选择开发板</option>
            <option v-for="b in boards" :key="b.id" :value="b.id">
              {{ b.name }} ({{ b.status }} · {{ b.hw_info?.cpu_cores || 4 }}C · LLC={{ b.hw_info?.llc_kb || 1024 }}KiB)
            </option>
          </select>
        </div>
        <template v-if="studioTab === 'manual'">
          <div class="cs-field grow">
            <label>实验记录标识：</label>
            <input v-model="runName" placeholder="如: RPi4_3C_Hetero_vs_Solo" />
          </div>
          <div class="cs-field">
            <label>配对轮次 N：</label>
            <select v-model.number="rounds">
              <option :value="4">N = 4 (快速校验)</option>
              <option :value="6">N = 6 (去极值标准)</option>
              <option :value="8">N = 8 (配对 t 检验)</option>
              <option :value="12">N = 12 (分位数稳态)</option>
            </select>
          </div>
          <label class="pmu-chk" title="主计时结束后独立运行 perf stat -C 0 采集硬件性能事件 (HEM/PMU)，不干扰主计时">
            <input type="checkbox" v-model="collectPmu" />
            采集 HEM / perf PMU
          </label>
        </template>
        <div v-else class="cs-hw-summary">
          <span>归一化容量基准：<code>C_LLC = {{ boardLlcKb }} KiB</code></span>
          <span>拓扑核数：<code>{{ boardCores }} Cores (1 UUT + {{ boardCores - 1 }} Interferers)</code></span>
          <span v-if="currentBoard?.hw_info?.governor">CPUFreq：<code>{{ currentBoard.hw_info.governor }}</code></span>
        </div>
      </div>

      <div v-if="appliedTuneToast && studioTab === 'manual'" class="ok-toast-box">
        <span>[CONFIG-LOADED] {{ appliedTuneToast }}</span>
        <button @click="appliedTuneToast = ''">✕</button>
      </div>

      <div v-if="highExternalLoad" class="load-warn-box">
        [LOAD-WARN] <strong>检测到受测节点当前存在外部背景负载（LoadAvg: {{ highExternalLoad }}）</strong>：板端可能有其他终端进程占用核心，建议前往 <router-link to="/ai-agent">诊断助手</router-link> 核查活跃进程后再启动精密计时。
      </div>

      <div v-if="errorBanner" class="err-box">
        <span>[ERR] {{ errorBanner }}</span>
        <button @click="errorBanner = ''">✕</button>
      </div>
    </div>

    <template v-if="studioTab === 'manual'">
    <!-- 内嵌快捷 Linux CLI 等价命令栏与交互终端（可随时展开与逐核参数联动） -->
    <div v-if="showInlineCli" class="card inline-cli-card">
      <LinuxCliConsole
        :board="currentBoard"
        :board-id="selectedBoardId"
        :rounds="rounds"
        :collect-pmu="collectPmu"
        :victim="victim"
        :interferers="interferers"
        @run-triggered="reloadCatalogForBoard"
      />
    </div>

    <!-- 一键场景预设栏 -->
    <div class="presets-bar card" v-if="presets.length > 0">
      <span class="p-title">标准场景预设 (按 <code>C_LLC={{ boardLlcKb }}KiB</code> 归一化)：</span>
      <div class="p-list">
        <button
          v-for="p in presets"
          :key="p.key"
          class="preset-btn"
          :title="p.desc"
          @click="applyPreset(p)"
        >
          {{ p.name }}
        </button>
      </div>
    </div>

    <!-- 可展开的八类干扰原语代码图解库 -->
    <div class="atlas-card card">
      <div class="atlas-bar">
        <div class="atlas-left">
          <span class="atlas-title">干扰原语访存机理图谱：</span>
          <div class="atlas-pills">
            <button
              v-for="ap in atlasPrimList"
              :key="ap.key"
              type="button"
              class="atlas-pill"
              :class="{ active: showPrimitiveAtlas && atlasPrimitiveKey === ap.key }"
              :style="
                showPrimitiveAtlas && atlasPrimitiveKey === ap.key
                  ? { background: '#1e3a5f', borderColor: '#1e3a5f', color: '#fff' }
                  : {}
              "
              @click="openAtlasForPrimitive(ap.key)"
            >
              {{ ap.label }}
            </button>
          </div>
        </div>
        <button type="button" class="btn-atlas-toggle" @click="showPrimitiveAtlas = !showPrimitiveAtlas">
          {{ showPrimitiveAtlas ? '▾ 收起原语图谱' : '▸ 展开原语代码图解' }}
        </button>
      </div>

      <div v-if="showPrimitiveAtlas" class="atlas-body">
        <div class="atlas-apply-strip">
          <span>当前检视原语：<strong>{{ primShortLabel[atlasPrimitiveKey] || atlasPrimitiveKey }}</strong></span>
          <div class="atlas-apply-btns">
            <span>载入至指定后台核：</span>
            <button
              v-for="ic in interferers"
              :key="'ap-c-' + ic.core_id"
              type="button"
              class="btn-apply-core"
              @click="applyAtlasToCore(ic.core_id)"
            >
              应用至 Core {{ ic.core_id }}
            </button>
          </div>
        </div>

        <InterferenceCodeVisualizer
          :primitive="atlasPrimitiveKey"
          :core-label="primShortLabel[atlasPrimitiveKey] || '干扰原语'"
          :working-set-kb="
            Math.max(
              64,
              Math.round(
                boardLlcKb * (atlasPrimList.find((x) => x.key === atlasPrimitiveKey)?.wsMult || 1),
              ),
            )
          "
          :llc-kb="boardLlcKb"
          :stride-bytes="atlasPrimList.find((x) => x.key === atlasPrimitiveKey)?.stride || 64"
          :access-mode="atlasPrimList.find((x) => x.key === atlasPrimitiveKey)?.mode || 'write'"
          :duty-pct="atlasPrimList.find((x) => x.key === atlasPrimitiveKey)?.duty || 75"
          :custom-c-code="interfererRefMap[interfererRefKey].code"
        />
      </div>
    </div>

    <!-- 主工作区：左侧严谨白底工程框图 + 右侧逐核程序植入控制台 -->
    <div class="composer-grid">
      <!-- 左：静态清晰的多核片上共享存储通道框图 -->
      <div class="soc-card card">
        <div class="sec-head">
          <h3>片上共享存储层次与激活争用通道</h3>
          <span class="hw-tag" v-if="currentBoard">
            {{ currentBoard.hw_info?.model || currentBoard.name }} · {{ boardCores }}C
          </span>
        </div>

        <svg viewBox="0 0 460 326" class="soc-svg">
          <!-- 外框 -->
          <rect x="4" y="4" width="452" height="318" rx="3" fill="#f8fafc" stroke="#94a3b8" stroke-width="1.4" />
          <text x="16" y="23" fill="#334155" font-size="10.5" font-weight="700" font-family="Consolas, monospace">
            SoC SHARED MEMORY HIERARCHY // CHANNEL TOPOLOGY
          </text>

          <!-- Core 0 (UUT / Victim) -->
          <g transform="translate(16, 38)">
            <rect width="100" height="62" rx="2" fill="#ecfdf5" stroke="#0f766e" stroke-width="1.8" />
            <text x="50" y="18" text-anchor="middle" fill="#0f766e" font-size="11" font-weight="700" font-family="Consolas, monospace">
              CPU 0 [UUT]
            </text>
            <text x="50" y="35" text-anchor="middle" fill="#1e293b" font-size="9.5" font-weight="600">
              {{ victim.kind }}
            </text>
            <text x="50" y="50" text-anchor="middle" fill="#475569" font-size="9" font-family="Consolas, monospace">
              {{ victim.working_set_kb }}K / {{ victim.iterations }}x
            </text>
          </g>

          <!-- Core 1..3 (Interference Daemons) -->
          <g
            v-for="(ic, idx) in interferers.slice(0, 3)"
            :key="ic.core_id"
            :transform="`translate(${126 + idx * 107}, 38)`"
          >
            <rect
              width="98"
              height="62"
              rx="2"
              :fill="ic.enabled ? '#fef2f2' : '#f1f5f9'"
              :stroke="ic.enabled ? '#b91c1c' : '#94a3b8'"
              :stroke-width="ic.enabled ? 1.8 : 1.1"
              :stroke-dasharray="ic.enabled ? 'none' : '4 2'"
            />
            <text
              x="49"
              y="18"
              text-anchor="middle"
              :fill="ic.enabled ? '#991b1b' : '#64748b'"
              font-size="11"
              font-weight="700"
              font-family="Consolas, monospace"
            >
              CPU {{ ic.core_id }} [{{ ic.enabled ? 'ON' : 'OFF' }}]
            </text>
            <text
              x="49"
              y="35"
              text-anchor="middle"
              :fill="ic.enabled ? '#1e293b' : '#64748b'"
              font-size="9.5"
              font-weight="600"
            >
              {{ ic.enabled ? primShortLabel[ic.primitive] || ic.primitive : 'IDLE' }}
            </text>
            <text x="49" y="50" text-anchor="middle" fill="#475569" font-size="9" font-family="Consolas, monospace">
              {{ ic.enabled ? `${ic.working_set_kb}K / +${ic.stride_bytes}B` : '0 KiB' }}
            </text>
          </g>

          <!-- 垂直静态信号连线 -->
          <line x1="66" y1="100" x2="66" y2="154" stroke="#0f766e" stroke-width="1.8" />
          <template v-for="(ic, idx) in interferers.slice(0, 3)" :key="'line-' + ic.core_id">
            <path
              v-if="ic.enabled"
              :d="`M ${175 + idx * 107} 100 L ${175 + idx * 107} 130 L 245 130 L 245 154`"
              stroke="#b91c1c"
              stroke-width="1.7"
              fill="none"
            />
          </template>

          <!-- Layer 1: MMU / Shared TLB -->
          <g transform="translate(16, 154)">
            <rect
              width="136"
              height="44"
              rx="2"
              :fill="activeHwLayers.tlb ? '#ede9fe' : '#ffffff'"
              :stroke="activeHwLayers.tlb ? '#6d28d9' : '#64748b'"
              :stroke-width="activeHwLayers.tlb ? 1.8 : 1.2"
            />
            <text x="68" y="18" text-anchor="middle" fill="#0f172a" font-size="10.5" font-weight="700">
              MMU / dTLB 页表单元
            </text>
            <text x="68" y="34" text-anchor="middle" :fill="activeHwLayers.tlb ? '#5b21b6' : '#64748b'" font-size="9" font-family="Consolas, monospace">
              {{ activeHwLayers.tlb ? '[CONTENDED] 跨页遍历' : '[NOMINAL] 常规命中' }}
            </text>
          </g>

          <!-- Layer 2: Shared LLC -->
          <g transform="translate(162, 154)">
            <rect
              width="282"
              height="44"
              rx="2"
              :fill="activeHwLayers.llc ? '#fee2e2' : '#ffffff'"
              :stroke="activeHwLayers.llc ? '#b91c1c' : '#64748b'"
              :stroke-width="activeHwLayers.llc ? 1.8 : 1.2"
            />
            <text x="141" y="18" text-anchor="middle" fill="#0f172a" font-size="10.5" font-weight="700">
              Shared LLC 末级缓存 ({{ boardLlcKb }} KiB)
            </text>
            <text x="141" y="34" text-anchor="middle" :fill="activeHwLayers.llc ? '#991b1b' : '#64748b'" font-size="9" font-family="Consolas, monospace">
              {{ activeHwLayers.llc ? '[CONTENDED] 缓存集替换与回写压力' : '[NOMINAL] 无额外驱逐' }}
            </text>
          </g>

          <line x1="230" y1="198" x2="230" y2="216" :stroke="activeHwLayers.bus ? '#1d4ed8' : '#94a3b8'" stroke-width="1.8" />

          <!-- Layer 3: Interconnect Bus & MC Queue -->
          <g transform="translate(16, 216)">
            <rect
              width="428"
              height="38"
              rx="2"
              :fill="activeHwLayers.bus ? '#dbeafe' : '#ffffff'"
              :stroke="activeHwLayers.bus ? '#1d4ed8' : '#64748b'"
              :stroke-width="activeHwLayers.bus ? 1.8 : 1.2"
            />
            <text x="214" y="23" text-anchor="middle" fill="#0f172a" font-size="10.5" font-weight="700">
              片上互连总线 &amp; 内存控制器队列 (AXI / MC FIFO)
              {{ activeHwLayers.bus ? ' // [ACTIVE]' : ' // [IDLE]' }}
            </text>
          </g>

          <line x1="230" y1="254" x2="230" y2="270" :stroke="activeHwLayers.dram ? '#b45309' : '#94a3b8'" stroke-width="1.8" />

          <!-- Layer 4: DRAM Banks & Row Buffers -->
          <g transform="translate(16, 270)">
            <rect
              width="428"
              height="38"
              rx="2"
              :fill="activeHwLayers.dram ? '#fef3c7' : '#ffffff'"
              :stroke="activeHwLayers.dram ? '#b45309' : '#64748b'"
              :stroke-width="activeHwLayers.dram ? 1.8 : 1.2"
            />
            <text x="214" y="23" text-anchor="middle" fill="#0f172a" font-size="10.5" font-weight="700">
              DRAM 存储体与行缓冲器 (Banks &amp; Row Buffers)
              {{ activeHwLayers.dram ? ' // [ROW-CONFLICT]' : ' // [NOMINAL]' }}
            </text>
          </g>
        </svg>

        <div class="formula-tip">
          <strong>三相配对净干扰延迟剥离公式：</strong>
          <span class="math-line">ΔT = max(0, T<sub>corun</sub> − O<sub>sched</sub> − T<sub>solo</sub>)</span>
          <small>每轮配对采集单核基线 T_solo、后台线程空转同步开销 O_sched 与并发耗时 T_corun。</small>
        </div>
      </div>

      <!-- 右：逐核干扰与被测程序编排台 -->
      <div class="cores-editor card">
        <div class="sec-head">
          <h3>逐核负载与干扰原语配置（CPU 0 受测核 + CPU 1..{{ boardCores - 1 }} 干扰核）</h3>
          <button type="button" class="btn-vis-all" @click="toggleAllCoreVisuals">
            {{ allActiveCoresExpanded ? '▾ 收起全部核图解' : '▸ 展开全部核代码图解' }}
          </button>
        </div>

        <!-- Core 0 被测程序配置框 -->
        <div class="core0-box">
          <div class="c-head">
            <span class="core-pill victim">CPU 0 [UUT] · 受测主核 (独占亲和性绑定)</span>
            <button
              v-if="victim.kind !== 'shell_cmd'"
              type="button"
              class="btn-vis-toggle victim"
              :class="{ open: expandedCoreVisuals[0] }"
              @click="toggleCoreVisual(0)"
            >
              {{ expandedCoreVisuals[0] ? '▾ 收起受测代码图解' : '▸ 展开受测代码图解' }}
            </button>
          </div>
          <div class="c0-grid">
            <div class="fg span-2">
              <label>受测基准负载类型</label>
              <select v-model="victim.kind" @change="onVictimKindChange">
                <option v-for="vt in victimTemplates" :key="vt.key" :value="vt.key">
                  {{ vt.label }}
                </option>
              </select>
            </div>
            <div class="fg" v-if="victim.kind !== 'shell_cmd'">
              <label>工作集容量 (KiB)</label>
              <input v-model.number="victim.working_set_kb" type="number" min="32" max="65536" />
            </div>
            <div class="fg" v-if="victim.kind !== 'shell_cmd'">
              <label>单轮迭代数</label>
              <input v-model.number="victim.iterations" type="number" min="1" max="500" />
            </div>
          </div>

          <div v-if="victim.kind === 'custom_c'" class="inline-code-box">
            <div class="sbs-bar">
              <span><strong>左右对照编辑 CPU 0 受测 C11 循环体</strong>（参数槽位：<code>vbuf</code>, <code>vlen</code>, <code>checksum</code>）</span>
              <div class="sbs-tools">
                <span class="sbs-diff-pill" :class="{ changed: countDiffLines(victimRefMap[victimRefKey].code, victim.custom_c_code) > 0 }">
                  {{ countDiffLines(victimRefMap[victimRefKey].code, victim.custom_c_code) > 0 ? `差异 ${countDiffLines(victimRefMap[victimRefKey].code, victim.custom_c_code)} 行` : '无差异' }}
                </span>
                <button type="button" class="sbs-reset-btn" @click="victim.custom_c_code = victimRefMap[victimRefKey].code">
                  还原基准
                </button>
              </div>
            </div>
            <div class="sbs-panes">
              <div class="sbs-pane ref">
                <div class="sbs-pane-hd">
                  <span>只读参考基准</span>
                  <select v-model="victimRefKey" class="sbs-ref-sel">
                    <option v-for="(item, k) in victimRefMap" :key="k" :value="k">{{ item.title }}</option>
                  </select>
                </div>
                <HighlightedCodePane
                  :code="victimRefMap[victimRefKey].code"
                  :compare-to="victim.custom_c_code"
                  lang="c"
                  :min-height="145"
                  :max-height="195"
                  :param-values="[victim.working_set_kb, victim.iterations]"
                  title-tag="REF CPU0"
                />
              </div>
              <div class="sbs-pane edit">
                <div class="sbs-pane-hd">
                  <span>CPU 0 可编辑受测代码（C关键词与参数位置实时高亮）</span>
                  <span class="sbs-live-tag">EDIT</span>
                </div>
                <HighlightedCodePane
                  v-model="victim.custom_c_code"
                  :compare-to="victimRefMap[victimRefKey].code"
                  editable
                  lang="c"
                  :min-height="145"
                  :max-height="195"
                  :param-values="[victim.working_set_kb, victim.iterations]"
                  title-tag="CPU0 C11"
                />
              </div>
            </div>
          </div>
          <div v-else-if="victim.kind === 'shell_cmd'" class="inline-code-box">
            <label>板端可执行命令（自动以 <code>taskset -c 0</code> 绑定 CPU 0 计时）：</label>
            <input
              v-model="victim.shell_command"
              class="shell-inp"
              placeholder="例如: /home/pxy/benchmarks/disparity /dev/shm/input.pgm"
            />
          </div>

          <InterferenceCodeVisualizer
            v-if="expandedCoreVisuals[0] && victim.kind !== 'shell_cmd'"
            primitive="victim_c"
            core-label="CPU 0 [UUT]"
            :program-title="victimTemplates.find((t) => t.key === victim.kind)?.label.split(' ')[0] || victim.kind"
            :working-set-kb="victim.working_set_kb"
            :llc-kb="boardLlcKb"
            :custom-c-code="victimEffectiveCode"
          />
        </div>

        <!-- Core 1..N-1 后台干扰核列表 -->
        <div class="bg-cores-list">
          <div
            v-for="ic in interferers"
            :key="ic.core_id"
            class="ic-card"
            :class="{ disabled: !ic.enabled }"
            :style="{ borderLeftColor: ic.enabled ? primColorMap[ic.primitive] || '#b91c1c' : '#cbd5e1' }"
          >
            <div class="ic-top">
              <label class="ic-switch">
                <input type="checkbox" v-model="ic.enabled" />
                <span class="core-pill" :class="{ off: !ic.enabled }">
                  CPU {{ ic.core_id }} · {{ ic.enabled ? 'ACTIVE' : 'IDLE' }}
                </span>
              </label>

              <select v-if="ic.enabled" v-model="ic.primitive" class="prim-select">
                <option v-for="pm in primitives" :key="pm.key" :value="pm.key">
                  {{ pm.label }} [{{ pm.target_hw }}]
                </option>
              </select>

              <button
                v-if="ic.enabled"
                type="button"
                class="btn-vis-toggle"
                :class="{ open: expandedCoreVisuals[ic.core_id] }"
                @click="toggleCoreVisual(ic.core_id)"
              >
                {{ expandedCoreVisuals[ic.core_id] ? '▾ 收起图解' : '▸ 展开代码图解' }}
              </button>
            </div>

            <div v-if="ic.enabled && ic.primitive !== 'custom_c'" class="ic-params">
              <div class="fg">
                <label>
                  工作集 (KiB)
                  <span class="quick-mults">
                    <button type="button" @click="ic.working_set_kb = Math.max(64, Math.round(boardLlcKb * 0.5))">0.5×LLC</button>
                    <button type="button" @click="ic.working_set_kb = boardLlcKb">1×LLC</button>
                    <button type="button" @click="ic.working_set_kb = boardLlcKb * 2">2×LLC</button>
                  </span>
                </label>
                <input v-model.number="ic.working_set_kb" type="number" min="16" max="65536" />
              </div>

              <div class="fg">
                <label>访问步长 Stride</label>
                <select v-model.number="ic.stride_bytes">
                  <option :value="64">64 B (缓存行连续)</option>
                  <option :value="256">256 B (跨缓存集)</option>
                  <option :value="4096">4096 B (4KiB 跨物理页)</option>
                  <option :value="8192">8192 B (8KiB DRAM 跨行)</option>
                  <option :value="16384">16384 B (16KiB 同 Bank 跨行)</option>
                </select>
              </div>

              <div class="fg" v-if="ic.primitive === 'tim_duty_mixer'">
                <label>通道注入占空比 (%)</label>
                <select v-model.number="ic.duty_pct">
                  <option :value="25">25% (低占空比)</option>
                  <option :value="50">50% (半载占空比)</option>
                  <option :value="75">75% (高耦合未饱和)</option>
                  <option :value="100">100% (持续满载)</option>
                </select>
              </div>
              <div class="fg" v-else-if="ic.primitive === 'asm_micro'">
                <label>ARMv8-A 内联汇编指令序列</label>
                <select v-model="ic.access_mode">
                  <option value="write">STR + DC CIVAC + DSB ISH (PoC 脏刷回写)</option>
                  <option value="read_write">LDAXR / STLXR (LL/SC 独占监视器总线锁)</option>
                  <option value="random">STNP + DC CIVAC + DSB ISH (非临时流写)</option>
                  <option value="read">LDR + DSB ISHLD (抑制乱序重叠加载)</option>
                </select>
              </div>
              <div class="fg" v-else>
                <label>访存读写模式</label>
                <select v-model="ic.access_mode">
                  <option value="write">WRITE (脏行回写)</option>
                  <option value="read">READ (连续只读流)</option>
                  <option value="random">RANDOM (伪随机跨行)</option>
                  <option value="read_write">RMW (读改写混合)</option>
                </select>
              </div>
            </div>

            <!-- 单核自定义 C / 内联汇编干扰函数左右对照编辑器 -->
            <div v-if="ic.enabled && ic.primitive === 'custom_c'" class="inline-code-box">
              <div class="sbs-bar">
                <span>
                  <strong>左右对照编辑 CPU {{ ic.core_id }} 干扰 C11 / 内联汇编代码</strong>（参数槽位：<code>buf</code>, <code>len</code>, <code>sink</code>）
                </span>
                <div class="sbs-tools">
                  <span
                    class="sbs-diff-pill"
                    :class="{ changed: countDiffLines(interfererRefMap[interfererRefKey].code, ic.custom_c_code || '') > 0 }"
                  >
                    {{
                      countDiffLines(interfererRefMap[interfererRefKey].code, ic.custom_c_code || '') > 0
                        ? `差异 ${countDiffLines(interfererRefMap[interfererRefKey].code, ic.custom_c_code || '')} 行`
                        : '无差异'
                    }}
                  </span>
                  <button
                    type="button"
                    class="sbs-reset-btn"
                    @click="ic.custom_c_code = interfererRefMap[interfererRefKey].code"
                  >
                    载入左侧模板
                  </button>
                </div>
              </div>
              <div class="sbs-panes">
                <div class="sbs-pane ref">
                  <div class="sbs-pane-hd">
                    <span>只读原语/汇编参考</span>
                    <select v-model="interfererRefKey" class="sbs-ref-sel">
                      <option v-for="(item, k) in interfererRefMap" :key="k" :value="k">{{ item.title }}</option>
                    </select>
                  </div>
                  <HighlightedCodePane
                    :code="interfererRefMap[interfererRefKey].code"
                    :compare-to="ic.custom_c_code || ''"
                    lang="c"
                    :min-height="155"
                    :max-height="215"
                    :param-values="[ic.working_set_kb, ic.stride_bytes, ic.duty_pct || 100]"
                    title-tag="REF C11/ASM"
                  />
                </div>
                <div class="sbs-pane edit">
                  <div class="sbs-pane-hd">
                    <span>CPU {{ ic.core_id }} 可编辑干扰代码（C关键词/汇编/参数位高亮）</span>
                    <span class="sbs-live-tag">EDIT</span>
                  </div>
                  <HighlightedCodePane
                    v-model="ic.custom_c_code"
                    :compare-to="interfererRefMap[interfererRefKey].code"
                    editable
                    lang="c"
                    :min-height="155"
                    :max-height="215"
                    :param-values="[ic.working_set_kb, ic.stride_bytes, ic.duty_pct || 100]"
                    :title-tag="`CPU${ic.core_id} C11/ASM`"
                  />
                </div>
              </div>
            </div>

            <!-- 可展开的该核干扰代码访存几何与硬件冲击直观图示 -->
            <InterferenceCodeVisualizer
              v-if="ic.enabled && expandedCoreVisuals[ic.core_id]"
              :primitive="ic.primitive"
              :core-label="`CPU ${ic.core_id}`"
              :working-set-kb="ic.working_set_kb"
              :llc-kb="boardLlcKb"
              :stride-bytes="ic.stride_bytes"
              :access-mode="ic.access_mode"
              :duty-pct="ic.duty_pct"
              :custom-c-code="ic.custom_c_code"
            />
          </div>
        </div>
      </div>
    </div>

    <!-- 可展开的完整板端 C11 同步测量源码 ↔ ARM64 汇编 / 定制源码左右对照检视抽屉 -->
    <div v-if="showCodeDrawer" class="code-drawer card">
      <div class="cd-head">
        <div>
          <h3>
            {{
              codeDrawerMode === 'c_asm'
                ? `板端 C11 逐核绑核源码 ↔ ${asmArchLabel} 汇编指令左右对照检视器`
                : '板端 C11 逐核亲和性绑定与三相配对计时完整源码（左右对照定制编辑）'
            }}
          </h3>
          <p v-if="codeDrawerMode === 'c_asm'">
            左栏展示注入硬件参数后的完整 C11 测量源码，右栏对应展示各核关键循环的 ARMv8-A 汇编指令序列、寄存器绑定与 <code>[PARAM]</code> 参数槽位（支持一键调用开发板真实 <code>gcc -O2 -S</code> 提取）。
          </p>
          <p v-else>
            左栏保留系统生成的标准 C11 基准源码，右栏支持直接手工定制并下发至 <code>/dev/shm</code> 以 <code>gcc -O2 -std=c11 -pthread</code> 编译执行。
          </p>
        </div>
        <div class="cd-btns">
          <div class="drawer-mode-switch">
            <button
              type="button"
              class="dm-btn"
              :class="{ active: codeDrawerMode === 'c_asm' }"
              @click="codeDrawerMode = 'c_asm'"
            >
              C11 ↔ ARM64 汇编对照
            </button>
            <button
              type="button"
              class="dm-btn"
              :class="{ active: codeDrawerMode === 'c_diff' }"
              @click="codeDrawerMode = 'c_diff'"
            >
              C11 源码定制编辑
            </button>
          </div>

          <template v-if="codeDrawerMode === 'c_asm'">
            <span class="sbs-diff-pill dark" :class="{ changed: asmLiveOnBoard }">
              {{ asmLiveOnBoard ? 'LIVE BOARD gcc -O2 -S' : 'ANNOTATED ARMv8-A' }}
            </span>
            <button
              type="button"
              class="btn-sm asm-live-btn"
              :disabled="loadingAsm || !selectedBoardId"
              @click="fetchLiveBoardAsm"
            >
              {{ loadingAsm ? '正在板端编译提取...' : '实板 gcc -O2 -S 提取汇编' }}
            </button>
          </template>

          <template v-else>
            <span
              class="sbs-diff-pill dark"
              :class="{ changed: countDiffLines(generatedBaselineCode || previewCode, previewCode) > 0 }"
            >
              {{
                countDiffLines(generatedBaselineCode || previewCode, previewCode) > 0
                  ? `已修改 ${countDiffLines(generatedBaselineCode || previewCode, previewCode)} 行`
                  : '与生成基准一致'
              }}
            </span>
            <label class="edit-toggle">
              <input type="checkbox" v-model="useCustomFullSource" />
              按右栏修改稿下发
            </label>
            <button
              v-if="countDiffLines(generatedBaselineCode || previewCode, previewCode) > 0"
              class="btn-sm"
              @click="previewCode = generatedBaselineCode; useCustomFullSource = false"
            >
              还原基准源码
            </button>
          </template>

          <button class="btn-sm" :disabled="loadingCode" @click="refreshCodePreview">
            {{ loadingCode ? '同步生成中...' : '按当前参数重新生成' }}
          </button>
        </div>
      </div>

      <!-- 对照视图 1：C11 源码 ↔ ARM64 汇编指令左右并排检视 -->
      <div v-if="codeDrawerMode === 'c_asm'" class="sbs-panes full-drawer-panes">
        <div class="sbs-pane ref">
          <div class="sbs-pane-hd">
            <span>C11 多核同步测量源码 ({{ (previewCode || generatedBaselineCode).split('\n').length }} 行)</span>
            <span class="sbs-ro-tag">ISO C11 + INLINE ASM</span>
          </div>
          <HighlightedCodePane
            :code="previewCode || generatedBaselineCode"
            lang="c"
            :min-height="360"
            :max-height="440"
            :param-values="studioParamHighlightValues"
            title-tag="C11 RUNNER"
          />
        </div>
        <div class="sbs-pane edit">
          <div class="sbs-pane-hd">
            <span>{{ asmArchLabel }} ({{ asmPreviewCode.split('\n').length }} 行)</span>
            <span class="sbs-live-tag">{{ asmLiveOnBoard ? 'GCC -O2 -S LIVE' : 'AARCH64 ASM' }}</span>
          </div>
          <HighlightedCodePane
            :code="asmPreviewCode"
            lang="asm"
            :min-height="360"
            :max-height="440"
            :param-values="studioParamHighlightValues"
            title-tag="ARMv8-A ASM"
          />
        </div>
      </div>

      <!-- 对照视图 2：C11 生成基准 ↔ 手工定制修改稿左右对照编辑 -->
      <div v-else class="sbs-panes full-drawer-panes">
        <div class="sbs-pane ref">
          <div class="sbs-pane-hd">
            <span>只读基准 · 自动生成的 C11 标准源码 ({{ (generatedBaselineCode || previewCode).split('\n').length }} 行)</span>
            <span class="sbs-ro-tag">BASELINE</span>
          </div>
          <HighlightedCodePane
            :code="generatedBaselineCode || previewCode"
            :compare-to="previewCode"
            lang="c"
            :min-height="360"
            :max-height="440"
            :param-values="studioParamHighlightValues"
            title-tag="BASELINE C11"
          />
        </div>
        <div class="sbs-pane edit">
          <div class="sbs-pane-hd">
            <span>定制下发稿 · C 关键词、汇编指令与参数槽位实时高亮 ({{ previewCode.split('\n').length }} 行)</span>
            <span class="sbs-live-tag">{{ useCustomFullSource ? 'CUSTOM ACTIVE' : 'EDITABLE' }}</span>
          </div>
          <HighlightedCodePane
            v-model="previewCode"
            :compare-to="generatedBaselineCode || previewCode"
            editable
            lang="c"
            :min-height="360"
            :max-height="440"
            :param-values="studioParamHighlightValues"
            title-tag="CUSTOM C11"
            @update:model-value="useCustomFullSource = true"
          />
        </div>
      </div>
    </div>

    <!-- 基于 HEM/PMU 与主从事务模型的共享资源占用率与争用通道图示 -->
    <PmuResourceDiagram
      :topology="activePmuTopology"
      title="HEM / PMU 共享资源使用率与主从事务争用路径图"
    />

    <!-- ===== 实验室计时剖面、三相并发时序与高水位 (HWM) 数据区 ===== -->
    <div class="results-section" v-if="selectedRun || allDisplayRuns.length > 0">
      <!-- 运行状态提示条 -->
      <div v-if="selectedRun?.status === 'running'" class="running-banner card">
        <div class="rb-left">
          <span class="spinner"></span>
          <div>
            <strong>[RUNNING] 节点独占测量中：{{ selectedRun.name }}</strong>
            <p>{{ selectedRun.metrics?.phase || '正在执行三相同步配对计时（后台巡检已静默保护）...' }}</p>
          </div>
        </div>
        <button class="btn-stop" :disabled="stopping" @click="handleStopRun">
          {{ stopping ? '正在中止...' : '中止测量' }}
        </button>
      </div>

      <!-- 编译或连接报错直显框 -->
      <div v-if="selectedRun?.status === 'failed'" class="fail-card card">
        <h4>[EXEC-FAILED] 测量未完成（单次快速失败，未重复重试）：</h4>
        <pre>{{ selectedRun.error_reason || selectedRun.log || '未知错误' }}</pre>
      </div>

      <!-- 核心统计指标仪器读数栏 -->
      <div
        v-if="selectedRun?.status === 'completed' && selectedRun.metrics?.summary"
        class="kpi-grid"
      >
        <div class="kpi-card solo">
          <span class="kpi-lbl">SOLO BASELINE // T<sub>solo</sub></span>
          <span class="kpi-val">{{ selectedRun.metrics.summary.solo_mean_ms }} <small>ms</small></span>
          <span class="kpi-sub">
            去极值有效样本: {{ selectedRun.metrics.summary.trimmed_rounds }}/{{ selectedRun.metrics.summary.total_rounds }} 轮
          </span>
        </div>

        <div class="kpi-card warn">
          <span class="kpi-lbl">CO-RUN MEAN &amp; HWM // T<sub>corun</sub></span>
          <span class="kpi-val">
            {{ selectedRun.metrics.summary.corun_mean_ms }} <small>ms</small>
            <em class="badge-slow">IF {{ selectedRun.metrics.summary.slowdown_ratio }}×</em>
          </span>
          <span class="kpi-sub">
            HWM 观测上界: {{ phaseTimelineData?.hwm }} ms ({{ phaseTimelineData?.hwmIf }}×) · O={{ selectedRun.metrics.summary.overhead_mean_ms }}ms
          </span>
        </div>

        <div class="kpi-card danger">
          <span class="kpi-lbl">NET CONTENTION DELAY // ΔT</span>
          <span class="kpi-val">
            +{{ selectedRun.metrics.summary.net_delay_mean_ms }} <small>ms</small>
            <em class="badge-pct">+{{ selectedRun.metrics.summary.net_delay_pct }}%</em>
          </span>
          <span class="kpi-sub">
            样本标准差 σ = ±{{ selectedRun.metrics.summary.net_delay_std_ms }} ms
          </span>
        </div>

        <div
          class="kpi-card"
          :class="
            selectedRun.metrics.summary.significant_3pct
              ? 'ok'
              : Math.abs(Number(selectedRun.metrics.summary.net_delay_pct || 0)) >= 3.0
                ? 'warn'
                : ''
          "
        >
          <span class="kpi-lbl">STATISTICAL VERDICT &amp; THERMAL</span>
          <span class="kpi-val sig-text">
            {{
              selectedRun.metrics.summary.significant_3pct
                ? 'SIGNIFICANT (ΔT ≥ 3.0%, p < 0.05)'
                : Math.abs(Number(selectedRun.metrics.summary.net_delay_pct || 0)) >= 3.0
                  ? 'HIGH JITTER (ΔT ≥ 3.0%, p ≥ 0.05)'
                  : 'BELOW THRESHOLD (|ΔT| < 3.0%)'
            }}
          </span>
          <span class="kpi-sub">
            t = {{ selectedRun.metrics.summary.t_stat }}, p = {{ selectedRun.metrics.summary.p_value }}
            <template v-if="selectedRun.metrics.summary.max_temp_c">
              · Peak {{ selectedRun.metrics.summary.max_temp_c }}°C
            </template>
          </span>
        </div>
      </div>

      <!-- 分位数置信区间 & HEM / perf PMU 计数器读数条 -->
      <div
        v-if="selectedRun?.status === 'completed' && (selectedRun.metrics?.summary?.slow_and_steady || selectedRun.metrics?.summary?.pmu_events)"
        class="paper-sub-strip card"
      >
        <template v-if="selectedRun.metrics.summary?.slow_and_steady">
          <span class="pss-tag">QUANTILE &amp; CI PROFILE</span>
          <span>
            P50 IF: <strong>{{ selectedRun.metrics.summary.slow_and_steady.slowdown_p50 }}×</strong>
          </span>
          <span>
            P95 IF: <strong>{{ selectedRun.metrics.summary.slow_and_steady.slowdown_p95 }}×</strong>
            (95% CI [{{ selectedRun.metrics.summary.slow_and_steady.p95_ci95[0] }}×, {{ selectedRun.metrics.summary.slow_and_steady.p95_ci95[1] }}×])
          </span>
          <span>
            CV: <strong>{{ selectedRun.metrics.summary.slow_and_steady.cv_pct }}%</strong>
          </span>
          <span>
            Wilcoxon: <code>p={{ selectedRun.metrics.summary.slow_and_steady.wilcoxon_p }}</code>
          </span>
          <span
            class="steady-chip"
            :class="{ pass: selectedRun.metrics.summary.slow_and_steady.is_steady_ci_5pct }"
          >
            {{ selectedRun.metrics.summary.slow_and_steady.is_steady_ci_5pct ? 'STEADY (CI半宽 ≤5%)' : `CI半宽 ±${selectedRun.metrics.summary.slow_and_steady.p95_ci_var_pct}%` }}
          </span>
        </template>
        <template v-if="selectedRun.metrics.summary?.pmu_events">
          <span class="pss-tag pmu">HEM / PMU</span>
          <span v-for="(val, ev) in selectedRun.metrics.summary.pmu_events" :key="ev">
            {{ ev }}: <code>{{ val.toLocaleString() }}</code>
          </span>
        </template>
      </div>

      <!-- 新增：三相同步并发时序与高水位 (HWM) 阻塞延长剖面视图 -->
      <div v-if="phaseTimelineData && selectedRun" class="phase-trace-card card">
        <div class="sec-head">
          <div>
            <h3>三相同步并发执行时序与争用延长剖面 — {{ selectedRun.name }}</h3>
            <span class="trace-sub">
              对标配对测量规程：Phase I 单核隔离基线 → Phase II 空转屏障同步开销 → Phase III 多核共运行争用窗口及 HWM 观测上界
            </span>
          </div>
          <div class="legend-row compact">
            <span><i class="lg solo"></i> T<sub>solo</sub> ({{ phaseTimelineData.solo }}ms)</span>
            <span><i class="lg ovh"></i> O<sub>sched</sub> ({{ phaseTimelineData.ovh }}ms)</span>
            <span><i class="lg net"></i> ΔT 净争用阻塞 (+{{ phaseTimelineData.net }}ms)</span>
            <span><i class="lg hwm-mark"></i> HWM 上界 ({{ phaseTimelineData.hwm }}ms / {{ phaseTimelineData.hwmIf }}×)</span>
          </div>
        </div>

        <div class="trace-lanes">
          <!-- 时间刻度尺 -->
          <div class="trace-ruler">
            <div class="lane-meta">TIME SCALE (ms)</div>
            <div class="lane-canvas ruler-canvas">
              <span
                v-for="(tk, ti) in phaseTimelineData.ticks"
                :key="ti"
                class="ruler-tick"
                :style="{ left: `${tk.pct}%` }"
              >
                {{ tk.ms }}ms
              </span>
            </div>
          </div>

          <!-- Phase I: Solo -->
          <div class="trace-row">
            <div class="lane-meta">
              <strong>PHASE I · SOLO</strong>
              <small>CPU 0 独占 · CPU 1..3 静默</small>
            </div>
            <div class="lane-canvas">
              <div class="tbar solo" :style="{ width: `${phaseTimelineData.soloW}%` }">
                CPU 0 [UUT]: {{ phaseTimelineData.solo }} ms
              </div>
            </div>
          </div>

          <!-- Phase II: Idle Barrier Overhead -->
          <div class="trace-row">
            <div class="lane-meta">
              <strong>PHASE II · BARRIER</strong>
              <small>空转同步线程开销标定</small>
            </div>
            <div class="lane-canvas">
              <div class="tbar solo" :style="{ width: `${phaseTimelineData.soloW}%` }"></div>
              <div class="tbar ovh" :style="{ width: `${Math.max(0.8, phaseTimelineData.ovhW)}%` }"></div>
              <span class="tbar-note">{{ (phaseTimelineData.solo + phaseTimelineData.ovh).toFixed(3) }} ms (O={{ phaseTimelineData.ovh }}ms)</span>
            </div>
          </div>

          <!-- Phase III: Co-Run UUT + HWM Caliper -->
          <div class="trace-row highlight">
            <div class="lane-meta">
              <strong>PHASE III · CO-RUN [UUT]</strong>
              <small>CPU 0 受争用拉伸与 HWM</small>
            </div>
            <div class="lane-canvas">
              <div class="tbar solo" :style="{ width: `${phaseTimelineData.soloW}%` }">
                T_solo
              </div>
              <div class="tbar ovh" :style="{ width: `${Math.max(0.8, phaseTimelineData.ovhW)}%` }"></div>
              <div class="tbar net" :style="{ width: `${phaseTimelineData.netW}%` }">
                +ΔT {{ phaseTimelineData.net }} ms
              </div>
              <!-- P95 & HWM 垂直卡尺标线 -->
              <div class="caliper p95" :style="{ left: `${phaseTimelineData.p95X}%` }" :title="`P95: ${phaseTimelineData.p95} ms`"></div>
              <div class="caliper hwm" :style="{ left: `${phaseTimelineData.hwmX}%` }" :title="`HWM (Max Observed): ${phaseTimelineData.hwm} ms`">
                <span>HWM {{ phaseTimelineData.hwm }}ms</span>
              </div>
            </div>
          </div>

          <!-- Phase III: Concurrent Background Interferer Lanes -->
          <div class="trace-row bg-lane">
            <div class="lane-meta">
              <strong>PHASE III · DAEMONS</strong>
              <small>CPU 1..{{ boardCores - 1 }} 并发施压窗口</small>
            </div>
            <div class="lane-canvas daemon-stack">
              <div
                v-for="dm in phaseTimelineData.activeDaemons"
                :key="dm.coreId"
                class="daemon-bar"
                :class="{ off: !dm.enabled }"
                :style="{ width: dm.enabled ? `${phaseTimelineData.hwmX}%` : '18%' }"
              >
                CPU {{ dm.coreId }}: {{ dm.label }}
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 单测结果多图表视图模式切换条 -->
      <div v-if="chartRuns.length > 0" class="studio-chart-mode-bar">
        <span class="scm-lbl">CHART DISPLAY MODE // 图表展示模式：</span>
        <button
          type="button"
          class="scm-btn"
          :class="{ active: manualChartMode === 'standard' }"
          @click="manualChartMode = 'standard'"
        >
          [双联精测视图] ETP 直方分布 + 堆叠分解 + 逐轮轨迹/ECDF/箱线
        </button>
        <button
          type="button"
          class="scm-btn"
          :class="{ active: manualChartMode === 'gallery' }"
          @click="manualChartMode = 'gallery'"
        >
          [9类多图表画廊] 四宫格总览 / 簇状柱图 / 折线 / 箱线 / 热力 / 雷达 / 帕累托 (支持 SVG/PNG 导出)
        </button>
      </div>

      <!-- 模式 B: 9 类多图表画廊对比模式 -->
      <MultiChartGallery
        v-if="chartRuns.length > 0 && manualChartMode === 'gallery'"
        :rows="studioLedgerRows"
        title="历史实测方案多类型科研图表对比台（支持一键导出 SVG 矢量图与 2× 高清 PNG）"
      />

      <!-- 模式 A: 双图并列可视化：左 = ETP 直方图 + 耗时分解堆叠图；右 = 逐轮折线 / ECDF / 箱线三合一 -->
      <div class="charts-grid" v-else-if="chartRuns.length > 0">
        <!-- 图 1：选中记录的 ETP 执行时间频率分布直方图 + 多配置耗时分解对比 -->
        <div class="chart-card card">
          <template v-if="singleRunEtpSvg && selectedRun">
            <div class="sec-head">
              <h3>执行时间频率分布剖面（ETP Histogram &amp; HWM 标尺）— {{ selectedRun.name }}</h3>
            </div>
            <div class="legend-row">
              <span><i class="lg solo"></i> Solo 隔离分布</span>
              <span><i class="lg net"></i> Co-Run 受扰分布</span>
              <span><i class="lg hwm-mark"></i> HWM 上界 ({{ singleRunEtpSvg.cHwm }}ms)</span>
            </div>
            <svg :viewBox="`0 0 ${singleRunEtpSvg.W} ${singleRunEtpSvg.H}`" class="line-svg etp-inline-svg">
              <rect
                :x="singleRunEtpSvg.padL"
                :y="singleRunEtpSvg.padT"
                :width="singleRunEtpSvg.innerW"
                :height="singleRunEtpSvg.innerH"
                fill="#fbfdff"
                stroke="#cbd5e1"
              />
              <g v-for="(yt, yi) in singleRunEtpSvg.yTicks" :key="'sy-' + yi">
                <line :x1="singleRunEtpSvg.padL" :y1="yt.y" :x2="singleRunEtpSvg.W - singleRunEtpSvg.padR" :y2="yt.y" stroke="#e2e8f0" />
                <text :x="singleRunEtpSvg.padL - 5" :y="yt.y + 3.5" text-anchor="end" font-size="9.5" fill="#475569" font-family="Consolas, monospace">
                  {{ yt.label }}
                </text>
              </g>
              <g v-for="(xt, xi) in singleRunEtpSvg.xTicks" :key="'sx-' + xi">
                <line :x1="xt.x" :y1="singleRunEtpSvg.padT" :x2="xt.x" :y2="singleRunEtpSvg.padT + singleRunEtpSvg.innerH" stroke="#edf2f7" />
                <text :x="xt.x" :y="singleRunEtpSvg.H - 8" text-anchor="middle" font-size="9.5" fill="#334155" font-family="Consolas, monospace">
                  {{ xt.label }}
                </text>
              </g>
              <g v-for="b in singleRunEtpSvg.bars" :key="b.bi">
                <rect v-if="b.sc > 0" :x="b.x" :y="b.yS" :width="b.w" :height="b.hS" fill="rgba(15, 118, 110, 0.78)" stroke="#0f766e" stroke-width="0.7" />
                <rect v-if="b.cc > 0" :x="b.x" :y="b.yC" :width="b.w" :height="b.hC" fill="rgba(217, 119, 6, 0.76)" stroke="#b45309" stroke-width="0.7" />
              </g>
              <line :x1="singleRunEtpSvg.soloX" :y1="singleRunEtpSvg.padT" :x2="singleRunEtpSvg.soloX" :y2="singleRunEtpSvg.padT + singleRunEtpSvg.innerH" stroke="#0f766e" stroke-width="1.4" stroke-dasharray="3 2" />
              <text :x="singleRunEtpSvg.soloX + 3" :y="singleRunEtpSvg.padT - 5" font-size="9.5" fill="#0f766e" font-weight="700" font-family="Consolas, monospace">
                T_solo {{ singleRunEtpSvg.sMean }}ms
              </text>
              <line :x1="singleRunEtpSvg.hwmX" :y1="singleRunEtpSvg.padT - 3" :x2="singleRunEtpSvg.hwmX" :y2="singleRunEtpSvg.padT + singleRunEtpSvg.innerH" stroke="#991b1b" stroke-width="2" />
              <text :x="singleRunEtpSvg.hwmX - 3" :y="singleRunEtpSvg.padT - 5" text-anchor="end" font-size="9.5" fill="#991b1b" font-weight="700" font-family="Consolas, monospace">
                HWM {{ singleRunEtpSvg.cHwm }}ms
              </text>
            </svg>
          </template>

          <div class="sec-head" :style="singleRunEtpSvg ? 'margin-top: 10px; padding-top: 8px; border-top: 1px dashed #cbd5e1;' : ''">
            <h3>历史方案执行时间分解对比（T<sub>solo</sub> + O<sub>sched</sub> + ΔT<sub>net</sub>）</h3>
          </div>
          <div class="legend-row">
            <span><i class="lg solo"></i> 单核基线 T<sub>solo</sub></span>
            <span><i class="lg ovh"></i> 同步开销 O<sub>sched</sub></span>
            <span><i class="lg net"></i> 净存储争用 ΔT<sub>net</sub></span>
          </div>

          <div class="stacked-bars">
            <div
              v-for="r in chartRuns"
              :key="r.id"
              class="bar-row"
              :class="{ active: selectedRun?.id === r.id }"
              @click="selectHistoryRun(r)"
            >
              <div class="bar-title">
                <strong>{{ r.name }}</strong>
                <span class="mono-num">
                  {{ r.metrics.summary?.corun_mean_ms }} ms ·
                  <em>IF {{ r.metrics.summary?.slowdown_ratio }}×</em>
                  (ΔT +{{ r.metrics.summary?.net_delay_mean_ms }} ms)
                </span>
              </div>
              <div class="bar-track">
                <div
                  class="seg solo"
                  :style="{ width: `${((r.metrics.summary?.solo_mean_ms || 0) / maxChartMs) * 100}%` }"
                  :title="`Solo: ${r.metrics.summary?.solo_mean_ms} ms`"
                ></div>
                <div
                  class="seg ovh"
                  :style="{ width: `${((r.metrics.summary?.overhead_mean_ms || 0) / maxChartMs) * 100}%` }"
                  :title="`空转开销 O: ${r.metrics.summary?.overhead_mean_ms} ms`"
                ></div>
                <div
                  class="seg net"
                  :style="{ width: `${((r.metrics.summary?.net_delay_mean_ms || 0) / maxChartMs) * 100}%` }"
                  :title="`净多核干扰 ΔT: +${r.metrics.summary?.net_delay_mean_ms} ms`"
                ></div>
              </div>
            </div>
          </div>
        </div>

        <!-- 图 2：选中记录的逐轮多视图 (轨迹折线 / ECDF 阶梯曲线 / 四分位箱线散点) -->
        <div class="chart-card card" v-if="roundSeriesSvg && selectedRun">
          <div class="sec-head">
            <h3>单次采样分布视图：{{ selectedRun.name }}</h3>
            <div class="mini-subchart-tabs">
              <button type="button" :class="{ active: singleRoundSubChart === 'trace' }" @click="singleRoundSubChart = 'trace'">
                逐轮折线
              </button>
              <button type="button" :class="{ active: singleRoundSubChart === 'ecdf' }" @click="singleRoundSubChart = 'ecdf'">
                阶梯 ECDF
              </button>
              <button type="button" :class="{ active: singleRoundSubChart === 'box' }" @click="singleRoundSubChart = 'box'">
                双箱线散点
              </button>
              <button class="btn-xs" @click="exportSelectedCsv">导出 CSV</button>
            </div>
          </div>

          <!-- 子视图 2-A: 逐轮配对轨迹折线 -->
          <template v-if="singleRoundSubChart === 'trace'">
            <div class="legend-row">
              <span><i class="lg corun-line"></i> 并发耗时 T<sub>corun</sub></span>
              <span><i class="lg solo-line"></i> 单核基线 T<sub>solo</sub></span>
              <span><i class="lg trim-dot"></i> 去极值剔除样本</span>
            </div>

            <svg :viewBox="`0 0 ${roundSeriesSvg.W} ${roundSeriesSvg.H}`" class="line-svg">
            <g v-for="(tk, i) in roundSeriesSvg.yTicks" :key="i">
              <line
                :x1="roundSeriesSvg.padL"
                :y1="tk.y"
                :x2="roundSeriesSvg.W - roundSeriesSvg.padR"
                :y2="tk.y"
                stroke="#e2e8f0"
                stroke-width="1"
              />
              <text
                :x="roundSeriesSvg.padL - 6"
                :y="tk.y + 4"
                text-anchor="end"
                fill="#64748b"
                font-size="10"
                font-family="Consolas, monospace"
              >
                {{ tk.label }}
              </text>
            </g>

            <polygon :points="roundSeriesSvg.areaPoints" fill="rgba(185, 28, 28, 0.10)" />

            <path
              :d="roundSeriesSvg.soloPath"
              fill="none"
              stroke="#0f766e"
              stroke-width="2"
              stroke-dasharray="5 3"
            />
            <path
              :d="roundSeriesSvg.corunPath"
              fill="none"
              stroke="#b91c1c"
              stroke-width="2.3"
            />

            <g v-for="nd in roundSeriesSvg.nodes" :key="nd.round">
              <circle :cx="nd.cx" :cy="nd.cySolo" r="3.2" fill="#0f766e" />
              <circle
                :cx="nd.cx"
                :cy="nd.cyCorun"
                :r="nd.isTrimmed ? 5.5 : 3.8"
                :fill="nd.isTrimmed ? '#fff' : '#b91c1c'"
                :stroke="nd.isTrimmed ? '#b45309' : '#fff'"
                :stroke-width="nd.isTrimmed ? 2.2 : 1.1"
              >
                <title>
                  R{{ nd.round }}{{ nd.isTrimmed ? ' [TRIMMED]' : '' }}: Solo={{ nd.solo_ms }}ms, Co-run={{ nd.corun_ms }}ms, ΔT=+{{ nd.net_delay_ms }}ms
                </title>
              </circle>
              <text
                :x="nd.cx"
                :y="roundSeriesSvg.H - 10"
                text-anchor="middle"
                fill="#475569"
                font-size="10"
                font-family="Consolas, monospace"
              >
                R{{ nd.round }}
              </text>
            </g>
          </svg>
          </template>

          <!-- 子视图 2-B: 单次采样 Solo vs Co-Run 经验累积分布 ECDF -->
          <template v-else-if="singleRoundSubChart === 'ecdf' && singleRoundDistSvg">
            <div class="legend-row">
              <span><i class="lg solo-line"></i> Solo 累积概率 F(t)</span>
              <span><i class="lg corun-line"></i> Co-Run 累积概率 F(t)</span>
            </div>
            <svg :viewBox="`0 0 ${singleRoundDistSvg.W} ${singleRoundDistSvg.H}`" class="line-svg">
              <rect :x="singleRoundDistSvg.padL" :y="singleRoundDistSvg.padT" :width="singleRoundDistSvg.innerW" :height="singleRoundDistSvg.innerH" fill="#fbfdff" stroke="#cbd5e1" />
              <line :x1="singleRoundDistSvg.padL" :y1="singleRoundDistSvg.yP50" :x2="singleRoundDistSvg.W - singleRoundDistSvg.padR" :y2="singleRoundDistSvg.yP50" stroke="#cbd5e1" stroke-dasharray="3 3" />
              <text :x="singleRoundDistSvg.padL - 5" :y="singleRoundDistSvg.yP50 + 3.5" text-anchor="end" font-size="9.5" fill="#475569" font-family="Consolas, monospace">P50</text>
              <line :x1="singleRoundDistSvg.padL" :y1="singleRoundDistSvg.yP95" :x2="singleRoundDistSvg.W - singleRoundDistSvg.padR" :y2="singleRoundDistSvg.yP95" stroke="#d97706" stroke-dasharray="4 2" />
              <text :x="singleRoundDistSvg.padL - 5" :y="singleRoundDistSvg.yP95 + 3.5" text-anchor="end" font-size="9.5" fill="#b45309" font-family="Consolas, monospace">P95</text>
              <g v-for="(xt, xi) in singleRoundDistSvg.xTicks" :key="xi">
                <text :x="xt.x" :y="singleRoundDistSvg.H - 8" text-anchor="middle" font-size="9.5" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
              </g>
              <path :d="singleRoundDistSvg.soloEcdf" fill="none" stroke="#0f766e" stroke-width="2.2" />
              <path :d="singleRoundDistSvg.corunEcdf" fill="none" stroke="#b91c1c" stroke-width="2.4" />
            </svg>
          </template>

          <!-- 子视图 2-C: 单次采样 Solo vs Co-Run 水平四分位双箱线 + 采样散点图 -->
          <template v-else-if="singleRoundDistSvg">
            <div class="legend-row">
              <span><i class="lg solo"></i> Solo 四分位箱体与各轮采样</span>
              <span><i class="lg net"></i> Co-Run 四分位箱体与各轮采样</span>
            </div>
            <svg :viewBox="`0 0 ${singleRoundDistSvg.W} ${singleRoundDistSvg.H}`" class="line-svg">
              <rect :x="singleRoundDistSvg.padL" :y="singleRoundDistSvg.padT" :width="singleRoundDistSvg.innerW" :height="singleRoundDistSvg.innerH" fill="#fbfdff" stroke="#cbd5e1" />
              <g v-for="(xt, xi) in singleRoundDistSvg.xTicks" :key="xi">
                <line :x1="xt.x" :y1="singleRoundDistSvg.padT" :x2="xt.x" :y2="singleRoundDistSvg.padT + singleRoundDistSvg.innerH" stroke="#e2e8f0" />
                <text :x="xt.x" :y="singleRoundDistSvg.H - 8" text-anchor="middle" font-size="9.5" fill="#334155" font-family="Consolas, monospace">{{ xt.label }}</text>
              </g>
              <g v-for="bx in singleRoundDistSvg.boxes" :key="bx.label">
                <text :x="singleRoundDistSvg.padL + 6" :y="bx.cy - 18" font-size="10" font-weight="700" :fill="bx.color" font-family="Consolas, 'Microsoft YaHei', sans-serif">{{ bx.label }}</text>
                <line :x1="bx.xMin" :y1="bx.cy" :x2="bx.xMax" :y2="bx.cy" stroke="#475569" stroke-width="1.4" />
                <line :x1="bx.xMin" :y1="bx.cy - 8" :x2="bx.xMin" :y2="bx.cy + 8" stroke="#475569" stroke-width="1.4" />
                <line :x1="bx.xMax" :y1="bx.cy - 8" :x2="bx.xMax" :y2="bx.cy + 8" stroke="#475569" stroke-width="1.4" />
                <rect :x="bx.xQ1" :y="bx.cy - 11" :width="Math.max(3, bx.xQ3 - bx.xQ1)" height="22" :fill="bx.color" fill-opacity="0.18" :stroke="bx.color" stroke-width="1.4" />
                <line :x1="bx.xMed" :y1="bx.cy - 11" :x2="bx.xMed" :y2="bx.cy + 11" :stroke="bx.color" stroke-width="2.4" />
                <circle v-for="(d, di) in bx.dots" :key="di" :cx="d.x" :cy="d.y" r="3.2" :fill="bx.color" stroke="#fff" stroke-width="0.9">
                  <title>{{ bx.label }}: {{ d.val }} ms</title>
                </circle>
              </g>
            </svg>
          </template>
        </div>
      </div>

      <!-- 新增：精密计时剖面与观测高水位 (HWM) 数据明细表（点击任意行切换全部图形） -->
      <div class="history-card card" v-if="timingProfileRows.length > 0">
        <div class="sec-head">
          <h3>执行时间剖面与观测高水位（HWM）统计明细表（点击行切换活动剖面）</h3>
          <button
            v-if="selectedRun && !selectedRun.is_demo"
            class="btn-xs"
            @click="showRawLog = !showRawLog"
          >
            {{ showRawLog ? '收起板端原始日志' : '查看板端编译与原始输出' }}
          </button>
        </div>

        <pre v-if="showRawLog && selectedRun" class="raw-log">{{ selectedRun.log || '(暂无日志)' }}</pre>

        <div class="hwm-table-wrap">
          <table class="hwm-table">
            <thead>
              <tr>
                <th>实验配置方案</th>
                <th>有效轮次</th>
                <th>T<sub>solo</sub> (ms)</th>
                <th>O<sub>sched</sub> (ms)</th>
                <th>Mean (ms)</th>
                <th>P95 (ms)</th>
                <th>HWM 上界 (ms / IF<sub>max</sub>)</th>
                <th>净争用 ΔT</th>
                <th>去极值 IF</th>
                <th>抖动 CV</th>
                <th>p-value</th>
                <th>状态</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in timingProfileRows"
                :key="row.id"
                :class="{ selected: selectedRun?.id === row.id }"
                @click="selectHistoryRun(row.run)"
              >
                <td class="name-col">
                  <strong>{{ row.name }}</strong>
                  <span v-if="row.isDemo" class="demo-chip">REF</span>
                </td>
                <td class="num">{{ row.nLabel }}</td>
                <td class="num">{{ row.soloMs }}</td>
                <td class="num">{{ row.ovhMs }}</td>
                <td class="num">{{ row.meanMs }}</td>
                <td class="num" :title="`95% CI: ${row.p95Ci}`">{{ row.p95Ms }}</td>
                <td class="num hwm-col">{{ row.hwmMs }} ({{ row.hwmIf }}×)</td>
                <td class="num delta-col">+{{ row.netMs }} (+{{ row.netPct }}%)</td>
                <td class="num"><strong>{{ row.ifTrim }}×</strong></td>
                <td class="num">{{ row.cvPct }}</td>
                <td class="num">{{ row.pVal }}</td>
                <td>
                  <span
                    class="verdict-tag"
                    :class="{ sig: row.sig, noisy: row.highJitter }"
                    :title="
                      row.sig
                        ? '配对 t 检验显著且净争用延迟 ΔT ≥ 3.0%'
                        : row.highJitter
                          ? '净争用延迟 ΔT ≥ 3.0%，但轮间方差较大 (p ≥ 0.05)，建议增加配对轮次 N ≥ 6 或清理外部背景进程'
                          : '净争用延迟幅度 < 3.0%（未显著或发生饱和掩蔽）'
                    "
                  >
                    {{ row.sig ? 'SIGNIFICANT' : row.highJitter ? 'HIGH JITTER' : 'MASKED' }}
                  </span>
                </td>
                <td>
                  <button class="btn-del-xs" @click.stop="removeRun(row.run)" title="移除记录">✕</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
    </template>

    <!-- Tab 2: M 款受测程序 × N 组干扰配置/参数扫描 批量矩阵注入与板端批跑台 -->
    <BatchRunnerPanel
      v-else-if="studioTab === 'batch'"
      v-model:queued-configs="batchQueue"
      :board-id="selectedBoardId"
      :board-name="currentBoard?.name || '嵌入式开发板'"
      :llc-kb="boardLlcKb"
      :total-cores="boardCores"
      @apply-config="handleApplyTunedConfig"
      @open-workbook="studioTab = 'workbook'"
    />

    <!-- Tab 3: C 程序基准库多选与四框架多核干扰自动调参面板 -->
    <AutoTunePanel
      v-else-if="studioTab === 'autotune'"
      :board-id="selectedBoardId"
      :board-name="currentBoard?.name || '嵌入式开发板'"
      :llc-kb="boardLlcKb"
      :total-cores="boardCores"
      :initial-mode="selectedAutoTuneMode"
      @apply-config="handleApplyTunedConfig"
      @send-suite-to-batch="handleSendSuiteToBatch"
    />

    <!-- Tab 4: 多核执行时间剖面 (ETP / Boxplot / Swimlane)、HEM 归因与统计评估中心 -->
    <PaperAnalyticsPanel
      v-else-if="studioTab === 'analytics'"
      :board-id="selectedBoardId"
      :board-name="currentBoard?.name || '嵌入式开发板'"
      @launch-framework-autotune="handleLaunchFrameworkAutoTune"
    />

    <!-- Tab 5: 跨模块统一实验数据总库、多维透视整理、A/B 差分与五格式导出工作簿 -->
    <DataWorkbookPanel
      v-else-if="studioTab === 'workbook'"
      :board-id="selectedBoardId"
      :board-name="currentBoard?.name || '嵌入式开发板'"
      @apply-config="handleApplyTunedConfig"
      @enqueue-batch="handleEnqueueFromWorkbook"
    />

    <!-- Tab 6: Linux CLI 命令行接口与等价 gcc/taskset/perf 命令控制台 -->
    <div v-else class="card">
      <LinuxCliConsole
        :board="currentBoard"
        :board-id="selectedBoardId"
        :rounds="rounds"
        :collect-pmu="collectPmu"
        :victim="victim"
        :interferers="interferers"
        @run-triggered="reloadCatalogForBoard"
      />
    </div>
  </div>
</template>

<style scoped>
.card { background: #ffffff; border-radius: 4px; padding: 14px 16px; box-shadow: none; border: 1px solid #cfd7e3; margin-bottom: 14px; }
.studio-hero { background: #ffffff; border-top: 3px solid #1e3a5f; }
.inst-eyebrow { font-family: 'Consolas', monospace; font-size: 10px; font-weight: 700; letter-spacing: 0.8px; color: #64748b; margin-bottom: 3px; }
.hero-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; }
.hero-top h2 { font-size: 18px; color: #0f172a; margin-bottom: 4px; font-weight: 700; }
.hero-sub { font-size: 12.5px; color: #475569; max-width: 760px; line-height: 1.5; }
.hero-sub code { background: #f1f5f9; border: 1px solid #cbd5e1; padding: 0 5px; border-radius: 2px; font-family: 'Consolas', monospace; color: #0f172a; }
.hero-actions { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }

.verdict-tag.noisy { background: #fef3c7; color: #92400e; border: 1px solid #f59e0b; }
.mode-tabs { display: grid; grid-template-columns: repeat(6, 1fr); gap: 6px; margin-top: 12px; }
@media (max-width: 1440px) { .mode-tabs { grid-template-columns: repeat(3, 1fr); } }
@media (max-width: 820px) { .mode-tabs { grid-template-columns: 1fr; } }
.btn-cli-toggle { background: #0f172a; color: #38bdf8; border: 1px solid #334155; padding: 7px 11px; border-radius: 3px; font-size: 12px; font-weight: 700; cursor: pointer; font-family: 'Consolas', 'Microsoft YaHei', monospace; }
.btn-cli-toggle.active { background: #38bdf8; color: #0f172a; border-color: #38bdf8; }
.inline-cli-card { padding: 10px 12px; background: #0f172a; border-color: #1e293b; }
.drawer-mode-switch { display: inline-flex; border: 1px solid #334155; border-radius: 2px; overflow: hidden; }
.dm-btn { font-family: 'Consolas', 'Microsoft YaHei', sans-serif; font-size: 11px; font-weight: 700; padding: 4px 9px; background: #0f172a; color: #94a3b8; border: 0; cursor: pointer; }
.dm-btn.active { background: #38bdf8; color: #0f172a; }
.asm-live-btn { border-color: #f472b6 !important; color: #f9a8d4 !important; }
.q-badge { font-style: normal; font-size: 10.5px; background: #0284c7; color: #ffffff; padding: 1px 6px; border-radius: 2px; margin-left: 5px; font-family: 'Consolas', monospace; }
.btn-queue { background: #f0f9ff; color: #0c4a6e; border: 1px solid #38bdf8; padding: 7px 12px; border-radius: 3px; font-size: 12.5px; font-weight: 700; cursor: pointer; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.btn-queue:hover { background: #e0f2fe; border-color: #0284c7; }
.pmu-chk { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; color: #1e293b; font-weight: 600; cursor: pointer; background: #f8fafc; border: 1px solid #cbd5e1; padding: 5px 9px; border-radius: 3px; }
.paper-sub-strip { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; padding: 9px 14px; font-size: 12px; color: #1e293b; background: #f8fafc; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.pss-tag { background: #e2e8f0; color: #1e293b; font-weight: 700; padding: 2px 7px; border-radius: 2px; font-size: 10.5px; font-family: 'Consolas', monospace; letter-spacing: 0.4px; }
.pss-tag.pmu { background: #dbeafe; color: #1e3a8a; }
.steady-chip { font-size: 11px; font-weight: 700; padding: 2px 7px; border-radius: 2px; background: #fee2e2; color: #991b1b; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.steady-chip.pass { background: #dcfce7; color: #166534; }
.mode-tab-btn { text-align: left; background: #f8fafc; border: 1px solid #cbd5e1; border-left: 3px solid #94a3b8; border-radius: 3px; padding: 8px 12px; cursor: pointer; display: flex; flex-direction: column; gap: 2px; transition: all 0.14s; }
.mode-tab-btn:hover { border-color: #64748b; background: #f1f5f9; }
.mode-tab-btn.active { background: #162231; border-color: #162231; border-left-color: #38bdf8; color: #f8fafc; }
.mt-title { font-size: 12.5px; font-weight: 700; color: inherit; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.mt-desc { font-size: 11px; color: #64748b; }
.mode-tab-btn.active .mt-desc { color: #cbd5e1; }

.cs-hw-summary { display: flex; gap: 16px; flex-wrap: wrap; font-size: 12px; color: #334155; }
.cs-hw-summary code { background: #f1f5f9; border: 1px solid #cbd5e1; color: #0f172a; padding: 1px 6px; border-radius: 2px; font-weight: 600; font-family: 'Consolas', monospace; }
.ok-toast-box { margin-top: 10px; background: #f0fdf4; color: #166534; border: 1px solid #86efac; padding: 7px 12px; border-radius: 3px; font-size: 12.5px; display: flex; justify-content: space-between; align-items: center; }
.ok-toast-box button { background: none; border: none; color: #166534; cursor: pointer; font-size: 14px; }

.btn-demo { background: #f8fafc; color: #1e3a5f; border: 1px solid #94a3b8; padding: 7px 12px; border-radius: 3px; font-size: 12.5px; font-weight: 600; cursor: pointer; }
.btn-demo:hover { background: #eef2f6; }
.btn-code { background: #fff; color: #1e293b; border: 1px solid #94a3b8; padding: 7px 12px; border-radius: 3px; font-size: 12.5px; font-weight: 600; cursor: pointer; }
.btn-code:hover { background: #f8fafc; }
.btn-launch { background: #1e3a5f; color: #fff; border: 1px solid #1e3a5f; padding: 7px 15px; border-radius: 3px; font-size: 12.5px; font-weight: 700; cursor: pointer; }
.btn-launch:hover:not(:disabled) { background: #152a45; }
.btn-launch:disabled { background: #94a3b8; border-color: #94a3b8; cursor: not-allowed; }

.config-strip { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-top: 12px; padding-top: 12px; border-top: 1px solid #e2e8f0; }
.cs-field { display: flex; align-items: center; gap: 6px; font-size: 12.5px; color: #334155; font-weight: 600; }
.cs-field.grow { flex: 1; min-width: 220px; }
.cs-field.grow input { flex: 1; }
.cs-field select, .cs-field input { padding: 5px 9px; border: 1px solid #cbd5e1; border-radius: 3px; font-size: 12.5px; background: #fff; color: #0f172a; }

.err-box { margin-top: 10px; background: #fef2f2; color: #991b1b; border: 1px solid #fca5a5; padding: 8px 12px; border-radius: 3px; font-size: 12.5px; display: flex; justify-content: space-between; align-items: center; }
.load-warn-box { margin-top: 10px; background: #fffbeb; color: #92400e; border: 1px solid #fcd34d; padding: 8px 12px; border-radius: 3px; font-size: 12px; line-height: 1.5; }
.load-warn-box a { color: #1e3a8a; font-weight: 700; }
.err-box button { background: none; border: none; color: #991b1b; cursor: pointer; font-size: 14px; }

.presets-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 9px 14px; background: #f8fafc; }
.p-title { font-size: 12px; color: #334155; font-weight: 700; }
.p-title code { background: #fff; border: 1px solid #cbd5e1; color: #0f172a; padding: 1px 5px; border-radius: 2px; font-family: 'Consolas', monospace; }
.p-list { display: flex; gap: 6px; flex-wrap: wrap; }
.preset-btn { background: #fff; border: 1px solid #cbd5e1; padding: 4px 10px; border-radius: 3px; font-size: 11.5px; cursor: pointer; color: #1e293b; font-weight: 500; transition: all 0.12s; }
.preset-btn:hover { background: #1e3a5f; color: #fff; border-color: #1e3a5f; }

/* 可展开的八类干扰代码机理图解库 */
.atlas-card { padding: 10px 14px; background: #ffffff; }
.atlas-bar { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
.atlas-left { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.atlas-title { font-size: 12px; color: #0f172a; font-weight: 700; }
.atlas-pills { display: flex; gap: 5px; flex-wrap: wrap; }
.atlas-pill { background: #f8fafc; border: 1px solid #cbd5e1; color: #334155; font-size: 11.5px; font-weight: 600; padding: 3px 9px; border-radius: 3px; cursor: pointer; transition: all 0.12s; }
.atlas-pill:hover { border-color: #1e3a5f; color: #1e3a5f; }
.btn-atlas-toggle { background: #f1f5f9; border: 1px solid #94a3b8; color: #1e293b; font-size: 11.5px; font-weight: 700; padding: 4px 10px; border-radius: 3px; cursor: pointer; white-space: nowrap; }
.btn-atlas-toggle:hover { background: #e2e8f0; }
.atlas-body { margin-top: 10px; padding-top: 10px; border-top: 1px solid #e2e8f0; }
.atlas-apply-strip { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 12px; color: #334155; background: #f8fafc; border: 1px solid #e2e8f0; padding: 6px 10px; border-radius: 3px; }
.atlas-apply-btns { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.btn-apply-core { background: #1e3a5f; color: #fff; border: none; border-radius: 2px; padding: 3px 9px; font-size: 11px; font-weight: 700; cursor: pointer; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.btn-apply-core:hover { background: #0f172a; }

.composer-grid { display: grid; grid-template-columns: 440px 1fr; gap: 14px; align-items: start; }
.sec-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; gap: 8px; flex-wrap: wrap; }
.sec-head h3 { font-size: 14px; color: #0f172a; font-weight: 700; }
.hw-tag { font-size: 11px; background: #f1f5f9; border: 1px solid #cbd5e1; color: #1e293b; padding: 2px 7px; border-radius: 2px; font-weight: 600; font-family: 'Consolas', monospace; }

.soc-svg { width: 100%; height: auto; display: block; border-radius: 3px; }
.formula-tip { margin-top: 10px; background: #f8fafc; border: 1px solid #d5dbe3; border-left: 3px solid #1e3a5f; border-radius: 2px; padding: 8px 10px; font-size: 11.5px; color: #334155; display: flex; flex-direction: column; gap: 2px; }
.math-line { font-family: 'Consolas', monospace; font-weight: 700; color: #0f172a; }
.formula-tip small { color: #64748b; }

/* 逐核编排器 */
.core0-box { background: #f8fafc; border: 1px solid #cbd5e1; border-left: 3px solid #0f766e; border-radius: 3px; padding: 10px 12px; margin-bottom: 10px; }
.c-head { margin-bottom: 8px; display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
.btn-vis-all { background: #f8fafc; border: 1px solid #94a3b8; color: #1e293b; font-size: 11.5px; font-weight: 700; padding: 3px 9px; border-radius: 3px; cursor: pointer; }
.btn-vis-all:hover { background: #e2e8f0; }
.btn-vis-toggle { background: #f8fafc; border: 1px solid #94a3b8; color: #1e293b; font-size: 11px; font-weight: 700; padding: 3px 8px; border-radius: 3px; cursor: pointer; white-space: nowrap; }
.btn-vis-toggle.open { background: #1e3a5f; border-color: #1e3a5f; color: #fff; }
.btn-vis-toggle.victim { background: #f0fdfa; border-color: #5eead4; color: #0f766e; }
.btn-vis-toggle.victim.open { background: #0f766e; border-color: #0f766e; color: #fff; }
.core-pill { display: inline-block; font-size: 11.5px; font-weight: 700; padding: 2px 8px; border-radius: 2px; background: #1e293b; color: #fff; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.core-pill.victim { background: #0f766e; color: #fff; }
.core-pill.off { background: #e2e8f0; color: #64748b; }

.c0-grid { display: grid; grid-template-columns: 1fr 120px 110px; gap: 10px; }
.fg { display: flex; flex-direction: column; gap: 3px; }
.fg label { font-size: 11px; color: #475569; font-weight: 600; display: flex; justify-content: space-between; align-items: center; }
.fg select, .fg input { padding: 5px 8px; border: 1px solid #cbd5e1; border-radius: 3px; font-size: 12px; background: #fff; color: #0f172a; }

.bg-cores-list { display: flex; flex-direction: column; gap: 8px; }
.ic-card { border: 1px solid #cfd7e3; border-left: 3px solid #b91c1c; border-radius: 3px; padding: 9px 12px; background: #ffffff; }
.ic-card.disabled { background: #f8fafc; opacity: 0.76; }
.ic-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
.ic-switch { display: flex; align-items: center; gap: 6px; cursor: pointer; }
.prim-select { flex: 1; min-width: 220px; padding: 4px 8px; border: 1px solid #cbd5e1; border-radius: 3px; font-size: 12px; font-weight: 600; background: #fff; color: #0f172a; }

.ic-params { display: grid; grid-template-columns: 1.2fr 1.1fr 1fr; gap: 10px; margin-top: 8px; }
.quick-mults { display: inline-flex; gap: 3px; }
.quick-mults button { background: #f1f5f9; color: #1e3a5f; border: 1px solid #cbd5e1; border-radius: 2px; font-size: 10px; padding: 1px 5px; cursor: pointer; font-family: 'Consolas', monospace; }

.inline-code-box { margin-top: 9px; display: flex; flex-direction: column; gap: 5px; }
.inline-code-box label { font-size: 11.5px; color: #334155; }
.inline-code-box textarea { width: 100%; background: #0f172a; color: #e2e8f0; border: none; padding: 8px 10px; font-family: 'Consolas', monospace; font-size: 11.5px; line-height: 1.55; resize: vertical; min-height: 120px; outline: none; }
.shell-inp { width: 100%; padding: 6px 10px; border: 1px solid #94a3b8; border-radius: 3px; font-family: 'Consolas', monospace; font-size: 12px; }

/* 左右对照代码编辑器 */
.sbs-bar { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 11.5px; color: #334155; }
.sbs-bar code { background: #e2e8f0; color: #0f172a; padding: 1px 5px; border-radius: 2px; font-family: 'Consolas', monospace; }
.sbs-tools { display: flex; align-items: center; gap: 6px; }
.sbs-diff-pill { font-size: 10.5px; font-weight: 700; padding: 2px 7px; border-radius: 2px; background: #f1f5f9; color: #64748b; border: 1px solid #cbd5e1; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.sbs-diff-pill.changed { background: #fef3c7; color: #92400e; border-color: #f59e0b; }
.sbs-diff-pill.dark { background: #1e293b; color: #94a3b8; border-color: #334155; }
.sbs-diff-pill.dark.changed { background: #451a03; color: #fcd34d; border-color: #b45309; }
.sbs-reset-btn { background: #fff; color: #334155; border: 1px solid #cbd5e1; border-radius: 2px; padding: 2px 8px; font-size: 11px; font-weight: 600; cursor: pointer; }
.sbs-reset-btn:hover { border-color: #1e3a5f; color: #1e3a5f; }

.sbs-panes { display: grid; grid-template-columns: 1fr 1fr; border: 1px solid #334155; border-radius: 3px; overflow: hidden; background: #0b1220; }
.sbs-pane { display: flex; flex-direction: column; min-width: 0; }
.sbs-pane.ref { border-right: 1px solid #1e293b; background: #0b111e; }
.sbs-pane.edit { background: #0f172a; }
.sbs-pane-hd { display: flex; justify-content: space-between; align-items: center; gap: 6px; padding: 5px 10px; background: #1e293b; color: #cbd5e1; font-size: 11px; font-weight: 600; border-bottom: 1px solid #334155; }
.sbs-ref-sel { background: #0f172a; color: #e2e8f0; border: 1px solid #475569; border-radius: 2px; padding: 1px 6px; font-size: 11px; max-width: 195px; }
.sbs-live-tag { font-size: 9.5px; background: #064e3b; color: #a7f3d0; padding: 1px 6px; border-radius: 2px; font-weight: 700; font-family: 'Consolas', monospace; }
.sbs-ro-tag { font-size: 9.5px; background: #334155; color: #cbd5e1; padding: 1px 6px; border-radius: 2px; font-family: 'Consolas', monospace; }

.sbs-ref-lines { padding: 6px 0; font-family: 'Consolas', monospace; font-size: 11.5px; line-height: 1.55; color: #94a3b8; overflow-x: auto; overflow-y: auto; max-height: 165px; }
.sbs-ref-lines.tall { max-height: 400px; }
.sbs-line { display: flex; padding: 0 8px 0 0; white-space: pre; }
.sbs-line.diff { background: rgba(245, 158, 11, 0.16); color: #fde68a; }
.ln-no { width: 32px; flex-shrink: 0; text-align: right; padding-right: 8px; color: #64748b; user-select: none; border-right: 1px solid #1e293b; margin-right: 8px; }
.ln-tx { flex: 1; }

.code-drawer { background: #111827; color: #e2e8f0; border-color: #1e293b; }
.cd-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 10px; flex-wrap: wrap; }
.cd-head h3 { color: #f8fafc; font-size: 14.5px; margin-bottom: 3px; }
.cd-head p { font-size: 11.5px; color: #94a3b8; }
.cd-head code { background: #1e293b; padding: 1px 5px; border-radius: 2px; color: #7dd3fc; font-family: 'Consolas', monospace; }
.cd-btns { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.edit-toggle { font-size: 12px; color: #cbd5e1; display: flex; align-items: center; gap: 5px; cursor: pointer; }
.full-c-editor { width: 100%; height: 400px; background: #090d16; color: #e2e8f0; border: none; padding: 8px 12px; font-family: 'Consolas', monospace; font-size: 11.5px; line-height: 1.55; resize: vertical; outline: none; }

/* 运行中与仪器读数栏 */
.running-banner { display: flex; justify-content: space-between; align-items: center; background: #f8fafc; border-left: 4px solid #1d4ed8; }
.rb-left { display: flex; align-items: center; gap: 12px; }
.rb-left p { font-size: 12px; color: #334155; margin-top: 2px; }
.spinner { width: 16px; height: 16px; border: 2.5px solid #cbd5e1; border-top-color: #1e3a5f; border-radius: 50%; animation: spin 0.9s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.btn-stop { background: #991b1b; color: #fff; border: none; padding: 6px 12px; border-radius: 3px; font-weight: 600; cursor: pointer; font-size: 12px; }

.fail-card { background: #fef2f2; border-color: #fca5a5; color: #991b1b; }
.fail-card pre { margin-top: 8px; background: #0f172a; color: #fca5a5; padding: 10px 12px; border-radius: 3px; font-size: 11.5px; white-space: pre-wrap; word-break: break-all; }

.kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 0; margin-bottom: 12px; background: #121b26; border: 1px solid #263649; border-top: 3px solid #38bdf8; border-radius: 3px; overflow: hidden; }
@media (max-width: 980px) { .kpi-grid { grid-template-columns: repeat(2, 1fr); } }
.kpi-card { background: transparent; border: none; border-right: 1px solid #243346; border-radius: 0; padding: 10px 14px; display: flex; flex-direction: column; gap: 3px; }
.kpi-card:last-child { border-right: none; }
.kpi-card.ok { background: rgba(21, 128, 61, 0.20); }
.kpi-lbl { font-size: 10px; color: #8da2be; font-weight: 700; font-family: 'Consolas', monospace; letter-spacing: 0.4px; }
.kpi-val { font-size: 20px; font-weight: 700; color: #f8fafc; font-family: 'Consolas', monospace; display: flex; align-items: baseline; gap: 6px; }
.kpi-val small { font-size: 11.5px; font-weight: 600; color: #94a3b8; }
.kpi-val.sig-text { font-size: 13px; font-family: 'Consolas', monospace; padding: 3px 0; color: #86efac; }
.badge-slow { font-style: normal; font-size: 10.5px; background: rgba(245, 158, 11, 0.2); border: 1px solid #d97706; color: #fcd34d; padding: 1px 6px; border-radius: 2px; }
.badge-pct { font-style: normal; font-size: 10.5px; background: rgba(220, 38, 38, 0.24); border: 1px solid #ef4444; color: #fecaca; padding: 1px 6px; border-radius: 2px; }
.kpi-sub { font-size: 10.5px; color: #94a3b8; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }

/* 三相同步并发时序与 HWM 阻塞延长剖面 */
.phase-trace-card { background: #ffffff; }
.trace-sub { display: block; font-size: 11.5px; color: #64748b; margin-top: 2px; }
.trace-lanes { border: 1px solid #cfd7e3; border-radius: 3px; overflow: hidden; background: #f8fafc; }
.trace-ruler, .trace-row { display: grid; grid-template-columns: 185px 1fr; border-bottom: 1px solid #e2e8f0; align-items: stretch; }
.trace-row:last-child { border-bottom: none; }
.trace-row.highlight { background: #fffafa; }
.lane-meta { padding: 7px 10px; border-right: 1px solid #cfd7e3; background: #f1f5f9; display: flex; flex-direction: column; justify-content: center; }
.lane-meta strong { font-family: 'Consolas', monospace; font-size: 11px; color: #0f172a; }
.lane-meta small { font-size: 10.5px; color: #64748b; }
.trace-ruler .lane-meta { font-family: 'Consolas', monospace; font-size: 10px; font-weight: 700; color: #475569; padding: 5px 10px; }
.lane-canvas { position: relative; padding: 7px 14px; display: flex; align-items: center; min-height: 36px; background-image: linear-gradient(to right, rgba(203, 213, 225, 0.4) 1px, transparent 1px); background-size: 25% 100%; }
.ruler-canvas { min-height: 24px; padding: 0 14px; }
.ruler-tick { position: absolute; top: 5px; transform: translateX(-50%); font-family: 'Consolas', monospace; font-size: 10px; color: #475569; }
.ruler-tick:first-child { transform: none; }
.ruler-tick:last-child { transform: translateX(-100%); }
.tbar { height: 20px; display: inline-flex; align-items: center; padding: 0 6px; font-family: 'Consolas', monospace; font-size: 10.5px; font-weight: 700; color: #fff; white-space: nowrap; overflow: hidden; }
.tbar.solo { background: #0f766e; }
.tbar.ovh { background: #64748b; }
.tbar.net { background: repeating-linear-gradient(135deg, #b91c1c, #b91c1c 6px, #991b1b 6px, #991b1b 12px); }
.tbar-note { margin-left: 8px; font-family: 'Consolas', monospace; font-size: 10.5px; color: #475569; }
.caliper { position: absolute; top: 2px; bottom: 2px; width: 2px; pointer-events: auto; }
.caliper.p95 { border-left: 1.5px dashed #b45309; }
.caliper.hwm { background: #7f1d1d; }
.caliper.hwm span { position: absolute; right: 4px; top: 0; background: #7f1d1d; color: #fff; font-family: 'Consolas', monospace; font-size: 9.5px; font-weight: 700; padding: 1px 5px; border-radius: 2px; white-space: nowrap; }
.daemon-stack { flex-direction: column; align-items: flex-start; gap: 3px; padding: 6px 14px; }
.daemon-bar { height: 15px; background: #334155; border-left: 3px solid #b91c1c; color: #f8fafc; font-family: 'Consolas', monospace; font-size: 9.5px; padding: 0 6px; display: flex; align-items: center; white-space: nowrap; }
.daemon-bar.off { background: #e2e8f0; border-left-color: #94a3b8; color: #64748b; }

/* 图表区 */
.charts-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.studio-chart-mode-bar { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; background: #f1f5f9; border: 1px solid #cbd5e1; padding: 6px 10px; border-radius: 3px; margin-bottom: 12px; }
.scm-lbl { font-family: 'Consolas', monospace; font-size: 10.5px; font-weight: 700; color: #334155; margin-right: 4px; }
.scm-btn { background: #ffffff; border: 1px solid #cbd5e1; color: #1e293b; padding: 4px 10px; border-radius: 2px; font-size: 11.5px; font-weight: 700; cursor: pointer; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.scm-btn.active { background: #162231; border-color: #162231; color: #ffffff; }
.mini-subchart-tabs { display: flex; gap: 4px; flex-wrap: wrap; align-items: center; }
.mini-subchart-tabs button { background: #f8fafc; border: 1px solid #cbd5e1; color: #334155; padding: 2px 8px; border-radius: 2px; font-size: 11px; font-weight: 700; cursor: pointer; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.mini-subchart-tabs button.active { background: #1e3a5f; border-color: #1e3a5f; color: #ffffff; }
.legend-row { display: flex; gap: 14px; font-size: 11.5px; color: #475569; margin-bottom: 10px; flex-wrap: wrap; }
.legend-row.compact { margin-bottom: 0; }
.lg { display: inline-block; width: 11px; height: 11px; border-radius: 1px; vertical-align: middle; margin-right: 4px; }
.lg.solo { background: #0f766e; }
.lg.ovh { background: #64748b; }
.lg.net { background: #b91c1c; }
.lg.hwm-mark { width: 3px; height: 12px; background: #7f1d1d; }
.lg.corun-line { background: #b91c1c; height: 3px; }
.lg.solo-line { background: #0f766e; height: 3px; }
.lg.trim-dot { width: 10px; height: 10px; border-radius: 50%; border: 2px solid #b45309; background: #fff; }

.stacked-bars { display: flex; flex-direction: column; gap: 8px; }
.bar-row { padding: 7px 10px; border-radius: 3px; border: 1px solid #dce2ec; cursor: pointer; background: #fcfdff; }
.bar-row:hover { background: #f8fafc; }
.bar-row.active { border-color: #1e3a5f; background: #f1f5f9; }
.bar-title { display: flex; justify-content: space-between; font-size: 12px; margin-bottom: 4px; gap: 8px; flex-wrap: wrap; }
.mono-num { font-family: 'Consolas', monospace; color: #334155; }
.bar-title em { font-style: normal; font-weight: 700; color: #991b1b; }
.bar-track { height: 16px; background: #e2e8f0; border-radius: 2px; overflow: hidden; display: flex; }
.seg { height: 100%; transition: width 0.25s ease; }
.seg.solo { background: #0f766e; }
.seg.ovh { background: #64748b; }
.seg.net { background: #b91c1c; }

.line-svg { width: 100%; height: auto; display: block; }

/* HWM 精密数据表 */
.hwm-table-wrap { overflow-x: auto; }
.hwm-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.hwm-table th, .hwm-table td { border: 1px solid #cfd7e3; padding: 6px 8px; text-align: left; }
.hwm-table th { background: #f1f5f9; color: #1e293b; font-weight: 700; font-size: 11px; white-space: nowrap; }
.hwm-table tbody tr { cursor: pointer; background: #fff; }
.hwm-table tbody tr:hover { background: #f8fafc; }
.hwm-table tbody tr.selected { background: #eff6ff; }
.hwm-table td.num { text-align: right; font-family: 'Consolas', monospace; white-space: nowrap; color: #1e293b; }
.hwm-table td.hwm-col { color: #7f1d1d; font-weight: 700; background: #fffafa; }
.hwm-table td.delta-col { color: #b91c1c; font-weight: 600; }
.name-col { display: flex; align-items: center; gap: 6px; white-space: nowrap; }
.demo-chip { font-size: 9.5px; background: #e2e8f0; color: #334155; padding: 1px 5px; border-radius: 2px; font-family: 'Consolas', monospace; font-weight: 700; }
.verdict-tag { font-family: 'Consolas', monospace; font-size: 10px; font-weight: 700; padding: 1px 6px; border-radius: 2px; background: #f1f5f9; color: #64748b; border: 1px solid #cbd5e1; }
.verdict-tag.sig { background: #dcfce7; color: #166534; border-color: #86efac; }

.raw-log { background: #0f172a; color: #cbd5e1; padding: 10px 12px; border-radius: 3px; font-size: 11.5px; max-height: 220px; overflow-y: auto; margin-bottom: 10px; white-space: pre-wrap; font-family: 'Consolas', monospace; }

.btn-sm { background: #1e293b; color: #fff; border: 1px solid #475569; padding: 4px 10px; border-radius: 3px; font-size: 11.5px; cursor: pointer; }
.btn-xs { background: #f8fafc; border: 1px solid #cbd5e1; padding: 3px 9px; border-radius: 3px; font-size: 11.5px; cursor: pointer; font-weight: 600; color: #1e293b; }
.btn-del-xs { background: none; border: none; color: #94a3b8; cursor: pointer; font-size: 13px; }
.btn-del-xs:hover { color: #991b1b; }

@media (max-width: 1024px) {
  .composer-grid, .charts-grid, .mode-tabs, .sbs-panes { grid-template-columns: 1fr; }
  .kpi-grid { grid-template-columns: repeat(2, 1fr); }
  .c0-grid, .ic-params, .trace-ruler, .trace-row { grid-template-columns: 1fr; }
}
</style>
