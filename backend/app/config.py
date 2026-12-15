"""应用配置"""
from __future__ import annotations

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # 应用
    APP_NAME: str = "Lab Orchestrator"
    DEBUG: bool = True

    # 数据库
    DATABASE_URL: str = "sqlite+aiosqlite:///./lab_orchestrator.db"

    # JWT
    SECRET_KEY: str = "change-this-to-a-strong-secret-key-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480  # 8小时

    # AI Agent 默认模型配置（亦可在前端网页直接可视化配置与切换）
    LLM_PROVIDER: str = ""        # openai_compatible / gemini / anthropic
    LLM_BASE_URL: str = ""        # 如 https://api.deepseek.com/v1
    LLM_API_KEY: str = ""
    LLM_MODEL: str = ""
    OPENAI_API_KEY: str = ""
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    GEMINI_API_KEY: str = ""
    ANTHROPIC_API_KEY: str = ""
    LLM_PROXY: str = ""           # 可选显式 HTTP/HTTPS 代理，留空则自动遵循环境变量或系统代理

    # 板子连接默认超时(秒) — 快速失败防卡死
    BOARD_SSH_TIMEOUT: int = 6
    BOARD_SERIAL_TIMEOUT: int = 5

    # 预约
    BOOKING_MAX_DURATION_HOURS: int = 4
    BOOKING_GRACE_MINUTES: int = 10  # 预约超时保留时间

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
