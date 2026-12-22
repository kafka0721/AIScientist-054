<template>
  <div>
    <div class="page-header">
      <div>
        <h1>{{ auth.isLibrarian ? 'NetworkX 引文网络质检与全生命周期治理' : 'NetworkX 引文网络分析与技术演进路径' }}</h1>
        <p class="page-subtitle">
          {{
            auth.isLibrarian
              ? '节点大小映射 PageRank 影响力、颜色区分研究社区；文献管理员统一负责公共引文关系的新增、编辑、撤回/恢复、启停、两段式安全删除与批量导入'
              : '节点大小映射 PageRank 影响力、颜色区分研究社区；公共引文网络由文献管理员统一维护，当前支持交互式图谱探索、最短演进路径追踪、年度脉络查看与原文页码溯源'
          }}
        </p>
      </div>
      <div class="toolbar">
        <select v-model="topicId" class="select" style="width: 170px" @change="loadGraph">
          <option :value="null">全库引文网络</option>
          <option v-for="t in topics" :key="t.id" :value="t.id">{{ t.name }}</option>
        </select>
        <input v-model.number="yearFrom" type="number" class="input" style="width: 88px" placeholder="起始年" @change="loadGraph" />
        <input v-model.number="yearTo" type="number" class="input" style="width: 88px" placeholder="截止年" @change="loadGraph" />
        <button v-if="auth.isLibrarian" class="btn btn-emerald" @click="openBatchModal">批量导入引文</button>
        <button v-if="auth.isLibrarian" class="btn btn-primary" @click="openAddModal">+ 新增可追溯引文边</button>
      </div>
    </div>

    <div v-if="notice" class="alert" :class="noticeErr ? 'alert-error' : 'alert-success'" style="margin-bottom: 14px">{{ notice }}</div>

    <div class="grid-4" style="margin-bottom: 16px" v-if="graphData">
      <div class="card"><div class="field-label">图谱文献节点</div><strong style="font-size: 24px">{{ graphData.summary.node_count }}</strong></div>
      <div class="card"><div class="field-label">可追溯引文边</div><strong style="font-size: 24px; color: var(--accent)">{{ graphData.summary.edge_count }}</strong></div>
      <div class="card"><div class="field-label">自动识别研究社区</div><strong style="font-size: 24px; color: var(--emerald)">{{ graphData.summary.community_count }}</strong></div>
      <div class="card"><div class="field-label">网络密度 / 连通分量</div><strong style="font-size: 22px">{{ graphData.summary.density }} / {{ graphData.summary.weak_components }}</strong></div>
    </div>

    <div class="grid-2" style="grid-template-columns: 1.45fr 0.85fr; margin-bottom: 18px">
      <div class="card">
        <div class="card-title">
          <span>交互式引文网络图（点击节点查原文，点击边查引证摘录）</span>
          <span class="badge badge-blue">ECharts + NetworkX</span>
        </div>
        <div ref="graphEl" style="height: 460px" />
      </div>

      <div style="display: flex; flex-direction: column; gap: 16px">
        <div class="card">
          <div class="card-title">选中节点 / 引文边原文溯源</div>
          <div v-if="selectedEdge" class="alert alert-success">
            <div><strong>{{ selectedEdge.source_title }}</strong></div>
            <div style="margin: 4px 0"><span class="badge badge-blue">{{ selectedEdge.relation_type }}</span> · 原文第 <strong>{{ selectedEdge.page_number }}</strong> 页</div>
            <div>→ <strong>{{ selectedEdge.target_title }}</strong></div>
            <p style="margin: 8px 0 6px; font-size: 12.5px">引证上下文：{{ selectedEdge.context_snippet }}</p>
            <div class="toolbar">
              <button class="btn btn-sm btn-primary" @click="openOrigin(selectedEdge.source, selectedEdge.page_number, selectedEdge.context_snippet)">查看施引原文</button>
              <button class="btn btn-sm" @click="openOrigin(selectedEdge.target, 1, '')">查看被引原文</button>
              <button v-if="canManageEdge(selectedEdge)" class="btn btn-sm btn-danger" @click="openWithdrawModal(selectedEdge)">撤回此引文</button>
            </div>
          </div>
          <div v-else class="empty-state" style="padding: 18px">点击左侧图谱中的连线或下方引文表，即可查看精确页码与引证上下文</div>
        </div>

        <div class="card">
          <div class="card-title">两点技术演进路径追踪</div>
          <div class="toolbar" style="margin-bottom: 10px">
            <select v-model="pathSource" class="select" style="flex: 1">
              <option :value="null">起点文献（如最新方法）</option>
              <option v-for="n in graphData?.nodes || []" :key="n.id" :value="n.id">[{{ n.year }}] #{{ n.id }} {{ n.short_title }}</option>
            </select>
            <select v-model="pathTarget" class="select" style="flex: 1">
              <option :value="null">终点文献（如奠基论文）</option>
              <option v-for="n in graphData?.nodes || []" :key="n.id" :value="n.id">[{{ n.year }}] #{{ n.id }} {{ n.short_title }}</option>
            </select>
            <button class="btn btn-primary btn-sm" @click="queryPath">查找路径</button>
          </div>
          <div v-if="pathResult">
            <div v-if="pathResult.found">
              <div class="badge badge-green" style="margin-bottom: 8px">已连通 · {{ pathResult.hops }} 跳演进路径</div>
              <div v-for="(st, i) in pathResult.steps" :key="i" class="path-step">
                <div><strong>#{{ st.from_id }}</strong> ({{ st.from_year }}) <span class="badge">{{ st.relation_type }} · P.{{ st.page_number }}</span> → <strong>#{{ st.to_id }}</strong> ({{ st.to_year }})</div>
                <div style="font-size: 12px; color: var(--ink-600); margin-top: 3px">{{ st.context_snippet }}</div>
              </div>
            </div>
            <div v-else class="alert alert-warn">{{ pathResult.message }}</div>
          </div>
        </div>
      </div>
    </div>

    <!-- 技术演进年度时间轴（NetworkX 中心性脉络） -->
    <div class="card" style="margin-bottom: 18px" v-if="graphData?.timeline?.length">
      <div class="card-title">
        <span>技术演进年度脉络时间轴（按年度展示核心高被引节点）</span>
        <span class="badge badge-violet">{{ graphData.timeline.length }} 个年份阶段</span>
      </div>
      <div class="timeline-row">
        <div v-for="yr in graphData.timeline" :key="yr.year" class="tl-col">
          <div class="tl-year">{{ yr.year }} 年 <span class="badge badge-blue">{{ yr.count }} 篇</span></div>
          <button
            v-for="kp in yr.key_papers"
            :key="kp.id"
            class="tl-item"
            @click="openOrigin(kp.id, 1, '')"
          >
            <strong>#{{ kp.id }}</strong> {{ kp.title.slice(0, 26) }}{{ kp.title.length > 26 ? '...' : '' }}
            <small>被引 {{ kp.in_degree }} · PR {{ kp.pagerank }}</small>
          </button>
        </div>
      </div>
    </div>

    <!-- 引文台账明细表（对接 GET /api/citations：条件筛选 + 分页 + 编辑/撤回/恢复/停用/流转记录） -->
    <div class="card">
      <div class="card-title">
        <span>可追溯引文关系明细台账（共 {{ listMeta.total }} 条）</span>
        <div class="toolbar">
          <select v-model="listFilters.relation_type" class="select" style="width: 145px" @change="loadCitationTable(1)">
            <option value="">全部关系类型</option>
            <option value="builds_on">builds_on</option>
            <option value="extends">extends</option>
            <option value="compares">compares</option>
            <option value="contradicts">contradicts</option>
            <option value="survey">survey</option>
          </select>
          <select v-model="listFilters.workflow_status" class="select" style="width: 135px" @change="loadCitationTable(1)">
            <option value="">全部流转状态</option>
            <option value="active">生效 (active)</option>
            <option value="withdrawn">已撤回 (withdrawn)</option>
          </select>
          <select v-model="listFilters.status" class="select" style="width: 120px" @change="loadCitationTable(1)">
            <option value="">全部启停</option>
            <option value="active">启用</option>
            <option value="disabled">停用</option>
          </select>
          <button class="btn btn-sm btn-primary" @click="loadCitationTable(1)">筛选</button>
        </div>
      </div>

      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>ID</th>
              <th>施引文献</th>
              <th>关系</th>
              <th>被引文献</th>
              <th>页码与原文摘录</th>
              <th>状态 / 版本</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="e in tableRows" :key="e.id">
              <td>#{{ e.id }}</td>
              <td style="max-width: 210px">#{{ e.citing_literature_id }} {{ e.citing_title }}</td>
              <td><span class="badge badge-blue">{{ e.relation_type }}</span></td>
              <td style="max-width: 210px">#{{ e.cited_literature_id }} {{ e.cited_title }}</td>
              <td style="max-width: 290px"><span class="badge">P.{{ e.page_number }}</span> {{ e.context_snippet }}</td>
              <td>
                <div class="tag-list">
                  <span class="badge" :class="e.workflow_status === 'active' ? 'badge-green' : 'badge-amber'">{{ e.workflow_status }}</span>
                  <span v-if="e.status === 'disabled'" class="badge badge-rose">已停用</span>
                  <span class="badge">v{{ e.version }}</span>
                </div>
              </td>
              <td>
                <div class="toolbar" style="gap: 5px">
                  <button class="btn btn-sm" @click="openOrigin(e.citing_literature_id, e.page_number, e.context_snippet)">溯源</button>
                  <button class="btn btn-sm" @click="openTransitions(e)">记录</button>
                  <button v-if="canManageEdge(e)" class="btn btn-sm" @click="openEditModal(e)">编辑</button>
                  <button v-if="canManageEdge(e)" class="btn btn-sm" @click="openWithdrawModal(e)">
                    {{ e.workflow_status === 'active' ? '撤回' : '恢复' }}
                  </button>
                  <button
                    v-if="auth.isLibrarian"
                    class="btn btn-sm"
                    :class="e.status === 'active' ? 'btn-danger' : 'btn-emerald'"
                    @click="toggleEdgeStatus(e)"
                  >
                    {{ e.status === 'active' ? '停用' : '启用' }}
                  </button>
                  <button
                    v-if="auth.isLibrarian && e.status === 'disabled'"
                    class="btn btn-sm btn-danger"
                    @click="openDeleteModal(e)"
                  >
                    彻底删除
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="!tableRows.length">
              <td colspan="7" class="empty-state">暂无匹配的引文记录</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="pagination">
        <span>共 {{ listMeta.total }} 条引文 · 第 {{ listMeta.page }} / {{ Math.max(listMeta.pages, 1) }} 页</span>
        <div class="toolbar">
          <button class="btn btn-sm" :disabled="listMeta.page <= 1" @click="loadCitationTable(listMeta.page - 1)">上一页</button>
          <button class="btn btn-sm" :disabled="listMeta.page >= listMeta.pages" @click="loadCitationTable(listMeta.page + 1)">下一页</button>
        </div>
      </div>
    </div>

    <!-- 新增 / 编辑引文弹窗 -->
    <div v-if="showEdgeModal" class="modal-backdrop" @click.self="showEdgeModal = false">
      <div class="modal-box">
        <div class="modal-head">
          <span>{{ editingEdge ? `编辑引文关系 #${editingEdge.id}（v${editingEdge.version}）` : '新增可追溯引文关系' }}</span>
          <button class="btn btn-sm" @click="showEdgeModal = false">关闭</button>
        </div>
        <div class="modal-body">
          <div class="grid-2" v-if="!editingEdge">
            <div>
              <label class="field-label">施引文献（引用方）*</label>
              <select v-model="edgeForm.citing_literature_id" class="select">
                <option v-for="n in graphData?.nodes || []" :key="n.id" :value="n.id">#{{ n.id }} [{{ n.year }}] {{ n.short_title }}</option>
              </select>
            </div>
            <div>
              <label class="field-label">被引文献（被引用方）*</label>
              <select v-model="edgeForm.cited_literature_id" class="select">
                <option v-for="n in graphData?.nodes || []" :key="n.id" :value="n.id">#{{ n.id }} [{{ n.year }}] {{ n.short_title }}</option>
              </select>
            </div>
          </div>
          <div class="grid-2">
            <div>
              <label class="field-label">引文关系类型</label>
              <select v-model="edgeForm.relation_type" class="select">
                <option value="builds_on">builds_on（基于/沿用）</option>
                <option value="extends">extends（改进/扩展）</option>
                <option value="compares">compares（对比基准）</option>
                <option value="contradicts">contradicts（质疑/矛盾）</option>
                <option value="survey">survey（综述引用）</option>
              </select>
            </div>
            <div>
              <label class="field-label">施引原文页码 *</label>
              <input v-model.number="edgeForm.page_number" type="number" min="1" class="input" />
            </div>
          </div>
          <div>
            <label class="field-label">原文引用上下文摘录（必填，确保每条引文可追溯）*</label>
            <textarea v-model="edgeForm.context_snippet" class="textarea" placeholder="粘贴或概括原文中的引用语境，至少 4 个字符" />
          </div>
          <div v-if="editingEdge">
            <label class="field-label">修改意见（写入状态流转历史）</label>
            <input v-model="edgeForm.comment" class="input" placeholder="如：核对原文后修正页码与上下文摘录" />
          </div>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="showEdgeModal = false">取消</button>
          <button class="btn btn-primary" :disabled="submitting" @click="submitEdge">保存引文</button>
        </div>
      </div>
    </div>

    <!-- 撤回 / 恢复引文意见弹窗 -->
    <div v-if="withdrawTarget" class="modal-backdrop" @click.self="withdrawTarget = null">
      <div class="modal-box" style="max-width: 480px">
        <div class="modal-head">
          <span>{{ withdrawTarget.workflow_status === 'withdrawn' ? '恢复引文关系' : '撤回引文关系' }} #{{ withdrawTarget.id }}</span>
          <button class="btn btn-sm" @click="withdrawTarget = null">关闭</button>
        </div>
        <div class="modal-body">
          <div>
            <label class="field-label">操作意见（记录操作人、时间与理由）</label>
            <input v-model="withdrawComment" class="input" placeholder="如：原文页码待重新核验，暂撤回该边" />
          </div>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="withdrawTarget = null">取消</button>
          <button class="btn btn-danger" :disabled="submitting" @click="confirmWithdraw">确认执行</button>
        </div>
      </div>
    </div>

    <!-- 引文流转历史弹窗 -->
    <div v-if="transitionTarget" class="modal-backdrop" @click.self="transitionTarget = null">
      <div class="modal-box" style="max-width: 640px">
        <div class="modal-head">
          <span>引文 #{{ transitionTarget.id }} 状态流转记录（操作人 · 时间 · 意见）</span>
          <button class="btn btn-sm" @click="transitionTarget = null">关闭</button>
        </div>
        <div class="modal-body">
          <div v-for="tr in edgeTransitions" :key="tr.id" class="tr-row">
            <span class="badge badge-blue">{{ tr.action }}</span>
            <span>{{ tr.from_status || '初始' }} → {{ tr.to_status }}</span>
            <span>操作人：{{ tr.operator_name }}</span>
            <span class="badge">{{ (tr.created_at || '').slice(0, 19).replace('T', ' ') }}</span>
            <span style="color: var(--ink-600)">意见：{{ tr.comment || '无' }}</span>
          </div>
          <div v-if="!edgeTransitions.length" class="empty-state">暂无状态流转记录</div>
        </div>
        <div class="modal-foot">
          <button class="btn btn-sm" @click="transitionTarget = null">关闭</button>
        </div>
      </div>
    </div>

    <!-- 批量导入引文弹窗 -->
    <div v-if="showBatchModal" class="modal-backdrop" @click.self="showBatchModal = false">
      <div class="modal-box" style="max-width: 640px">
        <div class="modal-head">
          <span>批量导入可追溯引文关系（自动去重 + 必填原文语境校验）</span>
          <button class="btn btn-sm" @click="showBatchModal = false">关闭</button>
        </div>
        <div class="modal-body">
          <div class="alert alert-info">每条引文必须包含 <code>citing_literature_id</code>、<code>cited_literature_id</code>、<code>page_number</code> 与 <code>context_snippet</code>（≥4 字符）。</div>
          <textarea v-model="batchJsonText" class="textarea" style="min-height: 170px; font-family: monospace; font-size: 12px" />
        </div>
        <div class="modal-foot">
          <button class="btn" @click="showBatchModal = false">取消</button>
          <button class="btn btn-emerald" :disabled="submitting" @click="submitBatchImport">开始批量导入</button>
        </div>
      </div>
    </div>

    <!-- 两段式安全物理删除引文确认弹窗（仅文献管理员对已停用引文可用） -->
    <div v-if="deleteTarget" class="modal-backdrop" @click.self="deleteTarget = null">
      <div class="modal-box" style="max-width: 500px">
        <div class="modal-head">
          <span>彻底删除引文关系 #{{ deleteTarget.id }}</span>
          <button class="btn btn-sm" @click="deleteTarget = null">关闭</button>
        </div>
        <div class="modal-body">
          <div class="alert alert-error">
            该引文当前已处于「已停用」状态，执行彻底删除后将从数据库永久移除且不可恢复，并记入安全审计日志。
          </div>
          <div style="font-size: 13px; color: var(--ink-700); line-height: 1.6">
            <div><strong>施引文献：</strong>#{{ deleteTarget.citing_literature_id }} {{ deleteTarget.citing_title }}</div>
            <div><strong>被引文献：</strong>#{{ deleteTarget.cited_literature_id }} {{ deleteTarget.cited_title }}</div>
            <div><strong>引证关系：</strong>{{ deleteTarget.relation_type }}（P.{{ deleteTarget.page_number }}）</div>
          </div>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="deleteTarget = null">取消</button>
          <button class="btn btn-danger" :disabled="submitting" @click="confirmDeleteEdge">
            {{ submitting ? '删除中...' : '确认彻底删除' }}
          </button>
        </div>
      </div>
    </div>

    <LiteratureDetailModal :literature-id="detailLitId" :highlight-page="detailPage" :highlight-quote="detailQuote" @close="detailLitId = null" />
  </div>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import * as echarts from 'echarts'
