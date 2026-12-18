import { defineStore } from 'pinia'
import { api } from '@/api/client'

export type UserRole = 'researcher' | 'librarian' | 'team_lead'

export interface UserInfo {
  id: number
  username: string
  full_name: string
  role: UserRole
  role_label: string
  team_id: number | null
  team_name: string
  team_invite_code?: string
  is_active: boolean
}

export interface RegisterPayload {
  username: string
  password: string
  full_name: string
  role: UserRole
  team_id?: number | null
  new_team_name?: string
  new_team_code?: string
}

export const useAuthStore = defineStore('auth', {
  state: () => ({
    token: localStorage.getItem('litreview_token') || '',
    user: JSON.parse(localStorage.getItem('litreview_user') || 'null') as UserInfo | null,
    accessNotice: '',
  }),
  getters: {
    isLoggedIn: (s) => Boolean(s.token && s.user),
    isResearcher: (s) => s.user?.role === 'researcher',
    isLibrarian: (s) => s.user?.role === 'librarian',
    isTeamLead: (s) => s.user?.role === 'team_lead',
    needsTeamInvite: (s) => s.user?.role === 'researcher' && s.user?.team_id === null,
    canApproveLiterature: (s) => s.user?.role === 'librarian' || s.user?.role === 'team_lead',
    canEditTagsDirectly: (s) => s.user?.role === 'librarian',
    canRequestTagChange: (s) => s.user?.role === 'team_lead',
    canReviewTagProposals: (s) => s.user?.role === 'librarian',
    defaultHomeRoute: (s): string => {
      if (s.user?.role === 'researcher') return '/search'
      return '/dashboard'
    },
    portalMeta: (s) => {
      if (s.user?.role === 'librarian') {
        return {
          name: '全局治理端',
          desc: '全库入库 · 标签终审 · 基础台账 · 安全审计',
          accent: '#f59e0b',
          badgeClass: 'badge-amber',
        }
      }
      if (s.user?.role === 'team_lead') {
        return {
          name: '团队审核端',
          desc: '团队看板 · 标引申请 · 综述审批 · 主题维护',
          accent: '#7c3aed',
          badgeClass: 'badge-violet',
        }
      }
      return {
        name: '科研工作端',
        desc: '全文检索 · 引文演进 · 文献查阅 · 团队综述',
        accent: '#10b981',
        badgeClass: 'badge-green',
      }
    },
  },
  actions: {
    async login(username: string, password: string) {
      const { data } = await api.post('/auth/login', { username, password })
      this.token = data.access_token
      this.user = data.user
      this.accessNotice = ''
      localStorage.setItem('litreview_token', this.token)
      localStorage.setItem('litreview_user', JSON.stringify(this.user))
    },
    async register(payload: RegisterPayload) {
      const { data } = await api.post('/auth/register', payload)
      this.token = data.access_token
      this.user = data.user
      this.accessNotice = ''
      localStorage.setItem('litreview_token', this.token)
      localStorage.setItem('litreview_user', JSON.stringify(this.user))
      return data.user as UserInfo
    },
    async joinTeam(inviteCode: string) {
      const { data } = await api.post('/auth/join-team', { invite_code: inviteCode })
      this.token = data.access_token
      this.user = data.user
      localStorage.setItem('litreview_token', this.token)
      localStorage.setItem('litreview_user', JSON.stringify(this.user))
      return data.user as UserInfo
    },
    setTeamInviteCode(code: string) {
      if (!this.user) return
      this.user = { ...this.user, team_invite_code: code }
      localStorage.setItem('litreview_user', JSON.stringify(this.user))
    },
    async refreshMe() {
      if (!this.token) return
      try {
        const { data } = await api.get('/auth/me')
        this.user = data
        localStorage.setItem('litreview_user', JSON.stringify(this.user))
      } catch {
        this.logout()
      }
    },
    setAccessNotice(msg: string) {
      this.accessNotice = msg
    },
    clearAccessNotice() {
      this.accessNotice = ''
    },
    logout() {
      this.token = ''
      this.user = null
      this.accessNotice = ''
      localStorage.removeItem('litreview_token')
      localStorage.removeItem('litreview_user')
    },
  },
})
