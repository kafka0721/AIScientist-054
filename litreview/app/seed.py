"""初始化真实学术语料数据：3 团队、4 角色演示账号、6 研究主题、全部来自 paper/ 真实 PDF 的 25 篇文献、26 条原文可核验引文与初始 Whoosh 索引。"""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy.orm import Session, joinedload

from .auth import (
    ROLE_LIBRARIAN,
    ROLE_RESEARCHER,
    ROLE_TEAM_LEAD,
    hash_password,
    normalize_doi,
    normalize_title,
)
from .config import settings
from .models import (
    Author,
    Citation,
    Literature,
    Note,
    Reminder,
    Team,
    Topic,
    User,
    WorkflowTransition,
)
from .services.whoosh_service import index_documents_batch, serialize_literature_for_index

MANIFEST_PATH = Path(__file__).resolve().parent / "real_papers_manifest.json"
REPO_PAPER_DIR = Path(__file__).resolve().parents[2] / "paper"


def _stage_real_pdf(pdf_filename: str, seq: int) -> str | None:
    """将项目 paper/ 目录中的真实 PDF 挂载到当前 storage/uploads 目录，供在线下载与全文溯源。"""
    src = REPO_PAPER_DIR / pdf_filename
    if not src.is_file():
        return None
    settings.ensure_dirs()
    dst = settings.upload_dir / f"real_paper_{seq:02d}.pdf"
    if not dst.exists() or dst.stat().st_size != src.stat().st_size:
        try:
            if dst.exists():
                dst.unlink()
            # 同盘符优先硬链接（零额外磁盘占用、毫秒级完成），跨盘符自动回退复制
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)
    return str(dst.relative_to(settings.storage_dir))


