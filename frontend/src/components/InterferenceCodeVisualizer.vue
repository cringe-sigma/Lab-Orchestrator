<script setup lang="ts">
import { computed, ref } from 'vue'
import { highlightCodeToHtml } from '../utils/codeHighlighter'

const codeViewMode = ref<'c' | 'asm' | 'both'>('c')

const props = withDefaults(
  defineProps<{
    primitive: string
    coreLabel?: string
    workingSetKb?: number
    llcKb?: number
    strideBytes?: number
    accessMode?: string
    dutyPct?: number
    customCCode?: string
    programTitle?: string
  }>(),
  {
    coreLabel: '干扰核',
    workingSetKb: 1024,
    llcKb: 1024,
    strideBytes: 64,
    accessMode: 'write',
    dutyPct: 100,
    customCCode: '',
    programTitle: '',
  },
)

const wsRatio = computed(() => {
  const llc = Math.max(64, props.llcKb || 1024)
  return Number(((props.workingSetKb || 1024) / llc).toFixed(2))
})

const touchedPages = computed(() => Math.max(1, Math.round((props.workingSetKb || 1024) / 4)))
const touchedLines = computed(() => {
  const bytes = (props.workingSetKb || 1024) * 1024
  const st = Math.max(64, props.strideBytes || 64)
  return Math.max(1, Math.round(bytes / st))
})

const isWriteLike = computed(() => props.accessMode !== 'read')

