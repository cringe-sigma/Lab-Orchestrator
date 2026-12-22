<script setup lang="ts">
import { computed, watch } from 'vue'
import {
  buildDefaultTagValues,
  parseCodeParamTags,
  TAG_SNIPPET_PRESETS,
  type CodeParamTag,
} from '../utils/codeParamTags'

const props = withDefaults(
  defineProps<{
    cCode: string
    modelValue?: Record<string, number | string>
    title?: string
    allowInsertSnippets?: boolean
    compact?: boolean
  }>(),
  {
    modelValue: () => ({}),
    title: '代码 @param 标签动态参数',
    allowInsertSnippets: false,
    compact: false,
  },
)

const emit = defineEmits<{
  (e: 'update:modelValue', next: Record<string, number | string>): void
  (e: 'insert-tag-line', line: string): void
}>()

const tags = computed<CodeParamTag[]>(() => parseCodeParamTags(props.cCode))

const effectiveValues = computed<Record<string, number | string>>(() =>
  buildDefaultTagValues(tags.value, props.modelValue),
)

const hasModifiedValues = computed(() =>
  tags.value.some((t) => String(effectiveValues.value[t.name]) !== String(t.defaultVal)),
)

watch(
  tags,
  (list) => {
    if (!list.length) return
    const next = buildDefaultTagValues(list, props.modelValue)
    const curKeys = Object.keys(props.modelValue || {})
    const same =
      curKeys.length === list.length &&
      list.every((t) => String(props.modelValue?.[t.name]) === String(next[t.name]))
    if (!same) {
      emit('update:modelValue', next)
    }
  },
  { immediate: true },
)

function updateField(tag: CodeParamTag, raw: string) {
  const next = { ...effectiveValues.value }
  if (tag.kind === 'enum') {
    const hit = tag.options?.find((o) => String(o) === raw)
    next[tag.name] = hit !== undefined ? hit : raw
  } else {
    const n = Number(raw)
    if (Number.isFinite(n)) {
      next[tag.name] = tag.kind === 'int' ? Math.round(n) : Number(n.toFixed(4))
    }
  }
  emit('update:modelValue', next)
}

function clampField(tag: CodeParamTag) {
  if (tag.kind === 'enum') return
  const next = { ...effectiveValues.value }
  let n = Number(next[tag.name])
  if (!Number.isFinite(n)) n = Number(tag.defaultVal)
  if (tag.min !== undefined) n = Math.max(tag.min, n)
  if (tag.max !== undefined) n = Math.min(tag.max, n)
  next[tag.name] = tag.kind === 'int' ? Math.round(n) : Number(n.toFixed(4))
  emit('update:modelValue', next)
}

function resetAllToDefaults() {
  const next: Record<string, number | string> = {}
  for (const t of tags.value) {
    next[t.name] = t.defaultVal
  }
  emit('update:modelValue', next)
}

function buildTagHoverTip(t: CodeParamTag): string {
  const lines = [`宏标识符: ${t.name} (源码第 ${t.line} 行)`]
  if (t.kind === 'enum') {
    lines.push(`可选枚举: ${(t.options || []).join(' / ')}${t.unit ? ' ' + t.unit : ''}`)
  } else {
    lines.push(`有效范围: ${t.min} ~ ${t.max}${t.unit ? ' ' + t.unit : ''} (步进 ${t.step})`)
  }
  lines.push(`★ 推荐默认: ${t.recommended}${t.unit ? ' ' + t.unit : ''}`)
  if (t.desc) lines.push(`架构作用: ${t.desc}`)
  return lines.join('\n')
}
</script>

