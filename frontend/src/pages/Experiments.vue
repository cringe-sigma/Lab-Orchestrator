<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue'
import {
  experimentApi,
  boardApi,
  type ExperimentData,
  type BoardData,
  type ExperimentTemplate,
  type StepItem,
} from '../api/client'
import { useUserStore } from '../store'

const userStore = useUserStore()
const experiments = ref<ExperimentData[]>([])
const boards = ref<BoardData[]>([])
const templates = ref<ExperimentTemplate[]>([])
const loading = ref(true)
const startingId = ref<number | null>(null)
const stoppingId = ref<number | null>(null)
const showForm = ref(false)
const createError = ref('')
const pageError = ref('')

// 详情弹窗
const detailExp = ref<ExperimentData | null>(null)

// 高危操作双重确认弹窗（CLAUDE.md 规则 2：手动输入 "我确认执行"）
const confirmExp = ref<ExperimentData | null>(null)
const confirmInput = ref('')
const confirmError = ref('')

// 仅当存在 status === 'running' 的实验时才激活按需轮询，无运行任务时零请求
let livePollTimer: ReturnType<typeof setInterval> | null = null

interface DraftStep {
  action: string
  command: string
  note: string
}

const selectedTemplateKey = ref('')
const form = ref({
  board_id: 0,
  name: '',
  description: '',
})
const draftSteps = ref<DraftStep[]>([
  { action: 'exec_command', command: 'uname -a && lscpu', note: '采集板端系统与多核信息' },
])

const statusMap: Record<string, string> = {
  pending: '待执行',
  running: '⏳ 后台运行中',
  completed: '已完成',
  failed: '失败 / 已中止',
}

function stopLivePoll() {
  if (livePollTimer) {
    clearInterval(livePollTimer)
    livePollTimer = null
  }
}

function ensureLivePollIfRunning() {
  const hasRunning =
    experiments.value.some((e) => e.status === 'running') ||
    detailExp.value?.status === 'running'
  if (!hasRunning) {
    stopLivePoll()
    return
  }
  if (livePollTimer) return
  livePollTimer = setInterval(async () => {
    const runningIds = new Set<number>()
    experiments.value.forEach((e) => {
      if (e.status === 'running') runningIds.add(e.id)
    })
    if (detailExp.value?.status === 'running') {
      runningIds.add(detailExp.value.id)
    }
    if (runningIds.size === 0) {
      stopLivePoll()
      return
    }
    try {
      for (const id of runningIds) {
        const res = await experimentApi.get(id)
        replaceExperiment(res.data)
      }
      const stillRunning =
        experiments.value.some((e) => e.status === 'running') ||
        detailExp.value?.status === 'running'
      if (!stillRunning) {
        stopLivePoll()
      }
    } catch (err: any) {
      // 遵循快速失败原则：遇到接口错误立即停止自动轮询并提示原因
      stopLivePoll()
      pageError.value = `状态刷新失败：${err.response?.data?.detail || err.message}（已停止自动刷新）`
    }
  }, 1500)
}

function replaceExperiment(updated: ExperimentData) {
  const idx = experiments.value.findIndex((e) => e.id === updated.id)
  if (idx !== -1) experiments.value[idx] = updated
  if (detailExp.value && detailExp.value.id === updated.id) {
    detailExp.value = updated
  }
}

async function loadAll() {
  loading.value = true
  pageError.value = ''
  try {
    const [eRes, bRes, tRes] = await Promise.all([
      experimentApi.list(true),
      boardApi.list(),
      experimentApi.templates(),
    ])
    experiments.value = eRes.data
    boards.value = bRes.data
    templates.value = tRes.data.templates || []
    if (boards.value.length > 0 && !form.value.board_id) {
      const onlineBoard = boards.value.find((b) => b.status === 'online') || boards.value[0]
      form.value.board_id = onlineBoard.id
    }
    ensureLivePollIfRunning()
  } catch (err: any) {
    pageError.value = `加载实验列表失败：${err.response?.data?.detail || err.message}`
  } finally {
    loading.value = false
  }
}

onMounted(loadAll)
onUnmounted(stopLivePoll)

function applyTemplate() {
  const tpl = templates.value.find((t) => t.key === selectedTemplateKey.value)
  if (!tpl) return
  form.value.name = tpl.name
  form.value.description = tpl.description
  draftSteps.value = tpl.steps.map((s) => ({
    action: s.action,
    command: s.params?.command || s.params?.firmware_path || String(s.params?.seconds || ''),
    note: s.note || '',
  }))
}

