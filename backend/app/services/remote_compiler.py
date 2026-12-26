"""统一远程编译与宿主机交叉编译兜底引擎 + 无外网直连开发板 SSH 隧道代理一键装 GCC 服务

解决两类核心实验室现场痛点：
1. 新接入开发板（如 Ubuntu 24.04 for Raspberry Pi 5）默认未预装 `gcc`，直接运行单板或多板压测报
   `bash: gcc: command not found`：
   - 优先检测板端 `gcc` / `clang` / `cc` 原生编译器；
   - 若板端无任何 C 编译器，自动透明降级为**宿主机（本机或 WSL Ubuntu）同架构交叉编译器**
     （如 `aarch64-linux-gnu-gcc` / `arm-linux-gnueabihf-gcc` / `riscv64-linux-gnu-gcc` / `gcc`），
     编译出原生目标架构 ELF 可执行文件后 gzip 流式直传至板端 `/dev/shm` 或 `/tmp` 运行！
     若目标板 glibc 版本低于交叉工具链导致动态链接失败，自动以 `-static` 静态链接重编上传。
2. 网线直连宿主机（如 `192.168.137.x`）的开发板本身无外网路由，且 `sudo` 需要密码，无法直接 `apt install gcc`：
   - 提供 `install_board_gcc_with_ssh_proxy`：在宿主机临时启动本地异步 HTTP/HTTPS CONNECT 转发代理，
     通过 SSH 反向端口转发 (`-R 127.0.0.1:0 -> host_proxy`) 把宿主机外网共享给板端 `apt-get` / `apk` / `dnf`，
     并通过 stdin 安全喂入一次性 `sudo` 密码完成板端原生 `gcc` + `libc6-dev` 安装。
"""
from __future__ import annotations

import asyncio
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import tempfile
from typing import Any

from app.models.board import Board
from app.services.board_discovery import parse_hw_info_json
from app.services.board_manager import board_manager, open_ssh_with_optional_jump


# 缓存宿主机可用交叉编译工具链，避免每次编译重复探测 WSL
_HOST_CROSS_CACHE: dict[str, dict[str, Any] | None] = {}


def _normalize_arch(raw_arch: str) -> str:
    a = (raw_arch or "aarch64").strip().lower()
    if a in ("aarch64", "arm64", "armv8", "armv8-a", "armv8l"):
        return "aarch64"
    if a in ("x86_64", "amd64", "x64"):
        return "x86_64"
    if a.startswith("armv7") or a in ("armhf", "arm", "armv6l"):
        return "armhf"
    if "riscv64" in a:
        return "riscv64"
    return a


def _win_to_wsl_path(win_path: str) -> str:
    ap = os.path.abspath(win_path).replace("\\", "/")
    if len(ap) >= 2 and ap[1] == ":":
        return f"/mnt/{ap[0].lower()}{ap[2:]}"
    return ap


def _arch_toolchain_candidates(norm_arch: str) -> list[tuple[str, str, str]]:
    """返回 (gcc_bin, objdump_bin, size_bin) 候选前缀列表"""
    if norm_arch == "aarch64":
        return [
            ("aarch64-linux-gnu-gcc", "aarch64-linux-gnu-objdump", "aarch64-linux-gnu-size"),
        ]
    if norm_arch == "armhf":
        return [
            ("arm-linux-gnueabihf-gcc", "arm-linux-gnueabihf-objdump", "arm-linux-gnueabihf-size"),
        ]
    if norm_arch == "riscv64":
        return [
            ("riscv64-linux-gnu-gcc", "riscv64-linux-gnu-objdump", "riscv64-linux-gnu-size"),
        ]
    if norm_arch == "x86_64":
        return [
            ("x86_64-linux-gnu-gcc", "x86_64-linux-gnu-objdump", "x86_64-linux-gnu-size"),
            ("gcc", "objdump", "size"),
        ]
    return []


def _list_wsl_distros() -> list[str]:
    if platform.system().lower() != "windows" or not shutil.which("wsl"):
        return []
    try:
        proc = subprocess.run(["wsl", "-l", "-q"], capture_output=True, timeout=15, check=False)
        out_b = proc.stdout or b""
        raw = out_b.decode("utf-16-le", errors="ignore") if b"\x00" in out_b else out_b.decode("utf-8", errors="ignore")
        names = [
            ln.strip().lstrip("\ufeff")
            for ln in raw.splitlines()
            if ln.strip() and "docker-desktop" not in ln.lower()
        ]
        # 优先 Ubuntu-22.04 / Ubuntu
        names.sort(key=lambda n: (0 if "ubuntu-22.04" in n.lower() else (1 if "ubuntu" in n.lower() else 2), n))
        return names
    except Exception:
        return []


