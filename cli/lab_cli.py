#!/usr/bin/env python3
"""
lab-ctl (cli/lab_cli.py) — Standalone Linux/POSIX Command-Line Interface for Lab-Orchestrator
Supports both:
  1. Remote Server Mode (--server http://localhost:8088): query boards, presets, C library,
     unified data ledger, generate C11/ARM64 ASM, launch paired runs & batch jobs, or run SSH probes.
  2. Offline Zero-Dependency Mode (--offline): synthesize C11 multicore contention runner or
     annotated ARMv8-A AArch64 assembly directly via local engine without network sockets.
Includes ANSI syntax highlighting for C11 keywords, ARM64 assembly mnemonics/registers, and [PARAM] slots.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import urllib.error
import urllib.request
import warnings
from pathlib import Path
from typing import Any

warnings.filterwarnings("ignore", message=".*DSA is deprecated.*")

# Ensure local backend package is importable for --offline mode
REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

ANSI_RESET = "\033[0m"
ANSI_KW = "\033[1;34m"       # C11 keywords (bold blue)
ANSI_TYPE = "\033[0;36m"     # C11 types & atomics (cyan)
ANSI_ASM = "\033[1;35m"      # ARM64/x86 mnemonics (bold magenta)
ANSI_REG = "\033[0;32m"      # ARM64/x86 registers (green)
ANSI_PARAM = "\033[1;33m"    # Parameter positions & [PARAM] slots (bold amber/yellow)
ANSI_CMT = "\033[0;90m"      # Comments (dim gray)

_C_KW = {
    "for", "while", "do", "if", "else", "switch", "case", "default", "break",
    "continue", "return", "static", "inline", "volatile", "const", "register",
    "struct", "typedef", "sizeof", "__asm__", "asm", "__attribute__",
}
_C_TYPES = {
    "void", "int", "long", "unsigned", "char", "double", "float", "size_t",
    "ssize_t", "uintptr_t", "uint8_t", "uint16_t", "uint32_t", "uint64_t",
    "int32_t", "int64_t", "pthread_t", "cpu_set_t", "timespec", "FILE",
    "__atomic_load_n", "__atomic_store_n", "__atomic_fetch_add", "__atomic_fetch_sub",
    "__ATOMIC_SEQ_CST", "__ATOMIC_ACQ_REL",
}
_ASM_OPS = {
    "ldr", "ldrb", "ldrh", "ldar", "ldaxr", "ldxr", "ldaddal", "str", "strb",
    "stp", "stnp", "stlxr", "stxr", "dc", "civac", "dsb", "dmb", "isb", "ish",
    "ishld", "adrp", "mov", "add", "adds", "sub", "subs", "eor", "lsl", "lsr",
    "cmp", "cbz", "cbnz", "b", "ret", "nop", "lock", "xaddq", "clflush", "mfence",
}
_PARAM_VARS = {
    "vbuf", "vlen", "buf", "len", "stride", "step_b", "row_step", "step_sz",
    "duty", "pause_spins", "phase_flag", "g_phase", "checksum", "g_shared_coherency",
}
_REG_RE = re.compile(r"^(?:x(?:[0-9]|[12][0-9]|30)|w(?:[0-9]|[12][0-9]|30)|sp|lr|xzr|wzr|rax|rcx|rdx|rsi|rdi)$")
_TOK_RE = re.compile(
    r"(//[^\n]*|/\*[\s\S]*?\*/|\[PARAM\]|^\s*#[a-zA-Z_]+|\b\.L_[A-Za-z0-9_]+\b|\bb\.[a-z]{2}\b|\b[A-Za-z_][A-Za-z0-9_]*\b|#?-?(?:0x[0-9a-fA-F]+|\d+)[uUlL]*)",
    re.MULTILINE,
)


def colorize_code_ansi(text: str, lang: str, use_color: bool = True) -> str:
    if not use_color or lang not in ("c", "asm"):
        return text

    def _repl(m: re.Match[str]) -> str:
        tok = m.group(0)
        if tok.startswith("//") or tok.startswith("/*"):
            if "[PARAM]" in tok:
                return ANSI_CMT + tok.replace("[PARAM]", f"{ANSI_PARAM}[PARAM]{ANSI_CMT}") + ANSI_RESET
            return f"{ANSI_CMT}{tok}{ANSI_RESET}"
        if tok == "[PARAM]" or tok in _PARAM_VARS:
            return f"{ANSI_PARAM}{tok}{ANSI_RESET}"
        if tok.lstrip().startswith("#") and len(tok.lstrip()) > 1 and tok.lstrip()[1].isalpha():
            return f"{ANSI_KW}{tok}{ANSI_RESET}"
        if tok.startswith("#") and len(tok) > 1 and (tok[1].isdigit() or tok[1] == "-"):
            return f"{ANSI_PARAM}{tok}{ANSI_RESET}"
        low = tok.lower()
        if low.startswith("b.") or low in _ASM_OPS:
            return f"{ANSI_ASM}{tok}{ANSI_RESET}"
        if _REG_RE.match(low):
            return f"{ANSI_REG}{tok}{ANSI_RESET}"
        if tok in _C_KW:
            return f"{ANSI_KW}{tok}{ANSI_RESET}"
        if tok in _C_TYPES:
            return f"{ANSI_TYPE}{tok}{ANSI_RESET}"
        return tok

    return _TOK_RE.sub(_repl, text)


def _http_json(url: str, method: str = "GET", payload: dict[str, Any] | None = None, token: str = "") -> Any:
    headers = {"Accept": "application/json"}
    data_bytes = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data_bytes = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw_err = exc.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(raw_err).get("detail", raw_err)
        except ValueError:
            detail = raw_err
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Connection failed ({url}): {exc.reason}") from exc


def _resolve_token(server: str, token: str, username: str, password: str) -> str:
    if token:
        return token
    env_tok = os.environ.get("LAB_ORCH_TOKEN", "").strip()
    if env_tok:
        return env_tok
    res = _http_json(
        f"{server.rstrip('/')}/api/auth/login",
        method="POST",
        payload={"username": username, "password": password},
    )
    return str(res["access_token"])


def _run_offline(subcmd: str, rest: list[str], use_color: bool) -> int:
    from app.services.cli_dispatcher import CLI_HELP_TEXT, _build_spec_from_flags, _extract_flags
    from app.services.contention_engine import (
        PRIMITIVE_CATALOG,
        generate_arm64_asm_listing,
        generate_contention_c_source,
        get_scenario_presets,
    )
    from app.services.batch_engine import BatchSweepRequest, generate_sweep_configs

    if subcmd in ("help", "--help", "-h"):
        print(CLI_HELP_TEXT)
        return 0

    kv, bool_flags, _ = _extract_flags(rest)
    if subcmd == "primitives":
        print(f"{'KEY':<15} {'WS_VALID(KiB)':<14} {'STRIDE_VALID(B)':<16} {'REC_DEFAULT':<23} {'MODES':<28} {'LABEL'}")
        print("-" * 124)
        for p in PRIMITIVE_CATALOG:
            pr = p.get("param_ranges") or {}
            ws_r = pr.get("working_set_kb") or {}
            st_r = pr.get("stride_bytes") or {}
            md_r = pr.get("access_mode") or {}
            du_r = pr.get("duty_pct") or {}
            ws_txt = f"{ws_r.get('min', 64)}~{ws_r.get('max', 16384)}"
            st_min, st_max = st_r.get("min", 64), st_r.get("max", 4096)
            st_txt = f"{st_min} (fixed)" if st_min == st_max else f"{st_min}~{st_max}"
            rec_txt = f"{ws_r.get('default', 1024)}K/{st_r.get('default', 64)}B/{du_r.get('default', 100)}%"
            md_txt = "/".join(md_r.get("options") or ["write"])
            print(
                f"{p['key']:<15} {ws_txt:<14} {st_txt:<16} {rec_txt:<23} {md_txt:<28} {p['label']}"
            )
        return 0
    if subcmd == "presets":
        llc = int(kv.get("llc", "1024"))
        for pr in get_scenario_presets(llc_kb=llc, total_cores=int(kv.get("cores", "4"))):
            print(f"{pr['key']:<24} {pr['name']}")
        return 0
    if subcmd == "sweep":
        sw_type = kv.get("type", "orthogonal_channels")
        cfgs = generate_sweep_configs(
            BatchSweepRequest(
                sweep_type=sw_type,  # type: ignore[arg-type]
                llc_kb=int(kv.get("llc", "1024")),
                total_cores=int(kv.get("cores", "4")),
                base_primitive=kv.get("prim", "cache"),
                active_cores=3,
            )
        )
        for idx, c in enumerate(cfgs, start=1):
            print(f"[{idx:02d}] {c['label']}")
        return 0
    if subcmd == "gen-c":
        spec = _build_spec_from_flags(1, kv, bool_flags, default_name="Offline CLI C11 Runner")
        src = generate_contention_c_source(spec)
        print(colorize_code_ansi(src, "c", use_color=use_color))
        return 0
    if subcmd == "gen-asm":
        spec = _build_spec_from_flags(1, kv, bool_flags, default_name="Offline CLI ARM64 ASM")
        # Pure synchronous wrapper without socketpair when offline: call generate_arm64_asm_listing coroutine frame directly
        coro = generate_arm64_asm_listing(spec, board=None, compile_on_board=False)
        try:
            coro.send(None)
        except StopIteration as stop:
            res = stop.value
        else:
            res = asyncio.run(coro)
        print(colorize_code_ansi(res["asm_source"], "asm", use_color=use_color))
        return 0

    sys.stderr.write(f"lab-ctl (--offline): subcommand '{subcmd}' requires server connection (omit --offline).\n")
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="lab-ctl",
        description="Lab-Orchestrator Linux CLI for Multicore Contention, ARM64 ASM Inspection & Batch Experiments",
        add_help=False,
    )
    parser.add_argument("--server", default=os.environ.get("LAB_ORCH_SERVER", "http://localhost:8088"))
    parser.add_argument("--token", default="")
    parser.add_argument("--user", default=os.environ.get("LAB_ORCH_USER", "admin"))
    parser.add_argument("--password", default=os.environ.get("LAB_ORCH_PASS", "admin123"))
    parser.add_argument("--board", type=int, default=1)
    parser.add_argument("--offline", action="store_true", help="Run C11/ARM64 synthesis locally without HTTP server")
    parser.add_argument("--no-color", action="store_true", help="Disable ANSI syntax & parameter highlighting")
    parser.add_argument("args", nargs=argparse.REMAINDER)

    ns, unknown = parser.parse_known_args(argv)
    cmd_tokens = [t for t in (unknown + ns.args) if t != "--"]
    use_color = (not ns.no_color) and sys.stdout.isatty()

    if not cmd_tokens:
        cmd_tokens = ["help"]

    subcmd = cmd_tokens[0]
    if ns.offline or subcmd in ("help", "--help", "-h"):
        return _run_offline(subcmd, cmd_tokens[1:], use_color=use_color)

    import shlex as _shlex

    full_cmd = " ".join(_shlex.quote(t) for t in cmd_tokens)
    try:
        tok = _resolve_token(ns.server, ns.token, ns.user, ns.password)
        resp = _http_json(
            f"{ns.server.rstrip('/')}/api/contention/cli-exec",
            method="POST",
            payload={"command": full_cmd, "board_id": ns.board},
            token=tok,
        )
    except RuntimeError as exc:
        sys.stderr.write(f"lab-ctl error (fail-fast, 0 retries): {exc}\n")
        return 1

    out_text = str(resp.get("output", ""))
    out_lang = str(resp.get("output_lang", "text"))
    print(colorize_code_ansi(out_text, out_lang, use_color=use_color))
    return int(resp.get("exit_code", 0))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:
        try:
            sys.stdout.close()
        except Exception:
            pass
        raise SystemExit(0)
