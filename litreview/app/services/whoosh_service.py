"""Whoosh 全文检索、异步增量建索引与 ProcessPoolExecutor 多进程批量检索服务。"""

from __future__ import annotations

import hashlib
import os
import re
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from whoosh import index as whoosh_index
from whoosh.analysis import Analyzer, Token
from whoosh.fields import ID, KEYWORD, NUMERIC, TEXT, Schema
from whoosh.highlight import ContextFragmenter, UppercaseFormatter
from whoosh.qparser import AndGroup, MultifieldParser, OrGroup
from whoosh.query import And, Every, NumericRange, Or, Term
from whoosh.scoring import BM25F

from ..config import settings
from .redis_client import cache_manager

_TOKEN_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_\-\.]*|[\u4e00-\u9fff]+")


class BilingualAnalyzer(Analyzer):
    """面向中英文科技文献的混合分词器（英文词元 + 中文单字/二元语法）。"""

    def __call__(self, value: str, positions: bool = False, chars: bool = False, **kwargs):
        token = Token(positions=positions, chars=chars)
        pos = 0
        for match in _TOKEN_RE.finditer(value or ""):
            seg = match.group(0)
            start = match.start()
            if "\u4e00" <= seg[0] <= "\u9fff":
                # 中文单字 + 二元切分，兼顾召回与精确短语相关度
                length = len(seg)
                for i in range(length):
                    token.text = seg[i]
                    token.pos = pos
                    token.startchar = start + i
                    token.endchar = start + i + 1
                    pos += 1
                    yield token
                    if i + 1 < length:
                        token.text = seg[i : i + 2]
                        token.pos = pos
                        token.startchar = start + i
                        token.endchar = start + i + 2
                        pos += 1
                        yield token
            else:
                token.text = seg.lower()
                token.pos = pos
                token.startchar = start
                token.endchar = match.end()
                pos += 1
                yield token


def build_schema() -> Schema:
    analyzer = BilingualAnalyzer()
    return Schema(
        lit_id=ID(stored=True, unique=True),
        title=TEXT(stored=True, analyzer=analyzer, field_boost=3.2),
        abstract=TEXT(stored=True, analyzer=analyzer, field_boost=2.0),
        full_text=TEXT(stored=True, analyzer=analyzer, field_boost=1.2),
        authors=TEXT(stored=True, analyzer=analyzer, field_boost=1.8),
        topics=TEXT(stored=True, analyzer=analyzer, field_boost=2.2),
        topic_ids=KEYWORD(stored=True, commas=False),
        methods=TEXT(stored=True, analyzer=analyzer, field_boost=2.6),
        datasets=TEXT(stored=True, analyzer=analyzer, field_boost=2.4),
        keywords=TEXT(stored=True, analyzer=analyzer, field_boost=2.2),
        venue=TEXT(stored=True, analyzer=analyzer),
        doi=ID(stored=True),
        year=NUMERIC(stored=True, numtype=int),
        status=ID(stored=True),
    )


def whoosh_schema_needs_rebuild(index_dir: Path | None = None, *, expected_min_docs: int = 0) -> bool:
    """检查本地 Whoosh 索引是否缺失、为空或仍为旧版 Schema（例如旧版 topic_ids=TEXT 会丢弃 1~9 单个数字主题 ID）。"""
    target = Path(index_dir or settings.whoosh_index_dir)
    if not whoosh_index.exists_in(str(target)):
        return True
    try:
        ix = whoosh_index.open_dir(str(target))
        try:
            field = ix.schema["topic_ids"] if "topic_ids" in ix.schema else None
            if not isinstance(field, KEYWORD):
                return True
            if expected_min_docs > 0 and ix.doc_count() == 0:
                return True
            return False
        finally:
            ix.close()
    except Exception:
        return True


def ensure_whoosh_index(index_dir: Path | None = None, *, reset: bool = False):
    target = Path(index_dir or settings.whoosh_index_dir)
    target.mkdir(parents=True, exist_ok=True)
    if not reset and whoosh_index.exists_in(str(target)):
        ix = whoosh_index.open_dir(str(target))
        field = ix.schema["topic_ids"] if "topic_ids" in ix.schema else None
        if isinstance(field, KEYWORD):
            return ix
        ix.close()
    return whoosh_index.create_in(str(target), build_schema())


