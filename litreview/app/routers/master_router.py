"""基础数据管理路由：团队、作者、主题（新增/编辑/停用/批量导入/条件查询/重复校验，严格 RBAC 隔离）。"""

from __future__ import annotations

import math

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..auth import (
    ROLE_LIBRARIAN,
    ROLE_TEAM_LEAD,
    bump_version_atomic,
    check_idempotency,
    get_current_user,
    get_idempotency_key,
    record_audit,
    require_roles,
)
from ..database import get_db
from ..models import (
    Author,
    Literature,
    Note,
    Reminder,
    SavedSearch,
    Team,
    Topic,
    User,
    generate_team_invite_code,
    literature_authors,
    literature_topics,
)
from ..schemas import (
    AuthorCreate,
    AuthorUpdate,
    MasterBatchImportRequest,
    TeamCreate,
    TeamUpdate,
    TopicCreate,
    TopicUpdate,
    VersionCommentRequest,
)

router = APIRouter(tags=["基础数据管理"])


def _paginate(query, page: int, page_size: int):
    total = query.count()
    rows = query.offset((page - 1) * page_size).limit(page_size).all()
    pages = max(1, math.ceil(total / page_size)) if total else 0
    return total, pages, rows


# ---------------------- 团队管理（全局治理：新增/停用/批量导入仅限文献管理员） ----------------------

def _gen_unique_invite_code(db: Session, team_code: str, used_codes: set[str] | None = None) -> str:
    for _ in range(30):
        cand = generate_team_invite_code(team_code)
        if used_codes is not None and cand in used_codes:
            continue
        if not db.query(Team.id).filter(func.upper(Team.invite_code) == cand.upper()).first():
            if used_codes is not None:
                used_codes.add(cand)
            return cand
    return generate_team_invite_code("TEAM")


@router.get("/teams")
def list_teams(
    q: str = "",
    status: str = "",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Team)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(Team.name.ilike(like), Team.code.ilike(like), Team.leader_name.ilike(like)))
    if status:
        query = query.filter(Team.status == status)
    total, pages, rows = _paginate(query.order_by(Team.id.asc()), page, page_size)
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "items": [
            {
                "id": t.id,
                "name": t.name,
                "code": t.code,
                "invite_code": (
                    (t.invite_code or "")
                    if (user.role == ROLE_LIBRARIAN or (user.role == ROLE_TEAM_LEAD and user.team_id == t.id))
                    else ""
                ),
                "description": t.description,
                "leader_name": t.leader_name,
                "status": t.status,
                "version": t.version,
                "created_at": t.created_at.isoformat(),
            }
            for t in rows
        ],
    }


