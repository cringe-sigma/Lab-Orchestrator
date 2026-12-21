/**
 * 面向人类理解的 ARM64 目标码语义翻译、热点循环单步解剖 (OSACA / uiCA 方法) 与 C↔汇编行级溯源对齐引擎 (Godbolt 方法)
 */
import type { GccOptSidePayload } from '../api/client'
import { parseAsmToCfg, type AsmBasicBlock, type AsmParsedInsn, type ParsedAsmCfg } from './asmCfgParser'

export type InsnCategory = 'stack' | 'simd' | 'mem' | 'alu' | 'branch'

export interface ExplainedInsn {
  lineNo: number
  addr: string
  code: string
  category: InsnCategory
  categoryLabel: string
  humanText: string
  cLine: number | null
}

export interface HotLoopPortrait {
  title: string
  blockRange: string
  insnCount: number
  storageMode: string
  dataWidthMode: string
  contentionImplication: string
  mix: {
    total: number
    stack: number
    simd: number
    mem: number
    alu: number
    branch: number
    stackPct: number
    simdPct: number
    memPct: number
    aluPct: number
    branchPct: number
  }
  explainedInsns: ExplainedInsn[]
}

export interface TransformDiffCard {
  tag: string
  tone: 'code' | 'good' | 'simd' | 'loop' | 'neutral'
  title: string
  detail: string
}

export interface SourceAlignedRow {
  lineNo: number
  color: string
  cTextA: string
  cTextB: string
  cChanged: boolean
  insnsA: ExplainedInsn[]
  insnsB: ExplainedInsn[]
  summaryA: string
  summaryB: string
}

const SOURCE_BAND_PALETTE = [
  '#2f5568',
  '#2e6b5e',
  '#7c5295',
  '#9a5b3c',
  '#3b6e8c',
  '#6b705c',
  '#8c4a5e',
  '#4a6b82',
]

