<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useUserStore } from '../store'
import { matchesSemanticSearch } from '../utils/semanticSearch'
import {
  VIDEO_CHAPTERS_16,
  FULL_12STAGE_EXPERIMENT,
  LIVE_5RUN_COMPARISON_ROWS,
  LIVE_GCC_COMPARE_ROWS,
} from '../data/manualExperimentData'
import {
  MANUAL_DOMAINS,
  MANUAL_MODULES_30,
  type ManualDomainKey,
  type ManualModuleSpec,
} from '../data/manualModulesData'

const userStore = useUserStore()

const demoVideoRef = ref<HTMLVideoElement | null>(null)
const videoAvailable = ref(true)
const activeChapterNo = ref<string>('01')

const activeDomain = ref<ManualDomainKey>('ALL')
const controlQuery = ref<string>('')
const viewMode = ref<'list' | 'single'>('list')
const selectedModId = ref<string>('m01')
const activeExpStage = ref<number>(0) // 0 = all 12 stages, 1..12 = single stage

const totalControlsCount = computed(() =>
  MANUAL_MODULES_30.reduce((acc, m) => acc + m.controls.length, 0),
)

function jumpToChapter(sec: number, chNo: string) {
  activeChapterNo.value = chNo
  const el = demoVideoRef.value
  if (!el) return
  el.currentTime = sec
  el.play().catch(() => {})
  el.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
}

function fmtTime(sec: number): string {
  const s = Math.max(0, Math.round(sec))
  const mm = String(Math.floor(s / 60)).padStart(2, '0')
  const ss = String(s % 60).padStart(2, '0')
  return `${mm}:${ss}`
}

function matchesModule(m: ManualModuleSpec, q: string): boolean {
  if (!q) return true
  const hay = [
    m.code,
    m.title,
    m.entryPath,
    m.shortcut || '',
    m.summary,
    m.keyNote,
    ...m.workflowSteps,
    ...m.controls.flatMap((c) => [c.name, c.locationAndTrigger, c.optionsOrRange, c.effectAndFeedback]),
  ].join(' ')
  return matchesSemanticSearch(hay, q)
}

function controlRowHit(c: { name: string; locationAndTrigger: string; optionsOrRange: string; effectAndFeedback: string }): boolean {
  const q = controlQuery.value.trim().toLowerCase()
  if (!q) return false
  return matchesSemanticSearch([c.name, c.locationAndTrigger, c.optionsOrRange, c.effectAndFeedback].join(' '), q)
}

const filteredModules = computed(() => {
  const q = controlQuery.value.trim().toLowerCase()
  return MANUAL_MODULES_30.filter((m) => {
    if (activeDomain.value !== 'ALL' && m.domain !== activeDomain.value) return false
    return matchesModule(m, q)
  })
})

const displayedModules = computed(() => {
  const pool = filteredModules.value
  if (viewMode.value === 'list') return pool
  const hit = pool.find((x) => x.id === selectedModId.value)
  return hit ? [hit] : pool.slice(0, 1)
})

const displayedExpStages = computed(() => {
  if (activeExpStage.value === 0) return FULL_12STAGE_EXPERIMENT
  return FULL_12STAGE_EXPERIMENT.filter((s) => s.stageNo === activeExpStage.value)
})

function pickDomain(dom: ManualDomainKey) {
  activeDomain.value = dom
  const first = dom === 'ALL' ? MANUAL_MODULES_30[0] : MANUAL_MODULES_30.find((x) => x.domain === dom)
  if (first) selectedModId.value = first.id
}

function focusSingleModule(mod: ManualModuleSpec) {
  activeDomain.value = mod.domain
  selectedModId.value = mod.id
  viewMode.value = 'single'
}

// 统一高清放大检视灯箱（覆盖 12 张实验阶段图 + 30 张模块操作图 = 42 张）
interface LightboxSlide {
  code: string
  title: string
  imgSrc: string
  caption: string
}

const allLightboxSlides = computed<LightboxSlide[]>(() => [
  ...FULL_12STAGE_EXPERIMENT.map((s) => ({
    code: s.badge,
    title: s.title,
    imgSrc: s.imgSrc,
    caption: s.liveResultSummary,
  })),
  ...MANUAL_MODULES_30.map((m) => ({
    code: m.code,
    title: `${m.domainLabel} · ${m.title}`,
    imgSrc: m.imgSrc,
    caption: `${m.summary}（共列出 ${m.controls.length} 项可用操作控件）`,
  })),
])

const lightboxIdx = ref<number>(-1)
const activeSlide = computed(() =>
  lightboxIdx.value >= 0 && lightboxIdx.value < allLightboxSlides.value.length
    ? allLightboxSlides.value[lightboxIdx.value]
    : null,
)

function openLightboxByImg(imgSrc: string) {
  const idx = allLightboxSlides.value.findIndex((s) => s.imgSrc === imgSrc)
  lightboxIdx.value = idx >= 0 ? idx : 0
}

function closeLightbox() {
  lightboxIdx.value = -1
}

function stepLightbox(delta: number) {
  if (lightboxIdx.value < 0) return
  const n = allLightboxSlides.value.length
  lightboxIdx.value = (lightboxIdx.value + delta + n) % n
}

function onKeydown(e: KeyboardEvent) {
  if (lightboxIdx.value < 0) return
  if (e.key === 'Escape') closeLightbox()
  else if (e.key === 'ArrowRight') stepLightbox(1)
  else if (e.key === 'ArrowLeft') stepLightbox(-1)
}

