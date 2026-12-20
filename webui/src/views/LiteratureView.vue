<template>
  <div>
    <div class="page-header">
      <div>
        <h1>
          {{
            auth.isLibrarian
              ? '文献库管理、批量导入与终审治理'
              : auth.isTeamLead
                ? '公共文献查阅与标签修改申请'
                : '公共文献库查阅'
          }}
        </h1>
        <p class="page-subtitle">
          {{
            auth.isLibrarian
              ? '支持标题 + DOI 自动去重、ThreadPoolExecutor 并行文档解析与 PDF 托管；文献管理员统一负责全库单篇/批量入库、启停、撤回、删除与正式标签修改/终审回信'
              : auth.isTeamLead
                ? '公共文献库仅由文献管理员统一入库、编辑、启停、撤回与修改正式标签；团队负责人可查阅全文与 PDF，并向管理员提交或撤回「标签修改申请」'
                : '公共文献库由文献管理员统一入库与编目维护；研发人员可按标题/DOI/主题检索查阅、查看正式标签并溯源阅读原版 PDF'
          }}
        </p>
      </div>
      <div class="toolbar" v-if="auth.isLibrarian">
        <button class="btn btn-primary" @click="openCreate">+ 新增文献</button>
        <button class="btn btn-emerald" @click="openBatchUpload">
          批量导入（PDF / CSV / BibTeX）
        </button>
        <button class="btn" @click="runQuickStressImport" :disabled="stressLoading">
          {{ stressLoading ? '并发导入中...' : '压测：并行导入 100 篇' }}
        </button>
      </div>
    </div>

    <div v-if="notice" class="alert" :class="noticeType" style="margin-bottom: 14px">{{ notice }}</div>

    <div class="card" style="margin-bottom: 16px">
      <div class="toolbar">
        <input v-model="filters.q" class="input" style="width: 220px" placeholder="按标题 / DOI / 摘要 / 期刊搜索" @keyup.enter="loadList(1)" />
        <select v-model="filters.topic_id" class="select" style="width: 155px" @change="loadList(1)">
          <option :value="null">全部主题</option>
          <option v-for="t in topics" :key="t.id" :value="t.id">{{ t.name }}</option>
        </select>
        <select v-model="filters.workflow_status" class="select" style="width: 140px" @change="loadList(1)">
          <option value="">全部流程状态</option>
          <option value="pending_tagging">待标引</option>
          <option value="pending_review">待审核标引</option>
          <option value="tagged">已标引</option>
          <option value="indexed">已审核生效</option>
          <option value="withdrawn">已撤回</option>
          <option value="rejected">已驳回</option>
        </select>
        <select v-model="filters.status" class="select" style="width: 120px" @change="loadList(1)">
          <option value="">全部启停</option>
          <option value="active">启用</option>
          <option value="disabled">停用</option>
        </select>
        <input v-model.number="filters.year_from" type="number" class="input" style="width: 88px" placeholder="起始年" @keyup.enter="loadList(1)" />
        <input v-model.number="filters.year_to" type="number" class="input" style="width: 88px" placeholder="截止年" @keyup.enter="loadList(1)" />
        <label style="font-size: 13px; display: inline-flex; align-items: center; gap: 6px">
          <input type="checkbox" v-model="filters.overdue_only" @change="loadList(1)" /> 仅看超期待标引
        </label>
        <button class="btn btn-primary btn-sm" @click="loadList(1)">查询</button>
      </div>
    </div>

    <div class="card">
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>ID</th>
              <th>标题 / DOI / 期刊</th>
              <th>主题 / 方法 / 数据集标引</th>
              <th>状态与索引</th>
              <th>版本</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="lit in items" :key="lit.id">
              <td>#{{ lit.id }}</td>
              <td style="max-width: 340px">
                <a href="javascript:void(0)" @click="detailLitId = lit.id" style="font-weight: 700; color: var(--ink-900)">
                  {{ lit.title }}
                </a>
                <div style="font-size: 12px; color: var(--ink-500); margin-top: 4px">
                  {{ lit.year }} · {{ lit.venue || '未标期刊' }} · {{ lit.doi || '无 DOI' }}
                </div>
                <div style="font-size: 11.5px; color: var(--ink-500); margin-top: 2px">
                  作者：{{ lit.authors.map((a: any) => a.name).join('、') || '-' }}
                </div>
              </td>
              <td style="max-width: 260px">
                <div class="tag-list">
                  <span v-for="t in lit.topics" :key="t.id" class="badge badge-blue">{{ t.name }}</span>
                  <span v-for="m in lit.methods.slice(0, 3)" :key="m" class="badge badge-green">{{ m }}</span>
                  <span v-for="d in lit.datasets.slice(0, 2)" :key="d" class="badge badge-violet">{{ d }}</span>
                </div>
              </td>
              <td>
                <div class="tag-list">
                  <span class="badge" :class="lit.workflow_status === 'indexed' ? 'badge-green' : lit.workflow_status === 'rejected' ? 'badge-rose' : 'badge-amber'">
                    {{ statusLabel(lit.workflow_status) }}
                  </span>
                  <span v-if="lit.pending_tags" class="badge badge-amber">待管理员审标签</span>
                  <span v-if="lit.is_overdue" class="badge badge-rose">超期未标引</span>
                  <span v-if="lit.status === 'disabled'" class="badge badge-rose">已停用</span>
                  <span v-if="lit.pdf_path" class="badge badge-blue">PDF({{ lit.page_count }}页)</span>
                </div>
              </td>
              <td>v{{ lit.version }}</td>
              <td>
                <div class="toolbar" style="gap: 6px">
                  <button class="btn btn-sm" @click="detailLitId = lit.id">详情</button>
                  <button v-if="canEditMeta(lit)" class="btn btn-sm" @click="openEditMeta(lit)">编辑</button>
                  <button v-if="auth.canEditTagsDirectly" class="btn btn-sm btn-primary" @click="openTagModal(lit)">
                    修改标签
                  </button>
                  <button v-else-if="auth.canRequestTagChange" class="btn btn-sm btn-primary" @click="openTagModal(lit)">
                    申请改标签
                  </button>
                  <button v-if="canUploadPdf(lit)" class="btn btn-sm" @click="triggerPdfUpload(lit.id)">传PDF</button>
                  <button
                    v-if="auth.canReviewTagProposals && (lit.pending_tags || lit.workflow_status === 'pending_review')"
                    class="btn btn-sm btn-emerald"
                    @click="openReviewModal(lit)"
                  >
                    审标签申请
                  </button>
                  <button
                    v-else-if="auth.isLibrarian && lit.status === 'active' && lit.workflow_status !== 'indexed'"
                    class="btn btn-sm btn-emerald"
                    @click="openFlowAction(lit, 'approve')"
                  >
                    {{ lit.workflow_status === 'withdrawn' || lit.workflow_status === 'rejected' ? '重新通过上架' : '通过' }}
                  </button>
                  <button v-if="canWithdraw(lit)" class="btn btn-sm" @click="openFlowAction(lit, 'withdraw')">
                    {{ lit.pending_tags ? '撤回申请' : '撤回' }}
                  </button>
                  <button
                    v-if="auth.isLibrarian"
                    class="btn btn-sm"
                    :class="lit.status === 'active' ? 'btn-danger' : 'btn-emerald'"
                    @click="toggleStatus(lit)"
                  >
                    {{ lit.status === 'active' ? '停用' : '启用' }}
                  </button>
                  <button
                    v-if="auth.isLibrarian && lit.status === 'disabled'"
                    class="btn btn-sm btn-danger"
                    @click="openDeleteModal(lit)"
                  >
                    彻底删除
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="!items.length">
              <td colspan="6" class="empty-state">暂无匹配的文献记录</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="pagination">
        <span>共 {{ total }} 篇文献 · 第 {{ page }} / {{ Math.max(pages, 1) }} 页</span>
        <div class="toolbar">
          <button class="btn btn-sm" :disabled="page <= 1" @click="loadList(page - 1)">上一页</button>
          <button class="btn btn-sm" :disabled="page >= pages" @click="loadList(page + 1)">下一页</button>
        </div>
      </div>
    </div>

    <input ref="pdfInputEl" type="file" accept=".pdf" style="display: none" @change="handlePdfChange" />

    <!-- 新增文献弹窗（支持可选上传 PDF 原文自动解析元数据 + 表单级幂等键 + 防连点） -->
    <div v-if="showCreateModal" class="modal-backdrop" @click.self="showCreateModal = false">
      <div class="modal-box">
        <div class="modal-head">
          <span>新增科技文献（支持上传 PDF 原文自动解析、去重与建索引）</span>
          <button class="btn btn-sm" @click="showCreateModal = false">关闭</button>
        </div>
        <div class="modal-body">
          <div style="padding: 12px 14px; border: 1.5px dashed var(--accent); border-radius: 10px; background: #f8fafc">
            <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap">
              <label class="field-label" style="margin: 0; color: var(--ink-900)">
                上传论文 PDF 原文（可选 · 选中后自动提取标题 / DOI / 摘要 / 方法与数据集）
              </label>
              <button v-if="createPdfFile" type="button" class="btn btn-sm" @click="clearCreatePdf">清除 PDF</button>
            </div>
            <div style="margin-top: 8px; display: flex; align-items: center; gap: 10px; flex-wrap: wrap">
              <input ref="createPdfInputEl" type="file" accept=".pdf" @change="onCreatePdfSelected" />
              <span v-if="createPdfParsing" class="badge badge-amber">正在解析 PDF 元数据...</span>
              <span v-else-if="createPdfFile" class="badge badge-green">
                已选：{{ createPdfFile.name }}{{ createPdfPages ? `（${createPdfPages} 页）` : '' }}
              </span>
            </div>
            <div v-if="createPdfHint" style="font-size: 12px; color: var(--ink-600); margin-top: 6px">
              {{ createPdfHint }}
            </div>
          </div>

          <div>
            <label class="field-label">文献标题 *</label>
            <input v-model="form.title" class="input" placeholder="输入完整文献标题，或先在上方选择 PDF 自动识别" />
          </div>
          <div class="grid-3">
            <div><label class="field-label">DOI（去重键）</label><input v-model="form.doi" class="input" placeholder="10.xxxx/..." /></div>
            <div><label class="field-label">发表年份</label><input v-model.number="form.year" type="number" class="input" /></div>
            <div><label class="field-label">期刊/会议</label><input v-model="form.venue" class="input" placeholder="NeurIPS / ICLR / ..." /></div>
          </div>
          <div>
            <label class="field-label">作者（逗号分隔）</label>
            <input v-model="form.authorsText" class="input" placeholder="如：Yaguang Li, Lei Bai" />
          </div>
          <div v-if="!auth.isResearcher" class="grid-2">
            <div><label class="field-label">核心方法（逗号分隔，留空自动提取）</label><input v-model="form.methodsText" class="input" placeholder="如：DCRNN, Transformer" /></div>
            <div><label class="field-label">数据集（逗号分隔，留空自动提取）</label><input v-model="form.datasetsText" class="input" placeholder="如：METR-LA, PEMS-BAY" /></div>
          </div>
          <div v-else class="alert alert-info" style="font-size: 12.5px">
            说明：论文正式标签（主题 / 方法 / 数据集）由文献管理员统一维护与审核，普通研发人员入库后可查看标签，无需手工编辑标签。
          </div>
          <div>
            <label class="field-label">摘要 / 正文摘录</label>
            <textarea v-model="form.abstract" class="textarea" placeholder="输入摘要内容，系统将自动标引并建全文索引" />
          </div>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="showCreateModal = false">取消</button>
          <button class="btn btn-primary" :disabled="submitting || createPdfParsing" @click="submitCreate">
            {{ submitting ? '入库中...' : createPdfParsing ? '解析 PDF 中...' : createPdfFile ? '确认入库并上传 PDF' : '确认入库' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 编辑文献元数据弹窗（带乐观锁 version 校验与修改意见） -->
    <div v-if="editingLit" class="modal-backdrop" @click.self="editingLit = null">
      <div class="modal-box">
        <div class="modal-head">
          <span>编辑文献元数据 · #{{ editingLit.id }}（当前版本 v{{ editingLit.version }}）</span>
          <button class="btn btn-sm" @click="editingLit = null">关闭</button>
        </div>
        <div class="modal-body">
          <div>
            <label class="field-label">文献标题 *</label>
            <input v-model="editForm.title" class="input" />
          </div>
          <div class="grid-3">
            <div><label class="field-label">DOI（唯一去重校验）</label><input v-model="editForm.doi" class="input" /></div>
            <div><label class="field-label">发表年份</label><input v-model.number="editForm.year" type="number" class="input" /></div>
            <div><label class="field-label">期刊/会议</label><input v-model="editForm.venue" class="input" /></div>
          </div>
          <div>
            <label class="field-label">摘要</label>
            <textarea v-model="editForm.abstract" class="textarea" />
          </div>
          <div>
            <label class="field-label">修改原因/意见（写入流转历史）</label>
            <input v-model="editForm.comment" class="input" placeholder="如：修正 DOI 或期刊卷期信息" />
          </div>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="editingLit = null">取消</button>
          <button class="btn btn-primary" :disabled="submitting" @click="submitEditMeta">
            {{
              submitting
                ? '保存中...'
                : editingLit.workflow_status === 'withdrawn' || editingLit.status === 'disabled'
                  ? '保存修改（未上架暂不入索引）'
                  : '保存修改并同步索引'
            }}
          </button>
        </div>
      </div>
    </div>

    <!-- 状态流转意见确认弹窗（撤回 / 通过 / 重开） -->
    <div v-if="flowModal.lit" class="modal-backdrop" @click.self="flowModal.lit = null">
      <div class="modal-box" style="max-width: 500px">
        <div class="modal-head">
          <span>确认执行【{{ flowActionLabel(flowModal.action, flowModal.lit) }}】· 文献 #{{ flowModal.lit.id }}</span>
          <button class="btn btn-sm" @click="flowModal.lit = null">关闭</button>
        </div>
        <div class="modal-body">
          <div class="alert alert-info"><strong>{{ flowModal.lit.title }}</strong></div>
          <div>
            <label class="field-label">操作意见（将记录操作人、时间与意见至流转历史）</label>
            <input v-model="flowModal.comment" class="input" placeholder="请输入状态变更理由或审批意见" />
          </div>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="flowModal.lit = null">取消</button>
          <button class="btn btn-primary" :disabled="submitting" @click="confirmFlowAction">确认执行</button>
        </div>
      </div>
    </div>

    <!-- 主题/方法/数据集标引弹窗（文献管理员直改 / 团队负责人提交标签修改申请） -->
    <div v-if="taggingLit" class="modal-backdrop" @click.self="taggingLit = null">
      <div class="modal-box">
        <div class="modal-head">
          <span>{{ auth.canEditTagsDirectly ? '修改论文正式标签' : '申请修改论文标签' }} · #{{ taggingLit.id }}（v{{ taggingLit.version }}）</span>
          <button class="btn btn-sm" @click="taggingLit = null">关闭</button>
        </div>
        <div class="modal-body">
          <div class="alert alert-info"><strong>{{ taggingLit.title }}</strong></div>
          <div v-if="auth.canEditTagsDirectly" class="alert alert-success">
            当前为<strong>文献管理员</strong>角色：您拥有论文正式标签的直接修改权，保存后立即生效并同步更新 Whoosh 全文索引。
          </div>
          <div v-else class="alert alert-warn">
            当前为<strong>团队负责人</strong>角色：论文正式标签仅<strong>文献管理员</strong>可直接修改。您提交的标签更改申请不会立即覆盖原标签，将发送给文献管理员审核；无论管理员同意更改还是驳回保留原标签，审核结果均会通过站内信回复通知您。
          </div>
          <div>
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px">
              <label class="field-label" style="margin: 0">关联研究主题（多选）</label>
              <button
                v-if="auth.canApproveLiterature"
                type="button"
                class="btn btn-sm"
                @click="showQuickTopic = !showQuickTopic"
              >
                {{ showQuickTopic ? '收起新建' : '+ 快速新建主题' }}
              </button>
            </div>
            <div v-if="showQuickTopic && auth.canApproveLiterature" class="toolbar" style="margin-bottom: 10px; padding: 10px; background: #f8fafc; border-radius: 8px; border: 1px dashed var(--border-strong)">
              <input v-model="quickTopic.name" class="input" style="flex: 1" placeholder="新主题名称（如：多模态交通大模型）" />
              <input v-model="quickTopic.code" class="input" style="width: 130px" placeholder="编码（如：MM-ITS）" />
              <button type="button" class="btn btn-sm btn-emerald" @click="createQuickTopic">创建并选中</button>
            </div>
            <div class="tag-list">
              <label v-for="t in topics" :key="t.id" class="btn btn-sm" :class="{ 'btn-primary': tagForm.topic_ids.includes(t.id) }">
                <input type="checkbox" :value="t.id" v-model="tagForm.topic_ids" style="display: none" />
                {{ t.name }}
              </label>
            </div>
          </div>
          <div>
            <label class="field-label">核心方法标引（逗号分隔）</label>
            <input v-model="tagForm.methodsText" class="input" />
          </div>
          <div>
            <label class="field-label">基准数据集标引（逗号分隔）</label>
            <input v-model="tagForm.datasetsText" class="input" />
          </div>
          <div>
            <label class="field-label">关键词（逗号分隔）</label>
            <input v-model="tagForm.keywordsText" class="input" />
          </div>
          <div>
            <label class="field-label">{{ auth.canEditTagsDirectly ? '修改说明/备注' : '标签修改申请理由（将发送给文献管理员审核）' }}</label>
            <input
              v-model="tagForm.comment"
              class="input"
              :placeholder="auth.canEditTagsDirectly ? '记录标引修改依据' : '请说明为何建议修改该论文标签，便于文献管理员审核'"
            />
          </div>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="taggingLit = null">取消</button>
          <button class="btn btn-primary" :disabled="submitting" @click="submitTagging">
            {{ auth.canEditTagsDirectly ? '保存正式标签并同步索引' : '提交标签修改申请（待管理员审核）' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 文献管理员专属：标签修改申请审核与回信弹窗 -->
    <div v-if="reviewingLit" class="modal-backdrop" @click.self="reviewingLit = null">
      <div class="modal-box" style="max-width: 760px">
        <div class="modal-head">
          <span>标签修改申请审核与回信 · 文献 #{{ reviewingLit.id }}</span>
          <button class="btn btn-sm" @click="reviewingLit = null">关闭</button>
        </div>
        <div class="modal-body">
          <div class="alert alert-info">
            <strong>{{ reviewingLit.title }}</strong>
            <div v-if="reviewingLit.pending_tags" style="font-size: 12px; margin-top: 4px">
              申请人：{{ reviewingLit.pending_tags.submitted_by_name }} · 申请理由：{{ reviewingLit.pending_tags.comment || '无' }}
            </div>
          </div>
          <div class="grid-2">
            <div class="card" style="padding: 14px; background: #f8fafc">
              <div class="field-label">当前已生效正式标签</div>
              <div style="font-size: 12.5px; line-height: 1.8">
                <div><strong>主题：</strong>{{ reviewingLit.topics.map((t: any) => t.name).join('、') || '暂无' }}</div>
                <div><strong>方法：</strong>{{ (reviewingLit.methods || []).join('、') || '暂无' }}</div>
                <div><strong>数据集：</strong>{{ (reviewingLit.datasets || []).join('、') || '暂无' }}</div>
                <div><strong>关键词：</strong>{{ (reviewingLit.keywords || []).join('、') || '暂无' }}</div>
              </div>
            </div>
            <div class="card" style="padding: 14px; background: #fffbeb; border-color: #fde68a">
              <div class="field-label" style="color: #92400e">团队负责人申请修改为（批准前原标签不动）</div>
              <div v-if="reviewingLit.pending_tags" style="font-size: 12.5px; line-height: 1.8">
                <div><strong>主题：</strong>{{ (reviewingLit.pending_tags.topic_names || []).join('、') || '沿用原主题' }}</div>
                <div><strong>方法：</strong>{{ (reviewingLit.pending_tags.methods || []).join('、') || '空' }}</div>
                <div><strong>数据集：</strong>{{ (reviewingLit.pending_tags.datasets || []).join('、') || '空' }}</div>
                <div><strong>关键词：</strong>{{ (reviewingLit.pending_tags.keywords || []).join('、') || '空' }}</div>
              </div>
              <div v-else class="empty-state" style="padding: 12px">无独立标签修改申请，确认后直接审核当前文献通过</div>
            </div>
          </div>
          <div>
            <label class="field-label">给团队负责人的审核回信意见（同意或驳回均会自动站内回信通知）</label>
            <input v-model="reviewComment" class="input" placeholder="填写审核决定与说明（如：已核实原文同意更改 / 原标签准确本次不予修改）" />
          </div>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="reviewingLit = null">取消</button>
          <button class="btn btn-danger" @click="submitReview('reject')">驳回（原标签不动并回信）</button>
          <button class="btn btn-emerald" @click="submitReview('approve')">同意更改标签并回信</button>
        </div>
      </div>
    </div>

    <!-- 批量文件上传弹窗 -->
    <div v-if="showBatchModal" class="modal-backdrop" @click.self="showBatchModal = false">
      <div class="modal-box">
        <div class="modal-head">
          <span>并行批量导入（ThreadPoolExecutor 解析 + 自动去重）</span>
          <button class="btn btn-sm" @click="showBatchModal = false">关闭</button>
        </div>
        <div class="modal-body">
          <div class="alert alert-info">
            支持同时选择多个 <strong>.pdf</strong> 原文，或上传 <strong>.csv / .json / .bib</strong> 批量文献清单；后端自动使用线程池并行解析与按标题/DOI去重。
          </div>
          <input type="file" multiple accept=".pdf,.csv,.json,.bib" @change="onBatchFilesSelected" />
          <div v-if="batchResult" class="alert alert-success">
            导入完成：提交 {{ batchResult.total_submitted }} 篇，新增 <strong>{{ batchResult.inserted_count }}</strong> 篇，去重拦截
            <strong>{{ batchResult.duplicate_count }}</strong> 篇，失败 {{ batchResult.error_count }} 篇；端到端总耗时
            <strong>{{ batchResult.elapsed_seconds }} 秒</strong>
            <span v-if="batchResult.parse_seconds !== undefined">
              （并行解析 {{ batchResult.parse_seconds }}s + 落库 {{ batchResult.persist_seconds }}s + 建索引 {{ batchResult.index_seconds }}s）
            </span>。
          </div>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="showBatchModal = false">关闭</button>
          <button class="btn btn-emerald" :disabled="!batchFiles.length || batchUploading" @click="submitBatchUpload">
            {{ batchUploading ? '并行解析中...' : `开始导入 (${batchFiles.length} 个文件)` }}
          </button>
        </div>
      </div>
    </div>

    <!-- 文献管理员专属：已停用文献安全物理删除二次确认弹窗 -->
    <div v-if="deletingLit" class="modal-backdrop" @click.self="deletingLit = null">
      <div class="modal-box" style="max-width: 520px">
        <div class="modal-head">
          <span>彻底删除已停用文献 · #{{ deletingLit.id }}</span>
          <button class="btn btn-sm" @click="deletingLit = null">关闭</button>
        </div>
        <div class="modal-body">
          <div class="alert alert-error">
            <strong>高危不可恢复操作：</strong>确定要从数据库彻底物理删除文献
            <strong>《{{ deletingLit.title }}》</strong> 吗？
          </div>
          <p style="font-size: 13px; color: var(--ink-600); margin: 0; line-height: 1.65">
            删除后将同步清除该文献的元数据、Whoosh 索引、关联提醒/流转记录与托管 PDF 副本，并释放标题/DOI 去重占用，操作记入安全审计日志。
            若该文献仍被引文关系或团队笔记/综述锚点引用，系统将自动 <code>409</code> 拦截以防溯源断链。
          </p>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="deletingLit = null">取消</button>
          <button class="btn btn-danger" :disabled="submitting" @click="confirmDeleteLit">
            {{ submitting ? '删除中...' : '确认彻底删除' }}
          </button>
        </div>
      </div>
    </div>

    <LiteratureDetailModal :literature-id="detailLitId" @close="detailLitId = null" />
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api, extractError } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import LiteratureDetailModal from '@/components/LiteratureDetailModal.vue'

const route = useRoute()
const auth = useAuthStore()
const items = ref<any[]>([])
const topics = ref<any[]>([])
const total = ref(0)
const page = ref(1)
const pages = ref(1)
const notice = ref('')
const noticeType = ref('alert-success')
const detailLitId = ref<number | null>(null)
const showCreateModal = ref(false)
const showBatchModal = ref(false)
const batchFiles = ref<File[]>([])
const batchUploading = ref(false)
const batchResult = ref<any>(null)
const stressLoading = ref(false)
const submitting = ref(false)
const createIdemKey = ref('')
const batchIdemKey = ref('')

const pdfInputEl = ref<HTMLInputElement | null>(null)
const uploadingPdfLitId = ref<number | null>(null)
const createPdfInputEl = ref<HTMLInputElement | null>(null)
const createPdfFile = ref<File | null>(null)
const createPdfPages = ref(0)
const createPdfParsing = ref(false)
const createPdfHint = ref('')

const filters = reactive<{
  q: string
  topic_id: number | null
  workflow_status: string
  status: string
  year_from: number | null
  year_to: number | null
  overdue_only: boolean
}>({
  q: '',
  topic_id: null,
  workflow_status: '',
  status: '',
  year_from: null,
  year_to: null,
  overdue_only: false,
})

const form = reactive({
  title: '',
  doi: '',
  year: 2026,
  venue: '',
  authorsText: '',
  methodsText: '',
  datasetsText: '',
  abstract: '',
})

const editingLit = ref<any>(null)
const editForm = reactive({
  title: '',
  doi: '',
  year: 2026,
  venue: '',
  abstract: '',
  comment: '',
})

const flowModal = reactive<{ lit: any; action: string; comment: string }>({
  lit: null,
  action: 'withdraw',
  comment: '',
})

const taggingLit = ref<any>(null)
const reviewingLit = ref<any>(null)
const deletingLit = ref<any>(null)
const reviewComment = ref('')
const showQuickTopic = ref(false)
const quickTopic = reactive({ name: '', code: '' })
const tagForm = reactive({
  topic_ids: [] as number[],
  methodsText: '',
  datasetsText: '',
  keywordsText: '',
  comment: '',
})

const statusLabelMap: Record<string, string> = {
  pending_tagging: '待标引',
  pending_review: '待审核标引',
  tagged: '已标引',
  indexed: '已审核生效',
  withdrawn: '已撤回',
  rejected: '已驳回',
}
const statusLabel = (s: string) => statusLabelMap[s] || s
const flowActionLabel = (a: string, lit?: any) => {
  if (a === 'approve' && lit && (lit.workflow_status === 'withdrawn' || lit.workflow_status === 'rejected')) {
    return '重新通过上架'
  }
  if (a === 'withdraw' && lit?.pending_tags) {
    return '撤回标签申请'
  }
  return ({ approve: '审核通过', withdraw: '撤回（移出检索索引）', reopen: '重开待标引' }[a] || a)
}

function canEditMeta(_lit: any): boolean {
  return auth.isLibrarian
}

function canUploadPdf(_lit: any): boolean {
  return auth.isLibrarian
}

function canWithdraw(lit: any): boolean {
  if (lit.pending_tags) {
    if (auth.isLibrarian) return true
    return auth.isTeamLead && lit.pending_tags.submitted_by === auth.user?.id
  }
  if (lit.status === 'disabled' || lit.workflow_status === 'withdrawn') return false
  return auth.isLibrarian
}

function toast(msg: string, isErr = false) {
  notice.value = msg
  noticeType.value = isErr ? 'alert-error' : 'alert-success'
}

const splitTags = (s: string) => s.split(/[,，;；]/).map((x) => x.trim()).filter(Boolean)

async function loadList(p = 1) {
  page.value = p
  const params: Record<string, any> = { page: p, page_size: 15 }
  if (filters.q) params.q = filters.q
  if (filters.topic_id) params.topic_id = filters.topic_id
  if (filters.workflow_status) params.workflow_status = filters.workflow_status
  if (filters.status) params.status = filters.status
  if (filters.year_from) params.year_from = filters.year_from
  if (filters.year_to) params.year_to = filters.year_to
  if (filters.overdue_only) params.overdue_only = true
  const { data } = await api.get('/literatures', { params })
  items.value = data.items || []
  total.value = data.total
  pages.value = data.pages || 1
}

function clearCreatePdf() {
  createPdfFile.value = null
  createPdfPages.value = 0
  createPdfHint.value = ''
  if (createPdfInputEl.value) createPdfInputEl.value.value = ''
}

function openCreate() {
  createIdemKey.value = `lit-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
  Object.assign(form, { title: '', doi: '', year: 2026, venue: '', authorsText: '', methodsText: '', datasetsText: '', abstract: '' })
  clearCreatePdf()
  showCreateModal.value = true
}

async function onCreatePdfSelected(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0] || null
  if (!file) {
    clearCreatePdf()
    return
  }
  if (!file.name.toLowerCase().endsWith('.pdf')) {
    toast('仅支持选择 .pdf 格式论文文件', true)
    clearCreatePdf()
    return
  }
  createPdfFile.value = file
  createPdfPages.value = 0
  createPdfParsing.value = true
  createPdfHint.value = ''
  try {
    const fd = new FormData()
    fd.append('file', file)
    const { data } = await api.post('/literatures/parse-pdf-preview', fd, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    createPdfPages.value = data.page_count || 0
    if (!form.title.trim() && data.title) form.title = data.title
    if (!form.doi.trim() && data.doi) form.doi = data.doi
    if (data.year && (!form.year || form.year === 2026)) form.year = data.year
    if (!form.authorsText.trim() && data.author_names?.length) form.authorsText = data.author_names.join(', ')
    if (!form.methodsText.trim() && data.methods?.length) form.methodsText = data.methods.join(', ')
    if (!form.datasetsText.trim() && data.datasets?.length) form.datasetsText = data.datasets.join(', ')
    if (!form.abstract.trim() && data.abstract) form.abstract = data.abstract
    createPdfHint.value = `已自动从 PDF 解析元数据（共 ${data.page_count || 0} 页），核对后点击「确认入库」即可同步托管原文并建全文索引。`
  } catch (err) {
    if (!form.title.trim()) form.title = file.name.replace(/\.pdf$/i, '')
    createPdfHint.value = `自动预解析失败（${extractError(err)}），您仍可手动补全信息后提交，入库时将继续尝试上传 PDF。`
  } finally {
    createPdfParsing.value = false
  }
}

function openBatchUpload() {
  batchIdemKey.value = `upload-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
  batchResult.value = null
  batchFiles.value = []
  showBatchModal.value = true
}

async function submitCreate() {
  if (!form.title.trim()) {
    toast('请填写文献标题，或先选择论文 PDF 自动识别标题', true)
    return
  }
  submitting.value = true
  try {
    const { data: created } = await api.post(
      '/literatures',
      {
        title: form.title,
        doi: form.doi || null,
        year: form.year,
        venue: form.venue,
        author_names: splitTags(form.authorsText),
        methods: splitTags(form.methodsText),
        datasets: splitTags(form.datasetsText),
        abstract: form.abstract,
      },
      { headers: { 'X-Idempotency-Key': createIdemKey.value } },
    )
    if (createPdfFile.value && created?.id) {
      try {
        const fd = new FormData()
        fd.append('file', createPdfFile.value)
        const { data: pdfRes } = await api.post(`/literatures/${created.id}/attachment`, fd, {
          headers: { 'Content-Type': 'multipart/form-data' },
        })
        showCreateModal.value = false
        clearCreatePdf()
        toast(`文献 #${created.id} 与原版 PDF（${pdfRes.page_count} 页）已成功入库并同步至 Whoosh 全文索引`)
        await loadList(1)
        return
      } catch (pdfErr) {
        showCreateModal.value = false
        clearCreatePdf()
        toast(`文献 #${created.id} 元数据已入库，但 PDF 附件上传失败：${extractError(pdfErr)}，可在列表点「传PDF」重试`, true)
        await loadList(1)
        return
      }
    }
    showCreateModal.value = false
    clearCreatePdf()
    toast('文献已成功入库并同步至 Whoosh 全文索引')
    await loadList(1)
  } catch (err) {
    toast(extractError(err), true)
  } finally {
    submitting.value = false
  }
}

function openEditMeta(lit: any) {
  editingLit.value = lit
  Object.assign(editForm, {
    title: lit.title || '',
    doi: lit.doi || '',
    year: lit.year || 2026,
    venue: lit.venue || '',
    abstract: lit.abstract || '',
    comment: '',
  })
}

async function submitEditMeta() {
  if (!editingLit.value) return
  submitting.value = true
  try {
    await api.put(`/literatures/${editingLit.value.id}`, {
      title: editForm.title,
      doi: editForm.doi || null,
      year: editForm.year,
      venue: editForm.venue,
      abstract: editForm.abstract,
      comment: editForm.comment || '更新文献元数据',
      version: editingLit.value.version,
    })
    const wasInactive = editingLit.value.workflow_status === 'withdrawn' || editingLit.value.status === 'disabled'
    editingLit.value = null
    toast(
      wasInactive
        ? '文献元数据已保存（当前处于撤回或停用状态，未写入检索索引，上架请点「重新通过上架」或「启用」）'
        : '文献元数据更新成功并已同步全文索引',
    )
    await loadList(page.value)
  } catch (err) {
    toast(extractError(err), true)
  } finally {
    submitting.value = false
  }
}

function openFlowAction(lit: any, action: string) {
  flowModal.lit = lit
  flowModal.action = action
  flowModal.comment = ''
}

async function confirmFlowAction() {
  if (!flowModal.lit) return
  submitting.value = true
  try {
    await api.post(`/literatures/${flowModal.lit.id}/workflow`, {
      action: flowModal.action,
      comment: flowModal.comment.trim() || `前端操作：${flowActionLabel(flowModal.action, flowModal.lit)}`,
      version: flowModal.lit.version,
    })
    toast(`文献 #${flowModal.lit.id} 已执行「${flowActionLabel(flowModal.action, flowModal.lit)}」并记录流转日志`)
    flowModal.lit = null
    await loadList(page.value)
  } catch (err) {
    toast(extractError(err), true)
  } finally {
    submitting.value = false
  }
}

function openTagModal(lit: any) {
  taggingLit.value = lit
  const base = lit.pending_tags || null
  tagForm.topic_ids = base?.topic_ids?.length ? [...base.topic_ids] : lit.topics.map((t: any) => t.id)
  tagForm.methodsText = (base?.methods || lit.methods || []).join(', ')
  tagForm.datasetsText = (base?.datasets || lit.datasets || []).join(', ')
  tagForm.keywordsText = (base?.keywords || lit.keywords || []).join(', ')
  tagForm.comment = base?.comment || ''
}

function openReviewModal(lit: any) {
  reviewingLit.value = lit
  reviewComment.value = ''
}

async function submitReview(action: 'approve' | 'reject') {
  if (!reviewingLit.value) return
  try {
    await api.post(`/literatures/${reviewingLit.value.id}/workflow`, {
      action,
      comment: reviewComment.value || (action === 'approve' ? '核实无误，同意更改论文标签' : '原标签准确，本次保持不变'),
      version: reviewingLit.value.version,
    })
    toast(
      action === 'approve'
        ? '已同意更改论文标签并同步 Whoosh 索引，结果已站内回信通知团队负责人'
        : '已驳回申请，原论文标签保持不变，结果已站内回信通知团队负责人',
    )
    reviewingLit.value = null
    await loadList(page.value)
  } catch (err) {
    toast(extractError(err), true)
  }
}

async function submitTagging() {
  if (!taggingLit.value) return
  submitting.value = true
  try {
    const { data } = await api.post(`/literatures/${taggingLit.value.id}/tag`, {
      topic_ids: tagForm.topic_ids,
      methods: splitTags(tagForm.methodsText),
      datasets: splitTags(tagForm.datasetsText),
      keywords: splitTags(tagForm.keywordsText),
      comment: tagForm.comment,
      version: taggingLit.value.version,
    })
    taggingLit.value = null
    if (data.workflow_status === 'pending_review') {
      toast('标签修改申请已提交给文献管理员审核（原标签暂保持不变），审核结果将站内回信通知您')
    } else {
      toast('论文正式标签已更新生效，Whoosh 全文索引已同步')
    }
    await loadList(page.value)
  } catch (err) {
    toast(extractError(err), true)
  } finally {
    submitting.value = false
  }
}

async function toggleStatus(lit: any) {
  try {
    const { data } = await api.post(`/literatures/${lit.id}/toggle-status`, { version: lit.version })
    toast(
      data.status === 'disabled'
        ? `文献 #${lit.id} 已停用并移出统计与索引（如需彻底清理，可点击该行「彻底删除」）`
        : `文献 #${lit.id} 已重新启用`,
    )
    await loadList(page.value)
  } catch (err) {
    toast(extractError(err), true)
  }
}

function openDeleteModal(lit: any) {
  deletingLit.value = lit
}

async function confirmDeleteLit() {
  if (!deletingLit.value) return
  submitting.value = true
  try {
    const target = deletingLit.value
    await api.delete(`/literatures/${target.id}`)
    deletingLit.value = null
    toast(`文献 #${target.id}《${target.title}》已彻底物理删除并记入安全审计日志`)
    const nextPage = items.value.length <= 1 && page.value > 1 ? page.value - 1 : page.value
    await loadList(nextPage)
  } catch (err) {
    toast(extractError(err), true)
  } finally {
    submitting.value = false
  }
}

function triggerPdfUpload(litId: number) {
  uploadingPdfLitId.value = litId
  pdfInputEl.value?.click()
}

async function handlePdfChange(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file || !uploadingPdfLitId.value) return
  const fd = new FormData()
  fd.append('file', file)
  try {
    const { data } = await api.post(`/literatures/${uploadingPdfLitId.value}/attachment`, fd)
    toast(`PDF 上传并解析成功（共 ${data.page_count} 页），全文已进入 Whoosh 索引`)
    await loadList(page.value)
  } catch (err) {
    toast(extractError(err), true)
  } finally {
    input.value = ''
  }
}

function onBatchFilesSelected(e: Event) {
  const input = e.target as HTMLInputElement
  batchFiles.value = Array.from(input.files || [])
  batchIdemKey.value = `upload-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
  batchResult.value = null
}

async function submitBatchUpload() {
  batchUploading.value = true
  batchResult.value = null
  const fd = new FormData()
  batchFiles.value.forEach((f) => fd.append('files', f))
  fd.append('auto_tag', 'true')
  try {
    const { data } = await api.post('/literatures/batch-upload', fd, {
      headers: { 'Content-Type': 'multipart/form-data', 'X-Idempotency-Key': batchIdemKey.value },
      timeout: 180000,
    })
    batchResult.value = data
    toast(`批量导入完成：新增 ${data.inserted_count} 篇，去重 ${data.duplicate_count} 篇，失败 ${data.error_count} 篇`)
    await loadList(1)
  } catch (err) {
    toast(extractError(err), true)
  } finally {
    batchUploading.value = false
  }
}

async function runQuickStressImport() {
  stressLoading.value = true
  try {
    const stamp = Date.now()
    const itemsBatch = Array.from({ length: 100 }, (_, i) => ({
      title: `Concurrent Spatio-Temporal Literature Batch ${stamp} #${i + 1}`,
      doi: `10.9999/demo.${stamp}.${i + 1}`,
      abstract: `Evaluates DCRNN, GAT and GraphRAG methods on METR-LA and arXiv benchmark scenario ${i + 1}.`,
      year: 2019 + (i % 8),
      venue: i % 2 === 0 ? 'NeurIPS' : 'ICLR',
      author_names: [`Demo Researcher ${(i % 15) + 1}`],
    }))
    const { data } = await api.post(
      '/literatures/batch-import',
      { items: itemsBatch, auto_tag: true, async_index: false },
      { headers: { 'X-Idempotency-Key': `stress-${stamp}` } },
    )
    toast(`线程池并行导入 100 篇完成：新增 ${data.inserted_count} 篇，耗时 ${data.elapsed_seconds} 秒（可在任务中心一键回滚）`)
    await loadList(1)
  } catch (err) {
    toast(extractError(err), true)
  } finally {
    stressLoading.value = false
  }
}

