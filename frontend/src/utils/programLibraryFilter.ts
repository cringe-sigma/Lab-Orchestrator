import type { CProgramCompatIssue, CProgramLibraryItem } from '../api/client'
import { parseCodeParamTags } from './codeParamTags'
import { matchesSemanticSearch } from './semanticSearch'

export const SHARED_RESOURCE_OPTIONS = [
  'Shared LLC',
  'DRAM 行缓冲',
  'dTLB 页表',
  '主存带宽',
  '总线一致性',
] as const

export const PROG_TYPE_PRESETS = [
  '2D 滑窗计算型',
  '模板卷积访存型',
  '密集矩阵计算型',
  '跨步频谱变换型',
  '随机指针追踪型',
  '树索引随机查找型',
  '跨页随机探测型',
  '跨页批量拷贝型',
  '环形字典流处理型',
  '顺序带宽流密集型',
  '自定义 C 核心片段',
  '板端完整 .c 源码',
  '板端可执行二进制',
] as const

export type CompatFilterPreset =
  | ''
  | 'recommended'
  | 'verified'
  | 'goal_llc'
  | 'goal_dram_tlb'
  | 'goal_bw'
  | 'has_caution'

export interface ResolvedProgramMeta {
  author: string
  progType: string
  paramCount: number
  paramLabel: string
  sharedResources: string[]
  extraTags: string[]
  isFavorite: boolean
}

export function inferSharedResourcesClient(sensitivityTags = '', workingSetKb = 1024): string[] {
  const txt = (sensitivityTags || '').toLowerCase()
  const out: string[] = []
  if (/llc|缓存|cache|局部性|脏行|组冲突/.test(txt)) out.push('Shared LLC')
  if (/行缓冲|row|bank|dram|跳/.test(txt)) out.push('DRAM 行缓冲')
  if (/tlb|页表|mmu|跨页|页帧|page/.test(txt)) out.push('dTLB 页表')
  if (/带宽|流|stream|dma|写回队列|拷贝/.test(txt) || workingSetKb >= 3072) out.push('主存带宽')
  if (/总线|一致性|snoop|原子|锁/.test(txt)) out.push('总线一致性')
  if (out.length === 0) out.push('Shared LLC')
  return out
}

export function resolveProgramMeta(p: CProgramLibraryItem): ResolvedProgramMeta {
  const paramCount =
    typeof p.param_count === 'number'
      ? p.param_count
      : Array.isArray(p.param_tags)
        ? p.param_tags.length
        : parseCodeParamTags(p.c_code || '').length

  const sharedResources =
    Array.isArray(p.shared_resources) && p.shared_resources.length > 0
      ? p.shared_resources
      : inferSharedResourcesClient(p.sensitivity_tags, p.working_set_kb)

  return {
    author: (p.author || '').trim() || (p.is_builtin ? '实验室内置基准' : '团队自定义'),
    progType: (p.prog_type || '').trim() || p.category || '访存基准',
    paramCount,
    paramLabel: paramCount > 0 ? `@${paramCount}参` : '0参',
    sharedResources,
    extraTags: Array.isArray(p.extra_tags) ? p.extra_tags : [],
    isFavorite: Boolean(p.is_favorite),
  }
}

export function sharedResourceTone(res: string): 'llc' | 'dram' | 'tlb' | 'bw' | 'bus' {
  const s = res.toLowerCase()
  if (s.includes('dram') || s.includes('行缓冲')) return 'dram'
  if (s.includes('tlb') || s.includes('页表')) return 'tlb'
  if (s.includes('带宽')) return 'bw'
  if (s.includes('总线') || s.includes('一致性')) return 'bus'
  return 'llc'
}

export interface ProgramFilterCriteria {
  query?: string
  onlyFavorites?: boolean
  category?: string
  sharedResource?: string
  progType?: string
  author?: string
  paramBucket?: '' | '0' | '1_2' | '3_plus' | string
  compatPreset?: CompatFilterPreset
  favoritesFirst?: boolean
}

