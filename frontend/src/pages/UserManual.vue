<script setup lang="ts">
import { ref } from 'vue'

const activeSection = ref('quickstart')

const sections = {
  quickstart: {
    title: '🚀 快速开始',
    content: `
      1. 自动发现开发板
         · 已在服务器本机 ~/.ssh/config 配置好的 SSH 开发板（如树莓派 4B / Orange Pi / Jetson），系统会自动纳管并采集 CPU 核数、LLC 容量、调频策略 (governor) 与实时芯片温度。
         · 也可在「板子管理」点击「📡 扫描直连网段」一键发现并接入同网段开放 22 端口的板卡，或点击「✏️ 编辑」随时修改 IP 与账号密码。

      2. 预约与防冲突排他锁
         · 普通成员可在「日历」或「预约」页面预约时段（支持全天 24 小时与一键共享预约给队友），管理员默认免预约。
         · 开始实验或进入 SSH 交互终端时，系统会自动为板卡加排他锁（也可手动点「🔒 锁定独占」）；锁定期间后台 20s 定时 SSH 遥测自动静默，杜绝干扰多核争用计时精度。

      3. 连板跑实验
         · 交互式调试：在总览或板子卡片点击「💻 SSH 终端」直接打开 Web 全屏终端。
         · 自动化多步实验：在「实验」页面套用预置模板或编写多步命令，点击「▶ 运行」后任务在服务端后台异步执行（支持超 60s 长耗时编译与多轮实验、实时查看进度与中途点击「⏹ 停止运行」）。

      4. 多模型 AI 实验助手
         · 打开「AI 助手」→ 点击右上角「⚙️ 模型设置」，可直接粘贴当前 Google 账号在 Google AI Studio 生成的 Gemini API Key（默认 Gemini 4），或接入 DeepSeek / 通义千问 / OpenAI / 本地 Ollama。
    `,
  },
  boards: {
    title: '📟 板子管理与失败熔断',
    content: `
      自动维护与实时遥测：
      · 系统每 20s 自动采集空闲在线 SSH 开发板的芯片温度 (<65°C)、调频策略 (performance)、LLC 缓存大小与 /dev/shm 可用空间。
      · 支持通过「✏️ 编辑」按钮在线修改板卡 IP、端口、SSH 用户名/密码及 Linux 跳板机 (Jump Host) 配置。

      快速失败与防盲目重试机制：
      · 若某块板卡未上电、网线断开、SSH 认证失败或被代理虚拟网卡拦截，系统会在单次探测失败（约 1.5s–5s）后直接将精确错误原因标红展示在卡片上，并自动开启熔断（暂停对该板卡的后台重复重试）。
      · 排查完电源、网段或密钥后，点击卡片下方的「🔍 探测」即可执行单次重测并恢复在线。
    `,
  },
  booking: {
    title: '📅 预约与团队协作',
    content: `
      预约与共享规则：
      · 日历页默认展示 08:00–22:00 常用时段，也可点击「🌙 展开全天 24 小时」预约夜间或通宵长实验时段（若当周存在夜间预约会自动展开 24h）。
      · 点击已预约时段或预约列表中的「🤝 共享给队友」，即可授权同组同学在该时段内共同操作该开发板。
      · 预约到期后后台调度器自动将其流转为「已完成」并释放过期残留锁。
    `,
  },
  experiments: {
    title: '🧪 后台实验与安全确认',
    content: `
      后台异步执行：
      · 实验点击「▶ 运行」后由服务端后台协程驱动，关闭详情弹窗或超过 1 分钟均不会中断实验，单步默认支持最长 10 分钟执行。
      · 支持「📑 复制修改」将已有实验一键复制为新草稿微调参数，也支持随时「⏹ 停止运行」中止卡住的命令并释放板卡排他锁。

      高危操作双重确认：
      · 若实验步骤涉及烧录固件、reboot 重启或 rm -rf 等高危指令，系统会弹出计划核对框，必须手动输入「我确认执行」后才会放行。
    `,
  },
  ai: {
    title: '🤖 多模型 AI 助手',
    content: `
      支持的大模型协议：
      · Google Gemini 4 Interactions API（推荐：使用当前 Google 账号在 https://aistudio.google.com/apikey 一键创建 API Key 填入即可）
      · DeepSeek / 通义千问 Qwen / 硅基流动 / OpenAI
      · 本地 Ollama / vLLM（免 API Key）
      · Anthropic Claude

      会话与防重试保护：
      · 每个板卡拥有独立的 AI 对话历史，切换网页标签页再切回「AI 助手」会自动恢复历史记录。
      · 若大模型 API Key 无效、配额耗尽，或目标开发板离线/被队友锁定时，系统零重试立即终止并返回具体错误原因。
    `,
  },
  faq: {
    title: '❓ 常见问题排查',
    content: `
      Q: 板子卡片显示“连接失败已熔断”怎么办？
      A: 查看卡片红色提示框中的具体原因（如 TCP 超时说明未上电或网线不通；未收到 SSH-2.0 握手头通常说明该网段被本机代理 TUN 模式拦截；认证失败说明密钥或密码不匹配）。修复后点一次「🔍 探测」即可。

      Q: 其他终端或脚本同时 SSH 连着板子时，网页或 AI 还能连吗？
      A: 可以，Linux OpenSSH 原生支持多路并发会话。但做多核争用计时实验时，请先点「🔒 锁定独占」，并可用 AI 助手的「🔍 诊断板端外部应用与 CPU 占用」检查是否有外部进程占着后台核心。

      Q: 在哪里查看详细硬件接线步骤？
      A: 点击下方或板子管理页右上角的「🔌 接线向导」即可查看图文步骤。
    `,
  },
}

