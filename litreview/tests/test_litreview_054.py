"""054 科技文献检索与综述线索生成系统：全链路功能、权限、并发与千篇验收指标测试。"""

from __future__ import annotations

import io
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    tmp_dir: Path = tmp_path_factory.mktemp("litreview054_test")
    from app.config import settings
    from app.database import init_db, reset_engine

    settings.storage_dir = tmp_dir
    settings.upload_dir = tmp_dir / "uploads"
    settings.whoosh_index_dir = tmp_dir / "whoosh_index"
    settings.export_dir = tmp_dir / "exports"
    settings.ensure_dirs()

    db_url = f"sqlite:///{(tmp_dir / 'test_054.db').as_posix()}"
    settings.database_url = db_url
    reset_engine(db_url)
    init_db()

    from app.main import app

    with TestClient(app) as tc:
        yield tc


def _login(client: TestClient, username: str, password: str) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_health_and_seed_data(client: TestClient):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert "aiscientist" in body

    headers = _login(client, "admin", "admin123")
    lits = client.get("/api/literatures", headers=headers).json()
    assert lits["total"] >= 16


def test_rbac_and_team_note_isolation(client: TestClient):
    h_dev_its = _login(client, "dev_its", "123456")
    h_dev_ai = _login(client, "dev_ai", "123456")
    h_lead = _login(client, "lead_its", "123456")

    # 研发人员无权创建全局主题 -> 403
    r_forbid = client.post("/api/topics", json={"name": "越权主题", "code": "BAD01"}, headers=h_dev_its)
    assert r_forbid.status_code == 403

    # ITS-LAB 研发人员新建团队笔记
    r_note = client.post(
        "/api/notes",
        json={
            "title": "ITS 组绝密实验对比笔记",
            "content": "GAT+GRU 在 15min 时域优于 DCRNN，需 5 种子验证。",
            "literature_id": 1,
            "note_type": "review_clue",
            "evidence_anchors": [{"literature_id": 1, "title": "Attention Is All You Need", "year": 2017, "page": 2, "quote": "自注意力架构"}],
        },
        headers=h_dev_its,
    )
    assert r_note.status_code == 200, r_note.text
    note_id = r_note.json()["id"]

    # AI4SCI 团队成员跨团队访问 -> 必须 403 拦截
    r_cross = client.get(f"/api/notes/{note_id}", headers=h_dev_ai)
    assert r_cross.status_code == 403
    assert "团队内可见" in r_cross.json()["detail"]

    # AI4SCI 列表不可见 ITS-LAB 的笔记
    ai_list = client.get("/api/notes", headers=h_dev_ai).json()
    assert all(item["id"] != note_id for item in ai_list["items"])

    # ITS 研发人员提交审核，团队负责人审批通过
    r_sub = client.post(f"/api/notes/{note_id}/workflow", json={"action": "submit", "comment": "请负责人审核"}, headers=h_dev_its)
    assert r_sub.status_code == 200 and r_sub.json()["workflow_status"] == "submitted"
    r_app = client.post(f"/api/notes/{note_id}/workflow", json={"action": "approve", "comment": "通过"}, headers=h_lead)
    assert r_app.status_code == 200 and r_app.json()["workflow_status"] == "approved"


def test_dedup_idempotency_and_optimistic_lock(client: TestClient):
    headers = _login(client, "admin", "admin123")
    payload = {
        "title": "Spatio-Temporal Diffusion Graph Transformer for Urban Traffic",
        "doi": "10.1000/test.dedup.001",
        "abstract": "Proposes Transformer with DCRNN diffusion on METR-LA dataset.",
        "year": 2025,
        "venue": "KDD",
        "author_names": ["Alice Zhang"],
    }
    h_idem = {**headers, "X-Idempotency-Key": "idem-key-unique-001"}
    r1 = client.post("/api/literatures", json=payload, headers=h_idem)
    assert r1.status_code == 200, r1.text
    lit = r1.json()

    # 幂等键防重提交
    r_idem = client.post("/api/literatures", json=payload, headers=h_idem)
    assert r_idem.status_code == 409

    # 标题/DOI 去重拦截
    r_dup = client.post("/api/literatures", json=payload, headers=headers)
    assert r_dup.status_code == 409
    assert "重复" in r_dup.json()["detail"]

    # 标引并更新版本，验证乐观锁冲突拦截
    r_tag = client.post(
        f"/api/literatures/{lit['id']}/tag",
        json={"topic_ids": [1], "methods": ["Transformer", "DCRNN"], "datasets": ["METR-LA"], "keywords": ["Traffic"], "version": lit["version"]},
        headers=headers,
    )
    assert r_tag.status_code == 200
    assert r_tag.json()["version"] == lit["version"] + 1

    # 用旧版本号修改 -> 必须返回 409 并发冲突
    r_conflict = client.put(
        f"/api/literatures/{lit['id']}",
        json={"venue": "NeurIPS", "version": lit["version"]},
        headers=headers,
    )
    assert r_conflict.status_code == 409
    assert "冲突" in r_conflict.json()["detail"]


def test_citation_network_and_synthesis_traceability(client: TestClient):
    headers_adm = _login(client, "admin", "admin123")
    headers_lead = _login(client, "lead_its", "123456")
    g = client.get("/api/citations/graph", headers=headers_adm)
    assert g.status_code == 200
    g_data = g.json()
    assert g_data["summary"]["node_count"] >= 25
    assert g_data["summary"]["edge_count"] >= 26
    assert len(g_data["top_influential"]) > 0

    # 引文路径追溯（#17 何若冰 2026 -> #2 GAT 2018 -> #1 Transformer 2017）
    p = client.get("/api/citations/path?source_id=17&target_id=1", headers=headers_adm)
    assert p.status_code == 200
    assert p.json()["found"] is True
    assert len(p.json()["steps"]) >= 2
    assert all(step["context_snippet"] for step in p.json()["steps"])

    # 文献管理员按三端严格隔离规则无权调用综述工作台与团队笔记 -> 403
    r_adm_syn = client.post(
        "/api/synthesis/generate",
        json={"topic_id": 1, "query": "METR-LA", "use_aiscientist": False, "save_as_team_note": True},
        headers=headers_adm,
    )
    assert r_adm_syn.status_code == 403

    # 团队负责人生成综述线索并保存至本团队共享区
    syn = client.post(
        "/api/synthesis/generate",
        json={"topic_id": 1, "query": "METR-LA", "use_aiscientist": False, "save_as_team_note": True},
        headers=headers_lead,
    )
    assert syn.status_code == 200, syn.text
    s_data = syn.json()
    assert s_data["paper_count"] >= 3
    assert len(s_data["clues"]) >= 2
    assert all(len(c["evidence_anchors"]) >= 1 for c in s_data["clues"])
    assert s_data["saved_note_id"] is not None


