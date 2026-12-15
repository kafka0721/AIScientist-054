"""多维统计报表聚合、分页明细报表与 openpyxl Excel 导出服务（看板与导出 100% 同口径）。"""

from __future__ import annotations

import io
import math
from collections import Counter
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy.orm import Session, joinedload

from ..auth import ROLE_LIBRARIAN
from ..models import Author, Citation, Literature, Note, Team, Topic, User


def _query_scoped_dataset(
    db: Session,
    *,
    user: User,
    year_from: int | None = None,
    year_to: int | None = None,
    topic_id: int | None = None,
    workflow_status: str | None = None,
    team_id: int | None = None,
) -> dict[str, Any]:
    """统一统计与导出口径：仅计入 active 文献与有效双端引文，笔记严格按团队隔离（管理员不读取团队私有笔记）。"""
    lit_q = (
        db.query(Literature)
        .options(joinedload(Literature.topics), joinedload(Literature.authors))
        .filter(Literature.status == "active")
    )
    if year_from is not None:
        lit_q = lit_q.filter(Literature.year >= year_from)
    if year_to is not None:
        lit_q = lit_q.filter(Literature.year <= year_to)
    if workflow_status:
        lit_q = lit_q.filter(Literature.workflow_status == workflow_status)
    if team_id is not None:
        lit_q = lit_q.filter(Literature.team_id == team_id)

    lits = lit_q.all()
    lits.sort(key=lambda lit: (-lit.year, -lit.id))
    if topic_id is not None:
        lits = [lit for lit in lits if any(t.id == topic_id and t.status == "active" for t in lit.topics)]

    lit_ids = {lit.id for lit in lits}
    active_citations = (
        db.query(Citation)
        .filter(Citation.status == "active", Citation.workflow_status == "active")
        .all()
    )
    scoped_citations = [
        c for c in active_citations
        if c.citing_literature_id in lit_ids and c.cited_literature_id in lit_ids
    ]

    # 笔记严格仅团队内可见：未归属团队或文献管理员不统计/不导出任何团队私有笔记
    visible_notes: list[Note] = []
    if user.role != ROLE_LIBRARIAN and user.team_id is not None:
        visible_notes = (
            db.query(Note)
            .filter(Note.status == "active", Note.team_id == user.team_id)
            .order_by(Note.updated_at.desc())
            .all()
        )

    teams = db.query(Team).filter(Team.status == "active").all()
    team_name_map = {t.id: t.name for t in teams}

    return {
        "lits": lits,
        "lit_ids": lit_ids,
        "scoped_citations": scoped_citations,
        "visible_notes": visible_notes,
        "teams": teams,
        "team_name_map": team_name_map,
    }


