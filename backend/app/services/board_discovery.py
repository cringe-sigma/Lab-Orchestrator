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

# 单次只读 SSH 复合遥测与存储层次探测脚本（零副作用、免 PMU、免 root，< 150ms 返回）
TELEMETRY_PROBE_SCRIPT = (
    "export LC_ALL=C; "
    "echo \"__HOST__=$(hostname 2>/dev/null)\"; "
    "echo \"__ARCH__=$(uname -m 2>/dev/null)\"; "
    "echo \"__KERNEL__=$(uname -r 2>/dev/null)\"; "
    "NC=$(nproc 2>/dev/null || grep -c '^processor' /proc/cpuinfo 2>/dev/null); "
    "echo \"__CORES__=$NC\"; "
    "MODEL=$(tr -d '\\0' </proc/device-tree/model 2>/dev/null); "
    "[ -z \"$MODEL\" ] && MODEL=$(grep -m1 -E 'Model|model name|Hardware' /proc/cpuinfo 2>/dev/null | cut -d: -f2-); "
    "echo \"__MODEL__=$MODEL\"; "
    "COMPAT=$(tr '\\0' ',' </proc/device-tree/compatible 2>/dev/null); "
    "echo \"__SOC_COMPAT__=$COMPAT\"; "
    "CPU_NAME=$(lscpu 2>/dev/null | grep -m1 'Model name:' | cut -d: -f2-); "
    "echo \"__CPUNAME__=$CPU_NAME\"; "
    "GOV=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null); "
    "echo \"__GOV__=$GOV\"; "
    "FREQ=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null); "
    "echo \"__FREQ__=$FREQ\"; "
    "MAXF=$(cat /sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq 2>/dev/null); "
    "echo \"__MAXFREQ__=$MAXF\"; "
    "TEMP=$(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null); "
    "echo \"__TEMP__=$TEMP\"; "
    "LLC=$(cat /sys/devices/system/cpu/cpu0/cache/index3/size /sys/devices/system/cpu/cpu0/cache/index2/size 2>/dev/null | head -n1); "
    "echo \"__LLC__=$LLC\"; "
    "echo \"__PAGESIZE__=$(getconf PAGESIZE 2>/dev/null)\"; "
    "echo \"__HUGEPAGE_KB__=$(awk '/Hugepagesize/{print $2}' /proc/meminfo 2>/dev/null)\"; "
    "echo \"__NUMA_NODES__=$(ls -d /sys/devices/system/node/node[0-9]* 2>/dev/null | wc -l | tr -d ' ')\"; "
    "echo \"__GETCONF_CACHE__=$(getconf LEVEL1_ICACHE_SIZE 2>/dev/null)|$(getconf LEVEL1_ICACHE_ASSOC 2>/dev/null)|$(getconf LEVEL1_ICACHE_LINESIZE 2>/dev/null)|$(getconf LEVEL1_DCACHE_SIZE 2>/dev/null)|$(getconf LEVEL1_DCACHE_ASSOC 2>/dev/null)|$(getconf LEVEL1_DCACHE_LINESIZE 2>/dev/null)|$(getconf LEVEL2_CACHE_SIZE 2>/dev/null)|$(getconf LEVEL2_CACHE_ASSOC 2>/dev/null)|$(getconf LEVEL2_CACHE_LINESIZE 2>/dev/null)|$(getconf LEVEL3_CACHE_SIZE 2>/dev/null)|$(getconf LEVEL3_CACHE_ASSOC 2>/dev/null)|$(getconf LEVEL3_CACHE_LINESIZE 2>/dev/null)\"; "
    "LSCPU_C=$(lscpu 2>/dev/null | grep -E 'L1d cache:|L1i cache:|L2 cache:|L3 cache:' | tr '\\n' ';'); "
    "echo \"__LSCPU_CACHE__=$LSCPU_C\"; "
    "DT_IC=$(od -An -tu4 --endian=big /proc/device-tree/cpus/cpu@0/i-cache-size 2>/dev/null | tr -d ' '); "
    "DT_DC=$(od -An -tu4 --endian=big /proc/device-tree/cpus/cpu@0/d-cache-size 2>/dev/null | tr -d ' '); "
    "DT_LS=$(od -An -tu4 --endian=big /proc/device-tree/cpus/cpu@0/d-cache-line-size 2>/dev/null | tr -d ' '); "
    "echo \"__DT_L1__=${DT_IC}|${DT_DC}|${DT_LS}\"; "
    "CPUPARTS=$(awk -F: '/^processor/{p=$2+0;seen=1} /^CPU implementer/{gsub(/[ \\t]/,\"\",$2);imp[p]=$2} /^CPU part/{gsub(/[ \\t]/,\"\",$2);prt[p]=$2} /^model name/{sub(/^[ \\t]+/,\"\",$2);mn[p]=$2} END{if(seen){for(i=0;i<64;i++) if((i in prt)||(i in mn)) printf \"%d|%s|%s|%s;\",i,imp[i],prt[i],mn[i]}}' /proc/cpuinfo 2>/dev/null); "
    "echo \"__CPU_PARTS__=$CPUPARTS\"; "
    "LASTC=$(( ${NC:-1} > 1 ? ${NC:-1} - 1 : 0 )); "
    "for ci in 0 $LASTC; do "
    "  cdir=/sys/devices/system/cpu/cpu${ci}/cache; "
    "  [ -d \"$cdir\" ] || continue; "
    "  for d in \"$cdir\"/index[0-9]*; do "
    "    [ -d \"$d\" ] || continue; "
    "    echo \"__CACHEIDX__=cpu${ci}|$(basename \"$d\")|$(cat \"$d/level\" 2>/dev/null)|$(cat \"$d/type\" 2>/dev/null)|$(cat \"$d/size\" 2>/dev/null)|$(cat \"$d/ways_of_associativity\" 2>/dev/null)|$(cat \"$d/coherency_line_size\" 2>/dev/null)|$(cat \"$d/shared_cpu_list\" 2>/dev/null)|$(cat \"$d/number_of_sets\" 2>/dev/null)\"; "
    "  done; "
    "  [ \"$LASTC\" = \"0\" ] && break; "
    "done; "
    "MEM=$(awk '/MemTotal/{t=$2} /MemAvailable/{a=$2} END{print t,a}' /proc/meminfo 2>/dev/null); "
    "echo \"__MEM__=$MEM\"; "
    "SHM=$(df -Pm /dev/shm 2>/dev/null | awk 'NR==2{print $2,$4}'); "
    "echo \"__SHM__=$SHM\"; "
    "LOAD=$(awk '{print $1,$2,$3}' /proc/loadavg 2>/dev/null); "
    "echo \"__LOAD__=$LOAD\"; "
    "GCCV=$(export PATH=\"/usr/local/bin:/usr/bin:/bin:$PATH\"; "
    "if command -v gcc >/dev/null 2>&1; then echo \"gcc $(gcc -dumpfullversion -dumpversion 2>/dev/null)\"; "
    "elif command -v clang >/dev/null 2>&1; then echo \"clang $(clang -dumpversion 2>/dev/null)\"; "
    "elif command -v cc >/dev/null 2>&1; then echo \"cc $({ cc -dumpfullversion -dumpversion || cc --version | head -n1; } 2>/dev/null)\"; fi); "
    "echo \"__GCC_VER__=$GCCV\""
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


# ARM MIDR CPU Part -> 微架构技术参考手册 (TRM) 存储层次默认规格库
ARM_CPU_PART_SPECS: dict[str, dict[str, Any]] = {
    "0xd03": {
        "uarch": "Cortex-A53",
        "l1i_kb": 32,
        "l1i_ways": 2,
        "l1d_kb": 32,
        "l1d_ways": 4,
        "line_size_b": 64,
        "private_l2_kb": 0,
        "private_l2_ways": 0,
        "llc_level": "L2",
        "llc_kb": 512,
        "llc_ways": 16,
        "l1_tlb_spec": "私有 L1 iTLB 10项 / dTLB 10项 (Micro-TLB)",
        "l2_tlb_spec": "共享 L2 Unified TLB 512项 · 4路组相联 · 硬件 PTW",
        "coherency_protocol": "MOESI 嗅探一致性 + 内部 L2 SCU 仲裁",
    },
    "0xd05": {
        "uarch": "Cortex-A55",
        "l1i_kb": 32,
        "l1i_ways": 4,
        "l1d_kb": 32,
        "l1d_ways": 4,
        "line_size_b": 64,
        "private_l2_kb": 128,
        "private_l2_ways": 4,
        "llc_level": "L3",
        "llc_kb": 1024,
        "llc_ways": 16,
        "l1_tlb_spec": "私有 L1 iTLB 16项 / dTLB 16项",
        "l2_tlb_spec": "核内 L2 Unified TLB 1024项 · 4路组相联 · 硬件 PTW",
        "coherency_protocol": "ARM DynamIQ DSU (MESI / AMBA CHI 一致性)",
    },
    "0xd07": {
        "uarch": "Cortex-A57",
        "l1i_kb": 48,
        "l1i_ways": 3,
        "l1d_kb": 32,
        "l1d_ways": 2,
        "line_size_b": 64,
        "private_l2_kb": 0,
        "private_l2_ways": 0,
        "llc_level": "L2",
        "llc_kb": 2048,
        "llc_ways": 16,
        "l1_tlb_spec": "私有 L1 iTLB 48项 / dTLB 32项",
        "l2_tlb_spec": "共享 L2 Unified TLB 1024项 · 4路组相联 · 硬件 PTW",
        "coherency_protocol": "MOESI 嗅探一致性 + L2 MSHR 缺失队列",
    },
    "0xd08": {
        "uarch": "Cortex-A72",
        "l1i_kb": 48,
        "l1i_ways": 3,
        "l1d_kb": 32,
        "l1d_ways": 2,
        "line_size_b": 64,
        "private_l2_kb": 0,
        "private_l2_ways": 0,
        "llc_level": "L2",
        "llc_kb": 1024,
        "llc_ways": 16,
        "l1_tlb_spec": "私有 L1 iTLB 48项 · L1 dTLB 32项 (全相联)",
        "l2_tlb_spec": "核内/共享 L2 Unified TLB 1024项 · 4路组相联 · 硬件 PTW",
        "coherency_protocol": "MOESI 嗅探一致性 + 16-entry MSHR 缺失与写回队列 (WBQ)",
    },
    "0xd09": {
        "uarch": "Cortex-A73",
        "l1i_kb": 64,
        "l1i_ways": 4,
        "l1d_kb": 64,
        "l1d_ways": 4,
        "line_size_b": 64,
        "private_l2_kb": 0,
        "private_l2_ways": 0,
        "llc_level": "L2",
        "llc_kb": 1024,
        "llc_ways": 16,
        "l1_tlb_spec": "私有 L1 iTLB 48项 / dTLB 48项",
        "l2_tlb_spec": "L2 Unified TLB 1024项 · 4路组相联 · 硬件 PTW",
        "coherency_protocol": "MOESI 嗅探一致性 + MSHR 队列",
    },
    "0xd0b": {
        "uarch": "Cortex-A76",
        "l1i_kb": 64,
        "l1i_ways": 4,
        "l1d_kb": 64,
        "l1d_ways": 4,
        "line_size_b": 64,
        "private_l2_kb": 512,
        "private_l2_ways": 8,
        "llc_level": "L3",
        "llc_kb": 2048,
        "llc_ways": 16,
        "l1_tlb_spec": "私有 L1 iTLB 48项 · L1 dTLB 48项",
        "l2_tlb_spec": "L2 Unified TLB 1280项 · 5路组相联 · 双硬件 PTW",
        "coherency_protocol": "ARM DynamIQ Shared Unit (DSU · MESI / AMBA CHI)",
    },
    "0xd0c": {
        "uarch": "Neoverse-N1",
        "l1i_kb": 64,
        "l1i_ways": 4,
        "l1d_kb": 64,
        "l1d_ways": 4,
        "line_size_b": 64,
        "private_l2_kb": 1024,
        "private_l2_ways": 8,
        "llc_level": "L3",
        "llc_kb": 4096,
        "llc_ways": 16,
        "l1_tlb_spec": "私有 L1 iTLB 48项 · L1 dTLB 48项",
        "l2_tlb_spec": "L2 Unified TLB 1280项 · 5路组相联 · 硬件 PTW",
        "coherency_protocol": "AMBA CHI 片上网格一致性互连 (CMN)",
    },
    "0xd41": {
        "uarch": "Cortex-A78",
        "l1i_kb": 64,
        "l1i_ways": 4,
        "l1d_kb": 64,
        "l1d_ways": 4,
        "line_size_b": 64,
        "private_l2_kb": 256,
        "private_l2_ways": 8,
        "llc_level": "L3",
        "llc_kb": 2048,
        "llc_ways": 16,
        "l1_tlb_spec": "私有 L1 iTLB 48项 · L1 dTLB 48项",
        "l2_tlb_spec": "L2 Unified TLB 1536项 · 6路组相联 · 硬件 PTW",
        "coherency_protocol": "ARM DynamIQ DSU + 片上一致性 Fabric",
    },
    "0xd42": {
        "uarch": "Cortex-A78AE",
        "l1i_kb": 64,
        "l1i_ways": 4,
        "l1d_kb": 64,
        "l1d_ways": 4,
        "line_size_b": 64,
        "private_l2_kb": 256,
        "private_l2_ways": 8,
        "llc_level": "L3",
        "llc_kb": 4096,
        "llc_ways": 16,
        "l1_tlb_spec": "私有 L1 iTLB 48项 · L1 dTLB 48项",
        "l2_tlb_spec": "L2 Unified TLB 1536项 · 6路组相联 · 硬件 PTW",
        "coherency_protocol": "ARM DynamIQ DSU-AE + 低延迟一致性 Fabric",
    },
}


def _parse_cache_size_kb(raw: str | int | None) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, int):
        return raw // 1024 if raw >= 4096 else (raw if raw > 0 else None)
    s = str(raw).strip().upper()
    if not s or s == "0":
        return None
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([KMGBI]*)", s)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2)
    if unit.startswith("M"):
        return int(round(val * 1024))
    if unit.startswith("G"):
        return int(round(val * 1024 * 1024))
    if unit.startswith("K"):
        return int(round(val))
    # 纯字节数 (如 getconf / DT 返回的 32768 / 49152 / 1048576)
    ival = int(round(val))
    if ival >= 1024 and ival % 1024 == 0:
        return ival // 1024
    return ival if ival > 0 else None


