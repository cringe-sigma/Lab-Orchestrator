"""AI Agent 调度器 — 对接 Anthropic Messages API（标准多轮 Tool-Use 闭环 & 无并发竞态）"""
from __future__ import annotations

import json
from typing import Any, Callable
from anthropic import AsyncAnthropic

from app.config import settings
from app.ai_agent.prompts import SYSTEM_PROMPT
from app.ai_agent.tools import TOOLS


class AIAgent:
    """AI Agent 主调度器（会话按 user_board 隔离，工具处理器按请求传入避免并发串号）"""

    MAX_TOOL_ROUNDS = 5

    def __init__(self):
        self._conversations: dict[str, list[dict[str, Any]]] = {}

    def _get_client(self) -> AsyncAnthropic | None:
        if not settings.ANTHROPIC_API_KEY or settings.ANTHROPIC_API_KEY == "your-key-here":
            return None
        return AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)

    async def chat(
        self,
        session_id: str,
        user_message: str,
        tool_handlers: dict[str, Callable[..., Any]] | None = None,
    ) -> str:
        """向 AI 发送消息并完成多轮工具调用闭环"""
        client = self._get_client()
        if not client:
            return "错误: Anthropic API 未配置，请在 backend/.env 中设置有效的 ANTHROPIC_API_KEY"

        handlers = tool_handlers or {}
        # 复制会话历史，仅在整轮对话成功后再落盘，防止网络异常留下未配对的 tool_use
        working_msgs = list(self._conversations.get(session_id, []))
        working_msgs.append({"role": "user", "content": user_message})

        executed_logs: list[str] = []
        final_texts: list[str] = []

        for _ in range(self.MAX_TOOL_ROUNDS):
            response = await client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=4096,
                system=SYSTEM_PROMPT,
                messages=working_msgs,
                tools=TOOLS,
            )

            assistant_blocks: list[dict[str, Any]] = []
            tool_uses: list[Any] = []

            for block in response.content:
                if block.type == "text":
                    if block.text:
                        final_texts.append(block.text)
                    assistant_blocks.append({"type": "text", "text": block.text})
                elif block.type == "tool_use":
                    tool_uses.append(block)
                    assistant_blocks.append(
                        {
                            "type": "tool_use",
                            "id": block.id,
                            "name": block.name,
                            "input": block.input,
                        }
                    )

            working_msgs.append({"role": "assistant", "content": assistant_blocks})

            if not tool_uses:
                break

            # 依次执行 Claude 请求的工具，并按 Anthropic 协议回传 tool_result
            tool_result_blocks: list[dict[str, Any]] = []
            for tu in tool_uses:
                result_str = await self._execute_tool(tu.name, tu.input, handlers)
                executed_logs.append(f"[工具 {tu.name}] → {result_str[:300]}")
                tool_result_blocks.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": tu.id,
                        "content": result_str,
                    }
                )

            working_msgs.append({"role": "user", "content": tool_result_blocks})
            # 清空前序过渡文本，保留最后一轮总结（若最后一轮无文本则合并）
            final_texts = []

        # 限制单会话保留最近 24 条消息防止上下文无限膨胀
        self._conversations[session_id] = working_msgs[-24:]

        reply_body = "\n".join(final_texts).strip()
        if executed_logs:
            trace = "\n".join(executed_logs)
            return f"{trace}\n\n{reply_body}".strip()
        return reply_body or "（AI 未返回文本内容）"

    async def _execute_tool(
        self,
        tool_name: str,
        params: dict[str, Any],
        handlers: dict[str, Callable[..., Any]],
    ) -> str:
        """执行 AI 请求的工具调用"""
        handler = handlers.get(tool_name)
        if not handler:
            return json.dumps({"error": f"未知工具 {tool_name}"}, ensure_ascii=False)
        try:
            result = await handler(**params)
            return json.dumps(result, ensure_ascii=False, default=str)
        except Exception as exc:
            return json.dumps({"error": f"工具执行失败: {exc}"}, ensure_ascii=False)

    def clear_conversation(self, session_id: str) -> None:
        self._conversations.pop(session_id, None)


# 全局单例
ai_agent = AIAgent()
