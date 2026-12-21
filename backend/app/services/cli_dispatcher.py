"""
Linux 风格命令行接口调度器 (lab-ctl CLI Dispatcher)
支持 Web 终端与远程 CLI 通过 POSIX 参数语法直接查询板卡、生成 C11/ARM64 汇编内核、
生成批量扫描矩阵、查询统一实验台账、下发单次/批量争用实验及单次无重试板端 Shell 探针。
"""
from __future__ import annotations

import shlex
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_effective_permissions
from app.models.board import Board
from app.models.c_program import BatchContentionJob
from app.models.contention_run import ContentionRun
from app.models.user import User
from app.services.batch_engine import (
    BatchLaunchRequest,
    BatchSweepRequest,
    generate_sweep_configs,
    start_batch_job,
)
from app.services.board_discovery import parse_hw_info_json
from app.services.board_manager import board_manager
from app.services.c_library_service import list_all_c_programs
from app.services.contention_engine import (
    ContentionExperimentSpec,
    CoreInterfererConfig,
    PRIMITIVE_CATALOG,
    VICTIM_TEMPLATES,
    VictimWorkloadConfig,
    generate_arm64_asm_listing,
    generate_contention_c_source,
    get_scenario_presets,
    launch_contention_measurement,
)
from app.services.data_ledger_service import query_unified_data_ledger
from app.services.scheduler import verify_board_exclusive_access


class CliExecRequest(BaseModel):
    command: str = Field(..., min_length=1, max_length=4000)
    board_id: int | None = None


CLI_HELP_TEXT = """NAME
    lab-ctl - Lab-Orchestrator Multicore Contention & ARM64 Timing CLI

SYNOPSIS
    lab-ctl <subcommand> [options]

SUBCOMMANDS
    help
        Show POSIX command reference and core descriptor syntax.

    boards
        List managed embedded boards, SSH status, CPU microarchitecture, C_LLC, and lock state.

    primitives
        List all C11 & inline-ASM memory-hierarchy interference primitives (including asm_micro).

    presets [--llc <KiB>] [--cores <N>]
        List C_LLC-normalized contention scenario presets.

    c-library
        List built-in and custom C benchmark programs available for CPU 0 / batch runs.

    gen-c [--victim <kind[:kb[:iters]]>] [--c1 <spec>] [--c2 <spec>] [--c3 <spec>] [--rounds <R>]
        Synthesize full PMU-free C11 multicore synchronized runner source code.
        Core <spec> format: <primitive>[:<ws_kb>[:<stride_b>[:<mode>[:<duty_pct>]]]]
        Example: lab-ctl gen-c --victim sliding_window_2d:1024:4 --c1 asm_micro:1024:64:write:100 --c2 row_buffer:2048:4096:random:100

    gen-asm [--on-board] [--board <ID>] [--victim <kind[:kb[:iters]]>] [--c1 <spec>] [--c2 <spec>] [--c3 <spec>]
        Generate ARMv8-A AArch64 assembly listing (annotated offline or live board `gcc -O2 -S`).
        Example: lab-ctl gen-asm --c1 asm_micro:1024:64:read_write --c2 tlb:2048:4096:write

    sweep [--type <orthogonal_channels|preset_pack|ws_llc_sweep|core_scaling|duty_sweep|stride_sweep>] [--llc <KiB>] [--prim <key>]
        Preview auto-generated batch sweep configuration queue as a formatted table.

    ledger [--board <ID>] [--channel <CH>] [--sort <hwm_if|if_trim|p95_if|cv_pct>] [--top <N>] [--live-only]
        Query unified experiment data ledger with trimmed IF, P95, HWM, and CV%.

    status [--board <ID>]
        Inspect recent single contention runs and batch matrix jobs.

    run [--board <ID>] [--name <title>] [--rounds <R>] [--pmu] [--victim <spec>] [--c1 <spec>] [--c2 <spec>] [--c3 <spec>]
        Deploy and start a paired Solo / Idle-BG / Co-Run measurement on the target board (fail-fast).

    batch [--board <ID>] [--name <title>] [--progs <k1,k2,...>] [--sweep <type>] [--rounds <R>] [--cooldown <ms>]
        Compile once and launch an M-programs x N-configs unattended batch matrix job on the target board.

    ssh [--board <ID>] "<shell_command>"
        Execute a single read-only diagnostic shell probe on the target board (0 retries, fail-fast).
"""


