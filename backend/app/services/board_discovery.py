"""SSH 板卡自动发现、直连网段扫描与后台硬件遥测自动维护引擎"""
from __future__ import annotations

import asyncio
import glob
import json
import os
import platform
import re
import subprocess
from typing import Any
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.board import Board, BoardStatus, BoardType, ConnType, DiscoverySource
from app.services.board_manager import board_manager, _resolve_openssh_params
from app.services.scheduler import utc_now_naive, format_utc_iso

# 排除常见代码托管与非嵌入式主机名
IGNORED_SSH_HOSTS = {
    "github.com",
    "ssh.github.com",
    "gitlab.com",
    "gitee.com",
    "bitbucket.org",
    "ssh.dev.azure.com",
    "vs-ssh.visualstudio.com",
    "localhost",
    "127.0.0.1",
}

# 常见嵌入式开发板网卡 MAC OUI 前缀识别表
EMBEDDED_OUI_VENDORS: dict[str, str] = {
    "DC-A6-32": "Raspberry Pi",
    "B8-27-EB": "Raspberry Pi",
    "E4-5F-01": "Raspberry Pi",
    "D8-3A-DD": "Raspberry Pi",
    "2C-CF-67": "Raspberry Pi",
    "28-CD-C1": "Raspberry Pi",
    "48-B0-2D": "NVIDIA Jetson",
    "00-04-4B": "NVIDIA Jetson",
    "3C-6D-66": "NVIDIA Jetson",
    "02-42-AC": "Container / Virtual Board",
    "12-81-3E": "Allwinner / Orange Pi",
    "6E-C8-73": "Rockchip / Radxa",
}

# 常见嵌入式 USB 转串口 / 板载调试器 VID 厂商映射表
USB_SERIAL_VID_VENDORS: dict[str, tuple[str, str]] = {
    "1A86": ("WCH CH340/CH343", "USB-UART 开发板"),
    "10C4": ("Silicon Labs CP210x", "ESP32 / 嵌入式串口板"),
    "0403": ("FTDI FT232/FT2232", "ARM / FPGA 调试串口"),
    "067B": ("Prolific PL2303", "USB 转串口板卡"),
    "0483": ("STMicroelectronics", "STM32 ST-Link / VCP"),
    "303A": ("Espressif", "ESP32-S3/C3 原生 USB"),
    "2E8A": ("Raspberry Pi", "RP2040 Pico / Debug Probe"),
    "1366": ("SEGGER J-Link", "J-Link CDC 调试串口"),
    "0D28": ("ARM DAPLink", "CMSIS-DAP 调试串口"),
    "2341": ("Arduino", "Arduino 开发板"),
    "2A03": ("Arduino", "Arduino 开发板"),
    "0955": ("NVIDIA", "Jetson Micro-USB 串口"),
    "1D6B": ("Linux USB Gadget", "USB CDC ACM 开发板"),
    "0525": ("Netchip Gadget", "Linux USB Gadget 串口"),
}

# 常见嵌入式开发板 mDNS (.local) 主机名列表
COMMON_MDNS_BOARD_HOSTS: tuple[tuple[str, str, str], ...] = (
    ("raspberrypi.local", "Raspberry Pi", "pi"),
    ("orangepi.local", "Orange Pi", "orangepi"),
    ("jetson.local", "NVIDIA Jetson", "nvidia"),
    ("ubuntu.local", "Ubuntu Embedded", "ubuntu"),
    ("radxa.local", "Radxa / Rockchip", "radxa"),
    ("beaglebone.local", "BeagleBone", "debian"),
    ("licheepi.local", "LicheePi RISC-V", "sipeed"),
    ("milkv.local", "Milk-V RISC-V", "root"),
)

# 本机常见 QEMU / WSL / SSH 隧道映射端口
LOCAL_FORWARDED_SSH_PORTS: tuple[int, ...] = (2222, 2200, 2223, 22022, 10022)

# 单次只读 SSH 复合遥测脚本（零副作用、免 PMU、免 root，< 150ms 返回）
TELEMETRY_PROBE_SCRIPT = (
    "export LC_ALL=C; "
    "echo \"__HOST__=$(hostname 2>/dev/null)\"; "
    "echo \"__ARCH__=$(uname -m 2>/dev/null)\"; "
    "echo \"__KERNEL__=$(uname -r 2>/dev/null)\"; "
    "echo \"__CORES__=$(nproc 2>/dev/null || grep -c '^processor' /proc/cpuinfo 2>/dev/null)\"; "
    "MODEL=$(tr -d '\\0' </proc/device-tree/model 2>/dev/null); "
    "[ -z \"$MODEL\" ] && MODEL=$(grep -m1 -E 'Model|model name|Hardware' /proc/cpuinfo 2>/dev/null | cut -d: -f2-); "
    "echo \"__MODEL__=$MODEL\"; "
    "CPU_NAME=$(lscpu 2>/dev/null | grep -m1 'Model name:' | cut -d: -f2-); "
    "echo \"__CPUNAME__=$CPU_NAME\"; "
    "GOV=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null); "
    "echo \"__GOV__=$GOV\"; "
    "FREQ=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null); "
    "echo \"__FREQ__=$FREQ\"; "
    "TEMP=$(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null); "
    "echo \"__TEMP__=$TEMP\"; "
    "LLC=$(cat /sys/devices/system/cpu/cpu0/cache/index3/size /sys/devices/system/cpu/cpu0/cache/index2/size 2>/dev/null | head -n1); "
    "echo \"__LLC__=$LLC\"; "
    "MEM=$(awk '/MemTotal/{t=$2} /MemAvailable/{a=$2} END{print t,a}' /proc/meminfo 2>/dev/null); "
    "echo \"__MEM__=$MEM\"; "
    "SHM=$(df -Pm /dev/shm 2>/dev/null | awk 'NR==2{print $2,$4}'); "
    "echo \"__SHM__=$SHM\"; "
    "LOAD=$(awk '{print $1,$2,$3}' /proc/loadavg 2>/dev/null); "
    "echo \"__LOAD__=$LOAD\""
)


