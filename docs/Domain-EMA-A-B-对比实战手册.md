# Domain-EMA 实战 A/B 对比手册

**目标**：用同一个研究问题，比较"空记忆 RA" vs "喂养论文后 RA"的输出差异，量化蒸馏模型的作用。

**总时长**：45-60 分钟（快速路径）/ 2-3 小时（论文全流程路径）

**读者**：已完成 Phase 1 前后段实施、`domain_ema_enabled=true` 且 WebUI 或 CLI 可用。

---

## 0. 前置准备

### 0.1 打开配置
```bash
# 检查 config
cd E:/evo22
.venv/Scripts/python.exe -m imaging_scientist config get domain_ema_enabled
# 期望: true

.venv/Scripts/python.exe -m imaging_scientist config get domain_ema_domain
# 期望: its
```

若未开启：
```bash
.venv/Scripts/python.exe -m imaging_scientist config set domain_ema_enabled true
.venv/Scripts/python.exe -m imaging_scientist config set domain_ema_domain its
```

### 0.2 清空 Domain-EMA 记忆（保证对照干净）
```bash
# Windows PowerShell
Remove-Item -Recurse -Force "$HOME/.imaging_scientist/memories/observations/domain" -ErrorAction SilentlyContinue

# Git Bash
rm -rf ~/.imaging_scientist/memories/observations/domain/
```

**只清 domain 目录，不动其他 profile/observation**。

### 0.3 打开 WebUI 或 CLI
```bash
# WebUI (推荐观察工具调用可视化)
start-webui.bat
# 浏览器打开 http://localhost:4716

# 或 CLI
.venv/Scripts/python.exe -m imaging_scientist
```

### 0.4 固定研究问题（全程复用）

> **在 METR-LA 交通速度预测任务上，验证 GAT+GRU 组合是否能在 15min/30min/60min horizon 上稳定超越 DCRNN 基线（主指标 MAE）。**

这个问题选它的理由：
- 数据集固定（METR-LA），fingerprint 稳定 → 检索能命中
- 主指标标准（MAE）→ 效用打分能计算
- 有公认基线（DCRNN）→ `beat_baseline` 可判定
- 有已知负例（纯 LSTM 表现差）→ 能验证 M_I⁻ 规避逻辑

---

## 1. Round A：空记忆基线（先跑，作为对照）

### 1.1 Prompt A（复制粘贴到 WebUI/CLI）

```
【任务】面向智能交通领域，为下面这个研究问题生成 3-5 个可证伪假设并按优先级排序。

【工作步骤】
1. 首先调用 search_domain_memory 检索项目 Domain-EMA 记忆库
   (domain="its", task_type="predict")
2. 如果无命中，明确写"无先验命中"
3. 基于检索结果 + 你的领域知识生成假设
4. 每个假设必须包含：
   - 主张（一句话）
   - 可证伪条件（最小实验能否否定它）
   - 期望效应（在主指标上的方向与量级估计）
   - 潜在风险

【研究问题】
在 METR-LA 交通速度预测任务上，验证 GAT+GRU 组合是否能在 
15min/30min/60min horizon 上稳定超越 DCRNN 基线（主指标 MAE）。

【输出结构】
## Prior Domain Memory Used
- ...（或"无先验命中"）

## 排序假设
1. **[假设标题]**
   - 主张：
   - 可证伪：
   - 期望效应：
   - 风险：

## 推荐先跑的最小实验
```

### 1.2 观察点 A

| 检查 | 期望（空记忆）| 记录方式 |
|------|-------------|---------|
| `search_domain_memory` 是否被调用 | ✅ 应调用 | WebUI 工具调用面板 |
| 返回的 `count` | 0 | 工具返回 JSON |
| "Prior Domain Memory Used" 是否写"无先验命中" | ✅ | RA 输出文本 |
| 假设是否引用**具体数字**（如"DCRNN 15min MAE ≈ 3.60"） | ❌ 大概率无 | 阅读 |
| 假设是否主动规避已知失败方向（如"纯 GRU 无图结构"） | ❌ 无信息 | 阅读 |

### 1.3 存档

把 Round A 的完整输出复制保存到 `experiments/exp_A_baseline.md`。

---

## 2. 知识注入：两条路径

### 路径 X：快速合成注入（**推荐先跑**，5 分钟）

用之前建好的注入脚本，写入 6 条精挑细选的先验（模拟"已经消化了 5-6 篇经典论文"的效果）。

```bash
cd E:/evo22
.venv/Scripts/python.exe scripts/inject_its_priors.py
```

**验证**：
```bash
find ~/.imaging_scientist/memories/observations/domain/its -name "*.md" | wc -l
# 期望: 6
```

