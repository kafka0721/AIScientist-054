<template>
  <div>
    <div class="page-header">
      <div>
        <h1>{{ auth.isResearcher ? '科研全文检索与多进程批量调研工作台' : 'Whoosh 全文检索与索引质检' }}</h1>
        <p class="page-subtitle">BM25F 相关度排序、跨词精准协同检索、关键词高亮、检索方案管理（增/改/撤/查）与 ProcessPoolExecutor 多进程批量检索</p>
      </div>
      <div v-if="auth.isLibrarian" class="toolbar">
        <button class="btn btn-primary" @click="triggerReindex" :disabled="reindexing">
          {{ reindexing ? '重建中...' : '全量重建 Whoosh 索引' }}
        </button>
      </div>
    </div>

    <!-- 研发人员专属科研快捷入口栏 -->
    <div v-if="auth.isResearcher" class="researcher-ribbon" style="margin-bottom: 16px">
      <div class="ribbon-left">
        <span class="badge badge-green">科研工作端 · {{ auth.user?.team_name }}</span>
        <span class="ribbon-text">欢迎，{{ auth.user?.full_name }}！从这里开始检索文献、理清引文脉络并沉淀本团队综述线索。</span>
      </div>
      <div class="toolbar">
        <button class="btn btn-sm" @click="router.push('/literatures')">去查阅公共文献库</button>
        <button class="btn btn-sm" @click="router.push('/citations')">探索引文演化网</button>
        <button class="btn btn-sm btn-emerald" @click="router.push('/synthesis')">生成综述与团队笔记</button>
      </div>
    </div>

    <div v-if="msg" class="alert" :class="msgErr ? 'alert-error' : 'alert-info'" style="margin-bottom: 14px">{{ msg }}</div>

    <!-- 单条高精度全文检索 -->
    <div class="card" style="margin-bottom: 18px">
      <div class="card-title">
        <span>实时全文检索（验收目标：&lt; 1 秒返回，按 BM25F 相关度排序）</span>
        <div class="toolbar" v-if="searchRes" style="gap: 6px">
          <span v-if="searchRes.fallback_broad" class="badge badge-amber">精准无命中，已自动放宽为模糊检索</span>
          <span class="badge badge-green">
            命中 {{ searchRes.total }} 篇 · 耗时 {{ searchRes.elapsed_ms }} ms {{ searchRes.cached ? '(缓存命中)' : '' }}
          </span>
        </div>
      </div>
      <div class="toolbar" style="margin-bottom: 12px">
        <input
          v-model="qForm.q"
          class="input"
          style="flex: 1; min-width: 220px"
          placeholder="输入关键词，如：城市轨道交通、多图时空注意力、牵引网仿真、GraphRAG、METR-LA"
          @keyup.enter="runSearch(1)"
        />
        <select v-model="qForm.match_mode" class="select" style="width: 145px" @change="runSearch(1)">
          <option value="smart">精准协同（推荐）</option>
          <option value="all">全部词必含 (AND)</option>
          <option value="any">宽松模糊 (OR)</option>
        </select>
        <select v-model="qForm.topic_id" class="select" style="width: 155px" @change="runSearch(1)">
          <option :value="null">全部有效主题</option>
          <option v-for="t in topics" :key="t.id" :value="t.id">{{ t.name }}</option>
        </select>
        <input v-model="qForm.author" class="input" style="width: 110px" placeholder="作者过滤" @keyup.enter="runSearch(1)" />
        <input v-model="qForm.method" class="input" style="width: 110px" placeholder="方法过滤" @keyup.enter="runSearch(1)" />
        <input v-model="qForm.dataset" class="input" style="width: 115px" placeholder="数据集过滤" @keyup.enter="runSearch(1)" />
        <input v-model.number="qForm.year_from" type="number" class="input" style="width: 82px" placeholder="起始年" @keyup.enter="runSearch(1)" />
        <input v-model.number="qForm.year_to" type="number" class="input" style="width: 82px" placeholder="截止年" @keyup.enter="runSearch(1)" />
        <button class="btn btn-primary" @click="runSearch(1)">全文检索</button>
      </div>

      <div v-if="searchRes">
        <div v-for="hit in searchRes.items" :key="hit.literature_id" class="hit-card">
          <div class="hit-top">
            <a href="javascript:void(0)" class="hit-title" @click="openOrigin(hit.literature_id, hit.snippet)">
              #{{ hit.literature_id }} ·
              <template v-for="(seg, sIdx) in splitHighlight(hit.title, searchRes.highlight_terms)" :key="sIdx">
                <mark v-if="seg.hit" class="kw-hl">{{ seg.text }}</mark>
                <span v-else>{{ seg.text }}</span>
              </template>
            </a>
            <span class="badge badge-blue">BM25 相关度 {{ hit.score }}</span>
          </div>
          <div class="hit-meta">
            <span>{{ hit.year }} · {{ hit.venue || '未标期刊' }}</span>
            <span v-if="hit.doi">DOI: {{ hit.doi }}</span>
            <span v-if="hit.authors">作者：{{ hit.authors }}</span>
          </div>
          <p class="hit-snippet">
            <template v-for="(seg, sIdx) in splitHighlight(hit.snippet, searchRes.highlight_terms)" :key="sIdx">
              <mark v-if="seg.hit" class="kw-hl">{{ seg.text }}</mark>
              <span v-else>{{ seg.text }}</span>
            </template>
          </p>
          <div class="tag-list">
            <span v-for="t in (hit.topic_list || [])" :key="'t-' + t" class="badge badge-blue">
              主题：
              <template v-for="(seg, sIdx) in splitHighlight(t, searchRes.highlight_terms)" :key="sIdx">
                <mark v-if="seg.hit" class="kw-hl">{{ seg.text }}</mark>
                <span v-else>{{ seg.text }}</span>
              </template>
            </span>
            <span v-for="m in hit.methods" :key="'m-' + m" class="badge badge-green">
              <template v-for="(seg, sIdx) in splitHighlight(m, searchRes.highlight_terms)" :key="sIdx">
                <mark v-if="seg.hit" class="kw-hl">{{ seg.text }}</mark>
                <span v-else>{{ seg.text }}</span>
              </template>
            </span>
            <span v-for="d in hit.datasets" :key="'d-' + d" class="badge badge-violet">
              <template v-for="(seg, sIdx) in splitHighlight(d, searchRes.highlight_terms)" :key="sIdx">
                <mark v-if="seg.hit" class="kw-hl">{{ seg.text }}</mark>
                <span v-else>{{ seg.text }}</span>
              </template>
            </span>
            <button class="btn btn-sm" style="margin-left: auto" @click="openOrigin(hit.literature_id, hit.snippet)">溯源原文</button>
          </div>
        </div>
        <div v-if="!searchRes.items.length" class="empty-state">未命中匹配文献，请调整关键词或切换为「宽松模糊 (OR)」模式</div>

        <div v-if="searchRes.total > 0" class="pagination">
          <span>共命中 {{ searchRes.total }} 篇 · 第 {{ searchRes.page }} / {{ Math.max(searchRes.pages, 1) }} 页</span>
          <div class="toolbar">
            <button class="btn btn-sm" :disabled="searchRes.page <= 1" @click="runSearch(searchRes.page - 1)">上一页</button>
            <button class="btn btn-sm" :disabled="searchRes.page >= searchRes.pages" @click="runSearch(searchRes.page + 1)">下一页</button>
          </div>
        </div>
      </div>
    </div>

    <!-- 检索方案管理（节点 3 新增 / 修改 / 撤回 / 查询与流转记录） -->
    <div class="card" style="margin-bottom: 18px">
      <div class="card-title">
        <span>我的检索方案管理（支持新增、修改、撤回、查询与状态流转记录）</span>
        <div class="toolbar">
          <select v-model="savedFilterStatus" class="select" style="width: 130px" @change="loadSavedSearches">
            <option value="">全部状态</option>
            <option value="active">生效</option>
            <option value="withdrawn">已撤回</option>
          </select>
          <button class="btn btn-sm btn-primary" @click="openSaveSearch()">+ 保存当前检索方案</button>
        </div>
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr><th>方案名称</th><th>检索式 / 模式</th><th>状态 / 版本</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="s in savedSearches" :key="s.id">
              <td><strong>{{ s.name }}</strong></td>
              <td><code>{{ s.query_text || '(空词筛选)' }}</code> · <span class="badge">{{ s.match_mode }}</span></td>
              <td>
                <span class="badge" :class="s.workflow_status === 'active' ? 'badge-green' : 'badge-amber'">{{ s.workflow_status }}</span>
                <span class="badge" style="margin-left: 4px">v{{ s.version }}</span>
              </td>
              <td>
                <div class="toolbar" style="gap: 6px">
                  <button class="btn btn-sm btn-primary" @click="applySavedSearch(s)">一键执行</button>
                  <button class="btn btn-sm" @click="openSaveSearch(s)">修改</button>
                  <button class="btn btn-sm" @click="withdrawSaved(s)">{{ s.workflow_status === 'active' ? '撤回' : '恢复' }}</button>
                  <button class="btn btn-sm" @click="openSavedTransitions(s)">流转记录</button>
                </div>
              </td>
            </tr>
            <tr v-if="!savedSearches.length">
              <td colspan="4" class="empty-state">尚未保存检索方案，点击右侧「+ 保存当前检索方案」可快速沉淀常用课题检索式</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 多进程批量检索 -->
    <div class="card">
      <div class="card-title">
        <span>多进程批量检索（ProcessPoolExecutor 并行执行）</span>
        <span v-if="batchRes" class="badge badge-violet">
          模式: {{ batchRes.mode }} · 进程数 {{ batchRes.workers }} · 总耗时 {{ batchRes.total_elapsed_ms }} ms
        </span>
      </div>
      <div class="grid-2">
        <div>
          <label class="field-label">批量检索词列表（每行 1 个查询课题）</label>
          <textarea v-model="batchText" class="textarea" style="min-height: 120px" />
          <button class="btn btn-emerald" style="margin-top: 10px" :disabled="batchLoading" @click="runBatchSearch">
            {{ batchLoading ? '多进程并行检索中...' : '启动多进程批量检索' }}
          </button>
        </div>
        <div v-if="batchRes" style="max-height: 260px; overflow: auto">
          <div v-for="(grp, idx) in batchRes.results" :key="idx" class="batch-grp">
            <div style="display: flex; justify-content: space-between; font-size: 13px; font-weight: 700">
              <span>查询 {{ idx + 1 }}：「{{ grp.query }}」</span>
              <span class="badge badge-green">命中 {{ grp.total }} · PID {{ grp.worker_pid }} · {{ grp.elapsed_ms }}ms</span>
            </div>
            <div v-for="it in grp.items.slice(0, 3)" :key="it.literature_id" style="font-size: 12px; margin-top: 4px">
              <a href="javascript:void(0)" @click="openOrigin(it.literature_id, it.snippet)">
                [{{ it.year }}] {{ it.title }} (score {{ it.score }})
              </a>
            </div>
          </div>
        </div>
        <div v-else class="empty-state">点击左侧按钮即可并发执行多课题检索并查看各 Worker 进程 PID 与耗时</div>
      </div>
    </div>

    <!-- 新增 / 修改检索方案弹窗 -->
    <div v-if="showSavedModal" class="modal-backdrop" @click.self="showSavedModal = false">
      <div class="modal-box" style="max-width: 520px">
        <div class="modal-head">
          <span>{{ editingSaved ? `修改检索方案 #${editingSaved.id}` : '保存当前检索方案' }}</span>
          <button class="btn btn-sm" @click="showSavedModal = false">关闭</button>
        </div>
        <div class="modal-body">
          <div><label class="field-label">方案名称 *</label><input v-model="savedForm.name" class="input" placeholder="如：城轨客流多图预测专题" /></div>
          <div><label class="field-label">检索关键词</label><input v-model="savedForm.query_text" class="input" /></div>
          <div>
            <label class="field-label">匹配模式</label>
            <select v-model="savedForm.match_mode" class="select">
              <option value="smart">精准协同 (smart)</option>
              <option value="all">全部词必含 (all)</option>
              <option value="any">宽松模糊 (any)</option>
            </select>
          </div>
          <div><label class="field-label">操作意见</label><input v-model="savedForm.comment" class="input" placeholder="记录创建或修订说明" /></div>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="showSavedModal = false">取消</button>
          <button class="btn btn-primary" @click="submitSavedSearch">保存方案</button>
        </div>
      </div>
    </div>

    <!-- 检索方案流转记录弹窗 -->
    <div v-if="savedTrTarget" class="modal-backdrop" @click.self="savedTrTarget = null">
      <div class="modal-box" style="max-width: 620px">
        <div class="modal-head">
          <span>检索方案「{{ savedTrTarget.name }}」状态流转记录</span>
          <button class="btn btn-sm" @click="savedTrTarget = null">关闭</button>
        </div>
        <div class="modal-body">
          <div v-for="tr in savedTransitions" :key="tr.id" class="tr-row">
            <span class="badge badge-blue">{{ tr.action }}</span>
            <span>{{ tr.from_status || '初始' }} → {{ tr.to_status }}</span>
            <span>操作人：{{ tr.operator_name }}</span>
            <span class="badge">{{ (tr.created_at || '').slice(0, 19).replace('T', ' ') }}</span>
            <span style="color: var(--ink-600)">意见：{{ tr.comment || '无' }}</span>
          </div>
        </div>
        <div class="modal-foot"><button class="btn btn-sm" @click="savedTrTarget = null">关闭</button></div>
      </div>
    </div>

    <LiteratureDetailModal :literature-id="detailLitId" :highlight-quote="detailQuote" @close="detailLitId = null" />
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, extractError } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import LiteratureDetailModal from '@/components/LiteratureDetailModal.vue'