def parse_hw_info_json(raw: str | None) -> dict[str, Any]:
    try:
        data = json.loads(raw or "{}")
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


# ================================================================
#  1. 解析服务器本机 ~/.ssh/config（含 Include 与 Match originalhost）
# ================================================================


def _collect_ssh_config_candidates() -> list[dict[str, Any]]:
    """递归读取 ~/.ssh/config 及其 Include 文件，提取候选 SSH 开发板列表"""
    ssh_dir = os.path.expanduser("~/.ssh")
    root_cfg = os.path.join(ssh_dir, "config")
    if not os.path.isfile(root_cfg):
        return []

    visited_files: set[str] = set()
    # raw_targets: list of (alias, explicit_user_or_none)
    raw_targets: list[tuple[str, str | None]] = []

    def _walk_file(filepath: str) -> None:
        norm = os.path.abspath(filepath)
        if norm in visited_files or not os.path.isfile(norm):
            return
        visited_files.add(norm)

        try:
            with open(norm, "r", encoding="utf-8", errors="ignore") as fp:
                lines = fp.readlines()
        except OSError:
            return

        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            # 去掉行尾注释
            if " #" in stripped:
                stripped = stripped.split(" #", 1)[0].strip()

            parts = stripped.split(None, 1)
            if len(parts) < 2:
                continue
            directive, rest = parts[0].lower(), parts[1].strip()

            if directive == "include":
                for pattern in rest.split():
                    p = os.path.expanduser(pattern)
                    if not os.path.isabs(p):
                        p = os.path.join(ssh_dir, p)
                    for matched in sorted(glob.glob(p)):
                        _walk_file(matched)

            elif directive == "host":
                for token in rest.split():
                    if token.startswith("!"):
                        continue
                    if "*" in token or "?" in token:
                        continue
                    if token.lower() in IGNORED_SSH_HOSTS:
                        continue
                    raw_targets.append((token, None))

            elif directive == "match":
                # 支持形如: Match originalhost 192.168.138.41 user pxy
                m_host = re.search(r"\boriginalhost\s+([^\s,]+)", rest, re.IGNORECASE)
                m_user = re.search(r"\buser\s+([^\s,]+)", rest, re.IGNORECASE)
                if m_host:
                    h_val = m_host.group(1).strip("\"'")
                    u_val = m_user.group(1).strip("\"'") if m_user else None
                    if "*" not in h_val and "?" not in h_val and h_val.lower() not in IGNORED_SSH_HOSTS:
                        raw_targets.append((h_val, u_val))

    _walk_file(root_cfg)

    # 通过 ssh -G 解析最终连接参数并按 (hostname, port) 去重（优先保留语义化别名而非纯 IP）
    by_endpoint: dict[tuple[str, int], dict[str, Any]] = {}
    for alias, hint_user in raw_targets:
        r_host, r_user, r_port, r_keys = _resolve_openssh_params(alias, hint_user, None)
        if not r_host or r_host.lower() in IGNORED_SSH_HOSTS:
            continue
        key = (r_host, r_port)
        is_named_alias = alias != r_host
        existing = by_endpoint.get(key)
        if existing is None or (is_named_alias and existing["alias"] == existing["host"]):
            by_endpoint[key] = {
                "alias": alias,
                "host": r_host,
                "port": r_port,
                "username": r_user,
                "has_key": len(r_keys) > 0,
            }

    return list(by_endpoint.values())


async def sync_ssh_config_boards(db: AsyncSession, restore_deleted: bool = False) -> dict[str, int]:
    """将服务器 ~/.ssh/config 中的开发板自动同步到数据库。
    - 后台巡检 (restore_deleted=False)：若用户已手动删除某台旧配置板卡 (is_active=False)，跳过不强行复活；
    - 用户手动点击「同步 ~/.ssh/config」(restore_deleted=True)：可恢复已软删除的同源板卡，避免产生重复记录。
    """
    candidates = await asyncio.to_thread(_collect_ssh_config_candidates)
    if not candidates:
        return {"added": 0, "updated": 0, "total_config_hosts": 0}

    result = await db.execute(select(Board))
    all_boards = list(result.scalars().all())

    added = 0
    updated = 0

    for cand in candidates:
        alias = cand["alias"]
        host = cand["host"]
        port = cand["port"]
        username = cand["username"]

        # 优先匹配活跃板卡，其次匹配已软删除板卡
        matched = next(
            (
                b
                for b in sorted(all_boards, key=lambda x: (not x.is_active, x.id))
                if b.conn_type == ConnType.SSH.value
                and (
                    (b.host == host and (b.port or 22) == port)
                    or (b.ssh_alias and b.ssh_alias == alias)
                    or (b.host == alias)
                )
            ),
            None,
        )

        if matched:
            if not matched.is_active:
                if not restore_deleted:
                    continue
                matched.is_active = True
                hw = parse_hw_info_json(matched.hw_info)
                hw["retry_halted"] = False
                matched.hw_info = json.dumps(hw, ensure_ascii=False)
                added += 1
                continue

            # 若用户已在网页手动接管编辑过该板卡 (discovery_source == manual)，尊重用户手工填写的连接参数
            if matched.discovery_source == DiscoverySource.MANUAL.value:
                continue

            changed = False
            if not matched.ssh_alias or (matched.ssh_alias == matched.host and alias != host):
                matched.ssh_alias = alias
                changed = True
            if matched.host != host:
                matched.host = host
                changed = True
            if not matched.username and username:
                matched.username = username
                changed = True
            if changed:
                updated += 1
        else:
            display_name = alias if alias != host else f"SSH-Board-{host.split('.')[-1]}"
            new_board = Board(
                name=display_name,
                board_type=BoardType.LINUX.value,
                status=BoardStatus.OFFLINE.value,
                conn_type=ConnType.SSH.value,
                host=host,
                port=port,
                username=username,
                ssh_alias=alias,
                discovery_source=DiscoverySource.SSH_CONFIG.value,
                auto_maintain=True,
                hw_info="{}",
                description=f"由服务器 ~/.ssh/config ({alias}) 自动发现纳管",
                created_at=utc_now_naive(),
            )
            db.add(new_board)
            all_boards.append(new_board)
            added += 1

    if added > 0 or updated > 0:
        await db.commit()

    return {"added": added, "updated": updated, "total_config_hosts": len(candidates)}