def test_strict_three_role_rbac_and_all_p0_p1_p2_fixes(client: TestClient):
    """全面回归验证三类角色严格隔离 + P0/P1/P2 所有缺陷修复闭环。"""
    h_adm = _login(client, "admin", "admin123")
    h_lead = _login(client, "lead_its", "123456")
    h_dev = _login(client, "dev_its", "123456")
    h_dev_ai = _login(client, "dev_ai", "123456")

    # 1. 三类角色严格隔离矩阵
    # 1a. 文献管理员禁止访问研发团队私有笔记与综述工作台
    assert client.get("/api/notes", headers=h_adm).status_code == 403
    assert client.post("/api/notes", json={"title": "x", "content": "y"}, headers=h_adm).status_code == 403
    assert client.post("/api/synthesis/generate", json={"topic_id": 1}, headers=h_adm).status_code == 403

    # 1b. 研发人员禁止访问看板/导出/运维/审计/基础数据写操作/批量导入/重开他人文献/撤回他人引文
    assert client.get("/api/stats/dashboard", headers=h_dev).status_code == 403
    assert client.get("/api/stats/report-items", headers=h_dev).status_code == 403
    assert client.get("/api/stats/export", headers=h_dev).status_code == 403
    assert client.get("/api/tasks", headers=h_dev).status_code == 403
    assert client.get("/api/audit-logs", headers=h_dev).status_code == 403
    assert client.post("/api/authors", json={"name": "越权作者"}, headers=h_dev).status_code == 403
    assert client.post("/api/teams", json={"name": "越权团队", "code": "NOPE"}, headers=h_dev).status_code == 403
    assert client.post("/api/literatures/1/workflow", json={"action": "reopen", "comment": "越权重开"}, headers=h_dev).status_code == 403
    assert client.post("/api/citations/1/withdraw", json={"comment": "越权撤回"}, headers=h_dev_ai).status_code == 403
    assert client.put("/api/citations/1", json={"page_number": 9}, headers=h_dev_ai).status_code == 403
    assert client.post("/api/citations/batch-import", json={"items": []}, headers=h_dev).status_code == 403
    assert client.post("/api/notes/batch-import", json={"items": [{"title": "a", "content": "b"}]}, headers=h_dev).status_code == 403

    # 1c. 团队负责人禁止访问管理员专属运维/审计/全量重建/全局团队新增与启停/全库公共文献与公共引文增删改停撤批导
    assert client.get("/api/tasks", headers=h_lead).status_code == 403
    assert client.get("/api/audit-logs", headers=h_lead).status_code == 403
    assert client.post("/api/search/reindex", headers=h_lead).status_code == 403
    assert client.post("/api/teams", json={"name": "负责人越权建团队", "code": "TLNO"}, headers=h_lead).status_code == 403
    assert client.post("/api/topics/1/toggle-status", headers=h_lead).status_code == 403
    assert client.post("/api/authors/1/toggle-status", headers=h_lead).status_code == 403
    assert client.post("/api/literatures/1/toggle-status", headers=h_lead).status_code == 403
    assert client.post("/api/literatures/1/workflow", json={"action": "withdraw", "comment": "越权撤回公共文献"}, headers=h_lead).status_code == 403
    assert client.put("/api/literatures/1", json={"venue": "越权修改期刊"}, headers=h_lead).status_code == 403
    assert client.post("/api/literatures/batch-import", json={"items": [{"title": "Lead Forbidden Batch", "year": 2025}]}, headers=h_lead).status_code == 403
    for forbidden_h in (h_dev, h_lead):
        assert client.post("/api/citations", json={"citing_literature_id": 17, "cited_literature_id": 8, "relation_type": "compares", "page_number": 3, "context_snippet": "尝试越权新增公共引文"}, headers=forbidden_h).status_code == 403
        assert client.put("/api/citations/1", json={"page_number": 9}, headers=forbidden_h).status_code == 403
        assert client.post("/api/citations/1/withdraw", json={"comment": "越权撤回"}, headers=forbidden_h).status_code == 403
        assert client.post("/api/citations/1/toggle-status", headers=forbidden_h).status_code == 403
        assert client.post("/api/citations/batch-import", json={"items": []}, headers=forbidden_h).status_code == 403
        assert client.delete("/api/citations/1", headers=forbidden_h).status_code == 403

    # 2. P0-3: batch-import 幂等键拦截
    h_batch_idem = {**h_adm, "X-Idempotency-Key": "batch-idem-verify-01"}
    r_b1 = client.post("/api/literatures/batch-import", json={"items": [{"title": "Idem Batch Paper A", "year": 2025}], "async_index": False}, headers=h_batch_idem)
    assert r_b1.status_code == 200
    r_b2 = client.post("/api/literatures/batch-import", json={"items": [{"title": "Idem Batch Paper B", "year": 2025}], "async_index": False}, headers=h_batch_idem)
    assert r_b2.status_code == 409

    # 3. P0-4: 批内重复自动跳过而非 500 崩溃
    r_tm = client.post("/api/teams/batch-import", json={"items": [{"name": "测试并发组", "code": "CONC1"}, {"name": "测试并发组", "code": "CONC1"}]}, headers=h_adm)
    assert r_tm.status_code == 200 and r_tm.json() == {"created": 1, "skipped": 1}
    r_au = client.post("/api/authors/batch-import", json={"items": [{"name": "批内重名学者", "affiliation": "交大"}, {"name": "批内重名学者", "affiliation": "交大"}]}, headers=h_lead)
    assert r_au.status_code == 200 and r_au.json() == {"created": 1, "skipped": 1}
    r_tp = client.post("/api/topics/batch-import", json={"items": [{"name": "批内重复主题", "code": "DUPTP"}, {"name": "批内重复主题", "code": "DUPTP"}]}, headers=h_lead)
    assert r_tp.status_code == 200 and r_tp.json() == {"created": 1, "skipped": 1}
    r_nt = client.post("/api/notes/batch-import", json={"items": [{"title": "批内重复笔记", "content": "正文1"}, {"title": "批内重复笔记", "content": "正文2"}]}, headers=h_lead)
    assert r_nt.status_code == 200 and r_nt.json() == {"created": 1, "skipped": 1}

    # 4. P0-7 & P1-1: 笔记重复校验 + 不存在外键返回 404 + 启停切换
    r_ndup = client.post("/api/notes", json={"title": "批内重复笔记", "content": "重复标题拦截测试"}, headers=h_dev)
    assert r_ndup.status_code == 409
    r_n1 = client.post("/api/notes", json={"title": "外键与提醒隔离校验笔记", "content": "验证正文"}, headers=h_dev)
    assert r_n1.status_code == 200
    nid = r_n1.json()["id"]
    assert client.put(f"/api/notes/{nid}", json={"literature_id": 99999}, headers=h_dev).status_code == 404
    assert client.post(f"/api/notes/{nid}/toggle-status", headers=h_dev).status_code == 403
    assert client.post(f"/api/notes/{nid}/toggle-status", headers=h_lead).status_code == 200
    assert client.post(f"/api/notes/{nid}/toggle-status", headers=h_lead).status_code == 200  # restore active

    # 5. P2-5: 提审提醒仅发给团队负责人，跨团队/管理员/无关成员标记已读必须 403 拦截
    assert client.post(f"/api/notes/{nid}/workflow", json={"action": "submit", "comment": "提审"}, headers=h_dev).status_code == 200
    rems = client.get("/api/reminders", headers=h_lead).json()
    clue_rem = next(r for r in rems if r["reminder_type"] == "clue_shared" and r["entity_id"] == nid)
    assert client.post(f"/api/reminders/{clue_rem['id']}/read", headers=h_dev_ai).status_code == 403
    assert client.post(f"/api/reminders/{clue_rem['id']}/read", headers=h_adm).status_code == 403
    assert client.post(f"/api/reminders/{clue_rem['id']}/read", headers=h_lead).status_code == 200

    # 6. P2-1: 已撤回文献立即从 Whoosh 检索移除
    r_wlit = client.post("/api/literatures", json={"title": "WithdrawnSearchCheckPaper991", "abstract": "TokenWithdrawn991", "year": 2025}, headers=h_adm).json()
    assert client.post("/api/search", json={"q": "TokenWithdrawn991"}, headers=h_adm).json()["total"] == 1
    assert client.post(f"/api/literatures/{r_wlit['id']}/workflow", json={"action": "withdraw", "comment": "撤回测试"}, headers=h_adm).status_code == 200
    assert client.post("/api/search", json={"q": "TokenWithdrawn991"}, headers=h_adm).json()["total"] == 0

    # 7. P0-5 & P1-3: 看板 KPI、分页明细与 Excel Sheet 3 口径 100% 一致
    assert client.post("/api/citations/1/withdraw", json={"comment": "临时撤回检验口径"}, headers=h_adm).status_code == 200
    dash = client.get("/api/stats/dashboard", params={"topic_id": 1}, headers=h_adm).json()
    rep = client.get("/api/stats/report-items", params={"topic_id": 1, "page": 1, "page_size": 5}, headers=h_adm).json()
    assert rep["total"] == dash["kpi"]["active_literatures"]
    exp = client.get("/api/stats/export", params={"topic_id": 1}, headers=h_adm)
    wb = load_workbook(io.BytesIO(exp.content))
    s1_cit = [r[1] for r in wb["统计汇总"].iter_rows(min_row=2, values_only=True) if r[0] == "有效引文边数"][0]
    s3_cit = wb["引文关系"].max_row - 1
    assert s1_cit == dash["kpi"]["active_citations"] == s3_cit
    # 恢复引文 #1
    assert client.post("/api/citations/1/withdraw", json={"comment": "恢复引文"}, headers=h_adm).status_code == 200

    # 8. P1-2: 节点 3 检索方案增/改/撤/查与流转记录 + P2-6 多词方法不拆碎
    r_ss = client.post("/api/search/saved", json={"name": "我的图网络专题", "query_text": "Graph WaveNet", "match_mode": "smart"}, headers=h_dev)
    assert r_ss.status_code == 200
    ssid = r_ss.json()["id"]
    assert client.put(f"/api/search/saved/{ssid}", json={"query_text": "Graph WaveNet METR-LA", "version": r_ss.json()["version"]}, headers=h_dev).status_code == 200
    assert client.post(f"/api/search/saved/{ssid}/withdraw", json={"comment": "阶段结束撤回"}, headers=h_dev).status_code == 200
    assert len(client.get(f"/api/search/saved/{ssid}/transitions", headers=h_dev).json()) == 3
    sr_gw = client.post("/api/search", json={"q": "Graph WaveNet"}, headers=h_dev).json()
    assert any("Graph WaveNet" in it["methods"] for it in sr_gw["items"])

    # 9. 安全拦截事件已写入审计日志
    logs = client.get("/api/audit-logs", params={"action": "access_denied"}, headers=h_adm).json()
    assert logs["total"] >= 1


