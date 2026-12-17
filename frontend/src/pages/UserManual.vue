<script setup lang="ts">
import { ref } from 'vue'
import { useUserStore } from '../store'

const userStore = useUserStore()

const activePhenomenon = ref<'cancel' | 'masking' | 'hetero'>('cancel')
const activeGuideTab = ref<'protocol' | 'coding' | 'node' | 'error'>('protocol')

const demoVideoRef = ref<HTMLVideoElement | null>(null)
const videoAvailable = ref(true)

const demoChapters = [
  { time: 0.0, label: '01 总览与硬件节点探测 (00:00)' },
  { time: 10.0, label: '02 排期日历与时段预约 (00:10)' },
  { time: 16.2, label: '03 原语图谱、ARM64汇编与参数高亮 (00:16)' },
  { time: 32.6, label: '04 TIM流程实板多核干扰测量 (00:32)' },
  { time: 53.2, label: '05 TIM通道耦合与多核时序报告 (00:53)' },
  { time: 63.0, label: '06 批量干扰矩阵批跑 (01:03)' },
  { time: 69.4, label: '07 C基准库定制与自动调参 (01:09)' },
  { time: 80.1, label: '08 数据总库、透视与九类图表 (01:20)' },
  { time: 91.1, label: '09 Linux CLI命令行与反汇编 (01:31)' },
  { time: 99.2, label: '10 流水线·AI诊断·权限审计 (01:39)' },
]

function jumpToChapter(sec: number) {
  const el = demoVideoRef.value
  if (!el) return
  el.currentTime = sec
  el.play().catch(() => {})
}

const instrumentSpecs = [
  {
    module: '计时与同步机制',
    spec: 'CLOCK_MONOTONIC_RAW + pthread_barrier_t + CPU 亲和性硬绑定 (CPU_SET)',
    detail: '每轮实验连续执行 Phase I (单核基线 T_solo)、Phase II (空转屏障同步开销 O_sched) 与 Phase III (多核并发 T_corun)。',
  },
  {
    module: '净争用与高水位统计',
    spec: 'ΔT = max(0, T_corun − O_sched − T_solo) · HWM 观测上界 · Bootstrap 95% CI',
    detail: '支持去极值配对 t 检验、Wilcoxon 符号秩检验、P50/P95/P99 分位数剖面与高水位观测上界 (HWM) 记录。',
  },
  {
    module: 'HEM / PMU 硬件事件探针',
    spec: '独立后置采样 (--pmu-solo / --pmu-corun) + 主从总线与截断事务路径交集模型',
    detail: '在主计时循环完成后独立运行 perf stat -C 0，零侵入主计时精度；量化 bus₁/bus₂、MMU/TLB、LLC 与 DRAM 存储体争用占比。',
  },
  {
    module: '干扰原语与左右对照定制',
    spec: '8 类存储通道原语 + C 基准程序库 + 双栏行级差异高亮对照编辑器',
    detail: '所有原语与自定义 C 代码均配备参数联动的 SVG 访存几何图解；程序库与完整 C11 源码均支持左基准右修改稿对照。',
  },
  {
    module: '节点排他锁与快速熔断',
    spec: '硬件排他锁静默保护 + 单次快速失败熔断 (retries = 0)',
    detail: '实验锁定期自动暂停服务端 20s 周期 SSH 遥测轮询以消除背景噪声；节点离线或认证异常单次报错并停止重试。',
  },
]
</script>

