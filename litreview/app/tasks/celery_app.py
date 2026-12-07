"""Celery 异步索引任务 + 本地无 Broker 时透明线程池调度与失败重试。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import time
from typing import Any

from celery import Celery
from sqlalchemy.orm import joinedload

from .. import database
from ..auth import ROLE_LIBRARIAN, ROLE_TEAM_LEAD
from ..config import settings
from ..models import AsyncTaskRecord, Literature, Reminder, User, WorkflowTransition
from ..services.redis_client import cache_manager
from ..services.whoosh_service import index_documents_batch, serialize_literature_for_index

celery_app = Celery(
    "litreview054",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Asia/Shanghai",
    enable_utc=True,
    task_always_eager=settings.celery_always_eager,
    beat_schedule={
        "incremental-whoosh-sync": {
            "task": "litreview.incremental_index_sync",
            "schedule": settings.sync_interval_minutes * 60.0,
        },
        "scan-overdue-tagging": {
            "task": "litreview.scan_overdue_tagging",
            "schedule": 300.0,
        },
    },
)

_fallback_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="litreview-async")
_celery_worker_probe_ts: float = 0.0
_celery_worker_online: bool = False


def _has_live_celery_worker() -> bool:
    """探测是否有在线 Celery Worker 消费队列（缓存 30 秒），避免 Redis 在线但未启 Worker 时任务长期卡在 queued。"""
    global _celery_worker_probe_ts, _celery_worker_online
    now = time.monotonic()
    if _celery_worker_probe_ts > 0 and (now - _celery_worker_probe_ts) < 30.0:
        return _celery_worker_online
    _celery_worker_probe_ts = now
    try:
        replies = celery_app.control.inspect(timeout=0.3).ping()
        _celery_worker_online = bool(replies)
    except Exception:
        _celery_worker_online = False
    return _celery_worker_online


def execute_index_job(task_record_id: int, literature_ids: list[int], *, reset: bool = False) -> dict[str, Any]:
    """真正执行 Whoosh 批量/增量索引构建并回写数据库状态。"""
    db = database.SessionLocal()
    try:
        record = db.get(AsyncTaskRecord, task_record_id)
        if record:
            record.status = "running"
            db.commit()

        lits = (
            db.query(Literature)
            .options(joinedload(Literature.authors), joinedload(Literature.topics))
            .filter(
                Literature.id.in_(literature_ids),
                Literature.status == "active",
                Literature.workflow_status != "withdrawn",
            )
            .all()
        )
        docs = [serialize_literature_for_index(lit) for lit in lits]
        indexed_count = index_documents_batch(docs, reset=reset)

        for lit in lits:
            lit.index_status = "indexed"
        if task_record_id:
            db.query(AsyncTaskRecord).filter(AsyncTaskRecord.id == task_record_id).update(
                {
                    AsyncTaskRecord.status: "succeeded",
                    AsyncTaskRecord.total_items: len(lits),
                    AsyncTaskRecord.processed_items: indexed_count,
                    AsyncTaskRecord.failed_items: max(0, len(lits) - indexed_count),
                    AsyncTaskRecord.result_summary: {
                        "indexed_count": indexed_count,
                        "literature_ids": [lit.id for lit in lits[:30]],
                    },
                    AsyncTaskRecord.error_message: "",
                    AsyncTaskRecord.updated_at: datetime.now(timezone.utc),
                },
                synchronize_session=False,
            )
        db.commit()
        return {"indexed_count": indexed_count}
    except Exception as exc:
        db.rollback()
        if literature_ids:
            db.query(Literature).filter(Literature.id.in_(literature_ids)).update(
                {Literature.index_status: "failed"}, synchronize_session=False
            )
        record = db.get(AsyncTaskRecord, task_record_id)
        if record:
            db.query(AsyncTaskRecord).filter(AsyncTaskRecord.id == task_record_id).update(
                {
                    AsyncTaskRecord.status: "failed",
                    AsyncTaskRecord.failed_items: len(literature_ids),
                    AsyncTaskRecord.error_message: str(exc),
                    AsyncTaskRecord.updated_at: datetime.now(timezone.utc),
                },
                synchronize_session=False,
            )
            db.add(
                Reminder(
                    user_id=record.created_by,
                    entity_type="async_task",
                    entity_id=record.id,
                    reminder_type="index_failed",
                    message=f"Whoosh 异步索引任务 #{record.id} 执行失败：{exc}，请在任务中心点击重试。",
                )
            )
        db.commit()
        raise
    finally:
        db.close()


@celery_app.task(
    name="litreview.index_literatures",
    bind=True,
    max_retries=3,
    default_retry_delay=5,
    soft_time_limit=240,
    time_limit=300,
)
def index_literatures_celery_task(self, task_record_id: int, literature_ids: list[int], reset: bool = False) -> dict[str, Any]:
    try:
        return execute_index_job(task_record_id, literature_ids, reset=reset)
    except Exception as exc:
        raise self.retry(exc=exc)


@celery_app.task(name="litreview.incremental_index_sync", soft_time_limit=240, time_limit=300)
def incremental_index_sync_task() -> dict[str, Any]:
    """Scheduled 增量更新：扫描所有 pending/failed 的有效未撤回文献补建 Whoosh 索引。"""
    db = database.SessionLocal()
    try:
        pending = (
            db.query(Literature)
            .options(joinedload(Literature.authors), joinedload(Literature.topics))
            .filter(
                Literature.status == "active",
                Literature.workflow_status != "withdrawn",
                Literature.index_status.in_(["pending", "failed"]),
            )
            .all()
        )
        if not pending:
            return {"synced": 0}
        try:
            docs = [serialize_literature_for_index(lit) for lit in pending]
            count = index_documents_batch(docs)
            for lit in pending:
                lit.index_status = "indexed"
            rec = AsyncTaskRecord(
                task_type="scheduled_sync",
                status="succeeded",
                total_items=len(pending),
                processed_items=count,
                payload={"literature_ids": [lit.id for lit in pending]},
                result_summary={"synced": count, "executed_at": datetime.now(timezone.utc).isoformat()},
            )
            db.add(rec)
            db.commit()
            return {"synced": count}
        except Exception as exc:
            db.rollback()
            ids = [lit.id for lit in pending]
            db.query(Literature).filter(Literature.id.in_(ids)).update(
                {Literature.index_status: "failed"}, synchronize_session=False
            )
            rec = AsyncTaskRecord(
                task_type="scheduled_sync",
                status="failed",
                total_items=len(ids),
                failed_items=len(ids),
                payload={"literature_ids": ids},
                error_message=str(exc),
            )
            db.add(rec)
            db.commit()
            raise
    finally:
        db.close()


@celery_app.task(name="litreview.scan_overdue_tagging", soft_time_limit=120, time_limit=180)
def scan_overdue_tagging_task() -> dict[str, Any]:
    """定时扫描超期未完成标引或超期未审核提案的文献，自动置为超期、写流转日志并派发提醒。"""
    db = database.SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        overdue_lits = (
            db.query(Literature)
            .filter(
                Literature.status == "active",
                Literature.workflow_status.in_(["pending_tagging", "pending_review"]),
                Literature.tag_due_at.is_not(None),
                Literature.tag_due_at < now,
                Literature.is_overdue.is_(False),
            )
            .all()
        )
        librarians = db.query(User).filter(User.role == ROLE_LIBRARIAN, User.is_active.is_(True)).all()
        for lit in overdue_lits:
            lit.is_overdue = True
            db.add(
                WorkflowTransition(
                    entity_type="literature",
                    entity_id=lit.id,
                    from_status=lit.workflow_status,
                    to_status=lit.workflow_status,
                    action="overdue_alert",
                    operator_id=None,
                    operator_name="system-scheduler",
                    comment=f"定时任务检测文献标引/审核已超过截止时间（{lit.tag_due_at.isoformat()}），已触发超期预警",
                )
            )
            if lit.workflow_status == "pending_review":
                reviewers = list(librarians) + (
                    db.query(User)
                    .filter(User.role == ROLE_TEAM_LEAD, User.team_id == lit.team_id, User.is_active.is_(True))
                    .all()
                    if lit.team_id is not None
                    else []
                )
                for rev in reviewers:
                    db.add(
                        Reminder(
                            user_id=rev.id,
                            team_id=rev.team_id,
                            entity_type="literature",
                            entity_id=lit.id,
                            reminder_type="overdue_review",
                            message=f"文献《{lit.title[:40]}》的标引提案已超期未审核，请尽快处理。",
                        )
                    )
            else:
                db.add(
                    Reminder(
                        user_id=lit.uploaded_by,
                        team_id=lit.team_id if lit.uploaded_by is None else None,
                        entity_type="literature",
                        entity_id=lit.id,
                        reminder_type="overdue_tagging",
                        message=f"文献《{lit.title[:40]}》已超过标引截止时间，请尽快完成主题/方法/数据集标引。",
                    )
                )
        db.commit()
        return {"overdue_marked": len(overdue_lits)}
    finally:
        db.close()


def dispatch_index_task(
    db,
    *,
    literature_ids: list[int],
    user_id: int | None,
    sync_fallback: bool = False,
    prefer_celery: bool = True,
    reset: bool = False,
) -> AsyncTaskRecord:
    """派发 Whoosh 异步建索引任务：Redis 在线时优先走 Celery Worker，不可达时再按 sync_fallback 降级。"""
    rec = AsyncTaskRecord(
        task_type="whoosh_index",
        status="queued",
        total_items=len(literature_ids),
        payload={"literature_ids": literature_ids, "reset": reset},
        created_by=user_id,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)

    if not literature_ids and not reset:
        rec.status = "succeeded"
        db.commit()
        return rec

    if prefer_celery and cache_manager.backend_mode == "redis" and not settings.celery_always_eager and _has_live_celery_worker():
        try:
            async_res = index_literatures_celery_task.delay(rec.id, literature_ids, reset)
            rec.result_summary = {"dispatch_mode": "celery", "celery_task_id": str(async_res.id)}
            db.commit()
            return rec
        except Exception:
            pass

    if sync_fallback:
        execute_index_job(rec.id, literature_ids, reset=reset)
        db.refresh(rec)
    else:
        _fallback_executor.submit(execute_index_job, rec.id, literature_ids, reset=reset)
    return rec
