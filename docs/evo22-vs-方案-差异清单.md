# E:\evo22 与计划书方案对比：需要修改的内容清单

对比 E:\evo22 的现有实现与四份设计文档（DomainEvo-Scientist 方案、Rebuttal 树搜索集成、Domain-EMA 蒸馏、DCS 指标 + 边界防御），列出该路径下 imaging_scientist 还需修改哪些内容才能完成完整方案。

---

## 0. 总体差异一览

| 方案模块 | E:\evo22 现状 | 与计划书差距 |
|----------|--------------|-------------|
| **① Rebuttal Agent 硬门控** | ✅ 已实现（`rebuttal/` + `middleware/rebuttal_gate.py`） | 无关键缺失，仅缺 tree-search 集成层 |
| **② ITS 领域后端 / Runner** | ❌ 缺失（无 `its/` 目录） | 完全缺失 |
| **③ Domain-EMA 蒸馏** | ❌ 完全未实现 | 记忆系统仍是通用观察，无领域字段 |
| **④ DCS 指标与显示** | ❌ 未实现 | 无 domain_completeness 模块，无 status chip |
| **⑤ 边界陷阱防御** | ❌ 未实现（前置未完成） | 需在 ③④ 落地后随之补齐 |
| **⑥ Tree-search × Rebuttal 集成** | ⚠️ 部分（Rebuttal 已存在，但无 Frontier Scheduler/Precheck/Predictive Pruning） | 需新增编排层 |

**关键判断**：E:\evo22 的 **Rebuttal 硬门控是唯一已完整落地的方案模块**，其他所有 Domain-EMA 相关的改进（含 DCS、边界防御）都是**从零开始**的工作。

---

## 1. ✅ 已实现部分（Rebuttal Agent）

### 1.1 完全对齐设计文档的内容

| 组件 | 文件 | 对齐点 |
|------|------|--------|
| `GateStage` (R1/R2/R3) | `rebuttal/types.py:11-15` | ✅ 与方案 §4 完全一致 |
| `Verdict` (pass/revise/kill) | `rebuttal/types.py:19-22` | ✅ 一致 |
| `Severity` (critical/major/minor) | `rebuttal/types.py:25-28` | ✅ 一致 |
| `FailureType` (direction/impl/eval/none) | `rebuttal/types.py:31-35` | ✅ 一致 |
| `RebuttalAttack` (claim/flaw/minimal_falsifier/severity) | `rebuttal/types.py:38-44` | ✅ 与方案 §4.3 一致 |
| `RebuttalDecision`（含 `ema_hints`） | `rebuttal/types.py:47-74` | ✅ 一致 |
| 独立性约束（无 memory/tools） | `reviewer.py:121-124` 注释 | ✅ 与方案 §5.1 一致 |
| 证据边界（100KB/文件, 250KB/总量） | `reviewer.py:14-15` | ✅ 加固超出方案预期 |
| R3 强制契约（metrics/provenance/md） | `reviewer.py:86-95` | ✅ 一致 |
| 修订轮次上限 (R1:3, R2:2, R3:2) | `state.py:17-21` | ✅ 与方案 §2.1 完全一致 |
| 状态机 + Nudge/Kill 机制 | `state.py:39-152` | ✅ 超出方案，更完整 |

### 1.2 甚至超出方案的部分

- **`review_error` 事件类型**（`types.py:80`）：方案未提，evo22 加了错误路径的独立事件
- **evidence path 沙箱**（`reviewer.py:73`）：workspace 逃逸检查，防路径注入
- **`consecutive_nudges` 计数**（`state.py:38, 86`）：连续推动上限，防死循环

**结论**：Rebuttal 部分不需要改。

---

## 2. ⚠️ 部分实现（Tree-search × Rebuttal 集成）

方案文档：`docs/Rebuttal-TreeSearch-集成方案.md`

### 2.1 已有基础

- `middleware/rebuttal_gate.py:441` `_should_block_tool`：阻塞未审批工具执行
- `state.py:can_execute`：R2 通过 + 人审后才能 execute
- `submit_rebuttal_review` → `required_revisions` 蒸馏（`reviewer.py:196-234`）

### 2.2 缺失部分

