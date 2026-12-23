"""AI 只读分析子用户 (ai_analyst) 专用 REST 接口与全局悬浮 AI 助手对话路由"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_agent.agent import ai_agent
from app.api.auth import require_permission
from app.api.llm import get_active_llm_spec
from app.db.database import get_db
from app.models.user import User
from app.services.ai_analyst_service import (
    build_readonly_tool_handlers,
    get_ai_subuser_capabilities_manifest,
    query_boards_readonly_snapshot,
    query_c_program_library_analysis,
    query_contention_runs_analysis,
    query_multiboard_pipeline_analysis,
    query_run_pmu_and_rounds_detail,
    query_ui_operation_guide,
    query_worst_search_and_batch_summary,
    run_local_readonly_fallback_analysis,
)

router = APIRouter(prefix="/api/ai-analyst", tags=["AI 只读分析子用户接口"])


class AiAnalystChatRequest(BaseModel):
    message: str
    board_id: int | None = None
    current_route: str = ""
    llm_config_id: int | None = None


@router.get("/capabilities")
async def get_capabilities(
    user: User = Depends(require_permission("ai:analyze")),
):
    """获取 AI 只读子用户的权限层级、安全边界、REST 只读接口列表与 Function Calling Schema"""
    manifest = get_ai_subuser_capabilities_manifest()
    manifest["caller_is_ai_subuser"] = bool(getattr(user, "_is_ai_subuser", False))
    return manifest


@router.get("/ui-guide")
async def get_ui_guide(
    route_hint: str = Query(default="/contention"),
    _user: User = Depends(require_permission("ai:analyze")),
):
    """只读查询指定页面或功能模块的按钮位置、配置建议与操作步骤"""
    return query_ui_operation_guide(route_hint)


@router.get("/boards-overview")
async def get_boards_overview(
    board_id: int | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("ai:analyze")),
):
    """只读查询已纳管开发板的硬件拓扑、缓存遥测（温度/调频/LoadAvg）与预约锁定状态"""
    return await query_boards_readonly_snapshot(db, board_id)


@router.get("/contention-runs")
async def get_contention_runs(
    board_id: int | None = Query(default=None),
    limit: int = Query(default=8, ge=1, le=20),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("ai:analyze")),
):
    """只读查询多核干扰实测统计列表"""
    return await query_contention_runs_analysis(db, board_id, limit)


@router.get("/contention-runs/{run_id}")
async def get_contention_run_detail(
    run_id: int,
    board_id: int | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("ai:analyze")),
):
    """只读查询单次实测的逐轮耗时与 PMU 性能计数器详情（run_id=0 自动取最新含 PMU 的记录）"""
    return await query_run_pmu_and_rounds_detail(db, run_id=run_id, board_id=board_id)


@router.get("/worst-search-and-batch")
async def get_worst_search_and_batch(
    board_id: int | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("ai:analyze")),
):
    """只读查询『最坏干扰搜索 (AutoTune)』Top 候选与『批量干扰测试』矩阵峰值"""
    return await query_worst_search_and_batch_summary(db, board_id)


@router.get("/program-library")
async def get_program_library_analysis(
    board_id: int | None = Query(default=None),
    keyword: str = Query(default=""),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("ai:analyze")),
):
    """只读查询受测 C 程序库共享硬件资源标签与目标板卡适配性预检状态"""
    return await query_c_program_library_analysis(db, user, board_id, keyword)


@router.get("/multiboard-scenarios")
async def get_multiboard_scenarios_analysis(
    scenario_key: str = Query(default=""),
    _user: User = Depends(require_permission("ai:analyze")),
):
    """只读查询多板协同流水线拓扑、预算与双模式配置指南"""
    return query_multiboard_pipeline_analysis(scenario_key)


@router.get("/chat/history")
async def get_analyst_chat_history(
    board_id: int = Query(default=0),
    user: User = Depends(require_permission("ai:analyze")),
):
    session_id = f"readonly_copilot_u{user.id}_b{board_id or 0}"
    return {"messages": ai_agent.get_display_messages(session_id)}


@router.delete("/chat/history")
async def clear_analyst_chat_history(
    board_id: int = Query(default=0),
    user: User = Depends(require_permission("ai:analyze")),
):
    session_id = f"readonly_copilot_u{user.id}_b{board_id or 0}"
    ai_agent.clear_conversation(session_id)
    return {"success": True}


@router.post("/chat")
async def chat_with_readonly_ai_analyst(
    body: AiAnalystChatRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("ai:analyze")),
):
    """
    与只读 AI 助手交互（严格运行在 ai_analyst 只读子用户权限边界内）：
    - 若已配置大模型 (Gemini / DeepSeek / Qwen / Ollama / OpenAI / Claude)，仅注入 7 个纯只读分析工具，零执行/零写库权限；
    - 若尚未配置外部大模型密钥，自动启用内置本地只读分析与按钮导引引擎即时应答。
    """
    msg = (body.message or "").strip()
    if not msg:
        raise HTTPException(status_code=400, detail="提问内容不能为空")

    session_id = f"readonly_copilot_u{user.id}_b{body.board_id or 0}"
    guide_bundle = query_ui_operation_guide(body.current_route)
    suggested_buttons = list((guide_bundle["current_page"].get("key_buttons") or [])[:4])

    active_spec = await get_active_llm_spec(db, body.llm_config_id)
    if active_spec is None:
        reply, local_btns = await run_local_readonly_fallback_analysis(
            db=db,
            user=user,
            message=msg,
            board_id=body.board_id,
            current_route=body.current_route,
        )
        ai_agent._record_display_turn(session_id, msg, reply, "内置只读分析引擎 (ai_analyst)")
        return {
            "reply": reply,
            "model_used": "内置只读分析引擎 (ai_analyst)",
            "permission_role": "ai_analyst",
            "readonly_enforced": True,
            "suggested_buttons": local_btns,
        }

    # 注入当前所在界面上下文提示，让大模型同时结合当前页按钮与只读工具回答
    contextual_msg = (
        f"[当前用户所在界面路由: {body.current_route or '/contention'} · 当前页面: {guide_bundle['current_page']['page_title']} · "
        f"目标板卡ID: {body.board_id or '默认'}]\n用户问题: {msg}"
    )
    readonly_handlers = build_readonly_tool_handlers(
        db=db,
        user=user,
        default_board_id=body.board_id,
        current_route=body.current_route,
    )
    reply = await ai_agent.chat(
        session_id=session_id,
        user_message=contextual_msg,
        tool_handlers=readonly_handlers,
        spec=active_spec,
    )
    # 将展示日志中的 user 消息修正为干净的原始提问（不含内部路由前缀）
    logs = ai_agent._display_logs.get(session_id)
    if logs and len(logs) >= 2 and logs[-2].get("role") == "user":
        logs[-2]["content"] = msg

    return {
        "reply": reply,
        "model_used": active_spec.display_name or active_spec.model_name,
        "permission_role": "ai_analyst",
        "readonly_enforced": True,
        "suggested_buttons": suggested_buttons,
    }
