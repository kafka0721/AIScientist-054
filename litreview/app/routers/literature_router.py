"""文献库管理、标题/DOI去重、ThreadPoolExecutor并行导入、PDF附件解析与主题方法数据集标引路由。"""

from __future__ import annotations

import math
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from ..auth import (
    ROLE_LIBRARIAN,
    ROLE_RESEARCHER,
    ROLE_TEAM_LEAD,
    bump_version_atomic,
    check_idempotency,
    get_current_user,
    get_idempotency_key,
    normalize_doi,
    normalize_title,
    record_audit,
    record_transition,
    require_roles,
)
from ..config import settings
from ..database import get_db
from ..models import AsyncTaskRecord, Author, Citation, Literature, Note, Reminder, Topic, User, WorkflowTransition
from ..schemas import (
    BatchLiteratureImportRequest,
    LiteratureCreate,
    LiteratureTaggingRequest,
    LiteratureUpdate,
    VersionCommentRequest,
    WorkflowActionRequest,
)
from ..services.parser_service import (
    auto_extract_tags,
    extract_pdf_metadata,
    parse_pdf_files_parallel,
    parse_records_parallel,
    parse_uploaded_batch_payload,
)
from ..services.whoosh_service import remove_document_from_index
from ..tasks.celery_app import dispatch_index_task

router = APIRouter(prefix="/literatures", tags=["文献导入与标引"])


def _serialize_lit(lit: Literature, include_full_text: bool = False) -> dict[str, Any]:
    data = {
        "id": lit.id,
        "title": lit.title,
        "doi": lit.doi,
        "abstract": lit.abstract,
        "year": lit.year,
        "venue": lit.venue,
        "authors": [{"id": a.id, "name": a.name, "affiliation": a.affiliation} for a in lit.authors],
        "topics": [{"id": t.id, "name": t.name, "code": t.code} for t in lit.topics],
        "methods": lit.methods or [],
        "datasets": lit.datasets or [],
        "keywords": lit.keywords or [],
        "pending_tags": lit.pending_tags,
        "pdf_path": lit.pdf_path,
        "page_count": lit.page_count,
        "workflow_status": lit.workflow_status,
        "index_status": lit.index_status,
        "tag_due_at": lit.tag_due_at.isoformat() if lit.tag_due_at else None,
        "is_overdue": lit.is_overdue,
        "status": lit.status,
        "team_id": lit.team_id,
        "uploaded_by": lit.uploaded_by,
        "review_comment": lit.review_comment,
        "version": lit.version,
        "created_at": lit.created_at.isoformat(),
        "updated_at": lit.updated_at.isoformat(),
    }
    if include_full_text:
        data["full_text"] = lit.full_text
    return data


def _resolve_authors(db: Session, author_ids: list[int], author_names: list[str], author_cache: dict[str, Author]) -> list[Author]:
    result: list[Author] = []
    seen_ids: set[int] = set()
    if author_ids:
        for a in db.query(Author).filter(Author.id.in_(author_ids)).all():
            if a.id not in seen_ids:
                seen_ids.add(a.id)
                result.append(a)
    for raw_name in author_names:
        name = raw_name.strip()
        if not name:
            continue
        author = author_cache.get(name.lower())
        if author is None:
            author = db.query(Author).filter(Author.name == name).first()
            if author is None:
                author = Author(name=name)
                db.add(author)
                db.flush()
            author_cache[name.lower()] = author
        if author.id not in seen_ids:
            seen_ids.add(author.id)
            result.append(author)
    return result


def _find_duplicate_literature(db: Session, norm_title: str, norm_doi: str | None, exclude_id: int | None = None) -> Literature | None:
    """硬性规则：同一文献按标题和 DOI 双重去重。"""
    q = db.query(Literature)
    if exclude_id is not None:
        q = q.filter(Literature.id != exclude_id)
    conds = [Literature.normalized_title == norm_title]
    if norm_doi:
        conds.append(Literature.doi == norm_doi)
    return q.filter(or_(*conds)).first()