| 组件 | 计划书位置 | 需要新增 |
|------|-----------|---------|
| **Frontier Scheduler**（优先队列 + 分支管理） | §3 | 新建 `rebuttal/frontier.py` |
| **Precheck 层**（规则/正则/M_I⁻ 相似度快速拦截） | §3, §5.1 | 新建 `rebuttal/precheck.py` |
| **Verdict Router**（verdict → 树操作） | §3 | 扩展 `middleware/rebuttal_gate.py` |
| **分支级 kill vs 树级 kill 分离** | §4.1 | `types.py` 增加 `action: kill_branch/kill_tree` + `scope` |
| **最小分支保留 K=2** | §4.1 | 新配置项 `min_survivors_per_layer` |
| **中途异步插桩（RA checkpoint）** | §5.2 | RA 侧改造 + Critic 异步信号通道 |
| **前瞻性剪枝（HypothesisSignature 向量相似）** | §5.1 | 依赖 Domain-EMA M_I⁻，需先落 ③ |
| **预算护栏（token / revise_count）** | §6 | 扩展 `RebuttalGateState` |
| **required_revisions 蒸馏防污染** | §4.3 | 现有 reviewer 已做，无需大改 |

**改动量估计**：4 新文件 + 2 文件扩展；~800 LOC。

---

## 3. ❌ 完全缺失（ITS 领域后端）

方案文档：`docs/DomainEvo-Scientist-方案.md` §2, §6

### 3.1 对比 E:\evo（其他路径）

E:\evo 有完整的 `imaging_scientist/its/` 目录：
```
its/
├── __main__.py
├── runner.py             # its-runner CLI
├── backends/
│   ├── joint.py
│   ├── local_train.py
│   └── sumo_docker.py
├── schemas/
└── templates/
    └── docker-compose.sumo.yml
```

而 E:\evo22 **完全没有** `its/` 目录。

### 3.2 需要新增

| 文件 | 内容 | 来源 |
|------|------|------|
| `imaging_scientist/its/__init__.py` | 包声明 | 从 E:\evo 复制 |
| `imaging_scientist/its/__main__.py` | CLI 入口 | 复制 |
| `imaging_scientist/its/runner.py` | 实验分发（predict/control/joint） | 复制 |
| `imaging_scientist/its/backends/local_train.py` | 本地训练后端 | 复制 |
| `imaging_scientist/its/backends/sumo_docker.py` | SUMO 仿真后端 | 复制 |
| `imaging_scientist/its/backends/joint.py` | 联合任务后端 | 复制 |
| `imaging_scientist/its/schemas/__init__.py` | `ExpConfig`、`load_exp_config` | 复制 |
| `imaging_scientist/its/templates/docker-compose.sumo.yml` | SUMO Docker 编排 | 复制 |
| `pyproject.toml` | 增加 `its-runner = "imaging_scientist.its.runner:main"` | 修改 |

**改动量估计**：从 E:\evo 直接迁移，工作量约 1 小时（含依赖检查）。

---

## 4. ❌ 完全缺失（Domain-EMA 蒸馏）

方案文档：`docs/DomainDistillation-实现方案.md` + `docs/DomainDistillation-操作手册.md`

### 4.1 记忆类型系统扩展

**当前**：`memory/types.py` 只有 `MemoryType/MemoryScope/MemorySourceType/ObservationRelation`。

**需要新增**：

```python
# Imaging Scientist/memory/types.py 追加

class DomainKind(StrEnum):
    ITS = "its"
    BIO = "bio"
    GENERIC = "generic"

class DistillationRole(StrEnum):
    DIRECTION_POSITIVE = "direction_positive"   # M_I⁺
    DIRECTION_NEGATIVE = "direction_negative"   # M_I⁻
    STRATEGY = "strategy"                        # M_E

class ITSTaskType(StrEnum):
    PREDICT = "predict"
    CONTROL = "control"
    JOINT = "joint"

@dataclass(frozen=True)
class DomainFrontmatter:
    domain: DomainKind
    role: DistillationRole
    utility_score: float
    task_type: str
    metric_family: tuple[str, ...] = ()
    leakage_risk: float = 0.0
    sim_fidelity: str | None = None
    prediction_horizons: tuple[int, ...] = ()
    data_split_protocol: str | None = None
    road_network_fingerprint: str | None = None
    sim_config_hash: str | None = None
    controller_interface: str | None = None
    failure_stage: str | None = None
    run_id: str | None = None
```

### 4.2 Observation Store 扩展

**当前**：`memory/observations/store.py` 的 `ObservationFrontmatter` 无 `domain` 字段。

**需要修改**：

```python
# ObservationFrontmatter 追加
domain: DomainFrontmatterModel | None = None   # 默认 None，向后兼容
```

**需要新增函数**（追加到 `store.py`）：

- `record_domain_observation_file(...)` — 走 `/observations/domain/<domain>/<role>/` 路径
- `search_domain_observations(..., role_filter=...)` — 硬过滤 + utility 加权
- `_memory_path` 分支：如有 `domain` 走新路径

