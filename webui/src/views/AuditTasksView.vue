<template>
  <div>
    <div class="page-header">
      <div>
        <h1>异步任务调度中心与安全审计日志</h1>
        <p class="page-subtitle">文献管理员专属运维视角：监控 ThreadPool 批导入、Celery 异步索引、Scheduled 增量同步与 ProcessPool 批量检索；支持失败重试、批次回滚与全量安全审计</p>
      </div>
      <div class="toolbar">
        <button v-if="auth.isLibrarian" class="btn btn-primary" :disabled="triggering || busyTaskId !== null" @click="triggerScheduled">
          {{ triggering ? '定时巡检执行中...' : '立即触发定时增量同步 & 超期扫描' }}
        </button>
        <button class="btn" :disabled="refreshing" @click="handleRefresh">
          {{ refreshing ? '刷新中...' : '刷新' }}
        </button>
      </div>
    </div>

    <div v-if="msg" class="alert" :class="msgKind" style="margin-bottom: 14px">{{ msg }}</div>

    <div class="grid-3" style="margin-bottom: 16px" v-if="health">
      <div class="card">
        <div class="field-label">数据库方言</div>
        <strong>{{ health.database_dialect }}</strong>
      </div>
      <div class="card">
        <div class="field-label">Redis 缓存与分布式锁模式</div>
        <span class="badge" :class="health.cache_mode === 'redis' ? 'badge-green' : 'badge-amber'">{{ health.cache_mode }}</span>
      </div>
      <div class="card">
        <div class="field-label">APScheduler 定时调度器</div>
        <span class="badge badge-green">{{ health.scheduler?.running ? '运行中' : '未启动' }}（{{ health.scheduler?.jobs?.length || 0 }} 个作业）</span>
      </div>
    </div>

    <!-- 异步任务列表（带筛选 + 分页） -->
    <div class="card" style="margin-bottom: 18px">
      <div class="card-title">
        <span>异步与并发批处理任务列表（共 {{ taskMeta.total }} 条）</span>
        <div class="toolbar">
          <select v-model="taskFilters.task_type" class="select" style="width: 160px" @change="loadTasks(1)">
            <option value="">全部任务类型</option>
            <option value="whoosh_index">全文索引构建</option>
            <option value="batch_import">文献批量导入</option>
            <option value="batch_search">多进程批量检索</option>
            <option value="scheduled_sync">定时增量同步</option>
          </select>
          <select v-model="taskFilters.status" class="select" style="width: 140px" @change="loadTasks(1)">
            <option value="">全部任务状态</option>
            <option value="succeeded">执行成功</option>
            <option value="partial_failed">部分失败</option>
            <option value="failed">执行失败</option>
            <option value="queued">排队等待中</option>
            <option value="running">正在执行</option>
            <option value="rolled_back">已批次回滚</option>
          </select>
          <button class="btn btn-sm btn-primary" @click="loadTasks(1)">筛选</button>
        </div>
      </div>

      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr><th>ID</th><th>任务类型</th><th>状态</th><th>总数 / 成功 / 失败</th><th>重试</th><th>结果摘要 / 错误</th><th>时间</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="tk in tasks" :key="tk.id">
              <td>#{{ tk.id }}</td>
              <td style="white-space: nowrap"><span class="badge badge-blue">{{ taskTypeLabel(tk.task_type) }}</span></td>
              <td style="white-space: nowrap">
                <span
                  class="badge"
                  :class="
                    tk.status === 'succeeded'
                      ? 'badge-green'
                      : tk.status === 'failed'
                        ? 'badge-rose'
                        : 'badge-amber'
                  "
                >
                  {{ taskStatusLabel(tk.status) }}
                </span>
              </td>
              <td style="white-space: nowrap">{{ tk.total_items }} / {{ tk.processed_items }} / {{ tk.failed_items }}</td>
              <td>{{ tk.retry_count }}</td>
              <td style="font-size: 12.5px; max-width: 340px; white-space: normal; word-break: break-word; line-height: 1.55">
                <div>{{ formatTaskSummary(tk) }}</div>
                <div v-if="tk.error_message" style="color: var(--rose); margin-top: 3px">错误：{{ tk.error_message }}</div>
              </td>
              <td style="white-space: nowrap; font-size: 12px">{{ (tk.created_at || '').slice(0, 19).replace('T', ' ') }}</td>
              <td>
                <div class="toolbar" style="gap: 6px">
                  <button
                    v-if="(tk.task_type === 'whoosh_index' || tk.task_type === 'scheduled_sync') && auth.isLibrarian"
                    class="btn btn-sm"
                    :disabled="busyTaskId !== null || triggering || tk.status === 'running' || tk.status === 'retrying'"
                    @click="retryTask(tk.id)"
                  >
                    {{ busyTaskId === tk.id && busyAction === 'retry' ? '重试中...' : '重试' }}
                  </button>
                  <button
                    v-if="tk.task_type === 'batch_import' && tk.status !== 'rolled_back' && auth.isLibrarian"
                    class="btn btn-sm btn-danger"
                    :disabled="busyTaskId !== null || triggering"
                    @click="rollbackTask(tk.id)"
                  >
                    {{ busyTaskId === tk.id && busyAction === 'rollback' ? '回滚中...' : '批次回滚' }}
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="!tasks.length">
              <td colspan="8" class="empty-state">暂无异步任务记录</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="pagination">
        <span>共 {{ taskMeta.total }} 条任务 · 第 {{ taskMeta.page }} / {{ Math.max(taskMeta.pages, 1) }} 页</span>
        <div class="toolbar">
          <button class="btn btn-sm" :disabled="taskMeta.page <= 1" @click="loadTasks(taskMeta.page - 1)">上一页</button>
          <button class="btn btn-sm" :disabled="taskMeta.page >= taskMeta.pages" @click="loadTasks(taskMeta.page + 1)">下一页</button>
        </div>
      </div>
    </div>

    <!-- 全局安全审计日志（严格文献管理员专属 + 筛选 + 分页） -->
    <div class="card">
      <div class="card-title">
        <span>关键操作与异常拦截安全审计日志（共 {{ logMeta.total }} 条）</span>
        <div class="toolbar">
          <input v-model="logFilters.username" class="input" style="width: 130px" placeholder="操作人账号" @keyup.enter="loadLogs(1)" />
          <input v-model="logFilters.action" class="input" style="width: 145px" placeholder="动作(如 access_denied)" @keyup.enter="loadLogs(1)" />
          <select v-model="logFilters.resource_type" class="select" style="width: 145px" @change="loadLogs(1)">
            <option value="">全部资源类型</option>
            <option value="literature">文献</option>
            <option value="citation">引文关系</option>
            <option value="note">团队笔记</option>
            <option value="topic">研究主题</option>
            <option value="author">论文作者</option>
            <option value="team">研发团队</option>
            <option value="saved_search">检索方案</option>
            <option value="async_task">异步任务</option>
            <option value="security_guard">安全拦截</option>
          </select>
          <button class="btn btn-sm btn-primary" @click="loadLogs(1)">查询</button>
          <span class="badge badge-amber">仅文献管理员专属</span>
        </div>
      </div>

      <div v-if="!auth.isLibrarian" class="alert alert-warn">
        当前角色（{{ auth.user?.role_label }}）无权查阅全局安全审计日志（已按 RBAC 严格隔离规则拦截）。
      </div>
      <template v-else>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr><th>时间</th><th>操作人</th><th>角色</th><th>动作</th><th>状态码</th><th>资源</th><th>详情</th><th>IP</th></tr>
            </thead>
            <tbody>
              <tr v-for="lg in logs" :key="lg.id">
                <td style="white-space: nowrap; font-size: 12px">{{ (lg.created_at || '').slice(0, 19).replace('T', ' ') }}</td>
                <td style="white-space: nowrap"><strong>{{ lg.username }}</strong></td>
                <td style="white-space: nowrap"><span class="badge">{{ roleLabel(lg.user_role) }}</span></td>
                <td style="white-space: nowrap"><span class="badge badge-blue">{{ actionLabel(lg.action) }}</span></td>
                <td>
                  <span class="badge" :class="lg.status_code >= 400 ? 'badge-rose' : 'badge-green'">{{ lg.status_code }}</span>
                </td>
                <td style="white-space: nowrap">{{ resourceLabel(lg.resource_type) }} {{ lg.resource_id ? `#${lg.resource_id}` : '' }}</td>
                <td style="word-break: break-word">{{ lg.detail }}</td>
                <td style="white-space: nowrap">{{ lg.ip_address }}</td>
              </tr>
              <tr v-if="!logs.length">
                <td colspan="8" class="empty-state">暂无匹配的审计日志</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="pagination">
          <span>共 {{ logMeta.total }} 条审计记录 · 第 {{ logMeta.page }} / {{ Math.max(logMeta.pages, 1) }} 页</span>
          <div class="toolbar">
            <button class="btn btn-sm" :disabled="logMeta.page <= 1" @click="loadLogs(logMeta.page - 1)">上一页</button>
            <button class="btn btn-sm" :disabled="logMeta.page >= logMeta.pages" @click="loadLogs(logMeta.page + 1)">下一页</button>
          </div>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { api, extractError } from '@/api/client'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const health = ref<any>(null)