def test_team_lead_direct_publish_member_visibility_and_edit_request_flow(client: TestClient):
    """验证新笔记业务规则：负责人直接定稿、成员半成品仅本人与负责人可见、已共享笔记申请修改全闭环与待审/共享分区隔离。"""
    h_lead = _login(client, "lead_its", "123456")
    h_dev1 = _login(client, "dev_its", "123456")
    h_dev2 = _login(client, "dev_its2", "123456")

    # 1. 团队负责人自己写笔记 -> 直接 approved 定稿，直接进入正式共享区，全组立即可见
    r_lead_note = client.post(
        "/api/notes",
        json={"title": "负责人直发定稿技术规范", "content": "无需自审，直接面向全组发布。", "note_type": "review_clue"},
        headers=h_lead,
    )
    assert r_lead_note.status_code == 200
    lead_nid = r_lead_note.json()["id"]
    assert r_lead_note.json()["workflow_status"] == "approved"
    # 不在待审批区，只在正式共享区，且同组 dev_its2 立即可见
    lead_pending_ids = {n["id"] for n in client.get("/api/notes", params={"scope": "pending"}, headers=h_lead).json()["items"]}
    lead_shared_ids = {n["id"] for n in client.get("/api/notes", params={"scope": "shared"}, headers=h_lead).json()["items"]}
    dev2_shared_ids = {n["id"] for n in client.get("/api/notes", params={"scope": "shared"}, headers=h_dev2).json()["items"]}
    assert lead_nid not in lead_pending_ids
    assert lead_nid in lead_shared_ids
    assert lead_nid in dev2_shared_ids

    # 2. 团队负责人综述生成器一键保存 -> 直接 approved 定稿
    r_lead_syn = client.post(
        "/api/synthesis/generate",
        json={"topic_id": 1, "save_as_team_note": True, "note_title": "负责人综述直发定稿"},
        headers=h_lead,
    )
    assert r_lead_syn.status_code == 200
    assert r_lead_syn.json()["saved_note_status"] == "approved"

    # 3. 普通研发人员新建笔记 -> draft 草稿，严格仅本人可见，负责人与同组 dev_its2 均不可见（403）且负责人不能越过提审直接批准
    r_m = client.post(
        "/api/notes",
        json={"title": "成员草稿与修改申请全流程验证", "content": "初版内容 v1", "note_type": "reading_note"},
        headers=h_dev1,
    )
    assert r_m.status_code == 200 and r_m.json()["workflow_status"] == "draft"
    mid = r_m.json()["id"]
    assert client.get(f"/api/notes/{mid}", headers=h_dev1).status_code == 200
    assert client.get(f"/api/notes/{mid}", headers=h_lead).status_code == 403
    assert client.get(f"/api/notes/{mid}", headers=h_dev2).status_code == 403
    assert mid not in {n["id"] for n in client.get("/api/notes", params={"scope": "drafts"}, headers=h_lead).json()["items"]}
    assert mid not in {n["id"] for n in client.get("/api/notes", params={"scope": "pending"}, headers=h_lead).json()["items"]}
    assert client.post(f"/api/notes/{mid}/workflow", json={"action": "approve", "comment": "未提交不可批"}, headers=h_lead).status_code == 400
    assert mid not in {n["id"] for n in client.get("/api/notes", params={"scope": "shared"}, headers=h_dev2).json()["items"]}
    assert mid in {n["id"] for n in client.get("/api/notes", params={"scope": "mine"}, headers=h_dev1).json()["items"]}

    # 4. 成员提交审核 -> submitted，此时负责人才可见并出现在待审批区（不在正式共享区），dev_its2 仍不可见
    r_sub = client.post(f"/api/notes/{mid}/workflow", json={"action": "submit", "comment": "请审核"}, headers=h_dev1)
    assert r_sub.status_code == 200 and r_sub.json()["workflow_status"] == "submitted"
    assert client.get(f"/api/notes/{mid}", headers=h_lead).status_code == 200
    assert mid in {n["id"] for n in client.get("/api/notes", params={"scope": "pending"}, headers=h_lead).json()["items"]}
    assert mid not in {n["id"] for n in client.get("/api/notes", params={"scope": "shared"}, headers=h_lead).json()["items"]}
    assert client.get(f"/api/notes/{mid}", headers=h_dev2).status_code == 403
    # 待审期间作者不可偷改
    assert client.put(f"/api/notes/{mid}", json={"content": "偷改"}, headers=h_dev1).status_code == 403

    # 5. 负责人批准共享 -> approved，移出待审批区进入正式共享区，同组 dev_its2 现在可见
    r_app = client.post(f"/api/notes/{mid}/workflow", json={"action": "approve", "comment": "批准共享"}, headers=h_lead)
    assert r_app.status_code == 200 and r_app.json()["workflow_status"] == "approved"
    assert mid not in {n["id"] for n in client.get("/api/notes", params={"scope": "pending"}, headers=h_lead).json()["items"]}
    assert mid in {n["id"] for n in client.get("/api/notes", params={"scope": "shared"}, headers=h_lead).json()["items"]}
    assert client.get(f"/api/notes/{mid}", headers=h_dev2).status_code == 200
    assert mid in {n["id"] for n in client.get("/api/notes", params={"scope": "shared"}, headers=h_dev2).json()["items"]}

    # 6. 已批准共享后，作者不能直接编辑或直接撤回 -> 必须走「申请修改」
    assert client.put(f"/api/notes/{mid}", json={"content": "未申请直接改"}, headers=h_dev1).status_code == 403
    assert client.post(f"/api/notes/{mid}/workflow", json={"action": "withdraw", "comment": "直接撤回"}, headers=h_dev1).status_code == 403
    # 其他人也不能替作者申请修改
    assert client.post(f"/api/notes/{mid}/workflow", json={"action": "request_edit", "comment": "越权申请"}, headers=h_dev2).status_code == 403

    # 7. 作者发起「申请修改」 -> edit_requested，进入负责人待审批区；先测负责人拒绝修改 -> 恢复 approved
    r_req1 = client.post(f"/api/notes/{mid}/workflow", json={"action": "request_edit", "comment": "第2段有笔误"}, headers=h_dev1)
    assert r_req1.status_code == 200 and r_req1.json()["workflow_status"] == "edit_requested"
    assert mid in {n["id"] for n in client.get("/api/notes", params={"scope": "pending"}, headers=h_lead).json()["items"]}
    assert client.put(f"/api/notes/{mid}", json={"content": "未批先改"}, headers=h_dev1).status_code == 403
    r_rej_e = client.post(f"/api/notes/{mid}/workflow", json={"action": "reject_edit", "comment": "暂无需改"}, headers=h_lead)
    assert r_rej_e.status_code == 200 and r_rej_e.json()["workflow_status"] == "approved"

    # 8. 作者再次「申请修改」 -> 负责人「同意修改」(approve_edit) -> 立刻退回 draft，修订阶段仅作者本人可见（负责人与同组 dev_its2 均 403）！
    assert client.post(f"/api/notes/{mid}/workflow", json={"action": "request_edit", "comment": "数据页码错误需修订"}, headers=h_dev1).status_code == 200
    r_ok_e = client.post(f"/api/notes/{mid}/workflow", json={"action": "approve_edit", "comment": "同意修订"}, headers=h_lead)
    assert r_ok_e.status_code == 200 and r_ok_e.json()["workflow_status"] == "draft"
    assert client.get(f"/api/notes/{mid}", headers=h_dev2).status_code == 403
    assert client.get(f"/api/notes/{mid}", headers=h_lead).status_code == 403
    assert mid not in {n["id"] for n in client.get("/api/notes", params={"scope": "drafts"}, headers=h_lead).json()["items"]}
    assert mid not in {n["id"] for n in client.get("/api/notes", params={"scope": "shared"}, headers=h_dev2).json()["items"]}
    assert mid in {n["id"] for n in client.get("/api/notes", params={"scope": "mine"}, headers=h_dev1).json()["items"]}

    # 9. 作者修改完成后重新走 submit -> 负责人此时才能再次看到并 approve -> 再次面向全组可见
    r_edit = client.put(f"/api/notes/{mid}", json={"content": "已按负责人要求修订完成 v2", "comment": "修正页码"}, headers=h_dev1)
    assert r_edit.status_code == 200
    assert client.post(f"/api/notes/{mid}/workflow", json={"action": "submit", "comment": "修订完毕重提"}, headers=h_dev1).status_code == 200
    assert client.get(f"/api/notes/{mid}", headers=h_lead).status_code == 200
    assert client.get(f"/api/notes/{mid}", headers=h_dev2).status_code == 403
    assert client.post(f"/api/notes/{mid}/workflow", json={"action": "approve", "comment": "修订合格批准共享"}, headers=h_lead).status_code == 200
    r_dev2_final = client.get(f"/api/notes/{mid}", headers=h_dev2)
    assert r_dev2_final.status_code == 200
    assert "v2" in r_dev2_final.json()["content"]

    # 10. 负责人停用正式笔记后：负责人切 status=all 或 disabled 均可见且标记 disabled；普通成员彻底不可见（403）
    assert client.post(f"/api/notes/{mid}/toggle-status", headers=h_lead).status_code == 200
    all_lead = client.get("/api/notes", params={"scope": "shared", "status": "all"}, headers=h_lead).json()["items"]
    dis_item = next(n for n in all_lead if n["id"] == mid)
    assert dis_item["status"] == "disabled"
    assert mid not in {n["id"] for n in client.get("/api/notes", params={"scope": "shared", "status": "all"}, headers=h_dev2).json()["items"]}
    assert client.get(f"/api/notes/{mid}", headers=h_dev2).status_code == 403
    # 恢复启用
    assert client.post(f"/api/notes/{mid}/toggle-status", headers=h_lead).status_code == 200


