"""大模型提供商配置持久化模型（支持 OpenAI 兼容 / Gemini / Anthropic 多配置切换）"""
from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Boolean, DateTime
from app.db.database import Base


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class LLMProviderConfig(Base):
    __tablename__ = "llm_provider_configs"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)               # 显示名，如 "DeepSeek-V3" / "Gemini 2.5 Flash"
    provider_type = Column(String(30), nullable=False)       # "openai_compatible" | "gemini" | "anthropic"
    base_url = Column(String(255), default="")               # OpenAI 兼容接口 Base URL 或自定义网关地址
    api_key = Column(String(500), default="")                # API 密钥（本地 Ollama 等可为空）
    model_name = Column(String(120), nullable=False)         # 模型 ID，如 deepseek-chat / gemini-2.5-flash
    is_default = Column(Boolean, default=False)              # 是否为系统当前默认激活模型
    created_by = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=_utc_now_naive)
    updated_at = Column(DateTime, default=_utc_now_naive)