const router = useRouter()
const auth = useAuthStore()
const topics = ref<any[]>([])
const searchRes = ref<any>(null)
const batchRes = ref<any>(null)
const batchLoading = ref(false)
const reindexing = ref(false)
const msg = ref('')
const msgErr = ref(false)
const detailLitId = ref<number | null>(null)
const detailQuote = ref('')

const savedSearches = ref<any[]>([])
const savedFilterStatus = ref('')
const showSavedModal = ref(false)
const editingSaved = ref<any>(null)
const savedIdemKey = ref('')
const savedTrTarget = ref<any>(null)
const savedTransitions = ref<any[]>([])

const qForm = reactive<{
  q: string
  match_mode: 'smart' | 'all' | 'any'
  topic_id: number | null
  author: string
  method: string
  dataset: string
  year_from: number | null
  year_to: number | null
}>({
  q: '城市轨道交通',
  match_mode: 'smart',
  topic_id: null,
  author: '',
  method: '',
  dataset: '',
  year_from: null,
  year_to: null,
})

const savedForm = reactive({
  name: '',
  query_text: '',
  match_mode: 'smart',
  comment: '',
})

const batchText = ref('城市轨道交通 流量预测\nMETR-LA 图神经网络\n牵引网 能耗 仿真\nGraphRAG AI Scientist')