# ================================================================
#  2. 板端硬件画像与实时实验遥测探测（防干扰智能静默）
# ================================================================


def _infer_llc_kb(raw_llc: str, model: str, cpu_name: str) -> int | None:
    """解析末级缓存容量 (KiB)；若 ARM 设备树未在 sysfs 暴露 cache size 则按经典芯片型号识别"""
    s = raw_llc.strip().upper()
    if s:
        m = re.match(r"^(\d+)\s*([KM])?", s)
        if m:
            val = int(m.group(1))
            unit = m.group(2) or "K"
            return val * 1024 if unit == "M" else val

    combined = f"{model} {cpu_name}".lower()
    if "raspberry pi 5" in combined or "cortex-a76" in combined:
        return 2048
    if "raspberry pi 4" in combined or "bcm2711" in combined or "cortex-a72" in combined:
        return 1024
    if "raspberry pi 3" in combined or "cortex-a53" in combined:
        return 512
    return None


def _parse_telemetry_output(output: str, prev_info: dict[str, Any]) -> dict[str, Any]:
    kv: dict[str, str] = {}
    for line in output.splitlines():
        if line.startswith("__") and "=" in line:
            k, v = line.split("=", 1)
            kv[k.strip()] = v.strip()

    if "__HOST__" not in kv and "__ARCH__" not in kv:
        return prev_info

    info = dict(prev_info)
    if kv.get("__HOST__"):
        info["hostname"] = kv["__HOST__"]
    if kv.get("__ARCH__"):
        info["arch"] = kv["__ARCH__"]
    if kv.get("__KERNEL__"):
        kernel = kv["__KERNEL__"]
        info["kernel"] = kernel
        info["is_rt_kernel"] = ("-rt" in kernel.lower()) or ("preempt_rt" in kernel.lower())

    if kv.get("__CORES__", "").isdigit():
        info["cpu_cores"] = int(kv["__CORES__"])

    model = kv.get("__MODEL__", "").strip()
    cpu_name = kv.get("__CPUNAME__", "").strip()
    if model:
        info["model"] = model
    if cpu_name:
        info["cpu_name"] = cpu_name

    llc_kb = _infer_llc_kb(kv.get("__LLC__", ""), model or info.get("model", ""), cpu_name or info.get("cpu_name", ""))
    if llc_kb:
        info["llc_kb"] = llc_kb

    if kv.get("__GOV__"):
        info["governor"] = kv["__GOV__"]
    if kv.get("__FREQ__", "").isdigit():
        info["freq_mhz"] = round(int(kv["__FREQ__"]) / 1000)
    if kv.get("__TEMP__", "").isdigit():
        info["temp_c"] = round(int(kv["__TEMP__"]) / 1000.0, 1)

    mem_parts = kv.get("__MEM__", "").split()
    if len(mem_parts) == 2 and mem_parts[0].isdigit() and mem_parts[1].isdigit():
        info["mem_total_mb"] = round(int(mem_parts[0]) / 1024)
        info["mem_avail_mb"] = round(int(mem_parts[1]) / 1024)

    shm_parts = kv.get("__SHM__", "").split()
    if len(shm_parts) == 2 and shm_parts[0].isdigit() and shm_parts[1].isdigit():
        info["shm_total_mb"] = int(shm_parts[0])
        info["shm_avail_mb"] = int(shm_parts[1])

    if kv.get("__LOAD__"):
        info["load_avg"] = kv["__LOAD__"]

    info["polling_paused_for_lock"] = False
    info["retry_halted"] = False
    info.pop("last_error", None)
    info.pop("error_at", None)
    info["sampled_at"] = format_utc_iso(utc_now_naive())
    return info


def _mark_probe_failure(prev_info: dict[str, Any], reason: str) -> dict[str, Any]:
    """记录单次连接失败原因并开启熔断标志 retry_halted，杜绝后台疯狂重试"""
    info = dict(prev_info)
    info["last_error"] = reason
    info["error_at"] = format_utc_iso(utc_now_naive())
    info["retry_halted"] = True
    info["polling_paused_for_lock"] = False
    return info


