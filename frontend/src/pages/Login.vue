<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { useUserStore } from '../store'

const router = useRouter()
const user = useUserStore()

const isRegister = ref(false)
const username = ref('')
const password = ref('')
const displayName = ref('')
const errorMsg = ref('')
const loading = ref(false)

async function handleSubmit() {
  errorMsg.value = ''
  loading.value = true
  try {
    if (isRegister.value) {
      await user.register(username.value, password.value, displayName.value)
    } else {
      await user.login(username.value, password.value)
    }
    router.push('/dashboard')
  } catch (err: any) {
    errorMsg.value = err.response?.data?.detail || '操作失败，请重试'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <div class="login-card">
      <h2>Lab-Orchestrator</h2>
      <p class="subtitle">嵌入式实时系统时间可预测性与多核计算机体系结构实验平台</p>

      <form @submit.prevent="handleSubmit" class="login-form">
        <div class="form-group">
          <label>用户名</label>
          <input v-model="username" type="text" placeholder="请输入用户名" required />
        </div>

        <div class="form-group">
          <label>密码</label>
          <input v-model="password" type="password" placeholder="请输入密码" required />
        </div>

        <div v-if="isRegister" class="form-group">
          <label>显示名称（选填）</label>
          <input v-model="displayName" type="text" placeholder="如何称呼你" />
        </div>

        <p v-if="errorMsg" class="error-msg">{{ errorMsg }}</p>

        <button type="submit" class="btn-primary" :disabled="loading">
          {{ loading ? '处理中...' : isRegister ? '注册' : '登录' }}
        </button>
      </form>

      <p class="toggle-text">
        {{ isRegister ? '已有账号？' : '没有账号？' }}
        <a href="#" @click.prevent="isRegister = !isRegister">
          {{ isRegister ? '去登录' : '去注册' }}
        </a>
      </p>

      <div class="pitch-entry">
        <router-link to="/manual" class="pitch-link">
          了解平台多核微架构共享存储争用测量、实时任务 WCET 时限分析与使用手册 →
        </router-link>
      </div>
    </div>
  </div>
</template>

<style scoped>
.login-page {
  display: flex;
  justify-content: center;
  align-items: center;
  min-height: 82vh;
  padding: 14px;
}

.login-card {
  background: var(--rvs-bg-panel, #ffffff);
  border: 1px solid var(--rvs-border, #d8e2ef);
  border-top: 3px solid var(--rvs-accent, #0154d0);
  padding: 36px 34px;
  border-radius: var(--rvs-radius, 8px);
  box-shadow: var(--rvs-card-shadow, 0 2px 10px rgba(1, 84, 208, 0.06));
  width: min(400px, 100%);
}

h2 {
  text-align: center;
  margin-bottom: 4px;
  font-size: 22px;
  color: var(--rvs-text-main, #0f1d33);
}

.subtitle {
  text-align: center;
  color: var(--rvs-text-muted, #516278);
  font-size: 13.5px;
  line-height: 1.45;
  margin-bottom: 22px;
}

.login-form {
  display: flex;
  flex-direction: column;
  gap: 15px;
}

.form-group {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.form-group label {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--rvs-text-main, #334354);
}

.form-group input {
  padding: 11px 12px;
  border: 1px solid var(--rvs-border-strong, #b8cae2);
  border-radius: 5px;
  font-size: 16px;
  outline: none;
  background: var(--rvs-bg-panel, #ffffff);
  color: var(--rvs-text-main, #0f1d33);
  transition: border-color 0.15s;
}

.form-group input:focus {
  border-color: var(--rvs-accent-bright, #2079fe);
}

.btn-primary {
  background: var(--rvs-accent, #0154d0);
  color: #fff;
  border: none;
  min-height: 46px;
  padding: 11px;
  border-radius: 5px;
  font-size: 15px;
  font-weight: 700;
  cursor: pointer;
  transition: background 0.15s;
}

.btn-primary:hover {
  background: var(--rvs-accent-hover, #0041a8);
}

@media (max-width: 600px) {
  .login-page {
    min-height: 76vh;
    padding: 8px 4px;
  }
  .login-card {
    padding: 24px 18px;
  }
}

.btn-primary:disabled {
  background: #888;
  cursor: not-allowed;
}

.error-msg {
  color: #e74c3c;
  font-size: 13px;
  text-align: center;
}

.toggle-text {
  text-align: center;
  margin-top: 16px;
  font-size: 14px;
  color: #888;
}

.toggle-text a {
  color: #1a1a2e;
  text-decoration: underline;
}

.pitch-entry {
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px dashed #e2e8f0;
  text-align: center;
}

.pitch-link {
  display: inline-block;
  font-size: 13px;
  font-weight: 600;
  color: #0d47a1;
  background: #eef6ff;
  border: 1px solid #bbdefb;
  padding: 8px 14px;
  border-radius: 8px;
  text-decoration: none;
  line-height: 1.5;
  transition: background 0.15s;
}

.pitch-link:hover {
  background: #dcebfb;
}
</style>
