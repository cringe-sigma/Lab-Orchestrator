"""板子管理、SSH 自动发现维护、排他锁控制与远程 Agent 轮询 API"""
from __future__ import annotations

import asyncio
import json
import secrets
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Header, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db, async_session_factory
from app.models.board import Board, BoardStatus, BoardType, ConnType, DiscoverySource
from app.models.user import User
from app.models.audit_log import record_audit_log
from app.api.auth import (
    verify_password,
    require_permission,
    get_effective_permissions,
)
from app.services.board_manager import board_manager
from app.services.board_power import (
    POWER_DRIVER_LABELS,
    POWER_PRESET_TEMPLATES,
    default_power_config,
    extract_board_power_config,
    execute_board_power_action,
)
from app.services.ssh_bootstrap import (
    get_local_ssh_setup_status,
    prepare_sdcard_headless_ssh,
    run_one_click_ssh_bootstrap,
    serial_enable_board_ssh_and_fetch_ip,
)
from app.services.remote_compiler import (
    describe_board_effective_compiler,
    install_board_gcc_with_ssh_proxy,
)
from app.services.board_discovery import (
    parse_hw_info_json,
    ensure_memory_topology_in_hw_info,
    sync_ssh_config_boards,
    probe_single_ssh_board,
    scan_lan_ssh_devices,
    discover_local_boards,
    get_auto_detected_unmanaged_snapshot,
)
from app.services.scheduler import (
    Scheduler,
    utc_now_naive,
    format_utc_iso,
    verify_board_exclusive_access,
)

router = APIRouter(prefix="/api/boards", tags=["板子管理"])


class BoardCreate(BaseModel):
    name: str
    board_type: str = "linux"
    conn_type: str = "ssh"
    host: str = ""
    port: int = 22
    username: str = ""
    ssh_password: str = ""
    ssh_alias: str = ""
    discovery_source: str = "manual"
    auto_maintain: bool = True
    # 跳板机
    jump_host: str = ""
    jump_port: int = 22
    jump_username: str = ""
    jump_password: str = ""
    serial_port: str = ""
    serial_baud: int = 115200
    tags: str = ""
    description: str = ""


class BoardUpdate(BaseModel):
    name: str
    board_type: str = "linux"
    conn_type: str = "ssh"
    host: str = ""
    port: int = 22
    username: str = ""
    ssh_password: str = ""        # 留空表示保持原密码不变
    clear_ssh_password: bool = False
    auto_maintain: bool = True
    jump_host: str = ""
    jump_port: int = 22
    jump_username: str = ""
    jump_password: str = ""       # 留空表示保持原跳板密码不变
    clear_jump_password: bool = False
    serial_port: str = ""
    serial_baud: int = 115200
    tags: str = ""
    description: str = ""


class LanAdoptRequest(BaseModel):
    ip: str
    port: int = 22
    username: str = "pi"
    ssh_password: str = ""
    name: str = ""


class SshOneClickBootstrapRequest(BaseModel):
    board_id: int | None = None
    name: str = ""
    host: str
    port: int = 22
    username: str = "pi"
    ssh_password: str = ""
    ssh_alias: str = ""
    install_pubkey: bool = True
    write_ssh_config: bool = True
    clear_password_after_key: bool = True
    auto_install_gcc: bool = False
    jump_host: str = ""
    jump_port: int = 22
    jump_username: str = ""
    jump_password: str = ""


class SerialEnableSshRequest(BaseModel):
    serial_port: str
    serial_baud: int = 115200
    username: str = "pi"
    password: str = ""


class SdCardEnableSshRequest(BaseModel):
    drive: str
    create_userconf: bool = False
    username: str = "pi"
    password: str = ""


class SerialAdoptRequest(BaseModel):
    serial_port: str
    serial_baud: int = 115200
    board_type: str = "mcu"
    name: str = ""
    description: str = ""


class AutoMaintainToggle(BaseModel):
    auto_maintain: bool


class TopologyOverrideRequest(BaseModel):
    overrides: dict[str, Any] = Field(default_factory=dict)
    reset: bool = False


class BoardResponse(BaseModel):
    id: int
    name: str
    board_type: str
    status: str
    conn_type: str
    host: str
    port: int
    username: str
    ssh_alias: str
    discovery_source: str
    auto_maintain: bool
    hw_info: dict[str, Any] = Field(default_factory=dict)
    jump_host: str
    serial_port: str
    serial_baud: int
    board_token: str | None = None
    tags: str
    description: str
    locked_by: int | None
    locked_by_name: str | None = None
    locked_at: str | None = None
    is_active: bool
    last_heartbeat: str | None


class BoardExecRequest(BaseModel):
    command: str
    password: str = ""


class BoardUnlockRequest(BaseModel):
    force: bool = False


class DeleteConfirm(BaseModel):
    password: str