import { api, extractError } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import LiteratureDetailModal from '@/components/LiteratureDetailModal.vue'

const auth = useAuthStore()
const topics = ref<any[]>([])
const topicId = ref<number | null>(null)
const yearFrom = ref<number | null>(null)
const yearTo = ref<number | null>(null)
const graphData = ref<any>(null)
const selectedEdge = ref<any>(null)
const pathSource = ref<number | null>(null)
const pathTarget = ref<number | null>(null)
const pathResult = ref<any>(null)
const showEdgeModal = ref(false)
const editingEdge = ref<any>(null)
const edgeIdemKey = ref('')
const showBatchModal = ref(false)
const batchIdemKey = ref('')
const batchJsonText = ref('')
const withdrawTarget = ref<any>(null)
const withdrawComment = ref('')
const deleteTarget = ref<any>(null)
const transitionTarget = ref<any>(null)
const edgeTransitions = ref<any[]>([])
const submitting = ref(false)
const notice = ref('')
const noticeErr = ref(false)
const detailLitId = ref<number | null>(null)
const detailPage = ref(1)
const detailQuote = ref('')

const tableRows = ref<any[]>([])
const listFilters = reactive({ relation_type: '', workflow_status: '', status: '' })
const listMeta = reactive({ total: 0, page: 1, pages: 1 })

