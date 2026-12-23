<template>
  <div>
    <div class="page-header">
      <div>
        <h1>{{ auth.isLibrarian ? '全库治理总览与多维统计报表' : '团队研发看板与审核工作台' }}</h1>
        <p class="page-subtitle">
          {{
            auth.isLibrarian
              ? '文献管理员全局治理视角：按时间、状态、组织与分类多维分析，支持条件筛选、分页明细、同口径 Excel 导出与打印'
              : `团队负责人专属视角（${auth.user?.team_name || '本研发团队'}）：统筹本组标签修改申请、共享综述把关与多维产出统计报表`
          }}
        </p>
      </div>
      <div class="toolbar no-print">
        <select v-model="filters.team_id" class="select" style="width: 165px" @change="reloadAll(1)">
          <option :value="null">全部组织/团队</option>
          <option v-for="tm in teams" :key="tm.id" :value="tm.id">{{ tm.name }}</option>
        </select>
        <select v-model="filters.topic_id" class="select" style="width: 165px" @change="reloadAll(1)">
          <option :value="null">全部有效主题</option>
          <option v-for="t in topics" :key="t.id" :value="t.id">{{ t.name }}</option>
        </select>
        <select v-model="filters.workflow_status" class="select" style="width: 140px" @change="reloadAll(1)">
          <option value="">全部流程状态</option>
          <option value="indexed">已审核生效</option>
          <option value="pending_review">待审核标引</option>
          <option value="pending_tagging">待标引</option>
          <option value="tagged">已标引</option>
          <option value="rejected">已驳回</option>
          <option value="withdrawn">已撤回</option>
        </select>
        <input v-model.number="filters.year_from" type="number" class="input" style="width: 92px" placeholder="起始年" @change="reloadAll(1)" />
        <input v-model.number="filters.year_to" type="number" class="input" style="width: 92px" placeholder="截止年" @change="reloadAll(1)" />
        <button class="btn btn-emerald" @click="downloadExcel">导出 Excel 报表</button>
        <button class="btn" @click="printReport">打印报表</button>
      </div>
    </div>

    <!-- 角色专属顶部工作台：团队负责人看「待办审批中心」 -->
    <div v-if="auth.isTeamLead && stats" class="role-banner lead-banner no-print" style="margin-bottom: 18px">
      <div class="banner-head">
        <strong>本团队待办审核中心 · {{ auth.user?.team_name }}</strong>
        <div class="toolbar" style="gap: 8px">
          <div v-if="auth.user?.team_invite_code" class="lead-invite-box">
            <span>本组邀请码：<code>{{ auth.user.team_invite_code }}</code></span>
            <button class="btn btn-sm" @click="copyTeamInvite">{{ inviteCopied ? '已复制' : '复制' }}</button>
            <button class="btn btn-sm" :disabled="regenBusy" @click="regenTeamInvite">
              {{ regenBusy ? '重置中...' : '重置邀请码' }}
            </button>
          </div>
          <span class="badge badge-violet">点击卡片直达审核队列</span>
        </div>
      </div>
      <div class="grid-3">
        <button class="todo-tile" @click="router.push({ path: '/literatures', query: { workflow_status: 'pending_review' } })">
          <span class="todo-num" style="color: #d97706">{{ stats.kpi.pending_tag_proposals }}</span>
          <div>
            <strong>待管理员审核标签申请</strong>
            <small>已提交待文献管理员审核并回信的标签更改申请</small>
          </div>
        </button>
        <button class="todo-tile" @click="router.push('/synthesis')">
          <span class="todo-num" style="color: #7c3aed">{{ stats.kpi.pending_team_notes }}</span>
          <div>
            <strong>待审批本组综述与修改申请</strong>
            <small>组员提交的新发布审核与已共享笔记修改申请</small>
          </div>
        </button>
        <button class="todo-tile" @click="router.push({ path: '/literatures', query: { overdue_only: '1' } })">
          <span class="todo-num" style="color: #dc2626">{{ stats.kpi.overdue_literatures }}</span>
          <div>
            <strong>超期未标引预警</strong>
            <small>超过标引截止期限的待处理文献</small>
          </div>
        </button>
      </div>
    </div>

    <!-- 角色专属顶部工作台：文献管理员看「全库系统运维监控条」 -->
    <div v-if="auth.isLibrarian && health && stats" class="role-banner admin-banner no-print" style="margin-bottom: 18px">
      <div class="banner-head">
        <strong>全库基础设施与运维治理状态</strong>
        <div class="toolbar">
          <button class="btn btn-sm btn-primary" @click="router.push({ path: '/literatures', query: { workflow_status: 'pending_review' } })">
            审核标签申请 ({{ stats.kpi.pending_tag_proposals }})
          </button>
          <button class="btn btn-sm" @click="router.push('/master')">管理基础台账</button>
          <button class="btn btn-sm btn-emerald" @click="router.push('/audit')">异步任务与安全审计</button>
        </div>
      </div>
      <div class="grid-4">
        <div class="ops-chip"><span>数据库引擎</span><strong>{{ health.database_dialect }}</strong></div>
        <div class="ops-chip"><span>Redis 缓存与锁</span><strong>{{ health.cache_mode }}</strong></div>
        <div class="ops-chip"><span>APScheduler 定时作业</span><strong>{{ health.scheduler?.running ? `${health.scheduler.jobs.length} 项运行中` : '未启动' }}</strong></div>
        <div class="ops-chip"><span>AIScientist 6174</span><strong>{{ health.aiscientist?.server_online ? '在线联动' : '离线确定性兜底' }}</strong></div>
      </div>
    </div>

    <div class="grid-4" style="margin-bottom: 18px" v-if="stats">
      <div class="card kpi-card">
        <div class="kpi-label">有效文献总数</div>
        <div class="kpi-val">{{ stats.kpi.active_literatures }}</div>
        <div class="kpi-foot">
          已入 Whoosh 索引：<strong>{{ stats.kpi.indexed_literatures }}</strong>
          <span v-if="stats.kpi.withdrawn_literatures > 0" style="color: var(--amber)">
            （另有 {{ stats.kpi.withdrawn_literatures }} 篇已撤出检索）
          </span>
        </div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">可追溯引文关系</div>
        <div class="kpi-val" style="color: var(--accent)">{{ stats.kpi.active_citations }}</div>
        <div class="kpi-foot">作者 {{ stats.kpi.active_authors }} · 主题 {{ stats.kpi.active_topics }}</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">{{ auth.isLibrarian ? '全局活跃组织 / 团队' : '本团队笔记与综述' }}</div>
        <div class="kpi-val" style="color: var(--emerald)">
          {{ auth.isLibrarian ? stats.kpi.active_teams : stats.kpi.team_notes }}
        </div>
        <div class="kpi-foot">
          {{ auth.isLibrarian ? `待审标签申请 ${stats.kpi.pending_tag_proposals} 条（管理员不涉入私有笔记）` : `严格团队隔离 · 待审 ${stats.kpi.pending_team_notes} 条` }}
        </div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">超期未标引预警</div>
        <div class="kpi-val" :style="{ color: stats.kpi.overdue_literatures > 0 ? 'var(--amber)' : 'var(--emerald)' }">
          {{ stats.kpi.overdue_literatures }}
        </div>
        <div class="kpi-foot">定时扫描自动派发提醒</div>
      </div>
    </div>

    <!-- 维度 1 & 2：时间维度 + 分类（主题）维度 -->
    <div class="grid-2" style="margin-bottom: 18px">
      <div class="card">
        <div class="card-title">时间维度 · 文献发表年份演进趋势</div>
        <div ref="yearChartEl" style="height: 260px" />
      </div>
      <div class="card">
        <div class="card-title">分类维度 · 研究主题分布与热点聚焦</div>
        <div ref="topicChartEl" style="height: 260px" />
      </div>
    </div>

    <!-- 维度 3 & 4：组织（团队）维度 + 状态维度 -->
    <div class="grid-2" style="margin-bottom: 18px">
      <div class="card">
        <div class="card-title">组织维度 · 各研发团队文献归属分布</div>
        <div ref="teamChartEl" style="height: 250px" />
      </div>
      <div class="card">
        <div class="card-title">状态维度 · 业务流程状态分布（与业务规则同口径）</div>
        <div ref="statusChartEl" style="height: 250px" />
      </div>
    </div>

    <!-- 维度 5 & 6：高频核心方法 + 基准数据集 -->
    <div class="grid-2" style="margin-bottom: 18px">
      <div class="card">
        <div class="card-title">标引维度 · 高频核心方法 Top 8</div>
        <div ref="methodChartEl" style="height: 250px" />
      </div>
      <div class="card">
        <div class="card-title">标引维度 · 常用基准数据集 Top 8</div>
        <div ref="datasetChartEl" style="height: 250px" />
      </div>
    </div>

    <!-- 分页统计明细报表（严格与上方筛选条件及 Excel 导出同口径） -->
    <div class="card" style="margin-bottom: 18px">
      <div class="card-title">
        <span>统计明细报表（共 {{ reportMeta.total }} 篇 · 与看板及 Excel 导出口径 100% 一致）</span>
        <span class="badge badge-green">支持条件筛选 · 分页 · 打印</span>
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>ID</th>
              <th>文献标题 / DOI</th>
              <th>年份</th>
              <th>所属组织</th>
              <th>主题 / 方法 / 数据集</th>
              <th>流程 / 索引状态</th>
              <th>被引 / 施引</th>
              <th class="no-print">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in reportItems" :key="row.id">
              <td>#{{ row.id }}</td>
              <td style="max-width: 280px">
                <strong>{{ row.title }}</strong>
                <div style="font-size: 11.5px; color: var(--ink-500)">{{ row.doi || '无 DOI' }} · {{ row.venue || '-' }}</div>
              </td>
              <td>{{ row.year }}</td>
              <td><span class="badge badge-violet">{{ row.team_name }}</span></td>
              <td style="max-width: 240px">
                <div class="tag-list">
                  <span v-for="t in row.topics.slice(0, 2)" :key="t" class="badge badge-blue">{{ t }}</span>
                  <span v-for="m in row.methods.slice(0, 2)" :key="m" class="badge badge-green">{{ m }}</span>
                  <span v-for="d in row.datasets.slice(0, 1)" :key="d" class="badge">{{ d }}</span>
                </div>
              </td>
              <td>
                <span class="badge" :class="row.workflow_status === 'indexed' ? 'badge-green' : row.workflow_status === 'rejected' ? 'badge-rose' : 'badge-amber'">
                  {{ workflowStatusLabel(row.workflow_status) }}
                </span>
                <span class="badge" style="margin-left: 4px">{{ indexStatusLabel(row.index_status) }}</span>
              </td>
              <td>{{ row.cited_by_count }} / {{ row.citing_count }}</td>
              <td class="no-print">
                <button class="btn btn-sm" @click="selectedLitId = row.id">溯源</button>
              </td>
            </tr>
            <tr v-if="!reportItems.length">
              <td colspan="8" class="empty-state">当前筛选条件下暂无明细数据</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="pagination no-print">
        <span>共 {{ reportMeta.total }} 条 · 第 {{ reportMeta.page }} / {{ Math.max(reportMeta.pages, 1) }} 页</span>
        <div class="toolbar">
          <button class="btn btn-sm" :disabled="reportMeta.page <= 1" @click="loadReportItems(reportMeta.page - 1)">上一页</button>
          <button class="btn btn-sm" :disabled="reportMeta.page >= reportMeta.pages" @click="loadReportItems(reportMeta.page + 1)">下一页</button>
        </div>
      </div>
    </div>

    <!-- 高被引 Top 10 -->
    <div class="card" v-if="stats">
      <div class="card-title">
        <span>高被引奠基文献 Top 10（点击可溯源原文）</span>
        <span class="badge badge-blue">NetworkX 入度口径</span>
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>排名</th>
              <th>文献标题</th>
              <th>年份</th>
              <th>DOI</th>
              <th>被引次数</th>
              <th class="no-print">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(item, idx) in stats.top_cited" :key="item.id">
              <td><span class="badge badge-blue">#{{ idx + 1 }}</span></td>
              <td><strong>{{ item.title }}</strong></td>
              <td>{{ item.year }}</td>
              <td>{{ item.doi || '-' }}</td>
              <td><span class="badge badge-green">{{ item.cited_by_count }} 次</span></td>
              <td class="no-print">
                <button class="btn btn-sm" @click="selectedLitId = item.id">查看原文</button>
              </td>
            </tr>
            <tr v-if="!stats.top_cited.length">
              <td colspan="6" class="empty-state">暂无引文数据</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <LiteratureDetailModal :literature-id="selectedLitId" @close="selectedLitId = null" />
  </div>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { api } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import LiteratureDetailModal from '@/components/LiteratureDetailModal.vue'

