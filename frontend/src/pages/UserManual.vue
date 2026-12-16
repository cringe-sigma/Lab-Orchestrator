<script setup lang="ts">
import { ref } from 'vue'
import { useUserStore } from '../store'

const userStore = useUserStore()

// 交互式现象演示沙盒切换
const activePhenomenon = ref<'cancel' | 'masking' | 'hetero'>('cancel')

// 手册分角色指南切换
const activeGuideTab = ref<'researcher' | 'admin' | 'coding' | 'faq'>('researcher')

const sellingPoints = [
  {
    icon: '🧬',
    wide: true,
    badge: '核心亮点 01 · C 程序库多选 & 多核自动调参',
    title: '内置 10+ 跨领域 C 基准库 + 板端目录一键扫描 + 双模式演化自动调参',
    pain: '传统痛点：手工针对一堆 C 程序逐个尝试缓存大小、步长与原语组合耗时数小时；传统同构遗传搜索易坍缩到单一内存连续写，且盲目落入总线饱和死区导致参数被掩蔽。',
    gain: '平台方案：直接从内置 10 款视觉/图计算/数据库/网络 C11 基准库多选（或 SSH 自动扫描导入板端已有 .c 源码与二进制），单次编译常驻 /dev/shm 高速批量评估；支持「高覆盖异构公共套件合成（原语分组演化 + 未饱和工作点单参数对比补全 + 核数配额贪心优选）」与「目标峰值减速搜索」，实时绘制演化收敛曲线与「C 程序 × Top-K 配置」减速热力矩阵，任意优选配置一键载入逐核编排器精测。',
  },
  {
    icon: '⚡',
    wide: false,
    badge: '核心亮点 02 · 逐核异构植入',
    title: '可视化逐核干扰编程与免 PMU 实板测量',
    pain: '传统痛点：手写多核绑核脚本繁琐，同构压测极易漏检 TLB 页表与 DRAM 行缓冲冲突，且高度依赖芯片私有硬件计数器。',
    gain: '平台方案：为 Core 1..N 独立配置 Cache / Memory / Row-Buffer / TLB 原语或直接编写自定义 C 函数，自动在 /dev/shm 编译运行多轮配对测量，剥离调度开销 O 精准量化净干扰延迟 ΔT。',
  },
  {
    icon: '🛡️',
    wide: false,
    badge: '核心亮点 03 · 零噪声防撞车',
    title: '硬排他锁保护 + 实验期后台遥测自动静默',
    pain: '传统痛点：团队共用开发板靠群里口头沟通，一旦队友误连 SSH 或后台监控脚本周期跑命令，整轮微秒级计时数据即刻作废。',
    gain: '平台方案：从后端代码层强制实施排他锁与预约时段门控；实验或终端独占期间，连服务端自身的 20s 硬件巡检也会自动静默归零，确保纯净计时环境。',
  },
  {
    icon: '📟',
    wide: false,
    badge: '核心亮点 04 · 零配置自动维护',
    title: 'SSH 自动发现、硬件画像与快速失败熔断',
    pain: '传统痛点：多块树莓派/Jetson/OrangePi IP 经常变动，温度降频（Thermal Throttling）或未锁 performance 定频导致实验结果剧烈抖动。',
    gain: '平台方案：自动解析服务器 ~/.ssh/config 并支持局域网 22 端口一键扫描纳管，实时监控核数、LLC 容量、PREEMPT_RT 内核与 <65°C 温控；离线故障单次快速报错并自动熔断，绝不盲目重试。',
  },
  {
    icon: '🤖',
    wide: false,
    badge: '核心亮点 05 · 多模型受控协作',
    title: '多大模型热切换诊断 + 高危双重确认审计',
    pain: '传统痛点：排查板端是否有他人遗留僵尸进程耗时费力；同时直接放任 AI 操作硬件存在误删或误重启风险。',
    gain: '平台方案：支持 Google Gemini 4、DeepSeek、通义千问、OpenAI 与本地 Ollama 一键切换，秒级诊断外部 CPU 占用；高危指令强制弹出计划并要求手动输入“我确认执行”，全量动作留存审计日志。',
  },
]
</script>

