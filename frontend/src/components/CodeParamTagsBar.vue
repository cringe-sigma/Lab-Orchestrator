<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  buildDefaultTagValues,
  parseCodeParamTags,
  TAG_SNIPPET_PRESETS,
  type CodeParamTag,
} from '../utils/codeParamTags'
import {
  appendSingleValueToCustomText,
  generateRangeValues,
  loadTagCustomOverrides,
  parseCustomDiscreteValues,
  saveTagCustomOverrides,
  type RangeGenMode,
  type TagCustomOverride,
} from '../utils/customParamSpace'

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

const showCustomConfig = ref(false)
const tagOverrides = ref<Record<string, TagCustomOverride>>(loadTagCustomOverrides())

watch(
  tagOverrides,
  (val) => {
    saveTagCustomOverrides(val)
  },
  { deep: true },
)

function isCustomizableNumericTag(t: CodeParamTag): boolean {
  return t.kind === 'int' || t.kind === 'float' || isNumericEnumTag(t)
}

function ensureTagOverride(t: CodeParamTag): TagCustomOverride {
  const existing = tagOverrides.value[t.name]
  if (existing) return existing
  const nums =
    t.kind === 'enum'
      ? (t.options || []).map((o) => Number(o)).filter((n) => Number.isFinite(n))
      : []
  const defMin = t.kind === 'enum' ? (nums[0] ?? 1) : Number(t.min ?? 1)
  const defMax = t.kind === 'enum' ? (nums[nums.length - 1] ?? defMin * 4) : Number(t.max ?? defMin * 4)
  const created: TagCustomOverride = {
    enabled: false,
    min: defMin,
    max: Math.max(defMin, defMax),
    mode: t.kind === 'enum' ? 'geom' : 'linear',
    step: Number(t.step ?? 1) || 1,
    ratio: 2,
    count: 8,
    customValuesText: '',
    hideOriginalOptions: false,
  }
  tagOverrides.value[t.name] = created
  return created
}

const activeCustomTagCount = computed(() =>
  tags.value.filter((t) => {
    const ov = tagOverrides.value[t.name]
    return Boolean(ov && (ov.enabled || ov.customValuesText.trim()))
  }).length,
)

function getTagCustomDiscreteList(t: CodeParamTag): number[] {
  const ov = tagOverrides.value[t.name]
  if (!ov || !ov.customValuesText.trim()) return []
  return parseCustomDiscreteValues(ov.customValuesText, -1e9, 1e9, t.kind === 'float')
}

function getTagCustomRangeList(t: CodeParamTag): number[] {
  const ov = tagOverrides.value[t.name]
  if (!ov || !ov.enabled) return []
  return generateRangeValues(
    {
      min: ov.min,
      max: ov.max,
      mode: ov.mode,
      step: ov.step,
      ratio: ov.ratio,
      count: ov.count,
    },
    -1e9,
    1e9,
    t.kind === 'float',
  )
}

function pinCurrentTagValueToCustom(t: CodeParamTag) {
  const ov = ensureTagOverride(t)
  const cur = Number(effectiveValues.value[t.name] ?? t.defaultVal)
  if (!Number.isFinite(cur)) return
  ov.customValuesText = appendSingleValueToCustomText(
    ov.customValuesText,
    cur,
    -1e9,
    1e9,
    t.kind === 'float',
  )
}

function stepTagInCustomRange(t: CodeParamTag, dir: -1 | 1) {
  const seq = getTagCustomRangeList(t)
  if (!seq.length) return
  const cur = Number(effectiveValues.value[t.name] ?? t.defaultVal)
  let idx = seq.findIndex((v) => v >= cur)
  if (idx === -1) idx = seq.length - 1
  const nextIdx = Math.max(0, Math.min(seq.length - 1, seq[idx] === cur ? idx + dir : dir > 0 ? idx : Math.max(0, idx - 1)))
  if (t.kind === 'enum') {
    updateNumericEnumFreeInput(t, String(seq[nextIdx]))
  } else {
    updateField(t, String(seq[nextIdx]))
  }
}

