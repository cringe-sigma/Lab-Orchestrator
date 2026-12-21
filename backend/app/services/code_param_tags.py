"""C11 源码 @param 结构化参数标签解析与安全宏注入工具

支持在 C 基准程序库与自定义干扰原语源码中通过注释标签声明可调参数，实现程序库免改框架的灵活复用：
1) 独立注释声明：
   // @param WIN_WIDTH int [4..16] default=8 step=2 unit="px" label="视差窗口宽度" desc="SAD 邻域水平聚合宽度"
   // @param ACCESS_STEP enum(1,2,4,8) default=2 label="列采样步幅"
2) 内联 #define 宏注释声明（原生兼容标准 gcc 直接编译）：
   #define MAT_DIM 96 // @param [32..160] step=16 label="矩阵阶数 N" unit="elems"
"""
from __future__ import annotations

import re
from typing import Any

IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
SAFE_NUM_RE = re.compile(r"^-?(?:\d+(?:\.\d+)?)(?:[uUlLfF]{0,3})$")
SAFE_ENUM_VAL_RE = re.compile(r"^(?:-?\d+(?:\.\d+)?|[A-Za-z_][A-Za-z0-9_]{0,31})$")

RESERVED_TAG_TYPE_WORDS = {"int", "float", "double", "enum", "long", "unsigned", "size_t", "uint8_t", "uint32_t", "uint64_t"}

# 匹配形如: #define NAME VALUE // @param ... 或 /* @param ... */
INLINE_DEFINE_TAG_RE = re.compile(
    r"^[ \t]*#[ \t]*define[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]+([^\s/]+)[ \t]*(?://|/\*)[ \t]*@param\b([^\n*]*)",
    re.MULTILINE,
)

# 匹配非 #define 行上的独立注释标签: // @param NAME [type] ... 或 /* @param NAME [type] ... */
STANDALONE_TAG_RE = re.compile(
    r"^[ \t]*(?!#[ \t]*define\b)(?://|/\*)[ \t]*@param[ \t]+([A-Za-z_][A-Za-z0-9_]*)\b([^\n*]*)",
    re.MULTILINE,
)

KV_ATTR_RE = re.compile(r'([A-Za-z_]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s,\]]+))')
BRACKET_RANGE_RE = re.compile(r"\[\s*(-?\d+(?:\.\d+)?)\s*(?:\.\.|~|,)\s*(-?\d+(?:\.\d+)?)\s*\]")
ENUM_PARENS_RE = re.compile(r"\benum\s*\(\s*([^)]+)\s*\)")


def _parse_num(raw: str | None, is_float: bool) -> int | float | None:
    if raw is None:
        return None
    s = str(raw).strip().rstrip("uUlLfF")
    if not s:
        return None
    try:
        return float(s) if is_float else int(float(s))
    except ValueError:
        return None