def get_host_cross_toolchain_sync(target_arch: str) -> dict[str, Any] | None:
    """同步检测宿主机（含 Windows WSL Linux 子系统）是否存在可编译目标架构 Linux ELF 的 GCC 交叉工具链"""
    norm_arch = _normalize_arch(target_arch)
    cached = _HOST_CROSS_CACHE.get(norm_arch)
    if cached is not None:
        return cached

    candidates = _arch_toolchain_candidates(norm_arch)
    sys_name = platform.system().lower()

    # 1. Linux 宿主机本地 PATH 直接查找
    if sys_name == "linux":
        host_machine = _normalize_arch(platform.machine())
        for cc_bin, obj_bin, sz_bin in candidates:
            if cc_bin == "gcc" and host_machine != norm_arch:
                continue
            if shutil.which(cc_bin):
                try:
                    vp = subprocess.run([cc_bin, "-dumpfullversion", "-dumpversion"], capture_output=True, text=True, timeout=3)
                    ver = (vp.stdout or "").strip() or "host"
                except Exception:
                    ver = "host"
                info = {
                    "runner": "native",
                    "distro": "",
                    "arch": norm_arch,
                    "cc": cc_bin,
                    "objdump": obj_bin if shutil.which(obj_bin) else "objdump",
                    "size": sz_bin if shutil.which(sz_bin) else "size",
                    "label": f"{cc_bin} {ver} (宿主机交叉编译)",
                }
                _HOST_CROSS_CACHE[norm_arch] = info
                return info

    # 2. Windows 宿主机探测 WSL 发行版中的交叉编译工具链（WSL2 冷唤醒首次约需 5~10s，放宽超时至 20s 且不永久负缓存）
    if sys_name == "windows":
        for distro in _list_wsl_distros():
            for cc_bin, obj_bin, sz_bin in candidates:
                try:
                    chk = subprocess.run(
                        ["wsl", "-d", distro, "-e", cc_bin, "-dumpfullversion", "-dumpversion"],
                        capture_output=True,
                        text=True,
                        timeout=20,
                        check=False,
                    )
                    if chk.returncode == 0 and (chk.stdout or "").strip():
                        ver = (chk.stdout or "").strip().splitlines()[0]
                        info = {
                            "runner": "wsl",
                            "distro": distro,
                            "arch": norm_arch,
                            "cc": cc_bin,
                            "objdump": obj_bin,
                            "size": sz_bin,
                            "label": f"{cc_bin} {ver} (WSL {distro} 交叉编译)",
                        }
                        _HOST_CROSS_CACHE[norm_arch] = info
                        return info
                except Exception:
                    continue

    return None


def describe_board_effective_compiler(board: Board | None) -> dict[str, Any]:
    """返回板卡当前有效的编译就绪状态（板端原生 GCC vs 宿主机交叉编译自动兜底 vs 均未就绪）"""
    if board is None:
        return {
            "has_board_gcc": False,
            "board_gcc_ver": "",
            "has_host_cross": False,
            "host_cross_label": "",
            "effective_label": "未选开发板",
            "ready": False,
        }
    hw = parse_hw_info_json(board.hw_info)
    board_gcc = str(hw.get("gcc_ver") or "").strip()
    if board_gcc.lower() == "gcc":
        # 旧版占位默认值需以 has_board_gcc 判定为准
        if hw.get("has_board_gcc") is False:
            board_gcc = ""
    has_board = bool(board_gcc)
    arch = str(hw.get("arch") or "aarch64")
    cross = get_host_cross_toolchain_sync(arch)
    has_cross = cross is not None
    cross_lbl = cross["label"] if cross else ""
    if has_board:
        eff = board_gcc
    elif has_cross:
        eff = f"板端未装GCC · 已启用 {cross_lbl}"
    else:
        eff = "未安装 GCC（请点击一键安装）"
    return {
        "has_board_gcc": has_board,
        "board_gcc_ver": board_gcc,
        "has_host_cross": has_cross,
        "host_cross_label": cross_lbl,
        "effective_label": eff,
        "ready": has_board or has_cross,
    }


def _invoke_toolchain_cmd_sync(tc: dict[str, Any], tool_bin: str, args_with_paths: list[tuple[str, bool]], timeout: int = 35) -> tuple[int, bytes, str]:
    """在宿主机或 WSL 中直接调用交叉编译器/工具。
    args_with_paths: [(arg_str, is_local_file_path), ...]
    """
    mapped_args: list[str] = []
    is_wsl = tc["runner"] == "wsl"
    for val, is_path in args_with_paths:
        mapped_args.append(_win_to_wsl_path(val) if (is_wsl and is_path) else val)

    if is_wsl:
        full_cmd = ["wsl", "-d", tc["distro"], "-e", tool_bin, *mapped_args]
    else:
        full_cmd = [tool_bin, *mapped_args]

    proc = subprocess.run(full_cmd, capture_output=True, timeout=timeout, check=False)
    err_txt = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
    return proc.returncode, (proc.stdout or b""), err_txt


def _split_flags(flags_str: str, cross_cpu_hint: str = "") -> list[str]:
    try:
        raw = [tok for tok in shlex.split(flags_str or "") if tok]
    except ValueError:
        raw = [tok for tok in (flags_str or "").split() if tok]
    if not cross_cpu_hint:
        return raw
    # 交叉编译在 x86_64 宿主机运行时不支持 -mcpu=native / -march=native，自动映射为目标板真实微架构
    out: list[str] = []
    for tok in raw:
        if tok in ("-mcpu=native", "-mtune=native", "-march=native"):
            if cross_cpu_hint != "generic":
                out.append(f"-mcpu={cross_cpu_hint}")
        else:
            out.append(tok)
    return out