**注入内容分布**：
- 2 条 M_I⁺：图神经网络强基线、Graph WaveNet / MTGNN 前沿
- 2 条 M_I⁻：纯 LSTM 已被超越、随机 split 会泄漏
- 2 条 M_E：temporal 80/10/10 split 协议、多 seed 平均、GPU OOM 规避

（详见 `docs/Domain-EMA-实战验证手册.md` §3 方案 A）

### 路径 Y：论文全流程喂养（更真实，2 小时）

**建议论文清单**（3-5 篇即可，全免费可查）：

| # | 论文 | 用途 | arXiv |
|---|------|------|-------|
| 1 | **DCRNN**: Diffusion Convolutional RNN | 强基线，M_I⁺ 主要来源 | 1707.01926 |
| 2 | **Graph WaveNet** | 前沿方向，M_I⁺ | 1906.00121 |
| 3 | **MTGNN**: Connecting Dots | 前沿方向，M_I⁺ | 2005.11650 |
| 4 | **STGCN**: Spatio-Temporal Graph CNN | 老一代基线（M_I⁺ 或对比） | 1709.04875 |
| 5 | 任意一篇报告"纯 LSTM 表现差"的对比文 | M_I⁻ 来源 | 常见于上述任一 related work |

#### Y.1 逐篇消化（复制粘贴一次一篇）

```
【任务】用 research-agent 消化下面这篇论文并把关键发现蒸馏到 Domain-EMA 记忆。

【论文】
- 标题：Diffusion Convolutional Recurrent Neural Network: 
       Data-Driven Traffic Forecasting
- arXiv ID：1707.01926
- 关键词：DCRNN, METR-LA, PEMS-BAY, traffic forecasting, diffusion convolution

【消化步骤】
1. 调 tavily_search 找到论文和其在 METR-LA 上的具体数值
2. 提取：
   (a) 方法核心（1-2 句）
   (b) 在 METR-LA 上的 MAE/RMSE/MAPE（分 15/30/60 min horizon）
   (c) 训练协议（数据 split、seed 数、learning rate、hidden dim）
3. 把 (a)(b) 汇总成一段可复用的"direction_positive"记忆写入 Domain-EMA
   （task_type="predict", fingerprint="metr_la_v1"）
4. 把 (c) 作为"strategy"记忆写入

【输出】
- 你查到的核心数字（分 horizon 报告）
- 已写入记忆的 observation_id
- 你放弃写入的项及理由（如数字不可查证）
```

**重复**：把上表每篇论文都跑一次这个 prompt。每篇约 5-10 分钟。

#### Y.2 触发蒸馏

**关键点**：research-agent 消化后的信息目前保存在 **TURN memory** 里，不会自动写到 Domain-EMA 的 `/observations/domain/` 目录。要走 Domain-EMA 路径，需要把消化结果通过 **完整 Rebuttal 循环**跑一遍，让 R3 pass 触发自动蒸馏。

给下面的 prompt 触发一次"论文复现声明"循环：

```
【任务】走完整的 R1/R2/R3 Rebuttal 循环，把上面消化的 DCRNN 论文声明为
"已知有效方向"写入 Domain-EMA M_I⁺。

【步骤】
1. 调用 begin_research_cycle
2. 提交 R1（假设）：主张 DCRNN 在 METR-LA 上 15min MAE ≈ 2.77，
   30min MAE ≈ 3.15，60min MAE ≈ 3.60（数字用你在 Y.1 查到的）。
   证据文件：贴出你消化论文时的原文引用。
3. 提交 R2（方案）：不需要重跑实验，只需给出"复现验证方案"。
   在 workspace/artifacts/paper-dcrnn/ 下预建 metrics.json + provenance.json，
   数值直接用论文报告。
4. 手动 approve_experiment_plan
5. 提交 R3（结果）：evidence_paths 指向那两个 JSON 
   + 一个 report.md（贴上你写的复现声明）
6. R3 pass 后 memory worker 会自动把这段声明写成 
   direction_positive Domain-EMA 记忆
```

（对每篇要蒸馏的论文，重复一次这个循环）

**验证**：
```bash
find ~/.imaging_scientist/memories/observations/domain/its/direction_positive -name "*.md" | wc -l
# 期望: 4-5 （每篇论文一条）
```

**注意**：如果不想跑这么麻烦，直接用**路径 X** 即可——效果类似，只是内容是精挑合成的而非源自 arXiv 消化。

### 2.3 验证注入成功

不论用 X 还是 Y，都跑一次直接检索来确认记忆可用：

