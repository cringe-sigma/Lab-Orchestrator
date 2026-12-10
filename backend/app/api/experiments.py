"""实验管理、内置模板、高危操作双重确认与 AI 对话 API"""
from __future__ import annotations

import json
import os
import shlex
import sys
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.models.experiment import Experiment
from app.models.board import Board
from app.models.user import User
from app.models.audit_log import record_audit_log
from app.api.auth import require_permission
from app.services.experiment_engine import ExperimentEngine
from app.services.board_manager import board_manager as bm
from app.services.scheduler import (
    utc_now_naive,
    format_utc_iso,
    verify_board_exclusive_access,
)
from app.ai_agent.agent import ai_agent

# 引入解耦的 agent-core 模块（安全校验器 + 预置实验模板）
_AGENT_CORE_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "agent-core")
)
if _AGENT_CORE_DIR not in sys.path and os.path.isdir(_AGENT_CORE_DIR):
    sys.path.insert(0, _AGENT_CORE_DIR)

from agent_core import ExperimentValidator  # type: ignore  # noqa: E402
from experiment_planner import get_template_catalog  # type: ignore  # noqa: E402

router = APIRouter(prefix="/api/experiments", tags=["实验管理"])

CONFIRM_PHRASE = "我确认执行"


class StepSchema(BaseModel):
    step: int
    action: str = "exec_command"
    params: dict[str, Any] = Field(default_factory=dict)
    note: str = ""


class ExperimentCreate(BaseModel):
    board_id: int
    name: str
    description: str = ""
    steps: list[StepSchema] = Field(default_factory=list)
    is_ai_driven: bool = False


class ExperimentRunPayload(BaseModel):
    confirm_text: str = ""


class AIChatPayload(BaseModel):
    message: str


class ExperimentResponse(BaseModel):
    id: int
    user_id: int
    board_id: int
    name: str
    description: str
    steps: str
    status: str
    result_summary: str
    result_data: str
    log: str
    has_dangerous_steps: bool = False
    dangerous_warnings: list[str] = Field(default_factory=list)
    is_ai_driven: bool
    created_at: str
    started_at: str | None
    completed_at: str | None


def _exp_to_response(exp: Experiment) -> ExperimentResponse:
    try:
        raw_steps = json.loads(exp.steps or "[]")
    except ValueError:
        raw_steps = []
    warnings = ExperimentValidator.detect_dangerous_raw_steps(raw_steps)

    return ExperimentResponse(
        id=exp.id,
        user_id=exp.user_id,
        board_id=exp.board_id,
        name=exp.name,
        description=exp.description or "",
        steps=exp.steps or "[]",
        status=exp.status,
        result_summary=exp.result_summary or "",
        result_data=exp.result_data or "",
        log=exp.log or "",
        has_dangerous_steps=len(warnings) > 0,
        dangerous_warnings=warnings,
        is_ai_driven=bool(exp.is_ai_driven),
        created_at=format_utc_iso(exp.created_at) or "",
        started_at=format_utc_iso(exp.started_at),
        completed_at=format_utc_iso(exp.completed_at),
    )


@router.get("/templates")
async def list_experiment_templates(
    board_id: int = Query(default=1),
    user: User = Depends(require_permission("experiments:read")),
):
    """获取预置实验模板库（含多核环境预检、缓存层次探测、网络延迟等）"""
    return {"templates": get_template_catalog(board_id)}