<template>
  <div class="showcase-manual">
    <!-- ===== 1. 顶部产品展厅 Hero ===== -->
    <section class="hero-banner">
      <div class="hero-badge">🔬 面向嵌入式多核系统与软件性能测试团队的一站式实验基础设施</div>
      <h1>Lab Orchestrator</h1>
      <p class="hero-lead">
        将<strong>多设备 SSH 自动维护</strong>、<strong>零噪声独占排他锁</strong>、<strong>C 程序基准库多选与双模式演化自动调参</strong>、<strong>逐核异构存储干扰植入编程</strong>与<strong>实时图形化统计看板</strong>融为一体——让团队彻底告别“抢板撞车”与“手敲压测脚本”，专注高质量多核争用实验研究。
      </p>

      <div class="hero-cta">
        <template v-if="userStore.isLoggedIn">
          <router-link to="/contention?tab=autotune" class="cta-btn primary">
            🧬 C 程序库多选与自动调参 →
          </router-link>
          <router-link to="/contention" class="cta-btn ghost">
            ⚡ 逐核干扰编排与单次精测
          </router-link>
          <router-link to="/boards" class="cta-btn ghost">
            📟 开发板自动维护中心
          </router-link>
          <router-link to="/board-setup" class="cta-btn ghost">
            🔌 硬件接线向导
          </router-link>
        </template>
        <template v-else>
          <router-link to="/login" class="cta-btn primary">
            🚀 立即登录 / 注册使用 →
          </router-link>
        </template>
      </div>

      <div class="hero-pills">
        <span>✓ 10+ 内置 C 基准库 &amp; 板端 .c 扫描导入</span>
        <span>✓ 分组演化 + 未饱和对比自动调参</span>
        <span>✓ 免私有 PMU 计数器</span>
        <span>✓ C<sub>LLC</sub> 自适应工作集归一化</span>
        <span>✓ 逐核 C11 亲和性代码生成</span>
        <span>✓ 去极值配对 t 检验</span>
      </div>
    </section>

    <!-- ===== 2. 五大核心卖点卡片（传统痛点 vs 平台能力） ===== -->
    <section class="sec-block">
      <div class="sec-title">
        <h2>✨ 为什么实验室团队需要 Lab Orchestrator？</h2>
        <p>直击嵌入式多核性能实验中的高频工程痛点，从 C 基准库调参到逐核精测全链路覆盖</p>
      </div>

      <div class="sp-grid">
        <div
          v-for="(sp, idx) in sellingPoints"
          :key="idx"
          class="sp-card"
          :class="{ wide: sp.wide }"
        >
          <div class="sp-top">
            <span class="sp-icon">{{ sp.icon }}</span>
            <span class="sp-badge">{{ sp.badge }}</span>
          </div>
          <h3>{{ sp.title }}</h3>
          <div class="pain-box">{{ sp.pain }}</div>
          <div class="gain-box">{{ sp.gain }}</div>
        </div>
      </div>
    </section>

    <!-- ===== 3. 交互式图形化现象演示沙盒（树莓派 4 实测案例） ===== -->
    <section class="sec-block demo-showcase">
      <div class="sec-title">
        <h2>📊 为什么“单核测得快”不等于“多核跑得快”？（树莓派 4 实测交互演示）</h2>
        <p>点击下方三个真实硬件现象标签，直观了解本平台「多核干扰测量台」如何帮你捕获单核测试漏检的性能退化</p>
      </div>

      <div class="phenom-tabs">
        <button
          :class="{ active: activePhenomenon === 'cancel' }"
          @click="activePhenomenon = 'cancel'"
        >
          1️⃣ 单核优化加速在多核下被抵消 79.2%
        </button>
        <button
          :class="{ active: activePhenomenon === 'masking' }"
          @click="activePhenomenon = 'masking'"
        >
          2️⃣ 总线带宽饱和引发的参数掩蔽效应
        </button>
        <button
          :class="{ active: activePhenomenon === 'hetero' }"
          @click="activePhenomenon = 'hetero'"
        >
          3️⃣ 异构逐核原语 vs 传统同构压测
        </button>
      </div>

      <!-- 现象 1 -->
      <div v-if="activePhenomenon === 'cancel'" class="phenom-panel">
        <div class="pp-desc">
          <h3>案例：双目视差程序 <code>disparity</code> 窗口规约循环优化</h3>
          <p>
            在 Raspberry Pi 4（4× Cortex-A72 @ 1800MHz, <code>C_LLC = 1024 KiB</code>）上，对滑动窗口加入寄存器与缓存复用优化后，<strong>单核隔离运行净加速 5.80 ms</strong>；但在后台三核并发缓存写争用下，其<strong>净多核干扰延迟 ΔT 反而暴增 +4.59 ms</strong>，单核优化收益被吞噬了 <strong>79.2%</strong>！
          </p>
          <div class="takeaway">
            💡 <strong>平台价值：</strong>在「多核干扰测量台」一键运行 Solo + 空转开销 O + Co-run 三相配对测量，几秒钟即可量化代码改动在并发争用下的真实净收益或退化。
          </div>
        </div>

        <div class="pp-visual">
          <div class="vis-title">端到端耗时分解对比 (单位: ms，越短越快)</div>
          <div class="vis-bar-group">
            <div class="vb-lbl">原版 · 单核隔离 (Solo)</div>
            <div class="vb-track">
              <div class="vb-fill green" style="width: 68%">17.53 ms</div>
            </div>
          </div>
          <div class="vis-bar-group">
            <div class="vb-lbl">优化版 · 单核隔离 (Solo 净加速 -5.80ms)</div>
            <div class="vb-track">
              <div class="vb-fill emerald" style="width: 45.5%">11.73 ms</div>
            </div>
          </div>
          <div class="vis-bar-group">
            <div class="vb-lbl">原版 · 三核缓存争用 (Solo + ΔT)</div>
            <div class="vb-track">
              <div class="vb-fill green" style="width: 68%">17.53</div>
              <div class="vb-fill orange" style="width: 17%">+4.38 ms</div>
            </div>
          </div>
          <div class="vis-bar-group">
            <div class="vb-lbl">优化版 · 三核缓存争用 (净干扰反增 +4.59ms！)</div>
            <div class="vb-track">
              <div class="vb-fill emerald" style="width: 45.5%">11.73</div>
              <div class="vb-fill red" style="width: 34.8%">ΔT +8.97 ms (总 20.70ms)</div>
            </div>
          </div>
        </div>
      </div>

      <!-- 现象 2 -->
      <div v-if="activePhenomenon === 'masking'" class="phenom-panel">
        <div class="pp-desc">
          <h3>案例：主存控制器打满后，盲目调参失去可观测区分度</h3>
          <p>
            当前两个后台核（Core 1 &amp; Core 2）以 <code>2048 KiB</code>（<code>2×C_LLC</code>）持续写打满内存控制器队列后，即便将 Core 3 的缓存访问步长扩大 <strong>64 倍</strong>，Core 0 被测程序的耗时也仅波动 <strong>-2.72%</strong>（低于 3% 显著性阈值，参数变化被完全掩蔽）。
          </p>
          <div class="takeaway">
            💡 <strong>平台价值：</strong>本平台以开发板自动探测到的 <code>C_LLC</code> 为基准提供<strong>未饱和双核工作点</strong>与<strong>高压三核锚点</strong>预设，避免把宝贵的真机测试时间浪费在饱和死区。
          </div>
        </div>

        <div class="pp-visual">
          <div class="vis-title">Core 3 步长扩大 64× 时的可观测相对耗时差</div>
          <div class="vis-bar-group">
            <div class="vb-lbl">❌ 总线已饱和基点 (2×2048KiB 连续写) → 被掩蔽</div>
            <div class="vb-track">
              <div class="vb-fill gray" style="width: 18%">仅变化 2.72% (&lt; 3% 噪声阈值)</div>
            </div>
          </div>
          <div class="vis-bar-group">
            <div class="vb-lbl">✅ 平台未饱和工作点 (0.5×C_LLC 基点) → 清晰可观测</div>
            <div class="vb-track">
              <div class="vb-fill blue" style="width: 76%">可观测净延迟跳变 +18.4% (p &lt; 0.01)</div>
            </div>
          </div>
        </div>
      </div>

      <!-- 现象 3 -->
      <div v-if="activePhenomenon === 'hetero'" class="phenom-panel">
        <div class="pp-desc">
          <h3>案例：跨千页数据库与图算法需要多通道异构压力</h3>
          <p>
            仅用单一高带宽 <code>cache</code> 连续写压测时，无法暴露嵌入式数据库（如 SQLite / LMDB）或图遍历（BFS）中由<strong>页表换出（TLB Walk）</strong>与<strong>DRAM 同 Bank 跨行预充电（Row-Buffer Conflict）</strong>引发的尾部延迟退化。
          </p>
          <div class="takeaway">
            💡 <strong>平台价值：</strong>在「多核干扰测量台」可令 Core 1 跑 <code>Cache</code>、Core 2 跑 <code>Row-Buffer 随机跨行</code>、Core 3 跑 <code>TLB 512页遍历</code> 或植入您自己编写的 C 函数，一键覆盖完整存储层次通道。
          </div>
        </div>

        <div class="pp-visual">
          <div class="channel-matrix">
            <div class="cm-box c1">
              <strong>Core 1 · Cache 原语</strong>
              <span>驱逐共享 LLC 缓存行 &amp; 脏行回写</span>
            </div>
            <div class="cm-box c2">
              <strong>Core 2 · Row-Buffer 原语</strong>
              <span>诱发 DRAM Bank 高频 Precharge 冲突</span>
            </div>
            <div class="cm-box c3">
              <strong>Core 3 · TLB / 自定义 C</strong>
              <span>跨越数百物理页触发 MMU 页表遍历竞争</span>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- ===== 4. 分角色实战操作手册与逐核干扰编程指南 ===== -->
    <section class="sec-block">
      <div class="sec-title">
        <h2>📖 平台完整使用手册与干扰编程指南</h2>
        <p>按您的角色或实验需求切换查看具体操作流程</p>
      </div>

      <div class="guide-tabs">
        <button :class="{ active: activeGuideTab === 'researcher' }" @click="activeGuideTab = 'researcher'">
          👩‍🔬 实验研究者 (4 步跑实验)
        </button>
        <button :class="{ active: activeGuideTab === 'coding' }" @click="activeGuideTab = 'coding'">
          💻 逐核干扰 C 程序编写指南
        </button>
        <button :class="{ active: activeGuideTab === 'admin' }" @click="activeGuideTab = 'admin'">
          🛡️ 管理员部署与运维指南
        </button>
        <button :class="{ active: activeGuideTab === 'faq' }" @click="activeGuideTab = 'faq'">
          ❓ 常见问题速查 (FAQ)
        </button>
      </div>

      <!-- Tab 1: 研究者流程 -->
      <div v-if="activeGuideTab === 'researcher'" class="guide-body">
        <div class="steps-cards">
          <div class="st-card">
            <span class="st-num">STEP 01</span>
            <h4>预约或共享开发板时段</h4>
            <p>
              进入 <strong>「📅 日历」</strong>（支持切换 00:00–24:00 全天时间轴）点击空白时段预约，或在 <strong>「预约」</strong> 页点「立即开始 · 2 小时」。两人合做实验可点 <strong>「🤝 共享给队友」</strong> 共同获得操作权。
            </p>
          </div>
          <div class="st-card">
            <span class="st-num">STEP 02</span>
            <h4>上排他锁 &amp; 检查定频温控</h4>
            <p>
              在 <strong>「板子管理」</strong> 确认板卡温度 <code>&lt; 65°C</code> 且调频策略为 <code>performance</code>。可点 <strong>「🔒 锁定独占」</strong>（运行实验或打开 SSH 终端时系统也会自动加锁并静默后台遥测）。
            </p>
          </div>
          <div class="st-card">
            <span class="st-num">STEP 03</span>
            <h4>C 程序库自动调参或逐核单次精测</h4>
            <p>
              · <strong>C 基准库多选与自动调参</strong>：在「⚡ 多核干扰 → 🧬 C 程序库多选与自动调参」勾选多款内置或板端扫描导入的 C 程序，启动自动演化调参，查看收敛曲线与 <code>C程序 × Top-K</code> 减速热力图。<br />
              · <strong>逐核精测与通用实验</strong>：将调参优选配置一键回填至逐核编排器运行 8 轮去极值配对 <i>t</i> 检验，或在「实验」页异步执行长耗时编译脚本。
            </p>
          </div>
          <div class="st-card">
            <span class="st-num">STEP 04</span>
            <h4>AI 辅助排查与结束释放</h4>
            <p>
              若发现耗时异常，可在 <strong>「AI 助手」</strong> 一键诊断板端是否有外部 SSH 会话或高 CPU 进程。实验结束后点击 <strong>「🔓 释放锁并恢复遥测」</strong> 让出板卡（预约到期后也会自动回收）。
            </p>
          </div>
        </div>
      </div>

      <!-- Tab 2: 逐核干扰 C 代码编写指南 -->
      <div v-if="activeGuideTab === 'coding'" class="guide-body">
        <div class="coding-guide">
          <h3>如何在网页上为任意核心编写并植入自定义干扰程序？</h3>
          <p>
            在 <strong>「⚡ 多核干扰」</strong> 页面，您既可以使用平台内置的四类归一化原语（<code>cache</code> / <code>memory</code> / <code>row_buffer</code> / <code>tlb</code>），也可以将任意干扰核（如 <code>Core 1</code>、<code>Core 2</code>）切换为 <strong>「✍️ 自定义 C 干扰函数」</strong>，或将 <code>Core 0</code> 切换为自定义被测内核 / 板端已有二进制命令：
          </p>

          <div class="code-cols">
            <div class="code-box">
              <div class="cb-head">示例 1：为干扰核 (Core 1..N) 编写自定义跨行写风暴</div>
              <pre>/* 可直接使用框架预分配的 4KiB 对齐内存:
 * uint8_t *buf : 该核心独立缓冲区首地址
 * size_t len   : 您在界面设定的工作集字节数 (如 2048 KiB)
 * uint64_t sink: 累加器，防止 gcc -O2 消除访存循环 */
