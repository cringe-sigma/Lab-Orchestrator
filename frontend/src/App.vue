<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted, defineAsyncComponent } from 'vue'
import { useUserStore } from './store'
import { useRouter, useRoute } from 'vue-router'
import GlossaryDrawer from './components/GlossaryDrawer.vue'
import PublicAccessModal from './components/PublicAccessModal.vue'
import {
  LAB_THEMES,
  LAB_DENSITIES,
  applyLabTheme,
  getSavedDensityId,
  getSavedThemeId,
  type LabDensityId,
  type LabThemeId,
} from './utils/labThemes'

const MobilePocketConsole = defineAsyncComponent(
  () => import('./components/MobilePocketConsole.vue'),
)
const ThemeDesignerModal = defineAsyncComponent(
  () => import('./components/ThemeDesignerModal.vue'),
)

const user = useUserStore()
const router = useRouter()
const route = useRoute()
const sidebarCollapsed = ref(false)
const sidebarExpandAll = ref(false)
const manualOpenGroups = ref<Record<string, boolean>>({})
const manualOpenSubs = ref<Record<string, boolean>>({})
const glossaryOpen = ref(false)
const accessModalOpen = ref(false)
const themeModalOpen = ref(false)
const settingsMenuOpen = ref(false)
const settingsThemeSubOpen = ref(false)
const settingsMenuWrapRef = ref<HTMLElement | null>(null)

const currentThemeId = ref<LabThemeId>(getSavedThemeId())
const currentDensityId = ref<LabDensityId>(getSavedDensityId())
applyLabTheme(currentThemeId.value, currentDensityId.value)

const currentThemeShortName = computed(() => {
  const found = LAB_THEMES.find((t) => t.id === currentThemeId.value)
  return found ? found.name.split(' · ')[0] : '青松墨绿'
})

function toggleSettingsMenu() {
  settingsMenuOpen.value = !settingsMenuOpen.value
  if (!settingsMenuOpen.value) {
    settingsThemeSubOpen.value = false
  }
}

function closeSettingsMenu() {
  settingsMenuOpen.value = false
  settingsThemeSubOpen.value = false
}

function onDocPointerDown(ev: MouseEvent) {
  if (!settingsMenuOpen.value) return
  const wrap = settingsMenuWrapRef.value
  if (wrap && !wrap.contains(ev.target as Node)) {
    closeSettingsMenu()
  }
}

function onDocKeydown(ev: KeyboardEvent) {
  if (ev.key === 'Escape' && settingsMenuOpen.value) {
    closeSettingsMenu()
  }
}

watch(
  () => route.fullPath,
  () => {
    closeSettingsMenu()
  },
)

function handleSelectTheme(id: LabThemeId) {
  currentThemeId.value = id
  applyLabTheme(id, currentDensityId.value)
}

function handleSelectDensity(id: LabDensityId) {
  currentDensityId.value = id
  applyLabTheme(currentThemeId.value, id)
}

// 移动端自动适配 + 手动桌面/移动模式切换
const isMobileViewport = ref(typeof window !== 'undefined' ? window.innerWidth <= 820 : false)
const savedViewMode =
  typeof sessionStorage !== 'undefined'
    ? (sessionStorage.getItem('lo_view_mode') as 'auto' | 'mobile' | 'desktop' | null)
    : null
const viewModeOverride = ref<'auto' | 'mobile' | 'desktop'>(savedViewMode || 'auto')

function updateViewportFlag() {
  if (typeof window !== 'undefined') {
    isMobileViewport.value = window.innerWidth <= 820
  }
}

function setViewMode(mode: 'auto' | 'mobile' | 'desktop') {
  viewModeOverride.value = mode
  if (typeof sessionStorage !== 'undefined') {
    sessionStorage.setItem('lo_view_mode', mode)
  }
  if (mode === 'mobile' && route.path === '/manual') {
    router.push('/dashboard')
  }
}

const useMobileConsole = computed(() => {
  if (!user.isLoggedIn) return false
  if (route.path === '/manual' || route.path === '/login') return false
  if (viewModeOverride.value === 'mobile') return true
  if (viewModeOverride.value === 'desktop') return false
  return isMobileViewport.value
})

onMounted(() => {
  updateViewportFlag()
  if (isMobileViewport.value) {
    sidebarCollapsed.value = true
  }
  window.addEventListener('resize', updateViewportFlag)
  document.addEventListener('mousedown', onDocPointerDown)
  document.addEventListener('keydown', onDocKeydown)
})

onUnmounted(() => {
  window.removeEventListener('resize', updateViewportFlag)
  document.removeEventListener('mousedown', onDocPointerDown)
  document.removeEventListener('keydown', onDocKeydown)
})

function handleLogout() {
  user.logout()
  router.push('/login')
}

interface NavSubLink {
  id: string
  label: string
  to: any
  adminOnly?: boolean
  match: () => boolean
}

interface NavPrimaryItem {
  id: string
  label: string
  icon: 'hub' | 'batch' | 'search' | 'arch' | 'chart' | 'board' | 'more'
  to: any
  summary: string
  match: () => boolean
  children?: NavSubLink[]
}

const openNavSubId = ref<string>('')

function toggleNavSub(id: string) {
  openNavSubId.value = openNavSubId.value === id ? '' : id
}