onMounted(() => window.addEventListener('keydown', onKeydown))
onUnmounted(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <div class="um-shell">
    <!-- ==================== 左侧常驻目录与控件速查栏 ==================== -->
    <aside class="um-toc">
      <div class="um-toc-inner">
        <div class="toc-group-title">用户手册总目录</div>
        <a href="#sec-intro" class="toc-item">00 · 平台定位与快速导航</a>
        <a href="#sec-video" class="toc-item accent">01 · 16章全流程高清视频 (1080p)</a>
        <a href="#sec-experiment" class="toc-item accent">02 · 树莓派4B 十二阶段实板实验</a>
        <a href="#sec-catalog" class="toc-item accent">03 · 30模块全部可用操作项详解</a>

        <div class="toc-search-box">
          <label class="toc-group-title" style="margin-bottom: 4px; display: block">
            检索任意按钮 / 控件 / 参数
          </label>
          <div class="tsb-row">
            <input
              v-model="controlQuery"
              type="text"
              placeholder="如：双游标、跳板机、@param、LaTeX..."
            />
            <button v-if="controlQuery" type="button" @click="controlQuery = ''">✕</button>
          </div>
        </div>

        <div class="toc-group-title" style="margin-top: 10px">六大功能域筛选</div>
        <a
          v-for="d in MANUAL_DOMAINS"
          :key="d.key"
          href="#sec-catalog"
          class="toc-cat-btn"
          :class="{ active: activeDomain === d.key }"
          @click="pickDomain(d.key); viewMode = 'list'"
        >
          <span>{{ d.shortLabel }}</span>
          <em>{{ d.count }}</em>
        </a>

        <div class="toc-group-title" style="margin-top: 12px">
          30 项功能模块直达 ({{ filteredModules.length }})
        </div>
        <div class="toc-op-scroll">
          <a
            v-for="m in filteredModules"
            :key="m.id"
            :href="`#${m.id}`"
            class="toc-op-link"
            :class="{ active: viewMode === 'single' && selectedModId === m.id }"
            @click="viewMode === 'single' ? focusSingleModule(m) : undefined"
          >
            <code>{{ m.code }}</code>
            <span>{{ m.title }}</span>
          </a>
        </div>
      </div>
    </aside>

    <!-- ==================== 右侧聚焦阅读主画布 ==================== -->
    <main class="um-main">
      <!-- 00. 顶部概览头 -->
      <section id="sec-intro" class="um-hero">
        <div class="uh-top">
          <div>
            <span class="uh-kicker">LAB-ORCHESTRATOR v0.3.0 · COMPLETE UI CONTROL REFERENCE &amp; 12-STAGE LIVE EXPERIMENT</span>
            <h1>嵌入式实时性与多核共享存储争用实验平台详尽用户手册</h1>
            <p class="uh-lead">
              本手册面向实验人员提供<strong>控件级（Control-Level）操作字典</strong>与<strong>完整实板科研闭环</strong>：① 按<strong>六大功能域拆分全部 30 个页面/子页签/弹窗模块（<code>M01–M30</code>）</strong>，以四列对照表逐一说明<strong>全部 {{ totalControlsCount }} 项可用操作控件的位置、触发手势、参数范围与执行效果</strong>；② 基于在线<strong>树莓派 4B（<code>Pi4-CortexA72</code>，PREEMPT_RT）</strong>完整呈现从硬件体检、GCC <code>-O0/-O2</code> 目标码预检、TIM 单通道解耦与 MuCoTest 三核异构五组配对实测（揭示 <code>η = 1.29×</code> 跨通道超线性耦合）、<code>2×4</code> 批量矩阵、多板 HIL 激光 SLAM 时限评估到论文矢量图与 LaTeX 交付的 <strong>12 阶段全流程实验</strong>；③ 配套 <strong>16 章节 1080p 中文字幕全流程实操演示视频</strong>。
            </p>
          </div>
          <div class="uh-actions">
            <template v-if="userStore.isLoggedIn">
              <router-link to="/contention" class="um-btn primary">进入多核干扰实验台 →</router-link>
              <router-link to="/boards" class="um-btn">开发板管理</router-link>
              <router-link :to="{ path: '/contention', query: { tab: 'batch' } }" class="um-btn">批量矩阵扫描</router-link>
              <router-link :to="{ path: '/contention', query: { tab: 'workbook' } }" class="um-btn">数据与十类科研图</router-link>
            </template>
            <template v-else>
              <router-link to="/login" class="um-btn primary">登录实验工作台 →</router-link>
            </template>
          </div>
        </div>

        <div class="uh-metrics-bar">
          <div>
            <strong>6 大域 · 30 个独立模块</strong>
            <span>零合并遗漏：涵盖登录/公网/词典/终端/日历/七步单测/CFG/拓扑/批跑/调参/多板/图表/CLI/脚本/AI/审计</span>
          </div>
          <div>
            <strong>{{ totalControlsCount }} 项可用操作控件全表</strong>
            <span>逐一列明每个按钮、下拉框、输入框、滑块、快捷键与双游标/十字准星交互手势</span>
          </div>
          <div>
            <strong>12 阶段树莓派 4B 对照实验</strong>
            <span>实测 Disparity (1.02×) vs BFS 单通道 (1.10×/1.35×/3.46×) → 三核异构 4.73× (η=1.29×)</span>
          </div>
          <div>
            <strong>16 章节 1080p 深度演示视频</strong>
            <span>约 4 分钟从容节奏，双行结构化中文字幕讲解每项操作与实机反馈，支持点击章节秒跳</span>
          </div>
        </div>
      </section>

      <!-- ==================== 01. 16 章节全流程 1080p 中文字幕演示视频 ==================== -->
      <section v-if="videoAvailable" id="sec-video" class="um-section">
        <div class="ums-head">
          <div>
            <span class="ums-no">SECTION 01 · FULL-OPERATION &amp; END-TO-END WORKFLOW VIDEO (1080p)</span>
            <h2>全功能操作项展示与树莓派 4B 十二阶段实板实验高清视频（16 章节 · 双行中文字幕）</h2>
          </div>
          <div class="ums-tools">
            <a
              href="/demo/lab_orchestrator_demo.mp4?v=7"
              download="Lab_Orchestrator_Full_Operations_1080p.mp4"
              class="um-btn"
            >
              下载 1080p MP4 视频
            </a>
          </div>
        </div>

        <div class="video-stage">
          <video
            ref="demoVideoRef"
            controls
            preload="metadata"
            poster="/demo/demo_poster.png?v=7"
            src="/demo/lab_orchestrator_demo.mp4?v=7"
            class="video-player"
            @error="videoAvailable = false"
          ></video>
        </div>

        <!-- 16 章节详细操作导览网格（点击任意卡片直接跳转视频对应秒数） -->
        <div class="vc-grid-head">
          <strong>视频 16 章节分段操作导引（点击任意章节卡片即可跳转至对应实操画面）</strong>
          <span>每个章节均同步标注对应的手册模块编号（M01–M30）与具体演示的界面操作项</span>
        </div>
        <div class="vc-detail-grid">
          <button
            v-for="ch in VIDEO_CHAPTERS_16"
            :key="ch.chNo"
            type="button"
            class="vcd-card"
            :class="{ active: activeChapterNo === ch.chNo }"
            @click="jumpToChapter(ch.time, ch.chNo)"
          >
            <div class="vcd-top">
              <span class="vcd-no">CH.{{ ch.chNo }} · {{ fmtTime(ch.time) }}</span>
              <code class="vcd-mod">{{ ch.moduleRange }}</code>
            </div>
            <strong class="vcd-title">{{ ch.title }}</strong>
            <span class="vcd-ops">{{ ch.operationsCovered }}</span>
          </button>
        </div>
      </section>

      <!-- ==================== 02. 树莓派 4B 十二阶段全流程实板对照实验演示 ==================== -->
      <section id="sec-experiment" class="um-section">
        <div class="ums-head">
          <div>
            <span class="ums-no">SECTION 02 · 12-STAGE COHESIVE LIVE HARDWARE EXPERIMENT</span>
            <h2>全流程实验效果演示：树莓派 4B 单通道解耦、三核异构超线性耦合、批量矩阵与 SLAM 系统级时限闭环</h2>
          </div>
          <div class="ums-tools">
            <div class="stage-filter">
              <button
                type="button"
                :class="{ active: activeExpStage === 0 }"
                @click="activeExpStage = 0"
              >
                全部 12 阶段连贯浏览
              </button>
              <button
                v-for="st in FULL_12STAGE_EXPERIMENT"
                :key="st.stageNo"
                type="button"
                :class="{ active: activeExpStage === st.stageNo }"
                @click="activeExpStage = st.stageNo"
              >
                {{ st.stageNo }}
              </button>
            </div>
          </div>
        </div>

        <!-- 实板实验核心发现四格摘要 -->
        <div class="exp-kpi-strip">
          <div class="eks-cell">
            <span>实测硬件与实时内核</span>
            <strong>Pi4-CortexA72 (PREEMPT_RT)</strong>
            <small>4核 1800MHz performance · LLC 1024KiB · 36.5~39.4°C</small>
          </div>
          <div class="eks-cell">
            <span>实板 GCC -O0 → -O2 预检</span>
            <strong>58 次栈溢出全部消除</strong>
            <small>指令 128→55 条 (-57%) · 校验和逐位一致</small>
          </div>
          <div class="eks-cell">
            <span>单通道线性加和 vs 三核异构</span>
            <strong class="danger">+288.6% → +371.9% (4.73×)</strong>
            <small>揭示 η = 1.29× 跨通道超线性耦合阻塞放大</small>
          </div>
          <div class="eks-cell">
            <span>2×4 矩阵 &amp; SLAM HIL 流水线</span>
            <strong>矩阵峰值 4.52× · SLAM 2.12×</strong>
            <small>SLAM E2E 38.08→80.90ms (HWM 83.20ms, S2瓶颈)</small>
          </div>
        </div>

        <!-- 12 阶段逐步详述卡片（每步均含：具体调用的操作项表 + 实机截图 + 定量机理结论） -->
        <div class="exp-timeline">
          <article
            v-for="st in displayedExpStages"
            :key="st.stageNo"
            class="exp-card"
          >
            <div class="ec-head-bar">
              <div class="ech-left">
                <span class="ec-badge">{{ st.badge }}</span>
                <span class="ec-phase">{{ st.phaseGroup }}</span>
                <h3>{{ st.title }}</h3>
              </div>
              <router-link :to="st.routeTo" class="ec-jump">{{ st.routeLabel }}</router-link>
            </div>

            <div class="ec-body-grid">
              <div class="ec-left-spec">
                <div class="ec-block">
                  <span class="ecb-label">1. 本阶段研究目的</span>
                  <p>{{ st.objective }}</p>
                </div>

                <div class="ec-block">
                  <span class="ecb-label">2. 本阶段依次调用的界面操作项与输入参数</span>
                  <table class="ctrl-mini-table">
                    <thead>
                      <tr>
                        <th style="width: 36%">操作控件 / 入口位置</th>
                        <th>具体执行动作与设定参数</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr v-for="(act, ai) in st.exactOperations" :key="ai">
                        <td><code>{{ act.control }}</code></td>
                        <td>{{ act.operation }}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                <div class="ec-block highlight">
                  <span class="ecb-label">3. 树莓派 4B 实机反馈与定量结论</span>
                  <p>{{ st.liveResultSummary }}</p>
                  <div class="ec-foot-row">
                    <code class="ec-metric-pill">{{ st.metricsHighlight }}</code>
                    <button type="button" class="btn-zoom-txt" @click="openLightboxByImg(st.imgSrc)">
                      放大检视 1080p 实机截图 ⊕
                    </button>
                  </div>
                </div>
              </div>

              <div class="ec-shot" @click="openLightboxByImg(st.imgSrc)">
                <img :src="st.imgSrc" :alt="st.title" loading="lazy" />
                <div class="ec-shot-bar">
                  <span>{{ st.badge }} · Pi4-CortexA72 实机运行界面快照</span>
                  <em>点击放大原图</em>
                </div>
              </div>
            </div>
          </article>
        </div>

        <!-- 实板定量对比表 1：五组单通道解耦与三核异构配对实测总表 -->
        <div class="exp-table-wrap">
          <div class="etw-title">
            <strong>定量成果表 A · 树莓派 4B 五组递进配对实测对比（计算型对照 + TIM 三单通道解耦 + MuCoTest 三核正交异构，6 轮全样本配对）</strong>
            <span>全部数据采自在线 Pi4-CortexA72 (/dev/shm 三相屏障同步计时)</span>
          </div>
          <table class="academic-table">
            <thead>
              <tr>
                <th>组别</th>
                <th>★CPU 0 受测程序</th>
                <th>后台核 (CPU 1~3) 干扰配置</th>
                <th class="num">单核 T<sub>solo</sub></th>
                <th class="num">同步开销 O<sub>sync</sub></th>
                <th class="num">并发均值 T<sub>corun</sub></th>
                <th class="num">实测最大 T<sub>max</sub></th>
                <th class="num">净争用延迟 ΔT (%)</th>
                <th class="num">减速比 IF</th>
                <th>统计判定与机理</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in LIVE_5RUN_COMPARISON_ROWS" :key="r.code">
                <td><strong>{{ r.code }}</strong></td>
                <td>{{ r.runName }}</td>
                <td><code>{{ r.bgConfig }}</code></td>
                <td class="num">{{ r.soloMs }}</td>
                <td class="num">{{ r.ovhMs }}</td>
                <td class="num strong">{{ r.corunMs }}</td>
                <td class="num">{{ r.wcetMs }}</td>
                <td class="num warn">{{ r.netDelay }}</td>
                <td class="num strong">{{ r.ifRatio }}</td>
                <td>{{ r.verdict }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <!-- 实板定量对比表 2：GCC -O0 vs -O2 目标码与争用表现表 -->
        <div class="exp-table-wrap" style="margin-top: 12px">
          <div class="etw-title">
            <strong>定量成果表 B · 树莓派 4B 实板 GCC -O0 vs -O2 编译目标码结构与三核争用耗时对照（bfs_csr_traverse, 2048 KiB）</strong>
            <span>通过「源码与 CFG 图解 → 目标码」实板 gcc -S 提取与同场配对实测</span>
          </div>
          <table class="academic-table">
            <thead>
              <tr>
                <th>编译优化等级</th>
                <th class="num">核心循环代码体积</th>
                <th class="num">总指令条数</th>
                <th>栈帧溢出访存 ([sp])</th>
                <th>内存 Load / Store 数</th>
                <th class="num">单核 T<sub>solo</sub></th>
                <th class="num">三核争用 T<sub>corun</sub></th>
                <th>功能输出校验和</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="g in LIVE_GCC_COMPARE_ROWS" :key="g.optLevel">
                <td><strong>{{ g.optLevel }}</strong></td>
                <td class="num">{{ g.codeBytes }}</td>
                <td class="num">{{ g.totalInsns }}</td>
                <td>{{ g.stackSpills }}</td>
                <td>{{ g.memOps }}</td>
                <td class="num">{{ g.soloMs }}</td>
                <td class="num strong">{{ g.corunMs }}</td>
                <td><code>{{ g.checksum }}</code></td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <!-- ==================== 03. 六大功能域 · 30 个功能模块 · 全部可用操作项详表 ==================== -->
      <section id="sec-catalog" class="um-section">
        <div class="ums-head">
          <div>
            <span class="ums-no">SECTION 03 · EXHAUSTIVE UI CONTROL &amp; OPERATION REFERENCE (M01 – M30)</span>
            <h2>六大功能域 · 30 个功能模块全部可用操作项详解（共 {{ totalControlsCount }} 项控件逐项说明）</h2>
          </div>
          <div class="ums-tools">
            <div class="inline-search">
              <input
                v-model="controlQuery"
                type="text"
                placeholder="筛选模块或操作控件名（如：双游标、跳板机、占空比、LaTeX）..."
              />
              <button v-if="controlQuery" type="button" @click="controlQuery = ''">清空</button>
            </div>
            <div class="mode-switch">
              <button
                type="button"
                :class="{ active: viewMode === 'list' }"
                @click="viewMode = 'list'"
              >
                列表展开浏览 ({{ filteredModules.length }})
              </button>
              <button
                type="button"
                :class="{ active: viewMode === 'single' }"
                @click="viewMode = 'single'"
              >
                单模块聚焦精读
              </button>
            </div>
          </div>
        </div>

        <!-- 六大功能域过滤栏 -->
        <div class="cat-filter-bar">
          <button
            v-for="d in MANUAL_DOMAINS"
            :key="d.key"
            type="button"
            class="cfb-btn"
            :class="{ active: activeDomain === d.key }"
            @click="pickDomain(d.key)"
          >
            <span>{{ d.label }}</span>
            <em>{{ d.count }}</em>
          </button>
        </div>

        <!-- 单模块聚焦模式下的模块选择胶囊条 -->
        <div v-if="viewMode === 'single'" class="single-op-strip">
          <button
            v-for="m in filteredModules"
            :key="m.id"
            type="button"
            class="sos-chip"
            :class="{ active: selectedModId === m.id }"
            @click="selectedModId = m.id"
          >
            <code>{{ m.code }}</code> {{ m.title }}
          </button>
        </div>

        <div v-if="displayedModules.length === 0" class="empty-match">
          未找到包含「{{ controlQuery }}」的模块或操作控件，请尝试其他关键词或点击<button type="button" @click="controlQuery = ''; activeDomain = 'ALL'">重置筛选条件</button>。
        </div>

        <!-- 模块操作项详单列表 -->
        <div v-else class="op-cards-stack">
          <article
            v-for="mod in displayedModules"
            :key="mod.id"
            :id="mod.id"
            class="mod-card"
          >
            <!-- 1. 模块标题与入口路径栏 -->
            <div class="mc-header">
              <div class="mch-left">
                <span class="mc-code">{{ mod.code }}</span>
                <span class="mc-dom">{{ mod.domainLabel }}</span>
                <span class="mc-entry">入口：{{ mod.entryPath }}</span>
                <kbd v-if="mod.shortcut" class="mc-kbd">快捷键 {{ mod.shortcut }}</kbd>
              </div>
              <router-link :to="mod.routeTo" class="um-btn sm">{{ mod.routeLabel }}</router-link>
            </div>

            <!-- 2. 上半区：左侧模块概述与标准步骤 + 右侧高清实机界面截图 -->
            <div class="mc-overview-grid">
              <div class="mco-text">
                <h3>{{ mod.title }}</h3>
                <p class="mco-summary">{{ mod.summary }}</p>

                <div class="mco-workflow">
                  <span class="mcow-title">标准操作流程（Step-by-Step）</span>
                  <ol>
                    <li v-for="(ws, wi) in mod.workflowSteps" :key="wi">{{ ws }}</li>
                  </ol>
                </div>

                <div class="mco-note">
                  <strong>实验与机制要点：</strong>{{ mod.keyNote }}
                </div>
              </div>

              <div class="mco-shot" @click="openLightboxByImg(mod.imgSrc)">
                <img :src="mod.imgSrc" :alt="mod.title" loading="lazy" />
                <div class="mco-shot-cap">
                  <span>{{ mod.code }} · 本页共包含 {{ mod.controls.length }} 项可用操作控件</span>
                  <em>点击放大高清原图 ⊕</em>
                </div>
              </div>
            </div>

            <!-- 3. 下半区：本模块全部可用操作项全表（4 列严谨对照表） -->
            <div class="mc-controls-wrap">
              <div class="mcc-head">
                <strong>{{ mod.code }} · 本界面全部可用操作项与交互手势清单（共 {{ mod.controls.length }} 项）</strong>
                <span>涵盖按钮、下拉选择器、数值输入框、复选开关、悬停气泡、拖拽手势与快捷键</span>
              </div>
              <table class="ctrl-ref-table">
                <thead>
                  <tr>
                    <th style="width: 22%">可用操作项 / 控件名称</th>
                    <th style="width: 23%">界面位置与触发方式</th>
                    <th style="width: 23%">可选枚举值 / 参数合法范围</th>
                    <th style="width: 32%">具体功能行为与界面 / 实板反馈</th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="(ctrl, ci) in mod.controls"
                    :key="ci"
                    :class="{ 'row-hit': controlRowHit(ctrl) }"
                  >
                    <td class="crt-name"><strong>{{ ctrl.name }}</strong></td>
                    <td>{{ ctrl.locationAndTrigger }}</td>
                    <td><code>{{ ctrl.optionsOrRange }}</code></td>
                    <td>{{ ctrl.effectAndFeedback }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </article>
        </div>
      </section>
    </main>

    <!-- ==================== 1080p 原图放大灯箱 (42 张全图支持键盘 ← / → / Esc) ==================== -->
    <div v-if="activeSlide" class="um-lightbox" @click.self="closeLightbox">
      <div class="uml-dialog">
        <div class="uml-top">
          <div>
            <span class="uml-code">{{ activeSlide.code }}</span>
            <strong>{{ activeSlide.title }}</strong>
          </div>
          <div class="uml-btns">
            <button type="button" @click="stepLightbox(-1)">← 上一张</button>
            <span class="uml-idx">{{ lightboxIdx + 1 }} / {{ allLightboxSlides.length }}</span>
            <button type="button" @click="stepLightbox(1)">下一张 →</button>
            <button type="button" class="close" @click="closeLightbox">关闭 (Esc)</button>
          </div>
        </div>
        <div class="uml-img-wrap">
          <img :src="activeSlide.imgSrc" :alt="activeSlide.title" />
        </div>
        <p class="uml-cap">{{ activeSlide.caption }}</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.um-shell {
  display: grid;
  grid-template-columns: 248px minmax(0, 1fr);
  gap: 20px;
  max-width: 1420px;
  margin: 0 auto;
  padding: 6px 8px 44px;
  color: #1f2a36;
}

/* 左侧常驻目录栏 */
.um-toc {
  position: relative;
}

.um-toc-inner {
  position: sticky;
  top: 12px;
  background: #fcfdfd;
  border: 1px solid #cfd8e1;
  border-radius: 4px;
  padding: 12px;
  max-height: calc(100vh - 70px);
  display: flex;
  flex-direction: column;
}

.toc-group-title {
  font-size: 11px;
  font-weight: 700;
  color: #5b6b7c;
  letter-spacing: 0.04em;
  padding-bottom: 5px;
  border-bottom: 1px solid #e3e9ef;
  margin-bottom: 5px;
}

.toc-item {
  display: block;
  font-size: 12.2px;
  color: #2c3a49;
  text-decoration: none;
  padding: 4.5px 6px;
  border-radius: 3px;
}

.toc-item:hover {
  background: #eef3f7;
  color: #1d3b4c;
}

.toc-item.accent {
  font-weight: 700;
  color: var(--rvs-accent);
}

.toc-search-box {
  margin-top: 10px;
  padding-top: 6px;
}

.tsb-row {
  display: flex;
  gap: 4px;
}

.tsb-row input {
  flex: 1;
  min-width: 0;
  padding: 5px 7px;
  font-size: 11.8px;
  border: 1px solid #c3cfd9;
  border-radius: 3px;
  background: #ffffff;
  color: #1f2a36;
}

.tsb-row button {
  padding: 4px 7px;
  font-size: 11px;
  border: 1px solid #c3cfd9;
  background: #f3f6f8;
  border-radius: 3px;
  cursor: pointer;
}

.toc-cat-btn {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 11.8px;
  color: #344454;
  text-decoration: none;
  padding: 4.5px 6px;
  border-radius: 3px;
}

.toc-cat-btn:hover,
.toc-cat-btn.active {
  background: #e5eef3;
  color: var(--rvs-accent-hover);
  font-weight: 600;
}

.toc-cat-btn em {
  font-style: normal;
  font-size: 11px;
  color: #607080;
  font-family: Consolas, monospace;
}

.toc-op-scroll {
  overflow-y: auto;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-right: 2px;
}

.toc-op-link {
  display: flex;
  align-items: baseline;
  gap: 5px;
  font-size: 11.3px;
  color: #465667;
  text-decoration: none;
  padding: 3.5px 5px;
  border-radius: 3px;
  line-height: 1.32;
}

.toc-op-link:hover,
.toc-op-link.active {
  background: #eef3f7;
  color: #1f2a36;
}

.toc-op-link code {
  font-size: 10.2px;
  color: var(--rvs-accent);
  font-weight: 700;
  flex-shrink: 0;
}

.toc-op-link span {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* 右侧主区 */
.um-main {
  display: flex;
  flex-direction: column;
  gap: 20px;
  min-width: 0;
}

.um-hero,
.um-section {
  background: #fcfdfd;
  border: 1px solid #cfd8e1;
  border-radius: 4px;
  padding: 18px 20px;
}

.uh-top {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 18px;
  padding-bottom: 14px;
  border-bottom: 1px solid #e2e8ee;
}

.uh-kicker {
  display: inline-block;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.06em;
  color: var(--rvs-accent);
  margin-bottom: 4px;
}

.uh-top h1 {
  font-size: 21px;
  line-height: 1.35;
  color: #18232e;
  margin-bottom: 7px;
}

.uh-lead {
  font-size: 13px;
  line-height: 1.66;
  color: #415060;
  max-width: 840px;
}

.uh-lead code {
  background: #eef3f7;
  padding: 1px 5px;
  border-radius: 3px;
  font-size: 12px;
  color: var(--rvs-accent-hover);
}

.uh-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  flex-shrink: 0;
}

.um-btn {
  display: inline-flex;
  align-items: center;
  padding: 6px 12px;
  font-size: 12.2px;
  font-weight: 600;
  color: #273849;
  background: #f3f6f8;
  border: 1px solid #c3cfd9;
  border-radius: 3px;
  text-decoration: none;
  cursor: pointer;
  white-space: nowrap;
}

.um-btn:hover {
  background: #e6eef3;
  border-color: #9fb2c3;
}

.um-btn.primary {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}

.um-btn.primary:hover {
  background: var(--rvs-accent-hover);
}

.um-btn.sm {
  padding: 4px 10px;
  font-size: 11.8px;
}

.uh-metrics-bar {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  padding-top: 13px;
}

.uh-metrics-bar > div {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding-right: 10px;
  border-right: 1px solid #e6ecf1;
}

.uh-metrics-bar > div:last-child {
  border-right: none;
}

.uh-metrics-bar strong {
  font-size: 13.5px;
  color: #1c2b39;
}

.uh-metrics-bar span {
  font-size: 11.6px;
  color: #5a6978;
  line-height: 1.45;
}

/* 章节通用头 */
.ums-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-end;
  gap: 14px;
  flex-wrap: wrap;
  padding-bottom: 11px;
  border-bottom: 1.5px solid var(--rvs-accent);
  margin-bottom: 14px;
}

.ums-no {
  display: block;
  font-size: 10.8px;
  font-weight: 700;
  letter-spacing: 0.06em;
  color: #56687a;
  margin-bottom: 2px;
}

.ums-head h2 {
  font-size: 16.5px;
  color: #18232e;
}

.ums-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

/* 01. 视频与 16 章节详细操作卡网格 */
.video-stage {
  background: #141c24;
  border: 1px solid #2c3b4b;
  border-radius: 4px;
  overflow: hidden;
  margin-bottom: 12px;
}

.video-player {
  display: block;
  width: 100%;
  max-height: 580px;
  aspect-ratio: 16 / 9;
  background: #0f161d;
}

.vc-grid-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
  font-size: 12.2px;
  color: #364758;
}

.vc-grid-head span {
  font-size: 11.4px;
  color: #607080;
}

.vc-detail-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
}