async def probe_single_ssh_board(
    db: AsyncSession,
    board: Board,
    force_even_if_locked: bool = False,
    manual_trigger: bool = False,
) -> Board:
    """探测单块板卡连通性与硬件遥测画像。
    - 锁定期内静默跳过防计时抖动；
    - 若上次连接失败处于 retry_halted 熔断态，后台巡检仅执行零登录开销的轻量物理连通嗅探
      （SSH 仅测 0.6s TCP SSH-2.0 握手头，串口仅核对本机端口枚举），一旦设备通电上线自动自愈恢复 ONLINE！
    """
    prev_info = parse_hw_info_json(board.hw_info)

    if board.conn_type != ConnType.SSH.value:
        if board.conn_type == ConnType.SERIAL.value and not manual_trigger:
            # 轻量枚举物理串口是否存在，不抢占已打开的串口句柄
            present_ports = {
                p["device"].upper()
                for p in await asyncio.to_thread(_scan_local_serial_ports_sync, set())
            }
            target_dev = (board.serial_port or "").strip().upper()
            if target_dev and target_dev in present_ports:
                board.status = BoardStatus.BUSY.value if board.locked_by else BoardStatus.ONLINE.value
                board.last_heartbeat = utc_now_naive()
                prev_info.pop("last_error", None)
                prev_info.pop("error_at", None)
                prev_info["retry_halted"] = False
            else:
                board.status = BoardStatus.OFFLINE.value
                prev_info = _mark_probe_failure(prev_info, f"本机未检测到串口设备 {board.serial_port}（可能已拔出）")
            board.hw_info = json.dumps(prev_info, ensure_ascii=False)
            await db.commit()
            return board

        if not manual_trigger and prev_info.get("retry_halted"):
            return board
        st, err_reason = await board_manager.check_health_detail(board, board.ssh_password or "")
        board.status = st.value
        if st in (BoardStatus.ONLINE, BoardStatus.BUSY):
            board.last_heartbeat = utc_now_naive()
            prev_info.pop("last_error", None)
            prev_info.pop("error_at", None)
            prev_info["retry_halted"] = False
        else:
            prev_info = _mark_probe_failure(prev_info, err_reason or "设备连接失败")
        board.hw_info = json.dumps(prev_info, ensure_ascii=False)
        await db.commit()
        return board

    # 防干扰智能静默：板卡被锁定时不发任何后台 SSH 命令
    if board.locked_by is not None and not force_even_if_locked:
        prev_info["polling_paused_for_lock"] = True
        board.hw_info = json.dumps(prev_info, ensure_ascii=False)
        if board.status == BoardStatus.ONLINE.value:
            board.status = BoardStatus.BUSY.value
        await db.commit()
        return board

    # 离线熔断态的轻量自愈嗅探：不发起 SSH 登录认证，仅用 0.6s 检查 TCP SSH-2.0 握手头是否已恢复上线
    if not manual_trigger and prev_info.get("retry_halted"):
        if board.jump_host:
            return board
        r_host_chk, _, r_port_chk, _ = await asyncio.to_thread(
            _resolve_openssh_params,
            board.host or "",
            board.username,
            board.port,
        )
        recovered_ok, _ = await _verify_tcp_ssh_handshake(r_host_chk, r_port_chk, timeout=0.6)
        if not recovered_ok:
            return board
        print(f"[BoardMaintenance] 检测到离线板卡 #{board.id} ({board.name}) 重新上线，自动解除熔断并恢复遥测...")

    failure_reason = ""
    try:
        r_host, _, r_port, _ = await asyncio.to_thread(
            _resolve_openssh_params,
            board.host or "",
            board.username,
            board.port,
        )
        if not board.jump_host:
            tcp_ok, tcp_detail = await _verify_tcp_ssh_handshake(r_host, r_port, timeout=1.5)
            if not tcp_ok:
                failure_reason = tcp_detail
                board.status = BoardStatus.OFFLINE.value
                board.hw_info = json.dumps(_mark_probe_failure(prev_info, failure_reason), ensure_ascii=False)
                await board_manager.disconnect(board.id)
                print(f"[BoardMaintenance] 板卡 #{board.id} ({board.name}) 连接失败，已熔断停止后台重试: {failure_reason}")
                await db.commit()
                return board

        out = await board_manager.exec_on_board(
            board,
            TELEMETRY_PROBE_SCRIPT,
            board.ssh_password or "",
            timeout=7,
            connect_timeout=5.0,
        )
        if "__ARCH__=" in out or "__HOST__=" in out:
            new_info = _parse_telemetry_output(out, prev_info)
            board.hw_info = json.dumps(new_info, ensure_ascii=False)
            board.status = BoardStatus.BUSY.value if board.locked_by else BoardStatus.ONLINE.value
            board.last_heartbeat = utc_now_naive()
            # 若描述为空，用探测到的真实硬件型号自动填充描述
            if not board.description or board.description.startswith("由服务器 ~/.ssh/config"):
                summary_parts = []
                if new_info.get("model"):
                    summary_parts.append(str(new_info["model"]))
                if new_info.get("cpu_cores"):
                    summary_parts.append(f"{new_info['cpu_cores']}核 {new_info.get('cpu_name') or new_info.get('arch', '')}".strip())
                if new_info.get("llc_kb"):
                    summary_parts.append(f"LLC={new_info['llc_kb']}KiB")
                if summary_parts:
                    board.description = " · ".join(summary_parts)
        else:
            failure_reason = (
                out[len("错误:"):].strip()
                if out.startswith("错误:")
                else (board_manager.get_last_error(board.id) or out.strip()[:200] or "SSH 遥测脚本未返回有效硬件数据")
            )
            board.status = BoardStatus.OFFLINE.value
            board.hw_info = json.dumps(_mark_probe_failure(prev_info, failure_reason), ensure_ascii=False)
            await board_manager.disconnect(board.id)
            print(f"[BoardMaintenance] 板卡 #{board.id} ({board.name}) SSH 探测失败，已熔断停止后台重试: {failure_reason}")
    except Exception as exc:
        failure_reason = f"{type(exc).__name__}: {exc}"
        board.status = BoardStatus.OFFLINE.value
        board.hw_info = json.dumps(_mark_probe_failure(prev_info, failure_reason), ensure_ascii=False)
        await board_manager.disconnect(board.id)
        print(f"[BoardMaintenance] 板卡 #{board.id} ({board.name}) 探测异常，已熔断停止后台重试: {failure_reason}")

    await db.commit()
    return board


