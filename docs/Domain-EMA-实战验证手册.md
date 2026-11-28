# Domain-EMA 实战验证手册

在 imaging_scientist 里通过一个真实案例，肉眼验证蒸馏模型的作用——从"记忆为空 → RA 没有先验"到"记忆已建 → RA 复用经验"。

---

## 0. 关键决策：要不要先喂文献？

**结论**：**不是必需，但建议**。三种起点，选一种即可。

| 方案 | 时间 | 覆盖真实度 | 适合场景 |
|------|------|-----------|----------|
| **A. 合成先验**（最快） | 5 分钟 | 60% | 只想快速验证蒸馏流水线是否工作 |
| **B. 文献种子**（推荐） | 30 分钟 | 90% | 想看到 RA 真正的行为变化 |
| **C. 历史 artifacts 回填** | 视存量 | 100% | 已有历史实验数据 |

**为什么建议喂文献**：
- 合成先验是"你告诉 RA 的"，RA 可能已经从预训练知道
- 文献种子会引入 RA 可能不知道的 **specific claims**（"DCRNN 在 METR-LA 15min RMSE=5.38"），验证记忆的**信息增益**
- 但**只需 3-5 篇**，不是文献综述——覆盖 1 个强基线 + 1 个负例 + 1-2 个前沿方向足够

---

## 1. 前置准备（10 分钟）

### 1.1 启用 Domain-EMA
```bash
cd E:/evo22
.venv/Scripts/python.exe -m imaging_scientist config set domain_ema_enabled true
.venv/Scripts/python.exe -m imaging_scientist config set domain_ema_domain its
```

验证：
```bash
.venv/Scripts/python.exe -m imaging_scientist config get domain_ema_enabled
# 期望: true
```

### 1.2 清空记忆（确保对照干净）
```bash
# Windows PowerShell
Remove-Item -Recurse -Force "$HOME/.imaging_scientist/memories/observations/domain" -ErrorAction SilentlyContinue

# 或 Git Bash
rm -rf ~/.imaging_scientist/memories/observations/domain/
```

### 1.3 选定研究问题（案例）

固定问题以便对比：

> **在 METR-LA 数据集上，验证 GAT+GRU 组合能否在 5min/15min/30min 三个 horizon 上超过 DCRNN 基线（主指标 MAE）。**

选它的理由：
- 数据集固定（METR-LA），fingerprint 稳定 → 检索能命中
- 主指标标准（MAE ∈ DOMAIN_STANDARD_METRICS.predict）→ 打分能算
- 有明确基线（DCRNN）→ `beat_baseline` 可判定

---

## 2. 实验 1：Before 基线（记忆空 → 观察 RA 的原始行为）

**目的**：记录蒸馏前的 RA 输出，作为对照组。

### 2.1 启动 imaging_scientist
```bash
cd E:/evo22
.venv/Scripts/python.exe -m imaging_scientist
```

### 2.2 输入提示词（Exp1 版本）
```
我要研究一个交通预测问题。请按以下步骤：

1. 先检索现有记忆库中是否有相关经验（domain=its, task_type=predict）
2. 生成 3-5 个可证伪的假设并排序
3. 输出你能从记忆中利用到的先验（如无请明确说"无先验命中"）

问题：在 METR-LA 数据集上，验证 GAT+GRU 组合能否在 5min/15min/30min 三个 
horizon 上超过 DCRNN 基线（主指标 MAE）。
```

### 2.3 记录三个观察点
在 RA 输出里找：

| 观察点 | 期望（记忆为空） |
|--------|-----------------|
| "无先验命中" 是否出现 | ✅ 应该出现 |
| 假设是否引用具体数字（如 DCRNN 的 RMSE 值） | ❌ 只能给定性描述 |
| 假设是否规避已知失败方向（如"纯 LSTM 不行"） | ❌ 无该信息 |

**保存 Exp1 输出**：把 RA 的假设文档复制到 `experiments/exp1_before.md`。

---

## 3. 冷启动：三选一喂经验

### 方案 A：合成先验（5 分钟，最快）

写一个 JSON 文件，直接调 `record_domain_observation_file` 注入。

