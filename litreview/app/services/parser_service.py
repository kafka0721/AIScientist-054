"""ThreadPoolExecutor 并行文档解析器 + 主题/方法/数据集自动标引（复用 AIScientist PDF 解析规范）。"""

from __future__ import annotations

import csv
import io
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from pypdf import PdfReader

try:
    import pymupdf
except ImportError:  # pragma: no cover - 无 PyMuPDF 时自动回退 pypdf
    pymupdf = None

from ..auth import normalize_doi, normalize_title
from ..config import settings

# 与 AIScientist/tools/read_pdf.py 保持一致的安全阈值，兼顾含高精度矢量图的真实学术 PDF
MAX_PDF_BYTES = 50 * 1024 * 1024
MAX_PDF_PAGES = 120
MAX_TEXT_CHARS = 60_000
_PYMUPDF_LOCK = threading.Lock()

KNOWN_METHODS = [
    "DCRNN", "Graph WaveNet", "AGCRN", "STGCN", "GMAN", "PVCGN", "GAT", "GCN", "GRU", "LSTM",
    "Transformer", "Diffusion", "RAG", "GraphRAG", "BM25", "DeepSeek-R1", "GRPO", "LoRA", "PPO", "DQN",
    "MILP", "SODTA", "Simscape", "Gurobi", "FMECA", "IPA",
    "Multi-Agent", "EvoScientist", "AI Scientist", "LangGraph", "ReAct", "ResNet", "BERT", "Attention",
    "多图时空注意力", "时空图卷积", "图注意力", "扩散卷积", "自适应邻接矩阵", "动态模式分解",
    "多域耦合仿真", "改进蚁群算法", "0-1整数规划", "组合赋权法", "云模型", "跨系统时空对齐",
    "多智能体", "检索增强", "强化学习", "知识图谱", "智能运维", "矢量控制", "再生制动节能",
]

KNOWN_DATASETS = [
    "METR-LA", "PEMS-BAY", "PeMS04", "PeMS08", "PeMSD7", "BJER4",
    "Shanghai Metro", "Hangzhou Metro", "Beijing Metro Line 9", "Xiamen Metro Line 1",
    "青岛地铁2号线", "深圳地铁5号线", "长沙地铁", "南京地铁", "广东省城轨",
    "SUMO", "CityFlow", "arXiv", "S2ORC", "PubMed", "CiteSeer", "Cora", "OGB",
    "HotpotQA", "Natural Questions", "Wikipedia", "AIME 2024", "MATH-500", "GPQA Diamond",
    "DeepResearch Bench", "AstaBench", "ICAIS 2025",
]

TOPIC_KEYWORD_RULES: dict[str, list[str]] = {
    "ITS-PRED": ["traffic", "ridership", "metr-la", "pems", "spatio-temporal", "流量预测", "客流", "时空预测", "dcrnn", "wavenet", "pvcgn"],
    "GNN-ARCH": ["graph neural", "graph attention", "gat", "gcn", "diffusion", "图神经网络", "图注意力", "图卷积", "多图时空"],
    "URT-OM": ["运维", "老化", "磨耗", "lte-m", "cbtc", "工程车", "弓网", "隧道湿度", "obsolescence", "maintenance"],
    "URT-OPS": ["牵引网", "牵引供电", "能耗", "乘务排班", "排班", "rescheduling", "regenerative braking", "power peak", "timetable", "再生制动", "应急调度"],
    "URT-GOV": ["乘客满意度", "服务质量", "人才队伍", "技能等级", "云模型", "ipa", "service quality", "talent"],
    "AI-RAG": ["retrieval", "rag", "graphrag", "ai scientist", "evoscientist", "deepseek", "multi-agent", "llm", "大语言模型", "检索增强", "知识图谱", "智能体"],
}

_DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b")
_ARXIV_ID_RE = re.compile(r"\barXiv:\s*(\d{4}\.\d{4,5})(?:v\d+)?\b", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(19[89]\d|20[0-3]\d)\b")
_VENUE_LINE_RE = re.compile(
    r"(?:Published as a conference paper at|Accepted (?:to|at)|Proceedings of)\s+([A-Za-z][A-Za-z0-9\- ]{1,40}(?:\s+\d{4})?)",
    re.IGNORECASE,
)
_BOILERPLATE_LINE_RE = re.compile(
    r"^(?:\d{1,4}|preprint\.?|under review.*|published as a conference paper.*|accepted (?:to|at).*|arxiv:\s*\d{4}\.\d+.*|draft.*|working paper.*|copyright.*|ieee .*|acm .*|proceedings of .*)$",
    re.IGNORECASE,
)
_STOP_TITLE_CONT_RE = re.compile(
    r"(?:@|university|institute|laboratory|department|abstract|摘\s*要|google|microsoft|meta|amazon|mit|stanford|princeton|tongji|fudan|member,\s*ieee|\*|\†|\‡)",
    re.IGNORECASE,
)


def sanitize_utf8_text(text: str | None) -> str:
    """清除 PDF 字体映射产出的孤立 UTF-16 代理字符 (U+D800..U+DFFF) 与 NUL 字节，确保严格 UTF-8 安全。"""
    if not text:
        return ""
    cleaned = str(text).replace("\x00", "")
    return cleaned.encode("utf-8", errors="ignore").decode("utf-8", errors="ignore")


def _infer_pdf_title_and_venue(meta_title: str, full_text: str, fallback_stem: str) -> tuple[str, str]:
    venue = ""
    head = full_text[:1500]
    vm = _VENUE_LINE_RE.search(head)
    if vm:
        venue = re.sub(r"\s+", " ", vm.group(1)).strip(" .,:;")
    elif _ARXIV_ID_RE.search(head):
        venue = "arXiv"

    clean_meta = re.sub(r"\s+", " ", meta_title or "").strip()
    if clean_meta and len(clean_meta) >= 6 and not _BOILERPLATE_LINE_RE.match(clean_meta):
        return clean_meta[:240], venue

    lines = [
        re.sub(r"\s+", " ", ln).strip()
        for ln in full_text[:4000].splitlines()
        if ln.strip() and not ln.strip().startswith("[Page ")
    ]
    candidates: list[str] = []
    for ln in lines[:18]:
        if len(ln) < 4 or _BOILERPLATE_LINE_RE.match(ln):
            continue
        if candidates:
            if (
                len(candidates) >= 2
                or _STOP_TITLE_CONT_RE.search(ln)
                or "," in ln
                or len(ln) > 95
                or re.search(r"\b\d{1,2}\s+[A-Z][a-z]+", ln)
            ):
                break
            candidates.append(ln)
        else:
            if _STOP_TITLE_CONT_RE.search(ln):
                continue
            candidates.append(ln)
            if len(ln) >= 58 and not ln.endswith((":", "-", "with", "for", "of", "in", "on", "and", "to", "a", "the")):
                break

    inferred = " ".join(candidates).strip() if candidates else fallback_stem
    return inferred[:240], venue


def auto_extract_tags(title: str, abstract: str, full_text: str) -> dict[str, list[str]]:
    """纯本地高速标引：从标题、摘要与正文抽取方法、数据集、关键词及推荐主题码。"""
    corpus = f"{title}\n{abstract}\n{full_text[:12000]}"
    lower = corpus.lower()

    methods = [m for m in KNOWN_METHODS if m.lower() in lower]
    datasets = [d for d in KNOWN_DATASETS if d.lower() in lower]

    matched_topic_codes: list[str] = []
    for code, kws in TOPIC_KEYWORD_RULES.items():
        if any(kw in lower for kw in kws):
            matched_topic_codes.append(code)

    # 关键词补全（结合方法、数据集与高频词）
    keywords = list(dict.fromkeys(methods[:5] + datasets[:4]))
    if not keywords:
        tokens = re.findall(r"[A-Za-z]{4,}|[\u4e00-\u9fff]{2,6}", f"{title} {abstract}")
        freq: dict[str, int] = {}
        for tok in tokens:
            key = tok.lower()
            if key in {"with", "from", "that", "this", "based", "using", "study", "paper", "method", "model"}:
                continue
            freq[tok] = freq.get(tok, 0) + 1
        keywords = [k for k, _ in sorted(freq.items(), key=lambda x: -x[1])[:6]]

    return {
        "methods": list(dict.fromkeys(methods))[:10],
        "datasets": list(dict.fromkeys(datasets))[:10],
        "keywords": keywords[:10],
        "topic_codes": matched_topic_codes[:4],
    }


def _read_pdf_raw_text_and_meta(resolved: Path) -> tuple[int, list[str], str, str]:
    """优先使用 PyMuPDF C 引擎高速提取（较纯 Python pypdf 快 20~40 倍），缺失时自动回退 pypdf。"""
    chunks: list[str] = []
    total_chars = 0

    if pymupdf is not None:
        with _PYMUPDF_LOCK:
            doc = pymupdf.open(str(resolved))
            try:
                total_pages = len(doc)
                limit = min(total_pages, MAX_PDF_PAGES)
                meta = doc.metadata or {}
                meta_title = sanitize_utf8_text(str(meta.get("title") or "")).strip()
                raw_author = sanitize_utf8_text(str(meta.get("author") or "")).strip()
                for idx in range(limit):
                    text = sanitize_utf8_text(doc[idx].get_text("text") or "").strip()
                    if text:
                        stamped = f"[Page {idx + 1}]\n{text}"
                        chunks.append(stamped)
                        total_chars += len(stamped)
                        if total_chars >= MAX_TEXT_CHARS:
                            break
            finally:
                doc.close()
        return total_pages, chunks, meta_title, raw_author

    reader = PdfReader(str(resolved))
    total_pages = len(reader.pages)
    limit = min(total_pages, MAX_PDF_PAGES)
    meta = reader.metadata or {}
    meta_title = sanitize_utf8_text(str(meta.get("/Title") or "")).strip()
    raw_author = sanitize_utf8_text(str(meta.get("/Author") or "")).strip()
    for idx in range(limit):
        text = sanitize_utf8_text(reader.pages[idx].extract_text() or "").strip()
        if text:
            stamped = f"[Page {idx + 1}]\n{text}"
            chunks.append(stamped)
            total_chars += len(stamped)
            if total_chars >= MAX_TEXT_CHARS:
                break
    return total_pages, chunks, meta_title, raw_author


def extract_pdf_metadata(file_path: Path, original_filename: str = "") -> dict[str, Any]:
    """解析单个 PDF 文档（优先 PyMuPDF C 引擎高速抽取，支持页码切片、安全沙箱边界与 UTF-8 净化）。"""
    resolved = file_path.resolve()
    upload_root = settings.upload_dir.resolve()
    if not resolved.is_relative_to(upload_root):
        raise ValueError(f"路径越界拦截：{file_path}")
    size = resolved.stat().st_size
    if size > MAX_PDF_BYTES:
        raise ValueError(f"PDF 文件过大（{size} bytes），超过 50MB 上限")

    total_pages, chunks, meta_title, raw_author = _read_pdf_raw_text_and_meta(resolved)
    full_text = sanitize_utf8_text("\n\n".join(chunks)[:MAX_TEXT_CHARS])
    fallback_stem = sanitize_utf8_text(Path(original_filename or resolved.name).stem)
    inferred_title, inferred_venue = _infer_pdf_title_and_venue(meta_title, full_text, fallback_stem)
    inferred_title = sanitize_utf8_text(inferred_title)
    inferred_venue = sanitize_utf8_text(inferred_venue)

    doi_match = _DOI_RE.search(full_text[:6000])
    arxiv_match = _ARXIV_ID_RE.search(full_text[:4000]) or re.search(r"\b(\d{4}\.\d{4,5})\b", original_filename or "")
    raw_doi = doi_match.group(0) if doi_match else (f"10.48550/arXiv.{arxiv_match.group(1)}" if arxiv_match else None)
    year_match = _YEAR_RE.search(full_text[:4000])
    abstract = ""
    abs_match = re.search(r"(?:abstract|摘\s*要)[:：\s\n]+(.{40,1200}?)(?:\n\s*(?:1[\.\s]|keywords|关键词|introduction|引言))", full_text[:8000], re.IGNORECASE | re.DOTALL)
    if abs_match:
        abstract = sanitize_utf8_text(re.sub(r"\s+", " ", abs_match.group(1)).strip())
    elif full_text:
        abstract = sanitize_utf8_text(re.sub(r"\s+", " ", full_text[:600]).strip())

    authors = [a.strip() for a in re.split(r"[,;、和&]", raw_author) if a.strip()] if raw_author else []
    tags = auto_extract_tags(inferred_title, abstract, full_text)

    return {
        "title": inferred_title,
        "normalized_title": normalize_title(inferred_title),
        "doi": normalize_doi(raw_doi),
        "abstract": abstract,
        "full_text": full_text,
        "year": int(year_match.group(1)) if year_match else 2025,
        "venue": inferred_venue,
        "author_names": authors,
        "methods": tags["methods"],
        "datasets": tags["datasets"],
        "keywords": tags["keywords"],
        "topic_codes": tags["topic_codes"],
        "pdf_path": str(resolved.relative_to(settings.storage_dir.resolve())),
        "page_count": total_pages,
    }


def parse_bibtex_text(raw_text: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    blocks = re.split(r"\n(?=@\w+\s*\{)", raw_text.strip())
    for block in blocks:
        if not block.strip().startswith("@"):
            continue
        fields: dict[str, str] = {}
        for m in re.finditer(r"(\w+)\s*=\s*[\{\"]([^\}\"]+)[\}\"]", block, re.DOTALL):
            fields[m.group(1).lower()] = re.sub(r"\s+", " ", m.group(2)).strip()
        title = fields.get("title", "").strip()
        if not title:
            continue
        authors = [a.strip() for a in re.split(r"\s+and\s+|,|;", fields.get("author", "")) if a.strip()]
        year_str = fields.get("year", "2025")
        year = int(year_str) if year_str.isdigit() else 2025
        entries.append(
            {
                "title": title,
                "doi": normalize_doi(fields.get("doi")),
                "abstract": fields.get("abstract", ""),
                "full_text": fields.get("abstract", ""),
                "year": year,
                "venue": fields.get("journal") or fields.get("booktitle") or "",
                "author_names": authors,
                "methods": [],
                "datasets": [],
                "keywords": [k.strip() for k in fields.get("keywords", "").split(",") if k.strip()],
            }
        )
    return entries


def parse_csv_bytes(content: bytes) -> list[dict[str, Any]]:
    text = content.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    rows: list[dict[str, Any]] = []
    for row in reader:
        title = (row.get("title") or row.get("标题") or "").strip()
        if not title:
            continue
        year_raw = (row.get("year") or row.get("年份") or "2025").strip()
        year = int(year_raw) if year_raw.isdigit() else 2025
        def _split(val: str | None) -> list[str]:
            if not val:
                return []
            return [x.strip() for x in re.split(r"[;|,、]", val) if x.strip()]

        rows.append(
            {
                "title": title,
                "doi": normalize_doi(row.get("doi") or row.get("DOI")),
                "abstract": (row.get("abstract") or row.get("摘要") or "").strip(),
                "full_text": (row.get("full_text") or row.get("正文") or row.get("abstract") or row.get("摘要") or "").strip(),
                "year": year,
                "venue": (row.get("venue") or row.get("期刊会议") or "").strip(),
                "author_names": _split(row.get("authors") or row.get("作者")),
                "methods": _split(row.get("methods") or row.get("方法")),
                "datasets": _split(row.get("datasets") or row.get("数据集")),
                "keywords": _split(row.get("keywords") or row.get("关键词")),
            }
        )
    return rows


def _enrich_single_record(raw: dict[str, Any], auto_tag: bool = True) -> dict[str, Any]:
    title = sanitize_utf8_text(str(raw.get("title") or "")).strip()
    if len(title) < 2:
        raise ValueError("文献标题不能为空且不少于 2 个字符")
    abstract = sanitize_utf8_text(str(raw.get("abstract") or "")).strip()
    full_text = sanitize_utf8_text(str(raw.get("full_text") or abstract)).strip()
    methods = list(raw.get("methods") or [])
    datasets = list(raw.get("datasets") or [])
    keywords = list(raw.get("keywords") or [])
    topic_codes = list(raw.get("topic_codes") or [])

    if auto_tag and (not methods or not datasets or not keywords):
        extracted = auto_extract_tags(title, abstract, full_text)
        methods = list(dict.fromkeys(methods + extracted["methods"]))
        datasets = list(dict.fromkeys(datasets + extracted["datasets"]))
        keywords = list(dict.fromkeys(keywords + extracted["keywords"]))
        topic_codes = list(dict.fromkeys(topic_codes + extracted["topic_codes"]))

    return {
        "title": title,
        "normalized_title": normalize_title(title),
        "doi": normalize_doi(raw.get("doi")),
        "abstract": abstract,
        "full_text": full_text,
        "year": int(raw.get("year") or 2025),
        "venue": str(raw.get("venue") or "").strip(),
        "author_names": list(raw.get("author_names") or []),
        "author_ids": list(raw.get("author_ids") or []),
        "topic_ids": list(raw.get("topic_ids") or []),
        "topic_codes": topic_codes,
        "methods": methods,
        "datasets": datasets,
        "keywords": keywords,
        "pdf_path": raw.get("pdf_path"),
        "page_count": int(raw.get("page_count") or 0),
    }


def parse_records_parallel(records: list[dict[str, Any]], auto_tag: bool = True) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """使用 ThreadPoolExecutor 并行清洗、解析并自动标引批量文献。"""
    parsed: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    workers = min(settings.parse_thread_workers, max(1, len(records)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        future_map = {pool.submit(_enrich_single_record, rec, auto_tag): idx for idx, rec in enumerate(records)}
        for fut in as_completed(future_map):
            idx = future_map[fut]
            try:
                parsed.append(fut.result())
            except Exception as exc:
                errors.append({"index": idx, "error": str(exc), "title": records[idx].get("title", "")})
    return parsed, errors


def parse_pdf_files_parallel(file_pairs: list[tuple[Path, str]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """使用 ThreadPoolExecutor 并行解析多个上传的 PDF 文档。"""
    parsed: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    workers = min(settings.parse_thread_workers, max(1, len(file_pairs)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        future_map = {
            pool.submit(extract_pdf_metadata, path, fname): fname
            for path, fname in file_pairs
        }
        for fut in as_completed(future_map):
            fname = future_map[fut]
            try:
                parsed.append(fut.result())
            except Exception as exc:
                errors.append({"filename": fname, "error": str(exc)})
    return parsed, errors


def parse_uploaded_batch_payload(filename: str, content: bytes) -> list[dict[str, Any]]:
    lower = filename.lower()
    if lower.endswith(".json"):
        data = json.loads(content.decode("utf-8-sig"))
        return data if isinstance(data, list) else data.get("items", [])
    if lower.endswith(".bib"):
        return parse_bibtex_text(content.decode("utf-8-sig", errors="replace"))
    if lower.endswith(".csv"):
        return parse_csv_bytes(content)
    raise ValueError("仅支持 .pdf / .csv / .json / .bib 文献导入格式")