export function explainArm64Insn(ins: AsmParsedInsn, cLine: number | null = null): ExplainedInsn {
  const m = ins.mnemonic.toLowerCase()
  const op = ins.operands
  const opLow = op.toLowerCase()

  let category: InsnCategory = 'alu'
  let categoryLabel = '寄存器算术'
  let humanText = '寄存器计算或数据搬移'

  if (/^(?:stp|ldp)\s+x29,\s*x30/i.test(`${m} ${op}`)) {
    category = 'stack'
    categoryLabel = '栈帧序言/收尾'
    humanText = m.startsWith('st') ? '保存上一层栈帧指针 x29 与返回地址 x30' : '恢复栈帧指针与返回地址，准备退出函数'
  } else if ((m === 'sub' || m === 'add') && /^sp,\s*sp/i.test(op)) {
    category = 'stack'
    categoryLabel = '栈空间伸缩'
    humanText = m === 'sub' ? '在栈上开辟局部变量存储空间' : '释放当前函数的栈空间'
  } else if (ins.isStack) {
    category = 'stack'
    categoryLabel = '栈内存溢出 [sp]'
    humanText = ins.isLoad
      ? '从栈内存槽位取回局部变量（额外占用私有 L1D 读端口）'
      : '把中间结果写回栈内存槽位（未驻留寄存器，产生冗余栈写）'
  } else if (ins.isSimd) {
    category = 'simd'
    categoryLabel = 'NEON 向量'
    if (m === 'ldp' && /\bq\d+/i.test(op)) {
      humanText = '256-bit 双向量突发读取：1 条指令连续读入 32 字节数据（高并发填充 MSHR）'
    } else if (m === 'stp' && /\bq\d+/i.test(op)) {
      humanText = '256-bit 双向量突发写回：1 条指令连续写入 32 字节（推高写回队列压力）'
    } else if (ins.isLoad || m.startsWith('ld1')) {
      humanText = '128-bit 向量加载：单次从缓存行并行读入 16 字节元素'
    } else if (ins.isStore || m.startsWith('st1')) {
      humanText = '128-bit 向量存储：单次向缓存行并行写回 16 字节元素'
    } else if (m === 'movi' || m === 'dup') {
      humanText = '向量常量广播：将常数同时铺满 128-bit 向量的全部并行通道'
    } else if (m.includes('aba')) {
      humanText = '16 路并行绝对差累加 |a - b|（单指令替代多次标量减法与取绝对值）'
    } else if (m.includes('adalp') || m.includes('addlp') || m.includes('shll')) {
      humanText = 'NEON 向量宽化并行归约累加（防溢出的多路相邻元素合并求和）'
    } else if (m === 'uaddlv' || m === 'saddlv' || m === 'addv') {
      humanText = '向量跨通道水平总和归约（将多路并行累加器汇总为单一标量结果）'
    } else if (m === 'fmov' || m === 'umov') {
      humanText = '在 NEON 向量寄存器与通用整数寄存器之间传递归约结果'
    } else {
      humanText = 'NEON 128-bit SIMD 多路并行向量算术运算（单周期处理 4~16 个元素）'
    }
  } else if (ins.isLoad) {
    category = 'mem'
    categoryLabel = '数据读取 Load'
    if (m === 'ldp') {
      humanText = '成对双寄存器合并读取（1 次访存加载 16 字节相邻数据）'
    } else if (m === 'ldrb' || m === 'ldrsb') {
      humanText = '标量单字节读取（仅取 1 Byte，未向量化，并发访存度低）'
    } else if (m === 'ldrh' || m === 'ldrsh') {
      humanText = '标量双字节半字读取（2 Bytes）'
    } else {
      humanText = '标量内存加载（从缓存行/主存读取 4~8 字节数据至通用寄存器）'
    }
  } else if (ins.isStore) {
    category = 'mem'
    categoryLabel = '数据写入 Store'
    if (m === 'stp') {
      humanText = '成对双寄存器合并写入（连续改写 16 字节，缓存行置 Dirty）'
    } else if (m === 'strb') {
      humanText = '标量单字节写回（改写 1 Byte 并使整条 64B 缓存行变为脏行）'
    } else {
      humanText = '标量内存写入（将寄存器结果写回缓冲区缓存行）'
    }
  } else if (ins.termKind !== 'none' || m === 'cmp' || m === 'cmn' || m === 'tst') {
    category = 'branch'
    categoryLabel = '比较/控制流'
    if (ins.termKind === 'return') {
      humanText = '函数返回：通过 x0 输出最终校验和 checksum'
    } else if (m === 'cbz' || m === 'cbnz') {
      humanText = `空输入/零值前置守卫：条件满足时直接跳转至 ${ins.targetDisplay || '目标块'}`
    } else if (m === 'cmp' || m === 'cmn' || m === 'tst') {
      humanText = '比较循环计数或缓冲区边界指针，更新状态标志位'
    } else if (ins.termKind === 'uncond_branch') {
      humanText = `无条件跳转至基本块 ${ins.targetDisplay}`
    } else {
      humanText = `条件分支跳转：满足循环/分支条件时跳往 ${ins.targetDisplay}`
    }
  } else {
    category = 'alu'
    categoryLabel = '寄存器算术'
    if (m === 'csel' || m === 'csinc' || m === 'csinv' || m === 'cneg' || m === 'csneg') {
      humanText = '无分支谓词化选择/取绝对值（消除了 C 代码中的 if/三元分支跳转停顿）'
    } else if (m === 'lsl' || m === 'lsr' || m === 'asr' || opLow.includes('lsl')) {
      humanText = '移位寻址缩放（用单周期移位替代数组下标乘法偏移）'
    } else if (m === 'madd' || m === 'msub' || m === 'mul') {
      humanText = '二维索引乘加或数值乘法计算'
    } else if (m === 'subs') {
      humanText = '循环计数器递减并同时更新零标志位（合并减法与 cmp）'
    } else if (m === 'add' || m === 'sub') {
      humanText = '寄存器内数值累加或缓冲区归纳指针步进'
    } else if (m === 'mov' || m === 'movz' || m === 'movk') {
      humanText = '在寄存器内初始化常量或拷贝寄存器变量（零内存开销）'
    }
  }

  return {
    lineNo: ins.lineNo,
    addr: ins.addrDisplay,
    code: ins.cleanText,
    category,
    categoryLabel,
    humanText,
    cLine,
  }
}

