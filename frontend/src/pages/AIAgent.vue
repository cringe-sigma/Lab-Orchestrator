<script setup lang="ts">
import { ref, computed, watch, onMounted, nextTick } from 'vue'
import {
  experimentApi,
  boardApi,
  llmApi,
  type BoardData,
  type LLMConfigItem,
  type LLMPreset,
} from '../api/client'

interface ChatMsg {
  role: 'user' | 'assistant'
  content: string
  model?: string
}

const boards = ref<BoardData[]>([])
const selectedBoardId = ref<number>(0)
const messages = ref<ChatMsg[]>([])
const input = ref('')
const sending = ref(false)
const msgContainer = ref<HTMLDivElement | null>(null)

// 多模型状态
const presets = ref<LLMPreset[]>([])
const llmConfigs = ref<LLMConfigItem[]>([])
const envFallback = ref<{ display_name: string; provider_type: string; model_name: string } | null>(null)
const selectedConfigId = ref<number | null>(null)

// 模型配置弹窗状态
const showModal = ref(false)
const editingId = ref<number | null>(null)
const activePresetKey = ref('gemini')
const form = ref({
  name: 'Google Gemini',
  provider_type: 'gemini',
  base_url: 'https://generativelanguage.googleapis.com/v1beta',
  model_name: 'gemini-4-hydrogen',
  api_key: '',
  is_default: true,
})
const modelHint = ref('gemini-4-hydrogen, gemini-4-neon, gemini-4-argon, gemini-4-carbon, gemini-3.5-flash-lite')
const initError = ref('')
const testing = ref(false)
const testResult = ref<{ ok: boolean; text: string } | null>(null)
const saving = ref(false)
const saveError = ref('')

const hasAnyModel = computed(() => llmConfigs.value.length > 0 || !!envFallback.value)

const currentBoard = computed(() => boards.value.find((b) => b.id === selectedBoardId.value) || null)

async function loadChatHistoryForBoard(boardId: number) {
  if (!boardId) return
  try {
    const res = await experimentApi.getAiChatHistory(boardId)
    messages.value = res.data.messages || []
    await scrollBottom()
  } catch {
    messages.value = []
  }
}

watch(selectedBoardId, (newId) => {
  if (newId) {
    loadChatHistoryForBoard(newId)
  }
})

async function loadInitial() {
  initError.value = ''
  try {
    const [bRes, pRes, cRes] = await Promise.all([
      boardApi.list(),
      llmApi.presets(),
      llmApi.listConfigs(),
    ])
    boards.value = bRes.data
    if (boards.value.length > 0 && !selectedBoardId.value) {
      const online = boards.value.find((b) => b.status === 'online' || b.status === 'busy') || boards.value[0]
      selectedBoardId.value = online.id
    } else if (selectedBoardId.value) {
      await loadChatHistoryForBoard(selectedBoardId.value)
    }
    presets.value = pRes.data.presets
    llmConfigs.value = cRes.data.configs
    envFallback.value = cRes.data.env_fallback

    const def = llmConfigs.value.find((c) => c.is_default) || llmConfigs.value[0]
    selectedConfigId.value = def ? def.id : null
  } catch (err: any) {
    initError.value = `初始化接口请求失败：${err.response?.data?.detail || err.message}（未自动重试）`
  }
}

onMounted(loadInitial)

async function refreshConfigs() {
  const cRes = await llmApi.listConfigs()
  llmConfigs.value = cRes.data.configs
  envFallback.value = cRes.data.env_fallback
  if (
    selectedConfigId.value &&
    !llmConfigs.value.some((c) => c.id === selectedConfigId.value)
  ) {
    const def = llmConfigs.value.find((c) => c.is_default) || llmConfigs.value[0]
    selectedConfigId.value = def ? def.id : null
  } else if (!selectedConfigId.value && llmConfigs.value.length > 0) {
    const def = llmConfigs.value.find((c) => c.is_default) || llmConfigs.value[0]
    selectedConfigId.value = def.id
  }
}

