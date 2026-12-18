import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore, type UserRole } from '@/stores/auth'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', name: 'login', component: () => import('@/views/LoginView.vue'), meta: { public: true } },
    { path: '/', name: 'root', component: () => import('@/views/SearchView.vue') },
    {
      path: '/dashboard',
      name: 'dashboard',
      component: () => import('@/views/DashboardView.vue'),
      meta: { roles: ['team_lead', 'librarian'] as UserRole[], title: '统计看板与治理总览' },
    },
    {
      path: '/literatures',
      name: 'literatures',
      component: () => import('@/views/LiteratureView.vue'),
      meta: { roles: ['researcher', 'team_lead', 'librarian'] as UserRole[], title: '文献库与标引' },
    },
    {
      path: '/search',
      name: 'search',
      component: () => import('@/views/SearchView.vue'),
      meta: { roles: ['researcher', 'team_lead', 'librarian'] as UserRole[], title: '全文与批量检索' },
    },
    {
      path: '/citations',
      name: 'citations',
      component: () => import('@/views/CitationGraphView.vue'),
      meta: { roles: ['researcher', 'team_lead', 'librarian'] as UserRole[], title: '引文网络分析' },
    },
    {
      path: '/synthesis',
      name: 'synthesis',
      component: () => import('@/views/SynthesisView.vue'),
      meta: { roles: ['researcher', 'team_lead'] as UserRole[], title: '综述线索与团队共享' },
    },
    {
      path: '/master',
      name: 'master',
      component: () => import('@/views/MasterDataView.vue'),
      meta: { roles: ['team_lead', 'librarian'] as UserRole[], title: '基础数据管理' },
    },
    {
      path: '/audit',
      name: 'audit',
      component: () => import('@/views/AuditTasksView.vue'),
      meta: { roles: ['librarian'] as UserRole[], title: '异步任务与安全审计' },
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

router.beforeEach((to) => {
  const auth = useAuthStore()
  if (!to.meta.public && !auth.isLoggedIn) {
    return { name: 'login' }
  }
  if (to.name === 'login' && auth.isLoggedIn) {
    return auth.defaultHomeRoute
  }
  if (to.name === 'root' && auth.isLoggedIn) {
    return auth.defaultHomeRoute
  }
  const allowedRoles = to.meta.roles as UserRole[] | undefined
  if (allowedRoles && auth.user && !allowedRoles.includes(auth.user.role)) {
    const targetName = String(to.meta.title || to.path)
    auth.setAccessNotice(
      `RBAC 路由守卫拦截：当前角色【${auth.user.role_label}】无权访问「${targetName}」模块，已自动返回您的专属工作台。`,
    )
    return auth.defaultHomeRoute
  }
  return true
})

export default router