def test_1000_papers_ingestion_and_subsecond_search_benchmark(client: TestClient):
    """验收硬指标：1000 篇文献 10 分钟内入库；全文检索 1 秒内返回；多进程批量检索可用。"""
    headers = _login(client, "admin", "admin123")
    items = [
        {
            "title": f"Scalable Spatio-Temporal Graph Forecasting Benchmark Paper #{i:04d}",
            "doi": f"10.5555/bench.2026.{i:04d}",
            "abstract": f"Evaluates DCRNN, Graph WaveNet and Transformer models on METR-LA and PEMS-BAY traffic network scenario {i}.",
            "year": 2018 + (i % 9),
            "venue": "ICLR" if i % 2 == 0 else "NeurIPS",
            "author_names": [f"Benchmark Author {i % 40}"],
            "methods": ["DCRNN", "Transformer"] if i % 2 == 0 else ["Graph WaveNet", "AGCRN"],
            "datasets": ["METR-LA"] if i % 3 == 0 else ["PEMS-BAY", "PeMS04"],
        }
        for i in range(1, 1001)
    ]

    t0 = time.perf_counter()
    resp = client.post(
        "/api/literatures/batch-import",
        json={"items": items, "auto_tag": True, "async_index": False},
        headers=headers,
    )
    elapsed_ingest = time.perf_counter() - t0
    assert resp.status_code == 200, resp.text
    res = resp.json()
    assert res["inserted_count"] == 1000
    assert elapsed_ingest < 600.0, f"1000 篇入库耗时 {elapsed_ingest:.2f}s 超过 10 分钟验收线"

    # 1000+ 篇规模下全文检索 < 1 秒
    sr = client.post("/api/search", json={"q": "METR-LA Graph WaveNet", "page": 1, "page_size": 20}, headers=headers)
    assert sr.status_code == 200
    s_body = sr.json()
    assert s_body["total"] >= 300
    assert s_body["elapsed_ms"] < 1000.0, f"检索耗时 {s_body['elapsed_ms']}ms 超过 1 秒验收线"

    # 多进程批量检索
    bs = client.post("/api/search/batch", json={"queries": ["DCRNN METR-LA", "GraphRAG 综述", "SUMO 信号控制"], "limit_per_query": 5}, headers=headers)
    assert bs.status_code == 200
    assert bs.json()["query_count"] == 3
    assert len(bs.json()["results"]) == 3

    # Excel 报表导出验证 & 审计日志验证
    exp = client.get("/api/stats/export", headers=headers)
    assert exp.status_code == 200
    wb = load_workbook(io.BytesIO(exp.content))
    assert "统计汇总" in wb.sheetnames and "文献台账" in wb.sheetnames

    # 测试批次任务回滚
    rb = client.post(f"/api/tasks/{res['task_id']}/rollback", headers=headers)
    assert rb.status_code == 200
    assert rb.json()["rolled_back_count"] == 1000