const edgeForm = reactive({
  citing_literature_id: 1,
  cited_literature_id: 2,
  relation_type: 'extends',
  page_number: 2,
  context_snippet: '',
  comment: '',
})

const graphEl = ref<HTMLElement | null>(null)
let chart: echarts.ECharts | null = null
const palette = ['#2563eb', '#059669', '#7c3aed', '#d97706', '#dc2626', '#0891b2']

function toast(msg: string, isErr = false) {
  notice.value = msg
  noticeErr.value = isErr
}

function canManageEdge(_edge: any): boolean {
  return auth.isLibrarian
}

function renderGraph() {
  if (!graphEl.value || !graphData.value) return
  chart?.dispose()
  chart = echarts.init(graphEl.value)
  const nodes = graphData.value.nodes.map((n: any) => ({
    id: String(n.id),
    name: `#${n.id} (${n.year}) ${n.short_title}`,
    value: n.pagerank,
    symbolSize: Math.max(22, Math.min(54, 22 + n.in_degree * 7)),
    category: n.community,
    itemStyle: { color: palette[n.community % palette.length] },
    rawNode: n,
  }))
  const links = graphData.value.edges.map((e: any) => ({
    source: String(e.source),
    target: String(e.target),
    label: { show: false, formatter: e.relation_type },
    lineStyle: {
      curveness: 0.14,
      width: e.relation_type === 'contradicts' ? 2.5 : 1.6,
      color: e.relation_type === 'contradicts' ? '#dc2626' : '#94a3b8',
    },
    rawEdge: e,
  }))
  const categories = Array.from(new Set(graphData.value.nodes.map((n: any) => n.community))).map((c) => ({
    name: `社区 ${Number(c) + 1}`,
  }))

  chart.setOption({
    tooltip: {
      formatter: (p: any) => {
        if (p.dataType === 'node') {
          const n = p.data.rawNode
          return `<strong>${n.title}</strong><br/>年份: ${n.year} · 入度: ${n.in_degree} · PageRank: ${n.pagerank}`
        }
        const e = p.data.rawEdge
        return `<strong>${e.relation_type}</strong> (P.${e.page_number})<br/>${e.context_snippet}`
      },
    },
    legend: [{ data: categories.map((c) => c.name), bottom: 0 }],
    series: [
      {
        type: 'graph',
        layout: 'force',
        roam: true,
        draggable: true,
        edgeSymbol: ['none', 'arrow'],
        edgeSymbolSize: 8,
        data: nodes,
        links,
        categories,
        label: { show: true, position: 'right', fontSize: 11, formatter: (p: any) => `#${p.data.rawNode.id}` },
        force: { repulsion: 260, edgeLength: [70, 140] },
      },
    ],
  })

  chart.on('click', (params: any) => {
    if (params.dataType === 'edge') {
      selectedEdge.value = params.data.rawEdge
    } else if (params.dataType === 'node') {
      openOrigin(params.data.rawNode.id, 1, '')
    }
  })
}

