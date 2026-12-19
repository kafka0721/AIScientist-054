<template>
  <div>
    <div class="page-header">
      <div>
        <h1>{{ auth.isLibrarian ? '基础数据中心（作者 · 主题 · 团队）' : '主题与作者维护（团队负责人视角）' }}</h1>
        <p class="page-subtitle">
          {{
            auth.isLibrarian
              ? '文献管理员全局台账控制：支持作者、主题、团队的新增、编辑、启停切换、安全删除（引用保护）、批量导入、条件查询与重复校验'
              : '团队负责人分类维护视图：支持新增、编辑、批量导入研究主题与作者档案，全局团队治理、启停与删除操作归文献管理员专管'
          }}
        </p>
      </div>
      <div class="toolbar">
        <button class="btn" :class="{ 'btn-primary': activeTab === 'authors' }" @click="switchTab('authors')">作者管理</button>
        <button class="btn" :class="{ 'btn-primary': activeTab === 'topics' }" @click="switchTab('topics')">主题管理</button>
        <button v-if="auth.isLibrarian" class="btn" :class="{ 'btn-primary': activeTab === 'teams' }" @click="switchTab('teams')">团队管理</button>
      </div>
    </div>

    <div v-if="msg" class="alert" :class="msgErr ? 'alert-error' : 'alert-success'" style="margin-bottom: 14px">{{ msg }}</div>

    <div class="card">
      <div class="toolbar" style="justify-content: space-between; margin-bottom: 14px">
        <div class="toolbar">
          <input v-model="q" class="input" style="width: 240px" placeholder="按名称 / 编码 / 机构 / ORCID 检索" @keyup.enter="loadData(1)" />
          <select v-model="statusFilter" class="select" style="width: 130px" @change="loadData(1)">
            <option value="">全部状态</option>
            <option value="active">启用 (active)</option>
            <option value="disabled">停用 (disabled)</option>
          </select>
          <button class="btn btn-sm btn-primary" @click="loadData(1)">查询</button>
        </div>
        <div class="toolbar">
          <button v-if="canImportCurrentTab" class="btn btn-sm btn-emerald" @click="openBatchModal">批量导入{{ tabLabel }}</button>
          <button v-if="canCreateCurrentTab" class="btn btn-primary btn-sm" @click="openCreate">+ 新增{{ tabLabel }}</button>
        </div>
      </div>

      <div class="table-wrap">
        <table class="data-table" v-if="activeTab === 'authors'">
          <thead>
            <tr><th>ID</th><th>作者姓名</th><th>ORCID</th><th>所属机构</th><th>研究方向</th><th>版本</th><th>状态</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="a in rows" :key="a.id">
              <td>#{{ a.id }}</td>
              <td><strong>{{ a.name }}</strong></td>
              <td>{{ a.orcid || '-' }}</td>
              <td>{{ a.affiliation || '-' }}</td>
              <td>{{ a.research_areas || '-' }}</td>
              <td>v{{ a.version }}</td>
              <td><span class="badge" :class="a.status === 'active' ? 'badge-green' : 'badge-rose'">{{ a.status }}</span></td>
              <td>
                <div class="toolbar" style="gap: 6px">
                  <button v-if="auth.canApproveLiterature" class="btn btn-sm" @click="openEdit(a)">编辑</button>
                  <button v-if="auth.isLibrarian" class="btn btn-sm" @click="toggleRow('authors', a)">
                    {{ a.status === 'active' ? '停用' : '启用' }}
                  </button>
                  <button v-if="auth.isLibrarian" class="btn btn-sm btn-danger" @click="openDeleteModal(a)">删除</button>
                </div>
              </td>
            </tr>
            <tr v-if="!rows.length"><td colspan="8" class="empty-state">暂无匹配的作者数据</td></tr>
          </tbody>
        </table>

        <table class="data-table" v-else-if="activeTab === 'topics'">
          <thead>
            <tr><th>ID</th><th>主题名称</th><th>编码</th><th>关键词</th><th>描述</th><th>版本</th><th>状态</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="t in rows" :key="t.id">
              <td>#{{ t.id }}</td>
              <td><strong>{{ t.name }}</strong></td>
              <td><span class="badge badge-blue">{{ t.code }}</span></td>
              <td>{{ (t.keywords || []).join('、') }}</td>
              <td>{{ t.description }}</td>
              <td>v{{ t.version }}</td>
              <td><span class="badge" :class="t.status === 'active' ? 'badge-green' : 'badge-rose'">{{ t.status }}</span></td>
              <td>
                <div class="toolbar" style="gap: 6px">
                  <button v-if="auth.canApproveLiterature" class="btn btn-sm" @click="openEdit(t)">编辑</button>
                  <button v-if="auth.isLibrarian" class="btn btn-sm" @click="toggleRow('topics', t)">
                    {{ t.status === 'active' ? '停用' : '启用' }}
                  </button>
                  <button v-if="auth.isLibrarian" class="btn btn-sm btn-danger" @click="openDeleteModal(t)">删除</button>
                </div>
              </td>
            </tr>
            <tr v-if="!rows.length"><td colspan="8" class="empty-state">暂无匹配的主题数据</td></tr>
          </tbody>
        </table>

        <table class="data-table" v-else>
          <thead>
            <tr><th>ID</th><th>团队名称</th><th>编码</th><th>团队邀请码</th><th>负责人</th><th>说明</th><th>版本</th><th>状态</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="tm in rows" :key="tm.id">
              <td>#{{ tm.id }}</td>
              <td><strong>{{ tm.name }}</strong></td>
              <td><span class="badge badge-violet">{{ tm.code }}</span></td>
              <td style="white-space: nowrap">
                <span v-if="tm.invite_code" class="badge badge-green" style="font-family: Consolas, monospace; font-weight: 700">
                  {{ tm.invite_code }}
                </span>
                <span v-else>-</span>
                <button v-if="tm.invite_code" class="btn btn-sm" style="margin-left: 6px; padding: 2px 7px" @click="copyCode(tm.invite_code)">
                  复制
                </button>
              </td>
              <td>{{ tm.leader_name || '-' }}</td>
              <td>{{ tm.description }}</td>
              <td>v{{ tm.version }}</td>
              <td><span class="badge" :class="tm.status === 'active' ? 'badge-green' : 'badge-rose'">{{ tm.status }}</span></td>
              <td>
                <div class="toolbar" style="gap: 6px">
                  <button v-if="auth.isLibrarian" class="btn btn-sm" @click="openEdit(tm)">编辑</button>
                  <button v-if="auth.isLibrarian" class="btn btn-sm" @click="regenerateTeamCode(tm)">重置邀请码</button>
                  <button v-if="auth.isLibrarian" class="btn btn-sm" @click="toggleRow('teams', tm)">
                    {{ tm.status === 'active' ? '停用' : '启用' }}
                  </button>
                  <button v-if="auth.isLibrarian" class="btn btn-sm btn-danger" @click="openDeleteModal(tm)">删除</button>
                </div>
              </td>
            </tr>
            <tr v-if="!rows.length"><td colspan="9" class="empty-state">暂无匹配的团队数据</td></tr>
          </tbody>
        </table>
      </div>

      <div class="pagination">
        <span>共 {{ meta.total }} 条记录 · 第 {{ meta.page }} / {{ Math.max(meta.pages, 1) }} 页</span>
        <div class="toolbar">
          <button class="btn btn-sm" :disabled="meta.page <= 1" @click="loadData(meta.page - 1)">上一页</button>
          <button class="btn btn-sm" :disabled="meta.page >= meta.pages" @click="loadData(meta.page + 1)">下一页</button>
        </div>
      </div>
    </div>

    <!-- 新增 / 编辑基础数据弹窗 -->
    <div v-if="showFormModal" class="modal-backdrop" @click.self="showFormModal = false">
      <div class="modal-box" style="max-width: 540px">
        <div class="modal-head">
          <span>{{ editingRow ? `编辑${tabLabel} #${editingRow.id}（v${editingRow.version}）` : `新增${tabLabel}` }}</span>
          <button class="btn btn-sm" @click="showFormModal = false">关闭</button>
        </div>
        <div class="modal-body" v-if="activeTab === 'authors'">
          <div><label class="field-label">姓名 *</label><input v-model="form.name" class="input" /></div>
          <div><label class="field-label">ORCID（唯一去重）</label><input v-model="form.orcid" class="input" placeholder="如：0000-0002-1825-0097" /></div>
          <div><label class="field-label">所属机构</label><input v-model="form.affiliation" class="input" /></div>
          <div><label class="field-label">邮箱</label><input v-model="form.email" class="input" /></div>
          <div><label class="field-label">研究方向</label><input v-model="form.research_areas" class="input" /></div>
        </div>
        <div class="modal-body" v-else-if="activeTab === 'topics'">
          <div><label class="field-label">主题名称 *</label><input v-model="form.name" class="input" /></div>
          <div v-if="!editingRow"><label class="field-label">主题编码 *</label><input v-model="form.code" class="input" placeholder="如：AI-EVAL" /></div>
          <div><label class="field-label">关键词（逗号分隔）</label><input v-model="form.keywordsText" class="input" /></div>
          <div><label class="field-label">描述</label><textarea v-model="form.description" class="textarea" /></div>
        </div>
        <div class="modal-body" v-else>
          <div><label class="field-label">团队名称 *</label><input v-model="form.name" class="input" /></div>
          <div v-if="!editingRow"><label class="field-label">团队编码 *</label><input v-model="form.code" class="input" placeholder="如：NLP-LAB" /></div>
          <div><label class="field-label">负责人</label><input v-model="form.leader_name" class="input" /></div>
          <div><label class="field-label">团队职责说明</label><textarea v-model="form.description" class="textarea" /></div>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="showFormModal = false">取消</button>
          <button class="btn btn-primary" :disabled="submitting" @click="submitForm">
            {{ submitting ? '保存中...' : '保存' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 批量导入弹窗（支持 JSON 数组粘贴或 CSV 文本，自动重复校验） -->
    <div v-if="showBatchModal" class="modal-backdrop" @click.self="showBatchModal = false">
      <div class="modal-box" style="max-width: 640px">
        <div class="modal-head">
          <span>批量导入{{ tabLabel }}（自动唯一性去重与幂等保护）</span>
          <button class="btn btn-sm" @click="showBatchModal = false">关闭</button>
        </div>
        <div class="modal-body">
          <div class="alert alert-info">
            请粘贴 JSON 数组格式的数据清单（系统自动跳过已存在或批次内重复记录）：
          </div>
          <textarea v-model="batchJsonText" class="textarea" style="min-height: 180px; font-family: monospace; font-size: 12px" />
        </div>
        <div class="modal-foot">
          <button class="btn" @click="showBatchModal = false">取消</button>
          <button class="btn btn-emerald" :disabled="submitting" @click="submitBatchImport">
            {{ submitting ? '导入中...' : '开始批量导入' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 安全删除确认弹窗（引用保护） -->
    <div v-if="deleteTarget" class="modal-backdrop" @click.self="deleteTarget = null">
      <div class="modal-box" style="max-width: 480px">
        <div class="modal-head">
          <span>确认安全删除{{ tabLabel }} #{{ deleteTarget.id }}</span>
          <button class="btn btn-sm" @click="deleteTarget = null">关闭</button>
        </div>
        <div class="modal-body">
          <div class="alert alert-error">
            即将永久删除{{ tabLabel }}：<strong>{{ deleteTarget.name }}</strong>
          </div>
          <p style="font-size: 13px; color: var(--ink-600); margin: 0; line-height: 1.65">
            安全引用保护机制：仅允许物理删除<strong>未被任何文献、成员、笔记或子分类引用</strong>的空记录；若已存在业务关联，后端将自动拦截并提示改用「停用」以保留历史可追溯性。
          </p>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="deleteTarget = null">取消</button>
          <button class="btn btn-danger" :disabled="submitting" @click="confirmDelete">
            {{ submitting ? '删除中...' : '确认安全删除' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { api, extractError } from '@/api/client'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const activeTab = ref<'authors' | 'topics' | 'teams'>('authors')
const rows = ref<any[]>([])
const q = ref('')
const statusFilter = ref('')
const meta = reactive({ total: 0, page: 1, pages: 1 })
const msg = ref('')
const msgErr = ref(false)
const showFormModal = ref(false)
const showBatchModal = ref(false)
const editingRow = ref<any>(null)
const deleteTarget = ref<any>(null)
const submitting = ref(false)
const formIdemKey = ref('')
const batchIdemKey = ref('')
const batchJsonText = ref('')

const form = reactive({
  name: '',
  code: '',
  orcid: '',
  affiliation: '',
  email: '',
  research_areas: '',
  keywordsText: '',
  leader_name: '',
  description: '',
})

const tabLabel = computed(() => ({ authors: '作者', topics: '主题', teams: '团队' }[activeTab.value]))
const canCreateCurrentTab = computed(() => (activeTab.value === 'teams' ? auth.isLibrarian : auth.canApproveLiterature))
const canImportCurrentTab = computed(() => (activeTab.value === 'teams' ? auth.isLibrarian : auth.canApproveLiterature))

function notify(t: string, isErr = false) {
  msg.value = t
  msgErr.value = isErr
}

async function loadData(p = 1) {
  meta.page = p
  const params: Record<string, any> = { q: q.value, page: p, page_size: 15 }
  if (statusFilter.value) params.status = statusFilter.value
  const { data } = await api.get(`/${activeTab.value}`, { params })
  rows.value = data.items || []
  meta.total = data.total || 0
  meta.pages = data.pages || 1
}

function switchTab(tab: 'authors' | 'topics' | 'teams') {
  activeTab.value = tab
  q.value = ''
  statusFilter.value = ''
  loadData(1)
}

function openCreate() {
  editingRow.value = null
  formIdemKey.value = `master-${activeTab.value}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
  Object.assign(form, { name: '', code: '', orcid: '', affiliation: '', email: '', research_areas: '', keywordsText: '', leader_name: '', description: '' })
  showFormModal.value = true
}

function openEdit(row: any) {
  editingRow.value = row
  Object.assign(form, {
    name: row.name || '',
    code: row.code || '',
    orcid: row.orcid || '',
    affiliation: row.affiliation || '',
    email: row.email || '',
    research_areas: row.research_areas || '',
    keywordsText: (row.keywords || []).join(', '),
    leader_name: row.leader_name || '',
    description: row.description || '',
  })
  showFormModal.value = true
}

async function submitForm() {
  submitting.value = true
  try {
    if (editingRow.value) {
      const ver = editingRow.value.version
      if (activeTab.value === 'authors') {
        await api.put(`/authors/${editingRow.value.id}`, {
          name: form.name,
          orcid: form.orcid || null,
          affiliation: form.affiliation,
          email: form.email,
          research_areas: form.research_areas,
          version: ver,
        })
      } else if (activeTab.value === 'topics') {
        const keywords = form.keywordsText.split(/[,，]/).map((x) => x.trim()).filter(Boolean)
        await api.put(`/topics/${editingRow.value.id}`, {
          name: form.name,
          keywords,
          description: form.description,
          version: ver,
        })
      } else {
        await api.put(`/teams/${editingRow.value.id}`, {
          name: form.name,
          leader_name: form.leader_name,
          description: form.description,
          version: ver,
        })
      }
      showFormModal.value = false
      notify(`编辑${tabLabel.value}成功（已通过乐观锁校验）`)
      await loadData(meta.page)
    } else {
      const headers = { 'X-Idempotency-Key': formIdemKey.value }
      if (activeTab.value === 'authors') {
        await api.post('/authors', { name: form.name, orcid: form.orcid || null, affiliation: form.affiliation, email: form.email, research_areas: form.research_areas }, { headers })
      } else if (activeTab.value === 'topics') {
        const keywords = form.keywordsText.split(/[,，]/).map((x) => x.trim()).filter(Boolean)
        await api.post('/topics', { name: form.name, code: form.code, keywords, description: form.description }, { headers })
      } else {
        await api.post('/teams', { name: form.name, code: form.code, leader_name: form.leader_name, description: form.description }, { headers })
      }
      showFormModal.value = false
      notify(`新增${tabLabel.value}成功`)
      await loadData(1)
    }
  } catch (err) {
    notify(extractError(err), true)
  } finally {
    submitting.value = false
  }
}

function openBatchModal() {
  batchIdemKey.value = `batch-${activeTab.value}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
  if (activeTab.value === 'authors') {
    batchJsonText.value = JSON.stringify(
      [{ name: '示例学者A', affiliation: '清华大学', orcid: '', research_areas: '图神经网络' }],
      null,
      2,
    )
  } else if (activeTab.value === 'topics') {
    batchJsonText.value = JSON.stringify(
      [{ name: '多模态智能交通', code: 'MM-ITS', keywords: ['多模态', '交通预测'], description: '融合视觉与时空图谱' }],
      null,
      2,
    )
  } else {
    batchJsonText.value = JSON.stringify(
      [{ name: '轨道信号安全组', code: 'SIG-SAFE', leader_name: '周明', description: '聚焦列控系统可靠性研究' }],
      null,
      2,
    )
  }
  showBatchModal.value = true
}

async function submitBatchImport() {
  submitting.value = true
  try {
    const parsed = JSON.parse(batchJsonText.value)
    if (!Array.isArray(parsed) || !parsed.length) {
      notify('请输入非空的 JSON 数组', true)
      return
    }
    const { data } = await api.post(
      `/${activeTab.value}/batch-import`,
      { items: parsed },
      { headers: { 'X-Idempotency-Key': batchIdemKey.value } },
    )
    showBatchModal.value = false
    notify(`批量导入${tabLabel.value}完成：新增 ${data.created} 条，跳过重复/无效 ${data.skipped} 条`)
    await loadData(1)
  } catch (err) {
    notify(err instanceof SyntaxError ? `JSON 格式解析失败：${err.message}` : extractError(err), true)
  } finally {
    submitting.value = false
  }
}

async function toggleRow(resource: string, row: any) {
  try {
    await api.post(`/${resource}/${row.id}/toggle-status`, { version: row.version })
    notify('状态切换成功')
    await loadData(meta.page)
  } catch (err) {
    notify(extractError(err), true)
  }
}

function openDeleteModal(row: any) {
  deleteTarget.value = row
}

async function confirmDelete() {
  if (!deleteTarget.value) return
  submitting.value = true
  try {
    const target = deleteTarget.value
    await api.delete(`/${activeTab.value}/${target.id}`)
    deleteTarget.value = null
    notify(`已安全删除${tabLabel.value}「${target.name}」`)
    const nextPage = rows.value.length <= 1 && meta.page > 1 ? meta.page - 1 : meta.page
    await loadData(nextPage)
  } catch (err) {
    deleteTarget.value = null
    notify(extractError(err), true)
  } finally {
    submitting.value = false
  }
}

async function copyCode(code: string) {
  try {
    await navigator.clipboard.writeText(code)
    notify(`已复制团队邀请码：${code}`)
  } catch {
    notify(`团队邀请码：${code}`)
  }
}

async function regenerateTeamCode(tm: any) {
  try {
    const { data } = await api.post(`/teams/${tm.id}/regenerate-invite-code`)
    notify(`团队「${tm.name}」邀请码已重置为：${data.invite_code}`)
    await loadData(meta.page)
  } catch (err) {
    notify(extractError(err), true)
  }
}

onMounted(() => loadData(1))
</script>
