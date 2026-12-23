<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  contentionApi,
  type CProgramLibraryItem,
  type GccOptBenchmarkResponse,
  type GccOptInspectResponse,
} from '../api/client'
import HighlightedCodePane from './HighlightedCodePane.vue'
import AsmCfgCompareView from './AsmCfgCompareView.vue'
import HumanSemanticCompareView from './HumanSemanticCompareView.vue'

const props = withDefaults(
  defineProps<{
    boardId?: number | null
    boardName?: string
    programName?: string
    cCode: string
    refCode?: string
    refTitle?: string
    libraryPrograms?: CProgramLibraryItem[]
    tagParams?: Record<string, number | string>
    workingSetKb?: number
    iterations?: number
    activeFlags?: string
    /** 设为 true 时仅展示纯静态代码、指令统计与汇编 CFG 对比，不混入多核争用耗时实测与结果表 */
    staticCodeOnly?: boolean
  }>(),
  {
    boardId: null,
    boardName: '',
    programName: 'victim_kernel',
    refCode: '',
    refTitle: '原版对照代码',
    libraryPrograms: () => [],
    tagParams: () => ({}),
    workingSetKb: 1024,
    iterations: 4,
    activeFlags: '-O2',
    staticCodeOnly: false,
  },
)

const emit = defineEmits<{
  (e: 'update:activeFlags', flags: string): void
}>()

const BASE_LEVELS = ['-O0', '-O1', '-O2', '-O3', '-Os', '-Ofast'] as const
const COMPARE_PRESETS = [
  { value: '-O0', label: '-O0 (无优化 · 栈帧局部变量)' },
  { value: '-O1', label: '-O1 (基础寄存器分配)' },
  { value: '-O2', label: '-O2 (标准调度与强度削减)' },
  { value: '-O3', label: '-O3 (循环展开 + 自动向量化)' },
  { value: '-Os', label: '-Os (紧凑代码体积优先)' },
  { value: '-Ofast', label: '-Ofast (激进算术与向量吞吐)' },
  { value: '-O3 -fno-tree-vectorize', label: '-O3 -fno-tree-vectorize (展开但禁 SIMD)' },
  { value: '-O2 -funroll-loops', label: '-O2 -funroll-loops (标准 + 循环展开)' },
  { value: '-O2 -fno-inline', label: '-O2 -fno-inline (禁止内联)' },
]

// 自选 A 与 B 的「代码源」+「GCC 编译优化参数」
// sourceKey 取值: 'current' (当前编辑代码) | 'ref' (左侧原版对照代码) | 'lib:<progKey>' (程序库任意条目)
const sourceKeyA = ref<string>('current')
const sourceKeyB = ref<string>('current')
const optA = ref('-O0')
const optB = ref('-O3')
const showCustomFlagsInput = ref(false)

const outputFormat = ref<'objdump' | 'asm'>('asm')
const displayView = ref<'semantic' | 'asm_cfg' | 'code'>('semantic')

const inspecting = ref(false)
const liveCompiling = ref(false)
const benchmarking = ref(false)
const benchKind = ref<'ab_pair' | 'five_levels'>('ab_pair')
const errorMsg = ref('')

const inspectData = ref<GccOptInspectResponse | null>(null)
const benchData = ref<GccOptBenchmarkResponse | null>(null)

const normalizedActiveFlags = computed(() => (props.activeFlags || '-O2').trim() || '-O2')

const hasRefCandidate = computed(() => Boolean(props.refCode && props.refCode.trim()))
const hasEditedDiffFromRef = computed(
  () => hasRefCandidate.value && (props.refCode || '').trim() !== (props.cCode || '').trim(),
)

const snippetLibraryList = computed(() =>
  (props.libraryPrograms || []).filter((p) => Boolean(p.c_code && p.c_code.trim())),
)

function resolveSourceCode(srcKey: string): { code: string; shortTitle: string } {
  if (srcKey === 'ref' && hasRefCandidate.value) {
    return {
      code: props.refCode || props.cCode,
      shortTitle: props.refTitle ? props.refTitle.replace(/^.*[:：]\s*/, '').split(' ')[0] + '(原版)' : '原版对照',
    }
  }
  if (srcKey.startsWith('lib:')) {
    const k = srcKey.slice(4)
    const found = snippetLibraryList.value.find((p) => p.key === k)
    if (found) {
      return {
        code: found.c_code,
        shortTitle: found.name.split(' ')[0],
      }
    }
  }
  return {
    code: props.cCode,
    shortTitle: hasEditedDiffFromRef.value ? '修改后代码' : props.programName?.split(' ')[0] || '当前代码',
  }
}

const resolvedA = computed(() => {
  const s = resolveSourceCode(sourceKeyA.value)
  return {
    ...s,
    flags: optA.value.trim() || '-O0',
    fullLabel: `${s.shortTitle} [${optA.value.trim() || '-O0'}]`,
  }
})

const resolvedB = computed(() => {
  const s = resolveSourceCode(sourceKeyB.value)
  return {
    ...s,
    flags: optB.value.trim() || '-O3',
    fullLabel: `${s.shortTitle} [${optB.value.trim() || '-O3'}]`,
  }
})

