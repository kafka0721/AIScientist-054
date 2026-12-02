"""登录鉴权、账号注册、团队邀请码加入、当前用户信息与演示角色切换接口。"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from ..auth import (
    ALL_ROLES,
    ROLE_LABELS,
    ROLE_LIBRARIAN,
    ROLE_RESEARCHER,
    ROLE_TEAM_LEAD,
    create_access_token,
    get_current_user,
    hash_password,
    record_audit,
    require_roles,
    verify_password,
)
from ..database import get_db
from ..models import Reminder, Team, User, generate_team_invite_code
from ..schemas import JoinTeamRequest, LoginRequest, LoginResponse, RegisterRequest, UserOut

router = APIRouter(prefix="/auth", tags=["认证与权限"])

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,64}$")


def _allocate_invite_code(db: Session, team_code: str) -> str:
    for _ in range(30):
        cand = generate_team_invite_code(team_code)
        if not db.query(Team.id).filter(func.upper(Team.invite_code) == cand.upper()).first():
            return cand
    return generate_team_invite_code("TEAM")


def _to_user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        full_name=user.full_name,
        role=user.role,
        role_label=ROLE_LABELS.get(user.role, user.role),
        team_id=user.team_id,
        team_name=user.team.name if user.team else ("全局治理中心" if user.role == ROLE_LIBRARIAN else ""),
        team_invite_code=(
            (user.team.invite_code or "")
            if (user.role == ROLE_TEAM_LEAD and user.team is not None)
            else ""
        ),
        is_active=user.is_active,
    )


@router.get("/public-teams")
def list_public_teams(db: Session = Depends(get_db)):
    """公开返回启用状态的研发团队基本列表（不含邀请码），供注册团队负责人时选择。"""
    rows = db.query(Team).filter(Team.status == "active").order_by(Team.id.asc()).all()
    return [
        {"id": t.id, "name": t.name, "code": t.code, "leader_name": t.leader_name}
        for t in rows
    ]


@router.post("/register", response_model=LoginResponse)
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    """用户自助注册并选择身份角色：
    - researcher（研发人员）：注册完成后 team_id=None，必须凭团队邀请码调用 /auth/join-team 加入研发团队；
    - team_lead（团队负责人）：可创建全新研发团队（自动生成专属邀请码）或归属已有活跃团队；
    - librarian（文献管理员）：归属全局治理中心（team_id=None），独立于各研发团队。
    """
    username = payload.username.strip()
    if not _USERNAME_RE.match(username):
        raise HTTPException(status_code=400, detail="用户名需为 3~64 位字母、数字、下划线、点或连字符")
    full_name = payload.full_name.strip()
    if not full_name:
        raise HTTPException(status_code=400, detail="请填写姓名")
    if payload.role not in ALL_ROLES:
        raise HTTPException(status_code=400, detail="请选择有效的身份角色（研发人员 / 团队负责人 / 文献管理员）")

    if db.query(User.id).filter(func.lower(User.username) == username.lower()).first():
        raise HTTPException(status_code=409, detail=f"用户名「{username}」已被注册，请更换用户名")

    assigned_team: Team | None = None
    if payload.role == ROLE_TEAM_LEAD:
        new_tname = payload.new_team_name.strip()
        if new_tname:
            raw_code = payload.new_team_code.strip().upper()
            if not raw_code:
                raw_code = re.sub(r"[^A-Z0-9]+", "", username.upper())[:8] or "TEAM"
                base_code = raw_code
                seq = 1
                while db.query(Team.id).filter(Team.code == raw_code).first():
                    seq += 1
                    raw_code = f"{base_code}{seq}"
            dup_tm = db.query(Team).filter(or_(Team.name == new_tname, Team.code == raw_code)).first()
            if dup_tm:
                raise HTTPException(status_code=409, detail=f"团队名称或编码已存在（{dup_tm.name} / {dup_tm.code}）")
            assigned_team = Team(
                name=new_tname,
                code=raw_code,
                invite_code=_allocate_invite_code(db, raw_code),
                description=f"由团队负责人 {full_name} 注册创建的研发团队",
                leader_name=full_name,
            )
            db.add(assigned_team)
            db.flush()
        elif payload.team_id is not None:
            tm = db.get(Team, payload.team_id)
            if not tm or tm.status != "active":
                raise HTTPException(status_code=404, detail="所选研发团队不存在或已停用")
            assigned_team = tm
        else:
            raise HTTPException(status_code=400, detail="团队负责人注册时请创建新团队或选择归属团队")

    user = User(
        username=username,
        password_hash=hash_password(payload.password),
        full_name=full_name,
        role=payload.role,
        team_id=assigned_team.id if assigned_team else None,
        is_active=True,
    )
    db.add(user)
    db.flush()
    if assigned_team is not None:
        user.team = assigned_team

    record_audit(
        db,
        user=user,
        action="register",
        resource_type="user",
        resource_id=user.id,
        detail=f"新用户 {user.full_name} 注册为【{ROLE_LABELS.get(user.role, user.role)}】"
        + (f"并绑定团队【{assigned_team.name}】（邀请码 {assigned_team.invite_code}）" if assigned_team else "（待邀请码加入团队）" if user.role == ROLE_RESEARCHER else "（全局治理中心）"),
        request=request,
    )
    db.commit()
    loaded = db.query(User).options(joinedload(User.team)).filter(User.id == user.id).first()
    token = create_access_token(loaded or user)
    return LoginResponse(access_token=token, user=_to_user_out(loaded or user))


@router.post("/join-team", response_model=LoginResponse)
def join_team_by_invite_code(
    payload: JoinTeamRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """普通研发人员注册完成后，凭团队邀请码加入对应研发团队。"""
    if user.role == ROLE_LIBRARIAN:
        raise HTTPException(status_code=403, detail="文献管理员隶属全局治理中心，不可加入研发团队")

    code = payload.invite_code.strip().upper()
    if not code:
        raise HTTPException(status_code=400, detail="请输入团队邀请码")

    target_team = db.query(Team).filter(func.upper(Team.invite_code) == code).first()
    if not target_team:
        raise HTTPException(status_code=404, detail="团队邀请码无效，请向团队负责人核对后重试")
    if target_team.status != "active":
        raise HTTPException(status_code=403, detail=f"团队「{target_team.name}」已停用，暂不可加入")

    if user.team_id is not None:
        if user.team_id == target_team.id:
            raise HTTPException(status_code=409, detail=f"您已加入「{target_team.name}」，无需重复加入")
        cur_team = db.get(Team, user.team_id)
        cur_name = cur_team.name if cur_team else f"#{user.team_id}"
        raise HTTPException(
            status_code=409,
            detail=f"您当前已归属「{cur_name}」，为严格保障团队笔记隐私隔离，不支持通过邀请码跨团队切换",
        )

    user.team_id = target_team.id
    user.team = target_team

    # 通知该团队的团队负责人有新成员加入
    leads = (
        db.query(User)
        .filter(User.team_id == target_team.id, User.role == ROLE_TEAM_LEAD, User.is_active.is_(True))
        .all()
    )
    for lead in leads:
        db.add(
            Reminder(
                user_id=lead.id,
                team_id=target_team.id,
                entity_type="team",
                entity_id=target_team.id,
                reminder_type="team_joined",
                message=f"【团队新成员加入】研发人员 {user.full_name}（{user.username}）已通过邀请码加入「{target_team.name}」。",
            )
        )

    record_audit(
        db,
        user=user,
        action="join_team",
        resource_type="team",
        resource_id=target_team.id,
        detail=f"{user.full_name} 通过邀请码 {code} 加入团队「{target_team.name}」",
        request=request,
    )
    db.commit()
    loaded = db.query(User).options(joinedload(User.team)).filter(User.id == user.id).first()
    token = create_access_token(loaded or user)
    return LoginResponse(access_token=token, user=_to_user_out(loaded or user))


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    user = (
        db.query(User)
        .options(joinedload(User.team))
        .filter(User.username == payload.username.strip())
        .first()
    )
    if not user or not verify_password(payload.password, user.password_hash):
        record_audit(
            db,
            user=None,
            action="login_failed",
            resource_type="user",
            resource_id=payload.username,
            status_code=401,
            detail="用户名或密码错误",
            request=request,
        )
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="该账号已被停用，请联系管理员")

    token = create_access_token(user)
    record_audit(
        db,
        user=user,
        action="login",
        resource_type="user",
        resource_id=user.id,
        detail=f"{user.full_name} 登录系统",
        request=request,
    )
    db.commit()
    return LoginResponse(access_token=token, user=_to_user_out(user))


@router.get("/me", response_model=UserOut)
def get_me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    loaded = db.query(User).options(joinedload(User.team)).filter(User.id == user.id).first()
    return _to_user_out(loaded or user)


@router.get("/demo-accounts")
def list_demo_accounts(db: Session = Depends(get_db)):
    """返回演示账号元数据，便于课程答辩快速切换不同角色与团队验证权限隔离。"""
    users = db.query(User).options(joinedload(User.team)).filter(User.is_active.is_(True)).order_by(User.id.asc()).all()
    hint_pw = {"admin": "admin123", "lead_its": "123456", "dev_its": "123456", "dev_its2": "123456", "dev_ai": "123456"}
    return [
        {
            "username": u.username,
            "password_hint": hint_pw.get(u.username, "123456"),
            "full_name": u.full_name,
            "role": u.role,
            "role_label": ROLE_LABELS.get(u.role, u.role),
            "team_name": u.team.name if u.team else ("全局治理中心" if u.role == ROLE_LIBRARIAN else ""),
        }
        for u in users
    ]


@router.get("/users")
def list_users(
    user: User = Depends(require_roles(ROLE_LIBRARIAN, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    q = db.query(User).options(joinedload(User.team)).order_by(User.id.asc())
    if user.role == ROLE_TEAM_LEAD and user.team_id is not None:
        q = q.filter(User.team_id == user.team_id)
    return [_to_user_out(u).model_dump() for u in q.all()]