<template>
  <div class="lab-manual">
    <!-- 1. 顶部实验平台技术说明栏 -->
    <section class="doc-header card">
      <div class="dh-top">
        <div>
          <div class="doc-code">DOCUMENTATION // MULTICORE SHARED-MEMORY CONTENTION TESTBED</div>
          <h1>嵌入式多核共享存储争用实验规程与平台技术文档</h1>
          <p class="doc-lead">
            本系统面向嵌入式多核处理器共享存储争用（Shared LLC、一致性互连总线、内存控制器队列、DRAM 行缓冲与 MMU/TLB 页表）的受控实验测量、代码敏感度对照分析与测试套件合成研究。
          </p>
        </div>

        <div class="dh-links">
          <template v-if="userStore.isLoggedIn">
            <router-link to="/contention" class="doc-btn primary">打开多核争用实验台</router-link>
            <router-link to="/contention?tab=autotune" class="doc-btn">C 基准库与自动调参</router-link>
            <router-link to="/contention?tab=analytics" class="doc-btn">资源拓扑与统计报告</router-link>
            <router-link to="/boards" class="doc-btn">硬件节点控制台</router-link>
          </template>
          <template v-else>
            <router-link to="/login" class="doc-btn primary">登录实验控制台</router-link>
          </template>
        </div>
      </div>

      <!-- 技术规格简表 -->
      <div class="spec-table-wrap">
        <table class="spec-table">
          <thead>
            <tr>
              <th style="width: 190px">实验子系统</th>
              <th style="width: 390px">测量与建模规范</th>
              <th>工程实现细节</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in instrumentSpecs" :key="row.module">
              <td><strong>{{ row.module }}</strong></td>
              <td class="mono-cell">{{ row.spec }}</td>
              <td>{{ row.detail }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 2. 实机操作工作流演示录像 -->
    <section v-if="videoAvailable" class="doc-section card">
      <div class="sec-hd-row">
        <div>
          <div class="doc-code">OPERATION WALKTHROUGH // 1080P RECORDING</div>
          <h2>实验台全功能点与 TIM 多核干扰测量实机操作录像（含简明中文字幕）</h2>
          <p>完整覆盖全站 10 大模块：节点探测、排期预约、九类原语与 ARM64 汇编/参数高亮、参考 TIM 四步流程的树莓派 4 实板争用测量、通道耦合报告、批量矩阵批跑、自动调参、数据总库九类图表、Linux CLI 终端及权限审计</p>
        </div>
        <a
          href="/demo/lab_orchestrator_demo.mp4?v=4"
          download="Lab_Orchestrator_Full_Walkthrough_TIM.mp4"
          class="doc-btn"
        >
          下载 MP4 录像文件
        </a>
      </div>

      <div class="chapter-strip">
        <button
          v-for="ch in demoChapters"
          :key="ch.label"
          type="button"
          class="ch-btn"
          @click="jumpToChapter(ch.time)"
        >
          {{ ch.label }}
        </button>
      </div>

      <div class="video-box">
        <video
          ref="demoVideoRef"
          controls
          preload="metadata"
          poster="/demo/demo_poster.png?v=4"
          src="/demo/lab_orchestrator_demo.mp4?v=4"
          class="video-el"
          @error="videoAvailable = false"
        ></video>
      </div>
    </section>

    <!-- 3. 受控实测多核争用典型现象参考数据 -->
    <section class="doc-section card">
      <div class="sec-hd">
        <div class="doc-code">EMPIRICAL REFERENCE // CORTEX-A72 @ 1800MHZ, C_LLC = 1024 KIB</div>
        <h2>多核共享存储争用三类典型受控实测现象</h2>
        <p>以下受控测量数据采集自 Raspberry Pi 4B（锁定 performance 定频，输入预置 /dev/shm，8 轮去极值配对采样）</p>
      </div>

      <div class="tab-bar">
        <button :class="{ active: activePhenomenon === 'cancel' }" @click="activePhenomenon = 'cancel'">
          现象 A // 单核加速在多核争用下被抵消 (79.2%)
        </button>
        <button :class="{ active: activePhenomenon === 'masking' }" @click="activePhenomenon = 'masking'">
          现象 B // 主存控制器饱和引发的参数掩蔽 (&lt;3.0%)
        </button>
        <button :class="{ active: activePhenomenon === 'hetero' }" @click="activePhenomenon = 'hetero'">
          现象 C // 同构写流与异构多通道敏感度差异
        </button>
      </div>

      <div v-if="activePhenomenon === 'cancel'" class="phenom-grid">
        <div class="ph-text">
          <h3>双目视差基准 <code>disparity</code> 窗口规约循环局部复用修改</h3>
          <p>
            对滑动窗口循环实施寄存器与缓存复用修改后，单核隔离耗时 <code>T_solo</code> 由 <code>17.53 ms</code> 降至 <code>11.73 ms</code>（单核净收益 <code>-5.80 ms</code>）。但在后台三核并发缓存写驱逐下，修改版的净多核争用延迟 <code>ΔT</code> 由 <code>+4.38 ms</code> 增至 <code>+8.97 ms</code>（净干扰增量差 <code>δI = +4.59 ms</code>），抵消了 <code>79.2%</code> 的单核优化收益。
          </p>
        </div>
        <table class="data-table">
          <thead>
            <tr>
              <th>受测程序版本与运行条件</th>
              <th>T<sub>solo</sub> (ms)</th>
              <th>ΔT<sub>net</sub> (ms)</th>
              <th>T<sub>corun</sub> (ms)</th>
              <th>IF (×)</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>原版 (Original) · Solo / 3-Core Cache</td>
              <td class="num">17.53</td>
              <td class="num">+4.38</td>
              <td class="num">21.91</td>
              <td class="num">1.250×</td>
            </tr>
            <tr>
              <td>局部复用修改版 · Solo / 3-Core Cache</td>
              <td class="num">11.73</td>
              <td class="num warn">+8.97</td>
              <td class="num">20.70</td>
              <td class="num warn">1.765×</td>
            </tr>
            <tr class="summary-row">
              <td>版本间差分 (Modified − Original)</td>
              <td class="num ok">-5.80 ms</td>
              <td class="num warn">δI = +4.59 ms</td>
              <td class="num">-1.21 ms</td>
              <td class="num">收益抵消 79.2%</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="activePhenomenon === 'masking'" class="phenom-grid">
        <div class="ph-text">
          <h3>内存控制器队列饱和区的单参数变化掩蔽效应</h3>
          <p>
            当 CPU 1 与 CPU 2 运行 <code>2048 KiB (2×C_LLC)</code> 连续写流打满内存控制器队列后，将 CPU 3 的缓存访问步长扩大 <code>64×</code>（<code>64B → 4096B</code>），CPU 0 共运行耗时仅变动 <code>-2.72%</code>，低于 <code>τ = 3.0%</code> 可观测显著性阈值；而在 <code>0.5×C_LLC</code> 未饱和基准点上，相同单参数变化产生 <code>+18.4% (p &lt; 0.01)</code> 的清晰可观测跳变。
          </p>
        </div>
        <table class="data-table">
          <thead>
            <tr>
              <th>背景工作点状态 (CPU 1 &amp; CPU 2)</th>
              <th>CPU 3 单参数变更</th>
              <th>观测相对耗时差</th>
              <th>统计显著性判定</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>2×2048 KiB 连续写 (总线已饱和)</td>
              <td class="num">Stride 64B → 4096B</td>
              <td class="num">-2.72%</td>
              <td class="num">MASKED (&lt; 3.0%, p &gt; 0.05)</td>
            </tr>
            <tr>
              <td>2×512 KiB 缓存内工作点 (未饱和)</td>
              <td class="num">Stride 64B → 4096B</td>
              <td class="num warn">+18.40%</td>
              <td class="num ok">OBSERVABLE (p &lt; 0.01)</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="activePhenomenon === 'hetero'" class="phenom-grid">
        <div class="ph-text">
          <h3>跨页与非连续寻址负载对多通道异构争用的依赖</h3>
          <p>
            单一同构高带宽 <code>cache</code> 连续写主要施压末级缓存容量与回写队列；而对跨数百物理页的嵌入式键值存储（如 B+Tree / 哈希索引）或图遍历算法，需要同时引入 <code>row_buffer</code>（同 Bank 跨行预充电冲突）与 <code>tlb</code>（<code>+4096B</code> 页表遍历）异构组合才能暴露页表与行缓冲耦合退化。
          </p>
        </div>
        <table class="data-table">
          <thead>
            <tr>
              <th>干扰核分配</th>
              <th>植入原语</th>
              <th>主要受冲击共享部件</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td class="num">CPU 1</td>
              <td><code>cache</code> (1×C_LLC, +64B, WRITE)</td>
              <td>Shared LLC 缓存集路替换 + 脏行回写队列 (WBQ)</td>
            </tr>
            <tr>
              <td class="num">CPU 2</td>
              <td><code>row_buffer</code> (2×C_LLC, +8192B)</td>
              <td>DRAM 同 Bank 单行缓冲器 Precharge / Activate 状态机</td>
            </tr>
            <tr>
              <td class="num">CPU 3</td>
              <td><code>tlb</code> (2048 KiB / 512 Pages, +4096B)</td>
              <td>共享 L2 dTLB + 硬件四级页表遍历器 (PGD→PTE)</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 4. 实验室标准操作规程 (SOP) 与代码接口规范 -->
    <section class="doc-section card">
      <div class="sec-hd">
        <div class="doc-code">STANDARD OPERATING PROCEDURE // REFERENCE</div>
        <h2>标准实验操作规程与 C11 植入接口规范</h2>
      </div>

      <div class="tab-bar">
        <button :class="{ active: activeGuideTab === 'protocol' }" @click="activeGuideTab = 'protocol'">
          01 // 实验测量流程规程
        </button>
        <button :class="{ active: activeGuideTab === 'coding' }" @click="activeGuideTab = 'coding'">
          02 // C11 被测与干扰代码接口
        </button>
        <button :class="{ active: activeGuideTab === 'node' }" @click="activeGuideTab = 'node'">
          03 // 节点维护与定频温控要求
        </button>
        <button :class="{ active: activeGuideTab === 'error' }" @click="activeGuideTab = 'error'">
          04 // 噪声控制与异常熔断排查
        </button>
      </div>

      <div v-if="activeGuideTab === 'protocol'" class="sop-grid">
        <div class="sop-box">
          <div class="sop-step">STEP 01 · 节点检查与排他锁定</div>
          <p>在「硬件节点」页确认目标开发板处于 <code>ONLINE</code>、<code>governor = performance</code> 且芯片温度 <code>&lt; 65°C</code>。多成员共用实验台时，先在「排期日历」预约时段或加排他锁（实验运行期间系统自动加锁并静默后台巡检）。</p>
        </div>
        <div class="sop-box">
          <div class="sop-step">STEP 02 · 基准库定制或批量调参</div>
          <p>在「多核争用台 → 02 C 基准程序库与多核自动调参」勾选受测 C 基准集（支持通过左右对照编辑器修改 C 循环并查看实时访存图解），运行自动调参获取演化收敛轨迹、减速矩阵与 Top-K 配置集。</p>
        </div>
        <div class="sop-box">
          <div class="sop-step">STEP 03 · 逐核精测与高水位剖面采集</div>
          <p>将优选配置载入「01 逐核干扰注入与配对精测」，按需展开各核代码机理图解或对照定制完整 C11 源码，设定配对轮次 <code>N ≥ 8</code>（可选勾选采集 HEM/perf PMU）下发实板执行。</p>
        </div>
        <div class="sop-box">
          <div class="sop-step">STEP 04 · 资源拓扑定位与报表导出</div>
          <p>检视三相同步并发时序剖面、观测高水位（HWM）统计表及 HEM/PMU 主从资源争用路径图，并在「03 硬件资源拓扑与统计评估报告」导出 CSV 原始样本或 LaTeX <code>booktabs</code> 三线表。</p>
        </div>
      </div>

      <div v-if="activeGuideTab === 'coding'" class="coding-spec">
        <p class="cs-intro">
          所有内嵌 C 代码片段均由平台自动包裹进 C11 多线程栅栏同步与 <code>pthread_setaffinity_np</code> 亲和性绑定框架中，下发至板端内存盘 <code>/dev/shm</code> 以 <code>gcc -O2 -std=c11 -pthread</code> 编译运行：
        </p>
        <div class="code-two-col">
          <div class="code-panel">
            <div class="cp-head">CPU 0 受测代码上下文变量 (custom_c / 程序库 c_snippet)</div>
            <pre>/* 预分配 4096B 页对齐缓冲区:
 *   uint8_t *vbuf     : 受测工作集首地址
 *   size_t   vlen     : 工作集字节长度 (working_set_kb * 1024)
 *   size_t   rep      : 当前内层迭代序号
 *   uint64_t checksum : 易失累加器，防止 -O2 死代码消除 */
for (size_t i = 0; i + 64 &lt; vlen; i += 64) {
    vbuf[i] = (uint8_t)(vbuf[i] + vbuf[i + 32] + 1u);
    checksum += vbuf[i];
}</pre>
          </div>
          <div class="code-panel">
            <div class="cp-head">CPU 1..N 干扰核上下文变量 (干扰核 custom_c)</div>
            <pre>/* 该干扰核私有 4096B 页对齐缓冲区:
 *   uint8_t *buf  : 当前干扰核独立工作集首地址
 *   size_t   len  : 该核设定工作集字节数
 *   uint64_t sink : 防编译器优化消除累加器 */
for (size_t off = 0; off + 128 &lt; len; off += 8192) {
    buf[off] ^= 0x3Cu;
    buf[off + 64] += 1u;
    sink += buf[off] + buf[off + 64];
}</pre>
          </div>
        </div>
      </div>

      <div v-if="activeGuideTab === 'node'" class="sop-grid">
        <div class="sop-box">
          <div class="sop-step">SSH Config 自动同步</div>
          <p>在运行后端的实验主机配置好 <code>~/.ssh/config</code> 公钥免密登录后，服务端自动发现节点并采集 CPU 核心数、微架构型号、<code>C_LLC</code> 容量与内核版本。</p>
        </div>
        <div class="sop-box">
          <div class="sop-step">定频与温控基线要求</div>
          <p>为避免 DVFS 动态调频与温控降频污染配对计时，实验前应将板端 CPUFreq 锁定为 <code>performance</code> 模式，并保持芯片温度低于 <code>65°C</code>，所有读写文件置于内存文件系统 <code>/dev/shm</code>。</p>
        </div>
      </div>

      <div v-if="activeGuideTab === 'error'" class="sop-grid">
        <div class="sop-box">
          <div class="sop-step">单次快速失败与自动熔断</div>
          <p>当开发板断电、路由不可达、未返回 <code>SSH-2.0</code> 握手头（例如被主机虚拟网卡拦截）或板端 <code>gcc</code> 编译报错时，系统单次立即返回精确根因并熔断后台重试，绝不循环重连阻塞工作台。</p>
        </div>
        <div class="sop-box">
          <div class="sop-step">外部背景负载告警与排查</div>
          <p>当节点 1 分钟 <code>Load Average ≥ 0.8</code> 时，实验台自动弹出外部负载提示；可通过「诊断助手」或 SSH 终端检查板端是否有遗留进程占用 CPU 核心。</p>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.lab-manual { display: flex; flex-direction: column; gap: 14px; }
.card { background: #ffffff; border: 1px solid #cfd7e3; border-radius: 4px; padding: 16px 18px; }
.doc-header { border-top: 3px solid #1e3a5f; }
.doc-code { font-family: 'Consolas', monospace; font-size: 10px; font-weight: 700; letter-spacing: 0.8px; color: #64748b; margin-bottom: 3px; }
.dh-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 18px; flex-wrap: wrap; margin-bottom: 14px; }
.dh-top h1 { font-size: 20px; color: #0f172a; margin-bottom: 6px; font-weight: 700; }
.doc-lead { font-size: 13px; color: #334155; line-height: 1.6; max-width: 820px; }

.dh-links { display: flex; gap: 6px; flex-wrap: wrap; }
.doc-btn { text-decoration: none; background: #f8fafc; border: 1px solid #94a3b8; color: #1e293b; padding: 6px 12px; border-radius: 3px; font-size: 12px; font-weight: 600; white-space: nowrap; }
.doc-btn:hover { background: #eef2f6; }
.doc-btn.primary { background: #1e3a5f; border-color: #1e3a5f; color: #ffffff; }
.doc-btn.primary:hover { background: #152a45; }

.spec-table-wrap { overflow-x: auto; }
.spec-table, .data-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.spec-table th, .spec-table td, .data-table th, .data-table td { border: 1px solid #cfd7e3; padding: 7px 10px; text-align: left; line-height: 1.5; }
.spec-table th, .data-table th { background: #f1f5f9; color: #1e293b; font-weight: 700; font-size: 11.5px; }
.mono-cell { font-family: 'Consolas', 'Microsoft YaHei', sans-serif; color: #0f172a; font-weight: 600; background: #fafcff; }

.sec-hd-row { display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; flex-wrap: wrap; margin-bottom: 10px; }
.sec-hd { margin-bottom: 12px; }
.doc-section h2 { font-size: 16.5px; color: #0f172a; margin-bottom: 3px; font-weight: 700; }
.doc-section p { font-size: 12.5px; color: #475569; }

.chapter-strip { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
.ch-btn { background: #f8fafc; border: 1px solid #cbd5e1; color: #1e293b; font-size: 11.5px; font-weight: 600; padding: 5px 10px; border-radius: 3px; cursor: pointer; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.ch-btn:hover { background: #1e3a5f; border-color: #1e3a5f; color: #ffffff; }
.video-box { border: 1px solid #334155; border-radius: 3px; overflow: hidden; background: #0b111e; }
.video-el { width: 100%; max-height: 600px; display: block; }

.tab-bar { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 12px; border-bottom: 1px solid #cbd5e1; padding-bottom: 8px; }
.tab-bar button { background: #f8fafc; border: 1px solid #cbd5e1; color: #334155; padding: 6px 12px; border-radius: 3px; font-size: 12px; font-weight: 600; cursor: pointer; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.tab-bar button.active { background: #1e3a5f; border-color: #1e3a5f; color: #fff; }

.phenom-grid { display: grid; grid-template-columns: 1fr 1.15fr; gap: 16px; align-items: start; }
.ph-text h3 { font-size: 14.5px; color: #0f172a; margin-bottom: 6px; }
.ph-text p { font-size: 12.5px; line-height: 1.65; color: #334155; }
.ph-text code, .sop-box code, .cs-intro code { background: #f1f5f9; border: 1px solid #cbd5e1; padding: 0 5px; border-radius: 2px; font-family: 'Consolas', monospace; font-size: 11.5px; color: #0f172a; }
.data-table td.num { text-align: right; font-family: 'Consolas', monospace; white-space: nowrap; }
.data-table td.warn { color: #991b1b; font-weight: 700; }
.data-table td.ok { color: #0f766e; font-weight: 700; }
.summary-row { background: #f8fafc; font-weight: 600; }

.sop-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; }
.sop-box { border: 1px solid #d5dbe3; border-left: 3px solid #1e3a5f; border-radius: 3px; padding: 11px 14px; background: #fafcff; }
.sop-step { font-family: 'Consolas', 'Microsoft YaHei', sans-serif; font-size: 12px; font-weight: 700; color: #0f172a; margin-bottom: 5px; }
.sop-box p { font-size: 12.5px; line-height: 1.6; color: #334155; }

.cs-intro { margin-bottom: 10px; line-height: 1.6; }
.code-two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.code-panel { border: 1px solid #334155; border-radius: 3px; overflow: hidden; background: #0f172a; }
.cp-head { background: #1e293b; color: #e2e8f0; font-size: 11.5px; font-weight: 700; padding: 6px 12px; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.code-panel pre { padding: 10px 12px; color: #e2e8f0; font-family: 'Consolas', monospace; font-size: 11.5px; line-height: 1.55; overflow-x: auto; margin: 0; }

@media (max-width: 960px) {
  .phenom-grid, .sop-grid, .code-two-col { grid-template-columns: 1fr; }
}
</style>
