# AIScientist-054 · 科技文献检索与综述线索生成系统

本项目将原有 `AIScientist (Imaging Scientist)` 科研智能体系统按 **054 号题目《科技文献检索与综述线索生成系统》** 规范完成全面改造，前端已完整切换为 **Vue 3 + TypeScript + Vite + ECharts**（原 Next.js 前端已备份在 `webui_legacy_nextjs/`），后端采用 **FastAPI + PostgreSQL + Redis + Celery + Whoosh + NetworkX + APScheduler**，并保留对仓库内 `imaging_scientist` 引擎的桥接融合。

## 1. 核心架构与目录

- `litreview/`：054 核心 Python FastAPI 后端（6 张核心业务表 + 权限/流转/检索方案/任务/审计 + Whoosh + NetworkX + Celery + APScheduler + AIScientist 桥接）
- `webui/`：全新 **Vue 3** 前端工作台（三类角色严格隔离工作台 + 原文 PDF 页码溯源弹窗 + ECharts 多维看板与引文图谱 + 分页报表与打印样式）
- `imaging_scientist/`：保留的 AIScientist 深度科研引擎（`6174` 端口，可选启动提供 `writing-agent` 深度综述增强）
- `docker-compose.054.yml`：一键拉起 PostgreSQL 16 + Redis 7 + FastAPI + Celery Worker

## 2. 快速启动

### 方式 A：本地一键启动（开箱即用，自动建表并初始化 25 篇真实 PDF 文献、26 条原文可核验引文与 Whoosh 索引）
```powershell
.\start-054.bat
```
- 访问地址：`http://127.0.0.1:8000`（已执行 `npm run build` 由 FastAPI 直接托管 Vue 3；开发模式访问 `http://127.0.0.1:4716`）
- OpenAPI 文档：`http://127.0.0.1:8000/docs`
- 如需同步拉起 AIScientist 6174 深度综述引擎：`powershell -File .\scripts\start-054.ps1 -WithAIScientist`
- 重置干净示范库：`.\reset-demo-054.bat`
- 停止服务：`powershell -File .\scripts\stop-054.ps1`

### 方式 B：完整 PostgreSQL + Redis + Celery 容器化部署
```powershell
docker compose -f docker-compose.054.yml up -d --build
```

## 3. 演示账号与三类角色严格隔离边界

| 用户名 | 密码 | 角色 | 所属组织 | 专属工作台与权限边界（前后端双重严格隔离） |
| --- | --- | --- | --- | --- |
| `admin` | `admin123` | 文献管理员 (`librarian`) | 全局治理中心（独立于研发团队） | 全库治理看板与导出、文献批量入库/终审/PDF 管理、基础台账（作者/主题/团队增改停批导）、异步任务重试/滚回与全局安全审计；**无权涉入任何研发团队私有笔记与综述工作台（403）** |
| `lead_its` | `123456` | 团队负责人 (`team_lead`) | 智慧城轨与时空算法组 | 团队看板与报表导出、文献标引直接生效与提案审核、本团队综述审批/笔记启停与批导、作者与主题维护；**无权访问全局团队启停、异步任务运维与全局安全审计（403）** |
| `dev_its` | `123456` | 研发人员 (`researcher`) | 智慧城轨与时空算法组 | 全文与多进程批量检索、检索方案管理、文献浏览与标引提报（进待审队列）、引文网络分析、本团队笔记与综述生成；**无权访问统计看板、基础台账写操作、运维审计及他人引文/已生效文献修改（403）** |
| `dev_ai` | `123456` | 研发人员 (`researcher`) | 科研智能体与文献综述组 | 用于演示跨团队笔记与团队提醒 403 越权拦截 |

## 4. 验收测试运行

```powershell
cd litreview
.\.venv\Scripts\python.exe -m pytest -v tests/
```
