<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted, defineAsyncComponent } from 'vue'
import { useUserStore } from './store'
import { useRouter, useRoute } from 'vue-router'
import GlossaryDrawer from './components/GlossaryDrawer.vue'
import GlobalAiCopilot from './components/GlobalAiCopilot.vue'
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
const aiCopilotOpen = ref(false)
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
    if (typeof window !== 'undefined' && window.innerWidth <= 860) {
      sidebarCollapsed.value = true
    }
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

// 移动端自动适配 + 手动桌面/移动模式切换（仅对真实触屏移动设备或超窄手机屏自动切简版，避免桌面 IDE 分屏浏览器被误切）
function detectAutoMobileViewport(): boolean {
  if (typeof window === 'undefined') return false
  const w = window.innerWidth
  if (w <= 500) return true
  if (w > 820) return false
  const ua = typeof navigator !== 'undefined' ? navigator.userAgent || '' : ''
  const isMobileUa = /Android|iPhone|iPad|iPod|Mobile|HarmonyOS/i.test(ua)
  const isCoarseTouch =
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(pointer: coarse) and (hover: none)').matches
  return isMobileUa || isCoarseTouch
}

const isMobileViewport = ref(detectAutoMobileViewport())
const isNarrowDrawerViewport = ref(typeof window !== 'undefined' ? window.innerWidth <= 860 : false)
const savedViewMode =
  typeof sessionStorage !== 'undefined'
    ? (sessionStorage.getItem('lo_view_mode') as 'auto' | 'mobile' | 'desktop' | null)
    : null
const viewModeOverride = ref<'auto' | 'mobile' | 'desktop'>(savedViewMode || 'auto')