@router.get("/", response_model=list[ExperimentResponse])
async def list_experiments(
    all_team: bool = Query(default=True),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    """获取实验列表（小团队默认可查看团队实验记录，也可过滤个人）"""
    stmt = select(Experiment).order_by(Experiment.created_at.desc())
    if not all_team and user.role != "admin":
        stmt = stmt.where(Experiment.user_id == user.id)
    result = await db.execute(stmt)
    return [_exp_to_response(e) for e in result.scalars().all()]


@router.post("/", response_model=ExperimentResponse)
async def create_experiment(
    data: ExperimentCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:create")),
):
    """创建新实验"""
    board = await db.get(Board, data.board_id)
    if not board or not board.is_active:
        raise HTTPException(status_code=404, detail="目标板子不存在或已停用")
    if not data.name.strip():
        raise HTTPException(status_code=400, detail="实验名称不能为空")

    raw_steps = [s.model_dump() for s in data.steps]
    exp = Experiment(
        user_id=user.id,
        board_id=data.board_id,
        name=data.name.strip(),
        description=data.description,
        steps=json.dumps(raw_steps, ensure_ascii=False),
        status="pending",
        is_ai_driven=1 if data.is_ai_driven else 0,
        created_at=utc_now_naive(),
    )
    db.add(exp)
    await db.commit()
    await db.refresh(exp)

    await record_audit_log(
        db,
        user.id,
        user.username,
        "experiment:create",
        board_id=board.id,
        board_name=board.name,
        details=f"创建实验 #{exp.id} '{exp.name}' ({len(raw_steps)} 步)",
    )
    return _exp_to_response(exp)


@router.get("/{exp_id}", response_model=ExperimentResponse)
async def get_experiment(
    exp_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:read")),
):
    exp = await db.get(Experiment, exp_id)
    if not exp:
        raise HTTPException(status_code=404, detail="实验不存在")
    return _exp_to_response(exp)


def _check_dangerous_confirmation(exp: Experiment, confirm_text: str) -> bool:
    """高危操作双重确认校验（满足 CLAUDE.md 第 2 条红线）"""
    try:
        raw_steps = json.loads(exp.steps or "[]")
    except ValueError:
        raw_steps = []
    warnings = ExperimentValidator.detect_dangerous_raw_steps(raw_steps)
    if warnings and confirm_text.strip() != CONFIRM_PHRASE:
        joined = "；".join(warnings)
        raise HTTPException(
            status_code=428,
            detail=f"检测到高危操作（{joined}）。请核对步骤计划并在确认框输入 '{CONFIRM_PHRASE}' 后再继续。",
        )
    return len(warnings) > 0


@router.post("/{exp_id}/run")
async def run_experiment(
    exp_id: int,
    payload: ExperimentRunPayload = ExperimentRunPayload(),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:run")),
):
    """执行实验所有步骤（自动校验高危二次确认与板卡排他锁）"""
    exp = await db.get(Experiment, exp_id)
    if not exp:
        raise HTTPException(status_code=404, detail="实验不存在")
    if exp.user_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail="仅实验创建者或管理员可触发运行")

    allow_dangerous = _check_dangerous_confirmation(exp, payload.confirm_text)

    engine = ExperimentEngine(db)
    results = await engine.run_all(exp_id, user=user, allow_dangerous=allow_dangerous)
    return {"results": results}


@router.post("/{exp_id}/step/{step_index}")
async def run_step(
    exp_id: int,
    step_index: int,
    payload: ExperimentRunPayload = ExperimentRunPayload(),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:run")),
):
    """执行单步"""
    exp = await db.get(Experiment, exp_id)
    if not exp:
        raise HTTPException(status_code=404, detail="实验不存在")
    if exp.user_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail="仅实验创建者或管理员可触发运行")

    allow_dangerous = _check_dangerous_confirmation(exp, payload.confirm_text)

    engine = ExperimentEngine(db)
    return await engine.run_step(exp_id, step_index, user=user, allow_dangerous=allow_dangerous)


@router.delete("/ai-chat/{board_id}")
async def clear_ai_chat(
    board_id: int,
    user: User = Depends(require_permission("ai:chat")),
):
    """清空当前用户在指定板卡上的 AI 对话上下文"""
    session_id = f"user_{user.id}_board_{board_id}"
    ai_agent.clear_conversation(session_id)
    return {"success": True}


