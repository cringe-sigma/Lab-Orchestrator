"""开发板远程电源控制与物理开关/复位按键接口服务 (Board Remote Power & Button Controller)

支持五类可扩展连接接口：
1. `ssh_soft`（默认免外设）：SSH 软重启 (`sudo reboot`)、安全软关机 (`sudo poweroff`) + Wake-on-LAN (`wol_mac`) 唤醒魔术包；
2. `http_webhook`（智能插座 / Wi-Fi 继电器 / 网络 PDU / SwitchBot 按键器 HTTP 接口）：
   适配 Tasmota、ESPHome、HomeAssistant Webhook、小米/涂鸦本地网关、ESP32/ESP8266 HTTP 开关或网口 PDU；
   同时支持供电通断 (`on_url` / `off_url` / `cycle_url`) 与实体按键点按接口 (`button_short_url` / `button_long_url`)；
3. `usb_serial_relay`（宿主机 USB 串口继电器模块）：
   适配 CH340 LCUS-1 等 USB 继电器 (`A0 01 01 A2` / `A0 01 00 A1`) 或 AT 串口开关；
   既可串接 5V/12V 电源线做通断电，也可并联在开发板 `PWR_BTN / RUN / GLOBAL_EN / RESET` 按键引脚两端做点按脉冲 (`300ms` 短按开机/复位、`4500ms` 长按强制关机)；
4. `aux_gpio`（辅助管理板 GPIO 控制口）：
   借用平台已纳管的另一块常开辅助树莓派/Linux 板卡（或宿主机自身）的 BCM GPIO 引脚控制继电器或拉低目标板 `RUN / RESET / PWR_BTN` 引脚；
5. `custom_cmd`（宿主机自定义脚本 / `uhubctl` USB 端口供电控制）：
   直接绑定 `uhubctl -l 1-1 -p 2 -a on/off`、SNMP PDU 或自定义脚本命令。
"""
from __future__ import annotations

import asyncio
import json
import re
import socket
import subprocess
import time
import urllib.error
import urllib.request
from typing import Any

import serial
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.board import Board, BoardStatus, ConnType
from app.services.board_discovery import parse_hw_info_json
from app.services.board_manager import board_manager


POWER_DRIVER_LABELS: dict[str, str] = {
    "ssh_soft": "SSH 软控制 + WoL (免外设默认)",
    "http_webhook": "HTTP 智能插座 / 网络继电器 / PDU",
    "usb_serial_relay": "USB 串口继电器 (供电或并联实体按键)",
    "aux_gpio": "辅助管理板 GPIO 控制口",
    "custom_cmd": "自定义命令 / uhubctl USB 端口供电",
}


