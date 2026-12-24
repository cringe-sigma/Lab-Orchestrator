"""本机网络地址（公网原生 IPv6 / 局域网 IPv4 / mDNS 主机名）自动探测与公网穿透配置生成器"""
from __future__ import annotations

import ipaddress
import platform
import re
import socket
import subprocess
from typing import Any


def _collect_local_ips() -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """跨平台提取本机真实可用的局域网 IPv4 与全局公网 IPv6 地址（自动过滤 TUN 代理虚地址与 VMware 虚拟网桥）"""
    ipv4_list: list[dict[str, str]] = []
    ipv6_public_list: list[dict[str, str]] = []
    seen_v4: set[str] = set()
    seen_v6: set[str] = set()

    if platform.system().lower().startswith("win"):
        try:
            raw = subprocess.check_output(["ipconfig"], stderr=subprocess.DEVNULL, timeout=3)
            text = raw.decode("gbk", errors="ignore")
            current_adapter = "Network"
            for line in text.splitlines():
                stripped = line.strip()
                if line and not line[0].isspace() and stripped.endswith(":"):
                    current_adapter = stripped.rstrip(":")
                    continue
                if "IPv4" in stripped and ":" in stripped:
                    cand = stripped.split(":", 1)[1].strip().split("(")[0].strip()
                    _try_add_v4(cand, current_adapter, ipv4_list, seen_v4)
                elif "IPv6" in stripped and "Link-local" not in stripped and ":" in stripped:
                    idx = stripped.find(":")
                    cand = stripped[idx + 1 :].strip().split("%")[0].split("(")[0].strip()
                    _try_add_v6(cand, current_adapter, ipv6_public_list, seen_v6)
        except Exception:
            pass

    # Fallback via socket.getaddrinfo when OS CLI output is unavailable (e.g. non-Windows)
    if not ipv4_list and not ipv6_public_list:
        try:
            host = socket.gethostname()
            for fam, _, _, _, sockaddr in socket.getaddrinfo(host, None):
                addr = sockaddr[0].split("%")[0]
                if fam == socket.AF_INET:
                    _try_add_v4(addr, "HostInterface", ipv4_list, seen_v4)
                elif fam == socket.AF_INET6:
                    _try_add_v6(addr, "HostInterface", ipv6_public_list, seen_v6)
        except Exception:
            pass

    return ipv4_list, ipv6_public_list


def _try_add_v4(addr: str, adapter: str, out: list[dict[str, str]], seen: set[str]) -> None:
    if not addr or addr in seen:
        return
    try:
        ip = ipaddress.IPv4Address(addr)
    except ValueError:
        return
    if ip.is_loopback or ip.is_link_local or ip.is_multicast:
        return
    # 过滤常见 Clash/Sing-box Fake-IP TUN 网卡 (198.18.0.0/15) 与 VMware VMnet
    low_ad = adapter.lower()
    if addr.startswith("198.18.") or addr.startswith("198.19.") or "vmnet" in low_ad or "meta" in low_ad:
        return
    seen.add(addr)
    kind = "ZeroTier/虚拟组网" if "zerotier" in low_ad or "tailscale" in low_ad else (
        "无线局域网 (WLAN)" if "wlan" in low_ad or "wi-fi" in low_ad else "有线网卡 (LAN)"
    )
    out.append({"ip": addr, "adapter": kind})


def _try_add_v6(addr: str, adapter: str, out: list[dict[str, str]], seen: set[str]) -> None:
    if not addr or addr in seen:
        return
    # Strip trailing non-hex chars if any
    m = re.match(r"^([0-9a-fA-F:]+)", addr)
    if not m:
        return
    clean = m.group(1)
    try:
        ip = ipaddress.IPv6Address(clean)
    except ValueError:
        return
    # 仅保留真实公网可路由 IPv6 (2000::/3，如教育网 2001:da8::、电信 240e::、移动 2409::、联通 2408::)
    # 自动排除 fe80:: 链路本地与 fc00::/7 (fd00:: TUN 代理内网)
    if not ip.is_global or ip.is_private or ip.is_link_local or ip.is_loopback:
        return
    low_ad = adapter.lower()
    if "meta" in low_ad or "vmnet" in low_ad:
        return
    seen.add(clean)
    isp = "教育网原生公网 IPv6" if clean.lower().startswith("2001:da8:") else "运营商原生公网 IPv6"
    out.append({"ip": clean, "adapter": isp})


