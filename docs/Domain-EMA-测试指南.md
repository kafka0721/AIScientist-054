# Domain-EMA 测试指南

从最快到最慢的 5 层测试金字塔。**先跑最上层，通过再往下**——失败越早发现越便宜。

---

## 前置：环境准备

Domain-EMA 依赖 pydantic + langchain + yaml，必须在项目环境跑。

```bash
cd E:/evo22
# 用 uv（项目推荐）
uv sync
# 或用 pip
pip install -e .
pip install pytest pyyaml
```

验证：
```bash
python -c "from imaging_scientist.memory.agents.domain_ema import distill; print('OK')"
```

若失败，检查 `pyproject.toml` 依赖与虚拟环境是否激活。

---

## Level 1：单元测试（< 5 秒）

**目标**：验证纯函数逻辑正确——分类、打分、抽取、蒸馏协调。

**文件**：`tests/test_domain_ema.py`（已创建）

**运行**：
```bash
cd E:/evo22
pytest tests/test_domain_ema.py -v
```

**覆盖的 5 层断言**：

| 类 | 断言点 | 关键测试 |
|----|--------|----------|
| `TestClassify` | `classify_distillation` 5 种输入路径 | hints 优先级、metrics fallback、SKIP 兜底 |
| `TestUtilityScore` | s_d 公式的单调性 + NaN 安全 | 提升→分数升、泄漏→分数降、NaN→零 |
| `TestITSExtractor` | 字段抽取的容错性 | 缺字段兜底、非标准指标过滤、fingerprint 稳定 |
| `TestDistill` | end-to-end 纯函数 | SKIP→None、IVE 无条件通过、ESE 门槛拦截 |
| `TestDomainObservationIO` | 文件读写 roundtrip | frontmatter 含 domain 块、幂等 id、role_filter 有效 |

**预期输出**：所有测试 `PASSED`。若某项 `FAILED`，看断言消息定位。

---

## Level 2：Smoke 手动脚本（< 30 秒）

**目标**：不用 pytest，直接跑一遍完整流水线，肉眼确认每步都对。

**文件**：`scripts/smoke_test_domain_ema.py`（已创建）

**运行**：
```bash
cd E:/evo22
python scripts/smoke_test_domain_ema.py
```

**5 个步骤**：

1. `distill()` 从合成 `metrics.json + provenance.json` 产出 `DIRECTION_POSITIVE` 条目
2. `record_domain_observation_file()` 写入 tmp 目录，路径含 `observations/domain/its/direction_positive`
3. 读回文件，YAML frontmatter 含 `domain:` 块，`utility_score` 已填
4. `search_domain_observations(role_filter=DIRECTION_POSITIVE)` 命中该条
5. `role_filter=STRATEGY` 排除该条（负向验证）

**通过时**：
```
=== Step 1 — distill() ... ===
  [PASS] role=direction_positive, utility_score=0.734, task_type=predict
...
All steps PASSED.
```

**失败时**：脚本保留 tmp 目录，可直接查看：
```bash
ls /tmp/evo22-smoke-*/memories/observations/domain/its/
```

---

## Level 3：Middleware 单元测试（< 10 秒）

**目标**：验证 `DomainEMAMiddleware.after_agent` 在合成 `AgentState` 下正确触发写入。

**新建**：`tests/test_domain_ema_middleware.py`