async function loadGraph() {
  const params: Record<string, any> = {}
  if (topicId.value) params.topic_id = topicId.value
  if (yearFrom.value) params.year_from = yearFrom.value
  if (yearTo.value) params.year_to = yearTo.value
  const { data } = await api.get('/citations/graph', { params })
  graphData.value = data
  if (!pathSource.value && data.nodes.length >= 2) {
    const edges = data.edges || []
    const revAdj = new Map<number, number[]>()
    for (const e of edges) {
      const dst = Number(e.target)
      const src = Number(e.source)
      if (!revAdj.has(dst)) revAdj.set(dst, [])
      revAdj.get(dst)!.push(src)
    }
    const targetCandidates = [...data.nodes].sort((a: any, b: any) => (b.in_degree - a.in_degree) || (a.year - b.year))
    let bestSrc = data.nodes[data.nodes.length - 1].id
    let bestDst = data.nodes[0].id
    let bestHops = 0
    for (const t of targetCandidates.slice(0, 5)) {
      const tid = Number(t.id)
      const dist = new Map<number, number>([[tid, 0]])
      const q = [tid]
      while (q.length) {
        const cur = q.shift()!
        const d = dist.get(cur)!
        for (const prev of revAdj.get(cur) || []) {
          if (!dist.has(prev)) {
            dist.set(prev, d + 1)
            q.push(prev)
            if (d + 1 > bestHops) {
              bestHops = d + 1
              bestSrc = prev
              bestDst = tid
            }
          }
        }
      }
    }
    pathSource.value = bestSrc
    pathTarget.value = bestDst
  }
  await nextTick()
  renderGraph()
}