POWER_PRESET_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "tasmota_plug",
        "name": "Tasmota Wi-Fi 智能插座 (5V/12V 供电通断)",
        "driver": "http_webhook",
        "wiring_mode": "power_rail",
        "tip": "将开发板电源适配器插在刷有 Tasmota 固件的智能插座上，填入插座局域网 IP 即可远程上下电与死机硬重启。",
        "config": {
            "driver": "http_webhook",
            "wiring_mode": "power_rail",
            "http_method": "GET",
            "on_url": "http://192.168.138.50/cm?cmnd=Power%20On",
            "off_url": "http://192.168.138.50/cm?cmnd=Power%20Off",
            "cycle_url": "",
            "button_short_url": "",
            "button_long_url": "",
            "status_url": "http://192.168.138.50/cm?cmnd=Power",
            "cycle_delay_sec": 4.0,
            "safe_shutdown_before_off": True,
        },
    },
    {
        "id": "ha_webhook",
        "name": "HomeAssistant 智能插座 / 米家·涂鸦接入网关",
        "driver": "http_webhook",
        "wiring_mode": "power_rail",
        "tip": "通过 HomeAssistant REST API 控制已接入的米家/涂鸦智能插座，在下方鉴权令牌填入 HA 长期访问令牌 (Long-Lived Access Token)。",
        "config": {
            "driver": "http_webhook",
            "wiring_mode": "power_rail",
            "http_method": "POST",
            "on_url": "http://homeassistant.local:8123/api/services/switch/turn_on",
            "off_url": "http://homeassistant.local:8123/api/services/switch/turn_off",
            "on_body": '{"entity_id": "switch.lab_board_1"}',
            "off_body": '{"entity_id": "switch.lab_board_1"}',
            "cycle_delay_sec": 4.0,
            "safe_shutdown_before_off": True,
        },
    },
    {
        "id": "esphome_btn_finger",
        "name": "ESP32/ESPHome 远程按键模块 / SwitchBot 机械按键器",
        "driver": "http_webhook",
        "wiring_mode": "physical_button",
        "tip": "光耦/继电器并联在开发板 PWR_BTN / RESET 实体按键两端（或贴装机械手指），调用 HTTP 接口触发短按开机/复位与长按强制关机。",
        "config": {
            "driver": "http_webhook",
            "wiring_mode": "physical_button",
            "http_method": "POST",
            "on_url": "http://192.168.138.51/button/board_pwr_short/press",
            "off_url": "http://192.168.138.51/button/board_pwr_long/press",
            "button_short_url": "http://192.168.138.51/button/board_pwr_short/press",
            "button_long_url": "http://192.168.138.51/button/board_pwr_long/press",
            "cycle_url": "http://192.168.138.51/button/board_rst/press",
            "safe_shutdown_before_off": False,
        },
    },
    {
        "id": "lcus1_usb_relay_power",
        "name": "CH340 USB 继电器模块 (LCUS-1 · 串接 5V/12V 电源线)",
        "driver": "usb_serial_relay",
        "wiring_mode": "power_rail",
        "tip": "约 15 元的免驱 CH340 单路 USB 继电器：COM 公共端与 NO 常开端串接开发板供电正极；吸合指令 A0 01 01 A2，断开指令 A0 01 00 A1。",
        "config": {
            "driver": "usb_serial_relay",
            "wiring_mode": "power_rail",
            "relay_port": "COM4",
            "relay_baud": 9600,
            "payload_format": "hex",
            "on_payload": "A0 01 01 A2",
            "off_payload": "A0 01 00 A1",
            "cycle_delay_sec": 3.5,
            "pulse_short_ms": 300,
            "pulse_long_ms": 4500,
            "safe_shutdown_before_off": True,
        },
    },
    {
        "id": "lcus1_usb_relay_button",
        "name": "CH340 USB 继电器模块 (并联开发板 PWR_BTN / RUN / RESET 实体按键)",
        "driver": "usb_serial_relay",
        "wiring_mode": "physical_button",
        "tip": "将继电器 COM 与 NO 并联焊接/杜邦线插接在开发板开机键、树莓派 RUN/GLOBAL_EN 或复位键两端：短脉冲 300ms 等效手按一下开机/复位，长脉冲 4.5s 等效长按强制关机。",
        "config": {
            "driver": "usb_serial_relay",
            "wiring_mode": "physical_button",
            "relay_port": "COM4",
            "relay_baud": 9600,
            "payload_format": "hex",
            "on_payload": "A0 01 01 A2",
            "off_payload": "A0 01 00 A1",
            "pulse_short_ms": 300,
            "pulse_long_ms": 4500,
            "safe_shutdown_before_off": False,
        },
    },
    {
        "id": "aux_pi_gpio",
        "name": "辅助树莓派 GPIO 引脚控制 (继电器供电或拉低目标板 RUN 引脚)",
        "driver": "aux_gpio",
        "wiring_mode": "physical_button",
        "tip": "使用实验室另一块常开管理树莓派的 BCM GPIO 17（外接光耦/三极管或继电器）控制目标板电源或 RUN 复位引脚。",
        "config": {
            "driver": "aux_gpio",
            "wiring_mode": "physical_button",
            "aux_board_id": None,
            "gpio_pin": 17,
            "active_low": False,
            "pulse_short_ms": 300,
            "pulse_long_ms": 4500,
            "cycle_delay_sec": 3.5,
        },
    },
    {
        "id": "uhubctl_usb",
        "name": "uhubctl 可控 USB 集线器单口断电 (适合 USB 供电开发板/MCU)",
        "driver": "custom_cmd",
        "wiring_mode": "power_rail",
        "tip": "若开发板由支持 Per-Port Power Switching (PPPS) 的工业 USB Hub 供电，可通过 uhubctl 独立开关指定 USB 端口 5V 电源。",
        "config": {
            "driver": "custom_cmd",
            "wiring_mode": "power_rail",
            "on_cmd": "uhubctl -l 1-1 -p 2 -a on",
            "off_cmd": "uhubctl -l 1-1 -p 2 -a off",
            "pulse_cmd": "",
            "cycle_delay_sec": 3.0,
        },
    },
]


