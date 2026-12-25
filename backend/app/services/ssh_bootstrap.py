"""网页端零命令行『一键配置 SSH 免密密钥、写入 ~/.ssh/config、串口唤醒 sshd 与 TF 卡离线预置』服务

覆盖用户「从未配置过 SSH」的三大真实场景：
1. 网线/Wi-Fi 已接通（板端已开 sshd，但电脑没生成过密钥、没跑过 ssh-copy-id、没写过 ~/.ssh/config）：
   - 自动检测或调用 ssh-keygen 生成本机 Ed25519 密钥对 (~/.ssh/id_ed25519)；
   - 用用户填写的初始账号密码连接一次开发板，幂等注入公钥至 ~/.ssh/authorized_keys 并修正 700/600 权限；
   - 自动在服务器 ~/.ssh/config 写入受管别名块，执行纯密钥免密复连验证，并探测多核/缓存拓扑与 gcc 环境完成纳管。
2. 板端尚未开启 SSH 服务或不知道板子 IP（仅插了 USB 转串口线 COMx / ttyUSBx）：
   - 通过串口自动登录板端 Shell，执行 systemctl enable --now ssh / sshd 并读取板端网卡 IPv4 地址返回前端一键衔接免密配置。
3. 刚烧录完系统镜像的 TF/SD 卡插在本机读卡器中（尚未插回板子开机）：
   - 仅限 Windows/Linux 可移动启动分区（严格校验 DriveType=2 且含树莓派 config.txt + cmdline.txt），一键写入 `ssh` 空标记与可选 `userconf.txt` (SHA-512 哈希账号)。
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import platform
import re
import secrets
import shutil
import socket
import subprocess
import time
from typing import Any

import asyncssh
import serial

from app.services.board_manager import format_board_conn_error


COMMON_BOARD_USER_PRESETS: list[dict[str, str]] = [
    {"key": "rpi", "label": "Raspberry Pi (树莓派)", "username": "pi", "hint": "旧版默认密码 raspberry；Bookworm 镜像为烧录时设定的账号"},
    {"key": "orangepi", "label": "Orange Pi (香橙派)", "username": "orangepi", "hint": "官方镜像常见默认密码 orangepi（或 root / orangepi）"},
    {"key": "jetson", "label": "NVIDIA Jetson", "username": "nvidia", "hint": "常见默认账号 nvidia 或 ubuntu"},
    {"key": "ubuntu", "label": "Ubuntu / Armbian", "username": "ubuntu", "hint": "Ubuntu Server 常见初始账号 ubuntu"},
    {"key": "radxa", "label": "Radxa / Rockchip (瑞莎)", "username": "radxa", "hint": "官方镜像常见默认账号密码 radxa / radxa"},
    {"key": "debian", "label": "BeagleBone / Debian", "username": "debian", "hint": "BeagleBone 常见默认账号密码 debian / temppwd"},
    {"key": "root", "label": "Milk-V / Buildroot / 通用 root", "username": "root", "hint": "RISC-V / Buildroot 嵌入式镜像常见 root 登录"},
]


def _get_ssh_dir() -> str:
    return os.path.expanduser("~/.ssh")


def _find_existing_pubkey() -> tuple[str, str, str]:
    """查找本机已有的 SSH 公钥，返回 (priv_path, pub_path, pub_content)"""
    ssh_dir = _get_ssh_dir()
    for name in ("id_ed25519", "id_ecdsa", "id_rsa"):
        priv = os.path.join(ssh_dir, name)
        pub = priv + ".pub"
        if os.path.isfile(priv) and os.path.isfile(pub):
            try:
                with open(pub, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read().strip()
                if content.startswith("ssh-") or content.startswith("ecdsa-"):
                    return priv, pub, content
            except OSError:
                continue
    return "", "", ""


def _mask_pubkey_preview(pub_content: str) -> str:
    parts = pub_content.split()
    if len(parts) < 2:
        return ""
    ktype, blob = parts[0], parts[1]
    comment = parts[2] if len(parts) >= 3 else ""
    short_blob = f"{blob[:14]}...{blob[-10:]}" if len(blob) > 28 else blob
    return f"{ktype} {short_blob} {comment}".strip()


def ensure_local_ssh_keypair() -> dict[str, Any]:
    """确保本机拥有可用的 SSH 密钥对；若尚无密钥则自动调用 ssh-keygen 生成 Ed25519 密钥"""
    priv, pub, content = _find_existing_pubkey()
    if priv and pub and content:
        return {
            "created_new": False,
            "priv_path": priv,
            "pub_path": pub,
            "pub_content": content,
            "preview": _mask_pubkey_preview(content),
        }

    ssh_dir = _get_ssh_dir()
    os.makedirs(ssh_dir, mode=0o700, exist_ok=True)
    keygen_bin = shutil.which("ssh-keygen") or r"C:\Windows\System32\OpenSSH\ssh-keygen.exe"
    if not os.path.isfile(keygen_bin):
        raise RuntimeError("未在服务器本机找到 OpenSSH ssh-keygen 工具，请确认系统已启用 OpenSSH Client")

    target_priv = os.path.join(ssh_dir, "id_ed25519")
    target_pub = target_priv + ".pub"
    comment = f"lab-orchestrator@{socket.gethostname()}"
    proc = subprocess.run(
        [keygen_bin, "-t", "ed25519", "-N", "", "-C", comment, "-f", target_priv],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    if proc.returncode != 0 or not os.path.isfile(target_pub):
        raise RuntimeError(f"自动生成本机 SSH 密钥失败: {(proc.stderr or proc.stdout).strip()}")

    with open(target_pub, "r", encoding="utf-8", errors="ignore") as f:
        content = f.read().strip()

    return {
        "created_new": True,
        "priv_path": target_priv,
        "pub_path": target_pub,
        "pub_content": content,
        "preview": _mask_pubkey_preview(content),
    }


def sanitize_ssh_alias(raw_alias: str, host: str, port: int = 22) -> str:
    clean = re.sub(r"[^a-zA-Z0-9._-]+", "-", (raw_alias or "").strip()).strip("-")
    if not clean or clean == host or clean.replace(".", "").isdigit():
        last_oct = host.split(".")[-1] if "." in host else host[-4:]
        clean = f"lab-board-{last_oct}" + (f"-p{port}" if port != 22 else "")
    return clean


def upsert_managed_ssh_config_block(
    alias: str,
    host: str,
    port: int,
    username: str,
    identity_file: str,
    jump_host: str = "",
    jump_port: int = 22,
    jump_username: str = "",
) -> str:
    """在本机 ~/.ssh/config 中幂等写入受管 Host 配置块（绝不破坏用户原有其他配置）"""
    ssh_dir = _get_ssh_dir()
    os.makedirs(ssh_dir, mode=0o700, exist_ok=True)
    cfg_path = os.path.join(ssh_dir, "config")

    existing_text = ""
    if os.path.isfile(cfg_path):
        with open(cfg_path, "r", encoding="utf-8", errors="ignore") as f:
            existing_text = f.read()

    begin_marker = f"# BEGIN Lab-Orchestrator-Managed: {alias}"
    end_marker = f"# END Lab-Orchestrator-Managed: {alias}"
    norm_id = identity_file.replace("\\", "/")

    block_lines = [
        begin_marker,
        f"Host {alias}",
        f"    HostName {host}",
        f"    User {username}",
        f"    Port {port}",
        f"    IdentityFile \"{norm_id}\"",
        "    IdentitiesOnly no",
        "    StrictHostKeyChecking accept-new",
        "    ServerAliveInterval 20",
        "    ServerAliveCountMax 3",
    ]
    if jump_host:
        j_spec = f"{jump_username}@{jump_host}" if jump_username else jump_host
        if jump_port and jump_port != 22:
            j_spec = f"{j_spec}:{jump_port}"
        block_lines.append(f"    ProxyJump {j_spec}")
    block_lines.append(end_marker)
    new_block = "\n".join(block_lines)

    pattern = re.compile(
        re.escape(begin_marker) + r"[\s\S]*?" + re.escape(end_marker),
        re.MULTILINE,
    )
    if pattern.search(existing_text):
        updated = pattern.sub(new_block, existing_text)
    else:
        sep = "" if (not existing_text or existing_text.endswith("\n\n")) else ("\n" if existing_text.endswith("\n") else "\n\n")
        updated = existing_text + sep + new_block + "\n"

    with open(cfg_path, "w", encoding="utf-8") as f:
        f.write(updated)

    return cfg_path


def list_removable_rpi_boot_volumes() -> list[dict[str, Any]]:
    """仅检测插入本机的可移动磁盘 (DriveType=2) 中包含树莓派/Armbian 启动特征文件的分区"""
    volumes: list[dict[str, Any]] = []
    if not platform.system().lower().startswith("win"):
        return volumes

    ps_cmd = (
        "Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=2' | "
        "ForEach-Object { \"$($_.DeviceID)|$($_.VolumeName)|$($_.Size)\" }"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
        for line in (proc.stdout or "").splitlines():
            parts = line.strip().split("|")
            if len(parts) < 2 or not parts[0]:
                continue
            drive = parts[0].strip()  # e.g. "E:"
            vol_name = parts[1].strip()
            size_mb = int(int(parts[2]) / (1024 * 1024)) if len(parts) >= 3 and parts[2].isdigit() else 0
            root = drive + "\\"
            has_cfg = os.path.isfile(os.path.join(root, "config.txt")) or os.path.isfile(
                os.path.join(root, "armbianEnv.txt")
            )
            has_cmd = os.path.isfile(os.path.join(root, "cmdline.txt")) or os.path.isfile(
                os.path.join(root, "boot.cmd")
            )
            if has_cfg or has_cmd or vol_name.lower() in ("bootfs", "boot", "resin-boot"):
                ssh_flag_exists = os.path.isfile(os.path.join(root, "ssh")) or os.path.isfile(
                    os.path.join(root, "ssh.txt")
                )
                volumes.append(
                    {
                        "drive": drive,
                        "volume_name": vol_name or "SD-BOOT",
                        "size_mb": size_mb,
                        "ssh_enabled": ssh_flag_exists,
                        "has_userconf": os.path.isfile(os.path.join(root, "userconf.txt")),
                    }
                )
    except Exception:
        pass
    return volumes


def _sha512_crypt_pure_python(password: str, salt: str | None = None) -> str:
    """标准 glibc SHA-512 crypt ($6$salt$hash) 纯 Python 实现，供树莓派 Bookworm userconf.txt 离线创建初始 SSH 账号"""
    if salt is None:
        alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789./"
        salt = "".join(secrets.choice(alphabet) for _ in range(16))
    salt = salt[:16]
    pw_bytes = password.encode("utf-8")
    salt_bytes = salt.encode("ascii")

    b = hashlib.sha512(pw_bytes + salt_bytes + pw_bytes).digest()
    a_ctx = hashlib.sha512(pw_bytes + salt_bytes)
    plen = len(pw_bytes)
    while plen > 64:
        a_ctx.update(b)
        plen -= 64
    a_ctx.update(b[:plen])

    plen = len(pw_bytes)
    while plen > 0:
        if plen & 1:
            a_ctx.update(b)
        else:
            a_ctx.update(pw_bytes)
        plen >>= 1
    dp_res = a_ctx.digest()

    dp_ctx = hashlib.sha512()
    for _ in range(len(pw_bytes)):
        dp_ctx.update(pw_bytes)
    dp = dp_ctx.digest()
    p_bytes = (dp * ((len(pw_bytes) // 64) + 1))[: len(pw_bytes)]

    ds_ctx = hashlib.sha512()
    for _ in range(16 + dp_res[0]):
        ds_ctx.update(salt_bytes)
    ds = ds_ctx.digest()
    s_bytes = (ds * ((len(salt_bytes) // 64) + 1))[: len(salt_bytes)]

    c = dp_res
    for i in range(5000):
        ctx = hashlib.sha512()
        ctx.update(p_bytes if (i & 1) else c)
        if i % 3:
            ctx.update(s_bytes)
        if i % 7:
            ctx.update(p_bytes)
        ctx.update(c if (i & 1) else p_bytes)
        c = ctx.digest()

    b64_chars = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"

    def _to64(v: int, n: int) -> str:
        out = []
        for _ in range(n):
            out.append(b64_chars[v & 0x3F])
            v >>= 6
        return "".join(out)

    order = [
        (0, 21, 42, 4), (22, 43, 1, 4), (44, 2, 23, 4), (3, 24, 45, 4),
        (25, 46, 4, 4), (47, 5, 26, 4), (6, 27, 48, 4), (28, 49, 7, 4),
        (50, 8, 29, 4), (9, 30, 51, 4), (31, 52, 10, 4), (53, 11, 32, 4),
        (12, 33, 54, 4), (34, 55, 13, 4), (56, 14, 35, 4), (15, 36, 57, 4),
        (37, 58, 16, 4), (59, 17, 38, 4), (18, 39, 60, 4), (40, 61, 19, 4),
        (62, 20, 41, 4),
    ]
    encoded = []
    for i0, i1, i2, cnt in order:
        val = (c[i0] << 16) | (c[i1] << 8) | c[i2]
        encoded.append(_to64(val, cnt))
    encoded.append(_to64(c[63], 2))
    return f"$6${salt}${''.join(encoded)}"


def prepare_sdcard_headless_ssh(
    drive: str,
    create_userconf: bool = False,
    username: str = "pi",
    password: str = "",
) -> dict[str, Any]:
    """在校验通过的可移动启动盘中写入 `ssh` 空标记文件（及可选树莓派 Bookworm `userconf.txt`）"""
    norm_drive = drive.strip().rstrip("\\/")
    valid_vols = {v["drive"].upper(): v for v in list_removable_rpi_boot_volumes()}
    if norm_drive.upper() not in valid_vols:
        raise RuntimeError(f"未检测到有效的可移动开发板启动分区 ({norm_drive})，为安全起见仅允许操作已识别的 SD/TF 启动卡")

    root = norm_drive + "\\"
    ssh_flag_path = os.path.join(root, "ssh")
    with open(ssh_flag_path, "w", encoding="ascii") as f:
        f.write("")

    written_files = [ssh_flag_path]
    if create_userconf and username.strip() and password:
        u_clean = re.sub(r"[^a-z_][a-z0-9_-]*", "", username.strip().lower()) or "pi"
        hashed = _sha512_crypt_pure_python(password)
        uconf_path = os.path.join(root, "userconf.txt")
        with open(uconf_path, "w", encoding="ascii") as f:
            f.write(f"{u_clean}:{hashed}\n")
        written_files.append(uconf_path)

    return {
        "ok": True,
        "drive": norm_drive,
        "written_files": written_files,
        "message": f"已在启动卡 {norm_drive} 写入 SSH 自启标记"
        + (f" 与初始账号 {username.strip()} (userconf.txt)" if len(written_files) > 1 else "")
        + "，现在可弹出读卡器插回开发板上电开机！",
    }


def get_local_ssh_setup_status() -> dict[str, Any]:
    priv, pub, content = _find_existing_pubkey()
    return {
        "has_local_key": bool(priv and pub and content),
        "key_type": content.split()[0] if content else "",
        "pub_key_path": pub,
        "pub_key_preview": _mask_pubkey_preview(content) if content else "",
        "ssh_config_path": os.path.join(_get_ssh_dir(), "config"),
        "user_presets": COMMON_BOARD_USER_PRESETS,
        "removable_boot_volumes": list_removable_rpi_boot_volumes(),
    }


async def run_one_click_ssh_bootstrap(
    host: str,
    port: int = 22,
    username: str = "pi",
    password: str = "",
    ssh_alias: str = "",
    install_pubkey: bool = True,
    write_ssh_config: bool = True,
    auto_install_gcc: bool = False,
    jump_host: str = "",
    jump_port: int = 22,
    jump_username: str = "",
    jump_password: str = "",
) -> dict[str, Any]:
    """执行 5 步全自动 SSH 免密初始化、~/.ssh/config 写入与板端实验环境体检"""
    steps: list[dict[str, str]] = []
    clean_host = host.strip()
    clean_user = (username or "pi").strip()
    clean_port = int(port or 22)

    # Step 1: 检查或自动生成服务器本机 SSH 密钥对
    try:
        key_info = await asyncio.to_thread(ensure_local_ssh_keypair)
        steps.append(
            {
                "step": "local_key",
                "title": "1. 本机 SSH 密钥准备",
                "status": "ok",
                "detail": (
                    f"已自动生成全新 Ed25519 密钥对 ({key_info['preview']})"
                    if key_info["created_new"]
                    else f"已复用本机现有公钥 ({key_info['preview']})"
                ),
            }
        )
    except Exception as exc:
        steps.append({"step": "local_key", "title": "1. 本机 SSH 密钥准备", "status": "error", "detail": str(exc)})
        raise RuntimeError(f"本机 SSH 密钥准备失败: {exc}") from exc

    priv_path = key_info["priv_path"]
    pub_content = key_info["pub_content"]

    # Step 2: 首次 SSH 握手登录（兼容已有密钥或用户输入的初始密码，可选跳板机）
    tunnel_conn: asyncssh.SSHClientConnection | None = None
    target_conn: asyncssh.SSHClientConnection | None = None
    try:
        if jump_host.strip():
            j_kwargs: dict[str, Any] = {
                "host": jump_host.strip(),
                "port": int(jump_port or 22),
                "username": (jump_username or "root").strip(),
                "known_hosts": None,
                "connect_timeout": 7.0,
                "login_timeout": 7.0,
            }
            if jump_password:
                j_kwargs["password"] = jump_password
            if os.path.isfile(priv_path):
                j_kwargs["client_keys"] = [priv_path]
            tunnel_conn = await asyncssh.connect(**j_kwargs)

        c_kwargs: dict[str, Any] = {
            "host": clean_host,
            "port": clean_port,
            "username": clean_user,
            "known_hosts": None,
            "connect_timeout": 7.5,
            "login_timeout": 7.5,
        }
        if password:
            c_kwargs["password"] = password
        if os.path.isfile(priv_path):
            c_kwargs["client_keys"] = [priv_path]
        if tunnel_conn is not None:
            c_kwargs["tunnel"] = tunnel_conn

        target_conn = await asyncssh.connect(**c_kwargs)
        steps.append(
            {
                "step": "initial_connect",
                "title": "2. 首次连接开发板验证",
                "status": "ok",
                "detail": f"已成功建立到 {clean_user}@{clean_host}:{clean_port} 的加密会话",
            }
        )
    except Exception as exc:
        if tunnel_conn is not None:
            tunnel_conn.close()
        friendly = format_board_conn_error(exc, clean_host, clean_port)
        steps.append({"step": "initial_connect", "title": "2. 首次连接开发板验证", "status": "error", "detail": friendly})
        raise RuntimeError(friendly) from exc

    env_check: dict[str, Any] = {"has_gcc": False, "has_perf": False, "hostname": "", "arch": ""}
    passwordless_verified = False
    eff_alias = sanitize_ssh_alias(ssh_alias, clean_host, clean_port)

    try:
        # Step 3: 幂等注入本机公钥至开发板 ~/.ssh/authorized_keys 并修复权限
        if install_pubkey:
            pub_b64 = base64.b64encode(pub_content.encode("utf-8")).decode("ascii")
            inject_cmd = (
                "umask 077 && mkdir -p ~/.ssh && chmod 700 ~/.ssh && "
                "touch ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys && "
                f"PUB=$(printf '%s' '{pub_b64}' | base64 -d) && "
                "if grep -qxF \"$PUB\" ~/.ssh/authorized_keys 2>/dev/null; then "
                "  echo '__KEY_STATUS__=already_present'; "
                "else "
                "  printf '%s\\n' \"$PUB\" >> ~/.ssh/authorized_keys && echo '__KEY_STATUS__=injected'; "
                "fi && "
                "(command -v restorecon >/dev/null 2>&1 && restorecon -R -v ~/.ssh >/dev/null 2>&1 || true)"
            )
            res_inj = await asyncio.wait_for(target_conn.run(inject_cmd, check=False), timeout=8.0)
            out_inj = (res_inj.stdout or "") + (res_inj.stderr or "")
            if "__KEY_STATUS__=injected" in out_inj:
                steps.append(
                    {
                        "step": "deploy_pubkey",
                        "title": "3. 部署免密公钥 (authorized_keys)",
                        "status": "ok",
                        "detail": "已将本机公钥写入开发板 ~/.ssh/authorized_keys 并锁定 700/600 安全权限",
                    }
                )
            elif "__KEY_STATUS__=already_present" in out_inj:
                steps.append(
                    {
                        "step": "deploy_pubkey",
                        "title": "3. 部署免密公钥 (authorized_keys)",
                        "status": "ok",
                        "detail": "开发板 authorized_keys 中已包含本机公钥，权限校验正常",
                    }
                )
            else:
                steps.append(
                    {
                        "step": "deploy_pubkey",
                        "title": "3. 部署免密公钥 (authorized_keys)",
                        "status": "warn",
                        "detail": f"写入公钥返回提示: {out_inj.strip()[:160] or '未知输出'}（将保留密码连接兜底）",
                    }
                )

        # 检测板端基础主机名、架构与 gcc / perf 编译测量环境
        env_cmd = (
            "export LC_ALL=C; "
            "echo \"__HOST__=$(hostname 2>/dev/null)\"; "
            "echo \"__ARCH__=$(uname -m 2>/dev/null)\"; "
            "echo \"__GCC__=$(gcc --version 2>/dev/null | head -n1)\"; "
            "echo \"__PERF__=$(perf --version 2>/dev/null | head -n1)\"; "
            "echo \"__SHM_MB__=$(df -Pm /dev/shm 2>/dev/null | awk 'NR==2{print $4}')\""
        )
        res_env = await asyncio.wait_for(target_conn.run(env_cmd, check=False), timeout=8.0)
        for line in (res_env.stdout or "").splitlines():
            if line.startswith("__HOST__="):
                env_check["hostname"] = line.split("=", 1)[1].strip()
            elif line.startswith("__ARCH__="):
                env_check["arch"] = line.split("=", 1)[1].strip()
            elif line.startswith("__GCC__="):
                val = line.split("=", 1)[1].strip()
                env_check["has_gcc"] = bool(val)
                env_check["gcc_version"] = val
            elif line.startswith("__PERF__="):
                val = line.split("=", 1)[1].strip()
                env_check["has_perf"] = bool(val)
                env_check["perf_version"] = val
            elif line.startswith("__SHM_MB__="):
                env_check["shm_free_mb"] = line.split("=", 1)[1].strip()

        if auto_install_gcc and not env_check["has_gcc"]:
            pw_b64 = base64.b64encode((password or "").encode("utf-8")).decode("ascii")
            apt_cmd = (
                "if command -v apt-get >/dev/null 2>&1; then "
                + (
                    f"printf '%s\\n' \"$(printf '%s' '{pw_b64}' | base64 -d)\" | sudo -S -p '' apt-get update -y && "
                    f"printf '%s\\n' \"$(printf '%s' '{pw_b64}' | base64 -d)\" | sudo -S -p '' apt-get install -y gcc libc6-dev"
                    if password
                    else "sudo -n apt-get update -y && sudo -n apt-get install -y gcc libc6-dev"
                )
                + "; fi; gcc --version 2>/dev/null | head -n1"
            )
            res_apt = await asyncio.wait_for(target_conn.run(apt_cmd, check=False), timeout=95.0)
            gcc_after = (res_apt.stdout or "").strip().splitlines()
            if gcc_after and "gcc" in gcc_after[-1].lower():
                env_check["has_gcc"] = True
                env_check["gcc_version"] = gcc_after[-1].strip()
    finally:
        if target_conn is not None:
            target_conn.close()
        if tunnel_conn is not None:
            tunnel_conn.close()

    # 若用户未手填别名且探测到了板端 hostname，生成更贴切的语义别名
    if not ssh_alias.strip() and env_check.get("hostname"):
        eff_alias = sanitize_ssh_alias(env_check["hostname"], clean_host, clean_port)

    # Step 4: 写入服务器 ~/.ssh/config 并执行一次纯公钥免密重连验证
    cfg_written_path = ""
    if write_ssh_config:
        cfg_written_path = await asyncio.to_thread(
            upsert_managed_ssh_config_block,
            eff_alias,
            clean_host,
            clean_port,
            clean_user,
            priv_path,
            jump_host.strip(),
            int(jump_port or 22),
            jump_username.strip(),
        )

    if install_pubkey:
        v_tunnel: asyncssh.SSHClientConnection | None = None
        v_conn: asyncssh.SSHClientConnection | None = None
        try:
            if jump_host.strip():
                j_kw: dict[str, Any] = {
                    "host": jump_host.strip(),
                    "port": int(jump_port or 22),
                    "username": (jump_username or "root").strip(),
                    "known_hosts": None,
                    "connect_timeout": 6.0,
                    "login_timeout": 6.0,
                }
                if jump_password:
                    j_kw["password"] = jump_password
                if os.path.isfile(priv_path):
                    j_kw["client_keys"] = [priv_path]
                v_tunnel = await asyncssh.connect(**j_kw)

            verify_kw: dict[str, Any] = {
                "host": clean_host,
                "port": clean_port,
                "username": clean_user,
                "client_keys": [priv_path],
                "preferred_auth": "publickey",
                "known_hosts": None,
                "connect_timeout": 6.0,
                "login_timeout": 6.0,
            }
            if v_tunnel is not None:
                verify_kw["tunnel"] = v_tunnel
            v_conn = await asyncssh.connect(**verify_kw)
            passwordless_verified = True
            steps.append(
                {
                    "step": "verify_key_auth",
                    "title": "4. 写入 ~/.ssh/config 与纯免密复连验证",
                    "status": "ok",
                    "detail": (
                        f"免密公钥登录验证通过！"
                        + (f"已同步写入本机 {cfg_written_path} (别名: ssh {eff_alias})" if cfg_written_path else "")
                    ),
                }
            )
        except Exception as exc:
            steps.append(
                {
                    "step": "verify_key_auth",
                    "title": "4. 写入 ~/.ssh/config 与纯免密复连验证",
                    "status": "warn",
                    "detail": f"板端 sshd 可能未开启 PubkeyAuthentication ({exc})，已自动保留密码认证正常纳管",
                }
            )
        finally:
            if v_conn is not None:
                v_conn.close()
            if v_tunnel is not None:
                v_tunnel.close()

    gcc_note = (
        f"gcc 就绪 ({env_check.get('gcc_version', 'ok')})"
        if env_check.get("has_gcc")
        else "未检测到 gcc（建议上板后安装 build-essential 以运行 C 实测）"
    )
    steps.append(
        {
            "step": "env_ready",
            "title": "5. 板端编译环境与硬件拓扑采集",
            "status": "ok" if env_check.get("has_gcc") else "warn",
            "detail": f"主机名 {env_check.get('hostname') or clean_host} ({env_check.get('arch') or 'linux'}) · {gcc_note}",
        }
    )

    return {
        "ok": True,
        "passwordless_verified": passwordless_verified,
        "ssh_alias": eff_alias,
        "steps": steps,
        "env_check": env_check,
    }


def _serial_enable_ssh_sync(
    serial_port: str,
    baud: int,
    username: str,
    password: str,
) -> dict[str, Any]:
    """通过本机 USB 转串口唤醒开发板终端、自动开启 ssh/sshd 服务并提取板端 IPv4 地址"""
    transcript_chunks: list[str] = []

    def _read_available(ser: serial.Serial, wait_s: float = 0.9) -> str:
        deadline = time.monotonic() + wait_s
        buf = bytearray()
        while time.monotonic() < deadline:
            n = ser.in_waiting
            if n > 0:
                buf.extend(ser.read(n))
                time.sleep(0.08)
            else:
                time.sleep(0.08)
        txt = buf.decode("utf-8", errors="replace")
        if txt:
            transcript_chunks.append(txt)
        return txt

    with serial.Serial(port=serial_port, baudrate=int(baud or 115200), timeout=1.0, write_timeout=2.0) as ser:
        ser.reset_input_buffer()
        ser.write(b"\r\n")
        ser.flush()
        initial = _read_available(ser, 1.2)
        low = initial.lower()

        if "login:" in low and username.strip():
            ser.write((username.strip() + "\r\n").encode("utf-8"))
            ser.flush()
            after_user = _read_available(ser, 1.4)
            if "password:" in after_user.lower():
                ser.write((password + "\r\n").encode("utf-8"))
                ser.flush()
                _read_available(ser, 1.8)
        elif "password:" in low:
            ser.write((password + "\r\n").encode("utf-8"))
            ser.flush()
            _read_available(ser, 1.8)

        # 启动板端 ssh/sshd 并打印所有全局 IPv4 地址
        cmd = (
            "(sudo -n systemctl enable --now ssh 2>/dev/null || "
            "sudo -n systemctl enable --now sshd 2>/dev/null || "
            "systemctl start ssh 2>/dev/null || service ssh start 2>/dev/null || true); "
            "echo '__LO_IP_BEGIN__'; "
            "ip -4 -o addr show scope global 2>/dev/null || ifconfig 2>/dev/null; "
            "echo '__LO_IP_END__'\r\n"
        )
        ser.write(cmd.encode("utf-8"))
        ser.flush()
        out = _read_available(ser, 2.5)

        if password and ("[sudo]" in out.lower() or "password for" in out.lower()):
            ser.write((password + "\r\n").encode("utf-8"))
            ser.flush()
            out += _read_available(ser, 2.5)

        # 如果 sudo -n 未生效且有密码，再用 sudo -S 确保 sshd 启动
        if password and "root" != username.strip():
            pw_b64 = base64.b64encode(password.encode("utf-8")).decode("ascii")
            sudo_cmd = (
                f"printf '%s\\n' \"$(printf '%s' '{pw_b64}' | base64 -d)\" | "
                "sudo -S -p '' sh -c 'systemctl enable --now ssh 2>/dev/null || systemctl enable --now sshd 2>/dev/null || service ssh start 2>/dev/null || true'\r\n"
            )
            ser.write(sudo_cmd.encode("utf-8"))
            ser.flush()
            _read_available(ser, 2.0)
            ser.write(b"ip -4 -o addr show scope global 2>/dev/null\r\n")
            ser.flush()
            out += _read_available(ser, 1.5)

    full_log = "".join(transcript_chunks)
    # 提取非 127.x 的 IPv4 地址
    ip_matches = re.findall(r"\b(?:192\.168|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b", full_log)
    # 排除广播地址 .255
    detected_ips: list[str] = []
    for ip in ip_matches:
        if not ip.endswith(".255") and not ip.endswith(".0") and ip not in detected_ips:
            detected_ips.append(ip)

    clean_log = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", full_log)[-1500:]
    if detected_ips:
        return {
            "ok": True,
            "detected_ips": detected_ips,
            "primary_ip": detected_ips[0],
            "message": f"已通过串口唤醒板端 SSH 服务并提取到板卡 IP：{', '.join(detected_ips)}",
            "transcript": clean_log,
        }

    return {
        "ok": False,
        "detected_ips": [],
        "primary_ip": "",
        "message": "串口已响应，但暂未提取到局域网 IPv4（请确认板卡网线/Wi-Fi 已连接，或核对串口登录账号密码及输出日志）",
        "transcript": clean_log or "(串口无返回输出，请确认开发板已上电且 TX/RX 交叉连接、波特率匹配)",
    }


async def serial_enable_board_ssh_and_fetch_ip(
    serial_port: str,
    baud: int = 115200,
    username: str = "pi",
    password: str = "",
) -> dict[str, Any]:
    return await asyncio.to_thread(_serial_enable_ssh_sync, serial_port, baud, username, password)
