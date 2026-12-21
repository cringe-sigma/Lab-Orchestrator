/**
 * ARMv8-A / GCC 汇编清单 (gcc -S) 与 ELF 目标机器码反汇编 (objdump -d) -> 2D 基本块控制流图 (Basic-Block CFG) 解析与 A-B 拓扑对比器
 *
 * 采用编译原理标准基本块首指令划分算法 (Dragon Book Algorithm 8.5) + 二维分支通道划分：
 *  1. 识别所有标签 (.Lxx / 函数入口) 与十六进制偏移地址 (0x..)，解析条件分支 (b.<cond>, cbz/cbnz, tbz/tbnz)、无条件跳转 (b) 与返回指令 (ret)
 *  2. 划分基本块 (Basic Blocks, BB0..BBk)，构建有向控制流边 (Fallthrough / Taken / Jump / Back-Edge)
 *  3. 基于控制流回边自动识别自然循环 (Natural Loops) 与嵌套深度，区分主热点循环与向量化后的标量余数收尾循环 (Epilogue / Fallback Loop)
 *  4. 为每个基本块分配 2D 分支通道 (laneCol: 主干通道 0 / 分流与余数通道 1 / 汇合中心 0.5) 及指令构成比例条，并支持跨图 A⇒B 结构演化映射
 */

export interface AsmParsedInsn {
  idx: number
  lineNo: number
  addrKey: string
  addrDisplay: string
  labels: string[]
  mnemonic: string
  operands: string
  comment: string
  cleanText: string
  isLoad: boolean
  isStore: boolean
  isStack: boolean
  isSimd: boolean
  isPair: boolean
  isCall: boolean
  isCmpOrBr: boolean
  termKind: 'none' | 'cond_branch' | 'uncond_branch' | 'return'
  targetKey: string
  targetDisplay: string
}

export type AsmNodeKind =
  | 'entry'
  | 'guard'
  | 'simd_loop'
  | 'simd_unrolled'
  | 'epilogue_loop'
  | 'stack_loop'
  | 'scalar_loop'
  | 'setup'
  | 'exit'

export type AsmMacroStage = 'entry_guard' | 'main_loop' | 'tail_loop' | 'exit'

export interface AsmBasicBlock {
  id: number
  label: string // e.g. "BB0"
  anchorTitle: string // e.g. "Entry · +0x0" or ".L3 · L24"
  startLine: number
  endLine: number
  startAddr: string
  insns: AsmParsedInsn[]
  loads: number
  stores: number
  stackOps: number
  nonStackMemOps: number
  simdOps: number
  pairOps: number
  branchOps: number
  aluOps: number
  isEntry: boolean
  isExit: boolean
  isLoopHeader: boolean
  isGuardFork: boolean
  loopDepth: number
  dominantTone: 'simd' | 'stack' | 'loop' | 'exit' | 'scalar' | 'guard' | 'tail'
  nodeKind: AsmNodeKind
  shortRole: string
  keyOpHint: string
  laneCol: 0 | 1 | 0.5
  macroStage: AsmMacroStage
  humanRole: string
  summaryTag: string
  previewLines: string[]
}

export interface AsmCfgEdge {
  id: string
  from: number
  to: number
  kind: 'fallthrough' | 'taken' | 'jump' | 'back'
  label: string
}

export interface AsmNaturalLoop {
  id: string
  headerId: number
  latchId: number
  minBlockId: number
  maxBlockId: number
  depth: number
  isSimdLoop: boolean
  isTailLoop: boolean
}

export interface ParsedAsmCfg {
  fnName: string
  hasTwoLanes: boolean
  blocks: AsmBasicBlock[]
  edges: AsmCfgEdge[]
  loops: AsmNaturalLoop[]
  stats: {
    blockCount: number
    edgeCount: number
    loopCount: number
    maxLoopDepth: number
    simdBlocks: number
    stackBlocks: number
    guardBlocks: number
    tailBlocks: number
    totalStackOps: number
    totalSimdOps: number
    totalInsns: number
  }
}

export interface AsmCfgBridgeLink {
  id: string
  fromStage: AsmMacroStage
  toStage: AsmMacroStage
  tone: 'guard' | 'simd' | 'tail' | 'stack_clean' | 'unroll' | 'neutral'
  title: string
  metric: string
}

export interface AsmCfgPairComparison {
  identical: boolean
  badgesA: Record<number, { text: string; tone: string }>
  badgesB: Record<number, { text: string; tone: string }>
  bridges: AsmCfgBridgeLink[]
}

const OBJDUMP_FN_HEADER_RE = /^[0-9a-f]+\s+<([^>]+)>:\s*$/i
const OBJDUMP_LINE_RE = /^\s*([0-9a-f]+):\s+([0-9a-f]{8})\s+([a-z0-9_.]+)\s*(.*)$/i
const ASM_LABEL_RE = /^(\.?[A-Za-z_][A-Za-z0-9_.$]*):\s*(?:\/\/.*)?$/
const ASM_INSN_RE = /^\s+([a-z][a-z0-9_.]*)\s*(.*)$/i

const COND_BRANCH_RE =
  /^(?:b\.?(?:eq|ne|cs|hs|cc|lo|mi|pl|vs|vc|hi|ls|ge|lt|gt|le)|bc\.(?:eq|ne|cs|hs|cc|lo|mi|pl|vs|vc|hi|ls|ge|lt|gt|le)|cbz|cbnz|tbz|tbnz)$/i
