"""全文检索、检索方案增改撤查、多进程批量检索、综述线索生成、统计报表分页/导出、异步任务与审计路由。"""

from __future__ import annotations

import math
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..auth import (
    ROLE_LIBRARIAN,
    ROLE_RESEARCHER,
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
from ..models import AsyncTaskRecord, AuditLog, Literature, Note, Reminder, SavedSearch, User, WorkflowTransition
from ..schemas import (
    BatchSearchRequest,
    SavedSearchCreate,
    SavedSearchUpdate,
    SearchQuery,
    SynthesisRequest,
    VersionCommentRequest,
)
from ..services.aiscientist_bridge import inspect_aiscientist_engine
from ..services.export_service import (
    build_excel_report,
    compute_dashboard_statistics,
    get_report_items_paginated,
)
from ..services.redis_client import cache_manager
from ..services.synthesis_service import generate_review_clues
from ..services.whoosh_service import (
    batch_search_multiprocess,
    remove_documents_from_index,
    search_whoosh,
)
from ..tasks.celery_app import (
    dispatch_index_task,
    execute_index_job,
    incremental_index_sync_task,
    scan_overdue_tagging_task,
)
from ..tasks.scheduler import scheduler_status

router = APIRouter(tags=["检索、综述、统计与审计"])


@router.get("/health")
def system_health(db: Session = Depends(get_db)):
    return {
        "status": "ok",
        "database_dialect": db.bind.dialect.name if db.bind else "unknown",
        "cache_mode": cache_manager.backend_mode,
        "scheduler": scheduler_status(),
        "aiscientist": inspect_aiscientist_engine(),
    }


@router.get("/aiscientist/status")
def aiscientist_status(_user: User = Depends(get_current_user)):
    return inspect_aiscientist_engine()


# ---------------------- 全文检索 & 多进程批量检索 & 检索方案(增/改/撤/查) ----------------------

@router.post("/search")
def fulltext_search(
    payload: SearchQuery,
    _user: User = Depends(get_current_user),
):
    return search_whoosh(
        q=payload.q,
        match_mode=payload.match_mode,
        topic_id=payload.topic_id,
        author=payload.author,
        method=payload.method,
        dataset=payload.dataset,
        year_from=payload.year_from,
        year_to=payload.year_to,
        page=payload.page,
        page_size=payload.page_size,
    )


@router.post("/search/batch")
def batch_fulltext_search(
    payload: BatchSearchRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    res = batch_search_multiprocess(payload.queries, limit_per_query=payload.limit_per_query)
    task_rec = AsyncTaskRecord(
        task_type="batch_search",
        status="succeeded",
        total_items=len(payload.queries),
        processed_items=len(payload.queries),
        payload={"queries": payload.queries},
        result_summary={"mode": res["mode"], "workers": res["workers"], "total_elapsed_ms": res["total_elapsed_ms"]},
        created_by=user.id,
    )
    db.add(task_rec)
    record_audit(db, user=user, action="batch_search", resource_type="search", detail=f"多进程批量检索 {len(payload.queries)} 条，耗时 {res['total_elapsed_ms']}ms", request=request)
    db.commit()
    res["task_id"] = task_rec.id
    return res


@router.post("/search/reindex")
def trigger_full_reindex(
    request: Request,
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    ids = [
        row[0]
        for row in db.query(Literature.id)
        .filter(Literature.status == "active", Literature.workflow_status != "withdrawn")
        .all()
    ]
    task = dispatch_index_task(db, literature_ids=ids, user_id=user.id, sync_fallback=True, prefer_celery=True, reset=True)
    record_audit(db, user=user, action="reindex_whoosh", resource_type="search", resource_id=task.id, detail=f"全量重建 Whoosh 索引（{len(ids)} 篇）", request=request)
    db.commit()
    return {"task_id": task.id, "indexed_count": len(ids), "status": task.status}


@router.get("/search/saved")
def list_saved_searches(
    q: str = "",
    workflow_status: str = "",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(SavedSearch).filter(SavedSearch.user_id == user.id)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter((SavedSearch.name.ilike(like)) | (SavedSearch.query_text.ilike(like)))
    if workflow_status:
        query = query.filter(SavedSearch.workflow_status == workflow_status)
    total = query.count()
    rows = query.order_by(SavedSearch.updated_at.desc()).offset((page - 1) * page_size).limit(page_size).all()
    pages = max(1, math.ceil(total / page_size)) if total else 0
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "items": [
            {
                "id": s.id,
                "name": s.name,
                "query_text": s.query_text,
                "match_mode": s.match_mode,
                "filters_json": s.filters_json or {},
                "workflow_status": s.workflow_status,
                "status": s.status,
                "version": s.version,
                "created_at": s.created_at.isoformat(),
                "updated_at": s.updated_at.isoformat(),
            }
            for s in rows
        ],
    }


@router.post("/search/saved")
def create_saved_search(
    payload: SavedSearchCreate,
    request: Request,
    idempotency_key: str | None = Depends(get_idempotency_key),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_idempotency(db, idempotency_key, "create_saved_search")
    clean_name = payload.name.strip()
    if db.query(SavedSearch).filter(SavedSearch.user_id == user.id, SavedSearch.name == clean_name).first():
        raise HTTPException(status_code=409, detail=f"检索方案重复拦截：您已创建同名检索方案「{clean_name}」")
    row = SavedSearch(
        user_id=user.id,
        team_id=user.team_id,
        name=clean_name,
        query_text=payload.query_text.strip(),
        match_mode=payload.match_mode,
        filters_json=payload.filters_json,
        workflow_status="active",
    )
    db.add(row)
    db.flush()
    record_transition(db, entity_type="saved_search", entity_id=row.id, from_status="", to_status="active", action="create", user=user, comment=payload.comment or "新增检索方案")
    record_audit(db, user=user, action="create_saved_search", resource_type="saved_search", resource_id=row.id, idempotency_key=idempotency_key, detail=f"新增检索方案「{row.name}」", request=request)
    db.commit()
    return {
        "id": row.id,
        "name": row.name,
        "query_text": row.query_text,
        "match_mode": row.match_mode,
        "filters_json": row.filters_json,
        "workflow_status": row.workflow_status,
        "version": row.version,
    }


@router.put("/search/saved/{search_id}")
def update_saved_search(
    search_id: int,
    payload: SavedSearchUpdate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.get(SavedSearch, search_id)
    if not row:
        raise HTTPException(status_code=404, detail="检索方案不存在")
    if row.user_id != user.id:
        raise HTTPException(status_code=403, detail="越权拦截：仅可修改本人创建的检索方案")
    if payload.name is not None and payload.name.strip() != row.name:
        if db.query(SavedSearch).filter(SavedSearch.user_id == user.id, SavedSearch.name == payload.name.strip(), SavedSearch.id != row.id).first():
            raise HTTPException(status_code=409, detail="检索方案名称已存在")

    bump_version_atomic(db, SavedSearch, row, payload.version, f"检索方案「{row.name}」")
    if payload.name is not None:
        row.name = payload.name.strip()
    if payload.query_text is not None:
        row.query_text = payload.query_text.strip()
    if payload.match_mode is not None:
        row.match_mode = payload.match_mode
    if payload.filters_json is not None:
        row.filters_json = payload.filters_json
    record_transition(db, entity_type="saved_search", entity_id=row.id, from_status=row.workflow_status, to_status=row.workflow_status, action="update", user=user, comment=payload.comment or "修改检索方案")
    record_audit(db, user=user, action="update_saved_search", resource_type="saved_search", resource_id=row.id, detail=f"修改检索方案「{row.name}」", request=request)
    db.commit()
    return {"id": row.id, "name": row.name, "workflow_status": row.workflow_status, "version": row.version}


@router.post("/search/saved/{search_id}/withdraw")
def withdraw_saved_search(
    search_id: int,
    request: Request,
    payload: VersionCommentRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.get(SavedSearch, search_id)
    if not row:
        raise HTTPException(status_code=404, detail="检索方案不存在")
    if row.user_id != user.id:
        raise HTTPException(status_code=403, detail="越权拦截：仅可撤回本人创建的检索方案")
    bump_version_atomic(db, SavedSearch, row, payload.version if payload else None, f"检索方案「{row.name}」")
    prev = row.workflow_status
    row.workflow_status = "withdrawn" if prev == "active" else "active"
    action = "withdraw" if row.workflow_status == "withdrawn" else "restore"
    comment = (payload.comment.strip() if payload and payload.comment else "") or ("撤回检索方案" if action == "withdraw" else "恢复检索方案")
    record_transition(db, entity_type="saved_search", entity_id=row.id, from_status=prev, to_status=row.workflow_status, action=action, user=user, comment=comment)
    record_audit(db, user=user, action=f"{action}_saved_search", resource_type="saved_search", resource_id=row.id, detail=comment, request=request)
    db.commit()
    return {"id": row.id, "workflow_status": row.workflow_status, "version": row.version}


@router.get("/search/saved/{search_id}/transitions")
def get_saved_search_transitions(
    search_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.get(SavedSearch, search_id)
    if not row:
        raise HTTPException(status_code=404, detail="检索方案不存在")
    if row.user_id != user.id:
        raise HTTPException(status_code=403, detail="越权拦截：仅可查看本人检索方案的流转记录")
    rows = (
        db.query(WorkflowTransition)
        .filter(WorkflowTransition.entity_type == "saved_search", WorkflowTransition.entity_id == row.id)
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


# ---------------------- 综述线索生成 + AIScientist 融合（仅研发人员与团队负责人） ----------------------

@router.post("/synthesis/generate")
def generate_synthesis(
    payload: SynthesisRequest,
    request: Request,
    user: User = Depends(require_roles(ROLE_RESEARCHER, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    result = generate_review_clues(
        db,
        user=user,
        topic_id=payload.topic_id,
        query=payload.query,
        literature_ids=payload.literature_ids,
        use_aiscientist=payload.use_aiscientist,
    )
    saved_note_id: int | None = None
    if payload.save_as_team_note and user.team_id is not None and result["paper_count"] > 0:
        anchors = []
        for clue in result["clues"]:
            anchors.extend(clue.get("evidence_anchors") or [])
        base_title = payload.note_title.strip() or f"{result['topic_name']} 综述线索汇总"
        final_title = base_title
        suffix = 2
        while (
            db.query(Note.id)
            .filter(Note.team_id == user.team_id, Note.title == final_title, Note.status == "active")
            .first()
            is not None
        ):
            final_title = f"{base_title} (#{suffix})"
            suffix += 1
        is_lead = user.role == ROLE_TEAM_LEAD
        init_status = "approved" if is_lead else "draft"
        note = Note(
            title=final_title,
            content=result["markdown_outline"],
            literature_id=anchors[0]["literature_id"] if anchors else None,
            team_id=user.team_id,
            author_user_id=user.id,
            note_type="ai_synthesis" if payload.use_aiscientist else "review_clue",
            evidence_anchors=anchors[:20],
            workflow_status=init_status,
            reviewed_by=user.id if is_lead else None,
            review_comment="团队负责人直接定稿发布" if is_lead else "",
        )
        db.add(note)
        db.flush()
        saved_note_id = note.id
        record_transition(
            db,
            entity_type="note",
            entity_id=note.id,
            from_status="",
            to_status=init_status,
            action="publish" if is_lead else "create",
            user=user,
            comment=(
                "团队负责人由综述线索生成器直接定稿发布至团队共享库"
                if is_lead
                else "由综述线索生成器保存为个人草稿（审批通过前仅本人与团队负责人可见）"
            ),
        )
        result["saved_note_status"] = init_status

    record_audit(
        db,
        user=user,
        action="generate_synthesis",
        resource_type="synthesis",
        resource_id=saved_note_id or "",
        detail=f"生成综述线索《{result['topic_name']}》（纳入 {result['paper_count']} 篇，AIScientist={payload.use_aiscientist}）",
        request=request,
    )
    db.commit()
    result["saved_note_id"] = saved_note_id
    return result


# ---------------------- 统计看板、分页明细报表与 Excel 导出（仅文献管理员与团队负责人） ----------------------

@router.get("/stats/dashboard")
def get_dashboard_stats(
    year_from: int | None = None,
    year_to: int | None = None,
    topic_id: int | None = None,
    workflow_status: str | None = None,
    team_id: int | None = None,
    user: User = Depends(require_roles(ROLE_LIBRARIAN, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    return compute_dashboard_statistics(
        db,
        user=user,
        year_from=year_from,
        year_to=year_to,
        topic_id=topic_id,
        workflow_status=workflow_status,
        team_id=team_id,
    )


@router.get("/stats/report-items")
def get_stats_report_items(
    year_from: int | None = None,
    year_to: int | None = None,
    topic_id: int | None = None,
    workflow_status: str | None = None,
    team_id: int | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    user: User = Depends(require_roles(ROLE_LIBRARIAN, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    return get_report_items_paginated(
        db,
        user=user,
        year_from=year_from,
        year_to=year_to,
        topic_id=topic_id,
        workflow_status=workflow_status,
        team_id=team_id,
        page=page,
        page_size=page_size,
    )


@router.get("/stats/export")
def export_stats_excel(
    request: Request,
    year_from: int | None = None,
    year_to: int | None = None,
    topic_id: int | None = None,
    workflow_status: str | None = None,
    team_id: int | None = None,
    user: User = Depends(require_roles(ROLE_LIBRARIAN, ROLE_TEAM_LEAD)),
    db: Session = Depends(get_db),
):
    xlsx_bytes = build_excel_report(
        db,
        user=user,
        year_from=year_from,
        year_to=year_to,
        topic_id=topic_id,
        workflow_status=workflow_status,
        team_id=team_id,
    )
    record_audit(db, user=user, action="export_excel", resource_type="report", detail="导出科技文献与综述统计 Excel 报表", request=request)
    db.commit()
    filename = quote("科技文献检索与综述统计报表.xlsx")
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


# ---------------------- 异步任务管理（仅文献管理员专属：重试、回滚与定时触发） ----------------------

@router.get("/tasks")
def list_async_tasks(
    task_type: str = "",
    status: str = "",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    query = db.query(AsyncTaskRecord)
    if task_type:
        query = query.filter(AsyncTaskRecord.task_type == task_type)
    if status:
        query = query.filter(AsyncTaskRecord.status == status)
    total = query.count()
    rows = query.order_by(AsyncTaskRecord.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    pages = max(1, math.ceil(total / page_size)) if total else 0
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "items": [
            {
                "id": r.id,
                "task_type": r.task_type,
                "status": r.status,
                "total_items": r.total_items,
                "processed_items": r.processed_items,
                "failed_items": r.failed_items,
                "retry_count": r.retry_count,
                "result_summary": r.result_summary,
                "error_message": r.error_message,
                "created_at": r.created_at.isoformat(),
                "updated_at": r.updated_at.isoformat(),
            }
            for r in rows
        ],
    }


@router.post("/tasks/{task_id}/retry")
def retry_async_task(
    task_id: int,
    request: Request,
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    rec = db.get(AsyncTaskRecord, task_id)
    if not rec:
        raise HTTPException(status_code=404, detail="异步任务不存在")
    if rec.task_type not in {"whoosh_index", "scheduled_sync"}:
        raise HTTPException(status_code=400, detail="当前仅支持重试 Whoosh 索引或定时增量同步任务")
    if rec.status in {"running", "retrying"}:
        raise HTTPException(status_code=409, detail=f"任务 #{rec.id} 正在执行中，请勿重复点击重试")
    lit_ids = list((rec.payload or {}).get("literature_ids") or [])
    rec.retry_count += 1
    rec.status = "retrying"
    rec.failed_items = 0
    rec.error_message = ""
    db.commit()
    try:
        if rec.task_type == "scheduled_sync" and not lit_ids:
            res = incremental_index_sync_task()
            rec.status = "succeeded"
            rec.error_message = ""
            rec.result_summary = res
        else:
            res = execute_index_job(rec.id, lit_ids)
        record_audit(db, user=user, action="retry_task", resource_type="async_task", resource_id=rec.id, detail=f"重试任务 #{rec.id} 成功", request=request)
        db.commit()
        return {"task_id": rec.id, "retry_count": rec.retry_count, "result": res}
    except Exception as exc:
        record_audit(db, user=user, action="retry_task_failed", resource_type="async_task", resource_id=rec.id, status_code=500, detail=f"重试任务 #{rec.id} 失败：{exc}", request=request)
        db.commit()
        raise HTTPException(status_code=500, detail=f"任务 #{rec.id} 重试执行失败：{exc}") from exc


@router.post("/tasks/{task_id}/rollback")
def rollback_batch_task(
    task_id: int,
    request: Request,
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    """对批量导入任务执行回滚：停用并撤回该批次文献、释放标题/DOI 去重占用并移出 Whoosh 索引。"""
    rec = db.get(AsyncTaskRecord, task_id)
    if not rec:
        raise HTTPException(status_code=404, detail="任务不存在")
    if rec.task_type != "batch_import":
        raise HTTPException(status_code=400, detail="仅批量导入任务支持批次回滚")
    if rec.status == "rolled_back":
        raise HTTPException(status_code=409, detail="该批次任务已回滚，请勿重复操作")

    lit_ids = list((rec.payload or {}).get("inserted_ids") or [])
    lits = db.query(Literature).filter(Literature.id.in_(lit_ids)).all() if lit_ids else []
    for lit in lits:
        prev = lit.workflow_status
        lit.status = "disabled"
        lit.workflow_status = "withdrawn"
        lit.index_status = "removed"
        # 释放标题与 DOI 唯一约束占用，确保批次回滚后可修正数据并重新导入
        lit.doi = None
        if not lit.normalized_title.startswith(f"__rb_{lit.id}__"):
            lit.normalized_title = f"__rb_{lit.id}__{lit.normalized_title}"[:500]
        record_transition(
            db,
            entity_type="literature",
            entity_id=lit.id,
            from_status=prev,
            to_status="withdrawn",
            action="rollback",
            user=user,
            comment=f"随批量导入任务 #{rec.id} 执行批次回滚",
        )
    remove_documents_from_index([lit.id for lit in lits])
    rec.status = "rolled_back"
    record_audit(db, user=user, action="rollback_task", resource_type="async_task", resource_id=rec.id, detail=f"回滚批次导入任务 #{rec.id}（影响 {len(lits)} 篇文献）", request=request)
    db.commit()
    return {"task_id": rec.id, "rolled_back_count": len(lits), "status": rec.status}


@router.post("/tasks/trigger-scheduled")
def trigger_scheduled_jobs(
    request: Request,
    user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    sync_res = incremental_index_sync_task()
    overdue_res = scan_overdue_tagging_task()
    record_audit(db, user=user, action="trigger_scheduled", resource_type="scheduler", detail=f"手动触发定时增量同步与超期扫描：{sync_res}, {overdue_res}", request=request)
    db.commit()
    return {"incremental_sync": sync_res, "overdue_scan": overdue_res}


# ---------------------- 审计日志与提醒中心 ----------------------

@router.get("/audit-logs")
def list_audit_logs(
    action: str = "",
    resource_type: str = "",
    username: str = "",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    _user: User = Depends(require_roles(ROLE_LIBRARIAN)),
    db: Session = Depends(get_db),
):
    query = db.query(AuditLog)
    if action:
        query = query.filter(AuditLog.action.ilike(f"%{action}%"))
    if resource_type:
        query = query.filter(AuditLog.resource_type == resource_type)
    if username:
        query = query.filter(AuditLog.username.ilike(f"%{username}%"))
    total = query.count()
    rows = query.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    pages = max(1, math.ceil(total / page_size)) if total else 0
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "items": [
            {
                "id": a.id,
                "username": a.username,
                "user_role": a.user_role,
                "action": a.action,
                "resource_type": a.resource_type,
                "resource_id": a.resource_id,
                "status_code": a.status_code,
                "detail": a.detail,
                "ip_address": a.ip_address,
                "created_at": a.created_at.isoformat(),
            }
            for a in rows
        ],
    }


def _scoped_reminders_query(db: Session, user: User):
    if user.role == ROLE_LIBRARIAN or user.team_id is None:
        return db.query(Reminder).filter(Reminder.user_id == user.id)
    return db.query(Reminder).filter(
        (Reminder.user_id == user.id) | ((Reminder.user_id.is_(None)) & (Reminder.team_id == user.team_id))
    )


def _assert_reminder_access(rem: Reminder, user: User) -> None:
    if rem.user_id is not None:
        if rem.user_id != user.id:
            raise HTTPException(status_code=403, detail="越权拦截：无权操作他人提醒")
    elif rem.team_id is not None:
        if user.role == ROLE_LIBRARIAN or user.team_id is None or rem.team_id != user.team_id:
            raise HTTPException(status_code=403, detail="越权拦截：无权操作其他研发团队的提醒")
    else:
        if user.role != ROLE_LIBRARIAN:
            raise HTTPException(status_code=403, detail="越权拦截：无权操作全局系统提醒")


@router.get("/reminders")
def list_reminders(
    unread_only: bool = False,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = _scoped_reminders_query(db, user)
    if unread_only:
        q = q.filter(Reminder.is_read.is_(False))
    rows = q.order_by(Reminder.is_read.asc(), Reminder.created_at.desc()).limit(50).all()
    return [
        {
            "id": r.id,
            "entity_type": r.entity_type,
            "entity_id": r.entity_id,
            "reminder_type": r.reminder_type,
            "message": r.message,
            "is_read": r.is_read,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.post("/reminders/read-all")
def mark_all_reminders_read(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """将当前用户可见的全部未读提醒一键标记为已读。"""
    q = _scoped_reminders_query(db, user).filter(Reminder.is_read.is_(False))
    updated = q.update({Reminder.is_read: True}, synchronize_session=False)
    db.commit()
    return {"updated": int(updated or 0)}


@router.delete("/reminders/read")
def clear_read_reminders(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """一键清空当前用户可见的全部已读提醒，防止旧消息堆积覆盖重要新提醒。"""
    q = _scoped_reminders_query(db, user).filter(Reminder.is_read.is_(True))
    deleted = q.delete(synchronize_session=False)
    db.commit()
    return {"deleted": int(deleted or 0)}


@router.post("/reminders/{reminder_id}/read")
def mark_reminder_read(
    reminder_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rem = db.get(Reminder, reminder_id)
    if not rem:
        raise HTTPException(status_code=404, detail="提醒不存在")
    _assert_reminder_access(rem, user)
    rem.is_read = True
    db.commit()
    return {"id": rem.id, "is_read": True}


@router.delete("/reminders/{reminder_id}")
def delete_read_reminder(
    reminder_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """删除单条已读提醒（防误删未读消息 + 严格本人/本团队隔离）。"""
    rem = db.get(Reminder, reminder_id)
    if not rem:
        raise HTTPException(status_code=404, detail="提醒不存在")
    _assert_reminder_access(rem, user)
    if not rem.is_read:
        raise HTTPException(status_code=400, detail="仅支持删除已读消息，请先点击「标记已读」后再删除")
    db.delete(rem)
    db.commit()
    return {"deleted": True, "id": reminder_id}
