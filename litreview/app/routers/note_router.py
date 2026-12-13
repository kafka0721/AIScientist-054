"""团队笔记与综述线索共享路由。

核心权限与流转规则：
1. 硬性团队隔离：文献管理员与跨团队用户一律 403 越权拦截。
2. 团队负责人撰写/导入的笔记直接定稿发布（workflow_status = "approved"），全团队可见。
3. 普通研发人员撰写的笔记初始为草稿（draft），提交审核（submitted）后进入团队负责人审批区；
   审核通过（approved）前仅「作者本人 + 本团队负责人」可见，同组其他成员不可见。
4. 已批准共享的成员笔记锁定不可直接篡改；作者若需修改须先「申请修改」（edit_requested）报负责人审批：
   - 负责人「同意修改」（approve_edit）→ 退回 draft 修订态，立刻撤出团队共享区，变为仅作者与负责人可见；
     修订完成后按 draft → submitted → approved 再次提交审批。
   - 负责人「拒绝修改」（reject_edit）→ 恢复 approved，保持原已共享定稿版本。
"""

from __future__ import annotations

import math
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from ..auth import (
    ROLE_RESEARCHER,
    ROLE_TEAM_LEAD,
    assert_team_note_access,
    bump_version_atomic,
    check_idempotency,
    get_idempotency_key,
    record_audit,
    record_transition,
    require_roles,
)
from ..config import settings
from ..database import get_db
from ..models import Literature, Note, Reminder, User, WorkflowTransition
from ..schemas import (
    MasterBatchImportRequest,
    NoteCreate,
    NoteUpdate,
    NoteWorkflowActionRequest,
    VersionCommentRequest,
)

router = APIRouter(prefix="/notes", tags=["团队笔记与综述共享"])

SHARED_VISIBLE_STATUSES = ("approved", "edit_requested")
PENDING_APPROVAL_STATUSES = ("submitted", "edit_requested")
HALF_FINISHED_STATUSES = ("draft", "submitted", "rejected", "withdrawn")
LEAD_HISTORY_STATUSES = ("rejected", "withdrawn")


def _serialize_note(n: Note) -> dict:
    return {
        "id": n.id,
        "title": n.title,
        "content": n.content,
        "literature_id": n.literature_id,
        "literature_title": n.literature.title if n.literature else "",
        "team_id": n.team_id,
        "team_name": n.team.name if n.team else "",
        "author_user_id": n.author_user_id,
        "author_name": n.author_user.full_name if n.author_user else "",
        "note_type": n.note_type,
        "evidence_anchors": n.evidence_anchors or [],
        "attachment_path": n.attachment_path,
        "workflow_status": n.workflow_status,
        "review_comment": n.review_comment,
        "status": n.status,
        "version": n.version,
        "created_at": n.created_at.isoformat(),
        "updated_at": n.updated_at.isoformat(),
    }


def _assert_note_visibility(user: User, note: Note) -> None:
    """三层可见性隔离：
    - draft（个人草稿/修订中）：仅作者本人可见（团队负责人与同组其他成员均不可见，须点击「提交审核」后负责人才能看到）。
    - submitted（待审批）：仅作者本人 + 本团队负责人可见，同组其他成员不可见。
    - approved（已批准共享）：本团队全体成员可见。
    """
    assert_team_note_access(user, note.team_id)
    if user.role == ROLE_TEAM_LEAD:
        if note.workflow_status == "draft" and note.author_user_id != user.id:
            raise HTTPException(
                status_code=403,
                detail="该笔记正处于成员个人草稿/修订阶段，尚未点击「提交审核」，目前仅作者本人可见",
            )
        return
    if user.role == ROLE_RESEARCHER:
        if note.status != "active":
            raise HTTPException(status_code=403, detail="权限不足：该笔记已停用，普通成员无权查看")
        if note.author_user_id != user.id and note.workflow_status not in SHARED_VISIBLE_STATUSES:
            raise HTTPException(
                status_code=403,
                detail="越权拦截：该笔记尚未通过团队负责人审核共享（或正在修订中），普通成员无权查看",
            )