def _parse_victim_spec(raw: str) -> VictimWorkloadConfig:
    parts = [p.strip() for p in raw.split(":") if p.strip()]
    kind = parts[0] if parts else "sliding_window_2d"
    ws_kb = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 1024
    iters = int(parts[2]) if len(parts) >= 3 and parts[2].isdigit() else 4
    return VictimWorkloadConfig(
        kind=kind,
        working_set_kb=max(32, min(65536, ws_kb)),
        iterations=max(1, min(500, iters)),
    )


def _parse_core_spec(core_id: int, raw: str | None) -> CoreInterfererConfig:
    if not raw or raw.strip().lower() in ("idle", "off", "none", "0"):
        return CoreInterfererConfig(
            core_id=core_id,
            enabled=False,
            primitive="cache",
            working_set_kb=1024,
            stride_bytes=64,
            access_mode="write",
            duty_pct=100,
        )
    parts = [p.strip() for p in raw.split(":")]
    prim = parts[0] if parts and parts[0] else "cache"
    ws_kb = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 1024
    stride = int(parts[2]) if len(parts) >= 3 and parts[2].isdigit() else (4096 if prim in ("row_buffer", "tlb") else 64)
    mode = parts[3] if len(parts) >= 4 and parts[3] else "write"
    duty = int(parts[4]) if len(parts) >= 5 and parts[4].isdigit() else 100
    return CoreInterfererConfig(
        core_id=core_id,
        enabled=True,
        primitive=prim,
        working_set_kb=max(16, min(65536, ws_kb)),
        stride_bytes=max(8, min(65536, stride)),
        access_mode=mode,
        duty_pct=max(10, min(100, duty)),
    )


def _extract_flags(tokens: list[str]) -> tuple[dict[str, str], set[str], list[str]]:
    kv: dict[str, str] = {}
    bool_flags: set[str] = set()
    positional: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.startswith("--"):
            key = tok[2:]
            if "=" in key:
                k, v = key.split("=", 1)
                kv[k] = v
                i += 1
            elif i + 1 < len(tokens) and not tokens[i + 1].startswith("--"):
                kv[key] = tokens[i + 1]
                i += 2
            else:
                bool_flags.add(key)
                i += 1
        elif tok.startswith("-") and len(tok) == 2:
            key = tok[1:]
            if i + 1 < len(tokens) and not tokens[i + 1].startswith("-"):
                kv[key] = tokens[i + 1]
                i += 2
            else:
                bool_flags.add(key)
                i += 1
        else:
            positional.append(tok)
            i += 1
    return kv, bool_flags, positional


def _build_spec_from_flags(
    board_id: int,
    kv: dict[str, str],
    bool_flags: set[str],
    default_name: str = "CLI Contention Run",
) -> ContentionExperimentSpec:
    victim = _parse_victim_spec(kv.get("victim", "sliding_window_2d:1024:4"))
    c1 = _parse_core_spec(1, kv.get("c1", "asm_micro:1024:64:write:100"))
    c2 = _parse_core_spec(2, kv.get("c2", "row_buffer:2048:4096:random:100"))
    c3 = _parse_core_spec(3, kv.get("c3", "tlb:2048:4096:write:100"))
    interferers = [c1, c2, c3]
    for extra_cid in range(4, 8):
        key = f"c{extra_cid}"
        if key in kv:
            interferers.append(_parse_core_spec(extra_cid, kv[key]))

    rounds = int(kv.get("rounds", "6")) if kv.get("rounds", "6").isdigit() else 6
    return ContentionExperimentSpec(
        name=kv.get("name", default_name),
        board_id=max(1, board_id),
        rounds=max(3, min(30, rounds)),
        collect_pmu=("pmu" in bool_flags),
        victim=victim,
        interferers=interferers,
    )


