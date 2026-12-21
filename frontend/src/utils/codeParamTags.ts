/**
 * C11 代码 @param 参数标签解析、默认值提取、代码模板插入与安全宏预览工具
 *
 * 支持两种零学习成本标签语法（均兼容标准 ISO C11 直接编译）：
 * 1) 内联 #define 宏标签（推荐）：
 *    #define WIN_WIDTH 8 // @param [2..32] step=2 unit="px" label="视差窗口宽度" desc="SAD 窗口水平聚合宽度"
 * 2) 独立注释标签：
 *    // @param COL_STEP enum(1,2,4,8) default=2 label="列采样步进" unit="px"
 */

export type CodeParamKind = 'int' | 'float' | 'enum'

export interface CodeParamTag {
  name: string
  kind: CodeParamKind
  defaultVal: number | string
  min?: number
  max?: number
  step?: number
  options?: Array<number | string>
  unit: string
  label: string
  desc: string
  recommended: number | string
  line: number
}

const IDENT_RE = /^[A-Za-z_][A-Za-z0-9_]{0,63}$/
const RESERVED_TYPE_WORDS = new Set([
  'int', 'float', 'double', 'enum', 'long', 'unsigned', 'size_t', 'uint8_t', 'uint32_t', 'uint64_t',
])
const SAFE_ENUM_RE = /^(?:-?\d+(?:\.\d+)?|[A-Za-z_][A-Za-z0-9_]{0,31})$/
const INLINE_DEFINE_TAG_RE =
  /^[ \t]*#[ \t]*define[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]+([^\s/]+)[ \t]*(?:\/\/|\/\*)[ \t]*@param\b([^\n*]*)/gm
const STANDALONE_TAG_RE =
  /^[ \t]*(?!#[ \t]*define\b)(?:\/\/|\/\*)[ \t]*@param[ \t]+([A-Za-z_][A-Za-z0-9_]*)\b([^\n*]*)/gm
const KV_ATTR_RE = /([A-Za-z_]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s,\]]+))/g
const BRACKET_RANGE_RE = /\[\s*(-?\d+(?:\.\d+)?)\s*(?:\.\.|~|,)\s*(-?\d+(?:\.\d+)?)\s*\]/
const ENUM_PARENS_RE = /\benum\s*\(\s*([^)]+)\s*\)/

function parseNum(raw: string | undefined | null, isFloat: boolean): number | undefined {
  if (raw === undefined || raw === null) return undefined
  const s = String(raw).trim().replace(/[uUlLfF]+$/g, '')
  if (!s) return undefined
  const v = isFloat ? Number.parseFloat(s) : Math.round(Number.parseFloat(s))
  return Number.isFinite(v) ? v : undefined
}

function parseTagTail(
  name: string,
  tail: string,
  fallbackDefault?: string,
  line = 1,
): CodeParamTag | null {
  if (!IDENT_RE.test(name) || RESERVED_TYPE_WORDS.has(name.toLowerCase())) return null

  const attrs: Record<string, string> = {}
  KV_ATTR_RE.lastIndex = 0
  let km: RegExpExecArray | null
  while ((km = KV_ATTR_RE.exec(tail)) !== null) {
    const k = km[1].toLowerCase()
    const v = km[2] ?? km[3] ?? km[4] ?? ''
    attrs[k] = v.trim()
  }

  const enumMatch = ENUM_PARENS_RE.exec(tail)
  const optionsStr = enumMatch ? enumMatch[1] : attrs.options || ''
  const firstTok = (tail.trim().split(/\s+/)[0] || '').toLowerCase()

  let kind: CodeParamKind = 'int'
  if (enumMatch || firstTok === 'enum' || optionsStr) {
    kind = 'enum'
  } else if (
    firstTok === 'float' ||
    firstTok === 'double' ||
    (attrs.default || fallbackDefault || '').includes('.') ||
    (attrs.step || '').includes('.')
  ) {
    kind = 'float'
  }

  const isFloat = kind === 'float'
  let minVal: number | undefined
  let maxVal: number | undefined
  const br = BRACKET_RANGE_RE.exec(tail)
  if (br) {
    minVal = parseNum(br[1], isFloat)
    maxVal = parseNum(br[2], isFloat)
  }
  if (attrs.min !== undefined) minVal = parseNum(attrs.min, isFloat)
  if (attrs.max !== undefined) maxVal = parseNum(attrs.max, isFloat)

  const rawDef = attrs.default ?? fallbackDefault
  const options: Array<number | string> = []
  let defaultVal: number | string = 1

  if (kind === 'enum') {
    for (const part of optionsStr.split(',')) {
      const p = part.trim()
      if (!p || !SAFE_ENUM_RE.test(p)) continue
      if (/^-?\d+(?:\.\d+)?$/.test(p)) {
        options.push(Number(p))
      } else {
        options.push(p)
      }
    }
    if (options.length === 0 && rawDef && SAFE_ENUM_RE.test(rawDef)) {
      options.push(/^-?\d+$/.test(rawDef) ? Number(rawDef) : rawDef)
    }
    defaultVal = options[0] ?? rawDef ?? 1
    if (rawDef !== undefined) {
      const cleanDef = String(rawDef).replace(/[uUlLfF]+$/g, '')
      const hit = options.find((o) => String(o) === cleanDef)
      if (hit !== undefined) defaultVal = hit
    }
  } else {
    let parsedDef = parseNum(rawDef, isFloat)
    if (parsedDef === undefined) {
      parsedDef = minVal ?? (isFloat ? 1.0 : 1)
    }
    if (minVal === undefined) {
      minVal = isFloat ? 0 : Math.max(1, Math.floor(parsedDef / 4))
    }
    if (maxVal === undefined) {
      maxVal = Math.max(minVal + (isFloat ? 10 : 16), parsedDef * 4)
    }
    if (minVal > maxVal) {
      const t = minVal
      minVal = maxVal
      maxVal = t
    }
    defaultVal = Math.min(maxVal, Math.max(minVal, parsedDef))
  }

  let stepVal = parseNum(attrs.step, isFloat)
  if (!stepVal || stepVal <= 0) stepVal = isFloat ? 0.1 : 1

  const recRaw = attrs.rec ?? attrs.recommended
  const recParsed =
    recRaw !== undefined && kind !== 'enum' ? parseNum(recRaw, isFloat) : recRaw
  const recommended = recParsed ?? defaultVal

  return {
    name,
    kind,
    defaultVal,
    min: minVal,
    max: maxVal,
    step: stepVal,
    options: kind === 'enum' ? options : undefined,
    unit: attrs.unit || '',
    label: attrs.label || name,
    desc: attrs.desc || '',
    recommended,
    line,
  }
}