.vcd-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  text-align: left;
  gap: 3px;
  padding: 8px 10px;
  background: #f6f8fa;
  border: 1px solid #cfd8e1;
  border-radius: 3px;
  cursor: pointer;
  transition: border-color 0.14s, background 0.14s;
}

.vcd-card:hover,
.vcd-card.active {
  background: #e7f0f5;
  border-color: var(--rvs-accent);
}

.vcd-top {
  width: 100%;
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.vcd-no {
  font-size: 11px;
  font-weight: 700;
  color: var(--rvs-accent);
  font-family: Consolas, monospace;
}

.vcd-mod {
  font-size: 10.2px;
  padding: 1px 5px;
  background: #ffffff;
  border: 1px solid #cbd5df;
  border-radius: 2px;
  color: #485a6c;
}

.vcd-title {
  font-size: 12.2px;
  color: #1b2836;
  line-height: 1.35;
}

.vcd-ops {
  font-size: 11px;
  color: #566677;
  line-height: 1.4;
}

/* 02. 12 阶段实板实验演示 */
.stage-filter,
.mode-switch {
  display: inline-flex;
  border: 1px solid #c5d1dc;
  border-radius: 3px;
  overflow: hidden;
  background: #f4f7f9;
}

.stage-filter button,
.mode-switch button {
  padding: 4.5px 8px;
  font-size: 11.6px;
  color: #364656;
  background: transparent;
  border: none;
  border-right: 1px solid #d5dfe7;
  cursor: pointer;
}

.stage-filter button:last-child,
.mode-switch button:last-child {
  border-right: none;
}

.stage-filter button.active,
.mode-switch button.active {
  background: var(--rvs-accent);
  color: #ffffff;
  font-weight: 600;
}

.exp-kpi-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  padding: 10px 12px;
  background: #f4f7f9;
  border-top: 1px solid #cbd5df;
  border-bottom: 1px solid #cbd5df;
  margin-bottom: 14px;
}