function toast(text: string, isErr = false) {
  msg.value = text
  msgErr.value = isErr
}

/** XSS 安全高亮切分（不依赖 v-html） */
function splitHighlight(text: string, terms: string[] = []): Array<{ text: string; hit: boolean }> {
  if (!text) return []
  const cleaned = (terms || []).filter((t) => t && t.length >= 2).sort((a, b) => b.length - a.length)
  if (!cleaned.length) return [{ text, hit: false }]
  const escaped = cleaned.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  const regex = new RegExp(`(${escaped.join('|')})`, 'gi')
  const parts = text.split(regex)
  const lowerSet = new Set(cleaned.map((t) => t.toLowerCase()))
  return parts.filter(Boolean).map((p) => ({ text: p, hit: lowerSet.has(p.toLowerCase()) }))
}

async function runSearch(page = 1) {
  try {
    const payload = {
      ...qForm,
      year_from: qForm.year_from || null,
      year_to: qForm.year_to || null,
      page,
      page_size: 12,
    }
    const { data } = await api.post('/search', payload)
    searchRes.value = data
  } catch (err) {
    toast(extractError(err), true)
  }
}

async function runBatchSearch() {
  const queries = batchText.value.split('\n').map((s) => s.trim()).filter(Boolean)
  if (!queries.length) return
  batchLoading.value = true
  try {
    const { data } = await api.post('/search/batch', { queries, limit_per_query: 5 })
    batchRes.value = data
  } catch (err) {
    toast(extractError(err), true)
  } finally {
    batchLoading.value = false
  }
}

