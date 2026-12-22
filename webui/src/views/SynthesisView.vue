<template>
  <div>
    <div class="page-header">
      <div>
        <h1>{{ auth.isTeamLead ? '团队综述审批与共享工作台' : '综述线索生成与团队共享工作台' }}</h1>
        <p class="page-subtitle">
          {{
            auth.isTeamLead
              ? '团队负责人撰写/导入的笔记直接定稿发布；成员草稿/修订中仅作者本人可见，待其点击「提交审核」后才会进入上方审批区'
              : '正式共享区仅展示已批准定稿的笔记；您的草稿或获批退回修订的笔记仅您本人可见，改好后点击「提交审核」才展示给团队负责人审批'
          }}
        </p>
      </div>
      <div class="toolbar">
        <span class="badge" :class="aiStatus?.server_online ? 'badge-green' : 'badge-amber'">
          {{ aiStatus?.server_online ? 'AIScientist 6174 深度引擎在线' : 'AIScientist 6174 未启动（离线确定性模式可用）' }}
        </span>
        <button v-if="auth.isTeamLead" class="btn btn-emerald" @click="openBatchNoteModal">批量导入团队笔记</button>
        <button class="btn btn-primary" @click="openNoteModal()">
          {{ auth.isTeamLead ? '+ 发布团队笔记' : '+ 新建我的笔记草稿' }}
        </button>
      </div>
    </div>

    <div v-if="msg" class="alert" :class="msgErr ? 'alert-error' : 'alert-success'" style="margin-bottom: 14px">{{ msg }}</div>

    <!-- 一、智能综述线索生成器 -->
    <div class="card" style="margin-bottom: 18px">
      <div class="card-title">智能综述线索生成器（支持确定性证据聚合 + AIScientist 魔改增强）</div>
      <div class="toolbar" style="margin-bottom: 14px">
        <select v-model="synForm.topic_id" class="select" style="width: 200px">
          <option :value="null">全部主题</option>
          <option v-for="t in topics" :key="t.id" :value="t.id">{{ t.name }}</option>
        </select>
        <input v-model="synForm.query" class="input" style="flex: 1; min-width: 220px" placeholder="可选：输入聚焦检索意图（如 城市轨道交通、多图时空注意力、牵引网、GraphRAG）" />
        <label style="font-size: 13px; display: inline-flex; align-items: center; gap: 6px">
          <input type="checkbox" v-model="synForm.use_aiscientist" /> 启用 AIScientist 深度引擎
        </label>
        <label style="font-size: 13px; display: inline-flex; align-items: center; gap: 6px">
          <input type="checkbox" v-model="synForm.save_as_team_note" />
          {{ auth.isTeamLead ? '自动保存并直接定稿发布' : '自动保存为我的草稿（待提交审核）' }}
        </label>
        <button class="btn btn-emerald" :disabled="generating" @click="runSynthesis">
          {{ generating ? (synForm.use_aiscientist ? 'AIScientist 深度推理中...' : '提炼中...') : '生成可追溯综述线索' }}
        </button>
      </div>

      <div v-if="synResult">
        <div class="alert alert-info" style="margin-bottom: 14px">
          已围绕《<strong>{{ synResult.topic_name }}</strong>》聚合 <strong>{{ synResult.paper_count }}</strong> 篇文献、
          <strong>{{ synResult.edge_count }}</strong> 条引文，生成 <strong>{{ synResult.clues.length }}</strong> 组可追溯综述线索。
          引擎状态：{{ synResult.aiscientist?.engine }}
        </div>

        <div v-for="clue in synResult.clues" :key="clue.clue_id" class="clue-box">
          <div style="display: flex; justify-content: space-between; align-items: center; gap: 10px">
            <strong>{{ clue.clue_id }} · {{ clue.title }}</strong>
            <span class="badge badge-violet">{{ clue.category }}</span>
          </div>
          <p style="margin: 8px 0 10px; font-size: 13px; line-height: 1.65; color: var(--ink-800)">{{ clue.summary }}</p>
          <div class="anchor-list">
            <button
              v-for="(anc, i) in clue.evidence_anchors"
              :key="i"
              class="anchor-chip"
              @click="openOrigin(anc.literature_id, anc.page, anc.quote)"
            >
              溯源原文 [Lit#{{ anc.literature_id }} · {{ anc.year }} · P.{{ anc.page }}] {{ anc.title.slice(0, 28) }}
            </button>
          </div>
        </div>

        <div v-if="synResult.aiscientist?.markdown" class="card" style="background: #f8fafc; margin-top: 12px">
          <div class="card-title">AIScientist (writing-agent) 深度综述增强输出</div>
          <pre style="white-space: pre-wrap; margin: 0; font-size: 13px; line-height: 1.65">{{ synResult.aiscientist.markdown }}</pre>
        </div>
      </div>
    </div>

    <!-- ====================================================================== -->
    <!-- 团队负责人视角：严格拆分为「待我审批区」+「本团队正式共享库」+「成员草稿历史区」 -->
    <!-- ====================================================================== -->
    <template v-if="auth.isTeamLead">
      <!-- 卡片 A：待我审批的成员申请（新发布审核 + 修改申请审批，与正式共享库完全分离） -->
      <div class="card pending-card" style="margin-bottom: 18px">
        <div class="card-title">
          <div style="display: flex; align-items: center; gap: 10px">
            <span>待我审批的成员申请（发布审批 / 修改申请）</span>
            <span class="badge" :class="pendingNotes.length > 0 ? 'badge-rose' : 'badge-green'">
              待处理 {{ pendingNotes.length }} 条
            </span>
          </div>
          <span class="badge badge-violet">审批通过前不公开给其他成员 · 同意修改后即撤出共享区退回草稿</span>
        </div>

        <div class="table-wrap" v-if="pendingNotes.length">
          <table class="data-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>申请类型 / 标题 / 修改或提交说明</th>
                <th>提交成员</th>
                <th>当前状态</th>
                <th>审批操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="n in pendingNotes" :key="n.id">
                <td>#{{ n.id }}</td>
                <td style="max-width: 440px">
                  <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap">
                    <span class="badge" :class="n.workflow_status === 'edit_requested' ? 'badge-amber' : 'badge-violet'">
                      {{ n.workflow_status === 'edit_requested' ? '申请修改已共享笔记' : '申请发布至团队共享' }}
                    </span>
                    <strong>{{ n.title }}</strong>
                    <span class="badge badge-blue">{{ noteTypeLabel(n.note_type) }}</span>
                    <span v-if="n.attachment_path" class="badge badge-violet">含附件</span>
                  </div>
                  <div v-if="n.review_comment" class="pending-reason">
                    {{ n.workflow_status === 'edit_requested' ? '修改理由：' : '提审说明：' }}{{ n.review_comment }}
                  </div>
                  <div style="font-size: 12px; color: var(--ink-600); margin-top: 4px">{{ n.content.slice(0, 130) }}</div>
                </td>
                <td>
                  <div>{{ n.author_name }}</div>
                  <div class="badge badge-green" style="margin-top: 4px">{{ n.team_name }}</div>
                </td>
                <td>
                  <span class="badge" :class="n.workflow_status === 'edit_requested' ? 'badge-amber' : 'badge-violet'">
                    {{ statusLabel(n.workflow_status) }}
                  </span>
                  <div style="font-size: 11px; color: var(--ink-500); margin-top: 3px">v{{ n.version }}</div>
                </td>
                <td>
                  <div class="toolbar" style="gap: 6px">
                    <button class="btn btn-sm" @click="openNoteDetail(n.id)">全文与流转</button>
                    <button v-if="n.attachment_path" class="btn btn-sm" @click="downloadNoteAttachment(n)">下附件</button>
                    <template v-if="n.workflow_status === 'submitted'">
                      <button class="btn btn-sm btn-emerald" @click="openFlowModal(n, 'approve')">批准共享</button>
                      <button class="btn btn-sm btn-danger" @click="openFlowModal(n, 'reject')">驳回</button>
                    </template>
                    <template v-else-if="n.workflow_status === 'edit_requested'">
                      <button class="btn btn-sm btn-emerald" @click="openFlowModal(n, 'approve_edit')">同意修改（退回修订）</button>
                      <button class="btn btn-sm btn-danger" @click="openFlowModal(n, 'reject_edit')">拒绝修改</button>
                    </template>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else class="empty-state" style="padding: 18px">
          当前没有待审批的成员发布申请或修改申请。
        </div>
      </div>

      <!-- 卡片 B：本团队正式共享笔记与综述（仅已定稿/已批准共享 approved） -->
      <div class="card" style="margin-bottom: 18px">
        <div class="card-title">
          <span>本团队正式共享笔记与综述（仅【{{ auth.user?.team_name || '当前团队' }}】全员可见 · 已定稿共 {{ sharedMeta.total }} 条）</span>
          <div class="toolbar">
            <input v-model="sharedFilters.q" class="input" style="width: 170px" placeholder="搜索标题或正文" @keyup.enter="loadSharedNotes(1)" />
            <select v-model="sharedFilters.note_type" class="select" style="width: 125px" @change="loadSharedNotes(1)">
              <option value="">全部类型</option>
              <option value="reading_note">研读笔记</option>
              <option value="review_clue">综述线索</option>
              <option value="method_comparison">方法对比</option>
              <option value="ai_synthesis">AI 综述草稿</option>
            </select>
            <select v-model="sharedFilters.status" class="select" style="width: 135px" @change="loadSharedNotes(1)">
              <option value="all">全部（含停用）</option>
              <option value="active">仅看启用</option>
              <option value="disabled">仅看已停用</option>
            </select>
            <button class="btn btn-sm btn-primary" @click="loadSharedNotes(1)">查询</button>
          </div>
        </div>

        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>标题 / 类型 / 溯源锚点 / 附件</th>
                <th>作者与团队</th>
                <th>定稿状态</th>
                <th>管理操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="n in sharedNotes" :key="n.id" :class="{ 'row-disabled': n.status === 'disabled' }">
                <td>#{{ n.id }}</td>
                <td style="max-width: 440px">
                  <strong :class="{ 'title-disabled': n.status === 'disabled' }">{{ n.title }}</strong>
                  <span class="badge badge-blue" style="margin-left: 6px">{{ noteTypeLabel(n.note_type) }}</span>
                  <span v-if="n.attachment_path" class="badge badge-violet" style="margin-left: 4px">含附件</span>
                  <span v-if="n.status === 'disabled'" class="badge badge-rose" style="margin-left: 4px">已停用 · 成员不可见</span>
                  <div style="font-size: 12.5px; color: var(--ink-600); margin-top: 4px">{{ n.content.slice(0, 150) }}</div>
                  <div class="anchor-list" style="margin-top: 6px" v-if="n.evidence_anchors?.length">
                    <button
                      v-for="(a, idx) in n.evidence_anchors.slice(0, 3)"
                      :key="idx"
                      class="anchor-chip"
                      @click="openOrigin(a.literature_id, a.page, a.quote)"
                    >
                      Lit#{{ a.literature_id }} (P.{{ a.page || 1 }})
                    </button>
                  </div>
                </td>
                <td>
                  <div>{{ n.author_name }}</div>
                  <div class="badge badge-green" style="margin-top: 4px">{{ n.team_name }}</div>
                </td>
                <td>
                  <span v-if="n.status === 'disabled'" class="badge badge-rose">已停用（已下架）</span>
                  <span v-else class="badge badge-green">{{ statusLabel(n.workflow_status) }}</span>
                  <div style="font-size: 11px; color: var(--ink-500); margin-top: 3px">v{{ n.version }}</div>
                  <div v-if="n.review_comment" style="font-size: 11.5px; color: var(--ink-500); margin-top: 2px">{{ n.review_comment }}</div>
                </td>
                <td>
                  <div class="toolbar" style="gap: 6px">
                    <button class="btn btn-sm" @click="openNoteDetail(n.id)">全文与流转</button>
                    <button class="btn btn-sm" @click="openNoteModal(n)">编辑</button>
                    <button class="btn btn-sm" @click="triggerNoteAttachment(n.id)">传附件</button>
                    <button v-if="n.attachment_path" class="btn btn-sm" @click="downloadNoteAttachment(n)">下附件</button>
                    <button v-if="n.status === 'active'" class="btn btn-sm" @click="openFlowModal(n, 'withdraw')">撤回</button>
                    <button
                      class="btn btn-sm"
                      :class="n.status === 'active' ? 'btn-danger' : 'btn-emerald'"
                      @click="toggleNoteStatus(n)"
                    >
                      {{ n.status === 'active' ? '停用' : '恢复启用' }}
                    </button>
                  </div>
                </td>
              </tr>
              <tr v-if="!sharedNotes.length">
                <td colspan="5" class="empty-state">本团队暂无正式共享笔记，团队负责人可直接点击右上角「+ 发布团队笔记」定稿发布</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="pagination">
          <span>共 {{ sharedMeta.total }} 条正式共享笔记 · 第 {{ sharedMeta.page }} / {{ Math.max(sharedMeta.pages, 1) }} 页</span>
          <div class="toolbar">
            <button class="btn btn-sm" :disabled="sharedMeta.page <= 1" @click="loadSharedNotes(sharedMeta.page - 1)">上一页</button>
            <button class="btn btn-sm" :disabled="sharedMeta.page >= sharedMeta.pages" @click="loadSharedNotes(sharedMeta.page + 1)">下一页</button>
          </div>
        </div>
      </div>

      <!-- 卡片 C：已驳回与已撤回历史记录（仅历史审批留痕，绝不提前展示成员修改中的草稿） -->
      <div class="card">
        <div class="card-title">
          <span>已驳回与已撤回历史记录（成员编写/修订中的草稿仅本人可见，提交审核前不在此展示 · 共 {{ leadDraftNotes.length }} 条）</span>
          <button class="btn btn-sm" @click="showLeadDrafts = !showLeadDrafts">
            {{ showLeadDrafts ? '收起列表' : '展开查看' }}
          </button>
        </div>
        <div v-if="showLeadDrafts">
          <div class="table-wrap" v-if="leadDraftNotes.length">
            <table class="data-table">
              <thead>
                <tr><th>ID</th><th>标题 / 类型 / 处理意见</th><th>作者</th><th>状态</th><th>操作</th></tr>
              </thead>
              <tbody>
                <tr v-for="n in leadDraftNotes" :key="n.id">
                  <td>#{{ n.id }}</td>
                  <td style="max-width: 440px">
                    <strong>{{ n.title }}</strong>
                    <span class="badge badge-blue" style="margin-left: 6px">{{ noteTypeLabel(n.note_type) }}</span>
                    <div v-if="n.review_comment" style="font-size: 12px; color: var(--ink-600); margin-top: 3px">{{ n.review_comment }}</div>
                  </td>
                  <td>{{ n.author_name }}</td>
                  <td>
                    <span class="badge" :class="n.workflow_status === 'rejected' ? 'badge-rose' : 'badge-amber'">
                      {{ statusLabel(n.workflow_status) }}
                    </span>
                    <div style="font-size: 11px; color: var(--ink-500); margin-top: 2px">v{{ n.version }}</div>
                  </td>
                  <td>
                    <div class="toolbar" style="gap: 6px">
                      <button class="btn btn-sm" @click="openNoteDetail(n.id)">全文与流转</button>
                      <button
                        v-if="n.author_user_id === auth.user?.id && n.workflow_status === 'withdrawn'"
                        class="btn btn-sm btn-emerald"
                        @click="openFlowModal(n, 'reopen')"
                      >
                        重新发布
                      </button>
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-else class="empty-state" style="padding: 16px">当前没有已驳回或已撤回的历史记录</div>
        </div>
      </div>
    </template>

    <!-- ====================================================================== -->
    <!-- 普通研发人员视角：上方「团队正式共享库（仅已批准）」+ 下方「我的个人草稿与审批进度」 -->
    <!-- ====================================================================== -->
    <template v-else>
      <!-- 卡片 A：本团队正式共享笔记与综述（严格只显示已批准共享，不暴露任何半成品） -->
      <div class="card" style="margin-bottom: 18px">
        <div class="card-title">
          <span>本团队正式共享笔记与综述（仅【{{ auth.user?.team_name || '当前团队' }}】已批准共享 · 共 {{ sharedMeta.total }} 条）</span>
          <div class="toolbar">
            <input v-model="sharedFilters.q" class="input" style="width: 170px" placeholder="搜索标题或正文" @keyup.enter="loadSharedNotes(1)" />
            <select v-model="sharedFilters.note_type" class="select" style="width: 130px" @change="loadSharedNotes(1)">
              <option value="">全部类型</option>
              <option value="reading_note">研读笔记</option>
              <option value="review_clue">综述线索</option>
              <option value="method_comparison">方法对比</option>
              <option value="ai_synthesis">AI 综述草稿</option>
            </select>
            <button class="btn btn-sm btn-primary" @click="loadSharedNotes(1)">查询</button>
          </div>
        </div>

        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>标题 / 类型 / 溯源锚点 / 附件</th>
                <th>作者与团队</th>
                <th>共享状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="n in sharedNotes" :key="n.id">
                <td>#{{ n.id }}</td>
                <td style="max-width: 440px">
                  <strong>{{ n.title }}</strong>
                  <span class="badge badge-blue" style="margin-left: 6px">{{ noteTypeLabel(n.note_type) }}</span>
                  <span v-if="n.attachment_path" class="badge badge-violet" style="margin-left: 4px">含附件</span>
                  <div style="font-size: 12.5px; color: var(--ink-600); margin-top: 4px">{{ n.content.slice(0, 150) }}</div>
                  <div class="anchor-list" style="margin-top: 6px" v-if="n.evidence_anchors?.length">
                    <button
                      v-for="(a, idx) in n.evidence_anchors.slice(0, 3)"
                      :key="idx"
                      class="anchor-chip"
                      @click="openOrigin(a.literature_id, a.page, a.quote)"
                    >
                      Lit#{{ a.literature_id }} (P.{{ a.page || 1 }})
                    </button>
                  </div>
                </td>
                <td>
                  <div>{{ n.author_name }}</div>
                  <div class="badge badge-green" style="margin-top: 4px">{{ n.team_name }}</div>
                </td>
                <td>
                  <span v-if="n.workflow_status === 'edit_requested' && n.author_user_id === auth.user?.id" class="badge badge-amber">
                    已申请修改·待负责人同意
                  </span>
                  <span v-else class="badge badge-green">已批准共享</span>
                  <div style="font-size: 11px; color: var(--ink-500); margin-top: 3px">v{{ n.version }}</div>
                </td>
                <td>
                  <div class="toolbar" style="gap: 6px">
                    <button class="btn btn-sm" @click="openNoteDetail(n.id)">全文与流转</button>
                    <button v-if="n.attachment_path" class="btn btn-sm" @click="downloadNoteAttachment(n)">下附件</button>
                    <button
                      v-if="n.author_user_id === auth.user?.id && n.workflow_status === 'approved'"
                      class="btn btn-sm btn-primary"
                      @click="openFlowModal(n, 'request_edit')"
                    >
                      申请修改
                    </button>
                    <span
                      v-else-if="n.author_user_id === auth.user?.id && n.workflow_status === 'edit_requested'"
                      style="font-size: 11.5px; color: var(--amber); font-weight: 600"
                    >
                      等待负责人同意修改
                    </span>
                  </div>
                </td>
              </tr>
              <tr v-if="!sharedNotes.length">
                <td colspan="5" class="empty-state">本团队暂无已批准共享的笔记，您可新建草稿并提交团队负责人审核</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="pagination">
          <span>共 {{ sharedMeta.total }} 条正式共享笔记 · 第 {{ sharedMeta.page }} / {{ Math.max(sharedMeta.pages, 1) }} 页</span>
          <div class="toolbar">
            <button class="btn btn-sm" :disabled="sharedMeta.page <= 1" @click="loadSharedNotes(sharedMeta.page - 1)">上一页</button>
            <button class="btn btn-sm" :disabled="sharedMeta.page >= sharedMeta.pages" @click="loadSharedNotes(sharedMeta.page + 1)">下一页</button>
          </div>
        </div>
      </div>

      <!-- 卡片 B：我的未发布草稿与审批进度（草稿/修订中仅本人可见，点击提交审核后才展示给团队负责人） -->
      <div class="card my-draft-card">
        <div class="card-title">
          <span>我的草稿与审批进度（草稿/修订中仅您本人可见，提交审核后展示给团队负责人，批准后公开给全组 · 共 {{ myNotes.length }} 条）</span>
          <span class="badge badge-amber">个人编辑与提审区</span>
        </div>

        <div class="table-wrap" v-if="myNotes.length">
          <table class="data-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>标题 / 类型 / 负责人批示</th>
                <th>当前状态</th>
                <th>我的操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="n in myNotes" :key="n.id">
                <td>#{{ n.id }}</td>
                <td style="max-width: 480px">
                  <strong>{{ n.title }}</strong>
                  <span class="badge badge-blue" style="margin-left: 6px">{{ noteTypeLabel(n.note_type) }}</span>
                  <span v-if="n.attachment_path" class="badge badge-violet" style="margin-left: 4px">含附件</span>
                  <div v-if="n.review_comment" class="pending-reason">{{ n.review_comment }}</div>
                  <div style="font-size: 12px; color: var(--ink-600); margin-top: 4px">{{ n.content.slice(0, 140) }}</div>
                </td>
                <td>
                  <span
                    class="badge"
                    :class="n.workflow_status === 'submitted' ? 'badge-violet' : n.workflow_status === 'rejected' ? 'badge-rose' : 'badge-amber'"
                  >
                    {{ statusLabel(n.workflow_status) }}
                  </span>
                  <div style="font-size: 11px; color: var(--ink-500); margin-top: 3px">v{{ n.version }}</div>
                </td>
                <td>
                  <div class="toolbar" style="gap: 6px">
                    <button class="btn btn-sm" @click="openNoteDetail(n.id)">全文与流转</button>
                    <button v-if="n.workflow_status === 'draft'" class="btn btn-sm" @click="openNoteModal(n)">编辑</button>
                    <button v-if="n.workflow_status === 'draft'" class="btn btn-sm" @click="triggerNoteAttachment(n.id)">传附件</button>
                    <button v-if="n.attachment_path" class="btn btn-sm" @click="downloadNoteAttachment(n)">下附件</button>
                    <button v-if="n.workflow_status === 'draft'" class="btn btn-sm btn-primary" @click="openFlowModal(n, 'submit')">提交审核</button>
                    <button v-if="n.workflow_status === 'draft' || n.workflow_status === 'submitted'" class="btn btn-sm" @click="openFlowModal(n, 'withdraw')">撤回</button>
                    <button v-if="n.workflow_status === 'rejected' || n.workflow_status === 'withdrawn'" class="btn btn-sm btn-primary" @click="openFlowModal(n, 'reopen')">重开编辑</button>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else class="empty-state" style="padding: 18px">
          您当前没有未发布的草稿或待审笔记；点击右上角「+ 新建我的笔记草稿」或由上方生成器保存即可开始撰写。
        </div>
      </div>
    </template>

    <input ref="noteAttachInput" type="file" accept=".pdf,.md,.txt,.csv,.png,.jpg" style="display: none" @change="handleNoteAttachChange" />

    <!-- 新建/编辑笔记弹窗 -->
    <div v-if="showNoteModal" class="modal-backdrop" @click.self="showNoteModal = false">
      <div class="modal-box">
        <div class="modal-head">
          <span>
            {{
              editingNote
                ? `编辑团队笔记 #${editingNote.id}（v${editingNote.version}）`
                : auth.isTeamLead
                  ? '发布本团队正式笔记/综述线索（直接定稿）'
                  : '新建个人笔记草稿（审批通过前仅本人与负责人可见）'
            }}
          </span>
          <button class="btn btn-sm" @click="showNoteModal = false">关闭</button>
        </div>
        <div class="modal-body">
          <div><label class="field-label">标题 *（同团队内自动重复校验）</label><input v-model="noteForm.title" class="input" /></div>
          <div class="grid-2">
            <div>
              <label class="field-label">类型</label>
              <select v-model="noteForm.note_type" class="select">
                <option value="reading_note">研读笔记</option>
                <option value="review_clue">综述线索</option>
                <option value="method_comparison">方法对比</option>
                <option value="ai_synthesis">AI 综述草稿</option>
              </select>
            </div>
            <div>
              <label class="field-label">关联原文 ID（可选）</label>
              <input v-model="noteForm.literature_id" type="number" class="input" placeholder="如：3" />
            </div>
          </div>
          <div><label class="field-label">笔记/综述正文 *</label><textarea v-model="noteForm.content" class="textarea" style="min-height: 140px" /></div>
          <div v-if="editingNote">
            <label class="field-label">修改备注（写入状态流转历史）</label>
            <input v-model="noteForm.comment" class="input" placeholder="如：补充实验消融对比结论" />
          </div>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="showNoteModal = false">取消</button>
          <button class="btn btn-primary" :disabled="submitting" @click="saveNote">
            {{
              submitting
                ? '保存中...'
                : editingNote
                  ? '保存修改'
                  : auth.isTeamLead
                    ? '保存并直接定稿发布（全团队可见）'
                    : '保存为草稿（仅本人与负责人可见）'
            }}
          </button>
        </div>
      </div>
    </div>

    <!-- 流转审批 / 修改申请 / 撤回意见弹窗 -->
    <div v-if="flowModal.note" class="modal-backdrop" @click.self="flowModal.note = null">
      <div class="modal-box" style="max-width: 520px">
        <div class="modal-head">
          <span>确认执行【{{ flowActionLabel(flowModal.action) }}】· 笔记 #{{ flowModal.note.id }}</span>
          <button class="btn btn-sm" @click="flowModal.note = null">关闭</button>
        </div>
        <div class="modal-body">
          <div class="alert alert-info"><strong>{{ flowModal.note.title }}</strong></div>
          <div v-if="flowModal.action === 'request_edit'" class="alert alert-warn" style="font-size: 12.5px">
            提交修改申请后需等待团队负责人审批；负责人同意后，该笔记将自动撤出团队共享区变为“仅您本人与负责人可见”，待您修改完成再重新提交审核。
          </div>
          <div v-else-if="flowModal.action === 'approve_edit'" class="alert alert-warn" style="font-size: 12.5px">
            同意修改后，该笔记将立即从正式团队共享库撤下并退回给作者修订（此时仅作者本人与您可见），修订后需再次提交审核。
          </div>
          <div>
            <label class="field-label">
              {{ flowModal.action === 'request_edit' ? '申请修改原因（提交给团队负责人审批）*' : '流转/审批意见（将记录操作人、时间与意见，并通知相关成员）' }}
            </label>
            <input
              v-model="flowModal.comment"
              class="input"
              :placeholder="flowModal.action === 'request_edit' ? '例如：第2节实验数据引用页码有误，申请退回修订' : '请输入审批意见、驳回原因或撤回说明'"
            />
          </div>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="flowModal.note = null">取消</button>
          <button class="btn btn-primary" :disabled="submitting" @click="confirmNoteFlow">确认执行</button>
        </div>
      </div>
    </div>

    <!-- 笔记全文 + 原文锚点 + 附件 + 状态流转历史弹窗 -->
    <div v-if="viewingNote" class="modal-backdrop" @click.self="viewingNote = null">
      <div class="modal-box" style="max-width: 820px">
        <div class="modal-head">
          <span>团队笔记全文与审批流转 · #{{ viewingNote.id }}</span>
          <button class="btn btn-sm" @click="viewingNote = null">关闭</button>
        </div>
        <div class="modal-body">
          <h3 style="margin: 0">{{ viewingNote.title }}</h3>
          <div class="tag-list">
            <span class="badge badge-blue">{{ noteTypeLabel(viewingNote.note_type) }}</span>
            <span class="badge badge-green">{{ viewingNote.team_name }}</span>
            <span class="badge">作者：{{ viewingNote.author_name }}</span>
            <span class="badge badge-amber">状态：{{ statusLabel(viewingNote.workflow_status) }}</span>
            <span v-if="viewingNote.attachment_path" class="badge badge-violet">已挂载附件</span>
          </div>
          <div v-if="viewingNote.review_comment" class="alert alert-info">
            <strong>最新审核/流转意见：</strong>{{ viewingNote.review_comment }}
          </div>
          <pre style="white-space: pre-wrap; margin: 0; background: #f8fafc; padding: 14px; border-radius: 10px; font-size: 13px; line-height: 1.7; font-family: inherit">{{ viewingNote.content }}</pre>
          <div v-if="viewingNote.evidence_anchors?.length">
            <div class="field-label">原文溯源锚点（点击核对原论文）</div>
            <div class="anchor-list">
              <button
                v-for="(a, idx) in viewingNote.evidence_anchors"
                :key="idx"
                class="anchor-chip"
                @click="openOrigin(a.literature_id, a.page, a.quote)"
              >
                [Lit#{{ a.literature_id }} · P.{{ a.page || 1 }}] {{ a.title }}
              </button>
            </div>
          </div>
          <div v-if="viewingNote.transitions?.length">
            <div class="field-label">状态变更历史（操作人 · 时间 · 意见）</div>
            <div v-for="tr in viewingNote.transitions" :key="tr.id" class="tr-row">
              <span class="badge badge-blue">{{ flowActionLabel(tr.action) }}</span>
              <span>{{ tr.from_status ? statusLabel(tr.from_status) : '初始' }} → {{ statusLabel(tr.to_status) }}</span>
              <span>操作人：{{ tr.operator_name }}</span>
              <span class="badge">{{ (tr.created_at || '').slice(0, 19).replace('T', ' ') }}</span>
              <span style="color: var(--ink-600)">意见：{{ tr.comment || '无' }}</span>
            </div>
          </div>
        </div>
        <div class="modal-foot">
          <button v-if="viewingNote.attachment_path" class="btn btn-sm btn-primary" @click="downloadNoteAttachment(viewingNote)">下载附件</button>
          <button class="btn btn-sm" @click="viewingNote = null">关闭</button>
        </div>
      </div>
    </div>

    <!-- 团队负责人：批量导入团队笔记弹窗（导入直接定稿） -->
    <div v-if="showBatchNoteModal" class="modal-backdrop" @click.self="showBatchNoteModal = false">
      <div class="modal-box" style="max-width: 640px">
        <div class="modal-head">
          <span>批量导入本团队正式笔记（直接定稿发布 · 自动标题去重）</span>
          <button class="btn btn-sm" @click="showBatchNoteModal = false">关闭</button>
        </div>
        <div class="modal-body">
          <div class="alert alert-info">支持粘贴 JSON 数组（字段：<code>title</code>、<code>content</code>、<code>note_type</code>、<code>literature_id</code>）。</div>
          <textarea v-model="batchNoteJson" class="textarea" style="min-height: 170px; font-family: monospace; font-size: 12px" />
        </div>
        <div class="modal-foot">
          <button class="btn" @click="showBatchNoteModal = false">取消</button>
          <button class="btn btn-emerald" :disabled="submitting" @click="submitBatchNotes">开始批量导入并定稿</button>
        </div>
      </div>
    </div>

    <LiteratureDetailModal :literature-id="detailLitId" :highlight-page="detailPage" :highlight-quote="detailQuote" @close="detailLitId = null" />
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { api, extractError } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import LiteratureDetailModal from '@/components/LiteratureDetailModal.vue'

const auth = useAuthStore()
const topics = ref<any[]>([])

// 正式共享库（全团队可见；负责人默认看全部含已停用，停用后原地标红提示）
const sharedNotes = ref<any[]>([])
const sharedMeta = reactive({ total: 0, page: 1, pages: 1 })
const sharedFilters = reactive({ q: '', note_type: '', status: 'all' })

// 团队负责人：待审批队列 + 成员草稿历史
const pendingNotes = ref<any[]>([])
const leadDraftNotes = ref<any[]>([])
const showLeadDrafts = ref(false)

// 研发人员：我的未发布草稿与审批进度
const myNotes = ref<any[]>([])

const aiStatus = ref<any>(null)
const synResult = ref<any>(null)
const generating = ref(false)
const submitting = ref(false)
const msg = ref('')
const msgErr = ref(false)

const showNoteModal = ref(false)
const editingNote = ref<any>(null)
const noteIdemKey = ref('')
const viewingNote = ref<any>(null)
const detailLitId = ref<number | null>(null)
const detailPage = ref(1)
const detailQuote = ref('')

const noteAttachInput = ref<HTMLInputElement | null>(null)
const attachNoteId = ref<number | null>(null)
const showBatchNoteModal = ref(false)
const batchNoteIdemKey = ref('')
const batchNoteJson = ref('')

const flowModal = reactive<{ note: any; action: string; comment: string }>({
  note: null,
  action: 'submit',
  comment: '',
})

const noteTypeLabel = (t: string) =>
  ({
    reading_note: '研读笔记',
    review_clue: '综述线索',
    method_comparison: '方法对比',
    ai_synthesis: 'AI 综述草稿',
  }[t] || t)

const statusLabel = (s: string) =>
  ({
    draft: '草稿/修订中',
    submitted: '待审核发布',
    approved: '已批准共享',
    edit_requested: '修改申请待批',
    rejected: '已驳回',
    withdrawn: '已撤回',
  }[s] || s)

const flowActionLabel = (a: string) =>
  ({
    create: '创建草稿',
    publish: '负责人直接定稿',
    batch_import: '批量导入定稿',
    update: '编辑修订',
    toggle_status: '启停切换',
    submit: '提交审核',
    approve: '批准团队共享',
    reject: '驳回修订',
    request_edit: '申请修改已共享笔记',
    approve_edit: '同意修改（退回草稿）',
    reject_edit: '拒绝修改（保持共享）',
    withdraw: '撤回',
    reopen: '重开编辑',
  }[a] || a)

const synForm = reactive<{ topic_id: number | null; query: string; use_aiscientist: boolean; save_as_team_note: boolean }>({
  topic_id: 1,
  query: '',
  use_aiscientist: false,
  save_as_team_note: false,
})

const noteForm = reactive<{ title: string; content: string; note_type: string; literature_id: string | number; comment: string }>({
  title: '',
  content: '',
  note_type: 'review_clue',
  literature_id: '',
  comment: '',
})

function notify(text: string, isErr = false) {
  msg.value = text
  msgErr.value = isErr
}

async function loadSharedNotes(p = 1) {
  sharedMeta.page = p
  const params: Record<string, any> = { scope: 'shared', page: p, page_size: 12 }
  if (sharedFilters.q.trim()) params.q = sharedFilters.q.trim()
  if (sharedFilters.note_type) params.note_type = sharedFilters.note_type
  if (auth.isTeamLead) params.status = sharedFilters.status || 'all'
  const { data } = await api.get('/notes', { params })
  sharedNotes.value = data.items || []
  sharedMeta.total = data.total || 0
  sharedMeta.pages = data.pages || 1
}

async function loadRoleAuxiliaryLists() {
  if (auth.isTeamLead) {
    const [pRes, dRes] = await Promise.all([
      api.get('/notes', { params: { scope: 'pending', page: 1, page_size: 50 } }),
      api.get('/notes', { params: { scope: 'drafts', status: 'all', page: 1, page_size: 50 } }),
    ])
    pendingNotes.value = pRes.data.items || []
    leadDraftNotes.value = dRes.data.items || []
  } else {
    const mRes = await api.get('/notes', { params: { scope: 'mine', page: 1, page_size: 50 } })
    myNotes.value = mRes.data.items || []
  }
}

async function refreshAllSections(sharedPage = sharedMeta.page) {
  await Promise.all([loadSharedNotes(sharedPage), loadRoleAuxiliaryLists()])
}

async function runSynthesis() {
  generating.value = true
  try {
    const { data } = await api.post('/synthesis/generate', synForm, {
      timeout: synForm.use_aiscientist ? 120000 : 30000,
    })
    synResult.value = data
    if (data.saved_note_id) {
      notify(
        data.saved_note_status === 'approved'
          ? `综述线索已生成并由负责人直接定稿发布（笔记 #${data.saved_note_id}）`
          : `综述线索已保存为您的个人草稿 #${data.saved_note_id}（审批通过前仅您本人与负责人可见）`,
      )
      await refreshAllSections(1)
    } else {
      notify(`已生成 ${data.clues.length} 组可追溯综述线索`)
    }
  } catch (err) {
    notify(extractError(err), true)
  } finally {
    generating.value = false
  }
}

async function openNoteDetail(id: number) {
  try {
    const { data } = await api.get(`/notes/${id}`)
    viewingNote.value = data
  } catch (err) {
    notify(extractError(err), true)
  }
}

function openNoteModal(n?: any) {
  editingNote.value = n || null
  noteIdemKey.value = `note-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
  noteForm.title = n?.title || ''
  noteForm.content = n?.content || ''
  noteForm.note_type = n?.note_type || 'review_clue'
  noteForm.literature_id = n?.literature_id ?? ''
  noteForm.comment = ''
  showNoteModal.value = true
}

async function saveNote() {
  submitting.value = true
  try {
    const litId = noteForm.literature_id === '' || noteForm.literature_id === null ? null : Number(noteForm.literature_id)
    if (editingNote.value) {
      await api.put(`/notes/${editingNote.value.id}`, {
        title: noteForm.title,
        content: noteForm.content,
        note_type: noteForm.note_type,
        literature_id: Number.isFinite(litId) ? litId : null,
        comment: noteForm.comment || '编辑笔记内容',
        version: editingNote.value.version,
      })
      notify('团队笔记更新成功（已通过乐观锁校验）')
    } else {
      await api.post(
        '/notes',
        {
          title: noteForm.title,
          content: noteForm.content,
          note_type: noteForm.note_type,
          literature_id: Number.isFinite(litId) ? litId : null,
        },
        { headers: { 'X-Idempotency-Key': noteIdemKey.value } },
      )
      notify(
        auth.isTeamLead
          ? '团队笔记已直接定稿发布，本团队全体成员立即可见'
          : '个人笔记草稿已保存（仅您本人与团队负责人可见，编辑完成后请点击「提交审核」）',
      )
    }
    showNoteModal.value = false
    await refreshAllSections(editingNote.value ? sharedMeta.page : 1)
  } catch (err) {
    notify(extractError(err), true)
  } finally {
    submitting.value = false
  }
}

function openFlowModal(n: any, action: string) {
  flowModal.note = n
  flowModal.action = action
  flowModal.comment = ''
}

async function confirmNoteFlow() {
  if (!flowModal.note) return
  if (flowModal.action === 'request_edit' && !flowModal.comment.trim()) {
    notify('请先填写申请修改原因，以便团队负责人审批', true)
    return
  }
  submitting.value = true
  try {
    await api.post(`/notes/${flowModal.note.id}/workflow`, {
      action: flowModal.action,
      comment: flowModal.comment.trim() || `操作：${flowActionLabel(flowModal.action)}`,
      version: flowModal.note.version,
    })
    notify(`笔记 #${flowModal.note.id} 已执行「${flowActionLabel(flowModal.action)}」并记录流转日志`)
    flowModal.note = null
    await refreshAllSections(sharedMeta.page)
  } catch (err) {
    notify(extractError(err), true)
  } finally {
    submitting.value = false
  }
}

async function toggleNoteStatus(n: any) {
  try {
    await api.post(`/notes/${n.id}/toggle-status`, { version: n.version })
    notify(`已切换笔记 #${n.id} 启停状态`)
    await refreshAllSections(sharedMeta.page)
  } catch (err) {
    notify(extractError(err), true)
  }
}

function triggerNoteAttachment(noteId: number) {
  attachNoteId.value = noteId
  noteAttachInput.value?.click()
}

async function handleNoteAttachChange(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file || !attachNoteId.value) return
  const fd = new FormData()
  fd.append('file', file)
  try {
    await api.post(`/notes/${attachNoteId.value}/attachment`, fd)
    notify(`笔记 #${attachNoteId.value} 附件「${file.name}」上传成功`)
    await refreshAllSections(sharedMeta.page)
  } catch (err) {
    notify(extractError(err), true)
  } finally {
    input.value = ''
  }
}