def _infer_cross_mcpu(board: Board | None, arch: str) -> str:
    norm = _normalize_arch(arch)
    if norm != "aarch64" or board is None:
        return "generic"
    hw = parse_hw_info_json(board.hw_info)
    txt = f"{hw.get('cpu_name', '')} {hw.get('model', '')} {(hw.get('memory_topology') or {}).get('uarch', '')}".lower()
    if "a76" in txt or "raspberry pi 5" in txt or "bcm2712" in txt:
        return "cortex-a76"
    if "a72" in txt or "raspberry pi 4" in txt or "bcm2711" in txt:
        return "cortex-a72"
    if "a55" in txt:
        return "cortex-a55"
    if "a53" in txt:
        return "cortex-a53"
    return "generic"


async def probe_board_compiler_and_arch(board: Board) -> tuple[str, str]:
    """单次轻量探测板端可用 C 编译器命令 (gcc/clang/cc 或空串) 与架构 (uname -m)"""
    probe_cmd = (
        "export LC_ALL=C PATH=\"/usr/local/bin:/usr/bin:/bin:$PATH\"; "
        "echo \"__A__=$(uname -m 2>/dev/null)\"; "
        "if command -v gcc >/dev/null 2>&1; then echo \"__C__=gcc\"; "
        "elif command -v clang >/dev/null 2>&1; then echo \"__C__=clang\"; "
        "elif command -v cc >/dev/null 2>&1; then echo \"__C__=cc\"; "
        "else echo \"__C__=\"; fi"
    )
    out = await board_manager.exec_on_board(board, probe_cmd, timeout=8, connect_timeout=5.0)
    if out.startswith("错误:"):
        raise RuntimeError(out)
    hw = parse_hw_info_json(board.hw_info)
    arch = str(hw.get("arch") or "aarch64")
    cc = ""
    for ln in out.splitlines():
        s = ln.strip()
        if s.startswith("__A__="):
            v = s.split("=", 1)[1].strip()
            if v:
                arch = v
        elif s.startswith("__C__="):
            cc = s.split("=", 1)[1].strip()
    return cc, arch


def _cross_compile_units_sync(
    tc: dict[str, Any],
    units: list[dict[str, Any]],
    main_c_source: str,
    main_flags: str = "-O2 -std=c11 -pthread",
    extra_libs: list[str] | None = None,
    static_link: bool = False,
    extract_unit_obj_meta: bool = False,
    cpu_hint: str = "generic",
) -> tuple[bool, bytes, str, dict[int, dict[str, int]]]:
    """在宿主机临时目录执行单文件或多目标文件交叉编译，返回 (ok, elf_bytes, log_or_err, obj_meta_map)"""
    libs = extra_libs if extra_libs is not None else ["-lm"]
    obj_meta: dict[int, dict[str, int]] = {}

    with tempfile.TemporaryDirectory(prefix="lo_xc_") as tmpdir:
        obj_paths: list[str] = []
        for idx, u in enumerate(units):
            u_c = os.path.join(tmpdir, f"u_{idx}.c")
            u_o = os.path.join(tmpdir, f"u_{idx}.o")
            with open(u_c, "w", encoding="utf-8", newline="\n") as f:
                f.write(u["source"])
            u_args: list[tuple[str, bool]] = [(flg, False) for flg in _split_flags(u.get("flags") or "-O2", cpu_hint)]
            if "-std=" not in (u.get("flags") or ""):
                u_args.append(("-std=c11", False))
            u_args.extend([("-c", False), (u_c, True), ("-o", False), (u_o, True)])
            rc, _, err = _invoke_toolchain_cmd_sync(tc, tc["cc"], u_args, timeout=30)
            if rc != 0 or not os.path.isfile(u_o):
                return False, b"", f"子模块 u_{idx}.c 交叉编译失败 ({tc['cc']}): {err}", obj_meta
            obj_paths.append(u_o)

            if extract_unit_obj_meta:
                _, sz_out, _ = _invoke_toolchain_cmd_sync(tc, tc["size"], [("-A", False), (u_o, True)], timeout=10)
                code_bytes = 0
                for sln in sz_out.decode("utf-8", errors="ignore").splitlines():
                    sp = sln.split()
                    if len(sp) >= 2 and sp[0] == ".text" and sp[1].isdigit():
                        code_bytes = int(sp[1])
                        break
                _, dis_out, _ = _invoke_toolchain_cmd_sync(tc, tc["objdump"], [("-d", False), (u_o, True)], timeout=15)
                dis_txt = dis_out.decode("utf-8", errors="ignore")
                insns = len(re.findall(r"^\s+[0-9a-f]+:", dis_txt, flags=re.MULTILINE))
                simd = len(
                    re.findall(
                        r"([vq][0-9]+\.|\b(ld1|st1|ldp\s+q|stp\s+q|ldr\s+q|str\s+q|uaba|saba|uadalp|uaddlv|ushll|fmla|movi\s+v)\b)",
                        dis_txt,
                        flags=re.IGNORECASE,
                    )
                )
                spills = len(re.findall(r"\[(sp|x29)", dis_txt, flags=re.IGNORECASE))
                obj_meta[idx] = {
                    "code_bytes": code_bytes,
                    "insns": insns,
                    "simd_insns": simd,
                    "stack_spills": spills,
                }

        main_c = os.path.join(tmpdir, "main.c")
        out_bin = os.path.join(tmpdir, "out_bin")
        with open(main_c, "w", encoding="utf-8", newline="\n") as f:
            f.write(main_c_source)

        m_args: list[tuple[str, bool]] = [(flg, False) for flg in _split_flags(main_flags, cpu_hint)]
        if static_link and ("-static", False) not in m_args:
            m_args.append(("-static", False))
        m_args.append((main_c, True))
        for op in obj_paths:
            m_args.append((op, True))
        for lb in libs:
            m_args.append((lb, False))
        m_args.extend([("-o", False), (out_bin, True)])

        rc, _, err = _invoke_toolchain_cmd_sync(tc, tc["cc"], m_args, timeout=40)
        if rc != 0 or not os.path.isfile(out_bin):
            return False, b"", f"主程序交叉编译失败 ({tc['cc']}): {err}", obj_meta

        with open(out_bin, "rb") as f:
            elf_data = f.read()
        mode_note = "static" if static_link else "dynamic"
        return True, elf_data, f"[{tc['label']} · {mode_note}] 编译成功 ({len(elf_data)} bytes)", obj_meta


