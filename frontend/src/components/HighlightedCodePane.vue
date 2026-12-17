<script setup lang="ts">
import { computed, ref } from 'vue'
import { escapeHtml, highlightCodeToHtml, highlightCodeWithStats } from '../utils/codeHighlighter'

const props = withDefaults(
  defineProps<{
    modelValue?: string
    code?: string
    compareTo?: string
    lang?: 'c' | 'asm' | 'sh'
    theme?: 'dark' | 'light'
    editable?: boolean
    minHeight?: number
    maxHeight?: number
    placeholder?: string
    paramValues?: Array<string | number | null | undefined>
    showLegend?: boolean
    titleTag?: string
  }>(),
  {
    modelValue: '',
    code: '',
    compareTo: '',
    lang: 'c',
    theme: 'dark',
    editable: false,
    minHeight: 150,
    maxHeight: 360,
    placeholder: '/* 输入 C11 / 内联汇编代码... */',
    showLegend: true,
    titleTag: '',
  },
)

const emit = defineEmits<{
  (e: 'update:modelValue', val: string): void
}>()

const emphasizeParams = ref(false)
const preRef = ref<HTMLElement | null>(null)
const gutterRef = ref<HTMLElement | null>(null)

const activeText = computed(() => (props.editable ? props.modelValue ?? '' : props.code || props.modelValue || ''))

const statsResult = computed(() => {
  const txt = activeText.value
  const res = highlightCodeWithStats(txt, props.lang, props.paramValues)
  // Keep trailing newline height identical to textarea
  const htmlForOverlay = txt.endsWith('\n') ? res.html + ' ' : res.html
  return {
    ...res,
    htmlForOverlay,
  }
})

const lineItems = computed(() => {
  const lines = (activeText.value || '').split('\n')
  const cmpLines = props.compareTo ? props.compareTo.split('\n') : null
  return lines.map((ln, idx) => {
    const changed = cmpLines ? ln !== (cmpLines[idx] ?? '') : false
    const hasParam =
      /\b(?:vbuf|vlen|buf|len|stride|stride_bytes|step_b|step_sz|row_step|page_stride|working_set_kb|duty|duty_pct|pause_spins|iters|iterations|rounds|phase_flag|g_phase|checksum)\b|\[PARAM\]/.test(
        ln,
      )
    return {
      no: idx + 1,
      changed,
      hasParam,
      html: highlightCodeToHtml(ln, props.lang, props.paramValues) || '&nbsp;',
    }
  })
})

const langBadge = computed(() => {
  if (props.lang === 'asm') return 'ARMv8-A ASM'
  if (props.lang === 'sh') return 'POSIX SHELL'
  return 'ISO C11'
})

function onInput(e: Event) {
  const ta = e.target as HTMLTextAreaElement
  emit('update:modelValue', ta.value)
  syncOverlayScroll(ta)
}

function onScroll(e: Event) {
  syncOverlayScroll(e.target as HTMLTextAreaElement)
}

function syncOverlayScroll(ta: HTMLTextAreaElement) {
  if (preRef.value) {
    preRef.value.scrollTop = ta.scrollTop
    preRef.value.scrollLeft = ta.scrollLeft
  }
  if (gutterRef.value) {
    gutterRef.value.scrollTop = ta.scrollTop
  }
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Tab') {
    e.preventDefault()
    const ta = e.target as HTMLTextAreaElement
    const start = ta.selectionStart
    const end = ta.selectionEnd
    const val = ta.value
    const next = val.slice(0, start) + '    ' + val.slice(end)
    emit('update:modelValue', next)
    requestAnimationFrame(() => {
      ta.selectionStart = ta.selectionEnd = start + 4
    })
  }
}
</script>