function openSettingsModal() {
  showModal.value = true
  resetFormWithPreset('gemini')
}

function resetFormWithPreset(key: string) {
  editingId.value = null
  activePresetKey.value = key
  testResult.value = null
  saveError.value = ''
  const p = presets.value.find((x) => x.key === key)
  if (p) {
    form.value = {
      name: p.label.split(' ')[0],
      provider_type: p.provider_type,
      base_url: p.base_url,
      model_name: p.default_model,
      api_key: '',
      is_default: true,
    }
    modelHint.value = p.placeholder_models
  }
}

function startEditConfig(cfg: LLMConfigItem) {
  editingId.value = cfg.id
  activePresetKey.value = ''
  testResult.value = null
  saveError.value = ''
  form.value = {
    name: cfg.name,
    provider_type: cfg.provider_type,
    base_url: cfg.base_url,
    model_name: cfg.model_name,
    api_key: '', // 留空表示不修改原密钥
    is_default: cfg.is_default,
  }
}

async function handleTestForm() {
  testing.value = true
  testResult.value = null
  try {
    const res = await llmApi.testConnection({
      config_id: editingId.value,
      provider_type: form.value.provider_type,
      base_url: form.value.base_url,
      api_key: form.value.api_key,
      model_name: form.value.model_name,
    })
    if (res.data.success) {
      testResult.value = {
        ok: true,
        text: `✅ 连通成功 (${res.data.latency_ms} ms) · 回复: ${res.data.reply}`,
      }
    } else {
      testResult.value = { ok: false, text: `❌ 连通失败: ${res.data.error}` }
    }
  } catch (err: any) {
    testResult.value = {
      ok: false,
      text: '❌ 请求异常: ' + (err.response?.data?.detail || err.message),
    }
  } finally {
    testing.value = false
  }
}

async function handleTestSaved(cfg: LLMConfigItem) {
  testing.value = true
  testResult.value = { ok: true, text: `⏳ 正在测试 ${cfg.name} (${cfg.model_name})...` }
  try {
    const res = await llmApi.testConnection({ config_id: cfg.id })
    if (res.data.success) {
      testResult.value = {
        ok: true,
        text: `✅ [${cfg.name}] 连通正常 (${res.data.latency_ms} ms) · ${res.data.reply}`,
      }
    } else {
      testResult.value = { ok: false, text: `❌ [${cfg.name}] 失败: ${res.data.error}` }
    }
  } catch (err: any) {
    testResult.value = {
      ok: false,
      text: '❌ 测试出错: ' + (err.response?.data?.detail || err.message),
    }
  } finally {
    testing.value = false
  }
}

async function handleSaveConfig() {
  saveError.value = ''
  if (!form.value.name.trim() || !form.value.model_name.trim()) {
    saveError.value = '请填写配置名称与模型 ID'
    return
  }
  saving.value = true
  try {
    let saved: LLMConfigItem
    if (editingId.value) {
      const r = await llmApi.updateConfig(editingId.value, form.value)
      saved = r.data
    } else {
      const r = await llmApi.createConfig(form.value)
      saved = r.data
    }
    await refreshConfigs()
    selectedConfigId.value = saved.id
    editingId.value = null
    form.value.api_key = ''
    testResult.value = { ok: true, text: `✅ 已保存并切换至 ${saved.name} (${saved.model_name})` }
  } catch (err: any) {
    saveError.value = err.response?.data?.detail || '保存失败'
  } finally {
    saving.value = false
  }
}

async function handleSetDefault(cfg: LLMConfigItem) {
  try {
    await llmApi.activateConfig(cfg.id)
    selectedConfigId.value = cfg.id
    await refreshConfigs()
  } catch (err: any) {
    alert(err.response?.data?.detail || '切换默认失败')
  }
}

