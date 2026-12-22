<script setup lang="ts">
export interface GuideStepAction {
  id: string
  label: string
  primary?: boolean
}

export interface GuideStepItem {
  num: number
  key: string
  title: string
  liveMeta: string
  state: 'done' | 'warn' | 'idle'
  brief: string
  actions: GuideStepAction[]
}

const props = defineProps<{
  moduleLabel: string
  activeTab: string
  steps: GuideStepItem[]
  currentStep: number
  detailExpanded: boolean
}>()

const emit = defineEmits<{
  (e: 'select-step', stepNum: number): void
  (e: 'toggle-detail'): void
  (e: 'trigger-action', actionId: string): void
  (e: 'switch-macro-tab', tab: 'manual' | 'autotune' | 'batch' | 'multiboard'): void
}>()

function activeStepObj(): GuideStepItem | undefined {
  return props.steps.find((s) => s.num === props.currentStep) || props.steps[0]
}
</script>

<template>
  <div class="cstep-dir-wrap">
    <div class="cstep-rail">
      <div class="csr-left">
        <span class="csr-badge">实验流程</span>

        <div class="csr-track" role="navigation" :aria-label="`${moduleLabel}步骤目录`">
          <template v-for="(st, idx) in steps" :key="st.key">
            <button
              type="button"
              class="csr-node"
              :class="[st.state, { current: currentStep === st.num }]"
              :title="`步骤 ${st.num}: ${st.title} (${st.liveMeta})`"
              @click="emit('select-step', st.num)"
            >
              <span class="csn-num">{{ st.num }}</span>
              <span class="csn-title">{{ st.title }}</span>
            </button>
            <span v-if="idx < steps.length - 1" class="csr-sep">›</span>
          </template>
        </div>
      </div>

      <div class="csr-right">
        <span v-if="activeStepObj()" class="csr-live-summary" :title="activeStepObj()!.brief">
          当前：{{ activeStepObj()!.title }} · {{ activeStepObj()!.liveMeta }}
        </span>
        <button
          type="button"
          class="csr-fold-btn"
          @click="emit('toggle-detail')"
        >
          {{ detailExpanded ? '收起操作 ▴' : '快捷操作 ▾' }}
        </button>
      </div>
    </div>

    <div v-if="detailExpanded && activeStepObj()" class="cstep-action-bar">
      <div class="cab-info">
        <span class="cab-step-tag">STEP {{ activeStepObj()!.num }}/{{ steps.length }}</span>
        <strong class="cab-title">{{ activeStepObj()!.title }}</strong>
        <span class="cab-brief">{{ activeStepObj()!.brief }}</span>
      </div>

      <div class="cab-btns">
        <button
          v-for="act in activeStepObj()!.actions"
          :key="act.id"
          type="button"
          class="cab-act-pill"
          :class="{ primary: act.primary }"
          @click="emit('trigger-action', act.id)"
        >
          {{ act.label }}
        </button>
        <button
          type="button"
          class="cab-nav-btn"
          :disabled="currentStep <= 1"
          @click="emit('select-step', Math.max(1, currentStep - 1))"
        >
          ← 上一步
        </button>
        <button
          type="button"
          class="cab-nav-btn next"
          :disabled="currentStep >= steps.length"
          @click="emit('select-step', Math.min(steps.length, currentStep + 1))"
        >
          下一步 →
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.cstep-dir-wrap {
  background: var(--rvs-bg-sub, #f5f8f6);
  border-bottom: 1px solid var(--rvs-border, #cfd9d5);
  user-select: none;
}

.cstep-rail {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  height: 36px;
  padding: 0 18px;
  overflow-x: auto;
  scrollbar-width: none;
}

.csr-left {
  display: flex;
  align-items: center;
  gap: 10px;
  white-space: nowrap;
}

.csr-badge {
  font-size: 11px;
  font-weight: 700;
  color: #64748b;
  letter-spacing: 0.3px;
}

.csr-track {
  display: flex;
  align-items: center;
  gap: 2px;
}

.csr-node {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 8px;
  border-radius: 3px;
  border: none;
  background: transparent;
  cursor: pointer;
  color: #526071;
  font-size: 12px;
  font-weight: 500;
  transition: background-color 0.12s ease, color 0.12s ease;
}

.csr-node:hover {
  background: var(--rvs-accent-soft, #eaf7f4);
  color: var(--rvs-text-main, #182622);
}

.csr-node.current {
  background: var(--rvs-accent-soft, #eaf7f4);
  color: var(--rvs-accent, #0f5c4d);
  font-weight: 700;
}

.csn-num {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  border-radius: 2px;
  font-size: 10px;
  font-weight: 700;
  font-family: 'Consolas', monospace;
  background: #e5ebf1;
  color: #526071;
}

.csr-node.done .csn-num {
  background: #e2eeeb;
  color: #386b5e;
}

.csr-node.warn .csn-num {
  background: #f5ecdf;
  color: #9a6b28;
}

.csr-node.current .csn-num {
  background: var(--rvs-accent);
  color: #ffffff;
}

.csr-sep {
  color: #cbd5e1;
  font-size: 12px;
  padding: 0 1px;
}

.csr-right {
  display: flex;
  align-items: center;
  gap: 12px;
  white-space: nowrap;
}

.csr-live-summary {
  font-size: 11.2px;
  color: #64748b;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}

.csr-fold-btn {
  border: none;
  background: transparent;
  color: var(--rvs-accent);
  font-size: 11.2px;
  font-weight: 600;
  padding: 2px 4px;
  cursor: pointer;
}
.csr-fold-btn:hover {
  text-decoration: underline;
}

.cstep-action-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 6px 18px;
  background: #ffffff;
  border-top: 1px solid #eef2f7;
}

.cab-info {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 11.8px;
}

.cab-step-tag {
  font-family: 'Consolas', monospace;
  font-size: 10px;
  font-weight: 700;
  padding: 1px 5px;
  border-radius: 2px;
  background: #edf2f7;
  color: var(--rvs-accent);
}

.cab-title {
  color: #1e293b;
}

.cab-brief {
  color: #64748b;
}

.cab-btns {
  display: flex;
  align-items: center;
  gap: 6px;
}

.cab-act-pill,
.cab-nav-btn {
  border: 1px solid #d5dfe9;
  background: #ffffff;
  color: #334155;
  font-size: 11px;
  font-weight: 600;
  padding: 3px 9px;
  border-radius: 3px;
  cursor: pointer;
}
.cab-act-pill.primary {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}
.cab-nav-btn.next {
  background: #f0f5f9;
  border-color: var(--rvs-accent);
  color: var(--rvs-accent);
}
.cab-nav-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
</style>