### 4.3 蒸馏协调器

**全部新增**：

| 文件 | 内容 |
|------|------|
| `imaging_scientist/memory/agents/domain_ema.py` | `classify_distillation` / `distill` / `DistillationInput` / `DistilledEntry` |
| `imaging_scientist/memory/agents/its_extractor.py` | `extract_its_metadata` / `DOMAIN_STANDARD_METRICS` / `fingerprint_road_network` |
| `imaging_scientist/memory/agents/domain_scorer.py` | `compute_utility_score`（s_d 公式） |
| `imaging_scientist/memory/agents/domain_ema_middleware.py` | `_DomainEMAMiddleware`（挂到 memory_worker 的 `after_agent`） |
| `imaging_scientist/memory/tools/inject_priors.py` | 领域先验注入 CLI |

### 4.4 Memory Worker 改动

**当前** `memory/agents/memory_worker.py:build_memory_worker_graph:572-609` 只挂了 `_SubagentSummaryWriterMiddleware`。

**需要修改**：追加 `_DomainEMAMiddleware` 到 middleware 列表。

**当前** `memory/launch.py:114-123` `configurable` 缺三个键。

**需要修改**：

```python
# _memory_worker_run_payload 追加
"evomemory_domain": context.domain.value if context.domain else None,
"evomemory_run_id": context.run_id,
"evomemory_ema_hints": json.dumps(context.ema_hints, ensure_ascii=False),
```

**当前** `memory/source_context.py` 的 `MemorySourceContext` 无 domain/run_id/ema_hints。

**需要修改**：扩展 dataclass 增加三字段。

### 4.5 Rebuttal → Domain-EMA 联动

**当前** `rebuttal/types.py:55` `ema_hints: list[str]` 只是字符串列表。

**需要修改**：改为结构化 dict，便于 `_DomainEMAMiddleware` 消费：

```python
class EMAHints(BaseModel):
    write_MI_positive: bool = False
    write_MI_negative: bool = False
    write_ME_debug: bool = False
    debug_note: str | None = None

# RebuttalDecision.ema_hints: EMAHints | list[str]  # 双兼容
```

同时 `middleware/rebuttal_gate.py` 里当 verdict 出结果时，把 `ema_hints` 塞进后续 subagent 的 `MemorySourceContext`。

### 4.6 配置

**新增** `imaging_scientist/config/domain_ema.py`：`DomainEMAControls` + `DCSTargetsConfig`（后者见 §5）。

**修改** `config/settings.py`：`Config` 增加 `domain_ema: DomainEMAControls`。

**改动量估计**：8 新文件 + 5 文件扩展；~1500 LOC。

---

## 5. ❌ 完全缺失（DCS 指标）

方案文档：`docs/DistillationCompleteness-指标设计.md`

### 5.1 需要新增

| 文件 | 内容 |
|------|------|
| `imaging_scientist/memory/domain_completeness.py` | `compute_dcs` / `DCSSnapshot` / `DCSSubScores` / `DCSReferenceTargets` / `_coverage` / `_balance` / `_quality` / `_utilization` / `_freshness` |
| `imaging_scientist/memory/domain_completeness_cache.py` | `get_dcs_cached` / `invalidate_dcs`（5 分钟 TTL） |
| `imaging_scientist/memory/observations/retrieval_log.py` | `log_hits` / `_rotate_log` |
| `imaging_scientist/commands/implementation/domain_status.py` | `/domain-status` slash 命令 |

### 5.2 需要修改

| 文件 | 修改点 |
|------|--------|
| `imaging_scientist/cli/status_bar.py:44-54` | `SessionStatusSnapshot` 加 `dcs / dcs_band / dcs_domain` 三字段；`render_status_bar` 追加 DCS chip |
| `imaging_scientist/memory/observations/store.py` | `record_domain_observation_file` 末尾调 `invalidate_dcs`；`search_domain_observations` 末尾调 `log_hits` |
| `imaging_scientist/memory/agents/observation_linker.py` | linker 完成后调 `invalidate_dcs` |
| `imaging_scientist/commands/manager.py` | 注册 `DomainStatusCommand` |
| `imaging_scientist/config/domain_ema.py` | 追加 `DCSTargetsConfig` |

**改动量估计**：4 新文件 + 5 文件扩展；~700 LOC。

---

## 6. ❌ 完全缺失（边界陷阱防御）

方案文档：`docs/DCS-边界陷阱设计.md`

前置 ④ 落完后补此层。**需要新增/修改**：