# 后台轻量热插拔自动感知缓存（每 20s 更新一次 ARP 邻居 / mDNS / 本机映射端口 / USB 串口中的未纳管开发板）
_AUTO_DETECTED_CACHE: dict[str, Any] = {
    "updated_at": None,
    "unmanaged_ssh": [],
    "unmanaged_usb_serial": [],
}


def get_auto_detected_unmanaged_snapshot() -> dict[str, Any]:
    return dict(_AUTO_DETECTED_CACHE)


async def maintain_all_ssh_boards(db: AsyncSession) -> None:
    """后台一轮全自动检测与维护（每 20s）：
    1) 自动同步本机 ~/.ssh/config 新增主机；
    2) 刷新在线未锁定 SSH 板卡硬件/温控/定频遥测，并对离线板卡做轻量 TCP SSH-2.0 上线自愈检测；
    3) 同步已纳管 USB 串口板卡在位状态；
    4) 零洪泛轻量嗅探本机新接入的未纳管 SSH 设备（ARP + mDNS + 端口转发）与 USB 串口开发板。
    """
    await sync_ssh_config_boards(db)

    res = await db.execute(
        select(Board).where(
            Board.is_active == True,
        )
    )
    boards = list(res.scalars().all())

    for b in boards:
        if b.conn_type == ConnType.SSH.value and b.auto_maintain:
            await probe_single_ssh_board(db, b, force_even_if_locked=False, manual_trigger=False)
        elif b.conn_type == ConnType.SERIAL.value:
            await probe_single_ssh_board(db, b, force_even_if_locked=False, manual_trigger=False)

    # 轻量级后台热插拔嗅探（deep_subnet=False，不扫 /24 全网段，仅耗时 <0.5s 查 ARP + mDNS + 转发端口 + USB 串口）
    try:
        quick_disc = await discover_local_boards(db, deep_subnet=False)
        _AUTO_DETECTED_CACHE["updated_at"] = format_utc_iso(utc_now_naive())
        _AUTO_DETECTED_CACHE["unmanaged_ssh"] = [
            d for d in quick_disc.get("ssh_devices", []) if not d.get("already_managed")
        ]
        _AUTO_DETECTED_CACHE["unmanaged_usb_serial"] = [
            p
            for p in quick_disc.get("serial_ports", [])
            if p.get("category") == "usb_board" and not p.get("already_managed")
        ]
    except Exception:
        pass


# ================================================================
#  3. 直连网段 ARP / 邻居表 22 端口快速扫描发现
# ================================================================


def _read_os_arp_neighbors() -> list[dict[str, str]]:
    """读取操作系统邻居表（Windows Get-NetNeighbor / Linux ip neigh）"""
    neighbors: list[dict[str, str]] = []
    sys_name = platform.system().lower()

    if sys_name == "windows":
        ps_cmd = (
            "Get-NetNeighbor -AddressFamily IPv4 | "
            "Where-Object { $_.State -in @('Reachable','Stale','Delay','Probe','Permanent') } | "
            "ForEach-Object { \"$($_.InterfaceAlias)|$($_.IPAddress)|$($_.LinkLayerAddress)|$($_.State)\" }"
        )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            for line in proc.stdout.splitlines():
                parts = line.strip().split("|")
                if len(parts) != 4:
                    continue
                iface, ip, mac, state = parts
                if not ip or ip.startswith(("127.", "224.", "239.", "169.254.", "198.18.", "25.255.")):
                    continue
                if ip.endswith(".255") or mac in ("", "00-00-00-00-00-00", "FF-FF-FF-FF-FF-FF"):
                    continue
                neighbors.append({"interface": iface, "ip": ip, "mac": mac.upper(), "state": state})
        except Exception:
            pass
    else:
        try:
            proc = subprocess.run(["ip", "-4", "neigh"], capture_output=True, text=True, timeout=4, check=False)
            for line in proc.stdout.splitlines():
                # 192.168.138.41 dev eth0 lladdr dc:a6:32:e1:92:eb REACHABLE
                m = re.match(r"^(\d+\.\d+\.\d+\.\d+)\s+dev\s+(\S+)\s+lladdr\s+([0-9a-fA-F:]+)\s+(\S+)", line.strip())
                if m:
                    ip, iface, mac, state = m.groups()
                    if ip.startswith(("127.", "224.", "239.", "169.254.")) or ip.endswith(".255"):
                        continue
                    neighbors.append(
                        {
                            "interface": iface,
                            "ip": ip,
                            "mac": mac.upper().replace(":", "-"),
                            "state": state,
                        }
                    )
        except Exception:
            pass

    # 按 IP 去重
    dedup: dict[str, dict[str, str]] = {}
    for item in neighbors:
        dedup[item["ip"]] = item
    return list(dedup.values())


