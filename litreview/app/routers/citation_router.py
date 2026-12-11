"""可追溯引文关系管理与 NetworkX 引文网络分析路由（严格 RBAC 权限隔离 + 批次去重 + 流转追踪）。"""

from __future__ import annotations

import math

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session, joinedload

from ..auth import (
    ROLE_LIBRARIAN,
    ROLE_TEAM_LEAD,
    bump_version_atomic,
    check_idempotency,
    get_current_user,
    get_idempotency_key,
    record_audit,
    record_transition,
    require_roles,
)
from ..database import get_db
from ..models import Citation, Literature, User, WorkflowTransition
from ..schemas import CitationCreate, CitationUpdate, MasterBatchImportRequest, VersionCommentRequest
from ..services.citation_graph import analyze_citation_network, find_citation_path

router = APIRouter(prefix="/citations", tags=["引文关系与网络分析"])


@router.get("")
def list_citations(
    literature_id: int | None = None,
    relation_type: str = "",
    workflow_status: str = "",
    status: str = "",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Citation).options(
        joinedload(Citation.citing_literature),
        joinedload(Citation.cited_literature),
    )
    if literature_id is not None:
        query = query.filter(
            (Citation.citing_literature_id == literature_id) | (Citation.cited_literature_id == literature_id)
        )
    if relation_type:
        query = query.filter(Citation.relation_type == relation_type)
    if workflow_status:
        query = query.filter(Citation.workflow_status == workflow_status)
    if status:
        query = query.filter(Citation.status == status)

    total = query.count()
    rows = query.order_by(Citation.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    pages = max(1, math.ceil(total / page_size)) if total else 0
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "items": [
            {
                "id": c.id,
                "citing_literature_id": c.citing_literature_id,
                "citing_title": c.citing_literature.title if c.citing_literature else "",
                "cited_literature_id": c.cited_literature_id,
                "cited_title": c.cited_literature.title if c.cited_literature else "",
                "relation_type": c.relation_type,
                "context_snippet": c.context_snippet,
                "page_number": c.page_number,
                "source_type": c.source_type,
                "workflow_status": c.workflow_status,
                "status": c.status,
                "created_by": c.created_by,
                "version": c.version,
                "created_at": c.created_at.isoformat(),
            }
            for c in rows
        ],
    }