def _is_shared_cpu_list(cpu_list_str: str) -> bool:
    s = (cpu_list_str or "").strip()
    return ("-" in s) or ("," in s)


def _infer_llc_kb(raw_llc: str, model: str, cpu_name: str) -> int | None:
    """解析末级缓存容量 (KiB)；若 ARM 设备树未在 sysfs 暴露 cache size 则按经典芯片型号识别"""
    parsed = _parse_cache_size_kb(raw_llc)
    if parsed:
        return parsed

    combined = f"{model} {cpu_name}".lower()
    if "rk3588" in combined:
        return 3072
    if "orin" in combined or "tegra234" in combined:
        return 4096
    if "raspberry pi 5" in combined or "bcm2712" in combined or "cortex-a76" in combined:
        return 2048
    if "raspberry pi 4" in combined or "bcm2711" in combined or "cortex-a72" in combined:
        return 1024
    if "raspberry pi 3" in combined or "bcm2837" in combined or "cortex-a53" in combined:
        return 512
    return None


def synthesize_board_memory_topology(
    info: dict[str, Any],
    board_name: str = "",
    board_type: str = "linux",
    conn_type: str = "ssh",
    vendor_hint: str = "",
    description: str = "",
) -> dict[str, Any]:
    """融合板端实测探测 (sysfs / getconf / procfs / device-tree) 与芯片手册规格库，生成完整的硬件共享存储层次拓扑。
    每一个关键参数均在 provenance 中明确标注来源：
      - 'probed': 板端内核 sysfs / getconf / procfs 实测读取
      - 'datasheet': 由探测/搜索识别出的 SoC / CPU 型号查微架构技术手册自动补全
      - 'override': 用户在拓扑面板手动校订覆盖
      - 'default': 通用嵌入式架构基线兜底
    """
    prov: dict[str, str] = {}

    raw_model = str(info.get("model") or "").strip()
    raw_compat = str(info.get("soc_compatible") or "").strip().lower()
    raw_cpu_name = str(info.get("cpu_name") or "").strip()
    raw_arch = str(info.get("arch") or "").strip()
    hay = f"{raw_model} {raw_compat} {raw_cpu_name} {board_name} {vendor_hint} {description}".lower()

    # 1. 判断是否为无 MMU 的 MCU / 裸机串口开发板
    is_mcu = (
        board_type == "mcu"
        or any(k in hay for k in ("stm32", "st-link", "esp32", "espressif", "rp2040", "pico", "arduino", "cortex-m"))
    )

    # 2. 匹配 SoC / 板卡手册档案
    soc_profile: dict[str, Any] = {}
    if "bcm2712" in hay or "raspberry pi 5" in hay:
        soc_profile = {
            "profile_id": "bcm2712_pi5",
            "board_model": "Raspberry Pi 5",
            "soc_name": "Broadcom BCM2712",
            "default_part": "0xd0b",
            "default_cores": 4,
            "interconnect_name": "ARM DynamIQ DSU + BCM2712 片上一致性互连",
            "dram_type": "LPDDR4X-4267 (32-bit)",
            "dram_geometry": "8 Banks · 每 Bank 独立行缓冲 Sense-Amp (4~8 KiB)",
        }
    elif "bcm2711" in hay or "raspberry pi 4" in hay or "compute module 4" in hay or "pi4" in hay:
        soc_profile = {
            "profile_id": "bcm2711_pi4",
            "board_model": "Raspberry Pi 4 Model B",
            "soc_name": "Broadcom BCM2711",
            "default_part": "0xd08",
            "default_cores": 4,
            "interconnect_name": "ARM CoreLink CCI / 片上缓存一致性互连总线 & MC 队列",
            "dram_type": "LPDDR4-3200 (32-bit)",
            "dram_geometry": "8 Banks · 每 Bank 唯一激活行缓冲 Sense-Amp (4~8 KiB)",
        }
    elif "bcm2837" in hay or "raspberry pi 3" in hay or "zero 2" in hay or "raspberry pi" in hay:
        soc_profile = {
            "profile_id": "bcm2837_pi3",
            "board_model": "Raspberry Pi (ARMv8 Cortex-A)",
            "soc_name": "Broadcom BCM2837 / BCM2711",
            "default_part": "0xd03" if ("pi 3" in hay or "zero 2" in hay or "bcm2837" in hay) else "0xd08",
            "default_cores": 4,
            "interconnect_name": "ARM 片上一致性互连与共享内存控制器",
            "dram_type": "LPDDR2 / LPDDR4",
            "dram_geometry": "8 Banks · 每 Bank 行缓冲 Sense-Amp (4~8 KiB)",
        }
    elif "rk3588" in hay or "orange pi 5" in hay or "rock 5" in hay or "radxa" in hay or "rockchip" in hay:
        soc_profile = {
            "profile_id": "rk3588_biglittle",
            "board_model": "Rockchip RK3588 多核开发板",
            "soc_name": "Rockchip RK3588 (4×A76 + 4×A55)",
            "default_part": "0xd0b",
            "little_part": "0xd05",
            "default_cores": 8,
            "llc_kb": 3072,
            "interconnect_name": "ARM DynamIQ DSU (3 MiB Shared L3) + 片上 NoC 互连",
            "dram_type": "LPDDR4X / LPDDR5 (64-bit 四通道)",
            "dram_geometry": "16 Banks · 四通道内存控制器读写队列",
        }
    elif "tegra234" in hay or "orin" in hay or "jetson" in hay or "nvidia" in hay:
        soc_profile = {
            "profile_id": "nvidia_jetson_orin",
            "board_model": "NVIDIA Jetson Orin / Tegra",
            "soc_name": "NVIDIA Tegra234 (Jetson Orin)",
            "default_part": "0xd42",
            "default_cores": 6,
            "llc_kb": 4096,
            "interconnect_name": "ARM DynamIQ DSU-AE + NVIDIA 一致性 Fabric (CPU+GPU 共享内存)",
            "dram_type": "LPDDR5 (128-bit 多通道)",
            "dram_geometry": "16 Banks · CPU 与 GPU/DLA 共享主存控制器队列",
        }
    elif any(k in hay for k in ("jh7110", "visionfive", "licheepi", "milkv", "riscv", "c910", "u74")):
        soc_profile = {
            "profile_id": "riscv64_soc",
            "board_model": "RISC-V 64 多核 Linux 开发板",
            "soc_name": "RISC-V 多核 SoC (JH7110 / TH1520)",
            "uarch": "RISC-V SiFive U74 / XuanTie C910",
            "isa_arch": "RISC-V RV64GC",
            "default_cores": 4,
            "l1i_kb": 32,
            "l1d_kb": 32,
            "llc_level": "L2",
            "llc_kb": 2048,
            "llc_ways": 16,
            "l1_tlb_spec": "私有 L1 iTLB 32项 / dTLB 32项",
            "l2_tlb_spec": "Sv39 MMU · 共享 L2 TLB 512项 · 硬件页表遍历器 (PTW)",
            "interconnect_name": "TileLink / AXI4 片上缓存一致性互连",
            "coherency_protocol": "目录式缓存一致性 + MSHR 队列",
            "dram_type": "LPDDR4 (32/64-bit)",
            "dram_geometry": "8 Banks · 每 Bank 行缓冲 Sense-Amp (4~8 KiB)",
        }
    elif is_mcu:
        if "esp32" in hay or "espressif" in hay or "cp210" in hay:
            soc_profile = {
                "profile_id": "mcu_esp32",
                "board_model": "Espressif ESP32 / ESP32-S3",
                "soc_name": "Espressif ESP32 SoC",
                "uarch": "Xtensa LX7 / RISC-V MCU",
                "isa_arch": "Xtensa / RV32IMC (无虚拟页表 MMU)",
                "default_cores": 2,
                "l1i_kb": 32,
                "l1d_kb": 64,
                "llc_level": "SRAM",
                "llc_kb": 512,
                "llc_ways": 8,
                "l1_tlb_spec": "物理地址直映 / MPU 内存保护单元",
                "l2_tlb_spec": "MPU 区域权限保护 + SPI Flash MMU 窗口映射",
                "interconnect_name": "双核共享内部 SRAM 总线 & Flash Cache 仲裁器",
                "coherency_protocol": "无硬件缓存嗅探 · 依赖自旋锁与原子指令访问共享 SRAM",
                "dram_type": "512 KiB 片上多区 SRAM (+ 可选外部 PSRAM)",
                "dram_geometry": "内部 IRAM/DRAM 分区 · 外部 SPI/OPI 总线队列争用",
            }
        elif "rp2040" in hay or "pico" in hay:
            soc_profile = {
                "profile_id": "mcu_rp2040",
                "board_model": "Raspberry Pi Pico (RP2040)",
                "soc_name": "Raspberry Pi RP2040",
                "uarch": "Cortex-M0+",
                "isa_arch": "ARMv6-M (MPU)",
                "default_cores": 2,
                "l1i_kb": 16,
                "l1d_kb": 0,
                "llc_level": "SRAM",
                "llc_kb": 264,
                "llc_ways": 2,
                "l1_tlb_spec": "ARMv6-M MPU 物理地址直映 (无页表 TLB)",
                "l2_tlb_spec": "16 KiB 2路 XIP Flash 共享指令缓存",
                "interconnect_name": "AHB-Lite 全交叉总线矩阵 (CPU0 + CPU1 + DMA)",
                "coherency_protocol": "6 个独立 32-bit SRAM Bank 条带化交织并发仲裁",
                "dram_type": "264 KiB 片上 6-Bank SRAM + QSPI Flash",
                "dram_geometry": "同 SRAM Bank 同周期多主访问触发 AHB 仲裁等待周期",
            }
        else:
            soc_profile = {
                "profile_id": "mcu_stm32",
                "board_model": raw_model or board_name or "ARM Cortex-M 嵌入式串口板",
                "soc_name": "STM32 / ARM Cortex-M MCU",
                "uarch": "Cortex-M7 / M4",
                "isa_arch": "ARMv7E-M (MPU)",
                "default_cores": 1,
                "l1i_kb": 16,
                "l1d_kb": 16,
                "llc_level": "SRAM",
                "llc_kb": 512,
                "llc_ways": 4,
                "l1_tlb_spec": "MPU 物理内存保护单元 (无虚拟页表 TLB)",
                "l2_tlb_spec": "ART Flash 预取加速器 + MPU 区域属性",
                "interconnect_name": "64-bit AXI + 多层 AHB 总线矩阵 (CPU + DMA1/DMA2)",
                "coherency_protocol": "CPU 与 DMA 并发访问同 SRAM 分区仲裁 / 需手动 Cache Clean",
                "dram_type": "片上 DTCM/ITCM + AXI 多分区 SRAM",
                "dram_geometry": "多 AHB 主设备争用同一 SRAM 从端口产生总线等待",
            }

    # 3. 解析 CPU 核数与逐核 Part 列表
    probed_cores = info.get("cpu_cores")
    if isinstance(probed_cores, int) and probed_cores > 0:
        cpu_cores = probed_cores
        prov["cpu_cores"] = "probed"
    else:
        cpu_cores = int(soc_profile.get("default_cores") or (1 if is_mcu else 4))
        prov["cpu_cores"] = "datasheet" if soc_profile else "default"

    cpu_parts_list: list[dict[str, str]] = info.get("probed_cpu_parts") or []
    part_by_core: dict[int, str] = {}
    name_by_core: dict[int, str] = {}
    for item in cpu_parts_list:
        cid = int(item.get("core", -1))
        if cid >= 0:
            if item.get("part"):
                part_by_core[cid] = str(item["part"]).lower()
            if item.get("model_name"):
                name_by_core[cid] = str(item["model_name"]).strip()

    # 推断主导微架构规格
    primary_part = part_by_core.get(0) or soc_profile.get("default_part") or ""
    if not primary_part:
        for pk, spec in ARM_CPU_PART_SPECS.items():
            if spec["uarch"].lower() in hay:
                primary_part = pk
                break

    arm_spec = ARM_CPU_PART_SPECS.get(primary_part, {})

    if raw_cpu_name:
        primary_uarch = raw_cpu_name
        prov["uarch"] = "probed"
    elif part_by_core.get(0) and part_by_core[0] in ARM_CPU_PART_SPECS:
        primary_uarch = ARM_CPU_PART_SPECS[part_by_core[0]]["uarch"]
        prov["uarch"] = "probed"
    elif arm_spec.get("uarch") or soc_profile.get("uarch"):
        primary_uarch = str(arm_spec.get("uarch") or soc_profile.get("uarch"))
        prov["uarch"] = "datasheet"
    else:
        primary_uarch = "x86_64 多核核心" if "x86" in raw_arch.lower() else "ARMv8-A 对称核心"
        prov["uarch"] = "default"

    if raw_model:
        board_model = raw_model
        prov["board_model"] = "probed"
    elif soc_profile.get("board_model"):
        board_model = str(soc_profile["board_model"])
        prov["board_model"] = "datasheet"
    else:
        board_model = board_name or "嵌入式多核开发板"
        prov["board_model"] = "default"

    if raw_compat:
        # 提取最具体的 SoC compatible 标识
        soc_tokens = [t.strip() for t in raw_compat.split(",") if t.strip()]
        soc_chip_tok = soc_tokens[-1] if soc_tokens else raw_compat
        soc_name = soc_profile.get("soc_name") or soc_chip_tok.upper().replace(",", " / ")
        prov["soc_name"] = "probed"
    elif soc_profile.get("soc_name"):
        soc_name = str(soc_profile["soc_name"])
        prov["soc_name"] = "datasheet"
    else:
        soc_name = f"{primary_uarch} SoC"
        prov["soc_name"] = "default"

    isa_arch = (
        f"ARMv8-A ({raw_arch})"
        if raw_arch in ("aarch64", "arm64")
        else (raw_arch if raw_arch else str(soc_profile.get("isa_arch") or "ARMv8-A (aarch64)"))
    )

    # 4. 解析实测多级缓存拓扑 (sysfs -> getconf -> device-tree -> lscpu -> datasheet)
    sysfs_caches: list[dict[str, Any]] = info.get("probed_caches") or []
    cpu0_caches = [c for c in sysfs_caches if c.get("cpu", "cpu0") == "cpu0"]
    tail_caches = [c for c in sysfs_caches if c.get("cpu", "cpu0") != "cpu0"]
    gc = info.get("probed_getconf_cache") or {}
    dt_l1 = info.get("probed_dt_l1") or {}
    lscpu_c = info.get("probed_lscpu_cache") or {}

    def _pick_l1(cache_type: str, gc_prefix: str, dt_key: str, lscpu_key: str, ds_kb_key: str, ds_ways_key: str):
        for c in cpu0_caches:
            if c.get("level") == 1 and str(c.get("type", "")).lower().startswith(cache_type.lower()):
                kb = _parse_cache_size_kb(c.get("size"))
                if kb:
                    ways = int(c["ways"]) if str(c.get("ways", "")).isdigit() else int(arm_spec.get(ds_ways_key) or 0)
                    line = int(c["line_size"]) if str(c.get("line_size", "")).isdigit() else 64
                    return kb, ways, line, "probed"
        if gc.get(f"{gc_prefix}_kb"):
            return (
                int(gc[f"{gc_prefix}_kb"]),
                int(gc.get(f"{gc_prefix}_ways") or arm_spec.get(ds_ways_key) or 0),
                int(gc.get(f"{gc_prefix}_line") or 64),
                "probed",
            )
        if dt_l1.get(dt_key):
            return (
                int(dt_l1[dt_key]),
                int(arm_spec.get(ds_ways_key) or 0),
                int(dt_l1.get("line_b") or 64),
                "probed",
            )
        if lscpu_c.get(lscpu_key):
            return (
                int(lscpu_c[lscpu_key]),
                int(arm_spec.get(ds_ways_key) or 0),
                64,
                "probed",
            )
        if ds_kb_key in arm_spec or ds_kb_key in soc_profile:
            kb_val = int(arm_spec.get(ds_kb_key, soc_profile.get(ds_kb_key, 32)))
            ways_val = int(arm_spec.get(ds_ways_key, 4))
            return kb_val, ways_val, int(arm_spec.get("line_size_b", 64)), "datasheet"
        return 32, 4, 64, "default"

    l1i_kb, l1i_ways, line_i, src_l1i = _pick_l1("instruction", "l1i", "l1i_kb", "l1i_kb", "l1i_kb", "l1i_ways")
    l1d_kb, l1d_ways, line_d, src_l1d = _pick_l1("data", "l1d", "l1d_kb", "l1d_kb", "l1d_kb", "l1d_ways")
    prov["l1i_kb"] = src_l1i
    prov["l1d_kb"] = src_l1d
    line_size_b = line_d or line_i or 64
    prov["line_size_b"] = "probed" if (src_l1d == "probed" or src_l1i == "probed") else ("datasheet" if arm_spec else "default")

    # 解析 L2 / L3：自动区分『核内私有 L2 + 共享 L3 (如 Cortex-A76 / Pi 5 / RK3588 / Orin)』与『无私有 L2、直接共享 L2 (如 Cortex-A72 / Pi 4)』
    l2_entry = next((c for c in cpu0_caches if c.get("level") == 2), None)
    l3_entry = next((c for c in cpu0_caches if c.get("level") == 3), None)

    private_l2_kb = 0
    private_l2_ways = 0
    llc_level = "SRAM" if is_mcu else "L2"
    llc_kb = int(info.get("llc_kb") or 0)
    llc_ways = 16
    llc_sets = 0
    llc_shared_scope = f"CPU 0 ~ CPU {max(0, cpu_cores - 1)} 全片共享" if cpu_cores > 1 else "单核片上独占"

    if l3_entry and _parse_cache_size_kb(l3_entry.get("size")):
        # 存在三级缓存 L3 -> L3 是共享 LLC，L2 (若存在且非全核共享) 为核私有或簇缓存
        llc_level = "L3"
        llc_kb = int(_parse_cache_size_kb(l3_entry.get("size")) or llc_kb or 2048)
        llc_ways = int(l3_entry["ways"]) if str(l3_entry.get("ways", "")).isdigit() else int(arm_spec.get("llc_ways") or 16)
        llc_sets = int(l3_entry["sets"]) if str(l3_entry.get("sets", "")).isdigit() else 0
        if l3_entry.get("shared_cpu_list"):
            llc_shared_scope = f"CPU {l3_entry['shared_cpu_list']} 共享 L3"
        prov["llc_kb"] = "probed"
        prov["llc_ways"] = "probed" if str(l3_entry.get("ways", "")).isdigit() else "datasheet"
        if l2_entry and _parse_cache_size_kb(l2_entry.get("size")):
            private_l2_kb = int(_parse_cache_size_kb(l2_entry.get("size")) or 0)
            private_l2_ways = int(l2_entry["ways"]) if str(l2_entry.get("ways", "")).isdigit() else int(arm_spec.get("private_l2_ways") or 8)
            prov["private_l2_kb"] = "probed"
    elif l2_entry and _parse_cache_size_kb(l2_entry.get("size")):
        l2_kb_val = int(_parse_cache_size_kb(l2_entry.get("size")) or 1024)
        l2_is_shared = _is_shared_cpu_list(str(l2_entry.get("shared_cpu_list") or "")) or cpu_cores == 1
        if l2_is_shared and not gc.get("l3_kb") and not lscpu_c.get("l3_kb"):
            llc_level = "L2"
            llc_kb = l2_kb_val
            llc_ways = int(l2_entry["ways"]) if str(l2_entry.get("ways", "")).isdigit() else int(arm_spec.get("llc_ways") or 16)
            llc_sets = int(l2_entry["sets"]) if str(l2_entry.get("sets", "")).isdigit() else 0
            if l2_entry.get("shared_cpu_list"):
                llc_shared_scope = f"CPU {l2_entry['shared_cpu_list']} 全核共享 L2"
            prov["llc_kb"] = "probed"
            prov["llc_ways"] = "probed" if str(l2_entry.get("ways", "")).isdigit() else "datasheet"
            prov["private_l2_kb"] = "probed"
        else:
            private_l2_kb = l2_kb_val
            private_l2_ways = int(l2_entry["ways"]) if str(l2_entry.get("ways", "")).isdigit() else 8
            llc_level = "L3"
            llc_kb = int(gc.get("l3_kb") or lscpu_c.get("l3_kb") or soc_profile.get("llc_kb") or arm_spec.get("llc_kb") or 2048)
            llc_ways = int(gc.get("l3_ways") or arm_spec.get("llc_ways") or 16)
            prov["private_l2_kb"] = "probed"
            prov["llc_kb"] = "probed" if (gc.get("l3_kb") or lscpu_c.get("l3_kb")) else "datasheet"
            prov["llc_ways"] = "probed" if gc.get("l3_ways") else "datasheet"
    elif gc.get("l3_kb") or lscpu_c.get("l3_kb"):
        llc_level = "L3"
        llc_kb = int(gc.get("l3_kb") or lscpu_c.get("l3_kb"))
        llc_ways = int(gc.get("l3_ways") or arm_spec.get("llc_ways") or 16)
        private_l2_kb = int(gc.get("l2_kb") or lscpu_c.get("l2_kb") or arm_spec.get("private_l2_kb") or 0)
        private_l2_ways = int(gc.get("l2_ways") or arm_spec.get("private_l2_ways") or 8)
        prov["llc_kb"] = "probed"
        prov["llc_ways"] = "probed" if gc.get("l3_ways") else "datasheet"
        prov["private_l2_kb"] = "probed" if (gc.get("l2_kb") or lscpu_c.get("l2_kb")) else "datasheet"
    elif gc.get("l2_kb") or lscpu_c.get("l2_kb"):
        llc_level = "L2"
        llc_kb = int(gc.get("l2_kb") or lscpu_c.get("l2_kb"))
        llc_ways = int(gc.get("l2_ways") or arm_spec.get("llc_ways") or 16)
        prov["llc_kb"] = "probed"
        prov["llc_ways"] = "probed" if gc.get("l2_ways") else "datasheet"
        prov["private_l2_kb"] = "probed"
    else:
        llc_level = str(soc_profile.get("llc_level") or arm_spec.get("llc_level") or ("SRAM" if is_mcu else "L2"))
        llc_kb = int(soc_profile.get("llc_kb") or arm_spec.get("llc_kb") or llc_kb or 1024)
        llc_ways = int(soc_profile.get("llc_ways") or arm_spec.get("llc_ways") or 16)
        private_l2_kb = int(arm_spec.get("private_l2_kb") or 0)
        private_l2_ways = int(arm_spec.get("private_l2_ways") or 0)
        src_fb = "datasheet" if (soc_profile or arm_spec) else "default"
        prov["llc_kb"] = src_fb
        prov["llc_ways"] = src_fb
        prov["private_l2_kb"] = src_fb

    # 5. 页大小、TLB、互连总线与 DRAM 规格
    if is_mcu:
        page_size_b = 0
        prov["page_size_b"] = "datasheet"
    elif isinstance(info.get("page_size_b"), int) and info["page_size_b"] > 0:
        page_size_b = int(info["page_size_b"])
        prov["page_size_b"] = "probed"
    else:
        page_size_b = 16384 if ("bcm2712" in hay or "raspberry pi 5" in hay) else 4096
        prov["page_size_b"] = "datasheet" if soc_profile else "default"

    hugepage_kb = int(info.get("hugepage_kb") or (2048 if page_size_b == 4096 else 32768 if page_size_b == 16384 else 0))
    numa_nodes = int(info.get("numa_nodes") or 1)

    l1_tlb_spec = str(arm_spec.get("l1_tlb_spec") or soc_profile.get("l1_tlb_spec") or "私有 L1 iTLB / L1 dTLB")
    l2_tlb_spec = str(
        arm_spec.get("l2_tlb_spec")
        or soc_profile.get("l2_tlb_spec")
        or f"{page_size_b // 1024}KiB 页映射 · 共享二级 TLB · 硬件页表遍历器 (PTW)"
    )
    prov["l2_tlb_spec"] = "datasheet" if (arm_spec or soc_profile) else "default"

    interconnect_name = str(
        soc_profile.get("interconnect_name")
        or "片上缓存一致性互连总线 & 内存控制器队列"
    )
    coherency_protocol = str(
        arm_spec.get("coherency_protocol")
        or soc_profile.get("coherency_protocol")
        or "MOESI 嗅探一致性 + 脏行写回队列 (WBQ) + 读写切换仲裁"
    )
    prov["coherency_protocol"] = "datasheet" if (arm_spec or soc_profile) else "default"

    dram_total_mb = int(info.get("mem_total_mb") or 0)
    prov["dram_total_mb"] = "probed" if dram_total_mb > 0 else ("datasheet" if is_mcu else "default")
    dram_type = str(soc_profile.get("dram_type") or ("片上 SRAM" if is_mcu else "LPDDR4 / DDR4 SDRAM"))
    dram_geometry = str(
        soc_profile.get("dram_geometry")
        or "多 Bank 并行 · 每 Bank 唯一激活行缓冲 Sense-Amp (4~8 KiB)"
    )
    prov["dram_type"] = "datasheet" if soc_profile else "default"

    # 6. 构建逐核微架构明细（支持同构多核及 RK3588 等大小核异构拓扑）
    distinct_parts = {p for p in part_by_core.values() if p}
    is_heterogeneous = len(distinct_parts) > 1 or bool(soc_profile.get("little_part") and not distinct_parts)
    tail_l1i = None
    tail_l1d = None
    tail_l2 = None
    for c in tail_caches:
        if c.get("level") == 1 and str(c.get("type", "")).lower().startswith("instruction"):
            tail_l1i = _parse_cache_size_kb(c.get("size"))
        elif c.get("level") == 1 and str(c.get("type", "")).lower().startswith("data"):
            tail_l1d = _parse_cache_size_kb(c.get("size"))
        elif c.get("level") == 2 and not _is_shared_cpu_list(str(c.get("shared_cpu_list") or "")):
            tail_l2 = _parse_cache_size_kb(c.get("size"))

    cores_detail: list[dict[str, Any]] = []
    for cid in range(cpu_cores):
        c_part = part_by_core.get(cid)
        if not c_part and soc_profile.get("little_part") and cpu_cores >= 8:
            c_part = soc_profile["little_part"] if cid < (cpu_cores // 2) else soc_profile.get("default_part", "")
        c_spec = ARM_CPU_PART_SPECS.get(c_part or "", {})
        is_tail_cluster = is_heterogeneous and cid >= (cpu_cores // 2)
        c_uarch = name_by_core.get(cid) or c_spec.get("uarch") or primary_uarch
        c_l1i = (tail_l1i if (is_tail_cluster and tail_l1i) else None) or c_spec.get("l1i_kb") or l1i_kb
        c_l1d = (tail_l1d if (is_tail_cluster and tail_l1d) else None) or c_spec.get("l1d_kb") or l1d_kb
        c_pl2 = (tail_l2 if (is_tail_cluster and tail_l2 is not None) else None)
        if c_pl2 is None:
            c_pl2 = c_spec.get("private_l2_kb", private_l2_kb)
        cores_detail.append({
            "core_id": cid,
            "uarch": c_uarch,
            "l1i_kb": int(c_l1i),
            "l1d_kb": int(c_l1d),
            "private_l2_kb": int(c_pl2 or 0),
        })

    topo: dict[str, Any] = {
        "profile_id": soc_profile.get("profile_id") or ("mcu_generic" if is_mcu else "linux_multicore"),
        "board_model": board_model,
        "soc_name": soc_name,
        "isa_arch": isa_arch,
        "uarch": primary_uarch,
        "has_mmu": not is_mcu,
        "is_heterogeneous": is_heterogeneous,
        "cpu_cores": cpu_cores,
        "freq_mhz": int(info.get("freq_mhz") or info.get("max_freq_mhz") or 0),
        "max_freq_mhz": int(info.get("max_freq_mhz") or info.get("freq_mhz") or 0),
        "numa_nodes": max(1, numa_nodes),
        "l1i_kb": int(l1i_kb),
        "l1i_ways": int(l1i_ways),
        "l1d_kb": int(l1d_kb),
        "l1d_ways": int(l1d_ways),
        "line_size_b": int(line_size_b),
        "has_private_l2": bool(private_l2_kb > 0),
        "private_l2_kb": int(private_l2_kb),
        "private_l2_ways": int(private_l2_ways),
        "llc_level": llc_level,
        "llc_kb": int(llc_kb),
        "llc_ways": int(llc_ways),
        "llc_sets": int(llc_sets),
        "llc_shared_scope": llc_shared_scope,
        "page_size_b": int(page_size_b),
        "hugepage_kb": int(hugepage_kb),
        "l1_tlb_spec": l1_tlb_spec,
        "l2_tlb_spec": l2_tlb_spec,
        "interconnect_name": interconnect_name,
        "coherency_protocol": coherency_protocol,
        "dram_total_mb": int(dram_total_mb),
        "dram_type": dram_type,
        "dram_geometry": dram_geometry,
        "cores": cores_detail,
    }

    # 7. 应用用户在拓扑面板手工校订覆盖 (memory_topology_overrides)
    overrides = info.get("memory_topology_overrides")
    if isinstance(overrides, dict):
        editable_int_keys = {
            "cpu_cores", "l1i_kb", "l1i_ways", "l1d_kb", "l1d_ways",
            "line_size_b", "private_l2_kb", "private_l2_ways",
            "llc_kb", "llc_ways", "page_size_b", "dram_total_mb",
        }
        editable_str_keys = {
            "board_model", "soc_name", "uarch", "llc_level", "llc_shared_scope",
            "l1_tlb_spec", "l2_tlb_spec", "interconnect_name",
            "coherency_protocol", "dram_type", "dram_geometry",
        }
        for k, v in overrides.items():
            if v is None or v == "":
                continue
            if k in editable_int_keys:
                try:
                    topo[k] = int(v)
                    prov[k] = "override"
                except (ValueError, TypeError):
                    pass
            elif k in editable_str_keys:
                topo[k] = str(v).strip()
                prov[k] = "override"
        topo["has_private_l2"] = bool(int(topo.get("private_l2_kb") or 0) > 0)
        # 同步 cores 列表长度、覆盖值与共享缓存作用域描述
        target_n = max(1, min(32, int(topo["cpu_cores"])))
        if ("cpu_cores" in overrides or "llc_level" in overrides) and "llc_shared_scope" not in overrides:
            topo["llc_shared_scope"] = (
                f"CPU 0-{target_n - 1} 全核共享 {topo['llc_level']}" if target_n > 1 else f"单核片上 {topo['llc_level']}"
            )
        if len(topo["cores"]) != target_n or any(k in overrides for k in ("l1i_kb", "l1d_kb", "private_l2_kb", "uarch")):
            topo["cores"] = [
                {
                    "core_id": idx,
                    "uarch": topo["uarch"],
                    "l1i_kb": int(topo["l1i_kb"]),
                    "l1d_kb": int(topo["l1d_kb"]),
                    "private_l2_kb": int(topo["private_l2_kb"]),
                }
                for idx in range(target_n)
            ]

    probed_cnt = sum(1 for s in prov.values() if s == "probed")
    ds_cnt = sum(1 for s in prov.values() if s == "datasheet")
    ov_cnt = sum(1 for s in prov.values() if s == "override")
    def_cnt = sum(1 for s in prov.values() if s == "default")
    total_cnt = max(1, len(prov))
    known_cnt = probed_cnt + ds_cnt + ov_cnt

    if probed_cnt > 0 and ds_cnt > 0:
        mode_label = "实板探测 + 芯片规格自动补全"
    elif probed_cnt > 0:
        mode_label = "全量实板探测"
    elif ds_cnt > 0:
        mode_label = "按搜索型号规格库自动补全（待 SSH 实板探测）"
    else:
        mode_label = "通用多核基线规格（可探测或校订补全）"

    topo["provenance"] = prov
    topo["stats"] = {
        "probed_count": probed_cnt,
        "datasheet_count": ds_cnt,
        "override_count": ov_cnt,
        "default_count": def_cnt,
        "total_fields": total_cnt,
        "completion_pct": round((known_cnt / total_cnt) * 100),
        "mode_label": mode_label,
    }
    return topo


def ensure_memory_topology_in_hw_info(
    hw_info: dict[str, Any],
    board_name: str = "",
    board_type: str = "linux",
    conn_type: str = "ssh",
    description: str = "",
) -> dict[str, Any]:
    """确保返回的 hw_info 中始终带有最新合成补全的 memory_topology"""
    enriched = dict(hw_info or {})
    topo = synthesize_board_memory_topology(
        enriched,
        board_name=board_name,
        board_type=board_type,
        conn_type=conn_type,
        description=description,
    )
    enriched["memory_topology"] = topo
    if not enriched.get("llc_kb") and topo.get("llc_kb"):
        enriched["llc_kb"] = topo["llc_kb"]
    if not enriched.get("cpu_cores") and topo.get("cpu_cores"):
        enriched["cpu_cores"] = topo["cpu_cores"]
    return enriched


def _parse_telemetry_output(output: str, prev_info: dict[str, Any]) -> dict[str, Any]:
    kv: dict[str, str] = {}
    cache_idx_rows: list[str] = []
    for line in output.splitlines():
        if line.startswith("__CACHEIDX__="):
            cache_idx_rows.append(line.split("=", 1)[1].strip())
        elif line.startswith("__") and "=" in line:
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
    soc_compat = kv.get("__SOC_COMPAT__", "").strip().strip(",")
    if model:
        info["model"] = model
    if cpu_name:
        info["cpu_name"] = cpu_name
    if soc_compat:
        info["soc_compatible"] = soc_compat

    if kv.get("__PAGESIZE__", "").isdigit():
        info["page_size_b"] = int(kv["__PAGESIZE__"])
    if kv.get("__HUGEPAGE_KB__", "").isdigit():
        info["hugepage_kb"] = int(kv["__HUGEPAGE_KB__"])
    if kv.get("__NUMA_NODES__", "").isdigit() and int(kv["__NUMA_NODES__"]) > 0:
        info["numa_nodes"] = int(kv["__NUMA_NODES__"])

    # 解析 sysfs cache/index* 明细
    if cache_idx_rows:
        parsed_caches: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str]] = set()
        for row in cache_idx_rows:
            parts = row.split("|")
            if len(parts) < 8:
                continue
            cpu_tag, idx_tag, lvl_s, ctype, csize, ways_s, line_s, shared_s = parts[:8]
            sets_s = parts[8] if len(parts) > 8 else ""
            if (cpu_tag, idx_tag) in seen_keys or not lvl_s.isdigit():
                continue
            seen_keys.add((cpu_tag, idx_tag))
            parsed_caches.append({
                "cpu": cpu_tag,
                "index": idx_tag,
                "level": int(lvl_s),
                "type": ctype.strip(),
                "size": csize.strip(),
                "ways": int(ways_s) if ways_s.strip().isdigit() else None,
                "line_size": int(line_s) if line_s.strip().isdigit() else None,
                "shared_cpu_list": shared_s.strip(),
                "sets": int(sets_s) if sets_s.strip().isdigit() else None,
            })
        if parsed_caches:
            info["probed_caches"] = parsed_caches

    # 解析 POSIX getconf 缓存参数
    if kv.get("__GETCONF_CACHE__"):
        gp = kv["__GETCONF_CACHE__"].split("|")
        if len(gp) >= 12:
            gc_map: dict[str, int] = {}
            for idx_base, prefix in ((0, "l1i"), (3, "l1d"), (6, "l2"), (9, "l3")):
                kb_v = _parse_cache_size_kb(gp[idx_base])
                if kb_v:
                    gc_map[f"{prefix}_kb"] = kb_v
                if gp[idx_base + 1].strip().isdigit() and int(gp[idx_base + 1]) > 0:
                    gc_map[f"{prefix}_ways"] = int(gp[idx_base + 1])
                if gp[idx_base + 2].strip().isdigit() and int(gp[idx_base + 2]) > 0:
                    gc_map[f"{prefix}_line"] = int(gp[idx_base + 2])
            if gc_map:
                info["probed_getconf_cache"] = gc_map

    # 解析 DeviceTree cpu@0 L1 大小
    if kv.get("__DT_L1__"):
        dtp = kv["__DT_L1__"].split("|")
        dt_map: dict[str, int] = {}
        if len(dtp) >= 1 and dtp[0].isdigit() and int(dtp[0]) > 0:
            dt_map["l1i_kb"] = int(dtp[0]) // 1024
        if len(dtp) >= 2 and dtp[1].isdigit() and int(dtp[1]) > 0:
            dt_map["l1d_kb"] = int(dtp[1]) // 1024
        if len(dtp) >= 3 and dtp[2].isdigit() and int(dtp[2]) > 0:
            dt_map["line_b"] = int(dtp[2])
        if dt_map:
            info["probed_dt_l1"] = dt_map

    # 解析 lscpu 缓存汇总（按实例数还原单核/单簇容量）
    if kv.get("__LSCPU_CACHE__"):
        ls_map: dict[str, int] = {}
        for seg in kv["__LSCPU_CACHE__"].split(";"):
            if ":" not in seg:
                continue
            k_raw, v_raw = seg.split(":", 1)
            k_low = k_raw.strip().lower()
            m_sz = re.search(r"(\d+(?:\.\d+)?)\s*(KiB|MiB|K|M|B)", v_raw, re.IGNORECASE)
            if not m_sz:
                continue
            total_kb = _parse_cache_size_kb(f"{m_sz.group(1)}{m_sz.group(2)[0]}")
            if not total_kb:
                continue
            m_inst = re.search(r"\((\d+)\s+instance", v_raw, re.IGNORECASE)
            inst = int(m_inst.group(1)) if m_inst else 1
            per_inst_kb = max(1, total_kb // max(1, inst))
            if "l1i" in k_low:
                ls_map["l1i_kb"] = per_inst_kb
            elif "l1d" in k_low:
                ls_map["l1d_kb"] = per_inst_kb
            elif "l2" in k_low:
                ls_map["l2_kb"] = per_inst_kb
            elif "l3" in k_low:
                ls_map["l3_kb"] = per_inst_kb
        if ls_map:
            info["probed_lscpu_cache"] = ls_map

    # 解析 /proc/cpuinfo 各核 CPU implementer / part
    if kv.get("__CPU_PARTS__"):
        cparts: list[dict[str, str]] = []
        for seg in kv["__CPU_PARTS__"].split(";"):
            sp = seg.strip().split("|")
            if len(sp) >= 3 and sp[0].isdigit():
                cparts.append({
                    "core": sp[0],
                    "implementer": sp[1],
                    "part": sp[2],
                    "model_name": sp[3] if len(sp) > 3 else "",
                })
        if cparts:
            info["probed_cpu_parts"] = cparts

    llc_kb = _infer_llc_kb(kv.get("__LLC__", ""), model or info.get("model", ""), cpu_name or info.get("cpu_name", ""))
    if llc_kb:
        info["llc_kb"] = llc_kb

    if kv.get("__GOV__"):
        info["governor"] = kv["__GOV__"]
    if kv.get("__FREQ__", "").isdigit():
        info["freq_mhz"] = round(int(kv["__FREQ__"]) / 1000)
    if kv.get("__MAXFREQ__", "").isdigit():
        info["max_freq_mhz"] = round(int(kv["__MAXFREQ__"]) / 1000)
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

    if "__GCC_VER__" in kv:
        g_val = kv["__GCC_VER__"].strip()
        if g_val:
            info["gcc_ver"] = g_val
            info["has_board_gcc"] = True
        else:
            info.pop("gcc_ver", None)
            info["has_board_gcc"] = False

    info["memory_topology"] = synthesize_board_memory_topology(info)
    if info["memory_topology"].get("llc_kb"):
        info["llc_kb"] = info["memory_topology"]["llc_kb"]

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
        inferred_topo = synthesize_board_memory_topology(
            {},
            board_name=t.get("hostname") or vendor or f"SSH-{ip}",
            board_type="linux",
            conn_type="ssh",
            vendor_hint=f"{vendor} {banner[:80]} {t.get('hostname', '')}",
        )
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
            "inferred_topology": inferred_topo,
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
                    r["inferred_topology"] = synthesize_board_memory_topology(
                        {},
                        board_name=r.get("hostname") or r["vendor"],
                        board_type="linux",
                        conn_type="ssh",
                        vendor_hint=f"{r['vendor']} {r.get('ssh_banner', '')}",
                    )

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

        inferred_topo = synthesize_board_memory_topology(
            {},
            board_name=suggested_name,
            board_type="mcu" if category == "usb_board" else "linux",
            conn_type="serial",
            vendor_hint=f"{chip_vendor} {board_hint} {desc}",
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
                "inferred_topology": inferred_topo,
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
