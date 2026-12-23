<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  aiAnalystApi,
  authApi,
  boardApi,
  llmApi,
  type AiAnalystCapabilities,
  type AiSubTokenResponse,
  type BoardData,
  type LLMConfigItem,
  type UiKeyButtonGuide,
  type UiPageOperationGuide,
} from '../api/client'

const props = defineProps<{
  open: boolean
}>()

const emit = defineEmits<{
  (e: 'update:open', val: boolean): void
}>()

const route = useRoute()
const router = useRouter()

type CopilotTab = 'guide' | 'chat' | 'subapi'
const activeTab = ref<CopilotTab>('guide')

// 当前页面只读操作与配置导引
const currentGuide = ref<UiPageOperationGuide | null>(null)
const paramCheatSheet = ref<string[]>([])
const loadingGuide = ref(false)

// 对话与模型状态
interface CopilotMsg {
  role: 'user' | 'assistant'
  content: string
  model?: string
  buttons?: UiKeyButtonGuide[]
}

const boards = ref<BoardData[]>([])
const selectedBoardId = ref<number>(0)
const llmConfigs = ref<LLMConfigItem[]>([])
const envFallback = ref<{ display_name: string; provider_type: string; model_name: string } | null>(null)
const selectedConfigId = ref<number | null>(null)

const messages = ref<CopilotMsg[]>([])
const chatInput = ref('')
const sending = ref(false)
const chatScrollRef = ref<HTMLElement | null>(null)
const chatInputRef = ref<HTMLInputElement | null>(null)

// 只读子用户接口清单与子令牌
const capabilities = ref<AiAnalystCapabilities | null>(null)
const issuedSubToken = ref<AiSubTokenResponse | null>(null)
const issuingToken = ref(false)
const copyToast = ref('')

// 页面按钮脉冲高亮追光框（只做安全视觉指引，绝不代用户越权点击）
const buttonSpotlight = ref<{
  label: string
  buttonText: string
  tip: string
  top: number
  left: number
  width: number
  height: number
  el: Element
} | null>(null)
let spotlightTimer: number | null = null

const currentRouteFull = computed(() => route.fullPath || '/contention')

async function refreshUiGuide() {
  loadingGuide.value = true
  try {
    const { data } = await aiAnalystApi.uiGuide(currentRouteFull.value)
    currentGuide.value = data.current_page
    paramCheatSheet.value = data.parameter_cheat_sheet || []
  } catch {
    // 静默忽略未登录态
  } finally {
    loadingGuide.value = false
  }
}

async function loadMetaOnce() {
  try {
    const [bRes, cRes, capRes] = await Promise.all([
      boardApi.list(),
      llmApi.listConfigs().catch(() => ({ data: { configs: [], env_fallback: null } })),
      aiAnalystApi.capabilities(),
    ])
    boards.value = bRes.data || []
    if (boards.value.length > 0 && !selectedBoardId.value) {
      const on = boards.value.find((b) => b.status === 'online' || b.status === 'busy') || boards.value[0]
      selectedBoardId.value = on.id
    }
    llmConfigs.value = cRes.data.configs || []
    envFallback.value = cRes.data.env_fallback || null
    const def = llmConfigs.value.find((c) => c.is_default) || llmConfigs.value[0]
    selectedConfigId.value = def ? def.id : null
    capabilities.value = capRes.data
  } catch {
    // ignore
  }
}

async function loadHistory() {
  try {
    const { data } = await aiAnalystApi.history(selectedBoardId.value || 0)
    if (data.messages?.length && messages.value.length === 0) {
      messages.value = data.messages.map((m) => ({
        role: m.role,
        content: m.content,
        model: m.model,
      }))
    }
  } catch {
    // ignore
  }
}

watch(
  () => props.open,
  async (isOpen) => {
    if (isOpen) {
      clearButtonSpotlight()
      await Promise.all([refreshUiGuide(), loadMetaOnce()])
      await loadHistory()
      if (activeTab.value === 'chat') {
        await nextTick()
        chatInputRef.value?.focus()
      }
    }
  },
)

watch(
  () => route.fullPath,
  () => {
    clearButtonSpotlight()
    if (props.open) {
      refreshUiGuide()
    }
  },
)

async function scrollChatToBottom() {
  await nextTick()
  if (chatScrollRef.value) {
    chatScrollRef.value.scrollTop = chatScrollRef.value.scrollHeight
  }
}

