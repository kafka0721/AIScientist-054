<template>
  <div class="login-page">
    <div class="bg-orb orb-1" />
    <div class="bg-orb orb-2" />
    <div class="bg-grid" />

    <section class="login-hero">
      <div class="hero-badge">
        <Sparkles :size="14" />
        <span>AIScientist 054 · 科技文献科研工作台</span>
      </div>
      <h1>科技文献检索与<br />综述线索生成系统</h1>
      <p class="hero-desc">
        面向企业研发团队的端到端文献知识库：融合 FastAPI、Whoosh 全文检索、NetworkX 引文网络分析与
        AIScientist 深度综述引擎，让每一条综述线索皆可精准回溯至原版 PDF 页码。
      </p>

      <div class="hero-metrics">
        <div class="hm">
          <span class="hm-val">1000 篇 / &lt;10min</span>
          <small>ThreadPool 并行解析入库</small>
        </div>
        <div class="hm">
          <span class="hm-val">&lt; 1 秒响应</span>
          <small>Whoosh BM25F + 多进程检索</small>
        </div>
        <div class="hm">
          <span class="hm-val">100% 可追溯</span>
          <small>引文边与线索直达原文页码</small>
        </div>
      </div>

      <div class="role-pill-row">
        <span class="r-pill r-admin"><span class="r-dot" /> 文献管理员 · 全局治理与标签终审</span>
        <span class="r-pill r-lead"><span class="r-dot" /> 团队负责人 · 综述审批与团队邀请码</span>
        <span class="r-pill r-dev"><span class="r-dot" /> 研发人员 · 凭邀请码入组与科研检索</span>
      </div>
    </section>

    <section class="login-panel">
      <div class="panel-accent-bar" />

      <!-- 注册完成后：普通研发人员专属「输入团队邀请码加入团队」引导步 -->
      <template v-if="pendingJoinStep">
        <div class="panel-header">
          <div class="success-pill">
            <CheckCircle2 :size="15" />
            <span>账号注册成功 · {{ auth.user?.full_name }}（研发人员）</span>
          </div>
          <h2>请输入团队邀请码</h2>
          <p>普通研发人员注册完成后，需通过团队负责人提供的专属邀请码加入研发团队，方可共享本组综述线索与协作笔记。</p>
        </div>

        <div v-if="errorMsg" class="alert alert-error" style="margin-bottom: 14px">{{ errorMsg }}</div>

        <form @submit.prevent="submitPostRegisterJoin" class="login-form">
          <div class="input-group">
            <label class="field-label">团队邀请码 *</label>
            <div class="input-shell invite-shell">
              <KeyRound :size="16" class="input-icon" />
              <input
                v-model="joinCode"
                class="shell-input invite-input"
                placeholder="例如：ITS-2026"
                required
              />
            </div>
            <small class="field-tip">可向您的团队负责人（看板顶部 / 侧边栏）或文献管理员（团队管理）获取团队邀请码</small>
          </div>

          <button type="submit" class="login-submit login-submit-green" :disabled="joining">
            <span>{{ joining ? '正在验证邀请码...' : '验证邀请码并进入团队工作台' }}</span>
            <ArrowRight v-if="!joining" :size="16" />
          </button>

          <button type="button" class="skip-join-btn" :disabled="joining" @click="enterWithoutTeam">
            暂未拿到邀请码，先进入检索文献（稍后可随时在顶部输入加入）
          </button>
        </form>
      </template>

      <!-- 常规双 Tab：账号登录 / 注册新账号 -->
      <template v-else>
        <div class="mode-tabs">
          <button type="button" class="mode-tab" :class="{ active: mode === 'login' }" @click="switchMode('login')">
            账号登录
          </button>
          <button type="button" class="mode-tab" :class="{ active: mode === 'register' }" @click="switchMode('register')">
            <UserPlus :size="14" />
            <span>注册新账号</span>
          </button>
        </div>

        <div v-if="errorMsg" class="alert alert-error" style="margin-bottom: 14px">{{ errorMsg }}</div>

        <!-- TAB 1: 登录 -->
        <template v-if="mode === 'login'">
          <div class="panel-header">
            <h2>欢迎登录工作台</h2>
            <p>三类角色严格 RBAC 权限隔离 · 团队私有笔记安全托管</p>
          </div>

          <form @submit.prevent="submitLogin" class="login-form">
            <div class="input-group">
              <label class="field-label">用户名</label>
              <div class="input-shell">
                <User :size="16" class="input-icon" />
                <input v-model="username" class="shell-input" placeholder="请输入用户名" required autocomplete="username" />
              </div>
            </div>

            <div class="input-group">
              <label class="field-label">密码</label>
              <div class="input-shell">
                <Lock :size="16" class="input-icon" />
                <input
                  v-model="password"
                  :type="showPwd ? 'text' : 'password'"
                  class="shell-input"
                  placeholder="请输入密码"
                  required
                  autocomplete="current-password"
                />
                <button type="button" class="pwd-toggle" @click="showPwd = !showPwd" :title="showPwd ? '隐藏密码' : '显示密码'">
                  <EyeOff v-if="showPwd" :size="15" />
                  <Eye v-else :size="15" />
                </button>
              </div>
            </div>

            <button type="submit" class="login-submit" :disabled="loading">
              <span>{{ loading ? '正在验证身份...' : '登录工作台' }}</span>
              <ArrowRight v-if="!loading" :size="16" />
            </button>
          </form>

          <div class="demo-box">
            <div class="demo-title">
              <span>演示角色一键登录</span>
              <small>覆盖三类标准角色</small>
            </div>

            <div class="demo-list">
              <button
                v-for="acc in demoAccounts"
                :key="acc.username"
                type="button"
                class="role-card"
                :class="`rc-${acc.role}`"
                :disabled="loading"
                @click="quickLogin(acc.username, acc.password_hint)"
              >
                <div class="rc-icon">
                  <ShieldCheck v-if="acc.role === 'librarian'" :size="18" />
                  <Users v-else-if="acc.role === 'team_lead'" :size="18" />
                  <BookOpen v-else :size="18" />
                </div>
                <div class="rc-body">
                  <div class="rc-top">
                    <strong class="rc-name">{{ acc.display_name }}</strong>
                    <span class="rc-tag">{{ acc.role_label }}</span>
                  </div>
                  <div class="rc-sub">{{ acc.team_name }} · {{ acc.duty }}</div>
                </div>
                <ArrowRight :size="15" class="rc-arrow" />
              </button>
            </div>
          </div>
        </template>

        <!-- TAB 2: 注册 -->
        <template v-else>
          <div class="panel-header" style="margin-bottom: 0">
            <h2>注册工作台账号</h2>
            <p style="margin-bottom: 14px">选择您的业务身份，普通研发人员注册后凭邀请码加入团队</p>
          </div>

          <form @submit.prevent="submitRegister" class="login-form">
            <div class="input-group">
              <label class="field-label">选择身份角色 *</label>
              <div class="role-pick-grid">
                <button
                  type="button"
                  class="role-pick rp-researcher"
                  :class="{ selected: reg.role === 'researcher' }"
                  @click="reg.role = 'researcher'"
                >
                  <BookOpen :size="16" />
                  <strong>研发人员</strong>
                  <small>凭邀请码入组</small>
                </button>
                <button
                  type="button"
                  class="role-pick rp-team_lead"
                  :class="{ selected: reg.role === 'team_lead' }"
                  @click="reg.role = 'team_lead'"
                >
                  <Users :size="16" />
                  <strong>团队负责人</strong>
                  <small>建团队 / 管审批</small>
                </button>
                <button
                  type="button"
                  class="role-pick rp-librarian"
                  :class="{ selected: reg.role === 'librarian' }"
                  @click="reg.role = 'librarian'"
                >
                  <ShieldCheck :size="16" />
                  <strong>文献管理员</strong>
                  <small>全局治理中心</small>
                </button>
              </div>
            </div>

            <div class="reg-row-2">
              <div class="input-group">
                <label class="field-label">用户名 *</label>
                <div class="input-shell">
                  <User :size="15" class="input-icon" />
                  <input v-model="reg.username" class="shell-input" placeholder="3~64位英文数字" required minlength="3" />
                </div>
              </div>
              <div class="input-group">
                <label class="field-label">真实姓名 *</label>
                <div class="input-shell">
                  <input v-model="reg.full_name" class="shell-input" placeholder="如：林晓峰" required />
                </div>
              </div>
            </div>

            <div class="reg-row-2">
              <div class="input-group">
                <label class="field-label">设置密码 *</label>
                <div class="input-shell">
                  <Lock :size="15" class="input-icon" />
                  <input v-model="reg.password" type="password" class="shell-input" placeholder="至少 6 位" required minlength="6" />
                </div>
              </div>
              <div class="input-group">
                <label class="field-label">确认密码 *</label>
                <div class="input-shell">
                  <Lock :size="15" class="input-icon" />
                  <input v-model="reg.confirmPassword" type="password" class="shell-input" placeholder="再次输入密码" required minlength="6" />
                </div>
              </div>
            </div>

            <!-- 团队负责人：创建新团队（自动生成邀请码）或选择已有团队 -->
            <div v-if="reg.role === 'team_lead'" class="role-extra-box lead-extra">
              <div class="extra-toggle">
                <button type="button" :class="{ active: reg.leadTeamMode === 'create' }" @click="reg.leadTeamMode = 'create'">
                  创建全新研发团队（生成邀请码）
                </button>
                <button type="button" :class="{ active: reg.leadTeamMode === 'existing' }" @click="reg.leadTeamMode = 'existing'">
                  绑定已有团队
                </button>
              </div>
              <template v-if="reg.leadTeamMode === 'create'">
                <div class="reg-row-2" style="margin-top: 8px">
                  <input v-model="reg.new_team_name" class="input" placeholder="新团队名称 *（如：自动驾驶感知组）" />
                  <input v-model="reg.new_team_code" class="input" placeholder="团队编码（可选，如 AD-LAB）" />
                </div>
              </template>
              <template v-else>
                <select v-model="reg.team_id" class="select" style="margin-top: 8px">
                  <option :value="null">请选择已有研发团队</option>
                  <option v-for="t in publicTeams" :key="t.id" :value="t.id">{{ t.name }}（{{ t.code }}）</option>
                </select>
              </template>
            </div>

            <!-- 普通研发人员提示：注册后通过邀请码进团队 -->
            <div v-else-if="reg.role === 'researcher'" class="role-extra-box dev-extra">
              <strong>普通成员入组规则：</strong>注册完成后系统将引导您输入<strong>团队邀请码</strong>加入对应研发团队，即可解锁该团队的共享综述与协作笔记。
            </div>

            <!-- 文献管理员提示 -->
            <div v-else class="role-extra-box admin-extra">
              <strong>全局治理身份：</strong>文献管理员独立于所有研发团队，负责全库文献批导、正式标签终审、基础台账治理与安全审计。
            </div>

            <button type="submit" class="login-submit" :disabled="loading">
              <span>{{ loading ? '正在创建账号...' : reg.role === 'researcher' ? '注册并前往输入邀请码' : '完成注册并登录' }}</span>
              <ArrowRight v-if="!loading" :size="16" />
            </button>
          </form>
        </template>
      </template>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  ArrowRight,
  BookOpen,
  CheckCircle2,
  Eye,
  EyeOff,
  KeyRound,
  Lock,
  ShieldCheck,
  Sparkles,
  User,
  UserPlus,
  Users,
} from 'lucide-vue-next'
import { api, extractError } from '@/api/client'
import { useAuthStore, type UserRole } from '@/stores/auth'