def _join_pipe(items: list[str] | None) -> str:
    return " | ".join(str(x).strip() for x in (items or []) if str(x).strip())


def _split_stored_tags(raw: str | None) -> list[str]:
    if not raw:
        return []
    if "|" in raw:
        return [x.strip() for x in raw.split("|") if x.strip()]
    return [x.strip() for x in raw.split(" ") if x.strip()]


def _clean_utf8(val: Any) -> str:
    if val is None:
        return ""
    return str(val).replace("\x00", "").encode("utf-8", errors="ignore").decode("utf-8", errors="ignore")


def serialize_literature_for_index(lit: Any) -> dict[str, Any]:
    return {
        "lit_id": str(lit.id),
        "title": _clean_utf8(lit.title),
        "abstract": _clean_utf8(lit.abstract),
        "full_text": _clean_utf8(lit.full_text)[:30000],
        "authors": _clean_utf8(" ".join(a.name for a in getattr(lit, "authors", []) if a.status == "active")),
        "topics": _clean_utf8(" ".join(t.name for t in getattr(lit, "topics", []) if t.status == "active")),
        "topic_ids": " ".join(str(t.id) for t in getattr(lit, "topics", []) if t.status == "active"),
        "methods": _clean_utf8(_join_pipe(lit.methods)),
        "datasets": _clean_utf8(_join_pipe(lit.datasets)),
        "keywords": _clean_utf8(_join_pipe(lit.keywords)),
        "venue": _clean_utf8(lit.venue),
        "doi": _clean_utf8(lit.doi),
        "year": int(lit.year or 2025),
        "status": lit.status or "active",
    }


def index_documents_batch(
    docs: list[dict[str, Any]],
    index_dir: Path | None = None,
    merge: bool = False,
    reset: bool = False,
) -> int:
    """线程/进程安全地批量写入 Whoosh 全文索引（增量写入默认 merge=False，全量重建传 reset=True 刷新 Schema）。"""
    if not docs and not reset:
        return 0
    with cache_manager.distributed_lock("whoosh-writer"):
        ix = ensure_whoosh_index(index_dir, reset=reset)
        writer = ix.writer(limitmb=256)
        try:
            for doc in docs:
                writer.update_document(**doc)
            writer.commit(merge=merge or reset)
        except Exception:
            writer.cancel()
            raise
    cache_manager.delete_prefix("litreview:search:")
    return len(docs)


def remove_document_from_index(lit_id: int, index_dir: Path | None = None) -> None:
    remove_documents_from_index([lit_id], index_dir=index_dir)


def remove_documents_from_index(lit_ids: list[int], index_dir: Path | None = None) -> None:
    if not lit_ids:
        return
    with cache_manager.distributed_lock("whoosh-writer"):
        ix = ensure_whoosh_index(index_dir)
        writer = ix.writer()
        try:
            for lid in lit_ids:
                writer.delete_by_term("lit_id", str(lid))
            writer.commit()
        except Exception:
            writer.cancel()
            raise
    cache_manager.delete_prefix("litreview:search:")


def _make_snippet(hit: Any, query_text: str) -> str:
    for field in ("abstract", "full_text", "title"):
        try:
            frag = hit.highlights(field, top=2)
            if frag:
                return frag
        except Exception:
            pass
    raw = hit.get("abstract") or hit.get("full_text") or hit.get("title") or ""
    if query_text:
        idx = raw.lower().find(query_text.strip().lower()[:16])
        if idx >= 0:
            start = max(0, idx - 60)
            return raw[start : start + 220]
    return raw[:220]


def _extract_broad_terms(q_clean: str) -> list[str]:
    """为宽松模糊 (OR) 提取有效词元：英文取完整词元，中文词（≥2字）仅取连续 2 字片段，屏蔽“网/道/市”等单字噪声。"""
    terms: list[str] = []
    for match in _TOKEN_RE.finditer(q_clean or ""):
        seg = match.group(0)
        if "\u4e00" <= seg[0] <= "\u9fff":
            if len(seg) == 1:
                terms.append(seg)
            else:
                for i in range(len(seg) - 1):
                    terms.append(seg[i : i + 2])
        else:
            terms.append(seg.lower())
    return list(dict.fromkeys(terms))