async function sendQuestion(presetText?: string) {
  const q = (presetText ?? chatInput.value).trim()
  if (!q || sending.value) return
  if (!presetText) chatInput.value = ''
  activeTab.value = 'chat'
  messages.value.push({ role: 'user', content: q })
  sending.value = true
  await scrollChatToBottom()

  try {
    const { data } = await aiAnalystApi.chat({
      message: q,
      board_id: selectedBoardId.value || null,
      current_route: currentRouteFull.value,
      llm_config_id: selectedConfigId.value,
    })
    messages.value.push({
      role: 'assistant',
      content: data.reply,
      model: data.model_used,
      buttons: data.suggested_buttons || [],
    })
  } catch (err: any) {
    messages.value.push({
      role: 'assistant',
      content: `❌ 只读分析请求失败：${err.response?.data?.detail || err.message}`,
    })
  } finally {
    sending.value = false
    await scrollChatToBottom()
  }
}

async function clearChat() {
  try {
    await aiAnalystApi.clearHistory(selectedBoardId.value || 0)
  } catch {}
  messages.value = []
}

function clearButtonSpotlight() {
  buttonSpotlight.value = null
  if (spotlightTimer !== null) {
    window.clearTimeout(spotlightTimer)
    spotlightTimer = null
  }
}

function syncButtonSpotlightRect() {
  const sp = buttonSpotlight.value
  if (!sp || !document.body.contains(sp.el)) {
    clearButtonSpotlight()
    return
  }
  const r = sp.el.getBoundingClientRect()
  buttonSpotlight.value = {
    ...sp,
    top: r.top - 5,
    left: r.left - 6,
    width: Math.max(28, r.width + 12),
    height: Math.max(24, r.height + 10),
  }
}

function findVisibleControlByText(needle: string): Element | null {
  const clean = needle.replace(/[→▸▾▶]/g, '').trim().toLowerCase()
  if (!clean) return null
  const candidates = Array.from(
    document.querySelectorAll(
      '.rvs-workspace button, .rvs-workspace a, .rvs-workspace label, .rvs-sidebar a, .rvs-topbar button',
    ),
  )
  let best: Element | null = null
  let bestLen = 9999
  for (const el of candidates) {
    if (el.closest('.ai-copilot-shell')) continue
    const r = el.getBoundingClientRect()
    if (r.width < 6 || r.height < 6) continue
    const st = window.getComputedStyle(el)
    if (st.display === 'none' || st.visibility === 'hidden') continue
    const txt = ((el as HTMLElement).innerText || el.textContent || '').trim()
    if (!txt) continue
    const low = txt.toLowerCase()
    if (low === needle.toLowerCase() || low.includes(clean)) {
      if (txt.length < bestLen) {
        best = el
        bestLen = txt.length
      }
    }
  }
  return best
}

/**
 * 在真实界面上定位并用脉冲框高亮提示对应按钮（不替用户越权自动点击）
 */
async function locateAndHighlightButton(btn: UiKeyButtonGuide) {
  if (btn.route && btn.route !== currentRouteFull.value && !currentRouteFull.value.startsWith(btn.route)) {
    await router.push(btn.route)
    await new Promise((r) => window.setTimeout(r, 420))
  }
  await nextTick()
  const el = findVisibleControlByText(btn.button_text)
  if (!el) {
    // 若目标在当前子面板折叠区内，跳转至对应路由并给出文字指引
    if (btn.route && btn.route !== currentRouteFull.value) {
      await router.push(btn.route)
    }
    return
  }
  el.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' })
  const r = el.getBoundingClientRect()
  buttonSpotlight.value = {
    label: btn.label,
    buttonText: btn.button_text,
    tip: btn.tip,
    top: r.top - 5,
    left: r.left - 6,
    width: Math.max(28, r.width + 12),
    height: Math.max(24, r.height + 10),
    el,
  }
  for (const d of [100, 240, 420]) {
    window.setTimeout(syncButtonSpotlightRect, d)
  }
  if (spotlightTimer !== null) window.clearTimeout(spotlightTimer)
  spotlightTimer = window.setTimeout(() => {
    clearButtonSpotlight()
  }, 7500)
}

async function generateSubToken() {
  issuingToken.value = true
  try {
    const { data } = await authApi.issueAiSubToken(24)
    issuedSubToken.value = data
  } catch (err: any) {
    copyToast.value = `签发失败：${err.response?.data?.detail || err.message}`
  } finally {
    issuingToken.value = false
  }
}

