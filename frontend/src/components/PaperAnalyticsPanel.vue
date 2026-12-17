<script setup lang="ts">
import { ref, computed, watch, onMounted } from 'vue'
import PmuResourceDiagram from './PmuResourceDiagram.vue'
import MulticoreTimingViewer from './MulticoreTimingViewer.vue'
import { contentionApi, type PaperAnalysisPayload } from '../api/client'

const props = defineProps<{
  boardId: number
  boardName: string
}>()

const emit = defineEmits<{
  (e: 'launch-framework-autotune', mode: string): void
}>()

const loading = ref(false)
const dataSourceMode = ref<'auto' | 'live' | 'reference'>('auto')
const payload = ref<PaperAnalysisPayload | null>(null)
const errMsg = ref('')
const copyToast = ref('')
const showExportDrawer = ref(false)
const exportTab = ref<'latex' | 'markdown'>('latex')

async function loadAnalysis() {
  loading.value = true
  errMsg.value = ''
  try {
    const res = await contentionApi.getPaperAnalysis(props.boardId || undefined, dataSourceMode.value)
    payload.value = res.data
  } catch (err: any) {
    errMsg.value = `加载多论文数据分析失败：${err.response?.data?.detail || err.message}`
  } finally {
    loading.value = false
  }
}

watch(() => [props.boardId, dataSourceMode.value], () => {
  loadAnalysis()
})

onMounted(() => {
  loadAnalysis()
})

async function copyText(content: string, label: string) {
  try {
    await navigator.clipboard.writeText(content)
    copyToast.value = `已复制 ${label} 到剪贴板`
    setTimeout(() => {
      copyToast.value = ''
    }, 3000)
  } catch {
    showExportDrawer.value = true
  }
}

const maxSynergyPct = computed(() => {
  let mx = 50
  for (const r of payload.value?.tim_coupling?.combined_synergy || []) {
    mx = Math.max(mx, r.actual_net_pct, r.expected_linear_pct)
  }
  return mx * 1.12
})

const maxSinglePct = computed(() => {
  let mx = 40
  for (const s of payload.value?.tim_coupling?.single_channels || []) {
    mx = Math.max(mx, s.multi_core_net_pct || 0, s.one_core_net_pct || 0)
  }
  return mx * 1.15
})

// Slow & Steady ECDF SVG 曲线坐标计算
const ecdfSvg = computed(() => {
  const ss = payload.value?.slow_and_steady
  if (!ss || !ss.corun_ecdf?.length) return null
  const W = 540
  const H = 220
  const padL = 46
  const padR = 20
  const padT = 18
  const padB = 34
  const innerW = W - padL - padR
  const innerH = H - padT - padB

  const allMs = [
    ...ss.solo_ecdf.map((p) => p.ms),
    ...ss.corun_ecdf.map((p) => p.ms),
  ]
  const minX = Math.max(0, Math.min(...allMs) * 0.9)
  const maxX = Math.max(...allMs) * 1.06 || 10
  const spanX = Math.max(0.5, maxX - minX)

  const xOf = (ms: number) => padL + ((ms - minX) / spanX) * innerW
  const yOf = (cdf: number) => padT + innerH - cdf * innerH

  const buildStepPath = (pts: Array<{ ms: number; cdf: number }>) => {
    if (!pts.length) return ''
    const cmds: string[] = [`M${xOf(pts[0].ms).toFixed(1)},${yOf(0).toFixed(1)}`]
    for (let i = 0; i < pts.length; i++) {
      const x = xOf(pts[i].ms).toFixed(1)
      const y = yOf(pts[i].cdf).toFixed(1)
      cmds.push(`L${x},${y}`)
      if (i + 1 < pts.length) {
        cmds.push(`L${xOf(pts[i + 1].ms).toFixed(1)},${y}`)
      }
    }
    return cmds.join(' ')
  }

  const xTicks = [0, 0.25, 0.5, 0.75, 1].map((r) => {
    const val = minX + r * spanX
    return { x: xOf(val), label: val.toFixed(1) }
  })
  const yTicks = [0, 0.5, 0.9, 0.95, 1].map((q) => ({
    y: yOf(q),
    label: q === 0.95 ? 'P95' : q === 0.9 ? 'P90' : q === 0.5 ? 'P50' : `${Math.round(q * 100)}%`,
  }))

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    soloPath: buildStepPath(ss.solo_ecdf),
    corunPath: buildStepPath(ss.corun_ecdf),
    p50X: xOf(ss.corun_p50_ms),
    p95X: xOf(ss.corun_p95_ms),
    xTicks,
    yTicks,
  }
})