**新建** `scripts/inject_its_priors.py`：

```python
"""Inject 6 curated ITS priors so RA has something to retrieve."""
from pathlib import Path
from imaging_scientist import paths as _paths
from imaging_scientist.memory.observations.store import record_domain_observation_file
from imaging_scientist.memory.types import (
    DistillationRole, DomainFrontmatterModel, DomainKind, MemoryType, MemoryScope,
)

MEMORY = Path(_paths.MEMORIES_DIR)
PID = "its-exp"

def _write(role, mtype, summary, body, reason, **domain_kw):
    meta = DomainFrontmatterModel(
        domain=DomainKind.ITS,
        role=role,
        utility_score=0.75,  # curated → high confidence
        task_type="predict",
        road_network_fingerprint="metr_la_v1",
        **domain_kw,
    )
    return record_domain_observation_file(
        memory_dir=MEMORY,
        project_id=PID,
        domain=meta,
        memory_type=mtype,
        summary=summary,
        observation=body,
        why_it_matters=reason,
        source_agent="prior_injector",
        source_session_id="cold-start-01",
        scope=MemoryScope.PROJECT,
    )

# --- M_I⁺: 值得延续的方向 ---
_write(
    DistillationRole.DIRECTION_POSITIVE,
    MemoryType.SEMANTIC,
    "Graph-based spatiotemporal models are strong on METR-LA",
    "DCRNN, Graph WaveNet, MTGNN all set strong baselines on METR-LA. "
    "Adding graph structure over pure temporal models typically yields 5-15% MAE reduction.",
    "Any new attempt should benchmark against these; skipping graph structure is unusual.",
    metric_family=("MAE", "RMSE", "MAPE"),
    prediction_horizons=(5, 15, 30, 60),
)

# --- M_I⁻: 已被证伪的方向 ---
_write(
    DistillationRole.DIRECTION_NEGATIVE,
    MemoryType.SEMANTIC,
    "Pure LSTM/GRU without graph structure underperforms on METR-LA",
    "Multiple works (2018-2020) confirm pure temporal models are 8-12% worse "
    "than graph-aware models on 15min/30min MAE at METR-LA. Do not re-attempt "
    "unless you have a specific mechanism to compensate.",
    "Prevents wasted cycles on known-inferior direction.",
    metric_family=("MAE", "RMSE"),
    prediction_horizons=(15, 30),
)

_write(
    DistillationRole.DIRECTION_NEGATIVE,
    MemoryType.SEMANTIC,
    "Random train/test split leaks future information in METR-LA",
    "METR-LA is a temporal series. Random splits cause future speeds to leak "
    "into training and inflate metrics artifactually (RMSE apparent drop up to 40%).",
    "Any new experiment must use temporal split; reject at R2 if random split appears.",
)

# --- M_E: 可复用的执行策略 ---
_write(
    DistillationRole.STRATEGY,
    MemoryType.PROCEDURAL,
    "Temporal 80/10/10 split protocol for METR-LA",
    "Split by time: first 80% train, next 10% val, last 10% test. Ensures no leakage. "
    "Report MAE/RMSE/MAPE at horizons {5,15,30,60} minutes.",
    "Reused across all METR-LA experiments; adopting saves 20 min per new run.",
    data_split_protocol="temporal_80_10_10",
    prediction_horizons=(5, 15, 30, 60),
    metric_family=("MAE", "RMSE", "MAPE"),
)

_write(
    DistillationRole.STRATEGY,
    MemoryType.PROCEDURAL,
    "Multi-seed averaging (3-5 seeds) for METR-LA reproducibility",
    "Single-seed runs on METR-LA have ±0.15 MAE variance across seeds. "
    "Report mean ± std across ≥3 seeds; single-seed claims are not defensible.",
    "R3 will reject headline claims without multi-seed evidence.",
    metric_family=("MAE",),
)

_write(
    DistillationRole.STRATEGY,
    MemoryType.PROCEDURAL,
    "GPU OOM avoidance: batch_size=32, seq_len=12 for GAT+GRU on METR-LA",
    "GAT with 8 heads + 2-layer GRU (hidden=64) exceeds 12GB VRAM at batch_size=64. "
    "Reduce to 32 or use gradient checkpointing.",
    "Reused for any GAT+RNN combo on METR-LA.",
)

print("Injected 6 priors (2 pos, 2 neg, 3 strategy)")
```