for (size_t off = 0; off + 128 &lt; len; off += 4096) {
    buf[off] ^= 0x3Cu;
    buf[off + 64] += 1u;
    sink += buf[off] + buf[off + 64];
}</pre>
            </div>

            <div class="code-box">
              <div class="cb-head">示例 2：在 Core 0 直接评测您编译好的真实程序</div>
              <pre># 将 Core 0 被测类型选为「运行板端已有二进制程序命令」
# 先将输入文件放在内存盘 /dev/shm 消除 SD 卡 I/O 抖动：

/home/pxy/my_project/build/disparity_bench /dev/shm/frame_l.pgm /dev/shm/frame_r.pgm

# 平台会自动以 taskset -c 0 绑定 Core 0，
# 并在每轮依次配对测量 Solo、空转基线 O 与多核并发耗时！</pre>
            </div>
          </div>

          <p class="tip-line">
            💡 <strong>进阶技巧：</strong>点击测量台右上角 <strong>「💻 查看/编辑逐核 C11 源码」</strong>，可一键检视完整的 <code>pthread_setaffinity_np</code> 绑核与 <code>CLOCK_MONOTONIC_RAW</code> 三相配对源码，勾选“允许手工编辑完整源码”即可做任意底层定制；若代码存在语法错误，板端 <code>gcc</code> 的报错行号会直接原样回传到网页上（不盲目重试）。
          </p>
        </div>
      </div>

      <!-- Tab 3: 管理员指南 -->
      <div v-if="activeGuideTab === 'admin'" class="guide-body">
        <div class="steps-cards">
          <div class="st-card">
            <span class="st-num">ADMIN 01</span>
            <h4>零手填纳管实验室开发板</h4>
            <p>
              在运行后端服务的机器上将各开发板配入 <code>~/.ssh/config</code> 免密登录，系统启动后每 20s 自动同步并探测硬件画像；或点「📡 扫描直连网段」一键纳管同交换机下的树莓派/Jetson，支持随时点「✏️ 编辑」更新 IP 与跳板机。
            </p>
          </div>
          <div class="st-card">
            <span class="st-num">ADMIN 02</span>
            <h4>配置团队默认大模型</h4>
            <p>
              进入 <strong>「AI 助手 → ⚙️ 模型设置」</strong>，粘贴当前 Google 账号在 Google AI Studio 签发的 Gemini API Key（或 DeepSeek / 通义千问 / 本地 Ollama 地址），点「🔌 测试模型连通性」通过后设为默认，全组成员即可直接使用。
            </p>
          </div>
          <div class="st-card">
            <span class="st-num">ADMIN 03</span>
            <h4>免预约直连与排他锁保护</h4>
            <p>
              管理员测试空闲板卡无需提前预约；但当某块板卡正被团队成员加锁做争用计时实验时，系统同样会拦截管理员的常规命令以防误撞实验（仅在成员忘解锁时，管理员可通过带二次警告的「⚠️ 强制解锁」回收）。
            </p>
          </div>
          <div class="st-card">
            <span class="st-num">ADMIN 04</span>
            <h4>权限审批与全链路安全审计</h4>
            <p>
              在顶部 <strong>「🛡️ 管理」</strong> 页面可管理成员角色（<code>admin</code> / <code>user</code> / <code>viewer</code>）、细粒度授予单项权限（如允许特定同学添加新板卡），并在「📋 操作审计日志」追溯每一次命令执行、加解锁与实验记录。
            </p>
          </div>
        </div>
      </div>

      <!-- Tab 4: FAQ -->
      <div v-if="activeGuideTab === 'faq'" class="guide-body">
        <div class="faq-list">
          <div class="faq-item">
            <h4>Q1: 连接开发板或大模型 API 失败时，系统会在后台一直重试卡死吗？</h4>
            <p>
              <strong>不会。</strong>全平台遵循<strong>单次快速失败 + 自动熔断</strong>机制：板卡离线、未返回 <code>SSH-2.0</code> 握手头（如被本机代理 TUN 虚拟网卡拦截）或认证失败时，1.5s–5s 内直接标红展示具体原因并暂停对该板卡的后台重试，排查后点一次「🔍 探测」即可恢复；大模型 API 请求同样锁定 <code>retries=0</code>，首次失败直接返回厂商原始错误码。
            </p>
          </div>
          <div class="faq-item">
            <h4>Q2: 没有连真实开发板时，能向老师或新同学演示多核干扰测量功能吗？</h4>
            <p>
              <strong>可以。</strong>打开「⚡ 多核干扰」页面，点击右上角 <strong>「🎬 载入树莓派 4 实测演示图表」</strong>，无需连接硬件即可交互查看片上多核动态拓扑图、1→2→3 核异构争用耗时分解柱状图与逐轮配对去极值折线图。
            </p>
          </div>
          <div class="faq-item">
            <h4>Q3: 跑编译或多轮多核测量超过 1 分钟，网页会请求超时断开吗？</h4>
            <p>
              <strong>不会。</strong>「多核干扰测量」与「实验管理」均采用服务端后台异步协程驱动，前端点击启动后毫秒级返回并按需同步实时进度，即使关闭弹窗或切换页面，板端实验也会安全跑完并自动释放排他锁。
            </p>
          </div>
          <div class="faq-item">
            <h4>Q4: 如何用自己的一堆 C 程序库做多核干扰自动调参？</h4>
            <p>
              进入 <strong>「⚡ 多核干扰 → 🧬 C 程序基准库多选与自动调参」</strong>：既可直接多选内置的 10 款视觉/图计算/数据库/网络 C11 基准，也可点 <strong>「📡 扫描板端 C 目录」</strong> 通过 SSH 自动导入开发板目录中的 <code>.c</code> 源码与可执行二进制（或手工粘贴 C 片段入库）。随后选择 <strong>「高覆盖异构公共套件合成」</strong>（60% 原语分组并行演化 + 40% 未饱和工作点单参数对比补全 + 核数配额贪心优选）或 <strong>「目标最大减速比搜索」</strong>，系统将在板端 <code>/dev/shm</code> 单次编译批量高速评估，输出演化收敛曲线与 <code>C 程序 × Top-K 配置</code> 热力矩阵，点「载入编排器精测」即可无缝衔接单次多轮分析。
            </p>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.showcase-manual { display: flex; flex-direction: column; gap: 22px; padding-bottom: 28px; }