@router.get("/{citation_id}/transitions")
def get_citation_transitions(
    citation_id: int,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    edge = db.get(Citation, citation_id)
    if not edge:
        raise HTTPException(status_code=404, detail="引文记录不存在")
    rows = (
        db.query(WorkflowTransition)
        .filter(WorkflowTransition.entity_type == "citation", WorkflowTransition.entity_id == edge.id)
        .order_by(WorkflowTransition.created_at.desc())
        .all()
    )
    return [
        {
            "id": tr.id,
            "from_status": tr.from_status,
            "to_status": tr.to_status,
            "action": tr.action,
            "operator_name": tr.operator_name,
            "comment": tr.comment,
            "created_at": tr.created_at.isoformat(),
        }
        for tr in rows
    ]


@router.post("")
def create_citation(
    payload: CitationCreate,
    request: Request,
    idempotency_key: str | None = Depends(get_idempotency_key),
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    """文献管理员专属：新增公共引文关系边（强溯源校验：必填原文页码与引用上下文）。"""
    check_idempotency(db, idempotency_key, "create_citation")
    if payload.citing_literature_id == payload.cited_literature_id:
        raise HTTPException(status_code=400, detail="引文关系非法：文献不能引用自身")
    citing = db.get(Literature, payload.citing_literature_id)
    cited = db.get(Literature, payload.cited_literature_id)
    if not citing or not cited:
        raise HTTPException(status_code=404, detail="施引文献或被引文献不存在")
    exists = (
        db.query(Citation)
        .filter(
            Citation.citing_literature_id == payload.citing_literature_id,
            Citation.cited_literature_id == payload.cited_literature_id,
        )
        .first()
    )
    if exists:
        raise HTTPException(status_code=409, detail=f"该引文关系已存在（引文 #{exists.id}）")

    edge = Citation(
        citing_literature_id=payload.citing_literature_id,
        cited_literature_id=payload.cited_literature_id,
        relation_type=payload.relation_type,
        context_snippet=payload.context_snippet.strip(),
        page_number=payload.page_number,
        source_type=payload.source_type,
        created_by=user.id,
    )
    db.add(edge)
    db.flush()
    record_transition(
        db,
        entity_type="citation",
        entity_id=edge.id,
        from_status="",
        to_status="active",
        action="create",
        user=user,
        comment=f"新增可追溯引文边：{citing.id} -> {cited.id} (P.{edge.page_number})",
    )
    record_audit(
        db,
        user=user,
        action="create_citation",
        resource_type="citation",
        resource_id=edge.id,
        idempotency_key=idempotency_key,
        detail=f"{citing.id}->{cited.id}",
        request=request,
    )
    db.commit()
    return {"id": edge.id, "relation_type": edge.relation_type, "page_number": edge.page_number, "version": edge.version}


@router.put("/{citation_id}")
def update_citation(
    citation_id: int,
    payload: CitationUpdate,
    request: Request,
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    edge = db.get(Citation, citation_id)
    if not edge:
        raise HTTPException(status_code=404, detail="引文记录不存在")

    bump_version_atomic(db, Citation, edge, payload.version, f"引文 #{edge.id}")
    prev = edge.workflow_status
    if payload.relation_type is not None:
        edge.relation_type = payload.relation_type
    if payload.context_snippet is not None:
        edge.context_snippet = payload.context_snippet.strip()
    if payload.page_number is not None:
        edge.page_number = payload.page_number
    if payload.workflow_status in {"active", "withdrawn"}:
        edge.workflow_status = payload.workflow_status
    if payload.status in {"active", "disabled"}:
        edge.status = payload.status
    record_transition(
        db,
        entity_type="citation",
        entity_id=edge.id,
        from_status=prev,
        to_status=edge.workflow_status,
        action="update",
        user=user,
        comment=payload.comment or "更新引文证据",
    )
    record_audit(db, user=user, action="update", resource_type="citation", resource_id=edge.id, detail=payload.comment or "更新引文证据", request=request)
    db.commit()
    return {"id": edge.id, "workflow_status": edge.workflow_status, "status": edge.status, "version": edge.version}


@router.post("/{citation_id}/withdraw")
def withdraw_citation(
    citation_id: int,
    request: Request,
    payload: VersionCommentRequest | None = None,
    comment: str = Query(default=""),
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    edge = db.get(Citation, citation_id)
    if not edge:
        raise HTTPException(status_code=404, detail="引文记录不存在")

    bump_version_atomic(db, Citation, edge, payload.version if payload else None, f"引文 #{edge.id}")
    prev = edge.workflow_status
    edge.workflow_status = "withdrawn" if prev == "active" else "active"
    final_comment = (payload.comment.strip() if payload and payload.comment else "") or comment.strip() or (
        "撤回引文关系" if edge.workflow_status == "withdrawn" else "恢复引文关系"
    )
    action_name = "withdraw" if edge.workflow_status == "withdrawn" else "restore"
    record_transition(db, entity_type="citation", entity_id=edge.id, from_status=prev, to_status=edge.workflow_status, action=action_name, user=user, comment=final_comment)
    record_audit(db, user=user, action=f"{action_name}_citation", resource_type="citation", resource_id=edge.id, detail=final_comment, request=request)
    db.commit()
    return {"id": edge.id, "workflow_status": edge.workflow_status, "version": edge.version}


@router.post("/{citation_id}/toggle-status")
def toggle_citation_status(
    citation_id: int,
    request: Request,
    payload: VersionCommentRequest | None = None,
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    edge = db.get(Citation, citation_id)
    if not edge:
        raise HTTPException(status_code=404, detail="引文记录不存在")
    bump_version_atomic(db, Citation, edge, payload.version if payload else None, f"引文 #{edge.id}")
    edge.status = "disabled" if edge.status == "active" else "active"
    note_msg = (payload.comment.strip() if payload and payload.comment else "") or f"切换引文启停状态为 {edge.status}"
    record_transition(db, entity_type="citation", entity_id=edge.id, from_status=edge.workflow_status, to_status=edge.workflow_status, action="toggle_status", user=user, comment=note_msg)
    record_audit(db, user=user, action="toggle_status", resource_type="citation", resource_id=edge.id, detail=note_msg, request=request)
    db.commit()
    return {"id": edge.id, "status": edge.status, "version": edge.version}


@router.delete("/{citation_id}")
def delete_citation(
    citation_id: int,
    request: Request,
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    """文献管理员专属两段式安全物理删除引文：必须先停用（status == 'disabled'）才允许彻底删除，并写入审计日志。"""
    edge = db.get(Citation, citation_id)
    if not edge:
        raise HTTPException(status_code=404, detail="引文记录不存在")
    if edge.status != "disabled":
        raise HTTPException(
            status_code=400,
            detail="安全防误删拦截：请先点击「停用」下架该引文关系并核对确认后，再执行彻底删除",
        )
    summary = f"#{edge.citing_literature_id} --({edge.relation_type}, P.{edge.page_number})--> #{edge.cited_literature_id}"
    db.query(WorkflowTransition).filter(
        WorkflowTransition.entity_type == "citation",
        WorkflowTransition.entity_id == citation_id,
    ).delete(synchronize_session=False)
    db.delete(edge)
    record_audit(
        db,
        user=user,
        action="delete_citation",
        resource_type="citation",
        resource_id=citation_id,
        detail=f"彻底删除已停用引文关系：{summary}",
        request=request,
    )
    db.commit()
    return {"deleted": True, "id": citation_id}


@router.post("/batch-import")
def batch_import_citations(
    payload: MasterBatchImportRequest,
    request: Request,
    idempotency_key: str | None = Depends(get_idempotency_key),
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    check_idempotency(db, idempotency_key, "batch_import_citation")
    valid_lit_ids = {r[0] for r in db.query(Literature.id).all()}
    existing_edges = {(r[0], r[1]) for r in db.query(Citation.citing_literature_id, Citation.cited_literature_id).all()}
    allowed_relations = {"builds_on", "compares", "extends", "contradicts", "survey"}
    created, skipped = 0, 0
    for item in payload.items:
        try:
            src = int(item.get("citing_literature_id") or 0)
            dst = int(item.get("cited_literature_id") or 0)
            page_num = max(1, int(item.get("page_number") or 1))
        except (TypeError, ValueError):
            skipped += 1
            continue
        snippet = str(item.get("context_snippet") or "").strip()
        rel = str(item.get("relation_type") or "builds_on").strip()
        if rel not in allowed_relations:
            rel = "builds_on"
        if not src or not dst or src == dst or len(snippet) < 4:
            skipped += 1
            continue
        if src not in valid_lit_ids or dst not in valid_lit_ids or (src, dst) in existing_edges:
            skipped += 1
            continue
        existing_edges.add((src, dst))
        db.add(
            Citation(
                citing_literature_id=src,
                cited_literature_id=dst,
                relation_type=rel,
                context_snippet=snippet,
                page_number=page_num,
                source_type="batch_import",
                created_by=user.id,
            )
        )
        created += 1
    record_audit(
        db,
        user=user,
        action="batch_import_citation",
        resource_type="citation",
        idempotency_key=idempotency_key,
        detail=f"批量导入引文：新增 {created}，跳过 {skipped}",
        request=request,
    )
    db.commit()
    return {"created": created, "skipped": skipped}


@router.get("/graph")
def get_citation_graph(
    topic_id: int | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return analyze_citation_network(db, topic_id=topic_id, year_from=year_from, year_to=year_to)


@router.get("/path")
def get_citation_path(
    source_id: int = Query(...),
    target_id: int = Query(...),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return find_citation_path(db, source_id, target_id)