def test_create_literature_pdf_preview_and_attachment_rbac(client: TestClient):
    """验证知网模式文献入库隔离：仅文献管理员可预解析 PDF、新增文献及上传 PDF；团队负责人与研发人员一律 403 拦截。"""
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_metadata({"/Title": "Unit Test PDF Paper for GraphRAG", "/Author": "Alice Wang"})
    buf = io.BytesIO()
    writer.write(buf)
    pdf_bytes = buf.getvalue()

    dev_h = _login(client, "dev_its", "123456")
    lead_h = _login(client, "lead_its", "123456")
    admin_h = _login(client, "admin", "admin123")

    sample_lit = {
        "title": "CNKI Librarian Only Paper 2026",
        "doi": "10.9999/lib.pdf.2026.1",
        "year": 2026,
        "venue": "ICLR",
        "abstract": "Testing librarian-only literature creation and PDF attachment.",
    }

    # 1. 研发人员与团队负责人均无权预解析 PDF、新增文献或上传 PDF（全部 403）
    for forbidden_h in (dev_h, lead_h):
        assert client.post(
            "/api/literatures/parse-pdf-preview",
            files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
            headers=forbidden_h,
        ).status_code == 403
        assert client.post("/api/literatures", json=sample_lit, headers=forbidden_h).status_code == 403
        assert client.post(
            "/api/literatures/1/attachment",
            files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
            headers=forbidden_h,
        ).status_code == 403

    # 2. 文献管理员：非 PDF 格式拦截 400
    bad = client.post(
        "/api/literatures/parse-pdf-preview",
        files={"file": ("not_pdf.txt", b"hello", "text/plain")},
        headers=admin_h,
    )
    assert bad.status_code == 400

    # 3. 文献管理员：PDF 预览解析自动提取标题、作者与页数
    prev = client.post(
        "/api/literatures/parse-pdf-preview",
        files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
        headers=admin_h,
    )
    assert prev.status_code == 200, prev.text
    p_data = prev.json()
    assert p_data["title"] == "Unit Test PDF Paper for GraphRAG"
    assert p_data["page_count"] == 1
    assert "Alice Wang" in p_data["author_names"]

    # 4. 文献管理员：新增文献并上传 PDF 附件成功
    created = client.post("/api/literatures", json=sample_lit, headers=admin_h)
    assert created.status_code == 200, created.text
    lit_id = created.json()["id"]

    up_admin = client.post(
        f"/api/literatures/{lit_id}/attachment",
        files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
        headers=admin_h,
    )
    assert up_admin.status_code == 200, up_admin.text
    assert up_admin.json()["page_count"] == 1


def test_master_safe_delete_with_fk_protection(client: TestClient):
    """基础台账安全删除（仅文献管理员专属）：有业务引用一律 409 拦截，无引用空记录允许物理删除并记审计日志。"""
    admin_h = _login(client, "admin", "admin123")
    lead_h = _login(client, "lead_its", "123456")
    dev_h = _login(client, "dev_its", "123456")

    # 1. 创建三条无业务关联的测试基础数据
    c_author = client.post("/api/authors", json={"name": "临时误建作者", "affiliation": "测试院"}, headers=admin_h)
    assert c_author.status_code == 200, c_author.text
    author_id = c_author.json()["id"]

    c_topic = client.post("/api/topics", json={"name": "临时误建主题", "code": "TMP-DEL-1", "keywords": ["test"]}, headers=admin_h)
    assert c_topic.status_code == 200, c_topic.text
    topic_id = c_topic.json()["id"]

    c_team = client.post("/api/teams", json={"name": "临时误建团队", "code": "TMP-TEAM-1", "leader_name": "测试"}, headers=admin_h)
    assert c_team.status_code == 200, c_team.text
    team_id = c_team.json()["id"]

    # 2. 研发人员与团队负责人一律无权删除（403 RBAC 拦截）
    for h in (dev_h, lead_h):
        assert client.delete(f"/api/authors/{author_id}", headers=h).status_code == 403
        assert client.delete(f"/api/topics/{topic_id}", headers=h).status_code == 403
        assert client.delete(f"/api/teams/{team_id}", headers=h).status_code == 403

    # 3. 已有业务引用的种子作者/主题/团队禁止物理删除（409 引用保护）
    del_used_team = client.delete("/api/teams/1", headers=admin_h)
    assert del_used_team.status_code == 409, del_used_team.text
    assert "停用" in del_used_team.json()["detail"]

    del_used_topic = client.delete("/api/topics/1", headers=admin_h)
    assert del_used_topic.status_code == 409, del_used_topic.text
    assert "停用" in del_used_topic.json()["detail"]

    del_used_author = client.delete("/api/authors/1", headers=admin_h)
    assert del_used_author.status_code == 409, del_used_author.text
    assert "停用" in del_used_author.json()["detail"]

    # 4. 存在下级子主题的父主题也不允许删除
    c_child = client.post("/api/topics", json={"name": "临时子主题", "code": "TMP-CHILD-1", "parent_id": topic_id}, headers=admin_h)
    assert c_child.status_code == 200, c_child.text
    child_id = c_child.json()["id"]
    assert client.delete(f"/api/topics/{topic_id}", headers=admin_h).status_code == 409
    assert client.delete(f"/api/topics/{child_id}", headers=admin_h).status_code == 200

    # 5. 无引用的三条空记录允许管理员安全物理删除，并再次删除报 404
    assert client.delete(f"/api/authors/{author_id}", headers=admin_h).status_code == 200
    assert client.delete(f"/api/authors/{author_id}", headers=admin_h).status_code == 404

    assert client.delete(f"/api/topics/{topic_id}", headers=admin_h).status_code == 200
    assert client.delete(f"/api/topics/{topic_id}", headers=admin_h).status_code == 404

    assert client.delete(f"/api/teams/{team_id}", headers=admin_h).status_code == 200
    assert client.delete(f"/api/teams/{team_id}", headers=admin_h).status_code == 404

    # 6. 审计日志完整记录 delete_author / delete_topic / delete_team
    logs = client.get("/api/audit-logs", params={"page_size": 30}, headers=admin_h)
    assert logs.status_code == 200
    actions = {item["action"] for item in logs.json()["items"]}
    assert {"delete_author", "delete_topic", "delete_team"}.issubset(actions)


def test_whoosh_single_digit_topic_id_filter(client: TestClient):
    """回归验证：单数字主题 ID (1~6) 必须被 KEYWORD 字段准确索引，选主题筛选不能返回 0 篇。"""
    headers = _login(client, "admin", "admin123")
    r_combo = client.post(
        "/api/search",
        json={"q": "轨道交通", "match_mode": "any", "topic_id": 1, "page": 1, "page_size": 12},
        headers=headers,
    )
    assert r_combo.status_code == 200, r_combo.text
    body = r_combo.json()
    assert body["total"] > 0, f"按 topic_id=1 + 轨道交通 筛选应命中文献，实际：{body}"
    assert any("城轨客流与时空交通预测" in item["topics"] for item in body["items"])

    r_topic_only = client.post(
        "/api/search",
        json={"q": "", "match_mode": "smart", "topic_id": 1, "page": 1, "page_size": 12},
        headers=headers,
    )
    assert r_topic_only.status_code == 200, r_topic_only.text
    assert r_topic_only.json()["total"] > 0