const primaryNavItems = computed<NavPrimaryItem[]>(() => [
  {
    id: 'hub',
    label: '干扰方案中心',
    icon: 'hub',
    to: { path: '/contention' },
    summary: '在中心通过示例图挑选多核干扰方案，一键实板测试或按需跳转定制',
    match: () =>
      route.path === '/contention' &&
      (!route.query.tab || route.query.tab === 'manual') &&
      !['code_cfg', 'topology', 'charts'].includes(String(route.query.view || '')),
  },
  {
    id: 'batch',
    label: '批量干扰测试',
    icon: 'batch',
    to: { path: '/contention', query: { tab: 'batch' } },
    summary: '多款被测程序 × 多组干扰方案自动依次运行对比',
    match: () => route.path === '/contention' && route.query.tab === 'batch',
  },
  {
    id: 'autotune',
    label: '最坏干扰搜索',
    icon: 'search',
    to: { path: '/contention', query: { tab: 'autotune' } },
    summary: '管理 C 测试程序库，自动搜索产生最大延时的多核干扰组合',
    match: () => route.path === '/contention' && route.query.tab === 'autotune',
  },
  {
    id: 'arch',
    label: '程序与拓扑',
    icon: 'arch',
    to: { path: '/contention', query: { view: 'code_cfg', inspect: 'core' } },
    summary: '按需查看代码与控制流图、共享存储拓扑与参数影响曲线',
    match: () =>
      route.path === '/contention' &&
      (!route.query.tab || route.query.tab === 'manual') &&
      ['code_cfg', 'topology', 'charts'].includes(String(route.query.view || '')),
    children: [
      {
        id: 'code_cfg',
        label: '代码与控制流图',
        to: { path: '/contention', query: { view: 'code_cfg', inspect: 'core' } },
        match: () => route.path === '/contention' && route.query.view === 'code_cfg',
      },
      {
        id: 'topology',
        label: '共享存储拓扑',
        to: { path: '/contention', query: { view: 'topology' } },
        match: () => route.path === '/contention' && route.query.view === 'topology',
      },
      {
        id: 'param_charts',
        label: '参数影响分析',
        to: { path: '/contention', query: { view: 'charts' } },
        match: () => route.path === '/contention' && route.query.view === 'charts',
      },
    ],
  },
  {
    id: 'results',
    label: '结果与多板',
    icon: 'chart',
    to: { path: '/contention', query: { tab: 'analytics' } },
    summary: '耗时分布与 WCET、历史测试数据图表与多板协同流水线',
    match: () =>
      route.path === '/contention' &&
      ['analytics', 'workbook', 'multiboard'].includes(String(route.query.tab || '')),
    children: [
      {
        id: 'analytics',
        label: '耗时分布与 WCET',
        to: { path: '/contention', query: { tab: 'analytics' } },
        match: () => route.path === '/contention' && route.query.tab === 'analytics',
      },
      {
        id: 'workbook',
        label: '历史数据与图表',
        to: { path: '/contention', query: { tab: 'workbook' } },
        match: () => route.path === '/contention' && route.query.tab === 'workbook',
      },
      {
        id: 'multiboard',
        label: '多板协同测试',
        to: { path: '/contention', query: { tab: 'multiboard' } },
        match: () => route.path === '/contention' && route.query.tab === 'multiboard',
      },
    ],
  },
  {
    id: 'boards',
    label: '开发板与预约',
    icon: 'board',
    to: '/boards',
    summary: '自动搜索本机开发板、SSH/串口终端、预约日历与设备概览',
    match: () =>
      ['/dashboard', '/boards', '/board-setup', '/calendar', '/bookings'].includes(route.path) ||
      route.path.startsWith('/ssh-terminal') ||
      route.path.startsWith('/terminal') ||
      route.path.startsWith('/bridge-terminal'),
    children: [
      {
        id: 'boards_mgr',
        label: '开发板管理',
        to: '/boards',
        match: () =>
          route.path === '/boards' ||
          route.path === '/board-setup' ||
          route.path.startsWith('/ssh-terminal') ||
          route.path.startsWith('/terminal'),
      },
      {
        id: 'calendar',
        label: '板卡预约日历',
        to: '/calendar',
        match: () => route.path === '/calendar' || route.path === '/bookings',
      },
      {
        id: 'dashboard_home',
        label: '设备总览首页',
        to: '/dashboard',
        match: () => route.path === '/dashboard',
      },
    ],
  },
  {
    id: 'more',
    label: '更多工具',
    icon: 'more',
    to: { path: '/contention', query: { tab: 'cli' } },
    summary: '板端命令行、自动化脚本、后台负载排查、账号权限与使用手册',
    match: () =>
      (route.path === '/contention' && route.query.tab === 'cli') ||
      ['/experiments', '/ai-agent', '/permissions', '/admin', '/manual'].includes(route.path),
    children: [
      {
        id: 'cli_tab',
        label: '板端命令行',
        to: { path: '/contention', query: { tab: 'cli' } },
        match: () => route.path === '/contention' && route.query.tab === 'cli',
      },
      {
        id: 'exp_scripts',
        label: '自动化脚本',
        to: '/experiments',
        match: () => route.path === '/experiments',
      },
      {
        id: 'load_diag',
        label: '板卡负载排查',
        to: '/ai-agent',
        match: () => route.path === '/ai-agent',
      },
      {
        id: 'perms',
        label: '权限申请',
        to: '/permissions',
        match: () => route.path === '/permissions',
      },
      {
        id: 'admin_u',
        label: '用户管理',
        to: '/admin',
        adminOnly: true,
        match: () => route.path === '/admin',
      },
      {
        id: 'manual_doc',
        label: '图文使用手册',
        to: '/manual',
        match: () => route.path === '/manual',
      },
    ],
  },
])

function isNavItemSubOpen(it: NavPrimaryItem): boolean {
  if (!it.children?.length) return false
  if (sidebarExpandAll.value) return true
  if (openNavSubId.value === it.id) return true
  return it.match()
}

function visibleNavChildren(it: NavPrimaryItem): NavSubLink[] {
  return (it.children || []).filter((c) => !c.adminOnly || user.isAdmin)
}

const activeBreadcrumb = computed(() => {
  for (const it of primaryNavItems.value) {
    if (it.match()) {
      const sub = visibleNavChildren(it).find((c) => c.match())
      return sub ? `${it.label} / ${sub.label}` : it.label
    }
  }
  return '干扰方案中心'
})
</script>

