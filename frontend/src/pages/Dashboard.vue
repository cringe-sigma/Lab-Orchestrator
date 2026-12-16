<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { boardApi, experimentApi, bookingApi, type BoardData } from '../api/client'
import { useUserStore } from '../store'

const user = useUserStore()
const boards = ref<BoardData[]>([])
const expCount = ref(0)
const runningExpCount = ref(0)
const activeBookingCount = ref(0)
const loading = ref(true)
const loadError = ref('')

const onlineBoards = computed(() =>
  boards.value.filter((b) => b.status === 'online' || b.status === 'busy'),
)
const lockedCount = computed(() => boards.value.filter((b) => !!b.locked_by).length)

async function fetchOverview() {
  loading.value = true
  loadError.value = ''
  try {
    const [bRes, eRes, bkRes] = await Promise.all([
      boardApi.list(),
      experimentApi.list(true),
      bookingApi.list(),
    ])
    boards.value = bRes.data
    expCount.value = eRes.data.length
    runningExpCount.value = eRes.data.filter((e) => e.status === 'running').length
    activeBookingCount.value = bkRes.data.filter(
      (bk) => bk.status === 'active' || bk.status === 'pending',
    ).length
  } catch (err: any) {
    loadError.value = `加载总览数据失败：${err.response?.data?.detail || err.message}`
  } finally {
    loading.value = false
  }
}

onMounted(fetchOverview)
</script>

<template>
  <div class="dashboard">
    <div class="dash-head">
      <div>
        <h2>🔬 实验室总览工作台</h2>
        <p class="welcome">欢迎回来，{{ user.userInfo?.display_name || user.userInfo?.username }}</p>
      </div>
      <button class="btn-refresh" @click="fetchOverview" :disabled="loading">🔄 刷新态势</button>
    </div>

    <div v-if="loadError" class="err-banner">❌ {{ loadError }}</div>

    <div v-if="loading" class="loading">加载中...</div>

    <template v-else>
      <div class="stats-grid">
        <div class="stat-card">
          <div class="stat-number">{{ boards.length }}</div>
          <div class="stat-label">已纳管开发板</div>
        </div>
        <div class="stat-card online">
          <div class="stat-number">{{ onlineBoards.length }}</div>
          <div class="stat-label">
            在线可用{{ lockedCount > 0 ? `（${lockedCount} 台独占中）` : '' }}
          </div>
        </div>
        <div class="stat-card">
          <div class="stat-number">{{ expCount }}</div>
          <div class="stat-label">
            实验记录{{ runningExpCount > 0 ? `（${runningExpCount} 项运行中）` : '' }}
          </div>
        </div>
        <div class="stat-card">
          <div class="stat-number">{{ activeBookingCount }}</div>
          <div class="stat-label">进行中 / 待开始预约</div>
        </div>
      </div>

      <!-- 在线板卡一键直达操作区 -->
      <div class="live-boards-sec">
        <h3>⚡ 在线开发板快速连板</h3>
        <div v-if="onlineBoards.length === 0" class="empty-live">
          当前暂无在线板卡，请前往 <router-link to="/boards">板子管理</router-link> 同步 SSH 配置或排查连接原因。
        </div>
        <div v-else class="live-grid">
          <div v-for="b in onlineBoards" :key="b.id" class="live-card">
            <div class="lc-top">
              <div>
                <strong>{{ b.name }}</strong>
                <span class="lc-host">{{ b.username ? b.username + '@' : '' }}{{ b.host || b.serial_port }}</span>
              </div>
              <span class="lc-badge" :class="b.status">
                {{ b.locked_by ? `🔒 ${b.locked_by_name || '独占中'}` : '🟢 空闲就绪' }}
              </span>
            </div>
            <div class="lc-tele" v-if="b.hw_info">
              <span v-if="b.hw_info.model">{{ b.hw_info.model }}</span>
              <span v-if="b.hw_info.temp_c !== undefined">🌡️ {{ b.hw_info.temp_c }}°C</span>
              <span v-if="b.hw_info.governor">⚡ {{ b.hw_info.governor }}</span>
              <span v-if="b.hw_info.llc_kb">LLC {{ b.hw_info.llc_kb }} KiB</span>
            </div>
            <div class="lc-actions">
              <router-link
                v-if="b.conn_type === 'ssh'"
                :to="'/ssh-terminal/' + b.id"
                class="btn-go primary"
              >
                💻 打开 SSH 终端
              </router-link>
              <router-link
                v-else-if="b.conn_type === 'serial'"
                :to="'/terminal/' + b.id"
                class="btn-go primary"
              >
                🖥️ 打开串口终端
              </router-link>
              <router-link to="/contention" class="btn-go accent">⚡ 多核干扰测量</router-link>
              <router-link to="/experiments" class="btn-go">🧪 通用实验</router-link>
              <router-link to="/ai-agent" class="btn-go">🤖 AI 助手诊断</router-link>
            </div>
          </div>
        </div>
      </div>

      <div class="quick-links">
        <h3>功能导航</h3>
        <div class="links-grid">
          <router-link to="/contention" class="quick-card">⚡ 多核干扰编排与可视化</router-link>
          <router-link to="/boards" class="quick-card">📟 板子自动维护中心</router-link>
          <router-link to="/calendar" class="quick-card">📅 预约排期日历</router-link>
          <router-link to="/manual" class="quick-card">📖 产品特性与使用手册</router-link>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.dash-head { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 18px; }