def test_cnki_three_role_tag_request_review_and_reply_flow(client: TestClient):
    """验证知网风格三角色论文标签权责：
    - 仅文献管理员可直接修改正式标签与审核标签修改申请；
    - 团队负责人仅可提出标签修改申请并撤回本人申请，管理员同意或驳回后均必须给团队负责人站内回信；
    - 普通研发人员仅可查看标签，禁止修改与提出标签修改申请（403）。
    """
    h_adm = _login(client, "admin", "admin123")
    h_lead = _login(client, "lead_its", "123456")
    h_dev = _login(client, "dev_its", "123456")

    orig = client.get("/api/literatures/1", headers=h_adm).json()
    orig_methods = list(orig["methods"])
    orig_datasets = list(orig["datasets"])
    orig_keywords = list(orig["keywords"])
    orig_topic_ids = [t["id"] for t in orig["topics"]]

    # 1. 普通研发人员严禁改标签、严禁提交标签修改申请、严禁通过 PUT 绕过改标签
    assert client.post(
        "/api/literatures/1/tag",
        json={"topic_ids": orig_topic_ids, "methods": ["BadMethod"], "datasets": orig_datasets, "keywords": orig_keywords, "comment": "越权改标签"},
        headers=h_dev,
    ).status_code == 403
    assert client.post(
        "/api/literatures/1/workflow",
        json={"action": "approve", "comment": "越权审批"},
        headers=h_dev,
    ).status_code == 403

    # 2. 团队负责人禁止通过 PUT 直接绕过修改正式标签，也禁止自行审批/驳回/重开
    assert client.put("/api/literatures/1", json={"methods": ["DirectBypass"]}, headers=h_lead).status_code == 403
    assert client.post("/api/literatures/1/workflow", json={"action": "approve", "comment": "自批"}, headers=h_lead).status_code == 403
    assert client.post("/api/literatures/1/workflow", json={"action": "reject", "comment": "自驳"}, headers=h_lead).status_code == 403
    assert client.post("/api/literatures/1/workflow", json={"action": "reopen", "comment": "重开"}, headers=h_lead).status_code == 403

    # 3. 团队负责人提出标签修改申请 -> 写入 pending_tags，原正式标签保持不动，同时通知文献管理员
    req1 = client.post(
        "/api/literatures/1/tag",
        json={
            "topic_ids": orig_topic_ids,
            "methods": orig_methods + ["RejectedTempTag99"],
            "datasets": orig_datasets,
            "keywords": orig_keywords,
            "comment": "建议补充新方法标签",
            "version": orig["version"],
        },
        headers=h_lead,
    )
    assert req1.status_code == 200, req1.text
    d_req1 = req1.json()
    assert d_req1["workflow_status"] == "pending_review"
    assert d_req1["methods"] == orig_methods  # 原正式标签未动
    assert d_req1["pending_tags"] is not None
    assert "RejectedTempTag99" in d_req1["pending_tags"]["methods"]

    adm_rems = client.get("/api/reminders", headers=h_adm).json()
    assert any(r["reminder_type"] == "review_pending" and r["entity_id"] == 1 and "标签修改申请" in r["message"] for r in adm_rems)

    # 4. 管理员审核驳回（不改就不动 + 必须给团队负责人回信）
    rej = client.post(
        "/api/literatures/1/workflow",
        json={"action": "reject", "comment": "原标签符合知网规范，暂不修改", "version": d_req1["version"]},
        headers=h_adm,
    )
    assert rej.status_code == 200, rej.text
    d_rej = rej.json()
    assert d_rej["pending_tags"] is None
    assert d_rej["workflow_status"] == "indexed"
    assert d_rej["methods"] == orig_methods  # 原标签完全未动

    lead_rems_after_rej = client.get("/api/reminders", headers=h_lead).json()
    rej_reply = [
        r for r in lead_rems_after_rej
        if r["reminder_type"] == "review_rejected" and r["entity_id"] == 1 and "原标签符合知网规范，暂不修改" in r["message"]
    ]
    assert len(rej_reply) >= 1
    # 普通研发人员看不到发给团队负责人的个人回信
    dev_rems = client.get("/api/reminders", headers=h_dev).json()
    assert all(r["id"] != rej_reply[0]["id"] for r in dev_rems)

    # 5. 团队负责人再次提交标签修改申请 -> 管理员同意更改（改了就更改标签 + 同步索引 + 给团队负责人回信）
    req2 = client.post(
        "/api/literatures/1/tag",
        json={
            "topic_ids": orig_topic_ids,
            "methods": orig_methods + ["CNKIApprovedTag2026"],
            "datasets": orig_datasets,
            "keywords": orig_keywords,
            "comment": "核实原文第3页补充核心方法",
            "version": d_rej["version"],
        },
        headers=h_lead,
    )
    assert req2.status_code == 200, req2.text
    d_req2 = req2.json()
    assert "CNKIApprovedTag2026" not in d_req2["methods"]

    app = client.post(
        "/api/literatures/1/workflow",
        json={"action": "approve", "comment": "核对原文准确，同意更新标签", "version": d_req2["version"]},
        headers=h_adm,
    )
    assert app.status_code == 200, app.text
    d_app = app.json()
    assert d_app["pending_tags"] is None
    assert d_app["workflow_status"] == "indexed"
    assert "CNKIApprovedTag2026" in d_app["methods"]

    lead_rems_after_app = client.get("/api/reminders", headers=h_lead).json()
    assert any(
        r["reminder_type"] == "review_approved"
        and r["entity_id"] == 1
        and "核对原文准确，同意更新标签" in r["message"]
        for r in lead_rems_after_app
    )
    # 同步至 Whoosh 检索可搜出新标签
    sr = client.post("/api/search", json={"q": "CNKIApprovedTag2026"}, headers=h_adm).json()
    assert sr["total"] >= 1

    # 6. 团队负责人可撤回自己尚未被审核的申请；管理员可直接改回原标签
    req3 = client.post(
        "/api/literatures/1/tag",
        json={
            "topic_ids": orig_topic_ids,
            "methods": orig_methods + ["WithdrawnTag"],
            "datasets": orig_datasets,
            "keywords": orig_keywords,
            "comment": "临时申请准备撤回",
            "version": d_app["version"],
        },
        headers=h_lead,
    )
    assert req3.status_code == 200
    wd = client.post(
        "/api/literatures/1/workflow",
        json={"action": "withdraw", "comment": "撤回误提申请", "version": req3.json()["version"]},
        headers=h_lead,
    )
    assert wd.status_code == 200
    assert wd.json()["pending_tags"] is None
    assert wd.json()["workflow_status"] == "indexed"

    # 管理员直接修改正式标签恢复原状
    restore = client.post(
        "/api/literatures/1/tag",
        json={
            "topic_ids": orig_topic_ids,
            "methods": orig_methods,
            "datasets": orig_datasets,
            "keywords": orig_keywords,
            "comment": "管理员直接恢复原正式标签",
            "version": wd.json()["version"],
        },
        headers=h_adm,
    )
    assert restore.status_code == 200
    assert restore.json()["methods"] == orig_methods