<template>
  <div class="rvs-app-shell">
    <!-- 移动端专属极简巡检与按钮选方案控制台（手机窄屏自动启用，也可一键切桌面完整版） -->
    <MobilePocketConsole
      v-if="useMobileConsole"
      @switch-desktop="setViewMode('desktop')"
      @open-access="accessModalOpen = true"
      @open-theme="themeModalOpen = true"
    />

    <template v-else>
    <!-- 顶部低对比柔和石板灰工具栏（对标桌面实时性验证工程软件标题栏） -->
    <header v-if="user.isLoggedIn" class="rvs-topbar">
      <div class="tb-left">
        <button
          type="button"
          class="btn-sidebar-toggle"
          :title="sidebarCollapsed ? '展开左侧工程导航树' : '折叠左侧工程导航树'"
          @click="sidebarCollapsed = !sidebarCollapsed"
        >
          {{ sidebarCollapsed ? '▸ 导航' : '▾ 导航' }}
        </button>
        <router-link to="/dashboard" class="tb-brand">
          <span class="tb-mark" aria-hidden="true">
            <svg viewBox="0 0 20 20" fill="none" class="tb-mark-svg">
              <rect x="2.5" y="2.5" width="15" height="15" rx="2" fill="currentColor" fill-opacity="0.16" stroke="currentColor" stroke-width="1.35" />
              <rect x="5" y="5" width="4" height="4" rx="0.8" fill="currentColor" />
              <rect x="11" y="5" width="4" height="4" rx="0.8" stroke="currentColor" stroke-width="1.2" />
              <rect x="5" y="11" width="4" height="4" rx="0.8" stroke="currentColor" stroke-width="1.2" />
              <rect x="11" y="11" width="4" height="4" rx="0.8" stroke="currentColor" stroke-width="1.2" />
              <path d="M7 1v1.5M13 1v1.5M7 17.5V19M13 17.5V19M1 7h1.5M1 13h1.5M17.5 7H19M17.5 13H19" stroke="currentColor" stroke-width="1.2" stroke-linecap="square" />
            </svg>
          </span>
          <span class="tb-name">Lab-Orchestrator</span>
        </router-link>
        <span class="tb-sep">|</span>
        <span class="tb-crumb">{{ activeBreadcrumb }}</span>
      </div>

      <div class="tb-right">
        <button
          type="button"
          class="tb-dict-btn hide-on-narrow"
          title="快捷键 Alt+D / Ctrl+/ / ?：自动识别并弹出当前界面出现的实时性与体系结构术语词典"
          @click="glossaryOpen = !glossaryOpen"
        >
          <span>术语词典</span>
          <kbd class="tb-kbd">Alt+D</kbd>
        </button>

        <router-link to="/manual" class="tb-help-link hide-on-narrow">手册</router-link>

        <!-- 统一层级化「设置」菜单（收纳配色外观、手机简版切换、跨端连接、导航策略与账号会话） -->
        <div ref="settingsMenuWrapRef" class="tb-settings-wrap">
          <button
            type="button"
            class="tb-settings-btn"
            :class="{ active: settingsMenuOpen }"
            title="界面配色、手机简版切换、跨端公网连接与账号设置"
            @click="toggleSettingsMenu"
          >
            <span>设置</span>
            <span class="tbs-chev">{{ settingsMenuOpen ? '▴' : '▾' }}</span>
          </button>

          <div v-if="settingsMenuOpen" class="tb-settings-dropdown" role="menu">
            <div class="tsd-group-lbl">外观与视图</div>

            <!-- 二级折叠子菜单：配色与排版外观 -->
            <button
              type="button"
              class="tsd-item"
              :class="{ open: settingsThemeSubOpen }"
              @click="settingsThemeSubOpen = !settingsThemeSubOpen"
            >
              <span>配色与排版外观</span>
              <span class="tsd-meta">{{ currentThemeShortName }} {{ settingsThemeSubOpen ? '▾' : '▸' }}</span>
            </button>

            <div v-if="settingsThemeSubOpen" class="tsd-sub-panel">
              <div class="tsd-swatches">
                <button
                  v-for="th in LAB_THEMES"
                  :key="th.id"
                  type="button"
                  class="tsd-swatch-chip"
                  :class="{ active: currentThemeId === th.id }"
                  :title="`${th.name} (${th.positioning})`"
                  @click="handleSelectTheme(th.id)"
                >
                  <i class="tsd-dot" :style="{ background: th.swatches[0].hex }"></i>
                  <span>{{ th.name.split(' · ')[0] }}</span>
                </button>
              </div>
              <div class="tsd-density-row">
                <span class="tsd-sub-lbl">密度</span>
                <button
                  v-for="d in LAB_DENSITIES"
                  :key="d.id"
                  type="button"
                  class="tsd-dens-pill"
                  :class="{ active: currentDensityId === d.id }"
                  :title="d.desc"
                  @click="handleSelectDensity(d.id)"
                >
                  {{ d.name.slice(0, 2) }}
                </button>
                <button
                  type="button"
                  class="tsd-more-link"
                  @click="closeSettingsMenu(); themeModalOpen = true"
                >
                  色卡详情 →
                </button>
              </div>
            </div>

            <button
              type="button"
              class="tsd-item"
              @click="closeSettingsMenu(); setViewMode('mobile')"
            >
              <span>{{ isMobileViewport ? '返回手机简版视图' : '切换为手机简版视图' }}</span>
              <span class="tsd-meta">移动巡检</span>
            </button>

            <button
              type="button"
              class="tsd-item"
              @click="sidebarExpandAll = !sidebarExpandAll"
            >
              <span>左侧导航树展开方式</span>
              <span class="tsd-meta">{{ sidebarExpandAll ? '全部展开' : '单组聚焦' }}</span>
            </button>

            <div class="tsd-sep"></div>
            <div class="tsd-group-lbl">连接与工具</div>

            <button
              type="button"
              class="tsd-item"
              @click="closeSettingsMenu(); accessModalOpen = true"
            >
              <span>跨端与校外公网连接</span>
              <span class="tsd-meta">扫码 / 隧道</span>
            </button>

            <button
              type="button"
              class="tsd-item"
              @click="closeSettingsMenu(); glossaryOpen = true"
            >
              <span>实时与体系结构词典</span>
              <span class="tsd-meta">Alt+D</span>
            </button>

            <router-link
              to="/manual"
              class="tsd-item link"
              @click="closeSettingsMenu()"
            >
              <span>平台使用手册</span>
              <span class="tsd-meta">文档</span>
            </router-link>

            <router-link
              v-if="user.isAdmin"
              to="/admin"
              class="tsd-item link"
              @click="closeSettingsMenu()"
            >
              <span>系统与账号权限管理</span>
              <span class="tsd-meta">管理员</span>
            </router-link>

            <div class="tsd-sep"></div>
            <div class="tsd-account-foot">
              <span class="tsd-user-name" :title="user.userInfo?.username">
                {{ user.userInfo?.display_name || user.userInfo?.username }}
              </span>
              <button
                type="button"
                class="tsd-logout-btn"
                @click="closeSettingsMenu(); handleLogout()"
              >
                退出登录
              </button>
            </div>
          </div>
        </div>
      </div>
    </header>

    <!-- 未登录浏览手册时的极简顶栏 -->
    <header v-else-if="route.path === '/manual'" class="rvs-topbar">
      <div class="tb-left">
        <div class="tb-brand">
          <span class="tb-mark">LO</span>
          <span class="tb-name">Lab-Orchestrator</span>
        </div>
        <span class="tb-sep">|</span>
        <span class="tb-crumb">使用手册</span>
      </div>
      <div class="tb-right">
        <button
          type="button"
          class="tb-dict-btn"
          title="快捷键 Alt+D / Ctrl+/ / ?：弹出当前界面出现的术语词典"
          @click="glossaryOpen = !glossaryOpen"
        >
          <span>术语词典</span>
          <kbd class="tb-kbd">Alt+D</kbd>
        </button>
        <div ref="settingsMenuWrapRef" class="tb-settings-wrap">
          <button
            type="button"
            class="tb-settings-btn"
            :class="{ active: settingsMenuOpen }"
            @click="toggleSettingsMenu"
          >
            <span>设置</span>
            <span class="tbs-chev">{{ settingsMenuOpen ? '▴' : '▾' }}</span>
          </button>
          <div v-if="settingsMenuOpen" class="tb-settings-dropdown" role="menu">
            <div class="tsd-group-lbl">界面设置</div>
            <button
              type="button"
              class="tsd-item"
              @click="closeSettingsMenu(); themeModalOpen = true"
            >
              <span>配色与排版外观</span>
              <span class="tsd-meta">{{ currentThemeShortName }}</span>
            </button>
          </div>
        </div>
        <router-link to="/login" class="tb-login-link">进入实验控制台</router-link>
      </div>
    </header>

    <!-- 主体：左侧清爽分组导航 + 右侧宽敞低眩光实验工作区 -->
    <div class="rvs-body" :class="{ 'no-sidebar': !user.isLoggedIn || sidebarCollapsed }">
      <aside v-if="user.isLoggedIn && !sidebarCollapsed" class="rvs-sidebar duo-rail">
        <nav class="duo-nav-list">
          <div
            v-for="it in primaryNavItems"
            :key="it.id"
            class="duo-nav-group"
          >
            <div class="duo-nav-pill" :class="{ active: it.match() }">
              <router-link
                :to="it.to"
                class="duo-nav-link"
                :title="it.summary"
              >
                <span class="duo-icon" :class="it.icon">
                  <!-- 1. 干扰方案中心：Visio 四核 SoC 芯片阵列 + 中央正交互连矩阵 -->
                  <svg v-if="it.icon === 'hub'" viewBox="0 0 24 24" fill="none">
                    <rect x="2" y="2" width="20" height="20" rx="2.2" class="vi-frame" />
                    <rect x="4.5" y="4.5" width="5.5" height="5.5" rx="1" class="vi-solid" />
                    <rect x="14" y="4.5" width="5.5" height="5.5" rx="1" class="vi-tint" />
                    <rect x="4.5" y="14" width="5.5" height="5.5" rx="1" class="vi-tint" />
                    <rect x="14" y="14" width="5.5" height="5.5" rx="1" class="vi-cont" />
                    <path d="M10 7.25h4M7.25 10v4M16.75 10v4M10 16.75h4M12 7.25v9.5" class="vi-wire" />
                    <circle cx="12" cy="12" r="1.6" class="vi-solid" />
                  </svg>

                  <!-- 2. 批量干扰测试：Visio M×N 正交交叉矩阵表与热点格 -->
                  <svg v-else-if="it.icon === 'batch'" viewBox="0 0 24 24" fill="none">
                    <rect x="2.2" y="3" width="19.6" height="18" rx="2" class="vi-frame" />
                    <rect x="2.2" y="3" width="19.6" height="4.2" rx="1.5" class="vi-solid" />
                    <line x1="8.8" y1="7.2" x2="8.8" y2="21" class="vi-rule" />
                    <line x1="15.2" y1="7.2" x2="15.2" y2="21" class="vi-rule" />
                    <line x1="2.2" y1="11.8" x2="21.8" y2="11.8" class="vi-rule" />
                    <line x1="2.2" y1="16.4" x2="21.8" y2="16.4" class="vi-rule" />
                    <rect x="10" y="8.3" width="4" height="2.4" rx="0.5" class="vi-tint" />
                    <rect x="16.4" y="12.9" width="4" height="2.4" rx="0.5" class="vi-cont" />
                    <rect x="3.5" y="17.5" width="4" height="2.4" rx="0.5" class="vi-tint" />
                  </svg>

                  <!-- 3. 最坏干扰搜索：Visio 阶梯寻优坐标轴 + 极值准星 -->
                  <svg v-else-if="it.icon === 'search'" viewBox="0 0 24 24" fill="none">
                    <rect x="2" y="2" width="20" height="20" rx="2.2" class="vi-frame" />
                    <path d="M5.2 5.5v13.3h13.5" class="vi-wire" />
                    <path d="M6.5 16.2H9.8V13H13.2V9.6H16.8" class="vi-wire-strong" />
                    <circle cx="16.8" cy="9.6" r="2.7" class="vi-cont" />
                    <path d="M16.8 5.5v1.4M16.8 12.3v1.4M12.7 9.6h1.4M19.5 9.6h1.4" class="vi-cont-wire" />
                  </svg>

                  <!-- 4. 程序与拓扑：Visio 16引脚 QFP 处理器封装与片上缓存核 -->
                  <svg v-else-if="it.icon === 'arch'" viewBox="0 0 24 24" fill="none">
                    <path d="M7.5 1.8v2.7M12 1.8v2.7M16.5 1.8v2.7M7.5 19.5v2.7M12 19.5v2.7M16.5 19.5v2.7M1.8 7.5h2.7M1.8 12h2.7M1.8 16.5h2.7M19.5 7.5h2.7M19.5 12h2.7M19.5 16.5h2.7" class="vi-wire" />
                    <rect x="4.5" y="4.5" width="15" height="15" rx="2" class="vi-frame" />
                    <rect x="7.2" y="7.2" width="9.6" height="5.2" rx="1" class="vi-tint" />
                    <rect x="7.2" y="13.8" width="9.6" height="3" rx="0.8" class="vi-solid" />
                  </svg>

                  <!-- 5. 结果与多板：Visio 耗时直方分布图 + WCET 截止界碑线 -->
                  <svg v-else-if="it.icon === 'chart'" viewBox="0 0 24 24" fill="none">
                    <rect x="2" y="2" width="20" height="20" rx="2.2" class="vi-frame" />
                    <path d="M4.5 18.5h15" class="vi-wire" />
                    <rect x="5.5" y="12.5" width="2.6" height="6" rx="0.5" class="vi-tint" />
                    <rect x="9.3" y="8.2" width="2.6" height="10.3" rx="0.5" class="vi-solid" />
                    <rect x="13.1" y="10.5" width="2.6" height="8" rx="0.5" class="vi-tint" />
                    <line x1="17.8" y1="5.2" x2="17.8" y2="18.5" class="vi-cont-dash" />
                    <rect x="16.3" y="5" width="3" height="2.2" rx="0.4" class="vi-cont" />
                  </svg>

                  <!-- 6. 开发板与预约：Visio 嵌入式 PCB 板卡（主控 SoC + GPIO 排针 + 网口） -->
                  <svg v-else-if="it.icon === 'board'" viewBox="0 0 24 24" fill="none">
                    <rect x="2" y="3.5" width="20" height="17" rx="2" class="vi-frame" />
                    <rect x="2.1" y="6.5" width="3.4" height="5.5" rx="0.6" class="vi-tint" />
                    <rect x="8.2" y="8" width="7.2" height="7.2" rx="1.1" class="vi-solid" />
                    <path d="M7.2 5.8h11.5M7.2 7.1h11.5" class="vi-wire" stroke-dasharray="1.4 1.4" />
                    <circle cx="18.5" cy="16.8" r="1.4" class="vi-cont" />
                  </svg>

                  <!-- 7. 更多工具：Visio 工程命令行终端与寄存器工具箱 -->
                  <svg v-else viewBox="0 0 24 24" fill="none">
                    <rect x="2" y="3" width="20" height="18" rx="2" class="vi-frame" />
                    <line x1="2" y1="7.2" x2="22" y2="7.2" class="vi-rule" />
                    <circle cx="5" cy="5.1" r="0.9" class="vi-solid" />
                    <circle cx="7.8" cy="5.1" r="0.9" class="vi-wire-dot" />
                    <path d="M5.8 11.2L8.8 13.6L5.8 16" class="vi-wire-strong" />
                    <line x1="10.8" y1="16" x2="17.5" y2="16" class="vi-wire-strong" />
                  </svg>
                </span>
                <span class="duo-lbl">{{ it.label }}</span>
              </router-link>
              <button
                v-if="visibleNavChildren(it).length > 0"
                type="button"
                class="duo-exp-btn"
                :title="isNavItemSubOpen(it) ? '收起选项' : '展开跳转项'"
                @click.stop="toggleNavSub(it.id)"
              >
                {{ isNavItemSubOpen(it) ? '▾' : '▸' }}
              </button>
            </div>

            <div
              v-if="visibleNavChildren(it).length > 0 && isNavItemSubOpen(it)"
              class="duo-sub-list"
            >
              <router-link
                v-for="sub in visibleNavChildren(it)"
                :key="sub.id"
                :to="sub.to"
                class="duo-sub-link"
                :class="{ active: sub.match() }"
              >
                {{ sub.label }}
              </router-link>
            </div>
          </div>
        </nav>
      </aside>

      <main class="rvs-workspace">
        <div class="rvs-content-inner" :class="{ 'is-fullbleed': route.path === '/contention' }">
          <router-view />
        </div>
      </main>
    </div>
    </template>

    <!-- 全局右侧滑出式计算机专业术语词典（支持双击/划词即时查词） -->
    <GlossaryDrawer v-model:open="glossaryOpen" />
    <!-- 本机双栈直连二维码与免 ZeroTier 校外公网穿透面板 -->
    <PublicAccessModal v-model:open="accessModalOpen" />
    <!-- 实验室配色与排版质感实时切换中心 -->
    <ThemeDesignerModal
      v-model:open="themeModalOpen"
      :current-theme="currentThemeId"
      :current-density="currentDensityId"
      @select-theme="handleSelectTheme"
      @select-density="handleSelectDensity"
    />
  </div>