// 快捷对比场景一键套用
function applyQuickScenario(mode: 'edit_before_after' | 'o0_o3' | 'o2_o3' | 'vec_on_off') {
  if (mode === 'edit_before_after') {
    sourceKeyA.value = hasRefCandidate.value ? 'ref' : 'current'
    sourceKeyB.value = 'current'
    optA.value = normalizedActiveFlags.value
    optB.value = normalizedActiveFlags.value
  } else if (mode === 'o0_o3') {
    sourceKeyA.value = 'current'
    sourceKeyB.value = 'current'
    optA.value = '-O0'
    optB.value = '-O3'
  } else if (mode === 'o2_o3') {
    sourceKeyA.value = 'current'
    sourceKeyB.value = 'current'
    optA.value = '-O2'
    optB.value = '-O3'
  } else if (mode === 'vec_on_off') {
    sourceKeyA.value = 'current'
    sourceKeyB.value = 'current'
    optA.value = '-O3 -fno-tree-vectorize'
    optB.value = '-O3'
  }
}

function swapAB() {
  const tmpSrc = sourceKeyA.value
  const tmpOpt = optA.value
  sourceKeyA.value = sourceKeyB.value
  optA.value = optB.value
  sourceKeyB.value = tmpSrc
  optB.value = tmpOpt
}

const activeBaseLevel = computed(() => {
  const tokens = normalizedActiveFlags.value.split(/\s+/)
  return BASE_LEVELS.find((lv) => tokens.includes(lv)) || '-O2'
})

const hasUnrollFlag = computed(() => normalizedActiveFlags.value.includes('-funroll-loops'))
const hasNoVecFlag = computed(() => normalizedActiveFlags.value.includes('-fno-tree-vectorize'))

function setBaseOpt(base: string) {
  const extras: string[] = []
  if (hasUnrollFlag.value) extras.push('-funroll-loops')
  if (hasNoVecFlag.value) extras.push('-fno-tree-vectorize')
  emit('update:activeFlags', [base, ...extras].join(' '))
}

function toggleExtraFlag(flag: string) {
  const tokens = normalizedActiveFlags.value.split(/\s+/).filter(Boolean)
  const exists = tokens.includes(flag)
  const nextTokens = exists ? tokens.filter((t) => t !== flag) : [...tokens, flag]
  if (!nextTokens.some((t) => (BASE_LEVELS as readonly string[]).includes(t))) {
    nextTokens.unshift('-O2')
  }
  emit('update:activeFlags', nextTokens.join(' '))
}

function applyFlagsAsActive(flags: string) {
  emit('update:activeFlags', flags)
}

async function runInspect(compileOnBoard = false) {
  const codeA = resolvedA.value.code
  const codeB = resolvedB.value.code
  if ((!codeA || !codeA.trim()) && (!codeB || !codeB.trim())) return
  errorMsg.value = ''
  if (compileOnBoard) {
    if (!props.boardId) {
      errorMsg.value = '请先在顶部选择在线开发板，再执行实板 GCC 目标码提取。'
      return
    }
    liveCompiling.value = true
  } else {
    inspecting.value = true
  }

  try {
    const { data } = await contentionApi.inspectGccOpt({
      board_id: props.boardId || null,
      program_name: props.programName || 'victim_kernel',
      c_code: props.cCode,
      c_code_a: codeA,
      c_code_b: codeB,
      label_a: resolvedA.value.fullLabel,
      label_b: resolvedB.value.fullLabel,
      tag_params: props.tagParams || {},
      tag_params_a: sourceKeyA.value === 'current' ? props.tagParams || {} : {},
      tag_params_b: sourceKeyB.value === 'current' ? props.tagParams || {} : {},
      working_set_kb: props.workingSetKb || 1024,
      iterations: props.iterations || 4,
      opt_a: resolvedA.value.flags,
      opt_b: resolvedB.value.flags,
      output_format: outputFormat.value,
      compile_on_board: compileOnBoard,
    })
    inspectData.value = data
  } catch (err: any) {
    errorMsg.value = err?.response?.data?.detail || err?.message || '目标码提取失败'
  } finally {
    inspecting.value = false
    liveCompiling.value = false
  }
}

async function runAbPairBenchmark(onBoard: boolean) {
  benchKind.value = 'ab_pair'
  errorMsg.value = ''
  benchmarking.value = true
  try {
    const { data } = await contentionApi.benchmarkGccOpts({
      board_id: props.boardId || null,
      program_name: props.programName || 'victim_kernel',
      c_code: props.cCode,
      tag_params: props.tagParams || {},
      working_set_kb: props.workingSetKb || 1024,
      iterations: props.iterations || 4,
      variants: [
        {
          label: `A · ${resolvedA.value.fullLabel}`,
          flags: resolvedA.value.flags,
          c_code: resolvedA.value.code,
          tag_params: sourceKeyA.value === 'current' ? props.tagParams || {} : {},
        },
        {
          label: `B · ${resolvedB.value.fullLabel}`,
          flags: resolvedB.value.flags,
          c_code: resolvedB.value.code,
          tag_params: sourceKeyB.value === 'current' ? props.tagParams || {} : {},
        },
      ],
      rounds: 4,
      run_on_board: onBoard,
    })
    benchData.value = data
  } catch (err: any) {
    errorMsg.value = err?.response?.data?.detail || err?.message || 'A↔B 配对争用实测失败'
  } finally {
    benchmarking.value = false
  }
}

