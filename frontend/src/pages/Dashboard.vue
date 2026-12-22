<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import {
  boardApi,
  bookingApi,
  contentionApi,
  type BoardData,
} from '../api/client'

const boards = ref<BoardData[]>([])
const contentionCount = ref(0)
const batchCount = ref(0)
const tuneCount = ref(0)
const activeBookingCount = ref(0)
const loading = ref(true)
const loadError = ref('')

const onlineBoards = computed(() =>
  boards.value.filter((b) => b.status === 'online' || b.status === 'busy'),
)
const lockedCount = computed(() => boards.value.filter((b) => !!b.locked_by).length)
const totalRuns = computed(() => contentionCount.value + batchCount.value + tuneCount.value)

const visualEntryCards = [
  {
    key: 'schemes',
    title: '干扰方案中心',
    tag: '推荐起点',
    desc: '看硬件争用示例图挑方案，一键下发实板配对计时',
    to: '/contention',
  },
  {
    key: 'batch',
    title: '批量干扰测试',
    tag: '多程序×多方案',
    desc: '勾选多款被测程序与干扰队列自动依次运行对比',
    to: { path: '/contention', query: { tab: 'batch' } },
  },
  {
    key: 'autotune',
    title: '最坏干扰搜索',
    tag: '自动寻优+程序库',
    desc: '自动搜索最大减速干扰参数，并管理 C 测试程序库',
    to: { path: '/contention', query: { tab: 'autotune' } },
  },
  {
    key: 'analytics',
    title: '耗时分布与 WCET',
    tag: '时限与 PMU',
    desc: '查看执行时间分布曲线、最坏耗时与硬件性能计数',
    to: { path: '/contention', query: { tab: 'analytics' } },
  },
]

async function fetchOverview() {
  loading.value = true
  loadError.value = ''
  try {
    const [bRes, bkRes, cRes, batRes, tRes] = await Promise.all([
      boardApi.list(),
      bookingApi.list(),
      contentionApi.listRuns().catch(() => ({ data: [] })),
      contentionApi.listBatchJobs().catch(() => ({ data: [] })),
      contentionApi.listAutoTuneJobs().catch(() => ({ data: [] })),
    ])
    boards.value = bRes.data
    contentionCount.value = cRes.data.length
    batchCount.value = batRes.data.length
    tuneCount.value = tRes.data.length
    activeBookingCount.value = bkRes.data.filter(
      (bk) => bk.status === 'active' || bk.status === 'pending',
    ).length
  } catch (err: any) {
    loadError.value = `读取节点状态失败：${err.response?.data?.detail || err.message}`
  } finally {
    loading.value = false
  }
}

onMounted(fetchOverview)
</script>

