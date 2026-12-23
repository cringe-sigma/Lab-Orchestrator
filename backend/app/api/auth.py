"""用户认证 + 角色权限控制 + 审计日志查询"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import time
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
import bcrypt as _bcrypt
from jose import jwt, JWTError
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from app.config import settings
from app.db.database import get_db
from app.models.user import User, UserRole
from app.models.permission import PermissionRequest
from app.models.user_permission import UserPermissionOverride
from app.models.audit_log import BoardAuditLog
from app.services.scheduler import utc_now_naive, format_utc_iso

router = APIRouter(prefix="/api/auth", tags=["认证"])
security = HTTPBearer()

# ================================================================
#  密码 & Token 工具
# ================================================================


def hash_password(password: str) -> str:
    return _bcrypt.hashpw(password.encode(), _bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    return _bcrypt.checkpw(password.encode(), hashed.encode())


def create_token(user_id: int, username: str, role: str) -> str:
    payload = {
        "sub": str(user_id),
        "username": username,
        "role": role,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


AI_ANALYST_ALLOWED_PERMISSIONS: set[str] = {
    "boards:read",
    "experiments:read",
    "bookings:read",
    "ai:analyze",
}


def create_ai_subuser_token(parent_user_id: int, parent_username: str, expires_hours: int = 24) -> str:
    """签发权限严格低于普通用户的 AI 只读分析子用户令牌 (token_scope=ai_sub_analyst)"""
    hours = max(1, min(168, int(expires_hours)))
    payload = {
        "sub": str(parent_user_id),
        "username": f"{parent_username}@ai-readonly",
        "parent_username": parent_username,
        "role": "ai_analyst",
        "token_scope": "ai_sub_analyst",
        "readonly": True,
        "exp": datetime.now(timezone.utc) + timedelta(hours=hours),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


# ================================================================
#  角色权限定义（层级：admin > user > viewer > ai_analyst）
# ================================================================

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "admin": {
        "boards:read", "boards:create", "boards:exec", "boards:delete",
        "experiments:read", "experiments:create", "experiments:run",
        "bookings:read", "bookings:create", "bookings:cancel",
        "users:read", "users:manage",
        "permissions:read", "permissions:approve",
        "ai:chat", "ai:analyze",
    },
    "user": {
        "boards:read", "boards:exec",
        "experiments:read", "experiments:create", "experiments:run",
        "bookings:read", "bookings:create", "bookings:cancel",
        "ai:chat", "ai:analyze",
        "permissions:read",
    },
    "viewer": {
        "boards:read",
        "experiments:read",
        "bookings:read",
        "permissions:read",
        "ai:analyze",
    },
    "ai_analyst": set(AI_ANALYST_ALLOWED_PERMISSIONS),
}

ROLE_LABELS = {
    "admin": "管理员",
    "user": "普通用户",
    "viewer": "观察者",
    "ai_analyst": "AI 只读分析子用户（最低权限）",
}

PERMISSION_LABELS: dict[str, str] = {
    "boards:read": "查看板子列表",
    "boards:create": "添加板子",
    "boards:exec": "操作板子(执行命令/加锁)",
    "boards:delete": "删除板子",
    "experiments:read": "查看实验",
    "experiments:create": "创建实验",
    "experiments:run": "运行实验",
    "bookings:read": "查看预约",
    "bookings:create": "创建预约",
    "bookings:cancel": "取消预约",
    "users:read": "查看用户列表",
    "users:manage": "管理用户(角色/禁用)",
    "permissions:read": "查看权限信息",
    "permissions:approve": "审批权限申请",
    "ai:chat": "使用AI助手",
    "ai:analyze": "只读调用AI数据分析接口",
}

ALL_PERMISSIONS = sorted(PERMISSION_LABELS.keys())


async def get_effective_permissions(user: User, db: AsyncSession) -> set[str]:
    """计算用户的有效权限；若当前凭证为 AI 只读子用户，则强制求交集收敛至只读分析白名单"""
    base = ROLE_PERMISSIONS.get(user.role, set()).copy()

    result = await db.execute(
        select(UserPermissionOverride).where(
            UserPermissionOverride.user_id == user.id
        )
    )
    for override in result.scalars().all():
        if override.action == "grant":
            base.add(override.permission_key)
        elif override.action == "revoke":
            base.discard(override.permission_key)

    if getattr(user, "_is_ai_subuser", False) or user.role == "ai_analyst":
        return (base | {"ai:analyze"}) & AI_ANALYST_ALLOWED_PERMISSIONS
    return base


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> User:
    token = credentials.credentials
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        user_id = int(payload["sub"])
    except (JWTError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="无效的认证令牌")

    user = await db.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户不存在或已禁用")

    is_ai_sub = bool(
        payload.get("token_scope") == "ai_sub_analyst"
        or payload.get("role") == "ai_analyst"
        or payload.get("readonly") is True
    )
    setattr(user, "_is_ai_subuser", is_ai_sub)

    if is_ai_sub:
        # 协议层硬性只读栅栏：AI 分析子用户严禁发起任何写操作、SSH 下发、实验启动或令牌再签发
        path = request.url.path
        is_allowed_readonly_chat = request.method == "POST" and path == "/api/ai-analyst/chat"
        if request.method not in ("GET", "HEAD", "OPTIONS") and not is_allowed_readonly_chat:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="AI 只读分析子用户 (ai_analyst) 权限低于普通用户：仅允许调用只读分析接口，严禁执行任何修改、创建或板卡下发操作",
            )
    return user


def require_permission(permission: str):
    """依赖: 检查当前用户是否有指定权限(角色+个人覆写)"""
    async def checker(
        user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ) -> User:
        effective = await get_effective_permissions(user, db)
        if permission not in effective:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"权限不足: 需要 '{PERMISSION_LABELS.get(permission, permission)}'",
            )
        return user
    return checker


async def require_admin(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    """要求 admin 角色（或拥有 users:manage）"""
    effective = await get_effective_permissions(user, db)
    if "users:manage" not in effective:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要管理员权限")
    return user


# ================================================================
#  Pydantic 模型
# ================================================================


class UserCreate(BaseModel):
    username: str
    password: str
    display_name: str = ""


class UserLogin(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: int
    username: str
    display_name: str
    role: str


class UserInfo(BaseModel):
    id: int
    username: str
    display_name: str
    role: str
    is_active: bool


class PeerUserItem(BaseModel):
    id: int
    username: str
    display_name: str
    role: str


class UserListItem(BaseModel):
    id: int
    username: str
    display_name: str
    role: str
    is_active: bool
    created_at: str
    last_login: str | None


class RoleUpdatePayload(BaseModel):
    role: str


class UserStatusPayload(BaseModel):
    is_active: bool = True


class PermissionKeyPayload(BaseModel):
    permission: str


class PermissionApply(BaseModel):
    requested_role: str
    reason: str = ""


class PermissionReview(BaseModel):
    request_id: int
    action: str  # "approve" | "reject"
    comment: str = ""


class RoleInfo(BaseModel):
    role: str
    label: str
    permissions: list[str]
    can_apply: bool


class AuditLogItem(BaseModel):
    id: int
    user_id: int
    username: str
    action: str
    board_id: int | None
    board_name: str
    details: str
    created_at: str


# ================================================================
#  认证路由
# ================================================================


@router.post("/register", response_model=TokenResponse)
async def register(data: UserCreate, db: AsyncSession = Depends(get_db)):
    """注册新用户（系统首个注册用户自动成为管理员 admin，后续默认为 user）"""
    username = data.username.strip()
    if not username or len(data.password) < 4:
        raise HTTPException(status_code=400, detail="用户名不能为空且密码长度至少 4 位")

    existing = await db.execute(select(User).where(User.username == username))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="用户名已存在")

    count_res = await db.execute(select(func.count()).select_from(User))
    user_count = count_res.scalar_one()
    assigned_role = UserRole.ADMIN.value if user_count == 0 else UserRole.USER.value

    user = User(
        username=username,
        hashed_password=hash_password(data.password),
        display_name=(data.display_name or username).strip(),
        role=assigned_role,
        created_at=utc_now_naive(),
        last_login=utc_now_naive(),
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    token = create_token(user.id, user.username, user.role)
    return TokenResponse(
        access_token=token,
        user_id=user.id,
        username=user.username,
        display_name=user.display_name or user.username,
        role=user.role,
    )


_LOGIN_FAIL_WINDOW_SEC = 300.0
_LOGIN_MAX_FAILS = 6
_LOGIN_LOCK_SEC = 60.0
_login_failures: dict[str, list[float]] = defaultdict(list)
_login_locked_until: dict[str, float] = {}


def _extract_client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "").strip()
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@router.post("/login", response_model=TokenResponse)
async def login(data: UserLogin, request: Request, db: AsyncSession = Depends(get_db)):
    """用户登录（含公网暴露防暴力破解限流保护）"""
    client_ip = _extract_client_ip(request)
    now_mono = time.monotonic()
    unlock_at = _login_locked_until.get(client_ip, 0.0)
    if now_mono < unlock_at:
        wait_s = max(1, int(unlock_at - now_mono))
        raise HTTPException(
            status_code=429,
            detail=f"密码连续错误次数过多，已触发安全保护，请 {wait_s} 秒后再试",
        )

    result = await db.execute(select(User).where(User.username == data.username))
    user = result.scalar_one_or_none()

    if not user or not verify_password(data.password, user.hashed_password):
        recent = [t for t in _login_failures[client_ip] if now_mono - t < _LOGIN_FAIL_WINDOW_SEC]
        recent.append(now_mono)
        _login_failures[client_ip] = recent
        if len(recent) >= _LOGIN_MAX_FAILS:
            _login_locked_until[client_ip] = now_mono + _LOGIN_LOCK_SEC
            _login_failures[client_ip] = []
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    _login_failures.pop(client_ip, None)
    _login_locked_until.pop(client_ip, None)
    if not user.is_active:
        raise HTTPException(status_code=403, detail="账号已被禁用，请联系管理员")

    user.last_login = utc_now_naive()
    await db.commit()

    token = create_token(user.id, user.username, user.role)
    return TokenResponse(
        access_token=token,
        user_id=user.id,
        username=user.username,
        display_name=user.display_name or user.username,
        role=user.role,
    )


@router.get("/me", response_model=UserInfo)
async def get_me(user: User = Depends(get_current_user)):
    """获取当前用户信息"""
    return UserInfo(
        id=user.id,
        username=user.username,
        display_name=user.display_name or user.username,
        role=user.role,
        is_active=user.is_active,
    )


@router.get("/peers", response_model=list[PeerUserItem])
async def list_peers(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """获取团队活跃成员简要列表（用于预约共享选人等协作场景）"""
    result = await db.execute(
        select(User).where(User.is_active == True).order_by(User.id.asc())
    )
    return [
        PeerUserItem(
            id=u.id,
            username=u.username,
            display_name=u.display_name or u.username,
            role=u.role,
        )
        for u in result.scalars().all()
    ]


# ================================================================
#  权限信息查询 (所有角色可用)
# ================================================================


@router.get("/roles", response_model=list[RoleInfo])
async def list_roles(user: User = Depends(get_current_user)):
    """查看系统所有角色及其默认权限"""
    roles: list[RoleInfo] = []
    for role_name, perms in ROLE_PERMISSIONS.items():
        roles.append(
            RoleInfo(
                role=role_name,
                label=ROLE_LABELS.get(role_name, role_name),
                permissions=sorted(perms),
                can_apply=role_name not in (user.role, "ai_analyst"),
            )
        )
    return roles


class AiSubTokenRequest(BaseModel):
    expires_hours: int = 24


@router.post("/ai-sub-token")
async def issue_ai_subuser_token(
    body: AiSubTokenRequest = AiSubTokenRequest(),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """由当前登录用户派生一枚权限严格受限的『AI 只读分析子用户 (ai_analyst)』令牌，供外部或内置 AI 模型安全调用分析接口"""
    if getattr(user, "_is_ai_subuser", False):
        raise HTTPException(status_code=403, detail="AI 子用户令牌不能再次派生新令牌")

    parent_perms = await get_effective_permissions(user, db)
    sub_perms = sorted((parent_perms | {"ai:analyze"}) & AI_ANALYST_ALLOWED_PERMISSIONS)
    hours = max(1, min(168, int(body.expires_hours)))
    sub_tok = create_ai_subuser_token(user.id, user.username, expires_hours=hours)
    return {
        "access_token": sub_tok,
        "token_type": "bearer",
        "sub_role": "ai_analyst",
        "sub_role_label": ROLE_LABELS["ai_analyst"],
        "parent_user_id": user.id,
        "parent_username": user.username,
        "expires_hours": hours,
        "allowed_permissions": sub_perms,
        "blocked_actions": [
            "禁止在开发板上执行任何 SSH / Shell 命令或串口写入 (无 boards:exec)",
            "禁止加锁、解锁、新增、修改或删除开发板",
            "禁止创建、启动、停止或删除任何压测任务、批量矩阵与自动调参",
            "禁止修改受测 C 程序库、干扰方案库与大模型 API 密钥",
            "禁止创建或取消开发板预约时段，禁止读取用户与权限管理表",
        ],
    }


@router.get("/my-permissions")
async def my_permissions(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """查看当前用户的有效权限列表(角色+个体覆写)"""
    effective = await get_effective_permissions(user, db)
    role_base = ROLE_PERMISSIONS.get(user.role, set())

    details = []
    for pk in sorted(ALL_PERMISSIONS):
        has = pk in effective
        from_role = pk in role_base
        detail: dict[str, object] = {"key": pk, "label": PERMISSION_LABELS.get(pk, pk), "has": has}
        if has and not from_role:
            detail["source"] = "grant"
        elif not has and from_role:
            detail["source"] = "revoked"
        elif has and from_role:
            detail["source"] = "role"
        else:
            detail["source"] = None
        details.append(detail)

    return {
        "role": user.role,
        "role_label": ROLE_LABELS.get(user.role, user.role),
        "permissions": sorted(effective),
        "details": details,
        "all_permissions": ALL_PERMISSIONS,
    }


# ================================================================
#  权限申请 (可申请特定权限)
# ================================================================


@router.post("/apply-permission")
async def apply_permission(
    data: PermissionApply,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """申请权限 — 可以是整个角色升级或单个权限"""
    if data.requested_role in ROLE_PERMISSIONS:
        if data.requested_role == user.role:
            raise HTTPException(status_code=400, detail="不能申请与当前相同的角色")
        existing = await db.execute(
            select(PermissionRequest).where(
                PermissionRequest.user_id == user.id,
                PermissionRequest.requested_role == data.requested_role,
                PermissionRequest.status == "pending",
            )
        )
        if existing.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="已有相同的待审批申请")
        detail = f"角色升级: {user.role} → {data.requested_role}"
    elif data.requested_role in ALL_PERMISSIONS:
        effective = await get_effective_permissions(user, db)
        if data.requested_role in effective:
            raise HTTPException(status_code=400, detail="你已经拥有此权限")
        existing = await db.execute(
            select(PermissionRequest).where(
                PermissionRequest.user_id == user.id,
                PermissionRequest.requested_role == data.requested_role,
                PermissionRequest.status == "pending",
            )
        )
        if existing.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="已有相同权限的待审批申请")
        detail = f"申请权限: {PERMISSION_LABELS.get(data.requested_role, data.requested_role)}"
    else:
        raise HTTPException(status_code=400, detail=f"无效的申请目标: {data.requested_role}")

    req = PermissionRequest(
        user_id=user.id,
        requested_role=data.requested_role,
        reason=data.reason,
        status="pending",
        created_at=utc_now_naive(),
    )
    db.add(req)
    await db.commit()
    await db.refresh(req)
    return {"success": True, "request_id": req.id, "message": f"已提交: {detail}"}


@router.get("/my-permission-requests")
async def my_permission_requests(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """查看我的权限申请记录"""
    result = await db.execute(
        select(PermissionRequest)
        .where(PermissionRequest.user_id == user.id)
        .order_by(PermissionRequest.created_at.desc())
    )
    requests = result.scalars().all()
    return [
        {
            "id": r.id,
            "requested_role": r.requested_role,
            "reason": r.reason,
            "status": r.status,
            "review_comment": r.review_comment,
            "created_at": format_utc_iso(r.created_at) or "",
            "reviewed_at": format_utc_iso(r.reviewed_at),
        }
        for r in requests
    ]


# ================================================================
#  管理员 — 用户管理 & 审计日志
# ================================================================


@router.get("/users", response_model=list[UserListItem])
async def list_users(db: AsyncSession = Depends(get_db), admin: User = Depends(require_admin)):
    """（管理员）查看所有用户"""
    result = await db.execute(select(User).order_by(User.created_at.desc()))
    users = result.scalars().all()
    return [
        UserListItem(
            id=u.id,
            username=u.username,
            display_name=u.display_name or u.username,
            role=u.role,
            is_active=u.is_active,
            created_at=format_utc_iso(u.created_at) or "",
            last_login=format_utc_iso(u.last_login),
        )
        for u in users
    ]


@router.put("/users/{user_id}/role")
async def update_user_role(
    user_id: int,
    data: RoleUpdatePayload,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """（管理员）修改用户角色"""
    new_role = data.role
    valid_roles = list(ROLE_PERMISSIONS.keys())
    if new_role not in valid_roles:
        raise HTTPException(status_code=400, detail=f"无效的角色: {new_role}，可选: {valid_roles}")

    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="不能修改自己的角色")

    old_role = user.role
    user.role = new_role
    await db.commit()
    return {"success": True, "user_id": user_id, "old_role": old_role, "new_role": new_role}


@router.put("/users/{user_id}/status")
async def toggle_user_status(
    user_id: int,
    data: UserStatusPayload,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """（管理员）启用/禁用用户"""
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="不能操作自己的账号")

    user.is_active = data.is_active
    await db.commit()
    return {"success": True, "user_id": user_id, "is_active": data.is_active}


@router.get("/audit-logs", response_model=list[AuditLogItem])
async def list_audit_logs(
    board_id: int | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("boards:read")),
):
    """查看板卡操作与实验审计日志（团队成员可按板卡追溯历史，管理员可看全局）"""
    stmt = select(BoardAuditLog).order_by(BoardAuditLog.created_at.desc()).limit(limit)
    if board_id is not None:
        stmt = stmt.where(BoardAuditLog.board_id == board_id)
    result = await db.execute(stmt)
    logs = result.scalars().all()
    return [
        AuditLogItem(
            id=item.id,
            user_id=item.user_id,
            username=item.username,
            action=item.action,
            board_id=item.board_id,
            board_name=item.board_name or "",
            details=item.details or "",
            created_at=format_utc_iso(item.created_at) or "",
        )
        for item in logs
    ]


# ================================================================
#  管理员 — 权限审批
# ================================================================


@router.get("/permission-requests")
async def all_permission_requests(db: AsyncSession = Depends(get_db), admin: User = Depends(require_admin)):
    """（管理员）查看所有权限申请"""
    result = await db.execute(
        select(PermissionRequest).order_by(
            (PermissionRequest.status == "pending").desc(),
            PermissionRequest.created_at.desc(),
        )
    )
    reqs = result.scalars().all()
    return [
        {
            "id": r.id,
            "user_id": r.user_id,
            "requested_role": r.requested_role,
            "reason": r.reason,
            "status": r.status,
            "review_comment": r.review_comment,
            "created_at": format_utc_iso(r.created_at) or "",
            "reviewed_at": format_utc_iso(r.reviewed_at),
        }
        for r in reqs
    ]


@router.post("/review-permission")
async def review_permission(
    data: PermissionReview,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """（管理员）审批权限申请"""
    req = await db.get(PermissionRequest, data.request_id)
    if not req:
        raise HTTPException(status_code=404, detail="申请不存在")
    if req.status != "pending":
        raise HTTPException(status_code=400, detail="该申请已处理")

    if data.action == "approve":
        req.status = "approved"
        if req.requested_role in ROLE_PERMISSIONS:
            target = await db.get(User, req.user_id)
            if target:
                target.role = req.requested_role
        elif req.requested_role in ALL_PERMISSIONS:
            existing = await db.execute(
                select(UserPermissionOverride).where(
                    UserPermissionOverride.user_id == req.user_id,
                    UserPermissionOverride.permission_key == req.requested_role,
                )
            )
            override = existing.scalar_one_or_none()
            if override:
                override.action = "grant"
            else:
                db.add(
                    UserPermissionOverride(
                        user_id=req.user_id,
                        permission_key=req.requested_role,
                        action="grant",
                        granted_by=admin.id,
                        created_at=utc_now_naive(),
                    )
                )
    elif data.action == "reject":
        req.status = "rejected"
    else:
        raise HTTPException(status_code=400, detail="action 必须是 'approve' 或 'reject'")

    req.reviewed_by = admin.id
    req.review_comment = data.comment
    req.reviewed_at = utc_now_naive()
    await db.commit()

    return {"success": True, "request_id": req.id, "status": req.status}


# ================================================================
#  管理员 — 灵活管理任意用户的权限
# ================================================================


@router.get("/users/{user_id}/permissions")
async def get_user_permissions(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """（管理员）查看指定用户的完整权限详情（角色+覆写+所有权限状态）"""
    target = await db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")

    effective = await get_effective_permissions(target, db)
    role_base = ROLE_PERMISSIONS.get(target.role, set())

    overrides_result = await db.execute(
        select(UserPermissionOverride).where(UserPermissionOverride.user_id == user_id)
    )
    overrides = {o.permission_key: o.action for o in overrides_result.scalars().all()}

    details = []
    for pk in sorted(ALL_PERMISSIONS):
        has = pk in effective
        from_role = pk in role_base
        overridden = pk in overrides
        details.append(
            {
                "key": pk,
                "label": PERMISSION_LABELS.get(pk, pk),
                "has": has,
                "from_role": from_role,
                "overridden": overridden,
                "override_action": overrides.get(pk),
            }
        )

    return {
        "user_id": user_id,
        "username": target.username,
        "role": target.role,
        "role_label": ROLE_LABELS.get(target.role, target.role),
        "permissions": sorted(effective),
        "details": details,
        "all_permissions": ALL_PERMISSIONS,
    }


@router.post("/users/{user_id}/permissions/grant")
async def grant_permission(
    user_id: int,
    data: PermissionKeyPayload,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """（管理员）授予用户一项权限"""
    target = await db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")
    if target.id == admin.id:
        raise HTTPException(status_code=400, detail="不能操作自己")

    perm = data.permission
    if perm not in ALL_PERMISSIONS:
        raise HTTPException(status_code=400, detail=f"无效的权限: {perm}")

    effective = await get_effective_permissions(target, db)
    if perm in effective:
        raise HTTPException(status_code=400, detail="用户已拥有此权限")

    result = await db.execute(
        select(UserPermissionOverride).where(
            UserPermissionOverride.user_id == user_id,
            UserPermissionOverride.permission_key == perm,
        )
    )
    existing = result.scalar_one_or_none()
    if existing:
        existing.action = "grant"
    else:
        db.add(
            UserPermissionOverride(
                user_id=user_id,
                permission_key=perm,
                action="grant",
                granted_by=admin.id,
                created_at=utc_now_naive(),
            )
        )
    await db.commit()
    return {"success": True, "message": f"已授予权限: {PERMISSION_LABELS.get(perm, perm)}"}


@router.post("/users/{user_id}/permissions/revoke")
async def revoke_permission(
    user_id: int,
    data: PermissionKeyPayload,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """（管理员）收回用户一项权限"""
    target = await db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")
    if target.id == admin.id:
        raise HTTPException(status_code=400, detail="不能操作自己")

    perm = data.permission
    if perm not in ALL_PERMISSIONS:
        raise HTTPException(status_code=400, detail=f"无效的权限: {perm}")

    effective = await get_effective_permissions(target, db)
    if perm not in effective:
        raise HTTPException(status_code=400, detail="用户本来就没有此权限")

    result = await db.execute(
        select(UserPermissionOverride).where(
            UserPermissionOverride.user_id == user_id,
            UserPermissionOverride.permission_key == perm,
        )
    )
    existing = result.scalar_one_or_none()
    if existing:
        existing.action = "revoke"
    else:
        db.add(
            UserPermissionOverride(
                user_id=user_id,
                permission_key=perm,
                action="revoke",
                granted_by=admin.id,
                created_at=utc_now_naive(),
            )
        )
    await db.commit()
    return {"success": True, "message": f"已收回权限: {PERMISSION_LABELS.get(perm, perm)}"}


@router.post("/users/{user_id}/permissions/reset")
async def reset_permission(
    user_id: int,
    data: PermissionKeyPayload,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """（管理员）重置一项权限（删除覆写，恢复角色默认）"""
    target = await db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")

    perm = data.permission
    result = await db.execute(
        select(UserPermissionOverride).where(
            UserPermissionOverride.user_id == user_id,
            UserPermissionOverride.permission_key == perm,
        )
    )
    existing = result.scalar_one_or_none()
    if existing:
        await db.delete(existing)
        await db.commit()
        return {"success": True, "message": "覆写已删除，恢复角色默认"}
    return {"success": True, "message": "无覆写记录，无需操作"}
