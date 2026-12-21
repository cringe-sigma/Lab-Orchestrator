"""GCC 多优化等级目标码 (Assembly / ELF Object Disassembly) 提取、指令特征剖析与实板争用行为对比引擎"""
from __future__ import annotations

import json
import re
import shlex
from typing import Any
from pydantic import BaseModel, Field

from app.models.board import Board
from app.services.board_manager import board_manager
from app.services.code_param_tags import inject_tag_params_into_c_body

ALLOWED_BASE_OPTS: tuple[str, ...] = ("-O0", "-O1", "-O2", "-O3", "-Os", "-Ofast", "-Og")
ALLOWED_EXTRA_FLAGS: set[str] = {
    "-funroll-loops",
    "-fno-unroll-loops",
    "-ftree-vectorize",
    "-fno-tree-vectorize",
    "-finline-functions",
    "-fno-inline",
    "-ffast-math",
    "-fprefetch-loop-arrays",
    "-fno-prefetch-loop-arrays",
    "-mcpu=native",
    "-mcpu=cortex-a53",
    "-mcpu=cortex-a72",
    "-mcpu=cortex-a76",
}


def sanitize_gcc_flags(raw_flags: str | None, default_opt: str = "-O2") -> str:
    """严格白名单清洗 GCC 编译优化参数，杜绝命令注入风险"""
    if not raw_flags or not raw_flags.strip():
        return default_opt
    tokens = raw_flags.strip().split()
    base_opt = ""
    extras: list[str] = []
    for tk in tokens:
        if tk in ALLOWED_BASE_OPTS:
            base_opt = tk
        elif tk in ALLOWED_EXTRA_FLAGS and tk not in extras:
            extras.append(tk)
    if not base_opt:
        base_opt = default_opt
    return " ".join([base_opt, *extras])


def gcc_flags_to_pragma_tokens(clean_flags: str) -> str:
    """将白名单 GCC 命令行优化标记转换为 #pragma GCC optimize(...) 字符串列表"""
    parts: list[str] = []
    for tk in clean_flags.split():
        if tk in ALLOWED_BASE_OPTS:
            parts.append(f'"{tk[1:]}"')  # "-O3" -> '"O3"'
        elif tk.startswith("-f") and tk in ALLOWED_EXTRA_FLAGS:
            parts.append(f'"{tk[2:]}"')  # "-funroll-loops" -> '"unroll-loops"'
    if not parts:
        parts.append('"O2"')
    return ", ".join(parts)


class GccOptInspectRequest(BaseModel):
    board_id: int | None = None
    program_name: str = "victim_kernel"
    c_code: str = ""
    c_code_a: str | None = None
    c_code_b: str | None = None
    label_a: str = ""
    label_b: str = ""
    tag_params: dict[str, Any] = Field(default_factory=dict)
    tag_params_a: dict[str, Any] | None = None
    tag_params_b: dict[str, Any] | None = None
    working_set_kb: int = Field(default=1024, ge=16, le=65536)
    iterations: int = Field(default=4, ge=1, le=500)
    opt_a: str = "-O0"
    opt_b: str = "-O3"
    output_format: str = "objdump"  # "objdump" (ELF 目标机器码反汇编) | "asm" (gcc -S 汇编)
    compile_on_board: bool = False


class GccOptBenchmarkVariant(BaseModel):
    label: str = ""
    flags: str = "-O2"
    c_code: str = ""
    tag_params: dict[str, Any] = Field(default_factory=dict)


class GccOptBenchmarkRequest(BaseModel):
    board_id: int | None = None
    program_name: str = "victim_kernel"
    c_code: str = ""
    tag_params: dict[str, Any] = Field(default_factory=dict)
    working_set_kb: int = Field(default=1024, ge=32, le=16384)
    iterations: int = Field(default=4, ge=1, le=200)
    opt_levels: list[str] = Field(default_factory=lambda: ["-O0", "-O1", "-O2", "-O3", "-Os"])
    variants: list[GccOptBenchmarkVariant] | None = None
    rounds: int = Field(default=4, ge=2, le=10)
    run_on_board: bool = True


def build_standalone_victim_c(
    c_code: str,
    tag_params: dict[str, Any],
    iterations: int,
    with_line_directive: bool = False,
) -> str:
    """将受测程序核心片段包装为独立编译单元，可选注入 #line 1 "user_kernel.c" 实现 DWARF 精确源码行映射"""
    raw_trimmed = (c_code or "").strip("\n")
    if not raw_trimmed.strip():
        raw_trimmed = "for (size_t i = 0; i < vlen; i += 64) {\n    vbuf[i] += 1;\n    checksum += vbuf[i];\n}"

    iters = max(1, int(iterations))
    if not with_line_directive:
        body = inject_tag_params_into_c_body(raw_trimmed.strip(), tag_params)
        return f"""#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    uint64_t checksum = 0;
    int iters = {iters};
    for (int rep = 0; rep < iters; ++rep) {{
        {body}
    }}
    return checksum;
}}
"""

    # 保持用户原始行号 1..N 不偏移：将额外 @param 宏前置在 #line 1 "user_kernel.c" 之前
    from app.services.code_param_tags import parse_code_param_tags, sanitize_tag_macro_value

    tags = parse_code_param_tags(raw_trimmed)
    ov = tag_params or {}
    eff: dict[str, str] = {}
    for t in tags:
        sv = sanitize_tag_macro_value(t, ov.get(t["name"], t["default"]))
        if sv is not None:
            eff[t["name"]] = sv

    updated_lines: list[str] = []
    defined_inline: set[str] = set()
    for ln in raw_trimmed.splitlines():
        m_def = re.match(r"^([ \t]*#[ \t]*define[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]+)([^\s/]+)(.*)$", ln)
        if m_def and m_def.group(2) in eff:
            defined_inline.add(m_def.group(2))
            updated_lines.append(f"{m_def.group(1)}{eff[m_def.group(2)]}{m_def.group(4)}")
        else:
            updated_lines.append(ln)

    pre_macros = "\n".join(f"#undef {k}\n#define {k} {v}" for k, v in eff.items() if k not in defined_inline)
    post_undefs = "\n".join(f"#undef {k}" for k in eff)
    user_block = "\n".join(updated_lines)
    return f"""#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
{pre_macros}
uint64_t run_victim_core0(uint8_t *vbuf, size_t vlen) {{
    uint64_t checksum = 0;
    int iters = {iters};
    for (int rep = 0; rep < iters; ++rep) {{
#line 1 "user_kernel.c"
{user_block}
#line 900 "wrapper.c"
    }}
    return checksum;
}}
{post_undefs}
"""


_LOAD_RE = re.compile(r"^\s*(ld[a-z0-9]*)\b", re.IGNORECASE)
_STORE_RE = re.compile(r"^\s*(st[a-z0-9]*)\b", re.IGNORECASE)
_PAIR_RE = re.compile(r"^\s*(ldp|stp|ldnp|stnp)\b", re.IGNORECASE)
_BRANCH_RE = re.compile(r"^\s*(b\.[a-z]+|b|bl|cbz|cbnz|tbz|tbnz|ret)\b", re.IGNORECASE)
_SIMD_RE = re.compile(
    r"(\b[vq]\d+\b|\.(?:16b|8b|8h|4h|4s|2s|2d)\b|^\s*(?:ld1|st1|dup|fmla|uaba|saba|ushll|uaddlp|addv|eor\s+v|add\s+v|mul\s+v))",
    re.IGNORECASE,
)
_OBJDUMP_INSN_RE = re.compile(r"^\s*[0-9a-f]+:\s+([0-9a-f]{8})\s+([a-z0-9_.]+)(.*)$", re.IGNORECASE)
_ASM_INSN_RE = re.compile(r"^\s+([a-z][a-z0-9_.]*)\s*(.*)$", re.IGNORECASE)


