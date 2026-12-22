"""自定义争用方案（单组逐核配置 / 多组测试套件）保存、定向分享与全平台共享服务"""
from __future__ import annotations

import json
from typing import Any, Literal
from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.c_program import ContentionScheme
from app.models.user import User
from app.services.scheduler import format_utc_iso, utc_now_naive


VisibilityType = Literal["private", "shared", "platform"]
SchemeKind = Literal["single", "suite"]


class SchemeUpsertRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    description: str = ""
    tags: str = ""
    scheme_type: SchemeKind = "single"
    ref_llc_kb: int = Field(default=1024, ge=64, le=65536)
    ref_cores: int = Field(default=4, ge=2, le=64)
    rounds: int = Field(default=6, ge=3, le=20)
    collect_pmu: bool = False
    payload: dict[str, Any] = Field(default_factory=dict)
    visibility: VisibilityType = "private"
    shared_user_ids: list[int] = Field(default_factory=list)


class SchemeShareRequest(BaseModel):
    visibility: VisibilityType
    shared_user_ids: list[int] = Field(default_factory=list)


class SchemeCloneRequest(BaseModel):
    name: str = ""


def _parse_json_obj(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        val = json.loads(raw)
        return val if isinstance(val, type(fallback)) else fallback
    except ValueError:
        return fallback


SCHEME_PRIM_CN: dict[str, str] = {
    "cache": "共享缓存写入",
    "memory": "主存连续带宽",
    "row_buffer": "DRAM跨行冲突",
    "tlb": "TLB跨页访问",
    "ss_ptr_chase": "随机指针访存",
    "bus_coherency": "原子锁总线争用",
    "tim_duty_mixer": "占空比混合访存",
    "asm_micro": "缓存行强制刷回",
    "custom_c": "自定义C程序",
    "real_prog": "真实程序共跑",
    "shell_cmd": "板端可执行进程",
}

SCHEME_VICTIM_CN: dict[str, str] = {
    "sliding_window_2d": "二维滑窗图像规约",
    "pointer_chase_lat": "随机链表指针访存",
    "stream_triad": "连续数组流式读写",
    "page_table_walk": "跨页稀疏内存访问",
    "custom_c": "自定义被测 C 程序",
    "shell_cmd": "板端可执行程序",
}


def _summarize_interferers(interferers: list[dict[str, Any]]) -> tuple[int, list[str], str]:
    active = [c for c in interferers if c.get("enabled", True)]
    if not active:
        return 0, ["无干扰"], "单核无背景干扰 (0核)"
    channels: list[str] = []
    parts: list[str] = []
    for c in active:
        prim = str(c.get("primitive") or "cache")
        prim_cn = SCHEME_PRIM_CN.get(prim, prim)
        if prim_cn not in channels:
            channels.append(prim_cn)
        cid = c.get("core_id", "?")
        ws = c.get("working_set_kb", 1024)
        st = c.get("stride_bytes", 64)
        md = c.get("access_mode", "write")
        dt = c.get("duty_pct", 100)
        duty_str = f"/{dt}%" if dt and int(dt) < 100 else ""
        parts.append(f"C{cid}:{prim_cn}({ws}K/{st}B/{md}{duty_str})")
    return len(active), channels, " + ".join(parts)


def summarize_scheme_payload(scheme_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    if scheme_type == "suite":
        configs = payload.get("configs") or []
        if not isinstance(configs, list):
            configs = []
        ch_set: list[str] = []
        max_cores = 0
        cfg_Previews: list[str] = []
        for idx, cfg in enumerate(configs):
            ifs = cfg.get("interferers") or []
            ac, chs, summ = _summarize_interferers(ifs)
            max_cores = max(max_cores, ac)
            for ch in chs:
                if ch not in ch_set and ch != "无干扰":
                    ch_set.append(ch)
            lbl = str(cfg.get("label") or f"配置 #{idx + 1}")
            cfg_Previews.append(f"#{idx + 1} {lbl} [{summ}]")
        return {
            "config_count": len(configs),
            "active_cores": max_cores,
            "channels": ch_set or ["多核异构"],
            "summary_line": f"共 {len(configs)} 组配置 · 覆盖 {', '.join(ch_set[:4]) or '多通道'}",
            "detail_lines": cfg_Previews[:8],
        }

    victim = payload.get("victim") or {}
    interferers = payload.get("interferers") or []
    ac, chs, summ = _summarize_interferers(interferers)
    v_kind = victim.get("kind") or "sliding_window_2d"
    v_label = victim.get("prog_label") or SCHEME_VICTIM_CN.get(v_kind, v_kind)
    v_ws = victim.get("working_set_kb") or 1024
    v_it = victim.get("iterations") or 4
    detail_lines = [f"CPU {victim.get('core_id', 0)} 被测: {v_label} ({v_ws} KiB, {v_it} 轮)"]
    for c in interferers:
        cid = c.get("core_id", "?")
        if not c.get("enabled", True):
            detail_lines.append(f"CPU {cid}: 静默空闲")
        else:
            p_raw = str(c.get("primitive") or "cache")
            p_cn = c.get("real_prog_label") or SCHEME_PRIM_CN.get(p_raw, p_raw)
            detail_lines.append(
                f"CPU {cid}: {p_cn} · {c.get('working_set_kb')}KiB · "
                f"步长 {c.get('stride_bytes')}B · {c.get('access_mode')} · 占空比 {c.get('duty_pct', 100)}%"
            )
    return {
        "config_count": 1,
        "active_cores": ac,
        "channels": chs,
        "summary_line": f"{ac}核干扰 · {summ}",
        "detail_lines": detail_lines,
    }


async def ensure_starter_platform_schemes(db: AsyncSession) -> None:
    """首次建表为空时，预置 3 套实验室平台公开共享示例方案（包含单组异构方案与可复用四通道套件）"""
    cnt = (await db.execute(select(func.count()).select_from(ContentionScheme))).scalar_one()
    if cnt > 0:
        return

    admin_res = await db.execute(select(User).order_by(User.id.asc()).limit(1))
    first_user = admin_res.scalar_one_or_none()
    owner_id = first_user.id if first_user else 1
    owner_name = (first_user.display_name or first_user.username) if first_user else "实验室管理员"
    now = utc_now_naive()

    starters = [
        ContentionScheme(
            owner_id=owner_id,
            owner_name=owner_name,
            name="三通道异构缓存+行缓冲+TLB并发方案",
            description="避免内存带宽完全饱和：CPU 1 半缓存写替换 + CPU 2 DRAM 行缓冲冲突 + CPU 3 75% 占空比 TLB 跨页访问，适合检测多核共享内存性能退化。",
            tags="三通道异构,防带宽饱和,平台推荐",
            scheme_type="single",
            ref_llc_kb=1024,
            ref_cores=4,
            rounds=6,
            collect_pmu=False,
            visibility="platform",
            shared_with_json="[]",
            use_count=5,
            payload_json=json.dumps(
                {
                    "victim": {
                        "kind": "sliding_window_2d",
                        "working_set_kb": 1024,
                        "iterations": 4,
                        "custom_c_code": "",
                        "shell_command": "",
                    },
                    "interferers": [
                        {
                            "core_id": 1,
                            "enabled": True,
                            "primitive": "cache",
                            "working_set_kb": 512,
                            "stride_bytes": 64,
                            "access_mode": "write",
                            "duty_pct": 100,
                            "custom_c_code": "",
                        },
                        {
                            "core_id": 2,
                            "enabled": True,
                            "primitive": "row_buffer",
                            "working_set_kb": 2048,
                            "stride_bytes": 8192,
                            "access_mode": "random",
                            "duty_pct": 80,
                            "custom_c_code": "",
                        },
                        {
                            "core_id": 3,
                            "enabled": True,
                            "primitive": "tlb",
                            "working_set_kb": 2048,
                            "stride_bytes": 4096,
                            "access_mode": "read_write",
                            "duty_pct": 75,
                            "custom_c_code": "",
                        },
                    ],
                    "override_full_c_source": "",
                },
                ensure_ascii=False,
            ),
            created_at=now,
            updated_at=now,
        ),
        ContentionScheme(
            owner_id=owner_id,
            owner_name=owner_name,
            name="ARM64 缓存行刷新与原子锁总线争用压测",
            description="结合 ARM64 dc civac 缓存行刷新指令、ldaxr/stlxr 原子操作与随机链表指针追逐，用于测试最大耗时 (Max) 最坏延迟边界。",
            tags="ARM64汇编,最大耗时压测,缓存一致性",
            scheme_type="single",
            ref_llc_kb=1024,
            ref_cores=4,
            rounds=8,
            collect_pmu=True,
            visibility="platform",
            shared_with_json="[]",
            use_count=3,
            payload_json=json.dumps(
                {
                    "victim": {
                        "kind": "pointer_chase_lat",
                        "working_set_kb": 1024,
                        "iterations": 4,
                        "custom_c_code": "",
                        "shell_command": "",
                    },
                    "interferers": [
                        {
                            "core_id": 1,
                            "enabled": True,
                            "primitive": "asm_micro",
                            "working_set_kb": 1024,
                            "stride_bytes": 64,
                            "access_mode": "write",
                            "duty_pct": 100,
                            "custom_c_code": "",
                        },
                        {
                            "core_id": 2,
                            "enabled": True,
                            "primitive": "bus_coherency",
                            "working_set_kb": 512,
                            "stride_bytes": 64,
                            "access_mode": "read_write",
                            "duty_pct": 100,
                            "custom_c_code": "",
                        },
                        {
                            "core_id": 3,
                            "enabled": True,
                            "primitive": "ss_ptr_chase",
                            "working_set_kb": 2048,
                            "stride_bytes": 64,
                            "access_mode": "random",
                            "duty_pct": 100,
                            "custom_c_code": "",
                        },
                    ],
                    "override_full_c_source": "",
                },
                ensure_ascii=False,
            ),
            created_at=now,
            updated_at=now,
        ),
        ContentionScheme(
            owner_id=owner_id,
            owner_name=owner_name,
            name="四类共享存储通道标准测试套件 (4组)",
            description="包含共享缓存写、DRAM 行缓冲冲突、TLB 512 页跨页访问及三核异构组合共 4 组标准配置，可一键导入批量批跑队列测试任意 C 程序。",
            tags="公共套件,四通道覆盖,批量回归",
            scheme_type="suite",
            ref_llc_kb=1024,
            ref_cores=4,
            rounds=6,
            collect_pmu=False,
            visibility="platform",
            shared_with_json="[]",
            use_count=4,
            payload_json=json.dumps(
                {
                    "configs": [
                        {
                            "id": "pub_ortho_cache",
                            "label": "3核 共享缓存连续写替换 (1×LLC)",
                            "source_tag": "PLATFORM-SUITE",
                            "interferers": [
                                {"core_id": i, "enabled": True, "primitive": "cache", "working_set_kb": 1024, "stride_bytes": 64, "access_mode": "write", "duty_pct": 100, "custom_c_code": ""}
                                for i in (1, 2, 3)
                            ],
                        },
                        {
                            "id": "pub_ortho_row",
                            "label": "3核 DRAM 行缓冲冲突 (8KiB跨行)",
                            "source_tag": "PLATFORM-SUITE",
                            "interferers": [
                                {"core_id": i, "enabled": True, "primitive": "row_buffer", "working_set_kb": 2048, "stride_bytes": 8192, "access_mode": "random", "duty_pct": 100, "custom_c_code": ""}
                                for i in (1, 2, 3)
                            ],
                        },
                        {
                            "id": "pub_ortho_tlb",
                            "label": "3核 TLB 512页跨页访问 (4KiB步长)",
                            "source_tag": "PLATFORM-SUITE",
                            "interferers": [
                                {"core_id": i, "enabled": True, "primitive": "tlb", "working_set_kb": 2048, "stride_bytes": 4096, "access_mode": "read_write", "duty_pct": 100, "custom_c_code": ""}
                                for i in (1, 2, 3)
                            ],
                        },
                        {
                            "id": "pub_ortho_hetero",
                            "label": "3核 异构访存组合 (Cache+Row+TLB)",
                            "source_tag": "PLATFORM-SUITE",
                            "interferers": [
                                {"core_id": 1, "enabled": True, "primitive": "cache", "working_set_kb": 1024, "stride_bytes": 64, "access_mode": "write", "duty_pct": 100, "custom_c_code": ""},
                                {"core_id": 2, "enabled": True, "primitive": "row_buffer", "working_set_kb": 2048, "stride_bytes": 8192, "access_mode": "random", "duty_pct": 100, "custom_c_code": ""},
                                {"core_id": 3, "enabled": True, "primitive": "tlb", "working_set_kb": 2048, "stride_bytes": 4096, "access_mode": "read_write", "duty_pct": 100, "custom_c_code": ""},
                            ],
                        },
                    ]
                },
                ensure_ascii=False,
            ),
            created_at=now,
            updated_at=now,
        ),
    ]
    db.add_all(starters)
    await db.commit()


def _can_view_scheme(row: ContentionScheme, user: User, shared_ids: list[int]) -> bool:
    if row.owner_id == user.id:
        return True
    if row.visibility == "platform":
        return True
    if row.visibility == "shared" and user.id in shared_ids:
        return True
    return False


def _serialize_scheme(
    row: ContentionScheme,
    current_user: User,
    user_map: dict[int, dict[str, Any]],
) -> dict[str, Any]:
    payload = _parse_json_obj(row.payload_json, {})
    shared_ids_raw = _parse_json_obj(row.shared_with_json, [])
    shared_ids = [int(uid) for uid in shared_ids_raw if isinstance(uid, (int, str)) and str(uid).isdigit()]
    shared_users = [
        user_map[uid]
        for uid in shared_ids
        if uid in user_map
    ]
    meta = summarize_scheme_payload(row.scheme_type or "single", payload)
    owner_info = user_map.get(row.owner_id)
    owner_display = (
        owner_info["display_name"]
        if owner_info
        else (row.owner_name or f"用户#{row.owner_id}")
    )
    owner_username = owner_info["username"] if owner_info else ""

    return {
        "id": row.id,
        "owner_id": row.owner_id,
        "owner_name": owner_display,
        "owner_username": owner_username,
        "is_owner": row.owner_id == current_user.id,
        "can_manage": row.owner_id == current_user.id or current_user.role == "admin",
        "name": row.name,
        "description": row.description or "",
        "tags": [t.strip() for t in (row.tags or "").split(",") if t.strip()],
        "scheme_type": row.scheme_type or "single",
        "ref_llc_kb": row.ref_llc_kb or 1024,
        "ref_cores": row.ref_cores or 4,
        "rounds": row.rounds or 6,
        "collect_pmu": bool(row.collect_pmu),
        "visibility": row.visibility or "private",
        "shared_user_ids": shared_ids,
        "shared_users": shared_users,
        "use_count": row.use_count or 0,
        "forked_from_id": row.forked_from_id,
        "config_count": meta["config_count"],
        "active_cores": meta["active_cores"],
        "channels": meta["channels"],
        "summary_line": meta["summary_line"],
        "detail_lines": meta["detail_lines"],
        "payload": payload,
        "created_at": format_utc_iso(row.created_at) or "",
        "updated_at": format_utc_iso(row.updated_at) or "",
    }


async def _load_user_map(db: AsyncSession) -> dict[int, dict[str, Any]]:
    res = await db.execute(select(User))
    out: dict[int, dict[str, Any]] = {}
    for u in res.scalars().all():
        out[u.id] = {
            "id": u.id,
            "username": u.username,
            "display_name": u.display_name or u.username,
            "role": u.role,
        }
    return out


async def list_visible_schemes(
    db: AsyncSession,
    current_user: User,
    scope: str = "all",
) -> dict[str, Any]:
    await ensure_starter_platform_schemes(db)
    user_map = await _load_user_map(db)
    stmt = select(ContentionScheme).order_by(
        ContentionScheme.updated_at.desc(),
        ContentionScheme.id.desc(),
    )
    rows = (await db.execute(stmt)).scalars().all()

    visible_items: list[dict[str, Any]] = []
    counts = {"all": 0, "mine": 0, "shared_to_me": 0, "platform": 0}

    for r in rows:
        sids_raw = _parse_json_obj(r.shared_with_json, [])
        sids = [int(x) for x in sids_raw if isinstance(x, (int, str)) and str(x).isdigit()]
        if not _can_view_scheme(r, current_user, sids):
            continue

        is_mine = r.owner_id == current_user.id
        is_shared_to_me = (not is_mine) and r.visibility == "shared" and (current_user.id in sids)
        is_platform = r.visibility == "platform"

        counts["all"] += 1
        if is_mine:
            counts["mine"] += 1
        if is_shared_to_me:
            counts["shared_to_me"] += 1
        if is_platform:
            counts["platform"] += 1

        if scope == "mine" and not is_mine:
            continue
        if scope == "shared_to_me" and not is_shared_to_me:
            continue
        if scope == "platform" and not is_platform:
            continue

        visible_items.append(_serialize_scheme(r, current_user, user_map))

    return {
        "counts": counts,
        "schemes": visible_items,
    }


async def create_scheme(
    db: AsyncSession,
    current_user: User,
    req: SchemeUpsertRequest,
) -> dict[str, Any]:
    clean_shared = sorted({int(uid) for uid in req.shared_user_ids if int(uid) != current_user.id and int(uid) > 0})
    vis = req.visibility
    if vis == "shared" and not clean_shared:
        # 若选了定向分享但未勾选成员，默认保持私有并提示或允许后续补充，这里允许保存但确保列表干净
        pass

    now = utc_now_naive()
    row = ContentionScheme(
        owner_id=current_user.id,
        owner_name=current_user.display_name or current_user.username,
        name=req.name.strip(),
        description=req.description.strip(),
        tags=req.tags.strip(),
        scheme_type=req.scheme_type,
        ref_llc_kb=req.ref_llc_kb,
        ref_cores=req.ref_cores,
        rounds=req.rounds,
        collect_pmu=req.collect_pmu,
        payload_json=json.dumps(req.payload or {}, ensure_ascii=False),
        visibility=vis,
        shared_with_json=json.dumps(clean_shared if vis == "shared" else []),
        use_count=0,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    user_map = await _load_user_map(db)
    return _serialize_scheme(row, current_user, user_map)


async def update_scheme(
    db: AsyncSession,
    current_user: User,
    scheme_id: int,
    req: SchemeUpsertRequest,
) -> dict[str, Any]:
    row = await db.get(ContentionScheme, scheme_id)
    if not row:
        raise HTTPException(status_code=404, detail="争用方案不存在")
    if row.owner_id != current_user.id and current_user.role != "admin":
        raise HTTPException(status_code=403, detail="仅方案创建者或管理员可修改（您可点击「克隆为我的方案」后自由编辑）")

    clean_shared = sorted({int(uid) for uid in req.shared_user_ids if int(uid) != row.owner_id and int(uid) > 0})
    row.name = req.name.strip()
    row.description = req.description.strip()
    row.tags = req.tags.strip()
    row.scheme_type = req.scheme_type
    row.ref_llc_kb = req.ref_llc_kb
    row.ref_cores = req.ref_cores
    row.rounds = req.rounds
    row.collect_pmu = req.collect_pmu
    row.payload_json = json.dumps(req.payload or {}, ensure_ascii=False)
    row.visibility = req.visibility
    row.shared_with_json = json.dumps(clean_shared if req.visibility == "shared" else [])
    row.updated_at = utc_now_naive()

    await db.commit()
    await db.refresh(row)
    user_map = await _load_user_map(db)
    return _serialize_scheme(row, current_user, user_map)


async def update_scheme_sharing(
    db: AsyncSession,
    current_user: User,
    scheme_id: int,
    req: SchemeShareRequest,
) -> dict[str, Any]:
    row = await db.get(ContentionScheme, scheme_id)
    if not row:
        raise HTTPException(status_code=404, detail="争用方案不存在")
    if row.owner_id != current_user.id and current_user.role != "admin":
        raise HTTPException(status_code=403, detail="仅方案创建者或管理员可变更分享范围")

    clean_shared = sorted({int(uid) for uid in req.shared_user_ids if int(uid) != row.owner_id and int(uid) > 0})
    if req.visibility == "shared" and not clean_shared:
        raise HTTPException(status_code=400, detail="定向分享请至少勾选 1 位团队成员，或选择「发布至全平台」")

    row.visibility = req.visibility
    row.shared_with_json = json.dumps(clean_shared if req.visibility == "shared" else [])
    row.updated_at = utc_now_naive()

    await db.commit()
    await db.refresh(row)
    user_map = await _load_user_map(db)
    return _serialize_scheme(row, current_user, user_map)


async def clone_visible_scheme(
    db: AsyncSession,
    current_user: User,
    scheme_id: int,
    custom_name: str = "",
) -> dict[str, Any]:
    src = await db.get(ContentionScheme, scheme_id)
    if not src:
        raise HTTPException(status_code=404, detail="源争用方案不存在")
    sids_raw = _parse_json_obj(src.shared_with_json, [])
    sids = [int(x) for x in sids_raw if isinstance(x, (int, str)) and str(x).isdigit()]
    if not _can_view_scheme(src, current_user, sids):
        raise HTTPException(status_code=403, detail="无权访问该私有争用方案")

    src.use_count = (src.use_count or 0) + 1
    now = utc_now_naive()
    cloned = ContentionScheme(
        owner_id=current_user.id,
        owner_name=current_user.display_name or current_user.username,
        name=(custom_name.strip() or f"{src.name} (副本)"),
        description=src.description or "",
        tags=src.tags or "",
        scheme_type=src.scheme_type or "single",
        ref_llc_kb=src.ref_llc_kb or 1024,
        ref_cores=src.ref_cores or 4,
        rounds=src.rounds or 6,
        collect_pmu=bool(src.collect_pmu),
        payload_json=src.payload_json or "{}",
        visibility="private",
        shared_with_json="[]",
        use_count=0,
        forked_from_id=src.id,
        created_at=now,
        updated_at=now,
    )
    db.add(cloned)
    await db.commit()
    await db.refresh(cloned)
    user_map = await _load_user_map(db)
    return _serialize_scheme(cloned, current_user, user_map)


async def record_scheme_usage(
    db: AsyncSession,
    current_user: User,
    scheme_id: int,
) -> dict[str, Any]:
    row = await db.get(ContentionScheme, scheme_id)
    if not row:
        raise HTTPException(status_code=404, detail="争用方案不存在")
    sids_raw = _parse_json_obj(row.shared_with_json, [])
    sids = [int(x) for x in sids_raw if isinstance(x, (int, str)) and str(x).isdigit()]
    if not _can_view_scheme(row, current_user, sids):
        raise HTTPException(status_code=403, detail="无权访问该私有争用方案")

    row.use_count = (row.use_count or 0) + 1
    await db.commit()
    return {"success": True, "use_count": row.use_count}


async def delete_scheme(
    db: AsyncSession,
    current_user: User,
    scheme_id: int,
) -> dict[str, Any]:
    row = await db.get(ContentionScheme, scheme_id)
    if not row:
        raise HTTPException(status_code=404, detail="争用方案不存在")
    if row.owner_id != current_user.id and current_user.role != "admin":
        raise HTTPException(status_code=403, detail="仅方案创建者或管理员可删除")

    await db.delete(row)
    await db.commit()
    return {"success": True}