/* Hero */
.hero-banner {
  background: linear-gradient(135deg, #0f172a 0%, #1e1b4b 58%, #172554 100%);
  color: #f8fafc;
  border-radius: 16px;
  padding: 36px 34px;
  box-shadow: 0 10px 30px rgba(15, 23, 42, 0.18);
}
.hero-badge {
  display: inline-block;
  background: rgba(56, 189, 248, 0.16);
  border: 1px solid rgba(56, 189, 248, 0.35);
  color: #7dd3fc;
  font-size: 12.5px;
  font-weight: 600;
  padding: 4px 12px;
  border-radius: 20px;
  margin-bottom: 12px;
}
.hero-banner h1 { font-size: 32px; font-weight: 800; letter-spacing: 0.3px; margin-bottom: 10px; }
.hero-lead { font-size: 15px; line-height: 1.75; color: #cbd5e1; max-width: 880px; margin-bottom: 22px; }
.hero-lead strong { color: #fff; }

.hero-cta { display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 22px; }
.cta-btn { text-decoration: none; padding: 10px 20px; border-radius: 8px; font-size: 14px; font-weight: 700; transition: transform 0.15s, background 0.15s; }
.cta-btn:hover { transform: translateY(-1px); }
.cta-btn.primary { background: #10b981; color: #022c22; }
.cta-btn.ghost { background: rgba(255, 255, 255, 0.1); color: #f1f5f9; border: 1px solid rgba(255, 255, 255, 0.22); }

.hero-pills { display: flex; flex-wrap: wrap; gap: 10px; padding-top: 16px; border-top: 1px solid rgba(255, 255, 255, 0.12); }
.hero-pills span { font-size: 12px; color: #94a3b8; background: rgba(15, 23, 42, 0.55); padding: 4px 10px; border-radius: 6px; }

/* Section Common */
.sec-block { background: #fff; border-radius: 14px; padding: 26px 28px; border: 1px solid #e2e8f0; box-shadow: 0 1px 6px rgba(0, 0, 0, 0.04); }
.sec-title { margin-bottom: 18px; }
.sec-title h2 { font-size: 20px; color: #0f172a; margin-bottom: 4px; }
.sec-title p { font-size: 13.5px; color: #64748b; }

/* Selling Points Grid */
.sp-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 16px; }
.sp-card { border: 1px solid #e2e8f0; border-radius: 12px; padding: 18px 20px; background: #fafcff; display: flex; flex-direction: column; gap: 9px; }
.sp-card.wide { grid-column: 1 / -1; background: linear-gradient(135deg, #f5f7ff 0%, #ecfdf5 100%); border-color: #a5b4fc; }
.sp-top { display: flex; align-items: center; gap: 8px; }
.sp-icon { font-size: 22px; }
.sp-badge { font-size: 11.5px; font-weight: 700; color: #1d4ed8; background: #dbeafe; padding: 2px 9px; border-radius: 12px; }
.sp-card h3 { font-size: 16px; color: #0f172a; }
.pain-box { font-size: 12.5px; line-height: 1.6; color: #991b1b; background: #fef2f2; border-left: 3px solid #ef4444; padding: 8px 10px; border-radius: 5px; }
.gain-box { font-size: 12.5px; line-height: 1.6; color: #065f46; background: #ecfdf5; border-left: 3px solid #10b981; padding: 8px 10px; border-radius: 5px; }

/* Interactive Empirical Showcase */
.demo-showcase { background: linear-gradient(180deg, #ffffff 0%, #f8fafc 100%); }
.phenom-tabs { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; }
.phenom-tabs button { flex: 1; min-width: 220px; padding: 10px 14px; border-radius: 8px; border: 1px solid #cbd5e1; background: #fff; font-size: 13px; font-weight: 600; color: #334155; cursor: pointer; transition: all 0.15s; }
.phenom-tabs button.active { background: #0f172a; color: #fff; border-color: #0f172a; }

.phenom-panel { display: grid; grid-template-columns: 1.05fr 1fr; gap: 20px; align-items: center; background: #fff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 20px; }
.pp-desc h3 { font-size: 16px; color: #0f172a; margin-bottom: 8px; }
.pp-desc p { font-size: 13.5px; line-height: 1.7; color: #334155; margin-bottom: 12px; }
.pp-desc code { background: #f1f5f9; padding: 1px 6px; border-radius: 4px; font-family: 'Consolas', monospace; font-size: 12.5px; }
.takeaway { background: #eff6ff; border: 1px solid #bfdbfe; color: #1e3a8a; padding: 10px 12px; border-radius: 8px; font-size: 12.5px; line-height: 1.6; }

.pp-visual { background: #0f172a; color: #f8fafc; border-radius: 10px; padding: 16px 18px; }
.vis-title { font-size: 12px; color: #94a3b8; margin-bottom: 12px; font-weight: 600; }
.vis-bar-group { margin-bottom: 11px; }
.vis-bar-group:last-child { margin-bottom: 0; }
.vb-lbl { font-size: 11.5px; color: #cbd5e1; margin-bottom: 4px; }
.vb-track { height: 22px; background: #1e293b; border-radius: 5px; overflow: hidden; display: flex; }
.vb-fill { height: 100%; font-size: 11px; font-weight: 700; font-family: 'Consolas', monospace; display: flex; align-items: center; padding: 0 8px; white-space: nowrap; color: #fff; }
.vb-fill.green { background: #15803d; }
.vb-fill.emerald { background: #059669; }
.vb-fill.orange { background: #ea580c; }
.vb-fill.red { background: #dc2626; }
.vb-fill.gray { background: #64748b; }
.vb-fill.blue { background: #2563eb; }

.channel-matrix { display: flex; flex-direction: column; gap: 10px; }
.cm-box { padding: 11px 14px; border-radius: 8px; display: flex; flex-direction: column; gap: 3px; font-size: 12.5px; }
.cm-box.c1 { background: rgba(239, 68, 68, 0.18); border: 1px solid #f87171; color: #fecaca; }
.cm-box.c2 { background: rgba(249, 115, 22, 0.18); border: 1px solid #fb923c; color: #fed7aa; }
.cm-box.c3 { background: rgba(168, 85, 247, 0.18); border: 1px solid #c084fc; color: #e9d5ff; }

/* Guide Tabs */
.guide-tabs { display: flex; gap: 6px; background: #f1f5f9; padding: 5px; border-radius: 10px; margin-bottom: 18px; flex-wrap: wrap; }
.guide-tabs button { flex: 1; min-width: 170px; padding: 9px 12px; border: none; border-radius: 7px; background: transparent; font-size: 13px; font-weight: 600; color: #475569; cursor: pointer; }
.guide-tabs button.active { background: #fff; color: #0f172a; box-shadow: 0 1px 4px rgba(0, 0, 0, 0.08); }

.steps-cards { display: grid; grid-template-columns: repeat(2, 1fr); gap: 14px; }
.st-card { border: 1px solid #e2e8f0; border-radius: 10px; padding: 16px 18px; background: #fcfdff; }
.st-num { display: inline-block; font-size: 11px; font-weight: 800; color: #1d4ed8; background: #eff6ff; padding: 2px 8px; border-radius: 6px; margin-bottom: 8px; font-family: 'Consolas', monospace; }
.st-card h4 { font-size: 15px; color: #0f172a; margin-bottom: 6px; }
.st-card p { font-size: 13px; line-height: 1.65; color: #475569; }
.st-card code { background: #f1f5f9; padding: 1px 5px; border-radius: 4px; font-size: 12px; }

/* Coding Guide */
.coding-guide h3 { font-size: 16px; margin-bottom: 8px; color: #0f172a; }
.coding-guide p { font-size: 13.5px; line-height: 1.7; color: #334155; margin-bottom: 14px; }
.coding-guide code { background: #f1f5f9; padding: 1px 6px; border-radius: 4px; font-family: 'Consolas', monospace; font-size: 12.5px; }
.code-cols { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 14px; }
.code-box { background: #0f172a; border-radius: 10px; overflow: hidden; border: 1px solid #1e293b; }
.cb-head { background: #1e293b; color: #e2e8f0; font-size: 12px; font-weight: 600; padding: 8px 14px; }
.code-box pre { padding: 12px 14px; color: #a5f3fc; font-family: 'Consolas', monospace; font-size: 12px; line-height: 1.55; overflow-x: auto; margin: 0; }
.tip-line { background: #fffbeb; border: 1px solid #fde68a; color: #92400e !important; padding: 10px 14px; border-radius: 8px; font-size: 12.5px !important; }

/* FAQ */
.faq-list { display: flex; flex-direction: column; gap: 12px; }
.faq-item { border: 1px solid #e2e8f0; border-radius: 10px; padding: 14px 18px; background: #fafcff; }
.faq-item h4 { font-size: 14.5px; color: #0f172a; margin-bottom: 6px; }
.faq-item p { font-size: 13px; line-height: 1.65; color: #475569; }
.faq-item code { background: #f1f5f9; padding: 1px 5px; border-radius: 4px; font-size: 12px; }

@media (max-width: 920px) {
  .sp-grid, .phenom-panel, .steps-cards, .code-cols { grid-template-columns: 1fr; }
}
</style>