def default_power_config() -> dict[str, Any]:
    return {
        "driver": "ssh_soft",             # ssh_soft | http_webhook | usb_serial_relay | aux_gpio | custom_cmd
        "wiring_mode": "power_rail",      # power_rail (供电通断) | physical_button (并联实体开关/复位按键脉冲)
        "wol_mac": "",                    # Wake-on-LAN MAC 地址 (如 DC:A6:32:xx:xx:xx)
        # HTTP 智能插座 / 按键器
        "http_method": "GET",
        "on_url": "",
        "off_url": "",
        "cycle_url": "",
        "button_short_url": "",
        "button_long_url": "",
        "status_url": "",
        "auth_token": "",
        "headers_json": "",
        "on_body": "",
        "off_body": "",
        # USB 串口继电器
        "relay_port": "",
        "relay_baud": 9600,
        "payload_format": "hex",          # hex | text
        "on_payload": "A0 01 01 A2",
        "off_payload": "A0 01 00 A1",
        # 辅助控制板 GPIO
        "aux_board_id": None,
        "gpio_pin": 17,
        "active_low": False,
        # 自定义宿主机命令
        "on_cmd": "",
        "off_cmd": "",
        "pulse_cmd": "",
        # 脉冲与安全延时参数
        "cycle_delay_sec": 3.5,
        "pulse_short_ms": 300,
        "pulse_long_ms": 4500,
        "safe_shutdown_before_off": True,
        "last_power_state": "unknown",    # unknown | on | off | rebooting
        "last_action": "",
        "last_action_at": "",
    }


def extract_board_power_config(hw_info: dict[str, Any], mask_secret: bool = True) -> dict[str, Any]:
    cfg = default_power_config()
    saved = hw_info.get("power_control")
    if isinstance(saved, dict):
        for k in cfg.keys():
            if k in saved and saved[k] is not None:
                cfg[k] = saved[k]
    drv = str(cfg.get("driver") or "ssh_soft")
    has_hw_switch = drv != "ssh_soft" or bool(str(cfg.get("wol_mac") or "").strip())
    out = dict(cfg)
    out["has_auth_token"] = bool(cfg.get("auth_token"))
    if mask_secret and out.get("auth_token"):
        out["auth_token"] = ""
    out["driver_label"] = POWER_DRIVER_LABELS.get(drv, drv)
    out["has_hardware_switch"] = has_hw_switch
    return out


def _send_wol_magic_packet(mac_str: str) -> str:
    clean = re.sub(r"[^0-9a-fA-F]", "", mac_str or "")
    if len(clean) != 12:
        raise ValueError(f"无效的 MAC 地址格式: '{mac_str}'（示例：DC:A6:32:12:34:56）")
    mac_bytes = bytes.fromhex(clean)
    packet = b"\xff" * 6 + mac_bytes * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, ("255.255.255.255", 9))
    return f"已广播 Wake-on-LAN 唤醒魔术包 ({mac_str} -> UDP 255.255.255.255:9)"


