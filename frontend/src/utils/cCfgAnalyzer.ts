/**
 * C11 程序控制流图 (CFG)、无序程序区域 (Unordered Regions, U_x)、访存块地址复用 (ω_i) 与跨核争用域 (Contention Regions, C_s) 静态结构分析器
 *
 * 理论与图示模型对齐：
 * Shuai Zhao et al., "Tight Cache Contention Analysis for WCET Estimation on Multicore Systems", arXiv:2508.13863v2, 2025 (Fig. 1, Fig. 3, Fig. 4).
 * - b_i: 程序点访存基本块，具有访存块基址组 ω_i；同一任务内相同颜色表示访问同一数据块地址组 (ω_i = ω_j)，存在跨迭代/跨区域数据复用。
 * - U_x: 无序程序区域 (Unordered Program Region)，记录循环执行次数 δ_x 与唯一块地址集合 Ω_x。
 * - r^k = (ω^k, δ^k, age^k): 访存引用三元组；当 age^k < κ (共享缓存组相联度) 时受远端核心 τ' 驱逐威胁，落入争用域 C_s (ρ^k = κ - age^k)。
 */

import { buildDefaultTagValues, parseCodeParamTags } from './codeParamTags'

export interface AddressGroupMeta {
  omegaId: string       // e.g. 'ω₁', 'ω₂'
  bufferName: string    // e.g. 'left', 'right', 'A', 'B', 'C', 'vbuf'
  fill: string          // Fig. 1 academic pastel fill
  stroke: string        // crisp border color
  textFill: string
  accessCount: number   // number of program points touching this ω
}

export interface CfgBasicBlock {
  id: string            // 'b₁', 'b₂' or "b'₁"
  index: number         // 1-based
  omegaId: string | null
  bufferName: string
  accessExpr: string    // e.g. 'left[b+dx]'
  rwMode: 'R' | 'W' | 'R/W' | 'INIT' | 'SYNC'
  codeSnippet: string
  lineNo: number
  fill: string
  stroke: string
  urIndex: number       // innermost UR index containing this block
  outmostUrIndex: number
  estAge: number        // estimated intra-core reuse age (unique competing blocks between reuses)
  cacClass: 'L1_HIT' | 'LLC_CR' | 'CAP_MISS' | 'COMPUTE'
}

export type CfgAstNode =
  | {
      kind: 'block'
      block: CfgBasicBlock
      urIndex?: number // singleton UR index if top-level
    }
  | {
      kind: 'loop'
      urIndex: number
      urLabel: string        // 'U₂' or "U'₁"
      delta: number          // numeric execution count estimate δ_x
      deltaText: string      // concise multiplier text e.g. '8×' or '256×'
      tagParamName?: string  // if controlled by a @param tag
      headerCode: string
      lineNo: number
      depth: number
      uniqueOmegas: string[]
      children: CfgAstNode[]
    }
  | {
      kind: 'branch'
      condText: string
      lineNo: number
      thenNodes: CfgAstNode[]
      elseNodes: CfgAstNode[]
    }

export interface ContentionReferenceItem {
  refId: string         // 'r¹', 'r²'...
  blockId: string       // 'b₂'
  omegaId: string       // 'ω₁'
  bufferName: string
  urLabel: string       // 'U₄'
  urIndex: number
  deltaK: number        // δ^k iterative access count
  ageK: number          // intra-core reuse age^k
  rhoK: number          // ρ^k = max(1, κ - age^k) minimal remote unique blocks to evict
  alphaUr: number       // α^k first affected UR index
  betaUr: number        // β^k last affected UR index
  vulnerable: boolean   // age^k < κ
  fill: string
}

export interface OutmostUrSummary {
  urIndex: number
  urLabel: string
  delta: number
  deltaText: string
  blockIds: string[]
  uniqueOmegas: string[]
  crRefs: string[]      // references r^k active in C_s at this UR
  estUniqueLines: number
}

export interface ParsedProgramCfg {
  taskSymbol: 'τ' | "τ'"
  title: string
  nodes: CfgAstNode[]
  blocks: CfgBasicBlock[]
  addressGroups: AddressGroupMeta[]
  references: ContentionReferenceItem[]
  outmostUrs: OutmostUrSummary[]
  totalUrs: number
  kappa: number
  summaryStats: {
    reusedBlockCount: number
    crVulnerableRefs: number
    maxNestDepth: number
    estFootprintLines: number
  }
}

// 论文 Fig. 1 低饱和学术粉彩块地址调色板（同色 = 同一访存块基址 ω_i）
const TAU_OMEGA_PALETTE = [
  { fill: '#c8d6ec', stroke: '#365577', textFill: '#1d324a' }, // ω₁: Fig.1 柔和矢车菊灰蓝
  { fill: '#cde2d6', stroke: '#36685b', textFill: '#1b3d34' }, // ω₂: Fig.1 柔和青瓷鼠尾草绿
  { fill: '#f2cdb5', stroke: '#98593d', textFill: '#4d2817' }, // ω₃: Fig.1 柔和暖杏陶土色
  { fill: '#e2dcf0', stroke: '#5a4e7c', textFill: '#2f2747' }, // ω₄: 柔和鸢尾淡紫
  { fill: '#eee3c4', stroke: '#7c6633', textFill: '#453716' }, // ω₅: 柔和暖沙米黄
  { fill: '#d5e5eb', stroke: '#386375', textFill: '#1c3742' }, // ω₆: 柔和浅雾青
]

const TAU_PRIME_PALETTE = [
  { fill: '#dde3ea', stroke: '#4b5b6e', textFill: '#1f2937' },
  { fill: '#e8dcd8', stroke: '#7d5247', textFill: '#3b231d' },
  { fill: '#dce5e2', stroke: '#46685f', textFill: '#1f3630' },
]

const SUBSCRIPTS = ['₀', '₁', '₂', '₃', '₄', '₅', '₆', '₇', '₈', '₉']
const SUPERSCRIPTS = ['⁰', '¹', '²', '³', '⁴', '⁵', '⁶', '⁷', '⁸', '⁹']