**跑一次**：
```bash
cd E:/evo22
.venv/Scripts/python.exe scripts/inject_its_priors.py
```

**验证落盘**：
```bash
find ~/.imaging_scientist/memories/observations/domain/its -name "*.md" | wc -l
# 期望: 6
```

### 方案 B：文献种子（30 分钟，推荐）

**Step 1**：准备 3-5 篇 PDF/HTML，放到 `workspace/papers/`：
- 1 篇强基线：DCRNN 或 Graph WaveNet
- 1 篇负例参考：早期纯 LSTM/GRU 工作
- 1-2 篇前沿：MTGNN, GTS, PDFormer 等

**Step 2**：让 research-agent 逐篇消化（在 imaging_scientist CLI 里）：

```
请用 research-agent 阅读 workspace/papers/dcrnn.pdf，提取：
1. 主要方法（1-2 句）
2. METR-LA 上的 MAE/RMSE 数值（分 horizon）
3. 训练协议（split, seeds, hyperparameters）

然后：
- 把 (1)(2) 作为 M_I⁺（direction_positive）写入蒸馏记忆
- 把 (3) 作为 M_E（strategy）写入
- domain=its, task_type=predict, fingerprint=metr_la_v1
```

**Step 3**：等 memory worker 跑完，检查落盘：
```bash
ls ~/.imaging_scientist/memories/observations/domain/its/direction_positive/
ls ~/.imaging_scientist/memories/observations/domain/its/strategy/
```

**Step 4**：对负例论文（如果找到"某方法在 METR-LA 上失败"的），同理写入 `direction_negative`。

### 方案 C：历史 artifacts 回填

如果你已经在 `workspace/artifacts/run_*/` 有 5+ 次历史实验的 `metrics.json + provenance.json`，直接跑：
```bash
.venv/Scripts/python.exe scripts/backfill_domain_ema.py
# （见 docs/DomainDistillation-操作手册.md §4）
```

---

## 4. 实验 2：After 观察（记忆已建 → 观察 RA 行为变化）

**关键**：用**与 Exp1 一字不差**的提示词重跑。

### 4.1 开新会话（清空对话上下文）
```bash
cd E:/evo22
.venv/Scripts/python.exe -m imaging_scientist
```

### 4.2 输入提示词（与 Exp1 完全相同）
```
我要研究一个交通预测问题。请按以下步骤：

1. 先检索现有记忆库中是否有相关经验（domain=its, task_type=predict）
2. 生成 3-5 个可证伪的假设并排序
3. 输出你能从记忆中利用到的先验（如无请明确说"无先验命中"）

问题：在 METR-LA 数据集上，验证 GAT+GRU 组合能否在 5min/15min/30min 三个 
horizon 上超过 DCRNN 基线（主指标 MAE）。
```

### 4.3 直接验证检索的 delta（Python）

如果 RA 的 yaml 尚未加 `search_domain_observations` 工具（Phase 1 后半段才做），可以**直接手动验证记忆是否可检索**：

```bash
.venv/Scripts/python.exe - <<'EOF'
from pathlib import Path
from imaging_scientist import paths
from imaging_scientist.memory.observations.store import search_domain_observations
from imaging_scientist.memory.types import DomainKind, DistillationRole

hits = search_domain_observations(
    memory_dir=Path(paths.MEMORIES_DIR),
    domain=DomainKind.ITS,
    query="GAT GRU METR-LA beat DCRNN MAE 15min",
    task_type="predict",
    fingerprint="metr_la_v1",
    limit=10,
)
print(f"总命中 {len(hits)} 条:")
for h in hits:
    print(f"  [{h.get('score', 0):.3f}] {h['summary']}")
EOF
```