async function runFiveLevelBenchmark(onBoard: boolean) {
  benchKind.value = 'five_levels'
  errorMsg.value = ''
  benchmarking.value = true
  try {
    const { data } = await contentionApi.benchmarkGccOpts({
      board_id: props.boardId || null,
      program_name: props.programName || 'victim_kernel',
      c_code: resolvedB.value.code || props.cCode,
      tag_params: props.tagParams || {},
      working_set_kb: props.workingSetKb || 1024,
      iterations: props.iterations || 4,
      opt_levels: ['-O0', '-O1', '-O2', '-O3', '-Os'],
      rounds: 4,
      run_on_board: onBoard,
    })
    benchData.value = data
  } catch (err: any) {
    errorMsg.value = err?.response?.data?.detail || err?.message || '五级优化等级实测失败'
  } finally {
    benchmarking.value = false
  }
}

// 当用户在编辑器中首次修改了右侧代码 (cCode !== refCode)，若尚未自定义过代码源，可一键提示或自动支持切换
let debounceTimer: ReturnType<typeof setTimeout> | null = null
function scheduleOfflineInspect() {
  if (debounceTimer) clearTimeout(debounceTimer)
  debounceTimer = setTimeout(() => {
    runInspect(false)
  }, 260)
}

watch(
  () => [
    sourceKeyA.value,
    sourceKeyB.value,
    optA.value,
    optB.value,
    outputFormat.value,
    props.cCode,
    props.refCode,
    props.iterations,
    JSON.stringify(props.tagParams || {}),
  ],
  () => {
    scheduleOfflineInspect()
  },
)

onMounted(() => {
  if (hasEditedDiffFromRef.value) {
    applyQuickScenario('edit_before_after')
  }
  runInspect(false)
})

const maxBenchIf = computed(() => {
  const rows = benchData.value?.rows || []
  if (!rows.length) return 2.0
  return Math.max(1.5, ...rows.map((r) => r.if_ratio))
})

function fmtDelta(a: number, b: number, unit = ''): string {
  const d = b - a
  if (d === 0) return `±0${unit}`
  return `${d > 0 ? '+' : ''}${d}${unit}`
}
</script>

