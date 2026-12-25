"""054 全链路核心业务、RBAC 权限隔离、并发冲突与千篇文献验收指标测试（支持纯本地零网络沙箱运行）。"""

from __future__ import annotations

import io
import time
from pathlib import Path

import pytest
from fastapi import HTTPException
from openpyxl import load_workbook

from app import database
from app.config import settings
from app.models import User
from app.routers import (
    analytics_router,
    auth_router,
    citation_router,
    literature_router,
    master_router,
    note_router,
)
from app.schemas import (
    BatchLiteratureImportRequest,
    BatchSearchRequest,
    CitationCreate,
    EvidenceAnchor,
    LiteratureCreate,
    LiteratureTaggingRequest,
    LiteratureUpdate,
    LoginRequest,
    NoteCreate,
    SearchQuery,
    SynthesisRequest,
    TopicCreate,
    WorkflowActionRequest,
)
from app.seed import seed_initial_data


@pytest.fixture(scope="module")
def db_ctx(tmp_path_factory):
    tmp: Path = tmp_path_factory.mktemp("litreview_054_verify")
    settings.storage_dir = tmp
    settings.upload_dir = tmp / "uploads"
    settings.whoosh_index_dir = tmp / "whoosh_index"
    settings.export_dir = tmp / "exports"
    settings.ensure_dirs()

    db_url = f"sqlite:///{(tmp / 'verify_054.db').as_posix()}"
    settings.database_url = db_url
    database.reset_engine(db_url)
    database.init_db()
    db = database.SessionLocal()
    seed_initial_data(db)
    try:
        yield {
            "db": db,
            "admin": db.query(User).filter(User.username == "admin").first(),
            "lead": db.query(User).filter(User.username == "lead_its").first(),
            "dev_its": db.query(User).filter(User.username == "dev_its").first(),
            "dev_ai": db.query(User).filter(User.username == "dev_ai").first(),
        }
    finally:
        db.close()
        database.engine.dispose()


def test_01_auth_seed_and_master_data(db_ctx):
    db = db_ctx["db"]
    admin = db_ctx["admin"]
    login_res = auth_router.login(LoginRequest(username="admin", password="admin123"), None, db)
    assert login_res.access_token
    assert login_res.user.role == "librarian"

    lits = literature_router.list_literatures(page=1, page_size=50, _user=admin, db=db)
    assert lits["total"] == 25
    # 校验全部 25 篇初始文献均绑定真实可下载的 PDF 原文（彻底清除虚假演示数据）
    assert all(item["pdf_path"] and item["page_count"] >= 3 for item in lits["items"])
    dl = literature_router.download_literature_pdf(17, _user=admin, db=db)
    assert Path(dl.path).read_bytes().startswith(b"%PDF-")

    t = master_router.create_topic(TopicCreate(name="测试新主题", code="TEST-TP", keywords=["kw1"]), None, None, admin, db)
    assert t["code"] == "TEST-TP"
    with pytest.raises(HTTPException) as dup_exc:
        master_router.create_topic(TopicCreate(name="测试新主题", code="TEST-TP"), None, None, admin, db)
    assert dup_exc.value.status_code == 409


def test_02_team_note_strict_isolation_and_workflow(db_ctx):
    db = db_ctx["db"]
    dev_its = db_ctx["dev_its"]
    dev_ai = db_ctx["dev_ai"]
    lead = db_ctx["lead"]

    note = note_router.create_note(
        NoteCreate(
            title="ITS 团队机密综述笔记",
            content="GAT+GRU 在短时域 15min 具备动态注意力优势。",
            literature_id=3,
            note_type="review_clue",
            evidence_anchors=[EvidenceAnchor(literature_id=3, title="DCRNN", year=2018, page=3, quote="双向扩散卷积基准")],
        ),
        None,
        None,
        dev_its,
        db,
    )
    # 跨团队研发人员访问必须 403 越权拦截
    with pytest.raises(HTTPException) as exc:
        note_router.get_note_detail(note["id"], dev_ai, db)
    assert exc.value.status_code == 403
    assert "团队内可见" in exc.value.detail

    # 跨团队列表不可见
    ai_list = note_router.list_team_notes(page=1, page_size=50, user=dev_ai, db=db)
    assert all(item["id"] != note["id"] for item in ai_list["items"])

    # 提交 -> 团队负责人审批通过
    sub = note_router.transition_note_workflow(note["id"], WorkflowActionRequest(action="submit", comment="提审"), None, dev_its, db)
    assert sub["workflow_status"] == "submitted"
    approved = note_router.transition_note_workflow(note["id"], WorkflowActionRequest(action="approve", comment="同意共享"), None, lead, db)
    assert approved["workflow_status"] == "approved"

    # 同组研发人员无权撤回负责人所写笔记（#2）-> 必须 403 拦截
    with pytest.raises(HTTPException) as e_other_note:
        note_router.transition_note_workflow(2, WorkflowActionRequest(action="withdraw", comment="尝试越权撤回负责人笔记"), None, dev_its, db)
    assert e_other_note.value.status_code == 403


