<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import {
  contentionApi,
  type BoardData,
  type CoreInterfererSpec,
  type VictimWorkloadSpec,
} from '../api/client'
import { highlightCodeToHtml } from '../utils/codeHighlighter'

const props = defineProps<{
  board: BoardData | null
  boardId: number | null
  rounds: number
  collectPmu: boolean
  victim: VictimWorkloadSpec
  interferers: CoreInterfererSpec[]
}>()

const emit = defineEmits<{
  (e: 'run-triggered'): void
}>()

interface CliHistoryEntry {
  id: number
  ts: string
  cmd: string
  exitCode: number
  lang: 'text' | 'c' | 'asm' | 'sh'
  output: string
  metaText?: string
}

const cmdMode = ref<'lab_ctl' | 'linux_native' | 'arm64_asm' | 'curl_api'>('lab_ctl')
const copyFeedback = ref('')
const inputCmd = ref('')
const running = ref(false)
const termScrollRef = ref<HTMLElement | null>(null)
const cmdHistory = ref<string[]>([
  'boards',
  'primitives',
  'gen-asm --c1 asm_micro:1024:64:write:100 --c2 row_buffer:2048:4096:random:100',
  'ledger --top 10 --sort hwm_if',
])
const historyCursor = ref(-1)
const entries = ref<CliHistoryEntry[]>([])
let seqId = 1

const coreFlagsStr = computed(() => {
  const parts: string[] = []
  for (const ic of props.interferers) {
    if (!ic.enabled) {
      parts.push(`--c${ic.core_id} idle`)
    } else {
      const duty = ic.duty_pct ?? 100
      parts.push(
        `--c${ic.core_id} ${ic.primitive}:${ic.working_set_kb}:${ic.stride_bytes}:${ic.access_mode}:${duty}`,
      )
    }
  }
  return parts.join(' ')
})

const victimFlagStr = computed(
  () => `${props.victim.kind}:${props.victim.working_set_kb}:${props.victim.iterations}`,
)

const activeParamValues = computed(() => {
  const vals: Array<number | string> = [
    props.victim.working_set_kb,
    props.victim.iterations,
    props.rounds,
  ]
  for (const ic of props.interferers) {
    if (ic.enabled) {
      vals.push(ic.working_set_kb, ic.stride_bytes, ic.duty_pct ?? 100)
    }
  }
  return vals
})

const equivalentCommand = computed(() => {
  const bid = props.boardId || 1
  const pmuFlag = props.collectPmu ? ' --pmu' : ''
  const hostTarget = props.board?.host
    ? `${props.board.username || 'pi'}@${props.board.host} -p ${props.board.port || 22}`
    : 'pxy@192.168.138.41 -p 22'

  if (cmdMode.value === 'lab_ctl') {
    return `./cli/lab-ctl --board ${bid} run --rounds ${props.rounds}${pmuFlag} --victim ${victimFlagStr.value} ${coreFlagsStr.value}`
  }
  if (cmdMode.value === 'arm64_asm') {
    return (
      `# 1) 通过 lab-ctl 提取当前逐核配置的 ARMv8-A 汇编 (加 --on-board 调用开发板真实 gcc -O2 -S)\n` +
      `./cli/lab-ctl --board ${bid} gen-asm --victim ${victimFlagStr.value} ${coreFlagsStr.value} > contention_cores.s\n` +
      `# 2) 板端原生编译器直接导出无 unwind 伪指令的精简 ARM64 汇编清单\n` +
      `ssh ${hostTarget} "gcc -O2 -std=c11 -mcpu=cortex-a72 -pthread -S -fno-asynchronous-unwind-tables /dev/shm/runner.c -o -"`
    )
  }
  if (cmdMode.value === 'linux_native') {
    const activeMaxCore = Math.max(0, ...props.interferers.filter((c) => c.enabled).map((c) => c.core_id))
    return (
      `# 1) 本地离线合成自包含 C11 多核同步测量源码并投递至目标板 /dev/shm 内存盘\n` +
      `./cli/lab-ctl --offline gen-c --rounds ${props.rounds} --victim ${victimFlagStr.value} ${coreFlagsStr.value} | \\\n` +
      `  ssh ${hostTarget} "cat > /dev/shm/muco_runner.c && gcc -O2 -std=c11 -pthread /dev/shm/muco_runner.c -o /dev/shm/muco_runner"\n` +
      `# 2) 绑定 CPU 0..${Math.max(1, activeMaxCore)} 执行 Solo -> Idle-BG -> Co-Run 配对计时与 Core 0 PMU 硬件事件采样\n` +
      `ssh ${hostTarget} "taskset -c 0-${Math.max(1, activeMaxCore)} /dev/shm/muco_runner && perf stat -C 0 -x, -e cycles,instructions,cache-references,cache-misses,bus-cycles,dTLB-load-misses /dev/shm/muco_runner --pmu-corun"`
    )
  }
  const cliInner = `run --board ${bid} --rounds ${props.rounds}${pmuFlag} --victim ${victimFlagStr.value} ${coreFlagsStr.value}`
  return (
    `curl -sS -X POST http://localhost:8088/api/contention/cli-exec \\\n` +
    `  -H "Authorization: Bearer $LAB_ORCH_TOKEN" \\\n` +
    `  -H "Content-Type: application/json" \\\n` +
    `  -d '{"board_id": ${bid}, "command": "${cliInner}"}'`
  )
})

