"""内置免配置公网 HTTPS 隧道守护与自动重连服务 (Cloudflare Tunnel / OpenSSH 反向隧道)

功能设计：
1. 默认零注册即开即用 (`cloudflare_quick`)：后端启动时自动拉起 `cloudflared tunnel --url http://127.0.0.1:8088 --protocol http2`，
   实时解析公网 `https://*.trycloudflare.com` 加密链接，穿透校园网与 Windows 防火墙，手机 4G/5G 扫码即连；掉线自动重连。
2. 支持网页一键升级为固定永久域名 (`cloudflare_token`)：用户在网页粘贴 Cloudflare Named Tunnel Token 与绑定域名后，
   自动持久化至 `backend/data/tunnel_config.json`（已在 .gitignore 忽略，防泄漏），重启电脑后仍保持同一永久 HTTPS 域名。
3. 支持备用免安装 OpenSSH 公网隧道 (`localhost_run`) 与自有云服务器反向代理 (`ssh_reverse`)。
"""
from __future__ import annotations

import atexit
from collections import deque
from datetime import datetime, timezone
import json
import os
import re
import shutil
import subprocess
import threading
import time
from typing import Any


_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_DATA_DIR = os.path.join(_BACKEND_ROOT, "data")
_CONFIG_PATH = os.path.join(_DATA_DIR, "tunnel_config.json")

_TRYCF_URL_RE = re.compile(r"(https://[a-zA-Z0-9-]+\.trycloudflare\.com)")
_LHR_URL_RE = re.compile(r"(https://[a-zA-Z0-9-]+\.lhr\.life)")


