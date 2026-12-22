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

const quickModules = [
  {
    title: '逐核存储层次争用实测',
    desc: '按 L1/LLC/TLB/AXI总线/DRAM行缓冲配置各核原语，实测实时任务 WCET 与净阻塞 ΔT',
    to: '/contention',
  },
  {
    title: '微架构参数矩阵扫描',
    desc: '多基准任务 × 步长/工作集/占空比/核数梯度批跑，量化体系结构响应与时限余量',
    to: { path: '/contention', query: { tab: 'batch' } },
  },
  {
    title: '多通道异构争用调参',
    desc: '针对嵌入式 C 基准库自动搜索跨微架构通道最坏实时减速包络套件',
    to: { path: '/contention', query: { tab: 'autotune' } },
  },
  {
    title: 'WCET 时序分布与 PMU 归因',
    desc: '联合检验 ETP/ECDF 累积分布、实时截止时限余量 (Slack)、多核泳道与 PMU 硬件事件',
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
  <div class="dash-root">
    <!-- 顶部简洁标题与主操作 -->
    <header class="dash-header">
      <div>
        <h1>嵌入式实时性与多核体系结构实验总控台</h1>
        <p class="dash-subtitle">管理 ARM 多核开发板锁频/绑核环境，开展片上共享存储层次（LLC / TLB / 总线 / DRAM 行缓冲）争用测量与实时任务 WCET 时限分析</p>
      </div>
      <div class="dash-header-actions">
        <button type="button" class="btn-ghost" :disabled="loading" @click="fetchOverview">
          {{ loading ? '刷新中...' : '刷新状态' }}
        </button>
        <router-link to="/contention" class="btn-primary">开始争用实验 →</router-link>
      </div>
    </header>

    <div v-if="loadError" class="err-strip">{{ loadError }}</div>

    <!-- 四格清爽大字号状态概览（鼠标悬停展示分项明细） -->
    <section class="stat-cards">
      <div class="stat-card rvs-tip-host">
        <span class="stat-label">在线开发板 <span class="rvs-info-dot">悬停详情</span></span>
        <div class="stat-value">
          <strong class="ok">{{ onlineBoards.length }}</strong>
          <small>/ {{ boards.length }} 台</small>
        </div>
        <div class="rvs-tip-pop">
          <strong>节点连通性概览</strong>
          <div class="rvs-tip-row"><span>已登记节点总数</span><span>{{ boards.length }} 台</span></div>
          <div class="rvs-tip-row"><span>在线就绪节点</span><span>{{ onlineBoards.length }} 台</span></div>
          <div class="rvs-tip-row"><span>离线或未响应</span><span>{{ Math.max(0, boards.length - onlineBoards.length) }} 台</span></div>
        </div>
      </div>

      <div class="stat-card rvs-tip-host">
        <span class="stat-label">当前排他占用</span>
        <div class="stat-value">
          <strong>{{ lockedCount }}</strong>
          <small>台锁定中</small>
        </div>
        <div class="rvs-tip-pop">
          <strong>排他静默保护机制</strong>
          <div>锁定期间自动暂停后台 SSH 周期巡检，避免外部进程干扰微秒级配对计时。</div>
        </div>
      </div>

      <div class="stat-card rvs-tip-host">
        <span class="stat-label">累计争用实验 <span class="rvs-info-dot">分项</span></span>
        <div class="stat-value">
          <strong>{{ totalRuns }}</strong>
          <small>组记录</small>
        </div>
        <div class="rvs-tip-pop">
          <strong>历史实验归档构成</strong>
          <div class="rvs-tip-row"><span>逐核单次精测</span><span>{{ contentionCount }} 组</span></div>
          <div class="rvs-tip-row"><span>批量矩阵批跑</span><span>{{ batchCount }} 批</span></div>
          <div class="rvs-tip-row"><span>自动调参套件</span><span>{{ tuneCount }} 项</span></div>
        </div>
      </div>

      <div class="stat-card rvs-tip-host">
        <span class="stat-label">活跃时段预约</span>
        <div class="stat-value">
          <strong>{{ activeBookingCount }}</strong>
          <small>项排期</small>
        </div>
        <div class="rvs-tip-pop align-right">
          <strong>多人防冲突预约</strong>
          <div>团队成员可提前预约板卡独占测量窗口，避免多核争用实验互相干扰。</div>
        </div>
      </div>
    </section>

    <!-- 当前接入开发板（高留白清爽卡片，悬停显示完整硬件与系统参数） -->
    <section class="dash-section">
      <div class="sec-head">
        <h2>接入开发板</h2>
        <router-link to="/boards" class="sec-link">设备维护与 SSH 同步 →</router-link>
      </div>

      <div v-if="loading" class="empty-box">正在读取开发板状态...</div>
      <div v-else-if="boards.length === 0" class="empty-box">
        暂未接入开发板，请前往 <router-link to="/boards">开发板管理</router-link> 同步 SSH 配置。
      </div>
      <div v-else class="board-grid">
        <div v-for="b in boards" :key="b.id" class="board-card" :class="b.status">
          <div class="bc-top">
            <div class="bc-title rvs-tip-host">
              <span class="status-dot" :class="b.status"></span>
              <h3>{{ b.name }}</h3>
              <span class="bc-host">{{ b.username ? `${b.username}@` : '' }}{{ b.host || b.serial_port }}</span>
              <span class="rvs-info-dot">硬件详情</span>
              <div class="rvs-tip-pop">
                <strong>{{ b.hw_info?.model || b.name }}</strong>
                <div class="rvs-tip-row"><span>连接方式</span><span>{{ b.conn_type.toUpperCase() }} (端口 {{ b.port || 22 }})</span></div>
                <div class="rvs-tip-row"><span>拓扑核数</span><span>{{ b.hw_info?.cpu_cores || 4 }} 核 (1 受测 + {{ Math.max(1, (b.hw_info?.cpu_cores || 4) - 1) }} 干扰)</span></div>
                <div class="rvs-tip-row"><span>共享末级缓存</span><span>{{ b.hw_info?.llc_kb || 1024 }} KiB</span></div>
                <div class="rvs-tip-row"><span>系统负载 LoadAvg</span><span>{{ b.hw_info?.load_avg || '0.00' }}</span></div>
              </div>
            </div>
            <span class="status-pill" :class="{ online: b.status === 'online', locked: !!b.locked_by }">
              {{
                b.locked_by
                  ? `${b.locked_by_name || '成员'}占用中`
                  : b.status === 'online'
                    ? '在线空闲'
                    : '离线'
              }}
            </span>
          </div>

          <div class="bc-metrics">
            <div class="bcm-item">
              <span>处理器</span>
              <strong>{{ b.hw_info?.cpu_cores || 4 }} 核 ({{ b.hw_info?.arch || 'ARM64' }})</strong>
            </div>
            <div class="bcm-item">
              <span>共享 LLC</span>
              <strong>{{ b.hw_info?.llc_kb || 1024 }} KiB</strong>
            </div>
            <div class="bcm-item">
              <span>调频策略</span>
              <strong :class="{ ok: b.hw_info?.governor === 'performance' }">
                {{ b.hw_info?.governor || '—' }}
              </strong>
            </div>
            <div class="bcm-item">
              <span>核心温度</span>
              <strong :class="{ warn: (b.hw_info?.temp_c || 0) >= 65 }">
                {{ b.hw_info?.temp_c !== undefined ? `${b.hw_info.temp_c} °C` : '—' }}
              </strong>
            </div>
          </div>

          <div class="bc-actions">
            <router-link to="/contention" class="btn-card primary">进入争用实验</router-link>
            <router-link
              v-if="b.conn_type === 'ssh'"
              :to="'/ssh-terminal/' + b.id"
              class="btn-card"
            >
              SSH 终端
            </router-link>
            <router-link
              v-else-if="b.conn_type === 'serial'"
              :to="'/terminal/' + b.id"
              class="btn-card"
            >
              串口终端
            </router-link>
            <router-link :to="{ path: '/contention', query: { tab: 'batch' } }" class="btn-card">
              批量批跑
            </router-link>
          </div>
        </div>
      </div>
    </section>

    <!-- 四个清晰宽敞的常用实验入口 -->
    <section class="dash-section">
      <div class="sec-head">
        <h2>快速入口</h2>
        <router-link to="/manual" class="sec-link">查看图文使用手册 →</router-link>
      </div>

      <div class="quick-grid">
        <router-link v-for="qm in quickModules" :key="qm.title" :to="qm.to" class="quick-card">
          <div class="qc-top">
            <h3>{{ qm.title }}</h3>
            <span class="qc-arrow">→</span>
          </div>
          <p>{{ qm.desc }}</p>
        </router-link>
      </div>
    </section>
  </div>
</template>

<style scoped>
.dash-root {
  display: flex;
  flex-direction: column;
  gap: 22px;
  max-width: 1280px;
}

.dash-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
  padding-bottom: 4px;
}
.dash-header h1 {
  font-size: 21px;
  font-weight: 700;
  color: var(--rvs-text-main);
  letter-spacing: -0.2px;
}
.dash-subtitle {
  font-size: 13.5px;
  color: var(--rvs-text-muted);
  margin-top: 4px;
}
.dash-header-actions {
  display: flex;
  gap: 10px;
  align-items: center;
}

.btn-primary {
  background: var(--rvs-accent);
  color: #ffffff;
  border: 1px solid var(--rvs-accent);
  padding: 8px 16px;
  border-radius: var(--rvs-radius, 6px);
  font-size: 13.5px;
  font-weight: 600;
  text-decoration: none;
  cursor: pointer;
}
.btn-primary:hover {
  background: var(--rvs-accent-hover);
  border-color: var(--rvs-accent-hover);
}
.btn-ghost {
  background: var(--rvs-bg-panel);
  color: var(--rvs-text-main);
  border: 1px solid var(--rvs-border-strong);
  padding: 8px 14px;
  border-radius: var(--rvs-radius, 6px);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}
.btn-ghost:hover:not(:disabled) {
  background: var(--rvs-accent-soft);
  border-color: var(--rvs-accent-border);
  color: var(--rvs-accent);
}

.err-strip {
  background: var(--rvs-danger-bg);
  border: 1px solid var(--rvs-danger);
  color: var(--rvs-danger);
  padding: 10px 14px;
  border-radius: var(--rvs-radius, 6px);
  font-size: 13px;
}

/* 四格状态卡：大字号、充足留白 */
.stat-cards {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: var(--rvs-grid-gap, 14px);
}
@media (max-width: 900px) {
  .stat-cards {
    grid-template-columns: repeat(2, 1fr);
  }
}
.stat-card {
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border);
  border-top: 3px solid var(--rvs-accent-bright, var(--rvs-accent));
  border-radius: var(--rvs-radius, 6px);
  box-shadow: var(--rvs-card-shadow, none);
  padding: var(--rvs-card-pad, 16px 20px);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.stat-label {
  font-size: 13px;
  color: var(--rvs-text-muted);
  font-weight: 600;
}
.stat-value {
  display: flex;
  align-items: baseline;
  gap: 6px;
}
.stat-value strong {
  font-size: 28px;
  font-weight: 700;
  color: var(--rvs-text-main);
  font-family: 'Consolas', 'Segoe UI', sans-serif;
  line-height: 1;
}
.stat-value strong.ok {
  color: var(--rvs-ok);
}
.stat-value small {
  font-size: 13px;
  color: var(--rvs-text-muted);
}

/* 分区容器 */
.dash-section {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.sec-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.sec-head h2 {
  font-size: 15.5px;
  font-weight: 700;
  color: var(--rvs-text-main);
}
.sec-link {
  font-size: 13px;
  font-weight: 600;
  color: var(--rvs-accent);
  text-decoration: none;
}
.sec-link:hover {
  text-decoration: underline;
}

.empty-box {
  background: var(--rvs-bg-panel);
  border: 1px dashed var(--rvs-border-strong);
  padding: 28px;
  text-align: center;
  color: var(--rvs-text-muted);
  font-size: 13.5px;
  border-radius: var(--rvs-radius, 6px);
}

/* 开发板卡片网格 */
.board-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(420px, 1fr));
  gap: var(--rvs-grid-gap, 16px);
}
@media (max-width: 640px) {
  .board-grid {
    grid-template-columns: 1fr;
  }
}
.board-card {
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border);
  border-radius: var(--rvs-radius, 6px);
  box-shadow: var(--rvs-card-shadow, none);
  padding: var(--rvs-card-pad, 18px 20px);
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.board-card.offline {
  opacity: 0.78;
}
.bc-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.bc-title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.bc-title h3 {
  font-size: 15.5px;
  font-weight: 700;
  color: var(--rvs-text-main);
}
.bc-host {
  font-family: 'Consolas', monospace;
  font-size: 12.5px;
  color: var(--rvs-text-muted);
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  padding: 2px 8px;
  border-radius: 4px;
}
.status-dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: #94a3b8;
}
.status-dot.online {
  background: var(--rvs-ok);
}
.status-dot.busy {
  background: var(--rvs-contention);
}
.status-pill {
  font-size: 12px;
  font-weight: 600;
  padding: 3px 10px;
  border-radius: 4px;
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

.bc-metrics {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 10px;
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  border-radius: 5px;
  padding: 12px 14px;
}
@media (max-width: 640px) {
  .bc-metrics {
    grid-template-columns: repeat(2, 1fr);
  }
}
.bcm-item {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.bcm-item span {
  font-size: 11.5px;
  color: var(--rvs-text-muted);
}
.bcm-item strong {
  font-size: 13.5px;
  color: var(--rvs-text-main);
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.bcm-item strong.ok {
  color: var(--rvs-ok);
}
.bcm-item strong.warn {
  color: var(--rvs-danger);
}

.bc-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.btn-card {
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border-strong);
  color: var(--rvs-text-main);
  padding: 6px 13px;
  border-radius: 5px;
  font-size: 12.5px;
  font-weight: 600;
  text-decoration: none;
}
.btn-card:hover {
  background: var(--rvs-accent-soft);
  border-color: var(--rvs-accent-bright, var(--rvs-accent));
  color: var(--rvs-accent);
}
.btn-card.primary {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}
.btn-card.primary:hover {
  background: var(--rvs-accent-hover);
  border-color: var(--rvs-accent-hover);
  color: #ffffff;
}

/* 快速入口四卡片 */
.quick-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: var(--rvs-grid-gap, 14px);
}
@media (max-width: 1024px) {
  .quick-grid {
    grid-template-columns: repeat(2, 1fr);
  }
}
@media (max-width: 560px) {
  .quick-grid {
    grid-template-columns: 1fr;
  }
}
.quick-card {
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border);
  border-radius: var(--rvs-radius, 6px);
  box-shadow: var(--rvs-card-shadow, none);
  padding: var(--rvs-card-pad, 16px 18px);
  text-decoration: none;
  display: flex;
  flex-direction: column;
  gap: 8px;
  transition: border-color 0.15s, background 0.15s;
}
.quick-card:hover {
  border-color: var(--rvs-accent-bright, var(--rvs-accent));
  background: var(--rvs-accent-soft);
}
.qc-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.qc-top h3 {
  font-size: 15px;
  font-weight: 700;
  color: var(--rvs-text-main);
}
.qc-arrow {
  color: var(--rvs-accent);
  font-weight: 700;
  font-size: 14px;
}
.quick-card p {
  font-size: 13px;
  color: var(--rvs-text-muted);
  line-height: 1.5;
}
</style>
