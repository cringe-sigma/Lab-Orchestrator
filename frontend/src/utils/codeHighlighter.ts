/**
 * 单遍安全词法着色器 (C11 关键词 / 类型与原子原语 / ARM64·x86 汇编助记符与寄存器 / 硬件参数注入位置高亮)
 * 所有输出片段在单遍扫描中完成 HTML 转义，杜绝二次正则替换破坏标签属性。
 */

const C_KEYWORDS = new Set([
  'for', 'while', 'do', 'if', 'else', 'switch', 'case', 'default',
  'break', 'continue', 'return', 'goto', 'static', 'inline', 'volatile',
  'const', 'register', 'extern', 'restrict', 'struct', 'typedef', 'enum',
  'union', 'sizeof', '__asm__', 'asm', '__volatile__', '__attribute__', 'aligned',
])

const C_TYPES_AND_INTRINSICS = new Set([
  'void', 'int', 'long', 'short', 'unsigned', 'signed', 'char', 'double', 'float', 'bool',
  'size_t', 'ssize_t', 'uintptr_t', 'intptr_t', 'ptrdiff_t',
  'uint8_t', 'uint16_t', 'uint32_t', 'uint64_t',
  'int8_t', 'int16_t', 'int32_t', 'int64_t',
  'pthread_t', 'cpu_set_t', 'timespec', 'FILE', 'worker_ctx_t',
  '__atomic_load_n', '__atomic_store_n', '__atomic_fetch_add', '__atomic_fetch_sub',
  '__ATOMIC_SEQ_CST', '__ATOMIC_ACQ_REL', '__ATOMIC_ACQUIRE', '__ATOMIC_RELEASE', '__ATOMIC_RELAXED',
  'CLOCK_MONOTONIC_RAW', 'CPU_ZERO', 'CPU_SET', 'NULL',
])

const PREPROC_NAMES = new Set([
  '_GNU_SOURCE', '__aarch64__', '__x86_64__', '__arm__',
])

const ASM_MNEMONICS = new Set([
  // ARMv8-A AArch64
  'ldr', 'ldrb', 'ldrh', 'ldrsb', 'ldrsh', 'ldrsw', 'ldp', 'ldnp',
  'ldar', 'ldarb', 'ldaxr', 'ldxr', 'ldaddal', 'ldadd', 'ldset', 'swpal',
  'str', 'strb', 'strh', 'stp', 'stnp', 'stlr', 'stlrb', 'stlxr', 'stxr',
  'dc', 'ic', 'civac', 'cvac', 'cvau', 'ivac', 'zva',
  'dsb', 'dmb', 'isb', 'ish', 'ishld', 'ishst', 'osh', 'sy', 'prfm',
  'adrp', 'adr', 'mov', 'movz', 'movn', 'movk',
  'add', 'adds', 'sub', 'subs', 'neg', 'mul', 'madd', 'msub', 'udiv', 'sdiv',
  'and', 'ands', 'orr', 'eor', 'bic', 'lsl', 'lsr', 'asr', 'ror', 'uxtw', 'uxtb', 'sxtw',
  'cmp', 'cmn', 'tst', 'csel', 'cset',
  'cbz', 'cbnz', 'tbz', 'tbnz', 'b', 'bl', 'br', 'blr', 'ret', 'nop', 'yield', 'wfe', 'sev',
  // x86-64 inline ASM fallback
  'lock', 'xaddq', 'xaddl', 'xchgq', 'cmpxchgq', 'clflush', 'clflushopt', 'clwb',
  'mfence', 'sfence', 'lfence', 'pause',
])

const ASM_DIRECTIVES = new Set([
  '.arch', '.cpu', '.text', '.data', '.bss', '.rodata', '.align', '.p2align',
  '.global', '.globl', '.type', '.size', '.section', '.word', '.quad', '.asciz',
])

