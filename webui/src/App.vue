<template>
  <router-view v-if="isPublicRoute" />
  <div v-else class="main-shell">
    <aside class="sidebar no-print" :class="`role-${auth.user?.role || 'researcher'}`">
      <div class="brand">
        <div class="brand-mark" :style="{ background: brandGradient }">AS</div>
        <div>
          <div class="brand-name">AIScientist · 054</div>
          <div class="brand-sub">{{ auth.portalMeta.name }}</div>
        </div>
      </div>

      <div class="portal-strip">
        <span class="badge" :class="auth.portalMeta.badgeClass">{{ auth.portalMeta.name }}</span>
        <span class="portal-desc">{{ auth.portalMeta.desc }}</span>
      </div>

      <nav class="nav-group">
        <template v-for="(sec, sIdx) in navSections" :key="sec.caption">
          <div class="nav-caption" :style="sIdx > 0 ? 'margin-top: 16px' : ''">{{ sec.caption }}</div>
          <router-link v-for="item in sec.items" :key="item.to" :to="item.to" class="nav-link">
            <component :is="item.icon" :size="17" />
            <span>{{ item.label }}</span>
            <span v-if="item.tag" class="nav-tag">{{ item.tag }}</span>
          </router-link>
        </template>
      </nav>

      <div class="sidebar-footer">
        <div class="engine-pill" :class="{ online: engineOnline }">
          <span class="dot" />
          <span>{{ engineOnline ? 'AIScientist 6174 在线' : '本地确定性引擎就绪' }}</span>
        </div>
        <div class="user-card" v-if="auth.user">
          <div class="user-name">{{ auth.user.full_name }}</div>
          <div class="user-meta">
            <span class="badge" :class="auth.portalMeta.badgeClass">{{ auth.user.role_label }}</span>
            <span class="team-chip">{{ auth.user.team_name || (auth.isLibrarian ? '全局治理中心' : '尚未加入团队') }}</span>
          </div>
          <div v-if="auth.isTeamLead && auth.user.team_invite_code" class="invite-mini">
            <span>邀请码：<code>{{ auth.user.team_invite_code }}</code></span>
            <button type="button" class="mini-copy" @click="copyInviteCode(auth.user.team_invite_code)">
              {{ copiedInvite ? '已复制' : '复制' }}
            </button>
          </div>
          <button
            v-if="auth.needsTeamInvite"
            class="btn btn-sm btn-emerald"
            style="width: 100%; margin-top: 8px"
            @click="openJoinModal"
          >
            + 凭邀请码加入团队
          </button>
          <button class="btn btn-sm" style="width: 100%; margin-top: 8px" @click="handleLogout">
            <LogOut :size="14" /> 切换账号 / 退出
          </button>
        </div>
      </div>
    </aside>

    <div class="main-column">
      <header class="topbar no-print">
        <div class="topbar-left">
          <span class="crumb-title">{{ pageTitle }}</span>
          <span class="badge" :class="auth.portalMeta.badgeClass">{{ auth.portalMeta.name }}</span>
        </div>
        <div class="topbar-right">
          <button class="btn btn-sm" @click="toggleReminders">
            <Bell :size="15" />
            <span>提醒</span>
            <span v-if="unreadCount > 0" class="badge badge-rose">{{ unreadCount }}</span>
          </button>
        </div>
      </header>

      <div v-if="showReminders" class="reminder-drawer no-print">
        <div class="card-title" style="flex-wrap: wrap; gap: 6px">
          <span>站内回信与节点提醒（{{ reminders.length }}）</span>
          <div style="display: flex; align-items: center; gap: 6px">
            <button v-if="unreadCount > 0" class="btn btn-sm" @click="markAllRead">全部已读</button>
            <button v-if="readCount > 0" class="btn btn-sm btn-danger" @click="clearReadReminders">清空已读</button>
            <button class="btn btn-sm" @click="showReminders = false">关闭</button>
          </div>
        </div>
        <div v-if="reminders.length === 0" class="empty-state">暂无站内回信或提醒记录</div>
        <div v-for="r in reminders" :key="r.id" class="rem-item" :class="{ unread: !r.is_read }">
          <div class="rem-msg">{{ r.message }}</div>
          <div class="rem-meta">
            <span class="badge" :class="reminderBadgeClass(r.reminder_type)">{{ reminderTypeLabel(r.reminder_type) }}</span>
            <span v-if="r.created_at" style="font-size: 11px; color: var(--ink-500)">{{ r.created_at.slice(0, 19).replace('T', ' ') }}</span>
            <button v-if="!r.is_read" class="btn btn-sm" @click="markRead(r.id)">标记已读</button>
            <button v-else class="btn btn-sm btn-danger" @click="deleteReminder(r.id)">删除</button>
          </div>
        </div>
      </div>

      <main class="main-content">
        <div
          v-if="auth.needsTeamInvite"
          class="alert alert-warn no-print"
          style="margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap"
        >
          <span>
            <strong>尚未加入研发团队：</strong>您当前为新注册的普通研发人员，需输入团队负责人提供的<strong>团队邀请码</strong>加入研发团队后，才可协作查看本组共享综述与笔记。
          </span>
          <button class="btn btn-sm btn-emerald" @click="openJoinModal">输入团队邀请码加入</button>
        </div>
        <div
          v-if="auth.accessNotice"
          class="alert alert-error no-print"
          style="margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; gap: 12px"
        >
          <span>{{ auth.accessNotice }}</span>
          <button class="btn btn-sm" @click="auth.clearAccessNotice()">知道了</button>
        </div>
        <router-view :key="`${auth.user?.id || 0}-${auth.user?.team_id || 0}`" />
      </main>
    </div>

    <!-- 全局「凭团队邀请码加入研发团队」弹窗 -->
    <div v-if="showJoinModal" class="modal-backdrop no-print" @click.self="showJoinModal = false">
      <div class="modal-box" style="max-width: 460px">
        <div class="modal-head">
          <span>凭团队邀请码加入研发团队</span>
          <button class="btn btn-sm" @click="showJoinModal = false">关闭</button>
        </div>
        <div class="modal-body">
          <div v-if="joinError" class="alert alert-error">{{ joinError }}</div>
          <div class="alert alert-info">
            请向您的团队负责人获取团队专属邀请码（如 <code>ITS-2026</code>），验证通过后立即绑定团队并解锁本组共享综述与笔记功能。
          </div>
          <div>
            <label class="field-label">团队邀请码 *</label>
            <input
              v-model="joinCodeInput"
              class="input"
              style="font-family: Consolas, monospace; font-size: 16px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em"
              placeholder="请输入邀请码，如 ITS-2026"
              @keyup.enter="submitJoinTeam"
            />
          </div>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="showJoinModal = false">稍后再说</button>
          <button class="btn btn-emerald" :disabled="joiningTeam" @click="submitJoinTeam">
            {{ joiningTeam ? '验证中...' : '确认加入团队' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch, type Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  BarChart3,
  Bell,
  BookOpen,
  ClipboardCheck,
  Database,
  GitBranch,
  LogOut,
  Search,
  ShieldCheck,
  Sparkles,
  Tags,
} from 'lucide-vue-next'
import { api, extractError } from '@/api/client'
import { useAuthStore } from '@/stores/auth'

interface NavItem {
  to: string
  label: string
  icon: Component
  tag?: string
}
interface NavSection {
  caption: string
  items: NavItem[]
}

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const isPublicRoute = computed(() => Boolean(route.meta.public))
const engineOnline = ref(false)
const showReminders = ref(false)
const reminders = ref<Array<{ id: number; reminder_type: string; message: string; is_read: boolean; created_at?: string }>>([])
const unreadCount = computed(() => reminders.value.filter((r) => !r.is_read).length)
const readCount = computed(() => reminders.value.filter((r) => r.is_read).length)
const showJoinModal = ref(false)
const joinCodeInput = ref('')
const joinError = ref('')
const joiningTeam = ref(false)
const copiedInvite = ref(false)

const reminderTypeLabel = (t: string) =>
  ({
    review_pending: '待审标签申请',
    review_approved: '标签回信·已更改',
    review_rejected: '标签回信·未更改',
    overdue_tagging: '超期预警',
    clue_shared: '团队笔记通知',
    team_joined: '新成员加入',
    index_failed: '索引失败',
  }[t] || t)

const reminderBadgeClass = (t: string) =>
  ({
    review_pending: 'badge-amber',
    review_approved: 'badge-green',
    review_rejected: 'badge-rose',
    overdue_tagging: 'badge-rose',
    clue_shared: 'badge-violet',
    team_joined: 'badge-green',
    index_failed: 'badge-rose',
  }[t] || 'badge-amber')

function openJoinModal() {
  joinCodeInput.value = ''
  joinError.value = ''
  showJoinModal.value = true
}

async function submitJoinTeam() {
  if (!joinCodeInput.value.trim()) {
    joinError.value = '请输入团队邀请码'
    return
  }
  joiningTeam.value = true
  joinError.value = ''
  try {
    await auth.joinTeam(joinCodeInput.value.trim())
    showJoinModal.value = false
    await fetchShellStatus()
  } catch (err) {
    joinError.value = extractError(err)
  } finally {
    joiningTeam.value = false
  }
}

async function copyInviteCode(code: string) {
  try {
    await navigator.clipboard.writeText(code)
    copiedInvite.value = true
    setTimeout(() => { copiedInvite.value = false }, 1800)
  } catch {
    // clipboard fallback ignored
  }
}

const brandGradient = computed(() => {
  if (auth.isLibrarian) return 'linear-gradient(135deg, #d97706, #b45309)'
  if (auth.isTeamLead) return 'linear-gradient(135deg, #7c3aed, #2563eb)'
  return 'linear-gradient(135deg, #2563eb, #059669)'
})

/** 按 RBAC 角色动态生成专属侧边栏导航（三类角色菜单结构与职责完全区分） */
const navSections = computed<NavSection[]>(() => {
  if (auth.isLibrarian) {
    return [
      {
        caption: '全局知识库治理',
        items: [
          { to: '/dashboard', label: '全库治理总览与报表', icon: BarChart3 },
          { to: '/literatures', label: '文献批量入库与终审', icon: BookOpen },
          { to: '/master', label: '基础台账（作者·主题·团队）', icon: Database },
          { to: '/audit', label: '异步任务与安全审计', icon: ShieldCheck, tag: '专属' },
        ],
      },
      {
        caption: '全局检索与图谱质检',
        items: [
          { to: '/search', label: '全文检索与索引重建', icon: Search },
          { to: '/citations', label: '引文网络质检', icon: GitBranch },
        ],
      },
    ]
  }
  if (auth.isTeamLead) {
    return [
      {
        caption: '团队审核与决策',
        items: [
          { to: '/dashboard', label: '团队看板与待办审核', icon: BarChart3 },
          { to: '/literatures', label: '文献查阅与标引申请', icon: ClipboardCheck },
          { to: '/synthesis', label: '团队综述审批与共享', icon: Sparkles, tag: '审批' },
        ],
      },
      {
        caption: '科研支撑与分类维护',
        items: [
          { to: '/search', label: '全文与批量检索', icon: Search },
          { to: '/citations', label: '引文网络分析', icon: GitBranch },
          { to: '/master', label: '主题与作者维护', icon: Tags },
        ],
      },
    ]
  }
  // 研发人员（一线科研工作端）：隐藏全部后台管理/台账/运维审计模块
  return [
    {
      caption: '科研检索与脉络分析',
      items: [
        { to: '/search', label: '全文与批量检索', icon: Search },
        { to: '/literatures', label: '公共文献库查阅', icon: BookOpen },
        { to: '/citations', label: '引文网络分析', icon: GitBranch },
      ],
    },
    {
      caption: '团队知识沉淀',
      items: [
        { to: '/synthesis', label: '综述线索与团队笔记', icon: Sparkles },
      ],
    },
  ]
})

const pageTitle = computed(() => {
  for (const sec of navSections.value) {
    const found = sec.items.find((it) => it.to === route.path)
    if (found) return found.label
  }
  return '科技文献科研工作台'
})

async function fetchShellStatus() {
  if (!auth.isLoggedIn) return
  try {
    const [healthRes, remRes] = await Promise.all([api.get('/health'), api.get('/reminders')])
    engineOnline.value = Boolean(healthRes.data?.aiscientist?.server_online)
    reminders.value = remRes.data || []
  } catch {
    // ignore transient poll failures
  }
}

async function toggleReminders() {
  showReminders.value = !showReminders.value
  if (showReminders.value) await fetchShellStatus()
}

async function markRead(id: number) {
  await api.post(`/reminders/${id}/read`)
  const target = reminders.value.find((r) => r.id === id)
  if (target) target.is_read = true
}

async function markAllRead() {
  await api.post('/reminders/read-all')
  reminders.value.forEach((r) => {
    r.is_read = true
  })
}

async function deleteReminder(id: number) {
  await api.delete(`/reminders/${id}`)
  reminders.value = reminders.value.filter((r) => r.id !== id)
}

async function clearReadReminders() {
  await api.delete('/reminders/read')
  reminders.value = reminders.value.filter((r) => !r.is_read)
}

function handleLogout() {
  auth.logout()
  router.push('/login')
}

onMounted(() => {
  if (auth.isLoggedIn) {
    auth.refreshMe()
    fetchShellStatus()
  }
})

watch(() => auth.isLoggedIn, (logged) => {
  if (logged) fetchShellStatus()
})

watch(() => route.fullPath, () => {
  if (auth.isLoggedIn) fetchShellStatus()
})
</script>

<style scoped>
.main-shell {
  display: flex;
  min-height: 100vh;
}
.sidebar {
  width: 264px;
  flex-shrink: 0;
  background: var(--ink-950);
  color: #e2e8f0;
  display: flex;
  flex-direction: column;
  padding: 18px 14px;
  position: sticky;
  top: 0;
  height: 100vh;
  border-right: 3px solid transparent;
}
.sidebar.role-researcher {
  border-right-color: #10b981;
}
.sidebar.role-team_lead {
  background: #131126;
  border-right-color: #7c3aed;
}
.sidebar.role-librarian {
  background: #161410;
  border-right-color: #f59e0b;
}
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 4px 8px 14px;
  border-bottom: 1px solid rgba(148, 163, 184, 0.16);
}
.brand-mark {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 800;
  font-size: 14px;
  color: #fff;
}
.brand-name {
  font-weight: 750;
  font-size: 15px;
  color: #f8fafc;
}
.brand-sub {
  font-size: 11px;
  color: #94a3b8;
  margin-top: 2px;
}
.portal-strip {
  margin-top: 12px;
  padding: 9px 10px;
  border-radius: 9px;
  background: rgba(255, 255, 255, 0.05);
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.portal-desc {
  font-size: 11px;
  color: #94a3b8;
  line-height: 1.4;
}
.nav-group {
  margin-top: 16px;
  flex: 1;
  overflow-y: auto;
}
.nav-caption {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: #64748b;
  padding: 0 10px 8px;
}
.nav-link {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 9px;
  color: #cbd5e1;
  font-size: 13.5px;
  font-weight: 500;
  margin-bottom: 4px;
  transition: all 0.15s;
}
.nav-link:hover {
  background: rgba(255, 255, 255, 0.08);
  color: #fff;
}
.nav-link.router-link-active {
  background: var(--accent);
  color: #fff;
  font-weight: 650;
}
.sidebar.role-team_lead .nav-link.router-link-active {
  background: #6d28d9;
}
.sidebar.role-librarian .nav-link.router-link-active {
  background: #b45309;
}
.nav-tag {
  margin-left: auto;
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.18);
  color: #fff;
}
.sidebar-footer {
  border-top: 1px solid rgba(148, 163, 184, 0.16);
  padding-top: 12px;
}
.engine-pill {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 11.5px;
  padding: 6px 10px;
  border-radius: 8px;
  background: rgba(148, 163, 184, 0.12);
  color: #cbd5e1;
  margin-bottom: 10px;
}
.engine-pill .dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #f59e0b;
}
.engine-pill.online .dot {
  background: #10b981;
}
.user-card {
  background: rgba(255, 255, 255, 0.05);
  border-radius: 10px;
  padding: 10px;
}
.user-name {
  font-size: 13px;
  font-weight: 650;
  color: #f8fafc;
}
.user-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 6px;
  align-items: center;
}
.team-chip {
  font-size: 11px;
  color: #94a3b8;
}
.invite-mini {
  margin-top: 8px;
  padding: 5px 8px;
  border-radius: 7px;
  background: rgba(124, 58, 237, 0.22);
  border: 1px solid rgba(167, 139, 250, 0.35);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: 11px;
  color: #e9d5ff;
}
.invite-mini code {
  font-family: Consolas, monospace;
  font-weight: 700;
  color: #ffffff;
  letter-spacing: 0.04em;
}
.mini-copy {
  border: none;
  background: rgba(255, 255, 255, 0.18);
  color: #ffffff;
  font-size: 10.5px;
  padding: 2px 7px;
  border-radius: 5px;
  cursor: pointer;
}
.mini-copy:hover {
  background: rgba(255, 255, 255, 0.3);
}
.main-column {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.topbar {
  height: 56px;
  background: #fff;
  border-bottom: 1px solid var(--border);
  padding: 0 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  position: sticky;
  top: 0;
  z-index: 40;
}
.topbar-left {
  display: flex;
  align-items: center;
  gap: 12px;
}
.crumb-title {
  font-weight: 700;
  font-size: 14.5px;
}
.main-content {
  padding: 22px 26px 40px;
  max-width: 1460px;
  width: 100%;
  margin: 0 auto;
}
.reminder-drawer {
  position: fixed;
  top: 64px;
  right: 24px;
  width: 380px;
  max-height: 70vh;
  overflow-y: auto;
  background: #fff;
  border: 1px solid var(--border-strong);
  border-radius: 12px;
  box-shadow: var(--shadow-md);
  padding: 16px;
  z-index: 120;
}
.rem-item {
  padding: 10px;
  border-radius: 8px;
  border: 1px solid var(--border);
  margin-bottom: 8px;
  font-size: 12.5px;
}
.rem-item.unread {
  background: #fffbeb;
  border-color: #fde68a;
}
.rem-meta {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 6px;
}
</style>