```python
"""Middleware smoke — synthetic AgentState + fake configurable."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from imaging_scientist.memory.agents.domain_ema_middleware import DomainEMAMiddleware
from imaging_scientist.memory.types import DomainKind, DistillationRole


def _make_configurable(*, workspace, run_id):
    return {
        "evomemory_domain": "its",
        "evomemory_run_id": run_id,
        "evomemory_project_id": "test-proj",
        "evomemory_source_agent": "test-agent",
        "evomemory_source_session_id": "sess-01",
        "evomemory_ema_hints": json.dumps({"write_MI_positive": True}),
    }


def _write_artifacts(workspace, run_id):
    art = workspace / "artifacts" / run_id
    art.mkdir(parents=True, exist_ok=True)
    (art / "metrics.json").write_text(json.dumps({
        "task_type": "predict",
        "primary_metric_value": 3.0,
        "baseline_metric_value": 5.0,
        "higher_is_better": False,
        "beat_baseline": True,
    }), encoding="utf-8")
    (art / "provenance.json").write_text(json.dumps({
        "run_id": run_id,
        "reproducibility_score": 0.9,
    }), encoding="utf-8")


def test_middleware_writes_on_positive_hint(tmp_path):
    workspace = tmp_path / "ws"
    memory_dir = tmp_path / "mem"
    workspace.mkdir()
    memory_dir.mkdir()
    _write_artifacts(workspace, "run-mw-01")

    middleware = DomainEMAMiddleware(
        memory_dir=memory_dir,
        workspace_dir=workspace,
    )
    fake_state = {
        "structured_response": {"summary": "smoke summary"},
        "messages": [],
    }

    # get_config() is called inside — patch to return our configurable
    with patch(
        "imaging_scientist.memory.agents.domain_ema_middleware.get_config",
        return_value={"configurable": _make_configurable(
            workspace=workspace, run_id="run-mw-01"
        )},
    ):
        middleware.after_agent(fake_state, runtime=None)

    positives = list(
        (memory_dir / "observations/domain/its/direction_positive").glob("*.md")
    )
    assert len(positives) == 1, f"expected 1 file, got {[p.name for p in positives]}"


def test_middleware_noop_without_domain(tmp_path):
    """No evomemory_domain → no distillation, no side effects."""
    memory_dir = tmp_path / "mem"
    memory_dir.mkdir()
    middleware = DomainEMAMiddleware(
        memory_dir=memory_dir,
        workspace_dir=tmp_path / "ws",
    )
    with patch(
        "imaging_scientist.memory.agents.domain_ema_middleware.get_config",
        return_value={"configurable": {}},
    ):
        middleware.after_agent({"structured_response": None}, runtime=None)
    assert not any(memory_dir.rglob("*.md")), "no files should be created"


def test_middleware_swallows_errors(tmp_path, caplog):
    """Even if the store raises, memory worker must not crash."""
    workspace = tmp_path / "ws"
    memory_dir = tmp_path / "mem"
    workspace.mkdir()
    memory_dir.mkdir()
    _write_artifacts(workspace, "run-crash-01")

    middleware = DomainEMAMiddleware(memory_dir=memory_dir, workspace_dir=workspace)
    with patch(
        "imaging_scientist.memory.agents.domain_ema_middleware.get_config",
        return_value={"configurable": _make_configurable(
            workspace=workspace, run_id="run-crash-01"
        )},
    ), patch(
        "imaging_scientist.memory.agents.domain_ema_middleware.record_domain_observation_file",
        side_effect=RuntimeError("simulated disk error"),
    ):
        # Must NOT raise — memory writes are best-effort
        middleware.after_agent({"structured_response": {"summary": "s"}}, runtime=None)
    # Verify error was logged
    assert any("Domain-EMA persist failed" in r.message for r in caplog.records)
```

**运行**：`pytest tests/test_domain_ema_middleware.py -v`

---

## Level 4：真实 subagent 手动触发（1-2 分钟）

**目标**：不改任何 agent，用 imaging_scientist 现有基础设施跑一次 subagent，观察 memory worker 是否读到 domain 三键并落盘。

**步骤 1**：临时启用 Domain-EMA
```bash
cd E:/evo22
# 在 imaging_scientist 配置里设置（或用 config set 命令）
python -m imaging_scientist config set domain_ema_enabled true
python -m imaging_scientist config set domain_ema_domain its
```

**步骤 2**：构造合成 artifacts
```bash
# 在你的 workspace 里
mkdir -p workspace/artifacts/manual-run-001
cat > workspace/artifacts/manual-run-001/metrics.json <<'EOF'
{
  "task_type": "predict",
  "primary_metric_value": 3.12,
  "baseline_metric_value": 4.55,
  "higher_is_better": false,
  "beat_baseline": true,
  "horizons": [15, 30, 60]
}
EOF
cat > workspace/artifacts/manual-run-001/provenance.json <<'EOF'
{
  "run_id": "manual-run-001",
  "reproducibility_score": 0.85,
  "road_network_fingerprint": "metr_la_v1"
}
EOF
```

**步骤 3**：手动构造 `MemorySourceContext` 并触发 worker
```python
# scripts/trigger_domain_ema_manual.py
from pathlib import Path
from imaging_scientist.memory.launch import launch_memory_worker
from imaging_scientist.memory.source_context import MemorySourceContext
from imaging_scientist.memory.types import MemorySourceType, EMAHints

ctx = MemorySourceContext(
    source_type=MemorySourceType.SUBAGENT,
    memory_dir=Path.home() / ".imaging_scientist/memories",
    workspace_dir=Path("workspace"),
    project_id="its-manual-test",
    source_agent="ra-manual",
    session_id="manual-sess-01",
    trajectory=[{"role": "human", "content": "GAT+GRU on METR-LA"}],
    trajectory_digest="manual-digest-001",
    domain="its",
    run_id="manual-run-001",
    ema_hints=EMAHints(write_MI_positive=True),
)
run = launch_memory_worker(ctx)
print(f"Worker started: {run}")
```

**步骤 4**：等 worker 完成（通常 20-40 秒，因为要过 LLM），然后检查落盘
```bash
find ~/.imaging_scientist/memories/observations/domain/its/ -name "*.md" -newer workspace/artifacts/manual-run-001/metrics.json
```

