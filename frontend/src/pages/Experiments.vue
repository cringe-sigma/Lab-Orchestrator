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
    <!-- 结构化多核争用矩阵批跑快捷直达栏 -->
    <div class="batch-redirect-card card">
      <div>
        <div class="inst-eyebrow">STRUCTURED MULTICORE CONTENTION BATCH MATRIX</div>
        <h3>需要开展「M 款受测 C 程序 × N 组多核干扰负载 / 参数梯度扫描」批量实验？</h3>
        <p>
          多核共享存储争用矩阵批跑台支持单次 <code>/dev/shm</code> 编译、按 <code>C_LLC</code> 自动生成核数梯度 / 工作集扫描 / 占空比步进 / 正交多通道耦合队列，自动统计去极值 <code>IF</code>、<code>P95</code> 与观测高水位 <code>HWM</code> 并导出全量 CSV。
        </p>
      </div>
      <router-link :to="{ path: '/contention', query: { tab: 'batch' } }" class="btn-goto-batch">
        进入多核批量干扰批跑台 →
      </router-link>
    </div>

    <div class="page-header card">
      <div>
        <div class="inst-eyebrow">GENERAL BOARD SHELL &amp; FIRMWARE PIPELINE</div>
        <h2>通用板端命令与脚本批处理流水线</h2>
        <p class="sub-hint">用于多步自定义编译、环境预检或固件脚本在服务端后台顺序执行（自动独占锁定目标板卡并暂停后台 SSH 巡检）</p>
      </div>
      <div class="header-btns">
        <button class="btn-sm" @click="loadAll">刷新状态</button>
        <button class="btn-primary" @click="showForm = !showForm">
          {{ showForm ? '收起流水线表单' : '+ 新建脚本流水线' }}
        </button>
      </div>
    </div>

    <div v-if="pageError" class="top-err-banner">
      <span>[ERROR] {{ pageError }}</span>
      <button class="btn-close-err" @click="pageError = ''">✕</button>
    </div>

    <!-- 新建实验表单 -->
    <div v-if="showForm" class="exp-form card">
      <div class="form-row-3">
        <div class="form-group">
          <label>目标硬件节点 *</label>
          <select v-model.number="form.board_id">
            <option :value="0" disabled>选择开发板</option>
            <option v-for="b in boards" :key="b.id" :value="b.id">
              {{ b.name }} ({{ b.status }}{{ b.locked_by_name ? ' · 锁定:' + b.locked_by_name : '' }})
            </option>
          </select>
        </div>
        <div class="form-group">
          <label>从预置模板快速填充（选填）</label>
          <select v-model="selectedTemplateKey" @change="applyTemplate">
            <option value="">— 自定义空白流水线 —</option>
            <option v-for="t in templates" :key="t.key" :value="t.key">
              {{ t.name }} {{ t.risk_level === 'high' ? '[高危操作]' : '' }}
            </option>
          </select>
        </div>
        <div class="form-group">
          <label>流水线任务名称 *</label>
          <input v-model="form.name" placeholder="如: RPi4 定频环境预检与基准编译" />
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
            <span v-if="exp.is_ai_driven" class="ai-tag">AI 编排</span>
            <span v-if="exp.has_dangerous_steps" class="danger-tag">高危步骤</span>
          </div>
          <span class="exp-status" :class="exp.status">
            {{ statusMap[exp.status] || exp.status }}
          </span>
        </div>
        <div class="exp-desc" v-if="exp.description">{{ exp.description }}</div>
        <div class="exp-summary" v-if="exp.result_summary">
          [STATUS] {{ exp.result_summary }}
        </div>
        <div class="exp-actions">
          <span class="exp-time">创建于 {{ new Date(exp.created_at).toLocaleString() }}</span>
          <div class="exp-btns">
            <button class="btn-sm" @click="viewDetail(exp)">实时输出与步骤</button>
            <button class="btn-sm" @click="cloneIntoForm(exp)" title="复制步骤修改为新实验">
              复制修改
            </button>

            <button
              v-if="exp.status === 'running' && canEditOrRun(exp)"
              class="btn-sm btn-stop"
              :disabled="stoppingId === exp.id"
              @click="handleStopExperiment(exp)"
            >
              {{ stoppingId === exp.id ? '停止中...' : '中止运行' }}
            </button>
            <button
              v-else-if="canEditOrRun(exp)"
              class="btn-sm btn-run"
              :disabled="startingId === exp.id"
              @click="requestRunExperiment(exp)"
            >
              {{ startingId === exp.id ? '启动中...' : exp.status === 'pending' ? '执行流水线' : '重新执行' }}
            </button>

            <button
              v-if="exp.status !== 'running' && canEditOrRun(exp)"
              class="btn-sm btn-del"
              @click="handleDeleteExperiment(exp)"
              title="删除该实验记录"
            >
              删除
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- 高危操作双重确认弹窗 -->
    <div v-if="confirmExp" class="modal-overlay" @click.self="confirmExp = null">
      <div class="modal danger-modal">
        <h3>[HIGH-RISK] 高危实验操作双重确认</h3>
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
                    ? '[DONE] 完成'
                    : s.status === 'running'
                      ? '[RUNNING] 正在板端执行...'
                      : s.status === 'failed'
                        ? '[FAILED] 失败'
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
            {{ stoppingId === detailExp.id ? '正在中止...' : '立即中止运行' }}
          </button>
          <button class="btn-primary" @click="detailExp = null">关闭窗口（后台继续运行）</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.inst-eyebrow { font-family: 'Consolas', monospace; font-size: 10px; font-weight: 700; letter-spacing: 0.7px; color: #64748b; margin-bottom: 3px; }
.batch-redirect-card { display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; border-top: 3px solid #1e3a5f !important; background: #f8fafc !important; }
.batch-redirect-card h3 { font-size: 14.5px; color: #0f172a; margin-bottom: 4px; }
.batch-redirect-card p { font-size: 12.5px; color: #475569; max-width: 820px; line-height: 1.5; }
.batch-redirect-card code { background: #ffffff; border: 1px solid #cbd5e1; padding: 0 5px; border-radius: 2px; font-family: 'Consolas', monospace; color: #0f172a; }
.btn-goto-batch { background: #1e3a5f; color: #ffffff; text-decoration: none; padding: 8px 16px; border-radius: 3px; font-size: 12.5px; font-weight: 700; white-space: nowrap; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.btn-goto-batch:hover { background: #0f172a; }

.page-header { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
.page-header h2 { font-size: 16.5px; color: #0f172a; }
.sub-hint { font-size: 12px; color: #64748b; margin-top: 3px; }
.header-btns { display: flex; gap: 8px; }
.card { background: #ffffff; border-radius: 4px; padding: 14px 16px; box-shadow: none; border: 1px solid #cfd7e3; margin-bottom: 12px; }

.top-err-banner { background: #fef2f2; color: #991b1b; border: 1px solid #fca5a5; padding: 8px 12px; border-radius: 3px; font-size: 12.5px; margin-bottom: 12px; display: flex; justify-content: space-between; align-items: center; gap: 10px; }
.btn-close-err { background: none; border: none; color: #991b1b; cursor: pointer; font-size: 14px; }

.exp-form { display: flex; flex-direction: column; gap: 12px; }
.form-row-3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; }
.form-group { display: flex; flex-direction: column; gap: 4px; }
.form-group label { font-size: 12px; font-weight: 600; color: #334155; }
.form-group input, .form-group select { padding: 6px 9px; border: 1px solid #cbd5e1; border-radius: 3px; font-size: 12.5px; }

.steps-editor { background: #f8fafc; padding: 12px; border-radius: 3px; border: 1px solid #cbd5e1; display: flex; flex-direction: column; gap: 8px; }
.steps-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 2px; }
.steps-header label { font-size: 12px; font-weight: 700; color: #1e293b; }
.step-edit-row { display: flex; gap: 8px; align-items: center; }
.step-idx { font-size: 12px; font-weight: 700; color: #475569; width: 24px; font-family: 'Consolas', monospace; }
.action-select { padding: 6px 8px; border: 1px solid #cbd5e1; border-radius: 3px; font-size: 12.5px; width: 140px; background: #fff; }
.cmd-input { flex: 2; padding: 6px 9px; border: 1px solid #cbd5e1; border-radius: 3px; font-family: 'Consolas', monospace; font-size: 12.5px; }
.note-input { flex: 1; padding: 6px 9px; border: 1px solid #cbd5e1; border-radius: 3px; font-size: 12.5px; }
.btn-remove { background: #fff; border: 1px solid #cbd5e1; color: #64748b; width: 28px; height: 28px; border-radius: 3px; cursor: pointer; }
.btn-remove:hover:not(:disabled) { color: #991b1b; border-color: #991b1b; }

.exp-list { display: flex; flex-direction: column; gap: 10px; }
.exp-header { display: flex; justify-content: space-between; align-items: center; }
.exp-title-wrap { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.exp-name { font-weight: 700; font-size: 14px; color: #0f172a; }
.exp-board { font-size: 11.5px; color: #334155; background: #f1f5f9; border: 1px solid #cbd5e1; padding: 1px 7px; border-radius: 2px; font-family: 'Consolas', monospace; }
.step-count-tag { font-size: 11px; color: #1e3a8a; background: #dbeafe; padding: 1px 7px; border-radius: 2px; font-family: 'Consolas', monospace; font-weight: 700; }
.ai-tag { font-size: 11px; color: #4c1d95; background: #ede9fe; padding: 1px 7px; border-radius: 2px; font-weight: 700; }
.danger-tag { font-size: 11px; color: #991b1b; background: #fee2e2; padding: 1px 7px; border-radius: 2px; font-weight: 700; }

.exp-status { font-size: 11.5px; padding: 2px 8px; border-radius: 2px; font-weight: 700; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.exp-status.pending { background: #fef3c7; color: #92400e; }
.exp-status.running { background: #dbeafe; color: #1e40af; }
.exp-status.completed { background: #dcfce7; color: #166534; }
.exp-status.failed { background: #fee2e2; color: #991b1b; }

.exp-desc { font-size: 12.5px; color: #475569; margin-top: 5px; }
.exp-summary { font-size: 12px; color: #1e3a8a; background: #f8fafc; border: 1px solid #dbeafe; padding: 4px 9px; border-radius: 3px; margin-top: 7px; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.exp-actions { display: flex; justify-content: space-between; align-items: center; margin-top: 9px; flex-wrap: wrap; gap: 8px; }
.exp-time { font-size: 11.5px; color: #64748b; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.exp-btns { display: flex; gap: 6px; flex-wrap: wrap; }

.btn-sm { background: #f8fafc; border: 1px solid #cbd5e1; color: #1e293b; padding: 4px 10px; border-radius: 3px; font-size: 12px; font-weight: 600; cursor: pointer; }
.btn-sm:hover { background: #eef2f6; border-color: #94a3b8; }
.btn-run { background: #1e3a5f; color: #fff; border-color: #1e3a5f; }
.btn-run:disabled { background: #94a3b8; cursor: wait; }
.btn-stop { background: #991b1b; color: #fff; border-color: #991b1b; font-weight: 700; }
.btn-del { color: #991b1b; border-color: #fca5a5; background: #fff5f5; }
.btn-primary { background: #1e3a5f; color: #fff; border: 1px solid #1e3a5f; padding: 6px 14px; border-radius: 3px; cursor: pointer; font-size: 12.5px; font-weight: 700; }
.btn-primary:disabled { background: #94a3b8; border-color: #94a3b8; cursor: not-allowed; }
.btn-danger { background: #991b1b; color: #fff; border: 1px solid #991b1b; padding: 6px 14px; border-radius: 3px; cursor: pointer; font-weight: 700; font-size: 12.5px; }
.btn-danger:disabled { background: #fca5a5; cursor: not-allowed; }

.modal-overlay { position: fixed; inset: 0; background: rgba(15, 23, 42, 0.45); display: flex; justify-content: center; align-items: center; z-index: 300; }
.modal { background: #fff; padding: 18px 20px; border-radius: 4px; border: 1px solid #94a3b8; border-top: 3px solid #1e3a5f; width: 720px; max-width: 94vw; max-height: 84vh; overflow-y: auto; }
.danger-modal { border-top-color: #991b1b; }
.detail-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }
.modal-desc { color: #64748b; font-size: 12.5px; margin-bottom: 12px; }
.modal-section { margin-bottom: 14px; font-size: 13px; }
.summary-bar { background: #f8fafc; border: 1px solid #cbd5e1; padding: 7px 10px; border-radius: 3px; font-size: 12.5px; color: #1e3a8a; }

.step-detail-card { border: 1px solid #e2e8f0; border-radius: 3px; padding: 9px 11px; margin-top: 8px; background: #f8fafc; }
.step-detail-card.running-card { border-color: #38bdf8; background: #f0f9ff; }
.step-detail-card.failed-card { border-color: #fca5a5; background: #fef2f2; }
.step-detail-head { display: flex; justify-content: space-between; font-size: 12.5px; margin-bottom: 4px; }
.step-badge { font-family: 'Consolas', 'Microsoft YaHei', sans-serif; font-size: 11.5px; }
.step-badge.running { color: #0369a1; font-weight: 700; }
.step-badge.done { color: #166534; font-weight: 700; }
.step-badge.failed { color: #991b1b; font-weight: 700; }
.step-cmd code { font-family: 'Consolas', monospace; font-size: 12px; color: #0f172a; }
.output-line { background: #0f172a; color: #e2e8f0; padding: 8px 10px; border-radius: 3px; font-size: 11.5px; font-family: 'Consolas', monospace; margin-top: 6px; white-space: pre-wrap; word-break: break-all; max-height: 240px; overflow-y: auto; }

.warn-list { margin: 10px 0; padding-left: 20px; color: #991b1b; font-size: 12.5px; }
.plan-preview { background: #f8fafc; border: 1px solid #e2e8f0; padding: 8px 10px; border-radius: 3px; font-size: 12px; margin-bottom: 10px; }
.preview-step { margin-bottom: 4px; }
.confirm-prompt { font-size: 12.5px; color: #1e293b; margin-bottom: 8px; }
.confirm-input { width: 100%; padding: 7px 10px; border: 1px solid #dc2626; border-radius: 3px; font-size: 13px; margin-bottom: 8px; }
.modal-footer { display: flex; justify-content: flex-end; gap: 8px; margin-top: 12px; }
.error-msg { color: #991b1b; font-size: 12.5px; }
.loading, .empty { text-align: center; padding: 40px; color: #64748b; font-size: 13px; }
</style>