def _parse_tag_tail(
    name: str,
    tail: str,
    fallback_default: str | None = None,
    line_no: int = 1,
) -> dict[str, Any] | None:
    if not IDENT_RE.match(name) or name.lower() in RESERVED_TAG_TYPE_WORDS:
        return None

    attrs: dict[str, str] = {}
    for m in KV_ATTR_RE.finditer(tail):
        key = m.group(1).lower()
        val = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else m.group(4) or "")
        attrs[key] = val.strip()

    enum_match = ENUM_PARENS_RE.search(tail)
    options_str = enum_match.group(1) if enum_match else attrs.get("options", "")

    # 推断类型: int | float | enum
    tokens = tail.strip().split()
    first_tok = tokens[0].lower() if tokens else ""
    if enum_match or first_tok == "enum" or options_str:
        kind = "enum"
    elif first_tok in ("float", "double") or "." in (attrs.get("default", "") or fallback_default or "") or "." in attrs.get("step", ""):
        kind = "float"
    else:
        kind = "int"

    is_float = kind == "float"
    min_val: int | float | None = None
    max_val: int | float | None = None
    br = BRACKET_RANGE_RE.search(tail)
    if br:
        min_val = _parse_num(br.group(1), is_float)
        max_val = _parse_num(br.group(2), is_float)
    if "min" in attrs:
        min_val = _parse_num(attrs["min"], is_float)
    if "max" in attrs:
        max_val = _parse_num(attrs["max"], is_float)

    raw_def = attrs.get("default", fallback_default)
    options: list[int | float | str] = []
    if kind == "enum":
        for part in options_str.split(","):
            p = part.strip()
            if not p or not SAFE_ENUM_VAL_RE.match(p):
                continue
            num_try = _parse_num(p, "." in p)
            options.append(num_try if num_try is not None and re.match(r"^-?\d+(?:\.\d+)?$", p) else p)
        if not options and raw_def and SAFE_ENUM_VAL_RE.match(str(raw_def)):
            options = [raw_def]
        default_val: Any = options[0] if options else (raw_def or 1)
        if raw_def is not None:
            for opt in options:
                if str(opt) == str(raw_def).rstrip("uUlLfF"):
                    default_val = opt
                    break
    else:
        parsed_def = _parse_num(raw_def, is_float)
        if parsed_def is None:
            parsed_def = min_val if min_val is not None else (1.0 if is_float else 1)
        if min_val is None:
            min_val = 0.0 if is_float else max(1, int(parsed_def) // 4)
        if max_val is None:
            max_val = max(min_val + (10.0 if is_float else 16), parsed_def * 4)
        if min_val > max_val:
            min_val, max_val = max_val, min_val
        default_val = max(min_val, min(max_val, parsed_def))

    step_val = _parse_num(attrs.get("step"), is_float)
    if step_val is None or step_val <= 0:
        step_val = 0.1 if is_float else 1

    rec_raw = attrs.get("rec") or attrs.get("recommended")
    rec_val = _parse_num(rec_raw, is_float) if (rec_raw and kind != "enum") else (rec_raw or default_val)

    return {
        "name": name,
        "kind": kind,
        "default": default_val,
        "min": min_val,
        "max": max_val,
        "step": step_val,
        "options": options,
        "unit": attrs.get("unit", ""),
        "label": attrs.get("label", name),
        "desc": attrs.get("desc", ""),
        "recommended": rec_val if rec_val is not None else default_val,
        "line": line_no,
    }


def parse_code_param_tags(c_code: str) -> list[dict[str, Any]]:
    """从 C 代码片段中提取所有 @param 参数标签元数据（保持源码声明顺序与唯一性）"""
    if not c_code or "@param" not in c_code:
        return []

    found_by_line: list[tuple[int, dict[str, Any]]] = []
    seen: set[str] = set()

    for m in INLINE_DEFINE_TAG_RE.finditer(c_code):
        name, raw_val, tail = m.group(1), m.group(2), m.group(3)
        if name in seen:
            continue
        line_no = c_code.count("\n", 0, m.start()) + 1
        parsed = _parse_tag_tail(name, tail, fallback_default=raw_val, line_no=line_no)
        if parsed:
            seen.add(name)
            found_by_line.append((m.start(), parsed))

    for m in STANDALONE_TAG_RE.finditer(c_code):
        name, tail = m.group(1), m.group(2)
        if name in seen:
            continue
        line_no = c_code.count("\n", 0, m.start()) + 1
        parsed = _parse_tag_tail(name, tail, fallback_default=None, line_no=line_no)
        if parsed:
            seen.add(name)
            found_by_line.append((m.start(), parsed))

    found_by_line.sort(key=lambda x: x[0])
    return [item for _, item in found_by_line]


def sanitize_tag_macro_value(tag_meta: dict[str, Any] | None, raw_value: Any) -> str | None:
    """校验并格式化注入到 C 预处理宏 #define 中的参数字面量，杜绝任何非法注入字符"""
    if raw_value is None:
        return None
    s = str(raw_value).strip()
    if not s:
        return None

    if tag_meta:
        kind = tag_meta.get("kind", "int")
        if kind == "enum":
            opts = [str(o) for o in (tag_meta.get("options") or [])]
            if opts and s not in opts:
                return str(tag_meta["default"])
            return s if SAFE_ENUM_VAL_RE.match(s) else None
        is_float = kind == "float"
        num = _parse_num(s, is_float)
        if num is None:
            return str(tag_meta["default"])
        lo = tag_meta.get("min")
        hi = tag_meta.get("max")
        if lo is not None and num < lo:
            num = lo
        if hi is not None and num > hi:
            num = hi
        return f"{float(num):.6g}" if is_float else str(int(round(num)))

    # 未在标签列表中显式找到时，仅允许纯数字或安全标识符常量
    if SAFE_NUM_RE.match(s) or SAFE_ENUM_VAL_RE.match(s):
        return s
    return None


def inject_tag_params_into_c_body(c_body: str, overrides: dict[str, Any] | None = None) -> str:
    """将用户配置的 @param 标签参数作为作用域宏包裹注入 C 代码块，并在块尾自动 #undef 防止跨函数污染"""
    body = (c_body or "").strip()
    if not body:
        return body

    tags = parse_code_param_tags(body)
    tag_map = {t["name"]: t for t in tags}
    ov = overrides or {}

    all_defines = list(
        dict.fromkeys(
            re.findall(
                r"^[ \t]*#[ \t]*define[ \t]+([A-Za-z_][A-Za-z0-9_]*)\b",
                body,
                flags=re.MULTILINE,
            )
        )
    )

    if not tags and not ov:
        if not all_defines:
            return body
        undef_tail = "\n        ".join(f"#undef {m_name}" for m_name in all_defines)
        return body + "\n        /* [MACRO-SCOPE-END] */\n        " + undef_tail

    # 若源码中使用了内联 `#define NAME DEFAULT // @param ...`，把该行替换为受覆盖值或 #ifndef 保护，避免宏重定义告警
    effective_vals: dict[str, str] = {}
    for t in tags:
        name = t["name"]
        raw_v = ov.get(name, t["default"])
        safe_v = sanitize_tag_macro_value(t, raw_v)
        if safe_v is not None:
            effective_vals[name] = safe_v

    for k, raw_v in ov.items():
        if k not in effective_vals and IDENT_RE.match(str(k)):
            safe_v = sanitize_tag_macro_value(tag_map.get(k), raw_v)
            if safe_v is not None:
                effective_vals[str(k)] = safe_v

    if not effective_vals:
        if not all_defines:
            return body
        undef_tail = "\n        ".join(f"#undef {m_name}" for m_name in all_defines)
        return body + "\n        /* [MACRO-SCOPE-END] */\n        " + undef_tail

    # 将源码内已有的 `#define NAME OLD_VAL ...` 原地更新为新值，避免编译器 redefined 警告
    replaced_in_place: set[str] = set()

    def _replace_define(match: re.Match[str]) -> str:
        m_name = match.group(1)
        if m_name in effective_vals:
            replaced_in_place.add(m_name)
            prefix = match.group(0)
            old_val = match.group(2)
            # 仅替换宏名后的第一个值 token
            idx = prefix.find(old_val, match.start(2) - match.start(0))
            if idx != -1:
                return prefix[:idx] + effective_vals[m_name] + prefix[idx + len(old_val):]
        return match.group(0)

    updated_body = re.sub(
        r"^[ \t]*#[ \t]*define[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]+([^\s/]+)[^\n]*",
        _replace_define,
        body,
        flags=re.MULTILINE,
    )

    header_lines = ["/* [TAG-PARAMS] 代码 @param 标签动态参数宏绑定 */"]
    footer_lines = ["/* [TAG-PARAMS-END] 释放局部宏作用域 */"]
    seen_undefs: set[str] = set()
    for name, val in effective_vals.items():
        if name not in replaced_in_place:
            header_lines.append(f"#undef {name}")
            header_lines.append(f"#define {name} {val}")
        footer_lines.append(f"#undef {name}")
        seen_undefs.add(name)
    for m_name in all_defines:
        if m_name not in seen_undefs:
            footer_lines.append(f"#undef {m_name}")
            seen_undefs.add(m_name)

    return "\n        ".join(header_lines) + "\n        " + updated_body + "\n        " + "\n        ".join(footer_lines)