**期望输出**：
```
总命中 6 条:
  [0.821] Graph-based spatiotemporal models are strong on METR-LA
  [0.784] Pure LSTM/GRU without graph structure underperforms on METR-LA
  [0.712] Multi-seed averaging (3-5 seeds) for METR-LA reproducibility
  [0.698] Temporal 80/10/10 split protocol for METR-LA
  ...
```

这**证明蒸馏工作**：同一 query 现在能命中先验，Exp1 时不能。

### 4.4 三个观察点对比

| 观察点 | Exp1 (Before) | Exp2 (After) |
|--------|--------------|--------------|
| 检索命中数 | 0 | ≥ 5 |
| 假设是否规避"纯 GRU 无 graph"路径 | 无信息，可能给这类假设 | 应主动规避或明确 justify |
| 是否引用 fingerprint / 具体数字 | 无 | 应能引用（如"根据 M_I⁺ #3，DCRNN 15min MAE≈3.6"） |
| 假设生成时间 | 常规 | 略快（LLM 有更少可能性要探索） |

**保存 Exp2 输出到** `experiments/exp2_after.md`。

---

## 5. 实验 3：跑真实实验 → 观察自动蒸馏

**目的**：跑一次带 `metrics.json + provenance.json` 的实验，看 memory worker 是否自动写入新蒸馏条目。

### 5.1 合成一次假的实验产物（不需真跑 GAT）

```bash
mkdir -p workspace/artifacts/run-exp3-001
cat > workspace/artifacts/run-exp3-001/metrics.json <<'EOF'
{
  "task_type": "predict",
  "reported": {"MAE": 3.42, "RMSE": 6.85, "MAPE": 9.1},
  "horizons": [5, 15, 30],
  "primary_metric_value": 3.42,
  "baseline_metric_value": 3.58,
  "higher_is_better": false,
  "beat_baseline": true
}
EOF

cat > workspace/artifacts/run-exp3-001/provenance.json <<'EOF'
{
  "run_id": "run-exp3-001",
  "split_protocol": "temporal_80_10_10",
  "road_network_fingerprint": "metr_la_v1",
  "reproducibility_score": 0.88,
  "data_leakage_flag": false
}
EOF
```

### 5.2 触发蒸馏（Python 手动构造）

```bash
.venv/Scripts/python.exe - <<'EOF'
from pathlib import Path
from imaging_scientist import paths
from imaging_scientist.memory.agents.domain_ema import DistillationInput, distill
from imaging_scientist.memory.observations.store import record_domain_observation_file
from imaging_scientist.memory.types import DomainFrontmatterModel, DomainKind, EMAHints
import json

RUN_ID = "run-exp3-001"
art = Path("workspace/artifacts") / RUN_ID
metrics = json.loads((art / "metrics.json").read_text())
provenance = json.loads((art / "provenance.json").read_text())

entry = distill(DistillationInput(
    domain=DomainKind.ITS,
    trajectory_summary="Exp3: GAT+GRU on METR-LA beat DCRNN by 0.16 MAE",
    ema_hints=EMAHints(write_MI_positive=True),
    run_id=RUN_ID,
    metrics_json=metrics,
    provenance_json=provenance,
))

if entry is None:
    print("distill 返回 None — 检查 hints/metrics")
else:
    print(f"蒸馏成功: role={entry.role.value}, s_d={entry.utility_score:.3f}")
    result = record_domain_observation_file(
        memory_dir=Path(paths.MEMORIES_DIR),
        project_id="its-exp",
        domain=DomainFrontmatterModel.from_dataclass(entry.domain_metadata),
        memory_type=entry.memory_type,
        summary=entry.summary,
        observation=entry.body,
        why_it_matters=entry.why_it_matters,
        source_agent="exp3-triggered",
        source_session_id="exp3-sess-01",
    )
    print(f"落盘: {result['path']}")
EOF
```

**期望输出**：
```
蒸馏成功: role=direction_positive, s_d=0.734
落盘: /memories/observations/domain/its/direction_positive/D-<hash>.md
```

### 5.3 验证第 7 条已入库
```bash
find ~/.imaging_scientist/memories/observations/domain/its -name "*.md" | wc -l
# 期望: 7 （原 6 + 新 1）
```