export function toSubscript(n: number): string {
  return String(Math.max(0, Math.round(n)))
    .split('')
    .map((d) => SUBSCRIPTS[Number(d)] ?? d)
    .join('')
}

export function toSuperscript(n: number): string {
  return String(Math.max(0, Math.round(n)))
    .split('')
    .map((d) => SUPERSCRIPTS[Number(d)] ?? d)
    .join('')
}

/** 为内置标准原语合成等价的代表性 C11 源码，使其也能直接渲染 Fig. 1 风格 τ / τ' 控制流图 */
export function synthesizePrimitiveCCode(
  primitive: string,
  opts: {
    workingSetKb?: number
    strideBytes?: number
    accessMode?: string
    dutyPct?: number
    iterations?: number
  } = {},
): string {
  const ws = Math.max(4, Math.round(opts.workingSetKb || 1024))
  const st = Math.max(1, Math.round(opts.strideBytes || 64))
  const rw = opts.accessMode || 'write'
  const duty = Math.max(1, Math.min(100, Math.round(opts.dutyPct ?? 100)))
  const iters = Math.max(1, Math.round(opts.iterations || 4))

  const wrapOuterAndDuty = (coreBody: string, includeGenericDuty = true): string => {
    const withDuty =
      includeGenericDuty && duty < 100
        ? `${coreBody}\nif (1) {\n    for (int p = 0; p < ${Math.max(60, (100 - duty) * 40)}; ++p) {\n        __asm__ volatile("");\n    }\n}`
        : coreBody
    if (iters <= 1) return withDuty
    const indented = withDuty
      .split('\n')
      .map((ln) => `    ${ln}`)
      .join('\n')
    return `for (int rep = 0; rep < ${iters}; ++rep) {\n${indented}\n}`
  }

  switch (primitive) {
    case 'cache': {
      const bodyStmt =
        rw === 'read'
          ? 'acc += buf[i];'
          : rw === 'write'
            ? 'buf[i] = (uint8_t)i;'
            : rw === 'random'
              ? 'buf[(i * 2654435761u) % len] ^= 0x5Au;'
              : 'buf[i] = (uint8_t)(buf[i] + 1u);'
      return wrapOuterAndDuty(
        `size_t len = ${ws * 1024};\nfor (size_t i = 0; i < len; i += ${st}) {\n    ${bodyStmt}\n}`,
      )
    }
    case 'memory': {
      const bodyStmt =
        rw === 'read'
          ? 'acc += stream_buf[i];'
          : rw === 'read_write'
            ? 'stream_buf[i] = (uint8_t)(stream_buf[i] + 1u);'
            : rw === 'random'
              ? 'stream_buf[(i * 1103515245u) % len] = (uint8_t)i;'
              : 'stream_buf[i] = (uint8_t)i;'
      return wrapOuterAndDuty(
        `size_t len = ${ws * 1024};\nfor (size_t i = 0; i < len; i += ${st}) {\n    ${bodyStmt}\n}`,
      )
    }
    case 'row_buffer': {
      const idxExpr = rw === 'random' ? '((off * 2654435761u) % half)' : 'off'
      const bodyLines =
        rw === 'read'
          ? `acc += arr_a[${idxExpr}] + arr_b[${idxExpr}];`
          : `uint8_t tmp = arr_a[${idxExpr}];\n    arr_a[${idxExpr}] = (uint8_t)(arr_b[${idxExpr}] + 1u);\n    arr_b[${idxExpr}] = tmp;`
      return wrapOuterAndDuty(
        `size_t half = ${(ws * 1024) / 2};\nuint8_t *arr_a = buf, *arr_b = buf + half;\nfor (size_t off = 0; off < half; off += ${st}) {\n    ${bodyLines}\n}`,
      )
    }
    case 'tlb': {
      const idxExpr = rw === 'random' ? '((off * 40503u) % len)' : 'off'
      const bodyLines =
        rw === 'read'
          ? `acc += page_buf[${idxExpr}];`
          : rw === 'write'
            ? `page_buf[${idxExpr}] = 0x5Au;`
            : `page_buf[${idxExpr}] ^= 0x5Au;\n    acc += page_buf[${idxExpr}];`
      return wrapOuterAndDuty(
        `size_t len = ${ws * 1024};\nfor (size_t off = 0; off < len; off += ${st}) {\n    ${bodyLines}\n}`,
      )
    }
    case 'ss_ptr_chase': {
      const slotU32 = Math.max(1, Math.floor(Math.max(4, st) / 4))
      const nodes = Math.max(16, Math.min(65536, Math.round((ws * 1024) / Math.max(4, st))))
      return wrapOuterAndDuty(
        `uint32_t cur = 0;\nfor (size_t step = 0; step < ${nodes}; ++step) {\n    cur = ring[cur * ${slotU32}];\n    ${rw === 'read' || slotU32 <= 1 ? '' : `ring[cur * ${slotU32} + 1] += 1u;`}\n}`,
      )
    }
    case 'bus_coherency':
      return wrapOuterAndDuty(
        `size_t len = ${ws * 1024};\nfor (size_t s = 0; s < 512; ++s) {\n    acc += __atomic_fetch_add(&g_shared_coherency[s & 63], 1ULL, 0);\n    ${rw === 'read' ? `acc += buf[(s * ${st}) % len];` : `buf[(s * ${st}) % len] ^= (uint8_t)acc;`}\n}`,
      )
    case 'tim_duty_mixer':
      return wrapOuterAndDuty(
        `size_t half = ${(ws * 1024) / 2};\nuint8_t *bank_a = buf, *bank_b = buf + half;\nfor (int b = 0; b < ${Math.max(24, duty * 24)}; ++b) {\n    uint8_t tmp = bank_a[(b * ${st}) % half];\n    bank_a[(b * ${st}) % half] = bank_b[(b * ${st}) % half];\n    buf[(b * 4096) % (half * 2)] ^= 0x3Cu;\n}\nif (${duty < 100 ? 1 : 0}) {\n    for (int p = 0; p < ${Math.max(60, (100 - duty) * 40)}; ++p) {\n        __asm__ volatile("");\n    }\n}`,
        false,
      )
    case 'asm_micro': {
      const asmSt = Math.max(1, st)
      return wrapOuterAndDuty(
        `size_t len = ${ws * 1024};\nfor (size_t off = 0; off + 64 <= len; off += ${asmSt}) {\n    uint8_t *ptr = buf + off;\n    ${
          rw === 'read_write'
            ? '__atomic_fetch_add(&g_shared_coherency[(off >> 6) & 63], 1ULL, 0);'
            : rw === 'read'
              ? 'acc += ptr[0]; /* ldr + dsb ishld */'
              : 'ptr[0] = (uint8_t)(acc + 1); /* str/stnp + dc civac + dsb ish */'
        }\n}`,
      )
    }
    case 'sliding_window_2d':
      return `uint8_t *left = vbuf, *right = vbuf + half;
for (int rep = 0; rep < ${iters}; ++rep) {
    for (size_t r = 2; r + 2 < rows; ++r) {
        for (size_t c = 2; c + 18 < 256; ++c) {
            for (int dx = 0; dx < 8; ++dx) {
                win += left[r * 256 + c + dx] - right[r * 256 + c + dx];
            }
            left[r * 256 + c] ^= (uint8_t)win;
        }
    }
}`
    default:
      return `for (size_t i = 0; i < vlen; i += 64) {
    vbuf[i] = (uint8_t)(vbuf[i] + 1);
}`
  }
}

