"""多模型协议统一驱动层 — 支持 OpenAI 兼容接口 (DeepSeek/Qwen/GPT/Ollama/vLLM)、Google Gemini 4 Interactions API 与 Anthropic Claude
核心设计原则：零盲目重试（retries=0）、快速超时失败、精准提取并返回 API 或板卡失败根因。
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable
import httpx
from anthropic import AsyncAnthropic, APIStatusError, APIConnectionError, APITimeoutError

from app.config import settings
from app.ai_agent.prompts import SYSTEM_PROMPT
from app.ai_agent.tools import TOOLS

GEMINI_API_REVISION = "2026-05-20"


@dataclass
class LLMRuntimeSpec:
    """单次对话所使用的模型运行时配置"""
    provider_type: str   # "openai_compatible" | "gemini" | "anthropic"
    model_name: str
    api_key: str = ""
    base_url: str = ""
    display_name: str = ""


# 内置常用大模型厂商一键预设模板（供前端下拉快速填充）
PROVIDER_PRESETS: list[dict[str, str]] = [
    {
        "key": "gemini",
        "label": "Google Gemini API (Google AI Studio)",
        "provider_type": "gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "default_model": "gemini-4-hydrogen",
        "placeholder_models": "gemini-4-hydrogen, gemini-4-neon, gemini-4-argon, gemini-4-carbon, gemini-3.5-flash-lite",
    },
    {
        "key": "deepseek",
        "label": "DeepSeek (深度求索)",
        "provider_type": "openai_compatible",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "placeholder_models": "deepseek-chat, deepseek-reasoner",
    },
    {
        "key": "qwen",
        "label": "通义千问 Qwen (阿里云百炼)",
        "provider_type": "openai_compatible",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_model": "qwen-plus",
        "placeholder_models": "qwen-plus, qwen-max, qwen-coder-plus",
    },
    {
        "key": "siliconflow",
        "label": "硅基流动 SiliconFlow",
        "provider_type": "openai_compatible",
        "base_url": "https://api.siliconflow.cn/v1",
        "default_model": "Qwen/Qwen2.5-72B-Instruct",
        "placeholder_models": "Qwen/Qwen2.5-72B-Instruct, deepseek-ai/DeepSeek-V3",
    },
    {
        "key": "openai",
        "label": "OpenAI / 通用兼容网关",
        "provider_type": "openai_compatible",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o",
        "placeholder_models": "gpt-4o, gpt-4o-mini",
    },
    {
        "key": "ollama",
        "label": "本地 Ollama / vLLM (免 Key)",
        "provider_type": "openai_compatible",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_model": "qwen2.5:14b",
        "placeholder_models": "qwen2.5:14b, llama3.1:8b, deepseek-r1:14b",
    },
    {
        "key": "anthropic",
        "label": "Anthropic Claude",
        "provider_type": "anthropic",
        "base_url": "https://api.anthropic.com",
        "default_model": "claude-sonnet-4-20250514",
        "placeholder_models": "claude-sonnet-4-20250514, claude-3-7-sonnet-latest",
    },
]


def _is_local_or_lan_url(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if not host or host in ("localhost", "127.0.0.1", "::1"):
        return True
    return host.startswith(("192.168.", "10.", "172.16.", "172.17.", "172.18.", "172.19.", "172.2", "172.30.", "172.31."))


def _resolve_outbound_proxy(target_url: str) -> str | None:
    """为外部云端 API 自动识别代理（优先 LLM_PROXY，其次环境变量，最后读取操作系统级代理）；本地/局域网直连"""
    if _is_local_or_lan_url(target_url):
        return None
    if settings.LLM_PROXY.strip():
        return settings.LLM_PROXY.strip()
    for env_key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        val = os.environ.get(env_key, "").strip()
        if val:
            return val
    sys_proxies = urllib.request.getproxies()
    proxy = (sys_proxies.get("https") or sys_proxies.get("http") or "").strip()
    if proxy:
        if "://" not in proxy:
            proxy = f"http://{proxy}"
        return proxy
    return None


def _build_failfast_http_client(target_url: str, connect_timeout: float = 8.0, read_timeout: float = 45.0) -> httpx.AsyncClient:
    """构建严格禁用底层自动重试 (retries=0) 的异步 HTTP 客户端"""
    proxy_url = _resolve_outbound_proxy(target_url)
    transport = httpx.AsyncHTTPTransport(retries=0, proxy=proxy_url)
    timeout = httpx.Timeout(read_timeout, connect=connect_timeout)
    return httpx.AsyncClient(
        transport=transport,
        timeout=timeout,
        trust_env=False,  # 已由 _resolve_outbound_proxy 精确处理，防止局域网地址误走代理
    )


def _extract_api_error_detail(resp: httpx.Response) -> str:
    """从各大厂商 HTTP 错误响应中提取清晰可读的错误原因"""
    raw_text = resp.text.strip()
    msg = ""
    code_label = ""
    try:
        body = resp.json()
        if isinstance(body, list) and body and isinstance(body[0], dict):
            body = body[0]
        if isinstance(body, dict):
            err_obj = body.get("error")
            if isinstance(err_obj, dict):
                msg = str(err_obj.get("message") or err_obj.get("detail") or "")
                st = err_obj.get("status") or err_obj.get("type") or err_obj.get("code")
                if st:
                    code_label = f" [{st}]"
            elif isinstance(err_obj, str):
                msg = err_obj
            elif body.get("detail"):
                msg = str(body["detail"])
            elif body.get("message"):
                msg = str(body["message"])
    except Exception:
        pass

    detail = (msg or raw_text[:320] or "无详细响应体").strip()
    sc = resp.status_code
    if sc == 400:
        return f"请求参数或 API Key 格式无效 (HTTP 400{code_label}): {detail}"
    if sc in (401, 403):
        return f"API Key 认证失败或当前账号无该模型权限 (HTTP {sc}{code_label}): {detail}"
    if sc == 404:
        return f"模型 ID 或接口路径不存在 (HTTP 404{code_label}，请核对模型名称与 Base URL): {detail}"
    if sc == 429:
        return f"API 配额不足或触发频率限制 (HTTP 429{code_label}，已停止且未重试): {detail}"
    if sc >= 500:
        return f"模型服务端内部错误 (HTTP {sc}{code_label}，未重试): {detail}"
    return f"HTTP {sc}{code_label}: {detail}"


def _format_network_exc(exc: BaseException, endpoint: str) -> str:
    """格式化网络连接层异常，立即指出超时/拒绝/代理原因"""
    host = urllib.parse.urlparse(endpoint).hostname or endpoint
    overseas_hint = (
        "（访问海外 API 需确保本机系统代理或 .env 中 LLM_PROXY 可连通）"
        if any(d in host for d in ("googleapis.com", "openai.com", "anthropic.com"))
        else ""
    )
    if isinstance(exc, httpx.ConnectTimeout):
        return f"连接模型 API 超时 ({host}): 网络无法建立连接{overseas_hint}"
    if isinstance(exc, httpx.ReadTimeout):
        return f"等待模型推理响应超时 ({host}): 超过读取时限，已终止请求"
    if isinstance(exc, httpx.ConnectError):
        return f"无法连接到模型接口 ({host}): {exc}{overseas_hint}"
    return f"网络请求异常 ({host}): {type(exc).__name__}: {exc}"


def to_openai_tools() -> list[dict[str, Any]]:
    """将统一 TOOLS 定义转换为 OpenAI Function Calling 格式"""
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["input_schema"],
            },
        }
        for t in TOOLS
    ]


def _clean_schema_for_gemini(schema: dict[str, Any]) -> dict[str, Any]:
    """清理 Gemini Interactions Function JSON Schema，确保字段类型严格兼容"""
    result: dict[str, Any] = {}
    for k, v in schema.items():
        if k in ("type", "description", "required", "enum"):
            result[k] = v
        elif k == "properties" and isinstance(v, dict):
            props = {}
            for pk, pv in v.items():
                if isinstance(pv, dict):
                    cleaned_prop = _clean_schema_for_gemini(pv)
                    if cleaned_prop.get("type") == "object" and not cleaned_prop.get("properties"):
                        props[pk] = {"type": "object", "description": pv.get("description", "")}
                    else:
                        props[pk] = cleaned_prop
            result["properties"] = props
        elif k == "items" and isinstance(v, dict):
            result["items"] = _clean_schema_for_gemini(v)
    return result


def to_gemini_interactions_tools() -> list[dict[str, Any]]:
    """将统一 TOOLS 定义转换为 Google Gemini Interactions API (`type: function`) 格式"""
    tools_list: list[dict[str, Any]] = []
    for t in TOOLS:
        schema = _clean_schema_for_gemini(t["input_schema"])
        decl: dict[str, Any] = {
            "type": "function",
            "name": t["name"],
            "description": t["description"],
        }
        if schema.get("properties"):
            decl["parameters"] = schema
        tools_list.append(decl)
    return tools_list


async def execute_tool_handler(
    tool_name: str,
    params: dict[str, Any],
    handlers: dict[str, Callable[..., Any]],
) -> tuple[dict[str, Any], str]:
    """统一执行工具处理函数，同时返回原始字典与 JSON 字符串"""
    handler = handlers.get(tool_name)
    if not handler:
        err = {"error": f"未知工具 {tool_name}"}
        return err, json.dumps(err, ensure_ascii=False)
    try:
        res = await handler(**(params or {}))
        if not isinstance(res, dict):
            res = {"result": res}
        return res, json.dumps(res, ensure_ascii=False, default=str)
    except Exception as exc:
        err = {"error": f"工具执行异常: {exc}", "abort_retry": True}
        return err, json.dumps(err, ensure_ascii=False)


# ================================================================
#  1. OpenAI 兼容协议多轮对话 + Function Calling 驱动（零重试）
# ================================================================


async def run_openai_compatible_chat(
    spec: LLMRuntimeSpec,
    history: list[dict[str, Any]],
    user_message: str,
    handlers: dict[str, Callable[..., Any]],
    max_rounds: int = 5,
    connect_timeout: float = 8.0,
    read_timeout: float = 45.0,
) -> tuple[str, list[dict[str, Any]]]:
    base = (spec.base_url or "https://api.openai.com/v1").rstrip("/")
    endpoint = base if base.endswith("/chat/completions") else f"{base}/chat/completions"

    headers: dict[str, str] = {"Content-Type": "application/json"}
    if spec.api_key:
        headers["Authorization"] = f"Bearer {spec.api_key}"

    api_messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    for m in history:
        if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str):
            api_messages.append({"role": m["role"], "content": m["content"]})
    api_messages.append({"role": "user", "content": user_message})

    oai_tools = to_openai_tools()
    executed_logs: list[str] = []
    final_reply = ""

    async with _build_failfast_http_client(endpoint, connect_timeout=connect_timeout, read_timeout=read_timeout) as client:
        for _ in range(max_rounds):
            payload: dict[str, Any] = {
                "model": spec.model_name,
                "messages": api_messages,
            }
            if handlers:
                payload["tools"] = oai_tools
                payload["tool_choice"] = "auto"

            try:
                resp = await client.post(endpoint, headers=headers, json=payload)
            except httpx.HTTPError as exc:
                raise RuntimeError(_format_network_exc(exc, endpoint)) from exc

            if resp.status_code >= 400:
                raise RuntimeError(_extract_api_error_detail(resp))

            data = resp.json()
            choice = (data.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            tool_calls = msg.get("tool_calls") or []
            content_text = msg.get("content") or ""

            assistant_entry: dict[str, Any] = {"role": "assistant", "content": content_text}
            if tool_calls:
                assistant_entry["tool_calls"] = tool_calls
            if "reasoning_content" in msg and msg["reasoning_content"]:
                assistant_entry["reasoning_content"] = msg["reasoning_content"]
            api_messages.append(assistant_entry)

            if not tool_calls:
                final_reply = content_text
                break

            aborted_reason = ""
            for tc in tool_calls:
                fn = tc.get("function") or {}
                fn_name = fn.get("name", "")
                raw_args = fn.get("arguments") or "{}"
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except ValueError:
                    parsed_args = {}
                res_dict, result_str = await execute_tool_handler(fn_name, parsed_args, handlers)
                executed_logs.append(f"[工具 {fn_name}] → {result_str[:300]}")
                if res_dict.get("abort_retry"):
                    aborted_reason = str(res_dict.get("error") or result_str)
                    break
                api_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.get("id", fn_name),
                        "content": result_str,
                    }
                )

            if aborted_reason:
                final_reply = f"❌ 板卡操作失败（已立即停止，不重复重试）：\n{aborted_reason}"
                break

    new_history = list(history) + [
        {"role": "user", "content": user_message},
        {"role": "assistant", "content": final_reply or "（工具调用已完成）"},
    ]
    if executed_logs:
        combined = "\n".join(executed_logs) + "\n\n" + (final_reply or "")
        return combined.strip(), new_history[-20:]
    return (final_reply or "（模型未返回文本内容）").strip(), new_history[-20:]


# ================================================================
#  2. Google Gemini 4 Interactions API 协议多轮对话 + Function Calling 驱动（零重试）
# ================================================================


def _resolve_gemini_interactions_endpoint(raw_base: str) -> str:
    base = (raw_base or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
    if base.endswith("/interactions"):
        return base
    # 兼容用户填写根域名或 /v1 /v1beta
    if base.endswith("/v1"):
        base = base[:-3] + "/v1beta"
    elif not base.endswith("/v1beta"):
        base = f"{base}/v1beta"
    return f"{base}/interactions"


async def run_gemini_chat(
    spec: LLMRuntimeSpec,
    history: list[dict[str, Any]],
    user_message: str,
    handlers: dict[str, Callable[..., Any]],
    max_rounds: int = 5,
    connect_timeout: float = 8.0,
    read_timeout: float = 45.0,
) -> tuple[str, list[dict[str, Any]]]:
    if not spec.api_key:
        raise RuntimeError(
            "Google Gemini API 需要填写 API Key（可用当前 Google 账号在 https://aistudio.google.com/apikey 一键生成）"
        )

    endpoint = _resolve_gemini_interactions_endpoint(spec.base_url)
    model_id = (spec.model_name or "gemini-4-hydrogen").strip()
    if model_id.startswith("models/"):
        model_id = model_id[len("models/"):]

    steps: list[dict[str, Any]] = []
    for m in history:
        text_val = m.get("content")
        if not isinstance(text_val, str) or not text_val:
            continue
        if m.get("role") == "assistant":
            steps.append({"type": "model_output", "content": [{"type": "text", "text": text_val}]})
        elif m.get("role") == "user":
            steps.append({"type": "user_input", "content": [{"type": "text", "text": text_val}]})
    steps.append({"type": "user_input", "content": [{"type": "text", "text": user_message}]})

    gemini_tools = to_gemini_interactions_tools()
    executed_logs: list[str] = []
    final_reply = ""

    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": spec.api_key,
        "Api-Revision": GEMINI_API_REVISION,
    }

    async with _build_failfast_http_client(endpoint, connect_timeout=connect_timeout, read_timeout=read_timeout) as client:
        for _ in range(max_rounds):
            payload: dict[str, Any] = {
                "model": model_id,
                "system_instruction": SYSTEM_PROMPT,
                "input": user_message if len(steps) == 1 else steps,
                "store": False,
            }
            if handlers:
                payload["tools"] = gemini_tools

            try:
                resp = await client.post(endpoint, headers=headers, json=payload)
            except httpx.HTTPError as exc:
                raise RuntimeError(_format_network_exc(exc, endpoint)) from exc

            if resp.status_code >= 400:
                raise RuntimeError(_extract_api_error_detail(resp))

            data = resp.json()
            if data.get("status") == "failed" or data.get("error"):
                err_info = data.get("error") or data
                raise RuntimeError(f"Gemini Interaction 执行失败: {json.dumps(err_info, ensure_ascii=False)[:320]}")

            resp_steps: list[dict[str, Any]] = data.get("steps") or []
            if not resp_steps and data.get("output_text"):
                final_reply = str(data["output_text"]).strip()
                break
            if not resp_steps:
                raise RuntimeError(f"Gemini 未返回有效 steps 结果: {json.dumps(data, ensure_ascii=False)[:300]}")

            # 区分服务端返回完整 timeline 还是仅当前模型新增步骤，只解析最后一次客户端输入之后的新模型步骤
            last_client_idx = -1
            for idx, st in enumerate(resp_steps):
                if st.get("type") in ("user_input", "function_result"):
                    last_client_idx = idx

            if last_client_idx >= 0:
                model_turn_steps = resp_steps[last_client_idx + 1 :]
                steps = list(resp_steps)
            else:
                model_turn_steps = list(resp_steps)
                steps.extend(model_turn_steps)

            fn_calls = [st for st in model_turn_steps if st.get("type") == "function_call"]

            text_chunks: list[str] = []
            for st in model_turn_steps:
                if st.get("type") == "model_output":
                    if st.get("error"):
                        raise RuntimeError(f"Gemini 模型输出错误: {st['error']}")
                    for part in st.get("content") or []:
                        if isinstance(part, dict) and part.get("type") == "text" and part.get("text"):
                            text_chunks.append(str(part["text"]))

            if not fn_calls:
                final_reply = "\n".join(text_chunks).strip() or str(data.get("output_text") or "").strip()
                break

            aborted_reason = ""
            for fc in fn_calls:
                fn_name = str(fc.get("name") or "")
                call_id = str(fc.get("id") or fn_name)
                raw_args = fc.get("arguments") or {}
                if isinstance(raw_args, str):
                    try:
                        fn_args = json.loads(raw_args)
                    except ValueError:
                        fn_args = {}
                elif isinstance(raw_args, dict):
                    fn_args = raw_args
                else:
                    fn_args = {}

                res_dict, res_str = await execute_tool_handler(fn_name, fn_args, handlers)
                executed_logs.append(f"[工具 {fn_name}] → {res_str[:300]}")
                if res_dict.get("abort_retry"):
                    aborted_reason = str(res_dict.get("error") or res_str)
                    break

                result_step: dict[str, Any] = {
                    "type": "function_result",
                    "call_id": call_id,
                    "name": fn_name,
                    "result": res_str,
                }
                if "error" in res_dict:
                    result_step["is_error"] = True
                steps.append(result_step)

            if aborted_reason:
                final_reply = f"❌ 板卡操作失败（已立即停止，不重复重试）：\n{aborted_reason}"
                break

    new_history = list(history) + [
        {"role": "user", "content": user_message},
        {"role": "assistant", "content": final_reply or "（工具调用已完成）"},
    ]
    if executed_logs:
        return ("\n".join(executed_logs) + "\n\n" + (final_reply or "")).strip(), new_history[-20:]
    return (final_reply or "（Gemini 未返回文本内容）").strip(), new_history[-20:]


# ================================================================
#  3. Anthropic Claude 协议多轮对话 + Tool Use 驱动（零重试 max_retries=0）
# ================================================================


async def run_anthropic_chat(
    spec: LLMRuntimeSpec,
    history: list[dict[str, Any]],
    user_message: str,
    handlers: dict[str, Callable[..., Any]],
    max_rounds: int = 5,
    connect_timeout: float = 8.0,
    read_timeout: float = 45.0,
) -> tuple[str, list[dict[str, Any]]]:
    if not spec.api_key:
        raise RuntimeError("Anthropic API 需要配置有效的 API Key")

    base_target = (spec.base_url or "https://api.anthropic.com").rstrip("/")
    http_client = _build_failfast_http_client(base_target, connect_timeout=connect_timeout, read_timeout=read_timeout)

    client_kwargs: dict[str, Any] = {
        "api_key": spec.api_key,
        "max_retries": 0,  # 显式禁用 SDK 默认的 2 次指数退避重试，遇到异常立即报错
        "http_client": http_client,
    }
    if base_target != "https://api.anthropic.com":
        client_kwargs["base_url"] = base_target

    working_msgs: list[dict[str, Any]] = [
        {"role": m["role"], "content": m["content"]}
        for m in history
        if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)
    ]
    working_msgs.append({"role": "user", "content": user_message})

    executed_logs: list[str] = []
    final_texts: list[str] = []

    async with http_client:
        client = AsyncAnthropic(**client_kwargs)
        for _ in range(max_rounds):
            create_kwargs: dict[str, Any] = {
                "model": spec.model_name or "claude-sonnet-4-20250514",
                "max_tokens": 4096,
                "system": SYSTEM_PROMPT,
                "messages": working_msgs,
            }
            if handlers:
                create_kwargs["tools"] = TOOLS

            try:
                response = await client.messages.create(**create_kwargs)
            except APITimeoutError as exc:
                raise RuntimeError(_format_network_exc(httpx.ConnectTimeout(str(exc)), base_target)) from exc
            except APIConnectionError as exc:
                raise RuntimeError(_format_network_exc(httpx.ConnectError(str(exc)), base_target)) from exc
            except APIStatusError as exc:
                raise RuntimeError(f"Anthropic API 返回 HTTP {exc.status_code}: {exc.message}") from exc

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

            tool_result_blocks: list[dict[str, Any]] = []
            aborted_reason = ""
            for tu in tool_uses:
                res_dict, res_str = await execute_tool_handler(tu.name, tu.input, handlers)
                executed_logs.append(f"[工具 {tu.name}] → {res_str[:300]}")
                if res_dict.get("abort_retry"):
                    aborted_reason = str(res_dict.get("error") or res_str)
                    break
                tool_result_blocks.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": tu.id,
                        "content": res_str,
                    }
                )

            if aborted_reason:
                final_texts = [f"❌ 板卡操作失败（已立即停止，不重复重试）：\n{aborted_reason}"]
                break

            working_msgs.append({"role": "user", "content": tool_result_blocks})
            final_texts = []

    final_reply = "\n".join(final_texts).strip()
    new_history = list(history) + [
        {"role": "user", "content": user_message},
        {"role": "assistant", "content": final_reply or "（工具调用已完成）"},
    ]
    if executed_logs:
        return ("\n".join(executed_logs) + "\n\n" + final_reply).strip(), new_history[-20:]
    return (final_reply or "（Claude 未返回文本内容）").strip(), new_history[-20:]