async function triggerReindex() {
  reindexing.value = true
  try {
    const { data } = await api.post('/search/reindex')
    toast(`已完成 Whoosh 全量索引重建，共索引 ${data.indexed_count} 篇有效文献（任务 #${data.task_id}）`)
    await runSearch(1)
  } catch (err) {
    toast(extractError(err), true)
  } finally {
    reindexing.value = false
  }
}

async function loadSavedSearches() {
  const params: Record<string, any> = { page: 1, page_size: 20 }
  if (savedFilterStatus.value) params.workflow_status = savedFilterStatus.value
  const { data } = await api.get('/search/saved', { params })
  savedSearches.value = data.items || []
}

function openSaveSearch(item?: any) {
  editingSaved.value = item || null
  savedIdemKey.value = `saved-search-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
  savedForm.name = item?.name || (qForm.q ? `专题检索：${qForm.q.slice(0, 20)}` : '')
  savedForm.query_text = item ? item.query_text : qForm.q
  savedForm.match_mode = item ? item.match_mode : qForm.match_mode
  savedForm.comment = ''
  showSavedModal.value = true
}

async function submitSavedSearch() {
  try {
    const filters_json = {
      topic_id: qForm.topic_id,
      author: qForm.author,
      method: qForm.method,
      dataset: qForm.dataset,
      year_from: qForm.year_from || null,
      year_to: qForm.year_to || null,
    }
    if (editingSaved.value) {
      await api.put(`/search/saved/${editingSaved.value.id}`, {
        name: savedForm.name,
        query_text: savedForm.query_text,
        match_mode: savedForm.match_mode,
        filters_json,
        comment: savedForm.comment || '修改检索方案',
        version: editingSaved.value.version,
      })
      toast('检索方案已修改并记录流转日志')
    } else {
      await api.post(
        '/search/saved',
        {
          name: savedForm.name,
          query_text: savedForm.query_text,
          match_mode: savedForm.match_mode,
          filters_json,
          comment: savedForm.comment || '新增检索方案',
        },
        { headers: { 'X-Idempotency-Key': savedIdemKey.value } },
      )
      toast('检索方案已保存')
    }
    showSavedModal.value = false
    await loadSavedSearches()
  } catch (err) {
    toast(extractError(err), true)
  }
}

function applySavedSearch(s: any) {
  qForm.q = s.query_text || ''
  qForm.match_mode = s.match_mode || 'smart'
  const f = s.filters_json || {}
  qForm.topic_id = f.topic_id ?? null
  qForm.author = f.author || ''
  qForm.method = f.method || ''
  qForm.dataset = f.dataset || ''
  qForm.year_from = f.year_from ?? null
  qForm.year_to = f.year_to ?? null
  runSearch(1)
}

async function withdrawSaved(s: any) {
  try {
    await api.post(`/search/saved/${s.id}/withdraw`, {
      comment: s.workflow_status === 'active' ? '撤回检索方案' : '恢复检索方案',
      version: s.version,
    })
    toast(`检索方案「${s.name}」状态已切换`)
    await loadSavedSearches()
  } catch (err) {
    toast(extractError(err), true)
  }
}

async function openSavedTransitions(s: any) {
  savedTrTarget.value = s
  savedTransitions.value = []
  try {
    const { data } = await api.get(`/search/saved/${s.id}/transitions`)
    savedTransitions.value = data || []
  } catch (err) {
    toast(extractError(err), true)
  }
}

function openOrigin(litId: number, snippet: string) {
  detailLitId.value = litId
  detailQuote.value = snippet
}

onMounted(async () => {
  const tRes = await api.get('/topics', { params: { page_size: 100, status: 'active' } })
  topics.value = tRes.data.items || []
  await Promise.all([runSearch(1), loadSavedSearches()])
})
</script>

<style scoped>
.researcher-ribbon {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  border-radius: 12px;
  background: linear-gradient(135deg, #ecfdf5 0%, #eff6ff 100%);
  border: 1px solid #a7f3d0;
}
.ribbon-left {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}
.ribbon-text {
  font-size: 13px;
  color: #065f46;
  font-weight: 500;
}
.hit-card {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px;
  margin-bottom: 10px;
  background: #fff;
}
.hit-top {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
}
.hit-title {
  font-size: 15px;
  font-weight: 700;
  color: var(--ink-900);
}
.hit-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 12px;
  color: var(--ink-500);
  margin: 6px 0;
}
.hit-snippet {
  margin: 0 0 10px;
  font-size: 13px;
  color: var(--ink-600);
  line-height: 1.6;
}
.kw-hl {
  background: #fef08a;
  color: #854d0e;
  padding: 0 2px;
  border-radius: 3px;
  font-weight: 600;
}
.batch-grp {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px;
  margin-bottom: 8px;
  background: #f8fafc;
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