async def compile_and_deploy_on_board(
    board: Board,
    remote_bin_path: str,
    main_c_source: str,
    main_flags: str = "-O2 -std=c11 -pthread",
    units: list[dict[str, Any]] | None = None,
    extra_libs: list[str] | None = None,
    extract_unit_obj_meta: bool = False,
    timeout: int = 45,
) -> dict[str, Any]:
    """统一编译并部署 C 程序到目标开发板：
    - 若板端已装 gcc/clang/cc：直接在板端编译（零网络上传）；
    - 若板端未装任何 C 编译器（如 pi5 默认镜像）：自动调用宿主机/WSL 同架构 GCC 交叉编译并直传 ELF 可执行文件！
    返回: {
      "ok": bool,
      "mode": "board_native" | "host_cross",
      "compiler": str,
      "log": str,
      "error": str,
      "obj_meta": dict[int, dict[str, int]],
    }
    """
    unit_list = units or []
    libs = extra_libs if extra_libs is not None else ["-lm"]
    board_cc, arch = await probe_board_compiler_and_arch(board)
    work_dir = os.path.dirname(remote_bin_path.replace("\\", "/")) or "/tmp"

    # 路径 A：板端自带原生 C 编译器 (gcc / clang / cc)
    if board_cc:
        q_dir = shlex.quote(work_dir)
        q_bin = shlex.quote(remote_bin_path)
        lines: list[str] = [
            "export LC_ALL=C PATH=\"/usr/local/bin:/usr/bin:/bin:$PATH\"",
            f"mkdir -p {q_dir}",
        ]
        obj_files: list[str] = []
        for idx, u in enumerate(unit_list):
            u_c = f"{work_dir}/u_{idx}.c"
            u_o = f"{work_dir}/u_{idx}.o"
            delim = f"__EOF_RC_U{idx}__"
            u_flg = u.get("flags") or "-O2"
            std_part = "" if "-std=" in u_flg else "-std=c11"
            lines.append(f"cat <<'{delim}' > {shlex.quote(u_c)}\n{u['source']}\n{delim}")
            lines.append(f"{board_cc} {u_flg} {std_part} -c {shlex.quote(u_c)} -o {shlex.quote(u_o)} 2>&1")
            obj_files.append(shlex.quote(u_o))

        main_c = f"{work_dir}/main_entry.c"
        lines.append(f"cat <<'__EOF_RC_MAIN__' > {shlex.quote(main_c)}\n{main_c_source}\n__EOF_RC_MAIN__")
        objs_str = (" " + " ".join(obj_files)) if obj_files else ""
        libs_str = (" " + " ".join(libs)) if libs else ""
        lines.append(f"{board_cc} {main_flags} {shlex.quote(main_c)}{objs_str}{libs_str} -o {q_bin} 2>&1 && echo '__RC_BUILD_OK__'")

        if extract_unit_obj_meta and obj_files:
            for idx, q_o in enumerate(obj_files):
                lines.append(
                    f"SZ=$(size -A {q_o} 2>/dev/null | awk '/^\\.text/{{print $2}}'); "
                    f"INS=$(objdump -d {q_o} 2>/dev/null | grep -cE '^[[:space:]]+[0-9a-f]+:' || true); "
                    f"VEC=$(objdump -d {q_o} 2>/dev/null | grep -ciE '([vq][0-9]+\\.|\\b(ld1|st1|ldp[[:space:]]+q|stp[[:space:]]+q|ldr[[:space:]]+q|str[[:space:]]+q|uaba|saba|uadalp|uaddlv|ushll|fmla|movi[[:space:]]+v)\\b)' || true); "
                    f"SP=$(objdump -d {q_o} 2>/dev/null | grep -ciE '\\[(sp|x29)' || true); "
                    f"echo \"__RC_META__ {idx}|${{SZ:-0}}|${{INS:-0}}|${{VEC:-0}}|${{SP:-0}}\""
                )

        # 用 `set -e` 确保任意子编译失败立即中止
        script = "set -e\n" + "\n".join(lines)
        out = await board_manager.exec_on_board(board, script, timeout=timeout)
        if "__RC_BUILD_OK__" not in out:
            return {
                "ok": False,
                "mode": "board_native",
                "compiler": board_cc,
                "log": out,
                "error": out.strip()[:520] or f"板端 {board_cc} 编译失败",
                "obj_meta": {},
            }

        meta_map: dict[int, dict[str, int]] = {}
        for ln in out.splitlines():
            s = ln.strip()
            if s.startswith("__RC_META__"):
                parts = s[len("__RC_META__"):].strip().split("|")
                if len(parts) == 5:
                    meta_map[int(parts[0])] = {
                        "code_bytes": int(parts[1] or 0),
                        "insns": int(parts[2] or 0),
                        "simd_insns": int(parts[3] or 0),
                        "stack_spills": int(parts[4] or 0),
                    }
        return {
            "ok": True,
            "mode": "board_native",
            "compiler": board_cc,
            "log": out,
            "error": "",
            "obj_meta": meta_map,
        }

    # 路径 B：板端未安装 gcc/cc/clang -> 自动启用宿主机同架构交叉编译 + gzip 流式上传
    tc = await asyncio.to_thread(get_host_cross_toolchain_sync, arch)
    if tc is None:
        return {
            "ok": False,
            "mode": "none",
            "compiler": "",
            "log": "",
            "error": (
                f"板卡 {board.name} ({arch}) 未安装 gcc 编译环境，且服务器本机也未找到 {arch} 交叉编译器。"
                f"请在「开发板管理」卡片点击「📦 安装板端 GCC」一键安装。"
            ),
            "obj_meta": {},
        }

    cpu_hint = _infer_cross_mcpu(board, arch)
    ok_dyn, elf_bytes, xc_log, obj_meta = await asyncio.to_thread(
        _cross_compile_units_sync,
        tc,
        unit_list,
        main_c_source,
        main_flags,
        libs,
        False,
        extract_unit_obj_meta,
        cpu_hint,
    )
    if not ok_dyn:
        return {
            "ok": False,
            "mode": "host_cross",
            "compiler": tc["label"],
            "log": xc_log,
            "error": xc_log[:520],
            "obj_meta": obj_meta,
        }

    up_ok, up_msg = await board_manager.upload_gzipped_bytes_to_board(
        board, remote_bin_path, elf_bytes, mode="0755", timeout=25
    )
    if not up_ok:
        return {
            "ok": False,
            "mode": "host_cross",
            "compiler": tc["label"],
            "log": xc_log,
            "error": f"交叉编译二进制上传至 {board.name} 失败: {up_msg}",
            "obj_meta": obj_meta,
        }

    # 轻量检查板端动态链接器能否解析全部 GLIBC 符号（若目标板为旧版 glibc / musl，自动回退 -static 重编上传）
    ldd_chk = await board_manager.exec_on_board(
        board,
        f"ldd {shlex.quote(remote_bin_path)} 2>&1 || true",
        timeout=6,
    )
    if "not found" in ldd_chk.lower() or "GLIBC_" in ldd_chk:
        ok_st, st_bytes, st_log, obj_meta2 = await asyncio.to_thread(
            _cross_compile_units_sync,
            tc,
            unit_list,
            main_c_source,
            main_flags,
            libs,
            True,
            extract_unit_obj_meta,
            cpu_hint,
        )
        if ok_st:
            up_ok2, up_msg2 = await board_manager.upload_gzipped_bytes_to_board(
                board, remote_bin_path, st_bytes, mode="0755", timeout=30
            )
            if up_ok2:
                xc_log = st_log
                obj_meta = obj_meta2

    return {
        "ok": True,
        "mode": "host_cross",
        "compiler": tc["label"],
        "log": f"[板端 {board.name} 未安装 gcc，已自动启用 {tc['label']} 并直传 ELF 二进制]\n{xc_log}",
        "error": "",
        "obj_meta": obj_meta,
    }