interface RawStmtNode {
  type: 'stmt' | 'for' | 'while' | 'if'
  header: string
  code: string
  lineNo: number
  body: RawStmtNode[]
  elseBody?: RawStmtNode[]
}

function stripCommentsPreserveLines(src: string): string {
  return src
    .replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ' '))
    .replace(/\/\/[^\n]*/g, '')
}

function findMatchingParen(s: string, openIdx: number): number {
  let depth = 0
  for (let i = openIdx; i < s.length; i++) {
    if (s[i] === '(') depth++
    else if (s[i] === ')') {
      depth--
      if (depth === 0) return i
    }
  }
  return s.length - 1
}

function findMatchingBrace(s: string, openIdx: number): number {
  let depth = 0
  for (let i = openIdx; i < s.length; i++) {
    if (s[i] === '{') depth++
    else if (s[i] === '}') {
      depth--
      if (depth === 0) return i
    }
  }
  return s.length - 1
}

function lineAtOffset(src: string, offset: number): number {
  let ln = 1
  for (let i = 0; i < offset && i < src.length; i++) {
    if (src[i] === '\n') ln++
  }
  return ln
}

function parseRawCStatements(cleanSrc: string, baseOffset = 0, fullRefSrc = cleanSrc): RawStmtNode[] {
  const nodes: RawStmtNode[] = []
  let i = 0
  const n = cleanSrc.length

  const skipWs = () => {
    while (i < n && /\s/.test(cleanSrc[i])) i++
  }

  const readSingleOrBlock = (): RawStmtNode[] => {
    skipWs()
    if (i >= n) return []
    if (cleanSrc[i] === '{') {
      const endBrace = findMatchingBrace(cleanSrc, i)
      const inner = cleanSrc.slice(i + 1, endBrace)
      const innerOffset = baseOffset + i + 1
      i = endBrace + 1
      return parseRawCStatements(inner, innerOffset, fullRefSrc)
    }
    const semi = cleanSrc.indexOf(';', i)
    if (semi === -1) {
      const txt = cleanSrc.slice(i).trim()
      const ln = lineAtOffset(fullRefSrc, baseOffset + i)
      i = n
      return txt ? [{ type: 'stmt', header: '', code: txt, lineNo: ln, body: [] }] : []
    }
    const txt = cleanSrc.slice(i, semi + 1).trim()
    const ln = lineAtOffset(fullRefSrc, baseOffset + i)
    i = semi + 1
    return txt ? [{ type: 'stmt', header: '', code: txt, lineNo: ln, body: [] }] : []
  }

  while (i < n) {
    skipWs()
    if (i >= n) break

    // Skip preprocessor lines (#define, #if, #endif, #undef)
    if (cleanSrc[i] === '#') {
      const nl = cleanSrc.indexOf('\n', i)
      i = nl === -1 ? n : nl + 1
      continue
    }

    const rest = cleanSrc.slice(i)
    const kwMatch = /^(for|while|if)\b/.exec(rest)
    if (kwMatch) {
      const kw = kwMatch[1] as 'for' | 'while' | 'if'
      const ln = lineAtOffset(fullRefSrc, baseOffset + i)
      i += kw.length
      skipWs()
      if (cleanSrc[i] === '(') {
        const closeP = findMatchingParen(cleanSrc, i)
        const header = cleanSrc.slice(i + 1, closeP).trim()
        i = closeP + 1
        const body = readSingleOrBlock()
        let elseBody: RawStmtNode[] | undefined
        if (kw === 'if') {
          const saveI = i
          skipWs()
          if (/^else\b/.test(cleanSrc.slice(i))) {
            i += 4
            elseBody = readSingleOrBlock()
          } else {
            i = saveI
          }
        }
        nodes.push({
          type: kw,
          header,
          code: `${kw} (${header})`,
          lineNo: ln,
          body,
          elseBody,
        })
        continue
      }
    }

    if (cleanSrc[i] === '{') {
      const endB = findMatchingBrace(cleanSrc, i)
      const inner = parseRawCStatements(cleanSrc.slice(i + 1, endB), baseOffset + i + 1, fullRefSrc)
      nodes.push(...inner)
      i = endB + 1
      continue
    }

    const semi = cleanSrc.indexOf(';', i)
    if (semi === -1) {
      const rem = cleanSrc.slice(i).trim()
      if (rem) {
        nodes.push({
          type: 'stmt',
          header: '',
          code: rem,
          lineNo: lineAtOffset(fullRefSrc, baseOffset + i),
          body: [],
        })
      }
      break
    }
    const stmtTxt = cleanSrc.slice(i, semi + 1).trim()
    if (stmtTxt && stmtTxt !== ';') {
      nodes.push({
        type: 'stmt',
        header: '',
        code: stmtTxt,
        lineNo: lineAtOffset(fullRefSrc, baseOffset + i),
        body: [],
      })
    }
    i = semi + 1
  }

  return nodes
}