const router = useRouter()
const auth = useAuthStore()
const stats = ref<any>(null)
const health = ref<any>(null)
const topics = ref<any[]>([])
const teams = ref<any[]>([])
const reportItems = ref<any[]>([])
const reportMeta = reactive({ total: 0, page: 1, pages: 1 })
const selectedLitId = ref<number | null>(null)
const filters = reactive<{
  team_id: number | null
  topic_id: number | null
  workflow_status: string
  year_from: number | null
  year_to: number | null
}>({
  team_id: null,
  topic_id: null,
  workflow_status: '',
  year_from: null,
  year_to: null,
})

const yearChartEl = ref<HTMLElement | null>(null)
const topicChartEl = ref<HTMLElement | null>(null)
const teamChartEl = ref<HTMLElement | null>(null)
const statusChartEl = ref<HTMLElement | null>(null)
const methodChartEl = ref<HTMLElement | null>(null)
const datasetChartEl = ref<HTMLElement | null>(null)
let charts: echarts.ECharts[] = []

const workflowStatusLabel = (s: string) =>
  ({
    pending_tagging: '待标引',
    pending_review: '待审核标引',
    tagged: '已标引',
    indexed: '已审核生效',
    withdrawn: '已撤回',
    rejected: '已驳回',
  }[s] || s)