def compute_dashboard_statistics(
    db: Session,
    *,
    user: User,
    year_from: int | None = None,
    year_to: int | None = None,
    topic_id: int | None = None,
    workflow_status: str | None = None,
    team_id: int | None = None,
) -> dict[str, Any]:
    """统计口径与业务规则严格一致：停用数据不计入有效指标，笔记按团队隔离统计。"""
    ds = _query_scoped_dataset(
        db,
        user=user,
        year_from=year_from,
        year_to=year_to,
        topic_id=topic_id,
        workflow_status=workflow_status,
        team_id=team_id,
    )
    lits: list[Literature] = ds["lits"]
    scoped_citations: list[Citation] = ds["scoped_citations"]
    visible_notes: list[Note] = ds["visible_notes"]
    teams: list[Team] = ds["teams"]
    team_name_map: dict[int, str] = ds["team_name_map"]

    by_year = Counter(lit.year for lit in lits)
    by_month = Counter(lit.created_at.strftime("%Y-%m") for lit in lits if lit.created_at)
    by_workflow = Counter(lit.workflow_status for lit in lits)
    by_index = Counter(lit.index_status for lit in lits)
    by_topic: Counter[str] = Counter()
    by_method: Counter[str] = Counter()
    by_dataset: Counter[str] = Counter()
    cited_count = Counter(c.cited_literature_id for c in scoped_citations)

    for lit in lits:
        for t in lit.topics:
            if t.status == "active":
                by_topic[t.name] += 1
        for m in lit.methods or []:
            by_method[m] += 1
        for d in lit.datasets or []:
            by_dataset[d] += 1

    by_team_lits = Counter(team_name_map.get(lit.team_id, "公共文献库") for lit in lits)

    lit_lookup = {lit.id: lit for lit in lits}
    top_cited = [
        {
            "id": lid,
            "title": lit_lookup[lid].title,
            "year": lit_lookup[lid].year,
            "doi": lit_lookup[lid].doi,
            "cited_by_count": cnt,
        }
        for lid, cnt in cited_count.most_common(10)
        if lid in lit_lookup
    ]

    return {
        "kpi": {
            "active_literatures": len(lits),
            "indexed_literatures": sum(1 for lit in lits if lit.index_status == "indexed"),
            "withdrawn_literatures": sum(1 for lit in lits if lit.workflow_status == "withdrawn"),
            "overdue_literatures": sum(1 for lit in lits if lit.is_overdue),
            "pending_tag_proposals": sum(1 for lit in lits if lit.workflow_status == "pending_review" or lit.pending_tags),
            "pending_team_notes": sum(1 for n in visible_notes if n.workflow_status in {"submitted", "edit_requested"}),
            "active_authors": db.query(Author).filter(Author.status == "active").count(),
            "active_topics": db.query(Topic).filter(Topic.status == "active").count(),
            "active_citations": len(scoped_citations),
            "team_notes": sum(1 for n in visible_notes if n.workflow_status in {"approved", "edit_requested"}),
            "active_teams": len(teams),
        },
        "by_year": [{"year": y, "count": c} for y, c in sorted(by_year.items())],
        "by_month": [{"month": m, "count": c} for m, c in sorted(by_month.items())],
        "by_workflow_status": [{"status": s, "count": c} for s, c in by_workflow.items()],
        "by_index_status": [{"status": s, "count": c} for s, c in by_index.items()],
        "by_topic": [{"name": k, "count": v} for k, v in by_topic.most_common(12)],
        "by_method": [{"name": k, "count": v} for k, v in by_method.most_common(12)],
        "by_dataset": [{"name": k, "count": v} for k, v in by_dataset.most_common(12)],
        "by_team": [{"team": k, "count": v} for k, v in by_team_lits.most_common(10)],
        "top_cited": top_cited,
    }


def get_report_items_paginated(
    db: Session,
    *,
    user: User,
    year_from: int | None = None,
    year_to: int | None = None,
    topic_id: int | None = None,
    workflow_status: str | None = None,
    team_id: int | None = None,
    page: int = 1,
    page_size: int = 10,
) -> dict[str, Any]:
    """统计明细报表分页接口（与看板及 Excel 报表完全同口径）。"""
    ds = _query_scoped_dataset(
        db,
        user=user,
        year_from=year_from,
        year_to=year_to,
        topic_id=topic_id,
        workflow_status=workflow_status,
        team_id=team_id,
    )
    lits: list[Literature] = ds["lits"]
    scoped_citations: list[Citation] = ds["scoped_citations"]
    team_name_map: dict[int, str] = ds["team_name_map"]

    in_deg = Counter(c.cited_literature_id for c in scoped_citations)
    out_deg = Counter(c.citing_literature_id for c in scoped_citations)

    total = len(lits)
    pages = max(1, math.ceil(total / page_size)) if total else 0
    start = (page - 1) * page_size
    sliced = lits[start : start + page_size]

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "items": [
            {
                "id": lit.id,
                "title": lit.title,
                "doi": lit.doi,
                "year": lit.year,
                "venue": lit.venue,
                "team_name": team_name_map.get(lit.team_id, "公共文献库"),
                "authors": [a.name for a in lit.authors if a.status == "active"],
                "topics": [t.name for t in lit.topics if t.status == "active"],
                "methods": lit.methods or [],
                "datasets": lit.datasets or [],
                "workflow_status": lit.workflow_status,
                "index_status": lit.index_status,
                "is_overdue": lit.is_overdue,
                "cited_by_count": in_deg.get(lit.id, 0),
                "citing_count": out_deg.get(lit.id, 0),
            }
            for lit in sliced
        ],
    }


def _style_header(ws, headers: list[str]) -> None:
    ws.append(headers)
    fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    font = Font(color="FFFFFF", bold=True)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.freeze_panes = "A2"