def test_register_roles_and_team_invite_code_join_flow(client: TestClient):
    """验证自助注册选身份 + 团队负责人建新团队生成邀请码 + 普通研发人员注册后凭邀请码加入团队闭环。"""
    # 1. 公开团队列表不泄露邀请码
    pub = client.get("/api/auth/public-teams")
    assert pub.status_code == 200
    assert len(pub.json()) >= 3
    assert all("invite_code" not in t for t in pub.json())

    # 2. 注册新的团队负责人并创建全新研发团队（自动生成邀请码）
    r_lead = client.post(
        "/api/auth/register",
        json={
            "username": "new_lead_ad",
            "password": "password123",
            "full_name": "赵启明",
            "role": "team_lead",
            "new_team_name": "自动驾驶感知算法组",
            "new_team_code": "AD-LAB",
        },
    )
    assert r_lead.status_code == 200, r_lead.text
    lead_body = r_lead.json()
    assert lead_body["user"]["role"] == "team_lead"
    assert lead_body["user"]["team_name"] == "自动驾驶感知算法组"
    invite_code = lead_body["user"]["team_invite_code"]
    assert invite_code and invite_code.startswith("ADLAB-")
    h_new_lead = {"Authorization": f"Bearer {lead_body['access_token']}"}
    new_team_id = lead_body["user"]["team_id"]

    # 3. 重复用户名拦截 409
    assert client.post(
        "/api/auth/register",
        json={"username": "new_lead_ad", "password": "password123", "full_name": "重复用户", "role": "researcher"},
    ).status_code == 409

    # 4. 注册普通研发人员 -> 初始 team_id 必须为 None，未入组前不可建团队笔记
    r_dev = client.post(
        "/api/auth/register",
        json={"username": "new_dev_ad", "password": "password123", "full_name": "孙佳宁", "role": "researcher"},
    )
    assert r_dev.status_code == 200, r_dev.text
    dev_body = r_dev.json()
    assert dev_body["user"]["role"] == "researcher"
    assert dev_body["user"]["team_id"] is None
    assert dev_body["user"]["team_invite_code"] == ""
    h_new_dev = {"Authorization": f"Bearer {dev_body['access_token']}"}

    # 未加入团队前新建团队笔记必须被拦（400）
    assert client.post("/api/notes", json={"title": "未入组草稿", "content": "不可建"}, headers=h_new_dev).status_code == 400
    # 普通研发人员看 /api/teams 不泄露任何团队邀请码
    dev_teams = client.get("/api/teams", headers=h_new_dev).json()["items"]
    assert all(t["invite_code"] == "" for t in dev_teams)

    # 5. 输入错误邀请码 -> 404
    assert client.post("/api/auth/join-team", json={"invite_code": "INVALID-9999"}, headers=h_new_dev).status_code == 404

    # 6. 输入正确邀请码（大小写不敏感）加入团队 -> 返回更新后的 token 与 team_id，并通知团队负责人
    r_join = client.post("/api/auth/join-team", json={"invite_code": invite_code.lower()}, headers=h_new_dev)
    assert r_join.status_code == 200, r_join.text
    joined = r_join.json()
    assert joined["user"]["team_id"] == new_team_id
    assert joined["user"]["team_name"] == "自动驾驶感知算法组"
    h_new_dev = {"Authorization": f"Bearer {joined['access_token']}"}

    # 团队负责人收到新成员加入通知
    lead_rems = client.get("/api/reminders", headers=h_new_lead).json()
    assert any(r["reminder_type"] == "team_joined" and "孙佳宁" in r["message"] for r in lead_rems)

    # 入组后可正常创建本团队草稿笔记，且严格禁止再用别的团队邀请码跨团队切换（409）
    assert client.post("/api/notes", json={"title": "新团队首篇研读笔记", "content": "入组成功"}, headers=h_new_dev).status_code == 200
    assert client.post("/api/auth/join-team", json={"invite_code": "ITS-2026"}, headers=h_new_dev).status_code == 409

    # 7. 团队负责人重置本组邀请码 -> 旧码失效、新码生效；尝试重置他人团队邀请码 -> 403
    r_regen = client.post(f"/api/teams/{new_team_id}/regenerate-invite-code", headers=h_new_lead)
    assert r_regen.status_code == 200
    new_code = r_regen.json()["invite_code"]
    assert new_code != invite_code
    assert client.post("/api/teams/1/regenerate-invite-code", headers=h_new_lead).status_code == 403

    # 8. 注册文献管理员 -> team_id=None，且禁止加入任何研发团队（403）
    r_lib = client.post(
        "/api/auth/register",
        json={"username": "new_lib_01", "password": "password123", "full_name": "吴馆员", "role": "librarian"},
    )
    assert r_lib.status_code == 200, r_lib.text
    lib_body = r_lib.json()
    assert lib_body["user"]["role"] == "librarian"
    assert lib_body["user"]["team_id"] is None
    h_new_lib = {"Authorization": f"Bearer {lib_body['access_token']}"}
    assert client.post("/api/auth/join-team", json={"invite_code": new_code}, headers=h_new_lib).status_code == 403



def test_literature_two_step_disable_then_safe_physical_delete(client: TestClient):
    """验证文献管理员专属两段式物理删除：先停用再彻底删除，有引文/笔记引用 409 保护，无引用允许彻底清理并释放标题/DOI。"""
    h_adm = _login(client, "admin", "admin123")
    h_lead = _login(client, "lead_its", "123456")
    h_dev = _login(client, "dev_its", "123456")

    # 1. 新建一篇无引用的临时测试文献
    c = client.post(
        "/api/literatures",
        json={
            "title": "Disposable Test Paper For Safe Physical Delete",
            "doi": "10.9999/safe.delete.2026",
            "abstract": "UniqueDeleteSearchToken998877",
            "year": 2026,
            "venue": "TestConf",
        },
        headers=h_adm,
    )
    assert c.status_code == 200, c.text
    lid = c.json()["id"]

    # 2. 研发人员与团队负责人一律无权物理删除（403）
    assert client.delete(f"/api/literatures/{lid}", headers=h_dev).status_code == 403
    assert client.delete(f"/api/literatures/{lid}", headers=h_lead).status_code == 403

    # 3. 启用态文献禁止直接物理删除（400 防误删）
    r_active_del = client.delete(f"/api/literatures/{lid}", headers=h_adm)
    assert r_active_del.status_code == 400
    assert "停用" in r_active_del.json()["detail"]

    # 4. 已有引文/笔记引用的文献（如 #1）即使停用也不允许物理删除（409 溯源保护）
    assert client.post("/api/literatures/1/toggle-status", headers=h_adm).status_code == 200
    r_used_del = client.delete("/api/literatures/1", headers=h_adm)
    assert r_used_del.status_code == 409, r_used_del.text
    assert "引文" in r_used_del.json()["detail"] or "笔记" in r_used_del.json()["detail"]
    # 恢复 #1 为启用
    assert client.post("/api/literatures/1/toggle-status", headers=h_adm).status_code == 200

    # 5. 对无引用的测试文献执行「先停用 -> 再彻底删除」成功，清理索引、写审计日志并释放标题/DOI
    assert client.post(f"/api/literatures/{lid}/toggle-status", headers=h_adm).status_code == 200
    r_del = client.delete(f"/api/literatures/{lid}", headers=h_adm)
    assert r_del.status_code == 200, r_del.text
    assert r_del.json()["deleted"] is True

    assert client.get(f"/api/literatures/{lid}", headers=h_adm).status_code == 404
    assert client.delete(f"/api/literatures/{lid}", headers=h_adm).status_code == 404
    assert client.post("/api/search", json={"q": "UniqueDeleteSearchToken998877"}, headers=h_adm).json()["total"] == 0

    logs = client.get("/api/audit-logs", params={"action": "delete_literature"}, headers=h_adm).json()
    assert logs["total"] >= 1