<template>
  <div
    class="hcp-wrap"
    :class="[
      `theme-${theme}`,
      { 'emphasize-params': emphasizeParams, 'is-editable': editable },
    ]"
  >
    <div v-if="showLegend" class="hcp-toolbar">
      <div class="hcp-toolbar-left">
        <span class="hcp-lang-tag">{{ titleTag || langBadge }}</span>
        <span class="hcp-token-chip kw-chip" title="C11 语法关键词 / 预处理指令">
          <i class="dot kw-dot"></i>C关键词 {{ statsResult.keywordCount }}
        </span>
        <span class="hcp-token-chip param-chip" title="硬件注入参数变量与字面量槽位">
          <i class="dot param-dot"></i>参数位置 {{ statsResult.paramCount }}
        </span>
        <span
          v-if="lang === 'asm' || statsResult.asmCount > 0"
          class="hcp-token-chip asm-chip"
          title="ARM64 / x86 汇编助记符与寄存器"
        >
          <i class="dot asm-dot"></i>汇编/寄存器 {{ statsResult.asmCount }}
        </span>
      </div>
      <div class="hcp-toolbar-right">
        <button
          type="button"
          class="hcp-focus-btn"
          :class="{ active: emphasizeParams }"
          @click="emphasizeParams = !emphasizeParams"
        >
          {{ emphasizeParams ? '已聚焦参数槽位' : '突出参数位置' }}
        </button>
      </div>
    </div>

    <!-- 模式 A: 可编辑实时双层同步高亮编辑器 -->
    <div
      v-if="editable"
      class="hcp-editor-stage"
      :style="{ minHeight: `${minHeight}px`, height: `${maxHeight}px` }"
    >
      <div ref="gutterRef" class="hcp-edit-gutter" aria-hidden="true">
        <div
          v-for="ln in lineItems"
          :key="ln.no"
          class="hcp-gutter-ln"
          :class="{ 'is-diff': ln.changed, 'is-param-ln': ln.hasParam }"
        >
          <span class="g-marker">{{ ln.changed ? 'Δ' : ln.hasParam ? 'P' : '' }}</span>
          <span>{{ ln.no }}</span>
        </div>
      </div>

      <div class="hcp-overlay-box">
        <pre
          ref="preRef"
          class="hcp-layer-pre hl-code-surface"
          aria-hidden="true"
          v-html="statsResult.htmlForOverlay || `<span class='hl-cmt'>${escapeHtml(placeholder)}</span>`"
        ></pre>
        <textarea
          class="hcp-layer-ta"
          :value="modelValue"
          :placeholder="placeholder"
          spellcheck="false"
          autocapitalize="off"
          autocomplete="off"
          @input="onInput"
          @scroll="onScroll"
          @keydown="onKeydown"
        ></textarea>
      </div>
    </div>

    <!-- 模式 B: 只读带行号、参数标记与差异对比的检视器 -->
    <div
      v-else
      class="hcp-readonly-scroll hl-code-surface"
      :style="{ minHeight: `${minHeight}px`, maxHeight: `${maxHeight}px` }"
    >
      <div
        v-for="ln in lineItems"
        :key="ln.no"
        class="hcp-ro-line"
        :class="{ 'is-diff': ln.changed, 'is-param-ln': ln.hasParam }"
      >
        <span class="hcp-ro-no">
          <b v-if="ln.changed" class="diff-flag" title="相对基准模板已修改">Δ</b>
          <b v-else-if="ln.hasParam" class="param-flag" title="含硬件参数注入槽位">P</b>
          {{ ln.no }}
        </span>
        <span class="hcp-ro-code" v-html="ln.html"></span>
      </div>
    </div>
  </div>
</template>

<style>
/* 全局共享词法高亮配色（供 HighlightedCodePane / InterferenceCodeVisualizer / LinuxCliConsole 共用） */
.hl-code-surface .hl-kw {
  color: #60a5fa;
  font-weight: 700;
}
.hl-code-surface .hl-type {
  color: #38bdf8;
}
.hl-code-surface .hl-prep {
  color: #c084fc;
  font-weight: 600;
}
.hl-code-surface .hl-asm-op {
  color: #f472b6;
  font-weight: 700;
}
.hl-code-surface .hl-asm-str {
  color: #f9a8d4;
  background: rgba(244, 114, 182, 0.12);
  border-bottom: 1px dashed rgba(244, 114, 182, 0.45);
}
.hl-code-surface .hl-reg {
  color: #34d399;
  font-weight: 600;
}
.hl-code-surface .hl-label {
  color: #93c5fd;
  font-weight: 700;
}
.hl-code-surface .hl-str {
  color: #86efac;
}
.hl-code-surface .hl-num {
  color: #cbd5e1;
}
.hl-code-surface .hl-cmt {
  color: #64748b;
  font-style: italic;
}
.hl-code-surface .hl-param {
  color: #fbbf24;
  background: rgba(245, 158, 11, 0.16);
  border-bottom: 1px solid rgba(251, 191, 36, 0.65);
  border-radius: 2px;
  font-weight: 700;
}
.hl-code-surface .hl-param-val {
  color: #fde68a;
  background: rgba(217, 119, 6, 0.28);
  border-bottom: 1px solid #f59e0b;
}
.hl-code-surface .hl-param-inline {
  color: #fcd34d;
  font-style: normal;
  font-weight: 700;
}