export function matchesParamBucket(paramCount: number, bucket = ''): boolean {
  if (!bucket) return true
  if (bucket === '0') return paramCount === 0
  if (bucket === '1_2') return paramCount >= 1 && paramCount <= 2
  if (bucket === '3_plus') return paramCount >= 3
  if (bucket.startsWith('exact:')) {
    const target = Number(bucket.slice(6))
    return Number.isFinite(target) ? paramCount === target : true
  }
  return true
}

export function matchesCompatPreset(p: CProgramLibraryItem, preset: CompatFilterPreset = ''): boolean {
  if (!preset) return true
  const c = p.compat
  if (!c) {
    if (preset === 'recommended') return Boolean(p.recommended_train)
    return false
  }
  if (preset === 'recommended') return c.tier === 'recommended' || (c.risk_level === 'clean' && c.fit_score >= 82)
  if (preset === 'verified') return c.run_status === 'verified'
  if (preset === 'goal_llc') return c.goal_buckets.includes('llc_focus')
  if (preset === 'goal_dram_tlb') return c.goal_buckets.includes('dram_tlb_focus')
  if (preset === 'goal_bw') return c.goal_buckets.includes('bw_stream_focus')
  if (preset === 'has_caution') return c.issues.length > 0 || c.risk_level !== 'clean'
  return true
}

export function filterAndSortPrograms(
  programs: CProgramLibraryItem[],
  criteria: ProgramFilterCriteria,
): CProgramLibraryItem[] {
  const qTokens = (criteria.query || '')
    .trim()
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)

  const cat = criteria.category || '全部'
  const resFilter = (criteria.sharedResource || '').trim()
  const typeFilter = (criteria.progType || '').trim()
  const authorFilter = (criteria.author || '').trim()
  const paramBucket = criteria.paramBucket || ''
  const compatPreset = criteria.compatPreset || ''
  const favOnly = Boolean(criteria.onlyFavorites)
  const favFirst = criteria.favoritesFirst !== false

  const filtered = programs.filter((p) => {
    const meta = resolveProgramMeta(p)
    if (favOnly && !meta.isFavorite) return false
    if (cat && cat !== '全部' && p.category !== cat) return false
    if (resFilter && !meta.sharedResources.includes(resFilter)) return false
    if (typeFilter && meta.progType !== typeFilter) return false
    if (authorFilter && meta.author !== authorFilter) return false
    if (!matchesParamBucket(meta.paramCount, paramBucket)) return false
    if (!matchesCompatPreset(p, compatPreset)) return false

    if (qTokens.length > 0) {
      const issueWords = (p.compat?.issues || []).map((i) => `${i.short_tag} ${i.category} ${i.code}`).join(' ')
      const primaryHaystack = [
        p.name,
        p.key,
        p.category,
        meta.author,
        meta.progType,
        meta.paramLabel,
        `${meta.paramCount}参`,
        `${meta.paramCount}个参数`,
        `${meta.paramCount}参数`,
        meta.paramCount > 0 ? '@param 参数化' : '无参数 固定参数',
        ...meta.sharedResources,
        ...meta.extraTags,
        p.sensitivity_tags,
        `${p.working_set_kb}kib`,
        `${p.working_set_kb}kb`,
        `${p.working_set_kb}k`,
        meta.isFavorite ? '收藏 已收藏 star fav' : '',
        p.compat?.run_badge || '',
        p.compat?.tier_label || '',
        p.compat?.llc_fit_tag || '',
        issueWords,
      ].join(' ')

      const rawQ = (criteria.query || '').trim().toLowerCase()
      const descLiteralMatch = qTokens.every((tk) => (p.description || '').toLowerCase().includes(tk))
      if (!matchesSemanticSearch(primaryHaystack, rawQ) && !descLiteralMatch) return false
    }
    return true
  })

  return [...filtered].sort((a, b) => {
    if (favFirst) {
      const fa = a.is_favorite ? 1 : 0
      const fb = b.is_favorite ? 1 : 0
      if (fa !== fb) return fb - fa
    }
    const sa = a.compat?.fit_score ?? (a.recommended_train ? 80 : 70)
    const sb = b.compat?.fit_score ?? (b.recommended_train ? 80 : 70)
    return sb - sa
  })
}