const highlightedEquivalentCmd = computed(() =>
  highlightCodeToHtml(equivalentCommand.value, 'sh', activeParamValues.value),
)

async function copyEquivalentCmd() {
  try {
    await navigator.clipboard.writeText(equivalentCommand.value)
    copyFeedback.value = '已复制命令'
    setTimeout(() => {
      copyFeedback.value = ''
    }, 1800)
  } catch {
    copyFeedback.value = '请手动选中复制'
  }
}

function nowTimeStr() {
  const d = new Date()
  return d.toTimeString().slice(0, 8)
}

function renderEntryHtml(e: CliHistoryEntry): string {
  if (e.lang === 'c' || e.lang === 'asm' || e.lang === 'sh') {
    return highlightCodeToHtml(e.output, e.lang, activeParamValues.value)
  }
  return highlightCodeToHtml(e.output, 'sh', activeParamValues.value)
}

async function scrollToBottom() {
  await nextTick()
  if (termScrollRef.value) {
    termScrollRef.value.scrollTop = termScrollRef.value.scrollHeight
  }
}

async function runCliCommand(raw?: string) {
  const cmd = (raw ?? inputCmd.value).trim()
  if (!cmd || running.value) return

  if (cmd === 'clear' || cmd === 'cls') {
    entries.value = []
    inputCmd.value = ''
    return
  }

  cmdHistory.value.push(cmd)
  historyCursor.value = -1
  if (raw === undefined) {
    inputCmd.value = ''
  }

  running.value = true
  try {
    const res = await contentionApi.execCli(cmd, props.boardId)
    const d = res.data
    const metaParts: string[] = []
    if (d.meta?.arch) metaParts.push(`ISA=${d.meta.arch}`)
    if (d.meta?.mode) metaParts.push(`MODE=${d.meta.mode}`)
    if (d.meta?.run_id) {
      metaParts.push(`RUN_ID=#${d.meta.run_id}`)
      emit('run-triggered')
    }
    if (d.meta?.batch_job_id) {
      metaParts.push(`BATCH_ID=#${d.meta.batch_job_id}`)
      emit('run-triggered')
    }
    entries.value.push({
      id: seqId++,
      ts: nowTimeStr(),
      cmd: d.command,
      exitCode: d.exit_code,
      lang: d.output_lang || 'text',
      output: d.output,
      metaText: metaParts.join(' · '),
    })
  } catch (err: any) {
    const detail = err?.response?.data?.detail || err?.message || 'CLI 请求执行失败'
    entries.value.push({
      id: seqId++,
      ts: nowTimeStr(),
      cmd,
      exitCode: 1,
      lang: 'text',
      output: `lab-ctl error (fail-fast): ${detail}`,
    })
  } finally {
    running.value = false
    await scrollToBottom()
  }
}

function runCurrentGuiSpecInCli(sub: 'gen-asm' | 'gen-c' | 'run', extra = '') {
  const bid = props.boardId || 1
  const cmd = `${sub} --board ${bid} --rounds ${props.rounds} --victim ${victimFlagStr.value} ${coreFlagsStr.value}${extra ? ' ' + extra : ''}`
  runCliCommand(cmd)
}

function onInputKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter') {
    e.preventDefault()
    runCliCommand()
  } else if (e.key === 'ArrowUp') {
    e.preventDefault()
    if (!cmdHistory.value.length) return
    if (historyCursor.value < 0) {
      historyCursor.value = cmdHistory.value.length - 1
    } else if (historyCursor.value > 0) {
      historyCursor.value--
    }
    inputCmd.value = cmdHistory.value[historyCursor.value] || ''
  } else if (e.key === 'ArrowDown') {
    e.preventDefault()
    if (historyCursor.value < 0) return
    if (historyCursor.value < cmdHistory.value.length - 1) {
      historyCursor.value++
      inputCmd.value = cmdHistory.value[historyCursor.value] || ''
    } else {
      historyCursor.value = -1
      inputCmd.value = ''
    }
  }
}

onMounted(() => {
  runCliCommand('boards')
})
</script>

<template>
  <div class="lcli-root">
    <!-- 顶部：与当前 GUI 逐核配置联动的 Linux 等价命令生成栏（默认折叠减负，按需点开） -->
    <details class="rvs-fold">
      <summary>
        <span class="rvs-fold-title">查看当前逐核配置的等价 Linux / ARM64 汇编 / REST 命令</span>
        <span class="rvs-fold-meta">脚本路径: cli/lab-ctl</span>
      </summary>
      <div class="lcli-equiv-box" style="border: none; border-top: 1px solid #38414f">
        <div class="lcli-equiv-hd">
          <div class="lcli-equiv-title">
            <strong>选择等价命令格式：</strong>
          </div>
          <div class="lcli-mode-tabs">
            <button
              type="button"
              class="m-tab"
              :class="{ active: cmdMode === 'lab_ctl' }"
              @click="cmdMode = 'lab_ctl'"
            >
              lab-ctl CLI
            </button>
            <button
              type="button"
              class="m-tab"
              :class="{ active: cmdMode === 'linux_native' }"
              @click="cmdMode = 'linux_native'"
            >
              板端 gcc + taskset + perf
            </button>
            <button
              type="button"
              class="m-tab"
              :class="{ active: cmdMode === 'arm64_asm' }"
              @click="cmdMode = 'arm64_asm'"
            >
              ARM64 gcc -O2 -S 汇编
            </button>
            <button
              type="button"
              class="m-tab"
              :class="{ active: cmdMode === 'curl_api' }"
              @click="cmdMode = 'curl_api'"
            >
              REST curl
            </button>
            <button type="button" class="copy-btn" @click="copyEquivalentCmd">
              {{ copyFeedback || '复制命令' }}
            </button>
          </div>
        </div>
        <pre class="lcli-equiv-pre hl-code-surface" v-html="highlightedEquivalentCmd"></pre>
      </div>
    </details>

    <!-- 下部：交互式 Web Linux CLI 命令行终端 -->
    <div class="lcli-term-panel">
      <div class="lcli-term-bar">
        <div class="lcli-term-left">
          <span class="term-led"></span>
          <strong>LINUX CLI CONSOLE</strong>
          <span class="term-sub">
            target={{ board?.name || `board#${boardId || 1}` }}
            ({{ board?.host ? `${board.username}@${board.host}:${board.port}` : 'local-dispatcher' }})
            · fail-fast / 0-retry
          </span>
        </div>
        <div class="lcli-quick-btns">
          <button type="button" class="q-btn" @click="runCliCommand('help')">help</button>
          <button type="button" class="q-btn" @click="runCliCommand('boards')">boards</button>
          <button type="button" class="q-btn" @click="runCliCommand('primitives')">primitives</button>
          <button type="button" class="q-btn asm-q" @click="runCurrentGuiSpecInCli('gen-asm')">
            gen-asm (当前核配置)
          </button>
          <button type="button" class="q-btn asm-q" @click="runCurrentGuiSpecInCli('gen-asm', '--on-board')">
            gen-asm --on-board (实板gcc -S)
          </button>
          <button type="button" class="q-btn" @click="runCurrentGuiSpecInCli('gen-c')">
            gen-c (当前C11源码)
          </button>
          <button type="button" class="q-btn" @click="runCliCommand('sweep --type orthogonal_channels')">
            sweep 正交矩阵
          </button>
          <button type="button" class="q-btn" @click="runCliCommand('ledger --top 10 --sort hwm_if')">
            ledger 台账Top10
          </button>
          <button type="button" class="q-btn" @click="runCliCommand('ssh &quot;uname -a && lscpu | head -n 14&quot;')">
            ssh 板端lscpu探针
          </button>
          <button type="button" class="q-btn clear-q" @click="entries = []">clear</button>
        </div>
      </div>

      <div ref="termScrollRef" class="lcli-term-body hl-code-surface">
        <div v-if="!entries.length" class="lcli-empty">
          输入 POSIX 子命令（如 <code>boards</code>、<code>gen-asm --c1 asm_micro:1024:64:write</code>、<code>ledger --top 10</code>、<code>ssh "cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"</code>）并回车执行。支持 ↑ / ↓ 历史记录回溯。
        </div>

        <div v-for="item in entries" :key="item.id" class="lcli-entry">
          <div class="lcli-cmd-line">
            <span class="prompt-host">lab-ctl@orchestrator</span>:<span class="prompt-path">~/board-{{ boardId || 1 }}</span>$
            <span class="cmd-echo">{{ item.cmd }}</span>
            <span class="cmd-meta">
              <span v-if="item.metaText" class="meta-chip">{{ item.metaText }}</span>
              <span class="exit-chip" :class="item.exitCode === 0 ? 'ok' : 'err'">
                EXIT {{ item.exitCode }}
              </span>
              <span class="ts-chip">{{ item.ts }}</span>
            </span>
          </div>
          <pre
            class="lcli-out-pre"
            :class="{ 'is-code-dump': item.lang === 'c' || item.lang === 'asm', 'is-err': item.exitCode !== 0 }"
            v-html="renderEntryHtml(item)"
          ></pre>
        </div>
      </div>

      <div class="lcli-input-bar">
        <span class="prompt-label">lab-ctl@orchestrator:~/board-{{ boardId || 1 }}$</span>
        <input
          v-model="inputCmd"
          type="text"
          class="lcli-input"
          :disabled="running"
          placeholder="输入 lab-ctl 命令，例如: gen-asm --c1 asm_micro:1024:64:read_write --c2 row_buffer:2048:4096:random"
          spellcheck="false"
          autocomplete="off"
          @keydown="onInputKeydown"
        />
        <button
          type="button"
          class="exec-btn"
          :disabled="running || !inputCmd.trim()"
          @click="runCliCommand()"
        >
          {{ running ? '执行中...' : '执行 (Enter)' }}
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.lcli-root {
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-family: 'JetBrains Mono', 'Fira Code', Consolas, monospace;
}

