<script setup lang="ts">
import { useUserStore } from './store'
import { useRouter, useRoute } from 'vue-router'

const user = useUserStore()
const router = useRouter()
const route = useRoute()

function handleLogout() {
  user.logout()
  router.push('/login')
}
</script>

<template>
  <div class="app-container">
    <!-- 顶部实验室仪器控制台导航栏 -->
    <header v-if="user.isLoggedIn" class="navbar">
      <div class="nav-left">
        <div class="brand-block">
          <span class="brand-code">LO</span>
          <div class="brand-text">
            <span class="logo">Lab-Orchestrator</span>
            <span class="logo-sub">MULTICORE CONTENTION TESTBED</span>
          </div>
        </div>
        <nav class="nav-links">
          <router-link to="/dashboard">概览</router-link>
          <router-link to="/boards">硬件节点</router-link>
          <router-link to="/calendar">排期日历</router-link>
          <router-link to="/bookings">时段预约</router-link>
          <router-link
            to="/contention"
            class="contention-link"
            :class="{
              'suppress-active':
                route.path === '/contention' &&
                (route.query.tab === 'batch' || route.query.tab === 'workbook' || route.query.tab === 'cli'),
            }"
          >
            多核争用台
          </router-link>
          <router-link
            :to="{ path: '/contention', query: { tab: 'batch' } }"
            class="batch-nav-link"
            :class="{ 'force-active': route.path === '/contention' && route.query.tab === 'batch' }"
          >
            批量干扰批跑
          </router-link>
          <router-link
            :to="{ path: '/contention', query: { tab: 'workbook' } }"
            class="batch-nav-link"
            :class="{ 'force-active': route.path === '/contention' && route.query.tab === 'workbook' }"
          >
            数据整理库
          </router-link>
          <router-link
            :to="{ path: '/contention', query: { tab: 'cli' } }"
            class="batch-nav-link"
            :class="{ 'force-active': route.path === '/contention' && route.query.tab === 'cli' }"
          >
            Linux CLI
          </router-link>
          <router-link to="/experiments">脚本流水线</router-link>
          <router-link to="/ai-agent">诊断助手</router-link>
          <router-link to="/permissions">权限审计</router-link>
          <router-link v-if="user.isAdmin" to="/admin" class="admin-link">系统管理</router-link>
          <router-link to="/manual">实验规程</router-link>
        </nav>
      </div>
      <div class="nav-right">
        <span class="user-name">USER: {{ user.userInfo?.display_name || user.userInfo?.username }}</span>
        <button class="btn-logout" @click="handleLogout">退出</button>
      </div>
    </header>

    <!-- 未登录浏览实验规程时的顶部栏 -->
    <header v-else-if="route.path === '/manual'" class="navbar">
      <div class="nav-left">
        <div class="brand-block">
          <span class="brand-code">LO</span>
          <div class="brand-text">
            <span class="logo">Lab-Orchestrator</span>
            <span class="logo-sub">MULTICORE INTERFERENCE EXPERIMENT MANUAL</span>
          </div>
        </div>
      </div>
      <div class="nav-right">
        <router-link to="/login" class="guest-login-btn">进入实验控制台</router-link>
      </div>
    </header>

    <!-- 主内容区 -->
    <main class="main-content">
      <router-view />
    </main>
  </div>
</template>

<style>
* {
  margin: 0;
  padding: 0;
  box-sizing: border-box;
}

body {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Microsoft YaHei', sans-serif;
  background: #edf0f4;
  color: #1e293b;
  font-variant-numeric: tabular-nums;
}

.app-container {
  min-height: 100vh;
}

.navbar {
  background: #141c27;
  border-bottom: 2px solid #283548;
  color: #e2e8f0;
  padding: 0 20px;
  min-height: 50px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  position: sticky;
  top: 0;
  z-index: 100;
  overflow-x: auto;
}

.nav-left {
  display: flex;
  align-items: center;
  gap: 18px;
  flex-shrink: 0;
}

.brand-block {
  display: flex;
  align-items: center;
  gap: 9px;
  padding-right: 14px;
  border-right: 1px solid #2d3b4f;
}

.brand-code {
  background: #1e3a5f;
  border: 1px solid #3b669c;
  color: #e0f2fe;
  font-family: 'Consolas', monospace;
  font-size: 12px;
  font-weight: 700;
  padding: 3px 6px;
  border-radius: 2px;
  letter-spacing: 0.5px;
}

.brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.15;
}

.logo {
  font-size: 14.5px;
  font-weight: 700;
  color: #f8fafc;
  letter-spacing: 0.2px;
  white-space: nowrap;
}

.logo-sub {
  font-family: 'Consolas', monospace;
  font-size: 9.5px;
  color: #8b9bb4;
  letter-spacing: 0.7px;
}

.nav-links {
  display: flex;
  gap: 2px;
  flex-shrink: 0;
}

.nav-links a {
  color: #aebcd0;
  text-decoration: none;
  font-size: 12.5px;
  font-weight: 500;
  padding: 15px 11px 13px 11px;
  border-bottom: 2px solid transparent;
  transition: color 0.15s, border-color 0.15s, background 0.15s;
  white-space: nowrap;
}

.nav-links a:hover {
  color: #f1f5f9;
  background: rgba(255, 255, 255, 0.04);
}

.nav-links a.router-link-active:not(.suppress-active):not(.batch-nav-link),
.nav-links a.force-active {
  color: #ffffff;
  font-weight: 600;
  border-bottom-color: #38bdf8;
  background: rgba(56, 189, 248, 0.08);
}

.nav-right {
  display: flex;
  align-items: center;
  gap: 12px;
  white-space: nowrap;
  flex-shrink: 0;
}

.user-name {
  font-family: 'Consolas', monospace;
  font-size: 12px;
  color: #94a3b8;
}

.btn-logout {
  background: #1e293b;
  color: #cbd5e1;
  border: 1px solid #3c4d63;
  padding: 4px 10px;
  border-radius: 3px;
  cursor: pointer;
  font-size: 12px;
}

.btn-logout:hover {
  color: #fff;
  border-color: #64748b;
}

.admin-link {
  color: #fcd34d !important;
}

.contention-link {
  color: #7dd3fc !important;
  font-weight: 600;
}

.batch-nav-link {
  color: #bae6fd !important;
  font-weight: 600;
}

.guest-login-btn {
  background: #1e3a5f;
  border: 1px solid #3b82f6;
  color: #f8fafc;
  text-decoration: none;
  padding: 5px 12px;
  border-radius: 3px;
  font-size: 12.5px;
  font-weight: 600;
}

.main-content {
  max-width: 1420px;
  margin: 0 auto;
  padding: 16px 20px 28px 20px;
}
</style>
