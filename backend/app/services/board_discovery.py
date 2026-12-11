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
}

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


async def sync_ssh_config_boards(db: AsyncSession) -> dict[str, int]:
    """将服务器 ~/.ssh/config 中的开发板自动同步到数据库（幂等新增或补全别名/用户名）"""
    candidates = await asyncio.to_thread(_collect_ssh_config_candidates)
    if not candidates:
        return {"added": 0, "updated": 0, "total_config_hosts": 0}

    result = await db.execute(select(Board).where(Board.is_active == True))
    active_boards = list(result.scalars().all())

    added = 0
    updated = 0

    for cand in candidates:
        alias = cand["alias"]
        host = cand["host"]
        port = cand["port"]
        username = cand["username"]

        # 按 (host, port) 或 ssh_alias 查找已有板卡，防止重复创建
        matched = next(
            (
                b
                for b in active_boards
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
            if matched.discovery_source == DiscoverySource.MANUAL.value:
                matched.discovery_source = DiscoverySource.SSH_CONFIG.value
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
            active_boards.append(new_board)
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
    info["sampled_at"] = format_utc_iso(utc_now_naive())
    return info


async def probe_single_ssh_board(db: AsyncSession, board: Board, force_even_if_locked: bool = False) -> Board:
    """探测单块 SSH 板卡连通性与硬件遥测画像。
    当板卡正处于独占实验锁定状态且非用户强制手动点击探测时，自动静默跳过防计时污染。
    """
    if board.conn_type != ConnType.SSH.value:
        st = await board_manager.check_health(board, board.ssh_password or "")
        board.status = st.value
        if st in (BoardStatus.ONLINE, BoardStatus.BUSY):
            board.last_heartbeat = utc_now_naive()
        await db.commit()
        return board

    prev_info = parse_hw_info_json(board.hw_info)

    # 防干扰智能静默：板卡被锁定时不发任何后台 SSH 命令
    if board.locked_by is not None and not force_even_if_locked:
        prev_info["polling_paused_for_lock"] = True
        board.hw_info = json.dumps(prev_info, ensure_ascii=False)
        if board.status == BoardStatus.ONLINE.value:
            board.status = BoardStatus.BUSY.value
        await db.commit()
        return board

    try:
        # 快速 TCP 端口预检（1.5s），对未上电的离线板免去 15s SSH 握手超时与无效重连日志
        r_host, _, r_port, _ = await asyncio.to_thread(
            _resolve_openssh_params,
            board.host or "",
            board.username,
            board.port,
        )
        if not board.jump_host and await _probe_tcp_ssh_banner(r_host, r_port, timeout=1.5) is None:
            board.status = BoardStatus.OFFLINE.value
            await board_manager.disconnect(board.id)
            await db.commit()
            return board

        out = await board_manager.exec_on_board(
            board,
            TELEMETRY_PROBE_SCRIPT,
            board.ssh_password or "",
            timeout=8,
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
            board.status = BoardStatus.OFFLINE.value
            await board_manager.disconnect(board.id)
    except Exception:
        board.status = BoardStatus.OFFLINE.value
        await board_manager.disconnect(board.id)

    await db.commit()
    return board


async def maintain_all_ssh_boards(db: AsyncSession) -> None:
    """后台一轮完整维护：同步 ~/.ssh/config + 并发刷新所有开启 auto_maintain 的未锁定 SSH 板卡"""
    await sync_ssh_config_boards(db)

    res = await db.execute(
        select(Board).where(
            Board.is_active == True,
            Board.auto_maintain == True,
            Board.conn_type == ConnType.SSH.value,
        )
    )
    boards = list(res.scalars().all())

    # 顺序或小并发探测，避免在同一 Session 上并发 commit 冲突
    for b in boards:
        await probe_single_ssh_board(db, b, force_even_if_locked=False)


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


async def _probe_tcp_ssh_banner(ip: str, port: int = 22, timeout: float = 0.9) -> str | None:
    """快速探测目标 IP 的 22 端口是否开放并尝试读取 SSH Banner"""
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout=timeout)
        try:
            raw = await asyncio.wait_for(reader.readline(), timeout=0.6)
            banner = raw.decode("utf-8", errors="replace").strip()
            return banner or "SSH Port 22 Open"
        except asyncio.TimeoutError:
            return "SSH Port 22 Open"
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
    except Exception:
        return None


async def scan_lan_ssh_devices(db: AsyncSession) -> list[dict[str, Any]]:
    """扫描服务器直连网卡邻居表中所有开放 22 端口的 SSH 设备"""
    neighbors = await asyncio.to_thread(_read_os_arp_neighbors)
    if not neighbors:
        return []

    res = await db.execute(select(Board).where(Board.is_active == True))
    managed_hosts = {b.host for b in res.scalars().all() if b.host}

    async def _check_one(n: dict[str, str]) -> dict[str, Any] | None:
        banner = await _probe_tcp_ssh_banner(n["ip"], 22)
        if banner is None:
            return None
        oui = n["mac"][:8].upper()
        vendor = EMBEDDED_OUI_VENDORS.get(oui, "Linux / SSH 设备")
        # 也通过 ssh -G 看看 ~/.ssh/config 是否为该 IP 配置过默认用户
        _, resolved_user, _, keys = await asyncio.to_thread(_resolve_openssh_params, n["ip"], None, 22)
        return {
            "ip": n["ip"],
            "port": 22,
            "mac": n["mac"],
            "interface": n["interface"],
            "vendor": vendor,
            "ssh_banner": banner[:80],
            "suggested_user": resolved_user if resolved_user != "root" else ("pi" if "Raspberry" in vendor else "root"),
            "has_local_key": len(keys) > 0,
            "already_managed": n["ip"] in managed_hosts,
        }

    tasks = [_check_one(n) for n in neighbors]
    results = await asyncio.gather(*tasks)
    found = [r for r in results if r is not None]
    found.sort(key=lambda x: (x["already_managed"], x["ip"]))
    return found