def test_citation_librarian_crud_and_two_step_safe_delete(client: TestClient):
    """验证公共引文关系严格仅文献管理员可增/改/撤/停/两段式彻底删除；负责人与研发人员仅可只读分析。"""
    h_adm = _login(client, "admin", "admin123")
    h_lead = _login(client, "lead_its", "123456")
    h_dev = _login(client, "dev_its", "123456")

    new_edge = {
        "citing_literature_id": 17,
        "cited_literature_id": 3,
        "relation_type": "compares",
        "page_number": 5,
        "context_snippet": "文中第 5 页将多图时空注意力模型与 DCRNN 在城轨客流预测误差上进行对比。",
    }

    # 1. 团队负责人与研发人员可以只读浏览图谱、路径、列表和流转记录，但禁止一切写操作（403）
    for reader_h in (h_lead, h_dev):
        assert client.get("/api/citations/graph", headers=reader_h).status_code == 200
        assert client.get("/api/citations", headers=reader_h).status_code == 200
        assert client.post("/api/citations", json=new_edge, headers=reader_h).status_code == 403
        assert client.put("/api/citations/1", json={"page_number": 8}, headers=reader_h).status_code == 403
        assert client.post("/api/citations/1/withdraw", json={"comment": "越权撤回"}, headers=reader_h).status_code == 403
        assert client.post("/api/citations/1/toggle-status", headers=reader_h).status_code == 403
        assert client.delete("/api/citations/1", headers=reader_h).status_code == 403
        assert client.post("/api/citations/batch-import", json={"items": [new_edge]}, headers=reader_h).status_code == 403

    # 2. 文献管理员新增、编辑引文成功
    r_add = client.post("/api/citations", json=new_edge, headers=h_adm)
    assert r_add.status_code == 200, r_add.text
    cid = r_add.json()["id"]
    ver = r_add.json()["version"]

    r_edit = client.put(
        f"/api/citations/{cid}",
        json={"page_number": 6, "comment": "复核页码为第 6 页", "version": ver},
        headers=h_adm,
    )
    assert r_edit.status_code == 200, r_edit.text
    ver2 = r_edit.json()["version"]

    # 3. 启用态禁止直接删除（400 两段式防误删）
    r_del_active = client.delete(f"/api/citations/{cid}", headers=h_adm)
    assert r_del_active.status_code == 400
    assert "停用" in r_del_active.json()["detail"]

    # 4. 先停用 -> 再彻底删除成功，并记安全审计日志
    r_dis = client.post(f"/api/citations/{cid}/toggle-status", json={"version": ver2}, headers=h_adm)
    assert r_dis.status_code == 200 and r_dis.json()["status"] == "disabled"

    assert client.delete(f"/api/citations/{cid}", headers=h_lead).status_code == 403
    r_del = client.delete(f"/api/citations/{cid}", headers=h_adm)
    assert r_del.status_code == 200 and r_del.json()["deleted"] is True
    assert client.delete(f"/api/citations/{cid}", headers=h_adm).status_code == 404

    logs = client.get("/api/audit-logs", params={"action": "delete_citation"}, headers=h_adm).json()
    assert logs["total"] >= 1


def test_reminders_read_all_and_delete_isolation(client: TestClient):
    """验证提醒支持未读优先排序、单条删除已读、一键全部已读、一键清空已读及跨用户 403 越权拦截。"""
    h_adm = _login(client, "admin", "admin123")
    h_lead = _login(client, "lead_its", "123456")
    h_dev_ai = _login(client, "dev_ai", "123456")

    # 触发管理员一条新提醒（通过团队负责人提交标签修改申请）
    lit_ver = client.get("/api/literatures/1", headers=h_lead).json()["version"]
    r_prop = client.post(
        "/api/literatures/1/tag",
        json={"topic_ids": [1], "methods": ["Attention"], "datasets": ["WMT14"], "keywords": [], "comment": "测试提醒删除流程", "version": lit_ver},
        headers=h_lead,
    )
    assert r_prop.status_code == 200, r_prop.text

    adm_rems = client.get("/api/reminders", headers=h_adm).json()
    unread_rems = [r for r in adm_rems if not r["is_read"]]
    assert len(unread_rems) >= 1
    rem_id = unread_rems[0]["id"]

    # 1. 未读提醒禁止直接删除（400 防误删）
    assert client.delete(f"/api/reminders/{rem_id}", headers=h_adm).status_code == 400

    # 2. 跨用户/跨团队禁止标记已读或删除他人提醒（403）
    assert client.post(f"/api/reminders/{rem_id}/read", headers=h_dev_ai).status_code == 403
    assert client.delete(f"/api/reminders/{rem_id}", headers=h_dev_ai).status_code == 403

    # 3. 标记已读后可单条删除
    assert client.post(f"/api/reminders/{rem_id}/read", headers=h_adm).status_code == 200
    assert client.delete(f"/api/reminders/{rem_id}", headers=h_dev_ai).status_code == 403
    r_del = client.delete(f"/api/reminders/{rem_id}", headers=h_adm)
    assert r_del.status_code == 200 and r_del.json()["deleted"] is True
    assert client.delete(f"/api/reminders/{rem_id}", headers=h_adm).status_code == 404

    # 4. 一键全部已读 + 一键清空已读
    assert client.post("/api/reminders/read-all", headers=h_adm).status_code == 200
    r_clr = client.delete("/api/reminders/read", headers=h_adm)
    assert r_clr.status_code == 200
    assert all(not r["is_read"] for r in client.get("/api/reminders", headers=h_adm).json())

    # 还原文献 #1 的待审标签申请
    lit_ver2 = client.get("/api/literatures/1", headers=h_lead).json()["version"]
    assert client.post(
        "/api/literatures/1/workflow",
        json={"action": "withdraw", "comment": "测试完撤回", "version": lit_ver2},
        headers=h_lead,
    ).status_code == 200


def test_whoosh_strict_and_vs_broad_or_chinese_query(client: TestClient):
    """验证中文词检索在 all(AND) / smart / any(OR) 三种模式下严格区分，all 不会误召回仅部分单字匹配的英文文献。"""
    h = _login(client, "dev_its", "123456")
    r_all = client.post("/api/search", json={"q": "轨道交通", "match_mode": "all"}, headers=h)
    r_any = client.post("/api/search", json={"q": "轨道交通", "match_mode": "any"}, headers=h)
    r_zero_all = client.post("/api/search", json={"q": "轨道交通 火星探测", "match_mode": "all"}, headers=h)
    r_zero_smart = client.post("/api/search", json={"q": "轨道交通 火星探测", "match_mode": "smart"}, headers=h)

    assert r_all.status_code == 200 and r_any.status_code == 200
    all_ids = [item["literature_id"] for item in r_all.json()["items"]]
    any_ids = [item["literature_id"] for item in r_any.json()["items"]]
    assert 17 in all_ids and 3 not in all_ids and 4 not in all_ids
    assert len(any_ids) > len(all_ids)
    assert r_zero_all.json()["total"] == 0
    assert r_zero_smart.json()["total"] > 0 and r_zero_smart.json()["fallback_broad"] is True