async function copyText(txt: string, okMsg: string) {
  try {
    await navigator.clipboard.writeText(txt)
    copyToast.value = okMsg
    window.setTimeout(() => {
      if (copyToast.value === okMsg) copyToast.value = ''
    }, 2400)
  } catch {
    copyToast.value = '复制失败，请手动选中复制'
  }
}

const sampleCurlSnippet = computed(() => {
  const origin = typeof window !== 'undefined' ? window.location.origin : 'http://localhost:8088'
  const tok = issuedSubToken.value?.access_token || '<AI_READONLY_SUB_TOKEN>'
  return `curl -H "Authorization: Bearer ${tok}" "${origin}/api/ai-analyst/contention-runs?limit=5"`
})

function formatInlineSegments(line: string): Array<{ type: 'text' | 'bold' | 'code'; val: string }> {
  const parts = line.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).filter(Boolean)
  return parts.map((p) => {
    if (p.startsWith('**') && p.endsWith('**') && p.length > 4) {
      return { type: 'bold', val: p.slice(2, -2) }
    }
    if (p.startsWith('`') && p.endsWith('`') && p.length > 2) {
      return { type: 'code', val: p.slice(1, -1) }
    }
    return { type: 'text', val: p }
  })
}

function handleGlobalKeydown(ev: KeyboardEvent) {
  if (ev.key === 'Escape') {
    if (buttonSpotlight.value) {
      ev.preventDefault()
      clearButtonSpotlight()
      return
    }
    if (props.open) {
      ev.preventDefault()
      emit('update:open', false)
      return
    }
  }

  // Alt + A：随时唤起 / 收起悬浮 AI 助手对话框
  const isAltA = ev.altKey && !ev.ctrlKey && !ev.metaKey && (ev.code === 'KeyA' || ev.key.toLowerCase() === 'a')
  if (isAltA) {
    ev.preventDefault()
    if (props.open && activeTab.value === 'chat') {
      emit('update:open', false)
    } else {
      activeTab.value = 'chat'
      emit('update:open', true)
      nextTick(() => chatInputRef.value?.focus())
    }
    return
  }

  // Alt + H：直接弹出当前页面按钮与配置操作提示
  const isAltH = ev.altKey && !ev.ctrlKey && !ev.metaKey && (ev.code === 'KeyH' || ev.key.toLowerCase() === 'h')
  if (isAltH) {
    ev.preventDefault()
    if (props.open && activeTab.value === 'guide') {
      emit('update:open', false)
    } else {
      activeTab.value = 'guide'
      emit('update:open', true)
    }
  }
}

onMounted(() => {
  window.addEventListener('keydown', handleGlobalKeydown)
  window.addEventListener('scroll', syncButtonSpotlightRect, true)
  window.addEventListener('resize', syncButtonSpotlightRect)
})

onUnmounted(() => {
  window.removeEventListener('keydown', handleGlobalKeydown)
  window.removeEventListener('scroll', syncButtonSpotlightRect, true)
  window.removeEventListener('resize', syncButtonSpotlightRect)
  clearButtonSpotlight()
})
</script>

