<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, defineAsyncComponent } from 'vue'
import { useUserStore } from './store'
import { useRouter, useRoute } from 'vue-router'
import GlossaryDrawer from './components/GlossaryDrawer.vue'
import PublicAccessModal from './components/PublicAccessModal.vue'
import {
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
const opsExpanded = ref(false)
const glossaryOpen = ref(false)
const accessModalOpen = ref(false)
const themeModalOpen = ref(false)

const currentThemeId = ref<LabThemeId>(getSavedThemeId())
const currentDensityId = ref<LabDensityId>(getSavedDensityId())
applyLabTheme(currentThemeId.value, currentDensityId.value)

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
})

onUnmounted(() => {
  window.removeEventListener('resize', updateViewportFlag)
})

function handleLogout() {
  user.logout()
  router.push('/login')
}

interface NavTreeItem {
  label: string
  to: any
  adminOnly?: boolean
  match: () => boolean
}

interface NavTreeGroup {
  id: string
  title: string
  collapsible?: boolean
  items: NavTreeItem[]
}

const navGroups = computed<NavTreeGroup[]>(() => [
  {
    id: 'infra',
    title: '设备与排期',
    items: [
      {
        label: '总控台',
        to: '/dashboard',
        match: () => route.path === '/dashboard',
      },
      {
        label: '开发板管理',
        to: '/boards',
        match: () =>
          route.path === '/boards' ||
          route.path === '/board-setup' ||
          route.path.startsWith('/ssh-terminal') ||
          route.path.startsWith('/terminal') ||
          route.path.startsWith('/bridge-terminal'),
      },
      {
        label: '排期日历',
        to: '/calendar',
        match: () => route.path === '/calendar',
      },
      {
        label: '时段预约',
        to: '/bookings',
        match: () => route.path === '/bookings',
      },
    ],
  },
  {
    id: 'inject',
    title: '多核架构与实时压测',
    items: [
      {
        label: '逐核存储争用实测',
        to: { path: '/contention' },
        match: () => route.path === '/contention' && (!route.query.tab || route.query.tab === 'manual'),
      },
      {
        label: '批量参数矩阵扫描',
        to: { path: '/contention', query: { tab: 'batch' } },
        match: () => route.path === '/contention' && route.query.tab === 'batch',
      },
      {
        label: '异构争用套件调参',
        to: { path: '/contention', query: { tab: 'autotune' } },
        match: () => route.path === '/contention' && route.query.tab === 'autotune',
      },
      {
        label: '多板协同场景编排',
        to: { path: '/contention', query: { tab: 'multiboard' } },
        match: () => route.path === '/contention' && route.query.tab === 'multiboard',
      },
    ],
  },
  {
    id: 'timing',
    title: '实时时序与微架构分析',
    items: [
      {
        label: 'WCET 分布与瓶颈分析',
        to: { path: '/contention', query: { tab: 'analytics' } },
        match: () => route.path === '/contention' && route.query.tab === 'analytics',
      },
      {
        label: '实验数据与科研图表',
        to: { path: '/contention', query: { tab: 'workbook' } },
        match: () => route.path === '/contention' && route.query.tab === 'workbook',
      },
    ],
  },
  {
    id: 'ops',
    title: '工具与系统',
    collapsible: true,
    items: [
      {
        label: '命令行与汇编',
        to: { path: '/contention', query: { tab: 'cli' } },
        match: () => route.path === '/contention' && route.query.tab === 'cli',
      },
      {
        label: '通用脚本实验',
        to: '/experiments',
        match: () => route.path === '/experiments',
      },
      {
        label: '节点负载诊断',
        to: '/ai-agent',
        match: () => route.path === '/ai-agent',
      },
      {
        label: '权限矩阵',
        to: '/permissions',
        match: () => route.path === '/permissions',
      },
      {
        label: '成员管理',
        to: '/admin',
        adminOnly: true,
        match: () => route.path === '/admin',
      },
      {
        label: '使用手册',
        to: '/manual',
        match: () => route.path === '/manual',
      },
    ],
  },
])

function isGroupOpen(grp: NavTreeGroup): boolean {
  if (!grp.collapsible) return true
  if (opsExpanded.value) return true
  return grp.items.some((it) => (!it.adminOnly || user.isAdmin) && it.match())
}