function clampField(tag: CodeParamTag) {
  if (tag.kind === 'enum') return
  const ov = tagOverrides.value[tag.name]
  const next = { ...effectiveValues.value }
  let n = Number(next[tag.name])
  if (!Number.isFinite(n)) n = Number(tag.defaultVal)
  const effMin = ov?.enabled ? ov.min : tag.min
  const effMax = ov?.enabled ? ov.max : tag.max
  // 若用户在自定义取值中显式保存了超出原默认范围的数值，则允许保留
  const customSet = getTagCustomDiscreteList(tag)
  if (!customSet.includes(n)) {
    if (effMin !== undefined) n = Math.max(effMin, n)
    if (effMax !== undefined) n = Math.min(effMax, n)
  }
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
          v-if="tags.some(isCustomizableNumericTag)"
          type="button"
          class="cpt-snip-btn"
          :class="{ active: showCustomConfig || activeCustomTagCount > 0 }"
          title="自由设定每个 @param 宏的自定义范围 [Min~Max, 步长/倍率] 与自定义离散取值，不受源码默认范围写死限制"
          @click="tags.filter(isCustomizableNumericTag).forEach(ensureTagOverride); showCustomConfig = !showCustomConfig"
        >
          ⚙ 自定义范围/取值<template v-if="activeCustomTagCount > 0"> ({{ activeCustomTagCount }})</template>
        </button>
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

    <!-- 按需展开的 @param 自定义范围与自定义取值配置抽屉 -->
    <div v-if="showCustomConfig && tags.some(isCustomizableNumericTag)" class="cpt-custom-drawer">
      <div class="ccd-head">
        <strong>自定义 @param 范围与离散取值（自动持久化，突破源码写死上下界与固定枚举）</strong>
        <button type="button" class="ccd-close" @click="showCustomConfig = false">收起 ▴</button>
      </div>
      <div class="ccd-rows">
        <div
          v-for="t in tags.filter(isCustomizableNumericTag)"
          :key="'ov-' + t.name"
          class="ccd-row"
        >
          <div class="ccd-macro">
            <strong>{{ t.label }}</strong>
            <code>{{ t.name }}</code>
          </div>
          <template v-if="tagOverrides[t.name]">
            <label class="ccd-chk">
              <input v-model="tagOverrides[t.name].enabled" type="checkbox" />
              <span>自定义范围</span>
            </label>
            <div class="ccd-range-group">
              <input
                v-model.number="tagOverrides[t.name].min"
                type="number"
                class="ccd-num"
                placeholder="起点"
                title="自定义最小值 Min"
              />
              <span>~</span>
              <input
                v-model.number="tagOverrides[t.name].max"
                type="number"
                class="ccd-num"
                placeholder="终点"
                title="自定义最大值 Max"
              />
              <select v-model="tagOverrides[t.name].mode" class="ccd-sel">
                <option value="linear">等差 +步长</option>
                <option value="geom">等比 ×倍率</option>
                <option value="linspace">均分 N 档</option>
              </select>
              <input
                v-if="tagOverrides[t.name].mode === 'linear'"
                v-model.number="tagOverrides[t.name].step"
                type="number"
                min="0.01"
                class="ccd-num sm"
                title="等差步进值"
              />
              <input
                v-else-if="tagOverrides[t.name].mode === 'geom'"
                v-model.number="tagOverrides[t.name].ratio"
                type="number"
                min="1.1"
                step="0.5"
                class="ccd-num sm"
                title="等比倍率（如 2 表示 ×2 递增）"
              />
              <input
                v-else
                v-model.number="tagOverrides[t.name].count"
                type="number"
                min="2"
                max="64"
                class="ccd-num sm"
                title="区间均分档位数"
              />
            </div>
            <div class="ccd-discrete-group">
              <input
                v-model="tagOverrides[t.name].customValuesText"
                type="text"
                class="ccd-txt"
                :placeholder="`自定义取值: 如 12, 24, 96 或 8..128:+16`"
              />
              <label class="ccd-chk muted" title="隐藏源码里原本写死的默认枚举/分位档，仅保留你的自定义范围与自定义取值">
                <input v-model="tagOverrides[t.name].hideOriginalOptions" type="checkbox" />
                <span>仅自定义</span>
              </label>
            </div>
          </template>
        </div>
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
            <template v-if="tagOverrides[t.name]?.enabled">
              自定义 {{ tagOverrides[t.name].min }}~{{ tagOverrides[t.name].max }}{{ t.unit }}
            </template>
            <template v-else-if="t.kind === 'enum'">★{{ t.recommended }}{{ t.unit }}</template>
            <template v-else>{{ t.min }}~{{ t.max }} · ★{{ t.recommended }}{{ t.unit }}</template>
          </span>
        </label>

        <div v-if="t.kind === 'enum' && isNumericEnumTag(t)" class="cpt-num-wrap">
          <select
            class="cpt-inp cpt-preset-sel"
            :value="String(effectiveValues[t.name] ?? t.defaultVal)"
            @change="updateNumericEnumFreeInput(t, ($event.target as HTMLSelectElement).value)"
          >
            <optgroup v-if="getTagCustomDiscreteList(t).length" label="★ 我的自定义取值">
              <option v-for="cv in getTagCustomDiscreteList(t)" :key="'cd-' + cv" :value="String(cv)">
                ★ {{ cv }}{{ t.unit ? ` ${t.unit}` : '' }} (自定义取值)
              </option>
            </optgroup>
            <optgroup v-if="getTagCustomRangeList(t).length" :label="`📐 自定义范围 (${tagOverrides[t.name]?.min}~${tagOverrides[t.name]?.max})`">
              <option v-for="rv in getTagCustomRangeList(t)" :key="'cr-' + rv" :value="String(rv)">
                {{ rv }}{{ t.unit ? ` ${t.unit}` : '' }}
              </option>
            </optgroup>
            <optgroup v-if="!tagOverrides[t.name]?.hideOriginalOptions" label="参考档位">
              <option v-for="opt in buildExpandedNumericEnumOptions(t)" :key="opt" :value="opt">
                {{ opt }}{{ t.unit ? ` ${t.unit}` : '' }}{{ opt === String(t.recommended) ? ' (★推荐)' : '' }}
              </option>
            </optgroup>
          </select>
          <input
            type="number"
            class="cpt-inp cpt-free-num"
            :min="tagOverrides[t.name]?.enabled ? tagOverrides[t.name].min : 1"
            :max="tagOverrides[t.name]?.enabled ? tagOverrides[t.name].max : undefined"
            step="1"
            title="直接输入任意参数值"
            :value="effectiveValues[t.name] ?? t.defaultVal"
            @input="updateNumericEnumFreeInput(t, ($event.target as HTMLInputElement).value)"
          />
          <button
            type="button"
            class="cpt-pin-btn"
            title="将当前输入的数值收藏到「自定义取值」列表"
            @click="pinCurrentTagValueToCustom(t)"
          >
            +
          </button>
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
            title="选择自定义取值、自定义范围或参考分位点"
            :value="String(effectiveValues[t.name] ?? t.defaultVal)"
            @change="updateField(t, ($event.target as HTMLSelectElement).value)"
          >
            <optgroup v-if="getTagCustomDiscreteList(t).length" label="★ 我的自定义取值">
              <option v-for="cv in getTagCustomDiscreteList(t)" :key="'cd-' + cv" :value="String(cv)">
                ★ {{ cv }}{{ t.unit ? ` ${t.unit}` : '' }} (自定义取值)
              </option>
            </optgroup>
            <optgroup v-if="getTagCustomRangeList(t).length" :label="`📐 自定义范围 (${tagOverrides[t.name]?.min}~${tagOverrides[t.name]?.max})`">
              <option v-for="rv in getTagCustomRangeList(t)" :key="'cr-' + rv" :value="String(rv)">
                {{ rv }}{{ t.unit ? ` ${t.unit}` : '' }}
              </option>
            </optgroup>
            <optgroup v-if="!tagOverrides[t.name]?.hideOriginalOptions" label="参考分位档位">
              <option v-for="pv in buildNumericQuickPresets(t)" :key="pv" :value="String(pv)">
                {{ pv }}{{ t.unit ? ` ${t.unit}` : '' }}{{ String(pv) === String(t.recommended) ? ' ★' : '' }}
              </option>
            </optgroup>
          </select>
          <input
            type="number"
            class="cpt-inp cpt-free-num"
            :min="tagOverrides[t.name]?.enabled ? tagOverrides[t.name].min : t.min"
            :max="tagOverrides[t.name]?.enabled ? tagOverrides[t.name].max : t.max"
            :step="tagOverrides[t.name]?.enabled && tagOverrides[t.name].mode === 'linear' ? tagOverrides[t.name].step : t.step"
            title="自由输入任意数值"
            :value="effectiveValues[t.name] ?? t.defaultVal"
            @input="updateField(t, ($event.target as HTMLInputElement).value)"
            @blur="clampField(t)"
          />
          <button
            type="button"
            class="cpt-pin-btn"
            title="将当前输入的数值收藏到「自定义取值」列表"
            @click="pinCurrentTagValueToCustom(t)"
          >
            +
          </button>
          <span v-if="t.unit" class="cpt-unit">{{ t.unit }}</span>
        </div>

        <div v-if="tagOverrides[t.name]?.enabled && getTagCustomRangeList(t).length > 1" class="cpt-range-stepper">
          <button type="button" class="crs-btn" @click="stepTagInCustomRange(t, -1)">◀</button>
          <input
            type="range"
            class="crs-slider"
            :min="0"
            :max="getTagCustomRangeList(t).length - 1"
            :step="1"
            :value="Math.max(0, getTagCustomRangeList(t).findIndex((v) => v >= Number(effectiveValues[t.name] ?? t.defaultVal)))"
            @input="
              t.kind === 'enum'
                ? updateNumericEnumFreeInput(t, String(getTagCustomRangeList(t)[Number(($event.target as HTMLInputElement).value)]))
                : updateField(t, String(getTagCustomRangeList(t)[Number(($event.target as HTMLInputElement).value)]))
            "
          />
          <button type="button" class="crs-btn" @click="stepTagInCustomRange(t, 1)">▶</button>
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
.cpt-snip-btn:hover,
.cpt-snip-btn.active {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}
.cpt-pin-btn {
  padding: 2px 6px;
  border: 1px solid #b9c8d6;
  border-radius: 2px;
  background: #ffffff;
  color: var(--rvs-accent);
  font-weight: 700;
  font-size: 12px;
  cursor: pointer;
  flex-shrink: 0;
}
.cpt-pin-btn:hover {
  background: var(--rvs-accent);
  color: #ffffff;
}
.cpt-custom-drawer {
  background: #ffffff;
  border: 1px solid #cbd5e1;
  border-radius: 3px;
  padding: 8px 10px;
  margin-bottom: 8px;
}
.ccd-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 11.3px;
  color: #1e293b;
  margin-bottom: 6px;
}
.ccd-close {
  border: 1px solid #cbd5e1;
  background: #f8fafc;
  color: #475569;
  font-size: 10.8px;
  padding: 1px 7px;
  border-radius: 2px;
  cursor: pointer;
}
.ccd-rows {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.ccd-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
  padding: 5px 7px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 3px;
  font-size: 11px;
}
.ccd-macro {
  min-width: 145px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.ccd-macro code {
  font-family: 'Consolas', monospace;
  font-size: 10px;
  background: #e6eef3;
  color: var(--rvs-accent);
  padding: 0 4px;
  border-radius: 2px;
}
.ccd-chk {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-weight: 600;
  color: #334155;
  cursor: pointer;
  white-space: nowrap;
}
.ccd-chk.muted {
  color: #64748b;
  font-weight: 500;
}
.ccd-range-group {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.ccd-num {
  width: 64px;
  padding: 2px 5px;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  font-family: 'Consolas', monospace;
  font-size: 11px;
}
.ccd-num.sm {
  width: 52px;
}
.ccd-sel {
  padding: 2px 5px;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  font-size: 11px;
  background: #ffffff;
}
.ccd-discrete-group {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex: 1 1 220px;
}
.ccd-txt {
  flex: 1 1 150px;
  padding: 2px 6px;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 11px;
}
.cpt-range-stepper {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-top: 2px;
}
.crs-btn {
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #334155;
  font-size: 9.5px;
  padding: 1px 5px;
  border-radius: 2px;
  cursor: pointer;
}
.crs-slider {
  flex: 1;
  height: 4px;
  accent-color: var(--rvs-accent);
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