function evalSimpleExpr(expr: string, env: Record<string, number>): number | null {
  let s = expr
    .trim()
    .replace(/\(\s*(?:size_t|uint\d+_t|int\d+_t|int|long|unsigned)\s*\)/g, '')
    .replace(/\b(\d+)[uUlL]+\b/g, '$1')
    .replace(/sizeof\s*\(\s*uint64_t\s*\)/g, '8')
    .replace(/sizeof\s*\(\s*(?:uint32_t|int32_t|int|float)\s*\)/g, '4')
    .replace(/sizeof\s*\(\s*uint16_t\s*\)/g, '2')
    .replace(/sizeof\s*\(\s*uint8_t\s*\)/g, '1')

  s = s.replace(/\b([A-Za-z_][A-Za-z0-9_]*)\b/g, (m) =>
    Object.prototype.hasOwnProperty.call(env, m) ? String(env[m]) : m,
  )

  if (!/^[\d\s+\-*/%()<>]+$/.test(s)) return null
  try {
    // Only digits and arithmetic operators remain
    const fn = new Function(`return (${s});`)
    const v = Number(fn())
    return Number.isFinite(v) ? v : null
  } catch {
    return null
  }
}

function estimateLoopBound(
  kind: 'for' | 'while',
  header: string,
  env: Record<string, number>,
  tagNames: Set<string>,
): { delta: number; deltaText: string; tagParamName?: string } {
  let hitTag: string | undefined
  for (const tn of tagNames) {
    if (new RegExp(`\\b${tn}\\b`).test(header)) {
      hitTag = tn
      break
    }
  }

  if (kind === 'for') {
    const parts = header.split(';')
    if (parts.length >= 3) {
      const initP = parts[0]
      const condP = parts[1]
      const stepP = parts[2]

      let startVal = 0
      const initM = /=\s*([^,;]+)$/.exec(initP)
      if (initM) {
        const ev = evalSimpleExpr(initM[1], env)
        if (ev !== null) startVal = ev
      }

      let boundVal = 16
      const condM = /(?:<=|<)\s*(.+)$/.exec(condP)
      const isInclusive = condP.includes('<=')
      if (condM) {
        // Handle e.g. `r + 2 < rows` -> rhs - 2
        let rhs = condM[1].trim()
        const lhsPlus = /\+\s*([A-Za-z0-9_+\s]+)\s*(?:<=|<)/.exec(condP)
        const evR = evalSimpleExpr(rhs, env)
        if (evR !== null) {
          boundVal = isInclusive ? evR + 1 : evR
          if (lhsPlus) {
            const pad = evalSimpleExpr(lhsPlus[1], env)
            if (pad !== null && boundVal > pad) boundVal -= pad
          }
        }
      }

      // Logarithmic step `<<= 1` or `*= 2`
      if (/<<=\s*1|\*=\s*2/.test(stepP)) {
        const ratio = Math.max(2, boundVal / Math.max(1, startVal))
        const lg = Math.max(1, Math.round(Math.log2(ratio)))
        return {
          delta: lg,
          deltaText: hitTag ? `${lg}× (${hitTag})` : `${lg}×`,
          tagParamName: hitTag,
        }
      }

      let stepVal = 1
      const stepAdd = /(?:\+=)\s*(.+)$/.exec(stepP)
      if (stepAdd) {
        const evS = evalSimpleExpr(stepAdd[1], env)
        if (evS !== null && evS > 0) stepVal = evS
      }

      const span = Math.max(1, Math.ceil((boundVal - startVal) / Math.max(1, stepVal)))
      const fmt = span >= 10000 ? `${(span / 1024).toFixed(1)}K×` : `${span}×`
      return {
        delta: span,
        deltaText: hitTag ? `${fmt}` : fmt,
        tagParamName: hitTag,
      }
    }
  }

  // while loop heuristic
  for (const tn of tagNames) {
    if (new RegExp(`\\b${tn}\\b`).test(header) && env[tn]) {
      return { delta: Math.max(1, Math.round(env[tn])), deltaText: `${Math.round(env[tn])}×`, tagParamName: tn }
    }
  }
  if (/half|vlen|len|pos/.test(header)) {
    const est = Math.max(16, Math.round((env.half || env.vlen || 65536) / 16))
    const fmt = est >= 10000 ? `${(est / 1024).toFixed(1)}K×` : `${est}×`
    return { delta: est, deltaText: fmt, tagParamName: hitTag }
  }
  return { delta: 8, deltaText: '8×', tagParamName: hitTag }
}

const IGNORED_CALLS = new Set([
  'sizeof', 'uint8_t', 'uint16_t', 'uint32_t', 'uint64_t', 'int32_t', 'int64_t', 'size_t', 'uintptr_t',
  'if', 'for', 'while', 'switch', 'return',
])

interface ExtractedAccess {
  bufferName: string
  expr: string
  rw: 'R' | 'W' | 'R/W'
}