const UNCOND_BRANCH_RE = /^(?:b|b\.al|bal)$/i
const RETURN_RE = /^(?:ret|retaa|retab)$/i
const CALL_RE = /^(?:bl|blr|blraa|blrab)$/i
const CMP_RE = /^(?:cmp|cmn|tst|ccmp|ccmn|fcmp|fcmpe)$/i

const LOAD_RE = /^ld[a-z0-9]*$/i
const STORE_RE = /^st[a-z0-9]*$/i
const PAIR_RE = /^(?:ldp|stp|ldnp|stnp)$/i
const SIMD_TEXT_RE =
  /(\b[vq]\d+\b|\.(?:16b|8b|8h|4h|4s|2s|2d)\b|^(?:ld1|st1|ld2|st2|ld4|st4|dup|fmla|fmls|fmul|faddp|uaba|saba|uabd|sabd|ushll|ushll2|uaddlp|uadalp|uaddlv|addv|movi|pmull)\b)/i

function normalizeHexKey(rawHex: string): string {
  const n = parseInt(rawHex, 16)
  if (Number.isNaN(n)) return ''
  return `0x${n.toString(16)}`
}

function extractBranchTarget(_mnemonic: string, operands: string): { key: string; display: string } {
  const opNoComment = operands.split('//')[0].trim()
  if (!opNoComment) return { key: '', display: '' }

  const parts = opNoComment.split(',')
  const tail = parts[parts.length - 1].trim()

  const mObj = tail.match(/^0*([0-9a-f]+)(?:\s+<([^>]+)>)?$/i)
  if (mObj) {
    const key = normalizeHexKey(mObj[1])
    const sym = mObj[2] || ''
    const plusMatch = sym.match(/\+0x([0-9a-f]+)$/i)
    const display = plusMatch ? `+0x${plusMatch[1]}` : key
    return { key, display }
  }

  const mSym = tail.match(/^(\.?[A-Za-z_][A-Za-z0-9_.$]*)/)
  if (mSym) {
    return { key: mSym[1], display: mSym[1] }
  }

  return { key: '', display: '' }
}