async def execute_lab_cli_command(
    db: AsyncSession,
    user: User,
    req: CliExecRequest,
) -> dict[str, Any]:
    raw_line = req.command.strip()
    try:
        tokens = shlex.split(raw_line)
    except ValueError as exc:
        return {
            "command": raw_line,
            "exit_code": 2,
            "output_lang": "text",
            "output": f"lab-ctl: syntax error in quoted arguments: {exc}",
        }

    if not tokens:
        return {"command": raw_line, "exit_code": 0, "output_lang": "text", "output": CLI_HELP_TEXT}

    if tokens[0] in ("lab-ctl", "./lab-ctl", "cli/lab-ctl", "lab_cli.py"):
        tokens = tokens[1:]
    if not tokens or tokens[0] in ("help", "--help", "-h"):
        return {"command": raw_line, "exit_code": 0, "output_lang": "text", "output": CLI_HELP_TEXT}

    subcmd = tokens[0].lower()
    kv, bool_flags, positional = _extract_flags(tokens[1:])
    target_board_id = int(kv["board"]) if "board" in kv and kv["board"].isdigit() else (req.board_id or 1)

    if subcmd == "boards":
        rows = (await db.execute(select(Board).where(Board.is_active == True).order_by(Board.id))).scalars().all()
        if not rows:
            return {"command": raw_line, "exit_code": 0, "output_lang": "text", "output": "(no active boards registered)"}
        lines = [
            f"{'ID':<4} {'NAME':<18} {'STATUS':<9} {'HOST':<22} {'CORES':<6} {'LLC_KiB':<9} {'TEMP':<7} {'LOCK'}",
            "-" * 92,
        ]
        for b in rows:
            hw = parse_hw_info_json(b.hw_info)
            cores = str(hw.get("cpu_cores") or "-")
            llc = str(hw.get("llc_kb") or "-")
            temp = f"{hw['temp_c']}C" if hw.get("temp_c") is not None else "-"
            host_str = f"{b.username}@{b.host}:{b.port}" if b.host else (b.ssh_alias or "-")
            lock_str = f"uid={b.locked_by}" if b.locked_by else "free"
            lines.append(
                f"{b.id:<4} {b.name[:17]:<18} {b.status:<9} {host_str[:21]:<22} {cores:<6} {llc:<9} {temp:<7} {lock_str}"
            )
        return {"command": raw_line, "exit_code": 0, "output_lang": "text", "output": "\n".join(lines)}

    if subcmd == "primitives":
        lines = [
            f"{'KEY':<15} {'WS_VALID(KiB)':<14} {'STRIDE_VALID(B)':<16} {'REC_DEFAULT':<23} {'MODES':<28} {'LABEL'}",
            "-" * 124,
        ]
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
            lines.append(
                f"{p['key']:<15} {ws_txt:<14} {st_txt:<16} {rec_txt:<23} {md_txt:<28} {p['label']}"
            )
        lines.append(
            "\nVictim CPU 0 Bounds: working_set_kb=32~65536 KiB, iterations=1~500, rounds=3~20 | Templates: "
            + ", ".join(f"{t['key']}({t['default_kb']}KiB)" for t in VICTIM_TEMPLATES)
        )
        return {"command": raw_line, "exit_code": 0, "output_lang": "text", "output": "\n".join(lines)}

    if subcmd == "presets":
        llc_kb = int(kv.get("llc", "1024")) if kv.get("llc", "1024").isdigit() else 1024
        cores_n = int(kv.get("cores", "4")) if kv.get("cores", "4").isdigit() else 4
        presets = get_scenario_presets(llc_kb=llc_kb, total_cores=cores_n)
        lines = [
            f"# Scenario Presets (C_LLC={llc_kb} KiB, Total Cores={cores_n})",
            f"{'KEY':<24} {'CORES_SPEC':<46} {'TITLE'}",
            "-" * 100,
        ]
        for pr in presets:
            cspec = " ".join(
                f"C{c['core_id']}:{c['primitive']}({c['working_set_kb']}K,{c['stride_bytes']}B,{c['access_mode']})"
                for c in pr["interferers"]
                if c.get("enabled", True)
            ) or "ALL_IDLE"
            lines.append(f"{pr['key']:<24} {cspec[:45]:<46} {pr['name']}")
        return {"command": raw_line, "exit_code": 0, "output_lang": "text", "output": "\n".join(lines)}

    if subcmd in ("c-library", "progs"):
        progs = await list_all_c_programs(db)
        lines = [
            f"{'KEY':<22} {'CAT':<14} {'WS_KiB':<8} {'ITERS':<6} {'SENSITIVITY'}",
            "-" * 92,
        ]
        for p in progs:
            lines.append(
                f"{str(p['key'])[:21]:<22} {str(p['category'])[:13]:<14} {p['working_set_kb']:<8} {p['default_iters']:<6} {str(p['sensitivity_tags'])[:38]}"
            )
        return {"command": raw_line, "exit_code": 0, "output_lang": "text", "output": "\n".join(lines)}

    if subcmd == "gen-c":
        spec = _build_spec_from_flags(target_board_id, kv, bool_flags, default_name="CLI Generated C11 Runner")
        c_src = generate_contention_c_source(spec)
        return {
            "command": raw_line,
            "exit_code": 0,
            "output_lang": "c",
            "output": c_src,
        }

    if subcmd == "gen-asm":
        on_board = ("on-board" in bool_flags) or ("live" in bool_flags)
        spec = _build_spec_from_flags(target_board_id, kv, bool_flags, default_name="CLI ARM64 ASM Inspect")
        board_obj: Board | None = None
        if on_board:
            perms = await get_effective_permissions(user, db)
            if "boards:exec" not in perms and "experiments:run" not in perms:
                return {
                    "command": raw_line,
                    "exit_code": 1,
                    "output_lang": "text",
                    "output": "lab-ctl gen-asm --on-board: permission denied (boards:exec or experiments:run required).",
                }
            board_obj = await db.get(Board, target_board_id)
            if not board_obj or not board_obj.is_active:
                return {
                    "command": raw_line,
                    "exit_code": 1,
                    "output_lang": "text",
                    "output": f"lab-ctl gen-asm: board id={target_board_id} not found or inactive.",
                }
            try:
                await verify_board_exclusive_access(db, board_obj, user, require_booking=True)
            except Exception as exc:
                detail = getattr(exc, "detail", str(exc))
                return {
                    "command": raw_line,
                    "exit_code": 1,
                    "output_lang": "text",
                    "output": f"lab-ctl gen-asm --on-board blocked (fail-fast): {detail}",
                }
        try:
            res = await generate_arm64_asm_listing(spec, board=board_obj, compile_on_board=on_board)
        except Exception as exc:
            return {
                "command": raw_line,
                "exit_code": 1,
                "output_lang": "text",
                "output": f"lab-ctl gen-asm failed: {exc}",
            }
        return {
            "command": raw_line,
            "exit_code": 0,
            "output_lang": "asm",
            "output": res["asm_source"],
            "meta": {"mode": res["mode"], "arch": res["arch"]},
        }

    if subcmd == "sweep":
        sw_type = kv.get("type", "orthogonal_channels")
        llc_kb = int(kv.get("llc", "1024")) if kv.get("llc", "1024").isdigit() else 1024
        cores_n = int(kv.get("cores", "4")) if kv.get("cores", "4").isdigit() else 4
        base_prim = kv.get("prim", "cache")
        try:
            cfgs = generate_sweep_configs(
                BatchSweepRequest(
                    sweep_type=sw_type,  # type: ignore[arg-type]
                    llc_kb=llc_kb,
                    total_cores=cores_n,
                    base_primitive=base_prim,
                    active_cores=max(1, cores_n - 1),
                )
            )
        except Exception as exc:
            return {"command": raw_line, "exit_code": 1, "output_lang": "text", "output": f"lab-ctl sweep error: {exc}"}
        lines = [
            f"# Sweep Queue ({sw_type}, C_LLC={llc_kb} KiB, Count={len(cfgs)})",
            f"{'#':<4} {'LABEL':<34} {'TAG':<16} {'PER-CORE_VECTOR'}",
            "-" * 102,
        ]
        for idx, c in enumerate(cfgs, start=1):
            vec = " | ".join(
                f"C{ic['core_id']}:{ic['primitive']}:{ic['working_set_kb']}K:{ic['stride_bytes']}B:{ic.get('duty_pct', 100)}%"
                for ic in c["interferers"]
                if ic.get("enabled", True)
            ) or "IDLE"
            lines.append(f"{idx:<4} {str(c['label'])[:33]:<34} {str(c.get('source_tag', ''))[:15]:<16} {vec}")
        return {"command": raw_line, "exit_code": 0, "output_lang": "text", "output": "\n".join(lines)}

    if subcmd == "ledger":
        include_ref = "live-only" not in bool_flags
        b_filter = int(kv["board"]) if "board" in kv and kv["board"].isdigit() else None
        payload = await query_unified_data_ledger(db=db, board_id=b_filter, include_reference=include_ref)
        rows = list(payload.get("rows") or [])
        ch_filter = kv.get("channel", "").strip().lower()
        if ch_filter:
            rows = [r for r in rows if ch_filter in str(r.get("dominant_channel", "")).lower()]
        sort_key = kv.get("sort", "hwm_if")
        if sort_key not in ("hwm_if", "if_trim", "p95_if", "cv_pct", "mean_ms", "hwm_ms"):
            sort_key = "hwm_if"
        rows.sort(key=lambda r: float(r.get(sort_key) or 0.0), reverse=True)
        top_n = int(kv.get("top", "12")) if kv.get("top", "12").isdigit() else 12
        rows = rows[: max(1, min(60, top_n))]

        lines = [
            f"# Unified Experiment Data Ledger (total={payload.get('total_count', 0)}, live={payload.get('live_count', 0)}, showing={len(rows)}, sort={sort_key})",
            f"{'SRC':<8} {'PROGRAM':<18} {'CHANNEL':<13} {'CORES':<5} {'SOLO_ms':<9} {'MEAN_ms':<9} {'HWM_ms':<9} {'IF_trim':<8} {'HWM_IF':<8} {'CV%'}",
            "-" * 106,
        ]
        for r in rows:
            lines.append(
                f"{str(r['source_kind'])[:7]:<8} {str(r['program_name'])[:17]:<18} {str(r['dominant_channel'])[:12]:<13} "
                f"{r['active_cores']:<5} {r['solo_ms']:<9.3f} {r['mean_ms']:<9.3f} {r['hwm_ms']:<9.3f} "
                f"{r['if_trim']:<7.3f}x {r['hwm_if']:<7.3f}x {r['cv_pct']:.2f}%"
            )
        return {"command": raw_line, "exit_code": 0, "output_lang": "text", "output": "\n".join(lines)}

    if subcmd == "status":
        r_stmt = select(ContentionRun).order_by(ContentionRun.created_at.desc()).limit(6)
        b_stmt = select(BatchContentionJob).order_by(BatchContentionJob.created_at.desc()).limit(6)
        if "board" in kv and kv["board"].isdigit():
            bid = int(kv["board"])
            r_stmt = r_stmt.where(ContentionRun.board_id == bid)
            b_stmt = b_stmt.where(BatchContentionJob.board_id == bid)
        runs = (await db.execute(r_stmt)).scalars().all()
        batches = (await db.execute(b_stmt)).scalars().all()
        lines = ["# Recent Single Contention Runs"]
        if not runs:
            lines.append("  (none)")
        for r in runs:
            lines.append(f"  [RUN #{r.id}] board={r.board_id} status={r.status:<10} name={r.name} {r.error_reason or ''}")
        lines.append("\n# Recent Unattended Batch Matrix Jobs")
        if not batches:
            lines.append("  (none)")
        for bj in batches:
            lines.append(f"  [BATCH #{bj.id}] board={bj.board_id} status={bj.status:<10} name={bj.name} {bj.error_reason or ''}")
        return {"command": raw_line, "exit_code": 0, "output_lang": "text", "output": "\n".join(lines)}

    if subcmd == "run":
        perms = await get_effective_permissions(user, db)
        if "experiments:run" not in perms:
            return {"command": raw_line, "exit_code": 1, "output_lang": "text", "output": "lab-ctl run: permission denied (experiments:run required)."}
        spec = _build_spec_from_flags(target_board_id, kv, bool_flags, default_name="CLI Paired Contention Run")
        try:
            row = await launch_contention_measurement(db, spec, user)
        except Exception as exc:
            detail = getattr(exc, "detail", str(exc))
            return {"command": raw_line, "exit_code": 1, "output_lang": "text", "output": f"lab-ctl run failed (fail-fast): {detail}"}
        return {
            "command": raw_line,
            "exit_code": 0,
            "output_lang": "text",
            "output": (
                f"[LAUNCHED] ContentionRun #{row.id} on board_id={row.board_id}\n"
                f"  name   : {row.name}\n"
                f"  rounds : {spec.rounds} paired rounds (Solo -> Idle-BG -> Co-Run)\n"
                f"  victim : {spec.victim.kind} ({spec.victim.working_set_kb} KiB, iters={spec.victim.iterations})\n"
                f"  poll   : run `lab-ctl status --board {row.board_id}` or view live chart in Studio."
            ),
            "meta": {"run_id": row.id, "board_id": row.board_id},
        }

    if subcmd == "batch":
        perms = await get_effective_permissions(user, db)
        if "experiments:run" not in perms:
            return {"command": raw_line, "exit_code": 1, "output_lang": "text", "output": "lab-ctl batch: permission denied (experiments:run required)."}
        board_obj = await db.get(Board, target_board_id)
        llc_kb = 1024
        cores_n = 4
        if board_obj:
            hw = parse_hw_info_json(board_obj.hw_info)
            llc_kb = max(128, int(hw.get("llc_kb") or 1024))
            cores_n = max(2, int(hw.get("cpu_cores") or 4))
        progs_raw = kv.get("progs", "disparity_2d,mser_region")
        prog_keys = [p.strip() for p in progs_raw.split(",") if p.strip()]
        sw_type = kv.get("sweep", "orthogonal_channels")
        rounds = int(kv.get("rounds", "5")) if kv.get("rounds", "5").isdigit() else 5
        cooldown = int(kv.get("cooldown", "80")) if kv.get("cooldown", "80").isdigit() else 80
        cfgs = generate_sweep_configs(
            BatchSweepRequest(
                sweep_type=sw_type,  # type: ignore[arg-type]
                llc_kb=llc_kb,
                total_cores=cores_n,
                base_primitive=kv.get("prim", "cache"),
                active_cores=max(1, cores_n - 1),
            )
        )
        try:
            job = await start_batch_job(
                db,
                BatchLaunchRequest(
                    name=kv.get("name", f"CLI Batch ({sw_type})"),
                    board_id=target_board_id,
                    program_keys=prog_keys,
                    configs=cfgs,  # type: ignore[arg-type]
                    rounds_per_pair=max(3, min(20, rounds)),
                    cooldown_ms=max(0, min(2000, cooldown)),
                ),
                user,
            )
        except Exception as exc:
            detail = getattr(exc, "detail", str(exc))
            return {"command": raw_line, "exit_code": 1, "output_lang": "text", "output": f"lab-ctl batch failed (fail-fast): {detail}"}
        return {
            "command": raw_line,
            "exit_code": 0,
            "output_lang": "text",
            "output": (
                f"[LAUNCHED] BatchContentionJob #{job.id} on board_id={job.board_id}\n"
                f"  matrix : {len(prog_keys)} programs x {len(cfgs)} configs x {rounds} rounds\n"
                f"  poll   : run `lab-ctl status --board {job.board_id}` or open Batch Runner."
            ),
            "meta": {"batch_job_id": job.id, "board_id": job.board_id},
        }

    if subcmd == "ssh":
        perms = await get_effective_permissions(user, db)
        if "boards:exec" not in perms:
            return {"command": raw_line, "exit_code": 1, "output_lang": "text", "output": "lab-ctl ssh: permission denied (boards:exec required)."}
        shell_cmd = " ".join(positional).strip() or kv.get("cmd", "").strip()
        if not shell_cmd:
            return {"command": raw_line, "exit_code": 2, "output_lang": "text", "output": 'Usage: lab-ctl ssh [--board <ID>] "<shell_command>"'}
        board_obj = await db.get(Board, target_board_id)
        if not board_obj or not board_obj.is_active:
            return {"command": raw_line, "exit_code": 1, "output_lang": "text", "output": f"lab-ctl ssh: board id={target_board_id} not found."}
        try:
            await verify_board_exclusive_access(db, board_obj, user, require_booking=True)
        except Exception as exc:
            detail = getattr(exc, "detail", str(exc))
            return {"command": raw_line, "exit_code": 1, "output_lang": "text", "output": f"lab-ctl ssh blocked: {detail}"}
        out = await board_manager.exec_on_board(board_obj, shell_cmd, timeout=15)
        is_err = out.startswith("错误:")
        return {
            "command": raw_line,
            "exit_code": 1 if is_err else 0,
            "output_lang": "text",
            "output": out,
        }

    return {
        "command": raw_line,
        "exit_code": 127,
        "output_lang": "text",
        "output": f"lab-ctl: unknown subcommand '{subcmd}'. Run `lab-ctl help` for available commands.",
    }