const sectionKeys = Object.keys(sections)
const activeContent = ref(sections.quickstart.content)

function switchSection(key: string) {
  activeSection.value = key
  activeContent.value = sections[key as keyof typeof sections].content
}
</script>

<template>
  <div class="manual-page">
    <div class="head-row">
      <div>
        <h2>📖 用户手册</h2>
        <p class="subtitle">Lab Orchestrator 小团队多设备连接与实验操作指南</p>
      </div>
      <router-link to="/board-setup" class="wizard-btn">🔌 查看硬件接线向导 →</router-link>
    </div>

    <div class="manual-layout">
      <div class="toc">
        <div
          v-for="key in sectionKeys"
          :key="key"
          class="toc-item"
          :class="{ active: activeSection === key }"
          @click="switchSection(key)"
        >
          {{ sections[key as keyof typeof sections].title }}
        </div>
      </div>

      <div class="content card">
        <h3>{{ sections[activeSection as keyof typeof sections].title }}</h3>
        <pre class="manual-content">{{ activeContent }}</pre>
      </div>
    </div>
  </div>
</template>

<style scoped>
.head-row { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 18px; flex-wrap: wrap; gap: 12px; }
.subtitle { color: #888; margin-top: 4px; font-size: 14px; }
.wizard-btn { background: #1a1a2e; color: #fff; text-decoration: none; padding: 8px 16px; border-radius: 7px; font-size: 13px; font-weight: 600; }

.manual-layout { display: grid; grid-template-columns: 230px 1fr; gap: 20px; align-items: start; }
.toc { background: #fff; border-radius: 10px; padding: 12px; box-shadow: 0 1px 4px rgba(0, 0, 0, 0.06); position: sticky; top: 80px; }
.toc-item { padding: 10px 12px; border-radius: 6px; font-size: 14px; cursor: pointer; transition: all 0.2s; color: #555; }
.toc-item:hover { background: #f0f2f5; color: #333; }
.toc-item.active { background: #1a1a2e; color: #fff; }

.card { background: #fff; border-radius: 10px; padding: 24px; box-shadow: 0 1px 4px rgba(0, 0, 0, 0.06); }
.content h3 { margin-bottom: 16px; padding-bottom: 12px; border-bottom: 1px solid #eee; }
.manual-content { font-size: 14px; line-height: 1.8; white-space: pre-wrap; font-family: inherit; color: #444; }

@media (max-width: 820px) {
  .manual-layout { grid-template-columns: 1fr; }
}
</style>