interface DemoCard {
  username: string
  password_hint: string
  display_name: string
  role: UserRole
  role_label: string
  team_name: string
  duty: string
}

const router = useRouter()
const auth = useAuthStore()

const mode = ref<'login' | 'register'>('login')
const pendingJoinStep = ref(false)
const joinCode = ref('')
const joining = ref(false)

const username = ref('admin')
const password = ref('admin123')
const showPwd = ref(false)
const loading = ref(false)
const errorMsg = ref('')

const publicTeams = ref<Array<{ id: number; name: string; code: string; leader_name: string }>>([])

const reg = reactive({
  username: '',
  full_name: '',
  password: '',
  confirmPassword: '',
  role: 'researcher' as UserRole,
  leadTeamMode: 'create' as 'create' | 'existing',
  new_team_name: '',
  new_team_code: '',
  team_id: null as number | null,
})

const PRIMARY_ORDER = ['admin', 'lead_its', 'dev_its'] as const

const ROLE_DUTY: Record<UserRole, string> = {
  librarian: '全库批导 · 标签终审 · 安全审计',
  team_lead: '团队看板 · 标签申请 · 综述审批',
  researcher: '全文检索 · 引文脉络 · 团队笔记',
}

const DEFAULT_CARDS: DemoCard[] = [
  {
    username: 'admin',
    password_hint: 'admin123',
    display_name: '王静',
    role: 'librarian',
    role_label: '文献管理员',
    team_name: '全局治理中心',
    duty: ROLE_DUTY.librarian,
  },
  {
    username: 'lead_its',
    password_hint: '123456',
    display_name: '张明远',
    role: 'team_lead',
    role_label: '团队负责人',
    team_name: '智慧城轨与时空算法组',
    duty: ROLE_DUTY.team_lead,
  },
  {
    username: 'dev_its',
    password_hint: '123456',
    display_name: '李浩然',
    role: 'researcher',
    role_label: '研发人员',
    team_name: '智慧城轨与时空算法组',
    duty: ROLE_DUTY.researcher,
  },
]