function extractMemoryAccessesFromStmt(
  stmt: string,
  knownBuffers: Set<string>,
): ExtractedAccess[] {
  const results: ExtractedAccess[] = []

  // 1) memcpy(dst, src, sz)
  const mcpy = /\bmemcpy\s*\(\s*([^,]+)\s*,\s*([^,]+)\s*,/.exec(stmt)
  if (mcpy) {
    const dstBase = (/([A-Za-z_][A-Za-z0-9_]*)/.exec(mcpy[1]) || [])[1] || 'vbuf'
    const srcBase = (/([A-Za-z_][A-Za-z0-9_]*)/.exec(mcpy[2]) || [])[1] || 'vbuf'
    results.push({ bufferName: `${srcBase}_src`, expr: `${mcpy[2].trim()}`, rw: 'R' })
    results.push({ bufferName: `${dstBase}_dst`, expr: `${mcpy[1].trim()}`, rw: 'W' })
    return results
  }

  // 2) __atomic_fetch_add(&arr[idx], ...)
  const matom = /__atomic_[a-z_]+\s*\(\s*&?\s*([A-Za-z_][A-Za-z0-9_]*)(?:\s*\[([^\]]+)\])?/.exec(stmt)
  if (matom) {
    const b = matom[1]
    const idx = matom[2] ? `[${matom[2].trim()}]` : ''
    results.push({ bufferName: b, expr: `${b}${idx}`, rw: 'R/W' })
  }

  // 3) Array subscript accesses: arr[idx]
  const arrRe = /\b([A-Za-z_][A-Za-z0-9_]*)\s*\[([^\]]+)\]/g
  let m: RegExpExecArray | null
  const byKey = new Map<string, ExtractedAccess>()

  // Split assignment LHS vs RHS to detect Read vs Write accurately
  const eqMatch = /^([^=<>!]+?)(\+=|-=|\^=|\|=|&=|=)(?!=)(.+)$/.exec(stmt.replace(/;$/, ''))
  const lhsPart = eqMatch ? eqMatch[1] : ''
  const assignOp = eqMatch ? eqMatch[2] : ''
  const rhsPart = eqMatch ? eqMatch[3] : stmt

  const scanPart = (part: string, role: 'R' | 'W' | 'R/W') => {
    arrRe.lastIndex = 0
    while ((m = arrRe.exec(part)) !== null) {
      const arr = m[1]
      if (IGNORED_CALLS.has(arr)) continue
      const idxRaw = m[2].trim()
      // Distinguish distinct sub-regions of single array when offset by half_s / half (like fft x[base+k] vs x[base+k+half_s])
      let groupKey = arr
      if (/\bhalf_s\b|\bhalf\b/.test(idxRaw)) {
        groupKey = `${arr}+half`
      }
      const shortIdx = idxRaw.length > 14 ? idxRaw.slice(0, 13) + '…' : idxRaw
      const prev = byKey.get(groupKey)
      if (prev) {
        if (prev.rw !== role) prev.rw = 'R/W'
      } else {
        byKey.set(groupKey, {
          bufferName: groupKey,
          expr: `${arr}[${shortIdx}]`,
          rw: role,
        })
      }
    }
  }

  if (eqMatch) {
    scanPart(rhsPart, 'R')
    scanPart(lhsPart, assignOp === '=' ? 'W' : 'R/W')
  } else {
    scanPart(stmt, 'R')
  }

  for (const item of byKey.values()) {
    if (!results.some((r) => r.bufferName === item.bufferName)) {
      results.push(item)
    }
  }

  // 4) Pointer dereference `*ptr` or `*(void **)p` (exclude pointer variable declarations like `uint8_t *left = vbuf;`)
  const isPtrDecl = /^(?:const\s+|volatile\s+)?(?:void|char|short|int|long|float|double|size_t|u?int\d+_t)\s*\*/.test(
    stmt.trim(),
  )
  if (results.length === 0 && !isPtrDecl) {
    const ptrDeref = /\*\s*(?:\([^)]+\)\s*)?([A-Za-z_][A-Za-z0-9_]*)/.exec(stmt)
    if (ptrDeref && knownBuffers.has(ptrDeref[1])) {
      const pName = ptrDeref[1]
      results.push({
        bufferName: pName,
        expr: `*${pName}`,
        rw: /=/.test(stmt) && stmt.indexOf(pName) < stmt.indexOf('=') ? 'W' : 'R',
      })
    }
  }

  return results
}