export function extractHotLoopPortrait(side: GccOptSidePayload, cfg?: ParsedAsmCfg): HotLoopPortrait {
  const parsed = cfg || parseAsmToCfg(side.target_code)
  const lineMap = side.line_to_c || {}

  // Pick blocks belonging to the deepest natural loop (or highest memory+SIMD block if fully unrolled)
  let hotBlocks: AsmBasicBlock[] = []
  let title = '函数主体执行核'
  if (parsed.stats.maxLoopDepth > 0) {
    const maxD = parsed.stats.maxLoopDepth
    // Prefer loop blocks at maxDepth that have actual memory/SIMD work; if there are multiple loops at maxDepth (e.g. SIMD main loop + scalar epilogue), pick the largest/SIMD one!
    const deepestLoops = parsed.loops.filter((l) => l.depth === maxD)
    if (deepestLoops.length > 0) {
      let bestLoop = deepestLoops[0]
      let bestScore = -1
      for (const lp of deepestLoops) {
        const sub = parsed.blocks.slice(lp.minBlockId, lp.maxBlockId + 1)
        const sc = sub.reduce((acc, b) => acc + b.simdOps * 5 + b.loads * 2 + b.stores * 2 + b.insns.length, 0)
        if (sc > bestScore) {
          bestScore = sc
          bestLoop = lp
        }
      }
      hotBlocks = parsed.blocks.slice(bestLoop.minBlockId, bestLoop.maxBlockId + 1)
      title = `最内层热点循环核 (L${maxD} · BB${bestLoop.minBlockId}..BB${bestLoop.maxBlockId})`
    }
  }
  if (hotBlocks.length === 0 && parsed.blocks.length > 0) {
    const sorted = [...parsed.blocks].sort(
      (a, b) => b.simdOps * 4 + b.loads + b.stores + b.insns.length - (a.simdOps * 4 + a.loads + a.stores + a.insns.length),
    )
    hotBlocks = [sorted[0]]
    title = `核心热点基本块 (${sorted[0].label} · 循环已完全展开)`
  }

  const rawInsns = hotBlocks.flatMap((b) => b.insns)
  const explained = rawInsns.map((ins) => explainArm64Insn(ins, lineMap[String(ins.lineNo)] ?? null))

  const total = Math.max(1, explained.length)
  const stack = explained.filter((x) => x.category === 'stack').length
  const simd = explained.filter((x) => x.category === 'simd').length
  const mem = explained.filter((x) => x.category === 'mem').length
  const alu = explained.filter((x) => x.category === 'alu').length
  const branch = explained.filter((x) => x.category === 'branch').length

  const pct = (n: number) => Math.round((n / total) * 100)

  const storageMode =
    stack >= 3
      ? `局部变量驻留栈内存（单步含 ${stack} 条 [sp] 栈读写，消耗私有 L1D 带宽）`
      : simd > 0
        ? '全部驻留 128-bit NEON 向量寄存器与通用寄存器（0 栈溢出）'
        : '全部晋升至 ARM64 通用寄存器 x0..x30（0 栈溢出）'

  const has256Burst = rawInsns.some((i) => i.mnemonic === 'ldp' && /\bq\d+/i.test(i.operands))
  const has128Pair = rawInsns.some((i) => i.isPair && !/\bq\d+/i.test(i.operands))
  const dataWidthMode = has256Burst
    ? '256-bit 双向量宽突发 (每条访存横跨 32 Bytes · 16~32 路元素并行)'
    : simd > 0
      ? '128-bit NEON 向量并行 (每条访存横跨 16 Bytes · 8~16 路元素并行)'
      : has128Pair
        ? '128-bit 成对双字合并访存 (ldp/stp 每步 16 Bytes)'
        : '标量逐元素单点访存 (每次仅读写 1~8 Bytes · 串行发射)'

  const contentionImplication =
    simd > 0
      ? '单核计算极快，但单位时间向 Shared LLC / MSHR 与内存总线注入的突发请求密度最高，多核共运行时减速比 (IF) 往往显著放大。'
      : stack >= 3
        ? '单核耗时被私有 L1D 栈读写拖慢，向共享 LLC/DRAM 发射请求的间隔被拉大，表观争用减速比 (IF) 偏低但绝对耗时最长。'
        : '标量寄存器流水均衡发射访存请求，消除了栈噪声，受共享缓存容量驱逐与行缓冲冲突影响中等。'

  const firstB = hotBlocks[0]
  const lastB = hotBlocks[hotBlocks.length - 1]
  const blockRange =
    firstB && lastB
      ? firstB.id === lastB.id
        ? `${firstB.label} (${firstB.anchorTitle})`
        : `${firstB.label}..${lastB.label}`
      : 'BB0'

  return {
    title,
    blockRange,
    insnCount: explained.length,
    storageMode,
    dataWidthMode,
    contentionImplication,
    mix: {
      total: explained.length,
      stack,
      simd,
      mem,
      alu,
      branch,
      stackPct: pct(stack),
      simdPct: pct(simd),
      memPct: pct(mem),
      aluPct: pct(alu),
      branchPct: Math.max(0, 100 - pct(stack) - pct(simd) - pct(mem) - pct(alu)),
    },
    explainedInsns: explained,
  }
}

