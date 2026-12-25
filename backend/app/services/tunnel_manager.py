"""内置免配置公网 HTTPS 隧道守护与防 502 自愈服务 (Cloudflare QUIC/HTTP2 直连边缘 + OpenSSH 反向隧道)

功能设计：
1. 默认零注册即开即用 (`cloudflare_quick`)：后端启动时自动拉起 `cloudflared tunnel --url http://127.0.0.1:8088`，
   - 自动剥离宿主机 HTTP_PROXY/HTTPS_PROXY/ALL_PROXY 环境变量，防止本地回环或隧道控制面被系统代理劫持；
   - 自动检测宿主机 Clash/Sing-box Fake-IP DNS 劫持 (`198.18.0.0/15`)，通过国内 DoH (`223.5.5.5`) + Anycast 边缘测速直连真实 Cloudflare Edge IP (`--edge <ip>:7844`)，彻底规避代理单流限速与断流导致的 `502 Bad Gateway`；
   - 默认优先采用抗跨网丢包、无 TCP 队头阻塞的 `QUIC` 协议（若当前网络封禁 UDP 7844 则自动无感回退 `HTTP/2`）；
   - 内置每 25 秒端到端边缘网关保活与 `502/530` 主动自愈探测，防止夜间长时闲置后 NAT 老化假死。
2. 支持网页一键升级为固定永久域名 (`cloudflare_token`)：持久化至 `backend/data/tunnel_config.json`（已在 .gitignore 忽略）。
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
import socket
import ssl
import subprocess
import threading
import time
from typing import Any
import urllib.request


_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_DATA_DIR = os.path.join(_BACKEND_ROOT, "data")
_CONFIG_PATH = os.path.join(_DATA_DIR, "tunnel_config.json")

_TRYCF_URL_RE = re.compile(r"(https://(?!api\.)[a-zA-Z0-9-]+\.trycloudflare\.com)")
_LHR_URL_RE = re.compile(r"(https://[a-zA-Z0-9.-]+\.lhr\.life)")
_PINGGY_URL_RE = re.compile(r"(https://[a-zA-Z0-9.-]*(?:pinggy-free\.link|pinggy\.(?:net|link|io)))")

# Cloudflare Argo Tunnel 官方全球 Anycast 边缘节点 IPv4 兜底列表 (Port 7844 TCP/UDP)
_CF_FALLBACK_EDGE_IPS = (
    "198.41.192.27",
    "198.41.192.57",
    "198.41.200.13",
    "198.41.200.53",
    "198.41.192.167",
    "198.41.200.193",
)


def find_cloudflared_binary() -> str:
    """查找本机已安装的 cloudflared 可执行文件"""
    candidates = [
        os.path.expanduser(r"~\scoop\apps\cloudflared\current\cloudflared.exe"),
        shutil.which("cloudflared") or "",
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


def _sanitize_tunnel_env() -> dict[str, str]:
    """清理代理环境变量，确保 cloudflared/ssh 直连本机 127.0.0.1 与公网边缘节点"""
    env = os.environ.copy()
    for key in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    ):
        env.pop(key, None)
    no_proxy_val = "127.0.0.1,localhost,::1,[::1]"
    env["NO_PROXY"] = no_proxy_val
    env["no_proxy"] = no_proxy_val
    return env


def _is_fake_or_bogus_ip(ip_str: str) -> bool:
    return (
        not ip_str
        or ip_str.startswith("198.18.")
        or ip_str.startswith("198.19.")
        or ip_str.startswith("127.")
        or ip_str.startswith("0.")
    )


def _resolve_doh_ipv4(hostname: str, timeout: float = 2.5) -> list[str]:
    """通过阿里 DoH (223.5.5.5) 直连解析真实公网 IPv4，绕过本机 Fake-IP 虚拟网卡 DNS 污染"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    url = f"https://223.5.5.5/resolve?name={hostname}&type=1"
    ips: list[str] = []
    try:
        with opener.open(url, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
        for ans in payload.get("Answer", []) or []:
            if ans.get("type") == 1:
                cand = str(ans.get("data") or "").strip()
                if cand and not _is_fake_or_bogus_ip(cand) and cand not in ips:
                    ips.append(cand)
    except Exception:
        pass
    return ips


def resolve_direct_cloudflare_edges(max_edges: int = 2) -> tuple[list[str], bool]:
    """解析并测速真实可用的 Cloudflare Edge `<ip>:7844` 节点列表，返回 `(edges, fake_ip_detected)`"""
    fake_ip_detected = False
    try:
        sys_ip = socket.gethostbyname("region1.v2.argotunnel.com")
        if _is_fake_or_bogus_ip(sys_ip):
            fake_ip_detected = True
    except Exception:
        fake_ip_detected = True

    candidates: list[str] = []
    for host in ("region1.v2.argotunnel.com", "region2.v2.argotunnel.com"):
        for ip in _resolve_doh_ipv4(host, timeout=2.2):
            if ip not in candidates:
                candidates.append(ip)
    for ip in _CF_FALLBACK_EDGE_IPS:
        if ip not in candidates:
            candidates.append(ip)

    scored: list[tuple[float, str]] = []
    for ip in candidates[:6]:
        t0 = time.perf_counter()
        try:
            with socket.create_connection((ip, 7844), timeout=1.1):
                rtt = time.perf_counter() - t0
                scored.append((rtt, f"{ip}:7844"))
        except Exception:
            continue

    scored.sort(key=lambda item: item[0])
    chosen = [addr for _, addr in scored[:max_edges]]
    return chosen, fake_ip_detected


class PublicTunnelManager:
    def __init__(self, local_port: int = 8088) -> None:
        self.local_port = local_port
        self._lock = threading.RLock()
        self._proc: subprocess.Popen[str] | None = None
        self._state: str = "stopped"  # stopped | starting | running | error
        self._public_url: str = ""
        self._started_at: str | None = None
        self._started_mono: float = 0.0
        self._last_error: str = ""
        self._transport_protocol: str = "quic"  # quic (首选抗丢包) | http2 (UDP 受阻自动回退)
        self._quic_fallback_triggered: bool = False
        self._runtime_fallback_mode: str = ""  # trycloudflare 匿名限流时自动切换 localhost_run / pinggy_443
        self._direct_edges: list[str] = []
        self._bypassed_fake_ip: bool = False
        self._registered_conns: int = 0
        self._had_registered_conn: bool = False
        self._zero_conn_since: float = 0.0
        self._last_health_probe_mono: float = 0.0
        self._last_health_ok_at: str | None = None
        self._last_health_latency_ms: int | None = None
        self._consecutive_health_failures: int = 0
        self._logs: deque[str] = deque(maxlen=30)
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
            self._registered_conns = 0
            self._had_registered_conn = False
            self._zero_conn_since = 0.0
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
        tok = self._config.get("cf_token") or ""
        if tok and len(tok) > 8:
            clean = clean.replace(tok, f"{tok[:4]}***REDACTED***")
        with self._lock:
            self._logs.append(clean)

    def _build_command(self) -> tuple[list[str], dict[str, str]]:
        cfg_mode = self._config.get("mode", "cloudflare_quick")
        with self._lock:
            rt_fb = self._runtime_fallback_mode if cfg_mode == "cloudflare_quick" else ""
        mode = rt_fb or cfg_mode
        env = _sanitize_tunnel_env()

        if mode in ("cloudflare_quick", "cloudflare_token"):
            cf_bin = find_cloudflared_binary()
            if not cf_bin:
                if mode == "cloudflare_quick" and os.path.isfile(find_ssh_binary()):
                    mode = "localhost_run"
                else:
                    raise RuntimeError("未检测到 cloudflared 客户端可执行文件")

        if mode in ("cloudflare_quick", "cloudflare_token"):
            edges, fake_detected = resolve_direct_cloudflare_edges(max_edges=2)
            with self._lock:
                self._direct_edges = edges
                self._bypassed_fake_ip = fake_detected
                proto = "http2" if self._quic_fallback_triggered else "quic"
                self._transport_protocol = proto
            edge_args: list[str] = []
            for edge_addr in edges:
                edge_args.extend(["--edge", edge_addr])

            if mode == "cloudflare_quick":
                cf_bin = find_cloudflared_binary()
                return (
                    [
                        cf_bin,
                        "tunnel",
                        "--url",
                        f"http://127.0.0.1:{self.local_port}",
                        "--protocol",
                        proto,
                        "--proxy-tcp-keepalive",
                        "15s",
                        "--proxy-keepalive-connections",
                        "128",
                        "--no-autoupdate",
                        *edge_args,
                    ],
                    env,
                )

            cf_bin = find_cloudflared_binary()
            token = (self._config.get("cf_token") or "").strip()
            if not token:
                raise RuntimeError("请先填入 Cloudflare Named Tunnel Token")
            return (
                [
                    cf_bin,
                    "tunnel",
                    "--protocol",
                    proto,
                    "--no-autoupdate",
                    *edge_args,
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
            lhr_ips = _resolve_doh_ipv4("localhost.run", timeout=2.5)
            host_opts = ["-o", f"HostName={lhr_ips[0]}"] if lhr_ips else []
            with self._lock:
                self._transport_protocol = "ssh-https"
                self._direct_edges = [f"{lhr_ips[0]}:22"] if lhr_ips else []
                self._bypassed_fake_ip = bool(lhr_ips)
            return (
                [
                    ssh_bin,
                    "-T",
                    *host_opts,
                    "-o",
                    "StrictHostKeyChecking=accept-new",
                    "-o",
                    "ConnectTimeout=8",
                    "-o",
                    "ServerAliveInterval=20",
                    "-o",
                    "ServerAliveCountMax=2",
                    "-o",
                    "ExitOnForwardFailure=yes",
                    "-R",
                    f"80:127.0.0.1:{self.local_port}",
                    "nokey@localhost.run",
                ],
                env,
            )

        if mode == "pinggy_443":
            ssh_bin = find_ssh_binary()
            if not os.path.isfile(ssh_bin):
                raise RuntimeError("未检测到系统 OpenSSH 客户端")
            pg_ips = _resolve_doh_ipv4("a.pinggy.io", timeout=2.5)
            host_opts = ["-o", f"HostName={pg_ips[0]}"] if pg_ips else []
            with self._lock:
                self._transport_protocol = "ssh-443-https"
                self._direct_edges = [f"{pg_ips[0]}:443"] if pg_ips else []
                self._bypassed_fake_ip = bool(pg_ips)
            return (
                [
                    ssh_bin,
                    "-p",
                    "443",
                    "-T",
                    *host_opts,
                    "-o",
                    "StrictHostKeyChecking=accept-new",
                    "-o",
                    "ConnectTimeout=8",
                    "-o",
                    "ServerAliveInterval=20",
                    "-o",
                    "ServerAliveCountMax=2",
                    "-o",
                    "ExitOnForwardFailure=yes",
                    "-R",
                    f"0:127.0.0.1:{self.local_port}",
                    "a.pinggy.io",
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
            with self._lock:
                self._transport_protocol = "ssh-reverse"
                self._direct_edges = [f"{host}:{ssh_port}"]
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
                    "ServerAliveInterval=20",
                    "-o",
                    "ServerAliveCountMax=2",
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
            self._registered_conns = 0
            self._had_registered_conn = False
            self._zero_conn_since = 0.0
            self._consecutive_health_failures = 0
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
        now_mono = time.monotonic()
        with self._lock:
            self._proc = proc
            self._started_at = datetime.now(timezone.utc).isoformat()
            self._started_mono = now_mono
            self._last_health_probe_mono = now_mono
            if self._public_url and mode == "ssh_reverse":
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
                m_pg = _PINGGY_URL_RE.search(raw_line) if "dashboard.pinggy" not in raw_line else None
                found_url = (
                    m_cf.group(1)
                    if m_cf
                    else (m_lhr.group(1) if m_lhr else (m_pg.group(1) if m_pg else ""))
                )
                if found_url:
                    with self._lock:
                        if self._proc is proc:
                            self._public_url = found_url
                            if self._registered_conns > 0 or m_lhr or m_pg:
                                self._state = "running"
                                self._last_error = ""
                                self._url_ready_event.set()
                            print(
                                f"[PublicTunnel] 校外公网 HTTPS 隧道域名已就绪 ({self._transport_protocol.upper()}): {found_url}"
                            )

                low_line = raw_line.lower()
                if "failed to unmarshal quick tunnel" in low_line or "error code: 1015" in low_line:
                    with self._lock:
                        if self._proc is proc and self._config.get("mode") == "cloudflare_quick":
                            self._runtime_fallback_mode = "pinggy_443"
                            self._append_log(
                                "[AutoFailover] trycloudflare 匿名隧道触发临时配额限流，已自动无感切换至备用 443 端口 HTTPS 隧道 (Pinggy)"
                            )
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    return

                if "Registered tunnel connection" in raw_line or (
                    "Connection" in raw_line and "registered" in raw_line
                ):
                    with self._lock:
                        if self._proc is proc:
                            self._registered_conns += 1
                            self._had_registered_conn = True
                            self._zero_conn_since = 0.0
                            if self._public_url or self._config.get("mode") == "cloudflare_token":
                                self._state = "running"
                                self._last_error = ""
                                self._url_ready_event.set()
                elif "Unregistered tunnel connection" in raw_line or "Lost connection with the edge" in raw_line:
                    with self._lock:
                        if self._proc is proc:
                            self._registered_conns = max(0, self._registered_conns - 1)
                            if self._registered_conns == 0 and self._zero_conn_since == 0.0:
                                self._zero_conn_since = time.monotonic()
                elif (
                    "failed to dial to edge with quic" in raw_line.lower()
                    or "quic" in raw_line.lower()
                    and "timeout: no recent network activity" in raw_line.lower()
                    and not self._had_registered_conn
                ):
                    with self._lock:
                        if self._proc is proc and not self._quic_fallback_triggered:
                            self._quic_fallback_triggered = True
                            self._append_log("[AutoFallback] 当前网络 UDP/QUIC 受限，自动切换至直连边缘 HTTP/2 模式")
        except Exception as exc:
            self._append_log(f"[ReaderError] {exc}")

    def _probe_local_origin_ok(self) -> bool:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(f"http://127.0.0.1:{self.local_port}/api/health", timeout=2.5) as resp:
                return resp.status == 200
        except Exception:
            return False

    def _probe_public_url_health(self, public_url: str) -> tuple[bool, str, int]:
        """模拟国内手机直连公网边缘网关请求 `/api/health`，既保活 QUIC/NAT 映射，又主动捕获 502/530 假死"""
        if not public_url.startswith("https://"):
            return True, "skip_non_https", 0
        host = public_url.replace("https://", "").split("/")[0].strip()
        if not host:
            return True, "empty_host", 0

        doh_ips = _resolve_doh_ipv4(host, timeout=2.5)
        target_ip = doh_ips[0] if doh_ips else ("104.16.230.132" if host.endswith(".trycloudflare.com") else "")
        if not target_ip:
            return True, "skip_dns_pending", 0

        t0 = time.perf_counter()
        try:
            ctx = ssl.create_default_context()
            with socket.create_connection((target_ip, 443), timeout=6.5) as raw_sock:
                with ctx.wrap_socket(raw_sock, server_hostname=host) as tls_sock:
                    req = (
                        f"GET /api/health HTTP/1.1\r\n"
                        f"Host: {host}\r\n"
                        f"User-Agent: LabOrchestrator-EdgeKeepalive/1.0\r\n"
                        f"Connection: close\r\n\r\n"
                    ).encode("ascii")
                    tls_sock.sendall(req)
                    head = tls_sock.recv(2048)
            ms = int((time.perf_counter() - t0) * 1000)
            status_line = head.split(b"\r\n", 1)[0].decode("latin1", errors="replace")
            if " 200 " in status_line:
                return True, "200 OK", ms
            if any(code in status_line for code in (" 502 ", " 503 ", " 504 ", " 530 ")):
                return False, status_line, ms
            return True, status_line, ms
        except Exception as exc:
            ms = int((time.perf_counter() - t0) * 1000)
            return False, f"{type(exc).__name__}: {exc}", ms

    def _watchdog_loop(self) -> None:
        while not self._stop_watchdog.is_set():
            with self._lock:
                enabled = bool(self._config.get("enabled", True))
                proc = self._proc
                mode = str(self._config.get("mode", "cloudflare_quick"))
                pub_url = self._public_url
                started_mono = self._started_mono
                had_conn = self._had_registered_conn
                reg_conns = self._registered_conns
                zero_since = self._zero_conn_since
                last_probe = self._last_health_probe_mono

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
                    self._stop_watchdog.wait(5.0)
                    continue
                self._stop_watchdog.wait(2.5)
                continue

            now_mono = time.monotonic()
            # 1) 若 QUIC 启动超过 14 秒仍未注册上边缘连接，自动回退 HTTP/2 并重启一次
            if (
                mode in ("cloudflare_quick", "cloudflare_token")
                and not had_conn
                and started_mono > 0
                and (now_mono - started_mono) > 14.0
            ):
                with self._lock:
                    if not self._quic_fallback_triggered:
                        self._quic_fallback_triggered = True
                        msg = "QUIC 握手超时，正在自动切换至直连边缘 HTTP/2 重连..."
                    else:
                        msg = "边缘节点握手超时，正在自动切换优选边缘节点重连..."
                    self._last_error = msg
                print(f"[PublicTunnel] {msg}")
                self._terminate_process()
                continue

            # 2) 若曾经注册成功但全部边缘连接掉线超过 12 秒未恢复，立即自愈重启，避免长时悬空 502
            if (
                mode in ("cloudflare_quick", "cloudflare_token")
                and had_conn
                and reg_conns == 0
                and zero_since > 0
                and (now_mono - zero_since) > 12.0
            ):
                print("[PublicTunnel] 检测到边缘连接归零超过 12 秒，正在自动重建公网隧道以防止 502...")
                self._terminate_process()
                continue

            # 3) 每 25 秒执行一次端到端公网边缘保活与 502 检测
            if pub_url and started_mono > 0 and (now_mono - started_mono) > 10.0 and (now_mono - last_probe) >= 25.0:
                with self._lock:
                    self._last_health_probe_mono = now_mono
                if self._probe_local_origin_ok():
                    ok, detail, ms = self._probe_public_url_health(pub_url)
                    with self._lock:
                        if ok:
                            self._consecutive_health_failures = 0
                            if detail == "200 OK":
                                self._last_health_ok_at = datetime.now(timezone.utc).isoformat()
                                self._last_health_latency_ms = ms
                        else:
                            self._consecutive_health_failures += 1
                            fails = self._consecutive_health_failures
                            self._append_log(f"[EdgeHealthWarn #{fails}] {detail} ({ms}ms)")
                    # 仅当边缘网关明确返回 HTTP 530/502/504 状态码时才重建隧道；
                    # 本机 VPN/TUN 切节点引发的本地探测 SSLEOFError/Timeout 绝不误杀已注册隧道（防止随机域名意外轮换导致旧网址 ERR_CONNECTION_CLOSED）
                    is_edge_http_error = detail.startswith("HTTP/") and any(
                        code in detail for code in (" 502 ", " 503 ", " 504 ", " 530 ")
                    )
                    if (
                        not ok
                        and is_edge_http_error
                        and self._consecutive_health_failures >= 3
                        and mode in ("cloudflare_quick", "cloudflare_token")
                    ):
                        print(f"[PublicTunnel] 连续三次检测到公网边缘网关返回 HTTP 错误 ({detail})，正在自动自愈重建隧道...")
                        self._terminate_process()
                        continue

            self._stop_watchdog.wait(2.5)

    def configure(self, updates: dict[str, Any], wait_seconds: float = 10.0) -> dict[str, Any]:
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
                if tok_val == "__CLEAR__":
                    self._config["cf_token"] = ""
                elif tok_val:
                    self._config["cf_token"] = tok_val
            self._quic_fallback_triggered = False
            self._runtime_fallback_mode = ""
            self._save_config()
            enabled = bool(self._config.get("enabled", True))

        self._terminate_process()
        if enabled:
            self.start_background_watchdog(self.local_port)
            self._url_ready_event.wait(timeout=wait_seconds)
        return self.get_status()

    def restart(self, wait_seconds: float = 10.0) -> dict[str, Any]:
        with self._lock:
            self._config["enabled"] = True
            self._quic_fallback_triggered = False
            self._runtime_fallback_mode = ""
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
            eff_mode = self._runtime_fallback_mode or self._config.get("mode", "cloudflare_quick")
            state = self._state
            if not self._config.get("enabled", True):
                state = "stopped"
            elif alive and self._public_url and (
                self._registered_conns > 0 or eff_mode not in ("cloudflare_quick", "cloudflare_token")
            ):
                state = "running"
            elif alive and state == "stopped":
                state = "starting"

            return {
                "enabled": bool(self._config.get("enabled", True)),
                "mode": self._config.get("mode", "cloudflare_quick"),
                "state": state,
                "public_url": self._public_url if alive else "",
                "transport_protocol": self._transport_protocol,
                "direct_edges": list(self._direct_edges),
                "bypassed_fake_ip": self._bypassed_fake_ip,
                "registered_connections": self._registered_conns if alive else 0,
                "last_health_ok_at": self._last_health_ok_at if alive else None,
                "last_health_latency_ms": self._last_health_latency_ms if alive else None,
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