const tasks = ref<any[]>([])
const logs = ref<any[]>([])
const msg = ref('')
const msgKind = ref<'alert-success' | 'alert-error' | 'alert-info'>('alert-success')
const busyTaskId = ref<number | null>(null)
const busyAction = ref<'retry' | 'rollback' | null>(null)
const triggering = ref(false)
const refreshing = ref(false)

const taskFilters = reactive({ task_type: '', status: '' })
const taskMeta = reactive({ total: 0, page: 1, pages: 1 })
const logFilters = reactive({ username: '', action: '', resource_type: '' })
const logMeta = reactive({ total: 0, page: 1, pages: 1 })

const taskTypeLabel = (t: string) =>
  ({
    whoosh_index: '全文索引构建',
    batch_import: '文献批量导入',
    batch_search: '多进程批量检索',
    scheduled_sync: '定时增量同步',
  }[t] || t)

const taskStatusLabel = (s: string) =>
  ({
    succeeded: '执行成功',
    partial_failed: '部分失败',
    failed: '执行失败',
    queued: '排队等待中',
    running: '正在执行',
    retrying: '重试中',
    rolled_back: '已批次回滚',
  }[s] || s)

const roleLabel = (r: string) =>
  ({
    librarian: '文献管理员',
    team_lead: '团队负责人',
    researcher: '研发人员',
    system: '系统调度',
  }[r] || r || '-')