def _cross_extract_asm_or_objdump_sync(
    tc: dict[str, Any],
    c_source: str,
    flags: str,
    fmt: str = "asm",
    cpu_hint: str = "generic",
) -> tuple[bool, str, int | None, str]:
    """在宿主机用交叉编译器提取 `-S` 汇编或 `-c` + `objdump -d -l` 反汇编与 `.text` 字节数"""
    with tempfile.TemporaryDirectory(prefix="lo_xc_asm_") as tmpdir:
        c_file = os.path.join(tmpdir, "kernel.c")
        with open(c_file, "w", encoding="utf-8", newline="\n") as f:
            f.write(c_source)

        flg_tokens = [(t, False) for t in _split_flags(flags, cpu_hint)]
        if fmt == "objdump":
            o_file = os.path.join(tmpdir, "kernel.o")
            args = [*flg_tokens, ("-g", False), ("-std=c11", False), ("-c", False), (c_file, True), ("-o", False), (o_file, True)]
            rc, _, err = _invoke_toolchain_cmd_sync(tc, tc["cc"], args, timeout=20)
            if rc != 0 or not os.path.isfile(o_file):
                return False, "", None, err
            _, sz_out, _ = _invoke_toolchain_cmd_sync(tc, tc["size"], [("-A", False), (o_file, True)], timeout=10)
            code_bytes: int | None = None
            for sln in sz_out.decode("utf-8", errors="ignore").splitlines():
                sp = sln.split()
                if len(sp) >= 2 and sp[0] == ".text" and sp[1].isdigit():
                    code_bytes = int(sp[1])
                    break
            rc_d, dis_out, err_d = _invoke_toolchain_cmd_sync(
                tc, tc["objdump"], [("-d", False), ("-l", False), (o_file, True)], timeout=15
            )
            if rc_d != 0:
                return False, "", code_bytes, err_d
            return True, dis_out.decode("utf-8", errors="replace"), code_bytes, ""

        s_file = os.path.join(tmpdir, "kernel.s")
        args_s = [
            *flg_tokens,
            ("-std=c11", False),
            ("-S", False),
            ("-fno-asynchronous-unwind-tables", False),
            ("-fno-unwind-tables", False),
            (c_file, True),
            ("-o", False),
            (s_file, True),
        ]
        rc, _, err = _invoke_toolchain_cmd_sync(tc, tc["cc"], args_s, timeout=20)
        if rc != 0 or not os.path.isfile(s_file):
            return False, "", None, err
        with open(s_file, "r", encoding="utf-8", errors="replace") as f:
            asm_txt = f.read()
        return True, asm_txt, None, ""