</template>

<style>
:root {
  --rvs-ramp-darker: #0f5c4d;
  --rvs-ramp-dark: #14846e;
  --rvs-ramp-base: #4fb39e;
  --rvs-ramp-light: #b5e4d9;
  --rvs-ramp-lighter: #eaf7f4;
  --rvs-bg-canvas: #f2f5f3;
  --rvs-bg-panel: #fcfefd;
  --rvs-bg-sub: #ebf1ef;
  --rvs-bg-sidebar: #f7faf9;
  --rvs-bg-titlebar: #e3ece9;
  --rvs-bg-topbar: #f9fcfa;
  --rvs-topbar-border: #cddcd7;
  --rvs-topbar-text: #142b26;
  --rvs-topbar-muted: #4e6761;
  --rvs-topbar-btn-bg: #eaf7f4;
  --rvs-topbar-btn-border: #b5e4d9;
  --rvs-topbar-btn-text: #0f5c4d;
  --rvs-border: #cfddd8;
  --rvs-border-strong: #b0c5be;
  --rvs-accent: #0f5c4d;
  --rvs-accent-hover: #0a473b;
  --rvs-accent-bright: #14846e;
  --rvs-accent-mid: #4fb39e;
  --rvs-accent-border: #b5e4d9;
  --rvs-accent-soft: #eaf7f4;
  --rvs-contention: #c25e00;
  --rvs-contention-soft: #fdf3e7;
  --rvs-text-main: #162925;
  --rvs-text-muted: #4f645f;
  --rvs-ok: #157347;
  --rvs-ok-bg: #e7f5ee;
  --rvs-warn: #a16207;
  --rvs-warn-bg: #fcf5e6;
  --rvs-danger: #b9382c;
  --rvs-danger-bg: #fbeee9;
  --rvs-card-shadow: 0 1px 2px rgba(15, 92, 77, 0.05);
  --rvs-radius: 5px;
  --rvs-page-pad: 20px 24px 36px 24px;
  --rvs-card-pad: 16px 19px;
  --rvs-grid-gap: 14px;
}

