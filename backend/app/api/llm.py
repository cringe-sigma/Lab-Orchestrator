"""大模型提供商配置管理与连通性测试 API"""
from __future__ import annotations

import time
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.models.user import User
from app.models.llm_config import LLMProviderConfig
from app.api.auth import require_permission
from app.services.scheduler import utc_now_naive, format_utc_iso
from app.ai_agent.providers import (
    PROVIDER_PRESETS,
    LLMRuntimeSpec,
    run_openai_compatible_chat,
    run_gemini_chat,
    run_anthropic_chat,
)
from app.ai_agent.agent import resolve_env_fallback_spec

router = APIRouter(prefix="/api/llm", tags=["大模型配置"])

VALID_PROVIDER_TYPES = {"openai_compatible", "gemini", "anthropic"}


class LLMConfigCreate(BaseModel):
    name: str
    provider_type: str = "openai_compatible"
    base_url: str = ""
    api_key: str = ""
    model_name: str
    is_default: bool = True


class LLMConfigUpdate(BaseModel):
    name: str
    provider_type: str = "openai_compatible"
    base_url: str = ""
    api_key: str = ""  # 留空表示保持原有密钥不变
    model_name: str
    is_default: bool | None = None


class LLMTestPayload(BaseModel):
    config_id: int | None = None
    provider_type: str = "openai_compatible"
    base_url: str = ""
    api_key: str = ""
    model_name: str = ""


class LLMConfigResponse(BaseModel):
    id: int
    name: str
    provider_type: str
    base_url: str
    has_api_key: bool
    api_key_masked: str
    model_name: str
    is_default: bool
    can_edit: bool = True
    updated_at: str


def _mask_key(key: str) -> str:
    if not key:
        return "免密钥 / 未填"
    if len(key) <= 8:
        return "****"
    return f"{key[:4]}****{key[-4:]}"


def _can_modify_cfg(item: LLMProviderConfig, user: User) -> bool:
    return user.role == "admin" or item.created_by == user.id


def _to_resp(item: LLMProviderConfig, user: User | None = None) -> LLMConfigResponse:
    return LLMConfigResponse(
        id=item.id,
        name=item.name,
        provider_type=item.provider_type,
        base_url=item.base_url or "",
        has_api_key=bool(item.api_key),
        api_key_masked=_mask_key(item.api_key or ""),
        model_name=item.model_name,
        is_default=bool(item.is_default),
        can_edit=_can_modify_cfg(item, user) if user else True,
        updated_at=format_utc_iso(item.updated_at) or "",
    )


async def get_active_llm_spec(db: AsyncSession, config_id: int | None = None) -> LLMRuntimeSpec | None:
    """按指定 config_id -> 数据库默认配置 -> 环境变量 的优先级解析当前大模型"""
    cfg: LLMProviderConfig | None = None
    if config_id:
        cfg = await db.get(LLMProviderConfig, config_id)

    if cfg is None:
        res = await db.execute(
            select(LLMProviderConfig)
            .order_by(LLMProviderConfig.is_default.desc(), LLMProviderConfig.id.asc())
            .limit(1)
        )
        cfg = res.scalar_one_or_none()

    if cfg is not None:
        return LLMRuntimeSpec(
            provider_type=cfg.provider_type,
            model_name=cfg.model_name,
            api_key=cfg.api_key or "",
            base_url=cfg.base_url or "",
            display_name=f"{cfg.name} ({cfg.model_name})",
        )
    return resolve_env_fallback_spec()


@router.get("/presets")
async def list_presets(user: User = Depends(require_permission("ai:chat"))):
    """获取内置大模型厂商一键预设模板"""
    return {"presets": PROVIDER_PRESETS}


@router.get("/configs")
async def list_configs(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("ai:chat")),
):
    """列出已保存的大模型配置（API Key 自动脱敏）及环境变量回退状态"""
    res = await db.execute(
        select(LLMProviderConfig).order_by(LLMProviderConfig.is_default.desc(), LLMProviderConfig.id.asc())
    )
    items = [_to_resp(c, user) for c in res.scalars().all()]
    env_spec = resolve_env_fallback_spec()
    return {
        "configs": items,
        "env_fallback": (
            {
                "display_name": env_spec.display_name,
                "provider_type": env_spec.provider_type,
                "model_name": env_spec.model_name,
            }
            if env_spec
            else None
        ),
    }


@router.post("/configs", response_model=LLMConfigResponse)
async def create_config(
    data: LLMConfigCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("ai:chat")),
):
    """新增一条大模型配置"""
    if data.provider_type not in VALID_PROVIDER_TYPES:
        raise HTTPException(status_code=400, detail=f"不支持的协议类型: {data.provider_type}")
    if not data.name.strip() or not data.model_name.strip():
        raise HTTPException(status_code=400, detail="配置名称与模型名称不能为空")

    # 检查是否已有配置，若无则强制设为默认
    existing_res = await db.execute(select(LLMProviderConfig).limit(1))
    make_default = data.is_default or (existing_res.scalar_one_or_none() is None)

    if make_default:
        await db.execute(update(LLMProviderConfig).values(is_default=False))

    now = utc_now_naive()
    cfg = LLMProviderConfig(
        name=data.name.strip(),
        provider_type=data.provider_type,
        base_url=data.base_url.strip(),
        api_key=data.api_key.strip(),
        model_name=data.model_name.strip(),
        is_default=make_default,
        created_by=user.id,
        created_at=now,
        updated_at=now,
    )
    db.add(cfg)
    await db.commit()
    await db.refresh(cfg)
    return _to_resp(cfg, user)