async def extract_asm_or_objdump_for_board(
    board: Board,
    c_source: str,
    flags: str = "-O2",
    fmt: str = "asm",
) -> dict[str, Any]:
    """提取指定开发板目标架构的汇编 (`-S`) 或 ELF 目标码反汇编 (`objdump -d -l`)：
    板端有 gcc 用板端，板端无 gcc 自动用宿主机同架构 GCC 交叉工具链提取真实目标码！
    """
    board_cc, arch = await probe_board_compiler_and_arch(board)
    if board_cc:
        pdir = f"/dev/shm/lo_asm_{os.getpid()}"
        delim = "__EOF_RC_ASM__"
        if fmt == "objdump":
            cmd = (
                f"export LC_ALL=C PATH=\"/usr/local/bin:/usr/bin:/bin:$PATH\"; "
                f"mkdir -p {pdir} && cat <<'{delim}' > {pdir}/k.c\n{c_source}\n{delim}\n"
                f"{board_cc} {flags} -g -std=c11 -c {pdir}/k.c -o {pdir}/k.o 2>&1 && "
                f"echo '__SZ__'; size -A {pdir}/k.o | awk '/^\\.text/{{print $2}}'; "
                f"echo '__BODY__'; objdump -d -l {pdir}/k.o; rm -rf {pdir}"
            )
        else:
            cmd = (
                f"export LC_ALL=C PATH=\"/usr/local/bin:/usr/bin:/bin:$PATH\"; "
                f"mkdir -p {pdir} && cat <<'{delim}' > {pdir}/k.c\n{c_source}\n{delim}\n"
                f"{board_cc} {flags} -g -std=c11 -S -fno-asynchronous-unwind-tables -fno-unwind-tables {pdir}/k.c -o {pdir}/k.s 2>&1 && "
                f"echo '__BODY__'; cat {pdir}/k.s; rm -rf {pdir}"
            )
        out = await board_manager.exec_on_board(board, cmd, timeout=20)
        if "__BODY__" in out and not out.startswith("错误:"):
            head_part, body = out.split("__BODY__", 1)
            m_sz = re.search(r"__SZ__\s*(\d+)", head_part)
            return {
                "ok": True,
                "mode": "board_gcc_live",
                "compiler": board_cc,
                "text": body.strip(),
                "code_bytes": int(m_sz.group(1)) if m_sz else None,
            }
        raise RuntimeError(f"板端 {board_cc} 提取目标码失败: {out.strip()[:420]}")

    tc = await asyncio.to_thread(get_host_cross_toolchain_sync, arch)
    if tc is None:
        raise RuntimeError(f"板卡 {board.name} ({arch}) 未安装 gcc，且宿主机无 {arch} 交叉工具链")

    cpu_hint = _infer_cross_mcpu(board, arch)
    ok, txt, cbytes, err = await asyncio.to_thread(
        _cross_extract_asm_or_objdump_sync, tc, c_source, flags, fmt, cpu_hint
    )
    if not ok:
        raise RuntimeError(f"宿主机交叉提取目标码失败 ({tc['cc']}): {err[:420]}")
    return {
        "ok": True,
        "mode": "host_cross_gcc",
        "compiler": tc["label"],
        "text": txt.strip(),
        "code_bytes": cbytes,
    }


def check_c_syntax_on_host_cross_sync(target_arch: str, c_source: str, flags: str = "-O2") -> tuple[bool, str]:
    """当板端无 gcc 时，使用宿主机交叉编译器执行 `-fsyntax-only` 独立语法定位"""
    tc = get_host_cross_toolchain_sync(target_arch)
    if tc is None:
        return False, f"无可用 {target_arch} 编译器"
    with tempfile.TemporaryDirectory(prefix="lo_xc_syn_") as tmpdir:
        c_file = os.path.join(tmpdir, "syn.c")
        with open(c_file, "w", encoding="utf-8", newline="\n") as f:
            f.write(c_source)
        args = [*((t, False) for t in _split_flags(flags, "generic")), ("-std=c11", False), ("-fsyntax-only", False), (c_file, True)]
        rc, _, err = _invoke_toolchain_cmd_sync(tc, tc["cc"], args, timeout=12)
        if rc == 0:
            return True, ""
        short_err = " ".join(err.splitlines()[:2])[:180]
        return False, short_err


# ==============================================================================
# 无外网直连开发板 (如 192.168.137.x 网线直连) 通过 SSH 反向隧道代理一键安装原生 GCC
# ==============================================================================

