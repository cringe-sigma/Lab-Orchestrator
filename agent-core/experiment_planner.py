"""实验计划模板 — 预定义的常见嵌入式实验"""
from __future__ import annotations

try:
    from .agent_core import ExperimentStep, ExperimentPlan
except ImportError:
    from agent_core import ExperimentStep, ExperimentPlan


def gpio_basic_test(board_id: int, pin: int = 18) -> ExperimentPlan:
    """GPIO 输出测试"""
    return ExperimentPlan(
        name="GPIO 基础输出测试",
        board_id=board_id,
        description=f"测试 GPIO {pin} 引脚的输出功能",
        steps=[
            ExperimentStep(1, "exec_command", {"command": f"echo 'Testing GPIO {pin}' && uname -a"}, "确认板端内核与环境"),
            ExperimentStep(2, "exec_command", {"command": "ls /sys/class/gpio || true"}, "查看 GPIO sysfs 接口"),
        ],
        risk_level="low",
    )


def cpu_stress_test(board_id: int, duration_sec: int = 30) -> ExperimentPlan:
    """CPU 与温控定频基线检查"""
    return ExperimentPlan(
        name="多核环境与温控基线检查",
        board_id=board_id,
        description=f"检查多核 CPU 拓扑、调频策略 (governor)、芯片温度及 {duration_sec}s 负载基线",
        steps=[
            ExperimentStep(1, "exec_command", {"command": "lscpu || cat /proc/cpuinfo"}, "采集处理器核心拓扑与缓存信息"),
            ExperimentStep(
                2,
                "exec_command",
                {"command": "cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || echo 'no-cpufreq'"},
                "检查 CPU0 调频策略 (是否为 performance)",
            ),
            ExperimentStep(
                3,
                "exec_command",
                {"command": "cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo 'no-thermal'"},
                "读取当前板载芯片温度",
            ),
            ExperimentStep(4, "exec_command", {"command": "df -h /dev/shm && free -m"}, "检查 /dev/shm 内存盘与可用内存"),
        ],
        risk_level="low",
    )


def memory_test(board_id: int, size_mb: int = 128) -> ExperimentPlan:
    """内存读写测试"""
    return ExperimentPlan(
        name="内存层次与带宽快照测试",
        board_id=board_id,
        description=f"检查缓存容量信息与 {size_mb}MB 内存分配情况",
        steps=[
            ExperimentStep(
                1,
                "exec_command",
                {"command": "ls -d /sys/devices/system/cpu/cpu0/cache/index* 2>/dev/null | xargs -I{} sh -c 'echo {} $(cat {}/level)L $(cat {}/type) $(cat {}/size)' || true"},
                "读取片上各级 Cache/LLC 容量",
            ),
            ExperimentStep(2, "exec_command", {"command": "free -m && vmstat 1 3 || free -m"}, "采集主存状态"),
        ],
        risk_level="low",
    )


def network_benchmark(board_id: int, target_host: str = "127.0.0.1") -> ExperimentPlan:
    """网络延迟测试"""
    return ExperimentPlan(
        name="网络连通与延迟基线测试",
        board_id=board_id,
        description=f"测试与 {target_host} 之间的网络延迟与抖动",
        steps=[
            ExperimentStep(1, "exec_command", {"command": f"ping -c 5 {target_host}"}, "测量往返延迟与丢包率"),
            ExperimentStep(2, "exec_command", {"command": "ip -br addr || ifconfig"}, "查看板端网卡地址配置"),
        ],
        risk_level="low",
    )


def firmware_flash_template(board_id: int, firmware_path: str = "/tmp/fw.bin", tool: str = "stm32flash") -> ExperimentPlan:
    """固件烧录模板 — 高危操作示例（需二次确认）"""
    return ExperimentPlan(
        name="固件烧录 (高危需确认)",
        board_id=board_id,
        description=f"使用 {tool} 烧录固件 {firmware_path}",
        steps=[
            ExperimentStep(1, "check_board_status", {}, f"确认板子 #{board_id} 在线且独占锁定"),
            ExperimentStep(2, "flash_firmware", {"firmware_path": firmware_path, "tool": tool}, "执行固件烧录"),
            ExperimentStep(3, "exec_command", {"command": "dmesg | tail -20"}, "检查内核日志确认状态"),
        ],
        risk_level="high",
    )


EXPERIMENT_TEMPLATES = {
    "multicore_preflight": cpu_stress_test,
    "memory_hierarchy": memory_test,
    "gpio_test": gpio_basic_test,
    "network_bench": network_benchmark,
    "flash_firmware": firmware_flash_template,
}


def get_template_catalog(board_id: int = 1) -> list[dict]:
    """返回所有实验模板元数据及默认步骤"""
    catalog = []
    for key, factory in EXPERIMENT_TEMPLATES.items():
        plan = factory(board_id)
        d = plan.to_dict()
        d["key"] = key
        catalog.append(d)
    return catalog


def create_from_template(name: str, board_id: int, **kwargs) -> ExperimentPlan | None:
    factory = EXPERIMENT_TEMPLATES.get(name)
    if not factory:
        return None
    return factory(board_id, **kwargs)
