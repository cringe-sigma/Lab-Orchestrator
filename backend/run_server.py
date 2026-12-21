"""Lab-Orchestrator 单端口双栈 (IPv4 0.0.0.0 + 公网 IPv6 [::]) 生产服务器启动入口

解决 Windows 下 uvicorn 默认仅绑定单一协议栈的问题：
通过显式创建 AF_INET6 套接字并关闭 IPV6_V6ONLY (设为 0)，让单个 8088 端口同时响应：
- 本机访问 (http://localhost:8088)
- 校园网/实验室局域网 IPv4 (http://172.31.x.x:8088)
- 教育网/运营商原生公网 IPv6 (http://[2001:da8:...]:8088)
- 内网穿透客户端本地回环反代 (127.0.0.1:8088)
"""
from __future__ import annotations

import argparse
import os
import socket
import sys

_BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)
os.chdir(_BACKEND_DIR)

import uvicorn

from app.services.network_access import build_public_access_info


def create_dual_stack_socket(port: int) -> socket.socket:
    try:
        sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # 关键：在 Windows 上显式开启 IPv4-mapped IPv6 双栈监听
        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        sock.bind(("::", port))
        sock.listen(2048)
        sock.setblocking(False)
        return sock
    except OSError:
        # 若宿主机禁用了 IPv6 协议栈，自动降级为全网卡 IPv4
        sock4 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock4.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock4.bind(("0.0.0.0", port))
        sock4.listen(2048)
        sock4.setblocking(False)
        return sock4


def main() -> None:
    parser = argparse.ArgumentParser(description="Lab-Orchestrator Dual-Stack Production Server")
    parser.add_argument("--port", type=int, default=8088, help="HTTP/WebSocket 监听端口 (默认 8088)")
    args = parser.parse_args()

    info = build_public_access_info(server_port=args.port)
    print("=" * 72)
    print(f"  Lab-Orchestrator 本机双栈单端口服务器已就绪 (Port {args.port}, IPv4 + IPv6)")
    print("-" * 72)
    print(f"  [本机控制台]       http://localhost:{args.port}")
    for ep in info["endpoints"]:
        print(f"  [{ep['badge']}]  {ep['url']}  ({ep['label']})")
    print("=" * 72)

    sock = create_dual_stack_socket(args.port)
    config = uvicorn.Config(
        "app.main:app",
        port=args.port,
        proxy_headers=True,
        forwarded_allow_ips="*",
        log_level="info",
    )
    server = uvicorn.Server(config)
    server.run(sockets=[sock])


if __name__ == "__main__":
    main()