def find_cloudflared_binary() -> str:
    """查找本机已安装的 cloudflared 可执行文件"""
    candidates = [
        shutil.which("cloudflared") or "",
        os.path.expanduser(r"~\scoop\apps\cloudflared\current\cloudflared.exe"),
        os.path.expanduser(r"~\scoop\shims\cloudflared.exe"),
        os.path.join(_BACKEND_ROOT, "bin", "cloudflared.exe"),
        r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
        r"C:\Program Files\cloudflared\cloudflared.exe",
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return ""


def find_ssh_binary() -> str:
    return shutil.which("ssh") or r"C:\Windows\System32\OpenSSH\ssh.exe"


class PublicTunnelManager:
    def __init__(self, local_port: int = 8088) -> None:
        self.local_port = local_port
        self._lock = threading.RLock()
        self._proc: subprocess.Popen[str] | None = None
        self._state: str = "stopped"  # stopped | starting | running | error
        self._public_url: str = ""
        self._started_at: str | None = None
        self._last_error: str = ""
        self._logs: deque[str] = deque(maxlen=25)
        self._stop_watchdog = threading.Event()
        self._watchdog_thread: threading.Thread | None = None
        self._url_ready_event = threading.Event()
        self._config = self._load_config()
        atexit.register(self.shutdown)

    def _default_config(self) -> dict[str, Any]:
        return {
            "enabled": True,
            "mode": "cloudflare_quick",  # cloudflare_quick | cloudflare_token | localhost_run | ssh_reverse
            "cf_token": "",
            "custom_domain_url": "",
            "vps_host": "",
            "vps_user": "root",
            "vps_ssh_port": 22,
            "vps_remote_port": 8088,
        }

    def _load_config(self) -> dict[str, Any]:
        cfg = self._default_config()
        if os.path.isfile(_CONFIG_PATH):
            try:
                with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                if isinstance(saved, dict):
                    cfg.update(saved)
            except Exception:
                pass
        return cfg

    def _save_config(self) -> None:
        os.makedirs(_DATA_DIR, exist_ok=True)
        with open(_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(self._config, f, ensure_ascii=False, indent=2)

    def start_background_watchdog(self, local_port: int = 8088) -> None:
        self.local_port = local_port
        with self._lock:
            if self._watchdog_thread and self._watchdog_thread.is_alive():
                return
            self._stop_watchdog.clear()
            self._watchdog_thread = threading.Thread(
                target=self._watchdog_loop,
                name="PublicTunnelWatchdog",
                daemon=True,
            )
            self._watchdog_thread.start()

    def shutdown(self) -> None:
        self._stop_watchdog.set()
        self._terminate_process()

    def _terminate_process(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
            self._state = "stopped"
            self._public_url = ""
            self._url_ready_event.clear()
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def _append_log(self, line: str) -> None:
        clean = line.strip()
        if not clean:
            return
        # 脱敏 Token
        tok = self._config.get("cf_token") or ""
        if tok and len(tok) > 8:
            clean = clean.replace(tok, f"{tok[:4]}***REDACTED***")
        with self._lock:
            self._logs.append(clean)

    def _build_command(self) -> tuple[list[str], dict[str, str]]:
        mode = self._config.get("mode", "cloudflare_quick")
        env = os.environ.copy()

        if mode in ("cloudflare_quick", "cloudflare_token"):
            cf_bin = find_cloudflared_binary()
            if not cf_bin:
                # 若本机未找到 cloudflared，自动回退到免安装的 OpenSSH localhost.run 隧道
                if mode == "cloudflare_quick" and os.path.isfile(find_ssh_binary()):
                    mode = "localhost_run"
                else:
                    raise RuntimeError("未检测到 cloudflared 客户端可执行文件")

        if mode == "cloudflare_quick":
            cf_bin = find_cloudflared_binary()
            return (
                [
                    cf_bin,
                    "tunnel",
                    "--url",
                    f"http://127.0.0.1:{self.local_port}",
                    "--protocol",
                    "http2",
                    "--no-autoupdate",
                ],
                env,
            )

        if mode == "cloudflare_token":
            cf_bin = find_cloudflared_binary()
            token = (self._config.get("cf_token") or "").strip()
            if not token:
                raise RuntimeError("请先填入 Cloudflare Named Tunnel Token")
            return (
                [
                    cf_bin,
                    "tunnel",
                    "--protocol",
                    "http2",
                    "--no-autoupdate",
                    "run",
                    "--token",
                    token,
                ],
                env,
            )

        if mode == "localhost_run":
            ssh_bin = find_ssh_binary()
            if not os.path.isfile(ssh_bin):
                raise RuntimeError("未检测到系统 OpenSSH 客户端")
            return (
                [
                    ssh_bin,
                    "-N",
                    "-T",
                    "-o",
                    "StrictHostKeyChecking=accept-new",
                    "-o",
                    "ServerAliveInterval=25",
                    "-o",
                    "ExitOnForwardFailure=yes",
                    "-R",
                    f"80:127.0.0.1:{self.local_port}",
                    "nokey@localhost.run",
                ],
                env,
            )

        if mode == "ssh_reverse":
            ssh_bin = find_ssh_binary()
            host = (self._config.get("vps_host") or "").strip()
            user = (self._config.get("vps_user") or "root").strip()
            ssh_port = int(self._config.get("vps_ssh_port") or 22)
            remote_port = int(self._config.get("vps_remote_port") or self.local_port)
            if not host:
                raise RuntimeError("请先填写自有云服务器的公网 IP 或域名")
            return (
                [
                    ssh_bin,
                    "-N",
                    "-T",
                    "-o",
                    "BatchMode=yes",
                    "-o",
                    "StrictHostKeyChecking=accept-new",
                    "-o",
                    "ServerAliveInterval=25",
                    "-o",
                    "ExitOnForwardFailure=yes",
                    "-p",
                    str(ssh_port),
                    "-R",
                    f"0.0.0.0:{remote_port}:127.0.0.1:{self.local_port}",
                    f"{user}@{host}",
                ],
                env,
            )

        raise RuntimeError(f"未知的隧道模式: {mode}")

    def _spawn_once(self) -> None:
        with self._lock:
            self._state = "starting"
            self._last_error = ""
            self._public_url = ""
            self._url_ready_event.clear()
            mode = self._config.get("mode", "cloudflare_quick")
            if mode == "cloudflare_token":
                custom = (self._config.get("custom_domain_url") or "").strip()
                if custom and not custom.startswith("http"):
                    custom = "https://" + custom
                self._public_url = custom
            elif mode == "ssh_reverse":
                host = (self._config.get("vps_host") or "").strip()
                rport = int(self._config.get("vps_remote_port") or self.local_port)
                if host:
                    self._public_url = f"http://{host}:{rport}"

        cmd, env = self._build_command()
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=creationflags,
        )
        with self._lock:
            self._proc = proc
            self._started_at = datetime.now(timezone.utc).isoformat()
            if self._public_url:
                self._state = "running"
                self._url_ready_event.set()

        reader = threading.Thread(
            target=self._read_output_loop,
            args=(proc,),
            name="PublicTunnelLogReader",
            daemon=True,
        )
        reader.start()

    def _read_output_loop(self, proc: subprocess.Popen[str]) -> None:
        if proc.stdout is None:
            return
        try:
            for raw_line in proc.stdout:
                self._append_log(raw_line)
                m_cf = _TRYCF_URL_RE.search(raw_line)
                m_lhr = _LHR_URL_RE.search(raw_line)
                found_url = m_cf.group(1) if m_cf else (m_lhr.group(1) if m_lhr else "")
                if found_url:
                    with self._lock:
                        if self._proc is proc:
                            self._public_url = found_url
                            self._state = "running"
                            self._last_error = ""
                            self._url_ready_event.set()
                            print(f"[PublicTunnel] 校外公网 HTTPS 隧道已连通: {found_url}")
                elif "Registered tunnel connection" in raw_line or "Connection" in raw_line and "registered" in raw_line:
                    with self._lock:
                        if self._proc is proc and self._config.get("mode") == "cloudflare_token":
                            self._state = "running"
                            self._url_ready_event.set()
        except Exception as exc:
            self._append_log(f"[ReaderError] {exc}")

    def _watchdog_loop(self) -> None:
        while not self._stop_watchdog.is_set():
            with self._lock:
                enabled = bool(self._config.get("enabled", True))
                proc = self._proc

            if not enabled:
                if proc is not None:
                    self._terminate_process()
                self._stop_watchdog.wait(1.5)
                continue

            if proc is None or proc.poll() is not None:
                if proc is not None:
                    rc = proc.poll()
                    with self._lock:
                        self._proc = None
                        if self._state != "stopped":
                            self._state = "error"
                            self._last_error = f"隧道进程退出 (code={rc})，正在自动重连..."
                try:
                    self._spawn_once()
                except Exception as exc:
                    with self._lock:
                        self._state = "error"
                        self._last_error = str(exc)
                    self._stop_watchdog.wait(6.0)
                    continue

            self._stop_watchdog.wait(2.5)

    def configure(self, updates: dict[str, Any], wait_seconds: float = 9.0) -> dict[str, Any]:
        with self._lock:
            for k in (
                "enabled",
                "mode",
                "custom_domain_url",
                "vps_host",
                "vps_user",
                "vps_ssh_port",
                "vps_remote_port",
            ):
                if k in updates and updates[k] is not None:
                    self._config[k] = updates[k]
            if "cf_token" in updates and updates["cf_token"] is not None:
                tok_val = str(updates["cf_token"]).strip()
                # 允许留空不覆盖已有 token，若传入 "__CLEAR__" 则清空
                if tok_val == "__CLEAR__":
                    self._config["cf_token"] = ""
                elif tok_val:
                    self._config["cf_token"] = tok_val
            self._save_config()
            enabled = bool(self._config.get("enabled", True))

        self._terminate_process()
        if enabled:
            self.start_background_watchdog(self.local_port)
            self._url_ready_event.wait(timeout=wait_seconds)
        return self.get_status()

    def restart(self, wait_seconds: float = 9.0) -> dict[str, Any]:
        with self._lock:
            self._config["enabled"] = True
            self._save_config()
        self._terminate_process()
        self.start_background_watchdog(self.local_port)
        self._url_ready_event.wait(timeout=wait_seconds)
        return self.get_status()

    def get_status(self) -> dict[str, Any]:
        cf_path = find_cloudflared_binary()
        with self._lock:
            proc = self._proc
            alive = proc is not None and proc.poll() is None
            state = self._state
            if not self._config.get("enabled", True):
                state = "stopped"
            elif alive and self._public_url:
                state = "running"
            elif alive and state == "stopped":
                state = "starting"

            return {
                "enabled": bool(self._config.get("enabled", True)),
                "mode": self._config.get("mode", "cloudflare_quick"),
                "state": state,
                "public_url": self._public_url if alive else "",
                "started_at": self._started_at if alive else None,
                "pid": proc.pid if alive and proc else None,
                "cloudflared_installed": bool(cf_path),
                "cloudflared_path": cf_path,
                "last_error": self._last_error,
                "recent_logs": list(self._logs)[-12:],
                "config": {
                    "enabled": bool(self._config.get("enabled", True)),
                    "mode": self._config.get("mode", "cloudflare_quick"),
                    "custom_domain_url": self._config.get("custom_domain_url", ""),
                    "has_cf_token": bool(self._config.get("cf_token")),
                    "vps_host": self._config.get("vps_host", ""),
                    "vps_user": self._config.get("vps_user", "root"),
                    "vps_ssh_port": int(self._config.get("vps_ssh_port") or 22),
                    "vps_remote_port": int(self._config.get("vps_remote_port") or self.local_port),
                },
            }


tunnel_manager = PublicTunnelManager(local_port=8088)
