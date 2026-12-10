"""实验执行引擎（执行期间自动维持板卡硬排他锁、支持多连接类型与审计日志）"""
from __future__ import annotations

import asyncio
import json
import shlex
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.experiment import Experiment
from app.models.board import Board, BoardStatus
from app.models.user import User
from app.models.audit_log import record_audit_log
from app.services.board_manager import board_manager
from app.services.scheduler import utc_now_naive, verify_board_exclusive_access


class ExperimentEngine:
    """顺序执行实验步骤序列"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def _acquire_auto_lock(self, board: Board, user: User) -> bool:
        """若板卡尚未上锁，为本次实验执行自动加排他锁，返回是否由本引擎加锁"""
        await verify_board_exclusive_access(self.db, board, user, require_booking=True)
        if board.locked_by is None:
            board.locked_by = user.id
            board.locked_at = utc_now_naive()
            if board.status == BoardStatus.ONLINE.value:
                board.status = BoardStatus.BUSY.value
            await self.db.commit()
            return True
        return False

    async def _release_auto_lock(self, board_id: int, user_id: int, auto_locked: bool) -> None:
        if not auto_locked:
            return
        board = await self.db.get(Board, board_id)
        if board and board.locked_by == user_id:
            board.locked_by = None
            board.locked_at = None
            if board.status == BoardStatus.BUSY.value:
                board.status = BoardStatus.ONLINE.value
            await self.db.commit()

    async def _execute_single_action(
        self,
        board: Board,
        action: str,
        params: dict,
        allow_dangerous: bool = False,
    ) -> tuple[bool, str]:
        """将步骤动作分发到统一连接管理器"""
        if action in ("exec_command", ""):
            cmd = str(params.get("command", "")).strip()
            if not cmd:
                return False, "错误: 步骤缺少 command 参数"
            out = await board_manager.exec_on_board(board, cmd)
            ok = not out.startswith("错误:")
            return ok, out

        if action in ("compile", "compile_source"):
            src = shlex.quote(str(params.get("source_path", ".")))
            build_cmd = str(params.get("build_command") or params.get("command") or "make")
            out = await board_manager.exec_on_board(board, f"cd {src} && {build_cmd}")
            ok = not out.startswith("错误:")
            return ok, out

        if action == "read_log":
            fpath = shlex.quote(str(params.get("file_path", "")))
            out = await board_manager.exec_on_board(board, f"cat {fpath}")
            ok = not out.startswith("错误:")
            return ok, out

        if action == "check_board_status":
            st = await board_manager.check_health(board)
            board.status = st.value
            return True, f"板子 {board.name} 当前状态: {st.value}"

        if action == "wait":
            sec = min(60, max(1, int(params.get("seconds", 1))))
            await asyncio.sleep(sec)
            return True, f"已等待 {sec} 秒"

        if action == "flash_firmware":
            if not allow_dangerous:
                return False, "高危操作未获二次确认：必须输入 '我确认执行' 才能烧录固件"
            fw = shlex.quote(str(params.get("firmware_path", "")))
            tool = shlex.quote(str(params.get("tool", "stm32flash")))
            out = await board_manager.exec_on_board(board, f"echo '[Confirmed Flash]' && which {tool} && ls -l {fw}")
            return (not out.startswith("错误:")), out

        # 兜底：若有 command 字段则按命令执行
        if params.get("command"):
            out = await board_manager.exec_on_board(board, str(params["command"]))
            return (not out.startswith("错误:")), out

        return False, f"不支持的步骤动作类型: {action}"

    async def run_step(
        self,
        experiment_id: int,
        step_index: int,
        user: User,
        allow_dangerous: bool = False,
        manage_lock: bool = True,
    ) -> dict:
        """执行单步实验"""
        exp = await self.db.get(Experiment, experiment_id)
        if not exp:
            return {"success": False, "error": "实验不存在"}

        steps = json.loads(exp.steps or "[]")
        if not steps:
            return {"success": False, "error": "该实验尚未配置任何执行步骤"}
        if step_index < 0 or step_index >= len(steps):
            return {"success": False, "error": "步骤索引超出范围"}

        board = await self.db.get(Board, exp.board_id)
        if not board or not board.is_active:
            return {"success": False, "error": "目标板子不存在或已停用"}

        auto_locked = False
        if manage_lock:
            auto_locked = await self._acquire_auto_lock(board, user)

        try:
            step = steps[step_index]
            action = str(step.get("action", "exec_command"))
            params = step.get("params") or {}

            exp.started_at = exp.started_at or utc_now_naive()
            exp.status = "running"

            ok, output = await self._execute_single_action(
                board,
                action,
                params,
                allow_dangerous=allow_dangerous,
            )

            step["result"] = output
            step["status"] = "done" if ok else "failed"
            steps[step_index] = step
            exp.steps = json.dumps(steps, ensure_ascii=False)

            log_entry = f"[Step {step_index + 1} | {action}] {'OK' if ok else 'FAIL'}\n{output}\n"
            exp.log = (exp.log or "") + log_entry

            if not ok:
                exp.status = "failed"
                exp.completed_at = utc_now_naive()
                exp.result_summary = f"步骤 {step_index + 1} 执行失败"
            elif step_index == len(steps) - 1:
                exp.status = "completed"
                exp.completed_at = utc_now_naive()
                exp.result_summary = f"全部 {len(steps)} 个步骤执行完成"

            await self.db.commit()

            await record_audit_log(
                self.db,
                user.id,
                user.username,
                "experiment:step",
                board_id=board.id,
                board_name=board.name,
                details=f"exp_id={exp.id} ({exp.name}) step={step_index + 1}/{len(steps)} action={action} ok={ok}",
            )

            return {"success": ok, "step": step, "output": output}
        finally:
            if manage_lock:
                await self._release_auto_lock(board.id, user.id, auto_locked)

    async def run_all(
        self,
        experiment_id: int,
        user: User,
        allow_dangerous: bool = False,
    ) -> list[dict]:
        """顺序执行实验所有步骤（全程维持同一把板卡排他锁，防止中途被插入命令）"""
        exp = await self.db.get(Experiment, experiment_id)
        if not exp:
            return [{"success": False, "error": "实验不存在"}]

        steps = json.loads(exp.steps or "[]")
        if not steps:
            return [{"success": False, "error": "实验步骤为空，请先添加步骤或选择模板"}]

        board = await self.db.get(Board, exp.board_id)
        if not board or not board.is_active:
            return [{"success": False, "error": "目标板子不存在或已停用"}]

        auto_locked = await self._acquire_auto_lock(board, user)
        results: list[dict] = []
        try:
            exp.started_at = utc_now_naive()
            exp.completed_at = None
            exp.status = "running"
            exp.log = ""
            await self.db.commit()

            for idx in range(len(steps)):
                res = await self.run_step(
                    experiment_id,
                    idx,
                    user=user,
                    allow_dangerous=allow_dangerous,
                    manage_lock=False,
                )
                results.append(res)
                if not res.get("success"):
                    break

            await record_audit_log(
                self.db,
                user.id,
                user.username,
                "experiment:run",
                board_id=board.id,
                board_name=board.name,
                details=f"运行实验 #{exp.id} '{exp.name}'，共执行 {len(results)}/{len(steps)} 步",
            )
            return results
        finally:
            await self._release_auto_lock(board.id, user.id, auto_locked)