def build_public_access_info(
    server_port: int = 8088,
    tunnel_status: dict[str, Any] | None = None,
) -> dict[str, Any]:
    hostname = socket.gethostname()
    v4_list, v6_list = _collect_local_ips()

    # 优先将 WLAN / LAN 排在前面
    v4_sorted = sorted(v4_list, key=lambda x: (0 if "WLAN" in x["adapter"] else 1))
    endpoints: list[dict[str, Any]] = []

    if tunnel_status and tunnel_status.get("public_url"):
        mode_lbl = {
            "cloudflare_quick": "内置免配置 Cloudflare 公网 HTTPS 隧道",
            "cloudflare_token": "内置固定域名 Cloudflare 公网 HTTPS 隧道",
            "localhost_run": "内置免配置 OpenSSH 公网 HTTPS 隧道",
            "pinggy_443": "内置 443 端口穿透公网 HTTPS 隧道 (Pinggy)",
            "ssh_reverse": "内置自有云服务器 SSH 反向隧道",
        }.get(str(tunnel_status.get("mode", "")), "内置公网加密隧道")
        endpoints.append(
            {
                "scope": "public_https_tunnel",
                "badge": "校外全网已连通 (HTTPS)",
                "label": mode_lbl,
                "url": tunnel_status["public_url"],
                "note": "本机已自动启用 QUIC 抗丢包直连边缘与 25s 双向保活防 502 自愈，无视校园网与防火墙；手机 4G/5G 扫码即用（若重连过隧道请刷新最新网址）。",
            }
        )

    for item in v6_list:
        url = f"http://[{item['ip']}]:{server_port}"
        endpoints.append(
            {
                "scope": "public_ipv6",
                "badge": "校外公网直连 (IPv6)",
                "label": item["adapter"],
                "url": url,
                "note": "国内三大运营商 5G 流量与教育网原生点对点零网关直连（绝无中间网关 502）；连接前请关闭手机上的 VPN / 全局代理软件。",
            }
        )

    for item in v4_sorted:
        if "ZeroTier" in item["adapter"]:
            continue
        url = f"http://{item['ip']}:{server_port}"
        endpoints.append(
            {
                "scope": "lan_ipv4",
                "badge": "校内 / 局域网直连",
                "label": item["adapter"],
                "url": url,
                "note": "同一实验室路由器或校园网 Wi-Fi 内手机/平板免装软件秒开；注意：手机必须关闭 VPN / Clash 代理，否则代理节点访问内网 IP 会报 502 Bad Gateway。",
            }
        )

    if hostname:
        endpoints.append(
            {
                "scope": "mdns",
                "badge": "固定主机名 (mDNS)",
                "label": f"{hostname}.local",
                "url": f"http://{hostname}.local:{server_port}",
                "note": "同一局域网内即使本机 DHCP IP 变动，也可通过固定主机名访问。",
            }
        )

    primary_qr_url = endpoints[0]["url"] if endpoints else f"http://localhost:{server_port}"

    return {
        "hostname": hostname,
        "port": server_port,
        "dual_stack": True,
        "has_public_ipv6": len(v6_list) > 0,
        "primary_qr_url": primary_qr_url,
        "tunnel": tunnel_status,
        "endpoints": endpoints,
        "tunnel_guides": [
            {
                "id": "cpolar_domestic",
                "title": "方案 A：无云服务器 · 国内固定二级域名穿透（cpolar / SakuraFRP，最省事）",
                "summary": "无需购买云服务器、无需备案，穿透任意校园网防火墙，生成国内低延迟固定 HTTPS 网址，手机/电脑点开即用。",
                "commands": [
                    "# 1. 安装国内内网穿透客户端 cpolar (官网 https://www.cpolar.com 注册免费账号获取 authtoken)",
                    "winget install cpolar.cpolar",
                    "cpolar authtoken <你的Token>",
                    f"# 2. 将本机单端口服务 127.0.0.1:{server_port} 映射为公网 HTTPS 网址（后台保留固定二级域名后永久不变）",
                    f"cpolar http -region=cn_vip {server_port}",
                ],
            },
            {
                "id": "vps_frp_or_ssh",
                "title": "方案 B：自有国内轻量云服务器 · SSH 零安装反代 / FRP 常驻守护（带宽最稳）",
                "summary": "如果你有一台阿里云/腾讯云轻量服务器（99元/年），可直接用 Windows 自带 ssh 一条命令打通公网，或用 frpc 24 小时守护。",
                "commands": [
                    f"# [零安装立即可用] 利用本机自带 OpenSSH 将云服务器 8088 端口反向转发至本机 {server_port}（需云服务器 sshd_config 开启 GatewayPorts yes）：",
                    f"ssh -N -o ServerAliveInterval=30 -R 0.0.0.0:{server_port}:127.0.0.1:{server_port} root@<你的云服务器公网IP>",
                    "",
                    "# [长期守护 frpc.toml 示例] 在本机放一个 frpc.exe 指向云服务器 frps：",
                    'serverAddr = "<你的云服务器公网IP>"\nserverPort = 7000\n\n[[proxies]]\nname = "lab-orchestrator"\ntype = "tcp"\nlocalIP = "127.0.0.1"\n'
                    f"localPort = {server_port}\nremotePort = {server_port}",
                ],
            },
            {
                "id": "ipv6_ddns",
                "title": "方案 C：教育网原生公网 IPv6 + ddns-go 动态域名（完全免费、点对点满速）",
                "summary": "若上方『校外公网直连 (IPv6)』二维码用手机 5G 流量扫码能打开，说明校园网未封入站 IPv6，挂一个 ddns-go 绑定自有域名即可永久直连。",
                "commands": [
                    "# 下载开源 ddns-go (https://github.com/jeessy2/ddns-go/releases) 解压后以管理员安装为本机后台服务：",
                    ".\\ddns-go.exe -s install",
                    "# 浏览器打开 http://127.0.0.1:9876 填入阿里云/腾讯云/Cloudflare 域名 API Key，勾选『启用 IPv6 (通过网卡获取)』保存即可",
                    f"# 之后校外任意支持 IPv6 的手机 5G / 电脑直接访问：http://lab.你的域名:{server_port}",
                ],
            },
        ],
    }