export function formatCompatHoverTip(p: CProgramLibraryItem): string {
  const c = p.compat
  if (!c) return p.description || ''
  const lines: string[] = [
    `目标环境: ${c.board_name} (${c.os_label})`,
    `实测状态: ${c.run_badge}${c.verify_source_label ? ` · 来源: ${c.verify_source_label}` : ''}`,
    `缓存比例: 工作集 ${p.working_set_kb} KiB (${c.llc_fit_tag}) · 适配评分 ${c.fit_score}/100`,
  ]
  if (c.issues.length === 0) {
    lines.push('适配结论: ✓ 无裸 malloc 缺页、无跨页物理地址假定、ISA 完全兼容')
  } else {
    for (const iss of c.issues) {
      lines.push(`[${iss.short_tag}] ${iss.why}\n  ↳ 建议: ${iss.fix}`)
    }
  }
  return lines.join('\n')
}

/**
 * 编辑器内实时静态扫描自定义 C 代码的板端/OS 适配风险 (malloc 懒分配、地址映射 VA≠PA、物理基址、栈溢出、ISA 与指针截断)
 */
export function scanLiveCodeAdaptationIssues(
  cCode: string,
  workingSetKb = 1024,
  llcKb = 1024,
  arch = 'aarch64',
  pageSizeB = 4096,
): CProgramCompatIssue[] {
  const code = cCode || ''
  const issues: CProgramCompatIssue[] = []

  if (/\b(?:malloc|calloc|realloc|valloc|aligned_alloc)\s*\(/.test(code)) {
    const hasFree = /\bfree\s*\(/.test(code)
    const hasMemset = /\bmemset\s*\(/.test(code) || /\bcalloc\s*\(/.test(code)
    issues.push({
      code: 'malloc_lazy_fault',
      severity: hasFree ? 'caution' : 'blocker',
      short_tag: hasFree ? '动态 malloc 缺页抖动' : '裸 malloc 未释放/缺页',
      category: '内存分配 (malloc)',
      why: !hasFree
        ? '调用了 malloc 但未配对 free()，多轮采样会持续泄漏内存；且 Linux ≥128KB 首次触页触发缺页异常。'
        : !hasMemset
          ? 'Linux glibc malloc 采用懒分配，首次读写才映射物理页帧，产生内核缺页抖动污染计时。'
          : '循环体内动态堆分配会引入 ptmalloc 锁与碎片波动。',
      fix: '建议直接使用参数传入的 64B 对齐预触页缓冲区 vbuf (长度 vlen)，无需自行 malloc。',
    })
  }

  if (
    /\balloca\s*\(/.test(code) ||
    /\b(?:uint8_t|int8_t|char|short|int|long|float|double|uint32_t|uint64_t)\s+[A-Za-z_]\w*\s*\[\s*[1-9]\d{4,}\s*\]/.test(
      code,
    )
  ) {
    issues.push({
      code: 'stack_vla',
      severity: 'caution',
      short_tag: '大数组入栈溢出风险',
      category: '内存分配 (malloc)',
      why: '在线程栈上分配大数组，嵌入式 Linux/RTOS 线程栈有限，易触发 SIGSEGV 栈越界。',
      fix: '请改用 vbuf 指针切片替代大局部栈数组。',
    })
  }

  if (/\/dev\/mem\b|MAP_FIXED\b|0x(?:3f|fe|7e|ff)[0-9a-f]{6}\b/i.test(code)) {
    issues.push({
      code: 'mmio_phys_addr',
      severity: 'blocker',
      short_tag: '物理地址/MMIO硬编码',
      category: '虚实地址映射',
      why: '硬编码了芯片外设物理地址或 /dev/mem，跨开发板基址不同且受内核 STRICT_DEVMEM 拦截。',
      fix: '请改为基于用户态虚拟缓冲区 vbuf 的访存测试。',
    })
  } else if (/\bmmap\s*\(/.test(code)) {
    issues.push({
      code: 'custom_mmap',
      severity: 'caution',
      short_tag: '自定义 mmap 需校验',
      category: '虚实地址映射',
      why: '直接调用 mmap：未加 MAP_POPULATE 或未校验 MAP_FAILED 时易引发缺页或崩溃。',
      fix: '请校验返回值 != MAP_FAILED，大页映射前先确认板端 HugePages 已分配。',
    })
  }

  if (/\b4096\b|\b0x1000\b/.test(code)) {
    if (pageSizeB !== 4096) {
      issues.push({
        code: 'page_size_4k_hardcode',
        severity: 'caution',
        short_tag: `4KB页假定≠系统${Math.round(pageSizeB / 1024)}KB`,
        category: '虚实地址映射',
        why: `代码写死 4096 页步长，而目标板页长为 ${pageSizeB}B。`,
        fix: '建议通过 @param 参数化页步长或使用 sysconf(_SC_PAGESIZE)。',
      })
    } else {
      issues.push({
        code: 'va_pa_cross_page',
        severity: 'info',
        short_tag: '跨 4KB 页 VA≠PA',
        category: '虚实地址映射',
        why: 'Linux 4KB 分页 + ASLR 下，跨页虚拟步长的物理页帧离散分布，同时耦合 dTLB 与 DRAM 行缓冲。',
        fix: '测 TLB 准确；若需固定物理 DRAM Bank 冲突建议配 2MB HugePages。',
      })
    }
  }

  const isArm = arch.includes('aarch64') || arch.includes('arm')
  if (/#\s*include\s*<\s*(?:immintrin|emmintrin|xmmintrin|avxintrin)\.h\s*>/.test(code) && isArm) {
    issues.push({
      code: 'isa_mismatch',
      severity: 'blocker',
      short_tag: 'x86 头文件不兼容 ARM',
      category: '指令集与对齐',
      why: `当前开发板为 ${arch}，无法编译 x86 SIMD Intrinsics。`,
      fix: '请改用标准 C 循环（GCC -O3 自动生成 NEON）或 <arm_neon.h>。',
    })
  }

  if (
    arch.includes('64') &&
    /\(\s*(?:unsigned\s+int|uint32_t|int)\s*\)\s*(?:&|[A-Za-z_]\w*(?:buf|ptr|addr))/i.test(code)
  ) {
    issues.push({
      code: 'ptr_trunc_32',
      severity: 'blocker',
      short_tag: '64位指针截断风险',
      category: '指令集与对齐',
      why: '64 位 Linux 下将指针强转为 32 位整数会截断高 32 位地址导致 SIGSEGV。',
      fix: '请改用 uintptr_t 或 size_t。',
    })
  }

  if (/\(\s*(?:uint64_t|int64_t|double|uint32_t)\s*\*\s*\)\s*\([^)]*\+\s*(?:1|2|3|5|6|7)\b/.test(code)) {
    issues.push({
      code: 'unaligned_cast',
      severity: 'caution',
      short_tag: '非对齐宽指针风险',
      category: '指令集与对齐',
      why: '非对齐偏移强转为宽整型指针解引用，在严格对齐模式下可能触发 SIGBUS。',
      fix: '建议改用 memcpy 或保证偏移按 sizeof(T) 对齐。',
    })
  }

  if (workingSetKb >= Math.max(3072, llcKb * 3) && issues.length === 0) {
    issues.push({
      code: 'large_heap_prefault',
      severity: 'info',
      short_tag: '大工作集预触页提示',
      category: '内存分配 (malloc)',
      why: `工作集 ${workingSetKb} KiB 远超 LLC (${llcKb} KiB)：独立移植时裸 malloc 需预触页。`,
      fix: '平台运行器已自动 64B 对齐并预触页。',
    })
  }

  return issues
}