const resourceLabel = (r: string) =>
  ({
    literature: '文献',
    citation: '引文关系',
    note: '团队笔记',
    topic: '研究主题',
    author: '论文作者',
    team: '研发团队',
    saved_search: '检索方案',
    async_task: '异步任务',
    security_guard: '安全拦截',
    auth: '身份认证',
    report: '统计报表',
    synthesis: '综述生成',
  }[r] || r || '-')

const actionLabel = (a: string) =>
  ({
    login: '账号登录',
    register: '账号注册',
    join_team: '邀请码加团',
    regenerate_invite_code: '重置邀请码',
    access_denied: '越权拦截',
    create_literature: '新增文献',
    update: '更新元数据',
    tag_literature: '修改正式标签',
    submit_tag_proposal: '申请修改标签',
    workflow_approve: '审核通过',
    workflow_reject: '审核驳回',
    workflow_withdraw: '撤回操作',
    workflow_reopen: '重开标引',
    workflow_submit: '提交审核',
    batch_import_literatures: '批量导入文献',
    batch_search: '多进程批量检索',
    reindex_all: '全量重建索引',
    retry_task: '重试异步任务',
    rollback_task: '批次回滚',
    trigger_scheduled: '触发定时同步',
    export_report: '导出Excel报表',
    create_note: '新建笔记',
    update_note: '编辑笔记',
    toggle_status: '切换启停',
    delete_author: '删除作者',
    delete_topic: '删除主题',
    delete_team: '删除团队',
    delete_literature: '彻底删除文献',
  }[a] || a)

function formatTaskSummary(tk: any): string {
  const s = tk.result_summary || {}
  if (tk.task_type === 'batch_search') {
    const modeTxt = s.mode === 'multiprocess' ? '多进程并行' : s.mode ? `回退模式(${s.mode})` : '并行检索'
    const workers = s.workers ?? '-'
    const ms = s.total_elapsed_ms !== undefined ? `${s.total_elapsed_ms} ms` : '-'
    return `${modeTxt}（${workers} 进程），共完成 ${tk.processed_items ?? tk.total_items} 条查询，总耗时 ${ms}`
  }
  if (tk.task_type === 'whoosh_index') {
    if (s.dispatch_mode === 'celery' && s.indexed_count === undefined) {
      return `已派发至 Celery 异步队列执行（任务 ID：${String(s.celery_task_id || '').slice(0, 8)}）`
    }
    const cnt = s.indexed_count ?? tk.processed_items ?? 0
    const ids: number[] = Array.isArray(s.literature_ids) ? s.literature_ids : []
    if (ids.length === 0) return `已完成 ${cnt} 篇文献的全文索引更新`
    if (ids.length <= 3) return `已为 ${cnt} 篇文献建立全文索引（${ids.map((id) => `#${id}`).join('、')}）`
    return `已为 ${cnt} 篇文献建立全文索引（${ids.slice(0, 3).map((id) => `#${id}`).join('、')} 等共 ${cnt} 篇）`
  }
  if (tk.task_type === 'batch_import') {
    const ins = s.inserted ?? tk.processed_items ?? 0
    const dup = s.duplicates ?? 0
    const err = s.errors ?? tk.failed_items ?? 0
    const base = `新增入库 ${ins} 篇，去重跳过 ${dup} 篇，失败 ${err} 篇`
    return tk.status === 'rolled_back' ? `${base}（当前批次已回滚并移出索引）` : base
  }
  if (tk.task_type === 'scheduled_sync') {
    const synced = s.synced ?? tk.processed_items ?? 0
    return synced > 0 ? `定时增量同步完成，共补建 ${synced} 篇文献索引` : '定时巡检完成，全库索引均为最新，无需补建'
  }
  if (!s || Object.keys(s).length === 0) return '已完成处理'
  return JSON.stringify(s)
}

