"""AI Agent 统一调度器 — 支持动态切换 OpenAI 兼容接口 (DeepSeek/Qwen/GPT/Ollama)、Gemini 与 Anthropic"""
from __future__ import annotations

from typing import Any, Callable

from app.config import settings
from app.ai_agent.providers import (
    LLMRuntimeSpec,
    run_openai_compatible_chat,
    run_gemini_chat,
    run_anthropic_chat,
)


def resolve_env_fallback_spec() -> LLMRuntimeSpec | None:
    """当数据库尚未录入任何模型配置时，尝试从环境变量 (.env) 自动回退识别"""
    if settings.LLM_PROVIDER and settings.LLM_MODEL:
        return LLMRuntimeSpec(
            provider_type=settings.LLM_PROVIDER,
            model_name=settings.LLM_MODEL,
            api_key=settings.LLM_API_KEY,
            base_url=settings.LLM_BASE_URL,
            display_name=f"环境变量 ({settings.LLM_MODEL})",
        )
    if settings.GEMINI_API_KEY:
        return LLMRuntimeSpec(
            provider_type="gemini",
            model_name="gemini-4-hydrogen",
            api_key=settings.GEMINI_API_KEY,
            base_url="https://generativelanguage.googleapis.com/v1beta",
            display_name="Gemini 4 (.env)",
        )
    if settings.OPENAI_API_KEY:
        return LLMRuntimeSpec(
            provider_type="openai_compatible",
            model_name="gpt-4o",
            api_key=settings.OPENAI_API_KEY,
            base_url=settings.OPENAI_BASE_URL or "https://api.openai.com/v1",
            display_name="OpenAI (.env)",
        )
    if settings.ANTHROPIC_API_KEY and settings.ANTHROPIC_API_KEY != "your-key-here":
        return LLMRuntimeSpec(
            provider_type="anthropic",
            model_name="claude-sonnet-4-20250514",
            api_key=settings.ANTHROPIC_API_KEY,
            base_url="https://api.anthropic.com",
            display_name="Anthropic (.env)",
        )
    return None


class AIAgent:
    """多模型 AI Agent 主调度器（会话按 user_board 隔离，支持中途自由切换不同大模型）"""

    MAX_TOOL_ROUNDS = 5

    def __init__(self):
        self._conversations: dict[str, list[dict[str, Any]]] = {}
        self._display_logs: dict[str, list[dict[str, Any]]] = {}

    def get_display_messages(self, session_id: str) -> list[dict[str, Any]]:
        """获取指定用户+板卡会话的完整前端展示消息记录"""
        return list(self._display_logs.get(session_id, []))

    def _record_display_turn(self, session_id: str, user_msg: str, assistant_msg: str, model_tag: str | None) -> None:
        logs = list(self._display_logs.get(session_id, []))
        logs.append({"role": "user", "content": user_msg})
        entry: dict[str, Any] = {"role": "assistant", "content": assistant_msg}
        if model_tag:
            entry["model"] = model_tag
        logs.append(entry)
        self._display_logs[session_id] = logs[-40:]

    async def chat(
        self,
        session_id: str,
        user_message: str,
        tool_handlers: dict[str, Callable[..., Any]] | None = None,
        spec: LLMRuntimeSpec | None = None,
    ) -> str:
        """使用指定或默认的大模型配置完成对话与多轮工具闭环"""
        active_spec = spec or resolve_env_fallback_spec()
        if not active_spec:
            no_cfg_msg = (
                "尚未配置可用的大模型。请点击右上角「⚙️ 模型设置」，"
                "选择 Google Gemini / DeepSeek / 通义千问 / OpenAI / 本地 Ollama 等任一模型填入 API Key 后即可对话。"
            )
            self._record_display_turn(session_id, user_message, no_cfg_msg, None)
            return no_cfg_msg

        handlers = tool_handlers or {}
        history = list(self._conversations.get(session_id, []))
        ptype = active_spec.provider_type.lower()
        model_label = active_spec.display_name or active_spec.model_name

        try:
            if ptype in ("openai", "openai_compatible"):
                reply, new_hist = await run_openai_compatible_chat(
                    active_spec,
                    history,
                    user_message,
                    handlers,
                    max_rounds=self.MAX_TOOL_ROUNDS,
                )
            elif ptype == "gemini":
                reply, new_hist = await run_gemini_chat(
                    active_spec,
                    history,
                    user_message,
                    handlers,
                    max_rounds=self.MAX_TOOL_ROUNDS,
                )
            elif ptype == "anthropic":
                reply, new_hist = await run_anthropic_chat(
                    active_spec,
                    history,
                    user_message,
                    handlers,
                    max_rounds=self.MAX_TOOL_ROUNDS,
                )
            else:
                err_reply = f"错误: 不支持的模型协议类型 '{active_spec.provider_type}'"
                self._record_display_turn(session_id, user_message, err_reply, model_label)
                return err_reply

            self._conversations[session_id] = new_hist
            self._record_display_turn(session_id, user_message, reply, model_label)
            return reply
        except Exception as exc:
            fail_reply = f"❌ 模型调用失败 ({model_label}): {exc}"
            self._record_display_turn(session_id, user_message, fail_reply, model_label)
            return fail_reply

    def clear_conversation(self, session_id: str) -> None:
        self._conversations.pop(session_id, None)
        self._display_logs.pop(session_id, None)


# 全局单例
ai_agent = AIAgent()