export function analyzeCProgramCfg(
  cCode: string,
  options: {
    taskSymbol?: 'τ' | "τ'"
    title?: string
    tagValues?: Record<string, number | string> | null
    workingSetKb?: number
    iterations?: number
    llcKb?: number
    kappa?: number
  } = {},
): ParsedProgramCfg {
  const taskSymbol = options.taskSymbol || 'τ'
  const isPrime = taskSymbol === "τ'"
  const kappa = Math.max(2, options.kappa || 16)
  const wsKb = Math.max(32, options.workingSetKb || 1024)

  const tags = parseCodeParamTags(cCode)
  const tagMap = buildDefaultTagValues(tags, options.tagValues)
  const tagNameSet = new Set(tags.map((t) => t.name))

  // Build numeric environment for constant/loop bound evaluation
  const env: Record<string, number> = {
    vlen: wsKb * 1024,
    len: wsKb * 1024,
    half: Math.floor((wsKb * 1024) / 2),
    iters: Math.max(1, options.iterations || 4),
    rep: 0,
  }
  for (const [k, v] of Object.entries(tagMap)) {
    const num = Number(v)
    if (Number.isFinite(num)) env[k] = num
  }
  // Also scan #define CONST NUM in code
  const defRe = /^[ \t]*#[ \t]*define[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]+(-?\d+)/gm
  let dm: RegExpExecArray | null
  while ((dm = defRe.exec(cCode)) !== null) {
    if (env[dm[1]] === undefined) env[dm[1]] = Number(dm[2])
  }

  const clean = stripCommentsPreserveLines(cCode)
  const rawStmts = parseRawCStatements(clean, 0, clean)

  // Discover pointer/buffer variables & evaluate simple size_t assignments (`width = IMG_WIDTH, rows = half / width`)
  const knownBuffers = new Set<string>(['vbuf', 'buf', 'g_shared_coherency', 'ring_head', 'p', 'ptr'])
  const collectEnvAndBuffers = (list: RawStmtNode[]) => {
    for (const nd of list) {
      if (nd.type === 'stmt') {
        if (/\*\s*([A-Za-z_][A-Za-z0-9_]*)\s*=/.test(nd.code)) {
          const pm = /\*\s*([A-Za-z_][A-Za-z0-9_]*)\s*=/.exec(nd.code)
          if (pm) knownBuffers.add(pm[1])
          // multiple pointers on one line: `uint8_t *left = vbuf, *right = vbuf + half;`
          const multiPtr = /\*\s*([A-Za-z_][A-Za-z0-9_]*)\s*=/g
          let mm: RegExpExecArray | null
          while ((mm = multiPtr.exec(nd.code)) !== null) {
            knownBuffers.add(mm[1])
          }
        }
        // Simple scalar assignments: `size_t width = IMG_WIDTH, rows = half / width;`
        const strippedDecl = nd.code
          .replace(/^(?:const\s+)?(?:size_t|uint\d+_t|int\d+_t|int|long|unsigned)\s+/, '')
          .replace(/;$/, '')
        for (const seg of strippedDecl.split(',')) {
          const am = /^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$/.exec(seg.trim())
          if (am && !knownBuffers.has(am[1])) {
            const val = evalSimpleExpr(am[2], env)
            if (val !== null && val > 0) env[am[1]] = Math.round(val)
          }
        }
      }
      if (nd.body.length) collectEnvAndBuffers(nd.body)
      if (nd.elseBody?.length) collectEnvAndBuffers(nd.elseBody)
    }
  }
  collectEnvAndBuffers(rawStmts)

  const palette = isPrime ? TAU_PRIME_PALETTE : TAU_OMEGA_PALETTE
  const omegaByBuf = new Map<string, AddressGroupMeta>()
  const blocks: CfgBasicBlock[] = []
  let urCounter = 0
  let blockCounter = 0
  let maxDepthSeen = 0

  const getOrCreateOmega = (bufName: string): AddressGroupMeta => {
    let meta = omegaByBuf.get(bufName)
    if (!meta) {
      const idx = omegaByBuf.size + 1
      const pal = palette[(idx - 1) % palette.length]
      meta = {
        omegaId: `${isPrime ? "ω'" : 'ω'}${toSubscript(idx)}`,
        bufferName: bufName,
        fill: pal.fill,
        stroke: pal.stroke,
        textFill: pal.textFill,
        accessCount: 0,
      }
      omegaByBuf.set(bufName, meta)
    }
    meta.accessCount++
    return meta
  }

  const makeBlock = (
    opts: {
      bufName: string | null
      accessExpr: string
      rw: 'R' | 'W' | 'R/W' | 'INIT' | 'SYNC'
      codeSnippet: string
      lineNo: number
      urIdx: number
      outmostUrIdx: number
      loopDepth: number
    },
  ): CfgBasicBlock => {
    blockCounter++
    const bId = `${isPrime ? "b'" : 'b'}${toSubscript(blockCounter)}`
    if (!opts.bufName) {
      return {
        id: bId,
        index: blockCounter,
        omegaId: null,
        bufferName: 'scalar',
        accessExpr: opts.accessExpr,
        rwMode: opts.rw,
        codeSnippet: opts.codeSnippet,
        lineNo: opts.lineNo,
        fill: '#ffffff',
        stroke: '#526273',
        urIndex: opts.urIdx,
        outmostUrIndex: opts.outmostUrIdx,
        estAge: 0,
        cacClass: 'COMPUTE',
      }
    }
    const om = getOrCreateOmega(opts.bufName)
    // Estimate reuse age from working set & loop nesting
    const wsRatio = wsKb / Math.max(128, options.llcKb || 1024)
    let estAge = 2
    if (/4096|8192|page|adj|ring|blk|src_p/.test(opts.codeSnippet)) {
      estAge = wsRatio > 1.2 ? Math.min(kappa + 4, Math.round(kappa * 0.75)) : Math.max(3, Math.round(kappa * 0.45))
    } else if (opts.loopDepth >= 2) {
      estAge = wsRatio > 1.5 ? Math.round(kappa * 0.6) : Math.max(1, Math.min(kappa - 2, opts.loopDepth + 1))
    } else {
      estAge = wsRatio >= 2.0 ? kappa + 2 : Math.max(2, Math.round(wsRatio * 6))
    }
    const cacClass: CfgBasicBlock['cacClass'] =
      estAge <= 1 ? 'L1_HIT' : estAge < kappa ? 'LLC_CR' : 'CAP_MISS'

    return {
      id: bId,
      index: blockCounter,
      omegaId: om.omegaId,
      bufferName: opts.bufName,
      accessExpr: opts.accessExpr,
      rwMode: opts.rw,
      codeSnippet: opts.codeSnippet,
      lineNo: opts.lineNo,
      fill: om.fill,
      stroke: om.stroke,
      urIndex: opts.urIdx,
      outmostUrIndex: opts.outmostUrIdx,
      estAge,
      cacClass,
    }
  }

  const buildAst = (
    stmts: RawStmtNode[],
    depth: number,
    parentUr: number,
    outmostUr: number,
  ): CfgAstNode[] => {
    const out: CfgAstNode[] = []
    let pendingInitLines: RawStmtNode[] = []

    const flushInitIfNeeded = (forceIfOnlyStmt = false) => {
      if (pendingInitLines.length === 0) return
      if (forceIfOnlyStmt && depth === 0) {
        urCounter++
        const uIdx = urCounter
        const first = pendingInitLines[0]
        const summary = pendingInitLines
          .map((s) => s.code.replace(/;$/, ''))
          .join('; ')
          .slice(0, 48)
        const blk = makeBlock({
          bufName: null,
          accessExpr: 'init / setup',
          rw: 'INIT',
          codeSnippet: summary,
          lineNo: first.lineNo,
          urIdx: uIdx,
          outmostUrIdx: uIdx,
          loopDepth: depth,
        })
        out.push({ kind: 'block', block: blk, urIndex: uIdx })
      }
      pendingInitLines = []
    }

    for (const st of stmts) {
      if (st.type === 'for' || st.type === 'while') {
        flushInitIfNeeded(false)
        maxDepthSeen = Math.max(maxDepthSeen, depth + 1)
        urCounter++
        const myUr = urCounter
        const myOutmost = depth === 0 ? myUr : outmostUr
        const urLbl = `${isPrime ? "U'" : 'U'}${toSubscript(myUr)}`
        const bound = estimateLoopBound(st.type, st.header, env, tagNameSet)
        const children = buildAst(st.body, depth + 1, myUr, myOutmost)

        // Ensure non-empty loop body (e.g. inline asm pause loop)
        if (children.length === 0) {
          const syncBlk = makeBlock({
            bufName: null,
            accessExpr: '__asm__ barrier',
            rw: 'SYNC',
            codeSnippet: st.code,
            lineNo: st.lineNo,
            urIdx: myUr,
            outmostUrIdx: myOutmost,
            loopDepth: depth + 1,
          })
          children.push({ kind: 'block', block: syncBlk })
        }

        const omegasInLoop = new Set<string>()
        const collectOmegas = (arr: CfgAstNode[]) => {
          for (const c of arr) {
            if (c.kind === 'block' && c.block.omegaId) omegasInLoop.add(c.block.omegaId)
            else if (c.kind === 'loop') c.uniqueOmegas.forEach((o) => omegasInLoop.add(o))
            else if (c.kind === 'branch') {
              collectOmegas(c.thenNodes)
              collectOmegas(c.elseNodes)
            }
          }
        }
        collectOmegas(children)

        out.push({
          kind: 'loop',
          urIndex: myUr,
          urLabel: urLbl,
          delta: bound.delta,
          deltaText: bound.deltaText,
          tagParamName: bound.tagParamName,
          headerCode: st.code,
          lineNo: st.lineNo,
          depth: depth + 1,
          uniqueOmegas: Array.from(omegasInLoop),
          children,
        })
      } else if (st.type === 'if') {
        // Ignore trivial guard clamps like `if (rows < 8) rows = 8;` that have no memory accesses
        const hasMemInIf =
          st.body.some((x) => x.type !== 'stmt' || extractMemoryAccessesFromStmt(x.code, knownBuffers).length > 0) ||
          (st.elseBody || []).some((x) => x.type !== 'stmt' || extractMemoryAccessesFromStmt(x.code, knownBuffers).length > 0)
        if (!hasMemInIf) {
          pendingInitLines.push(st)
          continue
        }
        flushInitIfNeeded(false)
        const curOut = depth === 0 ? urCounter + 1 : outmostUr
        const thenNodes = buildAst(st.body, depth, parentUr || curOut, curOut)
        const elseNodes = st.elseBody ? buildAst(st.elseBody, depth, parentUr || curOut, curOut) : []
        if (thenNodes.length > 0 || elseNodes.length > 0) {
          out.push({
            kind: 'branch',
            condText: st.header.length > 22 ? st.header.slice(0, 21) + '…' : st.header,
            lineNo: st.lineNo,
            thenNodes,
            elseNodes,
          })
        }
      } else {
        // Regular statement: check memory accesses!
        const accesses = extractMemoryAccessesFromStmt(st.code, knownBuffers)
        if (accesses.length > 0) {
          flushInitIfNeeded(blocks.length === 0 && depth === 0)
          for (const acc of accesses) {
            let effUr = parentUr
            let effOutmost = outmostUr
            let singletonUr: number | undefined
            if (depth === 0) {
              urCounter++
              effUr = urCounter
              effOutmost = urCounter
              singletonUr = urCounter
            }
            const blk = makeBlock({
              bufName: acc.bufferName,
              accessExpr: acc.expr,
              rw: acc.rw,
              codeSnippet: st.code,
              lineNo: st.lineNo,
              urIdx: effUr,
              outmostUrIdx: effOutmost,
              loopDepth: depth,
            })
            blocks.push(blk)
            out.push({ kind: 'block', block: blk, urIndex: singletonUr })
          }
        } else if (/dc\s+civac|ldaxr|stlxr|clflush/.test(st.code)) {
          flushInitIfNeeded(false)
          let effUr = parentUr
          let effOutmost = outmostUr
          let singletonUr: number | undefined
          if (depth === 0) {
            urCounter++
            effUr = urCounter
            effOutmost = urCounter
            singletonUr = urCounter
          }
          const blk = makeBlock({
            bufName: 'buf',
            accessExpr: 'dc civac / PoC',
            rw: 'R/W',
            codeSnippet: st.code,
            lineNo: st.lineNo,
            urIdx: effUr,
            outmostUrIdx: effOutmost,
            loopDepth: depth,
          })
          blocks.push(blk)
          out.push({ kind: 'block', block: blk, urIndex: singletonUr })
        } else {
          pendingInitLines.push(st)
        }
      }
    }

    if (out.length === 0 && pendingInitLines.length > 0) {
      flushInitIfNeeded(true)
    }
    return out
  }

  const astNodes = buildAst(rawStmts, 0, 0, 0)

  // Collect all blocks in AST order (including init/sync blocks)
  const orderedBlocks: CfgBasicBlock[] = []
  const walkBlocks = (list: CfgAstNode[]) => {
    for (const nd of list) {
      if (nd.kind === 'block') orderedBlocks.push(nd.block)
      else if (nd.kind === 'loop') walkBlocks(nd.children)
      else if (nd.kind === 'branch') {
        walkBlocks(nd.thenNodes)
        walkBlocks(nd.elseNodes)
      }
    }
  }
  walkBlocks(astNodes)

  // Build out-most UR sequence λ = {U_1, U_2, ...} & Alg. 1/2 Contention Regions C_s
  const outmostUrs: OutmostUrSummary[] = []
  const urDeltaByIndex = new Map<number, number>()
  const indexMultiplier = (list: CfgAstNode[], mult: number) => {
    for (const nd of list) {
      if (nd.kind === 'loop') {
        const tot = mult * Math.max(1, nd.delta)
        urDeltaByIndex.set(nd.urIndex, tot)
        indexMultiplier(nd.children, tot)
      } else if (nd.kind === 'block' && nd.urIndex) {
        urDeltaByIndex.set(nd.urIndex, mult)
      } else if (nd.kind === 'branch') {
        indexMultiplier(nd.thenNodes, mult)
        indexMultiplier(nd.elseNodes, mult)
      }
    }
  }
  indexMultiplier(astNodes, 1)

  for (const nd of astNodes) {
    if (nd.kind === 'loop') {
      const subBlocks: CfgBasicBlock[] = []
      walkBlocks([nd])
      const bIds = orderedBlocks
        .filter((b) => b.outmostUrIndex === nd.urIndex)
        .map((b) => b.id)
      outmostUrs.push({
        urIndex: nd.urIndex,
        urLabel: nd.urLabel,
        delta: nd.delta,
        deltaText: nd.deltaText,
        blockIds: bIds,
        uniqueOmegas: nd.uniqueOmegas,
        crRefs: [],
        estUniqueLines: Math.max(1, Math.min(Math.round((wsKb * 1024) / 64), nd.delta * Math.max(1, nd.uniqueOmegas.length))),
      })
      void subBlocks
    } else if (nd.kind === 'block' && nd.urIndex) {
      outmostUrs.push({
        urIndex: nd.urIndex,
        urLabel: `${isPrime ? "U'" : 'U'}${toSubscript(nd.urIndex)}`,
        delta: 1,
        deltaText: '1×',
        blockIds: [nd.block.id],
        uniqueOmegas: nd.block.omegaId ? [nd.block.omegaId] : [],
        crRefs: [],
        estUniqueLines: 1,
      })
    }
  }

  // Construct references r^k = (ω^k, δ^k, age^k) and [α^k, β^k] per Alg. 1 & Eq. (1)-(2) of Zhao et al.
  const references: ContentionReferenceItem[] = []
  const lastOutmostSeqByOmega = new Map<string, number>() // omega -> seq idx (1..|λ|)
  const outmostSeqByUrIdx = new Map<number, number>()
  outmostUrs.forEach((u, idx) => outmostSeqByUrIdx.set(u.urIndex, idx + 1))

  let refCounter = 0
  for (const blk of orderedBlocks) {
    if (!blk.omegaId) continue
    const seqX = outmostSeqByUrIdx.get(blk.outmostUrIndex) || 1
    const totExec = urDeltaByIndex.get(blk.urIndex) || 1
    const prevSeq = lastOutmostSeqByOmega.get(blk.omegaId)

    // Cross-UR reuse reference (δ^k = 1 first access in U_x when previously accessed in an earlier UR)
    if (prevSeq !== undefined && prevSeq < seqX) {
      refCounter++
      const ageCross = Math.min(kappa - 1, blk.estAge + (seqX - prevSeq))
      const vuln = ageCross < kappa
      references.push({
        refId: `r${toSuperscript(refCounter)}`,
        blockId: blk.id,
        omegaId: blk.omegaId,
        bufferName: blk.bufferName,
        urLabel: `${isPrime ? "U'" : 'U'}${toSubscript(blk.urIndex)}`,
        urIndex: blk.urIndex,
        deltaK: 1,
        ageK: ageCross,
        rhoK: Math.max(1, kappa - ageCross),
        alphaUr: prevSeq + 1,
        betaUr: totExec > 1 ? seqX : Math.max(prevSeq + 1, seqX - 1),
        vulnerable: vuln,
        fill: blk.fill,
      })
    }

    // Intra-UR iterative reuse reference (δ^k = totExec - 1 > 0 when inside loop U_x)
    if (totExec > 1) {
      refCounter++
      const vuln = blk.estAge < kappa
      references.push({
        refId: `r${toSuperscript(refCounter)}`,
        blockId: blk.id,
        omegaId: blk.omegaId,
        bufferName: blk.bufferName,
        urLabel: `${isPrime ? "U'" : 'U'}${toSubscript(blk.urIndex)}`,
        urIndex: blk.urIndex,
        deltaK: totExec - 1,
        ageK: blk.estAge,
        rhoK: Math.max(1, kappa - blk.estAge),
        alphaUr: seqX,
        betaUr: seqX,
        vulnerable: vuln,
        fill: blk.fill,
      })
    }

    lastOutmostSeqByOmega.set(blk.omegaId, seqX)
  }

  // Populate C_s for each outmost UR x in λ: α^k <= x <= β^k && age^k < κ
  outmostUrs.forEach((u, idx) => {
    const seqX = idx + 1
    u.crRefs = references
      .filter((r) => r.vulnerable && r.alphaUr <= seqX && seqX <= r.betaUr)
      .map((r) => r.refId)
  })

  const addressGroups = Array.from(omegaByBuf.values())
  const reusedOmegas = new Set(
    addressGroups.filter((g) => g.accessCount >= 2).map((g) => g.omegaId),
  )
  const reusedBlockCount = orderedBlocks.filter(
    (b) => (b.omegaId && reusedOmegas.has(b.omegaId)) || (urDeltaByIndex.get(b.urIndex) || 1) > 1,
  ).length

  return {
    taskSymbol,
    title: options.title || (isPrime ? "干扰任务 τ'" : '受测任务 τ'),
    nodes: astNodes,
    blocks: orderedBlocks,
    addressGroups,
    references,
    outmostUrs,
    totalUrs: urCounter,
    kappa,
    summaryStats: {
      reusedBlockCount,
      crVulnerableRefs: references.filter((r) => r.vulnerable).length,
      maxNestDepth: maxDepthSeen,
      estFootprintLines: Math.max(1, Math.round((wsKb * 1024) / 64)),
    },
  }
}