| 陷阱 | 需要做 | 位置 |
|------|--------|------|
| T1 领域未启用 | `should_show_dcs(cfg)` 守卫 | `cli/status_bar.py` |
| T2 空库 | `_empty_snapshot(...)` + hint | `memory/domain_completeness.py` |
| T3 fingerprint 未声明 | `_coverage` 返回 (1,1) | `memory/domain_completeness.py` |
| T4 utilization 冷启动 | `_project_age_days` + 权重自动调整 | `memory/domain_completeness.py` |
| T5 多进程一致 | `--refresh` flag | `commands/implementation/domain_status.py` |
| T6 domain 未注入 | `_misconfigured_snapshot` | `memory/domain_completeness.py` |
| T7 utility NaN | `math.isnan` 兜底 | `memory/agents/domain_scorer.py` |
| T8 log 膨胀 | `_rotate_log`（>10MB 保留 60 天） | `memory/observations/retrieval_log.py` |
| T9 task_type 未声明 | 只覆盖声明类型 | `memory/domain_completeness.py` |

对应单测：`tests/memory/test_dcs_boundaries.py`（新增，9 个参数化用例）。

**改动量估计**：无新文件，仅在 §5 的新文件内补防御分支；~300 LOC + 单测。

---

## 7. 修改清单汇总（按文件）

### 7.1 需要新建的文件（16 个）

**ITS 后端（从 E:\evo 迁移）**：
1. `imaging_scientist/its/__init__.py`
2. `imaging_scientist/its/__main__.py`
3. `imaging_scientist/its/runner.py`
4. `imaging_scientist/its/backends/{joint,local_train,sumo_docker}.py`
5. `imaging_scientist/its/schemas/__init__.py`
6. `imaging_scientist/its/templates/docker-compose.sumo.yml`

**Domain-EMA 蒸馏**：
7. `imaging_scientist/memory/agents/domain_ema.py`
8. `imaging_scientist/memory/agents/its_extractor.py`
9. `imaging_scientist/memory/agents/domain_scorer.py`
10. `imaging_scientist/memory/agents/domain_ema_middleware.py`
11. `imaging_scientist/memory/tools/inject_priors.py`
12. `imaging_scientist/config/domain_ema.py`

**DCS 指标**：
13. `imaging_scientist/memory/domain_completeness.py`
14. `imaging_scientist/memory/domain_completeness_cache.py`
15. `imaging_scientist/memory/observations/retrieval_log.py`
16. `imaging_scientist/commands/implementation/domain_status.py`

**Tree-search 集成**（可选，见 §2）：
17. `imaging_scientist/rebuttal/frontier.py`
18. `imaging_scientist/rebuttal/precheck.py`

**单测**：
19. `tests/memory/test_domain_ema.py`
20. `tests/memory/test_dcs.py`
21. `tests/memory/test_dcs_boundaries.py`

### 7.2 需要修改的文件（11 个）

| 文件 | 修改内容 | 优先级 |
|------|----------|--------|
| `imaging_scientist/memory/types.py` | 追加 `DomainKind` / `DistillationRole` / `ITSTaskType` / `DomainFrontmatter` | P0 |
| `imaging_scientist/memory/observations/store.py` | `ObservationFrontmatter.domain`；`record_domain_observation_file`；`search_domain_observations`；`_memory_path` 分支 | P0 |
| `imaging_scientist/memory/agents/memory_worker.py` | `build_memory_worker_graph` 挂 `_DomainEMAMiddleware` | P0 |
| `imaging_scientist/memory/source_context.py` | 加 `domain / run_id / ema_hints` 字段 | P0 |
| `imaging_scientist/memory/launch.py` | `_memory_worker_run_payload` 追加三个 configurable 键 | P0 |
| `imaging_scientist/memory/agents/observation_linker.py` | linker 完成后 `invalidate_dcs` | P1 |
| `imaging_scientist/rebuttal/types.py` | `ema_hints` 改结构化 `EMAHints` | P1 |
| `imaging_scientist/middleware/rebuttal_gate.py` | verdict 后把 `ema_hints` 塞给下一个 subagent context；tree-search 集成扩展 | P1 |
| `imaging_scientist/cli/status_bar.py` | `SessionStatusSnapshot` 加 DCS 字段；`render_status_bar` 追加 chip；`should_show_dcs` 守卫 | P1 |
| `imaging_scientist/commands/manager.py` | 注册 `DomainStatusCommand` | P1 |
| `imaging_scientist/config/settings.py` | `Config` 增加 `domain_ema: DomainEMAControls` | P0 |
| `pyproject.toml` | 增加 `its-runner` 脚本 | P0 |

---

## 8. 建议实施顺序