h2 { margin-bottom: 4px; }
.welcome { color: #718096; font-size: 14px; }
.btn-refresh { background: #fff; border: 1px solid #d0d7de; padding: 6px 14px; border-radius: 6px; font-size: 13px; cursor: pointer; }
.err-banner { background: #fdecea; color: #b71c1c; border: 1px solid #f5c6cb; padding: 10px 14px; border-radius: 8px; font-size: 13px; margin-bottom: 16px; }
.loading { text-align: center; padding: 40px; color: #888; }

.stats-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; margin-bottom: 28px; }
.stat-card { background: #fff; padding: 22px 16px; border-radius: 10px; text-align: center; box-shadow: 0 1px 4px rgba(0, 0, 0, 0.06); }
.stat-card.online .stat-number { color: #27ae60; }
.stat-number { font-size: 30px; font-weight: 700; color: #1a1a2e; }
.stat-label { font-size: 13px; color: #666; margin-top: 4px; }

.live-boards-sec { margin-bottom: 28px; }
.live-boards-sec h3, .quick-links h3 { margin-bottom: 12px; font-size: 16px; color: #1a1a2e; }
.empty-live { background: #fff; padding: 20px; border-radius: 10px; font-size: 13px; color: #666; }
.live-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 14px; }
.live-card { background: #fff; border: 1px solid #e6ebf2; border-radius: 10px; padding: 16px 18px; box-shadow: 0 1px 4px rgba(0, 0, 0, 0.05); display: flex; flex-direction: column; gap: 10px; }
.lc-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.lc-host { margin-left: 8px; font-family: 'Consolas', monospace; font-size: 12px; color: #666; }
.lc-badge { font-size: 12px; padding: 2px 9px; border-radius: 10px; font-weight: 600; background: #d4edda; color: #155724; }
.lc-badge.busy { background: #fff3cd; color: #856404; }
.lc-tele { display: flex; flex-wrap: wrap; gap: 10px; font-size: 12px; color: #4a5568; background: #f8fafd; padding: 7px 10px; border-radius: 6px; }
.lc-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.btn-go { text-decoration: none; font-size: 12px; padding: 6px 12px; border-radius: 6px; border: 1px solid #d0d7de; color: #2d3748; background: #fff; font-weight: 500; }
.btn-go.primary { background: #1a1a2e; color: #fff; border-color: #1a1a2e; font-weight: 600; }
.btn-go.accent { background: #ecfdf5; color: #065f46; border-color: #6ee7b7; font-weight: 700; }

.links-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; }
.quick-card { background: #fff; padding: 20px; border-radius: 10px; text-align: center; text-decoration: none; color: #333; font-size: 14px; font-weight: 600; box-shadow: 0 1px 4px rgba(0, 0, 0, 0.06); transition: transform 0.2s, box-shadow 0.2s; }
.quick-card:hover { transform: translateY(-2px); box-shadow: 0 4px 12px rgba(0, 0, 0, 0.1); }

@media (max-width: 900px) {
  .stats-grid, .links-grid { grid-template-columns: repeat(2, 1fr); }
  .live-grid { grid-template-columns: 1fr; }
}
</style>