def _assert_researcher_editable_state(user: User, note: Note) -> None:
    """普通研发人员仅可编辑/上传附件至本人处于 draft 草稿状态的笔记；已共享笔记必须先向负责人申请修改。"""
    if user.role == ROLE_TEAM_LEAD:
        return
    if note.author_user_id != user.id:
        raise HTTPException(status_code=403, detail="权限不足：仅笔记作者本人或本团队负责人可修改")
    if note.workflow_status == "approved":
        raise HTTPException(
            status_code=403,
            detail="已批准共享的笔记不可直接编辑，请先点击「申请修改」经团队负责人同意退回草稿后再修订",
        )
    if note.workflow_status == "edit_requested":
        raise HTTPException(
            status_code=403,
            detail="修改申请正在等待团队负责人审批，获批同意修改后方可编辑",
        )
    if note.workflow_status == "submitted":
        raise HTTPException(
            status_code=403,
            detail="笔记正在等待团队负责人审核，请先撤回或等待审核结果后再编辑",
        )
    if note.workflow_status != "draft":
        raise HTTPException(
            status_code=403,
            detail="当前状态不可直接编辑，请先点击「重开编辑」退回草稿后再修改",
        )


def _notify_team_leads(db: Session, *, team_id: int, entity_id: int, reminder_type: str, message: str) -> None:
    leads = (
        db.query(User)
        .filter(User.team_id == team_id, User.role == ROLE_TEAM_LEAD, User.is_active.is_(True))
        .all()
    )
    if leads:
        for lead in leads:
            db.add(
                Reminder(
                    user_id=lead.id,
                    team_id=team_id,
                    entity_type="note",
                    entity_id=entity_id,
                    reminder_type=reminder_type,
                    message=message,
                )
            )
    else:
        db.add(
            Reminder(
                user_id=None,
                team_id=team_id,
                entity_type="note",
                entity_id=entity_id,
                reminder_type=reminder_type,
                message=message,
            )
        )