const PARAM_IDENTIFIERS = new Set([
  'vbuf', 'vlen', 'buf', 'len', 'buf_len', 'plen', 'alloc_sz',
  'stride', 'stride_bytes', 'step_b', 'step_sz', 'row_step', 'page_stride',
  'working_set_kb', 'ws_kb', 'ws_bytes', 'duty', 'duty_pct',
  'active_burst', 'pause_burst', 'pause_spins',
  'iters', 'iterations', 'rounds', 'pmu_mode', 'core_id',
  'phase_flag', 'g_phase', 'g_shared_coherency', 'g_prevent_opt',
  'checksum', 'sad_acc', 'sink',
])

const SH_COMMANDS = new Set([
  'lab-ctl', 'python3', 'python', 'gcc', 'aarch64-linux-gnu-gcc',
  'taskset', 'perf', 'chrt', 'curl', 'ssh', 'cat', 'mkdir', 'rm',
])

const REG_RE = /^(?:x(?:[0-9]|[12][0-9]|30)|w(?:[0-9]|[12][0-9]|30)|v(?:[0-9]|[12][0-9]|3[01])|q(?:[0-9]|[12][0-9]|3[01])|sp|lr|fp|xzr|wzr|rax|rbx|rcx|rdx|rsi|rdi|rbp|rsp|r(?:8|9|1[0-5]))$/i

// Single-pass master token regex covering comments, strings, preprocessor, labels, asm operands, flags, identifiers, numbers
const MASTER_TOKEN_RE = new RegExp(
  [
    '(\\/\\*[\\s\\S]*?\\*\\/)',                       // 1: block comment
    '(\\/\\/[^\\n]*)',                                // 2: line comment
    '("(?:\\\\.|[^"\\\\])*"|\'(?:\\\\.|[^\'\\\\])*\')', // 3: string / char literal
    '(^\\s*#[ \\t]*[a-zA-Z_][a-zA-Z0-9_]*)',          // 4: C preprocessor directive (#include, #define, #if)
    '(\\[PARAM\\]|\\[[①②③④⑤]\\])',                    // 5: explicit parameter / stage marker
    '(%(?:w)?[0-9]+)',                                // 6: GCC inline-asm operand placeholder (%0, %w1)
    '(^\\s*\\.?[A-Za-z_][A-Za-z0-9_.]*:)',            // 7: ASM / goto label definition (run_victim_once:, .L_inner:)
    '(:lo12:[A-Za-z_][A-Za-z0-9_]*)',                 // 8: ARM64 relocation modifier
    '(\\bb\\.(?:eq|ne|lt|le|gt|ge|lo|ls|hi|hs|mi|pl)\\b)', // 9: ARM64 conditional branch
    '(\\.[a-zA-Z][a-zA-Z0-9_-]*)',                    // 10: ASM directive (.arch, .align) or struct field
    '(--[a-zA-Z0-9_-]+)',                             // 11: CLI long option (--c1, --on-board)
    '(#[ \\t]*-?(?:0x[0-9a-fA-F]+|\\d+))',            // 12: ARM64 immediate (#64, #4096, #0x5a)
    '(\\b(?:0x[0-9a-fA-F]+|\\d+(?:\\.\\d+)?)(?:[uUlLfF]+)?\\b)', // 13: numeric literal
    '(\\b[A-Za-z_][A-Za-z0-9_-]*\\b)',                // 14: identifier / keyword / mnemonic / register
  ].join('|'),
  'gm',
)

