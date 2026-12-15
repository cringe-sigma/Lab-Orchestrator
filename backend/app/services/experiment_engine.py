"""实验执行引擎（支持服务端后台异步长耗时运行、实时步骤状态落库、中途取消与排他锁自动保护）"""
from __future__ import annotations

import asyncio
import json
import shlex
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import async_session_factory
from app.models.experiment import Experiment
from app.models.board import Board, BoardStatus
from app.models.user import User
from app.models.audit_log import record_audit_log
from app.services.board_manager import board_manager
from app.services.board_discovery import parse_hw_info_json
from app.services.scheduler import utc_now_naive, verify_board_exclusive_access

# 正在后台运行的实验协程注册表: {experiment_id: asyncio.Task}
_running_exp_tasks: dict[int, asyncio.Task] = {}


def is_experiment_running(experiment_id: int) -> bool:
    t = _running_exp_tasks.get(experiment_id)
    return t is not None and not t.done()


async def cancel_running_experiment(experiment_id: int) -> bool:
    """取消正在后台运行的实验任务并等待其完成清理"""
    t = _running_exp_tasks.get(experiment_id)
    if t is None or t.done():
        return False
    t.cancel()
    try:
        await asyncio.wait_for(asyncio.shield(t), timeout=4.0)
    except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
        pass
    return True


async def _release_lock_in_fresh_session(board_id: int, user_id: int, auto_locked: bool) -> None:
    if not auto_locked:
        return
    try:
        async with async_session_factory() as clean_db:
            board = await clean_db.get(Board, board_id)
            if board and board.locked_by == user_id:
                board.locked_by = None
                board.locked_at = None
                if board.status == BoardStatus.BUSY.value:
                    board.status = BoardStatus.ONLINE.value
                hw = parse_hw_info_json(board.hw_info)
                hw["polling_paused_for_lock"] = False
                board.hw_info = json.dumps(hw, ensure_ascii=False)
                await clean_db.commit()
    except Exception:
        pass