async def _pipe_stream(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            chunk = await reader.read(65536)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    except Exception:
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def _handle_local_http_proxy_client(
    client_reader: asyncio.StreamReader,
    client_writer: asyncio.StreamWriter,
) -> None:
    """轻量级异步 HTTP & HTTPS CONNECT 转发代理（仅绑定 127.0.0.1 供 SSH -R 隧道内的 apt/apk/dnf 使用）"""
    remote_writer: asyncio.StreamWriter | None = None
    try:
        line_b = await asyncio.wait_for(client_reader.readline(), timeout=15.0)
        if not line_b:
            client_writer.close()
            return
        req_line = line_b.decode("latin-1", errors="ignore").strip()
        parts = req_line.split(" ")
        if len(parts) < 3:
            client_writer.close()
            return
        method, target, version = parts[0].upper(), parts[1], parts[2]

        headers: list[bytes] = []
        host_hdr = ""
        while True:
            hb = await asyncio.wait_for(client_reader.readline(), timeout=10.0)
            if not hb or hb in (b"\r\n", b"\n"):
                break
            low = hb.lower()
            if low.startswith(b"host:"):
                host_hdr = hb.decode("latin-1", errors="ignore").split(":", 1)[1].strip()
            if not low.startswith(b"proxy-connection:"):
                headers.append(hb)

        if method == "CONNECT":
            if ":" in target:
                h_str, p_str = target.rsplit(":", 1)
                port = int(p_str)
            else:
                h_str, port = target, 443
            remote_reader, remote_writer = await asyncio.wait_for(
                asyncio.open_connection(h_str.strip("[]"), port), timeout=12.0
            )
            client_writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await client_writer.drain()
            await asyncio.gather(
                _pipe_stream(client_reader, remote_writer),
                _pipe_stream(remote_reader, client_writer),
            )
            return

        # 普通 HTTP 请求 (如 http://ports.ubuntu.com/ubuntu-ports/...)
        path_only = target
        eff_host = host_hdr
        if target.startswith("http://"):
            rest = target[len("http://"):]
            slash_idx = rest.find("/")
            if slash_idx >= 0:
                eff_host = rest[:slash_idx]
                path_only = rest[slash_idx:]
            else:
                eff_host = rest
                path_only = "/"

        if ":" in eff_host and not eff_host.endswith("]"):
            h_str, p_str = eff_host.rsplit(":", 1)
            port = int(p_str)
        else:
            h_str, port = eff_host, 80

        remote_reader, remote_writer = await asyncio.wait_for(
            asyncio.open_connection(h_str.strip("[]"), port), timeout=12.0
        )
        remote_writer.write(f"{method} {path_only} {version}\r\n".encode("latin-1"))
        for hb in headers:
            remote_writer.write(hb)
        remote_writer.write(b"Connection: close\r\n\r\n")
        await remote_writer.drain()
        await asyncio.gather(
            _pipe_stream(client_reader, remote_writer),
            _pipe_stream(remote_reader, client_writer),
        )
    except Exception:
        try:
            client_writer.close()
        except Exception:
            pass
        if remote_writer is not None:
            try:
                remote_writer.close()
            except Exception:
                pass


async def install_board_gcc_with_ssh_proxy(
    board: Board,
    sudo_password: str = "",
) -> dict[str, Any]:
    """在目标开发板上一键安装原生 `gcc` + `libc6-dev`：
    - 自动检查 `sudo -n` 或通过 stdin 安全传递 `sudo_password`（不落命令行与日志）；
    - 若开发板无直接外网（如网线直连宿主机的 `pi5`），自动架设本地异步 HTTP/CONNECT 代理并建立 SSH `-R` 反向隧道供 `apt-get` 下载安装包！
    """
    eff_sudo_pw = sudo_password or board.ssh_password or ""
    target_conn, tunnel_conn = await open_ssh_with_optional_jump(board)
    proxy_server: asyncio.AbstractServer | None = None
    ssh_listener = None

    try:
        # 1. 检查是否已安装 gcc
        chk = await target_conn.run(
            "export LC_ALL=C PATH=\"/usr/local/bin:/usr/bin:/bin:$PATH\"; "
            "if command -v gcc >/dev/null 2>&1; then echo \"__ALREADY__=$(gcc -dumpfullversion -dumpversion 2>/dev/null)\"; fi; "
            "if [ \"$(id -u)\" = \"0\" ]; then echo '__ROOT__=1'; "
            "elif sudo -n true 2>/dev/null; then echo '__NOPASS__=1'; else echo '__NEEDPASS__=1'; fi; "
            "if curl -I -s -m 3 http://ports.ubuntu.com >/dev/null 2>&1 || "
            "   curl -I -s -m 3 http://deb.debian.org >/dev/null 2>&1 || "
            "   ping -c 1 -W 2 223.5.5.5 >/dev/null 2>&1; then echo '__NET__=direct'; else echo '__NET__=offline'; fi",
            check=False,
            timeout=12,
        )
        chk_out = chk.stdout or ""
        for ln in chk_out.splitlines():
            if ln.startswith("__ALREADY__="):
                ver = ln.split("=", 1)[1].strip()
                if ver:
                    return {
                        "ok": True,
                        "already_installed": True,
                        "used_ssh_proxy": False,
                        "gcc_ver": f"gcc {ver}",
                        "message": f"板卡 {board.name} 已安装原生 gcc {ver}，无需重复安装",
                        "log": chk_out.strip(),
                    }

        is_root = "__ROOT__=1" in chk_out
        nopass_sudo = "__NOPASS__=1" in chk_out
        board_offline = "__NET__=offline" in chk_out

        if not is_root and not nopass_sudo:
            if not eff_sudo_pw:
                return {
                    "ok": False,
                    "needs_sudo_password": True,
                    "used_ssh_proxy": False,
                    "gcc_ver": "",
                    "message": f"板卡 {board.name} 的用户 {board.username or ''} 执行 sudo 需要密码，请输入一次该板卡的登录/sudo 密码后重试",
                    "log": "",
                }
            # 先单独校验一次 sudo 密码是否正确
            val_sudo = await target_conn.run(
                "sudo -S -k -p '' true",
                input=f"{eff_sudo_pw}\n",
                check=False,
                timeout=8,
            )
            if val_sudo.exit_status != 0:
                return {
                    "ok": False,
                    "needs_sudo_password": True,
                    "used_ssh_proxy": False,
                    "gcc_ver": "",
                    "message": f"板卡 {board.name} 的 sudo 密码验证未通过，请确认用户 {board.username or ''} 的密码是否正确且具备 sudo 权限",
                    "log": (val_sudo.stderr or "").strip()[:240],
                }

        # 2. 若板端无外网路由，自动启动宿主机 127.0.0.1 临时代理 + SSH 反向转发端口
        used_proxy = False
        remote_proxy_url = ""
        if board_offline:
            proxy_server = await asyncio.start_server(
                _handle_local_http_proxy_client, host="127.0.0.1", port=0
            )
            local_proxy_port = proxy_server.sockets[0].getsockname()[1]
            ssh_listener = await target_conn.forward_remote_port(
                "127.0.0.1", 0, "127.0.0.1", local_proxy_port
            )
            r_port = ssh_listener.get_port()
            remote_proxy_url = f"http://127.0.0.1:{r_port}"
            used_proxy = True

        # 3. 执行 apt-get / apk / dnf 安装 gcc 与 C 标准头文件库
        apt_proxy_opts = (
            f"-o Acquire::http::Proxy={shlex.quote(remote_proxy_url)} "
            f"-o Acquire::https::Proxy={shlex.quote(remote_proxy_url)} "
            if remote_proxy_url
            else ""
        )
        env_proxy = (
            f"http_proxy={shlex.quote(remote_proxy_url)} https_proxy={shlex.quote(remote_proxy_url)} "
            if remote_proxy_url
            else ""
        )
        sudo_pfx = "" if is_root else ("sudo -n " if nopass_sudo else "sudo -S -p '' ")

        install_script = (
            "export LC_ALL=C DEBIAN_FRONTEND=noninteractive PATH=\"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH\"\n"
            "if command -v apt-get >/dev/null 2>&1; then\n"
            f"  {sudo_pfx}env DEBIAN_FRONTEND=noninteractive apt-get {apt_proxy_opts}update -y 2>&1 &&\n"
            f"  {sudo_pfx}env DEBIAN_FRONTEND=noninteractive apt-get {apt_proxy_opts}install -y --no-install-recommends gcc libc6-dev 2>&1\n"
            "elif command -v apk >/dev/null 2>&1; then\n"
            f"  {sudo_pfx}env {env_proxy}apk add --no-cache build-base 2>&1\n"
            "elif command -v dnf >/dev/null 2>&1; then\n"
            f"  {sudo_pfx}env {env_proxy}dnf install -y gcc glibc-devel 2>&1\n"
            "elif command -v yum >/dev/null 2>&1; then\n"
            f"  {sudo_pfx}env {env_proxy}yum install -y gcc glibc-devel 2>&1\n"
            "else\n"
            "  echo '未识别板端包管理器 (apt-get/apk/dnf/yum)'; exit 2\n"
            "fi\n"
            "if command -v gcc >/dev/null 2>&1; then\n"
            "  echo \"__INSTALLED_GCC__=$(gcc -dumpfullversion -dumpversion 2>/dev/null)\"\n"
            "fi\n"
        )
        stdin_data = f"{eff_sudo_pw}\n{eff_sudo_pw}\n" if (not is_root and not nopass_sudo) else None
        inst_res = await target_conn.run(
            install_script,
            input=stdin_data,
            check=False,
            timeout=240,
        )
        full_out = ((inst_res.stdout or "") + "\n" + (inst_res.stderr or "")).strip()
        installed_ver = ""
        for ln in full_out.splitlines():
            if ln.startswith("__INSTALLED_GCC__="):
                installed_ver = ln.split("=", 1)[1].strip()

        if installed_ver:
            via_note = "（已通过服务器 SSH 隧道代理联网下载）" if used_proxy else ""
            return {
                "ok": True,
                "already_installed": False,
                "used_ssh_proxy": used_proxy,
                "gcc_ver": f"gcc {installed_ver}",
                "message": f"已在板卡 {board.name} 上成功安装原生 gcc {installed_ver}{via_note}",
                "log": full_out[-1200:],
            }

        return {
            "ok": False,
            "needs_sudo_password": False,
            "used_ssh_proxy": used_proxy,
            "gcc_ver": "",
            "message": f"在板卡 {board.name} 上安装 gcc 未成功: {full_out[-320:]}",
            "log": full_out[-1200:],
        }
    finally:
        if ssh_listener is not None:
            try:
                ssh_listener.close()
            except Exception:
                pass
        if proxy_server is not None:
            try:
                proxy_server.close()
                await proxy_server.wait_closed()
            except Exception:
                pass
        target_conn.close()
        if tunnel_conn is not None:
            tunnel_conn.close()