const demoAccounts = ref<DemoCard[]>(DEFAULT_CARDS)

function switchMode(next: 'login' | 'register') {
  mode.value = next
  errorMsg.value = ''
}

async function submitLogin() {
  loading.value = true
  errorMsg.value = ''
  try {
    await auth.login(username.value, password.value)
    router.push(auth.defaultHomeRoute)
  } catch (err) {
    errorMsg.value = extractError(err)
  } finally {
    loading.value = false
  }
}

function quickLogin(u: string, p: string) {
  username.value = u
  password.value = p
  submitLogin()
}

async function submitRegister() {
  errorMsg.value = ''
  if (reg.password !== reg.confirmPassword) {
    errorMsg.value = '两次输入的密码不一致，请重新核对'
    return
  }
  if (reg.role === 'team_lead') {
    if (reg.leadTeamMode === 'create' && !reg.new_team_name.trim()) {
      errorMsg.value = '请填写您要创建的新研发团队名称'
      return
    }
    if (reg.leadTeamMode === 'existing' && !reg.team_id) {
      errorMsg.value = '请选择您要归属的研发团队'
      return
    }
  }
  loading.value = true
  try {
    const user = await auth.register({
      username: reg.username.trim(),
      full_name: reg.full_name.trim(),
      password: reg.password,
      role: reg.role,
      team_id: reg.role === 'team_lead' && reg.leadTeamMode === 'existing' ? reg.team_id : null,
      new_team_name: reg.role === 'team_lead' && reg.leadTeamMode === 'create' ? reg.new_team_name.trim() : '',
      new_team_code: reg.role === 'team_lead' && reg.leadTeamMode === 'create' ? reg.new_team_code.trim() : '',
    })
    if (user.role === 'researcher' && user.team_id === null) {
      // 普通研发人员注册完成后，引导输入团队邀请码加入团队
      pendingJoinStep.value = true
      joinCode.value = ''
      return
    }
    router.push(auth.defaultHomeRoute)
  } catch (err) {
    errorMsg.value = extractError(err)
  } finally {
    loading.value = false
  }
}