/* 浅色蓝图模式覆盖 */
.theme-light .hl-code-surface .hl-kw,
.hl-light-surface .hl-kw {
  color: #1d4ed8;
  font-weight: 700;
}
.theme-light .hl-code-surface .hl-type,
.hl-light-surface .hl-type {
  color: #0369a1;
  font-weight: 600;
}
.theme-light .hl-code-surface .hl-prep,
.hl-light-surface .hl-prep {
  color: #7e22ce;
  font-weight: 700;
}
.theme-light .hl-code-surface .hl-asm-op,
.hl-light-surface .hl-asm-op {
  color: #be185d;
  font-weight: 700;
}
.theme-light .hl-code-surface .hl-asm-str,
.hl-light-surface .hl-asm-str {
  color: #9d174d;
  background: #fce7f3;
}
.theme-light .hl-code-surface .hl-reg,
.hl-light-surface .hl-reg {
  color: #047857;
  font-weight: 700;
}
.theme-light .hl-code-surface .hl-label,
.hl-light-surface .hl-label {
  color: #1e40af;
  font-weight: 700;
}
.theme-light .hl-code-surface .hl-str,
.hl-light-surface .hl-str {
  color: #15803d;
}
.theme-light .hl-code-surface .hl-num,
.hl-light-surface .hl-num {
  color: #334155;
}
.theme-light .hl-code-surface .hl-cmt,
.hl-light-surface .hl-cmt {
  color: #64748b;
}
.theme-light .hl-code-surface .hl-param,
.hl-light-surface .hl-param {
  color: #92400e;
  background: #fef3c7;
  border-bottom: 1.5px solid #d97706;
  border-radius: 2px;
  font-weight: 700;
}
.theme-light .hl-code-surface .hl-param-inline,
.hl-light-surface .hl-param-inline {
  color: #b45309;
  background: #fef3c7;
  padding: 0 2px;
  font-style: normal;
}

/* 参数位置强化聚焦开关 */
.emphasize-params .hl-code-surface .hl-param,
.emphasize-params .hl-code-surface .hl-param-inline {
  outline: 1.5px solid #f59e0b;
  background: rgba(245, 158, 11, 0.34);
  box-shadow: 0 0 0 1px rgba(251, 191, 36, 0.35);
}
</style>

<style scoped>
.hcp-wrap {
  border: 1px solid #1e293b;
  border-radius: 2px;
  overflow: hidden;
  background: #0d1520;
  font-family: 'JetBrains Mono', 'Fira Code', Consolas, monospace;
}

.hcp-wrap.theme-light {
  border-color: #cbd5e1;
  background: #f8fafc;
}

.hcp-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 4px 8px;
  background: #131e2d;
  border-bottom: 1px solid #1e293b;
  font-size: 10.5px;
}

.theme-light .hcp-toolbar {
  background: #eef2f6;
  border-bottom-color: #cbd5e1;
}

.hcp-toolbar-left {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.hcp-lang-tag {
  font-size: 9.5px;
  font-weight: 800;
  letter-spacing: 0.04em;
  color: #e2e8f0;
  background: #1e293b;
  border: 1px solid #334155;
  padding: 1px 5px;
  border-radius: 2px;
}

.theme-light .hcp-lang-tag {
  color: #0f172a;
  background: #e2e8f0;
  border-color: #94a3b8;
}

.hcp-token-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: #94a3b8;
  font-size: 10px;
}

.theme-light .hcp-token-chip {
  color: #475569;
}

