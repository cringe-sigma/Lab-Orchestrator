/**
 * 计算机体系结构与嵌入式实时性领域语义同义词搜索引擎
 * 支持上位词/同义词/中英文缩写双向或层级检索：
 * - 搜索 "cache" / "缓存" -> 自动匹配 LLC、Shared LLC、L1/L2/L3、MSHR、缓存行、脏行回写、dc civac 等
 * - 搜索 "tlb" / "页表" / "page" -> 自动匹配 dTLB、MMU、页表遍历、跨页等
 * - 搜索 "dram" / "memory" / "内存" -> 自动匹配 主存、行缓冲、Row Buffer、DRAM Bank 等
 * - 搜索 "bus" / "总线" / "coherency" -> 自动匹配 互连、一致性、MOESI、Snoop、原子锁等
 * - 搜索 "pmu" / "perf" -> 自动匹配 硬件性能计数器、HEM、IPC、MPKI 等
 * - 搜索 "wcet" / "deadline" -> 自动匹配 HWM、最坏耗时、截止时限、Slack 余量等
 */

const DOMAIN_EXPANSION_RULES: Array<{
  triggers: string[]
  expansions: string[]
}> = [
  {
    triggers: ['cache', 'caches', 'caching', '缓存'],
    expansions: [
      'cache',
      '缓存',
      'llc',
      'c_llc',
      'shared llc',
      'l1',
      'l1d',
      'l1i',
      'l2',
      'l3',
      'dcache',
      'icache',
      'mshr',
      '末级缓存',
      '共享缓存',
      '缓存行',
      '脏行',
      '回写',
      'write-back',
      '组相联',
      'set-associative',
      'civac',
    ],
  },
  {
    triggers: ['llc', 'c_llc', 'shared_llc', '末级缓存', '共享缓存'],
    expansions: [
      'llc',
      'c_llc',
      'shared llc',
      'last-level cache',
      '末级缓存',
      '共享缓存',
      'l2缓存',
      'l3缓存',
      '缓存写',
    ],
  },
  {
    triggers: ['tlb', 'dtlb', 'itlb', 'mmu', '页表', 'page', '跨页'],
    expansions: [
      'tlb',
      'dtlb',
      'itlb',
      'mmu',
      'page walk',
      'page-table',
      'page_table',
      '页表',
      '跨页',
      '地址转换',
      '4096b',
      '4kib',
    ],
  },
  {
    triggers: ['dram', 'ddr', 'lpddr', 'memory', 'mem', '主存', '内存'],
    expansions: [
      'dram',
      'ddr',
      'lpddr',
      'memory',
      '主存',
      '内存',
      'row buffer',
      'row_buffer',
      '行缓冲',
      '跨行',
      '存储体',
      'bank',
      '主存带宽',
    ],
  },
  {
    triggers: ['row', 'row_buffer', 'rowbuffer', 'bank', '行缓冲', '跨行', '行冲突'],
    expansions: [
      'row buffer',
      'row_buffer',
      'dram bank',
      'bank',
      '行缓冲',
      '跨行',
      '行冲突',
      '存储体',
      't_rp',
      't_rcd',
    ],
  },
  {
    triggers: ['bus', 'interconnect', 'axi', 'ace', '总线', '互连'],
    expansions: [
      'bus',
      'bus1',
      'bus2',
      'bus_coherency',
      'interconnect',
      'axi',
      'ace',
      '总线',
      '互连',
      '一致性',
      'coherency',
      'snoop',
      '嗅探',
      '原子锁',
    ],
  },
  {
    triggers: ['coherency', 'coherence', 'moesi', 'mesi', 'snoop', '一致性', '嗅探'],
    expansions: [
      'coherency',
      'coherence',
      'bus_coherency',
      'moesi',
      'mesi',
      'snoop',
      '一致性',
      '嗅探',
      '原子',
    ],
  },
  {
    triggers: ['pmu', 'perf', 'hem', 'ipc', 'mpki', '计数器', '性能计数', '硬件计数'],
    expansions: [
      'pmu',
      'perf',
      'hem',
      'ipc',
      'mpki',
      '性能计数',
      '硬件计数',
      '硬件性能计数',
      '硬件事件',
      'performance monitoring',
    ],
  },
  {
    triggers: ['wcet', 'hwm', '最坏', '高水位', '最坏耗时'],
    expansions: [
      'wcet',
      'wcet_obs',
      'hwm',
      '最坏耗时',
      '最坏执行时间',
      '最坏情况',
      '高水位',
      '最大耗时',
    ],
  },
  {
    triggers: ['deadline', 'slack', '时限', '截止', '余量', '总时限', '预算'],
    expansions: [
      'deadline',
      'd_max',
      'd_e2e',
      'slack',
      '总时限',
      '端到端总时限',
      '阶段预算',
      '截止时限',
      '截止期',
      '时限余量',
      '安全余量',
    ],
  },
  {
    triggers: ['bandwidth', 'bw', 'stream', 'dma', '带宽'],
    expansions: ['bandwidth', 'stream', 'dma', '带宽', '连续流', '流式'],
  },
  {
    triggers: ['ptr', 'pointer', '指针', '链表'],
    expansions: ['ptr', 'pointer', 'ptr_chase', 'ss_ptr_chase', '指针', '链表'],
  },
  {
    triggers: ['atomic', 'lock', 'mutex', '原子', '原子锁'],
    expansions: ['atomic', 'lock', 'bus_coherency', '原子', '原子锁', '互斥锁'],
  },
  {
    triggers: ['simd', 'neon', 'vector', '向量'],
    expansions: ['simd', 'neon', 'vector', '向量', '128-bit'],
  },
  {
    triggers: ['asm', 'assembly', '汇编'],
    expansions: ['asm', 'asm_micro', 'assembly', '汇编', 'civac', 'aarch64'],
  },
  {
    triggers: ['duty', '占空比'],
    expansions: ['duty', 'duty_pct', 'tim_duty_mixer', '占空比'],
  },
  {
    triggers: ['stride', '步长'],
    expansions: ['stride', 'stride_bytes', '步长', '跨步'],
  },
]

export function expandSearchToken(rawToken: string): string[] {
  const tk = rawToken.trim().toLowerCase()
  if (!tk) return []
  const set = new Set<string>([tk])
  for (const rule of DOMAIN_EXPANSION_RULES) {
    if (
      rule.triggers.some(
        (tr) =>
          tr === tk ||
          (tk.length >= 3 && tr.startsWith(tk)) ||
          (tr.length >= 2 && /[\u4e00-\u9fff]/.test(tr) && tk.includes(tr)),
      )
    ) {
      for (const ex of rule.expansions) {
        set.add(ex.toLowerCase())
      }
    }
  }
  return Array.from(set)
}

/**
 * 多词 AND 语义搜索匹配：
 * 用户输入的每个空格分隔词（如 "cache 2参"）展开领域同义词后，均需在文本中命中任一等价词
 */
export function matchesSemanticSearch(haystackRaw: string, queryRaw: string): boolean {
  const q = (queryRaw || '').trim().toLowerCase()
  if (!q) return true
  const hay = (haystackRaw || '').toLowerCase()
  const tokens = q.split(/\s+/).filter(Boolean)
  for (const tk of tokens) {
    const candidates = expandSearchToken(tk)
    if (!candidates.some((cand) => hay.includes(cand))) {
      return false
    }
  }
  return true
}