@router.get("")
def list_literatures(
    q: str = "",
    topic_id: int | None = None,
    author_id: int | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    workflow_status: str = "",
    index_status: str = "",
    status: str = "",
    overdue_only: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Literature).options(joinedload(Literature.authors), joinedload(Literature.topics))
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(Literature.title.ilike(like), Literature.doi.ilike(like), Literature.abstract.ilike(like), Literature.venue.ilike(like)))
    if year_from is not None:
        query = query.filter(Literature.year >= year_from)
    if year_to is not None:
        query = query.filter(Literature.year <= year_to)
    if workflow_status:
        query = query.filter(Literature.workflow_status == workflow_status)
    if index_status:
        query = query.filter(Literature.index_status == index_status)
    if status:
        query = query.filter(Literature.status == status)
    if overdue_only:
        query = query.filter(Literature.is_overdue.is_(True))
    if topic_id is not None:
        query = query.filter(Literature.topics.any(Topic.id == topic_id))
    if author_id is not None:
        query = query.filter(Literature.authors.any(Author.id == author_id))

    total = query.count()
    rows = (
        query.order_by(Literature.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    pages = max(1, math.ceil(total / page_size)) if total else 0
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "items": [_serialize_lit(lit) for lit in rows],
    }


@router.get("/{lit_id}")
def get_literature_detail(
    lit_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    lit = (
        db.query(Literature)
        .options(joinedload(Literature.authors), joinedload(Literature.topics))
        .filter(Literature.id == lit_id)
        .first()
    )
    if not lit:
        raise HTTPException(status_code=404, detail="文献不存在")

    outgoing = (
        db.query(Citation)
        .options(joinedload(Citation.cited_literature))
        .filter(Citation.citing_literature_id == lit.id, Citation.status == "active")
        .all()
    )
    incoming = (
        db.query(Citation)
        .options(joinedload(Citation.citing_literature))
        .filter(Citation.cited_literature_id == lit.id, Citation.status == "active")
        .all()
    )
    transitions = (
        db.query(WorkflowTransition)
        .filter(WorkflowTransition.entity_type == "literature", WorkflowTransition.entity_id == lit.id)
        .order_by(WorkflowTransition.created_at.desc())
        .all()
    )
    team_notes = []
    if user.role != ROLE_LIBRARIAN and user.team_id is not None:
        team_notes = (
            db.query(Note)
            .filter(Note.literature_id == lit.id, Note.team_id == user.team_id, Note.status == "active")
            .order_by(Note.updated_at.desc())
            .all()
        )

    detail = _serialize_lit(lit, include_full_text=True)
    detail["citations_out"] = [
        {
            "id": c.id,
            "target_id": c.cited_literature_id,
            "target_title": c.cited_literature.title if c.cited_literature else "",
            "relation_type": c.relation_type,
            "context_snippet": c.context_snippet,
            "page_number": c.page_number,
        }
        for c in outgoing
    ]
    detail["citations_in"] = [
        {
            "id": c.id,
            "source_id": c.citing_literature_id,
            "source_title": c.citing_literature.title if c.citing_literature else "",
            "relation_type": c.relation_type,
            "context_snippet": c.context_snippet,
            "page_number": c.page_number,
        }
        for c in incoming
    ]
    detail["transitions"] = [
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
    detail["team_notes"] = [
        {"id": n.id, "title": n.title, "note_type": n.note_type, "workflow_status": n.workflow_status, "content": n.content[:200]}
        for n in team_notes
    ]
    return detail


@router.post("/parse-pdf-preview")
async def parse_pdf_preview(
    file: UploadFile = File(...),
    _user: User = Depends(require_roles(ROLE_LIBRARIAN)),
):
    """新增文献前预览解析单个 PDF 元数据（文献管理员专属，不落库、不留临时文件），供前端自动填充表单。"""
    filename = file.filename or "paper.pdf"
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="仅支持选择 PDF 格式论文文件进行解析")

    settings.ensure_dirs()
    content = await file.read()
    tmp_target = settings.upload_dir / f"preview_{uuid.uuid4().hex[:10]}.pdf"
    tmp_target.write_bytes(content)
    try:
        parsed = extract_pdf_metadata(tmp_target, filename)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"PDF 解析失败：{exc}") from exc
    finally:
        tmp_target.unlink(missing_ok=True)

    return {
        "filename": filename,
        "title": parsed.get("title") or "",
        "doi": parsed.get("doi") or "",
        "year": parsed.get("year") or 2026,
        "author_names": parsed.get("author_names") or [],
        "methods": parsed.get("methods") or [],
        "datasets": parsed.get("datasets") or [],
        "abstract": parsed.get("abstract") or "",
        "page_count": parsed.get("page_count") or 0,
    }


@router.post("")
def create_literature(
    payload: LiteratureCreate,
    request: Request,
    idempotency_key: str | None = Depends(get_idempotency_key),
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    check_idempotency(db, idempotency_key, "create_literature")
    norm_title = normalize_title(payload.title)
    norm_doi = normalize_doi(payload.doi)
    dup = _find_duplicate_literature(db, norm_title, norm_doi)
    if dup:
        raise HTTPException(
            status_code=409,
            detail=f"文献重复拦截：按标题/DOI 去重命中已有记录 #{dup.id}《{dup.title}》",
        )

    extracted = auto_extract_tags(payload.title, payload.abstract, payload.full_text)
    methods = payload.methods or extracted["methods"]
    datasets = payload.datasets or extracted["datasets"]
    keywords = payload.keywords or extracted["keywords"]
    due_days = payload.tag_due_days if payload.tag_due_days is not None else settings.tag_overdue_days
    due_at = datetime.now(timezone.utc) + timedelta(days=due_days)

    resolved_topics: list[Topic] = []
    if payload.topic_ids:
        resolved_topics = db.query(Topic).filter(Topic.id.in_(payload.topic_ids)).all()
        found_tids = {t.id for t in resolved_topics}
        missing_tids = [tid for tid in payload.topic_ids if tid not in found_tids]
        if missing_tids:
            raise HTTPException(status_code=404, detail=f"指定的主题不存在：{missing_tids}")
    elif extracted["topic_codes"]:
        resolved_topics = db.query(Topic).filter(Topic.code.in_(extracted["topic_codes"])).all()

    if payload.author_ids:
        found_aids = {r[0] for r in db.query(Author.id).filter(Author.id.in_(payload.author_ids)).all()}
        missing_aids = [aid for aid in payload.author_ids if aid not in found_aids]
        if missing_aids:
            raise HTTPException(status_code=404, detail=f"指定的作者不存在：{missing_aids}")

    initial_wf = "tagged" if (payload.topic_ids and methods) else "pending_tagging"
    lit = Literature(
        title=payload.title.strip(),
        normalized_title=norm_title,
        doi=norm_doi,
        abstract=payload.abstract.strip(),
        full_text=(payload.full_text or payload.abstract).strip(),
        year=payload.year,
        venue=payload.venue.strip(),
        methods=methods,
        datasets=datasets,
        keywords=keywords,
        workflow_status=initial_wf,
        index_status="pending",
        tag_due_at=due_at,
        is_overdue=(due_at < datetime.now(timezone.utc)) and (initial_wf == "pending_tagging"),
        team_id=user.team_id,
        uploaded_by=user.id,
    )
    lit.authors = _resolve_authors(db, payload.author_ids, payload.author_names, {})
    lit.topics = resolved_topics

    db.add(lit)
    db.flush()
    record_transition(
        db,
        entity_type="literature",
        entity_id=lit.id,
        from_status="",
        to_status=lit.workflow_status,
        action="create",
        user=user,
        comment="新建文献入库并派发异步全文索引",
    )
    record_audit(
        db,
        user=user,
        action="create_literature",
        resource_type="literature",
        resource_id=lit.id,
        idempotency_key=idempotency_key,
        detail=f"导入文献《{lit.title}》",
        request=request,
    )
    db.commit()
    task = dispatch_index_task(db, literature_ids=[lit.id], user_id=user.id, sync_fallback=True, prefer_celery=True)
    db.refresh(lit)
    res = _serialize_lit(lit)
    res["index_task_id"] = task.id
    return res


@router.put("/{lit_id}")
def update_literature(
    lit_id: int,
    payload: LiteratureUpdate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    lit = db.query(Literature).options(joinedload(Literature.authors), joinedload(Literature.topics)).filter(Literature.id == lit_id).first()
    if not lit:
        raise HTTPException(status_code=404, detail="文献不存在")
    if (
        user.role != ROLE_LIBRARIAN
        and any(x is not None for x in (payload.methods, payload.datasets, payload.keywords, payload.topic_ids))
    ):
        if user.role == ROLE_TEAM_LEAD:
            raise HTTPException(
                status_code=403,
                detail="权限不足：论文正式标签仅文献管理员可直接修改，团队负责人请通过“申请改标签”提交管理员审核",
            )
        raise HTTPException(
            status_code=403,
            detail="权限不足：普通研发人员仅可查看论文标签，无权修改或提交标签更改申请",
        )
    if payload.status is not None and user.role != ROLE_LIBRARIAN:
        raise HTTPException(status_code=403, detail="权限不足：仅文献管理员可停用或启用全库文献")
    if user.role != ROLE_LIBRARIAN:
        raise HTTPException(
            status_code=403,
            detail="权限不足：公共文献库元数据仅文献管理员可修改，团队负责人请通过“申请改标签”提交管理员审核",
        )

    new_title = payload.title.strip() if payload.title is not None else lit.title
    new_norm = normalize_title(new_title)
    new_doi = normalize_doi(payload.doi) if payload.doi is not None else lit.doi
    dup = _find_duplicate_literature(db, new_norm, new_doi, exclude_id=lit.id)
    if dup:
        raise HTTPException(status_code=409, detail=f"标题或 DOI 与文献 #{dup.id} 重复")

    resolved_authors = None
    if payload.author_ids is not None:
        resolved_authors = db.query(Author).filter(Author.id.in_(payload.author_ids)).all()
        if len(resolved_authors) != len(set(payload.author_ids)):
            raise HTTPException(status_code=404, detail="指定的部分作者不存在")
    resolved_topics = None
    if payload.topic_ids is not None:
        resolved_topics = db.query(Topic).filter(Topic.id.in_(payload.topic_ids)).all()
        if len(resolved_topics) != len(set(payload.topic_ids)):
            raise HTTPException(status_code=404, detail="指定的部分主题不存在")

    bump_version_atomic(db, Literature, lit, payload.version, f"文献「{lit.title[:24]}」")

    lit.title = new_title
    lit.normalized_title = new_norm
    lit.doi = new_doi
    if payload.abstract is not None:
        lit.abstract = payload.abstract.strip()
    if payload.full_text is not None:
        lit.full_text = payload.full_text.strip()
    if payload.year is not None:
        lit.year = payload.year
    if payload.venue is not None:
        lit.venue = payload.venue.strip()
    if payload.methods is not None:
        lit.methods = payload.methods
    if payload.datasets is not None:
        lit.datasets = payload.datasets
    if payload.keywords is not None:
        lit.keywords = payload.keywords
    if resolved_authors is not None:
        lit.authors = resolved_authors
    if resolved_topics is not None:
        lit.topics = resolved_topics
    if payload.status in {"active", "disabled"} and user.role == ROLE_LIBRARIAN:
        lit.status = payload.status
    lit.index_status = "pending"

    record_transition(
        db,
        entity_type="literature",
        entity_id=lit.id,
        from_status=lit.workflow_status,
        to_status=lit.workflow_status,
        action="update",
        user=user,
        comment=payload.comment or "更新文献元数据",
    )
    record_audit(db, user=user, action="update", resource_type="literature", resource_id=lit.id, detail=f"更新文献《{lit.title}》", request=request)
    db.commit()
    if lit.status == "active" and lit.workflow_status != "withdrawn":
        dispatch_index_task(db, literature_ids=[lit.id], user_id=user.id, sync_fallback=True, prefer_celery=True)
    else:
        remove_document_from_index(lit.id)
    db.refresh(lit)
    return _serialize_lit(lit)


@router.post("/{lit_id}/tag")
def tag_literature(
    lit_id: int,
    payload: LiteratureTaggingRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """节点 2：主题 / 方法 / 数据集标引（严格三类角色分级控制）。
    - 文献管理员（librarian）：唯一拥有论文正式标签直接修改权，保存后立即生效并同步更新 Whoosh 全文索引。
    - 团队负责人（team_lead）：不可直接修改正式标签，仅可提交标签更改申请（写入 pending_tags），原标签与索引不动，待文献管理员审核并回信。
    - 普通研发人员（researcher）：仅可查看标签，无权修改或提出标签更改申请（403 拦截）。
    """
    if user.role == ROLE_RESEARCHER:
        raise HTTPException(
            status_code=403,
            detail="权限不足：研发人员仅可查看论文标签，无权修改标签或提出标签更改申请；如需调整请联系团队负责人发起申请",
        )

    lit = db.query(Literature).options(joinedload(Literature.topics)).filter(Literature.id == lit_id).first()
    if not lit:
        raise HTTPException(status_code=404, detail="文献不存在")

    prev_status = lit.workflow_status
    selected_topics = db.query(Topic).filter(Topic.id.in_(payload.topic_ids)).all() if payload.topic_ids else []
    if payload.topic_ids and len(selected_topics) != len(set(payload.topic_ids)):
        raise HTTPException(status_code=404, detail="指定的部分主题不存在")

    bump_version_atomic(db, Literature, lit, payload.version, f"文献「{lit.title[:24]}」")

    if user.role == ROLE_LIBRARIAN:
        prev_pending = dict(lit.pending_tags) if isinstance(lit.pending_tags, dict) else None
        if payload.topic_ids:
            lit.topics = selected_topics
        lit.methods = payload.methods
        lit.datasets = payload.datasets
        lit.keywords = payload.keywords
        lit.pending_tags = None
        lit.workflow_status = "indexed"
        lit.reviewer_id = user.id
        lit.review_comment = payload.comment.strip()
        lit.is_overdue = False
        lit.index_status = "pending"

        record_transition(
            db,
            entity_type="literature",
            entity_id=lit.id,
            from_status=prev_status,
            to_status="indexed",
            action="tag_direct_approve",
            user=user,
            comment=payload.comment or f"文献管理员直接修改正式标签：方法({len(payload.methods)})、数据集({len(payload.datasets)})",
        )
        if prev_pending and prev_pending.get("submitted_by"):
            submitter = db.get(User, prev_pending["submitted_by"])
            reply_note = payload.comment.strip() or "文献管理员已核实并直接更新了该文献正式标签"
            db.add(
                Reminder(
                    user_id=prev_pending["submitted_by"],
                    team_id=submitter.team_id if submitter else lit.team_id,
                    entity_type="literature",
                    entity_id=lit.id,
                    reminder_type="review_approved",
                    message=f"【标签修改回信·已更新】文献管理员 {user.full_name} 已处理您对文献《{lit.title[:34]}》的标签修改申请并更新正式标签。回复意见：{reply_note}",
                )
            )
        record_audit(
            db,
            user=user,
            action="tag_literature",
            resource_type="literature",
            resource_id=lit.id,
            detail=f"文献管理员直接修改正式标签《{lit.title}》",
            request=request,
        )
        db.commit()
        dispatch_index_task(db, literature_ids=[lit.id], user_id=user.id, sync_fallback=True, prefer_celery=True)
        db.refresh(lit)
        return _serialize_lit(lit)

    # 团队负责人提交标签更改申请：保留原正式标签与原索引不动，推送给文献管理员审核并回信
    base_prev_status = (
        lit.pending_tags.get("previous_workflow_status")
        if isinstance(lit.pending_tags, dict) and lit.pending_tags.get("previous_workflow_status")
        else prev_status
    )
    lit.pending_tags = {
        "topic_ids": [t.id for t in selected_topics],
        "topic_names": [t.name for t in selected_topics],
        "methods": payload.methods,
        "datasets": payload.datasets,
        "keywords": payload.keywords,
        "comment": payload.comment.strip(),
        "submitted_by": user.id,
        "submitted_by_name": user.full_name,
        "submitted_team_id": user.team_id,
        "submitted_at": datetime.now(timezone.utc).isoformat(),
        "previous_workflow_status": base_prev_status,
    }
    lit.workflow_status = "pending_review"

    record_transition(
        db,
        entity_type="literature",
        entity_id=lit.id,
        from_status=prev_status,
        to_status="pending_review",
        action="submit_tag_proposal",
        user=user,
        comment=payload.comment or f"团队负责人提交标签修改申请：方法({len(payload.methods)})、数据集({len(payload.datasets)})",
    )
    # 仅通知文献管理员进行审核决定（批准修改或驳回保留原标签）
    librarians = (
        db.query(User)
        .filter(User.is_active.is_(True), User.role == ROLE_LIBRARIAN)
        .all()
    )
    req_reason = payload.comment.strip() or "请核对主题、方法与数据集标签"
    for lib_user in librarians:
        db.add(
            Reminder(
                user_id=lib_user.id,
                team_id=None,
                entity_type="literature",
                entity_id=lit.id,
                reminder_type="review_pending",
                message=f"【标签修改申请】团队负责人 {user.full_name} 对文献《{lit.title[:34]}》提出了标签更改要求（说明：{req_reason}），请审核决定是否修改并回复。",
            )
        )
    record_audit(
        db,
        user=user,
        action="submit_tag_proposal",
        resource_type="literature",
        resource_id=lit.id,
        detail=f"团队负责人提交标签修改申请《{lit.title}》",
        request=request,
    )
    db.commit()
    db.refresh(lit)
    return _serialize_lit(lit)


@router.post("/{lit_id}/workflow")
def transition_literature_workflow(
    lit_id: int,
    payload: WorkflowActionRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    lit = db.query(Literature).options(joinedload(Literature.topics)).filter(Literature.id == lit_id).first()
    if not lit:
        raise HTTPException(status_code=404, detail="文献不存在")

    if payload.action in {"approve", "reject", "reopen"} and user.role != ROLE_LIBRARIAN:
        raise HTTPException(
            status_code=403,
            detail="权限不足：仅文献管理员可审核标签修改申请、终审通过/驳回或重开文献标引",
        )

    prev = lit.workflow_status
    pending = dict(lit.pending_tags) if isinstance(lit.pending_tags, dict) else None
    need_reindex = False
    need_remove_index = False

    if payload.action == "submit":
        if user.role != ROLE_LIBRARIAN:
            raise HTTPException(
                status_code=403,
                detail="权限不足：仅文献管理员可操作公共文献流程提交",
            )
    elif payload.action == "withdraw":
        if pending:
            if user.role != ROLE_LIBRARIAN and not (
                user.role == ROLE_TEAM_LEAD and pending.get("submitted_by") == user.id
            ):
                raise HTTPException(
                    status_code=403,
                    detail="权限不足：仅提交该标签修改申请的团队负责人或文献管理员可撤回申请",
                )
        else:
            if user.role != ROLE_LIBRARIAN:
                raise HTTPException(
                    status_code=403,
                    detail="权限不足：公共馆藏文献仅文献管理员可撤回",
                )

    bump_version_atomic(db, Literature, lit, payload.version, f"文献「{lit.title[:24]}」")

    if payload.action == "approve":
        if pending:
            if pending.get("topic_ids"):
                lit.topics = db.query(Topic).filter(Topic.id.in_(pending["topic_ids"])).all()
            lit.methods = list(pending.get("methods") or [])
            lit.datasets = list(pending.get("datasets") or [])
            lit.keywords = list(pending.get("keywords") or [])
            lit.pending_tags = None
        lit.workflow_status = "indexed"
        lit.reviewer_id = user.id
        lit.review_comment = payload.comment.strip()
        lit.is_overdue = False
        lit.index_status = "pending"
        need_reindex = True
        if pending and pending.get("submitted_by"):
            submitter = db.get(User, pending["submitted_by"])
            reply_note = payload.comment.strip() or "核对无误，已按您的申请更改论文标签"
            db.add(
                Reminder(
                    user_id=pending["submitted_by"],
                    team_id=submitter.team_id if submitter else pending.get("submitted_team_id") or lit.team_id,
                    entity_type="literature",
                    entity_id=lit.id,
                    reminder_type="review_approved",
                    message=f"【标签修改回信·已同意更改】文献管理员 {user.full_name} 已审核通过您对文献《{lit.title[:34]}》的标签修改申请，正式标签已更新并同步检索索引。回信意见：{reply_note}",
                )
            )
    elif payload.action == "reject":
        submitter_id = (pending or {}).get("submitted_by") or lit.uploaded_by
        prev_before_proposal = (pending or {}).get("previous_workflow_status")
        lit.pending_tags = None
        # 管理员决定不改时，原正式标签与原索引完全保持不动，恢复申请前的流程状态
        if pending:
            lit.workflow_status = prev_before_proposal or "indexed"
        else:
            lit.workflow_status = "rejected"
        lit.reviewer_id = user.id
        lit.review_comment = payload.comment.strip()
        if submitter_id:
            submitter = db.get(User, submitter_id)
            reply_note = payload.comment.strip() or "原标签符合文献标引规范，本次保持不变"
            db.add(
                Reminder(
                    user_id=submitter_id,
                    team_id=submitter.team_id if submitter else (pending or {}).get("submitted_team_id") or lit.team_id,
                    entity_type="literature",
                    entity_id=lit.id,
                    reminder_type="review_rejected",
                    message=f"【标签修改回信·未予更改】文献管理员 {user.full_name} 驳回了您对文献《{lit.title[:34]}》的标签修改申请，原论文标签保持不变。回信意见：{reply_note}",
                )
            )
    elif payload.action == "withdraw":
        if pending:
            lit.workflow_status = pending.get("previous_workflow_status") or "pending_tagging"
            lit.pending_tags = None
        else:
            lit.workflow_status = "withdrawn"
            lit.index_status = "removed"
            need_remove_index = True
        lit.review_comment = payload.comment.strip()
    elif payload.action == "submit":
        lit.workflow_status = "pending_review"
        lit.review_comment = payload.comment.strip()
    else:  # reopen
        lit.workflow_status = "pending_tagging"
        lit.review_comment = payload.comment.strip()
        if lit.status == "active":
            lit.index_status = "pending"
            need_reindex = True

    record_transition(
        db,
        entity_type="literature",
        entity_id=lit.id,
        from_status=prev,
        to_status=lit.workflow_status,
        action=payload.action,
        user=user,
        comment=payload.comment or f"执行流转：{payload.action}",
    )
    record_audit(db, user=user, action=f"workflow_{payload.action}", resource_type="literature", resource_id=lit.id, detail=payload.comment or payload.action, request=request)
    db.commit()
    if need_remove_index:
        remove_document_from_index(lit.id)
    elif need_reindex and lit.status == "active":
        dispatch_index_task(db, literature_ids=[lit.id], user_id=user.id, sync_fallback=True, prefer_celery=True)
    db.refresh(lit)
    return _serialize_lit(lit)


@router.post("/{lit_id}/toggle-status")
def toggle_literature_status(
    lit_id: int,
    request: Request,
    payload: VersionCommentRequest | None = None,
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    lit = db.get(Literature, lit_id)
    if not lit:
        raise HTTPException(status_code=404, detail="文献不存在")
    bump_version_atomic(db, Literature, lit, payload.version if payload else None, f"文献「{lit.title[:24]}」")
    lit.status = "disabled" if lit.status == "active" else "active"
    comment = (payload.comment.strip() if payload and payload.comment else "") or f"状态切换为 {lit.status}"
    record_transition(db, entity_type="literature", entity_id=lit.id, from_status=lit.workflow_status, to_status=lit.workflow_status, action="toggle_status", user=user, comment=comment)
    record_audit(db, user=user, action="toggle_status", resource_type="literature", resource_id=lit.id, detail=f"文献状态切换为 {lit.status}", request=request)
    db.commit()
    if lit.status == "disabled" or lit.workflow_status == "withdrawn":
        remove_document_from_index(lit.id)
    else:
        dispatch_index_task(db, literature_ids=[lit.id], user_id=user.id, sync_fallback=True, prefer_celery=True)
    return {"id": lit.id, "status": lit.status, "version": lit.version}


@router.delete("/{lit_id}")
def delete_literature(
    lit_id: int,
    request: Request,
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    """安全物理删除文献（文献管理员专属 · 两段式防误删）：
    1. 必须先「停用」（status == 'disabled'）才允许彻底删除；
    2. 若仍被任何引文关系或团队笔记（关联文献或原文溯源锚点）引用，则 409 拦截以防断链；
    3. 物理删除数据库记录、关联提醒/流转日志、Whoosh 索引与托管 PDF 副本，并写入安全审计日志。
    """
    lit = (
        db.query(Literature)
        .options(joinedload(Literature.authors), joinedload(Literature.topics))
        .filter(Literature.id == lit_id)
        .first()
    )
    if not lit:
        raise HTTPException(status_code=404, detail="文献不存在")
    if lit.status != "disabled":
        raise HTTPException(
            status_code=400,
            detail=f"安全防误删拦截：请先将文献《{lit.title[:32]}》切换为「停用」状态，确认无误后再执行彻底删除",
        )

    refs: list[str] = []
    cit_cnt = (
        db.query(Citation)
        .filter(or_(Citation.citing_literature_id == lit_id, Citation.cited_literature_id == lit_id))
        .count()
    )
    if cit_cnt:
        refs.append(f"引文关系 {cit_cnt} 条")

    direct_note_ids = {r[0] for r in db.query(Note.id).filter(Note.literature_id == lit_id).all()}
    anchor_note_ids: set[int] = set()
    for nid, anchors in db.query(Note.id, Note.evidence_anchors).all():
        if isinstance(anchors, list) and any(
            isinstance(a, dict) and str(a.get("literature_id")) == str(lit_id) for a in anchors
        ):
            anchor_note_ids.add(nid)
    all_note_ids = direct_note_ids | anchor_note_ids
    if all_note_ids:
        refs.append(f"团队笔记与综述锚点 {len(all_note_ids)} 条")

    if refs:
        raise HTTPException(
            status_code=409,
            detail=f"无法彻底删除文献《{lit.title[:32]}》：仍被业务数据引用（{'、'.join(refs)}），为保障引文与综述可追溯性请保持「停用」状态或先清理相关引用",
        )

    lit_title = lit.title
    pdf_rel = lit.pdf_path
    lit.authors = []
    lit.topics = []
    db.query(WorkflowTransition).filter(
        WorkflowTransition.entity_type == "literature",
        WorkflowTransition.entity_id == lit_id,
    ).delete(synchronize_session=False)
    db.query(Reminder).filter(
        Reminder.entity_type == "literature",
        Reminder.entity_id == lit_id,
    ).delete(synchronize_session=False)
    db.delete(lit)
    record_audit(
        db,
        user=user,
        action="delete_literature",
        resource_type="literature",
        resource_id=lit_id,
        detail=f"彻底删除已停用文献《{lit_title}》",
        request=request,
    )
    db.commit()

    remove_document_from_index(lit_id)

    if pdf_rel:
        try:
            still_used = db.query(Literature.id).filter(Literature.pdf_path == pdf_rel).first() is not None
            if not still_used:
                candidate = (settings.storage_dir / pdf_rel).resolve()
                upload_root = settings.upload_dir.resolve()
                if str(candidate).startswith(str(upload_root)) and candidate.is_file():
                    candidate.unlink(missing_ok=True)
        except Exception:
            pass

    return {"deleted": True, "id": lit_id, "title": lit_title}


@router.post("/{lit_id}/attachment")
async def upload_literature_pdf(
    lit_id: int,
    request: Request,
    file: UploadFile = File(...),
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    """文献管理员专属：上传或替换馆藏文献 PDF 原文附件并重新解析页码与索引。"""
    lit = db.get(Literature, lit_id)
    if not lit:
        raise HTTPException(status_code=404, detail="文献不存在")
    filename = file.filename or "paper.pdf"
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="文献正文附件仅支持 PDF 格式")

    content = await file.read()
    safe_name = f"lit_{lit.id}_{uuid.uuid4().hex[:8]}.pdf"
    target = settings.upload_dir / safe_name
    target.write_bytes(content)

    try:
        parsed = extract_pdf_metadata(target, filename)
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"PDF 解析失败：{exc}") from exc

    bump_version_atomic(db, Literature, lit, None, f"文献「{lit.title[:24]}」")
    lit.pdf_path = parsed["pdf_path"]
    lit.page_count = parsed["page_count"]
    if parsed["full_text"]:
        lit.full_text = parsed["full_text"]
    if not lit.abstract and parsed["abstract"]:
        lit.abstract = parsed["abstract"]
    if user.role == ROLE_LIBRARIAN or lit.workflow_status != "indexed":
        lit.methods = list(dict.fromkeys((lit.methods or []) + parsed["methods"]))
        lit.datasets = list(dict.fromkeys((lit.datasets or []) + parsed["datasets"]))
    lit.index_status = "pending"
    record_audit(db, user=user, action="upload_pdf", resource_type="literature", resource_id=lit.id, detail=f"上传 PDF 附件 {filename}（{lit.page_count} 页）", request=request)
    db.commit()
    dispatch_index_task(db, literature_ids=[lit.id], user_id=user.id, sync_fallback=True, prefer_celery=True)
    return {"id": lit.id, "pdf_path": lit.pdf_path, "page_count": lit.page_count, "version": lit.version}


@router.get("/{lit_id}/attachment")
def download_literature_pdf(
    lit_id: int,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    lit = db.get(Literature, lit_id)
    if not lit or not lit.pdf_path:
        raise HTTPException(status_code=404, detail="该文献尚未上传 PDF 附件")
    resolved = (settings.storage_dir / lit.pdf_path).resolve()
    if not resolved.is_relative_to(settings.upload_dir.resolve()) or not resolved.is_file():
        raise HTTPException(status_code=404, detail="附件文件不存在")
    return FileResponse(
        path=str(resolved),
        media_type="application/pdf",
        filename=f"literature_{lit.id}.pdf",
        headers={"X-Content-Type-Options": "nosniff"},
    )


def _persist_parsed_batch(
    db: Session,
    *,
    parsed_records: list[dict[str, Any]],
    parse_errors: list[dict[str, Any]],
    user: User,
    request: Request | None,
    sync_index: bool = True,
    prefer_celery: bool = True,
    idempotency_key: str | None = None,
    request_start: float | None = None,
    parse_seconds: float = 0.0,
) -> dict[str, Any]:
    t_persist0 = time.perf_counter()
    t_total0 = request_start if request_start is not None else t_persist0
    existing_titles = {row[0] for row in db.query(Literature.normalized_title).all()}
    existing_dois = {row[0] for row in db.query(Literature.doi).filter(Literature.doi.is_not(None)).all()}
    topic_by_code = {t.code: t for t in db.query(Topic).all()}
    topic_by_id = {t.id: t for t in topic_by_code.values()}
    author_cache = {a.name.lower(): a for a in db.query(Author).all()}

    inserted_lits: list[Literature] = []
    duplicates: list[dict[str, Any]] = []
    due_at = datetime.now(timezone.utc) + timedelta(days=settings.tag_overdue_days)

    for rec in parsed_records:
        norm_title = rec["normalized_title"]
        norm_doi = rec.get("doi")
        if norm_title in existing_titles or (norm_doi and norm_doi in existing_dois):
            duplicates.append({"title": rec["title"], "doi": norm_doi, "reason": "标题或 DOI 重复"})
            continue
        existing_titles.add(norm_title)
        if norm_doi:
            existing_dois.add(norm_doi)

        matched_topics: list[Topic] = []
        seen_tids: set[int] = set()
        for tid in rec.get("topic_ids") or []:
            if tid in topic_by_id and tid not in seen_tids:
                seen_tids.add(tid)
                matched_topics.append(topic_by_id[tid])
        for code in rec.get("topic_codes") or []:
            t = topic_by_code.get(code)
            if t and t.id not in seen_tids:
                seen_tids.add(t.id)
                matched_topics.append(t)

        lit = Literature(
            title=rec["title"],
            normalized_title=norm_title,
            doi=norm_doi,
            abstract=rec.get("abstract", ""),
            full_text=rec.get("full_text", ""),
            year=rec.get("year", 2025),
            venue=rec.get("venue", ""),
            methods=rec.get("methods", []),
            datasets=rec.get("datasets", []),
            keywords=rec.get("keywords", []),
            pdf_path=rec.get("pdf_path"),
            page_count=rec.get("page_count", 0),
            workflow_status="tagged" if (matched_topics or rec.get("methods")) else "pending_tagging",
            index_status="pending",
            tag_due_at=due_at,
            is_overdue=False,
            team_id=user.team_id,
            uploaded_by=user.id,
        )
        lit.authors = _resolve_authors(db, rec.get("author_ids") or [], rec.get("author_names") or [], author_cache)
        lit.topics = matched_topics
        db.add(lit)
        inserted_lits.append(lit)

    db.flush()
    inserted_ids = [lit.id for lit in inserted_lits]
    if not parse_errors:
        batch_status = "succeeded"
    elif not inserted_ids and not duplicates:
        batch_status = "failed"
    else:
        batch_status = "partial_failed"

    task_rec = AsyncTaskRecord(
        task_type="batch_import",
        status=batch_status,
        total_items=len(parsed_records) + len(parse_errors),
        processed_items=len(inserted_ids),
        failed_items=len(parse_errors),
        payload={"inserted_ids": inserted_ids},
        result_summary={
            "inserted": len(inserted_ids),
            "duplicates": len(duplicates),
            "errors": len(parse_errors),
        },
        error_message="; ".join(str(e.get("error", "")) for e in parse_errors[:5]) if parse_errors else "",
        created_by=user.id,
    )
    db.add(task_rec)
    record_audit(
        db,
        user=user,
        action="batch_import_literatures",
        resource_type="literature",
        resource_id=f"batch:{len(inserted_ids)}",
        idempotency_key=idempotency_key,
        detail=f"并行批量导入文献：成功 {len(inserted_ids)}，去重 {len(duplicates)}，失败 {len(parse_errors)}",
        request=request,
    )
    db.commit()
    persist_sec = round(time.perf_counter() - t_persist0, 3)

    t_idx0 = time.perf_counter()
    index_task = dispatch_index_task(
        db,
        literature_ids=inserted_ids,
        user_id=user.id,
        sync_fallback=sync_index,
        prefer_celery=prefer_celery,
    )
    index_sec = round(time.perf_counter() - t_idx0, 3)
    elapsed_sec = round(time.perf_counter() - t_total0, 3)
    return {
        "task_id": task_rec.id,
        "index_task_id": index_task.id,
        "status": batch_status,
        "total_submitted": len(parsed_records) + len(parse_errors),
        "inserted_count": len(inserted_ids),
        "duplicate_count": len(duplicates),
        "error_count": len(parse_errors),
        "elapsed_seconds": elapsed_sec,
        "parse_seconds": round(parse_seconds, 3),
        "persist_seconds": persist_sec,
        "index_seconds": index_sec,
        "inserted_ids": inserted_ids[:50],
        "duplicates": duplicates[:30],
        "errors": parse_errors[:30],
    }


@router.post("/batch-import")
def batch_import_json(
    payload: BatchLiteratureImportRequest,
    request: Request,
    idempotency_key: str | None = Depends(get_idempotency_key),
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    """JSON 批量导入（文献管理员专属）：ThreadPoolExecutor 并行清洗标引 + 标题/DOI去重 + 异步 Whoosh 索引。"""
    t_total0 = time.perf_counter()
    check_idempotency(db, idempotency_key, "batch_import_literatures")
    raw_dicts = [item.model_dump() for item in payload.items]
    t_parse0 = time.perf_counter()
    parsed, errors = parse_records_parallel(raw_dicts, auto_tag=payload.auto_tag)
    parse_sec = time.perf_counter() - t_parse0
    return _persist_parsed_batch(
        db,
        parsed_records=parsed,
        parse_errors=errors,
        user=user,
        request=request,
        sync_index=not payload.async_index,
        prefer_celery=payload.async_index,
        idempotency_key=idempotency_key,
        request_start=t_total0,
        parse_seconds=parse_sec,
    )


@router.post("/batch-upload")
async def batch_upload_files(
    request: Request,
    files: list[UploadFile] = File(...),
    auto_tag: bool = Form(default=True),
    idempotency_key: str | None = Depends(get_idempotency_key),
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    """多文件上传导入（文献管理员专属）：支持多份 PDF 并行解析，或 CSV / JSON / BibTeX 批量导入。"""
    t_total0 = time.perf_counter()
    check_idempotency(db, idempotency_key, "batch_import_literatures")
    settings.ensure_dirs()
    pdf_pairs: list[tuple[Path, str]] = []
    structured_rows: list[dict[str, Any]] = []
    parse_errors: list[dict[str, Any]] = []

    for f in files:
        fname = f.filename or "upload"
        content = await f.read()
        if fname.lower().endswith(".pdf"):
            safe_path = settings.upload_dir / f"batch_{uuid.uuid4().hex[:10]}.pdf"
            safe_path.write_bytes(content)
            pdf_pairs.append((safe_path, fname))
        else:
            try:
                structured_rows.extend(parse_uploaded_batch_payload(fname, content))
            except Exception as exc:
                parse_errors.append({"filename": fname, "error": str(exc)})

    t_parse0 = time.perf_counter()
    parsed_records: list[dict[str, Any]] = []
    if pdf_pairs:
        pdf_parsed, pdf_errs = parse_pdf_files_parallel(pdf_pairs)
        parsed_records.extend(pdf_parsed)
        parse_errors.extend(pdf_errs)
    if structured_rows:
        st_parsed, st_errs = parse_records_parallel(structured_rows, auto_tag=auto_tag)
        parsed_records.extend(st_parsed)
        parse_errors.extend(st_errs)
    parse_sec = time.perf_counter() - t_parse0

    return _persist_parsed_batch(
        db,
        parsed_records=parsed_records,
        parse_errors=parse_errors,
        user=user,
        request=request,
        sync_index=True,
        prefer_celery=True,
        idempotency_key=idempotency_key,
        request_start=t_total0,
        parse_seconds=parse_sec,
    )