async function handleDeleteConfig(cfg: LLMConfigItem) {
  if (!confirm(`确定删除模型配置 "${cfg.name}" 吗？`)) return
  try {
    await llmApi.deleteConfig(cfg.id)
    if (editingId.value === cfg.id) editingId.value = null
    await refreshConfigs()
  } catch (err: any) {
    alert(err.response?.data?.detail || '删除失败')
  }
}

async function scrollBottom() {
  await nextTick()
  if (msgContainer.value) {
    msgContainer.value.scrollTop = msgContainer.value.scrollHeight
  }
}

async function sendPromptText(text: string) {
  input.value = text
  await sendMessage()
}

async function sendMessage() {
  if (!input.value.trim() || !selectedBoardId.value) return

  const userMsg = input.value
  input.value = ''
  messages.value.push({ role: 'user', content: userMsg })
  sending.value = true
  await scrollBottom()

  try {
    const res = await experimentApi.aiChat(
      selectedBoardId.value,
      userMsg,
      selectedConfigId.value,
    )
    messages.value.push({
      role: 'assistant',
      content: res.data.reply,
      model: res.data.model_used || undefined,
    })
  } catch (err: any) {
    messages.value.push({
      role: 'assistant',
      content: '❌ 请求失败: ' + (err.response?.data?.detail || err.message),
    })
  } finally {
    sending.value = false
    await scrollBottom()
  }
}

async function clearChat() {
  if (!selectedBoardId.value) return
  try {
    await experimentApi.clearAiChat(selectedBoardId.value)
    messages.value = []
  } catch {}
}

function providerLabel(ptype: string): string {
  return (
    {
      openai_compatible: 'OpenAI 兼容',
      gemini: 'Gemini API',
      anthropic: 'Anthropic',
    }[ptype] || ptype
  )
}
</script>

