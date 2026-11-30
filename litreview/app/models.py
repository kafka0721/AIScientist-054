"""PostgreSQL 核心 6 表（文献、作者、主题、引文、笔记、团队）及权限/流转/任务/审计模型。"""

from __future__ import annotations

from datetime import datetime, timezone
import re
import secrets
from typing import Any

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


_INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_team_invite_code(team_code: str = "") -> str:
    prefix = re.sub(r"[^A-Z0-9]+", "", (team_code or "TEAM").upper())[:6] or "TEAM"
    suffix = "".join(secrets.choice(_INVITE_ALPHABET) for _ in range(4))
    return f"{prefix}-{suffix}"


literature_authors = Table(
    "literature_authors",
    Base.metadata,
    Column("literature_id", ForeignKey("literatures.id", ondelete="CASCADE"), primary_key=True),
    Column("author_id", ForeignKey("authors.id", ondelete="CASCADE"), primary_key=True),
    Column("author_order", Integer, default=1, nullable=False),
)

literature_topics = Table(
    "literature_topics",
    Base.metadata,
    Column("literature_id", ForeignKey("literatures.id", ondelete="CASCADE"), primary_key=True),
    Column("topic_id", ForeignKey("topics.id", ondelete="CASCADE"), primary_key=True),
)


class Team(Base):
    """核心表 1：团队（笔记与共享综述的访问隔离边界）。"""

    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    invite_code: Mapped[str | None] = mapped_column(String(32), unique=True, nullable=True, index=True)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    leader_name: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    members: Mapped[list["User"]] = relationship("User", back_populates="team")
    notes: Mapped[list["Note"]] = relationship("Note", back_populates="team")


class User(Base):
    """系统用户与 RBAC 角色（researcher / librarian / team_lead）。"""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(80), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    team: Mapped["Team | None"] = relationship("Team", back_populates="members")


class Author(Base):
    """核心表 2：作者。"""

    __tablename__ = "authors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    orcid: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True, index=True)
    affiliation: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    email: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    research_areas: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    literatures: Mapped[list["Literature"]] = relationship(
        "Literature", secondary=literature_authors, back_populates="authors"
    )


class Topic(Base):
    """核心表 3：主题（支持层级分类与关键词体系）。"""

    __tablename__ = "topics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("topics.id", ondelete="SET NULL"), nullable=True)
    keywords: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    literatures: Mapped[list["Literature"]] = relationship(
        "Literature", secondary=literature_topics, back_populates="topics"
    )


class Literature(Base):
    """核心表 4：文献（含标题/DOI去重、方法与数据集标引、流程状态与附件）。"""

    __tablename__ = "literatures"
    __table_args__ = (
        UniqueConstraint("normalized_title", name="uq_literatures_norm_title"),
        Index("ix_literatures_norm_title", "normalized_title"),
        Index("ix_literatures_year_status", "year", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    normalized_title: Mapped[str] = mapped_column(String(500), nullable=False)
    doi: Mapped[str | None] = mapped_column(String(180), unique=True, nullable=True, index=True)
    abstract: Mapped[str] = mapped_column(Text, default="", nullable=False)
    full_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    year: Mapped[int] = mapped_column(Integer, default=2025, nullable=False, index=True)
    venue: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    methods: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    datasets: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    keywords: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    pending_tags: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True, default=None)
    pdf_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    page_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    workflow_status: Mapped[str] = mapped_column(String(32), default="pending_tagging", nullable=False, index=True)
    index_status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False, index=True)
    tag_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_overdue: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False, index=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True)
    uploaded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    review_comment: Mapped[str] = mapped_column(Text, default="", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    authors: Mapped[list["Author"]] = relationship(
        "Author", secondary=literature_authors, back_populates="literatures"
    )
    topics: Mapped[list["Topic"]] = relationship(
        "Topic", secondary=literature_topics, back_populates="literatures"
    )
    notes: Mapped[list["Note"]] = relationship("Note", back_populates="literature")


class Citation(Base):
    """核心表 5：引文（每条引文边必须保留原文上下文摘录与页码以可追溯）。"""

    __tablename__ = "citations"
    __table_args__ = (
        UniqueConstraint("citing_literature_id", "cited_literature_id", name="uq_citation_edge"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    citing_literature_id: Mapped[int] = mapped_column(
        ForeignKey("literatures.id", ondelete="CASCADE"), nullable=False, index=True
    )
    cited_literature_id: Mapped[int] = mapped_column(
        ForeignKey("literatures.id", ondelete="CASCADE"), nullable=False, index=True
    )
    relation_type: Mapped[str] = mapped_column(String(32), default="builds_on", nullable=False)
    context_snippet: Mapped[str] = mapped_column(Text, nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)
    workflow_status: Mapped[str] = mapped_column(String(24), default="active", nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False, index=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    citing_literature: Mapped["Literature"] = relationship("Literature", foreign_keys=[citing_literature_id])
    cited_literature: Mapped["Literature"] = relationship("Literature", foreign_keys=[cited_literature_id])


class Note(Base):
    """核心表 6：笔记与综述线索（严格仅团队内可见，含原文溯源锚点）。"""

    __tablename__ = "notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    literature_id: Mapped[int | None] = mapped_column(
        ForeignKey("literatures.id", ondelete="SET NULL"), nullable=True, index=True
    )
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), nullable=False, index=True)
    author_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    note_type: Mapped[str] = mapped_column(String(32), default="reading_note", nullable=False, index=True)
    evidence_anchors: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    attachment_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    workflow_status: Mapped[str] = mapped_column(String(24), default="draft", nullable=False, index=True)
    review_comment: Mapped[str] = mapped_column(Text, default="", nullable=False)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    literature: Mapped["Literature | None"] = relationship("Literature", back_populates="notes")
    team: Mapped["Team"] = relationship("Team", back_populates="notes")
    author_user: Mapped["User"] = relationship("User", foreign_keys=[author_user_id])


class WorkflowTransition(Base):
    """业务节点状态流转记录（记录操作人、时间与意见）。"""

    __tablename__ = "workflow_transitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    from_status: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    operator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    operator_name: Mapped[str] = mapped_column(String(80), default="system", nullable=False)
    comment: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AuditLog(Base):
    """全局审计日志与幂等记录。"""

    __tablename__ = "audit_logs"
    __table_args__ = (
        UniqueConstraint("idempotency_key", "action", name="uq_audit_idempotency_action"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    username: Mapped[str] = mapped_column(String(64), default="anonymous", nullable=False)
    user_role: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    resource_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    status_code: Mapped[int] = mapped_column(Integer, default=200, nullable=False)
    detail: Mapped[str] = mapped_column(Text, default="", nullable=False)
    ip_address: Mapped[str] = mapped_column(String(64), default="127.0.0.1", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class AsyncTaskRecord(Base):
    """异步任务与并发批处理执行追踪（支持失败重试与回滚）。"""

    __tablename__ = "async_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), default="queued", nullable=False, index=True)
    total_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    processed_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    result_summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class Reminder(Base):
    """关键节点提醒与超期未标引预警。"""

    __tablename__ = "reminders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), nullable=True, index=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)
    reminder_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class SavedSearch(Base):
    """节点 3 全文检索方案（支持新增、修改、撤回、查询与状态流转记录）。"""

    __tablename__ = "saved_searches"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_saved_search_user_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    query_text: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    match_mode: Mapped[str] = mapped_column(String(16), default="smart", nullable=False)
    filters_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    workflow_status: Mapped[str] = mapped_column(String(24), default="active", nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
