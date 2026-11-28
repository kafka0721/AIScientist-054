# Imaging Scientist 工作区切换指南

本文档提供两类内容：

1. **Cursor Agent 切换工作区提示词**（对话一开始粘贴即可）
2. **imaging_scientist 产品内工作区用法**（`daemon` / `run`、`--workdir`）

---

## 1. Cursor：切换到 imaging_scientist 仓库

### 何时使用

- 当前对话不在 imaging_scientist 根目录，却要改本仓库代码
- 刚从别的项目结束，需要把 Agent 根目录切回本仓
- 创建了 git worktree，希望后续操作都发生在新目录

本机默认路径（按需改成你的克隆路径）：

```text
E:\imaging_scientist
```

### 可复制提示词（推荐）

```text
请把当前 Agent 的工作区根目录切换到 imaging_scientist 仓库。

目标路径：E:\imaging_scientist

要求：
1. 使用 move_agent_to_root，将 rootPath 设为上述绝对路径（不要只 cd，也不要只改终端 cwd）。
2. 切换完成后确认：当前工作区根就是该路径；后续读写、终端、搜索都以该根为准。
3. 切换后先做一次轻量核对：读 README.zh-CN.md（或 README.md）开头，确认确实是 imaging_scientist 仓库。
4. 除非我另有说明，默认工作目标是本仓库源码与文档，而不是 ~/.witaiscientist 下的全局数据。
5. 不要修改 git config；不要 commit/push，除非我明确要求。

切换完成后回复一行：工作区已切到 <绝对路径>，然后等待我的下一步指令。
```

### 多根工作区（可选）

若需要同时打开「仓库源码 + 研究输出目录」：

```text
请把当前 Agent 切到多根工作区：
- E:\imaging_scientist
- <你的研究输出目录>

使用 move_agent_to_root 的 rootPaths；完成后列出两个根路径并等待指令。
```

### 从 worktree / 克隆目录继续

若目标目录是 Cursor 刚用 `cursorfs-clone` 做出的本地克隆，应优先用 `move_agent_to_cloned_root`，而不是普通的 `move_agent_to_root`（后者会对 origin 做 fetch，本地-only 分支可能失败）。

---

## 2. imaging_scientist：产品内工作区模式

imaging_scientist 智能体读写文件的「工作区」与 Cursor 的 IDE 工作区是两套概念。启动 `ImagingSci` 时按下面理解。

### 两种默认模式

| 模式 | CLI | 含义 | 适用场景 |
|------|-----|------|----------|
| **Daemon**（默认） | `-m daemon` 或不写 | 工作区 = 启动目录（或 `--workdir` / 配置的 `default_workdir`），会话间持久共用 | 长期项目、反复改同一目录、技能与产物要沉淀 |
| **Run** | `-m run` | 每次会话在 `runs/<session_id>/` 下建隔离目录 | 一次性实验、避免污染主目录、并行跑多个课题 |

```bash
# 在当前目录用持久工作区（daemon）
ImagingSci

# 指定项目目录启动
ImagingSci --workdir /path/to/project

# 每次会话隔离一套工作区
ImagingSci -m run

# 浏览器工作区 UI
ImagingSci --ui webui
```

优先级（从高到低）：`--workdir` → 显式 `-m` → 配置里的 `default_workdir` / `default_mode` → 当前 cwd。

重新选择默认模式：

```bash
ImagingSci onboard          # 完整向导（含 workspace mode）
# 或仅调整 workspace 相关步骤（见 CLI help 中的 onboard 子命令）
```

### 目录约定

以工作区根为 `WORKSPACE_ROOT`：

| 路径 | 作用 |
|------|------|
| `WORKSPACE_ROOT/` | 智能体默认读写根 |
| `WORKSPACE_ROOT/runs/` | `run` 模式下各会话子目录 |
| `WORKSPACE_ROOT/skills/` | 工作区级技能（可被 env 覆盖） |
| `WORKSPACE_ROOT/media/` | 媒体文件 |
| `~/.witaiscientist/` | 全局数据：sessions、全局 skills、memories |
| `~/.config/witaiscientist/` | 配置（`config.yaml`、`mcp.yaml` 等） |

### 环境变量（可选）

| 变量 | 作用 |
|------|------|
| `WITAISCIENTIST_WORKSPACE_DIR` | 覆盖默认工作区根 |
| `WITAISCIENTIST_RUNS_DIR` | 覆盖 `runs/` |
| `WITAISCIENTIST_SKILLS_DIR` | 覆盖工作区 skills |
| `WITAISCIENTIST_MEDIA_DIR` | 覆盖 media |
| `WITAISCIENTIST_DATA_DIR` | 覆盖全局数据目录（默认 `~/.witaiscientist`） |
| `WITAISCIENTIST_MEMORIES_DIR` | 覆盖 memories（默认全局） |

Docker 示例里常见挂载：`./workspace:/workspace` ——容器内智能体工作目录。

### 给 imaging_scientist 用的「换课题 / 换目录」提示词

在 **已进入 `ImagingSci` 会话**、希望智能体清楚当前根目录时，可这样说：

```text
当前研究工作区固定为：<绝对路径或相对 WORKSPACE_ROOT 的路径>。
请只在该目录下创建/修改文件；外部引用请先复制或软链进工作区再使用。
本轮目标：<一句话课题>。
开始前用一两句话确认你看到的工作区路径，然后执行。
```

`run` 模式下若要新开隔离会话，更稳妥的是新起进程：

```bash
ImagingSci -m run -p "你的课题"
# 或交互：
ImagingSci -m run
```

---

## 3. 快速对照

| 你想做的事 | 用什么 |
|------------|--------|
| 让 Cursor Agent 改 imaging_scientist 源码 | 第 1 节提示词 + `move_agent_to_root` |
| 长期在某个项目目录里做研究 | `ImagingSci --workdir <dir>` 或 daemon 模式 cwd |
| 每次实验互不污染 | `ImagingSci -m run` |
| 改默认工作区模式 | `ImagingSci onboard` |
| 全局技能/记忆跨项目共享 | 看 `~/.witaiscientist/`，不必换仓库工作区 |

---

## 4. 检查清单（切换后）

- [ ] Cursor：Agent 根路径已是目标绝对路径（不是旧项目）
- [ ] ImagingSci：启动 banner / `/status`（若可用）显示的 Workspace 符合预期
- [ ] 写文件前确认落在 `WORKSPACE_ROOT`（或当前 `runs/<id>`）内
- [ ] 不把密钥写进工作区文档；`.env` 保持未跟踪
