"""数据库连接与会话管理（原生支持 PostgreSQL，兼容本地 SQLite 离线测试）。"""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


def _build_engine(database_url: str):
    kwargs: dict[str, Any] = {"pool_pre_ping": True, "future": True}
    if database_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 15.0}
    else:
        kwargs["pool_size"] = 10
        kwargs["max_overflow"] = 20
    eng = create_engine(database_url, **kwargs)
    if database_url.startswith("sqlite"):
        @event.listens_for(eng, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA temp_store=MEMORY")
            cursor.execute("PRAGMA busy_timeout=15000")
            cursor.close()
    return eng


engine = _build_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def reset_engine(database_url: str) -> None:
    """供测试套件切换独立测试数据库使用。"""
    global engine, SessionLocal
    engine.dispose()
    engine = _build_engine(database_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db() -> None:
    from . import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "literatures" in tables:
        cols = {c["name"] for c in inspector.get_columns("literatures")}
        if "pending_tags" not in cols:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE literatures ADD COLUMN pending_tags JSON"))
    if "teams" in tables:
        tcols = {c["name"] for c in inspector.get_columns("teams")}
        if "invite_code" not in tcols:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE teams ADD COLUMN invite_code VARCHAR(32)"))
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_teams_invite_code ON teams (invite_code)"))
        # 自动为历史存量团队补齐专属邀请码（种子团队使用易记邀请码，其余自动随机生成）
        preset_codes = {"ITS-LAB": "ITS-2026", "AI4SCI": "AI4SCI-2026", "RAIL-OM": "RAIL-2026"}
        with SessionLocal() as db:
            missing = db.query(models.Team).filter(
                (models.Team.invite_code.is_(None)) | (models.Team.invite_code == "")
            ).all()
            if missing:
                used = {
                    r[0]
                    for r in db.query(models.Team.invite_code).filter(models.Team.invite_code.isnot(None)).all()
                    if r[0]
                }
                for tm in missing:
                    cand = preset_codes.get(tm.code)
                    if not cand or cand in used:
                        cand = models.generate_team_invite_code(tm.code)
                        while cand in used:
                            cand = models.generate_team_invite_code(tm.code)
                    tm.invite_code = cand
                    used.add(cand)
                db.commit()


    if engine.dialect.name == "postgresql":
        pg_table_comments = {
            "literatures": "核心业务表 1/6：文献（标题/DOI去重、主题方法数据集标引、PDF元数据与审核流转）",
            "authors": "核心业务表 2/6：作者（作者主数据、ORCID、单位与研究方向）",
            "topics": "核心业务表 3/6：主题（树形研究主题分类与关键词体系）",
            "citations": "核心业务表 4/6：引文（有向引文关系边、关系类型、原文页码与引用上下文）",
            "notes": "核心业务表 5/6：笔记（团队内隔离的研读笔记与可追溯综述线索）",
            "teams": "核心业务表 6/6：团队（研发团队组织边界与成员邀请码隔离）",
            "literature_authors": "多对多关联表：文献-作者署名顺序关系",
            "literature_topics": "多对多关联表：文献-主题标引关系",
            "users": "系统权限表：用户账号与三类 RBAC 角色（librarian/team_lead/researcher）",
            "workflow_transitions": "治理追溯表：业务单据状态流转历史",
            "audit_logs": "安全治理表：全局审计日志与幂等防重记录",
            "async_tasks": "异步调度表：批量导入/索引构建/定时同步任务追踪",
            "reminders": "消息提醒表：超期标引预警、标签修改回信与笔记审批通知",
            "saved_searches": "检索方案表：个人可复用全文检索方案",
        }
        with engine.begin() as conn:
            for tbl_name, comment in pg_table_comments.items():
                if tbl_name in tables:
                    safe_comment = comment.replace("'", "''")
                    conn.execute(text(f"COMMENT ON TABLE \"{tbl_name}\" IS '{safe_comment}'"))


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