@router.get("")
def list_team_notes(
    q: str = "",
    note_type: str = "",
    literature_id: int | None = None,
    workflow_status: str = "",
    status: str = "active",
    scope: str = "",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: User = Depends(require_roles(ROLE_RESEARCHER, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    if user.team_id is None:
        return {"total": 0, "page": page, "page_size": page_size, "pages": 0, "items": []}

    query = (
        db.query(Note)
        .options(joinedload(Note.literature), joinedload(Note.team), joinedload(Note.author_user))
        .filter(Note.team_id == user.team_id)
    )

    if user.role == ROLE_RESEARCHER:
        # 普通成员强制只看启用态笔记，且严格区分「本团队正式共享库」与「本人未发布草稿」
        query = query.filter(Note.status == "active")
        if scope in {"pending", "drafts"}:
            raise HTTPException(status_code=403, detail="权限不足：仅团队负责人可查看全组成员审批队列或草稿库")
        if scope == "shared":
            query = query.filter(Note.workflow_status.in_(SHARED_VISIBLE_STATUSES))
        elif scope == "mine":
            query = query.filter(
                Note.author_user_id == user.id,
                Note.workflow_status.in_(HALF_FINISHED_STATUSES),
            )
        else:
            query = query.filter(
                or_(
                    Note.workflow_status.in_(SHARED_VISIBLE_STATUSES),
                    Note.author_user_id == user.id,
                )
            )
    else:
        # 团队负责人：绝不展示成员尚未提交审核的 draft 草稿；严格区分待审批队列（submitted / edit_requested）、正式共享库（approved）、已驳回/撤回历史
        query = query.filter(or_(Note.workflow_status != "draft", Note.author_user_id == user.id))
        eff_status = "" if status in {"", "all"} else status
        if scope == "pending":
            query = query.filter(Note.status == "active", Note.workflow_status.in_(PENDING_APPROVAL_STATUSES))
        elif scope == "shared":
            query = query.filter(Note.workflow_status == "approved")
            if eff_status:
                query = query.filter(Note.status == eff_status)
        elif scope == "drafts":
            query = query.filter(Note.workflow_status.in_(LEAD_HISTORY_STATUSES))
            if eff_status:
                query = query.filter(Note.status == eff_status)
        else:
            if eff_status:
                query = query.filter(Note.status == eff_status)

    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(Note.title.ilike(like), Note.content.ilike(like)))
    if note_type:
        query = query.filter(Note.note_type == note_type)
    if literature_id is not None:
        query = query.filter(Note.literature_id == literature_id)
    if workflow_status:
        query = query.filter(Note.workflow_status == workflow_status)

    total = query.count()
    rows = query.order_by(Note.updated_at.desc(), Note.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    pages = max(1, math.ceil(total / page_size)) if total else 0
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "team_id": user.team_id,
        "items": [_serialize_note(n) for n in rows],
    }


@router.get("/{note_id}")
def get_note_detail(
    note_id: int,
    user: User = Depends(require_roles(ROLE_RESEARCHER, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    note = (
        db.query(Note)
        .options(joinedload(Note.literature), joinedload(Note.team), joinedload(Note.author_user))
        .filter(Note.id == note_id)
        .first()
    )
    if not note:
        raise HTTPException(status_code=404, detail="笔记不存在")
    _assert_note_visibility(user, note)

    transitions = (
        db.query(WorkflowTransition)
        .filter(WorkflowTransition.entity_type == "note", WorkflowTransition.entity_id == note.id)
        .order_by(WorkflowTransition.created_at.desc())
        .all()
    )
    data = _serialize_note(note)
    data["transitions"] = [
        {
            "id": tr.id,
            "from_status": tr.from_status,
            "to_status": tr.to_status,
            "action": tr.action,
            "operator_name": tr.operator_name,
            "comment": tr.comment,
            "created_at": tr.created_at.isoformat(),
        }
        for tr in transitions
    ]
    return data


@router.post("")
def create_note(
    payload: NoteCreate,
    request: Request,
    idempotency_key: str | None = Depends(get_idempotency_key),
    user: User = Depends(require_roles(ROLE_RESEARCHER, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    check_idempotency(db, idempotency_key, "create_note")
    if user.team_id is None:
        raise HTTPException(status_code=400, detail="当前账号尚未加入研发团队，请先输入团队邀请码加入团队后再创建团队笔记")
    if payload.literature_id is not None and not db.get(Literature, payload.literature_id):
        raise HTTPException(status_code=404, detail="关联文献不存在")

    clean_title = payload.title.strip()
    dup = (
        db.query(Note)
        .filter(Note.team_id == user.team_id, Note.title == clean_title, Note.status == "active")
        .first()
    )
    if dup:
        raise HTTPException(status_code=409, detail=f"笔记重复拦截：本团队已存在同名有效笔记 #{dup.id}《{dup.title}》")

    is_lead = user.role == ROLE_TEAM_LEAD
    init_status = "approved" if is_lead else "draft"
    note = Note(
        title=clean_title,
        content=payload.content.strip(),
        literature_id=payload.literature_id,
        team_id=user.team_id,
        author_user_id=user.id,
        note_type=payload.note_type,
        evidence_anchors=[a.model_dump() for a in payload.evidence_anchors],
        workflow_status=init_status,
        reviewed_by=user.id if is_lead else None,
        review_comment="团队负责人直接定稿发布" if is_lead else "",
    )
    db.add(note)
    db.flush()
    record_transition(
        db,
        entity_type="note",
        entity_id=note.id,
        from_status="",
        to_status=init_status,
        action="publish" if is_lead else "create",
        user=user,
        comment=(
            "团队负责人直接发布定稿，全团队成员立即可见"
            if is_lead
            else "创建团队笔记草稿（审批通过前仅作者本人与团队负责人可见）"
        ),
    )
    record_audit(
        db,
        user=user,
        action="create_note",
        resource_type="note",
        resource_id=note.id,
        idempotency_key=idempotency_key,
        detail=f"新建团队笔记《{note.title}》（初始状态：{init_status}）",
        request=request,
    )
    db.commit()
    db.refresh(note)
    loaded = db.query(Note).options(joinedload(Note.literature), joinedload(Note.team), joinedload(Note.author_user)).filter(Note.id == note.id).first()
    return _serialize_note(loaded or note)


@router.post("/batch-import")
def batch_import_notes(
    payload: MasterBatchImportRequest,
    request: Request,
    idempotency_key: str | None = Depends(get_idempotency_key),
    user: User = Depends(require_roles(ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    """批量导入本团队笔记/综述线索（仅团队负责人，导入即直接定稿共享，按团队内标题自动去重）。"""
    check_idempotency(db, idempotency_key, "batch_import_note")
    if user.team_id is None:
        raise HTTPException(status_code=400, detail="当前账号未归属研发团队，无法批量导入团队笔记")

    existing_titles = {
        r[0]
        for r in db.query(Note.title).filter(Note.team_id == user.team_id, Note.status == "active").all()
    }
    valid_lit_ids = {r[0] for r in db.query(Literature.id).all()}
    allowed_types = {"reading_note", "review_clue", "method_comparison", "ai_synthesis"}
    created, skipped = 0, 0
    for item in payload.items:
        title = str(item.get("title") or "").strip()
        content = str(item.get("content") or "").strip()
        if not title or not content or title in existing_titles:
            skipped += 1
            continue
        lit_id_raw = item.get("literature_id")
        lit_id: int | None = None
        if lit_id_raw not in (None, ""):
            try:
                lit_id = int(lit_id_raw)
            except (TypeError, ValueError):
                skipped += 1
                continue
            if lit_id not in valid_lit_ids:
                skipped += 1
                continue
        note_type = str(item.get("note_type") or "reading_note").strip()
        if note_type not in allowed_types:
            note_type = "reading_note"
        existing_titles.add(title)
        anchors = item.get("evidence_anchors") if isinstance(item.get("evidence_anchors"), list) else []
        n = Note(
            title=title,
            content=content,
            literature_id=lit_id,
            team_id=user.team_id,
            author_user_id=user.id,
            note_type=note_type,
            evidence_anchors=anchors,
            workflow_status="approved",
            reviewed_by=user.id,
            review_comment="团队负责人批量导入直接定稿",
        )
        db.add(n)
        db.flush()
        record_transition(
            db,
            entity_type="note",
            entity_id=n.id,
            from_status="",
            to_status="approved",
            action="batch_import",
            user=user,
            comment="团队负责人批量导入并直接定稿共享",
        )
        created += 1

    record_audit(
        db,
        user=user,
        action="batch_import_note",
        resource_type="note",
        idempotency_key=idempotency_key,
        detail=f"批量导入本团队笔记：新增 {created}（直接定稿），跳过重复/无效 {skipped}",
        request=request,
    )
    db.commit()
    return {"created": created, "skipped": skipped}


@router.put("/{note_id}")
def update_note(
    note_id: int,
    payload: NoteUpdate,
    request: Request,
    user: User = Depends(require_roles(ROLE_RESEARCHER, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    note = db.get(Note, note_id)
    if not note:
        raise HTTPException(status_code=404, detail="笔记不存在")
    assert_team_note_access(user, note.team_id)
    _assert_researcher_editable_state(user, note)
    if payload.status is not None and user.role != ROLE_TEAM_LEAD:
        raise HTTPException(status_code=403, detail="权限不足：仅本团队负责人可停用或启用团队笔记")
    if payload.literature_id is not None and not db.get(Literature, payload.literature_id):
        raise HTTPException(status_code=404, detail=f"关联文献 #{payload.literature_id} 不存在")
    if payload.title is not None:
        clean_title = payload.title.strip()
        if clean_title != note.title:
            dup = (
                db.query(Note)
                .filter(
                    Note.team_id == note.team_id,
                    Note.title == clean_title,
                    Note.status == "active",
                    Note.id != note.id,
                )
                .first()
            )
            if dup:
                raise HTTPException(status_code=409, detail=f"笔记重复拦截：本团队已存在同名笔记 #{dup.id}")

    bump_version_atomic(db, Note, note, payload.version, f"笔记「{note.title[:24]}」")
    if payload.title is not None:
        note.title = payload.title.strip()
    if payload.content is not None:
        note.content = payload.content.strip()
    if payload.literature_id is not None:
        note.literature_id = payload.literature_id
    if payload.note_type is not None:
        note.note_type = payload.note_type
    if payload.evidence_anchors is not None:
        note.evidence_anchors = [a.model_dump() for a in payload.evidence_anchors]
    if payload.status in {"active", "disabled"} and user.role == ROLE_TEAM_LEAD:
        note.status = payload.status

    record_transition(db, entity_type="note", entity_id=note.id, from_status=note.workflow_status, to_status=note.workflow_status, action="update", user=user, comment=payload.comment or "编辑笔记内容")
    record_audit(db, user=user, action="update", resource_type="note", resource_id=note.id, detail=f"更新笔记《{note.title}》", request=request)
    db.commit()
    loaded = db.query(Note).options(joinedload(Note.literature), joinedload(Note.team), joinedload(Note.author_user)).filter(Note.id == note.id).first()
    return _serialize_note(loaded or note)


@router.post("/{note_id}/toggle-status")
def toggle_note_status(
    note_id: int,
    request: Request,
    payload: VersionCommentRequest | None = None,
    user: User = Depends(require_roles(ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    note = db.get(Note, note_id)
    if not note:
        raise HTTPException(status_code=404, detail="笔记不存在")
    assert_team_note_access(user, note.team_id)
    bump_version_atomic(db, Note, note, payload.version if payload else None, f"笔记「{note.title[:24]}」")
    note.status = "disabled" if note.status == "active" else "active"
    comment = (payload.comment.strip() if payload and payload.comment else "") or f"切换团队笔记状态为 {note.status}"
    record_transition(db, entity_type="note", entity_id=note.id, from_status=note.workflow_status, to_status=note.workflow_status, action="toggle_status", user=user, comment=comment)
    record_audit(db, user=user, action="toggle_status", resource_type="note", resource_id=note.id, detail=comment, request=request)
    db.commit()
    return {"id": note.id, "status": note.status, "version": note.version}


@router.post("/{note_id}/workflow")
def transition_note_workflow(
    note_id: int,
    payload: NoteWorkflowActionRequest,
    request: Request,
    user: User = Depends(require_roles(ROLE_RESEARCHER, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    note = db.get(Note, note_id)
    if not note:
        raise HTTPException(status_code=404, detail="笔记不存在")
    assert_team_note_access(user, note.team_id)

    action = payload.action
    comment = payload.comment.strip()
    prev = note.workflow_status

    # 1. 仅团队负责人可执行的审批类动作
    if action in {"approve", "reject", "approve_edit", "reject_edit"}:
        if user.role != ROLE_TEAM_LEAD:
            raise HTTPException(status_code=403, detail="权限不足：仅本团队负责人可执行发布审批与修改申请审批")

    # 2. 成员流转归属校验与状态合法性校验
    if action == "submit":
        if user.role != ROLE_TEAM_LEAD and note.author_user_id != user.id:
            raise HTTPException(status_code=403, detail="权限不足：仅笔记作者本人或本团队负责人可提交审核")
        if prev != "draft":
            raise HTTPException(status_code=400, detail=f"仅草稿（draft）状态的笔记可提交审核，当前状态为 {prev}")
        new_status = "submitted"
    elif action == "approve":
        if prev != "submitted":
            raise HTTPException(status_code=400, detail=f"仅成员已点击「提交审核」（submitted）的笔记可批准共享，当前状态为 {prev}")
        new_status = "approved"
    elif action == "reject":
        if prev != "submitted":
            raise HTTPException(status_code=400, detail=f"仅待审批（submitted）状态的笔记可执行驳回，当前状态为 {prev}")
        new_status = "rejected"
    elif action == "request_edit":
        if note.author_user_id != user.id:
            raise HTTPException(status_code=403, detail="权限不足：仅笔记作者本人可向团队负责人申请修改已共享笔记")
        if user.role == ROLE_TEAM_LEAD:
            raise HTTPException(status_code=400, detail="团队负责人可直接编辑本团队已共享笔记，无需提交修改申请")
        if prev != "approved":
            raise HTTPException(status_code=400, detail=f"仅已批准共享（approved）的笔记需要申请修改，当前状态为 {prev}")
        new_status = "edit_requested"
    elif action == "approve_edit":
        if prev != "edit_requested":
            raise HTTPException(status_code=400, detail=f"当前状态（{prev}）未发起修改申请，无法同意修改")
        # 同意修改：立刻退回 draft 修订态，从团队共享库撤出，变为仅作者本人与负责人可见
        new_status = "draft"
    elif action == "reject_edit":
        if prev != "edit_requested":
            raise HTTPException(status_code=400, detail=f"当前状态（{prev}）未发起修改申请，无法拒绝修改")
        # 拒绝修改：恢复 approved，保持原正式共享状态
        new_status = "approved"
    elif action == "withdraw":
        if user.role != ROLE_TEAM_LEAD:
            if note.author_user_id != user.id:
                raise HTTPException(status_code=403, detail="权限不足：仅笔记作者本人或本团队负责人可撤回笔记")
            if prev not in {"draft", "submitted"}:
                raise HTTPException(status_code=403, detail="已批准共享的笔记不可直接撤回，如需修订请先向团队负责人申请修改")
        new_status = "withdrawn"
    elif action == "reopen":
        if user.role != ROLE_TEAM_LEAD and note.author_user_id != user.id:
            raise HTTPException(status_code=403, detail="权限不足：仅笔记作者本人或本团队负责人可重开编辑")
        if prev not in {"rejected", "withdrawn"}:
            raise HTTPException(status_code=400, detail=f"仅已驳回或已撤回状态的笔记可重开编辑，当前状态为 {prev}")
        new_status = "approved" if (user.role == ROLE_TEAM_LEAD and note.author_user_id == user.id) else "draft"
    else:
        raise HTTPException(status_code=400, detail=f"不支持的流转动作：{action}")

    bump_version_atomic(db, Note, note, payload.version, f"笔记「{note.title[:24]}」")
    note.workflow_status = new_status

    if action == "approve_edit":
        note.review_comment = f"已同意修改：{comment or '请修订完成后重新提交审核'}"
        note.reviewed_by = user.id
    elif action == "reject_edit":
        note.review_comment = f"拒绝修改申请：{comment or '保持当前已共享定稿版本'}"
        note.reviewed_by = user.id
    elif action in {"approve", "reject"}:
        note.review_comment = comment
        note.reviewed_by = user.id
    elif action == "request_edit":
        note.review_comment = comment or "作者申请修改已共享笔记"
    else:
        note.review_comment = comment

    record_transition(
        db,
        entity_type="note",
        entity_id=note.id,
        from_status=prev,
        to_status=new_status,
        action=action,
        user=user,
        comment=note.review_comment or f"执行流转：{action}",
    )

    # 精准派发站内提醒（不向无关成员泄露未审核半成品）
    if action == "submit":
        _notify_team_leads(
            db,
            team_id=note.team_id,
            entity_id=note.id,
            reminder_type="clue_shared",
            message=f"{user.full_name} 提交了新团队笔记/综述《{note.title[:36]}》，请团队负责人审核是否批准共享。",
        )
    elif action == "request_edit":
        _notify_team_leads(
            db,
            team_id=note.team_id,
            entity_id=note.id,
            reminder_type="note_edit_request",
            message=f"{user.full_name} 申请修改已共享笔记《{note.title[:36]}》：{comment or '发现内容需要修订'}，请审批。",
        )
    elif action == "approve":
        db.add(
            Reminder(
                user_id=note.author_user_id,
                team_id=note.team_id,
                entity_type="note",
                entity_id=note.id,
                reminder_type="note_approved",
                message=f"您提交的团队笔记/综述《{note.title[:36]}》已获团队负责人批准，现已面向全团队正式共享。",
            )
        )
    elif action == "reject":
        db.add(
            Reminder(
                user_id=note.author_user_id,
                team_id=note.team_id,
                entity_type="note",
                entity_id=note.id,
                reminder_type="note_rejected",
                message=f"您提交的团队笔记/综述《{note.title[:36]}》已被驳回：{comment or '请修订后重新提交'}",
            )
        )
    elif action == "approve_edit":
        db.add(
            Reminder(
                user_id=note.author_user_id,
                team_id=note.team_id,
                entity_type="note",
                entity_id=note.id,
                reminder_type="note_edit_approved",
                message=f"团队负责人已同意您修改笔记《{note.title[:36]}》，该笔记已撤出共享区退回草稿，请修改后重新提交审核。",
            )
        )
    elif action == "reject_edit":
        db.add(
            Reminder(
                user_id=note.author_user_id,
                team_id=note.team_id,
                entity_type="note",
                entity_id=note.id,
                reminder_type="note_edit_rejected",
                message=f"您对笔记《{note.title[:36]}》的修改申请被团队负责人拒绝：{comment or '维持原已共享版本'}",
            )
        )

    record_audit(
        db,
        user=user,
        action=f"note_{action}",
        resource_type="note",
        resource_id=note.id,
        detail=f"{prev} -> {new_status} | {note.review_comment or action}",
        request=request,
    )
    db.commit()
    loaded = db.query(Note).options(joinedload(Note.literature), joinedload(Note.team), joinedload(Note.author_user)).filter(Note.id == note.id).first()
    return _serialize_note(loaded or note)


@router.post("/{note_id}/attachment")
async def upload_note_attachment(
    note_id: int,
    request: Request,
    file: UploadFile = File(...),
    user: User = Depends(require_roles(ROLE_RESEARCHER, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    note = db.get(Note, note_id)
    if not note:
        raise HTTPException(status_code=404, detail="笔记不存在")
    assert_team_note_access(user, note.team_id)
    _assert_researcher_editable_state(user, note)
    ext = (file.filename or "attach.txt").rsplit(".", 1)[-1].lower()
    if ext not in {"pdf", "md", "txt", "csv", "png", "jpg"}:
        raise HTTPException(status_code=400, detail="附件仅支持 pdf/md/txt/csv/png/jpg")
    safe_name = f"note_{note.id}_{uuid.uuid4().hex[:8]}.{ext}"
    target = settings.upload_dir / safe_name
    target.write_bytes(await file.read())
    bump_version_atomic(db, Note, note, None, f"笔记「{note.title[:24]}」")
    note.attachment_path = str(target.relative_to(settings.storage_dir))
    record_audit(db, user=user, action="upload_note_attachment", resource_type="note", resource_id=note.id, detail=file.filename or safe_name, request=request)
    db.commit()
    return {"id": note.id, "attachment_path": note.attachment_path, "version": note.version}


@router.get("/{note_id}/attachment")
def download_note_attachment(
    note_id: int,
    user: User = Depends(require_roles(ROLE_RESEARCHER, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    note = db.get(Note, note_id)
    if not note:
        raise HTTPException(status_code=404, detail="笔记不存在")
    _assert_note_visibility(user, note)
    if not note.attachment_path:
        raise HTTPException(status_code=404, detail="该笔记无附件")
    resolved = (settings.storage_dir / note.attachment_path).resolve()
    if not resolved.is_relative_to(settings.upload_dir.resolve()) or not resolved.is_file():
        raise HTTPException(status_code=404, detail="附件不存在")
    return FileResponse(path=str(resolved), headers={"X-Content-Type-Options": "nosniff"})