export function parseCodeParamTags(cCode: string | undefined | null): CodeParamTag[] {
  if (!cCode || !cCode.includes('@param')) return []

  const items: Array<{ offset: number; tag: CodeParamTag }> = []
  const seen = new Set<string>()

  INLINE_DEFINE_TAG_RE.lastIndex = 0
  let m: RegExpExecArray | null
  while ((m = INLINE_DEFINE_TAG_RE.exec(cCode)) !== null) {
    const [, name, rawVal, tail] = m
    if (seen.has(name)) continue
    const line = cCode.slice(0, m.index).split('\n').length
    const parsed = parseTagTail(name, tail, rawVal, line)
    if (parsed) {
      seen.add(name)
      items.push({ offset: m.index, tag: parsed })
    }
  }

  STANDALONE_TAG_RE.lastIndex = 0
  while ((m = STANDALONE_TAG_RE.exec(cCode)) !== null) {
    const [, name, tail] = m
    if (seen.has(name)) continue
    const line = cCode.slice(0, m.index).split('\n').length
    const parsed = parseTagTail(name, tail, undefined, line)
    if (parsed) {
      seen.add(name)
      items.push({ offset: m.index, tag: parsed })
    }
  }

  items.sort((a, b) => a.offset - b.offset)
  return items.map((x) => x.tag)
}

export function buildDefaultTagValues(
  tags: CodeParamTag[],
  existing?: Record<string, number | string> | null,
): Record<string, number | string> {
  const out: Record<string, number | string> = {}
  for (const t of tags) {
    const cur = existing?.[t.name]
    if (cur !== undefined && cur !== null && cur !== '') {
      if (t.kind === 'enum') {
        const hit = t.options?.find((o) => String(o) === String(cur))
        out[t.name] = hit ?? t.defaultVal
      } else {
        const n = Number(cur)
        if (Number.isFinite(n)) {
          const clamped =
            t.min !== undefined && t.max !== undefined
              ? Math.min(t.max, Math.max(t.min, n))
              : n
          out[t.name] = t.kind === 'int' ? Math.round(clamped) : Number(clamped.toFixed(4))
        } else {
          out[t.name] = t.defaultVal
        }
      }
    } else {
      out[t.name] = t.defaultVal
    }
  }
  return out
}

export function applyTagValuesToCCode(
  cCode: string,
  values?: Record<string, number | string> | null,
): string {
  if (!cCode) return ''
  const tags = parseCodeParamTags(cCode)
  if (tags.length === 0) return cCode
  const merged = buildDefaultTagValues(tags, values)

  const replaced = new Set<string>()
  let updated = cCode.replace(
    /^([ \t]*#[ \t]*define[ \t]+)([A-Za-z_][A-Za-z0-9_]*)([ \t]+)([^\s/]+)([^\n]*)$/gm,
    (full, pre, name, sp, _oldVal, rest) => {
      if (Object.prototype.hasOwnProperty.call(merged, name)) {
        replaced.add(name)
        return `${pre}${name}${sp}${merged[name]}${rest}`
      }
      return full
    },
  )

  const prepends: string[] = []
  for (const t of tags) {
    if (!replaced.has(t.name)) {
      prepends.push(`#define ${t.name} ${merged[t.name]}`)
    }
  }
  if (prepends.length > 0) {
    updated = prepends.join('\n') + '\n' + updated
  }
  return updated
}

export const TAG_SNIPPET_PRESETS: Array<{
  key: string
  btnLabel: string
  tip: string
  line: string
}> = [
  {
    key: 'tile_dim',
    btnLabel: '+ 分块/窗口标签',
    tip: '插入循环分块或窗口大小 @param 宏标签，保存后自动生成参数输入框',
    line: '#define TILE_DIM 32 // @param [8..128] step=8 unit="elems" label="循环分块粒度" desc="调节 L1/LLC 局部性复用窗口尺寸"',
  },
  {
    key: 'stride_step',
    btnLabel: '+ 步长枚举标签',
    tip: '插入离散可选步长 @param 枚举标签，保存后自动生成下拉选择框',
    line: '#define ACCESS_STRIDE 64 // @param enum(64,128,256,1024,4096) default=64 unit="B" label="访存跳跃步长" desc="64B 连续缓存行 vs 4096B 跨页访问"',
  },
  {
    key: 'unroll_burst',
    btnLabel: '+ 突发/倍数标签',
    tip: '插入内层访存突发次数 @param 整数范围标签，控制循环展开与计算访存比',
    line: '#define BURST_REPS 4 // @param [1..16] step=1 unit="x" label="内层访存倍数" desc="控制每轮迭代对同一数据块的重复访问次数 δ_x"',
  },
]