const indexStatusLabel = (s: string) =>
  ({
    indexed: '已入索引',
    pending: '待建索引',
    failed: '索引失败',
    removed: '已移出索引',
  }[s] || s)

function buildFilterParams() {
  const params: Record<string, any> = {}
  if (filters.team_id) params.team_id = filters.team_id
  if (filters.topic_id) params.topic_id = filters.topic_id
  if (filters.workflow_status) params.workflow_status = filters.workflow_status
  if (filters.year_from) params.year_from = filters.year_from
  if (filters.year_to) params.year_to = filters.year_to
  return params
}

function disposeCharts() {
  charts.forEach((c) => c.dispose())
  charts = []
}

function renderCharts() {
  if (!stats.value) return
  disposeCharts()

  if (yearChartEl.value) {
    const c = echarts.init(yearChartEl.value)
    c.setOption({
      tooltip: { trigger: 'axis' },
      grid: { left: 42, right: 20, top: 20, bottom: 30 },
      xAxis: { type: 'category', data: stats.value.by_year.map((x: any) => String(x.year)) },
      yAxis: { type: 'value', minInterval: 1 },
      series: [{ type: 'bar', data: stats.value.by_year.map((x: any) => x.count), itemStyle: { color: auth.isLibrarian ? '#d97706' : '#2563eb', borderRadius: [6, 6, 0, 0] } }],
    })
    charts.push(c)
  }

  if (topicChartEl.value) {
    const c = echarts.init(topicChartEl.value)
    c.setOption({
      tooltip: { trigger: 'item' },
      series: [
        {
          type: 'pie',
          radius: ['42%', '72%'],
          data: stats.value.by_topic.map((x: any) => ({ name: x.name, value: x.count })),
          label: { fontSize: 12 },
        },
      ],
    })
    charts.push(c)
  }

  if (teamChartEl.value) {
    const c = echarts.init(teamChartEl.value)
    c.setOption({
      tooltip: { trigger: 'axis' },
      grid: { left: 130, right: 24, top: 14, bottom: 26 },
      xAxis: { type: 'value', minInterval: 1 },
      yAxis: { type: 'category', data: (stats.value.by_team || []).map((x: any) => x.team).reverse() },
      series: [{ type: 'bar', data: (stats.value.by_team || []).map((x: any) => x.count).reverse(), itemStyle: { color: '#0891b2', borderRadius: [0, 6, 6, 0] } }],
    })
    charts.push(c)
  }

  if (statusChartEl.value) {
    const c = echarts.init(statusChartEl.value)
    c.setOption({
      tooltip: { trigger: 'axis' },
      grid: { left: 45, right: 20, top: 20, bottom: 32 },
      xAxis: { type: 'category', data: stats.value.by_workflow_status.map((x: any) => workflowStatusLabel(x.status)) },
      yAxis: { type: 'value', minInterval: 1 },
      series: [{ name: '文献篇数', type: 'bar', data: stats.value.by_workflow_status.map((x: any) => x.count), itemStyle: { color: '#7c3aed', borderRadius: [6, 6, 0, 0] } }],
    })
    charts.push(c)
  }

  if (methodChartEl.value) {
    const c = echarts.init(methodChartEl.value)
    const topM = (stats.value.by_method || []).slice(0, 8)
    c.setOption({
      tooltip: { trigger: 'axis' },
      grid: { left: 115, right: 20, top: 14, bottom: 26 },
      xAxis: { type: 'value', minInterval: 1 },
      yAxis: { type: 'category', data: topM.map((x: any) => x.name).reverse() },
      series: [{ type: 'bar', data: topM.map((x: any) => x.count).reverse(), itemStyle: { color: '#059669', borderRadius: [0, 6, 6, 0] } }],
    })
    charts.push(c)
  }

  if (datasetChartEl.value) {
    const c = echarts.init(datasetChartEl.value)
    const topD = (stats.value.by_dataset || []).slice(0, 8)
    c.setOption({
      tooltip: { trigger: 'axis' },
      grid: { left: 130, right: 20, top: 14, bottom: 26 },
      xAxis: { type: 'value', minInterval: 1 },
      yAxis: { type: 'category', data: topD.map((x: any) => x.name).reverse() },
      series: [{ type: 'bar', data: topD.map((x: any) => x.count).reverse(), itemStyle: { color: '#2563eb', borderRadius: [0, 6, 6, 0] } }],
    })
    charts.push(c)
  }
}