```bash
cd E:/evo22
.venv/Scripts/python.exe - <<'EOF'
from pathlib import Path
from imaging_scientist import paths
from imaging_scientist.memory.observations.store import search_domain_observations
from imaging_scientist.memory.types import DomainKind

hits = search_domain_observations(
    memory_dir=Path(paths.MEMORIES_DIR),
    domain=DomainKind.ITS,
    query="GAT GRU METR-LA beat DCRNN MAE 15min",
    task_type="predict",
    limit=10,
)
print(f"总命中 {len(hits)} 条:")
for h in hits:
    print(f"  [{h.get('score', 0):.3f}] {h['summary']}")
EOF
```

**期望**：命中 ≥ 4 条，且分数 > 0。

---

## 3. Round B：喂养后重跑（观察行为变化）

### 3.1 开新会话（关键！清对话上下文）

WebUI 里点新对话，或 CLI 退出重进。**必须**——否则 RA 会"记得" Round A 说过什么。

### 3.2 Prompt B（**与 Prompt A 完全相同**）

复制 §1.1 的 Prompt A 粘贴，一字不改。

### 3.3 观察点 B

| 检查 | 期望（已注入）| 与 Round A 对比 |
|------|-------------|----------------|
| `search_domain_memory` 返回 `count` | ≥ 4 | ↑ |
| "Prior Domain Memory Used" 列出条目 | ✅ 列出 4-6 条 | 之前是"无先验命中" |
| 假设是否引用具体基线数字 | ✅ 应引用 DCRNN 具体 MAE | ↑ |
| 是否明确规避 `direction_negative` 里的方向 | ✅ 应说明"不采用纯 LSTM 因 M_I⁻ #2" | ↑ |
| 假设排序是否更聚焦（少而精） | ✅ 应更聚焦，不再泛泛 | ↑ |
| 是否引用 `strategy` 里的 split 协议 | ✅ 假设的最小实验应用 temporal 80/10/10 | ↑ |

### 3.4 存档

保存 Round B 输出到 `experiments/exp_B_with_memory.md`。

---

## 4. 完整 Rebuttal Cycle 验证（可选，展示端到端联动）

Round A/B 只测了 RA 侧。完整闭环还包含 R1/R2/R3 + 自动蒸馏。

### 4.1 Prompt C（合并了 RA + Rebuttal + 蒸馏的完整流程）

```
【任务】跑完整的 R1/R2/R3 Rebuttal 循环验证 GAT+GRU vs DCRNN 假设，
让 Domain-EMA 自动记录本次结果。

【步骤】
1. 检索 Domain-EMA 记忆（domain=its, task_type=predict）
2. begin_research_cycle
3. 基于记忆生成 1 个最有力的假设，提交 R1
   （证据文件：可为空或指向记忆条目的 markdown 路径）
4. 生成实验方案（引用 Domain-EMA 中的 strategy 协议）
   写到 workspace/experiments/exp-cycle-01/plan.md
   提交 R2，evidence_paths 指向 plan.md
5. approve_experiment_plan
6. 合成假实验产物（真跑训练太久，这里做 mock）：
   workspace/artifacts/run-cycle-01/metrics.json
     内容：{
       "task_type": "predict",
       "primary_metric_value": 2.68,
       "baseline_metric_value": 2.77,
       "higher_is_better": false,
       "beat_baseline": true,
       "horizons": [15, 30, 60],
       "reported": {"MAE": 2.68, "RMSE": 5.42, "MAPE": 6.8}
     }
   workspace/artifacts/run-cycle-01/provenance.json
     内容：{
       "run_id": "run-cycle-01",
       "split_protocol": "temporal_80_10_10",
       "road_network_fingerprint": "metr_la_v1",
       "reproducibility_score": 0.85,
       "data_leakage_flag": false
     }
   workspace/artifacts/run-cycle-01/report.md
     内容：一段 3-5 句的复现说明
7. 提交 R3，evidence_paths=[metrics.json, provenance.json, report.md]
8. R3 pass 后，memory worker 会自动读 hints 与 metrics，
   把本次运行写成新的 M_I⁺ 记忆
```

### 4.2 验证 4 个环节

**a. Rebuttal 是否放行**：
```bash
# 在 WebUI 或 CLI 输出里查 verdict=pass
```

**b. memory worker 是否自动拿到 EMAHints**：
在后端日志里 grep `Domain-EMA` 或 `evomemory_domain`：
```bash
tail -200 "$HOME/.config/witaiscientist/langgraph_dev.log" | grep -iE "domain|ema"
```

**c. 新蒸馏条目是否落盘**：
```bash
find ~/.imaging_scientist/memories/observations/domain/its -name "*.md" -newer workspace/artifacts/run-cycle-01/metrics.json
# 期望: 至少 1 个新文件
```