def _call_http_switch(
    url: str,
    method: str = "GET",
    auth_token: str = "",
    headers_json: str = "",
    body_str: str = "",
    timeout: float = 8.0,
) -> str:
    target = (url or "").strip()
    if not target:
        raise ValueError("尚未配置对应动作的 HTTP 控制 URL，请先在『配置开关连接口』中填写。")
    headers: dict[str, str] = {"User-Agent": "Lab-Orchestrator-PowerCtl/0.2"}
    if auth_token:
        tok = auth_token.strip()
        headers["Authorization"] = tok if " " in tok else f"Bearer {tok}"
    if headers_json and headers_json.strip():
        extra = json.loads(headers_json)
        if isinstance(extra, dict):
            for hk, hv in extra.items():
                headers[str(hk)] = str(hv)
    data_bytes = None
    m_up = (method or "GET").upper()
    if body_str and body_str.strip() and m_up in ("POST", "PUT", "PATCH"):
        data_bytes = body_str.encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(target, data=data_bytes, headers=headers, method=m_up)
    with opener.open(req, timeout=timeout) as resp:
        snippet = resp.read(512).decode("utf-8", errors="replace").strip()
        return f"HTTP {resp.status}: {snippet[:160] or 'OK'}"


def _parse_serial_payload(payload: str, fmt: str) -> bytes:
    raw = (payload or "").strip()
    if not raw:
        raise ValueError("串口继电器指令不能为空")
    if fmt == "hex":
        hex_clean = re.sub(r"[^0-9a-fA-F]", "", raw)
        if not hex_clean or len(hex_clean) % 2 != 0:
            raise ValueError(f"HEX 指令长度必须为偶数位十六进制字符: '{raw}'")
        return bytes.fromhex(hex_clean)
    return (raw + "\r\n").encode("utf-8")


def _write_usb_relay(port_name: str, baud: int, payload: str, fmt: str) -> str:
    port = (port_name or "").strip()
    if not port:
        raise ValueError("尚未填写 USB 继电器串口号（如 COM4 或 /dev/ttyUSB0）")
    frame = _parse_serial_payload(payload, fmt)
    with serial.Serial(port=port, baudrate=int(baud or 9600), timeout=1.5, write_timeout=1.5) as ser:
        ser.write(frame)
        ser.flush()
    return f"已向串口继电器 {port} (@{baud}) 发送 {len(frame)} 字节 ({frame.hex(' ').upper()})"


async def _drive_aux_gpio(
    db: AsyncSession,
    aux_board_id: int | None,
    pin: int,
    assert_active: bool,
    active_low: bool,
) -> str:
    level = (0 if assert_active else 1) if active_low else (1 if assert_active else 0)
    # 兼容 Raspberry Pi OS Bookworm (pinctrl / gpioset) 与旧版 sysfs GPIO
    gpio_sh = (
        f"if command -v pinctrl >/dev/null 2>&1; then "
        f"pinctrl set {int(pin)} op {'dh' if level else 'dl'}; "
        f"elif command -v gpioset >/dev/null 2>&1; then "
        f"gpioset gpiochip0 {int(pin)}={level}; "
        f"else "
        f"([ -d /sys/class/gpio/gpio{int(pin)} ] || echo {int(pin)} | sudo tee /sys/class/gpio/export >/dev/null); "
        f"echo out | sudo tee /sys/class/gpio/gpio{int(pin)}/direction >/dev/null; "
        f"echo {level} | sudo tee /sys/class/gpio/gpio{int(pin)}/value >/dev/null; "
        f"fi && echo GPIO_{int(pin)}_SET_{level}"
    )
    if aux_board_id:
        aux_board = await db.get(Board, int(aux_board_id))
        if not aux_board:
            raise ValueError(f"未找到辅助管理板 (ID={aux_board_id})")
        out = await board_manager.exec_on_board(aux_board, gpio_sh)
        return f"辅助板 {aux_board.name} GPIO {pin} -> 电平 {level} ({out.strip()[:80]})"

    proc = await asyncio.to_thread(
        subprocess.run,
        gpio_sh,
        shell=True,
        capture_output=True,
        text=True,
        timeout=6.0,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"本机 GPIO 控制命令失败: {(proc.stderr or proc.stdout).strip()[:160]}")
    return f"宿主机 GPIO {pin} -> 电平 {level}"