<template>
  <div class="ai-page">
    <div class="page-header">
      <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap">
        <h2 style="margin: 0">AI 只读分析助手与大模型配置</h2>
        <span
          class="rvs-info-dot"
          data-hover-tip="AI 模型严格受限于只读子用户 (ai_analyst < 普通用户) 权限：仅可调用只读分析接口与界面导引，禁止执行板端命令或修改实验。全站按 Alt+A 随时呼出悬浮助手。"
        >
          只读子用户模式 · 快捷键 Alt+A
        </span>
      </div>

      <div class="toolbar-controls">
        <div class="ctrl-item">
          <label>目标板卡：</label>
          <select v-model.number="selectedBoardId">
            <option v-for="b in boards" :key="b.id" :value="b.id">
              {{ b.name }} ({{ b.status }}{{ b.locked_by_name ? ' · 锁定:' + b.locked_by_name : '' }})
            </option>
          </select>
        </div>

        <div class="ctrl-item">
          <label>模型：</label>
          <select v-if="llmConfigs.length > 0" v-model="selectedConfigId" class="model-select">
            <option v-for="c in llmConfigs" :key="c.id" :value="c.id">
              {{ c.is_default ? '★ ' : '' }}{{ c.name }} ({{ c.model_name }})
            </option>
          </select>
          <span v-else-if="envFallback" class="env-badge">
            {{ envFallback.display_name }}
          </span>
          <button v-else class="btn-warn-cfg" @click="openSettingsModal">
            未配置模型 · 点击接入
          </button>
        </div>

        <button class="btn-cfg" @click="openSettingsModal">模型设置</button>
        <button class="btn-clear" @click="clearChat" :disabled="!messages.length">清空对话</button>
      </div>
    </div>

    <div class="chat-layout">
      <div class="chat-area card">
        <div v-if="initError" class="init-err-banner">❌ {{ initError }}</div>
        <div class="chat-messages" ref="msgContainer">
          <div v-if="messages.length === 0" class="chat-hint">
            <div v-if="!hasAnyModel" class="no-model-banner">
              <strong>当前已启用内置本地只读分析引擎（免 API Key 即时可用）：</strong>
              如需接入 DeepSeek / Gemini / Qwen / 本地 Ollama 进行自由多轮深度分析，可点击右上角 <button class="inline-btn" @click="openSettingsModal">模型设置</button> 录入密钥；在全站任意实验页按 <code>Alt+A</code>（对话）或 <code>Alt+H</code>（本页按钮提示）即可弹出悬浮 AI 助手。
            </div>
            <p>只读分析与操作导引快捷提问：</p>
            <div class="quick-prompts">
              <button @click="sendPromptText(`分析板子 #${selectedBoardId} 最近一次多核干扰实测的耗时分布、同步开销与波动情况`)">
                分析最近多核实测耗时与同步开销
              </button>
              <button @click="sendPromptText(`解读最新实测记录中的 PMU 硬件性能计数器倍率与缓存/TLB 缺失率`)">
                解读最新 PMU 硬件计数与 MPKI
              </button>
              <button @click="sendPromptText(`查询板子 #${selectedBoardId} 的只读遥测快照（核数、LLC容量、调频策略、温度与外部负载）`)">
                查询板卡硬件遥测与外部负载快照
              </button>
              <button @click="sendPromptText(`查看最坏干扰搜索 Top 候选并提示如何在多板协同测试中配置按钮`)">
                查询最坏干扰搜索结果与操作指引
              </button>
            </div>
          </div>

          <div v-for="(msg, i) in messages" :key="i" class="msg" :class="msg.role">
            <div class="msg-meta">
              <span class="msg-label">{{ msg.role === 'user' ? '研究员' : '诊断助手' }}</span>
              <span v-if="msg.model" class="model-tag">{{ msg.model }}</span>
            </div>
            <div class="msg-content">{{ msg.content }}</div>
          </div>

          <div v-if="sending" class="msg assistant">
            <div class="msg-meta"><span class="msg-label">诊断助手</span></div>
            <div class="msg-content thinking">正在通过只读分析子用户接口推理...</div>
          </div>
        </div>

        <div class="chat-input">
          <input
            v-model="input"
            type="text"
            placeholder="输入你的实验需求（可随时在右上角切换不同大模型继续当前对话）..."
            @keyup.enter="sendMessage"
            :disabled="sending || !selectedBoardId"
          />
          <button
            class="btn-send"
            @click="sendMessage"
            :disabled="sending || !input.trim() || !selectedBoardId"
          >
            发送
          </button>
        </div>
      </div>

      <!-- 右侧板卡实时快照与安全说明 -->
      <div class="info-panel card">
        <h4>当前目标板卡</h4>
        <div v-if="currentBoard" class="board-mini-card">
          <div class="bm-title">
            <strong>{{ currentBoard.name }}</strong>
            <span class="bm-status" :class="currentBoard.status">{{ currentBoard.status }}</span>
          </div>
          <div class="bm-line">{{ currentBoard.username }}@{{ currentBoard.host }}</div>
          <div class="bm-line" v-if="currentBoard.hw_info?.model">{{ currentBoard.hw_info.model }}</div>
          <div class="bm-metrics" v-if="currentBoard.hw_info?.temp_c !== undefined">
            <span>{{ currentBoard.hw_info.temp_c }}°C</span>
            <span>{{ currentBoard.hw_info.governor || '—' }}</span>
            <span v-if="currentBoard.hw_info.llc_kb">LLC {{ currentBoard.hw_info.llc_kb }}K</span>
          </div>
        </div>
        <p v-else class="no-board">请先在板子管理中同步或添加板子</p>

        <details class="rvs-fold" style="margin-top: 10px">
          <summary>
            <span class="rvs-fold-title">只读子用户权限边界与快捷键说明</span>
          </summary>
          <div class="rvs-fold-body">
            <ul style="margin: 0; padding-left: 16px; font-size: 12px; color: #475569; line-height: 1.55">
              <li><strong>最低权限子用户 (<code>ai_analyst</code>)</strong>：AI 权限严格低于普通用户，仅开放 7 类只读分析接口，禁止执行板端 SSH 命令、加解锁板卡或创建/修改任何实验数据。</li>
              <li><strong>全局快捷键</strong>：在任意页面按 <code>Alt+A</code> 弹出悬浮 AI 对话助手，按 <code>Alt+H</code> 直接查看当前页面按钮位置与配置提示。</li>
              <li><strong>外部 AI 接入</strong>：在 <code>Alt+A</code> 悬浮窗「只读接口与子令牌」页签可一键生成受限只读 Token 供外部模型调用。</li>
            </ul>
          </div>
        </details>
      </div>
    </div>

    <!-- ===== 大模型配置管理弹窗 ===== -->
    <div v-if="showModal" class="modal-overlay" @click.self="showModal = false">
      <div class="llm-modal">
        <div class="modal-head">
          <div>
            <h3>⚙️ 大模型接入与切换设置</h3>
            <p>支持所有 OpenAI 兼容协议接口（DeepSeek / Qwen / GPT / 本地 Ollama & vLLM）、Google Gemini API 与 Anthropic</p>
          </div>
          <button class="close-btn" @click="showModal = false">✕</button>
        </div>

        <!-- 已保存的模型列表 -->
        <div v-if="llmConfigs.length > 0" class="saved-section">
          <h4>已保存的模型配置 ({{ llmConfigs.length }})</h4>
          <div class="saved-list">
            <div
              v-for="cfg in llmConfigs"
              :key="cfg.id"
              class="saved-item"
              :class="{ active: cfg.id === selectedConfigId }"
            >
              <div class="saved-info">
                <strong>{{ cfg.name }}</strong>
                <code class="m-chip">{{ cfg.model_name }}</code>
                <span class="p-chip">{{ providerLabel(cfg.provider_type) }}</span>
                <span class="k-chip">Key: {{ cfg.api_key_masked }}</span>
                <span v-if="cfg.is_default" class="def-chip">⭐ 默认</span>
              </div>
              <div class="saved-actions">
                <button class="btn-xs" @click="handleTestSaved(cfg)" :disabled="testing">测试</button>
                <button v-if="!cfg.is_default" class="btn-xs" @click="handleSetDefault(cfg)">设为默认</button>
                <button v-if="cfg.can_edit !== false" class="btn-xs" @click="startEditConfig(cfg)">编辑</button>
                <button v-if="cfg.can_edit !== false" class="btn-xs danger" @click="handleDeleteConfig(cfg)">删除</button>
              </div>
            </div>
          </div>
        </div>

        <!-- 新增 / 编辑模型表单 -->
        <div class="form-section">
          <div class="form-sec-head">
            <h4>{{ editingId ? `编辑模型配置 #${editingId}` : '新增大模型接入（点击厂商一键填预设）' }}</h4>
            <button v-if="editingId" class="btn-xs" @click="resetFormWithPreset('gemini')">+ 切回新增模式</button>
          </div>

          <div class="preset-pills" v-if="!editingId">
            <button
              v-for="p in presets"
              :key="p.key"
              type="button"
              class="preset-pill"
              :class="{ active: activePresetKey === p.key }"
              @click="resetFormWithPreset(p.key)"
            >
              {{ p.label }}
            </button>
          </div>

          <div class="form-grid">
            <div class="fg">
              <label>配置显示名称 *</label>
              <input v-model="form.name" placeholder="如: DeepSeek-V3 / 实验室本地Qwen" />
            </div>
            <div class="fg">
              <label>接口协议类型 *</label>
              <select v-model="form.provider_type">
                <option value="openai_compatible">OpenAI 兼容协议 (DeepSeek / Qwen / GPT / Ollama / vLLM)</option>
                <option value="gemini">Google Gemini 原生 API</option>
                <option value="anthropic">Anthropic Claude API</option>
              </select>
            </div>
            <div class="fg">
              <label>API Base URL</label>
              <input
                v-model="form.base_url"
                placeholder="如 https://api.deepseek.com/v1"
              />
            </div>
            <div class="fg">
              <label>模型名称 (Model ID) *</label>
              <input
                v-model="form.model_name"
                :placeholder="`常用: ${modelHint}`"
              />
            </div>
          </div>

          <div v-if="form.provider_type === 'gemini'" class="gemini-guide-box">
            💡 <strong>使用当前 Google 账号接入 Gemini：</strong>点击打开
            <a href="https://aistudio.google.com/apikey" target="_blank" rel="noopener noreferrer">
              Google AI Studio (aistudio.google.com/apikey) ↗
            </a>
            ，使用您当前登录的 Google 账号点击 <code>Create API key</code> 即可生成密钥（<code>AIza...</code>），粘贴到下方即可一键连通 Gemini 4。
          </div>

          <div class="fg">
            <label>
              API Key
              <small v-if="editingId">（留空则保持已保存的密钥不变）</small>
              <small v-else-if="activePresetKey === 'ollama'">（本地 Ollama / vLLM 可留空免填）</small>
            </label>
            <input
              v-model="form.api_key"
              type="password"
              placeholder="填入对应平台的 API Key (AIza... / sk-...)"
            />
          </div>

          <label class="chk-row">
            <input type="checkbox" v-model="form.is_default" />
            保存后设为默认激活模型
          </label>

          <div v-if="testResult" class="test-box" :class="testResult.ok ? 'ok' : 'err'">
            {{ testResult.text }}
          </div>
          <p v-if="saveError" class="err-text">{{ saveError }}</p>

          <div class="modal-foot">
            <button type="button" class="btn-test" :disabled="testing" @click="handleTestForm">
              {{ testing ? '⏳ 正在测试...' : '🔌 测试模型连通性' }}
            </button>
            <button type="button" class="btn-save" :disabled="saving" @click="handleSaveConfig">
              {{ saving ? '保存中...' : editingId ? '💾 更新配置' : '💾 保存并启用模型' }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 16px; flex-wrap: wrap; gap: 12px; }