def _autofit_columns(ws) -> None:
    for col in ws.columns:
        max_len = 10
        col_letter = col[0].column_letter
        for cell in col:
            val = str(cell.value or "")
            max_len = max(max_len, min(len(val) + 4, 48))
        ws.column_dimensions[col_letter].width = max_len


def build_excel_report(
    db: Session,
    *,
    user: User,
    year_from: int | None = None,
    year_to: int | None = None,
    topic_id: int | None = None,
    workflow_status: str | None = None,
    team_id: int | None = None,
) -> bytes:
    ds = _query_scoped_dataset(
        db,
        user=user,
        year_from=year_from,
        year_to=year_to,
        topic_id=topic_id,
        workflow_status=workflow_status,
        team_id=team_id,
    )
    stats = compute_dashboard_statistics(
        db,
        user=user,
        year_from=year_from,
        year_to=year_to,
        topic_id=topic_id,
        workflow_status=workflow_status,
        team_id=team_id,
    )
    lits: list[Literature] = ds["lits"]
    scoped_citations: list[Citation] = ds["scoped_citations"]
    visible_notes: list[Note] = ds["visible_notes"]
    team_name_map: dict[int, str] = ds["team_name_map"]

    wb = Workbook()

    # Sheet 1: 统计汇总
    ws_sum = wb.active
    ws_sum.title = "统计汇总"
    _style_header(ws_sum, ["指标名称", "统计数值", "说明口径"])
    kpi = stats["kpi"]
    summary_rows = [
        ("有效文献总数", kpi["active_literatures"], "符合当前筛选且 status = active 的文献"),
        ("已入 Whoosh 索引文献数", kpi["indexed_literatures"], "index_status = indexed"),
        ("超期未标引文献数", kpi["overdue_literatures"], "超过截止时间仍未完成标引/审核"),
        ("有效引文边数", kpi["active_citations"], "两端文献均在当前筛选范围内且状态与流转均为 active 的引文"),
        ("本团队笔记与综述数", kpi["team_notes"], "严格限定当前登录用户所属研发团队（管理员不导出团队私有笔记）"),
        ("有效作者数", kpi["active_authors"], "status = active"),
        ("有效主题数", kpi["active_topics"], "status = active"),
        ("有效团队数", kpi["active_teams"], "status = active"),
    ]
    for r in summary_rows:
        ws_sum.append(list(r))
    _autofit_columns(ws_sum)

    # Sheet 2: 文献台账（与筛选口径 100% 一致）
    ws_lit = wb.create_sheet("文献台账")
    _style_header(ws_lit, ["ID", "标题", "DOI", "年份", "期刊/会议", "所属组织", "作者", "主题", "方法", "数据集", "流程状态", "索引状态"])
    for lit in lits:
        ws_lit.append(
            [
                lit.id,
                lit.title,
                lit.doi or "",
                lit.year,
                lit.venue,
                team_name_map.get(lit.team_id, "公共文献库"),
                "; ".join(a.name for a in lit.authors if a.status == "active"),
                "; ".join(t.name for t in lit.topics if t.status == "active"),
                "; ".join(lit.methods or []),
                "; ".join(lit.datasets or []),
                lit.workflow_status,
                lit.index_status,
            ]
        )
    _autofit_columns(ws_lit)

    # Sheet 3: 可追溯引文表（与 Sheet 1 有效引文边数 100% 一致）
    ws_cit = wb.create_sheet("引文关系")
    _style_header(ws_cit, ["引文ID", "施引文献ID", "被引文献ID", "关系类型", "原文页码", "引用上下文摘录", "来源"])
    for c in scoped_citations:
        ws_cit.append([c.id, c.citing_literature_id, c.cited_literature_id, c.relation_type, c.page_number, c.context_snippet, c.source_type])
    _autofit_columns(ws_cit)

    # Sheet 4: 本团队已批准共享笔记与综述线索（严格团队隔离，不导出未审核半成品草稿）
    ws_note = wb.create_sheet("团队笔记与综述线索")
    _style_header(ws_note, ["笔记ID", "标题", "类型", "关联文献ID", "流程状态", "原文溯源数量", "正文摘录"])
    for n in [item for item in visible_notes if item.workflow_status in {"approved", "edit_requested"}]:
        ws_note.append([n.id, n.title, n.note_type, n.literature_id or "", n.workflow_status, len(n.evidence_anchors or []), (n.content or "")[:300]])
    _autofit_columns(ws_note)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