async def _run_local_cmd(cmd_str: str) -> str:
    cmd = (cmd_str or "").strip()
    if not cmd:
        raise ValueError("尚未填写对应动作的自定义控制命令")
    proc = await asyncio.to_thread(
        subprocess.run,
        cmd,
        shell=True,
        capture_output=True,
        text=True,
        timeout=12.0,
    )
    out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        raise RuntimeError(f"命令退出码 {proc.returncode}: {out[:180]}")
    return f"命令执行成功: {out[:140] or cmd}"


async def _try_ssh_soft_command(board: Board, kind: str) -> str:
    if board.conn_type != ConnType.SSH.value or not board.host:
        raise ValueError("当前开发板不是 SSH 网络连接类型，请先配置外部硬件开关接口（HTTP 插座 / USB 继电器 / GPIO）")
    if kind == "reboot":
        sh_cmd = "nohup sh -c 'sync; sleep 0.4; sudo -n reboot || reboot' >/dev/null 2>&1 & echo SOFT_REBOOT_DISPATCHED"
    else:
        sh_cmd = "nohup sh -c 'sync; sleep 0.4; sudo -n poweroff || poweroff' >/dev/null 2>&1 & echo SOFT_POWEROFF_DISPATCHED"
    out = await board_manager.exec_on_board(board, sh_cmd)
    return out.strip() or f"SSH {kind} 已下发"


async def _set_hw_switch_state(db: AsyncSession, cfg: dict[str, Any], turn_on: bool) -> str:
    drv = str(cfg.get("driver") or "ssh_soft")
    if drv == "http_webhook":
        url = cfg.get("on_url") if turn_on else cfg.get("off_url")
        body = cfg.get("on_body") if turn_on else cfg.get("off_body")
        return await asyncio.to_thread(
            _call_http_switch,
            str(url or ""),
            str(cfg.get("http_method") or "GET"),
            str(cfg.get("auth_token") or ""),
            str(cfg.get("headers_json") or ""),
            str(body or ""),
        )
    if drv == "usb_serial_relay":
        payload = cfg.get("on_payload") if turn_on else cfg.get("off_payload")
        return await asyncio.to_thread(
            _write_usb_relay,
            str(cfg.get("relay_port") or ""),
            int(cfg.get("relay_baud") or 9600),
            str(payload or ""),
            str(cfg.get("payload_format") or "hex"),
        )
    if drv == "aux_gpio":
        return await _drive_aux_gpio(
            db,
            cfg.get("aux_board_id"),
            int(cfg.get("gpio_pin") or 17),
            assert_active=turn_on,
            active_low=bool(cfg.get("active_low", False)),
        )
    if drv == "custom_cmd":
        cmd = cfg.get("on_cmd") if turn_on else cfg.get("off_cmd")
        return await _run_local_cmd(str(cmd or ""))
    raise ValueError("当前板卡处于免外设『SSH 软控制』模式，未绑定外部硬件电源开关；无法在断电状态下执行硬件通断电")