async def _build_board_responses(
    boards: list[Board],
    db: AsyncSession,
    show_token: bool,
) -> list[BoardResponse]:
    locker_ids = {b.locked_by for b in boards if b.locked_by}
    users_map: dict[int, str] = {}
    if locker_ids:
        u_res = await db.execute(select(User).where(User.id.in_(locker_ids)))
        for u in u_res.scalars().all():
            users_map[u.id] = u.display_name or u.username

    items: list[BoardResponse] = []
    for b in boards:
        token_val = b.board_token if (show_token and b.conn_type == ConnType.REMOTE.value) else None
        parsed_hw = ensure_memory_topology_in_hw_info(
            parse_hw_info_json(b.hw_info),
            board_name=b.name,
            board_type=b.board_type,
            conn_type=b.conn_type,
            description=b.description or "",
        )
        parsed_hw["power_control"] = extract_board_power_config(parsed_hw, mask_secret=True)
        if b.conn_type == ConnType.SSH.value:
            parsed_hw["compiler_status"] = describe_board_effective_compiler(b)
        items.append(
            BoardResponse(
                id=b.id,
                name=b.name,
                board_type=b.board_type,
                status=b.status,
                conn_type=b.conn_type,
                host=b.host or "",
                port=b.port or 22,
                username=b.username or "",
                ssh_alias=b.ssh_alias or "",
                discovery_source=b.discovery_source or DiscoverySource.MANUAL.value,
                auto_maintain=True if b.auto_maintain is None else bool(b.auto_maintain),
                hw_info=parsed_hw,
                jump_host=b.jump_host or "",
                serial_port=b.serial_port or "",
                serial_baud=b.serial_baud or 115200,
                board_token=token_val,
                tags=b.tags or "",
                description=b.description or "",
                locked_by=b.locked_by,
                locked_by_name=users_map.get(b.locked_by) if b.locked_by else None,
                locked_at=format_utc_iso(b.locked_at),
                is_active=b.is_active,
                last_heartbeat=format_utc_iso(b.last_heartbeat),
            )
        )
    return items


@router.get("/auto-detected")
async def get_auto_detected_candidates(
    _user: User = Depends(require_permission("boards:read")),
):
    """返回后台守护协程自动感知到的本机未纳管 SSH / USB 串口开发板快照"""
    return get_auto_detected_unmanaged_snapshot()


@router.get("/power-presets")
async def get_board_power_presets(
    _user: User = Depends(require_permission("boards:read")),
):
    """返回常用远程电源控制与物理按键接口预设模板"""
    return {
        "drivers": POWER_DRIVER_LABELS,
        "presets": POWER_PRESET_TEMPLATES,
    }


@router.get("/ssh-setup-status")
async def get_ssh_one_click_setup_status(
    _user: User = Depends(require_permission("boards:read")),
):
    """获取本机 SSH 密钥准备状态、常见开发板默认用户名预设与已插入的 TF/SD 启动卡"""
    return await asyncio.to_thread(get_local_ssh_setup_status)


