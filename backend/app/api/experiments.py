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
from app.services.experiment_engine import (
    ExperimentEngine,
    is_experiment_running,
    cancel_running_experiment,
)
from app.services.board_manager import board_manager as bm
from app.services.scheduler import (
    utc_now_naive,
    format_utc_iso,
    verify_board_exclusive_access,
)
from app.ai_agent.agent import ai_agent
from app.api.llm import get_active_llm_spec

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
    llm_config_id: int | None = None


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


@router.post("/{exp_id}/start", response_model=ExperimentResponse)
async def start_experiment_async(
    exp_id: int,
    payload: ExperimentRunPayload = ExperimentRunPayload(),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:run")),
):
    """非阻塞启动后台实验（前置校验高危确认、板卡排他锁与预约，避免前端长任务 60s HTTP 超时）"""
    exp = await db.get(Experiment, exp_id)
    if not exp:
        raise HTTPException(status_code=404, detail="实验不存在")
    if exp.user_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail="仅实验创建者或管理员可触发运行")

    allow_dangerous = _check_dangerous_confirmation(exp, payload.confirm_text)

    engine = ExperimentEngine(db)
    started = await engine.start_background(exp_id, user=user, allow_dangerous=allow_dangerous)
    return _exp_to_response(started)


@router.post("/{exp_id}/stop", response_model=ExperimentResponse)
async def stop_experiment_async(
    exp_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:run")),
):
    """手动中止正在后台运行的实验并释放临时排他锁"""
    exp = await db.get(Experiment, exp_id)
    if not exp:
        raise HTTPException(status_code=404, detail="实验不存在")
    if exp.user_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail="仅实验创建者或管理员可停止运行")

    cancelled = await cancel_running_experiment(exp_id)
    await db.refresh(exp)
    if not cancelled and exp.status == "running":
        exp.status = "failed"
        exp.completed_at = utc_now_naive()
        exp.result_summary = "已手动重置卡住的运行状态"
        await db.commit()
        await db.refresh(exp)

    await record_audit_log(
        db,
        user.id,
        user.username,
        "experiment:stop",
        board_id=exp.board_id,
        details=f"手动停止实验 #{exp.id} '{exp.name}'",
    )
    return _exp_to_response(exp)


@router.delete("/{exp_id}")
async def delete_experiment(
    exp_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("experiments:create")),
):
    """删除实验记录（运行中的实验需先停止）"""
    exp = await db.get(Experiment, exp_id)
    if not exp:
        raise HTTPException(status_code=404, detail="实验不存在")
    if exp.user_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail="仅实验创建者或管理员可删除")
    if is_experiment_running(exp_id):
        raise HTTPException(status_code=409, detail="实验正在运行中，请先点击停止再删除")

    exp_name = exp.name
    board_id = exp.board_id
    await db.delete(exp)
    await db.commit()

    await record_audit_log(
        db,
        user.id,
        user.username,
        "experiment:delete",
        board_id=board_id,
        details=f"删除实验 #{exp_id} '{exp_name}'",
    )
    return {"success": True}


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


@router.get("/ai-chat/{board_id}")
async def get_ai_chat_history(
    board_id: int,
    user: User = Depends(require_permission("ai:chat")),
):
    """获取当前用户在指定板卡上的 AI 历史对话消息（切换页面后自动恢复显示）"""
    session_id = f"user_{user.id}_board_{board_id}"
    return {"messages": ai_agent.get_display_messages(session_id)}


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
    user: User = Depends(require_permission("ai:analyze")),
):
    """与 AI 助手对话（严格运行在 ai_analyst 只读分析子用户权限下：仅开放只读数据分析与界面操作指引，严禁执行任何板端命令或写库操作）"""
    from app.services.ai_analyst_service import (
        build_readonly_tool_handlers,
        run_local_readonly_fallback_analysis,
    )

    message = data.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="消息内容不能为空")

    session_id = f"user_{user.id}_board_{board_id}"
    active_spec = await get_active_llm_spec(db, data.llm_config_id)
    if active_spec is None:
        reply, _ = await run_local_readonly_fallback_analysis(
            db=db,
            user=user,
            message=message,
            board_id=board_id,
            current_route="/ai-agent",
        )
        ai_agent._record_display_turn(session_id, message, reply, "内置只读分析引擎 (ai_analyst)")
        return {
            "reply": reply,
            "model_used": "内置只读分析引擎 (ai_analyst)",
            "permission_role": "ai_analyst",
            "readonly_enforced": True,
        }

    readonly_handlers = build_readonly_tool_handlers(
        db=db,
        user=user,
        default_board_id=board_id,
        current_route="/ai-agent",
    )
    reply = await ai_agent.chat(
        session_id,
        message,
        tool_handlers=readonly_handlers,
        spec=active_spec,
    )
    return {
        "reply": reply,
        "model_used": (active_spec.display_name or active_spec.model_name) if active_spec else None,
        "permission_role": "ai_analyst",
        "readonly_enforced": True,
    }