function updateViewportFlag() {
  if (typeof window !== 'undefined') {
    isMobileViewport.value = detectAutoMobileViewport()
    const nowNarrow = window.innerWidth <= 860
    if (nowNarrow !== isNarrowDrawerViewport.value) {
      isNarrowDrawerViewport.value = nowNarrow
      sidebarCollapsed.value = nowNarrow
    }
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
  if (isMobileViewport.value || (typeof window !== 'undefined' && window.innerWidth <= 860)) {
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
  icon: 'hub' | 'batch' | 'search' | 'multiboard' | 'arch' | 'chart' | 'board' | 'more'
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
    label: '多核干扰实验台',
    icon: 'hub',
    to: { path: '/contention' },
    summary: '随时直接测单核基线或自由配核实测；需要时可按需套用可选方案或跳转代码与拓扑',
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
    summary: '单板内管理 C 测试程序库，自动搜索产生最大延时的多核干扰组合',
    match: () => route.path === '/contention' && route.query.tab === 'autotune',
  },
  {
    id: 'multiboard',
    label: '多板协同测试',
    icon: 'multiboard',
    to: { path: '/contention', query: { tab: 'multiboard' } },
    summary: '最高层跨板分布式系统测试：将多块单板多核节点串联为流水线/DAG，评估端到端总时延',
    match: () => route.path === '/contention' && route.query.tab === 'multiboard',
  },
  {
    id: 'arch',
    label: '程序库与拓扑',
    icon: 'arch',
    to: { path: '/contention', query: { view: 'code_cfg' } },
    summary: '独立于具体 CPU 核心的程序与干扰原语代码/控制流图，以及开发板硬件共享存储层次拓扑（不含测试结果）',
    match: () =>
      route.path === '/contention' &&
      (!route.query.tab || route.query.tab === 'manual') &&
      ['code_cfg', 'topology'].includes(String(route.query.view || '')),
    children: [
      {
        id: 'code_cfg',
        label: '代码与控制流图',
        to: { path: '/contention', query: { view: 'code_cfg' } },
        match: () => route.path === '/contention' && route.query.view === 'code_cfg',
      },
      {
        id: 'topology',
        label: '硬件共享存储拓扑',
        to: { path: '/contention', query: { view: 'topology' } },
        match: () => route.path === '/contention' && route.query.view === 'topology',
      },
    ],
  },
  {
    id: 'results',
    label: '测试结果与数据',
    icon: 'chart',
    to: { path: '/contention', query: { tab: 'workbook', wb: 'attribution' } },
    summary: '多核干扰归因分析、跨板历史数据分类筛选与一键提取、多维图表库、单次分布/PMU 及航电 AC 20-193 适航报告',
    match: () =>
      route.path === '/contention' &&
      (['analytics', 'workbook'].includes(String(route.query.tab || '')) ||
        route.query.view === 'charts'),
    children: [
      {
        id: 'wb_attribution',
        label: '多核干扰归因分析',
        to: { path: '/contention', query: { tab: 'workbook', wb: 'attribution' } },
        match: () =>
          route.path === '/contention' &&
          route.query.tab === 'workbook' &&
          (!route.query.wb || route.query.wb === 'attribution'),
      },
      {
        id: 'wb_extract',
        label: '数据分类筛选与提取',
        to: { path: '/contention', query: { tab: 'workbook', wb: 'grid' } },
        match: () =>
          route.path === '/contention' &&
          route.query.tab === 'workbook' &&
          ['grid', 'pivot', 'diff', 'explorer'].includes(String(route.query.wb || '')),
      },
      {
        id: 'wb_charts',
        label: '多维对比图表库 (17类)',
        to: { path: '/contention', query: { tab: 'workbook', wb: 'charts' } },
        match: () =>
          route.path === '/contention' &&
          route.query.tab === 'workbook' &&
          route.query.wb === 'charts',
      },
      {
        id: 'analytics',
        label: '单次耗时分布与 PMU',
        to: { path: '/contention', query: { tab: 'analytics', layer: 'wcet_timing' } },
        match: () =>
          route.path === '/contention' &&
          route.query.tab === 'analytics',
      },
      {
        id: 'param_charts',
        label: '参数影响分析',
        to: { path: '/contention', query: { view: 'charts' } },
        match: () => route.path === '/contention' && route.query.view === 'charts',
      },
      {
        id: 'wb_avionics',
        label: '航电适航报告 (AC 20-193)',
        to: { path: '/contention', query: { tab: 'workbook', wb: 'avionics' } },
        match: () =>
          route.path === '/contention' &&
          route.query.tab === 'workbook' &&
          route.query.wb === 'avionics',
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
        label: 'AI 只读分析与模型',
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
  return '多核干扰实验台'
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
          <span class="tb-mark">LO</span>
          <span class="tb-name">Lab-Orchestrator</span>
        </router-link>
        <span class="tb-sep">|</span>
        <span class="tb-crumb">{{ activeBreadcrumb }}</span>
      </div>

      <div class="tb-right">
        <button
          type="button"
          class="tb-dict-btn hide-on-narrow"
          title="快捷键 Alt+A 对话分析 / Alt+H 提示当前页面按钮与配置（AI 运行在最低权限只读子用户模式）"
          @click="aiCopilotOpen = !aiCopilotOpen"
        >
          <span>AI 助手</span>
          <kbd class="tb-kbd">Alt+A</kbd>
        </button>

        <button
          type="button"
          class="tb-dict-btn hide-on-narrow"
          title="鼠标指向任意术语按 Q（或 Alt+Q）即刻弹出释义卡；按 Alt+D / ? 展开当前页面完整术语词典"
          @click="glossaryOpen = !glossaryOpen"
        >
          <span>术语词典</span>
          <kbd class="tb-kbd">Q / Alt+D</kbd>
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
          title="快捷键 Alt+A 对话分析 / Alt+H 提示当前页面按钮与配置（只读子用户模式）"
          @click="aiCopilotOpen = !aiCopilotOpen"
        >
          <span>AI 助手</span>
          <kbd class="tb-kbd">Alt+A</kbd>
        </button>
        <button
          type="button"
          class="tb-dict-btn"
          title="鼠标指向任意术语按 Q（或 Alt+Q）即刻弹出释义卡；按 Alt+D / ? 展开当前页面完整术语词典"
          @click="glossaryOpen = !glossaryOpen"
        >
          <span>术语词典</span>
          <kbd class="tb-kbd">Q / Alt+D</kbd>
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
      <div
        v-if="user.isLoggedIn && !sidebarCollapsed"
        class="rvs-drawer-backdrop"
        @click="sidebarCollapsed = true"
      ></div>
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
                  <!-- 1. 干扰方案中心：极简三节点顺序流图标 -->
                  <svg v-if="it.icon === 'hub'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">
                    <circle cx="5" cy="12" r="2.5" />
                    <circle cx="12" cy="12" r="2.5" />
                    <circle cx="19" cy="12" r="2.5" fill="currentColor" />
                    <line x1="7.5" y1="12" x2="9.5" y2="12" />
                    <line x1="14.5" y1="12" x2="16.5" y2="12" />
                  </svg>

                  <!-- 2. 批量干扰测试：极简三层叠片图标 -->
                  <svg v-else-if="it.icon === 'batch'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">
                    <polygon points="12 3 3 8 12 13 21 8 12 3" />
                    <polyline points="3 13 12 18 21 13" />
                    <polyline points="3 17.5 12 22.5 21 17.5" />
                  </svg>

                  <!-- 3. 最坏干扰搜索：极简放大镜图标 -->
                  <svg v-else-if="it.icon === 'search'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">
                    <circle cx="11" cy="11" r="7" />
                    <line x1="16.2" y1="16.2" x2="21" y2="21" />
                  </svg>

                  <!-- 4. 多板协同测试：极简跨节点分布式拓扑图标 -->
                  <svg v-else-if="it.icon === 'multiboard'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">
                    <rect x="2.5" y="4" width="6.5" height="5.5" rx="1.2" />
                    <rect x="2.5" y="14.5" width="6.5" height="5.5" rx="1.2" />
                    <rect x="15" y="9.2" width="6.5" height="5.5" rx="1.2" />
                    <path d="M9 6.8 H12 V12 H15" />
                    <path d="M9 17.2 H12 V12" />
                  </svg>

                  <!-- 5. 程序与拓扑：极简代码尖括号图标 -->
                  <svg v-else-if="it.icon === 'arch'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">
                    <polyline points="8 7 3 12 8 17" />
                    <polyline points="16 7 21 12 16 17" />
                    <line x1="13.5" y1="5" x2="10.5" y2="19" />
                  </svg>

                  <!-- 6. 测试结果与数据：极简三柱统计图标 -->
                  <svg v-else-if="it.icon === 'chart'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                    <line x1="6" y1="20" x2="6" y2="13" />
                    <line x1="12" y1="20" x2="12" y2="5" />
                    <line x1="18" y1="20" x2="18" y2="9" />
                  </svg>

                  <!-- 6. 开发板与预约：极简硬件设备图标 -->
                  <svg v-else-if="it.icon === 'board'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">
                    <rect x="3" y="5" width="18" height="14" rx="2.5" />
                    <circle cx="7.5" cy="10" r="1" fill="currentColor" />
                    <line x1="7" y1="15" x2="13" y2="15" />
                  </svg>

                  <!-- 7. 更多工具：极简调节滑杆图标 -->
                  <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">
                    <line x1="4" y1="7" x2="20" y2="7" />
                    <circle cx="9" cy="7" r="2" fill="var(--rvs-bg-sidebar)" />
                    <line x1="4" y1="17" x2="20" y2="17" />
                    <circle cx="15" cy="17" r="2" fill="var(--rvs-bg-sidebar)" />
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
    <!-- 全局快捷键 Alt+A / Alt+H 只读 AI 分析与界面按钮导引助手 -->
    <GlobalAiCopilot v-if="user.isLoggedIn" v-model:open="aiCopilotOpen" />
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
  --rvs-ramp-darker: #0d5c4b;
  --rvs-ramp-dark: #157f68;
  --rvs-ramp-base: #3ba38c;
  --rvs-ramp-light: #b2dfd4;
  --rvs-ramp-lighter: #edf8f5;
  --rvs-bg-canvas: #f6f7f9;
  --rvs-bg-panel: #ffffff;
  --rvs-bg-sub: #f1f3f6;
  --rvs-bg-sidebar: #ffffff;
  --rvs-bg-titlebar: #eef1f4;
  --rvs-bg-topbar: #ffffff;
  --rvs-topbar-border: #e5e8ee;
  --rvs-topbar-text: #1e293b;
  --rvs-topbar-muted: #64748b;
  --rvs-topbar-btn-bg: #f8fafc;
  --rvs-topbar-btn-border: #e2e8f0;
  --rvs-topbar-btn-text: #334155;
  --rvs-border: #e4e8ee;
  --rvs-border-strong: #cbd5e1;
  --rvs-accent: #157f68;
  --rvs-accent-hover: #0d5c4b;
  --rvs-accent-bright: #188f75;
  --rvs-accent-mid: #3ba38c;
  --rvs-accent-border: #b2dfd4;
  --rvs-accent-soft: #edf8f5;
  --rvs-contention: #c25e00;
  --rvs-contention-soft: #fdf4eb;
  --rvs-text-main: #1e293b;
  --rvs-text-muted: #64748b;
  --rvs-ok: #157f68;
  --rvs-ok-bg: #edf8f5;
  --rvs-warn: #b45309;
  --rvs-warn-bg: #fef6e8;
  --rvs-danger: #c93b2b;
  --rvs-danger-bg: #fef1ef;
  --rvs-card-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
  --rvs-radius: 6px;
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
  width: 20px;
  height: 20px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  color: var(--rvs-text-muted);
  transition: color 0.14s ease;
}
.duo-icon svg {
  width: 18px;
  height: 18px;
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

.rvs-drawer-backdrop {
  display: none;
}

@media (max-width: 1080px) and (min-width: 861px) {
  .rvs-body {
    grid-template-columns: 178px 1fr;
  }
  .rvs-body.no-sidebar {
    grid-template-columns: 1fr;
  }
  .rvs-sidebar.duo-rail {
    padding: 12px 8px;
  }
  .duo-nav-link {
    padding: 9px 8px;
    gap: 8px;
    font-size: 13px;
  }
}

@media (max-width: 860px) {
  .rvs-topbar {
    height: 44px;
    min-height: 44px;
    padding: 0 10px;
    gap: 6px;
  }
  .tb-sep,
  .tb-crumb,
  .hide-on-narrow {
    display: none !important;
  }
  .rvs-body,
  .rvs-body.no-sidebar {
    grid-template-columns: 1fr;
  }
  .rvs-drawer-backdrop {
    display: block;
    position: fixed;
    inset: 44px 0 0 0;
    background: rgba(15, 23, 42, 0.24);
    z-index: 510;
  }
  .rvs-sidebar.duo-rail {
    position: fixed;
    left: 0;
    top: 44px;
    width: 224px;
    height: calc(100vh - 44px);
    z-index: 520;
    border-right: 1px solid var(--rvs-border);
    border-bottom: none;
    box-shadow: 10px 0 28px rgba(15, 23, 42, 0.16);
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

/* 已统一由上方 1080px / 860px 响应式布局接管，禁止窄屏下侧栏撑满 100vh 顶走主工作区 */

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