.eks-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.eks-cell span {
  font-size: 11.2px;
  color: #5b6a79;
}

.eks-cell strong {
  font-size: 14.5px;
  color: #1a2734;
  font-family: Consolas, 'Segoe UI', sans-serif;
}

.eks-cell strong.danger {
  color: #9e4736;
}

.eks-cell small {
  font-size: 11px;
  color: #607080;
}

.exp-timeline {
  display: flex;
  flex-direction: column;
  gap: 14px;
  margin-bottom: 16px;
}

.exp-card {
  border: 1px solid #d4dde5;
  border-radius: 4px;
  background: #ffffff;
  overflow: hidden;
}

.ec-head-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  padding: 9px 14px;
  background: #f3f6f9;
  border-bottom: 1px solid #dce4ec;
}

.ech-left {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.ec-badge {
  display: inline-block;
  padding: 2px 7px;
  font-size: 10.8px;
  font-weight: 700;
  background: var(--rvs-accent);
  color: #ffffff;
  border-radius: 2px;
  letter-spacing: 0.04em;
}

.ec-phase {
  font-size: 11.2px;
  font-weight: 600;
  color: #526476;
}

.ech-left h3 {
  font-size: 14.2px;
  color: #192634;
}

.ec-jump {
  font-size: 12px;
  font-weight: 600;
  color: var(--rvs-accent);
  text-decoration: none;
  white-space: nowrap;
}

.ec-jump:hover {
  text-decoration: underline;
}

.ec-body-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 0.95fr);
  gap: 14px;
  padding: 12px 14px;
  align-items: start;
}