<template>
  <div class="duo-dash-shell">
    <!-- 中心化欢迎主横幅 -->
    <section class="duo-dash-hero">
      <div class="ddh-text">
        <span class="ddh-pill">
          <i class="dot" :class="{ ok: onlineBoards.length > 0 }"></i>
          在线板卡 {{ onlineBoards.length }} / {{ boards.length }} 台 · 累计实测 {{ totalRuns }} 组 · 预约 {{ activeBookingCount }} 项
        </span>
        <h1>今天想开展哪项多核干扰实验？</h1>
        <p>直接在中心看图挑选干扰方案即可实板开跑；需要换被测程序、逐核微调或批量测试可随时按需跳转</p>
      </div>
      <div class="ddh-actions">
        <router-link to="/contention" class="ddh-cta-btn">看图挑方案 · 开始测试 →</router-link>
        <button type="button" class="ddh-ghost-btn" :disabled="loading" @click="fetchOverview">
          {{ loading ? '刷新中...' : '↻ 刷新板卡' }}
        </button>
      </div>
    </section>

    <div v-if="loadError" class="err-strip">{{ loadError }}</div>

    <!-- 中心四张带示例图的简洁跳转卡片 -->
    <section class="duo-entry-grid">
      <router-link
        v-for="card in visualEntryCards"
        :key="card.key"
        :to="card.to"
        class="duo-entry-card"
        :class="{ primary: card.key === 'schemes' }"
      >
        <div class="dec-art">
          <!-- 1) 干扰方案中心示意图 -->
          <svg v-if="card.key === 'schemes'" viewBox="0 0 220 96" class="dec-svg">
            <rect x="12" y="10" width="44" height="24" rx="5" fill="#dcefe7" stroke="#1f6f54" stroke-width="1.6" />
            <text x="34" y="25" text-anchor="middle" font-size="9.5" font-weight="800" fill="#16523d">★C0 被测</text>
            <rect x="64" y="10" width="44" height="24" rx="5" fill="#f7e8e4" stroke="#b8533c" stroke-width="1.4" />
            <text x="86" y="25" text-anchor="middle" font-size="9" font-weight="700" fill="#983b28">C1 缓存</text>
            <rect x="116" y="10" width="44" height="24" rx="5" fill="#faefd9" stroke="#b97a22" stroke-width="1.4" />
            <text x="138" y="25" text-anchor="middle" font-size="9" font-weight="700" fill="#8e5a10">C2 跨行</text>
            <rect x="168" y="10" width="40" height="24" rx="5" fill="#ece8f8" stroke="#6852a3" stroke-width="1.4" />
            <text x="188" y="25" text-anchor="middle" font-size="9" font-weight="700" fill="#513c88">C3 TLB</text>
            <path d="M34 34 V56 M86 34 V56 M138 34 V56 M188 34 V56" stroke="#7d9489" stroke-width="1.6" stroke-dasharray="3 2" />
            <rect x="18" y="56" width="184" height="28" rx="7" fill="#eaf3ee" stroke="#2c7a5f" stroke-width="1.6" />
            <text x="110" y="74" text-anchor="middle" font-size="10" font-weight="800" fill="#1c5843">共享 LLC · 总线 · DRAM 争用</text>
          </svg>

          <!-- 2) 批量干扰测试示意图 -->
          <svg v-else-if="card.key === 'batch'" viewBox="0 0 220 96" class="dec-svg">
            <g v-for="r in [0, 1, 2]" :key="'br' + r">
              <g v-for="c in [0, 1, 2, 3]" :key="'bc' + c">
                <rect
                  :x="24 + c * 44"
                  :y="12 + r * 25"
                  width="36"
                  height="19"
                  rx="4"
                  :fill="r === 1 && c === 2 ? '#eab5a8' : (r + c) % 2 === 0 ? '#dcefe7' : '#edf3f0'"
                  :stroke="r === 1 && c === 2 ? '#b8533c' : '#8fb3a2'"
                  stroke-width="1.3"
                />
              </g>
            </g>
            <text x="130" y="50" text-anchor="middle" font-size="8.8" font-weight="800" fill="#7f2b1a">2.4×</text>
          </svg>

          <!-- 3) 最坏干扰搜索示意图 -->
          <svg v-else-if="card.key === 'autotune'" viewBox="0 0 220 96" class="dec-svg">
            <line x1="22" y1="78" x2="198" y2="78" stroke="#9eb3a8" stroke-width="1.4" />
            <line x1="22" y1="16" x2="22" y2="78" stroke="#9eb3a8" stroke-width="1.4" />
            <path d="M 28 70 Q 66 64, 96 44 T 156 26 L 190 22" fill="none" stroke="#1f6f54" stroke-width="2.4" />
            <circle cx="96" cy="44" r="3.5" fill="#1f6f54" />
            <circle cx="156" cy="26" r="4" fill="#b8533c" />
            <circle cx="190" cy="22" r="5" fill="#b8533c" stroke="#ffffff" stroke-width="1.5" />
            <text x="164" y="16" font-size="9" font-weight="800" fill="#983b28">★最坏点</text>
          </svg>

          <!-- 4) 耗时分布与 WCET 示意图 -->
          <svg v-else viewBox="0 0 220 96" class="dec-svg">
            <line x1="18" y1="78" x2="202" y2="78" stroke="#9eb3a8" stroke-width="1.4" />
            <path d="M 26 78 Q 48 24, 70 78" fill="rgba(31,111,84,0.22)" stroke="#1f6f54" stroke-width="2" />
            <path d="M 88 78 Q 126 18, 174 78" fill="rgba(184,83,60,0.20)" stroke="#b8533c" stroke-width="2" />
            <line x1="178" y1="16" x2="178" y2="78" stroke="#b8533c" stroke-width="1.6" stroke-dasharray="3 2" />
            <text x="50" y="22" text-anchor="middle" font-size="8.8" font-weight="700" fill="#1f6f54">Solo</text>
            <text x="176" y="14" text-anchor="end" font-size="8.8" font-weight="800" fill="#983b28">WCET</text>
          </svg>
        </div>

        <div class="dec-body">
          <div class="dec-title-row">
            <h3>{{ card.title }}</h3>
            <span class="dec-tag">{{ card.tag }}</span>
          </div>
          <p>{{ card.desc }}</p>
        </div>
      </router-link>
    </section>

    <!-- 接入开发板简洁列表（悬停查看完整微架构与占用信息） -->
    <section class="duo-board-section">
      <div class="dbs-head">
        <h2>已接入开发板 ({{ boards.length }})</h2>
        <div class="dbs-links">
          <span v-if="lockedCount > 0" class="dbs-lock-tip">{{ lockedCount }} 台排他锁定中</span>
          <router-link to="/bookings" class="sec-link">预约日历</router-link>
          <span>·</span>
          <router-link to="/boards" class="sec-link">开发板管理 →</router-link>
        </div>
      </div>

      <div v-if="loading" class="empty-box">正在读取开发板状态...</div>
      <div v-else-if="boards.length === 0" class="empty-box">
        暂未接入开发板，请前往 <router-link to="/boards">开发板管理</router-link> 自动搜索或添加 SSH 开发板。
      </div>
      <div v-else class="duo-board-list">
        <div
          v-for="b in boards"
          :key="b.id"
          class="duo-board-row"
          :class="b.status"
          :title="`${b.hw_info?.model || b.name}\n连接: ${b.conn_type.toUpperCase()} ${b.host || b.serial_port || ''}\n核心: ${b.hw_info?.cpu_cores || 4} 核 · LLC ${b.hw_info?.llc_kb || 1024} KiB · ${b.hw_info?.governor || 'performance'}`"
        >
          <div class="dbr-main">
            <span class="status-dot" :class="b.status"></span>
            <strong>{{ b.name }}</strong>
            <span class="dbr-chip">{{ b.hw_info?.cpu_cores || 4 }}核 · LLC {{ b.hw_info?.llc_kb || 1024 }}K</span>
            <span v-if="b.hw_info?.temp_c !== undefined" class="dbr-chip">{{ b.hw_info.temp_c }}°C</span>
            <span class="status-pill" :class="{ online: b.status === 'online', locked: !!b.locked_by }">
              {{ b.locked_by ? `${b.locked_by_name || '成员'}占用` : b.status === 'online' ? '在线就绪' : '离线' }}
            </span>
          </div>
          <div class="dbr-acts">
            <router-link to="/contention" class="btn-card primary">去挑方案测试</router-link>
            <router-link v-if="b.conn_type === 'ssh'" :to="'/ssh-terminal/' + b.id" class="btn-card">
              SSH 终端
            </router-link>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.duo-dash-shell {
  max-width: 1020px;
  margin: 0 auto;
  padding: 8px 6px 28px;
  display: flex;
  flex-direction: column;
  gap: 22px;
}