def _build_text_query(ix: Any, search_fields: list[str], q_clean: str, strict_all: bool) -> Any:
    """将检索词构造为严格 AND（每词及中文词元全部必含）或去噪后的宽松 OR 模糊召回查询。"""
    tokens = [t.strip() for t in re.split(r"\s+", q_clean) if t.strip()]
    if not tokens:
        return Every()
    if not strict_all:
        broad_terms = _extract_broad_terms(q_clean)
        if not broad_terms:
            return Every()
        return Or([Term(field, term) for term in broad_terms for field in search_fields])
    # 严格 AND 模式：每个空格分词及其中文二元/单字词元都必须全部命中（不再退化为 OrGroup）
    sub_queries = []
    for tok in tokens:
        parser = MultifieldParser(search_fields, schema=ix.schema, group=AndGroup)
        sub_queries.append(parser.parse(tok))
    return sub_queries[0] if len(sub_queries) == 1 else And(sub_queries)


def _extract_highlight_terms(q_clean: str) -> list[str]:
    terms: list[str] = []
    for part in re.split(r"\s+", q_clean or ""):
        p = part.strip()
        if not p:
            continue
        terms.append(p)
        for match in _TOKEN_RE.finditer(p):
            seg = match.group(0)
            if "\u4e00" <= seg[0] <= "\u9fff" and len(seg) >= 2:
                if seg not in terms:
                    terms.append(seg)
                for i in range(len(seg) - 1):
                    bg = seg[i : i + 2]
                    if bg not in terms:
                        terms.append(bg)
            elif seg not in terms:
                terms.append(seg)
    # 按长度降序去重，确保前端优先整词高亮（如“城市轨道交通”优先于“轨道”“交通”）
    unique = list(dict.fromkeys(terms))
    unique.sort(key=len, reverse=True)
    return unique[:24]


def search_whoosh(
    *,
    q: str = "",
    match_mode: str = "smart",
    topic_id: int | None = None,
    author: str = "",
    method: str = "",
    dataset: str = "",
    year_from: int | None = None,
    year_to: int | None = None,
    page: int = 1,
    page_size: int = 20,
    index_dir: Path | None = None,
    use_cache: bool = True,
) -> dict[str, Any]:
    cache_key = ""
    if use_cache:
        sig = f"{q}|{match_mode}|{topic_id}|{author}|{method}|{dataset}|{year_from}|{year_to}|{page}|{page_size}"
        cache_key = "litreview:search:" + hashlib.md5(sig.encode("utf-8")).hexdigest()
        cached = cache_manager.get_json(cache_key)
        if cached is not None:
            cached["cached"] = True
            return cached

    t0 = time.perf_counter()
    ix = ensure_whoosh_index(index_dir)
    search_fields = ["title", "abstract", "full_text", "authors", "topics", "methods", "datasets", "keywords", "venue"]

    base_filters = [Term("status", "active")]
    if topic_id is not None:
        base_filters.append(Term("topic_ids", str(topic_id)))
    if author.strip():
        base_filters.append(MultifieldParser(["authors"], schema=ix.schema).parse(author.strip()))
    if method.strip():
        base_filters.append(MultifieldParser(["methods"], schema=ix.schema).parse(method.strip()))
    if dataset.strip():
        base_filters.append(MultifieldParser(["datasets"], schema=ix.schema).parse(dataset.strip()))
    if year_from is not None or year_to is not None:
        base_filters.append(NumericRange("year", year_from, year_to))

    q_clean = (q or "").strip()
    strict_first = match_mode in {"smart", "all"}
    fallback_broad = False

    with ix.searcher(weighting=BM25F()) as searcher:
        text_q = _build_text_query(ix, search_fields, q_clean, strict_all=strict_first)
        combined_query = And(base_filters + [text_q])
        results = searcher.search_page(combined_query, page, pagelen=page_size)

        if results.total == 0 and match_mode == "smart" and q_clean:
            fallback_broad = True
            broad_q = _build_text_query(ix, search_fields, q_clean, strict_all=False)
            results = searcher.search_page(And(base_filters + [broad_q]), page, pagelen=page_size)

        results.results.fragmenter = ContextFragmenter(maxchars=220, surround=50)
        results.results.formatter = UppercaseFormatter()
        items = []
        for hit in results:
            items.append(
                {
                    "literature_id": int(hit["lit_id"]),
                    "title": hit.get("title", ""),
                    "doi": hit.get("doi") or None,
                    "year": int(hit.get("year") or 0),
                    "venue": hit.get("venue", ""),
                    "authors": hit.get("authors", ""),
                    "topics": hit.get("topics", ""),
                    "topic_list": _split_stored_tags(hit.get("topics")),
                    "methods": _split_stored_tags(hit.get("methods")),
                    "datasets": _split_stored_tags(hit.get("datasets")),
                    "score": round(float(hit.score or 0.0), 4),
                    "snippet": _make_snippet(hit, q_clean),
                }
            )
        total = results.total
        page_count = results.pagecount

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    payload = {
        "query": q_clean,
        "match_mode": match_mode,
        "fallback_broad": fallback_broad,
        "highlight_terms": _extract_highlight_terms(q_clean),
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": page_count,
        "elapsed_ms": elapsed_ms,
        "cached": False,
        "items": items,
    }
    if use_cache and cache_key:
        cache_manager.set_json(cache_key, payload, ttl=60)
    return payload