<template>
  <div class="gcc-opt-workbench">
    <!-- 1. 当前程序生效 GCC 编译参数条 -->
    <div class="gcc-active-bar">
      <div class="gab-left">
        <span class="gab-title">当前程序生效优化</span>
        <div class="gab-pills" role="group" aria-label="GCC 优化等级选择">
          <button
            v-for="lv in BASE_LEVELS"
            :key="lv"
            type="button"
            class="gab-pill"
            :class="{ active: activeBaseLevel === lv }"
            @click="setBaseOpt(lv)"
          >
            {{ lv }}
          </button>
        </div>
        <span class="gab-sep">|</span>
        <button
          type="button"
          class="gab-micro"
          :class="{ active: hasUnrollFlag }"
          @click="toggleExtraFlag('-funroll-loops')"
        >
          +循环展开 <code>-funroll-loops</code>
        </button>
        <button
          type="button"
          class="gab-micro"
          :class="{ active: hasNoVecFlag }"
          @click="toggleExtraFlag('-fno-tree-vectorize')"
        >
          +禁向量化 <code>-fno-tree-vectorize</code>
        </button>
      </div>
      <div class="gab-right">
        <span class="gab-cmd-preview">
          生效编译参数：<code>gcc {{ normalizedActiveFlags }} -std=c11</code>
        </span>
      </div>
    </div>

    <!-- 2. 自选 A ↔ B 组合配置器 (自由选配「代码版本 A/B」×「GCC 编译参数 A/B」) -->
    <div class="ab-custom-builder">
      <div class="abcb-presets">
        <span class="abcb-lbl">快捷对比组合：</span>
        <button
          v-if="hasRefCandidate"
          type="button"
          class="q-pill"
          :class="{
            active: sourceKeyA === 'ref' && sourceKeyB === 'current' && optA === optB,
            highlight: hasEditedDiffFromRef,
          }"
          @click="applyQuickScenario('edit_before_after')"
        >
          ★ 编辑前原版 ↔ 编辑后修改稿 (同 {{ normalizedActiveFlags }})
        </button>
        <button
          type="button"
          class="q-pill"
          :class="{ active: sourceKeyA === 'current' && sourceKeyB === 'current' && optA === '-O0' && optB === '-O3' }"
          @click="applyQuickScenario('o0_o3')"
        >
          同代码 -O0 ↔ -O3
        </button>
        <button
          type="button"
          class="q-pill"
          :class="{ active: sourceKeyA === 'current' && sourceKeyB === 'current' && optA === '-O2' && optB === '-O3' }"
          @click="applyQuickScenario('o2_o3')"
        >
          同代码 -O2 ↔ -O3
        </button>
        <button
          type="button"
          class="q-pill"
          :class="{
            active:
              sourceKeyA === 'current' &&
              sourceKeyB === 'current' &&
              optA === '-O3 -fno-tree-vectorize' &&
              optB === '-O3',
          }"
          @click="applyQuickScenario('vec_on_off')"
        >
          向量化开/关 (-O3 禁SIMD ↔ -O3)
        </button>
        <button
          type="button"
          class="q-pill muted"
          @click="showCustomFlagsInput = !showCustomFlagsInput"
        >
          {{ showCustomFlagsInput ? '收起手动参数框' : '手动输入 GCC 参数' }}
        </button>
      </div>

      <div class="abcb-row">
        <!-- 自选方案 A -->
        <div class="ab-side-picker">
          <span class="ab-tag a">A</span>
          <select v-model="sourceKeyA" class="gcb-select" title="自选方案 A 的受测 C 代码来源">
            <option value="current">
              {{ hasEditedDiffFromRef ? '当前编辑后修改稿 (Edited)' : `当前代码 (${programName?.split(' ')[0] || 'CPU0'})` }}
            </option>
            <option v-if="hasRefCandidate" value="ref">
              左侧原版/对照代码 ({{ refTitle?.split('：').pop()?.split(' ')[0] || 'Ref' }})
            </option>
            <optgroup v-if="snippetLibraryList.length" label="从 C 基准程序库任选代码">
              <option v-for="lp in snippetLibraryList" :key="'la-' + lp.key" :value="`lib:${lp.key}`">
                程序库: {{ lp.name.split(' ')[0] }}
              </option>
            </optgroup>
          </select>
          <select v-if="!showCustomFlagsInput" v-model="optA" class="gcb-select mono">
            <option v-for="op in COMPARE_PRESETS" :key="'oa-' + op.value" :value="op.value">
              {{ op.label }}
            </option>
          </select>
          <input
            v-else
            v-model="optA"
            class="gcb-flag-input mono"
            placeholder="如: -O2 -funroll-loops"
          />
        </div>

        <button type="button" class="swap-btn" title="一键互换 A 与 B" @click="swapAB">⇄</button>

        <!-- 自选方案 B -->
        <div class="ab-side-picker">
          <span class="ab-tag b">B</span>
          <select v-model="sourceKeyB" class="gcb-select" title="自选方案 B 的受测 C 代码来源">
            <option value="current">
              {{ hasEditedDiffFromRef ? '当前编辑后修改稿 (Edited)' : `当前代码 (${programName?.split(' ')[0] || 'CPU0'})` }}
            </option>
            <option v-if="hasRefCandidate" value="ref">
              左侧原版/对照代码 ({{ refTitle?.split('：').pop()?.split(' ')[0] || 'Ref' }})
            </option>
            <optgroup v-if="snippetLibraryList.length" label="从 C 基准程序库任选代码">
              <option v-for="lp in snippetLibraryList" :key="'lb-' + lp.key" :value="`lib:${lp.key}`">
                程序库: {{ lp.name.split(' ')[0] }}
              </option>
            </optgroup>
          </select>
          <select v-if="!showCustomFlagsInput" v-model="optB" class="gcb-select mono">
            <option v-for="op in COMPARE_PRESETS" :key="'ob-' + op.value" :value="op.value">
              {{ op.label }}
            </option>
          </select>
          <input
            v-else
            v-model="optB"
            class="gcb-flag-input mono"
            placeholder="如: -O3 -mcpu=cortex-a72"
          />
        </div>

        <!-- 动作按钮组 -->
        <div class="gcb-actions">
          <button
            type="button"
            class="gcb-btn ghost"
            :disabled="liveCompiling || inspecting"
            title="SSH 连接在线开发板，对自选方案 A 与 B 真实执行 gcc -g 编译提取目标码与 DWARF 源码行号映射"
            @click="runInspect(true)"
          >
            {{ liveCompiling ? '板端编译提取中...' : '实板 GCC 提取 A↔B' }}
          </button>
          <button
            v-if="!staticCodeOnly"
            type="button"
            class="gcb-btn primary"
            :disabled="benchmarking"
            title="将您自选的方案 A 与方案 B 编译为独立 .o 目标码，在同一三核争用底座下配对实测 T_solo、T_corun 与净争用差 δI"
            @click="runAbPairBenchmark(Boolean(boardId))"
          >
            {{
              benchmarking && benchKind === 'ab_pair'
                ? 'A↔B 配对实测中...'
                : boardId
                  ? '实板 A↔B 配对争用实测'
                  : 'A↔B 争用行为对比预估'
            }}
          </button>
          <button
            v-if="!staticCodeOnly"
            type="button"
            class="gcb-btn secondary"
            :disabled="benchmarking"
            title="在当前代码上一次性横评 -O0 / -O1 / -O2 / -O3 / -Os 五个优化等级"
            @click="runFiveLevelBenchmark(Boolean(boardId))"
          >
            {{ benchmarking && benchKind === 'five_levels' ? '五级全扫中...' : '五级全扫 (-O0~-Os)' }}
          </button>
        </div>
      </div>
    </div>

    <div v-if="errorMsg" class="gcc-err-line">
      <strong>执行提示：</strong>{{ errorMsg }}
    </div>

    <!-- 3. 视图切换与指标摘要栏 -->
    <div v-if="inspectData" class="gcc-view-bar">
      <div class="gvb-tabs">
        <button
          type="button"
          class="gvb-utab"
          :class="{ active: displayView === 'semantic' }"
          @click="displayView = 'semantic'"
        >
          架构通路与映射图
        </button>
        <button
          type="button"
          class="gvb-utab"
          :class="{ active: displayView === 'asm_cfg' }"
          @click="displayView = 'asm_cfg'"
        >
          汇编 CFG 控制流图
        </button>
        <button
          type="button"
          class="gvb-utab"
          :class="{ active: displayView === 'code' }"
          @click="displayView = 'code'"
        >
          目标码清单
        </button>
      </div>

      <div class="gvb-right">
        <span class="src-badge" :class="{ live: inspectData.mode === 'board_gcc_live' }">
          {{ inspectData.mode === 'board_gcc_live' ? '● 实板 GCC 真机编译' : '○ 离线即时模型 (点「实板 GCC 提取 A↔B」获真机指令)' }}
        </span>
        <div class="gcb-fmt-switch">
          <button
            type="button"
            class="gcb-fmt-btn"
            :class="{ active: outputFormat === 'asm' }"
            @click="outputFormat = 'asm'"
          >
            gcc -S 汇编
          </button>
          <button
            type="button"
            class="gcb-fmt-btn"
            :class="{ active: outputFormat === 'objdump' }"
            @click="outputFormat = 'objdump'"
          >
            objdump -d 机器码
          </button>
        </div>
      </div>
    </div>

    <!-- 简明单行数字指标条 -->
    <div v-if="inspectData" class="gcc-kpi-strip">
      <div class="gkpi-cell">
        <span class="gkpi-label">.text 代码体积</span>
        <strong class="gkpi-val mono">
          {{ inspectData.opt_a.stats.code_bytes }} → {{ inspectData.opt_b.stats.code_bytes }} B
          <em>({{ fmtDelta(inspectData.opt_a.stats.code_bytes, inspectData.opt_b.stats.code_bytes, ' B') }})</em>
        </strong>
      </div>
      <div class="gkpi-cell">
        <span class="gkpi-label">总指令数</span>
        <strong class="gkpi-val mono">
          {{ inspectData.opt_a.stats.total_insns }} → {{ inspectData.opt_b.stats.total_insns }} 条
        </strong>
      </div>
      <div class="gkpi-cell">
        <span class="gkpi-label">栈帧溢出访存 [sp]</span>
        <strong
          class="gkpi-val mono"
          :class="{ good: inspectData.opt_b.stats.stack_spills < inspectData.opt_a.stats.stack_spills }"
        >
          {{ inspectData.opt_a.stats.stack_spills }} → {{ inspectData.opt_b.stats.stack_spills }} 条
        </strong>
      </div>
      <div class="gkpi-cell">
        <span class="gkpi-label">访存 Load / Store</span>
        <strong class="gkpi-val mono">
          {{ inspectData.opt_a.stats.mem_loads }}L/{{ inspectData.opt_a.stats.mem_stores }}S →
          {{ inspectData.opt_b.stats.mem_loads }}L/{{ inspectData.opt_b.stats.mem_stores }}S
        </strong>
      </div>
      <div class="gkpi-cell">
        <span class="gkpi-label">NEON 128b SIMD</span>
        <strong class="gkpi-val mono" :class="{ accent: inspectData.opt_b.stats.simd_insns > 0 }">
          {{ inspectData.opt_a.stats.simd_insns }} → {{ inspectData.opt_b.stats.simd_insns }} 条
        </strong>
      </div>
      <div class="gkpi-cell">
        <span class="gkpi-label">方案 B 访存并发度 (MLP)</span>
        <strong class="gkpi-val">{{ inspectData.opt_b.stats.mlp_level }}</strong>
      </div>
    </div>

    <!-- 4. 实板配对争用行为学术三线表 (仅在非纯静态代码检视模式下显示) -->
    <div v-if="!staticCodeOnly && benchData?.rows?.length" class="gcc-bench-section">
      <div class="gbs-head">
        <div>
          <strong>
            {{ benchData.rows.length === 2 ? '自选方案 A ↔ 方案 B 配对争用行为对照表' : '五级 GCC 优化目标码与多核争用行为对照表' }}
          </strong>
          <span class="gbs-sub">
            {{
              benchData.mode === 'board_live_run'
                ? `实板测量 (${benchData.board_name || 'ARM64'} · ${benchData.rounds || 4} 轮全样本配对统计 · 后台三核干扰固定 -O2)`
                : '离线微架构模型估算'
            }}
          </span>
        </div>
      </div>

      <!-- 当为 A↔B 双方案对比时，直接展示 MuCoTest 净干扰延迟增量差 δI 结论 -->
      <div v-if="benchData.ab_delta" class="ab-delta-verdict">
        <span class="adv-badge">配对效应判定 (δI = ΔT_B − ΔT_A)</span>
        <span class="mono">
          ΔT<sub>solo</sub> = {{ benchData.ab_delta.delta_solo_ms >= 0 ? '+' : '' }}{{ benchData.ab_delta.delta_solo_ms }} ms ·
          δI = {{ benchData.ab_delta.delta_interference_ms >= 0 ? '+' : '' }}{{ benchData.ab_delta.delta_interference_ms }} ms →
        </span>
        <strong>{{ benchData.ab_delta.verdict }}</strong>
      </div>

      <div class="gbs-table-wrap">
        <table class="gcc-three-line-table">
          <thead>
            <tr>
              <th>对比方案 / 编译参数</th>
              <th>.text / 指令数</th>
              <th>栈访存</th>
              <th>SIMD</th>
              <th>语义校验</th>
              <th>单核 T_solo</th>
              <th>争用 T_corun</th>
              <th>净延迟 ΔT</th>
              <th>减速比 IF</th>
              <th>目标码行为特征</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(row, rIdx) in benchData.rows"
              :key="rIdx + '-' + row.flags"
              :class="{ 'is-active-opt': normalizedActiveFlags === row.flags && benchData.rows.length > 2 }"
            >
              <td class="mono strong-opt">
                <code>{{ row.label || row.flags }}</code>
                <span v-if="normalizedActiveFlags === row.flags && benchData.rows.length > 2" class="cur-dot">当前</span>
              </td>
              <td class="mono">{{ row.code_bytes }}B / {{ row.total_insns }}条</td>
              <td class="mono">{{ row.stack_spills }}</td>
              <td class="mono" :class="{ 'vec-hi': row.simd_insns > 0 }">{{ row.simd_insns }}</td>
              <td class="mono">
                <span class="ck-ok" v-if="row.checksum_match">✓ 一致</span>
                <span class="ck-warn" v-else>≠ 变化</span>
              </td>
              <td class="mono">
                {{ row.solo_ms.toFixed(2) }} ms
                <small class="speedup-hint" v-if="row.solo_speedup_vs_first !== 1">
                  ({{ row.solo_speedup_vs_first }}×)
                </small>
              </td>
              <td class="mono">{{ row.corun_ms.toFixed(2) }} ms</td>
              <td class="mono">+{{ row.net_ms.toFixed(2) }} ms</td>
              <td class="mono">
                <div class="if-bar-cell">
                  <strong>{{ row.if_ratio.toFixed(2) }}×</strong>
                  <span class="if-track">
                    <i
                      class="if-fill"
                      :style="{ width: `${Math.min(100, Math.round((row.if_ratio / maxBenchIf) * 100))}%` }"
                    />
                  </span>
                </div>
              </td>
              <td class="beh-col">{{ row.behavior_tag }}</td>
              <td class="act-col">
                <button type="button" class="tbl-link" @click="applyFlagsAsActive(row.flags)">采用参数</button>
                <button v-if="benchData.rows.length > 2" type="button" class="tbl-link muted" @click="optB = row.flags">
                  设为B
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 5A. 默认主视图：面向人类理解的语义透视（白话变换卡 + 热点循环解剖 + Godbolt C↔汇编三栏联动） -->
    <HumanSemanticCompareView
      v-if="inspectData && displayView === 'semantic'"
      :side-a="inspectData.opt_a"
      :side-b="inspectData.opt_b"
      :same-source="inspectData.same_source"
    />

    <!-- 5B. 汇编基本块 CFG 控制流图视图（含基本块人类语义角色名） -->
    <AsmCfgCompareView
      v-else-if="inspectData && displayView === 'asm_cfg'"
      :opt-a-flags="inspectData.opt_a.label || inspectData.opt_a.flags"
      :opt-a-code="inspectData.opt_a.target_code"
      :opt-b-flags="inspectData.opt_b.label || inspectData.opt_b.flags"
      :opt-b-code="inspectData.opt_b.target_code"
    />

    <!-- 5C. 底层目标机器码 / 汇编逐行清单 -->
    <div v-else-if="inspectData" class="gcc-diff-split">
      <div class="gds-pane">
        <div class="gds-pane-head">
          <div class="gds-title">
            <span class="gds-badge base">A</span>
            <code>{{ inspectData.opt_a.label || `gcc ${inspectData.opt_a.flags}` }}</code>
            <span class="gds-meta">
              {{ inspectData.opt_a.stats.code_bytes }} B · {{ inspectData.opt_a.stats.total_insns }} 条指令
            </span>
          </div>
          <button
            type="button"
            class="gds-use-btn"
            :class="{ current: normalizedActiveFlags === inspectData.opt_a.flags }"
            @click="applyFlagsAsActive(inspectData.opt_a.flags)"
          >
            {{ normalizedActiveFlags === inspectData.opt_a.flags ? '✓ 当前生效优化' : '采用 A 的编译参数' }}
          </button>
        </div>
        <HighlightedCodePane
          :code="inspectData.opt_a.target_code"
          lang="asm"
          theme="light"
          :min-height="230"
          :max-height="360"
          :show-legend="false"
        />
      </div>

      <div class="gds-pane">
        <div class="gds-pane-head">
          <div class="gds-title">
            <span class="gds-badge target">B</span>
            <code>{{ inspectData.opt_b.label || `gcc ${inspectData.opt_b.flags}` }}</code>
            <span class="gds-meta">
              {{ inspectData.opt_b.stats.code_bytes }} B · {{ inspectData.opt_b.stats.total_insns }} 条指令
            </span>
          </div>
          <button
            type="button"
            class="gds-use-btn"
            :class="{ current: normalizedActiveFlags === inspectData.opt_b.flags }"
            @click="applyFlagsAsActive(inspectData.opt_b.flags)"
          >
            {{ normalizedActiveFlags === inspectData.opt_b.flags ? '✓ 当前生效优化' : '采用 B 的编译参数' }}
          </button>
        </div>
        <HighlightedCodePane
          :code="inspectData.opt_b.target_code"
          :compare-to="inspectData.opt_a.target_code"
          lang="asm"
          theme="light"
          :min-height="230"
          :max-height="360"
          :show-legend="false"
        />
      </div>
    </div>
  </div>