function cloneIntoForm(exp: ExperimentData) {
  const parsed = parseSteps(exp.steps)
  form.value.board_id = exp.board_id
  form.value.name = `${exp.name} (副本)`
  form.value.description = exp.description || ''
  draftSteps.value =
    parsed.length > 0
      ? parsed.map((s) => ({
          action: s.action || 'exec_command',
          command:
            s.params?.command ||
            s.params?.firmware_path ||
            s.params?.file_path ||
            String(s.params?.seconds || ''),
          note: s.note || '',
        }))
      : [{ action: 'exec_command', command: '', note: '' }]
  selectedTemplateKey.value = ''
  createError.value = ''
  showForm.value = true
  window.scrollTo({ top: 0, behavior: 'smooth' })
}

function addDraftStep() {
  draftSteps.value.push({ action: 'exec_command', command: '', note: '' })
}

function removeDraftStep(index: number) {
  if (draftSteps.value.length <= 1) return
  draftSteps.value.splice(index, 1)
}

function parseSteps(raw: string): StepItem[] {
  try {
    const arr = JSON.parse(raw || '[]')
    return Array.isArray(arr) ? arr : []
  } catch {
    return []
  }
}

async function createExperiment() {
  createError.value = ''
  const stepsPayload: StepItem[] = draftSteps.value
    .filter((s) => s.command.trim() || s.action === 'check_board_status')
    .map((s, idx) => ({
      step: idx + 1,
      action: s.action,
      params:
        s.action === 'flash_firmware'
          ? { firmware_path: s.command.trim(), tool: 'stm32flash' }
          : s.action === 'read_log'
            ? { file_path: s.command.trim() }
            : s.action === 'wait'
              ? { seconds: Number(s.command.trim()) || 3 }
              : { command: s.command.trim() },
      note: s.note.trim(),
    }))

  if (stepsPayload.length === 0) {
    createError.value = '请至少填写一个有效步骤命令'
    return
  }

  try {
    const res = await experimentApi.create({
      board_id: form.value.board_id,
      name: form.value.name.trim(),
      description: form.value.description.trim(),
      steps: stepsPayload,
    })
    experiments.value.unshift(res.data)
    showForm.value = false
    selectedTemplateKey.value = ''
    form.value.name = ''
    form.value.description = ''
    draftSteps.value = [{ action: 'exec_command', command: '', note: '' }]
  } catch (err: any) {
    createError.value = err.response?.data?.detail || '创建实验失败'
  }
}

function requestRunExperiment(exp: ExperimentData) {
  pageError.value = ''
  if (exp.has_dangerous_steps) {
    confirmExp.value = exp
    confirmInput.value = ''
    confirmError.value = ''
    return
  }
  executeExperiment(exp, '')
}

async function submitDangerousConfirm() {
  if (!confirmExp.value) return
  if (confirmInput.value.trim() !== '我确认执行') {
    confirmError.value = '请准确输入：我确认执行'
    return
  }
  const target = confirmExp.value
  const phrase = confirmInput.value.trim()
  confirmExp.value = null
  await executeExperiment(target, phrase)
}

async function executeExperiment(exp: ExperimentData, confirmText: string) {
  startingId.value = exp.id
  pageError.value = ''
  try {
    const res = await experimentApi.start(exp.id, confirmText)
    replaceExperiment(res.data)
    detailExp.value = res.data
    ensureLivePollIfRunning()
  } catch (err: any) {
    if (err.response?.status === 428) {
      confirmExp.value = exp
      confirmInput.value = ''
      confirmError.value = err.response?.data?.detail || '需要二次确认'
    } else {
      pageError.value = `启动实验 "${exp.name}" 失败：${err.response?.data?.detail || err.message}`
    }
  } finally {
    startingId.value = null
  }
}

async function handleStopExperiment(exp: ExperimentData) {
  stoppingId.value = exp.id
  try {
    const res = await experimentApi.stop(exp.id)
    replaceExperiment(res.data)
  } catch (err: any) {
    pageError.value = `停止实验失败：${err.response?.data?.detail || err.message}`
  } finally {
    stoppingId.value = null
  }
}

async function handleDeleteExperiment(exp: ExperimentData) {
  if (!confirm(`确定删除实验 "${exp.name}" (#${exp.id}) 吗？`)) return
  try {
    await experimentApi.delete(exp.id)
    experiments.value = experiments.value.filter((e) => e.id !== exp.id)
    if (detailExp.value?.id === exp.id) detailExp.value = null
  } catch (err: any) {
    pageError.value = `删除失败：${err.response?.data?.detail || err.message}`
  }
}