.lcli-equiv-box {
  background: #0d1520;
  border: 1px solid #1e293b;
  border-radius: 2px;
  overflow: hidden;
}

.lcli-equiv-hd {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 6px 10px;
  background: #2b313b;
  border-bottom: 1px solid #38414f;
}

.lcli-equiv-title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 11.5px;
  color: #d5dce4;
}

.lcli-tag {
  font-size: 9.5px;
  font-weight: 800;
  letter-spacing: 0.05em;
  color: #b8cce4;
  background: rgba(142, 174, 212, 0.14);
  border: 1px solid rgba(142, 174, 212, 0.35);
  padding: 1px 5px;
  border-radius: 2px;
}

.lcli-path-hint {
  font-size: 10.5px;
  color: #9aa5b4;
}

.lcli-path-hint code {
  color: #d6be8d;
}

.lcli-mode-tabs {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}

.m-tab {
  font-family: inherit;
  font-size: 10.5px;
  color: #a3afbf;
  background: #232830;
  border: 1px solid #454f5e;
  border-radius: 2px;
  padding: 2px 7px;
  cursor: pointer;
}

.m-tab.active {
  color: #ffffff;
  background: #4a6585;
  border-color: #5c7a9e;
  font-weight: 700;
}

.copy-btn {
  font-family: inherit;
  font-size: 10.5px;
  font-weight: 700;
  color: #d6be8d;
  background: rgba(214, 190, 141, 0.14);
  border: 1px solid rgba(214, 190, 141, 0.42);
  border-radius: 2px;
  padding: 2px 8px;
  cursor: pointer;
}

.lcli-equiv-pre {
  margin: 0;
  padding: 8px 12px;
  font-size: 11.5px;
  line-height: 1.55;
  color: #d5dce4;
  background: #232830;
  white-space: pre-wrap;
  word-break: break-all;
}