def test_03_dedup_idempotency_and_optimistic_lock(db_ctx):
    db = db_ctx["db"]
    admin = db_ctx["admin"]
    payload = LiteratureCreate(
        title="Spatio-Temporal Diffusion Graph Transformer for Urban Traffic",
        doi="10.1000/test.dedup.001",
        abstract="Proposes Transformer with DCRNN diffusion on METR-LA dataset.",
        year=2025,
        venue="KDD",
        author_names=["Alice Zhang"],
    )
    lit = literature_router.create_literature(payload, None, "idem-key-001", admin, db)

    # 幂等键拦截重复提交
    with pytest.raises(HTTPException) as e_idem:
        literature_router.create_literature(payload, None, "idem-key-001", admin, db)
    assert e_idem.value.status_code == 409

    # 标题/DOI 去重拦截
    with pytest.raises(HTTPException) as e_dup:
        literature_router.create_literature(payload, None, None, admin, db)
    assert e_dup.value.status_code == 409
    assert "重复" in e_dup.value.detail

    # 标引升级版本 + 乐观锁并发冲突检测
    tagged = literature_router.tag_literature(
        lit["id"],
        LiteratureTaggingRequest(topic_ids=[1], methods=["Transformer", "DCRNN"], datasets=["METR-LA"], version=lit["version"]),
        None,
        admin,
        db,
    )
    assert tagged["version"] == lit["version"] + 1
    with pytest.raises(HTTPException) as e_lock:
        literature_router.update_literature(lit["id"], LiteratureUpdate(venue="NeurIPS", version=lit["version"]), None, admin, db)
    assert e_lock.value.status_code == 409
    assert "冲突" in e_lock.value.detail


def test_04_networkx_citation_graph_and_traceable_synthesis(db_ctx):
    db = db_ctx["db"]
    admin = db_ctx["admin"]
    lead = db_ctx["lead"]
    # 新增引文自引校验
    with pytest.raises(HTTPException) as e_self:
        citation_router.create_citation(
            CitationCreate(citing_literature_id=1, cited_literature_id=1, context_snippet="self cite test", page_number=1),
            None,
            None,
            admin,
            db,
        )
    assert e_self.value.status_code == 400

    graph = citation_router.get_citation_graph(_user=admin, db=db)
    assert graph["summary"]["node_count"] >= 25
    assert graph["summary"]["edge_count"] >= 26

    # 验证真实跨年多跳演进链：#17 何若冰(2026 多图时空注意力城轨流量预测) -> #2 GAT(2018) -> #1 Transformer(2017)
    path = citation_router.get_citation_path(source_id=17, target_id=1, _user=admin, db=db)
    assert path["found"] is True
    assert len(path["steps"]) >= 2
    assert all(step["context_snippet"] for step in path["steps"])

    syn = analytics_router.generate_synthesis(
        SynthesisRequest(topic_id=1, query="", use_aiscientist=False, save_as_team_note=True),
        None,
        lead,
        db,
    )
    assert syn["paper_count"] >= 7
    assert len(syn["clues"]) >= 2
    assert all(len(c["evidence_anchors"]) >= 1 for c in syn["clues"])
    assert syn["saved_note_id"] is not None