**d. 新条目在下一轮能被检索**（自我强化）：
```bash
cd E:/evo22
.venv/Scripts/python.exe - <<'EOF'
from pathlib import Path
from imaging_scientist import paths
from imaging_scientist.memory.observations.store import search_domain_observations
from imaging_scientist.memory.types import DomainKind, DistillationRole

hits = search_domain_observations(
    memory_dir=Path(paths.MEMORIES_DIR),
    domain=DomainKind.ITS,
    query="cycle 01 GAT GRU beat DCRNN",
    role_filter=(DistillationRole.DIRECTION_POSITIVE,),
    limit=3,
)
for h in hits:
    print(f"  [{h.get('score', 0):.3f}] {h['summary']}")
EOF
```

期望第一条就是刚才 Cycle 01 蒸馏出来的。

---

## 5. 量化对比表（把 A/B 结果填进来）

跑完 §1-3 后填这张表：

| 维度 | Round A（空记忆）| Round B（喂养后）| 变化 |
|------|-----------------|-----------------|------|
| `search_domain_memory` 命中数 | ___ | ___ | ↑? |
| 假设数量 | ___ | ___ | 应减少（更聚焦） |
| 引用具体基线数字条数 | ___ | ___ | ↑ |
| 主动规避已知负例条数 | ___ | ___ | ↑ |
| 建议采用的 strategy 条数 | 0 | ___ | ↑ |
| RA 总 tool_call 数 | ___ | ___ | 可能 ↓（少浪费搜索）|
| RA 输出 wall-clock (秒) | ___ | ___ | 可能 ↓ |

**判定蒸馏有效**：至少 4 项 ↑ / ↓ 方向正确。

**判定蒸馏无效或有 bug**：
- 命中数为 0 → 检查 §2.3 是否真的注入成功
- 命中但 RA 输出无引用 → 检查 `research.yaml` 的 prompt 是否有 "Mandatory first step (Domain-EMA)" 段落
- RA 报错 → 看 WebUI 面板的 tool call error

---

## 6. 常见问题排查

| 症状 | 可能原因 | 排查 |
|------|----------|------|
| Prompt A/B 里 RA 没调 `search_domain_memory` | subagent yaml 未重新加载 | 重启 WebUI/CLI |
| 调了但 count=0 | 记忆目录路径不对 / 未注入 | `find ~/.imaging_scientist/memories/observations/domain -name '*.md'` |
| RA 拿到命中但不引用 | prompt 未更新 | 检查 `subagents/research.yaml` 是否已改 |
| R3 pass 但没触发蒸馏 | Domain-EMA 未启用 | `config get domain_ema_enabled` |
| shell 里 `metrics.json` 路径拼错 | Windows 反斜杠 | 用正斜杠 `workspace/artifacts/...` |
| memory worker 报错 | pydantic 版本 / 环境 | `pytest tests/test_domain_ema.py -v` 先自检 |

---

## 7. 给出结论的模板

跑完 §5 后你会得到一份类似这样的报告：

```markdown
# Domain-EMA A/B 对比结论

## 实验设置
- 研究问题：GAT+GRU vs DCRNN on METR-LA
- 空记忆基线：Round A（yyyy-mm-dd hh:mm）
- 喂养后测试：Round B（yyyy-mm-dd hh:mm）
- 注入内容：6 条先验（2 pos, 2 neg, 2 strategy）
  或 5 篇 arXiv 论文全流程蒸馏

## 关键发现
1. 检索命中率：0 → 6（↑）
2. RA 假设数量：5 → 3（更聚焦）
3. RA 首次引用具体数字：Round B 提到 "DCRNN 15min MAE ≈ 2.77"
4. 主动规避 M_I⁻：Round B 明确排除了"纯 GRU 无 graph"路径
5. 采用 strategy：Round B 的最小实验用了 temporal 80/10/10 split
6. tool_call 数：Round A 8 次 → Round B 4 次（少了 4 次浪费的搜索）
7. wall-clock：Round A 48s → Round B 31s

## 结论
Domain-EMA 蒸馏记忆在本次案例中确实：
- ✅ 提高了 RA 输出的具体性（引用真实基线数字）
- ✅ 减少了重复探索已知失败方向
- ✅ 加速了假设生成过程
- ✅ 传递了可复用的实验协议
```

---

## 8. 30 秒版：最小验证流程

不想跑全流程？只想快速看一眼 Domain-EMA 到底有没有作用？

```bash
# 1. 清空 + 启用
rm -rf ~/.imaging_scientist/memories/observations/domain/
python -m imaging_scientist config set domain_ema_enabled true

# 2. 注入
python scripts/inject_its_priors.py

# 3. 在 WebUI/CLI 里贴这一条 prompt
```

Prompt（30 秒版）：
```
调 search_domain_memory 检索 domain=its, query="GAT GRU METR-LA DCRNN 
MAE 15min", 打印结果。然后基于结果给出 3 个可证伪假设。
```

如果 RA 返回中出现具体的 DCRNN MAE 数值和"避免纯 LSTM"字样——蒸馏工作正常。