/* 交互终端 */
.lcli-term-panel {
  border: 1px solid #38414f;
  border-radius: 2px;
  background: #20252d;
  overflow: hidden;
}

.lcli-term-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px;
  padding: 6px 10px;
  background: #2b313b;
  border-bottom: 1px solid #38414f;
}

.lcli-term-left {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 11px;
  color: #d5dce4;
}

.term-led {
  width: 7px;
  height: 7px;
  background: #6ea38b;
  display: inline-block;
  border-radius: 1px;
}

.term-sub {
  font-size: 10.5px;
  color: #8b97a8;
}

.lcli-quick-btns {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}

.q-btn {
  font-family: inherit;
  font-size: 10px;
  color: #cbd5e1;
  background: #252b34;
  border: 1px solid #454f5e;
  border-radius: 2px;
  padding: 2px 6px;
  cursor: pointer;
}

.q-btn:hover {
  border-color: #7c97b8;
  color: #ffffff;
}

.q-btn.asm-q {
  color: #cfb0a7;
  border-color: rgba(194, 157, 147, 0.42);
  background: rgba(194, 157, 147, 0.12);
}

.q-btn.clear-q {
  color: #9aa5b4;
}

.lcli-term-body {
  min-height: 210px;
  max-height: 360px;
  overflow-y: auto;
  padding: 10px 12px;
  font-size: 11.5px;
  line-height: 1.5;
  color: #d5dce4;
}

.lcli-empty {
  color: #7d8999;
  font-size: 11px;
}

.lcli-empty code {
  color: #d6be8d;
}

.lcli-entry {
  margin-bottom: 10px;
  padding-bottom: 8px;
  border-bottom: 1px dashed #343c48;
}

.lcli-entry:last-child {
  margin-bottom: 0;
  border-bottom: none;
}

.lcli-cmd-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  margin-bottom: 4px;
}

.prompt-host {
  color: #8fb3a5;
  font-weight: 700;
}

.prompt-path {
  color: #85a8d0;
  font-weight: 700;
}

.cmd-echo {
  color: #eef2f6;
  font-weight: 700;
  margin-left: 4px;
}

.cmd-meta {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.meta-chip {
  font-size: 9.5px;
  color: #cfb0a7;
  background: rgba(194, 157, 147, 0.12);
  border: 1px solid rgba(194, 157, 147, 0.35);
  padding: 0 5px;
  border-radius: 2px;
}

.exit-chip {
  font-size: 9.5px;
  font-weight: 800;
  padding: 0 5px;
  border-radius: 2px;
}

.exit-chip.ok {
  color: #9ec4b2;
  background: rgba(110, 163, 139, 0.16);
  border: 1px solid rgba(110, 163, 139, 0.38);
}

.exit-chip.err {
  color: #e0b4b1;
  background: rgba(168, 85, 80, 0.2);
  border: 1px solid rgba(168, 85, 80, 0.42);
}

.ts-chip {
  font-size: 9.5px;
  color: #7d8999;
}

.lcli-out-pre {
  margin: 0;
  padding: 6px 8px;
  background: #232830;
  border-left: 2px solid #495362;
  color: #d0d7e0;
  white-space: pre;
  overflow-x: auto;
  max-height: 240px;
}

.lcli-out-pre.is-code-dump {
  border-left-color: #c29d93;
}

.lcli-out-pre.is-err {
  border-left-color: #a85550;
  color: #e2bab8;
}

.lcli-input-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  background: #272d36;
  border-top: 1px solid #38414f;
}

.prompt-label {
  font-size: 11px;
  font-weight: 700;
  color: #8fb3a5;
  white-space: nowrap;
}

.lcli-input {
  flex: 1;
  min-width: 0;
  background: #1e232a;
  border: 1px solid #454f5e;
  border-radius: 2px;
  padding: 5px 8px;
  color: #eef2f6;
  font-family: inherit;
  font-size: 11.5px;
  outline: none;
}

.lcli-input:focus {
  border-color: #6d8ab0;
}

.exec-btn {
  font-family: inherit;
  font-size: 11px;
  font-weight: 700;
  color: #ffffff;
  background: #4a6585;
  border: 1px solid #5c7a9e;
  border-radius: 2px;
  padding: 5px 12px;
  cursor: pointer;
  white-space: nowrap;
}

.exec-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