async function submitPostRegisterJoin() {
  if (!joinCode.value.trim()) {
    errorMsg.value = '请输入团队邀请码'
    return
  }
  joining.value = true
  errorMsg.value = ''
  try {
    await auth.joinTeam(joinCode.value.trim())
    router.push(auth.defaultHomeRoute)
  } catch (err) {
    errorMsg.value = extractError(err)
  } finally {
    joining.value = false
  }
}

function enterWithoutTeam() {
  router.push(auth.defaultHomeRoute)
}

onMounted(async () => {
  try {
    const [accRes, teamRes] = await Promise.all([api.get('/auth/demo-accounts'), api.get('/auth/public-teams')])
    publicTeams.value = teamRes.data || []
    if (publicTeams.value.length && reg.team_id === null) {
      reg.team_id = publicTeams.value[0].id
    }
    const data = accRes.data
    if (Array.isArray(data) && data.length) {
      const byName = new Map<string, any>(data.map((u: any) => [u.username, u]))
      const picked: DemoCard[] = []
      for (const uname of PRIMARY_ORDER) {
        const u = byName.get(uname)
        if (!u) continue
        const role = (u.role || 'researcher') as UserRole
        picked.push({
          username: u.username,
          password_hint: u.password_hint || '123456',
          display_name: String(u.full_name || u.username).replace(/（.*?）/g, '').trim(),
          role,
          role_label: u.role_label || role,
          team_name: u.team_name || (role === 'librarian' ? '全局治理中心' : '智慧城轨与时空算法组'),
          duty: ROLE_DUTY[role] || '',
        })
      }
      if (picked.length === 3) {
        demoAccounts.value = picked
      }
    }
  } catch {
    demoAccounts.value = DEFAULT_CARDS
  }
})
</script>