async function loadCitationTable(p = 1) {
  listMeta.page = p
  const params: Record<string, any> = { page: p, page_size: 12 }
  if (listFilters.relation_type) params.relation_type = listFilters.relation_type
  if (listFilters.workflow_status) params.workflow_status = listFilters.workflow_status
  if (listFilters.status) params.status = listFilters.status
  const { data } = await api.get('/citations', { params })
  tableRows.value = data.items || []
  listMeta.total = data.total || 0
  listMeta.pages = data.pages || 1
}

async function queryPath() {
  if (!pathSource.value || !pathTarget.value) return
  const { data } = await api.get('/citations/path', {
    params: { source_id: pathSource.value, target_id: pathTarget.value },
  })
  pathResult.value = data
}

function openAddModal() {
  editingEdge.value = null
  edgeIdemKey.value = `cit-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
  edgeForm.relation_type = 'extends'
  edgeForm.page_number = 2
  edgeForm.context_snippet = ''
  edgeForm.comment = ''
  showEdgeModal.value = true
}

function openEditModal(e: any) {
  editingEdge.value = e
  edgeForm.relation_type = e.relation_type
  edgeForm.page_number = e.page_number
  edgeForm.context_snippet = e.context_snippet
  edgeForm.comment = ''
  showEdgeModal.value = true
}

async function submitEdge() {
  submitting.value = true
  try {
    if (editingEdge.value) {
      await api.put(`/citations/${editingEdge.value.id}`, {
        relation_type: edgeForm.relation_type,
        page_number: edgeForm.page_number,
        context_snippet: edgeForm.context_snippet,
        comment: edgeForm.comment || '编辑引文上下文与页码',
        version: editingEdge.value.version,
      })
      toast(`引文 #${editingEdge.value.id} 修改成功`)
    } else {
      await api.post(
        '/citations',
        {
          citing_literature_id: edgeForm.citing_literature_id,
          cited_literature_id: edgeForm.cited_literature_id,
          relation_type: edgeForm.relation_type,
          page_number: edgeForm.page_number,
          context_snippet: edgeForm.context_snippet,
        },
        { headers: { 'X-Idempotency-Key': edgeIdemKey.value } },
      )
      toast('可追溯引文关系已写入并刷新引文网络')
    }
    showEdgeModal.value = false
    await Promise.all([loadGraph(), loadCitationTable(listMeta.page)])
  } catch (err) {
    toast(extractError(err), true)
  } finally {
    submitting.value = false
  }
}