```
Phase 1（P0）—— 领域基础设施（1-2 天）
├── 1.1 从 E:\evo 迁移 its/ 目录（复制 + 依赖对齐）
├── 1.2 扩展 memory/types.py（DomainKind/DistillationRole/DomainFrontmatter）
├── 1.3 扩展 memory/observations/store.py（domain frontmatter 字段）
├── 1.4 扩展 memory/source_context.py + memory/launch.py（configurable 三键）
├── 1.5 新建 config/domain_ema.py 并接入 config/settings.py
└── 1.6 单测：现有观察读写不受影响

Phase 2（P0）—— 蒸馏内核（2-3 天）
├── 2.1 新建 memory/agents/{domain_ema,its_extractor,domain_scorer}.py
├── 2.2 新建 memory/agents/domain_ema_middleware.py
├── 2.3 修改 memory/agents/memory_worker.py 挂 middleware
├── 2.4 新建 memory/tools/inject_priors.py
└── 2.5 单测：给定固定 metrics/provenance，distill() 稳定

Phase 3（P1）—— 检索偏置 + Rebuttal 联动（1-2 天）
├── 3.1 store.py 新增 search_domain_observations
├── 3.2 rebuttal/types.py 改 ema_hints 结构
├── 3.3 middleware/rebuttal_gate.py 透传 ema_hints
└── 3.4 subagents/*.yaml 加检索指令

Phase 4（P1）—— DCS 指标（1-2 天）
├── 4.1 新建 memory/domain_completeness{,_cache}.py
├── 4.2 新建 memory/observations/retrieval_log.py
├── 4.3 修改 cli/status_bar.py 加 chip
├── 4.4 新建 commands/implementation/domain_status.py
├── 4.5 写路径挂 invalidate_dcs / log_hits
└── 4.6 单测：DCS 单调性、缓存正确性

Phase 5（P2）—— 边界防御（0.5 天）
└── 5.1 参数化单测覆盖 9 类陷阱

Phase 6（P2，可选）—— Tree-search 集成（2-3 天）
├── 6.1 rebuttal/frontier.py + precheck.py
├── 6.2 Verdict Router 扩展
└── 6.3 kill_branch vs kill_tree 分离
```

**总工作量估计**：核心链路（Phase 1-5）约 6-9 天；含 Tree-search 集成约 8-12 天。

---

## 9. 关键注意事项

### 9.1 与 E:\evo 的差异原因
E:\evo22 保留了 Rebuttal 硬门控这份最新工作，但**去掉了 ITS 后端**。迁移时不要直接 rebase E:\evo22，否则会丢 Rebuttal；应从 E:\evo 精挑 `its/` 目录复制过来。

### 9.2 Rebuttal 已有 `ema_hints` 的处理
现有 `RebuttalDecision.ema_hints: list[str]` 已被 reviewer prompt 使用（`reviewer.py:41-42`：`ema_hints are concise non-binding lessons for the actor`）。**改结构会破坏现有 reviewer 输出契约**。建议采用双兼容方案：新增 `ema_hints_structured: EMAHints | None`，旧字段保留但标注 deprecated。

### 9.3 Observation 存储向后兼容
`ObservationFrontmatter.domain` 必须默认 `None`。所有现有观察不带 `domain:` 字段，走原路径 `/observations/{global,projects}/`，行为不变。写测试覆盖"读旧观察"路径。

### 9.4 memory_worker 的 excluded_tools
现有 `_MEMORY_WORKER_EXCLUDED_TOOLS = {"execute", "task", "write_file", "write_todos"}`（`memory_worker.py:36-38`）。Domain-EMA middleware 需要读文件（metrics/provenance），确认 `read_file` 不在排除集合内。

### 9.5 langgraph_dev 图注册
如果 `_DomainEMAMiddleware` 加入 subagent worker，`langgraph_dev/*.json` 里的 `evomemory-subagent-worker` 图定义可能需要重新导出。检查启动日志确认。

---

## 10. 一句话总结

**E:\evo22 = "E:\evo 的记忆系统 + Rebuttal 硬门控 - ITS 后端"**。要实现完整计划书方案，需要：
1. **迁回** ITS 后端（从 E:\evo 复制）
2. **新增** Domain-EMA 蒸馏系统（12 个新文件 + 7 处扩展）
3. **新增** DCS 指标（4 个新文件 + 5 处扩展）
4. **加固** 边界防御（9 类陷阱单测覆盖）
5. **可选** Tree-search 集成（2 个新文件）

Rebuttal 硬门控无需改动，仅在联动点上加 `ema_hints` 结构化即可。
