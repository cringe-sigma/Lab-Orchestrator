<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import {
  boardApi,
  bookingApi,
  contentionApi,
  type BoardData,
} from '../api/client'
import VisioSchematics from '../components/VisioSchematics.vue'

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

const heroHeadline = computed(() => {
  if (loading.value) return '正在读取开发板状态与实测记录...'
  if (onlineBoards.value.length > 0) {
    const first = onlineBoards.value[0]
    return `${first.name} 在线就绪 — 可直接下发单核基线或多核干扰实测`
  }
  if (boards.value.length > 0) {
    return `${boards.value.length} 台已登记板卡当前离线 — 可查阅已有 ${totalRuns.value} 组实测数据或检查连接`
  }
  return '尚未接入开发板 — 先搜索局域网/直连板卡即可开展实板测量'
})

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
  <div class="dash-bench">
    <!-- 单行处境式主状态头（无顶部 eyebrow 小胶囊，只保留实时读数与主动作） -->
    <header class="db-header">
      <div class="dbh-main">
        <h1>{{ heroHeadline }}</h1>
        <div class="dbh-metrics mono">
          <span>在线 <b>{{ onlineBoards.length }}/{{ boards.length }}</b></span>
          <i></i>
          <span>单测 <b>{{ contentionCount }}</b></span>
          <i></i>
          <span>批跑 <b>{{ batchCount }}</b></span>
          <i></i>
          <span>最坏搜索 <b>{{ tuneCount }}</b></span>
          <template v-if="activeBookingCount > 0">
            <i></i>
            <span>活跃预约 <b>{{ activeBookingCount }}</b></span>
          </template>
        </div>
      </div>
      <div class="dbh-actions">
        <button type="button" class="db-btn" :disabled="loading" @click="fetchOverview">
          {{ loading ? '检测中...' : '刷新状态' }}
        </button>
        <router-link v-if="onlineBoards.length === 0 && boards.length === 0" to="/boards" class="db-btn primary">
          搜索并接入开发板 →
        </router-link>
        <router-link v-else to="/contention" class="db-btn primary">
          进入多核干扰实验台 →
        </router-link>
      </div>
    </header>

    <div v-if="loadError" class="db-err">{{ loadError }}</div>

    <!-- 非对称双栏主从布局：左主舞台（实验台 + 板卡直连拓扑条），右紧凑工作流索引 -->
    <div class="db-split">
      <!-- 左侧主焦点：多核实验台与物理板卡直连台 -->
      <section class="db-primary-stage">
        <router-link to="/contention" class="db-hero-visual">
          <div class="dhv-art">
            <VisioSchematics mode="dashboard" variant="schemes" />
          </div>
          <div class="dhv-foot">
            <strong>多核干扰实验台</strong>
            <span>自由配置受测核与后台施压核，立即执行三相配对计时 →</span>
          </div>
        </router-link>

        <div class="db-boards-block">
          <div class="dbb-head">
            <strong>接入开发板 ({{ boards.length }})</strong>
            <div class="dbb-links">
              <span v-if="lockedCount > 0" class="warn-tag">{{ lockedCount }} 台锁定中</span>
              <router-link :to="{ path: '/contention', query: { view: 'topology' } }">存储拓扑</router-link>
              <router-link to="/calendar">预约日历</router-link>
              <router-link to="/boards">板卡管理 →</router-link>
            </div>
          </div>

          <div v-if="loading" class="dbb-empty">正在读取板卡连接与遥测...</div>
          <div v-else-if="boards.length === 0" class="dbb-empty">
            尚未登记开发板 — 前往 <router-link to="/boards">开发板管理</router-link> 一键扫描本机或局域网 SSH 板卡。
          </div>
          <div v-else class="dbb-rows">
            <div
              v-for="b in boards"
              :key="b.id"
              class="dbb-row"
              :class="{ offline: b.status !== 'online' && b.status !== 'busy' }"
            >
              <div class="dbbr-info">
                <span class="st-dot" :class="b.status"></span>
                <strong>{{ b.name }}</strong>
                <span class="mono-meta">
                  {{ b.hw_info?.cpu_cores || 4 }}C · LLC {{ b.hw_info?.llc_kb || 1024 }}K
                  <template v-if="b.hw_info?.temp_c !== undefined"> · {{ b.hw_info.temp_c }}°C</template>
                </span>
                <!-- 标签只给特别的信息：正常在线不贴多余胶囊，仅异常/锁定/非定频时贴标签 -->
                <span v-if="b.locked_by" class="sp-tag warn">{{ b.locked_by_name || '成员' }}占用</span>
                <span v-else-if="b.status !== 'online' && b.status !== 'busy'" class="sp-tag muted">离线</span>
                <span
                  v-if="b.hw_info?.governor && b.hw_info.governor !== 'performance'"
                  class="sp-tag warn"
                >
                  {{ b.hw_info.governor }}
                </span>
              </div>
              <div class="dbbr-acts">
                <router-link v-if="b.conn_type === 'ssh'" :to="'/ssh-terminal/' + b.id" class="row-link">
                  SSH
                </router-link>
                <router-link to="/contention" class="row-link accent">开测 →</router-link>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- 右侧次级索引：按「自动化压测」与「数据分析取证」分组，无框套框、无等大肥卡 -->
      <aside class="db-side-rail">
        <div class="dsr-group">
          <div class="dsr-group-hd">自动化与系统级压测</div>
          <router-link :to="{ path: '/contention', query: { tab: 'batch' } }" class="dsr-item">
            <div class="dsri-main">
              <strong>批量干扰测试</strong>
              <span>多款被测程序 × 多组施压队列依次矩阵实测</span>
            </div>
            <code class="mono">{{ batchCount }} 批</code>
          </router-link>
          <router-link :to="{ path: '/contention', query: { tab: 'autotune' } }" class="dsr-item">
            <div class="dsri-main">
              <strong>最坏干扰搜索</strong>
              <span>自动演化搜索单板最大致慢参数组合与管理程序库</span>
            </div>
            <code class="mono">{{ tuneCount }} 次</code>
          </router-link>
          <router-link :to="{ path: '/contention', query: { tab: 'multiboard' } }" class="dsr-item">
            <div class="dsri-main">
              <strong>多板协同测试</strong>
              <span>串联跨板 DAG / 流水线节点核算端到端总时限</span>
            </div>
            <code class="mono">DAG</code>
          </router-link>
        </div>

        <div class="dsr-group">
          <div class="dsr-group-hd">实测数据、图表与适航报告</div>
          <router-link :to="{ path: '/contention', query: { tab: 'workbook', wb: 'charts' } }" class="dsr-item">
            <div class="dsri-main">
              <strong>图表与数据台账</strong>
              <span>折线、小提琴、热力图、干扰原语对比与逐轮区间筛选</span>
            </div>
            <code class="mono">{{ totalRuns }} 组</code>
          </router-link>
          <router-link :to="{ path: '/contention', query: { tab: 'analytics', layer: 'wcet_timing' } }" class="dsr-item">
            <div class="dsri-main">
              <strong>耗时分布与 PMU 计数</strong>
              <span>单次配对直方图、三相时间线与实板 Linux perf 计数</span>
            </div>
            <code class="mono">perf</code>
          </router-link>
          <router-link :to="{ path: '/contention', query: { tab: 'workbook', wb: 'avionics' } }" class="dsr-item">
            <div class="dsri-main">
              <strong>AC 20-193 适航辅助报告</strong>
              <span>DO-178C 时限裕度核算、硬件 HSI 与证据 UID 追溯</span>
            </div>
            <code class="mono">PDF/MD</code>
          </router-link>
        </div>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.dash-bench {
  max-width: 1180px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.db-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-end;
  gap: 16px;
  flex-wrap: wrap;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--rvs-border-strong, #cbd5e1);
}
.dbh-main {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.dbh-main h1 {
  font-size: 18.5px;
  font-weight: 800;
  color: var(--rvs-text-main, #1e293b);
  letter-spacing: -0.2px;
}
.dbh-metrics {
  display: flex;
  align-items: center;
  gap: 9px;
  flex-wrap: wrap;
  font-size: 12px;
  color: var(--rvs-text-muted, #64748b);
}
.dbh-metrics b {
  color: var(--rvs-text-main, #1e293b);
}
.dbh-metrics i {
  width: 1px;
  height: 11px;
  background: var(--rvs-border-strong, #cbd5e1);
}

.dbh-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.db-btn {
  background: var(--rvs-bg-panel, #ffffff);
  border: 1px solid var(--rvs-border-strong, #cbd5e1);
  color: var(--rvs-text-main, #1e293b);
  font-size: 12.5px;
  font-weight: 700;
  padding: 7px 14px;
  border-radius: 3px;
  cursor: pointer;
  text-decoration: none;
}
.db-btn:hover:not(:disabled) {
  border-color: var(--rvs-accent);
  color: var(--rvs-accent);
}
.db-btn.primary {
  background: var(--rvs-accent, #157f68);
  border-color: var(--rvs-accent, #157f68);
  color: #ffffff;
}
.db-btn.primary:hover {
  background: var(--rvs-accent-hover, #0d5c4b);
  color: #ffffff;
}

.db-err {
  background: var(--rvs-danger-bg);
  border-left: 3px solid var(--rvs-danger);
  color: var(--rvs-danger);
  padding: 8px 12px;
  font-size: 12.5px;
}

.db-split {
  display: grid;
  grid-template-columns: 1.48fr 1fr;
  gap: 38px;
  align-items: start;
}
@media (max-width: 920px) {
  .db-split {
    grid-template-columns: 1fr;
    gap: 26px;
  }
}

.db-primary-stage {
  display: flex;
  flex-direction: column;
  gap: 28px;
}

.db-hero-visual {
  background: var(--rvs-bg-sub, #f3f6f5);
  border: none;
  border-top: 2.5px solid var(--rvs-accent, #157f68);
  border-radius: 0 0 3px 3px;
  padding: 18px 20px 15px;
  text-decoration: none;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.db-hero-visual:hover {
  background: var(--rvs-accent-soft, #edf8f5);
}
.dhv-art {
  width: 100%;
  overflow: hidden;
  display: flex;
  justify-content: center;
}
.dhv-foot {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
}
.dhv-foot strong {
  font-size: 15.5px;
  font-weight: 800;
  color: var(--rvs-text-main);
}
.dhv-foot span {
  font-size: 12.4px;
  color: var(--rvs-accent);
  font-weight: 700;
}

.db-boards-block {
  display: flex;
  flex-direction: column;
}
.dbb-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
  padding: 0 0 9px;
  border-bottom: 1.5px solid var(--rvs-text-main);
}
.dbb-head strong {
  font-size: 13.5px;
  font-weight: 800;
  color: var(--rvs-text-main);
}
.dbb-links {
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 12px;
}
.dbb-links a {
  color: var(--rvs-accent);
  font-weight: 600;
  text-decoration: none;
}
.dbb-links a:hover {
  text-decoration: underline;
}
.warn-tag {
  background: var(--rvs-warn-bg);
  color: var(--rvs-warn);
  padding: 1px 6px;
  border-radius: 2px;
  font-size: 11px;
  font-weight: 700;
}

.dbb-empty {
  padding: 18px 14px;
  font-size: 12.5px;
  color: var(--rvs-text-muted);
}
.dbb-rows {
  display: flex;
  flex-direction: column;
  border-bottom: 1.5px solid #334155;
}
.dbb-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  padding: 10px 10px;
  border-bottom: 1px solid #cbd5e1;
  background: #ffffff;
}
.dbb-row:nth-child(even) {
  background: #f2f5f9;
}
.dbb-row:hover {
  background: #dfeee8;
  box-shadow: inset 3px 0 0 var(--rvs-accent);
}
.dbb-row:last-child {
  border-bottom: none;
}
.dbb-row.offline {
  opacity: 0.72;
}
.dbbr-info {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 13px;
}
.st-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #94a3b8;
}
.st-dot.online {
  background: var(--rvs-ok, #157f68);
}
.st-dot.busy {
  background: #d97706;
}
.mono-meta {
  font-family: Consolas, monospace;
  font-size: 11.8px;
  color: var(--rvs-text-muted);
}
.sp-tag {
  font-size: 10.8px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 2px;
}
.sp-tag.warn {
  background: var(--rvs-warn-bg);
  color: var(--rvs-warn);
}
.sp-tag.muted {
  background: var(--rvs-bg-sub);
  color: var(--rvs-text-muted);
}
.dbbr-acts {
  display: flex;
  align-items: center;
  gap: 10px;
}
.row-link {
  font-size: 12px;
  font-weight: 700;
  color: var(--rvs-text-muted);
  text-decoration: none;
}
.row-link:hover,
.row-link.accent {
  color: var(--rvs-accent);
}

.db-side-rail {
  padding-left: 32px;
  border-left: 1px solid var(--rvs-border, #e4e8ee);
  display: flex;
  flex-direction: column;
  gap: 28px;
}
@media (max-width: 920px) {
  .db-side-rail {
    padding-left: 0;
    border-left: none;
  }
}
.dsr-group {
  display: flex;
  flex-direction: column;
  border-bottom: 1.5px solid #334155;
}
.dsr-group-hd {
  padding: 0 0 8px;
  border-bottom: 1.5px solid #334155;
  font-size: 12px;
  font-weight: 800;
  color: var(--rvs-text-main);
}
.dsr-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 11px 10px;
  border-bottom: 1px solid #cbd5e1;
  background: #ffffff;
  text-decoration: none;
}
.dsr-item:nth-child(odd) {
  /* 第1个元素是 dsr-group-hd，第2个数据行为 even，第3个为 odd */
  background: #f2f5f9;
}
.dsr-item:last-child {
  border-bottom: none;
}
.dsr-item:hover {
  background: #dfeee8;
  box-shadow: inset 3px 0 0 var(--rvs-accent);
}
.dsri-main {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.dsri-main strong {
  font-size: 13.4px;
  font-weight: 700;
  color: var(--rvs-text-main);
}
.dsri-main span {
  font-size: 11.6px;
  color: var(--rvs-text-muted);
}
.dsr-item code {
  font-size: 11px;
  font-weight: 700;
  color: var(--rvs-accent);
  background: transparent;
  padding: 0;
  white-space: nowrap;
}
.mono {
  font-family: Consolas, ui-monospace, monospace;
}
</style>