def _mp_search_worker(args: tuple[str, str, int]) -> dict[str, Any]:
    """顶层可序列化函数，供 ProcessPoolExecutor 多进程批量检索调用。"""
    index_dir_str, query_text, limit = args
    t0 = time.perf_counter()
    ix = whoosh_index.open_dir(index_dir_str)
    search_fields = ["title", "abstract", "full_text", "authors", "topics", "methods", "datasets", "keywords", "venue"]
    q_clean = (query_text or "").strip()
    strict_q = _build_text_query(ix, search_fields, q_clean, strict_all=True)
    with ix.searcher(weighting=BM25F()) as searcher:
        hits = searcher.search(And([Term("status", "active"), strict_q]), limit=limit)
        if len(hits) == 0 and len(re.split(r"\s+", q_clean)) > 1:
            broad_q = _build_text_query(ix, search_fields, q_clean, strict_all=False)
            hits = searcher.search(And([Term("status", "active"), broad_q]), limit=limit)
        matched = [
            {
                "literature_id": int(h["lit_id"]),
                "title": h.get("title", ""),
                "year": int(h.get("year") or 0),
                "doi": h.get("doi") or None,
                "score": round(float(h.score or 0.0), 4),
                "snippet": _make_snippet(h, q_clean),
            }
            for h in hits
        ]
        total = len(hits)
    return {
        "query": q_clean,
        "total": total,
        "worker_pid": os.getpid(),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        "items": matched,
    }


def batch_search_multiprocess(
    queries: list[str],
    limit_per_query: int = 10,
    index_dir: Path | None = None,
    timeout_seconds: float = 25.0,
) -> dict[str, Any]:
    """使用 ProcessPoolExecutor 多进程并行执行批量全文检索（带超时拦截）。"""
    t0 = time.perf_counter()
    target = Path(index_dir or settings.whoosh_index_dir)
    ensure_whoosh_index(target)
    tasks = [(str(target), q, limit_per_query) for q in queries]
    workers = min(settings.search_process_workers, max(1, len(tasks)))
    mode = "multiprocess"
    try:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_mp_search_worker, tasks, timeout=timeout_seconds))
    except TimeoutError as exc:
        raise TimeoutError(f"多进程批量检索执行超时（>{timeout_seconds}s），请缩小单次批量查询规模后重试") from exc
    except Exception:
        # 极端受限环境无法 spawn 子进程时优雅降级，确保接口稳定
        mode = "inprocess-fallback"
        results = [_mp_search_worker(task) for task in tasks]

    return {
        "mode": mode,
        "workers": workers,
        "query_count": len(queries),
        "total_elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        "results": results,
    }