<template>
  <div>
    <!-- 页面按钮导引追光框（AI 助手只读高亮提示按钮位置，不越权自动执行） -->
    <div
      v-if="buttonSpotlight"
      class="ai-btn-spotlight"
      :style="{
        top: `${buttonSpotlight.top}px`,
        left: `${buttonSpotlight.left}px`,
        width: `${buttonSpotlight.width}px`,
        height: `${buttonSpotlight.height}px`,
      }"
      @click="clearButtonSpotlight"
    >
      <div class="abs-callout" :class="buttonSpotlight.top > 56 ? 'above' : 'below'">
        <strong>📍 {{ buttonSpotlight.label }}（点击「{{ buttonSpotlight.buttonText }}」）</strong>
        <span>{{ buttonSpotlight.tip }}</span>
      </div>
    </div>

    <!-- 右下角非阻塞悬浮 AI 只读分析与操作导引助手 (Alt+A / Alt+H) -->
    <aside v-if="open" class="ai-copilot-shell" role="dialog" aria-label="AI 只读分析与操作导引助手">
      <header class="acs-head">
        <div class="acs-title-wrap">
          <div class="acs-title-row">
            <strong>AI 只读分析与导引助手</strong>
            <span class="acs-role-pill" title="权限严格低于普通用户：仅允许调用只读分析接口，禁止下发SSH命令或修改实验">
              只读子用户 ai_analyst
            </span>
          </div>
          <p class="acs-sub">
            <kbd>Alt+A</kbd> 对话分析 · <kbd>Alt+H</kbd> 本页按钮提示 · <kbd>Esc</kbd> 收起（零修改/零下发权限）
          </p>
        </div>
        <button type="button" class="acs-close" title="收起 (Esc)" @click="emit('update:open', false)">✕</button>
      </header>

      <!-- 三大功能分层切换条 -->
      <div class="acs-tabs">
        <button
          type="button"
          :class="{ active: activeTab === 'guide' }"
          @click="activeTab = 'guide'"
        >
          本页按钮与配置提示
        </button>
        <button
          type="button"
          :class="{ active: activeTab === 'chat' }"
          @click="activeTab = 'chat'; nextTick(() => chatInputRef?.focus())"
        >
          对话与数据分析
        </button>
        <button
          type="button"
          :class="{ active: activeTab === 'subapi' }"
          @click="activeTab = 'subapi'"
        >
          只读接口与子令牌
        </button>
      </div>

      <!-- ==================== Tab 1: 当前页面操作与配置提示 ==================== -->
      <div v-if="activeTab === 'guide'" class="acs-body">
        <div v-if="loadingGuide && !currentGuide" class="acs-muted">正在识别当前页面控件...</div>
        <template v-else-if="currentGuide">
          <div class="guide-page-box">
            <div class="gpb-tag">当前页面</div>
            <h4>{{ currentGuide.page_title }}</h4>
            <p>{{ currentGuide.summary }}</p>
          </div>

          <div class="guide-sec">
            <div class="gs-title">1. 对应按钮与操作入口（点击可在界面高亮定位）</div>
            <div class="guide-btn-list">
              <div v-for="(btn, bi) in currentGuide.key_buttons" :key="bi" class="gbl-item">
                <div class="gbl-main">
                  <strong>「{{ btn.button_text }}」</strong>
                  <span class="gbl-lbl">{{ btn.label }}</span>
                  <p>{{ btn.tip }}</p>
                </div>
                <button
                  type="button"
                  class="gbl-locate"
                  @click="locateAndHighlightButton(btn)"
                >
                  📍 定位
                </button>
              </div>
            </div>
          </div>

          <div class="guide-sec">
            <div class="gs-title">2. 推荐配置与实验要点</div>
            <ul class="guide-tips-ul">
              <li v-for="(tip, ti) in currentGuide.recommended_configs" :key="ti">
                {{ tip }}
              </li>
            </ul>
          </div>

          <details v-if="paramCheatSheet.length" class="guide-fold">
            <summary>多核干扰通道工作集与步长速查表</summary>
            <ul class="guide-tips-ul">
              <li v-for="(rule, ri) in paramCheatSheet" :key="ri">{{ rule }}</li>
            </ul>
          </details>
        </template>
      </div>

      <!-- ==================== Tab 2: 交互式只读数据分析对话 ==================== -->
      <div v-else-if="activeTab === 'chat'" class="acs-chat-wrap">
        <div class="acs-chat-bar">
          <select v-model.number="selectedBoardId" class="acs-sel" title="分析目标开发板">
            <option :value="0">默认开发板</option>
            <option v-for="b in boards" :key="b.id" :value="b.id">
              {{ b.name }} ({{ b.status }})
            </option>
          </select>

          <select
            v-if="llmConfigs.length > 0"
            v-model="selectedConfigId"
            class="acs-sel"
            title="选择用于只读分析的大模型"
          >
            <option v-for="c in llmConfigs" :key="c.id" :value="c.id">
              {{ c.name }} ({{ c.model_name }})
            </option>
          </select>
          <span v-else-if="envFallback" class="acs-engine-tag">{{ envFallback.display_name }}</span>
          <span v-else class="acs-engine-tag">内置只读分析引擎</span>

          <button
            type="button"
            class="acs-mini-btn"
            title="前往接入或切换 Gemini / DeepSeek / Qwen / 本地 Ollama 模型"
            @click="router.push('/ai-agent'); emit('update:open', false)"
          >
            ⚙️ 模型
          </button>
          <button
            v-if="messages.length > 0"
            type="button"
            class="acs-mini-btn"
            title="清空当前对话记录"
            @click="clearChat"
          >
            清空
          </button>
        </div>

        <div ref="chatScrollRef" class="acs-msg-list">
          <div v-if="messages.length === 0" class="acs-welcome">
            <p>我是运行在 <strong>只读子用户 (<code>ai_analyst</code>)</strong> 权限下的分析助手，可随时读取平台实测数据或提示按钮配置（不会改库或操作开发板）：</p>
            <div class="acs-quick-chips">
              <button type="button" @click="sendQuestion('提示当前页面的核心按钮位置与推荐配置步骤')">
                📍 提示本页按钮与配置
              </button>
              <button type="button" @click="sendQuestion('分析最近一次多核干扰实测的耗时分布、同步开销与波动情况')">
                ⏱️ 分析最近实测耗时数据
              </button>
              <button type="button" @click="sendQuestion('解读最新实测记录中的 PMU 硬件性能计数器与缓存/TLB 缺失率')">
                📊 解读 PMU 硬件计数比率
              </button>
              <button type="button" @click="sendQuestion('查询最坏干扰搜索 Top 候选并说明如何在多板协同中套用')">
                🔍 查看最坏干扰搜索结果
              </button>
            </div>
          </div>

          <div v-for="(m, mi) in messages" :key="mi" class="acs-msg" :class="m.role">
            <div class="am-meta">
              <span>{{ m.role === 'user' ? '你' : 'AI 只读分析助手' }}</span>
              <code v-if="m.model">{{ m.model }}</code>
            </div>
            <div class="am-bubble">
              <div
                v-for="(ln, li) in m.content.split('\n')"
                :key="li"
                class="am-line"
                :class="{ heading: ln.startsWith('### ') }"
              >
                <template v-for="(seg, si) in formatInlineSegments(ln.replace(/^###\s+/, ''))" :key="si">
                  <strong v-if="seg.type === 'bold'">{{ seg.val }}</strong>
                  <code v-else-if="seg.type === 'code'" class="am-code">{{ seg.val }}</code>
                  <span v-else>{{ seg.val }}</span>
                </template>
              </div>
            </div>
            <div v-if="m.buttons?.length" class="am-btn-pills">
              <button
                v-for="(b, bi) in m.buttons"
                :key="bi"
                type="button"
                class="am-loc-pill"
                @click="locateAndHighlightButton(b)"
              >
                📍 定位「{{ b.button_text }}」
              </button>
            </div>
          </div>

          <div v-if="sending" class="acs-msg assistant">
            <div class="am-meta"><span>AI 只读分析助手</span></div>
            <div class="am-bubble muted">正在通过只读分析接口读取数据...</div>
          </div>
        </div>

        <div class="acs-input-row">
          <input
            ref="chatInputRef"
            v-model="chatInput"
            type="text"
            placeholder="提问配置方法或让 AI 分析实验数据 (Enter 发送)..."
            :disabled="sending"
            @keyup.enter="sendQuestion()"
          />
          <button
            type="button"
            class="acs-send-btn"
            :disabled="sending || !chatInput.trim()"
            @click="sendQuestion()"
          >
            发送
          </button>
        </div>
      </div>

      <!-- ==================== Tab 3: 只读 AI 子用户令牌与开放分析接口 ==================== -->
      <div v-else class="acs-body">
        <div class="subapi-banner">
          <strong>
            权限层级：<code>admin</code> &gt; <code>user</code> (普通用户) &gt; <code>viewer</code> &gt; <code>ai_analyst</code> (AI 子用户)
          </strong>
          <p>
            使用下方派生的 <code>ai_analyst</code> 只读子令牌，外部 AI 模型（如 Claude / Gemini / GPT / Python 分析脚本）只能调用只读分析接口；任何 <code>POST / PUT / DELETE</code> 修改或板端 SSH 命令在网关层一律返回 <code>HTTP 403</code> 拦截。
          </p>
        </div>

        <div class="subapi-token-box">
          <div class="stb-head">
            <strong>派生 24 小时只读 AI 子用户令牌</strong>
            <button
              type="button"
              class="acs-send-btn sm"
              :disabled="issuingToken"
              @click="generateSubToken"
            >
              {{ issuingToken ? '签发中...' : issuedSubToken ? '重新签发令牌' : '生成只读子令牌' }}
            </button>
          </div>

          <div v-if="issuedSubToken" class="stb-result">
            <div class="stb-badges">
              <span class="ok-pill">角色: {{ issuedSubToken.sub_role }}</span>
              <span class="ok-pill">权限: {{ issuedSubToken.allowed_permissions.join(', ') }}</span>
            </div>
            <div class="stb-code-row">
              <code>{{ issuedSubToken.access_token.slice(0, 36) }}...</code>
              <button
                type="button"
                class="acs-mini-btn"
                @click="copyText(issuedSubToken.access_token, '已复制只读 AI 子用户 Token')"
              >
                复制 Token
              </button>
              <button
                type="button"
                class="acs-mini-btn"
                @click="copyText(sampleCurlSnippet, '已复制 curl 只读调用示例')"
              >
                复制 curl 示例
              </button>
            </div>
          </div>
          <div v-if="copyToast" class="stb-toast">{{ copyToast }}</div>
        </div>

        <div v-if="capabilities" class="guide-sec">
          <div class="gs-title">开放给 AI 子用户的只读分析接口 ({{ capabilities.readonly_endpoints.length }})</div>
          <div class="ep-list">
            <div v-for="(ep, ei) in capabilities.readonly_endpoints" :key="ei" class="ep-item">
              <div class="ep-top">
                <span class="ep-m">{{ ep.method }}</span>
                <code>{{ ep.path }}</code>
              </div>
              <p>{{ ep.desc }}</p>
            </div>
          </div>
        </div>
      </div>
    </aside>
  </div>
