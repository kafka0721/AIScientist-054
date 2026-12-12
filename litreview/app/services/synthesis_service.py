"""结构化综述线索生成服务（100% 绑定原文溯源锚点 + 可选 AIScientist 深度综述增强）。"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from sqlalchemy.orm import Session, joinedload

from ..models import Citation, Literature, Note, Topic, User
from .aiscientist_bridge import build_traceable_evidence_manifest, request_aiscientist_synthesis
from .citation_graph import analyze_citation_network
from .whoosh_service import search_whoosh


def generate_review_clues(
    db: Session,
    *,
    user: User,
    topic_id: int | None = None,
    query: str = "",
    literature_ids: list[int] | None = None,
    use_aiscientist: bool = False,
) -> dict[str, Any]:
    target_ids: list[int] = list(literature_ids or [])
    if not target_ids and query.strip():
        search_res = search_whoosh(q=query, topic_id=topic_id, page=1, page_size=30, use_cache=False)
        target_ids = [item["literature_id"] for item in search_res["items"]]

    lit_query = (
        db.query(Literature)
        .options(joinedload(Literature.authors), joinedload(Literature.topics))
        .filter(Literature.status == "active", Literature.workflow_status != "withdrawn")
    )
    if target_ids:
        lit_query = lit_query.filter(Literature.id.in_(target_ids))
    lits = lit_query.order_by(Literature.year.asc(), Literature.id.asc()).all()
    if topic_id is not None and not target_ids:
        lits = [lit for lit in lits if any(t.id == topic_id for t in lit.topics)]

    topic_obj = db.get(Topic, topic_id) if topic_id else None
    topic_name = topic_obj.name if topic_obj else (query.strip() or "全库综合文献")

    if not lits:
        return {
            "topic_name": topic_name,
            "paper_count": 0,
            "clues": [],
            "method_matrix": [],
            "dataset_matrix": [],
            "evidence_manifest": build_traceable_evidence_manifest([], query),
            "aiscientist": {"invoked": False, "engine": "empty-set", "markdown": ""},
            "markdown_outline": "当前筛选条件下暂无有效文献，请先导入文献或放宽筛选条件。",
        }

    lit_ids = [lit.id for lit in lits]
    lit_map = {lit.id: lit for lit in lits}

    # 引文网络主干分析
    network = analyze_citation_network(db, topic_id=topic_id)
    node_metrics = {n["id"]: n for n in network["nodes"]}
    edges = (
        db.query(Citation)
        .filter(
            Citation.status == "active",
            Citation.workflow_status == "active",
            Citation.citing_literature_id.in_(lit_ids),
            Citation.cited_literature_id.in_(lit_ids),
        )
        .all()
    )

    # 仅读取当前用户有权限看到的本团队笔记（严格团队隔离 + 成员不可见他人未审核草稿）
    team_notes = []
    if user.role != "librarian" and user.team_id is not None:
        note_q = db.query(Note).filter(
            Note.status == "active",
            Note.team_id == user.team_id,
            Note.literature_id.in_(lit_ids),
        )
        if user.role == "team_lead":
            note_q = note_q.filter(Note.workflow_status.in_(("approved", "edit_requested")))
        else:
            from sqlalchemy import or_

            note_q = note_q.filter(
                or_(
                    Note.workflow_status.in_(("approved", "edit_requested")),
                    Note.author_user_id == user.id,
                )
            )
        team_notes = note_q.all()

    method_counter: Counter[str] = Counter()
    method_papers: dict[str, list[Literature]] = defaultdict(list)
    dataset_counter: Counter[str] = Counter()
    dataset_papers: dict[str, list[Literature]] = defaultdict(list)

    for lit in lits:
        for m in lit.methods or []:
            method_counter[m] += 1
            method_papers[m].append(lit)
        for d in lit.datasets or []:
            dataset_counter[d] += 1
            dataset_papers[d].append(lit)

    def _anchor(lit: Literature, quote: str = "", page: int = 1) -> dict[str, Any]:
        snippet = quote.strip() or (lit.abstract or lit.full_text or lit.title)[:180]
        return {
            "literature_id": lit.id,
            "title": lit.title,
            "year": lit.year,
            "doi": lit.doi,
            "page": page,
            "quote": snippet,
        }

    clues: list[dict[str, Any]] = []
    all_anchors: list[dict[str, Any]] = []

    # 线索 1：技术演进主干脉络（按年份 + 引文中心性）
    ranked_backbone = sorted(
        lits,
        key=lambda x: (
            -(node_metrics.get(x.id, {}).get("in_degree", 0)),
            -(node_metrics.get(x.id, {}).get("pagerank", 0.0)),
            x.year,
        ),
    )[:5]
    backbone_ordered = sorted(ranked_backbone, key=lambda x: x.year)
    backbone_anchors = [_anchor(lit) for lit in backbone_ordered]
    all_anchors.extend(backbone_anchors)
    clues.append(
        {
            "clue_id": "CLUE-EVO-01",
            "category": "技术演进主线",
            "title": f"《{topic_name}》核心奠基与演进脉络（{lits[0].year}–{lits[-1].year}）",
            "summary": (
                f"共纳入 {len(lits)} 篇有效文献、{len(edges)} 条可追溯引文关系。"
                f"按 NetworkX 引文中心性识别出 {len(backbone_ordered)} 篇主干文献："
                + " → ".join(f"[{lit.year}] {lit.title[:32]}" for lit in backbone_ordered)
            ),
            "evidence_anchors": backbone_anchors,
        }
    )

    # 线索 2：主流方法路线对比
    top_methods = method_counter.most_common(6)
    if top_methods:
        method_anchors = []
        seen_ids: set[int] = set()
        for m, _cnt in top_methods:
            for lit in method_papers[m][:2]:
                if lit.id not in seen_ids:
                    seen_ids.add(lit.id)
                    method_anchors.append(_anchor(lit, f"方法标引命中【{m}】：{(lit.abstract or lit.title)[:140]}"))
        all_anchors.extend(method_anchors)
        clues.append(
            {
                "clue_id": "CLUE-MTH-02",
                "category": "主流方法路线",
                "title": "高频核心方法分布与演进特征",
                "summary": "高频方法依次为：" + "、".join(f"{m}（{c} 篇）" for m, c in top_methods) + "。建议综述中按架构范式分组横向对比其精度与计算代价。",
                "evidence_anchors": method_anchors[:6],
            }
        )

    # 线索 3：常用基准数据集与评测契约
    top_datasets = dataset_counter.most_common(6)
    if top_datasets:
        ds_anchors = []
        seen_ds: set[int] = set()
        for d, _cnt in top_datasets:
            for lit in dataset_papers[d][:2]:
                if lit.id not in seen_ds:
                    seen_ds.add(lit.id)
                    ds_anchors.append(_anchor(lit, f"数据集标引命中【{d}】：{(lit.abstract or lit.title)[:140]}"))
        all_anchors.extend(ds_anchors)
        clues.append(
            {
                "clue_id": "CLUE-DATA-03",
                "category": "基准数据集与评测",
                "title": "公共评测数据集集中度与公平对比建议",
                "summary": "主要实验基准涵盖：" + "、".join(f"{d}（{c} 篇）" for d, c in top_datasets) + "。撰写评测章节时需统一数据划分协议与多随机种子统计口径。",
                "evidence_anchors": ds_anchors[:6],
            }
        )

    # 线索 4：争议、对比与改进证据链（基于引文上下文）
    critical_edges = [e for e in edges if e.relation_type in {"contradicts", "compares", "extends"}] or edges[:5]
    if critical_edges:
        edge_anchors = []
        edge_notes = []
        for e in critical_edges[:5]:
            citing = lit_map[e.citing_literature_id]
            cited = lit_map[e.cited_literature_id]
            edge_anchors.append(_anchor(citing, f"[引证 P.{e.page_number} -> {cited.title[:28]}] {e.context_snippet}", page=e.page_number))
            edge_notes.append(f"《{citing.title[:24]}》对《{cited.title[:24]}》提出 {e.relation_type}：{e.context_snippet[:80]}")
        all_anchors.extend(edge_anchors)
        clues.append(
            {
                "clue_id": "CLUE-DEBATE-04",
                "category": "对比与争议焦点",
                "title": "引文上下文揭示的方法改进与分歧点",
                "summary": "；".join(edge_notes),
                "evidence_anchors": edge_anchors,
            }
        )

    # 线索 5：团队内部研读沉淀（仅当前团队可见）
    if team_notes:
        note_anchors = []
        for n in team_notes[:4]:
            if n.literature_id and n.literature_id in lit_map:
                note_anchors.append(_anchor(lit_map[n.literature_id], f"[团队笔记：{n.title}] {n.content[:140]}"))
        clues.append(
            {
                "clue_id": "CLUE-TEAM-05",
                "category": "团队内部研读线索",
                "title": f"本团队已沉淀 {len(team_notes)} 条关联笔记",
                "summary": "团队重点关注：" + "；".join(f"《{n.title}》" for n in team_notes[:5]),
                "evidence_anchors": note_anchors,
            }
        )

    # 可选调用 AIScientist 6174 引擎深度润色
    aiscientist_result: dict[str, Any] = {
        "invoked": False,
        "engine": "local-deterministic-synthesis",
        "markdown": "",
    }
    if use_aiscientist:
        paper_payload = [
            {
                "id": lit.id,
                "title": lit.title,
                "year": lit.year,
                "doi": lit.doi,
                "methods": lit.methods or [],
                "datasets": lit.datasets or [],
                "abstract": lit.abstract or "",
            }
            for lit in ranked_backbone + [p for p in lits if p not in ranked_backbone][:8]
        ]
        edge_payload = [
            {
                "source": e.citing_literature_id,
                "target": e.cited_literature_id,
                "relation_type": e.relation_type,
                "page_number": e.page_number,
                "context_snippet": e.context_snippet,
            }
            for e in critical_edges[:10]
        ]
        aiscientist_result = request_aiscientist_synthesis(
            topic_name=topic_name,
            query=query,
            papers=paper_payload,
            citation_highlights=edge_payload,
        )

    md_sections = [f"# {topic_name} — 可追溯综述线索报告", ""]
    for c in clues:
        md_sections.append(f"## {c['clue_id']} · {c['title']} ({c['category']})")
        md_sections.append(c["summary"])
        md_sections.append("")
        for anc in c["evidence_anchors"]:
            md_sections.append(
                f"- 原文溯源 `[Lit#{anc['literature_id']}]` ({anc['year']}, P.{anc['page']}) **{anc['title']}**：{anc['quote']}"
            )
        md_sections.append("")
    if aiscientist_result.get("markdown"):
        md_sections.append("## AIScientist 深度综述增强建议")
        md_sections.append(aiscientist_result["markdown"])

    # 去重构建规范证据清单
    dedup_anchors = []
    seen_keys: set[tuple[int, int]] = set()
    for anc in all_anchors:
        key = (anc["literature_id"], int(anc.get("page", 1)))
        if key not in seen_keys:
            seen_keys.add(key)
            dedup_anchors.append(anc)

    return {
        "topic_name": topic_name,
        "paper_count": len(lits),
        "edge_count": len(edges),
        "clues": clues,
        "method_matrix": [{"name": k, "count": v, "literature_ids": [p.id for p in method_papers[k]]} for k, v in top_methods],
        "dataset_matrix": [{"name": k, "count": v, "literature_ids": [p.id for p in dataset_papers[k]]} for k, v in top_datasets],
        "evidence_manifest": build_traceable_evidence_manifest(dedup_anchors, query or topic_name),
        "aiscientist": aiscientist_result,
        "markdown_outline": "\n".join(md_sections),
    }