async function createQuickTopic() {
  if (!quickTopic.name.trim() || !quickTopic.code.trim()) {
    toast('请填写新主题名称与唯一编码', true)
    return
  }
  try {
    const { data } = await api.post('/topics', {
      name: quickTopic.name.trim(),
      code: quickTopic.code.trim().toUpperCase(),
      keywords: [quickTopic.name.trim()],
      description: '标引流程中快速创建的研究主题',
    })
    const tRes = await api.get('/topics', { params: { page_size: 100, status: 'active' } })
    topics.value = tRes.data.items || []
    if (!tagForm.topic_ids.includes(data.id)) {
      tagForm.topic_ids.push(data.id)
    }
    quickTopic.name = ''
    quickTopic.code = ''
    showQuickTopic.value = false
    toast(`已新建主题「${data.name}」并自动勾选`)
  } catch (err) {
    toast(extractError(err), true)
  }
}

onMounted(async () => {
  if (typeof route.query.workflow_status === 'string') {
    filters.workflow_status = route.query.workflow_status
  }
  if (route.query.overdue_only === '1' || route.query.overdue_only === 'true') {
    filters.overdue_only = true
  }
  const tRes = await api.get('/topics', { params: { page_size: 100, status: 'active' } })
  topics.value = tRes.data.items || []
  await loadList(1)
})
</script>