function openWithdrawModal(edge: any) {
  withdrawTarget.value = edge
  withdrawComment.value = ''
}

async function confirmWithdraw() {
  if (!withdrawTarget.value) return
  submitting.value = true
  try {
    await api.post(`/citations/${withdrawTarget.value.id}/withdraw`, {
      comment: withdrawComment.value.trim() || (withdrawTarget.value.workflow_status === 'withdrawn' ? '恢复引文关系' : '撤回引文关系'),
      version: withdrawTarget.value.version,
    })
    selectedEdge.value = null
    toast(`引文 #${withdrawTarget.value.id} 状态变更成功并已记录操作人、时间与意见`)
    withdrawTarget.value = null
    await Promise.all([loadGraph(), loadCitationTable(listMeta.page)])
  } catch (err) {
    toast(extractError(err), true)
  } finally {
    submitting.value = false
  }
}

async function toggleEdgeStatus(edge: any) {
  try {
    await api.post(`/citations/${edge.id}/toggle-status`, { version: edge.version })
    toast(`已切换引文 #${edge.id} 启停状态`)
    await Promise.all([loadGraph(), loadCitationTable(listMeta.page)])
  } catch (err) {
    toast(extractError(err), true)
  }
}

function openDeleteModal(edge: any) {
  deleteTarget.value = edge
}