.ec-left-spec {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.ec-block {
  font-size: 12.4px;
  line-height: 1.56;
  color: #344353;
}

.ec-block.highlight {
  background: #f4f8fa;
  border-left: 3px solid var(--rvs-accent);
  padding: 8px 10px;
}

.ecb-label {
  display: block;
  font-size: 11.2px;
  font-weight: 700;
  color: #4f6072;
  margin-bottom: 4px;
}

.ctrl-mini-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 11.8px;
  border-top: 1px solid #aebdcb;
  border-bottom: 1px solid #aebdcb;
}

.ctrl-mini-table th {
  text-align: left;
  padding: 4px 7px;
  background: #f5f7f9;
  border-bottom: 1px solid #cfd8e1;
  color: #334455;
  font-weight: 700;
}

.ctrl-mini-table td {
  padding: 4.5px 7px;
  border-bottom: 1px solid #edf1f5;
  vertical-align: top;
  line-height: 1.45;
}

.ctrl-mini-table code {
  font-size: 11.2px;
  color: var(--rvs-accent-hover);
  font-weight: 600;
  background: #eef3f7;
  padding: 1px 4px;
  border-radius: 2px;
}

.ec-foot-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
  flex-wrap: wrap;
}

.ec-metric-pill {
  font-size: 11.3px;
  padding: 2.5px 7px;
  background: #ffffff;
  color: var(--rvs-accent-hover);
  border: 1px solid #c5d4df;
  border-radius: 3px;
  font-weight: 600;
}

