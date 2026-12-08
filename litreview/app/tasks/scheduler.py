"""APScheduler 定时任务管理器：增量更新 Whoosh 索引 + 超期标引扫描提醒。"""

from __future__ import annotations

from apscheduler.schedulers.background import BackgroundScheduler

from ..config import settings
from .celery_app import incremental_index_sync_task, scan_overdue_tagging_task

_scheduler: BackgroundScheduler | None = None


def start_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        return
    _scheduler = BackgroundScheduler(timezone="Asia/Shanghai")
    _scheduler.add_job(
        incremental_index_sync_task,
        "interval",
        minutes=settings.sync_interval_minutes,
        id="whoosh_incremental_sync",
        replace_existing=True,
    )
    _scheduler.add_job(
        scan_overdue_tagging_task,
        "interval",
        minutes=5,
        id="overdue_tagging_scanner",
        replace_existing=True,
    )
    _scheduler.start()


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def scheduler_status() -> dict[str, object]:
    if _scheduler is None or not _scheduler.running:
        return {"running": False, "jobs": []}
    return {
        "running": True,
        "jobs": [
            {
                "id": job.id,
                "next_run_time": job.next_run_time.isoformat() if job.next_run_time else None,
            }
            for job in _scheduler.get_jobs()
        ],
    }