async def _pulse_physical_button(db: AsyncSession, cfg: dict[str, Any], duration_ms: int, is_long: bool) -> str:
    drv = str(cfg.get("driver") or "ssh_soft")
    sec = max(0.08, min(12.0, duration_ms / 1000.0))
    if drv == "http_webhook":
        btn_url = (cfg.get("button_long_url") if is_long else cfg.get("button_short_url")) or (
            cfg.get("off_url") if is_long else cfg.get("on_url")
        )
        if cfg.get("button_short_url") or cfg.get("button_long_url") or cfg.get("wiring_mode") == "physical_button":
            res = await asyncio.to_thread(
                _call_http_switch,
                str(btn_url or ""),
                str(cfg.get("http_method") or "POST"),
                str(cfg.get("auth_token") or ""),
                str(cfg.get("headers_json") or ""),
                str((cfg.get("off_body") if is_long else cfg.get("on_body")) or ""),
            )
            return f"已触发 HTTP 远程按键接口 ({'长按' if is_long else '短按'}): {res}"
        # 若是普通 HTTP 继电器当作按键脉冲闭合再断开
        r1 = await _set_hw_switch_state(db, cfg, True)
        await asyncio.sleep(sec)
        r2 = await _set_hw_switch_state(db, cfg, False)
        return f"继电器按键脉冲闭合 {duration_ms}ms 后已自动释放 ({r1} -> {r2})"

    if drv in ("usb_serial_relay", "aux_gpio"):
        r1 = await _set_hw_switch_state(db, cfg, True)
        await asyncio.sleep(sec)
        r2 = await _set_hw_switch_state(db, cfg, False)
        return f"物理开关按键已脉冲短接 {duration_ms}ms 并自动松开 ({r1}; {r2})"

    if drv == "custom_cmd":
        p_cmd = str(cfg.get("pulse_cmd") or "").strip()
        if p_cmd:
            return await _run_local_cmd(p_cmd)
        r1 = await _set_hw_switch_state(db, cfg, True)
        await asyncio.sleep(sec)
        r2 = await _set_hw_switch_state(db, cfg, False)
        return f"自定义脉冲已执行 {duration_ms}ms ({r1}; {r2})"

    raise ValueError("尚未配置外部物理按键连接口（USB 继电器 / ESP32 HTTP 按键器 / 辅助板 GPIO），请先在电源设置中绑定。")