async function viewDetail(exp: ExperimentData) {
  try {
    const res = await experimentApi.get(exp.id)
    replaceExperiment(res.data)
    detailExp.value = res.data
    ensureLivePollIfRunning()
  } catch {
    detailExp.value = exp
  }
}

function canEditOrRun(exp: ExperimentData): boolean {
  return userStore.isAdmin || exp.user_id === userStore.userInfo?.id
}

function boardNameOf(boardId: number): string {
  const b = boards.value.find((item) => item.id === boardId)
  return b ? `${b.name} (#${b.id})` : `板子 #${boardId}`
}
</script>

<template>
  <div class="experiments-page">
    <div class="page-header">
      <div>
        <h2>🧪 实验管理（支持后台长任务与实时步骤监控）</h2>
        <p class="sub-hint">实验启动后在服务端后台异步运行并自动锁定目标板卡（单步支持最长 10 分钟，不受浏览器 60s 请求限制）</p>
      </div>
      <div class="header-btns">
        <button class="btn-sm" @click="loadAll">🔄 刷新</button>
        <button class="btn-primary" @click="showForm = !showForm">
          {{ showForm ? '收起表单' : '+ 新建实验' }}
        </button>
      </div>
    </div>

    <div v-if="pageError" class="top-err-banner">
      <span>❌ {{ pageError }}</span>
      <button class="btn-close-err" @click="pageError = ''">✕</button>
    </div>

    <!-- 新建实验表单 -->
    <div v-if="showForm" class="exp-form card">
      <div class="form-row-3">
        <div class="form-group">
          <label>目标板子 *</label>
          <select v-model.number="form.board_id">
            <option :value="0" disabled>选择板子</option>
            <option v-for="b in boards" :key="b.id" :value="b.id">
              {{ b.name }} ({{ b.status }}{{ b.locked_by_name ? ' · 🔒' + b.locked_by_name : '' }})
            </option>
          </select>
        </div>
        <div class="form-group">
          <label>从预置模板快速填充（选填）</label>
          <select v-model="selectedTemplateKey" @change="applyTemplate">
            <option value="">— 自定义空白实验 —</option>
            <option v-for="t in templates" :key="t.key" :value="t.key">
              {{ t.name }} {{ t.risk_level === 'high' ? '⚠️高危' : '' }}
            </option>
          </select>
        </div>
        <div class="form-group">
          <label>实验名称 *</label>
          <input v-model="form.name" placeholder="如: RPi4 定频与争用基准测量" />
        </div>
      </div>

      <div class="form-group">
        <label>实验说明</label>
        <input v-model="form.description" placeholder="实验目标、基准程序或参数备注" />
      </div>

      <div class="steps-editor">
        <div class="steps-header">
          <label>实验步骤序列（运行期间自动独占锁定该板卡并暂停后台 SSH 巡检防干扰）</label>
          <button type="button" class="btn-sm" @click="addDraftStep">+ 添加步骤</button>
        </div>
        <div v-for="(st, idx) in draftSteps" :key="idx" class="step-edit-row">
          <span class="step-idx">#{{ idx + 1 }}</span>
          <select v-model="st.action" class="action-select">
            <option value="exec_command">执行命令</option>
            <option value="read_log">读取文件</option>
            <option value="wait">冷却等待(秒)</option>
            <option value="check_board_status">状态检查</option>
            <option value="flash_firmware">烧录固件(高危)</option>
          </select>
          <input
            v-if="st.action !== 'check_board_status'"
            v-model="st.command"
            class="cmd-input"
            :placeholder="
              st.action === 'read_log'
                ? '/var/log/syslog'
                : st.action === 'wait'
                  ? '等待秒数 (如 5)'
                  : '输入板端执行的 shell 命令...'
            "
          />
          <input v-model="st.note" class="note-input" placeholder="步骤备注（选填）" />
          <button
            type="button"
            class="btn-remove"
            :disabled="draftSteps.length <= 1"
            @click="removeDraftStep(idx)"
          >
            ✕
          </button>
        </div>
      </div>

      <p v-if="createError" class="error-msg">{{ createError }}</p>
      <div>
        <button
          class="btn-primary"
          @click="createExperiment"
          :disabled="!form.board_id || !form.name.trim()"
        >
          创建实验
        </button>
      </div>
    </div>

    <!-- 实验列表 -->
    <div v-if="loading" class="loading">加载中...</div>
    <div v-else-if="experiments.length === 0" class="empty card">
      暂无实验记录，可点击右上角新建实验、套用多核预检模板，或通过 AI 助手生成实验计划
    </div>

    <div v-else class="exp-list">
      <div v-for="exp in experiments" :key="exp.id" class="exp-item card">
        <div class="exp-header">
          <div class="exp-title-wrap">
            <span class="exp-name">{{ exp.name }}</span>
            <span class="exp-board">{{ boardNameOf(exp.board_id) }}</span>
            <span class="step-count-tag">{{ parseSteps(exp.steps).length }} 步</span>
            <span v-if="exp.is_ai_driven" class="ai-tag">🤖 AI 生成</span>
            <span v-if="exp.has_dangerous_steps" class="danger-tag">⚠️ 含高危步骤</span>
          </div>
          <span class="exp-status" :class="exp.status">
            {{ statusMap[exp.status] || exp.status }}
          </span>
        </div>
        <div class="exp-desc" v-if="exp.description">{{ exp.description }}</div>
        <div class="exp-summary" v-if="exp.result_summary">
          📌 {{ exp.result_summary }}
        </div>
        <div class="exp-actions">
          <span class="exp-time">创建于 {{ new Date(exp.created_at).toLocaleString() }}</span>
          <div class="exp-btns">
            <button class="btn-sm" @click="viewDetail(exp)">📋 实时输出与步骤</button>
            <button class="btn-sm" @click="cloneIntoForm(exp)" title="复制步骤修改为新实验">
              📑 复制修改
            </button>

            <button
              v-if="exp.status === 'running' && canEditOrRun(exp)"
              class="btn-sm btn-stop"
              :disabled="stoppingId === exp.id"
              @click="handleStopExperiment(exp)"
            >
              {{ stoppingId === exp.id ? '停止中...' : '⏹ 停止运行' }}
            </button>
            <button
              v-else-if="canEditOrRun(exp)"
              class="btn-sm btn-run"
              :disabled="startingId === exp.id"
              @click="requestRunExperiment(exp)"
            >
              {{ startingId === exp.id ? '启动中...' : exp.status === 'pending' ? '▶ 运行' : '↻ 重新运行' }}
            </button>

            <button
              v-if="exp.status !== 'running' && canEditOrRun(exp)"
              class="btn-sm btn-del"
              @click="handleDeleteExperiment(exp)"
              title="删除该实验记录"
            >
              🗑
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- 高危操作双重确认弹窗 -->
    <div v-if="confirmExp" class="modal-overlay" @click.self="confirmExp = null">
      <div class="modal danger-modal">
        <h3>⚠️ 高危实验操作双重确认</h3>
        <p>实验 <strong>{{ confirmExp.name }}</strong> 包含以下高危步骤：</p>
        <ul class="warn-list">
          <li v-for="(w, i) in confirmExp.dangerous_warnings" :key="i">{{ w }}</li>
        </ul>
        <div class="plan-preview">
          <div v-for="s in parseSteps(confirmExp.steps)" :key="s.step" class="preview-step">
            <strong>步骤 {{ s.step }} ({{ s.action }}):</strong>
            <code>{{ s.params?.command || s.params?.firmware_path || JSON.stringify(s.params) }}</code>
          </div>
        </div>
        <p class="confirm-prompt">
          请核对以上计划，确认无误后在下方手动输入 <strong>我确认执行</strong> 以继续：
        </p>
        <input
          v-model="confirmInput"
          class="confirm-input"
          placeholder="请输入：我确认执行"
          @keyup.enter="submitDangerousConfirm"
        />
        <p v-if="confirmError" class="error-msg">{{ confirmError }}</p>
        <div class="modal-footer">
          <button class="btn-sm" @click="confirmExp = null">取消</button>
          <button
            class="btn-danger"
            :disabled="confirmInput.trim() !== '我确认执行'"
            @click="submitDangerousConfirm"
          >
            确认并执行
          </button>
        </div>
      </div>
    </div>

    <!-- 详情与实时进度弹窗 -->
    <div v-if="detailExp" class="modal-overlay" @click.self="detailExp = null">
      <div class="modal">
        <div class="detail-top">
          <h3>{{ detailExp.name }}</h3>
          <span class="exp-status" :class="detailExp.status">
            {{ statusMap[detailExp.status] || detailExp.status }}
          </span>
        </div>
        <p class="modal-desc">{{ detailExp.description || '无描述' }} · {{ boardNameOf(detailExp.board_id) }}</p>

        <div class="modal-section summary-bar" v-if="detailExp.result_summary">
          <strong>执行进度：</strong> {{ detailExp.result_summary }}
        </div>

        <div class="modal-section">
          <strong>步骤明细：</strong>
          <div
            v-for="(s, idx) in parseSteps(detailExp.steps)"
            :key="idx"
            class="step-detail-card"
            :class="{ 'running-card': s.status === 'running', 'failed-card': s.status === 'failed' }"
          >
            <div class="step-detail-head">
              <span><strong>#{{ s.step || idx + 1 }}</strong> {{ s.note || s.action }}</span>
              <span class="step-badge" :class="s.status || 'pending'">
                {{
                  s.status === 'done'
                    ? '✅ 完成'
                    : s.status === 'running'
                      ? '⏳ 正在板端执行...'
                      : s.status === 'failed'
                        ? '❌ 失败'
                        : '待执行'
                }}
              </span>
            </div>
            <div class="step-cmd" v-if="s.params?.command">
              <code>$ {{ s.params.command }}</code>
            </div>
            <pre v-if="s.result" class="output-line">{{ s.result }}</pre>
          </div>
        </div>

        <div class="modal-footer">
          <button
            v-if="detailExp.status === 'running' && canEditOrRun(detailExp)"
            class="btn-danger"
            :disabled="stoppingId === detailExp.id"
            @click="handleStopExperiment(detailExp)"
          >
            {{ stoppingId === detailExp.id ? '正在停止...' : '⏹ 立即停止运行' }}
          </button>
          <button class="btn-primary" @click="detailExp = null">关闭窗口（后台继续运行）</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 16px; gap: 12px; flex-wrap: wrap; }