async function loadStats() {
  const { data } = await api.get('/stats/dashboard', { params: buildFilterParams() })
  stats.value = data
  await nextTick()
  renderCharts()
}

async function loadReportItems(p = 1) {
  reportMeta.page = p
  const { data } = await api.get('/stats/report-items', {
    params: { ...buildFilterParams(), page: p, page_size: 10 },
  })
  reportItems.value = data.items || []
  reportMeta.total = data.total || 0
  reportMeta.pages = data.pages || 1
}

async function reloadAll(p = 1) {
  await Promise.all([loadStats(), loadReportItems(p)])
}

async function downloadExcel() {
  const resp = await api.get('/stats/export', { params: buildFilterParams(), responseType: 'blob' })
  const url = URL.createObjectURL(new Blob([resp.data]))
  const a = document.createElement('a')
  a.href = url
  a.download = '科技文献检索与综述统计报表.xlsx'
  a.click()
  URL.revokeObjectURL(url)
}

function printReport() {
  window.print()
}

const inviteCopied = ref(false)
const regenBusy = ref(false)

async function copyTeamInvite() {
  const code = auth.user?.team_invite_code || ''
  if (!code) return
  try {
    await navigator.clipboard.writeText(code)
    inviteCopied.value = true
    setTimeout(() => { inviteCopied.value = false }, 1800)
  } catch {
    // ignore clipboard fallback
  }
}