.dot {
  width: 6px;
  height: 6px;
  display: inline-block;
  border-radius: 1px;
}
.kw-dot {
  background: #60a5fa;
}
.param-dot {
  background: #f59e0b;
}
.asm-dot {
  background: #f472b6;
}

.hcp-focus-btn {
  font-family: inherit;
  font-size: 10px;
  font-weight: 700;
  color: #fbbf24;
  background: rgba(245, 158, 11, 0.1);
  border: 1px solid rgba(245, 158, 11, 0.4);
  border-radius: 2px;
  padding: 1px 6px;
  cursor: pointer;
}

.hcp-focus-btn.active {
  background: #d97706;
  color: #0f172a;
  border-color: #fbbf24;
}

.theme-light .hcp-focus-btn {
  color: #92400e;
  background: #fef3c7;
  border-color: #d97706;
}

/* 可编辑双层同步容器 */
.hcp-editor-stage {
  display: flex;
  position: relative;
  overflow: hidden;
}

.hcp-edit-gutter {
  width: 44px;
  flex-shrink: 0;
  overflow: hidden;
  padding: 8px 0;
  background: #0a1019;
  border-right: 1px solid #1e293b;
  user-select: none;
}

.theme-light .hcp-edit-gutter {
  background: #f1f5f9;
  border-right-color: #cbd5e1;
}

.hcp-gutter-ln {
  height: 18px;
  line-height: 18px;
  padding: 0 5px 0 4px;
  display: flex;
  justify-content: space-between;
  font-size: 10px;
  color: #475569;
}

.hcp-gutter-ln.is-param-ln {
  color: #fbbf24;
  background: rgba(245, 158, 11, 0.08);
}

.hcp-gutter-ln.is-diff {
  color: #38bdf8;
  background: rgba(56, 189, 248, 0.12);
}

.g-marker {
  font-weight: 800;
  font-size: 9px;
}

.hcp-overlay-box {
  position: relative;
  flex: 1;
  min-width: 0;
  height: 100%;
}

.hcp-layer-pre,
.hcp-layer-ta {
  position: absolute;
  inset: 0;
  margin: 0;
  padding: 8px 10px;
  width: 100%;
  height: 100%;
  box-sizing: border-box;
  border: 0;
  outline: none;
  font-family: 'JetBrains Mono', 'Fira Code', Consolas, monospace;
  font-size: 11.5px;
  line-height: 18px;
  letter-spacing: 0;
  tab-size: 4;
  white-space: pre;
  overflow: auto;
}

.hcp-layer-pre {
  pointer-events: none;
  color: #e2e8f0;
  background: transparent;
}

.theme-light .hcp-layer-pre {
  color: #0f172a;
}

.hcp-layer-ta {
  color: transparent;
  caret-color: #fbbf24;
  background: transparent;
  resize: none;
}

.theme-light .hcp-layer-ta {
  caret-color: #0f172a;
}

.hcp-layer-ta::selection {
  background: rgba(56, 189, 248, 0.28);
  color: transparent;
}

/* 只读行表检视器 */
.hcp-readonly-scroll {
  overflow: auto;
  padding: 4px 0;
}

.hcp-ro-line {
  display: flex;
  align-items: baseline;
  min-width: max-content;
  line-height: 18px;
  font-size: 11.5px;
  color: #e2e8f0;
}

.theme-light .hcp-ro-line {
  color: #0f172a;
}

.hcp-ro-line.is-param-ln {
  background: rgba(245, 158, 11, 0.05);
}

.hcp-ro-line.is-diff {
  background: rgba(56, 189, 248, 0.1);
}

.theme-light .hcp-ro-line.is-diff {
  background: #fef9c3;
}

.hcp-ro-no {
  width: 46px;
  flex-shrink: 0;
  text-align: right;
  padding-right: 7px;
  margin-right: 8px;
  color: #475569;
  border-right: 1px solid #1e293b;
  font-size: 10px;
  user-select: none;
}

.theme-light .hcp-ro-no {
  border-right-color: #cbd5e1;
  color: #64748b;
}

.diff-flag {
  color: #38bdf8;
  margin-right: 2px;
}

.param-flag {
  color: #f59e0b;
  margin-right: 2px;
}

.hcp-ro-code {
  white-space: pre;
  padding-right: 12px;
}
</style>
