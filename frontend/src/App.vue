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

interface NavSubItem {
  id: string
  label: string
  to: any
  adminOnly?: boolean
  match: () => boolean
}

interface NavTreeItem {
  id: string
  label: string
  to?: any
  adminOnly?: boolean
  summary?: string
  match: () => boolean
  children?: NavSubItem[]
}

interface NavTreeGroup {
  id: string
  code: string
  title: string
  items: NavTreeItem[]
}

const navGroups = computed<NavTreeGroup[]>(() => [
  {
    id: 'infra',
    code: '01',
    title: '设备与排期',
    items: [
      {
        id: 'dashboard',
        label: '实验总控台',
        to: '/dashboard',
        summary: '查看在线板卡遥测、排他锁与最近实测概况',
        match: () => route.path === '/dashboard',
      },
      {
        id: 'boards_root',
        label: '开发板管理',
        to: '/boards',
        summary: 'SSH 自动发现、局域网扫描、五步接线向导与终端连接',
        match: () =>
          route.path === '/boards' ||
          route.path === '/board-setup' ||
          route.path.startsWith('/ssh-terminal') ||
          route.path.startsWith('/terminal') ||
          route.path.startsWith('/bridge-terminal'),
        children: [
          {
            id: 'boards_list',
            label: '板卡列表与巡检',
            to: '/boards',
            match: () =>
              route.path === '/boards' ||
              route.path.startsWith('/ssh-terminal') ||
              route.path.startsWith('/terminal') ||
              route.path.startsWith('/bridge-terminal'),
          },
          {
            id: 'board_wizard',
            label: '五步接入向导',
            to: '/board-setup',
            match: () => route.path === '/board-setup',
          },
        ],
      },
      {
        id: 'schedule_root',
        label: '预约与排期',
        to: '/calendar',
        summary: '24h 跨天防冲突排期日历与个人预约管理',
        match: () => route.path === '/calendar' || route.path === '/bookings',
        children: [
          {
            id: 'calendar_view',
            label: '排期日历视图',
            to: '/calendar',
            match: () => route.path === '/calendar',
          },
          {
            id: 'booking_list',
            label: '时段预约列表',
            to: '/bookings',
            match: () => route.path === '/bookings',
          },
        ],
      },
    ],
  },
  {
    id: 'inject',
    code: '02',
    title: '多核争用实验',
    items: [
      {
        id: 'manual_contention',
        label: '逐核争用实测',
        to: { path: '/contention', query: { step: '1' } },
        summary: '单板按步骤配置受测核与并发干扰核，开展三相同步配对实测',
        match: () =>
          route.path === '/contention' &&
          (!route.query.tab || route.query.tab === 'manual') &&
          !['code_cfg', 'topology', 'charts'].includes(String(route.query.view || '')),
        children: [
          {
            id: 'mc_s1',
            label: '1. 框架与板卡环境',
            to: { path: '/contention', query: { step: '1' } },
            match: () =>
              route.path === '/contention' &&
              (!route.query.tab || route.query.tab === 'manual') &&
              (!route.query.view || route.query.view === 'env_proto') &&
              ['1', '2'].includes(String(route.query.step || '1')),
          },
          {
            id: 'mc_s2',
            label: '2. 核心角色与受测',
            to: { path: '/contention', query: { step: '4' } },
            match: () =>
              route.path === '/contention' &&
              (!route.query.tab || route.query.tab === 'manual') &&
              (!route.query.view || route.query.view === 'env_proto') &&
              ['3', '4'].includes(String(route.query.step || '')),
          },
          {
            id: 'mc_s3',
            label: '3. 干扰注入与方案',
            to: { path: '/contention', query: { step: '5' } },
            match: () =>
              route.path === '/contention' &&
              (!route.query.tab || route.query.tab === 'manual') &&
              (!route.query.view || route.query.view === 'env_proto') &&
              ['5', '6'].includes(String(route.query.step || '')),
          },
          {
            id: 'mc_s4',
            label: '4. 配对实测与结果',
            to: { path: '/contention', query: { step: '7', view: 'timing' } },
            match: () =>
              route.path === '/contention' &&
              (!route.query.tab || route.query.tab === 'manual') &&
              !['code_cfg', 'topology', 'charts'].includes(String(route.query.view || '')) &&
              (String(route.query.step) === '7' || route.query.view === 'timing'),
          },
        ],
      },
      {
        id: 'batch_sweep',
        label: '批量矩阵扫描',
        to: { path: '/contention', query: { tab: 'batch' } },
        summary: 'M 款基准程序 × N 组干扰参数梯度自动批跑热力矩阵',
        match: () => route.path === '/contention' && route.query.tab === 'batch',
      },
      {
        id: 'autotune_suite',
        label: '异构套件调参',
        to: { path: '/contention', query: { tab: 'autotune' } },
        summary: '小预算自动搜索最坏争用包络 Top-K 干扰套件',
        match: () => route.path === '/contention' && route.query.tab === 'autotune',
      },
      {
        id: 'multiboard_hil',
        label: '多板协同编排',
        to: { path: '/contention', query: { tab: 'multiboard' } },
        summary: 'SLAM / 智能座舱多节点 DAG 端到端截止期评估',
        match: () => route.path === '/contention' && route.query.tab === 'multiboard',
      },
    ],
  },
  {
    id: 'arch',
    code: '03',
    title: '架构与编译机理',
    items: [
      {
        id: 'code_cfg_root',
        label: '程序源码与汇编 CFG',
        to: { path: '/contention', query: { view: 'code_cfg', inspect: 'core' } },
        summary: '受测与干扰程序 C 源码、@param 标签、GCC 不同优化等级目标码与汇编控制流图 (CFG)',
        match: () =>
          route.path === '/contention' &&
          (!route.query.tab || route.query.tab === 'manual') &&
          route.query.view === 'code_cfg',
        children: [
          {
            id: 'cfg_core',
            label: '核上源码与原语图解',
            to: { path: '/contention', query: { view: 'code_cfg', inspect: 'core' } },
            match: () =>
              route.path === '/contention' &&
              route.query.view === 'code_cfg' &&
              (!route.query.inspect || route.query.inspect === 'core'),
          },
          {
            id: 'cfg_gcc_opt',
            label: 'GCC 优化与目标码 CFG',
            to: { path: '/contention', query: { view: 'code_cfg', inspect: 'gcc_opt' } },
            match: () =>
              route.path === '/contention' &&
              route.query.view === 'code_cfg' &&
              route.query.inspect === 'gcc_opt',
          },
          {
            id: 'cfg_full_asm',
            label: '完整 C11 与板端反汇编',
            to: { path: '/contention', query: { view: 'code_cfg', inspect: 'full_asm' } },
            match: () =>
              route.path === '/contention' &&
              route.query.view === 'code_cfg' &&
              route.query.inspect === 'full_asm',
          },
        ],
      },
      {
        id: 'mem_topology',
        label: '共享存储拓扑与 PMU',
        to: { path: '/contention', query: { view: 'topology' } },
        summary: '多核共享存储层次 (dTLB / 一致性总线 / Shared LLC / DRAM Bank) 交互拓扑与硬件计数器归因',
        match: () =>
          route.path === '/contention' &&
          (!route.query.tab || route.query.tab === 'manual') &&
          route.query.view === 'topology',
      },
      {
        id: 'param_laws',
        label: '参数敏感度与通道规律',
        to: { path: '/contention', query: { view: 'charts' } },
        summary: '工作集容量、访问步长与占空比跨越 C_LLC / 行缓冲边界的实时减速规律',
        match: () =>
          route.path === '/contention' &&
          (!route.query.tab || route.query.tab === 'manual') &&
          route.query.view === 'charts',
      },
    ],
  },
  {
    id: 'timing',
    code: '04',
    title: '时序与科研分析',
    items: [
      {
        id: 'wcet_analytics',
        label: 'WCET 分布与归因',
        to: { path: '/contention', query: { tab: 'analytics' } },
        summary: 'ECDF 尾延迟分布、PMU 瓶颈归因与 LaTeX 三线表导出',
        match: () => route.path === '/contention' && route.query.tab === 'analytics',
      },
      {
        id: 'data_workbook',
        label: '实验数据与图表',
        to: { path: '/contention', query: { tab: 'workbook' } },
        summary: '全库实验台账多维筛选与 10 类科研矢量图绘制',
        match: () => route.path === '/contention' && route.query.tab === 'workbook',
      },
    ],
  },
  {
    id: 'ops',
    code: '05',
    title: '工具与系统管理',
    items: [
      {
        id: 'cli_asm',
        label: '命令行与汇编',
        to: { path: '/contention', query: { tab: 'cli' } },
        summary: 'lab-ctl 等价 CLI 命令与板端编译反汇编终端',
        match: () => route.path === '/contention' && route.query.tab === 'cli',
      },
      {
        id: 'script_exp',
        label: '通用脚本实验',
        to: '/experiments',
        summary: '多步自动化 Shell 实验编排与风险拦截',
        match: () => route.path === '/experiments',
      },
      {
        id: 'ai_diag',
        label: '节点负载诊断',
        to: '/ai-agent',
        summary: 'AI 辅助排查开发板后台异常负载与系统参数',
        match: () => route.path === '/ai-agent',
      },
      {
        id: 'rbac_root',
        label: '权限与成员',
        to: '/permissions',
        summary: 'RBAC 角色权限矩阵申请与管理员成员审计',
        match: () => route.path === '/permissions' || route.path === '/admin',
        children: [
          {
            id: 'perm_matrix',
            label: '权限矩阵',
            to: '/permissions',
            match: () => route.path === '/permissions',
          },
          {
            id: 'admin_users',
            label: '成员管理',
            to: '/admin',
            adminOnly: true,
            match: () => route.path === '/admin',
          },
        ],
      },
      {
        id: 'user_manual',
        label: '操作使用手册',
        to: '/manual',
        summary: '30 模块控件字典与 16 章节全流程实测演示视频',
        match: () => route.path === '/manual',
      },
    ],
  },
])

