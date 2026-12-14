"""AIScientist (imaging_scientist) 引擎桥接层：对接本地 6174 LangGraph 服务与证据校验规范。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import httpx

from ..config import settings


def inspect_aiscientist_engine() -> dict[str, Any]:
    """检测仓库内 AIScientist (imaging_scientist) 引擎及 6174 后端状态。"""
    repo_root = settings.aiscientist_repo_root
    pkg_dir = repo_root / "imaging_scientist"
    has_package = pkg_dir.is_dir()
    has_pdf_tool = (pkg_dir / "tools" / "read_pdf.py").is_file()
    has_evidence = (pkg_dir / "rebuttal" / "external_evidence.py").is_file()
    has_writing_agent = (pkg_dir / "subagents" / "writing.yaml").is_file()

    online = False
    server_info: dict[str, Any] = {}
    try:
        with httpx.Client(timeout=1.2, trust_env=False) as client:
            resp = client.get(f"{settings.aiscientist_api_url.rstrip('/')}/ok")
            online = resp.status_code == 200
            if online:
                info_resp = client.get(f"{settings.aiscientist_api_url.rstrip('/')}/info")
                if info_resp.status_code == 200:
                    server_info = info_resp.json()
    except Exception:
        online = False

    return {
        "engine_name": "Imaging Scientist (AIScientist)",
        "api_url": settings.aiscientist_api_url,
        "server_online": online,
        "server_info": server_info,
        "local_modules": {
            "imaging_scientist_pkg": has_package,
            "read_pdf_sandbox": has_pdf_tool,
            "external_evidence_validator": has_evidence,
            "writing_subagent": has_writing_agent,
        },
        "mode": "live-langgraph-agent" if online else "local-deterministic-fallback",
    }


def build_traceable_evidence_manifest(anchors: list[dict[str, Any]], query_text: str) -> dict[str, Any]:
    """按 imaging_scientist/rebuttal/external_evidence.py 规范构造可溯源证据清单。"""
    now_iso = datetime.now(timezone.utc).isoformat()
    items = []
    for idx, anchor in enumerate(anchors, start=1):
        doi = anchor.get("doi") or ""
        url = f"https://doi.org/{doi}" if doi else f"https://litreview.local/literatures/{anchor['literature_id']}"
        items.append(
            {
                "index": idx,
                "source_type": "literature",
                "literature_id": anchor["literature_id"],
                "title": anchor["title"],
                "url": url,
                "retrieved_at": now_iso,
                "query": query_text or "literature-review-synthesis",
                "page": anchor.get("page", 1),
                "finding": anchor.get("quote") or anchor["title"],
            }
        )
    return {"schema_version": "1.0", "evidence_count": len(items), "evidence": items}


def request_aiscientist_synthesis(
    *,
    topic_name: str,
    query: str,
    papers: list[dict[str, Any]],
    citation_highlights: list[dict[str, Any]],
) -> dict[str, Any]:
    """调用本地 AIScientist (6174 LangGraph API) 执行深度综述提炼，不可达时优雅降级。"""
    prompt_lines = [
        "你现在作为 054 科技文献检索与综述线索生成系统的深度科研综述引擎，请严格依据下方已给出的文献与引文关系，直接输出一份精炼的中文 Markdown 综述线索增强报告。",
        "【极速单轮硬约束】本次分析所需的全部文献与引文证据已经完整内嵌在下方文本中。请严禁调用任何工具（严禁调用 think_tool、严禁读取任何 SKILL.md 或本地文件、严禁执行任何终端命令或检索），必须在当前这一轮直接输出最终中文 Markdown 正文！",
        "【溯源与篇幅要求】禁止编造任何未给出的文献、作者或指标；每条核心结论必须用 [Lit#ID] 标注原文出处；全文控制在 450~800 字，按以下 4 个小节输出：",
        "1. 技术演进主线（按年份梳理代表性方法脉络）",
        "2. 主流方法对比与优劣权衡",
        "3. 核心基准数据集与评测口径建议",
        "4. 关键研究争议与后续突破方向",
        f"研究主题：{topic_name or '综合技术路线'}；检索意图：{query or '全量技术演进综述'}",
        "",
        "### 已入库文献清单：",
    ]
    for p in papers[:12]:
        prompt_lines.append(
            f"- [Lit#{p['id']}] ({p['year']}) {p['title']} | DOI: {p.get('doi') or 'N/A'} | "
            f"方法: {', '.join(p.get('methods') or [])} | 数据集: {', '.join(p.get('datasets') or [])} | "
            f"摘要: {(p.get('abstract') or '')[:220]}"
        )
    if citation_highlights:
        prompt_lines.append("\n### 关键引文上下文：")
        for edge in citation_highlights[:10]:
            prompt_lines.append(
                f"- [Lit#{edge['source']}] --({edge['relation_type']})--> [Lit#{edge['target']}] "
                f"(P.{edge['page_number']}): {edge['context_snippet']}"
            )
    prompt_text = "\n".join(prompt_lines)

    base = settings.aiscientist_api_url.rstrip("/")
    try:
        timeout = httpx.Timeout(
            connect=5.0,
            read=settings.aiscientist_timeout_seconds,
            write=15.0,
            pool=5.0,
        )
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            health = client.get(f"{base}/ok")
            if health.status_code != 200:
                raise RuntimeError("AIScientist 6174 服务未就绪")
            thread_resp = client.post(f"{base}/threads", json={})
            thread_resp.raise_for_status()
            thread_id = thread_resp.json()["thread_id"]
            run_resp = client.post(
                f"{base}/threads/{thread_id}/runs/wait",
                json={
                    "assistant_id": "writing-agent",
                    "input": {"messages": [{"role": "user", "content": prompt_text}]},
                },
            )
            run_resp.raise_for_status()
            data = run_resp.json()
            messages = data.get("messages") or []
            reply = ""
            for msg in reversed(messages):
                msg_type = str(msg.get("type") or msg.get("role") or "").lower()
                if msg_type not in {"ai", "assistant", ""}:
                    continue
                content = msg.get("content")
                if isinstance(content, str) and content.strip():
                    reply = content.strip()
                    break
                if isinstance(content, list):
                    parts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("text")]
                    if parts:
                        reply = "\n".join(parts).strip()
                        break
            return {
                "invoked": True,
                "engine": "AIScientist (LangGraph writing-agent @ 6174)",
                "thread_id": thread_id,
                "markdown": reply or "AIScientist 已返回响应，但未包含正文内容，已使用确定性线索兜底。",
            }
    except Exception as exc:
        return {
            "invoked": False,
            "engine": "Local Deterministic Synthesis (AIScientist 6174 调用超时或不可达，已自动降级)",
            "reason": str(exc),
            "markdown": "",
        }