</template>

<style scoped>
.gcc-opt-workbench {
  display: flex;
  flex-direction: column;
  gap: 10px;
  color: #1e293b;
  font-size: 12.5px;
}

.gcc-active-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 4px 0 7px;
  border-bottom: 1px solid #e2e8f0;
}

.gab-left {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.gab-title {
  font-weight: 700;
  color: #334155;
  margin-right: 4px;
}

.gab-pills {
  display: inline-flex;
  background: #edf2f7;
  border-radius: 4px;
  padding: 2px;
  gap: 2px;
}

.gab-pill {
  border: none;
  background: transparent;
  color: #475569;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  font-weight: 600;
  padding: 3px 8px;
  border-radius: 3px;
  cursor: pointer;
}

.gab-pill.active {
  background: var(--rvs-accent);
  color: #ffffff;
}

.gab-sep {
  color: #cbd5e1;
}

.gab-micro {
  border: none;
  background: #edf2f7;
  color: #475569;
  font-size: 11.4px;
  padding: 3px 8px;
  border-radius: 4px;
  cursor: pointer;
}

.gab-micro code,
.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.gab-micro.active {
  background: #dce8ee;
  color: #1e3a4c;
  font-weight: 600;
}

.gab-cmd-preview {
  font-size: 11.5px;
  color: #64748b;
}

.gab-cmd-preview code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  color: var(--rvs-accent);
  font-weight: 600;
}