const activeBreadcrumb = computed(() => {
  for (const g of navGroups.value) {
    for (const it of g.items) {
      if (!it.adminOnly || user.isAdmin) {
        if (it.match()) return `${g.title} / ${it.label}`
      }
    }
  }
  return '多核干扰实验工作台'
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
          class="tb-theme-btn"
          title="切换界面配色与排版密度方案（含晴空钴蓝、极地天青、青松护眼、牛津纸本、深海工控、暗夜示波器）"
          @click="themeModalOpen = true"
        >
          配色与外观
        </button>
        <button
          type="button"
          class="tb-mobile-btn"
          title="切换至专为手机设计的按钮式巡检与方案执行视图（隐藏代码编辑与微调参数）"
          @click="setViewMode('mobile')"
        >
          {{ isMobileViewport ? '返回手机简版' : '手机简版' }}
        </button>
        <button
          type="button"
          class="tb-access-btn"
          title="查看本机双栈直连地址（教育网公网 IPv6 / 局域网 IPv4）、手机扫码与免 ZeroTier 校外公网穿透配置"
          @click="accessModalOpen = true"
        >
          跨端/公网连接
        </button>
        <button
          type="button"
          class="tb-dict-btn hide-on-narrow"
          title="快捷键 Alt+D / Ctrl+/ / ?：自动识别并弹出当前界面出现的实时性与体系结构术语词典"
          @click="glossaryOpen = !glossaryOpen"
        >
          <span>实时/体系结构词典</span>
          <kbd class="tb-kbd">Alt+D</kbd>
        </button>
        <router-link to="/manual" class="tb-help-link hide-on-narrow">使用手册</router-link>
        <span class="tb-user hide-on-narrow">{{ user.userInfo?.display_name || user.userInfo?.username }}</span>
        <button class="tb-logout" @click="handleLogout">退出</button>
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
          class="tb-theme-btn"
          title="切换界面配色与排版密度方案"
          @click="themeModalOpen = true"
        >
          配色与外观
        </button>
        <button
          type="button"
          class="tb-dict-btn"
          title="快捷键 Alt+D / Ctrl+/ / ?：弹出当前界面出现的术语词典"
          @click="glossaryOpen = !glossaryOpen"
        >
          <span>术语词典</span>
          <kbd class="tb-kbd">Alt+D</kbd>
        </button>
        <router-link to="/login" class="tb-login-link">进入实验控制台</router-link>
      </div>
    </header>

    <!-- 主体：左侧清爽分组导航 + 右侧宽敞低眩光实验工作区 -->
    <div class="rvs-body" :class="{ 'no-sidebar': !user.isLoggedIn || sidebarCollapsed }">
      <aside v-if="user.isLoggedIn && !sidebarCollapsed" class="rvs-sidebar">
        <div class="sb-tree">
          <div v-for="grp in navGroups" :key="grp.id" class="sb-group">
            <button
              v-if="grp.collapsible"
              type="button"
              class="sbg-title collapsible"
              @click="opsExpanded = !isGroupOpen(grp)"
            >
              <span>{{ grp.title }}</span>
              <span>{{ isGroupOpen(grp) ? '▾' : '▸' }}</span>
            </button>
            <div v-else class="sbg-title">{{ grp.title }}</div>

            <template v-if="isGroupOpen(grp)">
              <template v-for="it in grp.items" :key="it.label">
                <router-link
                  v-if="!it.adminOnly || user.isAdmin"
                  :to="it.to"
                  class="sb-item"
                  :class="{ active: it.match() }"
                >
                  <span class="sbi-lbl">{{ it.label }}</span>
                </router-link>
              </template>
            </template>
          </div>
        </div>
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
  --rvs-ramp-darker: #0154d0;
  --rvs-ramp-dark: #2079fe;
  --rvs-ramp-base: #6ca6fe;
  --rvs-ramp-light: #b8d4ff;
  --rvs-ramp-lighter: #ebf3ff;
  --rvs-bg-canvas: #f4f7fc;
  --rvs-bg-panel: #ffffff;
  --rvs-bg-sub: #f0f5fc;
  --rvs-bg-sidebar: #fbfdff;
  --rvs-bg-titlebar: #eaf1fb;
  --rvs-bg-topbar: #ffffff;
  --rvs-topbar-border: #d8e3f2;
  --rvs-topbar-text: #0f1f38;
  --rvs-topbar-muted: #526580;
  --rvs-topbar-btn-bg: #f2f7ff;
  --rvs-topbar-btn-border: #c2d7f8;
  --rvs-topbar-btn-text: #0154d0;
  --rvs-border: #d8e2ef;
  --rvs-border-strong: #b8cae2;
  --rvs-accent: #0154d0;
  --rvs-accent-hover: #0041a8;
  --rvs-accent-bright: #2079fe;
  --rvs-accent-mid: #6ca6fe;
  --rvs-accent-border: #b8d4ff;
  --rvs-accent-soft: #ebf3ff;
  --rvs-contention: #d9480f;
  --rvs-contention-soft: #fff3ed;
  --rvs-text-main: #0f1d33;
  --rvs-text-muted: #516278;
  --rvs-ok: #0d7a5f;
  --rvs-ok-bg: #e7f7f2;
  --rvs-warn: #b45309;
  --rvs-warn-bg: #fef5e7;
  --rvs-danger: #c92a2a;
  --rvs-danger-bg: #fff0f0;
  --rvs-card-shadow: 0 1px 3px rgba(1, 84, 208, 0.05);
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

.tb-theme-btn {
  background: var(--rvs-accent);
  border: 1px solid var(--rvs-accent);
  color: #ffffff;
  padding: 4px 10px;
  border-radius: 4px;
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}
.tb-theme-btn:hover {
  background: var(--rvs-accent-hover);
  border-color: var(--rvs-accent-hover);
}

.tb-mobile-btn,
.tb-access-btn,
.tb-dict-btn {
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
.tb-mobile-btn:hover,
.tb-access-btn:hover,
.tb-dict-btn:hover {
  border-color: var(--rvs-accent-bright);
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

.rvs-sidebar {
  background: var(--rvs-bg-sidebar);
  border-right: 1px solid var(--rvs-border);
  display: flex;
  flex-direction: column;
  position: sticky;
  top: 44px;
  height: calc(100vh - 44px);
  overflow-y: auto;
}

.sb-tree {
  padding: 14px 10px 18px 10px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.sb-group {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.sbg-title {
  font-size: 11.5px;
  font-weight: 700;
  color: var(--rvs-text-muted);
  padding: 3px 10px 5px 10px;
}
.sbg-title.collapsible {
  background: transparent;
  border: none;
  width: 100%;
  display: flex;
  justify-content: space-between;
  align-items: center;
  cursor: pointer;
  border-radius: 4px;
  text-align: left;
}
.sbg-title.collapsible:hover {
  background: var(--rvs-bg-sub);
  color: var(--rvs-text-main);
}

.sb-item {
  display: flex;
  align-items: center;
  text-decoration: none;
  color: var(--rvs-text-main);
  font-size: 13.2px;
  font-weight: 500;
  padding: 7px 11px;
  border-left: 3px solid transparent;
  border-radius: 4px;
}
.sb-item:hover {
  background: var(--rvs-bg-sub);
  color: var(--rvs-accent);
}
.sb-item.active {
  background: var(--rvs-accent-soft);
  border-left-color: var(--rvs-accent);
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

/* 轻量属性型悬停气泡：[data-hover-tip="..."]（支持 \n 自动换行，方便逐条阅读） */
[data-hover-tip] {
  position: relative;
}
[data-hover-tip]:hover::after {
  content: attr(data-hover-tip);
  position: absolute;
  left: 50%;
  bottom: calc(100% + 7px);
  transform: translateX(-50%);
  width: max-content;
  min-width: 220px;
  max-width: 340px;
  background: #242d38;
  color: #f1f5f9;
  border: 1px solid #3d4a5c;
  border-radius: 3px;
  padding: 9px 12px;
  font-size: 12px;
  font-weight: 500;
  line-height: 1.65;
  white-space: pre-line;
  word-break: break-word;
  box-shadow: 0 6px 18px rgba(15, 23, 42, 0.24);
  z-index: 680;
  pointer-events: none;
  text-align: left;
}
[data-hover-tip][data-hover-pos='right']:hover::after {
  left: auto;
  right: 0;
  transform: none;
}
[data-hover-tip][data-hover-pos='left']:hover::after {
  left: 0;
  transform: none;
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