.btn-zoom-txt {
  font-size: 11.8px;
  color: var(--rvs-accent);
  background: none;
  border: none;
  cursor: pointer;
  font-weight: 600;
}

.btn-zoom-txt:hover {
  text-decoration: underline;
}

.ec-shot,
.mco-shot {
  border: 1px solid #c8d3de;
  border-radius: 3px;
  overflow: hidden;
  background: #eef2f6;
  cursor: zoom-in;
}

.ec-shot img,
.mco-shot img {
  display: block;
  width: 100%;
  height: auto;
}

.ec-shot-bar,
.mco-shot-cap {
  display: flex;
  justify-content: space-between;
  padding: 5px 9px;
  font-size: 11.2px;
  color: #4f6070;
  background: #f5f8fa;
  border-top: 1px solid #dde5ec;
}

.ec-shot-bar em,
.mco-shot-cap em {
  font-style: normal;
  color: var(--rvs-accent);
  font-weight: 600;
}

/* 三线表 */
.exp-table-wrap {
  margin-top: 6px;
}

.etw-title {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 6px;
  font-size: 12.4px;
  color: #243342;
}

.etw-title span {
  font-size: 11.3px;
  color: #5c6c7c;
}

.academic-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
  border-top: 1.5px solid #2c3e50;
  border-bottom: 1.5px solid #2c3e50;
}