.duo-dash-hero {
  background: var(--rvs-bg-panel, #ffffff);
  border: 1.5px solid var(--rvs-border, #d6e1db);
  border-radius: 16px;
  padding: 22px 26px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 20px;
  flex-wrap: wrap;
}
.ddh-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  background: var(--rvs-bg-sub, #eff5f1);
  border: 1px solid var(--rvs-border, #d6e1db);
  padding: 4px 12px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  color: var(--rvs-text-muted, #556b60);
  margin-bottom: 10px;
}
.ddh-pill .dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #94a3b8;
}
.ddh-pill .dot.ok {
  background: var(--rvs-ok, #1e7f5c);
}
.ddh-text h1 {
  font-size: 22px;
  font-weight: 800;
  color: var(--rvs-text-main, #162820);
  margin: 0 0 6px;
}
.ddh-text p {
  font-size: 13.5px;
  color: var(--rvs-text-muted, #586e63);
  margin: 0;
}
.ddh-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
.ddh-cta-btn {
  background: var(--rvs-accent, #1f6f54);
  color: #ffffff;
  text-decoration: none;
  font-size: 14px;
  font-weight: 800;
  padding: 11px 20px;
  border-radius: 12px;
  box-shadow: 0 3px 0 rgba(18, 68, 51, 0.42);
  transition: transform 0.1s ease, background 0.14s ease;
  white-space: nowrap;
}
.ddh-cta-btn:hover {
  background: var(--rvs-accent-hover, #185a43);
  transform: translateY(-1px);
}
.ddh-ghost-btn {
  background: var(--rvs-bg-sub, #eff5f1);
  border: 1px solid var(--rvs-border-strong, #c5d4cc);
  color: var(--rvs-text-main, #1c3027);
  padding: 10px 14px;
  border-radius: 12px;
  font-size: 12.8px;
  font-weight: 700;
  cursor: pointer;
}
.ddh-ghost-btn:hover:not(:disabled) {
  border-color: var(--rvs-accent, #1f6f54);
  color: var(--rvs-accent, #1f6f54);
}

.err-strip {
  background: var(--rvs-danger-bg);
  border: 1px solid var(--rvs-danger);
  color: var(--rvs-danger);
  padding: 10px 14px;
  border-radius: 10px;
  font-size: 13px;
}

.duo-entry-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
@media (max-width: 760px) {
  .duo-entry-grid {
    grid-template-columns: 1fr;
  }
}
.duo-entry-card {
  background: var(--rvs-bg-panel, #ffffff);
  border: 2px solid var(--rvs-border, #d6e1db);
  border-bottom-width: 4px;
  border-radius: 16px;
  padding: 16px 18px;
  text-decoration: none;
  display: flex;
  flex-direction: column;
  gap: 12px;
  transition: transform 0.12s ease, border-color 0.14s ease, background 0.14s ease;
}
.duo-entry-card.primary {
  border-color: var(--rvs-accent, #1f6f54);
}
.duo-entry-card:hover {
  transform: translateY(-2px);
  border-color: var(--rvs-accent, #1f6f54);
  background: var(--rvs-accent-soft, #eef6f2);
}
.dec-art {
  background: var(--rvs-bg-sub, #f4f8f5);
  border: 1px solid var(--rvs-border, #dce6e0);
  border-radius: 12px;
  padding: 8px 10px;
  display: flex;
  justify-content: center;
  align-items: center;
}
.dec-svg {
  width: 100%;
  max-width: 250px;
  height: 92px;
  display: block;
}
.dec-title-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}
.dec-title-row h3 {
  font-size: 16px;
  font-weight: 800;
  color: var(--rvs-text-main, #162820);
  margin: 0;
}
.dec-tag {
  font-size: 11.2px;
  font-weight: 700;
  background: var(--rvs-accent-soft, #e5f2ec);
  color: var(--rvs-accent, #1f6f54);
  padding: 2px 9px;
  border-radius: 999px;
}
.dec-body p {
  font-size: 12.8px;
  color: var(--rvs-text-muted, #5a7065);
  margin: 5px 0 0;
  line-height: 1.45;
}

.duo-board-section {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.dbs-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.dbs-head h2 {
  font-size: 15px;
  font-weight: 800;
  color: var(--rvs-text-main, #162820);
  margin: 0;
}
.dbs-links {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  color: var(--rvs-text-muted);
}
.dbs-lock-tip {
  background: var(--rvs-warn-bg);
  color: var(--rvs-warn);
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 700;
}
.sec-link {
  color: var(--rvs-accent, #1f6f54);
  font-weight: 700;
  text-decoration: none;
}
.sec-link:hover {
  text-decoration: underline;
}

.duo-board-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.duo-board-row {
  background: var(--rvs-bg-panel, #ffffff);
  border: 1.5px solid var(--rvs-border, #d6e1db);
  border-radius: 12px;
  padding: 12px 16px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.duo-board-row.offline {
  opacity: 0.76;
}
.dbr-main {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.dbr-main strong {
  font-size: 14.5px;
  color: var(--rvs-text-main, #162820);
}
.dbr-chip {
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 12px;
  color: var(--rvs-text-muted, #586e63);
  background: var(--rvs-bg-sub, #eff5f1);
  padding: 2px 9px;
  border-radius: 999px;
}
.status-dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: #94a3b8;
}
.status-dot.online {
  background: var(--rvs-ok, #1e7f5c);
}
.status-dot.busy {
  background: #d97706;
}
.status-pill {
  font-size: 11.5px;
  font-weight: 700;
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--rvs-bg-sub);
  color: var(--rvs-text-muted);
}
.status-pill.online {
  background: var(--rvs-ok-bg);
  color: var(--rvs-ok);
}
.status-pill.locked {
  background: var(--rvs-warn-bg);
  color: var(--rvs-warn);
}
.dbr-acts {
  display: flex;
  gap: 8px;
}
.btn-card {
  background: var(--rvs-bg-sub, #eff5f1);
  border: 1px solid var(--rvs-border-strong, #c5d4cc);
  color: var(--rvs-text-main, #1c3027);
  padding: 6px 13px;
  border-radius: 999px;
  font-size: 12.2px;
  font-weight: 700;
  text-decoration: none;
}
.btn-card:hover {
  border-color: var(--rvs-accent);
  color: var(--rvs-accent);
}
.btn-card.primary {
  background: var(--rvs-accent, #1f6f54);
  border-color: var(--rvs-accent, #1f6f54);
  color: #ffffff;
}
.btn-card.primary:hover {
  background: var(--rvs-accent-hover, #185a43);
  color: #ffffff;
}
.empty-box {
  background: var(--rvs-bg-panel);
  border: 1px dashed var(--rvs-border-strong);
  padding: 24px;
  text-align: center;
  color: var(--rvs-text-muted);
  font-size: 13px;
  border-radius: 12px;
}
</style>
