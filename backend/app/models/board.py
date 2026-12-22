"""板子模型（支持 SSH 自动发现元数据与实时硬件遥测画像）"""
from __future__ import annotations

from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Text
from app.db.database import Base
import enum


class BoardType(str, enum.Enum):
    LINUX = "linux"       # 树莓派/Jetson/OrangePi 等 Linux 开发板
    MCU = "mcu"           # STM32/ESP32 等裸机/RTOS


class BoardStatus(str, enum.Enum):
    ONLINE = "online"
    OFFLINE = "offline"
    BUSY = "busy"
    ERROR = "error"


class ConnType(str, enum.Enum):
    SSH = "ssh"
    SERIAL = "serial"
    REMOTE = "remote"     # 远程桥接


class DiscoverySource(str, enum.Enum):
    SSH_CONFIG = "ssh_config"  # 从服务器 ~/.ssh/config 自动同步
    LAN_SCAN = "lan_scan"      # 从服务器直连网段/mDNS/本机端口扫描纳管
    USB_SERIAL = "usb_serial"  # 从本机 USB 串口自动发现纳管
    MANUAL = "manual"          # 人工录入


class Board(Base):
    __tablename__ = "boards"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    board_type = Column(String(20), default=BoardType.LINUX.value)
    status = Column(String(20), default=BoardStatus.OFFLINE.value)

    # 连接信息
    conn_type = Column(String(20), default=ConnType.SSH.value)
    host = Column(String(255), nullable=True)         # SSH IP 或主机名
    port = Column(Integer, default=22)                 # SSH 端口
    username = Column(String(100), nullable=True)      # SSH 用户名
    ssh_password = Column(String(255), nullable=True)  # SSH 密码(免密则为空)
    serial_port = Column(String(100), nullable=True)   # 串口路径(如 COM3)
    serial_baud = Column(Integer, default=115200)      # 串口波特率

    # 自动发现与后台自动维护元数据
    ssh_alias = Column(String(100), nullable=True)                # ~/.ssh/config 中的 Host 别名
    discovery_source = Column(String(30), default="manual")       # ssh_config / lan_scan / manual
    auto_maintain = Column(Boolean, default=True)                 # 是否由后台定时自动巡检与刷新遥测
    hw_info = Column(Text, default="{}")                          # JSON: 型号/架构/核数/LLC/温度/Governor/内存

    # 标签 & 描述
    tags = Column(Text, default="")
    description = Column(Text, default="")

    # SSH 跳板 (jump host)
    jump_host = Column(String(255), nullable=True)
    jump_port = Column(Integer, default=22)
    jump_username = Column(String(100), nullable=True)
    jump_password = Column(String(255), nullable=True)

    # 远程板子认证
    board_token = Column(String(100), nullable=True)

    # 当前占用者
    locked_by = Column(Integer, nullable=True)
    locked_at = Column(DateTime, nullable=True)

    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    last_heartbeat = Column(DateTime, nullable=True)