export function buildTransformationCards(
  sideA: GccOptSidePayload,
  sideB: GccOptSidePayload,
  cfgA: ParsedAsmCfg,
  cfgB: ParsedAsmCfg,
  sameSource: boolean,
): TransformDiffCard[] {
  const cards: TransformDiffCard[] = []
  const sa = sideA.stats
  const sb = sideB.stats

  if (!sameSource) {
    const linesA = (sideA.source_c || '').split('\n')
    const linesB = (sideB.source_c || '').split('\n')
    const maxL = Math.max(linesA.length, linesB.length)
    const changedSnippets: string[] = []
    let diffCount = 0
    for (let i = 0; i < maxL; i++) {
      const la = (linesA[i] || '').trim()
      const lb = (linesB[i] || '').trim()
      if (la !== lb) {
        diffCount++
        if (changedSnippets.length < 2 && (lb || la)) {
          changedSnippets.push(`L${i + 1}: ${lb || '(删除)'}`)
        }
      }
    }
    cards.push({
      tag: '源码改动',
      tone: 'code',
      title: `C 源码发生 ${diffCount} 行修改`,
      detail: changedSnippets.length
        ? `关键改动行：${changedSnippets.join(' ； ')}`
        : '方案 A 与方案 B 使用了不同的受测 C 源码实现。',
    })
  }

  const spDiff = sb.stack_spills - sa.stack_spills
  if (spDiff <= -3) {
    cards.push({
      tag: '寄存器晋升 (Mem2Reg)',
      tone: 'good',
      title: `栈内存读写减少 ${Math.abs(spDiff)} 条 (${sa.stack_spills} → ${sb.stack_spills})`,
      detail: '编译器把循环计数器、指针和累加器从栈内存 [sp] 提升进 CPU 寄存器，不再每次循环都读写栈。',
    })
  } else if (spDiff >= 3 && sb.simd_insns === 0) {
    cards.push({
      tag: '栈溢出退化',
      tone: 'neutral',
      title: `栈内存读写增加 +${spDiff} 条 (${sa.stack_spills} → ${sb.stack_spills})`,
      detail: '局部变量频繁回写栈槽，单核基础执行周期大幅增加。',
    })
  }

  const simdDiff = sb.simd_insns - sa.simd_insns
  if (simdDiff > 0) {
    cards.push({
      tag: 'NEON 自动向量化',
      tone: 'simd',
      title: `激活 ${sb.simd_insns} 条 128-bit 向量指令 (${sa.simd_insns} → ${sb.simd_insns})`,
      detail: '原本逐个元素串行计算的循环被改写为 16 字节宽度的 SIMD 并行流水，并自动附加标量余数收尾分支。',
    })
  } else if (simdDiff < 0) {
    cards.push({
      tag: '退回标量流水',
      tone: 'neutral',
      title: `关闭 NEON 向量化 (${sa.simd_insns} → ${sb.simd_insns} 条 SIMD)`,
      detail: '循环退回标量单元素读写，单核吞吐下降，但瞬时总线突发争用密度同步降低。',
    })
  }

  if (cfgB.stats.loopCount < cfgA.stats.loopCount) {
    cards.push({
      tag: '循环完全展开',
      tone: 'loop',
      title: `自然循环回边减少 (${cfgA.stats.loopCount} → ${cfgB.stats.loopCount} 个循环)`,
      detail: '内层小次数循环被编译器直接摊平为连续指令，彻底消除了内层循环比较与跳转开销。',
    })
  } else if (cfgB.stats.loopCount > cfgA.stats.loopCount) {
    cards.push({
      tag: '主/尾循环分裂',
      tone: 'loop',
      title: `控制流拆分为 ${cfgB.stats.loopCount} 个循环域 (${cfgA.stats.loopCount} → ${cfgB.stats.loopCount})`,
      detail: '编译器为满足向量对齐或展开步幅，将单循环拆成了「高速主循环」+「末尾余数收尾循环」。',
    })
  } else if (Math.abs(sb.code_bytes - sa.code_bytes) >= 48) {
    const grown = sb.code_bytes > sa.code_bytes
    cards.push({
      tag: grown ? '循环多路展开' : '目标码体积压缩',
      tone: 'loop',
      title: `.text 体积 ${sa.code_bytes} B → ${sb.code_bytes} B (${grown ? '+' : ''}${sb.code_bytes - sa.code_bytes} B)`,
      detail: grown
        ? '单次迭代内复制展开多路访存计算以摊薄分支开销，指令缓存 (L1 I-Cache) 占用相应增大。'
        : '抑制循环展开与对齐填充，生成更紧凑的指令流以适配小容量嵌入式 I-Cache。',
    })
  }

  const hasPredB = /\b(?:csel|csinc|cneg|csneg|uaba|saba)\b/i.test(sideB.target_code)
  const hasPredA = /\b(?:csel|csinc|cneg|csneg|uaba|saba)\b/i.test(sideA.target_code)
  if (hasPredB && !hasPredA) {
    cards.push({
      tag: '分支谓词化消解',
      tone: 'good',
      title: '条件分支转化为无分支指令 (Branchless)',
      detail: '用 ARM64 条件取反/选择 (cneg/csel) 或向量绝对差指令消除了循环体内的条件跳转，避免流水线分支预测失败冲刷。',
    })
  }

  if (cards.length === 0) {
    cards.push({
      tag: '指令调度重排',
      tone: 'neutral',
      title: `指令总数 ${sa.total_insns} → ${sb.total_insns} 条，访存 ${sa.mem_loads + sa.mem_stores} → ${sb.mem_loads + sb.mem_stores} 条`,
      detail: '两方案控制流骨架相近，差异主要集中在寄存器分配次序、归纳指针后变址合并与流水线延迟隐藏调度。',
    })
  }

  return cards
}