function isGroupActive(grp: NavTreeGroup): boolean {
  return grp.items.some((it) => (!it.adminOnly || user.isAdmin) && it.match())
}

function isGroupOpen(grp: NavTreeGroup): boolean {
  if (sidebarExpandAll.value) return true
  if (grp.id in manualOpenGroups.value) return manualOpenGroups.value[grp.id]
  return isGroupActive(grp)
}

function toggleGroup(grp: NavTreeGroup) {
  const cur = isGroupOpen(grp)
  if (!sidebarExpandAll.value && !cur) {
    // 手风琴聚焦模式：展开新一级目录时自动收起非当前活跃的其他目录，保持菜单清爽不堆叠
    const nextMap: Record<string, boolean> = {}
    for (const g of navGroups.value) {
      nextMap[g.id] = g.id === grp.id
    }
    manualOpenGroups.value = nextMap
  } else {
    manualOpenGroups.value = { ...manualOpenGroups.value, [grp.id]: !cur }
  }
}

function visibleChildren(it: NavTreeItem): NavSubItem[] {
  return (it.children || []).filter((c) => !c.adminOnly || user.isAdmin)
}

function isSubOpen(it: NavTreeItem): boolean {
  if (!visibleChildren(it).length) return false
  if (sidebarExpandAll.value) return true
  if (it.id in manualOpenSubs.value) return manualOpenSubs.value[it.id]
  return it.match()
}

