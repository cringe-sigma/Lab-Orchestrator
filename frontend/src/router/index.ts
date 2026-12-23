import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/dashboard' },
    {
      path: '/login',
      name: 'Login',
      component: () => import('../pages/Login.vue'),
    },
    {
      path: '/dashboard',
      name: 'Dashboard',
      component: () => import('../pages/Dashboard.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/boards',
      name: 'Boards',
      component: () => import('../pages/Boards.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/calendar',
      name: 'Calendar',
      component: () => import('../pages/Calendar.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/bookings',
      name: 'Booking',
      component: () => import('../pages/Booking.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/experiments',
      name: 'Experiments',
      component: () => import('../pages/Experiments.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/contention',
      name: 'ContentionStudio',
      component: () => import('../pages/ContentionStudio.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/ai-agent',
      name: 'AIAgent',
      component: () => import('../pages/AIAgent.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/permissions',
      name: 'Permissions',
      component: () => import('../pages/Permissions.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/admin',
      name: 'Admin',
      component: () => import('../pages/Admin.vue'),
      meta: { requiresAuth: true, requiresAdmin: true },
    },
    {
      path: '/ssh-terminal/:boardId',
      name: 'SshTerminal',
      component: () => import('../pages/SshTerminal.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/bridge-terminal/:boardId',
      name: 'BridgeTerminal',
      component: () => import('../pages/BridgeTerminal.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/terminal/:boardId',
      name: 'SerialTerminal',
      component: () => import('../pages/SerialTerminal.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/board-setup',
      name: 'BoardSetup',
      component: () => import('../pages/BoardSetupWizard.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/manual',
      name: 'UserManual',
      component: () => import('../pages/UserManual.vue'),
      meta: { requiresAuth: false },
    },
  ],
})

// 路由守卫 — 未登录跳转到登录页
router.beforeEach((to, _from) => {
  const token = localStorage.getItem('token')
  if (to.meta.requiresAuth && !token) {
    return { name: 'Login' }
  }
  // admin 页面检查角色
  if (to.meta.requiresAdmin) {
    const user = JSON.parse(localStorage.getItem('user') || '{}')
    if (user.role !== 'admin') {
      alert('此页面仅管理员可访问')
      return { name: 'Dashboard' }
    }
  }
})

// 当前端重新构建产生新哈希 chunk 时，为已打开的旧标签页自动无感刷新一次，防止出现「只有菜单、右侧空白」
function tryAutoReloadOnStaleChunk(targetUrl?: string) {
  if (typeof window === 'undefined') return
  const key = 'lo_chunk_reload_ts'
  const last = Number(sessionStorage.getItem(key) || '0')
  const now = Date.now()
  if (now - last < 12000) return
  sessionStorage.setItem(key, String(now))
  if (targetUrl) {
    window.location.assign(targetUrl)
  } else {
    window.location.reload()
  }
}

if (typeof window !== 'undefined') {
  window.addEventListener('vite:preloadError', (ev) => {
    ev.preventDefault()
    tryAutoReloadOnStaleChunk()
  })
}

router.onError((err, to) => {
  const msg = String((err as any)?.message || err || '')
  if (
    msg.includes('Failed to fetch dynamically imported module') ||
    msg.includes('Importing a module script failed') ||
    msg.includes('Unable to preload CSS') ||
    msg.includes('error loading dynamically imported module')
  ) {
    tryAutoReloadOnStaleChunk(to?.fullPath)
  }
})

export default router