.sub-caption { font-size: 12px; color: #718096; margin-top: 3px; }

.toolbar-controls { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.ctrl-item { display: flex; align-items: center; gap: 6px; font-size: 13px; }
.ctrl-item select { padding: 6px 10px; border: 1px solid #d0d7de; border-radius: 6px; font-size: 13px; background: #fff; }
.model-select { border-color: #90caf9 !important; background: #f5faff !important; font-weight: 600; color: #0d47a1; }
.env-badge { background: #e8f5e9; color: #1b5e20; padding: 5px 10px; border-radius: 6px; font-size: 12px; font-weight: 600; }
.btn-warn-cfg { background: #fff3cd; color: #856404; border: 1px solid #ffeeba; padding: 6px 12px; border-radius: 6px; font-size: 12px; font-weight: 600; cursor: pointer; }
.btn-cfg { background: #1a1a2e; color: #fff; border: none; padding: 7px 14px; border-radius: 6px; font-size: 13px; cursor: pointer; font-weight: 500; }
.btn-clear { background: #fff; border: 1px solid #d0d7de; padding: 6px 12px; border-radius: 6px; font-size: 13px; cursor: pointer; }
.btn-clear:disabled { color: #ccc; cursor: not-allowed; }

.chat-layout { display: grid; grid-template-columns: 1fr 270px; gap: 16px; height: calc(100vh - 175px); }
.card { background: #fff; border-radius: 10px; box-shadow: 0 1px 5px rgba(0, 0, 0, 0.06); border: 1px solid #eef0f4; }
.chat-area { display: flex; flex-direction: column; overflow: hidden; }
.chat-messages { flex: 1; overflow-y: auto; padding: 20px; }

.no-model-banner { background: #fff8e6; border: 1px solid #ffe0a3; color: #7c5800; padding: 12px 14px; border-radius: 8px; margin-bottom: 16px; font-size: 13px; line-height: 1.6; }
.init-err-banner { background: #fdecea; color: #b71c1c; border-bottom: 1px solid #f5c6cb; padding: 8px 16px; font-size: 12px; font-weight: 600; }
.gemini-guide-box { background: #eef6ff; border: 1px solid #bbdefb; color: #0d47a1; padding: 9px 12px; border-radius: 7px; font-size: 12px; line-height: 1.6; margin-bottom: 10px; }
.gemini-guide-box a { color: #1565c0; font-weight: 700; text-decoration: underline; }
.gemini-guide-box code { background: #fff; padding: 1px 5px; border-radius: 4px; font-family: 'Consolas', monospace; }
.inline-btn { background: #1a1a2e; color: #fff; border: none; padding: 2px 8px; border-radius: 4px; font-size: 12px; cursor: pointer; }

.chat-hint { color: #666; font-size: 13px; }
.quick-prompts { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 12px; }
.quick-prompts button { text-align: left; padding: 11px 14px; background: #f8fafd; border: 1px solid #e2e8f0; border-radius: 8px; cursor: pointer; font-size: 13px; color: #2d3748; transition: all 0.15s; }
.quick-prompts button:hover { background: #eef6ff; border-color: #90caf9; color: #0d47a1; }

.msg { margin-bottom: 16px; }
.msg-meta { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }
.msg-label { font-size: 12px; color: #888; }
.model-tag { font-size: 11px; background: #eef2f7; color: #4a5568; padding: 1px 7px; border-radius: 10px; font-family: 'Consolas', monospace; }
.msg-content { background: #f5f6f8; padding: 12px 16px; border-radius: 8px; font-size: 14px; line-height: 1.6; white-space: pre-wrap; word-break: break-word; }
.msg.user .msg-content { background: #e3f2fd; }
.thinking { color: #888; font-style: italic; }

.chat-input { display: flex; gap: 8px; padding: 12px 16px; border-top: 1px solid #eee; }
.chat-input input { flex: 1; padding: 10px 12px; border: 1px solid #ddd; border-radius: 6px; font-size: 14px; outline: none; }
.chat-input input:focus { border-color: #1a1a2e; }
.btn-send { background: #1a1a2e; color: #fff; border: none; padding: 10px 22px; border-radius: 6px; cursor: pointer; font-size: 14px; font-weight: 600; }
.btn-send:disabled { background: #ccc; cursor: not-allowed; }

.info-panel { padding: 18px; font-size: 13px; line-height: 1.6; overflow-y: auto; }
.info-panel h4 { margin: 14px 0 8px; color: #222; }
.info-panel h4:first-child { margin-top: 0; }
.info-panel ul { padding-left: 16px; color: #555; }
.info-panel li { margin-bottom: 7px; }
.board-mini-card { background: #f8fafd; border: 1px solid #e6ecf5; border-radius: 8px; padding: 10px 12px; font-size: 12px; }
.bm-title { display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px; }
.bm-status { padding: 1px 7px; border-radius: 10px; font-size: 11px; background: #eee; }
.bm-status.online { background: #d4edda; color: #155724; }
.bm-status.busy { background: #fff3cd; color: #856404; }
.bm-line { color: #666; font-size: 11px; margin-bottom: 3px; }
.bm-metrics { display: flex; gap: 8px; margin-top: 6px; font-family: 'Consolas', monospace; font-weight: 600; color: #1a1a2e; }
.no-board { color: #e67e22; font-size: 12px; }

/* 模型配置弹窗 */
.modal-overlay { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.48); display: flex; justify-content: center; align-items: center; z-index: 350; }
.llm-modal { background: #fff; border-radius: 12px; width: 760px; max-width: 95vw; max-height: 88vh; overflow-y: auto; padding: 22px 26px; box-shadow: 0 12px 40px rgba(0, 0, 0, 0.25); }
.modal-head { display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 1px solid #eee; padding-bottom: 12px; margin-bottom: 14px; }
.modal-head h3 { margin-bottom: 4px; }
.modal-head p { font-size: 12px; color: #666; }
.close-btn { background: none; border: none; font-size: 20px; cursor: pointer; color: #888; }

.saved-section { margin-bottom: 18px; }
.saved-section h4, .form-sec-head h4 { font-size: 14px; margin-bottom: 8px; color: #1a1a2e; }
.saved-list { display: flex; flex-direction: column; gap: 8px; }
.saved-item { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 9px 12px; border: 1px solid #e5e9f0; border-radius: 8px; background: #fafbfd; flex-wrap: wrap; }
.saved-item.active { border-color: #90caf9; background: #f2f8ff; }
.saved-info { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; font-size: 13px; }
.m-chip { font-family: 'Consolas', monospace; font-size: 11px; background: #fff; border: 1px solid #dce2ec; padding: 1px 6px; border-radius: 4px; }
.p-chip { font-size: 11px; background: #eef0f4; color: #4a5568; padding: 1px 6px; border-radius: 4px; }
.k-chip { font-size: 11px; color: #718096; font-family: 'Consolas', monospace; }
.def-chip { font-size: 11px; background: #fff3cd; color: #856404; padding: 1px 6px; border-radius: 4px; font-weight: 600; }
.saved-actions { display: flex; gap: 5px; }
.btn-xs { padding: 3px 9px; font-size: 11px; border: 1px solid #d0d7de; background: #fff; border-radius: 4px; cursor: pointer; }
.btn-xs.danger { color: #e74c3c; border-color: #f5b7b1; }

.form-section { background: #f8fafc; border: 1px solid #e6ebf2; border-radius: 10px; padding: 16px; }
.form-sec-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.preset-pills { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
.preset-pill { padding: 5px 11px; border: 1px solid #d0d7de; background: #fff; border-radius: 16px; font-size: 12px; cursor: pointer; color: #333; }
.preset-pill.active { background: #1a1a2e; color: #fff; border-color: #1a1a2e; font-weight: 600; }

.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 10px; }
.fg { display: flex; flex-direction: column; gap: 4px; margin-bottom: 8px; }
.fg label { font-size: 12px; color: #555; font-weight: 500; }
.fg input, .fg select { padding: 8px 10px; border: 1px solid #d0d7de; border-radius: 6px; font-size: 13px; background: #fff; }
.chk-row { display: flex; align-items: center; gap: 6px; font-size: 12px; color: #444; cursor: pointer; margin: 6px 0 10px; }

.test-box { padding: 8px 12px; border-radius: 6px; font-size: 12px; margin-bottom: 10px; word-break: break-all; }
.test-box.ok { background: #e8f5e9; color: #1b5e20; border: 1px solid #c8e6c9; }
.test-box.err { background: #fdecea; color: #c0392b; border: 1px solid #f5c6cb; }
.err-text { color: #e74c3c; font-size: 12px; margin-bottom: 8px; }

.modal-foot { display: flex; justify-content: flex-end; gap: 10px; }
.btn-test { background: #eef6ff; color: #1565c0; border: 1px solid #90caf9; padding: 8px 14px; border-radius: 6px; font-size: 13px; font-weight: 600; cursor: pointer; }
.btn-save { background: #1a1a2e; color: #fff; border: none; padding: 8px 18px; border-radius: 6px; font-size: 13px; font-weight: 600; cursor: pointer; }

@media (max-width: 900px) {
  .chat-layout, .form-grid, .quick-prompts { grid-template-columns: 1fr; }
}
</style>