// 对自定义 C 代码或程序库 C 基准片段执行轻量级静态访存特征识别
const parsedCustom = computed(() => {
  const code = props.customCCode || ''
  const hasAtomic = /__atomic|atomic_|pthread_mutex|sync_fetch/.test(code)
  const has2D = /\*\s*(width|w|n|cols)\b|\[\s*i\s*\*\s*n/.test(code)
  const hasIndirect = /next\s*\[|idx_ring|\*\s*\(\s*void\s*\*\*|%\s*(slots|nbuckets|vlen|len)|<<=\s*1/.test(code)
  const has4K = /4096|PAGE_SIZE|<<\s*12/.test(code)
  const has8K = /8192|16384/.test(code)
  const hasWrite = /\b(buf|vbuf|dst|left|C|table|nodes)\s*\[[^\]]+\]\s*(=|\+=|\^=|-=|\|=)/.test(code) || /\*\w+\s*=/.test(code)

  let patternTitle = '1D 连续缓存行扫掠'
  let strideLabel = '+64 B (缓存行步进)'
  if (hasAtomic) {
    patternTitle = '跨核原子读改写同步'
    strideLabel = '64 B 对齐共享行'
  } else if (has2D) {
    patternTitle = '2D 矩阵/邻域滑动窗口复用'
    strideLabel = '行内连续 + 跨行邻域复用'
  } else if (has4K) {
    patternTitle = '跨 4KiB 物理页稀疏跳跃'
    strideLabel = '+4096 B (跨页步进)'
  } else if (has8K) {
    patternTitle = '跨 DRAM 行交替跳跃'
    strideLabel = '+8192 / 16384 B (跨行)'
  } else if (hasIndirect) {
    patternTitle = '非连续间接索引 / 伪随机跳转'
    strideLabel = '动态计算偏移 (反预取)'
  }

  const rwLabel = hasAtomic ? '原子 RMW (锁总线)' : hasWrite ? '读改写 (产生脏缓存行)' : '只读加载 (无脏回写)'
  const channels = {
    tlb: has4K || (hasIndirect && props.workingSetKb >= 1024),
    bus1: hasAtomic || hasWrite || true,
    llc: true,
    bus2: wsRatio.value > 0.85 || has8K || has4K,
    dram: wsRatio.value >= 1.2 || has8K || hasIndirect,
  }

  const rawLines = code
    .trim()
    .split('\n')
    .filter((l) => l.trim().length > 0)
    .slice(0, 9)

  return {
    patternTitle,
    strideLabel,
    rwLabel,
    channels,
    codeLines: rawLines.length
      ? rawLines.map((text, idx) => ({
          tag: idx === 0 ? '①' : idx === Math.min(2, rawLines.length - 1) ? '②' : idx === rawLines.length - 1 ? '③' : '',
          text,
        }))
      : [{ tag: '①', text: '/* 尚未输入自定义 C 循环代码 */' }],
  }
})

interface AnnotatedLine {
  tag: string
  text: string
}

interface VisualMeta {
  title: string
  badge: string
  accent: string
  geometrySummary: string
  targetSummary: string
  impactSummary: string
  codeLines: AnnotatedLine[]
  asmLines: AnnotatedLine[]
}

const paramHighlightValues = computed(() => [
  props.workingSetKb,
  (props.workingSetKb || 1024) * 1024,
  props.strideBytes,
  Math.max(props.strideBytes || 64, 8192),
  Math.max(props.strideBytes || 64, 4096),
  props.dutyPct,
  100 - (props.dutyPct || 100),
])

function renderHighlightedLine(text: string, lang: 'c' | 'asm'): string {
  return highlightCodeToHtml(text, lang, paramHighlightValues.value)
}

const meta = computed<VisualMeta>(() => {
  const ws = props.workingSetKb || 1024
  const st = props.strideBytes || 64
  const duty = props.dutyPct || 100
  const rw = props.accessMode || 'write'

  switch (props.primitive) {
    case 'asm_micro':
      return {
        title: 'ARMv8-A 内联汇编微架构直驱 (dc civac / ldaxr+stlxr / stnp) 图',
        badge: `${ws} KiB · 步长 ${st}B · ${rw === 'read_write' ? 'LL/SC 独占锁' : rw === 'random' ? 'STNP+CIVAC' : rw === 'read' ? 'LDR+ISHLD' : 'STR+DC CIVAC'}`,
        accent: '#be185d',
        geometrySummary: `绕过 C 编译器优化层，直接发射 ARMv8-A 缓存维护与独占同步汇编指令，步长 +${st}B，占空比 ${duty}%`,
        targetSummary: 'PoC 全局一致性点 (dc civac) + LL/SC 独占监视器 (ldaxr/stlxr) + 内部共享域屏障 (dsb ish)',
        impactSummary:
          rw === 'read_write'
            ? '通过 ldaxr/stlxr 持续争抢全局独占监视器并广播跨核失效事务，精确压测 bus₁ 窥探仲裁延迟'
            : '每条缓存行改写后立即执行 dc civac + dsb ish 强制刷出至 PoC，无需超大容量即可制造确定性回写风暴',
        codeLines: [
          { tag: '①', text: `// [PARAM] working_set=${ws}KiB, step_b=${st}B, duty=${duty}%` },
          { tag: '①', text: `for (size_t off = 0; off + 64 <= len; off += ${st}) {` },
          rw === 'read_write'
            ? { tag: '②', text: `    __asm__ volatile("1: ldaxr %0,[%2]\\n add %0,%0,#1\\n stlxr %w1,%0,[%2]\\n cbnz %w1,1b"` }
            : rw === 'random'
              ? { tag: '②', text: `    __asm__ volatile("stnp %0, %1, [%2]\\n dc civac, %2\\n dsb ish"` }
              : { tag: '②', text: `    __asm__ volatile("str %0, [%1]\\n dc civac, %1\\n dsb ish"` },
          { tag: '③', text: `        : : "r"(w_val), "r"(buf + off) : "memory");` },
          { tag: '', text: `}` },
        ],
        asmLines: [
          { tag: '①', text: `mov   x4, #${st}              // [PARAM] stride_bytes = ${st}` },
          { tag: '①', text: `.L_asm_loop: add x8, x0, x3   // ptr = buf + off (len=${ws}KiB)` },
          rw === 'read_write'
            ? { tag: '②', text: `ldaxr x7, [x8] ; stlxr w9, x7, [x8] // LL/SC 锁一致性监视器` }
            : rw === 'random'
              ? { tag: '②', text: `stnp  x6, x3, [x8] ; dc civac, x8   // 非临时流写 + PoC 刷出` }
              : { tag: '②', text: `str   x6, [x8]     ; dc civac, x8   // 置脏并强制刷出至 PoC` },
          { tag: '③', text: `dsb   ish                     // 等待内部共享域缓存维护完结` },
          { tag: '', text: `add   x3, x3, x4 ; cmp x3, x1 ; b.lo .L_asm_loop` },
        ],
      }

    case 'cache':
      return {
        title: '共享 LLC 缓存集驱逐与脏行回写机理图',
        badge: `${ws} KiB (${wsRatio.value}×LLC) · 步长 ${st}B`,
        accent: '#dc2626',
        geometrySummary: `按 +${st}B 步长循环扫掠 ${touchedLines.value} 条缓存行，覆盖工作集约 ${wsRatio.value}×C_LLC`,
        targetSummary: isWriteLike.value ? '共享末级缓存 (LLC 组相联路) + 脏行回写队列 (WBQ)' : '共享末级缓存 (LLC 组相联路容量替换)',
        impactSummary: isWriteLike.value
          ? '持续将缓存行置为 Dirty 并挤出 Core 0 热数据，驱逐时额外触发主存回写流量放大'
          : '高频抢占共享 LLC 缓存路，迫使 Core 0 复用数据降级为远端 DRAM 读取',
        codeLines: [
          { tag: '①', text: `// 工作集 len = ${ws} KiB (${wsRatio.value}×C_LLC), 步长 stride = ${st} B` },
          { tag: '①', text: `for (size_t i = 0; i < len; i += ${st}) {` },
          isWriteLike.value
            ? { tag: '②', text: `    buf[i] = (uint8_t)(buf[i] + 1u); // 置 Dirty=1，抢占 LLC 缓存路` }
            : { tag: '②', text: `    acc += buf[i];                   // 纯读取填充 LLC 缓存集` },
          { tag: '③', text: `    // 满路驱逐 Core 0 缓存行${isWriteLike.value ? '，脏行推入 WBQ 回写主存' : ''}` },
          { tag: '', text: `}` },
        ],
        asmLines: [
          { tag: '①', text: `mov   x4, #${st}              // [PARAM] stride = ${st} B, x1 = ${ws * 1024}` },
          { tag: '②', text: `.L_cache: ldrb w7, [x0, x3]   // 加载目标缓存行至共享 LLC Set` },
          isWriteLike.value
            ? { tag: '②', text: `add   w7, w7, #1 ; strb w7, [x0, x3] // 置 Dirty=1 触发 WBQ 回写` }
            : { tag: '②', text: `add   x6, x6, x7, uxtw        // 只读占用 LLC 组相联缓存路` },
          { tag: '③', text: `add   x3, x3, x4 ; cmp x3, x1 ; b.lo .L_cache` },
        ],
      }

    case 'memory':
      return {
        title: '超 LLC 主存连续带宽流与控制器队列阻塞图',
        badge: `${ws} KiB (${wsRatio.value}×LLC) · ${rw === 'read' ? '连续读流' : '连续写流'}`,
        accent: '#2563eb',
        geometrySummary: `顺序穿透 ${ws} KiB 大缓冲区（超出 LLC 容量），产生高密连续突发主存事务`,
        targetSummary: '主存控制器请求队列 (MC FIFO) + 片上总线 bus₂ + DRAM 数据通道',
        impactSummary:
          rw === 'read'
            ? '连续读突发占满内存控制器调度队列，令 Core 0 缓存缺失请求遭遇队头排队等待'
            : '持续写流塞满写合并与控制器队列，并诱发 DRAM 读写方向切换惩罚 (t_WTR)',
        codeLines: [
          { tag: '①', text: `// 超缓存工作集 len = ${ws} KiB (>= ${wsRatio.value}×C_LLC)，直接穿透 LLC` },
          { tag: '①', text: `for (size_t i = 0; i < len; i += 64) {` },
          rw === 'read'
            ? { tag: '②', text: `    acc += buf[i];           // 连续读突发灌满 MC 读请求队列` }
            : { tag: '②', text: `    buf[i] = (uint8_t)i;     // 连续写突发灌满 MC 写队列与 bus₂` },
          { tag: '③', text: `    // Core 0 的 LLC Miss 请求在控制器 FIFO 尾部排队阻塞` },
          { tag: '', text: `}` },
        ],
        asmLines: [
          { tag: '①', text: `// [PARAM] working_set = ${ws} KiB (> C_LLC), stride = #64` },
          rw === 'read'
            ? { tag: '②', text: `.L_mem: ldrb w7, [x0, x3]     // 连续穿透 LLC 灌满 MC 读队列` }
            : { tag: '②', text: `.L_mem: strb w3, [x0, x3]     // 连续写流占满 MC 写队列 + t_WTR` },
          { tag: '③', text: `add   x3, x3, #64 ; cmp x3, x1 ; b.lo .L_mem` },
        ],
      }

    case 'row_buffer':
      return {
        title: '双数组同 Bank 跨行交替寻址与预充电冲突图',
        badge: `双半区 ${ws} KiB · 跨行步长 ${Math.max(st, 8192)}B`,
        accent: '#d97706',
        geometrySummary: `将缓冲区拆为前后两半区 (buf[off] 与 buf[half+off])，以 ≥8KiB 行距乒乓交替读写`,
        targetSummary: 'DRAM 同 Bank 单行缓冲器 (Sense Amplifier Row Buffer) + 预充电状态机',
        impactSummary: '每次交替访问迫使 DRAM 关闭当前激活行 (PRECHARGE t_RP) 并重新开行 (ACTIVATE t_RCD)，延迟翻 ~4 倍',
        codeLines: [
          { tag: '①', text: `size_t half = len / 2; // 拆分 A/B 双数组映射至同 Bank 不同 DRAM 行` },
          { tag: '①', text: `for (size_t off = 0; off + 64 < half; off += ${Math.max(st, 8192)}) {` },
          { tag: '②', text: `    uint8_t tmp = buf[off];                // 激活 Row r1` },
          { tag: '②', text: `    buf[off] = (uint8_t)(buf[half+off]+1); // 强制 Precharge 切换至 Row r2` },
          { tag: '③', text: `    buf[half + off] = tmp;                 // 高频乒乓开/关行惩罚` },
          { tag: '', text: `}` },
        ],
        asmLines: [
          { tag: '①', text: `lsr   x9, x1, #1 ; add x10, x0, x9 // arr_b = buf + half` },
          { tag: '①', text: `mov   x4, #${Math.max(st, 8192)}            // [PARAM] row_stride = ${Math.max(st, 8192)}` },
          { tag: '②', text: `.L_row: ldrb w7, [x0, x3]     // 激活 Bank k · Row r1` },
          { tag: '②', text: `ldrb  w8, [x10, x3]           // 切换同 Bank Row r2 -> PRE+ACT!` },
          { tag: '③', text: `strb  w8, [x0, x3] ; strb w7, [x10, x3] ; add x3, x3, x4 ; cmp x3, x9 ; b.lo .L_row` },
        ],
      }

    case 'tlb':
      return {
        title: '4KiB 跨物理页稀疏跳跃与 MMU 多级页表遍历图',
        badge: `跨越 ${touchedPages.value} 个 4KiB 页 (${ws} KiB)`,
        accent: '#7c3aed',
        geometrySummary: `固定以 +4096B (一页) 为步长跳跃访问，每页仅触碰首条缓存行，瞬时覆盖 ${touchedPages.value} 张页表项`,
        targetSummary: '共享 L2 dTLB 地址转换缓存 + 硬件页表遍历器 (MMU Page-Table Walker)',
        impactSummary: '击穿 dTLB 容量上限，每次地址缺失额外衍生 4 级页表访存 (PGD→PUD→PMD→PTE) 争抢缓存与总线',
        codeLines: [
          { tag: '①', text: `// 每步跳过整张 4096B 物理页，共横跨 ${touchedPages.value} 个虚拟页` },
          { tag: '①', text: `for (size_t off = 0; off + 64 < len; off += 4096) {` },
          { tag: '②', text: `    buf[off] ^= 0x3Cu; // 触发 dTLB Miss，激活硬件页表遍历器 (PTW)` },
          { tag: '③', text: `    sink += buf[off];  // PTW 发起 4 级页表元数据读取争抢 LLC/bus` },
          { tag: '', text: `}` },
        ],
        asmLines: [
          { tag: '①', text: `mov   x4, #4096               // [PARAM] PAGE_SIZE = 4096 B` },
          { tag: '②', text: `.L_tlb: ldrb w7, [x0, x3]     // 跨物理页触发 L2 dTLB Miss + PTW` },
          { tag: '③', text: `eor   w7, w7, #0x5a ; strb w7, [x0, x3]` },
          { tag: '', text: `add   x3, x3, x4 ; cmp x3, x1 ; b.lo .L_tlb` },
        ],
      }

    case 'ss_ptr_chase':
      return {
        title: '反硬件预取伪随机单环指针追踪 (MLP=1 依赖链) 图',
        badge: `${Math.max(16, Math.round((ws * 1024) / 64))} 节点洗牌闭环 · 规避预取器`,
        accent: '#b45309',
        geometrySummary: '初始化期用 Knuth 洗牌将 64B 槽位连成随机单环，运行期严格按 p = *(void **)p 解引用追踪',
        targetSummary: '硬件步长/流预取器 (HW Prefetcher) + 共享 LLC 缓存集与主存延迟路径',
        impactSummary: '打碎空间步长规律使硬件预取完全失效，并以串行数据依赖锁死访存级并行度，制造稳定长尾争用',
        codeLines: [
          { tag: '①', text: `// 预构建洗牌单环: slot[perm[i]] = &slot[perm[(i+1) % N]]` },
          { tag: '②', text: `void **p = (void **)ring_head; // 伪随机跨集地址，硬件预取失效` },
          { tag: '②', text: `for (size_t step = 0; step < chase_steps; ++step) {` },
          { tag: '③', text: `    p = (void **)(*p);         // 严格前后数据依赖，每次解引用全额暴露缺失` },
          { tag: '③', text: `    ((volatile uint64_t *)p)[1] += 1u; // 伴随脏写回压力` },
          { tag: '', text: `}` },
        ],
        asmLines: [
          { tag: '①', text: `mov   w7, #0 ; mov w8, #4096  // [PARAM] working_set=${ws}KiB 随机环` },
          { tag: '②', text: `.L_chase: lsl x9, x7, #6      // byte_off = cur * 64` },
          { tag: '③', text: `ldr   w7, [x0, x9]            // 串行地址依赖 MLP=1，击穿硬件预取` },
          { tag: '', text: `subs  w8, w8, #1 ; b.ne .L_chase` },
        ],
      }

    case 'bus_coherency':
      return {
        title: '跨核共享缓存行原子读改写与一致性窥探风暴图',
        badge: `64B 对齐共享环 · MOESI 窥探广播`,
        accent: '#0284c7',
        geometrySummary: '多核同时对全局共享 64B 对齐数组执行 ACQ_REL 原子加，叠加私有工作集扫掠',
        targetSummary: 'bus₁ 缓存一致性互连总线 + 窥探过滤器 (Snoop Filter / Directory)',
        impactSummary: '在各核私有 L1 与共享 LLC 间高频广播 RFO 独占请求与 Invalidate 作废消息，阻塞 Core 0 一致性仲裁',
        codeLines: [
          { tag: '①', text: `// 全局跨核共享 64B 对齐行: shared_coherency_ring[64]` },
          { tag: '②', text: `for (size_t k = 0; k < 256; ++k) {` },
          { tag: '②', text: `    __atomic_fetch_add(&g_shared_coherency[(k*7)&63], 1u, __ATOMIC_ACQ_REL);` },
          { tag: '③', text: `    // 触发 bus₁ 全核 Snoop Invalidate 广播与缓存行状态 M<->I 乒乓迁移` },
          { tag: '', text: `}` },
        ],
        asmLines: [
          { tag: '①', text: `adrp  x8, g_shared_coherency ; add x8, x8, :lo12:g_shared_coherency` },
          { tag: '②', text: `.L_bus: mov x9, #1` },
          { tag: '②', text: `ldaddal x9, x7, [x8]          // ARMv8 LSE 原子加 -> Snoop Invalidate` },
          { tag: '③', text: `ldrb  w10, [x0, x3] ; eor w10, w10, w7 ; strb w10, [x0, x3]` },
        ],
      }

    case 'tim_duty_mixer':
      return {
        title: `占空比步进 (${duty}%) 三通道时分耦合混合器图`,
        badge: `PWM 激活占空比 ${duty}% · 三通道时分交织`,
        accent: '#0d9488',
        geometrySummary: `在每个微周期内前 ${duty}% 时间分片依次注入「缓存脏写 + 8KiB 跨行 + 4KiB 跨页」，后 ${100 - duty}% 静默休眠`,
        targetSummary: 'LLC + DRAM 行缓冲 + MMU 页表（复合共享通道，注入强度按占空比线性可控）',
        impactSummary: '避免 100% 满载直接将总线打入死区，精准探测多通道协同恶化拐点与未饱和诊断甜点区',
        codeLines: [
          { tag: '①', text: `// [PARAM] duty=${duty}%, working_set=${ws}KiB, stride=${st}B` },
          { tag: '②', text: `for (int b = 0; b < ${duty * 24}; ++b) {` },
          { tag: '②', text: `    bank_a[row_off] = bank_b[row_off] + 1u; // LLC + DRAM 跨行冲突` },
          { tag: '②', text: `    buf[pg_off] ^= 0x3Cu;                   // 4KiB 页表遍历触达` },
          { tag: '③', text: `} for (volatile int p = 0; p < ${(100 - duty) * 60}; ++p) __asm__ volatile("");` },
        ],
        asmLines: [
          { tag: '①', text: `mov   w11, #${duty * 24}             // [PARAM] active_burst (duty=${duty}%)` },
          { tag: '②', text: `.L_mix: ldrb w7, [x10, x3] ; strb w7, [x0, x3] // LLC + Row 交织` },
          { tag: '②', text: `eor   w8, w8, #0x3c ; strb w8, [x0, x12]       // 4KiB 跨页触达` },
          { tag: '③', text: `mov   w11, #${(100 - duty) * 60} ; .L_quiet: isb ; subs w11, w11, #1 ; b.ne .L_quiet` },
        ],
      }

    default:
      return {
        title: props.programTitle
          ? `代码访存几何与敏感通道图解：${props.programTitle}`
          : `自定义 C 代码访存几何自动解析图 (${parsedCustom.value.patternTitle})`,
        badge: `${ws} KiB (${wsRatio.value}×LLC) · ${parsedCustom.value.rwLabel}`,
        accent: '#0f766e',
        geometrySummary: `识别模式：${parsedCustom.value.patternTitle}，步进特征：${parsedCustom.value.strideLabel}，覆盖约 ${touchedPages.value} 个 4KiB 页`,
        targetSummary: [
          parsedCustom.value.channels.tlb ? 'MMU/dTLB' : '',
          'bus₁/共享 LLC',
          parsedCustom.value.channels.bus2 ? 'bus₂ 主存队列' : '',
          parsedCustom.value.channels.dram ? 'DRAM 行缓冲' : '',
        ]
          .filter(Boolean)
          .join(' + '),
        impactSummary:
          wsRatio.value > 1.05
            ? '工作集超出板端 C_LLC 容量边界，并发执行时将同时产生缓存集冲突与主存控制器队列争用'
            : '工作集位于 C_LLC 容量以内，对后台核施加的缓存行驱逐与一致性总线延迟尤为敏感',
        codeLines: parsedCustom.value.codeLines,
        asmLines: [
          { tag: '①', text: `// ARMv8-A AArch64 loop template (working_set=${ws}KiB, stride=${st}B)` },
          { tag: '②', text: `.L_custom: ldrb w7, [x0, x3]  // 访存探测点 (${parsedCustom.value.rwLabel})` },
          isWriteLike.value
            ? { tag: '②', text: `add   w7, w7, #1 ; strb w7, [x0, x3]` }
            : { tag: '②', text: `add   x6, x6, x7, uxtw` },
          { tag: '③', text: `add   x3, x3, #${st} ; cmp x3, x1 ; b.lo .L_custom` },
        ],
      }
  }
})
</script>

<template>
  <div class="icv-wrap" :style="{ '--icv-accent': meta.accent }">
    <div class="icv-head">
      <div class="icv-title-row">
        <span class="icv-core-tag">{{ coreLabel }}</span>
        <strong>{{ meta.title }}</strong>
      </div>
      <span class="icv-param-badge">{{ meta.badge }}</span>
    </div>

    <div class="icv-grid">
      <!-- 左侧：针对当前干扰原语专属绘制的访存与硬件冲击直观 SVG 图示 -->
      <div class="icv-svg-box">
        <!-- 1. CACHE 缓存集驱逐与脏行回写 -->
        <svg v-if="primitive === 'cache'" viewBox="0 0 500 215" class="icv-svg">
          <rect x="4" y="4" width="492" height="207" rx="8" fill="#f8fafc" stroke="#cbd5e1" />

          <!-- [1] 工作集步进扫掠 -->
          <text x="16" y="24" font-size="11" font-weight="700" fill="#0f172a">
            [①] 缓冲区步进扫掠 ({{ workingSetKb }} KiB = {{ wsRatio }}×C_LLC，步长 +{{ strideBytes }}B)
          </text>
          <rect x="16" y="32" width="468" height="28" rx="4" fill="#e2e8f0" stroke="#94a3b8" />
          <g v-for="b in 10" :key="b" :transform="`translate(${20 + (b - 1) * 46}, 35)`">
            <rect
              width="40"
              height="22"
              rx="3"
              :fill="isWriteLike ? '#fee2e2' : '#dbeafe'"
              :stroke="isWriteLike ? '#dc2626' : '#2563eb'"
              stroke-width="1.3"
            />
            <text x="20" y="15" text-anchor="middle" font-size="9.5" font-weight="700" :fill="isWriteLike ? '#991b1b' : '#1e40af'">
              {{ isWriteLike ? 'Dirty' : 'Read' }}
            </text>
          </g>

          <!-- 映射箭头 -->
          <line x1="250" y1="62" x2="250" y2="82" stroke="#dc2626" stroke-width="2" />
          <polygon points="245,80 255,80 250,87" fill="#dc2626" />

          <!-- [2] 共享 LLC 组相联缓存集驱逐 -->
          <rect x="16" y="88" width="468" height="62" rx="6" fill="#fff" stroke="#475569" stroke-width="1.4" />
          <text x="26" y="105" font-size="11" font-weight="700" fill="#0f172a">
            [②] 共享 LLC 组相联缓存路 (Shared LLC Set · 容量 {{ llcKb }} KiB)
          </text>
          <!-- 干扰核挤入的红块 -->
          <g v-for="w in 5" :key="'in-' + w" :transform="`translate(${26 + (w - 1) * 60}, 113)`">
            <rect width="54" height="28" rx="4" fill="#dc2626" />
            <text x="27" y="18" text-anchor="middle" font-size="9.5" font-weight="700" fill="#fff">
              {{ coreLabel }} {{ isWriteLike ? '脏行' : '占用' }}
            </text>
          </g>
          <!-- 被挤出的 Core 0 绿块 -->
          <path d="M 332 127 L 366 127" stroke="#dc2626" stroke-width="2.2" />
          <polygon points="364,122 373,127 364,132" fill="#dc2626" />
          <text x="350" y="119" text-anchor="middle" font-size="9" font-weight="700" fill="#dc2626">挤出!</text>
          <rect x="378" y="113" width="96" height="28" rx="4" fill="#dcfce7" stroke="#16a34a" stroke-dasharray="4 2" stroke-width="1.5" />
          <text x="426" y="126" text-anchor="middle" font-size="9.5" font-weight="700" fill="#166534">Core 0 热数据</text>
          <text x="426" y="137" text-anchor="middle" font-size="8.5" fill="#15803d">(被迫失效重取)</text>

          <!-- [3] 底部回写队列 -->
          <rect
            x="16"
            y="162"
            width="468"
            height="38"
            rx="5"
            :fill="isWriteLike ? '#fffbeb' : '#f1f5f9'"
            :stroke="isWriteLike ? '#d97706' : '#94a3b8'"
          />
          <text x="250" y="185" text-anchor="middle" font-size="10.5" font-weight="700" :fill="isWriteLike ? '#92400e' : '#475569'">
            {{
              isWriteLike
                ? '[③] 脏行驱逐触发 Write-Back 回写队列冲刷 → 额外消耗 bus₂ 与 DRAM 写带宽'
                : '[③] 顺序只读模式：无脏行回写，纯测试 LLC 容量路替换对 Core 0 的冲击'
            }}
          </text>
        </svg>

        <!-- 2. MEMORY 超 LLC 连续带宽流与控制器队列阻塞 -->
        <svg v-else-if="primitive === 'memory'" viewBox="0 0 500 215" class="icv-svg">
          <rect x="4" y="4" width="492" height="207" rx="8" fill="#f8fafc" stroke="#cbd5e1" />

          <!-- [1] 超 LLC 顺序流 -->
          <rect x="14" y="20" width="128" height="174" rx="6" fill="#eff6ff" stroke="#2563eb" stroke-width="1.5" />
          <text x="78" y="42" text-anchor="middle" font-size="11" font-weight="700" fill="#1e3a8a">[①] 超缓存大流</text>
          <text x="78" y="60" text-anchor="middle" font-size="10.5" font-weight="700" fill="#2563eb">
            {{ workingSetKb }} KiB
          </text>
          <text x="78" y="76" text-anchor="middle" font-size="9.5" fill="#475569">({{ wsRatio }}× C_LLC)</text>
          <rect x="26" y="92" width="104" height="26" rx="4" fill="#dbeafe" stroke="#60a5fa" />
          <text x="78" y="109" text-anchor="middle" font-size="9.5" font-weight="600" fill="#1e40af">穿透 LLC 容量</text>
          <rect x="26" y="128" width="104" height="50" rx="4" fill="#1d4ed8" />
          <text x="78" y="149" text-anchor="middle" font-size="10" font-weight="700" fill="#fff">
            {{ accessMode === 'read' ? '连续 Read 突发' : '连续 Write 突发' }}
          </text>
          <text x="78" y="165" text-anchor="middle" font-size="9" fill="#bfdbfe">+64B 满速发射</text>

          <!-- 箭头到 MC 队列 -->
          <line x1="144" y1="108" x2="172" y2="108" stroke="#2563eb" stroke-width="2.4" />
          <polygon points="170,103 179,108 170,113" fill="#2563eb" />

          <!-- [2] 内存控制器 FIFO 队列 -->
          <rect x="182" y="20" width="194" height="174" rx="6" fill="#fff" stroke="#334155" stroke-width="1.5" />
          <text x="279" y="40" text-anchor="middle" font-size="11" font-weight="700" fill="#0f172a">
            [②] 主存控制器队列 (MC FIFO)
          </text>
          <text x="279" y="55" text-anchor="middle" font-size="9.5" fill="#64748b">队列槽位被连续流占满，引发队头阻塞</text>

          <g v-for="slot in 7" :key="slot" :transform="`translate(${194 + (slot - 1) * 24}, 68)`">
            <rect
              width="20"
              height="60"
              rx="3"
              :fill="slot === 1 ? '#16a34a' : '#dc2626'"
            />
            <text x="10" y="34" text-anchor="middle" font-size="9" font-weight="700" fill="#fff">
              {{ slot === 1 ? 'C0' : accessMode === 'read' ? 'R' : 'W' }}
            </text>
          </g>
          <text x="204" y="143" text-anchor="middle" font-size="8.5" font-weight="700" fill="#166534">Core0</text>
          <text x="292" y="143" text-anchor="middle" font-size="9" font-weight="700" fill="#dc2626">
            ← {{ coreLabel }} 密集请求塞满队列 →
          </text>

          <rect x="194" y="154" width="170" height="28" rx="4" fill="#fef2f2" stroke="#fca5a5" />
          <text x="279" y="172" text-anchor="middle" font-size="9.5" font-weight="700" fill="#991b1b">
            Core 0 排队等待 Δt_queue {{ accessMode !== 'read' ? '+ 读写切换 t_WTR' : '' }}
          </text>

          <!-- [3] DRAM 总线满载 -->
          <line x1="378" y1="108" x2="402" y2="108" stroke="#dc2626" stroke-width="2.4" />
          <polygon points="400,103 409,108 400,113" fill="#dc2626" />
          <rect x="411" y="42" width="74" height="130" rx="6" fill="#e2e8f0" stroke="#475569" stroke-width="1.5" />
          <text x="448" y="85" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0f172a">[③] DRAM</text>
          <text x="448" y="102" text-anchor="middle" font-size="9.5" fill="#334155">数据总线</text>
          <text x="448" y="122" text-anchor="middle" font-size="10" font-weight="700" fill="#dc2626">带宽打满</text>
        </svg>

        <!-- 3. ROW_BUFFER 双数组同 Bank 跨行预充电冲突 -->
        <svg v-else-if="primitive === 'row_buffer'" viewBox="0 0 500 215" class="icv-svg">
          <rect x="4" y="4" width="492" height="207" rx="8" fill="#f8fafc" stroke="#cbd5e1" />

          <!-- [1] 双半区乒乓 -->
          <rect x="14" y="20" width="136" height="175" rx="6" fill="#fffbeb" stroke="#d97706" stroke-width="1.4" />
          <text x="82" y="39" text-anchor="middle" font-size="10.5" font-weight="700" fill="#92400e">[①] 双数组跨行交替</text>
          <rect x="24" y="52" width="116" height="44" rx="4" fill="#fef3c7" stroke="#f59e0b" />
          <text x="82" y="71" text-anchor="middle" font-size="10" font-weight="700" fill="#92400e">前半区 buf[off]</text>
          <text x="82" y="86" text-anchor="middle" font-size="9" fill="#b45309">映射至 Bank k · Row r₁</text>

          <text x="82" y="114" text-anchor="middle" font-size="11" font-weight="800" fill="#dc2626">⇅ 乒乓交换</text>

          <rect x="24" y="124" width="116" height="44" rx="4" fill="#fee2e2" stroke="#ef4444" />
          <text x="82" y="143" text-anchor="middle" font-size="10" font-weight="700" fill="#991b1b">后半区 buf[half+off]</text>
          <text x="82" y="158" text-anchor="middle" font-size="9" fill="#b91c1c">映射至同 Bank k · Row r₂</text>

          <!-- [2] DRAM Bank 矩阵 + 唯一行缓冲 -->
          <rect x="166" y="20" width="178" height="175" rx="6" fill="#fff" stroke="#475569" stroke-width="1.5" />
          <text x="255" y="39" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0f172a">[②] DRAM Bank k 存储阵列</text>

          <rect x="178" y="49" width="154" height="22" rx="3" fill="#fef3c7" stroke="#d97706" stroke-width="1.5" />
          <text x="255" y="64" text-anchor="middle" font-size="9.5" font-weight="700" fill="#92400e">Row r₁ (buf 前半区)</text>

          <rect x="178" y="76" width="154" height="20" rx="3" fill="#dcfce7" stroke="#16a34a" />
          <text x="255" y="90" text-anchor="middle" font-size="9" font-weight="700" fill="#166534">Row r_victim (Core 0 所在行)</text>

          <rect x="178" y="101" width="154" height="22" rx="3" fill="#fee2e2" stroke="#dc2626" stroke-width="1.5" />
          <text x="255" y="116" text-anchor="middle" font-size="9.5" font-weight="700" fill="#991b1b">Row r₂ (buf 后半区)</text>

          <path d="M 225 125 L 225 147 M 285 125 L 285 147" stroke="#dc2626" stroke-width="1.8" stroke-dasharray="3 2" />
          <rect x="178" y="149" width="154" height="34" rx="4" fill="#1e293b" />
          <text x="255" y="164" text-anchor="middle" font-size="9.5" font-weight="700" fill="#fbbf24">
            唯一行缓冲 Sense-Amp (8KiB)
          </text>
          <text x="255" y="177" text-anchor="middle" font-size="8.5" fill="#cbd5e1">同一时刻仅能打开 1 行！</text>

          <!-- [3] 延迟对比 -->
          <rect x="358" y="20" width="128" height="175" rx="6" fill="#fef2f2" stroke="#fca5a5" />
          <text x="422" y="40" text-anchor="middle" font-size="10.5" font-weight="700" fill="#991b1b">[③] 行冲突惩罚</text>
          <rect x="368" y="56" width="38" height="24" rx="3" fill="#16a34a" />
          <text x="414" y="72" font-size="9.5" font-weight="700" fill="#166534">Row Hit ~15ns</text>
          <rect x="368" y="94" width="108" height="32" rx="3" fill="#dc2626" />
          <text x="422" y="108" text-anchor="middle" font-size="9" font-weight="700" fill="#fff">PRE(t_RP)+ACT(t_RCD)</text>
          <text x="422" y="121" text-anchor="middle" font-size="9" fill="#fee2e2">Row Conflict ~62ns</text>
          <text x="422" y="152" text-anchor="middle" font-size="9.5" font-weight="700" fill="#7f1d1d">Core 0 行局部性</text>
          <text x="422" y="167" text-anchor="middle" font-size="9.5" font-weight="700" fill="#7f1d1d">被反复强制关行</text>
        </svg>

        <!-- 4. TLB 跨 4KiB 物理页跳跃与多级页表遍历 -->
        <svg v-else-if="primitive === 'tlb'" viewBox="0 0 500 215" class="icv-svg">
          <rect x="4" y="4" width="492" height="207" rx="8" fill="#f8fafc" stroke="#cbd5e1" />

          <!-- [1] 4KiB 跨页跳跃 -->
          <text x="16" y="24" font-size="11" font-weight="700" fill="#0f172a">
            [①] 每次跳跃 +4096B (整张 4KiB 页)，共横跨 {{ touchedPages }} 张物理页 ({{ workingSetKb }} KiB)
          </text>
          <g v-for="pg in 5" :key="pg" :transform="`translate(${16 + (pg - 1) * 94}, 34)`">
            <rect width="84" height="44" rx="5" fill="#fff" stroke="#7c3aed" stroke-width="1.4" />
            <rect x="4" y="4" width="22" height="36" rx="2" fill="#7c3aed" />
            <text x="15" y="26" text-anchor="middle" font-size="8.5" font-weight="700" fill="#fff">64B</text>
            <text x="55" y="21" text-anchor="middle" font-size="9.5" font-weight="700" fill="#4c1d95">
              Page {{ pg === 5 ? touchedPages : pg - 1 }}
            </text>
            <text x="55" y="34" text-anchor="middle" font-size="8.5" fill="#64748b">4096 Bytes</text>
          </g>
          <path d="M 32 82 Q 75 98 124 82 Q 170 98 218 82 Q 265 98 312 82" fill="none" stroke="#7c3aed" stroke-width="1.8" />

          <!-- [2] dTLB 容量溢出 -->
          <rect x="16" y="106" width="175" height="92" rx="6" fill="#f5f3ff" stroke="#8b5cf6" stroke-width="1.5" />
          <text x="103" y="126" text-anchor="middle" font-size="10.5" font-weight="700" fill="#4c1d95">[②] 共享 L2 dTLB 溢出</text>
          <text x="103" y="144" text-anchor="middle" font-size="9.5" fill="#5b21b6">
            触达 {{ touchedPages }} 页 &gt;&gt; 快速 TLB 槽位
          </text>
          <rect x="28" y="155" width="150" height="28" rx="4" fill="#dc2626" />
          <text x="103" y="173" text-anchor="middle" font-size="9.5" font-weight="700" fill="#fff">
            Core 0 页表映射被驱逐!
          </text>

          <line x1="193" y1="152" x2="218" y2="152" stroke="#7c3aed" stroke-width="2.2" />
          <polygon points="216,147 225,152 216,157" fill="#7c3aed" />

          <!-- [3] 4 级硬件页表遍历器 -->
          <rect x="228" y="106" width="256" height="92" rx="6" fill="#fff" stroke="#475569" stroke-width="1.5" />
          <text x="356" y="126" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0f172a">
            [③] MMU 硬件页表遍历 (4 级元数据查表)
          </text>
          <g v-for="(lv, li) in ['PGD', 'PUD', 'PMD', 'PTE']" :key="lv" :transform="`translate(${240 + li * 59}, 138)`">
            <rect width="48" height="28" rx="4" fill="#ede9fe" stroke="#7c3aed" stroke-width="1.3" />
            <text x="24" y="18" text-anchor="middle" font-size="10" font-weight="700" fill="#4c1d95">{{ lv }}</text>
            <text v-if="li < 3" x="53.5" y="18" text-anchor="middle" font-size="10" font-weight="700" fill="#7c3aed">→</text>
          </g>
          <text x="356" y="186" text-anchor="middle" font-size="9.5" font-weight="600" fill="#dc2626">
            每次 TLB Miss 额外注入 4 次 LLC/DRAM 页表读取流量
          </text>
        </svg>

        <!-- 5. SS_PTR_CHASE 反预取随机指针追踪闭环 -->
        <svg v-else-if="primitive === 'ss_ptr_chase'" viewBox="0 0 500 215" class="icv-svg">
          <rect x="4" y="4" width="492" height="207" rx="8" fill="#f8fafc" stroke="#cbd5e1" />

          <text x="16" y="24" font-size="11" font-weight="700" fill="#0f172a">
            [①] Knuth 洗牌构建单环随机指针链：p = *(void **)p（节点步距完全随机）
          </text>

          <!-- 6 个缓存行槽位与非线性跳跃弧线 -->
          <g v-for="(nd, ni) in ['Slot 0', 'Slot 1', 'Slot 2', 'Slot 3', 'Slot 4', 'Slot 5']" :key="nd" :transform="`translate(${18 + ni * 79}, 52)`">
            <rect width="68" height="36" rx="5" fill="#fffbeb" stroke="#d97706" stroke-width="1.6" />
            <text x="34" y="16" text-anchor="middle" font-size="9.5" font-weight="700" fill="#92400e">{{ nd }}</text>
            <text x="34" y="29" text-anchor="middle" font-size="8.5" font-family="Consolas, monospace" fill="#b45309">
              *next → {{ [3, 5, 0, 4, 1, 2][ni] }}
            </text>
          </g>
          <!-- 跨槽位跳跃弧线 -->
          <path d="M 52 52 Q 170 22 288 52" fill="none" stroke="#d97706" stroke-width="1.8" />
          <path d="M 288 88 Q 328 112 368 88" fill="none" stroke="#dc2626" stroke-width="1.8" />
          <path d="M 368 52 Q 250 25 131 52" fill="none" stroke="#b45309" stroke-width="1.8" stroke-dasharray="4 2" />

          <!-- [2] 硬件预取器失效 -->
          <rect x="16" y="114" width="186" height="84" rx="6" fill="#fef2f2" stroke="#ef4444" stroke-width="1.4" />
          <text x="109" y="135" text-anchor="middle" font-size="10.5" font-weight="700" fill="#991b1b">
            [②] 硬件步长预取器失效
          </text>
          <text x="109" y="154" text-anchor="middle" font-size="9.5" fill="#7f1d1d">地址增量 Δaddr 伪随机跳变</text>
          <text x="109" y="172" text-anchor="middle" font-size="10" font-weight="700" fill="#dc2626">
            ✗ HW Prefetch 命中率 ≈ 0%
          </text>

          <!-- [3] 串行数据依赖链 MLP=1 -->
          <rect x="216" y="114" width="268" height="84" rx="6" fill="#fff" stroke="#475569" stroke-width="1.4" />
          <text x="350" y="135" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0f172a">
            [③] 严格串行数据依赖链 (MLP = 1，无法重叠)
          </text>
          <g v-for="st in 3" :key="st" :transform="`translate(${228 + (st - 1) * 84}, 148)`">
            <rect width="70" height="24" rx="3" fill="#b45309" />
            <text x="35" y="16" text-anchor="middle" font-size="9" font-weight="700" fill="#fff">
              Load #{{ st }} 停顿
            </text>
          </g>
          <text x="350" y="188" text-anchor="middle" font-size="9" fill="#475569">
            前一指针返回前，乱序执行引擎无法提前发起下一次访存
          </text>
        </svg>

        <!-- 6. BUS_COHERENCY 跨核共享行原子锁与一致性窥探风暴 -->
        <svg v-else-if="primitive === 'bus_coherency'" viewBox="0 0 500 215" class="icv-svg">
          <rect x="4" y="4" width="492" height="207" rx="8" fill="#f8fafc" stroke="#cbd5e1" />

          <!-- 顶排核心 -->
          <rect x="18" y="18" width="96" height="44" rx="5" fill="#dcfce7" stroke="#16a34a" stroke-width="1.6" />
          <text x="66" y="37" text-anchor="middle" font-size="10" font-weight="700" fill="#166534">Core 0 (被测核)</text>
          <text x="66" y="52" text-anchor="middle" font-size="9" fill="#15803d">常规缓存读写</text>

          <g v-for="c in 3" :key="c" :transform="`translate(${136 + (c - 1) * 116}, 18)`">
            <rect width="104" height="44" rx="5" fill="#fee2e2" stroke="#dc2626" stroke-width="1.6" />
            <text x="52" y="36" text-anchor="middle" font-size="10" font-weight="700" fill="#991b1b">
              [①] Core {{ c }} 原子加
            </text>
            <text x="52" y="51" text-anchor="middle" font-size="8.5" font-family="Consolas, monospace" fill="#b91c1c">
              atomic_fetch_add
            </text>
          </g>

          <!-- 连线到 bus1 -->
          <line x1="66" y1="62" x2="66" y2="96" stroke="#16a34a" stroke-width="2" />
          <line v-for="c in 3" :key="'l'+c" :x1="188 + (c - 1) * 116" y1="62" :x2="188 + (c - 1) * 116" y2="96" stroke="#0284c7" stroke-width="2.4" />

          <!-- [2] bus1 一致性窥探广播总线 -->
          <rect x="18" y="96" width="464" height="42" rx="5" fill="#fff" stroke="#0284c7" stroke-width="2.2" />
          <text x="250" y="114" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0369a1">
            [②] bus₁ 缓存一致性互连总线 · RFO 独占请求 &amp; Snoop Invalidate 全核广播风暴
          </text>
          <text x="250" y="129" text-anchor="middle" font-size="9.5" fill="#dc2626" font-weight="600">
            ⇄ 缓存行状态在各核间高频 Modified (M) ↔ Invalid (I) 乒乓迁移，阻塞 Core 0 窥探仲裁
          </text>

          <line x1="250" y1="138" x2="250" y2="156" stroke="#0284c7" stroke-width="2.2" />

          <!-- [3] 共享 64B 对齐行环 -->
          <rect x="56" y="156" width="388" height="42" rx="6" fill="#e0f2fe" stroke="#0284c7" stroke-width="1.5" />
          <text x="250" y="174" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0c4a6e">
            [③] 全局共享缓存行环 shared_coherency_ring[64] (每项强制 64B 对齐)
          </text>
          <text x="250" y="189" text-anchor="middle" font-size="9" fill="#0369a1">
            持续锁住一致性目录与 Snoop Filter 带宽
          </text>
        </svg>

        <!-- 7. TIM_DUTY_MIXER 占空比步进三通道时分混合器 -->
        <svg v-else-if="primitive === 'tim_duty_mixer'" viewBox="0 0 500 215" class="icv-svg">
          <rect x="4" y="4" width="492" height="207" rx="8" fill="#f8fafc" stroke="#cbd5e1" />

          <text x="16" y="25" font-size="11" font-weight="700" fill="#0f172a">
            [①] PWM 周期占空比精准控强：当前激活 {{ dutyPct }}% 窗口 / 静默冷却 {{ 100 - dutyPct }}% 窗口
          </text>

          <!-- 动态占空比波形槽 -->
          <rect x="16" y="36" width="468" height="40" rx="6" fill="#e2e8f0" stroke="#64748b" />
          <rect
            x="16"
            y="36"
            :width="Math.max(48, (468 * Math.min(100, Math.max(10, dutyPct))) / 100)"
            height="40"
            rx="6"
            fill="#0d9488"
          />
          <text
            :x="16 + Math.max(48, (468 * Math.min(100, Math.max(10, dutyPct))) / 100) / 2"
            y="60"
            text-anchor="middle"
            font-size="10"
            font-weight="700"
            fill="#fff"
          >
            ACTIVE BURST ({{ dutyPct }}%)
          </text>
          <text
            v-if="dutyPct < 95"
            :x="16 + (468 * dutyPct) / 100 + (468 * (100 - dutyPct)) / 200"
            y="60"
            text-anchor="middle"
            font-size="9.5"
            font-weight="700"
            fill="#334155"
          >
            QUIET / nanosleep ({{ 100 - dutyPct }}%)
          </text>

          <!-- [2] 三通道时分切片展开 -->
          <text x="16" y="102" font-size="10.5" font-weight="700" fill="#0f172a">
            [②] 激活窗口内部：单核时分交织注入三类异构通道流量
          </text>
          <rect x="16" y="112" width="148" height="46" rx="5" fill="#fee2e2" stroke="#dc2626" stroke-width="1.4" />
          <text x="90" y="132" text-anchor="middle" font-size="10" font-weight="700" fill="#991b1b">分片 A · 缓存脏写</text>
          <text x="90" y="148" text-anchor="middle" font-size="9" fill="#b91c1c">+64B 驱逐共享 LLC</text>

          <rect x="176" y="112" width="148" height="46" rx="5" fill="#fef3c7" stroke="#d97706" stroke-width="1.4" />
          <text x="250" y="132" text-anchor="middle" font-size="10" font-weight="700" fill="#92400e">分片 B · DRAM 跨行</text>
          <text x="250" y="148" text-anchor="middle" font-size="9" fill="#b45309">+8KiB 触发行缓冲预充电</text>

          <rect x="336" y="112" width="148" height="46" rx="5" fill="#ede9fe" stroke="#7c3aed" stroke-width="1.4" />
          <text x="410" y="132" text-anchor="middle" font-size="10" font-weight="700" fill="#4c1d95">分片 C · 跨页触达</text>
          <text x="410" y="148" text-anchor="middle" font-size="9" fill="#6d28d9">+4KiB 施压 dTLB 页表</text>

          <!-- [3] 底部说明 -->
          <rect x="16" y="168" width="468" height="30" rx="5" fill="#f0fdfa" stroke="#5eead4" />
          <text x="250" y="187" text-anchor="middle" font-size="9.5" font-weight="700" fill="#115e59">
            [③] 通过 25%→50%→75%→100% 步进调节，精准定位跨通道耦合恶化拐点且避开总线饱和死区
          </text>
        </svg>

        <!-- 7b. ASM_MICRO ARMv8-A 内联汇编微架构直驱图示 -->
        <svg v-else-if="primitive === 'asm_micro'" viewBox="0 0 500 215" class="icv-svg">
          <rect x="4" y="4" width="492" height="207" rx="4" fill="#f8fafc" stroke="#cbd5e1" />

          <text x="16" y="23" font-size="11" font-weight="700" fill="#0f172a">
            [①] ARMv8-A 内联汇编流水线直驱 ({{ workingSetKb }} KiB · +{{ strideBytes }}B · 占空比 {{ dutyPct }}%)
          </text>

          <!-- 指令流水框 -->
          <rect x="16" y="34" width="468" height="44" rx="3" fill="#0f172a" stroke="#be185d" stroke-width="1.6" />
          <text x="28" y="53" font-size="10.5" font-family="Consolas, monospace" font-weight="700" fill="#f472b6">
            {{
              accessMode === 'read_write'
                ? '1: ldaxr x7,[x8]  ->  add x7,x7,#1  ->  stlxr w9,x7,[x8]  ->  cbnz w9,1b'
                : accessMode === 'random'
                  ? 'stnp x6, x3, [x8]   ->   dc civac, x8   ->   dsb ish'
                  : accessMode === 'read'
                    ? 'ldr x7, [x8]        ->   dsb ishld      (抑制乱序访存重叠)'
                    : 'str x6, [x8]        ->   dc civac, x8   ->   dsb ish'
            }}
          </text>
          <text x="28" y="69" font-size="9" font-family="Consolas, monospace" fill="#fbbf24">
            [PARAM] x0=buf({{ workingSetKb }}KiB)  x4=#{{ strideBytes }}  duty={{ dutyPct }}%  // 绕过编译器寄存器合并优化
          </text>

          <!-- 双路微架构冲击 -->
          <line x1="138" y1="78" x2="138" y2="100" stroke="#be185d" stroke-width="2" />
          <line x1="362" y1="78" x2="362" y2="100" stroke="#0284c7" stroke-width="2" />

          <rect x="16" y="100" width="224" height="58" rx="3" fill="#fdf2f8" stroke="#be185d" stroke-width="1.4" />
          <text x="128" y="119" text-anchor="middle" font-size="10.5" font-weight="700" fill="#831843">
            [②] PoC 全局一致性点维护 (dc civac)
          </text>
          <text x="128" y="135" text-anchor="middle" font-size="9.5" fill="#9d174d">
            强制清理并作废 L1/L2 缓存行直达主存
          </text>
          <text x="128" y="149" text-anchor="middle" font-size="9" font-weight="700" fill="#be185d">
            小工作集即可产生确定性 bus₂ 脏回写流
          </text>

          <rect x="256" y="100" width="228" height="58" rx="3" fill="#eff6ff" stroke="#0284c7" stroke-width="1.4" />
          <text x="370" y="119" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0c4a6e">
            [②] 独占监视器 &amp; 共享域屏障 (dsb ish)
          </text>
          <text x="370" y="135" text-anchor="middle" font-size="9.5" fill="#0369a1">
            LL/SC 独占锁 + 内部共享域事务同步等待
          </text>
          <text x="370" y="149" text-anchor="middle" font-size="9" font-weight="700" fill="#0284c7">
            持续争抢 Core 0 的 bus₁ 一致性窥探通道
          </text>

          <rect x="16" y="168" width="468" height="30" rx="3" fill="#fffbeb" stroke="#d97706" />
          <text x="250" y="187" text-anchor="middle" font-size="9.5" font-weight="700" fill="#92400e">
            [③] 支持 __aarch64__ 原生指令、__x86_64__ (lock xaddq + clflush + mfence) 与 C11 原子三级跨平台回退
          </text>
        </svg>

        <!-- 8. CUSTOM_C / 程序库基准 C 代码自动静态解析图示 -->
        <svg v-else viewBox="0 0 500 215" class="icv-svg">
          <rect x="4" y="4" width="492" height="207" rx="8" fill="#f8fafc" stroke="#cbd5e1" />

          <!-- [1] 自动识别出的代码访存特征 -->
          <rect x="16" y="16" width="468" height="52" rx="6" fill="#fff" stroke="#0f766e" stroke-width="1.5" />
          <text x="28" y="36" font-size="10.5" font-weight="700" fill="#134e4a">
            [①] C 代码循环静态解析：{{ parsedCustom.patternTitle }}
          </text>
          <text x="28" y="55" font-size="9.5" fill="#334155">
            步进跨度：{{ parsedCustom.strideLabel }} · 访存性质：{{ parsedCustom.rwLabel }} · 触达约 {{ touchedPages }} 张 4KiB 页
          </text>

          <!-- [2] 工作集 vs C_LLC 容量比例尺 -->
          <text x="16" y="88" font-size="10.5" font-weight="700" fill="#0f172a">
            [②] 工作集容量边界对照：当前 {{ workingSetKb }} KiB vs 板端共享 C_LLC ({{ llcKb }} KiB)
          </text>
          <rect x="16" y="96" width="468" height="26" rx="5" fill="#e2e8f0" />
          <rect
            x="16"
            y="96"
            :width="Math.min(468, Math.max(44, (wsRatio / 2.2) * 468))"
            height="26"
            rx="5"
            :fill="wsRatio > 1.05 ? '#dc2626' : '#0d9488'"
          />
          <!-- 1x C_LLC 分界标线 -->
          <line :x1="16 + (1.0 / 2.2) * 468" y1="91" :x2="16 + (1.0 / 2.2) * 468" y2="128" stroke="#0f172a" stroke-width="2" stroke-dasharray="3 2" />
          <text :x="16 + (1.0 / 2.2) * 468" y="138" text-anchor="middle" font-size="9" font-weight="700" fill="#0f172a">
            ▲ 1.0× C_LLC ({{ llcKb }} KiB) 缓存溢出分界线
          </text>
          <text x="26" y="113" font-size="9.5" font-weight="700" fill="#fff">
            {{ workingSetKb }} KiB ({{ wsRatio }}× LLC · {{ wsRatio > 1.05 ? '超缓存主存穿透区' : 'LLC 缓存驻留敏感区' }})
          </text>

          <!-- [3] 激活/敏感的片上共享硬件通道灯牌 -->
          <text x="16" y="160" font-size="10.5" font-weight="700" fill="#0f172a">
            [③] 该代码段主要交互的片上共享硬件部件：
          </text>
          <g
            v-for="(node, idx) in [
              { k: 'tlb', lbl: 'MMU / dTLB', on: parsedCustom.channels.tlb },
              { k: 'bus1', lbl: 'bus₁ 一致性总线', on: parsedCustom.channels.bus1 },
              { k: 'llc', lbl: '共享末级缓存 LLC', on: parsedCustom.channels.llc },
              { k: 'bus2', lbl: 'bus₂ 主存队列', on: parsedCustom.channels.bus2 },
              { k: 'dram', lbl: 'DRAM 行缓冲', on: parsedCustom.channels.dram },
            ]"
            :key="node.k"
            :transform="`translate(${16 + idx * 95}, 168)`"
          >
            <rect
              width="88"
              height="28"
              rx="5"
              :fill="node.on ? '#ccfbf1' : '#f1f5f9'"
              :stroke="node.on ? '#0f766e' : '#cbd5e1'"
              :stroke-width="node.on ? 1.6 : 1"
            />
            <text
              x="44"
              y="18"
              text-anchor="middle"
              font-size="9"
              font-weight="700"
              :fill="node.on ? '#115e59' : '#94a3b8'"
            >
              {{ node.on ? '● ' : '○ ' }}{{ node.lbl }}
            </text>
          </g>
        </svg>
      </div>

      <!-- 右侧：1:1 锚点对应的 C11 / ARM64 汇编代码片段（含关键词与参数位高亮）与三步机理拆解 -->
      <div class="icv-detail-box">
        <div class="icv-code-card">
          <div class="icv-code-hd">
            <div class="icv-hd-left">
              <span>{{ codeViewMode === 'asm' ? 'ARMv8-A AArch64 // 核心循环汇编' : codeViewMode === 'both' ? 'C11 源码 ↔ ARM64 汇编对照' : 'ISO C11 // 核心执行代码' }}</span>
              <span class="icv-hl-legend">
                <i class="lg-kw">关键词</i>
                <i class="lg-param">参数位</i>
                <i class="lg-asm">汇编/寄存器</i>
              </span>
            </div>
            <div class="icv-lang-switch">
              <button
                type="button"
                class="sw-btn"
                :class="{ active: codeViewMode === 'c' }"
                @click="codeViewMode = 'c'"
              >
                C11 源码
              </button>
              <button
                type="button"
                class="sw-btn"
                :class="{ active: codeViewMode === 'asm' }"
                @click="codeViewMode = 'asm'"
              >
                ARM64 汇编
              </button>
              <button
                type="button"
                class="sw-btn"
                :class="{ active: codeViewMode === 'both' }"
                @click="codeViewMode = 'both'"
              >
                C/ASM 对照
              </button>
            </div>
          </div>

          <div class="icv-dual-code" :class="{ 'is-split': codeViewMode === 'both' }">
            <div v-if="codeViewMode !== 'asm'" class="icv-code-lines hl-code-surface">
              <div v-if="codeViewMode === 'both'" class="icv-sub-cap">C11 LOOP</div>
              <div v-for="(ln, idx) in meta.codeLines" :key="'c-' + idx" class="icv-cl">
                <span class="icv-tag" :class="{ empty: !ln.tag }">{{ ln.tag || '·' }}</span>
                <code v-html="renderHighlightedLine(ln.text, 'c')"></code>
              </div>
            </div>

            <div v-if="codeViewMode !== 'c'" class="icv-code-lines asm-pane hl-code-surface">
              <div v-if="codeViewMode === 'both'" class="icv-sub-cap asm-cap">ARMv8-A (-O2)</div>
              <div v-for="(ln, idx) in meta.asmLines" :key="'a-' + idx" class="icv-cl">
                <span class="icv-tag" :class="{ empty: !ln.tag }">{{ ln.tag || '·' }}</span>
                <code v-html="renderHighlightedLine(ln.text, 'asm')"></code>
              </div>
            </div>
          </div>
        </div>

        <div class="icv-facts">
          <div class="icv-fact">
            <span class="fk">① 访存几何</span>
            <span class="fv">{{ meta.geometrySummary }}</span>
          </div>
          <div class="icv-fact">
            <span class="fk">② 冲击部件</span>
            <span class="fv">{{ meta.targetSummary }}</span>
          </div>
          <div class="icv-fact">
            <span class="fk">③ 争用机理</span>
            <span class="fv">{{ meta.impactSummary }}</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.icv-wrap {
  margin-top: 9px;
  background: #ffffff;
  border: 1px solid #cfd7e3;
  border-top: 2.5px solid var(--icv-accent, #1e3a5f);
  border-radius: 3px;
  padding: 10px 12px;
  box-shadow: none;
}

.icv-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.icv-title-row {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 12.5px;
  color: #0f172a;
}
.icv-core-tag {
  background: var(--icv-accent, #1e3a5f);
  color: #fff;
  font-size: 10px;
  font-weight: 700;
  padding: 2px 6px;
  border-radius: 2px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.icv-param-badge {
  font-size: 10.5px;
  font-family: 'Consolas', monospace;
  font-weight: 700;
  color: #334155;
  background: #f1f5f9;
  border: 1px solid #cbd5e1;
  padding: 2px 7px;
  border-radius: 2px;
}

.icv-grid {
  display: grid;
  grid-template-columns: 1.22fr 1fr;
  gap: 12px;
  align-items: stretch;
}

.icv-svg-box {
  background: #f8fafc;
  border-radius: 7px;
  display: flex;
  align-items: center;
}
.icv-svg {
  width: 100%;
  height: auto;
  display: block;
}

.icv-detail-box {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}

.icv-code-card {
  background: #0d1520;
  border: 1px solid #1e293b;
  border-radius: 3px;
  overflow: hidden;
}
.icv-code-hd {
  background: #131e2d;
  border-bottom: 1px solid #1e293b;
  padding: 5px 8px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 10.5px;
  font-weight: 700;
  color: #e2e8f0;
}
.icv-hd-left {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.icv-hl-legend {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 9.5px;
  font-weight: 600;
}
.icv-hl-legend i {
  font-style: normal;
  padding: 0 4px;
  border-radius: 2px;
}
.lg-kw {
  color: #60a5fa;
  background: rgba(96, 165, 250, 0.14);
}
.lg-param {
  color: #fbbf24;
  background: rgba(245, 158, 11, 0.18);
  border-bottom: 1px solid #f59e0b;
}
.lg-asm {
  color: #f472b6;
  background: rgba(244, 114, 182, 0.14);
}
.icv-lang-switch {
  display: inline-flex;
  gap: 3px;
}
.sw-btn {
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-size: 10px;
  color: #94a3b8;
  background: #0f172a;
  border: 1px solid #334155;
  border-radius: 2px;
  padding: 1px 6px;
  cursor: pointer;
}
.sw-btn.active {
  color: #0f172a;
  background: #38bdf8;
  border-color: #38bdf8;
  font-weight: 700;
}
.icv-dual-code.is-split {
  display: grid;
  grid-template-columns: 1fr 1fr;
}
.icv-dual-code.is-split .asm-pane {
  border-left: 1px solid #1e293b;
}
.icv-sub-cap {
  font-size: 9px;
  font-weight: 800;
  letter-spacing: 0.05em;
  color: #60a5fa;
  margin-bottom: 3px;
}
.icv-sub-cap.asm-cap {
  color: #f472b6;
}
.icv-code-lines {
  padding: 7px 9px;
  font-family: 'JetBrains Mono', 'Consolas', monospace;
  font-size: 11px;
  line-height: 1.55;
  overflow-x: auto;
}
.icv-cl {
  display: flex;
  align-items: baseline;
  gap: 6px;
  white-space: pre;
}
.icv-cl code {
  color: #e2e8f0;
}
.icv-tag {
  flex-shrink: 0;
  font-size: 10px;
  font-weight: 800;
  color: #fbbf24;
  width: 15px;
  text-align: center;
}
.icv-tag.empty {
  color: #475569;
}

.icv-facts {
  display: flex;
  flex-direction: column;
  gap: 5px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 7px;
  padding: 7px 9px;
}
.icv-fact {
  display: grid;
  grid-template-columns: 70px 1fr;
  gap: 6px;
  font-size: 11.5px;
  line-height: 1.45;
}
.fk {
  font-weight: 700;
  color: #1e293b;
}
.fv {
  color: #475569;
}

@media (max-width: 1150px) {
  .icv-grid {
    grid-template-columns: 1fr;
  }
}
</style>
