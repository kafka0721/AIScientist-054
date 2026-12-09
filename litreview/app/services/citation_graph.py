"""NetworkX 引文网络分析引擎：中心性、社区聚类、演进路径与可追溯边分析。"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import networkx as nx
from sqlalchemy.orm import Session, joinedload

from ..models import Citation, Literature


def _build_nx_graph(
    db: Session,
    *,
    topic_id: int | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
) -> tuple[nx.DiGraph, dict[int, Literature], list[Citation]]:
    lit_query = (
        db.query(Literature)
        .options(joinedload(Literature.topics), joinedload(Literature.authors))
        .filter(Literature.status == "active", Literature.workflow_status != "withdrawn")
    )
    if year_from is not None:
        lit_query = lit_query.filter(Literature.year >= year_from)
    if year_to is not None:
        lit_query = lit_query.filter(Literature.year <= year_to)

    lits = lit_query.all()
    if topic_id is not None:
        lits = [lit for lit in lits if any(t.id == topic_id for t in lit.topics)]

    lit_map = {lit.id: lit for lit in lits}
    lit_ids = set(lit_map.keys())

    citations = (
        db.query(Citation)
        .filter(Citation.status == "active", Citation.workflow_status == "active")
        .all()
    )
    filtered_citations = [
        c for c in citations
        if c.citing_literature_id in lit_ids and c.cited_literature_id in lit_ids
    ]

    graph = nx.DiGraph()
    for lit in lits:
        graph.add_node(lit.id, title=lit.title, year=lit.year)
    for edge in filtered_citations:
        graph.add_edge(
            edge.citing_literature_id,
            edge.cited_literature_id,
            citation_id=edge.id,
            relation_type=edge.relation_type,
            context_snippet=edge.context_snippet,
            page_number=edge.page_number,
        )
    return graph, lit_map, filtered_citations


def _safe_pagerank(graph: nx.DiGraph, alpha: float = 0.85, max_iter: int = 80, tol: float = 1e-6) -> dict[int, float]:
    """优先调用 NetworkX PageRank；未装 numpy/scipy 时退回等精度纯 Python 幂迭代。"""
    n = graph.number_of_nodes()
    if n == 0:
        return {}
    if graph.number_of_edges() == 0:
        return {node: round(1.0 / n, 4) for node in graph.nodes()}
    try:
        return nx.pagerank(graph, alpha=alpha)
    except ImportError:
        pass
    nodes = list(graph.nodes())
    ranks = {u: 1.0 / n for u in nodes}
    out_deg = {u: graph.out_degree(u) for u in nodes}
    base = (1.0 - alpha) / n
    for _ in range(max_iter):
        dangling = sum(ranks[u] for u in nodes if out_deg[u] == 0)
        new_ranks: dict[int, float] = {}
        diff = 0.0
        for v in nodes:
            inbound = sum(ranks[u] / out_deg[u] for u in graph.predecessors(v) if out_deg[u] > 0)
            val = base + alpha * (inbound + dangling / n)
            new_ranks[v] = val
            diff += abs(val - ranks[v])
        ranks = new_ranks
        if diff < tol:
            break
    return ranks


def analyze_citation_network(
    db: Session,
    *,
    topic_id: int | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
) -> dict[str, Any]:
    graph, lit_map, edges = _build_nx_graph(db, topic_id=topic_id, year_from=year_from, year_to=year_to)
    node_count = graph.number_of_nodes()
    edge_count = graph.number_of_edges()

    if node_count > 0:
        pagerank = _safe_pagerank(graph, alpha=0.85)
        betweenness = nx.betweenness_centrality(graph) if edge_count > 0 else {n: 0.0 for n in graph.nodes()}
        undirected = graph.to_undirected()
        communities: dict[int, int] = {}
        if edge_count > 0:
            try:
                comms = list(nx.community.greedy_modularity_communities(undirected))
                for idx, comm in enumerate(comms):
                    for nid in comm:
                        communities[nid] = idx
            except Exception:
                communities = {n: 0 for n in graph.nodes()}
        else:
            communities = {n: 0 for n in graph.nodes()}
    else:
        pagerank, betweenness, communities = {}, {}, {}

    nodes_out = []
    timeline_map: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for nid, lit in lit_map.items():
        in_deg = int(graph.in_degree(nid))
        out_deg = int(graph.out_degree(nid))
        pr = round(float(pagerank.get(nid, 0.0)), 4)
        bw = round(float(betweenness.get(nid, 0.0)), 4)
        comm_id = int(communities.get(nid, 0))
        node_item = {
            "id": nid,
            "title": lit.title,
            "short_title": lit.title[:36] + ("..." if len(lit.title) > 36 else ""),
            "year": lit.year,
            "doi": lit.doi,
            "venue": lit.venue,
            "topics": [t.name for t in lit.topics if t.status == "active"],
            "methods": lit.methods or [],
            "datasets": lit.datasets or [],
            "in_degree": in_deg,
            "out_degree": out_deg,
            "pagerank": pr,
            "betweenness": bw,
            "community": comm_id,
        }
        nodes_out.append(node_item)
        timeline_map[lit.year].append(
            {
                "id": nid,
                "title": lit.title,
                "in_degree": in_deg,
                "pagerank": pr,
                "methods": (lit.methods or [])[:4],
            }
        )

    nodes_out.sort(key=lambda x: (-x["pagerank"], -x["in_degree"], x["year"]))

    edges_out = [
        {
            "id": c.id,
            "source": c.citing_literature_id,
            "source_title": lit_map[c.citing_literature_id].title,
            "target": c.cited_literature_id,
            "target_title": lit_map[c.cited_literature_id].title,
            "relation_type": c.relation_type,
            "context_snippet": c.context_snippet,
            "page_number": c.page_number,
            "source_type": c.source_type,
            "created_by": c.created_by,
            "version": c.version,
        }
        for c in edges
    ]

    timeline = [
        {
            "year": year,
            "count": len(items),
            "key_papers": sorted(items, key=lambda x: (-x["in_degree"], -x["pagerank"]))[:3],
        }
        for year, items in sorted(timeline_map.items())
    ]

    density = round(float(nx.density(graph)), 4) if node_count > 1 else 0.0
    weak_components = nx.number_weakly_connected_components(graph) if node_count > 0 else 0

    return {
        "summary": {
            "node_count": node_count,
            "edge_count": edge_count,
            "density": density,
            "weak_components": weak_components,
            "community_count": len(set(communities.values())) if communities else 0,
        },
        "top_influential": nodes_out[:10],
        "nodes": nodes_out,
        "edges": edges_out,
        "timeline": timeline,
    }


def find_citation_path(db: Session, source_id: int, target_id: int) -> dict[str, Any]:
    """查询两篇文献之间的有向引用演进路径，并附每一步原文引证依据。"""
    graph, lit_map, edges = _build_nx_graph(db)
    if source_id not in lit_map or target_id not in lit_map:
        return {"found": False, "direction": "none", "message": "所选文献不存在或已停用", "steps": []}

    edge_lookup = {(c.citing_literature_id, c.cited_literature_id): c for c in edges}

    def _serialize_path(path_ids: list[int], direction: str) -> dict[str, Any]:
        steps = []
        for idx in range(len(path_ids) - 1):
            u, v = path_ids[idx], path_ids[idx + 1]
            c = edge_lookup.get((u, v)) or edge_lookup.get((v, u))
            steps.append(
                {
                    "from_id": u,
                    "from_title": lit_map[u].title,
                    "from_year": lit_map[u].year,
                    "to_id": v,
                    "to_title": lit_map[v].title,
                    "to_year": lit_map[v].year,
                    "citation_id": c.id if c else None,
                    "relation_type": c.relation_type if c else "related",
                    "context_snippet": c.context_snippet if c else "",
                    "page_number": c.page_number if c else 1,
                }
            )
        return {
            "found": True,
            "direction": direction,
            "hops": len(steps),
            "node_ids": path_ids,
            "steps": steps,
        }

    for start, end, label in (
        (source_id, target_id, "direct_citing_to_cited"),
        (target_id, source_id, "reverse_cited_to_citing"),
    ):
        try:
            path = nx.shortest_path(graph, source=start, target=end)
            return _serialize_path(path, label)
        except nx.NetworkXNoPath:
            continue

    try:
        undirected_path = nx.shortest_path(graph.to_undirected(), source=source_id, target=target_id)
        return _serialize_path(undirected_path, "undirected_co_citation")
    except nx.NetworkXNoPath:
        return {
            "found": False,
            "direction": "none",
            "message": "两篇文献当前在引文网络中尚未连通，可补充引文边后重新分析",
            "steps": [],
        }