* {
  margin: 0;
  padding: 0;
  box-sizing: border-box;
}

body {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Microsoft YaHei', sans-serif;
  background: var(--rvs-bg-canvas);
  color: var(--rvs-text-main);
  font-variant-numeric: tabular-nums;
}

.rvs-app-shell {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
}

/* 顶部自适应主题工具栏（支持晴空浅色顶栏与工控/示波器深色顶栏） */
.rvs-topbar {
  height: 44px;
  background: var(--rvs-bg-topbar);
  border-bottom: 1px solid var(--rvs-topbar-border);
  color: var(--rvs-topbar-text);
  padding: 0 16px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  position: sticky;
  top: 0;
  z-index: 120;
}

.tb-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.btn-sidebar-toggle {
  background: var(--rvs-topbar-btn-bg);
  border: 1px solid var(--rvs-topbar-btn-border);
  color: var(--rvs-topbar-text);
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 11.5px;
  font-weight: 600;
  padding: 3px 8px;
  border-radius: 4px;
  cursor: pointer;
}
.btn-sidebar-toggle:hover {
  border-color: var(--rvs-accent-bright);
}

.tb-brand {
  display: flex;
  align-items: center;
  gap: 8px;
  text-decoration: none;
}

.tb-mark {
  background: var(--rvs-accent);
  color: #ffffff;
  font-family: 'Consolas', monospace;
  font-size: 11.5px;
  font-weight: 800;
  padding: 2px 6px;
  border-radius: 4px;
}