.ab-custom-builder {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding-bottom: 8px;
  border-bottom: 1px solid #e2e8f0;
}

.abcb-presets {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.abcb-lbl {
  font-size: 11.5px;
  font-weight: 600;
  color: #64748b;
}

.q-pill {
  border: none;
  background: #edf2f7;
  color: #334155;
  font-size: 11.4px;
  font-weight: 600;
  padding: 3px 9px;
  border-radius: 4px;
  cursor: pointer;
}

.q-pill:hover {
  background: #e2e8f0;
}

.q-pill.highlight {
  background: #e5f2ee;
  color: #1f5447;
}

.q-pill.active {
  background: var(--rvs-accent);
  color: #ffffff;
}

.q-pill.muted {
  background: transparent;
  color: #64748b;
  font-weight: 500;
}

.q-pill.muted:hover {
  color: #0f172a;
  text-decoration: underline;
}

.abcb-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.ab-side-picker {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
}

.ab-tag {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  border-radius: 3px;
  font-size: 11px;
  font-weight: 700;
}

.ab-tag.a {
  background: #e2e8f0;
  color: #334155;
}

.ab-tag.b {
  background: var(--rvs-accent);
  color: #ffffff;
}

.gcb-select {
  border: none;
  background: #edf2f7;
  color: #1e293b;
  font-size: 11.8px;
  font-weight: 600;
  padding: 4px 8px;
  border-radius: 4px;
  outline: none;
}

.gcb-flag-input {
  border: none;
  background: #edf2f7;
  color: #0f172a;
  font-size: 11.8px;
  font-weight: 600;
  padding: 4px 8px;
  border-radius: 4px;
  width: 175px;
  outline: none;
}

.swap-btn {
  border: none;
  background: #edf2f7;
  color: #334155;
  font-size: 13px;
  font-weight: 700;
  padding: 3px 8px;
  border-radius: 4px;
  cursor: pointer;
}

.swap-btn:hover {
  background: #dce8ee;
  color: #1e3a4c;
}

.gcb-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.gcb-btn {
  border: none;
  border-radius: 4px;
  font-size: 11.8px;
  font-weight: 600;
  padding: 5px 10px;
  cursor: pointer;
}

.gcb-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.gcb-btn.ghost {
  background: #edf2f7;
  color: var(--rvs-accent);
}

.gcb-btn.secondary {
  background: #e6eff3;
  color: #244454;
}

.gcb-btn.primary {
  background: var(--rvs-accent);
  color: #ffffff;
}

.gcc-view-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  border-bottom: 1px solid #e2e8f0;
}