function summarizeGroupForHuman(list: ExplainedInsn[], hasMappingData: boolean): string {
  if (list.length === 0) {
    return hasMappingData ? '✓ 已被编译器外提 / 合并消除 (0 条独立指令)' : '合并至相邻语句流水'
  }
  const simd = list.filter((x) => x.category === 'simd').length
  const stack = list.filter((x) => x.category === 'stack').length
  const mem = list.filter((x) => x.category === 'mem').length
  const br = list.filter((x) => x.category === 'branch').length
  const parts: string[] = [`生成 ${list.length} 条指令`]
  if (simd > 0) parts.push(`NEON向量×${simd}`)
  if (mem > 0) parts.push(`访存×${mem}`)
  if (stack > 0) parts.push(`栈读写×${stack}`)
  if (br > 0) parts.push(`分支比较×${br}`)
  return parts.join(' · ')
}

export function buildSourceToAsmAlignment(
  sideA: GccOptSidePayload,
  sideB: GccOptSidePayload,
  cfgA?: ParsedAsmCfg,
  cfgB?: ParsedAsmCfg,
): SourceAlignedRow[] {
  const parsedA = cfgA || parseAsmToCfg(sideA.target_code)
  const parsedB = cfgB || parseAsmToCfg(sideB.target_code)
  const mapA = sideA.line_to_c || {}
  const mapB = sideB.line_to_c || {}
  const hasMapA = Object.keys(mapA).length > 0
  const hasMapB = Object.keys(mapB).length > 0

  const byCLineA = new Map<number, ExplainedInsn[]>()
  for (const blk of parsedA.blocks) {
    for (const ins of blk.insns) {
      const cl = mapA[String(ins.lineNo)]
      if (cl) {
        if (!byCLineA.has(cl)) byCLineA.set(cl, [])
        byCLineA.get(cl)!.push(explainArm64Insn(ins, cl))
      }
    }
  }

  const byCLineB = new Map<number, ExplainedInsn[]>()
  for (const blk of parsedB.blocks) {
    for (const ins of blk.insns) {
      const cl = mapB[String(ins.lineNo)]
      if (cl) {
        if (!byCLineB.has(cl)) byCLineB.set(cl, [])
        byCLineB.get(cl)!.push(explainArm64Insn(ins, cl))
      }
    }
  }

  const linesA = (sideA.source_c || '').split('\n')
  const linesB = (sideB.source_c || '').split('\n')
  const maxLines = Math.max(linesA.length, linesB.length)

  const rows: SourceAlignedRow[] = []
  let colorIdx = 0
  for (let lno = 1; lno <= maxLines; lno++) {
    const rawA = linesA[lno - 1] ?? ''
    const rawB = linesB[lno - 1] ?? ''
    const tA = rawA.trim()
    const tB = rawB.trim()

    // Skip pure blank lines, pure braces, or pure comments unless one side changed or mapped instructions exist
    const ia = byCLineA.get(lno) || []
    const ib = byCLineB.get(lno) || []
    const isTrivial =
      (!tA && !tB) ||
      ((tA === '{' || tA === '}') && (tB === '{' || tB === '}') && ia.length === 0 && ib.length === 0) ||
      (tA.startsWith('/*') && tB.startsWith('/*') && ia.length === 0 && ib.length === 0) ||
      (tA.startsWith('//') && tB.startsWith('//') && ia.length === 0 && ib.length === 0)
    if (isTrivial) continue

    // Skip #define lines if identical and have 0 instructions (keep if edited!)
    if (tA.startsWith('#define') && tA === tB && ia.length === 0 && ib.length === 0) {
      continue
    }

    const color = SOURCE_BAND_PALETTE[colorIdx % SOURCE_BAND_PALETTE.length]
    colorIdx++

    rows.push({
      lineNo: lno,
      color,
      cTextA: rawA,
      cTextB: rawB,
      cChanged: tA !== tB,
      insnsA: ia,
      insnsB: ib,
      summaryA: summarizeGroupForHuman(ia, hasMapA),
      summaryB: summarizeGroupForHuman(ib, hasMapB),
    })
  }

  return rows
}