async def _verify_tcp_ssh_handshake(ip: str, port: int = 22, timeout: float = 1.5) -> tuple[bool, str]:
    """验证目标 IP:Port 是否真正运行 SSH 服务并发送 RFC 4253 `SSH-` 握手标识。
    可精准识别设备未上电、端口未开放，以及 Windows 本机代理 TUN 虚拟网卡伪造 TCP 握手后立即断开的情况。
    """
    if not ip:
        return False, "未配置目标主机地址"
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout=timeout)
    except (asyncio.TimeoutError, TimeoutError):
        return False, f"TCP 连接超时 ({ip}:{port} 无响应，请检查板卡电源与网线连接)"
    except ConnectionRefusedError:
        return False, f"连接被拒绝 ({ip}:{port} 未开放或板端 sshd 未启动)"
    except OSError as exc:
        return False, f"网络路由不可达 ({ip}:{port}): {exc}"
    except Exception as exc:
        return False, f"TCP 探测异常 ({ip}:{port}): {exc}"

    try:
        raw = await asyncio.wait_for(reader.readline(), timeout=1.2)
        if not raw:
            return (
                False,
                f"TCP 握手后连接立即断开，未收到 SSH 协议标识（{ip}:{port} 离线或被本机代理 TUN 模式拦截）",
            )
        banner = raw.decode("utf-8", errors="replace").strip()
        if "SSH-" not in banner:
            return False, f"端口 {ip}:{port} 返回非 SSH 协议数据: {banner[:60]}"
        return True, banner
    except (asyncio.TimeoutError, TimeoutError):
        return False, f"TCP 已连通但等待 {ip}:{port} 返回 SSH-2.0 握手头超时"
    except Exception as exc:
        return False, f"读取 {ip}:{port} SSH 握手标识失败: {exc}"
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass


async def _probe_tcp_ssh_banner(ip: str, port: int = 22, timeout: float = 1.0) -> str | None:
    """快速探测目标 IP 的 22 端口是否为真实可用的 SSH 服务"""
    ok, detail = await _verify_tcp_ssh_handshake(ip, port=port, timeout=timeout)
    return detail if ok else None


async def scan_lan_ssh_devices(db: AsyncSession, deep_subnet: bool = True) -> list[dict[str, Any]]:
    """多通道扫描本机可达的 SSH 开发板：
    1) 本机各网卡 ARP 邻居表；
    2) 本机直连物理网卡 / ICS 热点 / 虚拟机桥接 /24 子网并发主动探测（解决刚插网线尚未进 ARP 表的问题）；
    3) 常见开发板 mDNS (.local) 零配置域名与 USB Gadget 网卡 (192.168.55.1 / 192.168.7.2)；
    4) 本机端口映射 / QEMU 虚拟板 (127.0.0.1:2222 / 2200 / 22022 等)。
    """
    neighbors = await asyncio.to_thread(_read_os_arp_neighbors)
    arp_by_ip: dict[str, dict[str, str]] = {n["ip"]: n for n in neighbors}

    res = await db.execute(select(Board).where(Board.is_active == True))
    active_boards = list(res.scalars().all())
    managed_endpoints = {
        (b.host, int(b.port or 22))
        for b in active_boards
        if b.conn_type == ConnType.SSH.value and b.host
    }
    managed_hosts = {b.host for b in active_boards if b.conn_type == ConnType.SSH.value and b.host}

    # 构建候选目标列表: (ip_or_host, port, source_channel, iface_hint, vendor_hint, user_hint)
    targets: dict[tuple[str, int], dict[str, Any]] = {}

    for n in neighbors:
        targets[(n["ip"], 22)] = {
            "ip": n["ip"],
            "port": 22,
            "mac": n["mac"],
            "interface": n["interface"],
            "channel": "arp_neighbor",
            "vendor_hint": "",
            "user_hint": "",
        }

    # 读取本机直连 IPv4 网卡并生成 /24 主动探测候选
    local_ifaces = await asyncio.to_thread(_list_local_ipv4_subnets)
    if deep_subnet:
        budget_left = 520
        for if_info in local_ifaces:
            iface_name = if_info["interface"]
            self_ip = if_info["ip"]
            prefix_len = if_info["prefix_len"]
            octets = self_ip.split(".")
            if len(octets) != 4:
                continue
            # 跳过大型校园公共 WLAN 的全网段广播，仅对以太网/热点/直连网口或当预算充裕时扫描当前 /24
            is_large_wlan = prefix_len < 24 and any(
                k in iface_name.lower() for k in ("wlan", "wi-fi", "wifi", "无线")
            )
            if is_large_wlan:
                continue
            base = ".".join(octets[:3])
            for host_id in range(1, 255):
                if budget_left <= 0:
                    break
                cand_ip = f"{base}.{host_id}"
                if cand_ip == self_ip:
                    continue
                if (cand_ip, 22) not in targets:
                    targets[(cand_ip, 22)] = {
                        "ip": cand_ip,
                        "port": 22,
                        "mac": "",
                        "interface": iface_name,
                        "channel": "active_subnet",
                        "vendor_hint": "",
                        "user_hint": "",
                    }
                    budget_left -= 1

    # mDNS (.local) 嵌入式主机名解析
    mdns_hits = await _resolve_mdns_board_hosts()
    for mh in mdns_hits:
        key = (mh["ip"], 22)
        existing = targets.get(key)
        targets[key] = {
            "ip": mh["ip"],
            "port": 22,
            "mac": existing["mac"] if existing else "",
            "interface": f"mDNS ({mh['hostname']})",
            "channel": "mdns",
            "vendor_hint": mh["vendor"],
            "user_hint": mh["user"],
            "hostname": mh["hostname"],
        }

    # 本机端口映射 / QEMU / WSL2 转发端口 (127.0.0.1:2222 等)
    for lport in LOCAL_FORWARDED_SSH_PORTS:
        targets[("127.0.0.1", lport)] = {
            "ip": "127.0.0.1",
            "port": lport,
            "mac": "LOCAL-LOOPBACK",
            "interface": f"本机端口映射 (:{lport})",
            "channel": "local_forward",
            "vendor_hint": "本机转发 / QEMU虚拟板",
            "user_hint": "root",
        }

    sem = asyncio.Semaphore(88)

    async def _check_target(t: dict[str, Any]) -> dict[str, Any] | None:
        ip = t["ip"]
        port = int(t["port"])
        # 主动子网探测采用 0.38s 快速超时，已知 ARP / mDNS 采用 0.9s 超时
        tout = 0.38 if t["channel"] == "active_subnet" else 0.9
        async with sem:
            banner = await _probe_tcp_ssh_banner(ip, port=port, timeout=tout)
        if banner is None:
            return None

        mac = t.get("mac") or arp_by_ip.get(ip, {}).get("mac", "")
        oui = mac[:8].upper() if mac and mac != "LOCAL-LOOPBACK" else ""
        vendor = (
            t.get("vendor_hint")
            or EMBEDDED_OUI_VENDORS.get(oui, "")
            or ("Raspberry Pi" if "raspbian" in banner.lower() else "")
            or ("Ubuntu / Linux 开发板" if "ubuntu" in banner.lower() else "Linux / SSH 开发板")
        )
        _, resolved_user, _, keys = await asyncio.to_thread(_resolve_openssh_params, ip, None, port)
        suggested_user = (
            resolved_user
            if resolved_user and resolved_user != "root"
            else (t.get("user_hint") or ("pi" if "Raspberry" in vendor else "root"))
        )
        is_managed = (ip, port) in managed_endpoints or (port == 22 and ip in managed_hosts)
        if t.get("hostname") and t["hostname"] in managed_hosts:
            is_managed = True
        return {
            "ip": ip,
            "port": port,
            "mac": mac or "已连通 (跨层/直连)",
            "interface": t["interface"],
            "channel": t["channel"],
            "hostname": t.get("hostname", ""),
            "vendor": vendor,
            "ssh_banner": banner[:80],
            "suggested_user": suggested_user,
            "has_local_key": len(keys) > 0,
            "already_managed": is_managed,
        }

    results = await asyncio.gather(*[_check_target(t) for t in targets.values()])
    found = [r for r in results if r is not None]

    # 若主动扫描新唤醒了邻居，回填最新 ARP MAC 与厂商信息
    if any(r["mac"].startswith("已连通") for r in found):
        refreshed_arp = {n["ip"]: n for n in await asyncio.to_thread(_read_os_arp_neighbors)}
        for r in found:
            if r["ip"] in refreshed_arp and r["mac"].startswith("已连通"):
                r["mac"] = refreshed_arp[r["ip"]]["mac"]
                oui = r["mac"][:8].upper()
                if oui in EMBEDDED_OUI_VENDORS:
                    r["vendor"] = EMBEDDED_OUI_VENDORS[oui]

    found.sort(key=lambda x: (x["already_managed"], x["ip"], x["port"]))
    return found