async function confirmDeleteEdge() {
  if (!deleteTarget.value) return
  submitting.value = true
  try {
    const id = deleteTarget.value.id
    await api.delete(`/citations/${id}`)
    if (selectedEdge.value?.id === id) selectedEdge.value = null
    deleteTarget.value = null
    toast(`已彻底删除已停用引文 #${id} 并写入安全审计日志`)
    await Promise.all([loadGraph(), loadCitationTable(listMeta.page)])
  } catch (err) {
    toast(extractError(err), true)
  } finally {
    submitting.value = false
  }
}

async function openTransitions(edge: any) {
  transitionTarget.value = edge
  edgeTransitions.value = []
  try {
    const { data } = await api.get(`/citations/${edge.id}/transitions`)
    edgeTransitions.value = data || []
  } catch (err) {
    toast(extractError(err), true)
  }
}

function openBatchModal() {
  batchIdemKey.value = `batch-cit-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
  batchJsonText.value = JSON.stringify(
    [
      {
        citing_literature_id: 17,
        cited_literature_id: 9,
        relation_type: 'compares',
        page_number: 3,
        context_snippet: '文中第 3 页对比了多图协同地铁客流预测方法并分析时空注意力增益。',
      },
    ],
    null,
    2,
  )
  showBatchModal.value = true
}

async function submitBatchImport() {
  submitting.value = true
  try {
    const items = JSON.parse(batchJsonText.value)
    if (!Array.isArray(items) || !items.length) {
      toast('请输入非空 JSON 数组', true)
      return
    }
    const { data } = await api.post(
      '/citations/batch-import',
      { items },
      { headers: { 'X-Idempotency-Key': batchIdemKey.value } },
    )
    showBatchModal.value = false
    toast(`批量导入引文完成：新增 ${data.created} 条，跳过重复/无效 ${data.skipped} 条`)
    await Promise.all([loadGraph(), loadCitationTable(1)])
  } catch (err) {
    toast(err instanceof SyntaxError ? `JSON 格式错误：${err.message}` : extractError(err), true)
  } finally {
    submitting.value = false
  }
}

function openOrigin(litId: number, page: number, quote: string) {
  detailLitId.value = litId
  detailPage.value = page || 1
  detailQuote.value = quote || ''
}

onMounted(async () => {
  const tRes = await api.get('/topics', { params: { page_size: 100, status: 'active' } })
  topics.value = tRes.data.items || []
  await Promise.all([loadGraph(), loadCitationTable(1)])
})

onBeforeUnmount(() => chart?.dispose())
</script>

<style scoped>
.path-step {
  border-left: 3px solid var(--accent);
  padding: 6px 10px;
  margin-bottom: 8px;
  background: #f8fafc;
  border-radius: 0 8px 8px 0;
  font-size: 12.5px;
}
.timeline-row {
  display: flex;
  gap: 12px;
  overflow-x: auto;
  padding-bottom: 6px;
}
.tl-col {
  min-width: 210px;
  max-width: 240px;
  background: #f8fafc;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.tl-year {
  font-weight: 700;
  font-size: 13px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 2px;
}
.tl-item {
  text-align: left;
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 7px 8px;
  font-size: 11.5px;
  cursor: pointer;
  color: var(--ink-800);
}
.tl-item:hover {
  border-color: var(--accent);
  background: var(--accent-soft);
}
.tl-item small {
  display: block;
  margin-top: 3px;
  color: var(--ink-500);
}
.tr-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  font-size: 12px;
  padding: 6px 0;
  border-bottom: 1px dashed var(--border);
}
</style>