@router.post("/ai-chat/{board_id}")
async def ai_chat(
    board_id: int,
    data: AIChatPayload,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("ai:chat")),
):
    """与 AI Agent 对话（请求级独立工具上下文，强制执行排他锁、高危拦截与操作审计）"""
    message = data.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="消息内容不能为空")

    session_id = f"user_{user.id}_board_{board_id}"

    async def _guard_board(target_board_id: int) -> Board:
        board = await db.get(Board, target_board_id)
        if not board or not board.is_active:
            raise ValueError(f"板子 #{target_board_id} 不存在或已停用")
        await verify_board_exclusive_access(db, board, user, require_booking=True)
        return board

    async def handle_exec_command(board_id: int, command: str) -> dict:
        hit = ExperimentValidator.is_command_dangerous(command)
        if hit:
            return {
                "warning": "高危命令已被后端安全层拦截",
                "detail": f"检测到高危关键词 '{hit}'。请改用 create_experiment_plan 创建实验计划并交由用户在界面输入 '{CONFIRM_PHRASE}' 确认后执行。",
            }
        try:
            board = await _guard_board(board_id)
        except (HTTPException, ValueError) as exc:
            err_msg = exc.detail if isinstance(exc, HTTPException) else str(exc)
            return {"error": err_msg}

        output = await bm.exec_on_board(board, command)
        await record_audit_log(
            db,
            user.id,
            user.username,
            "ai:exec_command",
            board_id=board.id,
            board_name=board.name,
            details=f"cmd: {command}",
        )
        return {"output": output}

    async def handle_list_boards() -> dict:
        result = await db.execute(select(Board).where(Board.is_active == True))
        boards = result.scalars().all()
        return {
            "boards": [
                {"id": b.id, "name": b.name, "status": b.status, "locked_by": b.locked_by}
                for b in boards
            ]
        }

    async def handle_check_board_status(board_id: int) -> dict:
        board = await db.get(Board, board_id)
        if not board or not board.is_active:
            return {"error": "板子不存在"}
        st = await bm.check_health(board)
        board.status = st.value
        await db.commit()
        return {"id": board.id, "name": board.name, "status": board.status, "locked_by": board.locked_by}

    async def handle_create_experiment_plan(
        board_id: int,
        name: str,
        steps: list,
        description: str = "",
    ) -> dict:
        board = await db.get(Board, board_id)
        if not board or not board.is_active:
            return {"error": "板子不存在"}
        warnings = ExperimentValidator.detect_dangerous_raw_steps(steps)
        exp = Experiment(
            user_id=user.id,
            board_id=board_id,
            name=name,
            description=description,
            steps=json.dumps(steps, ensure_ascii=False),
            status="pending",
            is_ai_driven=1,
            created_at=utc_now_naive(),
        )
        db.add(exp)
        await db.commit()
        await db.refresh(exp)

        await record_audit_log(
            db,
            user.id,
            user.username,
            "ai:create_plan",
            board_id=board.id,
            board_name=board.name,
            details=f"AI 创建实验计划 #{exp.id} '{name}' ({len(steps)} 步)",
        )
        return {
            "experiment_id": exp.id,
            "name": name,
            "step_count": len(steps),
            "dangerous_warnings": warnings,
            "status": "待用户在实验页面确认执行" if warnings else "已创建待执行",
        }

    async def handle_compile_source(board_id: int, source_path: str, build_command: str) -> dict:
        hit = ExperimentValidator.is_command_dangerous(build_command)
        if hit:
            return {"error": f"编译指令包含高危关键词 '{hit}'，已阻止"}
        try:
            board = await _guard_board(board_id)
        except (HTTPException, ValueError) as exc:
            err_msg = exc.detail if isinstance(exc, HTTPException) else str(exc)
            return {"error": err_msg}

        safe_dir = shlex.quote(source_path)
        output = await bm.exec_on_board(board, f"cd {safe_dir} && {build_command}")
        await record_audit_log(
            db,
            user.id,
            user.username,
            "ai:compile_source",
            board_id=board.id,
            board_name=board.name,
            details=f"path={source_path} build={build_command}",
        )
        return {"output": output}

    async def handle_flash_firmware(board_id: int, firmware_path: str, tool: str = "") -> dict:
        return {
            "warning": "高危操作已阻止",
            "message": f"固件烧录属于高危操作，请先使用 create_experiment_plan 生成烧录计划，由用户在实验管理页手动输入 '{CONFIRM_PHRASE}' 确认后执行。",
        }

    async def handle_read_log(board_id: int, file_path: str) -> dict:
        try:
            board = await _guard_board(board_id)
        except (HTTPException, ValueError) as exc:
            err_msg = exc.detail if isinstance(exc, HTTPException) else str(exc)
            return {"error": err_msg}

        safe_file = shlex.quote(file_path)
        output = await bm.exec_on_board(board, f"cat {safe_file}")
        await record_audit_log(
            db,
            user.id,
            user.username,
            "ai:read_log",
            board_id=board.id,
            board_name=board.name,
            details=f"file={file_path}",
        )
        return {"content": output}

    async def handle_run_experiment_step(experiment_id: int, step_index: int) -> dict:
        exp = await db.get(Experiment, experiment_id)
        if not exp:
            return {"error": "实验不存在"}
        try:
            _check_dangerous_confirmation(exp, "")
        except HTTPException as exc:
            return {"error": exc.detail}
        engine = ExperimentEngine(db)
        return await engine.run_step(experiment_id, step_index, user=user, allow_dangerous=False)

    request_handlers = {
        "exec_command": handle_exec_command,
        "list_boards": handle_list_boards,
        "check_board_status": handle_check_board_status,
        "create_experiment_plan": handle_create_experiment_plan,
        "compile_source": handle_compile_source,
        "flash_firmware": handle_flash_firmware,
        "read_log": handle_read_log,
        "run_experiment_step": handle_run_experiment_step,
    }

    reply = await ai_agent.chat(session_id, message, tool_handlers=request_handlers)
    return {"reply": reply}