async def execute_board_power_action(
    db: AsyncSession,
    board: Board,
    action: str,
) -> dict[str, Any]:
    """执行远程电源或物理开关按键动作：
    action in ('on', 'off', 'cycle', 'button_short', 'button_long', 'soft_reboot', 'soft_poweroff', 'test')
    """
    hw = parse_hw_info_json(board.hw_info)
    cfg = extract_board_power_config(hw, mask_secret=False)
    drv = str(cfg.get("driver") or "ssh_soft")
    wiring = str(cfg.get("wiring_mode") or "power_rail")
    logs: list[str] = []
    next_power_state = cfg.get("last_power_state", "unknown")
    expect_boot = False

    if action == "test":
        if drv == "ssh_soft":
            wol = str(cfg.get("wol_mac") or "").strip()
            msg = f"SSH 软控制就绪 (目标 {board.host or '未填'})" + (f"，已配置 WoL MAC {wol}" if wol else "；如需断电后再开机，建议配置 HTTP 智能插座或 USB 继电器连接口")
            return {"ok": True, "action": "test", "message": msg, "driver": drv}
        if drv == "http_webhook":
            probe_url = str(cfg.get("status_url") or "").strip()
            if probe_url:
                res = await asyncio.to_thread(
                    _call_http_switch,
                    probe_url,
                    "GET",
                    str(cfg.get("auth_token") or ""),
                    str(cfg.get("headers_json") or ""),
                    "",
                )
                return {"ok": True, "action": "test", "message": f"HTTP 开关状态接口连通：{res}", "driver": drv}
            on_u = str(cfg.get("on_url") or "").strip()
            if not on_u.startswith(("http://", "https://")):
                raise ValueError("请填写合法的 http:// 或 https:// 开关控制 URL")
            return {"ok": True, "action": "test", "message": f"HTTP 开关 URL 格式校验通过 ({on_u})；未填状态查询 URL，未实际触发通断电", "driver": drv}
        if drv == "usb_serial_relay":
            from serial.tools import list_ports
            port = str(cfg.get("relay_port") or "").strip()
            if not port:
                raise ValueError("请先填写 USB 继电器串口号（如 COM4 或 /dev/ttyUSB0）")
            _parse_serial_payload(str(cfg.get("on_payload") or ""), str(cfg.get("payload_format") or "hex"))
            _parse_serial_payload(str(cfg.get("off_payload") or ""), str(cfg.get("payload_format") or "hex"))
            existing = [p.device.upper() for p in list_ports.comports()]
            found = port.upper() in existing
            msg = (
                f"检测到本机串口 {port} 在线，HEX/文本指令校验通过"
                if found
                else f"指令格式校验通过，但本机当前未检测到串口 {port}（当前可见串口: {', '.join(existing) or '无'}）"
            )
            return {"ok": found, "action": "test", "message": msg, "driver": drv}
        if drv == "aux_gpio":
            aux_id = cfg.get("aux_board_id")
            pin = int(cfg.get("gpio_pin") or 17)
            if aux_id:
                aux_b = await db.get(Board, int(aux_id))
                if not aux_b:
                    raise ValueError(f"辅助管理板 ID={aux_id} 不存在")
                return {"ok": aux_b.status == "online", "action": "test", "message": f"已绑定辅助管理板 {aux_b.name} ({aux_b.status}) BCM GPIO {pin}", "driver": drv}
            return {"ok": True, "action": "test", "message": f"已绑定宿主机本地 GPIO {pin}", "driver": drv}
        if drv == "custom_cmd":
            if not str(cfg.get("on_cmd") or "").strip():
                raise ValueError("请至少填写『上电/开机命令』")
            return {"ok": True, "action": "test", "message": "自定义控制命令格式校验通过", "driver": drv}

    elif action == "soft_reboot":
        res = await _try_ssh_soft_command(board, "reboot")
        logs.append(f"已向板端发送 SSH 软重启指令 ({res})")
        board.status = BoardStatus.OFFLINE.value
        next_power_state = "rebooting"
        expect_boot = True

    elif action == "soft_poweroff":
        res = await _try_ssh_soft_command(board, "poweroff")
        logs.append(f"已向板端发送 SSH 安全软关机指令 ({res})")
        board.status = BoardStatus.OFFLINE.value
        next_power_state = "off"

    elif action == "button_short":
        ms = int(cfg.get("pulse_short_ms") or 300)
        res = await _pulse_physical_button(db, cfg, ms, is_long=False)
        logs.append(res)
        next_power_state = "on"
        expect_boot = True

    elif action == "button_long":
        ms = int(cfg.get("pulse_long_ms") or 4500)
        res = await _pulse_physical_button(db, cfg, ms, is_long=True)
        logs.append(res)
        board.status = BoardStatus.OFFLINE.value
        next_power_state = "off"

    elif action == "on":
        if drv == "ssh_soft":
            wol = str(cfg.get("wol_mac") or "").strip()
            if wol:
                logs.append(_send_wol_magic_packet(wol))
                next_power_state = "on"
                expect_boot = True
            else:
                raise ValueError(
                    "当前板卡尚未接入外部开机硬件接口（树莓派等嵌入式板断电后无法靠纯 SSH 唤醒）。"
                    "请在下方『配置开关连接口』中接入智能插座 HTTP 接口、USB 继电器、辅助板 GPIO 或填入 WoL MAC 地址。"
                )
        elif wiring == "physical_button":
            ms = int(cfg.get("pulse_short_ms") or 300)
            logs.append(await _pulse_physical_button(db, cfg, ms, is_long=False))
            next_power_state = "on"
            expect_boot = True
        else:
            logs.append(await _set_hw_switch_state(db, cfg, True))
            if str(cfg.get("wol_mac") or "").strip():
                await asyncio.sleep(0.6)
                logs.append(_send_wol_magic_packet(str(cfg["wol_mac"])))
            next_power_state = "on"
            expect_boot = True

    elif action == "off":
        if drv == "ssh_soft":
            res = await _try_ssh_soft_command(board, "poweroff")
            logs.append(f"已执行 SSH 软关机 ({res})；注意：未接外部电源开关时板卡仍带待机电流，下次开启需外部断电重上电。")
            board.status = BoardStatus.OFFLINE.value
            next_power_state = "off"
        elif wiring == "physical_button":
            if cfg.get("safe_shutdown_before_off") and board.status == BoardStatus.ONLINE.value and board.conn_type == ConnType.SSH.value:
                try:
                    await _try_ssh_soft_command(board, "poweroff")
                    logs.append("已先行发送 SSH sync 软关机保护文件系统，等待 4 秒...")
                    await asyncio.sleep(4.0)
                except Exception:
                    pass
            else:
                ms = int(cfg.get("pulse_long_ms") or 4500)
                logs.append(await _pulse_physical_button(db, cfg, ms, is_long=True))
            board.status = BoardStatus.OFFLINE.value
            next_power_state = "off"
        else:
            if cfg.get("safe_shutdown_before_off") and board.status == BoardStatus.ONLINE.value and board.conn_type == ConnType.SSH.value:
                try:
                    await _try_ssh_soft_command(board, "poweroff")
                    logs.append("已先行发送 SSH sync 安全关机落盘，等待 4 秒后切断外部电源...")
                    await asyncio.sleep(4.0)
                except Exception:
                    logs.append("SSH 已无响应，直接执行外部硬件断电...")
            logs.append(await _set_hw_switch_state(db, cfg, False))
            board.status = BoardStatus.OFFLINE.value
            next_power_state = "off"

    elif action == "cycle":
        if drv == "ssh_soft":
            res = await _try_ssh_soft_command(board, "reboot")
            logs.append(f"未配置外部断电开关，已回退执行 SSH 软重启 ({res})")
            board.status = BoardStatus.OFFLINE.value
            next_power_state = "rebooting"
            expect_boot = True
        elif drv == "http_webhook" and str(cfg.get("cycle_url") or "").strip():
            res = await asyncio.to_thread(
                _call_http_switch,
                str(cfg.get("cycle_url")),
                str(cfg.get("http_method") or "POST"),
                str(cfg.get("auth_token") or ""),
                str(cfg.get("headers_json") or ""),
                "",
            )
            logs.append(f"已调用硬重启专用接口: {res}")
            board.status = BoardStatus.OFFLINE.value
            next_power_state = "rebooting"
            expect_boot = True
        elif wiring == "physical_button":
            # 长按强制关机 -> 间隔 2s -> 短按重新开机
            long_ms = int(cfg.get("pulse_long_ms") or 4500)
            short_ms = int(cfg.get("pulse_short_ms") or 300)
            logs.append(await _pulse_physical_button(db, cfg, long_ms, is_long=True))
            await asyncio.sleep(2.0)
            logs.append(await _pulse_physical_button(db, cfg, short_ms, is_long=False))
            board.status = BoardStatus.OFFLINE.value
            next_power_state = "rebooting"
            expect_boot = True
        else:
            delay_s = max(1.0, min(20.0, float(cfg.get("cycle_delay_sec") or 3.5)))
            logs.append(await _set_hw_switch_state(db, cfg, False))
            logs.append(f"断电放电等待 {delay_s:.1f}s...")
            await asyncio.sleep(delay_s)
            logs.append(await _set_hw_switch_state(db, cfg, True))
            board.status = BoardStatus.OFFLINE.value
            next_power_state = "rebooting"
            expect_boot = True
    else:
        raise ValueError(f"不支持的电源操作动作: {action}")

    # 持久化最新电源动作状态，并清除熔断标记以便上电后自动恢复在线
    raw_saved = dict(hw.get("power_control") or {})
    raw_saved["last_power_state"] = next_power_state
    raw_saved["last_action"] = action
    raw_saved["last_action_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    hw["power_control"] = raw_saved
    if expect_boot:
        hw.pop("retry_halted", None)
        hw["last_error"] = "已下发开机/重启指令，正在等待系统引导与 SSH 就绪..."
    board.hw_info = json.dumps(hw, ensure_ascii=False)
    await db.commit()
    await db.refresh(board)

    return {
        "ok": True,
        "action": action,
        "driver": drv,
        "power_state": next_power_state,
        "expect_boot": expect_boot,
        "message": " | ".join(logs),
    }