def _list_local_ipv4_subnets() -> list[dict[str, Any]]:
    """列出宿主机当前活跃的直连 IPv4 网卡及前缀长度（自动排除代理 TUN 虚拟网卡与回环）"""
    items: list[dict[str, Any]] = []
    sys_name = platform.system().lower()
    excluded_if_keywords = ("meta", "clash", "sing-box", "tun", "wintun", "loopback", "tailscale")

    if sys_name == "windows":
        ps_cmd = (
            "Get-NetIPAddress -AddressFamily IPv4 | "
            "Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | "
            "ForEach-Object { \"$($_.InterfaceAlias)|$($_.IPAddress)|$($_.PrefixLength)\" }"
        )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            for line in proc.stdout.splitlines():
                parts = line.strip().split("|")
                if len(parts) != 3:
                    continue
                iface, ip, plen = parts
                if ip.startswith("198.18.") or any(k in iface.lower() for k in excluded_if_keywords):
                    continue
                try:
                    items.append({"interface": iface, "ip": ip, "prefix_len": int(plen)})
                except ValueError:
                    pass
        except Exception:
            pass
    else:
        try:
            proc = subprocess.run(
                ["ip", "-4", "-o", "addr", "show"],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            for line in proc.stdout.splitlines():
                # 2: eth0    inet 192.168.138.1/24 brd ...
                m = re.search(r"^\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+)/(\d+)", line.strip())
                if m:
                    iface, ip, plen = m.groups()
                    if ip.startswith(("127.", "169.254.", "198.18.")):
                        continue
                    if any(k in iface.lower() for k in excluded_if_keywords):
                        continue
                    items.append({"interface": iface, "ip": ip, "prefix_len": int(plen)})
        except Exception:
            pass
    return items


async def _resolve_mdns_board_hosts() -> list[dict[str, str]]:
    """并发解析常见嵌入式开发板的 .local mDNS 域名"""
    import socket

    loop = asyncio.get_running_loop()

    async def _lookup_one(hostname: str, vendor: str, default_user: str) -> dict[str, str] | None:
        try:
            infos = await asyncio.wait_for(
                loop.getaddrinfo(hostname, 22, family=socket.AF_INET, type=socket.SOCK_STREAM),
                timeout=0.45,
            )
            for info in infos:
                ip = info[4][0]
                if ip and not ip.startswith(("127.", "198.18.")):
                    return {"hostname": hostname, "ip": ip, "vendor": vendor, "user": default_user}
        except Exception:
            return None
        return None

    res = await asyncio.gather(
        *[_lookup_one(h, v, u) for h, v, u in COMMON_MDNS_BOARD_HOSTS]
    )
    return [r for r in res if r is not None]


# ================================================================
#  4. 本机 USB 串口 / 板载调试器 (COM / ttyUSB / ttyACM) 自动枚举识别
# ================================================================


def _scan_local_serial_ports_sync(managed_ports: set[str]) -> list[dict[str, Any]]:
    """扫描宿主机所有物理串口与 USB 转串口 / ST-Link / J-Link / ESP32 / Pico 开发板"""
    try:
        import serial.tools.list_ports as list_ports
    except ImportError:
        return []

    ports_out: list[dict[str, Any]] = []
    for p in list_ports.comports():
        dev = (p.device or "").strip()
        if not dev:
            continue
        desc = (p.description or "").strip()
        hwid = (p.hwid or "").strip()
        hwid_upper = hwid.upper()
        mfg = (getattr(p, "manufacturer", None) or "").strip()

        # 提取 VID:PID
        m_vid = re.search(r"VID[_:]([0-9A-F]{4})", hwid_upper)
        m_pid = re.search(r"PID[_:]([0-9A-F]{4})", hwid_upper)
        vid = m_vid.group(1) if m_vid else (f"{p.vid:04X}" if getattr(p, "vid", None) else "")
        pid = m_pid.group(1) if m_pid else (f"{p.pid:04X}" if getattr(p, "pid", None) else "")

        is_bluetooth = "BTHENUM" in hwid_upper or "蓝牙" in desc or "BLUETOOTH" in desc.upper()
        is_legacy_acpi = hwid_upper.startswith("ACPI\\") and not vid
        is_usb = ("USB" in hwid_upper) or bool(vid) or dev.startswith(("/dev/ttyUSB", "/dev/ttyACM"))

        chip_vendor, board_hint = USB_SERIAL_VID_VENDORS.get(
            vid,
            (
                mfg or ("蓝牙虚拟串口" if is_bluetooth else "主板原生串口" if is_legacy_acpi else "串口设备"),
                "蓝牙 SPP 串口" if is_bluetooth else "RS232/UART 端口" if is_legacy_acpi else "嵌入式 UART 板卡",
            ),
        )

        category = "usb_board" if (is_usb and not is_bluetooth) else "system_or_bt"
        clean_suffix = dev.replace("/dev/", "")
        suggested_name = (
            f"{board_hint.split(' ')[0]}-{clean_suffix}"
            if category == "usb_board"
            else f"UART-{clean_suffix}"
        )

        ports_out.append(
            {
                "device": dev,
                "description": desc or dev,
                "hwid": hwid,
                "vid_pid": f"{vid}:{pid}" if vid and pid else "",
                "chip_vendor": chip_vendor,
                "board_hint": board_hint,
                "category": category,  # 'usb_board' (推荐开发板) | 'system_or_bt' (蓝牙/主板传统口，默认折叠)
                "suggested_baud": 115200,
                "suggested_name": suggested_name,
                "already_managed": dev.upper() in managed_ports,
            }
        )

    ports_out.sort(
        key=lambda x: (
            0 if x["category"] == "usb_board" else 1,
            x["already_managed"],
            x["device"],
        )
    )
    return ports_out


async def discover_local_boards(db: AsyncSession, deep_subnet: bool = True) -> dict[str, Any]:
    """一键全通道自动搜索本机上连接的或可达的开发板：
    - 通道 A: 本机 ~/.ssh/config 主机同步与连通探测
    - 通道 B: 直连网卡 /24 主动扫描 + ARP 邻居 + mDNS (.local) + 本机端口转发 (127.0.0.1:2222 等)
    - 通道 C: 本机 USB 串口 / 板载调试器 (CH340 / CP210x / FTDI / ST-Link / ESP32 / RP2040 / J-Link)
    """
    ssh_cfg_candidates = await asyncio.to_thread(_collect_ssh_config_candidates)
    local_ifaces = await asyncio.to_thread(_list_local_ipv4_subnets)

    res = await db.execute(select(Board).where(Board.is_active == True))
    active_boards = list(res.scalars().all())
    managed_serials = {
        (b.serial_port or "").strip().upper()
        for b in active_boards
        if b.conn_type == ConnType.SERIAL.value and b.serial_port
    }

    lan_task = asyncio.create_task(scan_lan_ssh_devices(db, deep_subnet=deep_subnet))
    serial_task = asyncio.create_task(asyncio.to_thread(_scan_local_serial_ports_sync, managed_serials))
    ssh_devices, serial_ports = await asyncio.gather(lan_task, serial_task)

    usb_boards = [p for p in serial_ports if p["category"] == "usb_board"]
    other_serials = [p for p in serial_ports if p["category"] != "usb_board"]

    return {
        "ssh_devices": ssh_devices,
        "serial_ports": serial_ports,
        "summary": {
            "ssh_found": len(ssh_devices),
            "ssh_unmanaged": sum(1 for d in ssh_devices if not d["already_managed"]),
            "usb_serial_found": len(usb_boards),
            "usb_serial_unmanaged": sum(1 for p in usb_boards if not p["already_managed"]),
            "other_serial_found": len(other_serials),
            "ssh_config_hosts": len(ssh_cfg_candidates),
            "scanned_interfaces": [f"{i['interface']} ({i['ip']}/{i['prefix_len']})" for i in local_ifaces],
        },
    }
