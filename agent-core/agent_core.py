"""Agent Core — AI Agent 核心逻辑与安全校验器，与后端解耦的可复用层"""
from __future__ import annotations

from typing import Any
from dataclasses import dataclass, field


@dataclass
class ExperimentStep:
    """实验单步定义"""
    step: int
    action: str  # exec_command / compile / flash_firmware / read_log / check_board_status / wait
    params: dict[str, Any] = field(default_factory=dict)
    note: str = ""
    expected_result: str = ""
    timeout: int = 60


@dataclass
class ExperimentPlan:
    """实验计划"""
    name: str
    board_id: int
    description: str = ""
    steps: list[ExperimentStep] = field(default_factory=list)
    risk_level: str = "low"  # low / medium / high

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "board_id": self.board_id,
            "description": self.description,
            "steps": [
                {"step": s.step, "action": s.action, "params": s.params, "note": s.note}
                for s in self.steps
            ],
            "risk_level": self.risk_level,
        }


class ExperimentValidator:
    """实验计划校验器 — 在执行前检查安全性"""

    DANGEROUS_ACTIONS = {
        "flash_firmware",
        "dd",
        "reboot",
        "poweroff",
        "shutdown",
        "halt",
        "format",
        "mkfs",
        "rm -rf",
    }
    READ_ONLY_COMMANDS = {
        "cat", "ls", "ps", "echo", "gcc", "make", "gdb",
        "top", "free", "df", "dmesg", "ifconfig", "ping -c",
        "uname", "lscpu", "lsof",
    }

    @classmethod
    def detect_dangerous_raw_steps(cls, steps: list[dict[str, Any]]) -> list[str]:
        """校验原始步骤字典列表，返回命中的高危操作警告列表"""
        warnings: list[str] = []
        for idx, step in enumerate(steps):
            step_no = step.get("step", idx + 1)
            action = str(step.get("action", "")).strip()
            params = step.get("params") or {}
            cmd = str(params.get("command", "") or params.get("build_command", "")).lower()

            if action in cls.DANGEROUS_ACTIONS:
                warnings.append(f"步骤 {step_no}: 包含高危动作 '{action}'")

            for kw in cls.DANGEROUS_ACTIONS:
                if kw in cmd:
                    warnings.append(f"步骤 {step_no}: 命令包含高危指令 '{kw}'")
        return warnings

    @classmethod
    def is_command_dangerous(cls, command: str) -> str | None:
        """检查单条命令是否包含高危关键词，命中则返回该关键词"""
        lower_cmd = command.lower()
        for kw in cls.DANGEROUS_ACTIONS:
            if kw in lower_cmd:
                return kw
        return None

    @classmethod
    def validate(cls, plan: ExperimentPlan) -> list[str]:
        """校验实验计划，返回警告列表"""
        raw_steps = [
            {"step": s.step, "action": s.action, "params": s.params}
            for s in plan.steps
        ]
        warnings = cls.detect_dangerous_raw_steps(raw_steps)

        for step in plan.steps:
            if step.timeout > 300:
                warnings.append(f"步骤 {step.step}: 超时时间设为 {step.timeout} 秒，请确认实验不会卡死")

        if plan.risk_level == "high" and len(plan.steps) > 10:
            warnings.append("高风险实验步骤超过 10 步，建议拆分为多个子实验")

        return warnings


class ExecutionResult:
    """执行结果封装"""
    def __init__(self, success: bool, output: str, step_index: int, error: str = ""):
        self.success = success
        self.output = output
        self.step_index = step_index
        self.error = error

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "output": self.output,
            "step_index": self.step_index,
            "error": self.error,
        }