def test_05_1000_papers_benchmark_search_excel_and_rollback(db_ctx):
    """验收硬指标压测：1000 篇 10 分钟内入库；全文检索 1 秒内返回；多进程批量检索；Excel 导出；批次滚回。"""
    db = db_ctx["db"]
    admin = db_ctx["admin"]
    items = [
        LiteratureCreate(
            title=f"Scalable Spatio-Temporal Graph Forecasting Benchmark Paper #{i:04d}",
            doi=f"10.5555/bench.2026.{i:04d}",
            abstract=f"Evaluates DCRNN, Graph WaveNet and Transformer on METR-LA and PEMS-BAY traffic network scenario {i}.",
            year=2018 + (i % 9),
            venue="ICLR" if i % 2 == 0 else "NeurIPS",
            author_names=[f"Benchmark Author {i % 35}"],
            methods=["DCRNN", "Transformer"] if i % 2 == 0 else ["Graph WaveNet", "AGCRN"],
            datasets=["METR-LA"] if i % 3 == 0 else ["PEMS-BAY", "PeMS04"],
        )
        for i in range(1, 1001)
    ]

    t0 = time.perf_counter()
    res = literature_router.batch_import_json(
        BatchLiteratureImportRequest(items=items, auto_tag=True, async_index=False),
        None,
        None,
        admin,
        db,
    )
    ingest_sec = time.perf_counter() - t0
    assert res["inserted_count"] == 1000
    assert ingest_sec < 600.0, f"1000 篇入库耗时 {ingest_sec:.2f}s 超过 10 分钟验收线"

    sr = analytics_router.fulltext_search(SearchQuery(q="METR-LA Graph WaveNet", page=1, page_size=20), admin)
    assert sr["total"] >= 300
    assert sr["elapsed_ms"] < 1000.0, f"全文检索耗时 {sr['elapsed_ms']}ms 超过 1 秒验收线"

    bs = analytics_router.batch_fulltext_search(
        BatchSearchRequest(queries=["DCRNN METR-LA", "城市轨道交通 牵引网", "GraphRAG 知识图谱"], limit_per_query=5),
        None,
        admin,
        db,
    )
    assert bs["query_count"] == 3
    assert len(bs["results"]) == 3

    exp = analytics_router.export_stats_excel(None, user=admin, db=db)
    wb = load_workbook(io.BytesIO(exp.body))
    assert "统计汇总" in wb.sheetnames and "文献台账" in wb.sheetnames and "引文关系" in wb.sheetnames

    sched = analytics_router.trigger_scheduled_jobs(None, admin, db)
    assert "incremental_sync" in sched and "overdue_scan" in sched

    rb = analytics_router.rollback_batch_task(res["task_id"], None, admin, db)
    assert rb["rolled_back_count"] == 1000
    print(
        f"\n[054 验收指标实测] 1000 篇并行解析+入库+Whoosh建索引={ingest_sec:.2f}s (<600s) | "
        f"千篇规模 Whoosh 检索={sr['elapsed_ms']}ms (<1000ms, 命中 {sr['total']} 篇) | "
        f"多进程批量检索={bs['total_elapsed_ms']}ms (mode={bs['mode']}) | "
        f"Excel 导出={len(wb.sheetnames)}个Sheet | 批次滚回=1000篇"
    )