function toggleSub(it: NavTreeItem) {
  manualOpenSubs.value = { ...manualOpenSubs.value, [it.id]: !isSubOpen(it) }
}

// 路由切换时自动展开当前所属的一级域并收起无关域（除非用户开启了「全展开」）
watch(
  () => route.fullPath,
  () => {
    if (!sidebarExpandAll.value) {
      manualOpenGroups.value = {}
    }
  },
)

const activeBreadcrumb = computed(() => {
  for (const g of navGroups.value) {
    for (const it of g.items) {
      if (!it.adminOnly || user.isAdmin) {
        if (it.match()) {
          const sub = visibleChildren(it).find((c) => c.match())
          return sub ? `${g.title} / ${it.label} / ${sub.label}` : `${g.title} / ${it.label}`
        }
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
      <aside v-if="user.isLoggedIn && !sidebarCollapsed" class="rvs-sidebar">
        <div class="sb-tree-head">
          <span class="sth-lbl">功能层级导航</span>
          <button
            type="button"
            class="sth-mode-btn"
            :title="sidebarExpandAll ? '切换为单组聚焦模式（自动收起非当前分组）' : '展开全部三级菜单'"
            @click="sidebarExpandAll = !sidebarExpandAll"
          >
            {{ sidebarExpandAll ? '单组聚焦' : '展开全部' }}
          </button>
        </div>

        <div class="sb-tree">
          <!-- Level 1: 一级业务域目录 -->
          <div
            v-for="grp in navGroups"
            :key="grp.id"
            class="sb-group"
            :class="{ open: isGroupOpen(grp), 'has-active': isGroupActive(grp) }"
          >
            <button
              type="button"
              class="sbg-l1-btn"
              :class="{ active: isGroupActive(grp) }"
              @click="toggleGroup(grp)"
            >
              <span class="sbg-code">{{ grp.code }}</span>
              <span class="sbg-txt">{{ grp.title }}</span>
              <span class="sbg-chev">{{ isGroupOpen(grp) ? '▾' : '▸' }}</span>
            </button>

            <!-- Level 2: 二级功能模块（带树状竖向导引脊线） -->
            <div v-if="isGroupOpen(grp)" class="sb-l2-rail">
              <template v-for="it in grp.items" :key="it.id">
                <div v-if="!it.adminOnly || user.isAdmin" class="sb-l2-node">
                  <div class="sb-l2-row" :class="{ active: it.match() }">
                    <router-link
                      :to="it.to"
                      class="sb-item"
                      :class="{ active: it.match() }"
                      :title="it.summary || it.label"
                    >
                      <span class="sbi-lbl">{{ it.label }}</span>
                    </router-link>
                    <button
                      v-if="visibleChildren(it).length > 0"
                      type="button"
                      class="sb-sub-toggle"
                      :title="isSubOpen(it) ? '收起子菜单' : '展开子菜单'"
                      @click.stop="toggleSub(it)"
                    >
                      {{ isSubOpen(it) ? '▾' : '▸' }}
                    </button>
                  </div>

                  <!-- Level 3: 三级子视图 / 配置步骤节点 -->
                  <div
                    v-if="visibleChildren(it).length > 0 && isSubOpen(it)"
                    class="sb-l3-rail"
                  >
                    <router-link
                      v-for="sub in visibleChildren(it)"
                      :key="sub.id"
                      :to="sub.to"
                      class="sb-l3-item"
                      :class="{ active: sub.match() }"
                    >
                      <span class="sbl3-branch"></span>
                      <span class="sbl3-txt">{{ sub.label }}</span>
                    </router-link>
                  </div>
                </div>
              </template>
            </div>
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
  grid-template-columns: 222px 1fr;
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

.sb-tree-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 12px 6px 12px;
  border-bottom: 1px solid var(--rvs-border);
}
.sth-lbl {
  font-size: 11px;
  font-weight: 700;
  color: var(--rvs-text-muted);
  letter-spacing: 0.3px;
}
.sth-mode-btn {
  border: 1px solid var(--rvs-border-strong);
  background: var(--rvs-bg-panel);
  color: var(--rvs-text-muted);
  font-size: 10.5px;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 3px;
  cursor: pointer;
}
.sth-mode-btn:hover {
  color: var(--rvs-accent);
  border-color: var(--rvs-accent);
}

.sb-tree {
  padding: 10px 9px 18px 9px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.sb-group {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

/* Level 1: 一级域标题折叠栏 */
.sbg-l1-btn {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 7px 9px;
  border: 1px solid transparent;
  border-radius: 5px;
  background: transparent;
  color: var(--rvs-text-main);
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
  text-align: left;
  transition: background 0.12s, border-color 0.12s;
}
.sbg-l1-btn:hover {
  background: var(--rvs-bg-sub);
}
.sbg-l1-btn.active {
  background: var(--rvs-bg-sub);
  border-color: var(--rvs-border);
  color: var(--rvs-accent);
}
.sbg-code {
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 5px;
  border-radius: 3px;
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border);
  color: var(--rvs-text-muted);
}
.sbg-l1-btn.active .sbg-code {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}
.sbg-txt {
  flex: 1;
}
.sbg-chev {
  font-size: 11px;
  color: var(--rvs-text-muted);
}

/* Level 2: 二级模块（左侧树状导引脊线） */
.sb-l2-rail {
  margin-left: 15px;
  padding-left: 8px;
  border-left: 1.5px solid var(--rvs-border-strong);
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.sb-l2-node {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.sb-l2-row {
  display: flex;
  align-items: center;
  border-radius: 4px;
}
.sb-l2-row:hover {
  background: var(--rvs-bg-sub);
}
.sb-l2-row.active {
  background: var(--rvs-accent-soft);
}

.sb-item {
  flex: 1;
  display: flex;
  align-items: center;
  text-decoration: none;
  color: var(--rvs-text-main);
  font-size: 12.8px;
  font-weight: 500;
  padding: 6px 9px;
  border-left: 2.5px solid transparent;
  border-radius: 4px;
  min-width: 0;
}
.sb-item:hover {
  color: var(--rvs-accent);
}
.sb-item.active {
  border-left-color: var(--rvs-accent);
  color: var(--rvs-accent);
  font-weight: 700;
}

.sb-sub-toggle {
  border: none;
  background: transparent;
  color: var(--rvs-text-muted);
  font-size: 11px;
  padding: 4px 7px;
  cursor: pointer;
}
.sb-sub-toggle:hover {
  color: var(--rvs-accent);
}

/* Level 3: 三级子页面 / 当前流程步骤 */
.sb-l3-rail {
  margin-left: 12px;
  padding-left: 8px;
  border-left: 1px dashed var(--rvs-border-strong);
  display: flex;
  flex-direction: column;
  gap: 1px;
  margin-bottom: 3px;
}

.sb-l3-item {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 4px 7px;
  border-radius: 3px;
  text-decoration: none;
  font-size: 11.8px;
  color: var(--rvs-text-muted);
  transition: background 0.12s, color 0.12s;
}
.sb-l3-item:hover {
  background: var(--rvs-bg-sub);
  color: var(--rvs-accent);
}
.sb-l3-item.active {
  background: var(--rvs-accent-soft);
  color: var(--rvs-accent);
  font-weight: 700;
}
.sbl3-branch {
  width: 6px;
  height: 1px;
  background: var(--rvs-border-strong);
  flex-shrink: 0;
}
.sb-l3-item.active .sbl3-branch {
  background: var(--rvs-accent);
  height: 2px;
}
.sbl3-txt {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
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