// TIM 占空比响应曲线 SVG
const dutyCurveSvg = computed(() => {
  const pts = payload.value?.duty_response_curve || []
  if (pts.length < 2) return null
  const W = 520
  const H = 195
  const padL = 44
  const padR = 18
  const padT = 16
  const padB = 30
  const innerW = W - padL - padR
  const innerH = H - padT - padB
  const maxY = Math.max(2.1, ...pts.map((p) => Math.max(p.cache_if, p.mem_if, p.hetero_if))) * 1.04
  const minY = 0.96

  const xOf = (duty: number) => padL + (duty / 100) * innerW
  const yOf = (val: number) => padT + innerH - ((val - minY) / (maxY - minY)) * innerH

  const lineOf = (key: 'cache_if' | 'mem_if' | 'hetero_if') =>
    pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(p.duty_pct).toFixed(1)},${yOf(p[key]).toFixed(1)}`).join(' ')

  return {
    W,
    H,
    padL,
    padR,
    padT,
    padB,
    cachePath: lineOf('cache_if'),
    memPath: lineOf('mem_if'),
    heteroPath: lineOf('hetero_if'),
    nodes: pts.map((p) => ({
      ...p,
      cx: xOf(p.duty_pct),
      yCache: yOf(p.cache_if),
      yMem: yOf(p.mem_if),
      yHetero: yOf(p.hetero_if),
    })),
  }
})
</script>

<template>
  <div class="paper-analytics">
    <!-- 顶部数据源与导出控制台 -->
    <div class="pa-toolbar card">
      <div class="pat-left">
        <div>
          <div class="pa-eyebrow">MULTICORE TIMING VERIFICATION &amp; SHARED-RESOURCE CONTENTION REPORT VIEWER</div>
          <h3>多核执行时间剖面（ETP / HWM）、硬件事件归因（HEM）与通道耦合统计报告</h3>
          <p v-if="payload">
            当前分析目标：<strong>{{ payload.board_title }}</strong>
            <span class="src-badge" :class="payload.source">
              {{ payload.source === 'live_board' ? `LIVE · 实板数据库聚合 (${payload.live_record_count} 组记录)` : 'REFERENCE · Cortex-A72 标准实测基准集' }}
            </span>
          </p>
        </div>
      </div>

      <div class="pat-actions">
        <select v-model="dataSourceMode" class="src-select">
          <option value="auto">数据源: 自动切换 (优先实板记录)</option>
          <option value="reference">数据源: Cortex-A72 标准实测参考集</option>
          <option value="live">数据源: 仅聚合当前开发板实测记录</option>
        </select>
        <button
          v-if="payload?.exports"
          class="btn-exp"
          @click="copyText(payload.exports.latex, 'LaTeX booktabs 三线表')"
        >
          复制 LaTeX 三线表
        </button>
        <button
          v-if="payload?.exports"
          class="btn-exp"
          @click="copyText(payload.exports.markdown, 'Markdown 统计报告表')"
        >
          复制 Markdown 表
        </button>
        <button class="btn-exp dark" @click="showExportDrawer = !showExportDrawer">
          {{ showExportDrawer ? '▾ 收起报告表格源码' : '预览统计报告表格' }}
        </button>
      </div>
    </div>

    <div v-if="copyToast" class="toast-ok">[OK] {{ copyToast }}</div>
    <div v-if="errMsg" class="toast-err">[ERR] {{ errMsg }}</div>

    <!-- 可展开的 LaTeX / Markdown 报告表格代码预览 -->
    <div v-if="showExportDrawer && payload?.exports" class="export-drawer card">
      <div class="ed-head">
        <div class="ed-tabs">
          <button :class="{ active: exportTab === 'latex' }" @click="exportTab = 'latex'">
            LaTeX (booktabs 标准三线表)
          </button>
          <button :class="{ active: exportTab === 'markdown' }" @click="exportTab = 'markdown'">
            Markdown (多核争用评估报告表)
          </button>
        </div>
        <button
          class="btn-exp"
          @click="copyText(exportTab === 'latex' ? payload.exports.latex : payload.exports.markdown, exportTab.toUpperCase())"
        >
          复制当前表格源码
        </button>
      </div>
      <pre class="ed-pre">{{ exportTab === 'latex' ? payload.exports.latex : payload.exports.markdown }}</pre>
    </div>

    <div v-if="loading && !payload" class="card">正在计算共享资源拓扑、通道耦合与统计指标...</div>

    <template v-if="payload">
      <!-- ===== 0-A. 多核执行时间分布剖面 (ETP)、场景箱线 HWM 包络、四核泳道+总线负载轨与 HEM 相关性核验面板 ===== -->
      <MulticoreTimingViewer
        v-if="payload.multicore_timing_profile"
        :profile="payload.multicore_timing_profile"
        :board-title="payload.board_title"
      />

      <!-- ===== 0-B. 基于 HEM/PMU 与主从事务模型的共享资源占用率与争用通道交集图示 ===== -->
      <PmuResourceDiagram
        v-if="payload.pmu_topology"
        :topology="payload.pmu_topology"
        title="MODULE 05 // 基于 HEM / PMU 与主从事务模型的共享资源占用率及争用通道交集拓扑图"
      />

      <!-- ===== 1. 多类争用调参机制与 C11 原语能力矩阵 ===== -->
      <div class="fw-grid">
        <div
          v-for="fw in payload.frameworks"
          :key="fw.id"
          class="fw-card card"
          :style="{ borderTopColor: fw.accent_color }"
        >
          <div class="fw-top">
            <strong>{{ fw.short_name }}</strong>
            <span class="fw-venue">参考来源：{{ fw.venue }}</span>
          </div>
          <p class="fw-focus">{{ fw.focus }}</p>

          <div class="fw-sec">
            <div class="fws-title">内置 C11 干扰原语与搜索机制：</div>
            <ul>
              <li v-for="(m, mi) in fw.c_mechanisms" :key="mi">{{ m }}</li>
            </ul>
          </div>

          <div class="fw-sec">
            <div class="fws-title">统计与充分性评估指标：</div>
            <ul>
              <li v-for="(am, ai) in fw.analysis_metrics" :key="ai">{{ am }}</li>
            </ul>
          </div>

          <button
            class="btn-fw-run"
            @click="emit('launch-framework-autotune', fw.tune_mode)"
          >
            使用「{{ fw.short_name }}」执行调参 →
          </button>
        </div>
      </div>

      <!-- ===== 2. 单通道隔离表征 vs 多通道混合耦合协同系数 η_synergy ===== -->
      <div class="two-col">
        <!-- 左：单通道 1核 vs 多核同构饱和增益 -->
        <div class="card">
          <div class="sec-hd">
            <div>
              <h4>单通道隔离强度与同构多核饱和增益对比</h4>
              <p>对比单核单位施压与多核同构施压的净干扰增幅 ΔT%，识别各独立通道的饱和余量</p>
            </div>
          </div>

          <div class="single-ch-list">
            <div v-for="sc in payload.tim_coupling.single_channels" :key="sc.channel" class="sch-item">
              <div class="sch-top">
                <strong>{{ sc.channel_label }}</strong>
                <span class="sch-meta">
                  <template v-if="sc.one_core_slowdown">1核: {{ sc.one_core_slowdown }}× → </template>
                  多核峰值: <em>{{ sc.multi_core_slowdown }}× (+{{ sc.multi_core_net_pct }}%)</em>
                  <span v-if="sc.saturation_gain_ratio" class="gain-pill">
                    多核放大 {{ sc.saturation_gain_ratio }}×
                  </span>
                </span>
              </div>
              <div class="dual-bars">
                <div
                  v-if="sc.one_core_net_pct !== null"
                  class="db-bar one"
                  :style="{ width: `${Math.min(100, (sc.one_core_net_pct / maxSinglePct) * 100)}%` }"
                >
                  1C: +{{ sc.one_core_net_pct }}%
                </div>
                <div
                  class="db-bar multi"
                  :style="{ width: `${Math.min(100, (sc.multi_core_net_pct / maxSinglePct) * 100)}%` }"
                >
                  多核: +{{ sc.multi_core_net_pct }}%
                </div>
              </div>
            </div>
          </div>

          <!-- 占空比步进响应曲线 -->
          <div v-if="dutyCurveSvg" class="duty-box">
            <div class="duty-title">
              通道注入占空比步进响应曲线 (Duty-Cycle 0% → 100%)
              <span class="mini-lg"><i class="dot hetero"></i>三通道异构耦合</span>
              <span class="mini-lg"><i class="dot mem"></i>纯内存写流(提前饱和)</span>
              <span class="mini-lg"><i class="dot cache"></i>纯缓存写</span>
            </div>
            <svg :viewBox="`0 0 ${dutyCurveSvg.W} ${dutyCurveSvg.H}`" class="pa-svg">
              <path :d="dutyCurveSvg.cachePath" fill="none" stroke="#ef4444" stroke-width="2.2" stroke-dasharray="4 3" />
              <path :d="dutyCurveSvg.memPath" fill="none" stroke="#2563eb" stroke-width="2.3" />
              <path :d="dutyCurveSvg.heteroPath" fill="none" stroke="#059669" stroke-width="2.8" />
              <g v-for="nd in dutyCurveSvg.nodes" :key="nd.duty_pct">
                <circle :cx="nd.cx" :cy="nd.yHetero" r="4" fill="#059669" />
                <circle :cx="nd.cx" :cy="nd.yMem" r="3.5" fill="#2563eb" />
                <text :x="nd.cx" :y="dutyCurveSvg.H - 8" text-anchor="middle" font-size="10.5" fill="#475569">
                  {{ nd.duty_pct }}%
                </text>
              </g>
            </svg>
          </div>
        </div>

        <!-- 右：多通道混合耦合协同系数 η_synergy -->
        <div class="card">
          <div class="sec-hd">
            <div>
              <h4>多通道混合耦合协同系数 η<sub>synergy</sub> = ΔT<sub>comb</sub> / ΣΔT<sub>single</sub></h4>
              <p>区分超线性跨层联动恶化 (η &gt; 1.08) 与总线队列打满导致的亚线性饱和掩蔽 (η &lt; 0.85)</p>
            </div>
          </div>

          <div v-if="payload.tim_coupling.combined_synergy.length === 0" class="empty-note">
            当前实测记录均为单通道同构运行；运行异构组合或「多通道耦合矩阵扫描」后将自动解耦 η<sub>synergy</sub>。
          </div>
          <div v-else class="syn-list">
            <div v-for="(sr, idx) in payload.tim_coupling.combined_synergy" :key="idx" class="syn-card">
              <div class="syn-head">
                <strong>{{ sr.label }}</strong>
                <span class="eta-badge" :class="sr.regime">
                  η = {{ sr.synergy_eta }} · {{ sr.regime_label }}
                </span>
              </div>
              <div class="syn-sub">
                并发减速 <strong>{{ sr.actual_slowdown }}×</strong> (P95: {{ sr.p95_slowdown }}×) ·
                组合通道：{{ sr.channel_names.join(' + ') }}
              </div>
              <div class="syn-bars">
                <div class="sb-row">
                  <span>线性独立叠加预期</span>
                  <div class="sb-track">
                    <div
                      class="sb-fill expected"
                      :style="{ width: `${Math.min(100, (sr.expected_linear_pct / maxSynergyPct) * 100)}%` }"
                    ></div>
                  </div>
                  <code>+{{ sr.expected_linear_pct }}%</code>
                </div>
                <div class="sb-row">
                  <span>实测多通道耦合 ΔT</span>
                  <div class="sb-track">
                    <div
                      class="sb-fill actual"
                      :class="sr.regime"
                      :style="{ width: `${Math.min(100, (sr.actual_net_pct / maxSynergyPct) * 100)}%` }"
                    ></div>
                  </div>
                  <code>+{{ sr.actual_net_pct }}%</code>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- ===== 3. 分位数置信区间与经验累积分布 (ECDF) ===== -->
      <div class="two-col">
        <div class="card" v-if="ecdfSvg">
          <div class="sec-hd">
            <div>
              <h4>Solo vs Co-Run 经验累积分布曲线 (ECDF)</h4>
              <p>以 P50 / P95 / P99 分位数阶梯分布刻画共享存储争用长尾偏移</p>
            </div>
          </div>

          <div class="ecdf-legend">
            <span><i class="ln green"></i> Solo 单核隔离分布</span>
            <span><i class="ln amber"></i> Co-Run 多核争用分布</span>
            <span><i class="ln dash"></i> P50 / P95 分位标线</span>
          </div>

          <svg :viewBox="`0 0 ${ecdfSvg.W} ${ecdfSvg.H}`" class="pa-svg">
            <g v-for="(yt, yi) in ecdfSvg.yTicks" :key="yi">
              <line
                :x1="ecdfSvg.padL"
                :y1="yt.y"
                :x2="ecdfSvg.W - ecdfSvg.padR"
                :y2="yt.y"
                stroke="#e2e8f0"
                stroke-width="1"
              />
              <text :x="ecdfSvg.padL - 6" :y="yt.y + 4" text-anchor="end" font-size="10" fill="#64748b">
                {{ yt.label }}
              </text>
            </g>

            <line
              :x1="ecdfSvg.p50X"
              :y1="ecdfSvg.padT"
              :x2="ecdfSvg.p50X"
              :y2="ecdfSvg.H - ecdfSvg.padB"
              stroke="#94a3b8"
              stroke-dasharray="4 3"
            />
            <line
              :x1="ecdfSvg.p95X"
              :y1="ecdfSvg.padT"
              :x2="ecdfSvg.p95X"
              :y2="ecdfSvg.H - ecdfSvg.padB"
              stroke="#d97706"
              stroke-dasharray="4 3"
            />

            <path :d="ecdfSvg.soloPath" fill="none" stroke="#16a34a" stroke-width="2.4" />
            <path :d="ecdfSvg.corunPath" fill="none" stroke="#d97706" stroke-width="2.6" />

            <g v-for="(xt, xi) in ecdfSvg.xTicks" :key="xi">
              <text :x="xt.x" :y="ecdfSvg.H - 9" text-anchor="middle" font-size="10.5" fill="#475569">
                {{ xt.label }} ms
              </text>
            </g>
          </svg>
        </div>

        <div class="card">
          <div class="sec-hd">
            <div>
              <h4>分位数非参数 95% 置信区间与稳态收敛检验</h4>
              <p>基于 Bootstrap 秩次统计量评估置信区间相对半宽波动率 CI<sub>var</sub>，校验样本是否满足 ≤ 5% 稳态判据</p>
            </div>
          </div>

          <div class="ss-kpis">
            <div class="ssk-box">
              <span>中位数减速比 (P50)</span>
              <strong>{{ payload.slow_and_steady.slowdown_p50 }}×</strong>
              <small>
                95% CI: [{{ payload.slow_and_steady.median_ci95[0] }}×, {{ payload.slow_and_steady.median_ci95[1] }}×]
              </small>
            </div>
            <div class="ssk-box hl">
              <span>长尾减速比 (P95)</span>
              <strong>{{ payload.slow_and_steady.slowdown_p95 }}×</strong>
              <small>
                95% CI: [{{ payload.slow_and_steady.p95_ci95[0] }}×, {{ payload.slow_and_steady.p95_ci95[1] }}×]
              </small>
            </div>
            <div class="ssk-box">
              <span>P99 / HWM 观测上界</span>
              <strong>{{ payload.slow_and_steady.slowdown_p99 }}× / {{ payload.slow_and_steady.slowdown_max }}×</strong>
              <small>Co-run P95: {{ payload.slow_and_steady.corun_p95_ms }} ms (IQR {{ payload.slow_and_steady.corun_iqr_ms }}ms)</small>
            </div>
            <div class="ssk-box" :class="{ ok: payload.slow_and_steady.is_steady_ci_5pct }">
              <span>CI 稳态收敛判据 (≤ 5%)</span>
              <strong>±{{ payload.slow_and_steady.p95_ci_var_pct }}%</strong>
              <small>
                {{ payload.slow_and_steady.is_steady_ci_5pct ? 'PASS · 满足 CI 半宽 ≤5% 稳态判据' : 'WARN · 抖动偏大，建议增至 N≥8' }}
              </small>
            </div>
          </div>

          <div class="ss-foot">
            <span>Wilcoxon 符号秩非参数检验：<code>p = {{ payload.slow_and_steady.wilcoxon_p }}</code></span>
            <span>样本变异系数：<code>CV = {{ payload.slow_and_steady.cv_pct }}%</code></span>
            <span>配对轮次：<code>N = {{ payload.slow_and_steady.sample_n }}</code></span>
          </div>
        </div>
      </div>

      <!-- ===== 4. 多类调参策略同预算横评 & 减速强度区间敏感度分布 ===== -->
      <div class="two-col">
        <div class="card">
          <div class="sec-hd">
            <div>
              <h4>多类调参策略同预算综合指标对比 (B = 60, K = 20)</h4>
              <p>对比峰值施压上界、可观测场景覆盖率、防总线饱和掩蔽能力与访存退化检出率</p>
            </div>
          </div>

          <div class="fw-comp-table">
            <div v-for="fc in payload.framework_comparison" :key="fc.key" class="fc-row">
              <div class="fc-head">
                <div>
                  <strong>{{ fc.name }}</strong>
                  <span class="fc-v">({{ fc.venue }})</span>
                </div>
                <span class="fc-peak">P95 峰值 {{ fc.p95_peak_slowdown }}×</span>
              </div>
              <div class="fc-metrics">
                <span>可观测覆盖: <b>{{ fc.observable_cov_pct }}%</b></span>
                <span>参数掩蔽率: <b :class="{ good: fc.masking_pct <= 15 }">{{ fc.masking_pct }}%</b></span>
                <span>退化检出: <b>{{ fc.regression_detect_pct }}%</b></span>
                <span>缓解敏感度: <b>{{ fc.mitigation_detect_pct }}%</b></span>
              </div>
              <p class="fc-note">{{ fc.strength }}</p>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="sec-hd">
            <div>
              <h4>一阶减速强度区间 vs 非等价访存变更检出率分布</h4>
              <p>实测表明极端总线饱和区 (4.2~4.7×) 易掩蔽细粒度访存差异，2.2~3.5× 异构区具备最高诊断区分度</p>
            </div>
          </div>

          <div class="sweet-bars">
            <div v-for="bk in payload.sweet_spot_buckets" :key="bk.range_label" class="sw-row" :class="bk.zone">
              <div class="sw-lbl">
                <strong>{{ bk.range_label }}</strong>
                <span>
                  disparity: <b>{{ bk.disparity_detect_pct }}%</b> · mser: <b>{{ bk.mser_detect_pct }}%</b>
                </span>
              </div>
              <div class="sw-tracks">
                <div class="swt">
                  <div class="swf disp" :style="{ width: `${bk.disparity_detect_pct}%` }"></div>
                </div>
                <div class="swt">
                  <div class="swf mser" :style="{ width: `${bk.mser_detect_pct}%` }"></div>
                </div>
              </div>
            </div>
          </div>
          <div class="sweet-legend">
            <span><i class="dot disp"></i> disparity 非等价访存变体检出率</span>
            <span><i class="dot mser"></i> mser 真实退化变体检出率</span>
            <span class="hl-tip">结论：需兼顾最坏延迟上界探测与 2.2~3.5× 异构多通道诊断区间覆盖。</span>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.card { background: #fff; border-radius: 3px; padding: 12px 14px; border: 1px solid #c5cfdc; border-top: 2px solid #1e3a5f; box-shadow: none; margin-bottom: 12px; }
.pa-eyebrow { font-family: 'Consolas', monospace; font-size: 9.8px; font-weight: 700; color: #64748b; letter-spacing: 0.6px; margin-bottom: 2px; }
.pa-toolbar { display: flex; justify-content: space-between; align-items: center; gap: 14px; flex-wrap: wrap; background: #ffffff; border-top: 3px solid #1e3a5f; }
.pat-left h3 { font-size: 15.5px; color: #0f172a; margin-bottom: 4px; }
.pat-left p { font-size: 12px; color: #475569; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.src-badge { font-size: 10.5px; padding: 1px 7px; border-radius: 2px; font-weight: 700; background: #eff6ff; border: 1px solid #bfdbfe; color: #1e3a8a; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.src-badge.live_board { background: #dcfce7; border-color: #86efac; color: #166534; }

.pat-actions { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
.src-select { padding: 5px 9px; border-radius: 3px; border: 1px solid #cbd5e1; font-size: 12px; background: #fff; font-weight: 600; color: #1e293b; }
.btn-exp { background: #f8fafc; border: 1px solid #94a3b8; color: #1e293b; padding: 5px 11px; border-radius: 3px; font-size: 12px; font-weight: 600; cursor: pointer; }
.btn-exp:hover { background: #eef2f6; }
.btn-exp.dark { background: #1e3a5f; color: #fff; border-color: #1e3a5f; }

.toast-ok { background: #f0fdf4; border: 1px solid #86efac; color: #166534; padding: 7px 12px; border-radius: 3px; font-size: 12.5px; margin-bottom: 10px; font-weight: 600; }
.toast-err { background: #fef2f2; border: 1px solid #fca5a5; color: #991b1b; padding: 7px 12px; border-radius: 3px; font-size: 12.5px; margin-bottom: 10px; }

.export-drawer { background: #111827; color: #e2e8f0; border-color: #1e293b; }
.ed-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; gap: 10px; flex-wrap: wrap; }
.ed-tabs { display: flex; gap: 5px; }
.ed-tabs button { background: #1e293b; color: #cbd5e1; border: 1px solid #334155; padding: 5px 11px; border-radius: 2px; font-size: 11.5px; cursor: pointer; font-weight: 600; }
.ed-tabs button.active { background: #38bdf8; color: #0f172a; border-color: #38bdf8; }
.ed-pre { background: #090d16; padding: 10px 12px; border-radius: 3px; font-family: 'Consolas', monospace; font-size: 11.5px; line-height: 1.55; overflow-x: auto; color: #e2e8f0; margin: 0; max-height: 280px; }

.fw-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
.fw-card { border-top: 3px solid #1e3a5f; display: flex; flex-direction: column; gap: 8px; padding: 13px 14px; }
.fw-top { display: flex; flex-direction: column; gap: 2px; }
.fw-venue { color: #94a3b8; font-size: 10.5px; font-weight: 400; padding: 0; background: none; }
.fw-top strong { font-size: 14px; color: #0f172a; }
.fw-focus { font-size: 11.5px; color: #334155; font-weight: 600; line-height: 1.5; background: #f8fafc; border: 1px solid #e2e8f0; padding: 5px 8px; border-radius: 2px; }
.fw-sec { font-size: 11.5px; color: #475569; line-height: 1.5; }
.fws-title { font-weight: 700; color: #1e293b; margin-bottom: 3px; }
.fw-sec ul { padding-left: 16px; margin: 0; display: flex; flex-direction: column; gap: 3px; }
.btn-fw-run { margin-top: auto; background: #f8fafc; border: 1px solid #94a3b8; color: #1e293b; border-radius: 3px; padding: 6px 10px; font-size: 11.5px; font-weight: 700; cursor: pointer; }
.btn-fw-run:hover { background: #1e3a5f; border-color: #1e3a5f; color: #fff; }

.two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; align-items: start; }
.sec-hd { margin-bottom: 12px; }
.sec-hd h4 { font-size: 15px; color: #0f172a; margin-bottom: 3px; }
.sec-hd p { font-size: 12px; color: #64748b; line-height: 1.45; }

/* TIM Single vs Combined */
.single-ch-list { display: flex; flex-direction: column; gap: 8px; }
.sch-item { border: 1px solid #d5dde8; border-radius: 2px; padding: 7px 10px; background: #fbfdff; }
.sch-top { display: flex; justify-content: space-between; font-size: 12px; margin-bottom: 5px; gap: 6px; flex-wrap: wrap; }
.sch-meta { color: #475569; font-family: 'Consolas', monospace; }
.sch-meta em { font-style: normal; font-weight: 700; color: #1e3a8a; }
.gain-pill { background: #dbeafe; color: #1e3a8a; padding: 1px 6px; border-radius: 2px; font-size: 10.5px; margin-left: 4px; font-weight: 700; }
.dual-bars { display: flex; flex-direction: column; gap: 4px; }
.db-bar { height: 15px; border-radius: 2px; font-size: 10.5px; font-weight: 700; color: #fff; display: flex; align-items: center; padding: 0 7px; white-space: nowrap; min-width: 68px; font-family: 'Consolas', 'Microsoft YaHei', monospace; }
.db-bar.one { background: #64748b; }
.db-bar.multi { background: #1e3a5f; }

.duty-box { margin-top: 12px; padding-top: 10px; border-top: 1px dashed #cbd5e1; }
.duty-title { font-size: 12px; font-weight: 700; color: #1e293b; margin-bottom: 6px; display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }
.mini-lg { font-weight: 500; font-size: 11px; color: #475569; display: inline-flex; align-items: center; gap: 4px; }
.dot { width: 8px; height: 8px; border-radius: 1px; display: inline-block; }
.dot.hetero { background: #0f766e; }
.dot.mem { background: #1d4ed8; }
.dot.cache { background: #b91c1c; }
.dot.disp { background: #1e3a8a; }
.dot.mser { background: #b45309; }

.syn-list { display: flex; flex-direction: column; gap: 8px; }
.syn-card { border: 1px solid #d5dde8; border-radius: 2px; padding: 9px 11px; background: #fbfdff; }
.syn-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12.5px; }
.eta-badge { font-size: 10.5px; font-weight: 700; padding: 2px 7px; border-radius: 2px; background: #e2e8f0; color: #1e293b; font-family: 'Consolas', 'Microsoft YaHei', monospace; }
.eta-badge.super_additive { background: #fee2e2; color: #991b1b; }
.eta-badge.sub_additive_saturated { background: #fef3c7; color: #92400e; }
.eta-badge.linear_additive { background: #dcfce7; color: #166534; }
.syn-sub { font-size: 11.5px; color: #64748b; margin: 4px 0 7px 0; }
.syn-bars { display: flex; flex-direction: column; gap: 5px; }
.sb-row { display: grid; grid-template-columns: 118px 1fr 58px; align-items: center; gap: 8px; font-size: 11.5px; color: #475569; }
.sb-track { height: 11px; background: #e2e8f0; border-radius: 1px; overflow: hidden; }
.sb-fill { height: 100%; border-radius: 1px; }
.sb-fill.expected { background: #94a3b8; }
.sb-fill.actual { background: #0f766e; }
.sb-fill.actual.super_additive { background: #b91c1c; }
.sb-fill.actual.sub_additive_saturated { background: #d97706; }
.sb-row code { font-family: 'Consolas', monospace; font-weight: 700; text-align: right; color: #0f172a; }

/* Slow & Steady ECDF & KPIs */
.pa-svg { width: 100%; height: auto; display: block; }
.ecdf-legend { display: flex; gap: 14px; font-size: 11.5px; color: #475569; margin-bottom: 8px; flex-wrap: wrap; }
.ln { display: inline-block; width: 14px; height: 3px; vertical-align: middle; margin-right: 4px; }
.ln.green { background: #0f766e; }
.ln.amber { background: #d97706; }
.ln.dash { border-top: 2px dashed #64748b; height: 0; }

.ss-kpis { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.ssk-box { border: 1px solid #cbd5e1; border-top: 2px solid #475569; border-radius: 2px; padding: 9px 11px; display: flex; flex-direction: column; gap: 2px; background: #fbfdff; }
.ssk-box.hl { border-top-color: #b45309; background: #fffdf7; }
.ssk-box.ok { border-top-color: #15803d; background: #f7fee7; }
.ssk-box span { font-size: 11px; color: #64748b; font-weight: 700; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.ssk-box strong { font-size: 19px; color: #0f172a; font-family: 'Consolas', monospace; }
.ssk-box small { font-size: 11px; color: #475569; font-family: 'Consolas', 'Microsoft YaHei', monospace; }
.ss-foot { margin-top: 10px; padding-top: 8px; border-top: 1px solid #e2e8f0; display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; font-size: 11.5px; color: #475569; }
.ss-foot code { background: #f1f5f9; border: 1px solid #cbd5e1; padding: 1px 5px; border-radius: 2px; font-weight: 700; color: #0f172a; font-family: 'Consolas', monospace; }

/* Framework Comparison & Sweet Spot */
.fw-comp-table { display: flex; flex-direction: column; gap: 8px; }
.fc-row { border: 1px solid #d5dde8; border-left: 3px solid #1e3a5f; border-radius: 2px; padding: 8px 11px; background: #fbfdff; }
.fc-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px; font-size: 12.5px; }
.fc-v { font-size: 10.5px; color: #94a3b8; margin-left: 6px; font-weight: 400; }
.fc-peak { font-family: 'Consolas', monospace; font-weight: 700; color: #991b1b; font-size: 12px; }
.fc-metrics { display: flex; gap: 12px; flex-wrap: wrap; font-size: 11.5px; color: #334155; margin-bottom: 4px; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.fc-metrics b.good { color: #15803d; }
.fc-note { font-size: 11px; color: #64748b; line-height: 1.45; margin: 0; }

.sweet-bars { display: flex; flex-direction: column; gap: 7px; }
.sw-row { padding: 6px 9px; border-radius: 2px; border: 1px solid #d5dde8; background: #fbfdff; }
.sw-row.sweet_spot { background: #f0fdf4; border-color: #86efac; border-left: 3px solid #15803d; }
.sw-row.masked_deadzone { background: #fef2f2; border-color: #fca5a5; border-left: 3px solid #b91c1c; }
.sw-lbl { display: flex; justify-content: space-between; font-size: 11.5px; margin-bottom: 4px; flex-wrap: wrap; gap: 6px; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.sw-tracks { display: flex; flex-direction: column; gap: 4px; }
.swt { height: 8px; background: #e2e8f0; border-radius: 1px; overflow: hidden; }
.swf { height: 100%; border-radius: 1px; }
.swf.disp { background: #1e3a8a; }
.swf.mser { background: #d97706; }
.sweet-legend { margin-top: 9px; font-size: 11px; color: #475569; display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }
.hl-tip { color: #166534; font-weight: 700; }
.empty-note { font-size: 12px; color: #64748b; padding: 14px; background: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 2px; }

@media (max-width: 1180px) {
  .fw-grid { grid-template-columns: repeat(2, 1fr); }
  .two-col { grid-template-columns: 1fr; }
}
@media (max-width: 680px) {
  .fw-grid, .ss-kpis { grid-template-columns: 1fr; }
}
</style>