.sub-hint { font-size: 12px; color: #718096; margin-top: 4px; }
.header-btns { display: flex; gap: 10px; }
.card { background: #fff; border-radius: 10px; padding: 20px; box-shadow: 0 1px 4px rgba(0, 0, 0, 0.06); margin-bottom: 16px; }

.top-err-banner { background: #fdecea; color: #b71c1c; border: 1px solid #f5c6cb; padding: 10px 14px; border-radius: 8px; font-size: 13px; margin-bottom: 14px; display: flex; justify-content: space-between; align-items: center; gap: 10px; }
.btn-close-err { background: none; border: none; color: #b71c1c; cursor: pointer; font-size: 15px; }

.exp-form { display: flex; flex-direction: column; gap: 14px; }
.form-row-3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 12px; }
.form-group { display: flex; flex-direction: column; gap: 4px; }
.form-group label { font-size: 13px; color: #666; }
.form-group input, .form-group select { padding: 8px 10px; border: 1px solid #ddd; border-radius: 6px; font-size: 14px; }

.steps-editor { background: #f8f9fb; padding: 14px; border-radius: 8px; border: 1px solid #eee; display: flex; flex-direction: column; gap: 8px; }
.steps-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px; }
.steps-header label { font-size: 13px; font-weight: 600; color: #444; }
.step-edit-row { display: flex; gap: 8px; align-items: center; }
.step-idx { font-size: 12px; font-weight: 600; color: #666; width: 24px; }
.action-select { padding: 7px 8px; border: 1px solid #ddd; border-radius: 6px; font-size: 13px; width: 140px; }
.cmd-input { flex: 2; padding: 7px 10px; border: 1px solid #ddd; border-radius: 6px; font-family: 'Consolas', monospace; font-size: 13px; }
.note-input { flex: 1; padding: 7px 10px; border: 1px solid #ddd; border-radius: 6px; font-size: 13px; }
.btn-remove { background: #fff; border: 1px solid #ddd; color: #999; width: 28px; height: 28px; border-radius: 4px; cursor: pointer; }
.btn-remove:hover:not(:disabled) { color: #e74c3c; border-color: #e74c3c; }

.exp-list { display: flex; flex-direction: column; gap: 12px; }
.exp-header { display: flex; justify-content: space-between; align-items: center; }
.exp-title-wrap { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.exp-name { font-weight: 600; font-size: 15px; }
.exp-board { font-size: 12px; color: #666; background: #f0f2f5; padding: 2px 8px; border-radius: 4px; }
.step-count-tag { font-size: 11px; color: #1967d2; background: #e8f0fe; padding: 2px 8px; border-radius: 10px; }
.ai-tag { font-size: 11px; color: #6a1b9a; background: #f3e5f5; padding: 2px 8px; border-radius: 10px; }
.danger-tag { font-size: 11px; color: #c0392b; background: #fdecea; padding: 2px 8px; border-radius: 10px; font-weight: 600; }

.exp-status { font-size: 12px; padding: 2px 10px; border-radius: 10px; font-weight: 600; }
.exp-status.pending { background: #fff3cd; color: #856404; }
.exp-status.running { background: #cce5ff; color: #004085; }
.exp-status.completed { background: #d4edda; color: #155724; }
.exp-status.failed { background: #f8d7da; color: #721c24; }

.exp-desc { font-size: 13px; color: #777; margin-top: 6px; }
.exp-summary { font-size: 12px; color: #2c5282; background: #f0f7ff; padding: 5px 10px; border-radius: 6px; margin-top: 8px; }
.exp-actions { display: flex; justify-content: space-between; align-items: center; margin-top: 10px; flex-wrap: wrap; gap: 8px; }
.exp-time { font-size: 12px; color: #aaa; }
.exp-btns { display: flex; gap: 8px; flex-wrap: wrap; }

.btn-sm { background: #f0f2f5; border: 1px solid #ddd; padding: 5px 12px; border-radius: 4px; font-size: 13px; cursor: pointer; }
.btn-run { background: #1a1a2e; color: #fff; border: none; }
.btn-run:disabled { background: #999; cursor: wait; }
.btn-stop { background: #c0392b; color: #fff; border: none; font-weight: 600; }
.btn-del { color: #e74c3c; border-color: #f5b7b1; background: #fff; }
.btn-primary { background: #1a1a2e; color: #fff; border: none; padding: 8px 18px; border-radius: 6px; cursor: pointer; font-size: 14px; }
.btn-primary:disabled { background: #aaa; cursor: not-allowed; }
.btn-danger { background: #c0392b; color: #fff; border: none; padding: 8px 18px; border-radius: 6px; cursor: pointer; font-weight: 600; }
.btn-danger:disabled { background: #f5b7b1; cursor: not-allowed; }

.modal-overlay { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.45); display: flex; justify-content: center; align-items: center; z-index: 300; }
.modal { background: #fff; padding: 24px; border-radius: 12px; width: 720px; max-width: 94vw; max-height: 84vh; overflow-y: auto; }
.danger-modal { border-top: 4px solid #c0392b; }
.detail-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }
.modal-desc { color: #888; font-size: 13px; margin-bottom: 12px; }
.modal-section { margin-bottom: 14px; font-size: 14px; }
.summary-bar { background: #f5f9ff; border: 1px solid #d0e3ff; padding: 8px 12px; border-radius: 6px; font-size: 13px; color: #0d47a1; }

.step-detail-card { border: 1px solid #eee; border-radius: 8px; padding: 10px 12px; margin-top: 8px; background: #fafafa; }
.step-detail-card.running-card { border-color: #64b5f6; background: #f0f8ff; }
.step-detail-card.failed-card { border-color: #ef9a9a; background: #fff8f8; }
.step-detail-head { display: flex; justify-content: space-between; font-size: 13px; margin-bottom: 4px; }
.step-badge.running { color: #1565c0; font-weight: 700; }
.step-badge.done { color: #2e7d32; font-weight: 600; }
.step-badge.failed { color: #c62828; font-weight: 600; }
.step-cmd code { font-family: 'Consolas', monospace; font-size: 12px; color: #333; }
.output-line { background: #1a1a2e; color: #a8ffbf; padding: 8px 12px; border-radius: 6px; font-size: 12px; margin-top: 6px; white-space: pre-wrap; word-break: break-all; max-height: 240px; overflow-y: auto; }

.warn-list { margin: 10px 0; padding-left: 20px; color: #c0392b; font-size: 13px; }
.plan-preview { background: #f8f9fa; padding: 10px 12px; border-radius: 6px; font-size: 12px; margin-bottom: 12px; }
.preview-step { margin-bottom: 4px; }
.confirm-prompt { font-size: 13px; color: #333; margin-bottom: 8px; }
.confirm-input { width: 100%; padding: 9px 12px; border: 1px solid #e74c3c; border-radius: 6px; font-size: 14px; margin-bottom: 8px; }
.modal-footer { display: flex; justify-content: flex-end; gap: 10px; margin-top: 12px; }
.error-msg { color: #e74c3c; font-size: 13px; }
.loading, .empty { text-align: center; padding: 50px; color: #888; }
</style>