def test_06_researcher_tagging_requires_approval(db_ctx):
    """硬治理验证：研发人员标引先入待审提案、不污染正式库与检索；管理员/负责人审核通过后才生效。"""
    db = db_ctx["db"]
    dev_its = db_ctx["dev_its"]
    lead = db_ctx["lead"]

    # 取一篇已审核生效的论文（#3 DCRNN）
    before = literature_router.get_literature_detail(3, dev_its, db)
    orig_methods = list(before["methods"])
    unique_tag = "UnapprovedCustomMethodXYZ"

    # 1. 研发人员提交标引提案 -> 必须进入 pending_review，且不改动正式 methods 与 Whoosh 索引
    proposed = literature_router.tag_literature(
        3,
        LiteratureTaggingRequest(
            topic_ids=[1, 2],
            methods=orig_methods + [unique_tag],
            datasets=["METR-LA", "PEMS-BAY"],
            keywords=[unique_tag],
            comment="研发人员补充新方法标引待审",
            version=before["version"],
        ),
        None,
        dev_its,
        db,
    )
    assert proposed["workflow_status"] == "pending_review"
    assert proposed["methods"] == orig_methods  # 正式标签未被覆盖
    assert proposed["pending_tags"] is not None
    assert unique_tag in proposed["pending_tags"]["methods"]

    # 未批准前 Whoosh 检索不到未审核标签
    sr_before = analytics_router.fulltext_search(SearchQuery(q=unique_tag, page=1, page_size=10), dev_its)
    assert sr_before["total"] == 0

    # 2. 研发人员试图自己审批通过 -> 403 越权拦截
    with pytest.raises(HTTPException) as e_self_app:
        literature_router.transition_literature_workflow(
            3, WorkflowActionRequest(action="approve", comment="自审", version=proposed["version"]), None, dev_its, db
        )
    assert e_self_app.value.status_code == 403

    # 3. 团队负责人驳回提案 -> 提案被清除，原正式标签与 indexed 状态完好无损
    rejected = literature_router.transition_literature_workflow(
        3, WorkflowActionRequest(action="reject", comment="方法名不规范", version=proposed["version"]), None, lead, db
    )
    assert rejected["pending_tags"] is None
    assert rejected["workflow_status"] == "indexed"
    assert rejected["methods"] == orig_methods

    # 4. 研发人员重新提交提案，团队负责人审核通过 -> 正式合入主表并立即进入 Whoosh 全文索引
    re_proposed = literature_router.tag_literature(
        3,
        LiteratureTaggingRequest(
            topic_ids=[1, 2],
            methods=orig_methods + [unique_tag],
            datasets=["METR-LA", "PEMS-BAY"],
            keywords=[unique_tag],
            comment="修正后再次提交",
            version=rejected["version"],
        ),
        None,
        dev_its,
        db,
    )
    approved = literature_router.transition_literature_workflow(
        3, WorkflowActionRequest(action="approve", comment="核对无误，批准生效", version=re_proposed["version"]), None, lead, db
    )
    assert approved["pending_tags"] is None
    assert approved["workflow_status"] == "indexed"
    assert unique_tag in approved["methods"]

    sr_after = analytics_router.fulltext_search(SearchQuery(q=unique_tag, page=1, page_size=10), dev_its)
    assert sr_after["total"] >= 1
    assert any(it["literature_id"] == 3 for it in sr_after["items"])

    # 5. 研发人员无权撤回已审核生效的全局文献 -> 403；传PDF/批量导入路由绑定仅管理员与负责人权限
    with pytest.raises(HTTPException) as e_wd:
        literature_router.transition_literature_workflow(
            3, WorkflowActionRequest(action="withdraw", comment="尝试越权撤回", version=approved["version"]), None, dev_its, db
        )
    assert e_wd.value.status_code == 403

    from app.auth import ROLE_LIBRARIAN, ROLE_TEAM_LEAD, require_roles

    guard = require_roles(ROLE_LIBRARIAN, ROLE_TEAM_LEAD)
    with pytest.raises(HTTPException) as e_pdf:
        guard(dev_its)
    assert e_pdf.value.status_code == 403

    # 6. 验证精准协同检索：搜 "METR-LA 图神经网络" 时不误把无 METR-LA 的 #1/#2 排在前面，且返回高亮词
    sr_smart = analytics_router.fulltext_search(
        SearchQuery(q="METR-LA 图神经网络", match_mode="smart", page=1, page_size=10), dev_its
    )
    assert sr_smart["total"] >= 1
    assert len(sr_smart["highlight_terms"]) >= 2
    hit_ids = [it["literature_id"] for it in sr_smart["items"]]
    assert 1 not in hit_ids and 2 not in hit_ids

    # 7. 验证看板返回待办审标引与待审团队综述指标
    dash = analytics_router.get_dashboard_stats(user=lead, db=db)
    assert "pending_tag_proposals" in dash["kpi"] and "pending_team_notes" in dash["kpi"]

    # 8. 验证 Celery 异步派发优先于 sync_fallback（当 Redis 在线时）& 锁超时抛 TimeoutError
    from unittest.mock import MagicMock, patch
    from app.tasks import celery_app as ca
    from app.services.redis_client import CacheManager

    mock_delay = MagicMock(return_value=MagicMock(id="celery-task-xyz"))
    with patch.object(ca.cache_manager, "_get_client", return_value=object()), patch.object(
        ca.index_literatures_celery_task, "delay", mock_delay
    ):
        rec = ca.dispatch_index_task(db, literature_ids=[1, 2], user_id=lead.id, sync_fallback=True, prefer_celery=True)
        assert mock_delay.called
        assert rec.result_summary.get("dispatch_mode") == "celery"

    cm = CacheManager("redis://127.0.0.1:6399/0")
    fake_lock = MagicMock()
    fake_lock.acquire.return_value = False
    fake_client = MagicMock()
    fake_client.lock.return_value = fake_lock
    with patch.object(cm, "_get_client", return_value=fake_client):
        with pytest.raises(TimeoutError):
            with cm.distributed_lock("whoosh-writer", blocking_timeout=1):
                pass
