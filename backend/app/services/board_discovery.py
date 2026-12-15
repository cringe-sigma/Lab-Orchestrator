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
    - 一旦探测失败，记录具体错误原因并立即熔断暂停后台自动重试（仅用户手动点击探测/同步时才重测一次）。
    """
    prev_info = parse_hw_info_json(board.hw_info)

    if board.conn_type != ConnType.SSH.value:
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

    # 熔断保护：上次连接失败的板卡不再由后台守护协程每 20s 重复重试，等待用户排查后手动点击「探测」恢复
    if not manual_trigger and prev_info.get("retry_halted"):
        return board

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


async def maintain_all_ssh_boards(db: AsyncSession) -> None:
    """后台一轮自动维护：同步 ~/.ssh/config + 仅刷新健康在线且未熔断的未锁定板卡（失败板卡不自动重试）"""
    await sync_ssh_config_boards(db)

    res = await db.execute(
        select(Board).where(
            Board.is_active == True,
            Board.auto_maintain == True,
            Board.conn_type == ConnType.SSH.value,
        )
    )
    boards = list(res.scalars().all())

    for b in boards:
        await probe_single_ssh_board(db, b, force_even_if_locked=False, manual_trigger=False)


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