async function downloadNoteAttachment(n: any) {
  try {
    const resp = await api.get(`/notes/${n.id}/attachment`, { responseType: 'blob' })
    const url = URL.createObjectURL(new Blob([resp.data]))
    const ext = String(n.attachment_path || '').split('.').pop() || 'bin'
    const a = document.createElement('a')
    a.href = url
    a.download = `note_${n.id}_attachment.${ext}`
    a.click()
    URL.revokeObjectURL(url)
  } catch (err) {
    notify(extractError(err), true)
  }
}

function openBatchNoteModal() {
  batchNoteIdemKey.value = `batch-note-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
  batchNoteJson.value = JSON.stringify(
    [
      {
        title: '批量导入示例：多图注意力对比记录',
        content: '对比 PVCGN 与 2026 城轨多图时空注意力在高峰时段进出站客流预测中的 NRMSE 表现。',
        note_type: 'method_comparison',
        literature_id: 17,
      },
    ],
    null,
    2,
  )
  showBatchNoteModal.value = true
}

async function submitBatchNotes() {
  submitting.value = true
  try {
    const items = JSON.parse(batchNoteJson.value)
    if (!Array.isArray(items) || !items.length) {
      notify('请输入非空 JSON 数组', true)
      return
    }
    const { data } = await api.post(
      '/notes/batch-import',
      { items },
      { headers: { 'X-Idempotency-Key': batchNoteIdemKey.value } },
    )
    showBatchNoteModal.value = false
    notify(`批量导入团队笔记完成：新增 ${data.created} 条（直接定稿共享），跳过重复/无效 ${data.skipped} 条`)
    await refreshAllSections(1)
  } catch (err) {
    notify(err instanceof SyntaxError ? `JSON 格式错误：${err.message}` : extractError(err), true)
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
  const [tRes, aiRes] = await Promise.all([api.get('/topics', { params: { page_size: 100, status: 'active' } }), api.get('/aiscientist/status')])
  topics.value = tRes.data.items || []
  aiStatus.value = aiRes.data
  await refreshAllSections(1)
})
</script>

<style scoped>
.pending-card {
  border-top: 4px solid #7c3aed;
  background: linear-gradient(180deg, #faf5ff 0%, #ffffff 78px);
}
.my-draft-card {
  border-top: 4px solid #f59e0b;
  background: linear-gradient(180deg, #fffbeb 0%, #ffffff 72px);
}
.pending-reason {
  margin-top: 5px;
  padding: 5px 9px;
  border-radius: 6px;
  background: #fef3c7;
  color: #92400e;
  font-size: 12px;
  font-weight: 500;
}
.row-disabled {
  background: #fff1f2 !important;
  opacity: 0.88;
}
.row-disabled td:first-child {
  border-left: 3px solid #e11d48;
}
.title-disabled {
  color: var(--ink-500);
  text-decoration: line-through;
}
.clue-box {
  border: 1px solid var(--border);
  border-left: 4px solid var(--emerald);
  border-radius: 10px;
  padding: 14px;
  margin-bottom: 12px;
  background: #fff;
}
.anchor-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.anchor-chip {
  border: 1px solid #a7f3d0;
  background: var(--emerald-soft);
  color: #065f46;
  border-radius: 999px;
  padding: 4px 10px;
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
}
.anchor-chip:hover {
  background: var(--emerald);
  color: #fff;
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