@router.post("/ssh-bootstrap")
async def one_click_bootstrap_ssh_board(
    data: SshOneClickBootstrapRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:create")),
):
    """网页一键配置 SSH 免密连接并纳管上线：
    自动生成本机密钥 -> 首次密码连接 -> 注入开发板 authorized_keys -> 写入本机 ~/.ssh/config -> 免密复连验证 -> 采集硬件拓扑纳管
    """
    host = data.host.strip()
    if not host:
        raise HTTPException(status_code=400, detail="请填写开发板 IP 地址或主机名")

    try:
        boot_res = await run_one_click_ssh_bootstrap(
            host=host,
            port=int(data.port or 22),
            username=data.username.strip() or "pi",
            password=data.ssh_password or "",
            ssh_alias=data.ssh_alias.strip() or data.name.strip(),
            install_pubkey=data.install_pubkey,
            write_ssh_config=data.write_ssh_config,
            auto_install_gcc=data.auto_install_gcc,
            jump_host=data.jump_host.strip(),
            jump_port=int(data.jump_port or 22),
            jump_username=data.jump_username.strip(),
            jump_password=data.jump_password or "",
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # 查找或创建/更新数据库中的 Board 记录
    board: Board | None = None
    if data.board_id:
        cand = await db.get(Board, data.board_id)
        if cand and cand.is_active:
            board = cand

    if board is None:
        q = await db.execute(
            select(Board).where(
                Board.is_active == True,
                Board.conn_type == ConnType.SSH.value,
                Board.host == host,
                Board.port == int(data.port or 22),
            )
        )
        board = q.scalar_one_or_none()

    passwordless_ok = bool(boot_res.get("passwordless_verified"))
    saved_pw = None if (passwordless_ok and data.clear_password_after_key) else (data.ssh_password or None)
    detected_hostname = (boot_res.get("env_check") or {}).get("hostname") or ""
    suffix = host.split(".")[-1] if "." in host else host
    eff_name = data.name.strip() or detected_hostname or f"SSH-Board-{suffix}"

    if board is None:
        board = Board(
            name=eff_name,
            board_type=BoardType.LINUX.value,
            status=BoardStatus.ONLINE.value,
            conn_type=ConnType.SSH.value,
            host=host,
            port=int(data.port or 22),
            username=data.username.strip() or "pi",
            ssh_password=saved_pw,
            ssh_alias=boot_res.get("ssh_alias") if data.write_ssh_config else "",
            jump_host=data.jump_host.strip() or None,
            jump_port=int(data.jump_port or 22),
            jump_username=data.jump_username.strip() or None,
            jump_password=data.jump_password or None,
            discovery_source=DiscoverySource.SSH_CONFIG.value if data.write_ssh_config else DiscoverySource.MANUAL.value,
            auto_maintain=True,
            hw_info="{}",
            created_at=utc_now_naive(),
        )
        db.add(board)
    else:
        if data.name.strip():
            board.name = data.name.strip()
        board.host = host
        board.port = int(data.port or 22)
        board.username = data.username.strip() or board.username or "pi"
        if passwordless_ok and data.clear_password_after_key:
            board.ssh_password = None
        elif data.ssh_password:
            board.ssh_password = data.ssh_password
        if data.write_ssh_config and boot_res.get("ssh_alias"):
            board.ssh_alias = boot_res["ssh_alias"]
        if data.jump_host.strip():
            board.jump_host = data.jump_host.strip()
            board.jump_port = int(data.jump_port or 22)
            board.jump_username = data.jump_username.strip() or None
            if data.jump_password:
                board.jump_password = data.jump_password
        board.auto_maintain = True

    await db.commit()
    await db.refresh(board)

    # 重置连接池旧句柄并立即采集完整多核/Cache 存储拓扑
    await board_manager.disconnect(board.id)
    await probe_single_ssh_board(db, board, force_even_if_locked=False, manual_trigger=True)
    await db.refresh(board)

    await record_audit_log(
        db,
        user.id,
        user.username,
        "board:ssh_bootstrap",
        board_id=board.id,
        board_name=board.name,
        details=(
            f"网页一键配置 SSH 连接 {board.username}@{board.host}:{board.port} "
            f"(免密公钥验证={'通过' if passwordless_ok else '密码回退'}, alias={board.ssh_alias or '-'})"
        ),
    )

    perms = await get_effective_permissions(user, db)
    board_resp = (await _build_board_responses([board], db, show_token=("boards:create" in perms)))[0]
    return {
        **boot_res,
        "board": board_resp,
    }


@router.post("/serial-enable-ssh")
async def enable_ssh_over_local_serial(
    data: SerialEnableSshRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:create")),
):
    """通过本机 USB 转串口自动登录未开 SSH 的 Linux 开发板，启动 sshd 服务并读取板端 IPv4 地址"""
    if not data.serial_port.strip():
        raise HTTPException(status_code=400, detail="请选择 USB 串口设备号")
    try:
        res = await serial_enable_board_ssh_and_fetch_ip(
            serial_port=data.serial_port.strip(),
            baud=int(data.serial_baud or 115200),
            username=data.username.strip() or "pi",
            password=data.password or "",
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"串口唤醒板端 SSH 失败: {exc}") from exc

    await record_audit_log(
        db,
        user.id,
        user.username,
        "board:serial_enable_ssh",
        details=f"通过串口 {data.serial_port} 启动板端 SSH，提取 IP={res.get('detected_ips')}",
    )
    return res


@router.post("/sdcard-enable-ssh")
async def enable_ssh_on_removable_sdcard(
    data: SdCardEnableSshRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:create")),
):
    """在本机读卡器中的可移动开发板启动分区 (bootfs) 一键写入 ssh 开启标记与可选 userconf.txt"""
    try:
        res = await asyncio.to_thread(
            prepare_sdcard_headless_ssh,
            data.drive,
            data.create_userconf,
            data.username,
            data.password,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    await record_audit_log(
        db,
        user.id,
        user.username,
        "board:sdcard_enable_ssh",
        details=f"在启动卡 {data.drive} 预置开启 SSH (userconf={data.create_userconf})",
    )
    return res


@router.get("/", response_model=list[BoardResponse])
async def list_boards(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:read")),
):
    """获取所有可用板子（包含自动同步与实时硬件遥测快照）"""
    await Scheduler(db).sync_booking_statuses()
    perms = await get_effective_permissions(user, db)
    show_token = "boards:create" in perms

    result = await db.execute(select(Board).where(Board.is_active == True).order_by(Board.id.asc()))
    boards = list(result.scalars().all())
    return await _build_board_responses(boards, db, show_token=show_token)


# ================================================================
#  SSH 自动发现、直连网段扫描与自动维护 API
# ================================================================


@router.post("/sync-ssh")
async def trigger_sync_ssh_boards(
    probe: bool = Query(default=True),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:read")),
):
    """立即同步服务器 ~/.ssh/config 中的所有板卡，并探测未锁定 SSH 板卡的硬件与温控/定频遥测"""
    sync_stats = await sync_ssh_config_boards(db, restore_deleted=True)

    result = await db.execute(select(Board).where(Board.is_active == True).order_by(Board.id.asc()))
    all_boards = list(result.scalars().all())

    if probe:
        for b in all_boards:
            if b.conn_type == ConnType.SSH.value and (b.auto_maintain is None or b.auto_maintain):
                await probe_single_ssh_board(db, b, force_even_if_locked=False, manual_trigger=True)

    perms = await get_effective_permissions(user, db)
    resp_boards = await _build_board_responses(all_boards, db, show_token=("boards:create" in perms))
    return {
        "sync": sync_stats,
        "boards": resp_boards,
    }


@router.post("/scan-lan")
async def trigger_scan_lan(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:read")),
):
    """扫描服务器直连网段、ARP 邻居、mDNS 与本机端口转发中开放 SSH 的嵌入式设备"""
    devices = await scan_lan_ssh_devices(db, deep_subnet=True)
    return {"devices": devices}


@router.post("/discover-local")
async def trigger_discover_local_boards(
    auto_sync_ssh: bool = Query(default=True),
    deep_subnet: bool = Query(default=True),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:read")),
):
    """全通道自动搜索本机开发板：
    1) 自动同步本机 ~/.ssh/config 主机；
    2) 主动扫描直连网卡 /24 子网、ARP 邻居表、mDNS (.local) 与本机转发端口 (127.0.0.1:2222 等)；
    3) 自动枚举本机 USB 串口 / 板载调试器 (CH340 / CP210x / FTDI / ST-Link / ESP32 / J-Link / Pico)。
    """
    sync_stats = {"added": 0, "updated": 0, "total_config_hosts": 0}
    if auto_sync_ssh:
        sync_stats = await sync_ssh_config_boards(db, restore_deleted=True)

    discovery = await discover_local_boards(db, deep_subnet=deep_subnet)
    online_eps = {(d["ip"], int(d["port"])) for d in discovery.get("ssh_devices", [])}
    online_hosts = {d["ip"] for d in discovery.get("ssh_devices", [])} | {
        d["hostname"] for d in discovery.get("ssh_devices", []) if d.get("hostname")
    }

    result = await db.execute(select(Board).where(Board.is_active == True).order_by(Board.id.asc()))
    all_boards = list(result.scalars().all())
    for b in all_boards:
        if b.conn_type == ConnType.SSH.value and b.locked_by is None:
            b_ep = (b.host or "", int(b.port or 22))
            if b_ep in online_eps or (b.host and b.host in online_hosts) or b.status == BoardStatus.OFFLINE.value:
                if b_ep in online_eps or (b.host and b.host in online_hosts):
                    await probe_single_ssh_board(db, b, force_even_if_locked=False, manual_trigger=True)

    perms = await get_effective_permissions(user, db)
    resp_boards = await _build_board_responses(all_boards, db, show_token=("boards:create" in perms))

    return {
        "sync": sync_stats,
        "boards": resp_boards,
        **discovery,
    }


@router.post("/adopt-lan", response_model=BoardResponse)
async def adopt_lan_device(
    data: LanAdoptRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:create")),
):
    """将自动搜索发现的 SSH 设备一键纳管进自动维护池，并立即探测硬件画像"""
    ip = data.ip.strip()
    port = int(data.port or 22)
    if not ip:
        raise HTTPException(status_code=400, detail="设备 IP 不能为空")

    existing = await db.execute(
        select(Board).where(
            Board.is_active == True,
            Board.conn_type == ConnType.SSH.value,
            Board.host == ip,
            Board.port == port,
        )
    )
    board = existing.scalar_one_or_none()
    if not board:
        suffix = f"{ip.split('.')[-1]}:{port}" if port != 22 else ip.split(".")[-1]
        board = Board(
            name=data.name.strip() or f"SSH-Board-{suffix}",
            board_type=BoardType.LINUX.value,
            status=BoardStatus.OFFLINE.value,
            conn_type=ConnType.SSH.value,
            host=ip,
            port=port,
            username=data.username.strip() or "pi",
            ssh_password=data.ssh_password or None,
            discovery_source=DiscoverySource.LAN_SCAN.value,
            auto_maintain=True,
            hw_info="{}",
            created_at=utc_now_naive(),
        )
        db.add(board)
        await db.commit()
        await db.refresh(board)

    await probe_single_ssh_board(db, board, force_even_if_locked=False, manual_trigger=True)
    await record_audit_log(
        db,
        user.id,
        user.username,
        "board:adopt_lan",
        board_id=board.id,
        board_name=board.name,
        details=f"从本机自动发现纳管 SSH 板卡 {board.username}@{board.host}:{board.port}",
    )

    perms = await get_effective_permissions(user, db)
    return (await _build_board_responses([board], db, show_token=("boards:create" in perms)))[0]


@router.post("/adopt-serial", response_model=BoardResponse)
async def adopt_serial_device(
    data: SerialAdoptRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:create")),
):
    """将本机自动发现的 USB 串口开发板一键纳管并执行串口可用性检查"""
    dev = data.serial_port.strip()
    if not dev:
        raise HTTPException(status_code=400, detail="串口设备号不能为空")

    existing = await db.execute(
        select(Board).where(
            Board.is_active == True,
            Board.conn_type == ConnType.SERIAL.value,
            Board.serial_port == dev,
        )
    )
    board = existing.scalar_one_or_none()
    if not board:
        board = Board(
            name=data.name.strip() or f"USB-Board-{dev.replace('/dev/', '')}",
            board_type=data.board_type or BoardType.MCU.value,
            status=BoardStatus.OFFLINE.value,
            conn_type=ConnType.SERIAL.value,
            serial_port=dev,
            serial_baud=int(data.serial_baud or 115200),
            discovery_source=DiscoverySource.USB_SERIAL.value,
            auto_maintain=False,
            hw_info="{}",
            description=data.description.strip() or f"由本机串口自动搜索发现 ({dev})",
            created_at=utc_now_naive(),
        )
        db.add(board)
        await db.commit()
        await db.refresh(board)

    await probe_single_ssh_board(db, board, force_even_if_locked=False, manual_trigger=True)
    await record_audit_log(
        db,
        user.id,
        user.username,
        "board:adopt_serial",
        board_id=board.id,
        board_name=board.name,
        details=f"从本机 USB 串口自动搜索纳管 {board.serial_port} @ {board.serial_baud}bps",
    )

    perms = await get_effective_permissions(user, db)
    return (await _build_board_responses([board], db, show_token=("boards:create" in perms)))[0]


@router.patch("/{board_id}/auto-maintain", response_model=BoardResponse)
async def toggle_auto_maintain(
    board_id: int,
    data: AutoMaintainToggle,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:exec")),
):
    """开启或暂停单块板卡的后台定时 SSH 遥测巡检（重新开启时解除熔断并立即单次探测）"""
    import json as _json

    board = await db.get(Board, board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="板子不存在")

    board.auto_maintain = data.auto_maintain
    if data.auto_maintain:
        hw = parse_hw_info_json(board.hw_info)
        hw["retry_halted"] = False
        board.hw_info = _json.dumps(hw, ensure_ascii=False)
        await db.commit()
        await probe_single_ssh_board(db, board, force_even_if_locked=False, manual_trigger=True)
    else:
        await db.commit()
    await db.refresh(board)

    perms = await get_effective_permissions(user, db)
    return (await _build_board_responses([board], db, show_token=("boards:create" in perms)))[0]


# ================================================================
#  常规 CRUD 与单板探测
# ================================================================


@router.post("/", response_model=BoardResponse)
async def create_board(
    data: BoardCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:create")),
):
    """手动补充添加板子（SSH 板添加后自动执行一次硬件遥测采集）"""
    if not data.name.strip():
        raise HTTPException(status_code=400, detail="板子名称不能为空")

    board_token = secrets.token_urlsafe(24) if data.conn_type == ConnType.REMOTE.value else None

    board = Board(
        name=data.name.strip(),
        board_type=data.board_type,
        conn_type=data.conn_type,
        host=data.host.strip() or None,
        port=data.port or 22,
        username=data.username.strip() or None,
        ssh_password=data.ssh_password or None,
        ssh_alias=data.ssh_alias.strip() or None,
        discovery_source=data.discovery_source or DiscoverySource.MANUAL.value,
        auto_maintain=data.auto_maintain,
        hw_info="{}",
        jump_host=data.jump_host.strip() or None,
        jump_port=data.jump_port or 22,
        jump_username=data.jump_username.strip() or None,
        jump_password=data.jump_password or None,
        serial_port=data.serial_port.strip() or None,
        serial_baud=data.serial_baud or 115200,
        tags=data.tags,
        description=data.description,
        board_token=board_token,
        created_at=utc_now_naive(),
    )
    db.add(board)
    await db.commit()
    await db.refresh(board)

    if board.conn_type == ConnType.SSH.value:
        await probe_single_ssh_board(db, board, force_even_if_locked=False, manual_trigger=True)

    await record_audit_log(
        db,
        user.id,
        user.username,
        "board:create",
        board_id=board.id,
        board_name=board.name,
        details=f"类型={board.board_type}, 连接={board.conn_type}, 地址={board.host or board.serial_port or 'remote'}",
    )

    resp_list = await _build_board_responses([board], db, show_token=True)
    return resp_list[0]


@router.get("/{board_id}", response_model=BoardResponse)
async def get_board(
    board_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:read")),
):
    """获取单块板子信息"""
    board = await db.get(Board, board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="板子不存在")
    perms = await get_effective_permissions(user, db)
    resp_list = await _build_board_responses([board], db, show_token=("boards:create" in perms))
    return resp_list[0]


@router.put("/{board_id}", response_model=BoardResponse)
async def update_board(
    board_id: int,
    data: BoardUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:create")),
):
    """编辑板卡连接参数（修改后自动断开旧缓存连接并执行单次连通探测）"""
    import json as _json
    import secrets as _secrets

    board = await db.get(Board, board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="板子不存在")
    if not data.name.strip():
        raise HTTPException(status_code=400, detail="板子名称不能为空")
    if board.locked_by and board.locked_by != user.id and user.role != "admin":
        raise HTTPException(status_code=423, detail="板卡正由其他成员独占锁定中，暂时无法修改连接配置")

    new_host = data.host.strip() or None
    new_port = data.port or 22
    new_user = data.username.strip() or None

    # 若用户手动修改了原 ~/.ssh/config 自动纳管板卡的 IP/端口/用户名，转为 manual 防止下次同步被旧 config 覆盖
    if board.discovery_source == DiscoverySource.SSH_CONFIG.value:
        if new_host != board.host or new_port != (board.port or 22) or (new_user and new_user != board.username):
            board.discovery_source = DiscoverySource.MANUAL.value
            if new_host != board.host:
                board.ssh_alias = None

    board.name = data.name.strip()
    board.board_type = "mcu" if data.conn_type == ConnType.SERIAL.value else data.board_type
    board.conn_type = data.conn_type
    board.host = new_host
    board.port = new_port
    board.username = new_user
    if data.clear_ssh_password:
        board.ssh_password = None
    elif data.ssh_password:
        board.ssh_password = data.ssh_password

    board.auto_maintain = data.auto_maintain
    board.jump_host = data.jump_host.strip() or None
    board.jump_port = data.jump_port or 22
    board.jump_username = data.jump_username.strip() or None
    if data.clear_jump_password:
        board.jump_password = None
    elif data.jump_password:
        board.jump_password = data.jump_password

    board.serial_port = data.serial_port.strip() or None
    board.serial_baud = data.serial_baud or 115200
    board.tags = data.tags
    board.description = data.description

    if board.conn_type == ConnType.REMOTE.value and not board.board_token:
        board.board_token = _secrets.token_urlsafe(24)

    hw = parse_hw_info_json(board.hw_info)
    hw["retry_halted"] = False
    hw.pop("last_error", None)
    board.hw_info = _json.dumps(hw, ensure_ascii=False)

    await board_manager.disconnect(board.id)
    await db.commit()
    await db.refresh(board)

    await probe_single_ssh_board(db, board, force_even_if_locked=False, manual_trigger=True)

    await record_audit_log(
        db,
        user.id,
        user.username,
        "board:update",
        board_id=board.id,
        board_name=board.name,
        details=f"更新连接配置: conn={board.conn_type} target={board.host or board.serial_port or 'remote'}:{board.port}",
    )

    perms = await get_effective_permissions(user, db)
    return (await _build_board_responses([board], db, show_token=("boards:create" in perms)))[0]


@router.post("/{board_id}/check", response_model=BoardResponse)
async def check_board(
    board_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:read")),
):
    """手动触发单次板卡连通性与硬件遥测探测（若失败直接把错误原因写入 hw_info.last_error 并返回）"""
    board = await db.get(Board, board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="板子不存在")

    await probe_single_ssh_board(db, board, force_even_if_locked=False, manual_trigger=True)
    perms = await get_effective_permissions(user, db)
    return (await _build_board_responses([board], db, show_token=("boards:create" in perms)))[0]


@router.patch("/{board_id}/topology-overrides", response_model=BoardResponse)
async def update_board_topology_overrides(
    board_id: int,
    data: TopologyOverrideRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:create")),
):
    """保存或重置指定开发板的硬件共享存储拓扑校订参数（用于补全未能通过 sysfs 自动暴露的自定义板卡规格）"""
    import json as _json

    board = await db.get(Board, board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="板子不存在")

    hw = parse_hw_info_json(board.hw_info)
    if data.reset:
        hw.pop("memory_topology_overrides", None)
    else:
        cleaned = {k: v for k, v in (data.overrides or {}).items() if v is not None and v != ""}
        hw["memory_topology_overrides"] = cleaned

    hw = ensure_memory_topology_in_hw_info(
        hw,
        board_name=board.name,
        board_type=board.board_type,
        conn_type=board.conn_type,
        description=board.description or "",
    )
    board.hw_info = _json.dumps(hw, ensure_ascii=False)
    await db.commit()
    await db.refresh(board)

    perms = await get_effective_permissions(user, db)
    return (await _build_board_responses([board], db, show_token=("boards:create" in perms)))[0]


# ================================================================
#  板卡硬排他锁 (独占锁定 / 释放 / 管理员强制解锁)
# ================================================================


@router.post("/{board_id}/lock", response_model=BoardResponse)
async def lock_board(
    board_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:exec")),
):
    """独占锁定板卡（锁定期间后台 SSH 遥测轮询自动静默，防止干扰多核争用计时实验）"""
    import json as _json

    board = await db.get(Board, board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="板子不存在")

    await verify_board_exclusive_access(db, board, user, require_booking=True)

    board.locked_by = user.id
    board.locked_at = utc_now_naive()
    if board.status == BoardStatus.ONLINE.value:
        board.status = BoardStatus.BUSY.value

    hw = parse_hw_info_json(board.hw_info)
    hw["polling_paused_for_lock"] = True
    board.hw_info = _json.dumps(hw, ensure_ascii=False)

    await db.commit()
    await db.refresh(board)

    await record_audit_log(
        db,
        user.id,
        user.username,
        "board:lock",
        board_id=board.id,
        board_name=board.name,
        details="手动获取板卡独占锁（后台遥测自动静默）",
    )

    perms = await get_effective_permissions(user, db)
    return (await _build_board_responses([board], db, show_token=("boards:create" in perms)))[0]


@router.post("/{board_id}/unlock", response_model=BoardResponse)
async def unlock_board(
    board_id: int,
    data: BoardUnlockRequest = BoardUnlockRequest(),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:exec")),
):
    """释放板卡独占锁并恢复后台自动遥测"""
    import json as _json

    board = await db.get(Board, board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="板子不存在")

    if not board.locked_by:
        perms = await get_effective_permissions(user, db)
        return (await _build_board_responses([board], db, show_token=("boards:create" in perms)))[0]

    prev_locker = board.locked_by
    if prev_locker != user.id:
        if user.role != "admin" or not data.force:
            locker = await db.get(User, prev_locker)
            locker_name = (locker.display_name or locker.username) if locker else f"用户#{prev_locker}"
            raise HTTPException(
                status_code=403,
                detail=f"该板卡当前由 {locker_name} 锁定。仅本人可解锁，或由管理员确认强制解锁。",
            )

    board.locked_by = None
    board.locked_at = None
    if board.status == BoardStatus.BUSY.value:
        board.status = BoardStatus.ONLINE.value

    hw = parse_hw_info_json(board.hw_info)
    hw["polling_paused_for_lock"] = False
    board.hw_info = _json.dumps(hw, ensure_ascii=False)

    await db.commit()
    await db.refresh(board)

    action_name = "board:force_unlock" if prev_locker != user.id else "board:unlock"
    await record_audit_log(
        db,
        user.id,
        user.username,
        action_name,
        board_id=board.id,
        board_name=board.name,
        details=f"释放独占锁 (原占用者 user_id={prev_locker})",
    )

    perms = await get_effective_permissions(user, db)
    return (await _build_board_responses([board], db, show_token=("boards:create" in perms)))[0]


# ================================================================
#  单次命令执行与删除
# ================================================================


@router.post("/{board_id}/exec")
async def exec_on_board(
    board_id: int,
    data: BoardExecRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:exec")),
):
    """在板子上执行命令（强制检查排他锁与活跃预约，并写入操作审计日志）"""
    board = await db.get(Board, board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="板子不存在")

    await verify_board_exclusive_access(db, board, user, require_booking=True)

    command = data.command.strip()
    if not command:
        raise HTTPException(status_code=400, detail="命令不能为空")

    password = data.password or board.ssh_password or ""
    output = await board_manager.exec_on_board(board, command, password)
    is_conn_err = output.startswith("错误:")

    await record_audit_log(
        db,
        user.id,
        user.username,
        "board:exec_failed" if is_conn_err else "board:exec",
        board_id=board.id,
        board_name=board.name,
        details=f"cmd: {command}" + (f" | {output}" if is_conn_err else ""),
    )
    if is_conn_err:
        raise HTTPException(status_code=502, detail=output)
    return {"output": output}


@router.delete("/{board_id}")
async def delete_board(
    board_id: int,
    data: DeleteConfirm,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:delete")),
):
    """删除板子 — 需输入当前账号密码二次确认"""
    board = await db.get(Board, board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="板子不存在")

    if not verify_password(data.password, user.hashed_password):
        raise HTTPException(status_code=403, detail="密码错误")

    board_name = board.name
    board.is_active = False
    board.locked_by = None
    board.locked_at = None
    await board_manager.disconnect(board_id)
    await db.commit()

    await record_audit_log(
        db,
        user.id,
        user.username,
        "board:delete",
        board_id=board_id,
        board_name=board_name,
        details="软删除板卡并断开连接",
    )

    return {"success": True, "message": f"板子 '{board_name}' 已删除"}


# ================================================================
#  远程电源控制与物理开关/复位按键连接口 API
# ================================================================


class BoardPowerConfigUpdate(BaseModel):
    driver: str = "ssh_soft"
    wiring_mode: str = "power_rail"
    wol_mac: str = ""
    http_method: str = "GET"
    on_url: str = ""
    off_url: str = ""
    cycle_url: str = ""
    button_short_url: str = ""
    button_long_url: str = ""
    status_url: str = ""
    auth_token: str = ""          # 留空保持原密钥不变
    clear_auth_token: bool = False
    headers_json: str = ""
    on_body: str = ""
    off_body: str = ""
    relay_port: str = ""
    relay_baud: int = 9600
    payload_format: str = "hex"
    on_payload: str = "A0 01 01 A2"
    off_payload: str = "A0 01 00 A1"
    aux_board_id: int | None = None
    gpio_pin: int = 17
    active_low: bool = False
    on_cmd: str = ""
    off_cmd: str = ""
    pulse_cmd: str = ""
    cycle_delay_sec: float = 3.5
    pulse_short_ms: int = 300
    pulse_long_ms: int = 4500
    safe_shutdown_before_off: bool = True


class BoardPowerActionRequest(BaseModel):
    action: str  # on | off | cycle | button_short | button_long | soft_reboot | soft_poweroff | test
    force: bool = False


async def _schedule_post_boot_reprobe(board_id: int) -> None:
    """在远程上电或重启后于后台按 12s / 24s / 38s 梯度探测一次，连通即自动恢复在线"""
    for wait_s in (12.0, 12.0, 14.0):
        await asyncio.sleep(wait_s)
        try:
            async with async_session_factory() as session:
                b = await session.get(Board, board_id)
                if not b or not b.is_active:
                    return
                if b.conn_type == ConnType.SSH.value and b.host:
                    await probe_single_ssh_board(session, b, force_even_if_locked=True, manual_trigger=True)
                    if b.status in (BoardStatus.ONLINE.value, BoardStatus.BUSY.value):
                        return
        except Exception:
            continue


@router.put("/{board_id}/power-config", response_model=BoardResponse)
async def update_board_power_config(
    board_id: int,
    body: BoardPowerConfigUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:exec")),
):
    """配置开发板绑定的外部远程开关机/物理按键连接口参数"""
    board = await db.get(Board, board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="板子不存在")

    perms = await get_effective_permissions(user, db)
    if board.locked_by and board.locked_by != user.id and "users:manage" not in perms:
        raise HTTPException(status_code=409, detail="该开发板当前正被其他成员独占锁定，无法修改电源接口")

    hw = parse_hw_info_json(board.hw_info)
    prev_cfg = default_power_config()
    if isinstance(hw.get("power_control"), dict):
        prev_cfg.update(hw["power_control"])

    new_cfg = default_power_config()
    dump = body.model_dump()
    clear_tok = bool(dump.pop("clear_auth_token", False))
    incoming_tok = str(dump.pop("auth_token", "") or "").strip()

    for k, v in dump.items():
        if k in new_cfg:
            new_cfg[k] = v

    if clear_tok:
        new_cfg["auth_token"] = ""
    elif incoming_tok:
        new_cfg["auth_token"] = incoming_tok
    else:
        new_cfg["auth_token"] = prev_cfg.get("auth_token", "")

    new_cfg["last_power_state"] = prev_cfg.get("last_power_state", "unknown")
    new_cfg["last_action"] = prev_cfg.get("last_action", "")
    new_cfg["last_action_at"] = prev_cfg.get("last_action_at", "")

    hw["power_control"] = new_cfg
    board.hw_info = json.dumps(hw, ensure_ascii=False)
    await record_audit_log(
        db,
        user_id=user.id,
        username=user.username,
        action="board:power_config",
        board_id=board.id,
        board_name=board.name,
        details=f"配置远程电源/按键接口: driver={new_cfg['driver']}, mode={new_cfg['wiring_mode']}",
        commit=False,
    )
    await db.commit()
    await db.refresh(board)
    resp = await _build_board_responses([board], db, show_token=("boards:create" in perms))
    return resp[0]


@router.post("/{board_id}/power")
async def trigger_board_power_action(
    board_id: int,
    body: BoardPowerActionRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:exec")),
):
    """触发开发板远程开机、关机、断电硬重启、点按实体电源/复位按键或单次接口连通测试"""
    board = await db.get(Board, board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="板子不存在")

    perms = await get_effective_permissions(user, db)
    is_admin = "users:manage" in perms
    if body.action != "test":
        if board.locked_by and board.locked_by != user.id:
            if not (is_admin and body.force):
                raise HTTPException(
                    status_code=409,
                    detail="该板卡正被其他成员独占锁定实验中，为防损毁实验数据已拦截电源操作（管理员可强制执行）",
                )

    try:
        res = await execute_board_power_action(db, board, body.action)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"远程电源/开关接口执行失败: {exc}")

    if body.action != "test":
        await record_audit_log(
            db,
            user_id=user.id,
            username=user.username,
            action=f"board:power:{body.action}",
            board_id=board.id,
            board_name=board.name,
            details=res.get("message", ""),
            commit=False,
        )
        await db.commit()
        if res.get("expect_boot"):
            asyncio.create_task(_schedule_post_boot_reprobe(board.id))

    resp = await _build_board_responses([board], db, show_token=("boards:create" in perms))
    return {
        **res,
        "board": resp[0],
    }


# ================================================================
#  HTTP Agent 轮询模式 (兼容 bridge.ps1，强制 Token 校验)
# ================================================================


def _verify_agent_token_if_present(board: Board, token: str | None) -> None:
    if board.board_token and token != board.board_token:
        raise HTTPException(status_code=403, detail="无效或缺失的板卡代理 Token")


@router.post("/register-agent")
async def register_http_agent(data: dict, db: AsyncSession = Depends(get_db)):
    token = data.get("token", "")
    result = await db.execute(
        select(Board).where(
            Board.board_token == token,
            Board.conn_type == ConnType.REMOTE.value,
            Board.is_active == True,
        )
    )
    board = result.scalar_one_or_none()
    if not board:
        raise HTTPException(status_code=403, detail="无效的 Token")

    board.status = BoardStatus.BUSY.value if board.locked_by else BoardStatus.ONLINE.value
    board.last_heartbeat = utc_now_naive()
    await db.commit()
    return {"board_id": board.id, "name": board.name}


class BoardInstallGccRequest(BaseModel):
    sudo_password: str = ""


@router.post("/{board_id}/install-gcc")
async def install_board_native_gcc(
    board_id: int,
    body: BoardInstallGccRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:exec")),
):
    """在目标 Linux 开发板上一键安装原生 gcc + libc6-dev（若开发板网线直连无外网，自动启用服务器 SSH 反向隧道代理联网下载）"""
    board = await db.get(Board, board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="板子不存在")
    if board.conn_type != ConnType.SSH.value:
        raise HTTPException(status_code=400, detail="仅 SSH 连接的 Linux 开发板支持在线安装 gcc")

    perms = await get_effective_permissions(user, db)
    if board.locked_by and board.locked_by != user.id and "users:manage" not in perms:
        raise HTTPException(status_code=409, detail="该开发板当前正被其他成员独占锁定，无法执行环境安装")

    try:
        res = await install_board_gcc_with_ssh_proxy(board, sudo_password=body.sudo_password or "")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"连接开发板安装 gcc 失败: {exc}") from exc

    if res.get("ok"):
        await probe_single_ssh_board(db, board, force_even_if_locked=True, manual_trigger=True)
        await db.refresh(board)
        await record_audit_log(
            db,
            user.id,
            user.username,
            "board:install_gcc",
            board_id=board.id,
            board_name=board.name,
            details=res.get("message") or "一键安装板端原生 gcc",
        )

    resp_board = (await _build_board_responses([board], db, show_token=("boards:create" in perms)))[0]
    return {
        **res,
        "board": resp_board,
    }


@router.get("/{board_id}/pending-commands")
async def get_pending_commands(
    board_id: int,
    token: str | None = Query(default=None),
    x_board_token: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    board = await db.get(Board, board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="板子不存在")

    _verify_agent_token_if_present(board, token or x_board_token)

    board.last_heartbeat = utc_now_naive()
    if board.status == BoardStatus.OFFLINE.value:
        board.status = BoardStatus.BUSY.value if board.locked_by else BoardStatus.ONLINE.value
    await db.commit()
    return {"commands": board_manager.pop_pending_commands(board_id)}


@router.post("/{board_id}/command-result")
async def post_command_result(
    board_id: int,
    data: dict,
    token: str | None = Query(default=None),
    x_board_token: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    board = await db.get(Board, board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="板子不存在")

    _verify_agent_token_if_present(board, token or x_board_token or data.get("token"))

    board_manager.submit_command_result(
        cmd_id=str(data.get("cmd_id", "")),
        output=str(data.get("output", "")),
        error=str(data.get("error", "")),
    )
    return {"success": True}