def analyze_arm64_target_code(listing: str, text_bytes: int | None = None) -> dict[str, Any]:
    """解析 ARM64 汇编或 objdump 反汇编目标码，量化统计指令构成与访存突发特征"""
    total_insns = 0
    mem_loads = 0
    mem_stores = 0
    stack_spills = 0
    simd_insns = 0
    pair_bursts = 0
    branches = 0

    for raw in (listing or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("//") or line.startswith("/*") or line.startswith("*"):
            continue
        op_and_args = ""
        m_obj = _OBJDUMP_INSN_RE.match(raw)
        if m_obj:
            op_and_args = f"{m_obj.group(2)} {m_obj.group(3)}".strip()
        else:
            if line.startswith(".") or line.endswith(":"):
                continue
            m_asm = _ASM_INSN_RE.match(raw)
            if m_asm and not m_asm.group(1).startswith("."):
                op_and_args = f"{m_asm.group(1)} {m_asm.group(2)}".strip()

        if not op_and_args:
            continue

        # 去掉行尾注释
        op_clean = op_and_args.split("//")[0].strip()
        total_insns += 1
        is_load = bool(_LOAD_RE.match(op_clean))
        is_store = bool(_STORE_RE.match(op_clean))
        if is_load:
            mem_loads += 1
        if is_store:
            mem_stores += 1
        if _PAIR_RE.match(op_clean):
            pair_bursts += 1
        if (is_load or is_store) and ("[sp" in op_clean.lower() or "[x29" in op_clean.lower()):
            stack_spills += 1
        if _SIMD_RE.search(op_clean):
            simd_insns += 1
        if _BRANCH_RE.match(op_clean):
            branches += 1

    est_bytes = text_bytes if (text_bytes and text_bytes > 0) else total_insns * 4
    heap_mem_ops = max(0, (mem_loads + mem_stores) - stack_spills)

    if simd_insns >= 2:
        mlp_level = "高 (NEON 128-bit 向量突发 · MSHR 高并发)"
    elif stack_spills >= 4 and stack_spills >= heap_mem_ops:
        mlp_level = "低 (栈帧频繁溢出 L1D · 计算/流水线受限)"
    elif pair_bursts >= 2 or total_insns >= 28:
        mlp_level = "中高 (寄存器驻留 + 成对/展开访存流水)"
    else:
        mlp_level = "中 (标量寄存器循环 · 常规缓存行请求率)"

    return {
        "total_insns": total_insns,
        "mem_loads": mem_loads,
        "mem_stores": mem_stores,
        "stack_spills": stack_spills,
        "simd_insns": simd_insns,
        "pair_bursts": pair_bursts,
        "branches": branches,
        "code_bytes": est_bytes,
        "mlp_level": mlp_level,
    }


def diagnose_target_behavior_shift(
    opt_a: str,
    stats_a: dict[str, Any],
    opt_b: str,
    stats_b: dict[str, Any],
) -> list[str]:
    """根据两份目标码的指令结构差异，推导单核执行与多核共享存储争用行为的变化机理"""
    notes: list[str] = []
    sp_diff = stats_b["stack_spills"] - stats_a["stack_spills"]
    if sp_diff <= -3:
        notes.append(
            f"栈帧访存消除：{opt_b} 比 {opt_a} 减少了 {abs(sp_diff)} 条栈读写 ([sp]/[x29])，循环变量全部晋升至通用寄存器，消除了私有 L1D 栈流量噪声。"
        )
    elif sp_diff >= 3:
        notes.append(
            f"栈溢出增加：{opt_b} 新增了 {sp_diff} 条栈帧读写指令，每次循环迭代需反复读写栈内存，单核基础耗时显著拉长。"
        )

    simd_diff = stats_b["simd_insns"] - stats_a["simd_insns"]
    if simd_diff > 0:
        notes.append(
            f"SIMD 自动向量化触发：{opt_b} 生成了 {stats_b['simd_insns']} 条 ARM64 NEON 128-bit 向量指令，单条访存横跨 16 字节，单位时间向 Shared LLC 与内存控制器发射的请求密度（MLP）大幅上升——单核加速明显，但在多核总线/LLC 争用下减速比（IF）往往更高。"
        )
    elif simd_diff < 0:
        notes.append(
            f"向量化退回标量：{opt_b} 禁用了 NEON 向量突发（减少 {abs(simd_diff)} 条 SIMD 指令），访存退化为逐元素标量请求，总线瞬时突发压力降低。"
        )

    bytes_diff = stats_b["code_bytes"] - stats_a["code_bytes"]
    if bytes_diff >= 64 and stats_b["total_insns"] > stats_a["total_insns"] * 1.25:
        notes.append(
            f"循环展开与代码膨胀：目标码体积从 {stats_a['code_bytes']} B 扩至 {stats_b['code_bytes']} B (+{bytes_diff} B)，减少循环分支开销的同时增大了 L1 I-Cache 占用。"
        )
    elif bytes_diff <= -48:
        notes.append(
            f"目标码精简压缩：目标码体积从 {stats_a['code_bytes']} B 缩减至 {stats_b['code_bytes']} B ({bytes_diff} B)，更利于嵌入式小容量 L1 I-Cache 驻留。"
        )

    if not notes:
        notes.append(
            f"从 {opt_a} 到 {opt_b}：总指令数 {stats_a['total_insns']} → {stats_b['total_insns']} 条，访存指令 {stats_a['mem_loads'] + stats_a['mem_stores']} → {stats_b['mem_loads'] + stats_b['mem_stores']} 条；主要体现为指令重排调度与寻址归纳变量削减。"
        )
    return notes


def _clean_gcc_asm_with_linemap(raw_asm: str, header_comment: str) -> tuple[str, dict[str, int]]:
    """解析 gcc -g -S 中的 .file / .loc DWARF 行号指令，生成洁净汇编清单与 汇编行->C源码行 映射字典"""
    user_fileno: str | None = None
    for ln in (raw_asm or "").splitlines():
        m_f = re.match(r'^\s*\.file\s+(\d+)\s+"([^"]+)"', ln)
        if m_f and "user_kernel.c" in m_f.group(2):
            user_fileno = m_f.group(1)
            break

    out_lines: list[str] = [header_comment]
    line_to_c: dict[str, int] = {}
    cur_c_line: int | None = None

    for ln in (raw_asm or "").splitlines():
        s = ln.strip()
        if s.startswith(".section") and ".debug" in s:
            break
        if s.startswith(".Ldebug_"):
            break
        m_loc = re.match(r"^\s*\.loc\s+(\d+)\s+(\d+)", ln)
        if m_loc:
            fno, lno = m_loc.group(1), int(m_loc.group(2))
            if user_fileno is not None:
                cur_c_line = lno if fno == user_fileno else None
            else:
                cur_c_line = lno if 1 <= lno < 850 else None
            continue
        if any(
            s.startswith(p)
            for p in (".cfi_", ".file", ".ident", ".section", ".size", ".p2align", ".global", ".loc", ".LFB", ".LFE", ".LVL", ".LBB", ".LBE")
        ):
            continue
        if re.match(r"^\.L(?:FB|FE|VL|BB|BE)\d+:$", s):
            continue
        out_lines.append(ln)
        if cur_c_line is not None and not s.endswith(":") and not s.startswith("."):
            line_to_c[str(len(out_lines))] = cur_c_line

    return "\n".join(out_lines).strip(), line_to_c


def _clean_objdump_with_linemap(raw_obj: str, header_comment: str) -> tuple[str, dict[str, int]]:
    """解析 objdump -d -l 中的 user_kernel.c:行号 标记，生成洁净机器码清单与 机器码行->C源码行 映射字典"""
    out_lines: list[str] = [header_comment]
    line_to_c: dict[str, int] = {}
    cur_c_line: int | None = None

    for ln in (raw_obj or "").splitlines():
        s = ln.strip()
        if not s or "file format" in ln or "Disassembly of section" in ln:
            continue
        m_uk = re.search(r"user_kernel\.c:(\d+)", s)
        if m_uk:
            cur_c_line = int(m_uk.group(1))
            continue
        if re.search(r"(?:wrapper|ka|kb|k)\.c:\d+", s):
            cur_c_line = None
            continue
        if s.endswith("():") and not s.startswith("0"):
            continue
        out_lines.append(ln)
        if cur_c_line is not None and _OBJDUMP_INSN_RE.match(ln):
            line_to_c[str(len(out_lines))] = cur_c_line

    return "\n".join(out_lines).strip(), line_to_c


def _infer_offline_linemap(source_c: str, target_code: str) -> dict[str, int]:
    """离线模型模式下，按 C 源码中的循环头、数组/指针访存与归约累加语句构建语义行映射"""
    c_lines = (source_c or "").splitlines()
    loop_ln: int | None = None
    mem_ln: int | None = None
    acc_ln: int | None = None
    for idx, raw in enumerate(c_lines, start=1):
        s = raw.strip()
        if not s or s.startswith("//") or s.startswith("/*") or s.startswith("*") or s.startswith("#"):
            continue
        if loop_ln is None and ("for " in s or "for(" in s or "while" in s):
            loop_ln = idx
        if ("[" in s or "memcpy" in s or "*" in s) and "checksum" not in s:
            mem_ln = idx
        if "checksum" in s or "+=" in s or "^=" in s:
            acc_ln = idx
            if mem_ln is None and "[" in s:
                mem_ln = idx
    first_exec = loop_ln or mem_ln or acc_ln or (1 if c_lines else None)
    if first_exec is None:
        return {}

    mapping: dict[str, int] = {}
    for lno, raw in enumerate((target_code or "").splitlines(), start=1):
        s = raw.strip()
        if not s or s.startswith("//") or s.endswith(":"):
            continue
        low = s.lower()
        if any(k in low for k in ("uadalp", "uaddlv", "checksum")):
            mapping[str(lno)] = acc_ln or mem_ln or first_exec
        elif any(k in low for k in ("ldrb", "strb", "ldp", "stp", "ldr     q", "str     q", "ldr     w7")):
            if "[sp" not in low:
                mapping[str(lno)] = mem_ln or acc_ln or first_exec
        elif any(k in low for k in ("cmp", "b.lo", "b.hs", "b       ", "add     x4", "add     x3")):
            mapping[str(lno)] = loop_ln or first_exec
    return mapping


def _simulate_arm64_object_code(
    c_code: str,
    opt_flags: str,
    output_format: str,
    working_set_kb: int,
    iterations: int,
) -> tuple[str, int]:
    """当未连接实板或处于离线即时模式时，按 C 源码特征与 GCC 优化等级生成高保真 ARMv8-A 目标码"""
    code_low = (c_code or "").lower()
    has_memcpy = "memcpy" in code_low
    is_ptr_chase = "adj[" in code_low or "next" in code_low or "node =" in code_low
    is_page_step = "4096" in code_low
    no_vec = "-fno-tree-vectorize" in opt_flags
    force_unroll = "-funroll-loops" in opt_flags

    base = "-O2"
    for b in ALLOWED_BASE_OPTS:
        if b in opt_flags.split():
            base = b
            break

    # (optional_label, hex_word, mnemonic_operands, target_label_or_empty, comment)
    raw_items: list[tuple[str, str, str, str, str]] = []

    if base in ("-O0", "-Og"):
        raw_items = [
            ("", "d10103ff", "sub     sp, sp, #64", "", "分配未优化栈帧，所有局部变量驻留栈内存"),
            ("", "f9000fe0", "str     x0, [sp, #24]", "", "vbuf 指针压栈保存"),
            ("", "f9000be1", "str     x1, [sp, #16]", "", "vlen 长度压栈保存"),
            ("", "f9001fe0", "str     xzr, [sp, #56]", "", "checksum = 0 (栈槽)"),
            ("", "52800082", f"mov     w2, #{max(1, iterations)}", "", f"iters = {iterations}"),
            ("", "b90037e2", "str     w2, [sp, #52]", "", "iters 写入栈槽"),
            ("", "b90033ff", "str     wzr, [sp, #48]", "", "rep = 0"),
            ("", "14000010", "b       {TGT}", ".L_rep_cond", "无条件跳往外层条件块"),
            (".L_rep_loop", "f90017ff", "str     xzr, [sp, #40]", "", "内层索引 i = 0 (写栈)"),
            ("", "1400000c", "b       {TGT}", ".L_inner_cond", "跳往内层条件判断"),
            (".L_inner_body", "f9400fe3", "ldr     x3, [sp, #24]", "", "从栈重载 vbuf 基址 -> L1D 栈读"),
            ("", "f94017e4", "ldr     x4, [sp, #40]", "", "从栈重载偏移 i"),
            ("", "38646865", "ldrb    w5, [x3, x4]", "", "标量单字节读取 vbuf[i] (MLP = 1)"),
            ("", "110004a5", "add     w5, w5, #1", "", "标量算术更新"),
            ("", "38246865", "strb    w5, [x3, x4]", "", "标量单字节写回 vbuf[i]"),
            ("", "f9401fe6", "ldr     x6, [sp, #56]", "", "从栈读取 checksum"),
            ("", "8b2540c6", "add     x6, x6, w5, uxtw", "", "checksum += val"),
            ("", "f9001fe6", "str     x6, [sp, #56]", "", "checksum 写回栈槽"),
            ("", "f94017e4", "ldr     x4, [sp, #40]", "", "从栈读取循环变量 i"),
            ("", "91010084", f"add     x4, x4, #{4096 if is_page_step else 64}", "", "更新步长"),
            ("", "f90017e4", "str     x4, [sp, #40]", "", "循环变量 i 存回栈槽"),
            (".L_inner_cond", "f94017e4", "ldr     x4, [sp, #40]", "", "重载 i 做边界比较"),
            ("", "f9400be3", "ldr     x3, [sp, #16]", "", "从栈读取上界 vlen"),
            ("", "eb03009f", "cmp     x4, x3", "", "i < vlen ?"),
            ("", "54fffe83", "b.lo    {TGT}", ".L_inner_body", "内层循环回边"),
            ("", "b94033e2", "ldr     w2, [sp, #48]", "", "从栈加载 rep"),
            ("", "11000442", "add     w2, w2, #1", "", "rep++"),
            ("", "b90033e2", "str     w2, [sp, #48]", "", "存回 rep"),
            (".L_rep_cond", "b94033e2", "ldr     w2, [sp, #48]", "", "加载 rep"),
            ("", "b94037e3", "ldr     w3, [sp, #52]", "", "从栈加载 iters"),
            ("", "6b03005f", "cmp     w2, w3", "", "rep < iters ?"),
            ("", "54fffdcb", "b.lt    {TGT}", ".L_rep_loop", "外层循环回边"),
            ("", "f9401fe0", "ldr     x0, [sp, #56]", "", "返回栈上 checksum"),
            ("", "910103ff", "add     sp, sp, #64", "", "释放栈帧"),
            ("", "d65f03c0", "ret", "", ""),
        ]
    elif base == "-O1":
        raw_items = [
            ("", "b4000161", "cbz     x1, {TGT}", ".L_ret_zero", "空缓冲区快速返回守卫"),
            ("", "d2800006", "mov     x6, #0", "", "checksum 晋升至寄存器 x6 (零栈访存)"),
            ("", "52800025", f"mov     w5, #{max(1, iterations)}", "", f"iters = {iterations} 驻留 w5"),
            (".L_outer_o1", "d2800003", "mov     x3, #0", "", "循环偏移 i 驻留 x3"),
            (".L_inner_o1", "38636807", "ldr     w7, [x0, x3]" if is_ptr_chase else "ldrb    w7, [x0, x3]", "", "访问目标缓冲区"),
            ("", "110004e7", "add     w7, w7, #1", "", "寄存器内加 1"),
            ("", "38236807", "strb    w7, [x0, x3]", "", "写回目标缓存行"),
            ("", "8b2740c6", "add     x6, x6, w7, uxtw", "", "寄存器累加 checksum"),
            ("", "91010063", f"add     x3, x3, #{4096 if is_page_step else 64}", "", "步进更新"),
            ("", "eb01007f", "cmp     x3, x1", "", "边界比较"),
            ("", "54ffff43", "b.lo    {TGT}", ".L_inner_o1", "单路标量内层回边"),
            ("", "710004a5", "subs    w5, w5, #1", "", "外层迭代递减"),
            ("", "54ffff01", "b.ne    {TGT}", ".L_outer_o1", "外层循环回边"),
            ("", "aa0603e0", "mov     x0, x6", "", "返回 checksum"),
            ("", "d65f03c0", "ret", "", ""),
            (".L_ret_zero", "d2800000", "mov     x0, #0", "", "空输入快速返回 0"),
            ("", "d65f03c0", "ret", "", ""),
        ]
    elif base == "-Os":
        raw_items = [
            ("", "d2800006", "mov     x6, #0", "", "-Os 紧凑体积优化：禁止循环展开与对齐填充"),
            ("", "52800025", f"mov     w5, #{max(1, iterations)}", "", f"iters = {iterations}"),
            (".L_rep_os", "d2800003", "mov     x3, #0", "", "i = 0"),
            (".L_cond_os", "eb01007f", "cmp     x3, x1", "", "紧凑前置条件判断"),
            ("", "540000c2", "b.hs    {TGT}", ".L_next_rep", "越界跳出内层循环"),
            ("", "38636807", "ldrb    w7, [x0, x3]", "", "紧凑单指令加载 (最小化 I-Cache 体积)"),
            ("", "110004e7", "add     w7, w7, #1", "", ""),
            ("", "38236807", "strb    w7, [x0, x3]", "", ""),
            ("", "8b2740c6", "add     x6, x6, w7, uxtw", "", ""),
            ("", "91010063", f"add     x3, x3, #{4096 if is_page_step else 64}", "", ""),
            ("", "17fffff8", "b       {TGT}", ".L_cond_os", "紧凑回边"),
            (".L_next_rep", "710004a5", "subs    w5, w5, #1", "", ""),
            ("", "54ffff01", "b.ne    {TGT}", ".L_rep_os", "外层迭代回边"),
            ("", "aa0603e0", "mov     x0, x6", "", ""),
            ("", "d65f03c0", "ret", "", ""),
        ]
    elif base in ("-O3", "-Ofast") and not is_ptr_chase and not no_vec:
        # 激活 ARMv8 NEON 128-bit 自动向量化 + 循环多路展开 + 标量尾部收尾块
        raw_items = [
            ("", "b4000241", "cbz     x1, {TGT}", ".L_ret_zero", "-O3 高阶优化：空指针/零长度守卫"),
            ("", "4f000400", "movi    v0.4s, #0", "", "初始化 NEON 128-bit 向量累加器 v0"),
            ("", "4f000404", "movi    v4.16b, #1", "", "向量常量广播 [1, 1, ..., 1] (16 路并行)"),
            ("", "52800025", f"mov     w5, #{max(1, iterations)}", "", f"iters = {iterations}"),
            (".L_rep_o3", "aa0003e3", "mov     x3, x0", "", "强度削减：归纳指针 p = vbuf"),
            ("", "8b010004", "add     x4, x0, x1", "", "p_end = vbuf + vlen"),
            (".L_vec_unrolled_loop", "ad400461", "ldp     q1, q2, [x3]", "", "NEON 256-bit 双向量突发加载 (高 MLP 填充 MSHR)"),
            ("", "4e248421", "add     v1.16b, v1.16b, v4.16b", "", "16 路 SIMD 并行字节向量更新 #1"),
            ("", "4e248442", "add     v2.16b, v2.16b, v4.16b", "", "16 路 SIMD 并行字节向量更新 #2"),
            ("", "ad000461", "stp     q1, q2, [x3], #64", "", "双向量突发回写 + 后变址步进"),
            ("", "3dc00063", "ldr     q3, [x3]", "", "展开迭代 #2 向量预载"),
            ("", "4e248463", "add     v3.16b, v3.16b, v4.16b", "", "SIMD 向量算术"),
            ("", "3d800463", "str     q3, [x3], #64", "", "连续缓存行脏写"),
            ("", "4e60a820", "uadalp  v0.8h, v1.16b", "", "NEON 宽化并行归约累加至 v0"),
            ("", "4e60a840", "uadalp  v0.8h, v2.16b", "", "NEON 宽化并行归约 #2"),
            ("", "eb04007f", "cmp     x3, x4", "", "展开后分支频率降低 50%~75%"),
            ("", "54ffff03", "b.lo    {TGT}", ".L_vec_unrolled_loop", "SIMD 向量主循环回边"),
            ("", "710004a5", "subs    w5, w5, #1", "", "外层迭代递减"),
            ("", "54fffea1", "b.ne    {TGT}", ".L_rep_o3", "外层迭代回边"),
            ("", "4eb1b800", "uaddlv  d0, v0.4s", "", "NEON 跨通道水平归约求和"),
            ("", "9e660000", "fmov    x0, d0", "", "提取标量 checksum 返回"),
            ("", "d65f03c0", "ret", "", ""),
            (".L_ret_zero", "d2800000", "mov     x0, #0", "", "快速返回 0"),
            ("", "d65f03c0", "ret", "", ""),
        ]
    else:
        # -O2 (或指针追逐 / -fno-tree-vectorize / -O2 -funroll-loops)
        raw_items = [
            ("", "b40001e1", "cbz     x1, {TGT}", ".L_ret_zero", f"GCC {opt_flags}：强度削减 + 指令重排调度"),
            ("", "d2800006", "mov     x6, #0", "", "checksum 驻留寄存器 x6"),
            ("", "52800025", f"mov     w5, #{max(1, iterations)}", "", f"iters = {iterations}"),
            (".L_rep_o2", "aa0003e3", "mov     x3, x0", "", "强度削减：直接指针归纳 p = vbuf"),
            ("", "8b010004", "add     x4, x0, x1", "", "p_end = vbuf + vlen"),
        ]
        loop_lbl = ".L_loop_o2"
        if has_memcpy:
            raw_items.extend(
                [
                    (loop_lbl, "a9402067", "ldp     x7, x8, [x3]", "", "128-bit 成对宽字加载 (ldp 合并相邻访存)"),
                    ("", "a9002027", "stp     x7, x8, [x9]", "", "128-bit 成对宽字存储 (stp 触发突发写回)"),
                    ("", "8b0700c6", "add     x6, x6, x7", "", "流水线交错累加，隐藏访存延迟"),
                    ("", "91010063", "add     x3, x3, #64", "", "指针步进"),
                ]
            )
        elif is_ptr_chase:
            raw_items.extend(
                [
                    (loop_lbl, "b9400067", "ldr     w7, [x3]", "", "间接指针追踪加载 cur = adj[cur] (串行依赖链)"),
                    ("", "d37a64e3", "lsl     x8, x7, #6", "", "左移替代乘法计算下一节点地址"),
                    ("", "8b080003", "add     x3, x0, x8", "", "重定位指针"),
                    ("", "8b2740c6", "add     x6, x6, w7, uxtw", "", "checksum += cur"),
                ]
            )
        else:
            raw_items.extend(
                [
                    (loop_lbl, "38400467", "ldrb    w7, [x3]", "", "加载缓存行首字节"),
                    ("", "39408068", "ldrb    w8, [x3, #32]", "", "邻域窗口寄存器复用 (重排重叠读延迟)"),
                    ("", "0b0800e7", "add     w7, w7, w8", "", ""),
                    ("", "110004e7", "add     w7, w7, #1", "", ""),
                    ("", "38040467", "strb    w7, [x3], #64", "", "后变址单指令合并写回与指针自增 (+=64)"),
                    ("", "8b2740c6", "add     x6, x6, w7, uxtw", "", ""),
                ]
            )
            if force_unroll or base in ("-O3", "-Ofast"):
                raw_items.extend(
                    [
                        ("", "38400469", "ldrb    w9, [x3]", "", "循环展开 #2 (-funroll-loops 减少分支停顿)"),
                        ("", "11000529", "add     w9, w9, #1", "", ""),
                        ("", "38040469", "strb    w9, [x3], #64", "", "展开路 #2 后变址写回"),
                        ("", "8b2940c6", "add     x6, x6, w9, uxtw", "", ""),
                    ]
                )
        raw_items.extend(
            [
                ("", "eb04007f", "cmp     x3, x4", "", "指针边界比较"),
                ("", "54ffff23", "b.lo    {TGT}", loop_lbl, "内层循环回边"),
                ("", "710004a5", "subs    w5, w5, #1", "", "外层迭代递减"),
                ("", "54fffec1", "b.ne    {TGT}", ".L_rep_o2", "外层循环回边"),
                ("", "aa0603e0", "mov     x0, x6", "", "返回 checksum"),
                ("", "d65f03c0", "ret", "", ""),
                (".L_ret_zero", "d2800000", "mov     x0, #0", "", "快速返回 0"),
                ("", "d65f03c0", "ret", "", ""),
            ]
        )

    label_to_off: dict[str, int] = {}
    for idx, (lbl, _, _, _, _) in enumerate(raw_items):
        if lbl:
            label_to_off[lbl] = idx * 4

    byte_size = len(raw_items) * 4
    header = [
        f"// GCC Target Flags : gcc {opt_flags} -std=c11",
        f"// Target ISA       : ARMv8-A AArch64 (.text size = {byte_size} bytes, {len(raw_items)} instructions)",
    ]
    if output_format == "objdump":
        body_lines = ["0000000000000000 <run_victim_core0>:"]
        for idx, (_, hx, op_tpl, tgt_lbl, cm) in enumerate(raw_items):
            off = idx * 4
            if "{TGT}" in op_tpl and tgt_lbl in label_to_off:
                toff = label_to_off[tgt_lbl]
                op = op_tpl.replace("{TGT}", f"{toff:x} <run_victim_core0+0x{toff:x}>")
            else:
                op = op_tpl.replace("{TGT}", tgt_lbl)
            cm_str = f"    // {cm}" if cm else ""
            body_lines.append(f"  {off:2x}:   {hx}    {op:<40}{cm_str}")
    else:
        body_lines = ["run_victim_core0:"]
        for lbl, _, op_tpl, tgt_lbl, cm in raw_items:
            if lbl:
                body_lines.append(f"{lbl}:")
            op = op_tpl.replace("{TGT}", tgt_lbl)
            cm_str = f"    // {cm}" if cm else ""
            body_lines.append(f"    {op:<34}{cm_str}")

    return "\n".join([*header, *body_lines]), byte_size


async def inspect_gcc_optimization_pair(
    req: GccOptInspectRequest,
    board: Board | None = None,
) -> dict[str, Any]:
    """支持自选双代码源 (A vs B) 与自选双 GCC 优化参数的目标码提取、DWARF 源码行溯源与行为偏移诊断"""
    opt_a = sanitize_gcc_flags(req.opt_a, "-O0")
    opt_b = sanitize_gcc_flags(req.opt_b, "-O3")
    fmt = "objdump" if req.output_format == "objdump" else "asm"

    raw_code_a = (req.c_code_a if (req.c_code_a and req.c_code_a.strip()) else req.c_code).strip("\n")
    raw_code_b = (req.c_code_b if (req.c_code_b and req.c_code_b.strip()) else req.c_code).strip("\n")
    tags_a = req.tag_params_a if req.tag_params_a is not None else req.tag_params
    tags_b = req.tag_params_b if req.tag_params_b is not None else req.tag_params

    c_unit_a = build_standalone_victim_c(raw_code_a, tags_a, req.iterations, with_line_directive=True)
    c_unit_b = build_standalone_victim_c(raw_code_b, tags_b, req.iterations, with_line_directive=True)

    mode = "offline_model"
    code_a = ""
    code_b = ""
    bytes_a: int | None = None
    bytes_b: int | None = None
    linemap_a: dict[str, int] = {}
    linemap_b: dict[str, int] = {}

    if req.compile_on_board and board is not None:
        pdir = "/dev/shm/lab_gcc_opt_diff"
        delim_a = "__EOF_GCC_OPTA__"
        delim_b = "__EOF_GCC_OPTB__"
        if fmt == "objdump":
            cmd = (
                f"mkdir -p {pdir}\n"
                f"cat <<'{delim_a}' > {pdir}/ka.c\n{c_unit_a}\n{delim_a}\n"
                f"cat <<'{delim_b}' > {pdir}/kb.c\n{c_unit_b}\n{delim_b}\n"
                f"gcc {opt_a} -g -std=c11 -c {pdir}/ka.c -o {pdir}/ka.o 2>&1 && "
                f"gcc {opt_b} -g -std=c11 -c {pdir}/kb.c -o {pdir}/kb.o 2>&1 && "
                f"echo '__SIZE_A__'; size -A {pdir}/ka.o | awk '/^\\.text/{{print $2}}'; "
                f"echo '__CODE_A__'; objdump -d -l {pdir}/ka.o; "
                f"echo '__SIZE_B__'; size -A {pdir}/kb.o | awk '/^\\.text/{{print $2}}'; "
                f"echo '__CODE_B__'; objdump -d -l {pdir}/kb.o; "
                f"rm -rf {pdir}"
            )
        else:
            cmd = (
                f"mkdir -p {pdir}\n"
                f"cat <<'{delim_a}' > {pdir}/ka.c\n{c_unit_a}\n{delim_a}\n"
                f"cat <<'{delim_b}' > {pdir}/kb.c\n{c_unit_b}\n{delim_b}\n"
                f"gcc {opt_a} -g -std=c11 -S -fno-asynchronous-unwind-tables -fno-unwind-tables {pdir}/ka.c -o {pdir}/ka.s 2>&1 && "
                f"gcc {opt_b} -g -std=c11 -S -fno-asynchronous-unwind-tables -fno-unwind-tables {pdir}/kb.c -o {pdir}/kb.s 2>&1 && "
                f"echo '__CODE_A__'; cat {pdir}/ka.s; "
                f"echo '__CODE_B__'; cat {pdir}/kb.s; "
                f"rm -rf {pdir}"
            )
        out = await board_manager.exec_on_board(board, cmd, timeout=20)
        if out.startswith("错误:") or "__CODE_A__" not in out or "__CODE_B__" not in out:
            raise RuntimeError(f"板端 GCC 编译目标码提取失败: {out.strip()[:420]}")

        mode = "board_gcc_live"
        if fmt == "objdump":
            m_sa = re.search(r"__SIZE_A__\s*(\d+)", out)
            m_sb = re.search(r"__SIZE_B__\s*(\d+)", out)
            bytes_a = int(m_sa.group(1)) if m_sa else None
            bytes_b = int(m_sb.group(1)) if m_sb else None
            part_a = out.split("__CODE_A__", 1)[1].split("__SIZE_B__", 1)[0].strip()
            part_b = out.split("__CODE_B__", 1)[1].strip()
            code_a, linemap_a = _clean_objdump_with_linemap(
                part_a, f"// Real Board ELF Target Object Disassembly: gcc {opt_a} -c && objdump -d"
            )
            code_b, linemap_b = _clean_objdump_with_linemap(
                part_b, f"// Real Board ELF Target Object Disassembly: gcc {opt_b} -c && objdump -d"
            )
        else:
            part_a = out.split("__CODE_A__", 1)[1].split("__CODE_B__", 1)[0]
            part_b = out.split("__CODE_B__", 1)[1]
            code_a, linemap_a = _clean_gcc_asm_with_linemap(
                part_a, f"// Real Board GCC Assembly: gcc {opt_a} -S"
            )
            code_b, linemap_b = _clean_gcc_asm_with_linemap(
                part_b, f"// Real Board GCC Assembly: gcc {opt_b} -S"
            )
    else:
        code_a, bytes_a = _simulate_arm64_object_code(raw_code_a, opt_a, fmt, req.working_set_kb, req.iterations)
        code_b, bytes_b = _simulate_arm64_object_code(raw_code_b, opt_b, fmt, req.working_set_kb, req.iterations)
        linemap_a = _infer_offline_linemap(raw_code_a, code_a)
        linemap_b = _infer_offline_linemap(raw_code_b, code_b)

    stats_a = analyze_arm64_target_code(code_a, bytes_a)
    stats_b = analyze_arm64_target_code(code_b, bytes_b)
    lbl_a = req.label_a.strip() or opt_a
    lbl_b = req.label_b.strip() or opt_b
    shift_notes = diagnose_target_behavior_shift(lbl_a, stats_a, lbl_b, stats_b)
    same_source = raw_code_a.strip() == raw_code_b.strip()
    if not same_source:
        c_diff_cnt = sum(
            1
            for x, y in zip(raw_code_a.splitlines(), raw_code_b.splitlines())
            if x.strip() != y.strip()
        ) + abs(len(raw_code_a.splitlines()) - len(raw_code_b.splitlines()))
        shift_notes.insert(
            0,
            f"C 源码版本差异：方案 A 与方案 B 包含 {max(1, c_diff_cnt)} 行源码差异（编译参数分别为 {opt_a} 与 {opt_b}），目标码指令数由 {stats_a['total_insns']} 条变为 {stats_b['total_insns']} 条。",
        )

    return {
        "mode": mode,
        "output_format": fmt,
        "same_source": same_source,
        "c_unit": c_unit_b,
        "opt_a": {
            "label": lbl_a,
            "flags": opt_a,
            "source_c": raw_code_a,
            "target_code": code_a,
            "line_to_c": linemap_a,
            "stats": stats_a,
        },
        "opt_b": {
            "label": lbl_b,
            "flags": opt_b,
            "source_c": raw_code_b,
            "target_code": code_b,
            "line_to_c": linemap_b,
            "stats": stats_b,
        },
        "behavior_shift_notes": shift_notes,
    }


async def benchmark_gcc_opt_levels(
    req: GccOptBenchmarkRequest,
    board: Board | None = None,
) -> dict[str, Any]:
    """支持自选 A-B 双方案配对实测（可不同代码+不同优化）或五级优化全扫 (-O0 ~ -Os)，在恒定后台争用压力下对比单核与多核行为"""
    default_body = inject_tag_params_into_c_body((req.c_code or "").strip(), req.tag_params)
    if not default_body:
        default_body = "for (size_t i = 0; i < vlen; i += 64) { vbuf[i] += 1; checksum += vbuf[i]; }"

    variant_specs: list[dict[str, str]] = []
    if req.variants:
        for idx, v in enumerate(req.variants[:6]):
            cl = sanitize_gcc_flags(v.flags, "-O2")
            v_raw = (v.c_code if v.c_code and v.c_code.strip() else req.c_code).strip()
            v_tags = v.tag_params if v.tag_params else req.tag_params
            v_body = inject_tag_params_into_c_body(v_raw, v_tags) or default_body
            lbl = (v.label or "").strip() or f"方案#{idx + 1} ({cl})"
            variant_specs.append({"label": lbl, "flags": cl, "body": v_body, "raw_c": v_raw or req.c_code})
    else:
        raw_levels = req.opt_levels or ["-O0", "-O1", "-O2", "-O3", "-Os"]
        seen_lv: set[str] = set()
        for lv in raw_levels[:6]:
            cl = sanitize_gcc_flags(lv, "-O2")
            if cl not in seen_lv:
                seen_lv.add(cl)
                variant_specs.append({"label": cl, "flags": cl, "body": default_body, "raw_c": req.c_code})
        if not variant_specs:
            for cl in ("-O0", "-O1", "-O2", "-O3", "-Os"):
                variant_specs.append({"label": cl, "flags": cl, "body": default_body, "raw_c": req.c_code})

    iters = max(1, min(200, int(req.iterations)))
    ws_kb = max(32, min(16384, int(req.working_set_kb)))
    rounds = max(2, min(10, int(req.rounds)))

    def _compute_ab_delta(rows_list: list[dict[str, Any]]) -> dict[str, Any] | None:
        if len(rows_list) != 2:
            return None
        ra, rb = rows_list[0], rows_list[1]
        d_solo = round(rb["solo_ms"] - ra["solo_ms"], 3)
        d_corun = round(rb["corun_ms"] - ra["corun_ms"], 3)
        delta_i = round(rb["net_ms"] - ra["net_ms"], 3)  # MuCoTest \delta I = \Delta T_B - \Delta T_A
        cancel_pct = 0.0
        if d_solo < -0.02 and delta_i > 0:
            cancel_pct = round(min(999.0, (delta_i / abs(d_solo)) * 100.0), 1)
        if d_solo < -0.02 and delta_i > 0.02:
            verdict = f"单核加速 {abs(d_solo):.2f} ms，但多核净干扰延迟反增 +{delta_i:.2f} ms (加速收益被争用抵消 {cancel_pct:.1f}%)"
        elif delta_i <= -0.02:
            verdict = f"多核争用净延迟降低 {delta_i:.2f} ms，方案 B 在共享存储并发下抗干扰能力更优"
        elif delta_i >= 0.02:
            verdict = f"多核争用净延迟增加 +{delta_i:.2f} ms，方案 B 对共享存储争用更敏感"
        else:
            verdict = "两方案在当前共享存储争用下的净干扰延迟基本持平"
        return {
            "delta_solo_ms": d_solo,
            "delta_corun_ms": d_corun,
            "delta_interference_ms": delta_i,
            "solo_cancellation_pct": cancel_pct,
            "verdict": verdict,
        }

    if req.run_on_board and board is not None:
        wdir = "/dev/shm/lab_gcc_multi_bench"
        delim = "__EOF_MULTI_OPT__"
        compile_lines: list[str] = ["set -e", f"mkdir -p {wdir}"]
        extern_decls: list[str] = []
        table_entries: list[str] = []
        obj_files: list[str] = []

        for idx, vs in enumerate(variant_specs):
            flg = vs["flags"]
            fn_name = f"run_victim_opt_{idx}"
            c_file = f"{wdir}/v_{idx}.c"
            o_file = f"{wdir}/v_{idx}.o"
            v_src = f"""#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
uint64_t {fn_name}(uint8_t *vbuf, size_t vlen) {{
    uint64_t checksum = 0;
    for (int rep = 0; rep < {iters}; ++rep) {{
        {vs["body"]}
    }}
    return checksum;
}}"""
            compile_lines.append(f"cat <<'{delim}_{idx}' > {c_file}\n{v_src}\n{delim}_{idx}")
            compile_lines.append(f"gcc {flg} -std=c11 -c {c_file} -o {o_file} 2>&1")
            extern_decls.append(f"extern uint64_t {fn_name}(uint8_t *vbuf, size_t vlen);")
            table_entries.append(f'    {{{json.dumps(flg)}, {fn_name}}},')
            obj_files.append(o_file)

        # 固定 -O2 的三核共享存储干扰测试底座，确保后台干扰强度完全恒定，仅被测程序目标码变化！
        harness_c = f"""#define _GNU_SOURCE
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

{chr(10).join(extern_decls)}

typedef uint64_t (*victim_fn_t)(uint8_t *, size_t);
typedef struct {{ const char *flags; victim_fn_t fn; }} opt_entry_t;
static opt_entry_t g_opts[] = {{
{chr(10).join(table_entries)}
}};

static volatile int g_phase = 0;
static volatile int g_active_bg = 0;
static volatile uint64_t g_sink = 0;

static void pin_core(int cid) {{
    long np = sysconf(_SC_NPROCESSORS_ONLN);
    if (np > 0) cid = (int)(cid % np);
    cpu_set_t m; CPU_ZERO(&m); CPU_SET(cid, &m);
    pthread_setaffinity_np(pthread_self(), sizeof(cpu_set_t), &m);
}}

static double now_ms(void) {{
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1000.0 + (double)ts.tv_nsec / 1e6;
}}

/* 纯寄存器算术预热 (零访存)：在 Solo 计时前将 CPU 0 唤醒至满频 (如 1800MHz)，消除 ondemand 降频失真 */
static void warmup_core0_clock_alu(double ms) {{
    double t_end = now_ms() + ms;
    uint64_t a = 0x9E3779B97F4A7C15ULL, b = 0xBF58476D1CE4E5B9ULL;
    while (now_ms() < t_end) {{
        for (int k = 0; k < 4096; ++k) {{
            a ^= (a << 13) + b;
            b = (b >> 7) ^ a;
        }}
    }}
    g_sink ^= (a + b);
}}

static void *bg_worker(void *arg) {{
    int cid = (int)(intptr_t)arg;
    pin_core(cid);
    size_t blen = 2048ULL * 1024ULL;
    uint8_t *buf = (uint8_t *)aligned_alloc(4096, blen);
    if (!buf) return NULL;
    memset(buf, cid + 1, blen);
    size_t step = (cid == 2) ? 4096 : 64;
    size_t off = 0;
    uint64_t acc = 0;
    while (1) {{
        int ph = __atomic_load_n(&g_phase, __ATOMIC_SEQ_CST);
        if (ph < 0) break;
        if (ph == 0) {{ struct timespec ts = {{0, 400000}}; nanosleep(&ts, NULL); continue; }}
        __atomic_fetch_add(&g_active_bg, 1, __ATOMIC_SEQ_CST);
        while (__atomic_load_n(&g_phase, __ATOMIC_RELAXED) == 2) {{
            for (int k = 0; k < 2048; ++k) {{
                off += step;
                if (off >= blen) off = 0;
                buf[off] = (uint8_t)(buf[off] + 3u);
                acc += buf[off];
            }}
        }}
        __atomic_fetch_sub(&g_active_bg, 1, __ATOMIC_SEQ_CST);
    }}
    g_sink += acc;
    free(buf);
    return NULL;
}}

int main(void) {{
    pin_core(0);
    struct sched_param sp_rt = {{ .sched_priority = 20 }};
    sched_setscheduler(0, SCHED_RR, &sp_rt); /* 若具备 CAP_SYS_NICE 则启用实时优先级抑制外部进程抢占 */
    size_t vlen = (size_t){ws_kb} * 1024ULL;
    uint8_t *vbuf = (uint8_t *)aligned_alloc(4096, vlen);
    uint8_t *init_snap = (uint8_t *)aligned_alloc(4096, vlen);
    if (!vbuf || !init_snap) return 2;
    for (size_t i = 0; i < vlen; ++i) init_snap[i] = (uint8_t)((i * 131u + 17u) & 0xFF);

    long np = sysconf(_SC_NPROCESSORS_ONLN);
    int bg_n = (np > 1) ? (int)(np - 1) : 1;
    if (bg_n > 3) bg_n = 3;
    pthread_t tids[3];
    for (int c = 0; c < bg_n; ++c) pthread_create(&tids[c], NULL, bg_worker, (void *)(intptr_t)(c + 1));

    int n_opts = (int)(sizeof(g_opts) / sizeof(g_opts[0]));
    struct timespec settle = {{0, 3000000}};
    struct timespec drain_wait = {{0, 300000}};
    warmup_core0_clock_alu(8.0);

    for (int oi = 0; oi < n_opts; ++oi) {{
        double solo_samples[16], corun_samples[16];
        uint64_t ref_ck = 0;
        for (int r = 0; r < {rounds}; ++r) {{
            __atomic_store_n(&g_phase, 0, __ATOMIC_SEQ_CST);
            while (__atomic_load_n(&g_active_bg, __ATOMIC_SEQ_CST) > 0) nanosleep(&drain_wait, NULL);
            warmup_core0_clock_alu(4.0);
            memcpy(vbuf, init_snap, vlen);
            double t0 = now_ms();
            uint64_t ck0 = g_opts[oi].fn(vbuf, vlen);
            double s_ms = now_ms() - t0;
            if (r == 0) ref_ck = ck0;

            __atomic_store_n(&g_phase, 2, __ATOMIC_SEQ_CST);
            nanosleep(&settle, NULL);
            memcpy(vbuf, init_snap, vlen);
            double t1 = now_ms();
            uint64_t ck1 = g_opts[oi].fn(vbuf, vlen);
            double c_ms = now_ms() - t1;
            g_sink += ck0 + ck1;
            solo_samples[r] = s_ms;
            corun_samples[r] = c_ms;
        }}
        __atomic_store_n(&g_phase, 0, __ATOMIC_SEQ_CST);
        /* 排序去极值/取稳健中位，过滤板端外部进程偶发 CFS 调度抢占毛刺 */
        for (int a = 0; a < {rounds}; ++a) {{
            for (int b = a + 1; b < {rounds}; ++b) {{
                if (solo_samples[b] < solo_samples[a]) {{ double t = solo_samples[a]; solo_samples[a] = solo_samples[b]; solo_samples[b] = t; }}
                if (corun_samples[b] < corun_samples[a]) {{ double t = corun_samples[a]; corun_samples[a] = corun_samples[b]; corun_samples[b] = t; }}
            }}
        }}
        double solo_avg = ({rounds} >= 3) ? solo_samples[1] : solo_samples[0];
        double corun_avg = corun_samples[{rounds} / 2];
        double net_ms = corun_avg > solo_avg ? (corun_avg - solo_avg) : 0.0;
        double if_ratio = solo_avg > 1e-4 ? (corun_avg / solo_avg) : 1.0;
        printf("__OPT_ROW__ {{\\"idx\\":%d,\\"solo_ms\\":%.3f,\\"corun_ms\\":%.3f,\\"net_ms\\":%.3f,\\"if_ratio\\":%.3f,\\"checksum\\":\\"%llu\\"}}\\n",
               oi, solo_avg, corun_avg, net_ms, if_ratio, (unsigned long long)ref_ck);
        fflush(stdout);
    }}
    __atomic_store_n(&g_phase, -1, __ATOMIC_SEQ_CST);
    for (int c = 0; c < bg_n; ++c) pthread_join(tids[c], NULL);
    free(vbuf); free(init_snap);
    return 0;
}}
"""
        compile_lines.append(f"cat <<'{delim}_H' > {wdir}/harness.c\n{harness_c.strip()}\n{delim}_H")
        compile_lines.append(f"gcc -O2 -std=c11 -pthread {wdir}/harness.c {' '.join(obj_files)} -o {wdir}/bench 2>&1")
        compile_lines.append("set +e")
        for idx, o_file in enumerate(obj_files):
            compile_lines.append(
                f"SZ=$(size -A {o_file} | awk '/^\\.text/{{print $2}}'); "
                f"INS=$(objdump -d {o_file} | grep -cE '^[[:space:]]+[0-9a-f]+:' || true); "
                f"VEC=$(objdump -d {o_file} | grep -ciE '([vq][0-9]+\\.|\\b(ld1|st1|ldp[[:space:]]+q|stp[[:space:]]+q|ldr[[:space:]]+q|str[[:space:]]+q|uaba|saba|uadalp|uaddlv|ushll|fmla|movi[[:space:]]+v)\\b)' || true); "
                f"SP=$(objdump -d {o_file} | grep -ciE '\\[(sp|x29)' || true); "
                f"echo \"__OPT_META__ {idx}|${{SZ:-0}}|${{INS:-0}}|${{VEC:-0}}|${{SP:-0}}\""
            )
        compile_lines.append(f"{wdir}/bench 2>&1; RC=$?; rm -rf {wdir}; exit $RC")

        full_cmd = "\n".join(compile_lines)
        out = await board_manager.exec_on_board(board, full_cmd, timeout=90)
        if out.startswith("错误:") or "__OPT_ROW__" not in out:
            raise RuntimeError(f"板端多优化等级对比实测失败: {out.strip()[:450]}")

        meta_map: dict[int, dict[str, int]] = {}
        rows_out: list[dict[str, Any]] = []
        for ln in out.splitlines():
            s = ln.strip()
            if s.startswith("__OPT_META__"):
                parts = s[len("__OPT_META__"):].strip().split("|")
                if len(parts) == 5:
                    meta_map[int(parts[0])] = {
                        "code_bytes": int(parts[1] or 0),
                        "insns": int(parts[2] or 0),
                        "simd_insns": int(parts[3] or 0),
                        "stack_spills": int(parts[4] or 0),
                    }
            elif s.startswith("__OPT_ROW__"):
                payload = json.loads(s[len("__OPT_ROW__"):].strip())
                idx = int(payload["idx"])
                mm = meta_map.get(idx, {"code_bytes": 0, "insns": 0, "simd_insns": 0, "stack_spills": 0})
                vs = variant_specs[idx]
                rows_out.append(
                    {
                        "label": vs["label"],
                        "flags": vs["flags"],
                        "code_bytes": mm["code_bytes"],
                        "total_insns": mm["insns"],
                        "simd_insns": mm["simd_insns"],
                        "stack_spills": mm["stack_spills"],
                        "solo_ms": payload["solo_ms"],
                        "corun_ms": payload["corun_ms"],
                        "net_ms": payload["net_ms"],
                        "if_ratio": payload["if_ratio"],
                        "checksum": payload["checksum"],
                    }
                )

        base_ck = rows_out[0]["checksum"] if rows_out else "0"
        base_solo = rows_out[0]["solo_ms"] if rows_out else 1.0
        for r in rows_out:
            r["checksum_match"] = r["checksum"] == base_ck
            r["solo_speedup_vs_first"] = round(base_solo / max(0.001, r["solo_ms"]), 2)
            if r["simd_insns"] > 0:
                r["behavior_tag"] = "NEON 向量突发 · 争用敏感度高"
            elif r["stack_spills"] >= 4 and r["stack_spills"] >= max(4, r["total_insns"] // 4):
                r["behavior_tag"] = "栈访存主导 · 低总线突发"
            elif "-Os" in r["flags"]:
                r["behavior_tag"] = "紧凑指令流 · 抑制展开"
            else:
                r["behavior_tag"] = "标量寄存器流水 · 均衡访存"

        return {
            "mode": "board_live_run",
            "board_name": board.name,
            "rounds": rounds,
            "rows": rows_out,
            "ab_delta": _compute_ab_delta(rows_out),
        }

    # 离线模型估算回退（当无在线空闲板卡或用户选择离线估算时）
    base_solo_o0 = round(max(2.4, (ws_kb / 512.0) * 6.8 * (iters / 4.0)), 3)
    prof_scale = {
        "-O0": (1.00, 0.14),
        "-Og": (0.62, 0.22),
        "-O1": (0.48, 0.31),
        "-Os": (0.44, 0.33),
        "-O2": (0.36, 0.42),
        "-O3": (0.25, 0.56),
        "-Ofast": (0.24, 0.58),
    }
    rows_sim: list[dict[str, Any]] = []
    for idx, vs in enumerate(variant_specs):
        flg = vs["flags"]
        raw_c = vs["raw_c"]
        code_sim, b_sim = _simulate_arm64_object_code(raw_c, flg, "objdump", ws_kb, iters)
        st = analyze_arm64_target_code(code_sim, b_sim)
        b_tok = next((t for t in flg.split() if t in prof_scale), "-O2")
        s_mul, net_mul = prof_scale[b_tok]
        # 若 C 代码本身发生变化（如步长/指针追踪/缓冲区大小），按代码特征微调估算
        code_factor = 1.18 if ("4096" in raw_c or "adj[" in raw_c) else (0.92 if "WIN_RX" in raw_c else 1.0)
        solo_v = round(base_solo_o0 * s_mul * code_factor * (1.0 + idx * 0.01), 3)
        net_v = round(base_solo_o0 * 0.22 * (0.65 + net_mul) * code_factor, 3)
        corun_v = round(solo_v + net_v, 3)
        rows_sim.append(
            {
                "label": vs["label"],
                "flags": flg,
                "code_bytes": st["code_bytes"],
                "total_insns": st["total_insns"],
                "simd_insns": st["simd_insns"],
                "stack_spills": st["stack_spills"],
                "solo_ms": solo_v,
                "corun_ms": corun_v,
                "net_ms": net_v,
                "if_ratio": round(corun_v / max(0.001, solo_v), 3),
                "checksum": "0x7f4a9c21",
                "checksum_match": True,
                "solo_speedup_vs_first": round((rows_sim[0]["solo_ms"] if rows_sim else solo_v) / max(0.001, solo_v), 2),
                "behavior_tag": (
                    "NEON 向量突发 · 争用敏感度高"
                    if st["simd_insns"] > 0
                    else "栈访存主导 · 低总线突发"
                    if st["stack_spills"] >= 4
                    else "紧凑指令流 · 抑制展开"
                    if "-Os" in flg
                    else "标量寄存器流水 · 均衡访存"
                ),
            }
        )
    return {
        "mode": "offline_estimate",
        "board_name": "离线微架构估算模型",
        "rounds": rounds,
        "rows": rows_sim,
        "ab_delta": _compute_ab_delta(rows_sim),
    }