.tb-name {
  font-size: 14px;
  font-weight: 700;
  color: var(--rvs-topbar-text);
  letter-spacing: 0.1px;
}

.tb-sep {
  color: var(--rvs-border-strong);
  font-size: 12px;
}

.tb-crumb {
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 12px;
  color: var(--rvs-topbar-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.tb-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.tb-dict-btn,
.tb-settings-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  background: var(--rvs-topbar-btn-bg);
  border: 1px solid var(--rvs-topbar-btn-border);
  color: var(--rvs-topbar-btn-text);
  padding: 4px 10px;
  border-radius: 4px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.tb-dict-btn:hover,
.tb-settings-btn:hover,
.tb-settings-btn.active {
  border-color: var(--rvs-accent-bright);
  background: var(--rvs-accent-soft);
  color: var(--rvs-accent);
}
.tbs-chev {
  font-size: 10.5px;
  opacity: 0.85;
}

.tb-settings-wrap {
  position: relative;
}

.tb-settings-dropdown {
  position: absolute;
  right: 0;
  top: calc(100% + 6px);
  width: 268px;
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border-strong);
  border-radius: 6px;
  box-shadow: 0 12px 30px rgba(15, 23, 42, 0.16);
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  z-index: 650;
  color: var(--rvs-text-main);
}

.tsd-group-lbl {
  font-size: 10.5px;
  font-weight: 700;
  color: var(--rvs-text-muted);
  padding: 4px 9px 2px;
  letter-spacing: 0.3px;
}

.tsd-item {
  width: 100%;
  background: transparent;
  border: none;
  border-radius: 4px;
  padding: 7px 9px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12.5px;
  font-weight: 500;
  color: var(--rvs-text-main);
  cursor: pointer;
  text-align: left;
  text-decoration: none;
}
.tsd-item:hover,
.tsd-item.open {
  background: var(--rvs-accent-soft);
  color: var(--rvs-accent);
}
.tsd-meta {
  font-size: 11px;
  color: var(--rvs-text-muted);
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}

.tsd-sub-panel {
  margin: 2px 4px 4px 10px;
  padding: 7px 8px;
  border-left: 2px solid var(--rvs-accent-border, var(--rvs-border-strong));
  background: var(--rvs-bg-sub);
  border-radius: 0 4px 4px 0;
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.tsd-swatches {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px;
}
.tsd-swatch-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 6px;
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border);
  border-radius: 4px;
  font-size: 11.5px;
  color: var(--rvs-text-main);
  cursor: pointer;
}
.tsd-swatch-chip:hover {
  border-color: var(--rvs-accent-bright);
}
.tsd-swatch-chip.active {
  border-color: var(--rvs-accent);
  background: var(--rvs-accent-soft);
  color: var(--rvs-accent);
  font-weight: 700;
}
.tsd-dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  flex-shrink: 0;
}

.tsd-density-row {
  display: flex;
  align-items: center;
  gap: 4px;
}
.tsd-sub-lbl {
  font-size: 11px;
  color: var(--rvs-text-muted);
  margin-right: 2px;
}
.tsd-dens-pill {
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border);
  color: var(--rvs-text-muted);
  font-size: 11px;
  padding: 2px 6px;
  border-radius: 3px;
  cursor: pointer;
}
.tsd-dens-pill.active {
  border-color: var(--rvs-accent);
  background: var(--rvs-accent);
  color: #ffffff;
  font-weight: 600;
}
.tsd-more-link {
  margin-left: auto;
  background: none;
  border: none;
  color: var(--rvs-accent);
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}
.tsd-more-link:hover {
  text-decoration: underline;
}

.tsd-sep {
  height: 1px;
  background: var(--rvs-border);
  margin: 4px 4px;
}