<style scoped>
.login-page {
  position: relative;
  min-height: 100vh;
  display: grid;
  grid-template-columns: 1.08fr 0.92fr;
  align-items: center;
  padding: 40px 6vw;
  gap: 48px;
  background: radial-gradient(circle at 14% 20%, #1d4ed8 0%, transparent 42%),
    radial-gradient(circle at 86% 82%, #0f766e 0%, transparent 40%),
    linear-gradient(135deg, #070d1a 0%, #0f1c3a 52%, #0b1325 100%);
  overflow: hidden;
}

.bg-orb {
  position: absolute;
  border-radius: 50%;
  filter: blur(80px);
  opacity: 0.28;
  pointer-events: none;
}
.orb-1 {
  width: 420px;
  height: 420px;
  top: -120px;
  left: -80px;
  background: #3b82f6;
}
.orb-2 {
  width: 380px;
  height: 380px;
  bottom: -140px;
  right: 12%;
  background: #8b5cf6;
}
.bg-grid {
  position: absolute;
  inset: 0;
  background-image: linear-gradient(rgba(148, 163, 184, 0.06) 1px, transparent 1px),
    linear-gradient(90deg, rgba(148, 163, 184, 0.06) 1px, transparent 1px);
  background-size: 40px 40px;
  pointer-events: none;
}

@media (max-width: 980px) {
  .login-page {
    grid-template-columns: 1fr;
    padding: 32px 20px;
    gap: 32px;
  }
}

.login-hero {
  position: relative;
  z-index: 1;
  color: #f8fafc;
}

.hero-badge {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 6px 14px;
  border-radius: 999px;
  background: rgba(59, 130, 246, 0.18);
  border: 1px solid rgba(96, 165, 250, 0.38);
  color: #bfdbfe;
  font-size: 12.5px;
  font-weight: 600;
  margin-bottom: 20px;
  backdrop-filter: blur(8px);
}

.login-hero h1 {
  font-size: 40px;
  line-height: 1.22;
  margin: 0 0 18px;
  letter-spacing: -0.025em;
  font-weight: 800;
  background: linear-gradient(180deg, #ffffff 0%, #cbd5e1 100%);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
}

.hero-desc {
  font-size: 15px;
  line-height: 1.8;
  color: #cbd5e1;
  max-width: 560px;
  margin: 0;
}

.hero-metrics {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 14px;
  margin-top: 28px;
  max-width: 580px;
}

.hm {
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(148, 163, 184, 0.2);
  border-radius: 14px;
  padding: 15px 14px;
  backdrop-filter: blur(10px);
}
.hm-val {
  display: block;
  font-size: 16px;
  font-weight: 750;
  color: #ffffff;
}
.hm small {
  display: block;
  margin-top: 5px;
  font-size: 12px;
  color: #94a3b8;
}

.role-pill-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 22px;
  max-width: 580px;
}
.r-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 12px;
  padding: 5px 11px;
  border-radius: 999px;
  background: rgba(15, 23, 42, 0.55);
  border: 1px solid rgba(148, 163, 184, 0.22);
  color: #e2e8f0;
}
.r-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
}
.r-admin .r-dot { background: #f59e0b; }
.r-lead .r-dot { background: #a78bfa; }
.r-dev .r-dot { background: #34d399; }

/* Right Login / Register Card */
.login-panel {
  position: relative;
  z-index: 1;
  max-width: 472px;
  width: 100%;
  justify-self: center;
  background: rgba(255, 255, 255, 0.98);
  border-radius: 20px;
  padding: 26px 28px 24px;
  box-shadow: 0 24px 60px rgba(2, 6, 23, 0.45), 0 0 0 1px rgba(255, 255, 255, 0.14);
  overflow: hidden;
}

.panel-accent-bar {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 4px;
  background: linear-gradient(90deg, #f59e0b 0%, #7c3aed 50%, #10b981 100%);
}

.mode-tabs {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
  background: #f1f5f9;
  padding: 4px;
  border-radius: 12px;
  margin-bottom: 16px;
}
.mode-tab {
  border: none;
  background: transparent;
  padding: 8px 12px;
  border-radius: 9px;
  font-size: 13.5px;
  font-weight: 700;
  color: #64748b;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  transition: all 0.15s;
}
.mode-tab.active {
  background: #ffffff;
  color: #0f172a;
  box-shadow: 0 2px 8px rgba(15, 23, 42, 0.08);
}

.success-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 12px;
  border-radius: 999px;
  background: #d1fae5;
  color: #047857;
  font-size: 12px;
  font-weight: 700;
  margin-bottom: 10px;
}

.panel-header h2 {
  margin: 2px 0 5px;
  font-size: 21px;
  font-weight: 800;
  color: #0f172a;
  letter-spacing: -0.015em;
}
.panel-header p {
  margin: 0 0 18px;
  font-size: 12.8px;
  color: #64748b;
  line-height: 1.55;
}

.login-form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.reg-row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}

.input-group {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.input-shell {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 11px;
  height: 40px;
  border-radius: 10px;
  border: 1.5px solid #e2e8f0;
  background: #f8fafc;
  transition: border-color 0.16s, box-shadow 0.16s, background 0.16s;
}
.input-shell:focus-within {
  border-color: #2563eb;
  background: #ffffff;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.14);
}
.invite-shell {
  height: 46px;
  border-color: #10b981;
  background: #f0fdf4;
}
.invite-input {
  font-family: Consolas, "Cascadia Code", monospace;
  font-size: 16px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.field-tip {
  font-size: 11.5px;
  color: #64748b;
  margin-top: 2px;
}
.input-icon {
  color: #94a3b8;
  flex-shrink: 0;
}
.shell-input {
  flex: 1;
  min-width: 0;
  border: none;
  outline: none;
  background: transparent;
  font-size: 13.5px;
  color: #0f172a;
}
.pwd-toggle {
  border: none;
  background: transparent;
  color: #94a3b8;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  padding: 2px;
}
.pwd-toggle:hover { color: #475569; }

.role-pick-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
}
.role-pick {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 10px 6px;
  border-radius: 11px;
  border: 1.5px solid #e2e8f0;
  background: #f8fafc;
  color: #475569;
  cursor: pointer;
  transition: all 0.15s;
}
.role-pick strong {
  font-size: 12.5px;
  color: #0f172a;
}
.role-pick small {
  font-size: 10.5px;
  color: #64748b;
}
.rp-researcher.selected {
  border-color: #10b981;
  background: #ecfdf5;
  color: #047857;
  box-shadow: 0 0 0 2px rgba(16, 185, 129, 0.16);
}
.rp-team_lead.selected {
  border-color: #7c3aed;
  background: #f5f3ff;
  color: #6d28d9;
  box-shadow: 0 0 0 2px rgba(124, 58, 237, 0.16);
}
.rp-librarian.selected {
  border-color: #f59e0b;
  background: #fffbeb;
  color: #b45309;
  box-shadow: 0 0 0 2px rgba(245, 158, 11, 0.18);
}

.role-extra-box {
  border-radius: 10px;
  padding: 10px 12px;
  font-size: 12px;
  line-height: 1.55;
}
.dev-extra {
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  color: #065f46;
}
.lead-extra {
  background: #f5f3ff;
  border: 1px solid #ddd6fe;
  color: #5b21b6;
}
.admin-extra {
  background: #fffbeb;
  border: 1px solid #fde68a;
  color: #92400e;
}
.extra-toggle {
  display: grid;
  grid-template-columns: 1.35fr 0.65fr;
  gap: 6px;
}
.extra-toggle button {
  border: 1px solid #ddd6fe;
  background: #ffffff;
  color: #5b21b6;
  border-radius: 7px;
  padding: 5px 8px;
  font-size: 11.5px;
  font-weight: 650;
  cursor: pointer;
}
.extra-toggle button.active {
  background: #7c3aed;
  border-color: #7c3aed;
  color: #ffffff;
}

.login-submit {
  margin-top: 4px;
  height: 43px;
  border: none;
  border-radius: 11px;
  background: linear-gradient(135deg, #2563eb 0%, #1d4ed8 100%);
  color: #ffffff;
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  box-shadow: 0 8px 20px rgba(37, 99, 235, 0.3);
  transition: transform 0.14s, box-shadow 0.14s, opacity 0.14s;
}
.login-submit-green {
  background: linear-gradient(135deg, #059669 0%, #047857 100%);
  box-shadow: 0 8px 20px rgba(5, 150, 105, 0.3);
}
.login-submit:hover:not(:disabled) {
  transform: translateY(-1px);
  box-shadow: 0 10px 24px rgba(37, 99, 235, 0.38);
}
.login-submit:disabled {
  opacity: 0.65;
  cursor: not-allowed;
}

.skip-join-btn {
  border: 1px solid #e2e8f0;
  background: #ffffff;
  color: #64748b;
  border-radius: 10px;
  padding: 9px 12px;
  font-size: 12px;
  cursor: pointer;
}
.skip-join-btn:hover {
  background: #f8fafc;
  color: #0f172a;
}

/* 3-Role Clean Stacked Cards */
.demo-box {
  margin-top: 20px;
  padding-top: 16px;
  border-top: 1px solid #e2e8f0;
}
.demo-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}
.demo-title span {
  font-size: 12.5px;
  font-weight: 700;
  color: #334155;
}
.demo-title small {
  font-size: 11.5px;
  color: #94a3b8;
}

.demo-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.role-card {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 13px;
  border-radius: 12px;
  border: 1px solid #e2e8f0;
  border-left-width: 4px;
  background: #f8fafc;
  text-align: left;
  cursor: pointer;
  transition: all 0.16s ease;
}
.role-card:hover:not(:disabled) {
  background: #ffffff;
  transform: translateX(2px);
  box-shadow: 0 6px 18px rgba(15, 23, 42, 0.08);
}
.role-card:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.rc-icon {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.rc-librarian { border-left-color: #f59e0b; }
.rc-librarian:hover:not(:disabled) { border-color: #fbbf24; border-left-color: #d97706; }
.rc-librarian .rc-icon, .rc-librarian .rc-tag { background: #fef3c7; color: #b45309; }

.rc-team_lead { border-left-color: #7c3aed; }
.rc-team_lead:hover:not(:disabled) { border-color: #a78bfa; border-left-color: #6d28d9; }
.rc-team_lead .rc-icon, .rc-team_lead .rc-tag { background: #ede9fe; color: #6d28d9; }

.rc-researcher { border-left-color: #10b981; }
.rc-researcher:hover:not(:disabled) { border-color: #34d399; border-left-color: #059669; }
.rc-researcher .rc-icon, .rc-researcher .rc-tag { background: #d1fae5; color: #047857; }

.rc-body { flex: 1; min-width: 0; }
.rc-top { display: flex; align-items: center; gap: 8px; }
.rc-name { font-size: 13.5px; font-weight: 750; color: #0f172a; }
.rc-tag {
  font-size: 11px;
  font-weight: 650;
  padding: 2px 8px;
  border-radius: 999px;
  white-space: nowrap;
}
.rc-sub {
  margin-top: 3px;
  font-size: 11.5px;
  color: #64748b;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.rc-arrow {
  color: #94a3b8;
  flex-shrink: 0;
  transition: transform 0.16s ease, color 0.16s ease;
}
.role-card:hover .rc-arrow {
  transform: translateX(3px);
  color: #2563eb;
}
</style>