function notify(t: string, kind: 'success' | 'error' | 'info' = 'success') {
  msg.value = t
  msgKind.value = kind === 'error' ? 'alert-error' : kind === 'info' ? 'alert-info' : 'alert-success'
}

async function loadTasks(p = 1) {
  taskMeta.page = p
  const params: Record<string, any> = { page: p, page_size: 12 }
  if (taskFilters.task_type) params.task_type = taskFilters.task_type
  if (taskFilters.status) params.status = taskFilters.status
  const { data } = await api.get('/tasks', { params })
  tasks.value = data.items || []
  taskMeta.total = data.total || 0
  taskMeta.pages = data.pages || 1
}

async function loadLogs(p = 1) {
  if (!auth.isLibrarian) return
  logMeta.page = p
  const params: Record<string, any> = { page: p, page_size: 15 }
  if (logFilters.username.trim()) params.username = logFilters.username.trim()
  if (logFilters.action.trim()) params.action = logFilters.action.trim()
  if (logFilters.resource_type) params.resource_type = logFilters.resource_type
  const { data } = await api.get('/audit-logs', { params })
  logs.value = data.items || []
  logMeta.total = data.total || 0
  logMeta.pages = data.pages || 1
}

async function loadAll() {
  try {
    const [hRes] = await Promise.all([api.get('/health'), loadTasks(taskMeta.page), loadLogs(logMeta.page)])
    health.value = hRes.data
  } catch (err) {
    notify(extractError(err), 'error')
  }
}

async function handleRefresh() {
  if (refreshing.value) return
  refreshing.value = true
  try {
    await loadAll()
  } finally {
    refreshing.value = false
  }
}

async function retryTask(id: number) {
  if (busyTaskId.value !== null) return
  busyTaskId.value = id
  busyAction.value = 'retry'
  notify(`正在执行任务 #${id} 重试（写入 Whoosh 索引中，请稍候）...`, 'info')
  try {
    const { data } = await api.post(`/tasks/${id}/retry`, null, { timeout: 120000 })
    const cnt = data?.result?.indexed_count ?? data?.result?.synced ?? ''
    notify(`任务 #${id} 重试成功${cnt !== '' ? `（已处理 ${cnt} 篇，累计重试 ${data.retry_count} 次）` : ''}`, 'success')
    await loadAll()
  } catch (err) {
    notify(extractError(err), 'error')
    await loadAll()
  } finally {
    busyTaskId.value = null
    busyAction.value = null
  }
}

async function rollbackTask(id: number) {
  if (busyTaskId.value !== null) return
  busyTaskId.value = id
  busyAction.value = 'rollback'
  notify(`正在执行批次任务 #${id} 回滚（停用该批文献并移出索引，请稍候）...`, 'info')
  try {
    const { data } = await api.post(`/tasks/${id}/rollback`, null, { timeout: 120000 })
    notify(`批次任务 #${id} 已回滚，共撤回停用 ${data.rolled_back_count} 篇文献并移出 Whoosh 索引`, 'success')
    await loadAll()
  } catch (err) {
    notify(extractError(err), 'error')
    await loadAll()
  } finally {
    busyTaskId.value = null
    busyAction.value = null
  }
}

async function triggerScheduled() {
  if (triggering.value) return
  triggering.value = true
  notify('正在执行定时增量索引同步与超期扫描，请稍候...', 'info')
  try {
    const { data } = await api.post('/tasks/trigger-scheduled', null, { timeout: 120000 })
    notify(`定时任务执行完成：增量同步索引 ${data.incremental_sync.synced} 篇，新增超期标记 ${data.overdue_scan.overdue_marked} 篇`, 'success')
    await loadAll()
  } catch (err) {
    notify(extractError(err), 'error')
  } finally {
    triggering.value = false
  }
}

onMounted(loadAll)
</script>