</template>

<style scoped>
.ai-btn-spotlight {
  position: fixed;
  z-index: 3450;
  pointer-events: auto;
  cursor: pointer;
  border: 2.5px solid #d97706;
  border-radius: 6px;
  background: rgba(245, 158, 11, 0.14);
  box-shadow: 0 0 0 4px rgba(245, 158, 11, 0.25), 0 8px 24px rgba(15, 23, 42, 0.22);
  animation: aiPulseRing 1.3s ease-in-out infinite;
}

@keyframes aiPulseRing {
  0%, 100% {
    box-shadow: 0 0 0 3px rgba(245, 158, 11, 0.28), 0 6px 20px rgba(15, 23, 42, 0.18);
  }
  50% {
    box-shadow: 0 0 0 8px rgba(245, 158, 11, 0.12), 0 8px 24px rgba(15, 23, 42, 0.24);
  }
}

.abs-callout {
  position: absolute;
  left: 0;
  min-width: 240px;
  max-width: 340px;
  background: #1e293b;
  color: #f8fafc;
  border-left: 3.5px solid #f59e0b;
  border-radius: 5px;
  padding: 6px 10px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  box-shadow: 0 8px 22px rgba(15, 23, 42, 0.3);
}

.abs-callout.above {
  bottom: calc(100% + 8px);
}