**预期**：至少 1 个新 `.md` 文件，路径含 `direction_positive/`（因为 hints 是 write_MI_positive）。

**读文件确认**：
```bash
cat ~/.imaging_scientist/memories/observations/domain/its/direction_positive/D-*.md | head -30
```
frontmatter 应包含：
```yaml
domain:
  domain: its
  role: direction_positive
  utility_score: 0.7xx
  task_type: predict
  ...
```

---

## Level 5：项目端到端（10-20 分钟）

**目标**：真跑一次 imaging_scientist 的完整实验流程，验证 Coordinator → subagent → Rebuttal → memory worker → Domain-EMA 全链路。

**前置**：需要 Coordinator/Runner 侧也把 `domain / run_id / ema_hints` 传给 `MemorySourceContext`。当前 Phase 1 前半段**未修改 Coordinator**，所以这一步需要先做 Phase 1 后半段。

**临时绕道方案**：在启动 subagent 的地方 monkey-patch `MemorySourceContext` 构造：

```python
# 在你的 CLI 入口顶端
from imaging_scientist.memory import source_context
_orig = source_context.build_memory_source_context

def _patched(**kwargs):
    ctx = _orig(**kwargs)
    if ctx is None:
        return None
    # 从 project config 或环境变量读 domain / run_id / hints
    from dataclasses import replace
    return replace(
        ctx,
        domain="its",
        run_id="from-env-or-metadata",
        ema_hints=None,  # 让 metrics.json 里的 beat_baseline 自动推断
    )
source_context.build_memory_source_context = _patched
```

跑一次实验，然后：
```bash
# 一段时间后
find ~/.imaging_scientist/memories/observations/domain/ -name "*.md" | wc -l
```

---

## 常见问题排查

| 症状 | 可能原因 | 排查 |
|------|----------|------|
| `pytest tests/test_domain_ema.py` 报 `ImportError` | 虚拟环境未激活或 `uv sync` 未跑 | `python -c "import imaging_scientist.memory.agents.domain_ema"` |
| 单元测试通过但 smoke 报 yaml 错 | `pyyaml` 缺失 | `pip install pyyaml` |
| Middleware 触发但无文件生成 | `evomemory_domain` 键类型不对 | 打印 `_current_configurable()` 检查值 |
| 文件生成但 frontmatter 无 domain 块 | `ObservationFrontmatter.domain` 未被写入 | 检查 `record_domain_observation_file` 是否走了 `write_observation_document` 路径 |
| `search_domain_observations` 永远返回空 | 存储路径下无 `.md` 文件，或 `domain` frontmatter 缺失 | `ls -R ~/.imaging_scientist/memories/observations/domain/its/` |
| `s_d` 恒为 0.0 | `metrics.json` 缺 `primary_metric_value` / `baseline_metric_value` | 打印 `metrics.json` 内容 |
| Level 4 worker 没触发 | `domain_ema_enabled=False` 或未走 SUBAGENT 分支 | `python -m imaging_scientist config get domain_ema_enabled` |

---

## 推荐运行顺序

**首次验证**：Level 1 → Level 2 → Level 3。全绿说明代码正确。

**每次改动后**：`pytest tests/test_domain_ema.py tests/test_domain_ema_middleware.py -v`。

**Phase 完成后**：Level 4 一次，Level 5 一次。

**CI/CD**：Level 1 + Level 3 加进现有 pytest 套件。Level 2/4/5 不适合 CI（太慢或需真实环境）。

---

## 覆盖率参考

| 组件 | Level 1 | Level 2 | Level 3 | Level 4 | Level 5 |
|------|---------|---------|---------|---------|---------|
| `classify_distillation` | ✅ | ✅ | ✅ | ✅ | ✅ |
| `compute_utility_score` | ✅ | ✅ | ✅ | ✅ | ✅ |
| `extract_its_metadata` | ✅ | ✅ | ✅ | ✅ | ✅ |
| `distill` 协调 | ✅ | ✅ | ✅ | ✅ | ✅ |
| `record_domain_observation_file` | ✅ | ✅ | ✅ | ✅ | ✅ |
| `search_domain_observations` | ✅ | ✅ | – | – | ✅ |
| `DomainEMAMiddleware.after_agent` | – | – | ✅ | ✅ | ✅ |
| `MemorySourceContext` 三字段透传 | – | – | – | ✅ | ✅ |
| `launch.py` configurable 注入 | – | – | – | ✅ | ✅ |
| memory_worker 挂接判定 | – | – | – | – | ✅ |
| Rebuttal→hints 联动 | – | – | – | – | ⚠️ 待 Phase 1 后半段 |

**当前推荐**：跑 Level 1 + 2 + 3，覆盖 Phase 1 前半段所有代码。Level 4/5 待 Phase 1 后半段完成后再跑。