class ExperimentEngine:
    """顺序执行实验步骤序列（支持同步单步执行与后台异步全程执行）"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def _acquire_auto_lock(self, board: Board, user: User) -> bool:
        """若板卡尚未上锁，为本次实验执行自动加排他锁，并暂停后台 SSH 遥测轮询"""
        await verify_board_exclusive_access(self.db, board, user, require_booking=True)
        if board.locked_by is None:
            board.locked_by = user.id
            board.locked_at = utc_now_naive()
            if board.status == BoardStatus.ONLINE.value:
                board.status = BoardStatus.BUSY.value
            hw = parse_hw_info_json(board.hw_info)
            hw["polling_paused_for_lock"] = True
            board.hw_info = json.dumps(hw, ensure_ascii=False)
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
            hw = parse_hw_info_json(board.hw_info)
            hw["polling_paused_for_lock"] = False
            board.hw_info = json.dumps(hw, ensure_ascii=False)
            await self.db.commit()

    @staticmethod
    async def _execute_single_action(
        board: Board,
        action: str,
        params: dict,
        allow_dangerous: bool = False,
    ) -> tuple[bool, str]:
        """将步骤动作分发到统一连接管理器（默认支持单步最长 600s = 10 分钟长实验）"""
        step_timeout = max(5, min(3600, int(params.get("timeout", 600))))

        if action in ("exec_command", ""):
            cmd = str(params.get("command", "")).strip()
            if not cmd:
                return False, "错误: 步骤缺少 command 参数"
            out = await board_manager.exec_on_board(board, cmd, timeout=step_timeout)
            ok = not out.startswith("错误:")
            return ok, out

        if action in ("compile", "compile_source"):
            src = shlex.quote(str(params.get("source_path", ".")))
            build_cmd = str(params.get("build_command") or params.get("command") or "make")
            out = await board_manager.exec_on_board(board, f"cd {src} && {build_cmd}", timeout=step_timeout)
            ok = not out.startswith("错误:")
            return ok, out

        if action == "read_log":
            fpath = shlex.quote(str(params.get("file_path", "")))
            out = await board_manager.exec_on_board(board, f"cat {fpath}", timeout=60)
            ok = not out.startswith("错误:")
            return ok, out

        if action == "check_board_status":
            st, reason = await board_manager.check_health_detail(board)
            board.status = st.value
            if reason:
                return False, f"错误: 板卡 {board.name} 连通性检查失败 — {reason}"
            return True, f"板子 {board.name} 当前状态: {st.value}"

        if action == "wait":
            sec = min(300, max(1, int(params.get("seconds") or params.get("command") or 1)))
            await asyncio.sleep(sec)
            return True, f"已等待 {sec} 秒"

        if action == "flash_firmware":
            if not allow_dangerous:
                return False, "高危操作未获二次确认：必须输入 '我确认执行' 才能烧录固件"
            fw = shlex.quote(str(params.get("firmware_path", "")))
            tool = shlex.quote(str(params.get("tool", "stm32flash")))
            out = await board_manager.exec_on_board(
                board,
                f"echo '[Confirmed Flash]' && which {tool} && ls -l {fw}",
                timeout=step_timeout,
            )
            return (not out.startswith("错误:")), out

        if params.get("command"):
            out = await board_manager.exec_on_board(board, str(params["command"]), timeout=step_timeout)
            return (not out.startswith("错误:")), out

        return False, f"不支持的步骤动作类型: {action}"

    async def start_background(
        self,
        experiment_id: int,
        user: User,
        allow_dangerous: bool = False,
    ) -> Experiment:
        """非阻塞启动后台实验：前置校验排他锁与预约（不满足立即报错），通过后交由后台协程推进并逐步骤落库"""
        if is_experiment_running(experiment_id):
            raise HTTPException(status_code=409, detail="该实验当前已在运行中，请勿重复启动")

        exp = await self.db.get(Experiment, experiment_id)
        if not exp:
            raise HTTPException(status_code=404, detail="实验不存在")

        try:
            steps = json.loads(exp.steps or "[]")
        except ValueError:
            steps = []
        if not steps:
            raise HTTPException(status_code=400, detail="实验步骤为空，请先添加步骤")

        board = await self.db.get(Board, exp.board_id)
        if not board or not board.is_active:
            raise HTTPException(status_code=404, detail="目标板子不存在或已停用")

        # 前置检查排他锁与预约权限，失败立即抛 HTTP 403/409
        auto_locked = await self._acquire_auto_lock(board, user)

        # 重置步骤状态并标记实验进入 running
        for idx, s in enumerate(steps):
            s["step"] = s.get("step") or (idx + 1)
            s["status"] = "pending"
            s["result"] = ""
        exp.steps = json.dumps(steps, ensure_ascii=False)
        exp.started_at = utc_now_naive()
        exp.completed_at = None
        exp.status = "running"
        exp.log = ""
        exp.result_summary = f"准备就绪，共 {len(steps)} 个步骤..."
        await self.db.commit()
        await self.db.refresh(exp)

        board_id = board.id
        board_name = board.name
        user_id = user.id
        username = user.username

        async def _runner() -> None:
            try:
                async with async_session_factory() as bg_db:
                    bg_exp = await bg_db.get(Experiment, experiment_id)
                    bg_board = await bg_db.get(Board, board_id)
                    if not bg_exp or not bg_board:
                        return

                    cur_steps = json.loads(bg_exp.steps or "[]")
                    total = len(cur_steps)

                    for idx in range(total):
                        step_obj = cur_steps[idx]
                        action = str(step_obj.get("action", "exec_command"))
                        params = step_obj.get("params") or {}

                        step_obj["status"] = "running"
                        cur_steps[idx] = step_obj
                        bg_exp.steps = json.dumps(cur_steps, ensure_ascii=False)
                        bg_exp.result_summary = f"正在执行步骤 {idx + 1}/{total}: {step_obj.get('note') or action}"
                        await bg_db.commit()

                        ok, output = await ExperimentEngine._execute_single_action(
                            bg_board,
                            action,
                            params,
                            allow_dangerous=allow_dangerous,
                        )

                        step_obj["status"] = "done" if ok else "failed"
                        step_obj["result"] = output
                        cur_steps[idx] = step_obj
                        bg_exp.steps = json.dumps(cur_steps, ensure_ascii=False)
                        bg_exp.log = (bg_exp.log or "") + f"[Step {idx + 1}/{total} | {action}] {'OK' if ok else 'FAIL'}\n{output}\n"

                        await record_audit_log(
                            bg_db,
                            user_id,
                            username,
                            "experiment:step",
                            board_id=board_id,
                            board_name=board_name,
                            details=f"exp_id={experiment_id} step={idx + 1}/{total} action={action} ok={ok}",
                        )

                        if not ok:
                            bg_exp.status = "failed"
                            bg_exp.completed_at = utc_now_naive()
                            first_line = (output.strip().splitlines() or ["步骤执行失败"])[0][:140]
                            bg_exp.result_summary = f"步骤 {idx + 1}/{total} 失败 — {first_line}"
                            await bg_db.commit()
                            break

                        if idx == total - 1:
                            bg_exp.status = "completed"
                            bg_exp.completed_at = utc_now_naive()
                            bg_exp.result_summary = f"全部 {total} 个步骤执行完成"
                        await bg_db.commit()

                    await record_audit_log(
                        bg_db,
                        user_id,
                        username,
                        "experiment:run",
                        board_id=board_id,
                        board_name=board_name,
                        details=f"后台完成实验 #{experiment_id} '{bg_exp.name}' status={bg_exp.status}",
                    )
            except asyncio.CancelledError:
                await board_manager.disconnect(board_id)
                async with async_session_factory() as cancel_db:
                    c_exp = await cancel_db.get(Experiment, experiment_id)
                    if c_exp:
                        c_steps = json.loads(c_exp.steps or "[]")
                        for s in c_steps:
                            if s.get("status") == "running":
                                s["status"] = "failed"
                                s["result"] = (s.get("result") or "") + "\n[已由用户手动停止]"
                        c_exp.steps = json.dumps(c_steps, ensure_ascii=False)
                        c_exp.status = "failed"
                        c_exp.completed_at = utc_now_naive()
                        c_exp.result_summary = "已由用户手动停止运行"
                        c_exp.log = (c_exp.log or "") + "[STOPPED] 用户手动中止了该实验执行\n"
                        await cancel_db.commit()
                raise
            except Exception as exc:
                async with async_session_factory() as err_db:
                    e_exp = await err_db.get(Experiment, experiment_id)
                    if e_exp:
                        e_exp.status = "failed"
                        e_exp.completed_at = utc_now_naive()
                        e_exp.result_summary = f"后台运行异常: {exc}"
                        await err_db.commit()
            finally:
                _running_exp_tasks.pop(experiment_id, None)
                await _release_lock_in_fresh_session(board_id, user_id, auto_locked)

        _running_exp_tasks[experiment_id] = asyncio.create_task(_runner())
        return exp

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
        """兼容旧调用的同步顺序执行"""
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