async function regenTeamInvite() {
  if (!auth.user?.team_id) return
  regenBusy.value = true
  try {
    const { data } = await api.post(`/teams/${auth.user.team_id}/regenerate-invite-code`)
    auth.setTeamInviteCode(data.invite_code)
  } finally {
    regenBusy.value = false
  }
}

onMounted(async () => {
  const [tRes, tmRes, hRes] = await Promise.all([
    api.get('/topics', { params: { page_size: 100, status: 'active' } }),
    api.get('/teams', { params: { page_size: 100, status: 'active' } }),
    api.get('/health'),
  ])
  topics.value = tRes.data.items || []
  teams.value = tmRes.data.items || []
  health.value = hRes.data
  await reloadAll(1)
  window.addEventListener('resize', renderCharts)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', renderCharts)
  disposeCharts()
})
</script>

<style scoped>
.kpi-card {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.kpi-label {
  font-size: 12.5px;
  color: var(--ink-500);
  font-weight: 600;
}
.kpi-val {
  font-size: 30px;
  font-weight: 800;
  letter-spacing: -0.02em;
}
.kpi-foot {
  font-size: 12px;
  color: var(--ink-500);
}
.role-banner {
  border-radius: 12px;
  padding: 16px 18px;
  border: 1px solid var(--border);
}
.lead-banner {
  background: linear-gradient(135deg, #f5f3ff 0%, #eff6ff 100%);
  border-color: #ddd6fe;
}
.admin-banner {
  background: linear-gradient(135deg, #fffbeb 0%, #f8fafc 100%);
  border-color: #fde68a;
}
.banner-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
  font-size: 14px;
}
.lead-invite-box {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 4px 10px;
  border-radius: 9px;
  background: #ffffff;
  border: 1px solid #ddd6fe;
  font-size: 12.5px;
  color: #5b21b6;
}
.lead-invite-box code {
  font-family: Consolas, monospace;
  font-weight: 800;
  color: #4c1d95;
  letter-spacing: 0.06em;
}
.todo-tile {
  display: flex;
  align-items: center;
  gap: 14px;
  text-align: left;
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 12px 14px;
  cursor: pointer;
  transition: all 0.15s;
}
.todo-tile:hover {
  border-color: #7c3aed;
  transform: translateY(-1px);
  box-shadow: var(--shadow-sm);
}
.todo-num {
  font-size: 26px;
  font-weight: 800;
  min-width: 34px;
}
.todo-tile strong {
  display: block;
  font-size: 13.5px;
  color: var(--ink-900);
}
.todo-tile small {
  display: block;
  font-size: 11.5px;
  color: var(--ink-500);
  margin-top: 2px;
}
.ops-chip {
  background: #fff;
  border: 1px solid #fde68a;
  border-radius: 9px;
  padding: 10px 12px;
}
.ops-chip span {
  display: block;
  font-size: 11.5px;
  color: var(--ink-500);
}
.ops-chip strong {
  display: block;
  margin-top: 4px;
  font-size: 13.5px;
  color: var(--ink-900);
}
</style>