@router.post("/teams")
def create_team(
    payload: TeamCreate,
    request: Request,
    idempotency_key: str | None = Depends(get_idempotency_key),
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    check_idempotency(db, idempotency_key, "create_team")
    name = payload.name.strip()
    code = payload.code.strip().upper()
    dup = db.query(Team).filter(or_(Team.name == name, Team.code == code)).first()
    if dup:
        raise HTTPException(status_code=409, detail=f"团队名称或编码已存在（{dup.name} / {dup.code}）")
    invite_code = _gen_unique_invite_code(db, code)
    team = Team(
        name=name,
        code=code,
        invite_code=invite_code,
        description=payload.description.strip(),
        leader_name=payload.leader_name.strip(),
    )
    db.add(team)
    db.flush()
    record_audit(
        db,
        user=user,
        action="create_team",
        resource_type="team",
        resource_id=team.id,
        idempotency_key=idempotency_key,
        detail=f"新建团队 {team.name}（邀请码 {team.invite_code}）",
        request=request,
    )
    db.commit()
    return {
        "id": team.id,
        "name": team.name,
        "code": team.code,
        "invite_code": team.invite_code,
        "status": team.status,
        "version": team.version,
    }


@router.post("/teams/{team_id}/regenerate-invite-code")
def regenerate_team_invite_code(
    team_id: int,
    request: Request,
    user: User = Depends(require_roles(ROLE_LIBRARIAN, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    """重置团队邀请码：文献管理员可重置任意团队，团队负责人仅可重置本团队邀请码。"""
    team = db.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=404, detail="团队不存在")
    if user.role == ROLE_TEAM_LEAD and user.team_id != team.id:
        raise HTTPException(status_code=403, detail="越权拦截：团队负责人仅可重置本团队的邀请码")
    old_code = team.invite_code or ""
    new_code = _gen_unique_invite_code(db, team.code, {old_code} if old_code else set())
    team.invite_code = new_code
    record_audit(
        db,
        user=user,
        action="regenerate_invite_code",
        resource_type="team",
        resource_id=team.id,
        detail=f"重置团队「{team.name}」邀请码：{old_code} → {new_code}",
        request=request,
    )
    db.commit()
    return {"id": team.id, "name": team.name, "invite_code": team.invite_code}


@router.put("/teams/{team_id}")
def update_team(
    team_id: int,
    payload: TeamUpdate,
    request: Request,
    user: User = Depends(require_roles(ROLE_LIBRARIAN, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    team = db.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=404, detail="团队不存在")
    if user.role == ROLE_TEAM_LEAD and user.team_id != team.id:
        raise HTTPException(status_code=403, detail="越权拦截：团队负责人只能维护本团队信息")
    if payload.status is not None and user.role != ROLE_LIBRARIAN:
        raise HTTPException(status_code=403, detail="权限不足：仅文献管理员可变更团队启停状态")

    if payload.name is not None and payload.name.strip() != team.name:
        if db.query(Team).filter(Team.name == payload.name.strip(), Team.id != team.id).first():
            raise HTTPException(status_code=409, detail="团队名称已存在")

    bump_version_atomic(db, Team, team, payload.version, f"团队「{team.name}」")
    if payload.name is not None:
        team.name = payload.name.strip()
    if payload.description is not None:
        team.description = payload.description.strip()
    if payload.leader_name is not None:
        team.leader_name = payload.leader_name.strip()
    if payload.status in {"active", "disabled"} and user.role == ROLE_LIBRARIAN:
        team.status = payload.status
    record_audit(db, user=user, action="update", resource_type="team", resource_id=team.id, detail=f"更新团队 {team.name}", request=request)
    db.commit()
    return {"id": team.id, "name": team.name, "status": team.status, "version": team.version}


@router.post("/teams/{team_id}/toggle-status")
def toggle_team_status(
    team_id: int,
    request: Request,
    payload: VersionCommentRequest | None = None,
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    team = db.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=404, detail="团队不存在")
    bump_version_atomic(db, Team, team, payload.version if payload else None, f"团队「{team.name}」")
    team.status = "disabled" if team.status == "active" else "active"
    record_audit(db, user=user, action="toggle_status", resource_type="team", resource_id=team.id, detail=f"切换团队状态为 {team.status}", request=request)
    db.commit()
    return {"id": team.id, "status": team.status, "version": team.version}


@router.delete("/teams/{team_id}")
def delete_team(
    team_id: int,
    request: Request,
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    """安全物理删除团队（文献管理员专属）：若已被成员/文献/笔记/检索方案/提醒引用则 409 拦截并提示改用停用。"""
    team = db.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=404, detail="团队不存在")

    refs: list[str] = []
    member_cnt = db.query(User).filter(User.team_id == team_id).count()
    if member_cnt:
        refs.append(f"成员 {member_cnt}")
    lit_cnt = db.query(Literature).filter(Literature.team_id == team_id).count()
    if lit_cnt:
        refs.append(f"文献 {lit_cnt}")
    note_cnt = db.query(Note).filter(Note.team_id == team_id).count()
    if note_cnt:
        refs.append(f"笔记 {note_cnt}")
    saved_cnt = db.query(SavedSearch).filter(SavedSearch.team_id == team_id).count()
    if saved_cnt:
        refs.append(f"检索方案 {saved_cnt}")
    rem_cnt = db.query(Reminder).filter(Reminder.team_id == team_id).count()
    if rem_cnt:
        refs.append(f"提醒 {rem_cnt}")

    if refs:
        raise HTTPException(
            status_code=409,
            detail=f"无法物理删除团队「{team.name}」：已被业务数据引用（{'、'.join(refs)}），为保障数据可追溯性请改用「停用」操作",
        )

    team_name, team_code = team.name, team.code
    db.delete(team)
    record_audit(
        db,
        user=user,
        action="delete_team",
        resource_type="team",
        resource_id=team_id,
        detail=f"安全删除未关联团队 {team_name} ({team_code})",
        request=request,
    )
    db.commit()
    return {"deleted": True, "id": team_id, "name": team_name}


@router.post("/teams/batch-import")
def batch_import_teams(
    payload: MasterBatchImportRequest,
    request: Request,
    idempotency_key: str | None = Depends(get_idempotency_key),
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    check_idempotency(db, idempotency_key, "batch_import_team")
    existing_names = {r[0] for r in db.query(Team.name).all()}
    existing_codes = {r[0] for r in db.query(Team.code).all()}
    used_invites = {r[0] for r in db.query(Team.invite_code).filter(Team.invite_code.isnot(None)).all() if r[0]}
    created, skipped = 0, 0
    for item in payload.items:
        name = str(item.get("name") or "").strip()
        code = str(item.get("code") or "").strip().upper()
        if not name or not code or name in existing_names or code in existing_codes:
            skipped += 1
            continue
        existing_names.add(name)
        existing_codes.add(code)
        inv = _gen_unique_invite_code(db, code, used_invites)
        db.add(Team(name=name, code=code, invite_code=inv, description=str(item.get("description") or "").strip(), leader_name=str(item.get("leader_name") or "").strip()))
        created += 1
    record_audit(
        db,
        user=user,
        action="batch_import_team",
        resource_type="team",
        idempotency_key=idempotency_key,
        detail=f"批量导入团队：新增 {created}，跳过重复 {skipped}",
        request=request,
    )
    db.commit()
    return {"created": created, "skipped": skipped}


# ---------------------- 作者管理（新增/编辑/批量导入：管理员 & 团队负责人；停用：仅管理员） ----------------------

@router.get("/authors")
def list_authors(
    q: str = "",
    status: str = "",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Author)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(Author.name.ilike(like), Author.affiliation.ilike(like), Author.orcid.ilike(like), Author.research_areas.ilike(like)))
    if status:
        query = query.filter(Author.status == status)
    total, pages, rows = _paginate(query.order_by(Author.id.desc()), page, page_size)
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "items": [
            {
                "id": a.id,
                "name": a.name,
                "orcid": a.orcid,
                "affiliation": a.affiliation,
                "email": a.email,
                "research_areas": a.research_areas,
                "status": a.status,
                "version": a.version,
                "created_at": a.created_at.isoformat(),
            }
            for a in rows
        ],
    }


@router.post("/authors")
def create_author(
    payload: AuthorCreate,
    request: Request,
    idempotency_key: str | None = Depends(get_idempotency_key),
    user: User = Depends(require_roles(ROLE_LIBRARIAN, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    check_idempotency(db, idempotency_key, "create_author")
    orcid = payload.orcid.strip() if payload.orcid and payload.orcid.strip() else None
    name = payload.name.strip()
    aff = payload.affiliation.strip()
    if orcid and db.query(Author).filter(Author.orcid == orcid).first():
        raise HTTPException(status_code=409, detail=f"作者 ORCID 已存在：{orcid}")
    if db.query(Author).filter(Author.name == name, Author.affiliation == aff).first():
        raise HTTPException(status_code=409, detail="同姓名且同机构的作者记录已存在")
    author = Author(
        name=name,
        orcid=orcid,
        affiliation=aff,
        email=payload.email.strip(),
        research_areas=payload.research_areas.strip(),
    )
    db.add(author)
    db.flush()
    record_audit(
        db,
        user=user,
        action="create_author",
        resource_type="author",
        resource_id=author.id,
        idempotency_key=idempotency_key,
        detail=f"新增作者 {author.name}",
        request=request,
    )
    db.commit()
    return {"id": author.id, "name": author.name, "orcid": author.orcid, "status": author.status, "version": author.version}


@router.put("/authors/{author_id}")
def update_author(
    author_id: int,
    payload: AuthorUpdate,
    request: Request,
    user: User = Depends(require_roles(ROLE_LIBRARIAN, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    author = db.get(Author, author_id)
    if not author:
        raise HTTPException(status_code=404, detail="作者不存在")
    if payload.status is not None and user.role != ROLE_LIBRARIAN:
        raise HTTPException(status_code=403, detail="权限不足：仅文献管理员可变更作者启停状态")

    new_orcid = (payload.orcid.strip() or None) if payload.orcid is not None else author.orcid
    if new_orcid and db.query(Author).filter(Author.orcid == new_orcid, Author.id != author.id).first():
        raise HTTPException(status_code=409, detail="ORCID 与其他作者冲突")
    new_name = payload.name.strip() if payload.name is not None else author.name
    new_aff = payload.affiliation.strip() if payload.affiliation is not None else author.affiliation
    if db.query(Author).filter(Author.name == new_name, Author.affiliation == new_aff, Author.id != author.id).first():
        raise HTTPException(status_code=409, detail="同姓名且同机构的作者记录已存在")

    bump_version_atomic(db, Author, author, payload.version, f"作者「{author.name}」")
    author.orcid = new_orcid
    author.name = new_name
    author.affiliation = new_aff
    if payload.email is not None:
        author.email = payload.email.strip()
    if payload.research_areas is not None:
        author.research_areas = payload.research_areas.strip()
    if payload.status in {"active", "disabled"} and user.role == ROLE_LIBRARIAN:
        author.status = payload.status
    record_audit(db, user=user, action="update", resource_type="author", resource_id=author.id, detail=f"编辑作者 {author.name}", request=request)
    db.commit()
    return {"id": author.id, "name": author.name, "status": author.status, "version": author.version}


@router.post("/authors/{author_id}/toggle-status")
def toggle_author_status(
    author_id: int,
    request: Request,
    payload: VersionCommentRequest | None = None,
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    author = db.get(Author, author_id)
    if not author:
        raise HTTPException(status_code=404, detail="作者不存在")
    bump_version_atomic(db, Author, author, payload.version if payload else None, f"作者「{author.name}」")
    author.status = "disabled" if author.status == "active" else "active"
    record_audit(db, user=user, action="toggle_status", resource_type="author", resource_id=author.id, detail=f"切换作者状态为 {author.status}", request=request)
    db.commit()
    return {"id": author.id, "status": author.status, "version": author.version}


@router.delete("/authors/{author_id}")
def delete_author(
    author_id: int,
    request: Request,
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    """安全物理删除作者（文献管理员专属）：若已关联文献则 409 拦截并提示改用停用。"""
    author = db.get(Author, author_id)
    if not author:
        raise HTTPException(status_code=404, detail="作者不存在")

    lit_cnt = db.query(literature_authors).filter(literature_authors.c.author_id == author_id).count()
    if lit_cnt:
        raise HTTPException(
            status_code=409,
            detail=f"无法物理删除作者「{author.name}」：已关联 {lit_cnt} 篇文献，为保障文献署名与可追溯性请改用「停用」操作",
        )

    author_name = author.name
    db.delete(author)
    record_audit(
        db,
        user=user,
        action="delete_author",
        resource_type="author",
        resource_id=author_id,
        detail=f"安全删除未关联作者 {author_name}",
        request=request,
    )
    db.commit()
    return {"deleted": True, "id": author_id, "name": author_name}


@router.post("/authors/batch-import")
def batch_import_authors(
    payload: MasterBatchImportRequest,
    request: Request,
    idempotency_key: str | None = Depends(get_idempotency_key),
    user: User = Depends(require_roles(ROLE_LIBRARIAN, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    check_idempotency(db, idempotency_key, "batch_import_author")
    existing_orcids = {r[0] for r in db.query(Author.orcid).filter(Author.orcid.is_not(None)).all()}
    existing_pairs = {(r[0], r[1]) for r in db.query(Author.name, Author.affiliation).all()}
    created, skipped = 0, 0
    for item in payload.items:
        name = str(item.get("name") or "").strip()
        if not name:
            skipped += 1
            continue
        orcid = str(item.get("orcid") or "").strip() or None
        aff = str(item.get("affiliation") or "").strip()
        if (orcid and orcid in existing_orcids) or (name, aff) in existing_pairs:
            skipped += 1
            continue
        if orcid:
            existing_orcids.add(orcid)
        existing_pairs.add((name, aff))
        db.add(
            Author(
                name=name,
                orcid=orcid,
                affiliation=aff,
                email=str(item.get("email") or "").strip(),
                research_areas=str(item.get("research_areas") or "").strip(),
            )
        )
        created += 1
    record_audit(
        db,
        user=user,
        action="batch_import_author",
        resource_type="author",
        idempotency_key=idempotency_key,
        detail=f"批量导入作者：新增 {created}，跳过重复 {skipped}",
        request=request,
    )
    db.commit()
    return {"created": created, "skipped": skipped}


# ---------------------- 主题管理（新增/编辑/批量导入：管理员 & 团队负责人；停用：仅管理员） ----------------------

@router.get("/topics")
def list_topics(
    q: str = "",
    status: str = "",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Topic)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(Topic.name.ilike(like), Topic.code.ilike(like), Topic.description.ilike(like)))
    if status:
        query = query.filter(Topic.status == status)
    total, pages, rows = _paginate(query.order_by(Topic.id.asc()), page, page_size)
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "items": [
            {
                "id": t.id,
                "name": t.name,
                "code": t.code,
                "parent_id": t.parent_id,
                "keywords": t.keywords or [],
                "description": t.description,
                "status": t.status,
                "version": t.version,
                "created_at": t.created_at.isoformat(),
            }
            for t in rows
        ],
    }


@router.post("/topics")
def create_topic(
    payload: TopicCreate,
    request: Request,
    idempotency_key: str | None = Depends(get_idempotency_key),
    user: User = Depends(require_roles(ROLE_LIBRARIAN, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    check_idempotency(db, idempotency_key, "create_topic")
    name = payload.name.strip()
    code = payload.code.strip().upper()
    if db.query(Topic).filter(or_(Topic.name == name, Topic.code == code)).first():
        raise HTTPException(status_code=409, detail="主题名称或编码已存在")
    if payload.parent_id is not None and not db.get(Topic, payload.parent_id):
        raise HTTPException(status_code=404, detail=f"上级主题 #{payload.parent_id} 不存在")
    topic = Topic(
        name=name,
        code=code,
        parent_id=payload.parent_id,
        keywords=payload.keywords,
        description=payload.description.strip(),
    )
    db.add(topic)
    db.flush()
    record_audit(
        db,
        user=user,
        action="create_topic",
        resource_type="topic",
        resource_id=topic.id,
        idempotency_key=idempotency_key,
        detail=f"新增主题 {topic.name}",
        request=request,
    )
    db.commit()
    return {"id": topic.id, "name": topic.name, "code": topic.code, "status": topic.status, "version": topic.version}


@router.put("/topics/{topic_id}")
def update_topic(
    topic_id: int,
    payload: TopicUpdate,
    request: Request,
    user: User = Depends(require_roles(ROLE_LIBRARIAN, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    topic = db.get(Topic, topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="主题不存在")
    if payload.status is not None and user.role != ROLE_LIBRARIAN:
        raise HTTPException(status_code=403, detail="权限不足：仅文献管理员可变更主题启停状态")
    if payload.name is not None and payload.name.strip() != topic.name:
        if db.query(Topic).filter(Topic.name == payload.name.strip(), Topic.id != topic.id).first():
            raise HTTPException(status_code=409, detail="主题名称已存在")
    if payload.parent_id is not None:
        if payload.parent_id == topic.id:
            raise HTTPException(status_code=400, detail="主题不能将自身设为上级主题")
        if not db.get(Topic, payload.parent_id):
            raise HTTPException(status_code=404, detail=f"上级主题 #{payload.parent_id} 不存在")

    bump_version_atomic(db, Topic, topic, payload.version, f"主题「{topic.name}」")
    if payload.name is not None:
        topic.name = payload.name.strip()
    if payload.parent_id is not None:
        topic.parent_id = payload.parent_id
    if payload.keywords is not None:
        topic.keywords = payload.keywords
    if payload.description is not None:
        topic.description = payload.description.strip()
    if payload.status in {"active", "disabled"} and user.role == ROLE_LIBRARIAN:
        topic.status = payload.status
    record_audit(db, user=user, action="update", resource_type="topic", resource_id=topic.id, detail=f"编辑主题 {topic.name}", request=request)
    db.commit()
    return {"id": topic.id, "name": topic.name, "status": topic.status, "version": topic.version}


@router.post("/topics/{topic_id}/toggle-status")
def toggle_topic_status(
    topic_id: int,
    request: Request,
    payload: VersionCommentRequest | None = None,
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    topic = db.get(Topic, topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="主题不存在")
    bump_version_atomic(db, Topic, topic, payload.version if payload else None, f"主题「{topic.name}」")
    topic.status = "disabled" if topic.status == "active" else "active"
    record_audit(db, user=user, action="toggle_status", resource_type="topic", resource_id=topic.id, detail=f"切换主题状态为 {topic.status}", request=request)
    db.commit()
    return {"id": topic.id, "status": topic.status, "version": topic.version}


@router.delete("/topics/{topic_id}")
def delete_topic(
    topic_id: int,
    request: Request,
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    """安全物理删除主题（文献管理员专属）：若已关联文献或存在子主题则 409 拦截并提示改用停用。"""
    topic = db.get(Topic, topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="主题不存在")

    refs: list[str] = []
    lit_cnt = db.query(literature_topics).filter(literature_topics.c.topic_id == topic_id).count()
    if lit_cnt:
        refs.append(f"关联文献 {lit_cnt} 篇")
    child_cnt = db.query(Topic).filter(Topic.parent_id == topic_id).count()
    if child_cnt:
        refs.append(f"下级子主题 {child_cnt} 个")

    if refs:
        raise HTTPException(
            status_code=409,
            detail=f"无法物理删除主题「{topic.name}」：已被业务数据引用（{'、'.join(refs)}），为保障分类标引可追溯性请改用「停用」操作",
        )

    topic_name, topic_code = topic.name, topic.code
    db.delete(topic)
    record_audit(
        db,
        user=user,
        action="delete_topic",
        resource_type="topic",
        resource_id=topic_id,
        detail=f"安全删除未关联主题 {topic_name} ({topic_code})",
        request=request,
    )
    db.commit()
    return {"deleted": True, "id": topic_id, "name": topic_name}


@router.post("/topics/batch-import")
def batch_import_topics(
    payload: MasterBatchImportRequest,
    request: Request,
    idempotency_key: str | None = Depends(get_idempotency_key),
    user: User = Depends(require_roles(ROLE_LIBRARIAN, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    check_idempotency(db, idempotency_key, "batch_import_topic")
    existing_names = {r[0] for r in db.query(Topic.name).all()}
    existing_codes = {r[0] for r in db.query(Topic.code).all()}
    created, skipped = 0, 0
    for item in payload.items:
        name = str(item.get("name") or "").strip()
        code = str(item.get("code") or "").strip().upper()
        if not name or not code or name in existing_names or code in existing_codes:
            skipped += 1
            continue
        existing_names.add(name)
        existing_codes.add(code)
        kws = item.get("keywords") or []
        if isinstance(kws, str):
            kws = [k.strip() for k in kws.split(",") if k.strip()]
        db.add(Topic(name=name, code=code, keywords=kws, description=str(item.get("description") or "").strip()))
        created += 1
    record_audit(
        db,
        user=user,
        action="batch_import_topic",
        resource_type="topic",
        idempotency_key=idempotency_key,
        detail=f"批量导入主题：新增 {created}，跳过重复 {skipped}",
        request=request,
    )
    db.commit()
    return {"created": created, "skipped": skipped}