export function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function highlightCommentParams(commentText: string): string {
  // Highlight @param tags, [PARAM], and key=value hardware parameter annotations inside comments safely
  const COMMENT_PARAM_RE =
    /(@param\b|\[PARAM\]|\[TAG-PARAMS(?:-END)?\]|\[[①②③④⑤]\]|\b(?:default|min|max|step|unit|label|desc|rec|enum|working_set|working_set_kb|row_stride|page_stride|stride|stride_bytes|duty|duty_pct|iters|iterations|vlen|len|PAGE_STRIDE|CACHE_LINE_STEP|PAGE_SIZE)\s*=\s*(?:"[^"]*"|'[^']*'|[A-Za-z0-9_.%+-]+)|\benum\([^)]+\)|\[\s*-?\d+(?:\.\d+)?\s*(?:\.\.|~)\s*-?\d+(?:\.\d+)?\s*\])/g
  let out = ''
  let last = 0
  let m: RegExpExecArray | null
  while ((m = COMMENT_PARAM_RE.exec(commentText)) !== null) {
    if (m.index > last) {
      out += escapeHtml(commentText.slice(last, m.index))
    }
    out += `<span class="hl-param-inline">${escapeHtml(m[0])}</span>`
    last = m.index + m[0].length
  }
  if (last < commentText.length) {
    out += escapeHtml(commentText.slice(last))
  }
  return `<span class="hl-cmt">${out}</span>`
}

function normalizeNumericSet(paramValues?: Array<string | number | null | undefined>): Set<string> {
  const s = new Set<string>()
  if (!paramValues) return s
  for (const v of paramValues) {
    if (v === null || v === undefined) continue
    const str = String(v).trim()
    if (!str) continue
    // Skip trivial 0 / 1 / 2 constants so loop indices aren't false-flagged as hardware parameters
    if (str === '0' || str === '1' || str === '2') continue
    s.add(str)
  }
  return s
}

export interface HighlightResult {
  html: string
  paramCount: number
  keywordCount: number
  asmCount: number
}

function extractCodeDeclaredParamNames(code: string): Set<string> {
  const names = new Set<string>()
  const re1 = /^[ \t]*#[ \t]*define[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]+[^\s/]+[ \t]*(?:\/\/|\/\*)[ \t]*@param\b/gm
  let m: RegExpExecArray | null
  while ((m = re1.exec(code)) !== null) {
    names.add(m[1])
  }
  const re2 = /(?:\/\/|\/\*)[ \t]*@param[ \t]+([A-Za-z_][A-Za-z0-9_]*)\b/gm
  while ((m = re2.exec(code)) !== null) {
    names.add(m[1])
  }
  return names
}

export function highlightCodeWithStats(
  code: string,
  lang: 'c' | 'asm' | 'sh' = 'c',
  paramValues?: Array<string | number | null | undefined>,
): HighlightResult {
  if (!code) {
    return { html: '', paramCount: 0, keywordCount: 0, asmCount: 0 }
  }
  const dynParams = normalizeNumericSet(paramValues)
  const declaredTagNames = lang === 'c' ? extractCodeDeclaredParamNames(code) : new Set<string>()
  for (const tn of declaredTagNames) dynParams.add(tn)
  let html = ''
  let lastIdx = 0
  let paramCount = 0
  let keywordCount = 0
  let asmCount = 0

  MASTER_TOKEN_RE.lastIndex = 0
  let m: RegExpExecArray | null

  while ((m = MASTER_TOKEN_RE.exec(code)) !== null) {
    if (m.index > lastIdx) {
      html += escapeHtml(code.slice(lastIdx, m.index))
    }
    const tok = m[0]

    if (m[1] !== undefined || m[2] !== undefined) {
      // Block or line comment (for sh, # comments are handled separately below if needed)
      if (tok.includes('@param') || tok.includes('[PARAM]') || /(?:working_set|stride|duty|iters)\s*=/.test(tok)) {
        paramCount++
      }
      html += highlightCommentParams(tok)
    } else if (m[3] !== undefined) {
      // String literal — if inline ASM string (e.g. "dc civac, %1\n\t"), highlight ASM inside string!
      if (
        lang === 'c' &&
        tok.startsWith('"') &&
        /\b(?:ldaxr|stlxr|ldr|str|stnp|dc\s+civac|dsb|dmb|isb|cbnz|lock\s+xaddq|clflush|mfence)\b/.test(tok)
      ) {
        asmCount++
        html += `<span class="hl-asm-str">${escapeHtml(tok)}</span>`
      } else {
        html += `<span class="hl-str">${escapeHtml(tok)}</span>`
      }
    } else if (m[4] !== undefined) {
      if (lang === 'sh') {
        html += highlightCommentParams(tok)
      } else {
        keywordCount++
        html += `<span class="hl-prep">${escapeHtml(tok)}</span>`
      }
    } else if (m[5] !== undefined) {
      paramCount++
      html += `<span class="hl-param">${escapeHtml(tok)}</span>`
    } else if (m[6] !== undefined) {
      paramCount++
      html += `<span class="hl-reg">${escapeHtml(tok)}</span>`
    } else if (m[7] !== undefined) {
      html += `<span class="hl-label">${escapeHtml(tok)}</span>`
    } else if (m[8] !== undefined) {
      asmCount++
      html += `<span class="hl-prep">${escapeHtml(tok)}</span>`
    } else if (m[9] !== undefined) {
      asmCount++
      html += `<span class="hl-asm-op">${escapeHtml(tok)}</span>`
    } else if (m[10] !== undefined) {
      const low = tok.toLowerCase()
      if (ASM_DIRECTIVES.has(low)) {
        asmCount++
        html += `<span class="hl-prep">${escapeHtml(tok)}</span>`
      } else if (tok.startsWith('.L_')) {
        html += `<span class="hl-label">${escapeHtml(tok)}</span>`
      } else {
        html += escapeHtml(tok)
      }
    } else if (m[11] !== undefined) {
      paramCount++
      html += `<span class="hl-param">${escapeHtml(tok)}</span>`
    } else if (m[12] !== undefined) {
      // ARM64 immediate (#64, #4096, #0)
      const bareNum = tok.replace(/^#\s*/, '')
      if (dynParams.has(bareNum) || bareNum === '4096' || bareNum === '64') {
        paramCount++
        html += `<span class="hl-param hl-param-val">${escapeHtml(tok)}</span>`
      } else {
        html += `<span class="hl-num">${escapeHtml(tok)}</span>`
      }
    } else if (m[13] !== undefined) {
      const bareNum = tok.replace(/[uUlLfF]+$/g, '')
      if (dynParams.has(bareNum)) {
        paramCount++
        html += `<span class="hl-param hl-param-val">${escapeHtml(tok)}</span>`
      } else {
        html += `<span class="hl-num">${escapeHtml(tok)}</span>`
      }
    } else if (m[14] !== undefined) {
      const low = tok.toLowerCase()
      if (PARAM_IDENTIFIERS.has(tok) || dynParams.has(tok)) {
        paramCount++
        html += `<span class="hl-param">${escapeHtml(tok)}</span>`
      } else if (lang === 'sh' && SH_COMMANDS.has(tok)) {
        keywordCount++
        html += `<span class="hl-kw">${escapeHtml(tok)}</span>`
      } else if (PREPROC_NAMES.has(tok)) {
        keywordCount++
        html += `<span class="hl-prep">${escapeHtml(tok)}</span>`
      } else if (C_KEYWORDS.has(tok)) {
        keywordCount++
        html += `<span class="hl-kw">${escapeHtml(tok)}</span>`
      } else if (C_TYPES_AND_INTRINSICS.has(tok)) {
        keywordCount++
        html += `<span class="hl-type">${escapeHtml(tok)}</span>`
      } else if (REG_RE.test(tok)) {
        asmCount++
        html += `<span class="hl-reg">${escapeHtml(tok)}</span>`
      } else if (ASM_MNEMONICS.has(low) && (lang === 'asm' || low !== 'add')) {
        asmCount++
        html += `<span class="hl-asm-op">${escapeHtml(tok)}</span>`
      } else if (lang === 'asm' && ASM_MNEMONICS.has(low)) {
        asmCount++
        html += `<span class="hl-asm-op">${escapeHtml(tok)}</span>`
      } else {
        html += escapeHtml(tok)
      }
    } else {
      html += escapeHtml(tok)
    }

    lastIdx = m.index + tok.length
  }

  if (lastIdx < code.length) {
    html += escapeHtml(code.slice(lastIdx))
  }

  return { html, paramCount, keywordCount, asmCount }
}

export function highlightCodeToHtml(
  code: string,
  lang: 'c' | 'asm' | 'sh' = 'c',
  paramValues?: Array<string | number | null | undefined>,
): string {
  return highlightCodeWithStats(code, lang, paramValues).html
}
