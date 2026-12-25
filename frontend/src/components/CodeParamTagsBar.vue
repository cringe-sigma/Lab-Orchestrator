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

function buildNumericQuickPresets(t: CodeParamTag): number[] {
  if (t.kind === 'enum') {
    const nums = (t.options || []).map((o) => Number(o)).filter((n) => Number.isFinite(n))
    return nums
  }
  const min = Number(t.min ?? 1)
  const max = Number(t.max ?? min)
  const step = Math.max(t.kind === 'float' ? 0.01 : 1, Number(t.step ?? 1))
  const rec = Number(t.recommended ?? t.defaultVal ?? min)
  if (!Number.isFinite(min) || !Number.isFinite(max) || max <= min) return [min]

  const snap = (v: number) => {
    const raw = min + Math.round((v - min) / step) * step
    const clamped = Math.max(min, Math.min(max, raw))
    return t.kind === 'int' ? Math.round(clamped) : Number(clamped.toFixed(4))
  }

  const totalSteps = Math.round((max - min) / step)
  const set = new Set<number>()
  if (totalSteps <= 12) {
    for (let k = 0; k <= totalSteps; k++) {
      set.add(snap(min + k * step))
    }
  } else {
    for (const frac of [0, 0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 0.875, 1]) {
      set.add(snap(min + (max - min) * frac))
    }
  }
  if (Number.isFinite(rec)) set.add(snap(rec))
  const cur = Number(effectiveValues.value[t.name])
  if (Number.isFinite(cur)) set.add(t.kind === 'int' ? Math.round(cur) : Number(cur.toFixed(4)))
  return Array.from(set).sort((a, b) => a - b)
}

function isNumericEnumTag(t: CodeParamTag): boolean {
  return (
    t.kind === 'enum' &&
    Boolean(t.options?.length) &&
    (t.options || []).every((o) => Number.isFinite(Number(o)))
  )
}

function buildExpandedNumericEnumOptions(t: CodeParamTag): string[] {
  const rawOpts = (t.options || []).map((o) => String(o))
  if (!isNumericEnumTag(t)) return rawOpts
  const nums = rawOpts.map((o) => Number(o)).filter((n) => Number.isFinite(n)).sort((a, b) => a - b)
  const set = new Set<number>(nums)
  // 自动向前后及相邻幂次扩展常用候选档位，避免 enum 仅 3~4 个离散值过少
  if (nums.length >= 2) {
    const min = nums[0]
    const max = nums[nums.length - 1]
    const isPow2Minus1 = nums.every((n) => n > 0 && ((n + 1) & n) === 0)
    const isPow2 = nums.every((n) => n > 0 && (n & (n - 1)) === 0)
    if (isPow2) {
      for (const mult of [0.25, 0.5, 2, 4, 8]) {
        const cand = Math.round((mult < 1 ? min : max) * mult)
        if (cand >= 1 && cand <= 65536) set.add(cand)
      }
      for (let i = 0; i < nums.length - 1; i++) {
        const mid = Math.round((nums[i] + nums[i + 1]) / 2)
        if (mid > nums[i] && mid < nums[i + 1]) set.add(mid)
      }
    } else if (isPow2Minus1) {
      for (const p of [63, 127, 255, 511, 1023, 2047, 4095, 8191, 16383, 32767]) {
        set.add(p)
      }
    } else {
      const span = Math.max(1, max - min)
      for (const cand of [Math.max(1, Math.round(min / 2)), Math.round(max * 1.5), Math.round(max * 2), min + Math.round(span * 0.5)]) {
        if (cand >= 1) set.add(cand)
      }
    }
  }
  const cur = Number(effectiveValues.value[t.name])
  if (Number.isFinite(cur) && cur > 0) set.add(cur)
  return Array.from(set)
    .sort((a, b) => a - b)
    .map((n) => String(n))
}

function updateNumericEnumFreeInput(tag: CodeParamTag, raw: string) {
  const n = Math.round(Number(raw))
  if (Number.isFinite(n) && n > 0) {
    const next = { ...effectiveValues.value, [tag.name]: n }
    emit('update:modelValue', next)
  }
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

        <div v-if="t.kind === 'enum' && isNumericEnumTag(t)" class="cpt-num-wrap">
          <select
            class="cpt-inp cpt-preset-sel"
            :value="String(effectiveValues[t.name] ?? t.defaultVal)"
            @change="updateNumericEnumFreeInput(t, ($event.target as HTMLSelectElement).value)"
          >
            <option v-for="opt in buildExpandedNumericEnumOptions(t)" :key="opt" :value="opt">
              {{ opt }}{{ t.unit ? ` ${t.unit}` : '' }}{{ opt === String(t.recommended) ? ' (★推荐)' : '' }}
            </option>
          </select>
          <input
            type="number"
            class="cpt-inp cpt-free-num"
            min="1"
            step="1"
            title="也可直接输入任意正整数参数值预览代码与控制流变化"
            :value="effectiveValues[t.name] ?? t.defaultVal"
            @input="updateNumericEnumFreeInput(t, ($event.target as HTMLInputElement).value)"
          />
          <span v-if="t.unit" class="cpt-unit">{{ t.unit }}</span>
        </div>

        <select
          v-else-if="t.kind === 'enum'"
          class="cpt-inp"
          :value="String(effectiveValues[t.name] ?? t.defaultVal)"
          @change="updateField(t, ($event.target as HTMLSelectElement).value)"
        >
          <option v-for="opt in t.options" :key="String(opt)" :value="String(opt)">
            {{ opt }}{{ t.unit ? ` ${t.unit}` : '' }}{{ String(opt) === String(t.recommended) ? ' (★推荐)' : '' }}
          </option>
        </select>

        <div v-else class="cpt-num-wrap">
          <select
            class="cpt-inp cpt-preset-sel"
            title="常用分位点快速选择"
            :value="String(effectiveValues[t.name] ?? t.defaultVal)"
            @change="updateField(t, ($event.target as HTMLSelectElement).value)"
          >
            <option v-for="pv in buildNumericQuickPresets(t)" :key="pv" :value="String(pv)">
              {{ pv }}{{ t.unit ? ` ${t.unit}` : '' }}{{ String(pv) === String(t.recommended) ? ' ★' : '' }}
            </option>
          </select>
          <input
            type="number"
            class="cpt-inp cpt-free-num"
            :min="t.min"
            :max="t.max"
            :step="t.step"
            title="自由输入区间内任意数值"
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
  grid-template-columns: repeat(auto-fit, minmax(225px, 1fr));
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
.cpt-preset-sel {
  flex: 1.25 1 0;
  min-width: 0;
}
.cpt-free-num {
  flex: 0.85 1 0;
  min-width: 64px;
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