def seed_initial_data(db: Session) -> bool:
    """幂等写入真实论文库与演示账号；若数据库已有用户则跳过。"""
    if db.query(User).count() > 0:
        return False

    if not MANIFEST_PATH.is_file():
        raise FileNotFoundError(
            f"未找到真实论文清单 {MANIFEST_PATH}，请先运行 litreview/scripts/build_real_corpus.py"
        )

    manifest: list[dict] = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    # 1. 团队（严格用于笔记与综述隔离）
    teams = [
        Team(
            name="智慧城轨与时空算法组",
            code="ITS-LAB",
            invite_code="ITS-2026",
            description="聚焦城市轨道交通客流时空预测、牵引能耗仿真与突发中断应急调度研究",
            leader_name="张明远",
        ),
        Team(
            name="科研智能体与文献综述组",
            code="AI4SCI",
            invite_code="AI4SCI-2026",
            description="聚焦大模型推理、RAG/GraphRAG 检索增强与自进化 AI Scientist 综述生成",
            leader_name="陈思琪",
        ),
        Team(
            name="城轨运维与运营管理组",
            code="RAIL-OM",
            invite_code="RAIL-2026",
            description="聚焦城轨弓网/LTE-M/工程车智能运维、设备老化管理与乘客服务治理",
            leader_name="林致远",
        ),
    ]
    db.add_all(teams)
    db.flush()
    team_map = {t.code: t for t in teams}

    # 2. 用户（3 类角色严格权限隔离 + 跨团队隔离演示账号）
    # 文献管理员独立于各研发团队（team_id=None），不涉入团队私有笔记与综述工作台
    users = [
        User(
            username="admin",
            password_hash=hash_password("admin123"),
            full_name="王静（文献管理员）",
            role=ROLE_LIBRARIAN,
            team_id=None,
        ),
        User(
            username="lead_its",
            password_hash=hash_password("123456"),
            full_name="张明远（团队负责人）",
            role=ROLE_TEAM_LEAD,
            team_id=team_map["ITS-LAB"].id,
        ),
        User(
            username="dev_its",
            password_hash=hash_password("123456"),
            full_name="李浩然（研发人员）",
            role=ROLE_RESEARCHER,
            team_id=team_map["ITS-LAB"].id,
        ),
        User(
            username="dev_its2",
            password_hash=hash_password("123456"),
            full_name="周明轩（同组研发）",
            role=ROLE_RESEARCHER,
            team_id=team_map["ITS-LAB"].id,
        ),
        User(
            username="dev_ai",
            password_hash=hash_password("123456"),
            full_name="陈思琪（AI4SCI研发）",
            role=ROLE_RESEARCHER,
            team_id=team_map["AI4SCI"].id,
        ),
    ]
    db.add_all(users)
    db.flush()
    user_map = {u.username: u for u in users}

    # 3. 6 大真实研究主题（覆盖 9 篇 CNKI 城轨论文 + 16 篇 arXiv 论文）
    topics = [
        Topic(
            name="城轨客流与时空交通预测",
            code="ITS-PRED",
            keywords=["城市轨道交通", "客流预测", "METR-LA", "PEMS-BAY", "Shanghai Metro", "多图时空注意力"],
            description="基于路网与轨道站点拓扑、OD 客流关系的多时段流量与进出站客流预测",
        ),
        Topic(
            name="图神经网络与时空注意力",
            code="GNN-ARCH",
            keywords=["GAT", "DCRNN", "STGCN", "Graph WaveNet", "GMAN", "AGCRN", "PVCGN", "图神经网络"],
            description="图注意力、扩散卷积、自适应邻接矩阵与物理-虚拟多图协同架构",
        ),
        Topic(
            name="城轨智能运维与设备健康",
            code="URT-OM",
            keywords=["老化预测", "LTE-M", "弓网磨耗", "隧道湿度", "ZER7电力工程车", "智能运维"],
            description="面向城轨通信信号、弓网供电、特种工程车与元器件老化的监测诊断与智能运维",
        ),
        Topic(
            name="城轨牵引能耗与应急调度",
            code="URT-OPS",
            keywords=["牵引网", "多域耦合仿真", "再生制动", "乘务排班", "时刻表重调度", "强化学习"],
            description="多列车协同牵引供电稳定性、再生制动节能控制、突发中断时刻表与乘务排班调整",
        ),
        Topic(
            name="城轨服务质量与人才治理",
            code="URT-GOV",
            keywords=["乘客满意度", "云模型", "IPA分析", "人才队伍建设", "新八级工", "服务质量"],
            description="城市轨道交通乘客服务质量量化评价与高技能运营人才梯队建设治理",
        ),
        Topic(
            name="大模型推理与科研智能体",
            code="AI-RAG",
            keywords=["Transformer", "RAG", "GraphRAG", "DeepSeek-R1", "AI Scientist", "EvoScientist"],
            description="大语言模型强化学习推理、检索增强知识图谱综述与多智能体自动化科研系统",
        ),
    ]
    db.add_all(topics)
    db.flush()
    topic_map = {t.code: t for t in topics}

    # 4. 从真实论文清单去重构建作者台账
    author_map: dict[str, Author] = {}
    for rec in manifest:
        for au in rec["authors"]:
            name = au["name"].strip()
            if name not in author_map:
                obj = Author(
                    name=name,
                    affiliation=au.get("affiliation", ""),
                    research_areas=au.get("research_areas", ""),
                )
                db.add(obj)
                author_map[name] = obj
    db.flush()

    # 5. 导入全部 25 篇真实 PDF 论文（真实全文、真实页数、可点击下载真实 PDF）
    now = datetime.now(timezone.utc)
    lit_by_key: dict[str, Literature] = {}
    lit_objs: list[Literature] = []

    for rec in manifest:
        seq = int(rec["seq"])
        is_demo_overdue = bool(rec.get("demo_overdue", False))
        pdf_rel = _stage_real_pdf(rec["pdf_filename"], seq)
        methods = list(rec.get("methods") or [])
        datasets = list(rec.get("datasets") or [])
        keywords = list(dict.fromkeys(methods + datasets))

        lit = Literature(
            title=rec["title"],
            normalized_title=normalize_title(rec["title"]),
            doi=normalize_doi(rec.get("doi")),
            abstract=rec["abstract"],
            full_text=rec["full_text"],
            year=int(rec["year"]),
            venue=rec["venue"],
            methods=methods,
            datasets=datasets,
            keywords=keywords,
            pdf_path=pdf_rel,
            page_count=int(rec["page_count"]),
            workflow_status="pending_tagging" if is_demo_overdue else "indexed",
            index_status="indexed",
            tag_due_at=(now - timedelta(days=2)) if is_demo_overdue else (now + timedelta(days=7)),
            is_overdue=is_demo_overdue,
            status="active",
            team_id=team_map.get(rec.get("team_code", "ITS-LAB"), team_map["ITS-LAB"]).id,
            uploaded_by=user_map["admin"].id,
        )
        lit.authors = [author_map[au["name"].strip()] for au in rec["authors"] if au["name"].strip() in author_map]
        lit.topics = [topic_map[c] for c in rec["topic_codes"] if c in topic_map]
        db.add(lit)
        lit_objs.append(lit)
        lit_by_key[rec["key"]] = lit

    db.flush()

    # 6. 26 条原文可核验的真实引文边（每条均核对自对应 PDF 原文正文与精确页码）
    edge_specs = [
        ("gat_2018", "transformer_2017", "builds_on", 2, "GAT 正文第 2 页引用 Vaswani et al. (2017)，将自注意力机制迁移至非欧几里得图邻居动态权重聚合。"),
        ("stgcn_2018", "dcrnn_2018", "compares", 5, "STGCN 在第 5 页实验基准中对比 Li et al. (2018) Graph Convolutional GRU（DCRNN），以纯卷积时空块加速训练。"),
        ("graph_wavenet_2019", "dcrnn_2018", "extends", 1, "Graph WaveNet 在第 1–2 页指出 DCRNN (Li et al., 2018b) 依赖预定义固定图矩阵，提出自适应依赖矩阵挖掘隐含空间关联。"),
        ("graph_wavenet_2019", "stgcn_2018", "compares", 1, "Graph WaveNet 在第 1、5 页对比 STGCN (Yu et al., 2018)，引入堆叠空洞因果卷积捕获更长时序感受野。"),
        ("graph_wavenet_2019", "gat_2018", "builds_on", 2, "Graph WaveNet 在第 2 页评述 Velickovic et al. (2017) GAT 利用注意力机制动态更新节点邻居权重。"),
        ("gman_2020", "transformer_2017", "builds_on", 2, "GMAN 在第 2 页引用 Vaswani et al. (2017) 多头注意力机制，构建时空编码器-解码器与变换注意力层。"),
        ("gman_2020", "gat_2018", "builds_on", 8, "GMAN 引用 Veličković et al. (2018) Graph Attention Networks 启发动态路网空间相关性建模。"),
        ("gman_2020", "dcrnn_2018", "compares", 6, "GMAN 在第 6 页与 DCRNN 对比 15/30/60 分钟交通预测误差，通过变换注意力缓解长时域误差传播。"),
        ("gman_2020", "stgcn_2018", "compares", 6, "GMAN 在第 6 页主实验表中以 STGCN 作为时空图卷积基线开展横向评估。"),
        ("gman_2020", "graph_wavenet_2019", "compares", 6, "GMAN 在第 6 页直接对比 Graph WaveNet 的 1 小时前瞻预测 MAE/RMSE/MAPE。"),
        ("agcrn_2020", "dcrnn_2018", "extends", 3, "AGCRN 在第 3 页指出 DCRNN [2] 在路网节点间共享参数，提出节点自适应参数学习（NAPL）捕捉细粒度节点特征。"),
        ("agcrn_2020", "stgcn_2018", "compares", 3, "AGCRN 在第 3、6–8 页对比 STGCN，验证在无预定义邻接矩阵条件下仍具显著预测优势。"),
        ("agcrn_2020", "graph_wavenet_2019", "extends", 3, "AGCRN 在第 3 页沿 Graph WaveNet [5] 演进路线提出数据自适应图生成模块（DAGG）。"),
        ("agcrn_2020", "gman_2020", "compares", 3, "AGCRN 在第 3 页梳理 GMAN [12] 时空注意力融合机制并对比参数复杂度。"),
        ("agcrn_2020", "gat_2018", "builds_on", 11, "AGCRN 在参考文献中引用 Veličković et al. (2017) GAT 作为图表示学习基础方法。"),
        ("pvcgn_2020", "gat_2018", "builds_on", 2, "PVCGN 在第 2 页评述图注意力网络（GAT）针对不同邻接站点赋予差异化权重的核心思想。"),
        ("pvcgn_2020", "dcrnn_2018", "compares", 8, "PVCGN 在第 8 页上海与杭州地铁客流预测基准表上将 DCRNN 作为核心时空基线对比。"),
        ("pvcgn_2020", "stgcn_2018", "compares", 8, "PVCGN 在第 8 页对比 STGCN 在 15/30/45/60 分钟地铁进出站及 OD 客流预测中的 RMSE/MAE 表现。"),
        ("pvcgn_2020", "graph_wavenet_2019", "compares", 8, "PVCGN 在第 8、14 页与 Graph WaveNet 对比，验证物理图+相似度图+相关性图协同建模对地铁客流的增益。"),
        ("pvcgn_2020", "gman_2020", "compares", 14, "PVCGN 在第 14 页参考文献 [34] 引用 GMAN (AAAI 2020) 讨论图多注意力交通预测框架。"),
        ("he_ruobing_2026", "gat_2018", "extends", 2, "何若冰等（2026）在第 2 页明确指出传统图注意力网络（GAT）仅关注单一静态图结构，进而提出融合站点邻接图与客流 OD 图的多图时空注意力网络。"),
        ("rag_2020", "transformer_2017", "builds_on", 15, "RAG 在第 15 页引用 Vaswani et al. (2017) Transformer，将预训练 seq2seq 参数记忆与非参数稠密向量检索结合。"),
        ("graphrag_2024", "rag_2020", "extends", 1, "GraphRAG 在第 1 页引言直接引用 Lewis et al. (2020) RAG，指出传统向量 RAG 难以回答跨全库全局综述问题并提出社区分层摘要。"),
        ("ai_scientist_2024", "transformer_2017", "builds_on", 15, "The AI Scientist 在第 15 页实验模板中直接基于 Vaswani et al. (2017) Transformer 构建自动研究与评测流程。"),
        ("evoscientist_2026", "ai_scientist_2024", "extends", 2, "EvoScientist 在第 2 页引用 The AI Scientist [25]，针对其静态流水线无法跨轮进化的缺陷引入 Ideation/Experimentation 持久化记忆。"),
        ("wang_yixian_2026", "deepseek_r1_2025", "compares", 5, "王一先等（2026）在第 1、5 页对 DeepSeek-R1-32B、Qwen2.5-32B 等国产大模型开展设备老化风险预测对比实验，DeepSeek-R1 在智能手机老化预测取得 AUC=0.7360。"),
    ]
    for citing_k, cited_k, rel, page, snippet in edge_specs:
        db.add(
            Citation(
                citing_literature_id=lit_by_key[citing_k].id,
                cited_literature_id=lit_by_key[cited_k].id,
                relation_type=rel,
                context_snippet=snippet,
                page_number=page,
                source_type="seed",
                created_by=user_map["admin"].id,
            )
        )

    # 7. 团队笔记与综述线索（全部锚定真实 PDF 文献与真实页码，演示 ITS-LAB 与 AI4SCI 严格团队隔离）
    notes = [
        Note(
            title="城市轨道交通客流时空图预测演进综述线索（2018–2026）",
            content="从道路路网基准 DCRNN(2018) 与 Graph WaveNet(2019) 出发，到专门面向上海/杭州地铁物理-虚拟多图协同的 PVCGN(2020)，再到 2026 年融合动态模式分解（DMD）与站点邻接图/OD 双图注意力的城轨流量预测方法（何若冰等），技术演进主线清晰指向“静态拓扑 → 自适应图 → 物理与 OD 语义多图注意力融合”。",
            literature_id=lit_by_key["he_ruobing_2026"].id,
            team_id=team_map["ITS-LAB"].id,
            author_user_id=user_map["dev_its"].id,
            note_type="review_clue",
            workflow_status="approved",
            reviewed_by=user_map["lead_its"].id,
            review_comment="全部锚点均对应真实 PDF 原文页码，演进主线清晰，批准纳入团队综述库。",
            evidence_anchors=[
                {"literature_id": lit_by_key["dcrnn_2018"].id, "title": lit_by_key["dcrnn_2018"].title, "year": 2018, "doi": lit_by_key["dcrnn_2018"].doi, "page": 1, "quote": "将交通流建模为有向图双向随机游走扩散过程，在 METR-LA 与 PEMS-BAY 上建立基准。"},
                {"literature_id": lit_by_key["pvcgn_2020"].id, "title": lit_by_key["pvcgn_2020"].title, "year": 2020, "doi": lit_by_key["pvcgn_2020"].doi, "page": 1, "quote": "在上海与杭州地铁构建物理图、相似度图与相关性图协同预测站点与 OD 客流。"},
                {"literature_id": lit_by_key["he_ruobing_2026"].id, "title": lit_by_key["he_ruobing_2026"].title, "year": 2026, "doi": lit_by_key["he_ruobing_2026"].doi, "page": 2, "quote": "针对传统 GAT 单一静态图局限，融合站点邻接图与客流 OD 图并实现长短期注意力融合，NRMSE<5%。"},
            ],
        ),
        Note(
            title="城轨牵引网能耗仿真与突发中断调度对比备忘（ITS-LAB 内部）",
            content="对比青岛地铁 2 号线多域耦合牵引网仿真（谯殿举等，2026）、厦门地铁 1 号线 PPO 强化学习再生制动节能重调度（Xie et al., 2023）、北京地铁 9 号线中断时刻表与应急车协同（Wang et al., 2022）及 298 区段改进蚁群乘务排班调整（程江波等，2026）：物理仿真刻画电压波动边界，MILP/改进蚁群解决大规模离散排班约束，RL 则擅长在线动态吸收再生制动能量。",
            literature_id=lit_by_key["qiao_dianju_2026"].id,
            team_id=team_map["ITS-LAB"].id,
            author_user_id=user_map["lead_its"].id,
            note_type="method_comparison",
            workflow_status="approved",
            reviewed_by=user_map["lead_its"].id,
            review_comment="团队负责人直接定稿发布，面向本团队全员共享。",
            evidence_anchors=[
                {"literature_id": lit_by_key["qiao_dianju_2026"].id, "title": lit_by_key["qiao_dianju_2026"].title, "year": 2026, "doi": lit_by_key["qiao_dianju_2026"].doi, "page": 1, "quote": "Simscape 多域耦合模型仿真电压中位数 1677.78 V 与青岛地铁 2 号线实测均值区间吻合。"},
                {"literature_id": lit_by_key["rl_metro_energy_2023"].id, "title": lit_by_key["rl_metro_energy_2023"].title, "year": 2023, "doi": lit_by_key["rl_metro_energy_2023"].doi, "page": 1, "quote": "PPO 重调度降低牵引能耗达 10.9%，提升再生制动能量利用率达 47.9%。"},
                {"literature_id": lit_by_key["cheng_jiangbo_2026"].id, "title": lit_by_key["cheng_jiangbo_2026"].title, "year": 2026, "doi": lit_by_key["cheng_jiangbo_2026"].doi, "page": 2, "quote": "改进蚁群算法 24 秒内求得 298 区段高质量乘务排班调整方案，优于 Gurobi 3600 秒超时表现。"},
            ],
        ),
        Note(
            title="城轨智能运维一线工程案例研读笔记",
            content="梳理 2026 年四篇城轨运维实证论文：深圳地铁 5 号线隧道含湿量低于 5.0 g/kg 时弓网碳滑板磨耗骤增 46.7 倍（于峰伟等）；卡斯柯 LTE-M 综合网管实现 TAU 无线指标与列车公里标时空对齐秒级根因定位（何绪兰）；南京地铁 ZER7 双动力工程车解决隧道尾气排放痛点（吴昊）；中车浦镇结合 DeepSeek-R1-32B 探索元器件老化预测（王一先等）。",
            literature_id=lit_by_key["wang_yixian_2026"].id,
            team_id=team_map["ITS-LAB"].id,
            author_user_id=user_map["dev_its"].id,
            note_type="reading_note",
            workflow_status="submitted",
            review_comment="已完成四篇运维论文梳理，提交团队负责人审核是否纳入团队共享库。",
            evidence_anchors=[
                {"literature_id": lit_by_key["yu_fengwei_2026"].id, "title": lit_by_key["yu_fengwei_2026"].title, "year": 2026, "doi": lit_by_key["yu_fengwei_2026"].doi, "page": 1, "quote": "含湿量低于 5.0 g/kg 时碳滑板磨耗率峰值可达正常值的 46.7 倍，单侧喷雾量不低于 4.02 L/(km·min)。"},
                {"literature_id": lit_by_key["he_xulan_2026"].id, "title": lit_by_key["he_xulan_2026"].title, "year": 2026, "doi": lit_by_key["he_xulan_2026"].doi, "page": 2, "quote": "基于车载 TAU 秒级 RSRP/SINR 与公里标时空对齐实现无线覆盖盲区与瞬态劣化根因定位。"},
            ],
        ),
        Note(
            title="AI4SCI 团队机密：从 RAG/GraphRAG 到 EvoScientist 的综述架构演进",
            content="（仅 AI4SCI 团队可见）从 RAG(2020) 稠密段落检索、GraphRAG(2024) 实体社区全局摘要，到 The AI Scientist(2024) 端到端自动科研与 EvoScientist(2026) 持久化 Ideation/Experimentation 演化记忆，下一阶段重点验证将 GraphRAG 社区摘要注入 EvoScientist 文献综述节点后的证据召回率。",
            literature_id=lit_by_key["evoscientist_2026"].id,
            team_id=team_map["AI4SCI"].id,
            author_user_id=user_map["dev_ai"].id,
            note_type="review_clue",
            workflow_status="approved",
            evidence_anchors=[
                {"literature_id": lit_by_key["graphrag_2024"].id, "title": lit_by_key["graphrag_2024"].title, "year": 2024, "doi": lit_by_key["graphrag_2024"].doi, "page": 1, "quote": "GraphRAG 通过实体图谱与分层社区摘要克服传统向量 RAG 的全局综述瓶颈。"},
                {"literature_id": lit_by_key["evoscientist_2026"].id, "title": lit_by_key["evoscientist_2026"].title, "year": 2026, "doi": lit_by_key["evoscientist_2026"].doi, "page": 2, "quote": "通过 RA/EA/EMA 三智能体与持久化记忆实现科研策略跨轮自进化。"},
            ],
        ),
        Note(
            title="AI4SCI 团队内部：DeepSeek-R1 推理能力在垂直工程评测中的迁移观察",
            content="（仅 AI4SCI 团队可见）结合 DeepSeek-R1(2025) 纯强化学习 GRPO 推理范式与王一先等(2026) 在城轨元器件老化预测中的实测对比（DeepSeek-R1-32B AUC=0.7360 vs Qwen2.5-32B AUC=0.8580），不同工业子任务对推理链与领域先验的敏感度存在显著差异，后续综述应补充垂直场景消融证据。",
            literature_id=lit_by_key["deepseek_r1_2025"].id,
            team_id=team_map["AI4SCI"].id,
            author_user_id=user_map["dev_ai"].id,
            note_type="reading_note",
            workflow_status="draft",
            evidence_anchors=[
                {"literature_id": lit_by_key["deepseek_r1_2025"].id, "title": lit_by_key["deepseek_r1_2025"].title, "year": 2025, "doi": lit_by_key["deepseek_r1_2025"].doi, "page": 1, "quote": "通过纯强化学习激发出自我反思、验证与长思维链等涌现推理模式。"},
                {"literature_id": lit_by_key["wang_yixian_2026"].id, "title": lit_by_key["wang_yixian_2026"].title, "year": 2026, "doi": lit_by_key["wang_yixian_2026"].doi, "page": 5, "quote": "针对智能手机与二极管老化案例对三款国产大模型开展 ROC/AUC 实证评估。"},
            ],
        ),
    ]
    db.add_all(notes)

    # 8. 超期提醒与流转记录（锚定真实论文）
    overdue_lit = lit_by_key["zhu_hongguo_2026"]
    db.add(
        Reminder(
            user_id=user_map["admin"].id,
            team_id=None,
            entity_type="literature",
            entity_id=overdue_lit.id,
            reminder_type="overdue_tagging",
            message=f"文献《{overdue_lit.title[:36]}》标引已超期，请及时完成主题/方法/数据集审核标引。",
        )
    )
    db.add(
        WorkflowTransition(
            entity_type="literature",
            entity_id=lit_by_key["he_ruobing_2026"].id,
            from_status="pending_tagging",
            to_status="indexed",
            action="approve",
            operator_id=user_map["admin"].id,
            operator_name=user_map["admin"].full_name,
            comment="从 paper/ 目录导入真实 PDF 原文并完成 Whoosh 全文索引构建。",
        )
    )

    db.commit()

    # 9. 初始化 Whoosh 全文索引
    loaded = (
        db.query(Literature)
        .options(joinedload(Literature.authors), joinedload(Literature.topics))
        .filter(Literature.status == "active")
        .all()
    )
    index_documents_batch([serialize_literature_for_index(lit) for lit in loaded])
    return True