.academic-table th {
  text-align: left;
  padding: 6px 8px;
  font-weight: 700;
  color: #243342;
  background: #f5f8fa;
  border-bottom: 1px solid #94a3b8;
}

.academic-table td {
  padding: 5.5px 8px;
  border-bottom: 1px solid #e7edf2;
  color: #2f3e4d;
  line-height: 1.42;
}

.academic-table td code {
  font-size: 11.2px;
  background: #f2f5f8;
  padding: 1px 4px;
  border-radius: 2px;
}

.academic-table th.num,
.academic-table td.num {
  text-align: right;
  font-family: Consolas, monospace;
}

.academic-table td.strong {
  font-weight: 700;
  color: #18232e;
}

.academic-table td.warn {
  color: #9e4736;
  font-weight: 700;
}

/* 03. 30 模块全部可用操作项详表 */
.inline-search {
  display: inline-flex;
  gap: 4px;
}

.inline-search input {
  width: 280px;
  padding: 4.5px 9px;
  font-size: 12px;
  border: 1px solid #c3cfd9;
  border-radius: 3px;
  background: #ffffff;
}

.inline-search button {
  padding: 4.5px 8px;
  font-size: 11.5px;
  border: 1px solid #c3cfd9;
  background: #f3f6f8;
  border-radius: 3px;
  cursor: pointer;
}

.cat-filter-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 12px;
}

.cfb-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5.5px 10px;
  font-size: 12px;
  color: #2f4050;
  background: #f4f7f9;
  border: 1px solid #cbd6e0;
  border-radius: 3px;
  cursor: pointer;
}

.cfb-btn em {
  font-style: normal;
  font-size: 11px;
  color: #5f7080;
  font-family: Consolas, monospace;
}

.cfb-btn.active {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
  font-weight: 600;
}

.cfb-btn.active em {
  color: #dbe8ef;
}

.single-op-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  padding: 8px 10px;
  background: #f5f8fa;
  border: 1px solid #d5dfe7;
  border-radius: 3px;
  margin-bottom: 12px;
}

.sos-chip {
  padding: 4px 8px;
  font-size: 11.6px;
  background: #ffffff;
  border: 1px solid #cbd5df;
  border-radius: 3px;
  color: #344454;
  cursor: pointer;
}