<template>
  <div v-if="tags.length > 0 || allowInsertSnippets" class="cpt-box" :class="{ compact }">
    <div class="cpt-head">
      <div class="cpt-title-wrap">
        <span class="cpt-badge">@param ×{{ tags.length }}</span>
        <strong class="cpt-title">{{ title }}</strong>
        <span
          class="rvs-info-dot"
          data-hover-tip="在 C 代码中编写 `#define NAME VAL // @param [min..max] label=&quot;名称&quot;` 或 `// @param NAME enum(a,b) default=a`，界面即自动生成可复用调参控件，并在编译时作为局部宏注入。"
        >
          标签语法
        </span>
      </div>

      <div class="cpt-actions">
        <template v-if="allowInsertSnippets">
          <button
            v-for="sn in TAG_SNIPPET_PRESETS"
            :key="sn.key"
            type="button"
            class="cpt-snip-btn"
            :data-hover-tip="sn.tip"
            @click="emit('insert-tag-line', sn.line)"
          >
            {{ sn.btnLabel }}
          </button>
        </template>
        <button
          v-if="hasModifiedValues"
          type="button"
          class="cpt-reset-btn"
          @click="resetAllToDefaults"
        >
          还原默认
        </button>
      </div>
    </div>

    <div v-if="tags.length > 0" class="cpt-grid">
      <div v-for="t in tags" :key="t.name" class="cpt-field">
        <label class="cpt-lbl" :data-hover-tip="buildTagHoverTip(t)">
          <span class="cpt-lbl-text">
            {{ t.label }}
            <code>{{ t.name }}</code>
          </span>
          <span class="cpt-rec-pill">
            <template v-if="t.kind === 'enum'">★{{ t.recommended }}{{ t.unit }}</template>
            <template v-else>{{ t.min }}~{{ t.max }} · ★{{ t.recommended }}{{ t.unit }}</template>
          </span>
        </label>

        <select
          v-if="t.kind === 'enum'"
          class="cpt-inp"
          :value="String(effectiveValues[t.name] ?? t.defaultVal)"
          @change="updateField(t, ($event.target as HTMLSelectElement).value)"
        >
          <option v-for="opt in t.options" :key="String(opt)" :value="String(opt)">
            {{ opt }}{{ t.unit ? ` ${t.unit}` : '' }}{{ String(opt) === String(t.recommended) ? ' (★推荐)' : '' }}
          </option>
        </select>

        <div v-else class="cpt-num-wrap">
          <input
            type="number"
            class="cpt-inp"
            :min="t.min"
            :max="t.max"
            :step="t.step"
            :value="effectiveValues[t.name] ?? t.defaultVal"
            @input="updateField(t, ($event.target as HTMLInputElement).value)"
            @blur="clampField(t)"
          />
          <span v-if="t.unit" class="cpt-unit">{{ t.unit }}</span>
        </div>
      </div>
    </div>

    <div v-else class="cpt-empty">
      当前代码尚未声明 <code>@param</code> 标签；点击右上角快捷按钮可在源码顶部一键插入可调宏参数标签。
    </div>
  </div>
</template>

<style scoped>
.cpt-box {
  background: #f5f8fa;
  border: 1px solid #cdd7e1;
  border-left: 3px solid var(--rvs-accent);
  border-radius: 3px;
  padding: 8px 11px;
  margin-top: 8px;
}
.cpt-box.compact {
  padding: 6px 9px;
}
.cpt-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 7px;
}
.cpt-title-wrap {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}
.cpt-badge {
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  font-weight: 700;
  background: var(--rvs-accent);
  color: #f8fafc;
  padding: 1px 6px;
  border-radius: 2px;
}
.cpt-title {
  font-size: 12px;
  color: #1f2a36;
}
.cpt-actions {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
}
.cpt-snip-btn {
  background: #ffffff;
  border: 1px solid #b9c8d6;
  color: var(--rvs-accent);
  font-size: 11px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 2px;
  cursor: pointer;
}
.cpt-snip-btn:hover {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}
.cpt-reset-btn {
  background: #f6efe4;
  border: 1px solid #d5bfa0;
  color: #7d5b2e;
  font-size: 11px;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 2px;
  cursor: pointer;
}
.cpt-reset-btn:hover {
  background: #ecdcc5;
}
.cpt-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(185px, 1fr));
  gap: 8px;
}
.cpt-field {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}
.cpt-lbl {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  color: #334155;
  font-weight: 600;
  cursor: help;
}
.cpt-lbl-text {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.cpt-lbl-text code {
  font-family: 'Consolas', monospace;
  font-size: 10px;
  color: var(--rvs-accent);
  background: #e6eef3;
  padding: 0 4px;
  border-radius: 2px;
}
.cpt-rec-pill {
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 9.8px;
  font-weight: 700;
  color: var(--rvs-accent);
  background: #e6eef3;
  border: 1px solid #c6d6e2;
  padding: 0 4px;
  border-radius: 2px;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.cpt-num-wrap {
  display: flex;
  align-items: center;
  gap: 4px;
}
.cpt-inp {
  width: 100%;
  padding: 4px 7px;
  border: 1px solid #c3cfd9;
  border-radius: 2px;
  background: #ffffff;
  color: #1f2a36;
  font-size: 12px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-variant-numeric: tabular-nums;
}
.cpt-inp:focus {
  outline: none;
  border-color: var(--rvs-accent);
}
.cpt-unit {
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  color: #5b6978;
  white-space: nowrap;
}
.cpt-empty {
  font-size: 11.5px;
  color: #5b6978;
}
.cpt-empty code {
  font-family: 'Consolas', monospace;
  color: var(--rvs-accent);
  background: #e6eef3;
  padding: 0 4px;
  border-radius: 2px;
}
</style>