@router.put("/configs/{config_id}", response_model=LLMConfigResponse)
async def update_config(
    config_id: int,
    data: LLMConfigUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("ai:chat")),
):
    """更新已有大模型配置（仅管理员或创建者本人可修改；api_key 留空时保留已保存密钥）"""
    cfg = await db.get(LLMProviderConfig, config_id)
    if not cfg:
        raise HTTPException(status_code=404, detail="模型配置不存在")
    if not _can_modify_cfg(cfg, user):
        raise HTTPException(status_code=403, detail="仅管理员或该模型配置的创建者本人可修改密钥参数")
    if data.provider_type not in VALID_PROVIDER_TYPES:
        raise HTTPException(status_code=400, detail=f"不支持的协议类型: {data.provider_type}")

    if data.is_default:
        await db.execute(update(LLMProviderConfig).values(is_default=False))
        cfg.is_default = True

    cfg.name = data.name.strip() or cfg.name
    cfg.provider_type = data.provider_type
    cfg.base_url = data.base_url.strip()
    if data.api_key.strip():
        cfg.api_key = data.api_key.strip()
    cfg.model_name = data.model_name.strip() or cfg.model_name
    cfg.updated_at = utc_now_naive()

    await db.commit()
    await db.refresh(cfg)
    return _to_resp(cfg, user)


@router.post("/configs/{config_id}/activate", response_model=LLMConfigResponse)
async def activate_config(
    config_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("ai:chat")),
):
    """将指定模型设为当前默认模型"""
    cfg = await db.get(LLMProviderConfig, config_id)
    if not cfg:
        raise HTTPException(status_code=404, detail="模型配置不存在")

    await db.execute(update(LLMProviderConfig).values(is_default=False))
    cfg.is_default = True
    cfg.updated_at = utc_now_naive()
    await db.commit()
    await db.refresh(cfg)
    return _to_resp(cfg, user)


@router.delete("/configs/{config_id}")
async def delete_config(
    config_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("ai:chat")),
):
    """删除模型配置（仅管理员或创建者本人可删除）"""
    cfg = await db.get(LLMProviderConfig, config_id)
    if not cfg:
        raise HTTPException(status_code=404, detail="模型配置不存在")
    if not _can_modify_cfg(cfg, user):
        raise HTTPException(status_code=403, detail="仅管理员或该模型配置的创建者本人可删除该配置")

    was_default = bool(cfg.is_default)
    await db.delete(cfg)
    await db.commit()

    if was_default:
        res = await db.execute(select(LLMProviderConfig).order_by(LLMProviderConfig.id.asc()).limit(1))
        first = res.scalar_one_or_none()
        if first:
            first.is_default = True
            await db.commit()

    return {"success": True}


@router.post("/test")
async def test_llm_connection(
    data: LLMTestPayload,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("ai:chat")),
):
    """一键测试大模型 API 连通性与响应延迟"""
    if data.config_id:
        cfg = await db.get(LLMProviderConfig, data.config_id)
        if not cfg:
            raise HTTPException(status_code=404, detail="模型配置不存在")
        spec = LLMRuntimeSpec(
            provider_type=cfg.provider_type,
            model_name=data.model_name.strip() or cfg.model_name,
            api_key=data.api_key.strip() or (cfg.api_key or ""),
            base_url=data.base_url.strip() or (cfg.base_url or ""),
            display_name=cfg.name,
        )
    else:
        if not data.model_name.strip():
            raise HTTPException(status_code=400, detail="请填写模型名称 (Model ID)")
        spec = LLMRuntimeSpec(
            provider_type=data.provider_type,
            model_name=data.model_name.strip(),
            api_key=data.api_key.strip(),
            base_url=data.base_url.strip(),
        )

    t0 = time.perf_counter()
    prompt = "连通性测试：请仅用简短一句话回复你已准备就绪。"
    try:
        if spec.provider_type in ("openai", "openai_compatible"):
            reply, _ = await run_openai_compatible_chat(
                spec, [], prompt, handlers={}, max_rounds=1, connect_timeout=6.0, read_timeout=18.0
            )
        elif spec.provider_type == "gemini":
            reply, _ = await run_gemini_chat(
                spec, [], prompt, handlers={}, max_rounds=1, connect_timeout=6.0, read_timeout=18.0
            )
        elif spec.provider_type == "anthropic":
            reply, _ = await run_anthropic_chat(
                spec, [], prompt, handlers={}, max_rounds=1, connect_timeout=6.0, read_timeout=18.0
            )
        else:
            raise HTTPException(status_code=400, detail=f"未知协议: {spec.provider_type}")
    except Exception as exc:
        return {"success": False, "error": str(exc)}

    latency_ms = round((time.perf_counter() - t0) * 1000)
    return {
        "success": True,
        "latency_ms": latency_ms,
        "model": spec.model_name,
        "reply": reply[:200],
    }