.sos-chip code {
  font-weight: 700;
  color: var(--rvs-accent);
}

.sos-chip.active {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}

.sos-chip.active code {
  color: #ffffff;
}

.empty-match {
  padding: 24px;
  text-align: center;
  font-size: 13px;
  color: #526273;
  background: #f6f9fb;
  border: 1px dashed #c5d1dc;
  border-radius: 4px;
}

.empty-match button {
  margin-left: 6px;
  padding: 3px 9px;
  border: 1px solid var(--rvs-accent);
  background: var(--rvs-accent);
  color: #ffffff;
  border-radius: 3px;
  cursor: pointer;
}

.op-cards-stack {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.mod-card {
  border: 1px solid #cbd6e0;
  border-radius: 4px;
  background: #ffffff;
  overflow: hidden;
}

.mc-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  padding: 8px 14px;
  background: #f1f5f8;
  border-bottom: 1px solid #d5dfe7;
  flex-wrap: wrap;
}

.mch-left {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.mc-code {
  padding: 2px 8px;
  font-size: 11.5px;
  font-weight: 700;
  background: var(--rvs-accent);
  color: #ffffff;
  border-radius: 2px;
  font-family: Consolas, monospace;
}

.mc-dom {
  font-size: 11.6px;
  font-weight: 700;
  color: #36495c;
}

.mc-entry {
  font-size: 11.5px;
  color: #526476;
  background: #ffffff;
  border: 1px solid #cfd8e1;
  padding: 1.5px 7px;
  border-radius: 2px;
}

.mc-kbd {
  font-size: 11px;
  padding: 1.5px 6px;
  background: #273849;
  color: #ffffff;
  border-radius: 2px;
  font-family: Consolas, monospace;
}

.mc-overview-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.05fr) minmax(0, 0.95fr);
  gap: 16px;
  padding: 13px 14px;
  align-items: start;
  border-bottom: 1px solid #e3eaf0;
}

.mco-text {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.mco-text h3 {
  font-size: 15.5px;
  color: #18232e;
}

.mco-summary {
  font-size: 12.7px;
  line-height: 1.6;
  color: #3d4d5d;
}

.mco-workflow {
  background: #f7f9fb;
  border: 1px solid #dde5ed;
  border-radius: 3px;
  padding: 8px 11px;
}

.mcow-title {
  display: block;
  font-size: 11.3px;
  font-weight: 700;
  color: var(--rvs-accent);
  margin-bottom: 4px;
}

.mco-workflow ol {
  padding-left: 17px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12.2px;
  line-height: 1.52;
  color: #2f3e4d;
}

.mco-note {
  font-size: 12px;
  line-height: 1.5;
  color: #465667;
  padding: 6px 10px;
  background: #f3f7fa;
  border-left: 3px solid #6c8ca1;
}

/* 可用操作项四列详表 */
.mc-controls-wrap {
  padding: 11px 14px 14px;
  background: #fcfdfe;
}

.mcc-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 7px;
  font-size: 12.3px;
  color: #1e2d3b;
}

.mcc-head span {
  font-size: 11.3px;
  color: #607080;
}

.ctrl-ref-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.1px;
  border-top: 1.5px solid var(--rvs-accent);
  border-bottom: 1.5px solid var(--rvs-accent);
}

.ctrl-ref-table th {
  text-align: left;
  padding: 6px 8px;
  background: #f3f6f9;
  border-bottom: 1px solid #9fb0c0;
  color: #223242;
  font-weight: 700;
}

.ctrl-ref-table td {
  padding: 6px 8px;
  border-bottom: 1px solid #e7edf2;
  color: #2e3d4c;
  vertical-align: top;
  line-height: 1.5;
}

.ctrl-ref-table tr:hover td {
  background: #f6f9fc;
}

.ctrl-ref-table tr.row-hit td {
  background: #fff9e8;
}

.crt-name strong {
  color: #1b3648;
  font-size: 12.2px;
}

.ctrl-ref-table td code {
  font-size: 11.3px;
  background: #eff4f8;
  color: var(--rvs-accent-hover);
  padding: 1.5px 5px;
  border-radius: 2px;
  word-break: break-word;
}

/* 灯箱 */
.um-lightbox {
  position: fixed;
  inset: 0;
  z-index: 9999;
  background: rgba(16, 24, 32, 0.82);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
}

.uml-dialog {
  background: #fcfdfd;
  border: 1px solid #9fb0c0;
  border-radius: 4px;
  max-width: 1320px;
  width: 100%;
  max-height: 94vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.uml-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 10px 14px;
  background: #eef3f7;
  border-bottom: 1px solid #cfd8e1;
}

.uml-code {
  display: inline-block;
  padding: 2px 7px;
  margin-right: 8px;
  font-size: 11px;
  font-weight: 700;
  background: var(--rvs-accent);
  color: #ffffff;
  border-radius: 2px;
}

.uml-btns {
  display: flex;
  align-items: center;
  gap: 6px;
}

.uml-btns button {
  padding: 4px 10px;
  font-size: 12px;
  background: #ffffff;
  border: 1px solid #c2ced9;
  border-radius: 3px;
  cursor: pointer;
}

.uml-btns button.close {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}

.uml-idx {
  font-size: 11.5px;
  color: #556575;
  font-family: Consolas, monospace;
  padding: 0 4px;
}

.uml-img-wrap {
  overflow: auto;
  background: #1a242f;
  text-align: center;
}

.uml-img-wrap img {
  max-width: 100%;
  max-height: calc(94vh - 96px);
  display: block;
  margin: 0 auto;
}

.uml-cap {
  padding: 8px 14px;
  font-size: 12.2px;
  color: #364656;
  background: #f6f9fb;
  border-top: 1px solid #dde5ec;
}

@media (max-width: 1120px) {
  .um-shell {
    grid-template-columns: 1fr;
  }
  .um-toc {
    display: none;
  }
  .ec-body-grid,
  .mc-overview-grid {
    grid-template-columns: 1fr;
  }
  .uh-metrics-bar,
  .exp-kpi-strip,
  .vc-detail-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