.gvb-tabs {
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
}

.gvb-utab {
  border: none;
  background: transparent;
  border-bottom: 2px solid transparent;
  padding: 4px 2px 7px;
  font-size: 12.2px;
  font-weight: 600;
  color: #64748b;
  cursor: pointer;
}

.gvb-utab:hover {
  color: #0f172a;
}

.gvb-utab.active {
  color: #0f172a;
  font-weight: 700;
  border-bottom-color: var(--rvs-accent);
}

.gvb-right {
  display: flex;
  align-items: center;
  gap: 10px;
  padding-bottom: 4px;
}

.src-badge {
  font-size: 11.2px;
  color: #64748b;
}

.src-badge.live {
  color: #2e6b5e;
  font-weight: 600;
}

.gcb-fmt-switch {
  display: inline-flex;
  background: #edf2f7;
  padding: 2px;
  border-radius: 4px;
  gap: 2px;
}

.gcb-fmt-btn {
  border: none;
  background: transparent;
  color: #475569;
  font-size: 11.3px;
  padding: 2px 7px;
  border-radius: 3px;
  cursor: pointer;
}

.gcb-fmt-btn.active {
  background: #ffffff;
  color: #1e293b;
  font-weight: 600;
}

.gcc-err-line {
  padding: 6px 10px;
  background: #fef2f2;
  border-left: 3px solid #b91c1c;
  color: #991b1b;
  font-size: 12px;
}

