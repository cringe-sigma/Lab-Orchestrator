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
    <!-- 顶部导航栏 -->
    <header v-if="user.isLoggedIn" class="navbar">
      <div class="nav-left">
        <span class="logo">🔬 Lab Orchestrator</span>
        <nav class="nav-links">
          <router-link to="/dashboard">总览</router-link>
          <router-link to="/boards">板子管理</router-link>
          <router-link to="/calendar">📅 日历</router-link>
          <router-link to="/bookings">预约</router-link>
          <router-link to="/contention" class="contention-link">⚡ 多核干扰</router-link>
          <router-link to="/experiments">实验</router-link>
          <router-link to="/ai-agent">AI 助手</router-link>
          <router-link to="/permissions">🔐 权限</router-link>
          <router-link v-if="user.isAdmin" to="/admin" class="admin-link">🛡️ 管理</router-link>
          <router-link to="/manual">📖 产品手册</router-link>
        </nav>
      </div>
      <div class="nav-right">
        <span class="user-name">{{ user.userInfo?.display_name || user.userInfo?.username }}</span>
        <button class="btn-logout" @click="handleLogout">退出</button>
      </div>
    </header>

    <!-- 未登录访客在浏览产品手册时的顶部引导栏 -->
    <header v-else-if="route.path === '/manual'" class="navbar">
      <div class="nav-left">
        <span class="logo">🔬 Lab Orchestrator · 产品特性与使用手册</span>
      </div>
      <div class="nav-right">
        <router-link to="/login" class="guest-login-btn">🚀 登录 / 注册立即使用</router-link>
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
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
  background: #f0f2f5;
  color: #333;
}

.app-container {
  min-height: 100vh;
}

.navbar {
  background: #1a1a2e;
  color: #fff;
  padding: 0 20px;
  min-height: 56px;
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
  gap: 20px;
  flex-shrink: 0;
}

.logo {
  font-size: 17px;
  font-weight: 600;
  white-space: nowrap;
}

.nav-links {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}

.nav-links a {
  color: #ccc;
  text-decoration: none;
  font-size: 13px;
  padding: 5px 9px;
  border-radius: 4px;
  transition: all 0.2s;
  white-space: nowrap;
}

.nav-links a:hover,
.nav-links a.router-link-active {
  color: #fff;
  background: rgba(255, 255, 255, 0.1);
}

.nav-right {
  display: flex;
  align-items: center;
  gap: 12px;
  white-space: nowrap;
  flex-shrink: 0;
}

.user-name {
  font-size: 14px;
  color: #ccc;
}

.btn-logout {
  background: transparent;
  color: #ccc;
  border: 1px solid #555;
  padding: 4px 12px;
  border-radius: 4px;
  cursor: pointer;
  font-size: 13px;
}

.btn-logout:hover {
  color: #fff;
  border-color: #fff;
}

.admin-link {
  color: #e67e22 !important;
}

.contention-link {
  color: #6ee7b7 !important;
  font-weight: 600;
}

.guest-login-btn {
  background: #10b981;
  color: #022c22;
  text-decoration: none;
  padding: 6px 14px;
  border-radius: 6px;
  font-size: 13px;
  font-weight: 700;
}

.main-content {
  max-width: 1200px;
  margin: 0 auto;
  padding: 24px;
}
</style>