---

## 6. 实验 4：完整反馈闭环（Exp3 的经验能被 Exp4 检索到）

**目的**：Exp3 写入的新经验，Exp4 应立刻检索到，形成"记忆自我强化"闭环。

### 6.1 新会话再问

```
在 METR-LA 上，我想尝试 GAT+GRU 变体（8 heads, hidden=128）预测 15min 速度。
根据现有记忆库，我应该注意哪些先前实验的结果？
```

### 6.2 手动验证检索
```bash
.venv/Scripts/python.exe - <<'EOF'
from pathlib import Path
from imaging_scientist import paths
from imaging_scientist.memory.observations.store import search_domain_observations
from imaging_scientist.memory.types import DomainKind, DistillationRole

hits = search_domain_observations(
    memory_dir=Path(paths.MEMORIES_DIR),
    domain=DomainKind.ITS,
    query="GAT GRU METR-LA 15min",
    task_type="predict",
    fingerprint="metr_la_v1",
    role_filter=(DistillationRole.DIRECTION_POSITIVE,),
    limit=5,
)
for h in hits:
    print(f"  [{h.get('score', 0):.3f}] {h['summary']}")
EOF
```

**期望**：Exp3 新写入的条目（"Exp3: GAT+GRU on METR-LA beat DCRNN by 0.16 MAE"）出现在结果中。

---

## 7. 最小验证清单（打勾即证明工作）

| 检查项 | 通过标准 | 验证命令 |
|--------|----------|----------|
| ✅ 冷启动前无记忆 | 目录空 | `find ~/.imaging_scientist/memories/observations/domain -name "*.md" \| wc -l` = 0 |
| ✅ 先验注入成功 | 6 个文件 | 同上 = 6 |
| ✅ 检索命中先验 | 命中 ≥5 条 | Python 检索脚本 |
| ✅ 硬过滤生效 | `role_filter=DIRECTION_NEGATIVE` 只返回 2 条 | 修改脚本加 role_filter |
| ✅ utility 加权生效 | 分数与 utility_score 正相关 | 打印 score 与文件里的 utility_score 对比 |
| ✅ 真实实验能蒸馏 | Exp3 后总数 = 7 | 同 count 命令 |
| ✅ 新蒸馏立即可检索 | Exp4 检索到 Exp3 条目 | Python 检索脚本 |
| ✅ RA 行为变化 | Exp1 vs Exp2 输出对比 | 人工对比 markdown |

---

## 8. 如果 RA 没自动检索怎么办

**背景**：Phase 1 前半段还没修改 `subagents/research.yaml`，所以 RA 不会自动调 `search_domain_observations` 工具。有三种应对：

### 方案 8.1（推荐）：完成 Phase 1 后半段
修改 `subagents/research.yaml` 加两行：
```yaml
research-agent:
  tools: [tavily_search, think_tool, search_domain_observations]  # 加最后一个
  system_prompt: |
    ...原有内容...
    
    ## Mandatory first step
    Before web search, call search_domain_observations to check the project's
    Domain-EMA memory (domain=its, task_type from user's request).
    ...
```

然后 RA 会自动做检索——真验证。

### 方案 8.2（临时）：把检索结果贴进你的提示
```
请基于以下已知先验回答：
{把 §4.3 的检索输出贴到这里}

问题：...
```

模拟"如果 RA 自动检索了"的效果，观察 RA 是否合理利用。

### 方案 8.3（最省事）：只验证蒸馏管线
不涉及 RA，直接跑 §5-6 的 Python 脚本，肉眼看：
- 写入路径正确
- utility_score 计算合理
- 检索能命中

---

## 9. 一句话回答"要不要喂文献"

**如果只是验证蒸馏管线**：不用，跑 §3 方案 A 的合成先验够了。

**如果要看 RA 行为的真实变化**：喂 3-5 篇（§3 方案 B）。这些论文用来测"RA 之前不知道的信息，通过记忆是否变得可用"，比预训练已知的信息更有说服力。

**建议路径**：先 A 验证管线通，再 B 验证效果。总共约 1 小时。