.tsd-account-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 4px 9px 3px;
}
.tsd-user-name {
  font-size: 12px;
  font-weight: 600;
  color: var(--rvs-text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tsd-logout-btn {
  background: none;
  border: 1px solid var(--rvs-border-strong);
  color: var(--rvs-danger, #b9382c);
  font-size: 11.5px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 4px;
  cursor: pointer;
}
.tsd-logout-btn:hover {
  background: var(--rvs-danger-bg, #fbeee9);
  border-color: var(--rvs-danger, #b9382c);
}
.tb-kbd {
  font-family: 'Consolas', monospace;
  font-size: 10px;
  font-weight: 700;
  padding: 0 4px;
  border-radius: 3px;
  background: rgba(1, 84, 208, 0.08);
  border: 1px solid var(--rvs-topbar-btn-border);
  color: var(--rvs-topbar-btn-text);
}

.glossary-locate-flash {
  outline: 2px solid var(--rvs-accent) !important;
  outline-offset: 2px;
  background-color: var(--rvs-accent-soft) !important;
  transition: background-color 0.25s ease;
}
.tb-help-link {
  color: var(--rvs-topbar-text);
  font-size: 12.5px;
  font-weight: 600;
  text-decoration: none;
  padding: 4px 8px;
  border-radius: 4px;
}
.tb-help-link:hover {
  background: var(--rvs-topbar-btn-bg);
  color: var(--rvs-accent);
}

.tb-user {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--rvs-topbar-muted);
}

.tb-logout,
.tb-login-link {
  background: var(--rvs-topbar-btn-bg);
  color: var(--rvs-topbar-text);
  border: 1px solid var(--rvs-topbar-btn-border);
  padding: 4px 10px;
  border-radius: 4px;
  cursor: pointer;
  font-size: 12px;
  font-weight: 600;
  text-decoration: none;
}
.tb-logout:hover,
.tb-login-link:hover {
  border-color: var(--rvs-accent-bright);
}

/* 主体左右分栏桌面工作台 */
.rvs-body {
  flex: 1;
  display: grid;
  grid-template-columns: 208px 1fr;
  min-height: calc(100vh - 44px);
}
.rvs-body.no-sidebar {
  grid-template-columns: 1fr;
}

.rvs-sidebar.duo-rail {
  background: var(--rvs-bg-sidebar);
  border-right: 1px solid var(--rvs-border);
  display: flex;
  flex-direction: column;
  position: sticky;
  top: 44px;
  height: calc(100vh - 44px);
  overflow-y: auto;
  padding: 16px 12px;
}

.duo-nav-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.duo-nav-group {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.duo-nav-pill {
  display: flex;
  align-items: center;
  border-radius: 12px;
  border: 1.5px solid transparent;
  transition: background 0.14s ease, border-color 0.14s ease;
}
.duo-nav-pill:hover {
  background: var(--rvs-bg-sub);
}
.duo-nav-pill.active {
  background: var(--rvs-accent-soft);
  border-color: var(--rvs-accent-border);
}

.duo-nav-link {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 11px;
  text-decoration: none;
  color: var(--rvs-text-main);
  font-size: 13.8px;
  font-weight: 700;
  min-width: 0;
}
.duo-nav-pill.active .duo-nav-link {
  color: var(--rvs-accent);
}

.duo-icon {
  width: 24px;
  height: 24px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  color: var(--rvs-accent);
}
.duo-icon svg {
  width: 22px;
  height: 22px;
}
.tb-mark-svg {
  width: 17px;
  height: 17px;
  display: block;
}
/* Visio 导航模具图标分层配色（100% 跟随当前网页配色主题变量） */
.duo-icon .vi-frame {
  fill: var(--rvs-bg-panel);
  stroke: var(--rvs-border-strong);
  stroke-width: 1.3;
}
.duo-nav-pill.active .duo-icon .vi-frame,
.duo-nav-pill:hover .duo-icon .vi-frame {
  stroke: var(--rvs-accent);
}
.duo-icon .vi-solid {
  fill: var(--rvs-accent);
}
.duo-icon .vi-tint {
  fill: var(--rvs-accent-soft);
  stroke: var(--rvs-accent-bright);
  stroke-width: 1.15;
}
.duo-icon .vi-cont {
  fill: var(--rvs-contention-soft);
  stroke: var(--rvs-contention);
  stroke-width: 1.15;
}
.duo-icon .vi-wire {
  stroke: var(--rvs-accent-bright);
  stroke-width: 1.25;
  stroke-linecap: square;
}
.duo-icon .vi-wire-strong {
  stroke: var(--rvs-accent);
  stroke-width: 1.5;
  stroke-linecap: square;
  stroke-linejoin: miter;
}
.duo-icon .vi-cont-wire {
  stroke: var(--rvs-contention);
  stroke-width: 1.2;
}
.duo-icon .vi-cont-dash {
  stroke: var(--rvs-contention);
  stroke-width: 1.3;
  stroke-dasharray: 2 1.5;
}
.duo-icon .vi-rule {
  stroke: var(--rvs-border-strong);
  stroke-width: 1.05;
}
.duo-icon .vi-wire-dot {
  fill: var(--rvs-accent-mid);
}
.duo-nav-pill.active .duo-icon,
.duo-nav-pill:hover .duo-icon {
  color: var(--rvs-accent);
}

.duo-lbl {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.duo-exp-btn {
  border: none;
  background: transparent;
  color: var(--rvs-text-muted);
  font-size: 12px;
  padding: 8px 10px 8px 4px;
  cursor: pointer;
}
.duo-exp-btn:hover {
  color: var(--rvs-accent);
}

.duo-sub-list {
  margin-left: 22px;
  padding-left: 10px;
  border-left: 2px solid var(--rvs-border);
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.duo-sub-link {
  padding: 6px 10px;
  border-radius: 8px;
  text-decoration: none;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--rvs-text-muted);
}
.duo-sub-link:hover {
  background: var(--rvs-bg-sub);
  color: var(--rvs-accent);
}
.duo-sub-link.active {
  background: var(--rvs-accent-soft);
  color: var(--rvs-accent);
  font-weight: 700;
}

.rvs-workspace {
  min-width: 0;
  background: var(--rvs-bg-canvas);
}

.rvs-content-inner {
  max-width: 1420px;
  margin: 0 auto;
  padding: var(--rvs-page-pad, 20px 24px 36px 24px);
}

@media (max-width: 820px) {
  .rvs-topbar {
    height: auto;
    min-height: 44px;
    padding: 6px 10px;
    flex-wrap: wrap;
    gap: 6px;
  }
  .tb-sep,
  .tb-crumb,
  .hide-on-narrow {
    display: none !important;
  }
  .rvs-body {
    grid-template-columns: 1fr;
  }
  .rvs-sidebar {
    position: static;
    height: auto;
    border-right: none;
    border-bottom: 1px solid #cfd8e1;
  }
  .rvs-content-inner {
    padding: 12px 12px 28px 12px;
  }
}

.rvs-content-inner.is-fullbleed {
  max-width: none;
  margin: 0;
  padding: 0;
  min-height: calc(100vh - 44px);
  background: var(--rvs-bg-panel);
}

.rvs-info-dot {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 1px 6px;
  font-size: 11px;
  font-weight: 600;
  color: var(--rvs-accent);
  background: var(--rvs-accent-soft);
  border: 1px solid var(--rvs-accent-border);
  border-radius: 10px;
  cursor: help;
  user-select: none;
  line-height: 1.35;
}
.rvs-info-dot:hover {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}

.rvs-tip-host {
  position: relative;
}
.rvs-tip-pop {
  position: absolute;
  left: 0;
  top: calc(100% + 6px);
  min-width: 240px;
  max-width: 340px;
  background: var(--rvs-bg-panel);
  color: var(--rvs-text-main);
  border: 1px solid var(--rvs-border-strong);
  border-top: 2px solid var(--rvs-accent);
  border-radius: 3px;
  padding: 9px 12px;
  font-size: 12px;
  font-weight: 400;
  line-height: 1.55;
  box-shadow: 0 8px 24px rgba(15, 23, 42, 0.14);
  z-index: 650;
  opacity: 0;
  visibility: hidden;
  transform: translateY(3px);
  transition: opacity 0.14s ease, transform 0.14s ease, visibility 0.14s;
  pointer-events: none;
  white-space: normal;
  text-align: left;
}
.rvs-tip-pop.align-right {
  left: auto;
  right: 0;
}
.rvs-tip-pop.align-top {
  top: auto;
  bottom: calc(100% + 6px);
}
.rvs-tip-host:hover > .rvs-tip-pop,
.rvs-tip-host:focus-within > .rvs-tip-pop {
  opacity: 1;
  visibility: visible;
  transform: translateY(0);
}
.rvs-tip-pop strong {
  color: #1d365d;
  font-weight: 700;
}
.rvs-tip-row {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  padding: 2px 0;
  border-bottom: 1px dashed #e5ebf2;
  font-size: 11.5px;
}
.rvs-tip-row:last-child {
  border-bottom: none;
}

/* 轻量属性型悬停气泡：[data-hover-tip="..."]（支持 \n 自动换行，空字符串自动静默） */
[data-hover-tip] {
  position: relative;
}
[data-hover-tip]:not([data-hover-tip='']):hover::after {
  content: attr(data-hover-tip);
  position: absolute;
  left: 50%;
  bottom: calc(100% + 7px);
  transform: translateX(-50%);
  width: max-content;
  min-width: 210px;
  max-width: 340px;
  background: #1f2b28;
  color: #f1f5f9;
  border: 1px solid #384e48;
  border-radius: 4px;
  padding: 8px 11px;
  font-size: 11.8px;
  font-weight: 500;
  line-height: 1.6;
  white-space: pre-line;
  word-break: break-word;
  box-shadow: 0 6px 18px rgba(15, 23, 42, 0.24);
  z-index: 680;
  pointer-events: none;
  text-align: left;
}
[data-hover-tip][data-hover-pos='right']:not([data-hover-tip='']):hover::after {
  left: auto;
  right: 0;
  transform: none;
}
[data-hover-tip][data-hover-pos='left']:not([data-hover-tip='']):hover::after {
  left: 0;
  transform: none;
}
[data-hover-tip][data-hover-pos='bottom']:not([data-hover-tip='']):hover::after {
  bottom: auto;
  top: calc(100% + 6px);
}

/* 点击展开抽屉：details.rvs-fold */
details.rvs-fold {
  background: #fbfcfd;
  border: 1px solid #ccd5e0;
  border-radius: 3px;
  overflow: visible;
}
details.rvs-fold > summary {
  list-style: none;
  cursor: pointer;
  padding: 10px 14px;
  background: #eef2f7;
  color: #1e293b;
  font-size: 13px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  user-select: none;
  border-radius: 2px;
}
details.rvs-fold > summary::-webkit-details-marker {
  display: none;
}
details.rvs-fold > summary::before {
  content: '▸';
  color: var(--rvs-accent);
  font-size: 12px;
  margin-right: 7px;
}
details.rvs-fold[open] > summary {
  border-bottom: 1px solid #ccd5e0;
  background: #e4ebf3;
}
details.rvs-fold[open] > summary::before {
  content: '▾';
}
.rvs-fold-title {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex: 1;
}
.rvs-fold-meta {
  font-size: 11.5px;
  font-weight: 600;
  color: #556272;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.rvs-fold-body {
  padding: 14px 16px;
}

@media (max-width: 1024px) {
  .rvs-body {
    grid-template-columns: 1fr;
  }
  .rvs-sidebar {
    position: static;
    height: auto;
    border-right: none;
    border-bottom: 1px solid #cfd6e0;
  }
  .sb-tree {
    flex-direction: row;
    flex-wrap: wrap;
  }
}

/* 暗夜示波器主题全局面板与表单适配，避免子页面局部白底刺眼 */
html[data-lab-dark='1'] .card,
html[data-lab-dark='1'] .board-card,
html[data-lab-dark='1'] .stat-card,
html[data-lab-dark='1'] .quick-card,
html[data-lab-dark='1'] .login-card,
html[data-lab-dark='1'] details.rvs-fold {
  background: var(--rvs-bg-panel) !important;
  border-color: var(--rvs-border) !important;
  color: var(--rvs-text-main) !important;
}
html[data-lab-dark='1'] input,
html[data-lab-dark='1'] select,
html[data-lab-dark='1'] textarea {
  background: var(--rvs-bg-sub);
  border-color: var(--rvs-border-strong);
  color: var(--rvs-text-main);
}
</style>