.abs-callout.below {
  top: calc(100% + 8px);
}

.abs-callout strong {
  font-size: 11.8px;
  color: #fbbf24;
}

.abs-callout span {
  font-size: 11px;
  color: #e2e8f0;
  line-height: 1.4;
}

.ai-copilot-shell {
  position: fixed;
  right: 18px;
  bottom: 18px;
  z-index: 3380;
  width: 425px;
  max-width: calc(100vw - 24px);
  height: min(630px, calc(100vh - 76px));
  background: #ffffff;
  border: 1px solid #b8c9c3;
  border-top: 3.5px solid var(--rvs-accent, #1e6f5c);
  border-radius: 10px;
  box-shadow: 0 16px 42px rgba(15, 23, 42, 0.22), 0 2px 8px rgba(15, 23, 42, 0.08);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  color: #1e293b;
}

.acs-head {
  background: #1f2d2a;
  color: #f1f5f9;
  padding: 10px 13px;
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 8px;
}

.acs-title-row {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

.acs-title-row strong {
  font-size: 13.5px;
  color: #ffffff;
}

.acs-role-pill {
  background: rgba(59, 163, 140, 0.24);
  border: 1px solid rgba(178, 223, 212, 0.45);
  color: #b2dfd4;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-size: 10.2px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 3px;
}

.acs-sub {
  margin: 4px 0 0 0;
  font-size: 10.8px;
  color: #cbd5e1;
}

.acs-sub kbd {
  background: rgba(255, 255, 255, 0.14);
  border: 1px solid rgba(255, 255, 255, 0.26);
  border-radius: 3px;
  padding: 0 4px;
  font-family: 'Consolas', monospace;
  font-size: 10px;
  color: #ffffff;
}

.acs-close {
  background: none;
  border: none;
  color: #cbd5e1;
  font-size: 15px;
  cursor: pointer;
  padding: 2px 4px;
}

.acs-close:hover {
  color: #ffffff;
}

.acs-tabs {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  background: #eff4f2;
  border-bottom: 1px solid #d2e0db;
}

.acs-tabs button {
  background: transparent;
  border: none;
  border-bottom: 2.5px solid transparent;
  padding: 8px 6px;
  font-size: 11.8px;
  font-weight: 600;
  color: #475569;
  cursor: pointer;
}

.acs-tabs button:hover {
  color: #0f172a;
  background: rgba(255, 255, 255, 0.5);
}

.acs-tabs button.active {
  color: var(--rvs-accent, #1e6f5c);
  font-weight: 700;
  background: #ffffff;
  border-bottom-color: var(--rvs-accent, #1e6f5c);
}

.acs-body {
  flex: 1;
  overflow-y: auto;
  padding: 12px 13px;
  display: flex;
  flex-direction: column;
  gap: 11px;
}

.guide-page-box {
  background: #f4f9f7;
  border: 1px solid #cce0d9;
  border-radius: 6px;
  padding: 9px 11px;
}

.gpb-tag {
  display: inline-block;
  font-size: 10px;
  font-weight: 700;
  color: var(--rvs-accent, #1e6f5c);
  background: #e2f1ec;
  padding: 1px 6px;
  border-radius: 3px;
  margin-bottom: 4px;
}

.guide-page-box h4 {
  margin: 0 0 4px 0;
  font-size: 13px;
  color: #0f172a;
}

.guide-page-box p {
  margin: 0;
  font-size: 11.6px;
  line-height: 1.5;
  color: #334155;
}

.guide-sec {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.gs-title {
  font-size: 11.8px;
  font-weight: 700;
  color: #0f172a;
}

.guide-btn-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.gbl-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  padding: 7px 9px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 5px;
}

.gbl-main strong {
  font-size: 12px;
  color: #0f172a;
}

.gbl-lbl {
  font-size: 10.8px;
  color: #64748b;
  margin-left: 5px;
}

.gbl-main p {
  margin: 2px 0 0 0;
  font-size: 11.2px;
  color: #475569;
  line-height: 1.42;
}

.gbl-locate {
  flex-shrink: 0;
  background: #ffffff;
  border: 1px solid var(--rvs-accent, #1e6f5c);
  color: var(--rvs-accent, #1e6f5c);
  border-radius: 4px;
  padding: 4px 8px;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}

.gbl-locate:hover {
  background: var(--rvs-accent, #1e6f5c);
  color: #ffffff;
}

.guide-tips-ul {
  margin: 0;
  padding-left: 16px;
  font-size: 11.5px;
  line-height: 1.55;
  color: #334155;
}

.guide-tips-ul li {
  margin-bottom: 4px;
}

.guide-fold {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 5px;
  padding: 7px 10px;
  font-size: 11.6px;
}

.guide-fold summary {
  font-weight: 700;
  cursor: pointer;
  color: #1e293b;
}

.guide-fold ul {
  margin-top: 6px;
}

/* ==================== Chat Tab ==================== */
.acs-chat-wrap {
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.acs-chat-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  padding: 7px 10px;
  background: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
}

.acs-sel {
  border: 1px solid #cbd5e1;
  border-radius: 4px;
  background: #ffffff;
  font-size: 11.2px;
  padding: 3px 6px;
  color: #1e293b;
  max-width: 145px;
}

.acs-engine-tag {
  font-size: 10.8px;
  background: #e6f4f0;
  color: #1e6f5c;
  padding: 2px 6px;
  border-radius: 3px;
  font-weight: 600;
}

.acs-mini-btn {
  margin-left: auto;
  background: #ffffff;
  border: 1px solid #cbd5e1;
  border-radius: 4px;
  padding: 2.5px 7px;
  font-size: 11px;
  font-weight: 600;
  color: #334155;
  cursor: pointer;
}

.acs-mini-btn + .acs-mini-btn {
  margin-left: 0;
}

.acs-msg-list {
  flex: 1;
  overflow-y: auto;
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.acs-welcome {
  font-size: 11.8px;
  line-height: 1.55;
  color: #334155;
}

.acs-welcome p {
  margin: 0 0 8px 0;
}

.acs-quick-chips {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.acs-quick-chips button {
  text-align: left;
  background: #f6faf8;
  border: 1px solid #cde0d9;
  border-radius: 5px;
  padding: 7px 10px;
  font-size: 11.6px;
  font-weight: 600;
  color: #1e293b;
  cursor: pointer;
}

.acs-quick-chips button:hover {
  background: #e8f3ef;
  border-color: var(--rvs-accent, #1e6f5c);
}

.acs-msg {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.am-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 10.5px;
  color: #64748b;
}

.am-meta code {
  background: #f1f5f9;
  padding: 0 5px;
  border-radius: 3px;
  font-size: 10px;
}

.am-bubble {
  background: #f4f7f9;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  padding: 8px 10px;
  font-size: 12px;
  line-height: 1.56;
  color: #1e293b;
}

.acs-msg.user .am-bubble {
  background: #e6f4f0;
  border-color: #c2ded5;
}

.am-bubble.muted {
  color: #64748b;
  font-style: italic;
}

.am-line {
  min-height: 6px;
}

.am-line.heading {
  font-weight: 700;
  color: #0f172a;
  margin-top: 3px;
  margin-bottom: 2px;
}

.am-code {
  background: #ffffff;
  border: 1px solid #d5e0dc;
  border-radius: 3px;
  padding: 0 4px;
  font-family: 'Consolas', monospace;
  font-size: 11px;
  color: #0f3d32;
}

.am-btn-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 2px;
}

.am-loc-pill {
  background: #fffbeb;
  border: 1px solid #fcd34d;
  color: #92400e;
  border-radius: 4px;
  padding: 2px 7px;
  font-size: 10.8px;
  font-weight: 600;
  cursor: pointer;
}

.am-loc-pill:hover {
  background: #fef3c7;
}

.acs-input-row {
  display: flex;
  gap: 6px;
  padding: 8px 10px;
  border-top: 1px solid #e2e8f0;
  background: #ffffff;
}

.acs-input-row input {
  flex: 1;
  border: 1px solid #cbd5e1;
  border-radius: 5px;
  padding: 7px 9px;
  font-size: 12.2px;
  outline: none;
}

.acs-input-row input:focus {
  border-color: var(--rvs-accent, #1e6f5c);
}

.acs-send-btn {
  background: var(--rvs-accent, #1e6f5c);
  color: #ffffff;
  border: none;
  border-radius: 5px;
  padding: 7px 13px;
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}

.acs-send-btn.sm {
  padding: 4px 10px;
  font-size: 11.2px;
}

.acs-send-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* ==================== Sub-User API Tab ==================== */
.subapi-banner {
  background: #f4f9f7;
  border: 1px solid #c8ded7;
  border-radius: 6px;
  padding: 8px 10px;
  font-size: 11.5px;
  line-height: 1.52;
}

.subapi-banner strong {
  display: block;
  margin-bottom: 3px;
  color: #0f3d32;
}

.subapi-banner p {
  margin: 0;
  color: #334155;
}

.subapi-banner code,
.acs-welcome code {
  background: #ffffff;
  border: 1px solid #cde0d9;
  border-radius: 3px;
  padding: 0 4px;
  font-family: 'Consolas', monospace;
  font-size: 10.8px;
  color: #0f3d32;
}

.subapi-token-box {
  background: #f8fafc;
  border: 1px solid #dce4ec;
  border-radius: 6px;
  padding: 9px 10px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.stb-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
}

.stb-badges {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-bottom: 5px;
}

.ok-pill {
  background: #e6f4f0;
  color: #1e6f5c;
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 3px;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
}

.stb-code-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.stb-code-row code {
  flex: 1;
  background: #ffffff;
  border: 1px solid #cbd5e1;
  border-radius: 4px;
  padding: 3px 6px;
  font-size: 10.8px;
  font-family: 'Consolas', monospace;
  overflow: hidden;
  text-overflow: ellipsis;
}

.stb-toast {
  font-size: 11px;
  color: #1e6f5c;
  font-weight: 700;
}

.ep-list {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.ep-item {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 4px;
  padding: 6px 8px;
}

.ep-top {
  display: flex;
  align-items: center;
  gap: 6px;
}

.ep-m {
  background: #e0f2fe;
  color: #0369a1;
  font-family: 'Consolas', monospace;
  font-size: 10px;
  font-weight: 700;
  padding: 1px 5px;
  border-radius: 3px;
}

.ep-top code {
  font-family: 'Consolas', monospace;
  font-size: 11px;
  font-weight: 700;
  color: #0f172a;
}

.ep-item p {
  margin: 2px 0 0 0;
  font-size: 11px;
  color: #475569;
}
</style>
