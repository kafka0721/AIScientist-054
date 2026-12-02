"""RBAC 鉴权、团队隔离校验、乐观锁、幂等防重与审计日志助手。"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Callable

import bcrypt
import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import settings
from .database import get_db
from .models import AuditLog, User, WorkflowTransition

ROLE_RESEARCHER = "researcher"
ROLE_LIBRARIAN = "librarian"
ROLE_TEAM_LEAD = "team_lead"
ALL_ROLES = (ROLE_RESEARCHER, ROLE_LIBRARIAN, ROLE_TEAM_LEAD)

ROLE_LABELS = {
    ROLE_RESEARCHER: "研发人员",
    ROLE_LIBRARIAN: "文献管理员",
    ROLE_TEAM_LEAD: "团队负责人",
}

bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(raw: str) -> str:
    return bcrypt.hashpw(raw.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(raw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(raw.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "username": user.username,
        "role": user.role,
        "team_id": user.team_id,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=settings.jwt_expire_hours)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def normalize_title(title: str) -> str:
    cleaned = re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]+", " ", title.strip().lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def normalize_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    cleaned = doi.strip().lower()
    cleaned = re.sub(r"^https?://(dx\.)?doi\.org/", "", cleaned)
    return cleaned or None


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录系统获取访问令牌")
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
        )
        user_id = int(payload["sub"])
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录凭证无效或已过期") from exc
    user = db.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号不存在或已停用")
    return user


def require_roles(*allowed_roles: str) -> Callable[[User], User]:
    def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed_roles:
            allowed_text = " / ".join(ROLE_LABELS.get(r, r) for r in allowed_roles)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"权限不足：当前角色【{ROLE_LABELS.get(user.role, user.role)}】无权执行此操作，需要【{allowed_text}】权限",
            )
        return user

    return _checker


def assert_team_note_access(user: User, team_id: int) -> None:
    """硬性规则：笔记仅团队内可见，文献管理员不涉入研发团队私有笔记，跨团队访问一律 403 越权拦截。"""
    if user.role == ROLE_LIBRARIAN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="权限不足：文献管理员负责全局文献与系统治理，无权访问各研发团队私有笔记",
        )
    if user.team_id is None or user.team_id != team_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="越权拦截：该笔记属于其他研发团队，系统规则限定笔记仅团队内可见",
        )


def check_optimistic_lock(entity_version: int, expected_version: int | None, entity_label: str) -> None:
    """并发冲突检测：版本号不匹配则拦截并提示刷新重试。"""
    if expected_version is not None and entity_version != expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"并发编辑冲突：{entity_label}已被他人更新（当前版本 v{entity_version}，提交版本 v{expected_version}），请刷新后重试",
        )


def bump_version_atomic(
    db: Session,
    model_cls: type,
    entity: object,
    expected_version: int | None,
    entity_label: str,
) -> int:
    """原子乐观锁校验并递增版本号：先在数据库执行条件 UPDATE 占用行锁，消除并发覆盖窗口。"""
    current_ver = int(getattr(entity, "version"))
    check_optimistic_lock(current_ver, expected_version, entity_label)
    target_ver = expected_version if expected_version is not None else current_ver
    entity_id = getattr(entity, "id")
    updated = (
        db.query(model_cls)
        .filter(model_cls.id == entity_id, model_cls.version == target_ver)
        .update({model_cls.version: target_ver + 1}, synchronize_session=False)
    )
    if updated != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"并发编辑冲突：{entity_label}已被其他并发请求更新，请刷新后重试",
        )
    new_ver = target_ver + 1
    setattr(entity, "version", new_ver)
    return new_ver


def check_idempotency(
    db: Session,
    idempotency_key: str | None,
    action: str,
) -> None:
    """防重复提交校验：同一幂等键重复提交时拦截。"""
    if not idempotency_key:
        return
    exists = (
        db.query(AuditLog.id)
        .filter(
            AuditLog.idempotency_key == idempotency_key.strip(),
            AuditLog.action == action,
            AuditLog.status_code < 400,
        )
        .first()
    )
    if exists is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"检测到重复提交（幂等键 {idempotency_key} 已处理），操作已拦截",
        )


def get_idempotency_key(x_idempotency_key: str | None = Header(default=None)) -> str | None:
    return x_idempotency_key.strip() if x_idempotency_key else None


def record_transition(
    db: Session,
    *,
    entity_type: str,
    entity_id: int,
    from_status: str,
    to_status: str,
    action: str,
    user: User | None,
    comment: str = "",
) -> WorkflowTransition:
    row = WorkflowTransition(
        entity_type=entity_type,
        entity_id=entity_id,
        from_status=from_status,
        to_status=to_status,
        action=action,
        operator_id=user.id if user else None,
        operator_name=user.full_name if user else "system-scheduler",
        comment=comment,
    )
    db.add(row)
    return row


def record_audit(
    db: Session,
    *,
    user: User | None,
    action: str,
    resource_type: str,
    resource_id: str | int = "",
    detail: str = "",
    status_code: int = 200,
    idempotency_key: str | None = None,
    request: Request | None = None,
) -> AuditLog:
    ip = request.client.host if (request and request.client) else "127.0.0.1"
    log = AuditLog(
        user_id=user.id if user else None,
        username=user.username if user else "system",
        user_role=user.role if user else "system",
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id),
        idempotency_key=idempotency_key,
        status_code=status_code,
        detail=detail,
        ip_address=ip,
    )
    db.add(log)
    return log