.gcc-kpi-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 0;
  padding: 4px 0 6px;
  border-bottom: 1px solid #e2e8f0;
}

.gkpi-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 2px 14px 2px 0;
  margin-right: 14px;
  border-right: 1px solid #e2e8f0;
}

.gkpi-cell:last-child {
  border-right: none;
  margin-right: 0;
}

.gkpi-label {
  font-size: 11px;
  color: #64748b;
}

.gkpi-val {
  font-size: 12.2px;
  color: #0f172a;
}

.gkpi-val em {
  font-style: normal;
  font-weight: 500;
  color: #64748b;
  font-size: 11.2px;
}

.gkpi-val.good {
  color: #2e6b5e;
}

.gkpi-val.accent {
  color: var(--rvs-accent);
}

.gcc-bench-section {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 4px 0 8px;
}

.gbs-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.gbs-sub {
  margin-left: 8px;
  font-size: 11.4px;
  color: #64748b;
}

.ab-delta-verdict {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 6px 10px;
  background: #f4faf8;
  border-left: 3px solid #2e6b5e;
  font-size: 11.8px;
  color: #1e293b;
}

.adv-badge {
  font-size: 10.8px;
  font-weight: 700;
  color: #1f5447;
  background: #dcebe6;
  padding: 1px 6px;
  border-radius: 3px;
}

.gbs-table-wrap {
  width: 100%;
  overflow-x: auto;
}

.gcc-three-line-table {
  width: 100%;
  border-collapse: collapse;
  border-top: 1.5px solid #334155;
  border-bottom: 1.5px solid #334155;
  font-size: 11.8px;
}

.gcc-three-line-table thead th {
  text-align: left;
  font-weight: 700;
  color: #334155;
  padding: 5px 6px;
  border-bottom: 1px solid #94a3b8;
  white-space: nowrap;
}

.gcc-three-line-table tbody td {
  padding: 5px 6px;
  border-bottom: 1px solid #eef2f6;
  color: #1e293b;
  vertical-align: middle;
  white-space: nowrap;
}

.gcc-three-line-table tbody tr:last-child td {
  border-bottom: none;
}

.gcc-three-line-table tbody tr.is-active-opt {
  background: #f1f6f9;
}

.strong-opt code {
  font-weight: 700;
  color: #1e3a4c;
}

.cur-dot {
  margin-left: 5px;
  font-size: 10.5px;
  padding: 1px 5px;
  border-radius: 3px;
  background: var(--rvs-accent);
  color: #fff;
}

.vec-hi {
  color: var(--rvs-accent);
  font-weight: 700;
}

.ck-ok {
  color: #2e6b5e;
  font-weight: 600;
}

.ck-warn {
  color: #b45309;
  font-weight: 600;
}

.speedup-hint {
  color: #64748b;
  margin-left: 3px;
}

.if-bar-cell {
  display: flex;
  align-items: center;
  gap: 6px;
}

.if-track {
  display: inline-block;
  width: 50px;
  height: 5px;
  background: #e2e8f0;
  border-radius: 2px;
  overflow: hidden;
}

.if-fill {
  display: block;
  height: 100%;
  background: var(--rvs-accent);
}

.beh-col {
  color: #475569;
  font-size: 11.4px;
}

.act-col {
  white-space: nowrap;
}

.tbl-link {
  border: none;
  background: transparent;
  color: var(--rvs-accent);
  font-weight: 600;
  font-size: 11.4px;
  cursor: pointer;
  padding: 2px 5px;
}

.tbl-link.muted {
  color: #64748b;
  font-weight: 500;
}

.tbl-link:hover {
  text-decoration: underline;
}

.gcc-diff-split {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
  padding-top: 4px;
}

.gds-pane {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.gds-pane-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.gds-title {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  flex-wrap: wrap;
}

.gds-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  border-radius: 3px;
  font-size: 11px;
  font-weight: 700;
  background: #e2e8f0;
  color: #334155;
}

.gds-badge.target {
  background: var(--rvs-accent);
  color: #ffffff;
}

.gds-meta {
  font-size: 11.4px;
  color: #64748b;
}

.gds-use-btn {
  border: none;
  background: #edf2f7;
  color: var(--rvs-accent);
  font-size: 11.4px;
  font-weight: 600;
  padding: 3px 8px;
  border-radius: 3px;
  cursor: pointer;
  white-space: nowrap;
}

.gds-use-btn.current {
  background: #dcebe6;
  color: #24584c;
}

@media (max-width: 1024px) {
  .gcc-diff-split {
    grid-template-columns: 1fr;
  }
}
</style>