export function parseAsmToCfg(asmText: string): ParsedAsmCfg {
  const lines = (asmText || '').split('\n')
  const insns: AsmParsedInsn[] = []
  let fnName = 'run_victim_core0'
  let pendingLabels: string[] = []

  for (let i = 0; i < lines.length; i++) {
    const raw = lines[i]
    const trimmed = raw.trim()
    if (!trimmed || trimmed.startsWith('//') || trimmed.startsWith('/*') || trimmed.startsWith('*')) {
      continue
    }

    const mFn = trimmed.match(OBJDUMP_FN_HEADER_RE)
    if (mFn) {
      fnName = mFn[1]
      pendingLabels.push(mFn[1])
      continue
    }

    const mLbl = trimmed.match(ASM_LABEL_RE)
    if (mLbl) {
      const lbl = mLbl[1]
      if (!lbl.startsWith('.LF') && !lbl.startsWith('.LVL') && !lbl.startsWith('.LBB') && !lbl.startsWith('.LBE')) {
        if (!lbl.startsWith('.') && insns.length === 0) fnName = lbl
        pendingLabels.push(lbl)
      }
      continue
    }

    let addrKey = ''
    let addrDisplay = ''
    let mnemonic = ''
    let rest = ''

    const mObj = raw.match(OBJDUMP_LINE_RE)
    if (mObj) {
      addrKey = normalizeHexKey(mObj[1])
      addrDisplay = `+${addrKey}`
      mnemonic = mObj[3].toLowerCase()
      rest = mObj[4] || ''
    } else {
      if (trimmed.startsWith('.')) continue
      const mAsm = raw.match(ASM_INSN_RE)
      if (!mAsm || mAsm[1].startsWith('.')) continue
      mnemonic = mAsm[1].toLowerCase()
      rest = mAsm[2] || ''
    }

    const [opPart, ...commentParts] = rest.split('//')
    const operands = (opPart || '').trim()
    const comment = commentParts.join('//').trim()
    const cleanText = operands ? `${mnemonic.padEnd(7, ' ')} ${operands}` : mnemonic

    const isLoad = LOAD_RE.test(mnemonic)
    const isStore = STORE_RE.test(mnemonic)
    const isPair = PAIR_RE.test(mnemonic)
    // Exclude standard AAPCS64 prologue/epilogue callee-saved register save/restore (x19..x30, d8..d15)
    // so only genuine local-variable / spill stack traffic ([sp] / [x29] of caller regs w0..w18 / x0..x18) counts as stack spill
    const isCalleeSaveRestore =
      /^(?:stp|ldp|str|ldr)\s+(?:x(?:19|2\d|30)|d(?:8|9|1[0-5]))\b/i.test(`${mnemonic} ${operands}`)
    const isStack =
      (isLoad || isStore) &&
      (/\[sp\b/i.test(operands) || /\[x29\b/i.test(operands)) &&
      !isCalleeSaveRestore
    const isSimd = SIMD_TEXT_RE.test(`${mnemonic} ${operands}`)
    const isCall = CALL_RE.test(mnemonic)

    let termKind: AsmParsedInsn['termKind'] = 'none'
    let targetKey = ''
    let targetDisplay = ''

    if (RETURN_RE.test(mnemonic)) {
      termKind = 'return'
    } else if (UNCOND_BRANCH_RE.test(mnemonic)) {
      termKind = 'uncond_branch'
      const t = extractBranchTarget(mnemonic, operands)
      targetKey = t.key
      targetDisplay = t.display
    } else if (COND_BRANCH_RE.test(mnemonic)) {
      termKind = 'cond_branch'
      const t = extractBranchTarget(mnemonic, operands)
      targetKey = t.key
      targetDisplay = t.display
    }

    const isCmpOrBr = termKind !== 'none' || CMP_RE.test(mnemonic)

    insns.push({
      idx: insns.length,
      lineNo: i + 1,
      addrKey,
      addrDisplay: addrDisplay || `L${i + 1}`,
      labels: pendingLabels,
      mnemonic,
      operands,
      comment,
      cleanText,
      isLoad,
      isStore,
      isStack,
      isSimd,
      isPair,
      isCall,
      isCmpOrBr,
      termKind,
      targetKey,
      targetDisplay,
    })
    pendingLabels = []
  }

  if (insns.length === 0) {
    return {
      fnName,
      hasTwoLanes: false,
      blocks: [],
      edges: [],
      loops: [],
      stats: {
        blockCount: 0,
        edgeCount: 0,
        loopCount: 0,
        maxLoopDepth: 0,
        simdBlocks: 0,
        stackBlocks: 0,
        guardBlocks: 0,
        tailBlocks: 0,
        totalStackOps: 0,
        totalSimdOps: 0,
        totalInsns: 0,
      },
    }
  }

  const targetToInsnIdx = new Map<string, number>()
  for (const ins of insns) {
    if (ins.addrKey) targetToInsnIdx.set(ins.addrKey, ins.idx)
    for (const lb of ins.labels) {
      targetToInsnIdx.set(lb, ins.idx)
    }
  }

  // Step 2: Dragon Book Leader Identification
  const leaders = new Set<number>([0])
  for (const ins of insns) {
    if (ins.labels.some((l) => l !== fnName)) {
      leaders.add(ins.idx)
    }
    if (ins.termKind !== 'none') {
      if (ins.idx + 1 < insns.length) {
        leaders.add(ins.idx + 1)
      }
      if (ins.targetKey && targetToInsnIdx.has(ins.targetKey)) {
        leaders.add(targetToInsnIdx.get(ins.targetKey)!)
      }
    }
  }

  const sortedLeaders = Array.from(leaders).sort((a, b) => a - b)
  const insnToBlockId = new Map<number, number>()
  const blocks: AsmBasicBlock[] = []

  for (let b = 0; b < sortedLeaders.length; b++) {
    const startIdx = sortedLeaders[b]
    const endIdx = b + 1 < sortedLeaders.length ? sortedLeaders[b + 1] - 1 : insns.length - 1
    const slice = insns.slice(startIdx, endIdx + 1)
    for (let k = startIdx; k <= endIdx; k++) {
      insnToBlockId.set(k, b)
    }

    const first = slice[0]
    const last = slice[slice.length - 1]
    const loads = slice.filter((x) => x.isLoad).length
    const stores = slice.filter((x) => x.isStore).length
    const stackOps = slice.filter((x) => x.isStack).length
    const nonStackMemOps = Math.max(0, loads + stores - stackOps)
    const simdOps = slice.filter((x) => x.isSimd).length
    const pairOps = slice.filter((x) => x.isPair).length
    const branchOps = slice.filter((x) => x.isCmpOrBr && !x.isSimd).length
    const aluOps = Math.max(
      0,
      slice.filter((x) => !x.isSimd && !x.isLoad && !x.isStore && !x.isCmpOrBr).length,
    )

    const firstLabel = first.labels.find((l) => l !== fnName) || (b === 0 ? 'Entry' : '')
    const anchorParts = [firstLabel, first.addrKey ? `+${first.addrKey}` : `L${first.lineNo}`].filter(Boolean)

    const previewLines: string[] = []
    if (slice.length <= 3) {
      slice.forEach((s) => previewLines.push(s.cleanText))
    } else {
      previewLines.push(first.cleanText)
      const midHot =
        slice.slice(1, -1).find((s) => s.isSimd) ||
        slice.slice(1, -1).find((s) => s.isLoad || s.isStore) ||
        slice[Math.floor(slice.length / 2)]
      if (midHot && midHot !== first && midHot !== last) {
        previewLines.push(midHot.cleanText)
      }
      if (slice.length > 3) {
        previewLines.push(`… (${slice.length} 条指令)`)
      }
      previewLines.push(last.cleanText)
    }

    // Representative compact mnemonic signature (2-3 key opcodes)
    const keySet: string[] = []
    for (const s of slice) {
      if (s.isSimd || s.isStack || s.isLoad || s.isStore || s.termKind !== 'none') {
        if (!keySet.includes(s.mnemonic)) keySet.push(s.mnemonic)
      }
      if (keySet.length >= 3) break
    }
    if (keySet.length === 0 && slice.length > 0) {
      keySet.push(slice[0].mnemonic)
      if (slice.length > 1 && slice[slice.length - 1].mnemonic !== slice[0].mnemonic) {
        keySet.push(slice[slice.length - 1].mnemonic)
      }
    }

    blocks.push({
      id: b,
      label: `BB${b}`,
      anchorTitle: anchorParts.join(' · '),
      startLine: first.lineNo,
      endLine: last.lineNo,
      startAddr: first.addrKey || `L${first.lineNo}`,
      insns: slice,
      loads,
      stores,
      stackOps,
      nonStackMemOps,
      simdOps,
      pairOps,
      branchOps,
      aluOps,
      isEntry: b === 0,
      isExit: last.termKind === 'return',
      isLoopHeader: false,
      isGuardFork: false,
      loopDepth: 0,
      dominantTone: last.termKind === 'return' ? 'exit' : 'scalar',
      nodeKind: b === 0 ? 'entry' : last.termKind === 'return' ? 'exit' : 'setup',
      shortRole: b === 0 ? 'Entry' : last.termKind === 'return' ? 'RET' : 'Setup',
      keyOpHint: keySet.join(' · '),
      laneCol: 0,
      macroStage: b === 0 ? 'entry_guard' : last.termKind === 'return' ? 'exit' : 'main_loop',
      humanRole: '',
      summaryTag: '',
      previewLines,
    })
  }

  // Step 3: Build Directed CFG Edges & Detect Natural Loop Back-Edges
  const edges: AsmCfgEdge[] = []
  const loops: AsmNaturalLoop[] = []
  const addEdge = (from: number, to: number, rawKind: 'fallthrough' | 'taken' | 'jump', label: string) => {
    if (from < 0 || to < 0 || from >= blocks.length || to >= blocks.length) return
    const isBack = to <= from && rawKind !== 'fallthrough'
    const kind: AsmCfgEdge['kind'] = isBack ? 'back' : rawKind
    const id = `e_${from}_${to}_${kind}`
    if (edges.some((e) => e.id === id)) return
    edges.push({
      id,
      from,
      to,
      kind,
      label: isBack ? '↺' : label,
    })
    if (isBack) {
      blocks[to].isLoopHeader = true
      loops.push({
        id: `loop_${to}_${from}`,
        headerId: to,
        latchId: from,
        minBlockId: to,
        maxBlockId: from,
        depth: 1,
        isSimdLoop: false,
        isTailLoop: false,
      })
    }
  }

  for (const blk of blocks) {
    const last = blk.insns[blk.insns.length - 1]
    if (last.termKind === 'return') {
      continue
    }
    if (last.termKind === 'uncond_branch') {
      const tInsn = last.targetKey ? targetToInsnIdx.get(last.targetKey) : undefined
      if (tInsn !== undefined) {
        addEdge(blk.id, insnToBlockId.get(tInsn)!, 'jump', 'Jmp')
      } else if (blk.id + 1 < blocks.length) {
        addEdge(blk.id, blk.id + 1, 'fallthrough', '')
      }
    } else if (last.termKind === 'cond_branch') {
      const tInsn = last.targetKey ? targetToInsnIdx.get(last.targetKey) : undefined
      if (tInsn !== undefined) {
        addEdge(blk.id, insnToBlockId.get(tInsn)!, 'taken', 'T')
      }
      if (blk.id + 1 < blocks.length) {
        addEdge(blk.id, blk.id + 1, 'fallthrough', 'F')
      }
    } else {
      if (blk.id + 1 < blocks.length) {
        addEdge(blk.id, blk.id + 1, 'fallthrough', '')
      }
    }
  }

  // Sort loops from outermost (largest span) to innermost and assign nesting depth
  loops.sort((a, b) => b.maxBlockId - b.minBlockId - (a.maxBlockId - a.minBlockId))
  for (let i = 0; i < loops.length; i++) {
    const lp = loops[i]
    let depth = 1
    for (let j = 0; j < i; j++) {
      const outer = loops[j]
      if (outer.minBlockId <= lp.minBlockId && outer.maxBlockId >= lp.maxBlockId) {
        depth = Math.max(depth, outer.depth + 1)
      }
    }
    lp.depth = depth
    let simdSum = 0
    for (let bid = lp.minBlockId; bid <= lp.maxBlockId; bid++) {
      blocks[bid].loopDepth = Math.max(blocks[bid].loopDepth, depth)
      if (blocks[bid].simdOps >= 2 || (blocks[bid].simdOps === 1 && blocks[bid].nonStackMemOps <= 2)) {
        simdSum += blocks[bid].simdOps
      }
    }
    lp.isSimdLoop = simdSum >= 2
  }

  // Step 4: Detect Disjoint Sibling Loops (Main/SIMD Loop vs Tail/Epilogue/Fallback Loop) & Branch Lanes
  // An inner or top-level loop lpB is a Tail/Epilogue loop if there is an earlier disjoint loop lpA (lpA.maxBlockId < lpB.minBlockId)
  // within the same enclosing parent loop (or both at depth 1) where lpA is vectorized or heavier.
  const findParentLoopId = (lpIdx: number): string => {
    const lp = loops[lpIdx]
    let bestParent = 'root'
    let bestSpan = Infinity
    for (let j = 0; j < loops.length; j++) {
      if (j === lpIdx) continue
      const cand = loops[j]
      if (cand.minBlockId <= lp.minBlockId && cand.maxBlockId >= lp.maxBlockId) {
        const span = cand.maxBlockId - cand.minBlockId
        if (span < bestSpan) {
          bestSpan = span
          bestParent = cand.id
        }
      }
    }
    return bestParent
  }

  const tailBlockIds = new Set<number>()
  for (let i = 0; i < loops.length; i++) {
    const lpB = loops[i]
    // Skip outer container loops that contain inner loops
    const containsInner = loops.some(
      (other, idx) => idx !== i && lpB.minBlockId <= other.minBlockId && lpB.maxBlockId >= other.maxBlockId,
    )
    if (containsInner) continue

    const parentB = findParentLoopId(i)
    for (let j = 0; j < loops.length; j++) {
      if (i === j) continue
      const lpA = loops[j]
      const aContainsInner = loops.some(
        (other, idx) => idx !== j && lpA.minBlockId <= other.minBlockId && lpA.maxBlockId >= other.maxBlockId,
      )
      if (aContainsInner) continue
      if (lpA.maxBlockId < lpB.minBlockId && findParentLoopId(j) === parentB) {
        // Disjoint sibling leaf loops! If lpA has SIMD and lpB does not, or lpA comes first as primary hot loop:
        if ((lpA.isSimdLoop && !lpB.isSimdLoop) || !lpB.isSimdLoop) {
          lpB.isTailLoop = true
          for (let bid = lpB.minBlockId; bid <= lpB.maxBlockId; bid++) {
            tailBlockIds.add(bid)
          }
          // Also pull in dedicated preheader immediately preceding lpB if it is not inside lpA and not a loop latch
          const preId = lpB.minBlockId - 1
          if (
            preId > lpA.maxBlockId &&
            !blocks[preId].isLoopHeader &&
            blocks[preId].simdOps === 0 &&
            !blocks[preId].isEntry
          ) {
            const outToTail = edges.every((e) => e.from !== preId || e.to >= lpB.minBlockId)
            if (outToTail) {
              tailBlockIds.add(preId)
            }
          }
        }
      }
    }
  }

  // Also detect unrolled scalar remainder epilogue blocks immediately following a SIMD inner loop
  // (e.g. BB5 is a self-looping SIMD×34 vector kernel, falling through to BB6 with 16 scalar ldrb + 8 strb tail cleanup)
  for (let b = 1; b < blocks.length; b++) {
    const prev = blocks[b - 1]
    const cur = blocks[b]
    if (
      prev.simdOps >= 4 &&
      cur.simdOps <= 1 &&
      cur.nonStackMemOps >= 4 &&
      !cur.isExit &&
      !cur.isLoopHeader
    ) {
      tailBlockIds.add(cur.id)
    }
  }

  // Also detect if-then-else diamonds & secondary early-exit return blocks for 2D right-lane placement
  const rightLaneIds = new Set<number>(tailBlockIds)

  // Secondary early-return blocks when multiple exit blocks exist
  const exitBlocks = blocks.filter((b) => b.isExit)
  if (exitBlocks.length >= 2) {
    // Keep the exit block with more predecessors / SIMD reduction / later main spine on col 0, put early-return exit(s) on col 1
    let primaryExit = exitBlocks[exitBlocks.length - 1]
    for (const eb of exitBlocks) {
      if (eb.simdOps > primaryExit.simdOps) primaryExit = eb
    }
    for (const eb of exitBlocks) {
      if (eb.id !== primaryExit.id) {
        rightLaneIds.add(eb.id)
      }
    }
  }

  // Detect GCC Vectorization Bypass + Unrolled Scalar Remainder Tail Split:
  // Pattern: Guard BB_g (cond_branch) -> F: BB_{g+1} (scalar fallback init that jumps over SIMD blocks BB_{g+2}..BB_s to scalar tail BB_t)
  //          and T: BB_{g+2} (enters SIMD vector loop/blocks BB_{g+2}..BB_s)
  for (const blk of blocks) {
    const last = blk.insns[blk.insns.length - 1]
    if (last.termKind !== 'cond_branch') continue
    const takenEdge = edges.find((e) => e.from === blk.id && e.kind === 'taken')
    const ftBlk = blocks[blk.id + 1]
    if (!takenEdge || !ftBlk) continue

    // Case A: Standard if-then-else diamond (F block jumps over T block)
    const ftLast = ftBlk.insns[ftBlk.insns.length - 1]
    if (ftLast.termKind === 'uncond_branch' && takenEdge.to === ftBlk.id + 1) {
      const jumpEdge = edges.find((e) => e.from === ftBlk.id && e.kind === 'jump')
      if (jumpEdge && jumpEdge.to > takenEdge.to) {
        for (let bid = takenEdge.to; bid < jumpEdge.to; bid++) {
          rightLaneIds.add(bid)
        }
      }
    }

    // Case B: GCC -O3 Vectorization Guard -> F: Scalar Fallback Init (ftBlk, jumps to Scalar Remainder Tail BB_tail)
    // while T jumps to SIMD Preheader/Loop (takenEdge.to .. BB_tail - 1)
    if (ftLast.termKind === 'uncond_branch' && ftBlk.simdOps === 0 && takenEdge.to === ftBlk.id + 1) {
      const jumpToTail = edges.find((e) => e.from === ftBlk.id && e.kind === 'jump')
      if (jumpToTail && jumpToTail.to > takenEdge.to) {
        const midSimd = blocks
          .slice(takenEdge.to, jumpToTail.to)
          .some((x) => x.simdOps >= 2)
        if (midSimd) {
          // Keep SIMD main loop (takenEdge.to .. jumpToTail.to - 1) on Primary Left Lane (col 0),
          // and put Scalar Fallback Init (ftBlk) + Scalar Remainder Epilogue (jumpToTail.to) on Right Lane (col 1)!
          for (let bid = takenEdge.to; bid < jumpToTail.to; bid++) {
            rightLaneIds.delete(bid)
          }
          tailBlockIds.add(ftBlk.id)
          rightLaneIds.add(ftBlk.id)
          const tailCand = blocks[jumpToTail.to]
          if (tailCand && !tailCand.isExit && tailCand.simdOps <= 1 && tailCand.nonStackMemOps >= 2) {
            tailBlockIds.add(tailCand.id)
            rightLaneIds.add(tailCand.id)
          }
        }
      }
    }
  }

  // Step 5: Finalize Node Kind, Guard Fork Status, 2D Lane Column & Macro Stage
  const hasSimdAnywhere = blocks.some((b) => b.simdOps >= 2)
  const firstLoopMinId = loops.length > 0 ? Math.min(...loops.map((l) => l.minBlockId)) : blocks.length

  let maxLoopDepth = 0
  let simdBlocks = 0
  let stackBlocks = 0
  let guardBlocks = 0
  let tailBlocks = 0
  let totalStackOps = 0
  let totalSimdOps = 0

  for (const blk of blocks) {
    const isTrueSimdBlk =
      blk.simdOps >= 2 || (blk.simdOps === 1 && blk.nonStackMemOps === 0 && !blk.isEntry && !blk.isExit)

    if (blk.loopDepth > maxLoopDepth) maxLoopDepth = blk.loopDepth
    if (isTrueSimdBlk) simdBlocks++
    if (blk.stackOps >= 2) stackBlocks++
    totalStackOps += blk.stackOps
    totalSimdOps += blk.simdOps

    const lastIns = blk.insns[blk.insns.length - 1]
    const hasForwardSkipTaken = edges.some(
      (e) => e.from === blk.id && e.kind === 'taken' && e.to > blk.id + 1,
    )
    // A block is a Guard/Branch Fork if it ends with a conditional branch that skips forward (not a loop latch back-edge)
    const isGuardCandidate =
      lastIns?.termKind === 'cond_branch' &&
      hasForwardSkipTaken &&
      (blk.loopDepth === 0 || (!blk.isExit && blk.simdOps === 0 && blk.loads + blk.stores <= 2))

    if (isGuardCandidate && (!blk.isEntry || blk.stackOps === 0)) {
      blk.isGuardFork = true
      guardBlocks++
    }

    const inTail = tailBlockIds.has(blk.id)
    if (inTail) tailBlocks++

    // Assign semantic nodeKind & crisp shortRole
    if (blk.isEntry && blk.isExit) {
      blk.nodeKind = isTrueSimdBlk ? 'simd_unrolled' : 'entry'
      blk.shortRole = isTrueSimdBlk ? '★ SIMD 单块直通' : '单块直通函数'
      blk.humanRole = '单块直通函数体'
    } else if (blk.isEntry) {
      if (blk.isGuardFork) {
        blk.nodeKind = 'guard'
        blk.shortRole = 'Entry · ◇ 守卫分流'
        blk.humanRole = '函数入口与前置边界守卫'
      } else {
        blk.nodeKind = 'entry'
        blk.shortRole = blk.stackOps >= 2 ? 'Entry · [sp] 栈帧' : 'Entry · 函数入口'
        blk.humanRole = blk.stackOps >= 2 ? '函数入口与局部变量入栈' : '函数入口与寄存器初始化'
      }
    } else if (blk.isExit) {
      blk.nodeKind = 'exit'
      blk.shortRole =
        blk.simdOps >= 2 ? 'SIMD 归约 RET' : rightLaneIds.has(blk.id) ? '快速跳出 RET' : 'RET 返回'
      blk.humanRole = blk.simdOps >= 2 ? '向量水平归约汇总与返回' : '结果汇总与函数返回'
    } else if (inTail) {
      blk.nodeKind = 'epilogue_loop'
      blk.shortRole =
        blk.nonStackMemOps >= 2 ? 'Tail 标量余数块' : blk.loopDepth > 0 ? 'Tail 标量回退' : 'Tail 余数预备'
      blk.humanRole = '标量余数收尾 / 小规模回退分支 (Epilogue)'
    } else if (isTrueSimdBlk && blk.loopDepth > 0) {
      blk.nodeKind = 'simd_loop'
      blk.shortRole = '★ SIMD 向量主环'
      blk.humanRole = '★ 核心 NEON 向量热点主循环'
    } else if (isTrueSimdBlk && blk.loopDepth === 0) {
      blk.nodeKind = 'simd_unrolled'
      blk.shortRole = '★ SIMD 展开块'
      blk.humanRole = '完全展开 NEON 向量计算块'
    } else if (blk.isGuardFork) {
      blk.nodeKind = 'guard'
      blk.shortRole = blk.loopDepth > 0 ? `◇ 分流守卫 L${blk.loopDepth}` : '◇ 阈值/边界分流'
      blk.humanRole = '条件分支/向量化阈值守卫分流'
    } else if (blk.loopDepth > 0) {
      if (blk.stackOps >= 2) {
        blk.nodeKind = 'stack_loop'
        blk.shortRole = `[sp] 栈循环 L${blk.loopDepth}`
        blk.humanRole =
          blk.loopDepth === maxLoopDepth ? '★ 栈溢出密集内层循环' : `栈访存外层循环 (L${blk.loopDepth})`
      } else {
        blk.nodeKind = 'scalar_loop'
        if (blk.isGuardFork) {
          blk.shortRole = `◇ 循环内分支 L${blk.loopDepth}`
          blk.humanRole = '循环内条件分支控制块'
        } else if (blk.loopDepth < maxLoopDepth) {
          blk.shortRole = blk.isLoopHeader ? `外层环头 L${blk.loopDepth}` : `外层步进 L${blk.loopDepth}`
          blk.humanRole = blk.isLoopHeader ? `外层循环头 (L${blk.loopDepth})` : `外层循环步进 (L${blk.loopDepth})`
        } else {
          blk.shortRole = hasSimdAnywhere ? '标量回退环' : '标量主循环'
          blk.humanRole = hasSimdAnywhere ? '标量分支循环' : '★ 核心标量寄存器热点循环'
        }
      }
    } else {
      blk.nodeKind = 'setup'
      blk.shortRole =
        blk.simdOps > 0 ? 'SIMD 预备块' : blk.stackOps >= 2 ? '[sp] 栈存取块' : '预备/衔接块'
      blk.humanRole = blk.simdOps > 0 ? '向量常量预备块' : '循环前置指针/常量预备'
    }

    // Dominant visual tone
    if (blk.nodeKind === 'simd_loop' || blk.nodeKind === 'simd_unrolled') {
      blk.dominantTone = 'simd'
    } else if (blk.nodeKind === 'epilogue_loop') {
      blk.dominantTone = 'tail'
    } else if (blk.nodeKind === 'guard') {
      blk.dominantTone = 'guard'
    } else if (blk.stackOps >= 2) {
      blk.dominantTone = 'stack'
    } else if (blk.isExit) {
      blk.dominantTone = 'exit'
    } else if (blk.loopDepth > 0) {
      blk.dominantTone = 'loop'
    } else {
      blk.dominantTone = 'scalar'
    }

    const tags: string[] = []
    if (blk.simdOps > 0) tags.push(`SIMD×${blk.simdOps}`)
    if (blk.stackOps > 0) tags.push(`[sp]×${blk.stackOps}`)
    if (blk.nonStackMemOps > 0) tags.push(`${blk.loads}L/${blk.stores}S`)
    if (tags.length === 0) tags.push(blk.isExit ? 'RET' : `${blk.insns.length} insn`)
    blk.summaryTag = tags.join(' · ')
  }

  const hasTwoLanes = rightLaneIds.size > 0
  for (const blk of blocks) {
    if (rightLaneIds.has(blk.id)) {
      blk.laneCol = 1
    } else if (
      hasTwoLanes &&
      (blk.isEntry || (blk.nodeKind === 'guard' && blk.id <= 1) || (blk.isExit && !rightLaneIds.has(blk.id)))
    ) {
      blk.laneCol = 0.5
    } else {
      blk.laneCol = 0
    }

    // Macro stage for cross-graph A => B Evolution Bridge
    if (blk.isExit && blocks.length > 1) {
      blk.macroStage = 'exit'
    } else if (tailBlockIds.has(blk.id)) {
      blk.macroStage = 'tail_loop'
    } else if (blk.isEntry || blk.id < firstLoopMinId || (blk.nodeKind === 'guard' && blk.loopDepth === 0)) {
      blk.macroStage = 'entry_guard'
    } else {
      blk.macroStage = 'main_loop'
    }
  }

  return {
    fnName,
    hasTwoLanes,
    blocks,
    edges,
    loops,
    stats: {
      blockCount: blocks.length,
      edgeCount: edges.length,
      loopCount: loops.length,
      maxLoopDepth,
      simdBlocks,
      stackBlocks,
      guardBlocks,
      tailBlocks,
      totalStackOps,
      totalSimdOps,
      totalInsns: insns.length,
    },
  }
}

/**
 * 对比两份汇编 CFG (方案 A vs 方案 B)，生成：
 *  1. 节点级差异徽标 (badgesA / badgesB)：直接在基本块右上角标出「+◇ 守卫」「★ SIMD」「+Tail」「[sp]×N」等结构变化
 *  2. 跨图宏观区域演化桥 (bridges)：连接 A 的宏观区域到 B 的宏观区域（包括 1→2 分裂映射！）
 */
export function compareAsmCfgPair(cfgA: ParsedAsmCfg, cfgB: ParsedAsmCfg): AsmCfgPairComparison {
  const sa = cfgA.stats
  const sb = cfgB.stats
  const badgesA: Record<number, { text: string; tone: string }> = {}
  const badgesB: Record<number, { text: string; tone: string }> = {}
  const bridges: AsmCfgBridgeLink[] = []

  const sigA = cfgA.blocks.map((b) => `${b.nodeKind}:${b.insns.length}:${b.loads}:${b.stores}:${b.simdOps}`).join('|')
  const sigB = cfgB.blocks.map((b) => `${b.nodeKind}:${b.insns.length}:${b.loads}:${b.stores}:${b.simdOps}`).join('|')
  const identical = sigA === sigB && cfgA.edges.length === cfgB.edges.length

  if (identical) {
    bridges.push({
      id: 'eq_all',
      fromStage: 'main_loop',
      toStage: 'main_loop',
      tone: 'neutral',
      title: '≡ 控制流完全一致',
      metric: `${sa.blockCount} BB · ${sa.totalInsns} 条指令`,
    })
    return { identical: true, badgesA, badgesB, bridges }
  }

  // Node-level visual diff badges on A & B
  for (const b of cfgA.blocks) {
    if (b.stackOps >= 3 && sb.totalStackOps < sa.totalStackOps) {
      badgesA[b.id] = { text: `[sp]×${b.stackOps}`, tone: 'stack' }
    } else if (b.simdOps > 0 && sb.simdBlocks < sa.simdBlocks) {
      badgesA[b.id] = { text: `SIMD×${b.simdOps}`, tone: 'simd' }
    }
  }

  for (const b of cfgB.blocks) {
    if (b.nodeKind === 'guard' && sb.guardBlocks > sa.guardBlocks) {
      badgesB[b.id] = { text: '+◇ 分流', tone: 'guard' }
    } else if ((b.nodeKind === 'simd_loop' || b.nodeKind === 'simd_unrolled') && sb.simdBlocks > sa.simdBlocks) {
      badgesB[b.id] = { text: `★ SIMD×${b.simdOps}`, tone: 'simd' }
    } else if (b.nodeKind === 'epilogue_loop' && sb.tailBlocks > sa.tailBlocks) {
      badgesB[b.id] = { text: '+Tail 余数', tone: 'tail' }
    } else if (b.stackOps === 0 && b.loopDepth > 0 && sa.stackBlocks > sb.stackBlocks) {
      badgesB[b.id] = { text: '✓ 寄存器化', tone: 'stack_clean' }
    } else if (b.stackOps >= 3 && sb.totalStackOps > sa.totalStackOps) {
      badgesB[b.id] = { text: `+[sp]×${b.stackOps}`, tone: 'stack' }
    }
  }

  const hasTailB = cfgB.blocks.some((b) => b.macroStage === 'tail_loop')
  const hasTailA = cfgA.blocks.some((b) => b.macroStage === 'tail_loop')

  // 1. Entry & Guard Transformation Bridge
  if (sb.guardBlocks > sa.guardBlocks) {
    bridges.push({
      id: 'br_guard',
      fromStage: 'entry_guard',
      toStage: 'entry_guard',
      tone: 'guard',
      title: '+◇ 新增前置守卫',
      metric: `分流守卫 ${sa.guardBlocks}→${sb.guardBlocks}`,
    })
  } else if (sa.totalStackOps > sb.totalStackOps && sb.totalStackOps <= 2) {
    bridges.push({
      id: 'br_entry_clean',
      fromStage: 'entry_guard',
      toStage: 'entry_guard',
      tone: 'stack_clean',
      title: '消除栈帧溢出',
      metric: `[sp] ${sa.totalStackOps}→${sb.totalStackOps} 次`,
    })
  }

  // 2. Main Loop Evolution Bridge (Vectorization / Unrolling / Stack Elimination / Register Promotion)
  if (sb.simdBlocks > sa.simdBlocks) {
    bridges.push({
      id: 'br_main_simd',
      fromStage: 'main_loop',
      toStage: 'main_loop',
      tone: 'simd',
      title: '★ NEON 向量重构',
      metric: `SIMD 块 ${sa.simdBlocks}→${sb.simdBlocks}`,
    })
  } else if (sb.loopCount < sa.loopCount) {
    bridges.push({
      id: 'br_unroll',
      fromStage: 'main_loop',
      toStage: 'main_loop',
      tone: 'unroll',
      title: '循环展开消解回边',
      metric: `循环 ${sa.loopCount}→${sb.loopCount} 环`,
    })
  } else if (sa.stackBlocks > sb.stackBlocks) {
    bridges.push({
      id: 'br_reg_loop',
      fromStage: 'main_loop',
      toStage: 'main_loop',
      tone: 'stack_clean',
      title: '循环全寄存器驻留',
      metric: `栈密集块 ${sa.stackBlocks}→${sb.stackBlocks}`,
    })
  } else {
    bridges.push({
      id: 'br_main_delta',
      fromStage: 'main_loop',
      toStage: 'main_loop',
      tone: sb.totalInsns <= sa.totalInsns ? 'stack_clean' : 'neutral',
      title: sb.loopCount !== sa.loopCount ? '循环拓扑变形' : '热点基本块演化',
      metric: `${sa.blockCount}→${sb.blockCount} BB · ${sa.totalInsns}→${sb.totalInsns} 条`,
    })
  }

  // 3. Loop Bifurcation / Tail Split Bridge (1 -> 2 fork from A's main_loop to B's tail_loop!)
  if (hasTailB && !hasTailA) {
    bridges.push({
      id: 'br_tail_split',
      fromStage: 'main_loop',
      toStage: 'tail_loop',
      tone: 'tail',
      title: '↘ 分裂标量余数环',
      metric: `+${sb.tailBlocks} BB 收尾分支`,
    })
  } else if (hasTailA && !hasTailB) {
    bridges.push({
      id: 'br_tail_merge',
      fromStage: 'tail_loop',
      toStage: 'main_loop',
      tone: 'unroll',
      title: '↗ 收尾分支合入主干',
      metric: `单路合并`,
    })
  }

  // 4. Stack Spill Summary or Exit Reduction Bridge if not already covered
  const hasExitSimdB = cfgB.blocks.some((b) => b.isExit && b.simdOps > 0)
  const hasExitSimdA = cfgA.blocks.some((b) => b.isExit && b.simdOps > 0)
  if (hasExitSimdB && !hasExitSimdA) {
    bridges.push({
      id: 'br_exit_reduce',
      fromStage: 'exit',
      toStage: 'exit',
      tone: 'simd',
      title: '向量水平归约返回',
      metric: 'SIMD 累加→标量 RET',
    })
  } else if (
    sa.totalStackOps > sb.totalStackOps &&
    !bridges.some((x) => x.id === 'br_entry_clean' || x.id === 'br_reg_loop')
  ) {
    bridges.push({
      id: 'br_stack_drop',
      fromStage: 'main_loop',
      toStage: 'main_loop',
      tone: 'stack_clean',
      title: '削减 [sp] 栈访存',
      metric: `[sp] ${sa.totalStackOps}→${sb.totalStackOps} 次`,
    })
  }

  return { identical: false, badgesA, badgesB, bridges }
}
