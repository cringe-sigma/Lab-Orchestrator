<script setup lang="ts">
import { computed } from 'vue'
import type {
  BoardCompatEnvSummary,
  BoardCompatSummary,
  CProgramLibraryItem,
} from '../api/client'
import { matchesCompatPreset, type CompatFilterPreset } from '../utils/programLibraryFilter'

const props = defineProps<{
  programs: CProgramLibraryItem[]
  boardId: number
  boardName: string
  llcKb: number
  boardEnv?: BoardCompatEnvSummary | null
  compatSummary?: BoardCompatSummary | null
  activePreset: CompatFilterPreset
  preflighting?: boolean
  compact?: boolean
}>()

const emit = defineEmits<{
  (e: 'update:activePreset', val: CompatFilterPreset): void
  (e: 'run-preflight'): void
  (e: 'select-matching', keys: string[], label: string): void
}>()

const countOf = (preset: CompatFilterPreset) =>
  props.programs.filter((p) => matchesCompatPreset(p, preset)).length

const totalCount = computed(() => props.programs.length)
const verifiedCount = computed(() => countOf('verified'))
const recommendedCount = computed(() => countOf('recommended'))
const cautionCount = computed(() => countOf('has_caution'))
const llcGoalCount = computed(() => countOf('goal_llc'))
const dramTlbGoalCount = computed(() => countOf('goal_dram_tlb'))
const bwGoalCount = computed(() => countOf('goal_bw'))

const verifiedPct = computed(() =>
  totalCount.value > 0 ? Math.round((verifiedCount.value / totalCount.value) * 100) : 0,
)

const envBadges = computed(() => {
  const e = props.boardEnv
  const bName = e?.board_name || props.boardName || '未选板卡'
  const os = e?.os_label || 'Linux · aarch64'
  const pageKb = Math.round((e?.page_size_b || 4096) / 1024)
  const aslr = e?.aslr_mode ?? 2
  const llc = e?.llc_kb || props.llcKb || 1024
  return {
    online: e?.status === 'online' || Boolean(props.boardId),
    bName,
    os,
    mmu: `${pageKb}KB页 · ASLR=${aslr}`,
    llc: `LLC ${llc}KiB`,
    ram: e?.mem_avail_mb ? `可用RAM ${e.mem_avail_mb}MB` : '',
  }
})

const activeMatchingKeys = computed(() =>
  props.programs.filter((p) => matchesCompatPreset(p, props.activePreset)).map((p) => p.key),
)

const presetGuideHint = computed(() => {
  const p = props.activePreset
  if (p === 'recommended') {
    return {
      tone: 'clean',
      label: '★ 本板首选推荐',
      tip: '已筛出零 malloc 缺页隐患、页内地址连续且工作集契合当前板卡 LLC 的稳健基准',
    }
  }
  if (p === 'verified') {
    return {
      tone: 'clean',
      label: '✓ 本板实测通过',
      tip: '仅展示在当前开发板与操作系统上真实编译并运行通过的受测程序',
    }
  }
  if (p === 'goal_llc') {
    return {
      tone: 'llc',
      label: '◈ LLC 缓存争用选型',
      tip: `工作集处于 0.5~1.5×C_LLC (${props.llcKb}KiB)，不受跨页页表噪音干扰，适合观测缓存行驱逐与脏写回`,
    }
  }
  if (p === 'goal_dram_tlb') {
    return {
      tone: 'caution',
      label: '◈ DRAM 行缓冲 / TLB 跨页选型',
      tip: '工作集跨越数百张 4KB 虚拟页：在 Linux ASLR=2 下物理帧离散 (VA≠PA)，测 TLB 直用，测固定物理 Bank 建议配 2MB HugePages',
    }
  }
  if (p === 'goal_bw') {
    return {
      tone: 'llc',
      label: '◈ 主存带宽饱和选型',
      tip: '工作集 ≥2×C_LLC 穿透末级缓存：独立移植裸 malloc 需先 memset 预触页（本平台运行器已自动预触页对齐）',
    }
  }
  if (p === 'has_caution') {
    return {
      tone: 'caution',
      label: '⚠ 适配风险排查视图',
      tip: '包含动态 malloc 懒分配、跨 4KB 页 VA≠PA 物理映射离散、物理基址硬编码或待校验外部路径的程序',
    }
  }
  return null
})

function choosePreset(val: CompatFilterPreset) {
  const next = props.activePreset === val ? '' : val
  emit('update:activePreset', next)
}

function quickPickActivePreset() {
  if (!activeMatchingKeys.value.length) return
  const title = presetGuideHint.value?.label || '推荐程序集'
  emit('select-matching', activeMatchingKeys.value, title)
}
</script>

<template>
  <div class="bcompat-guide" :class="{ compact }">
    <!-- 第 1 行：当前目标板卡 & OS/MMU 内存环境快照 + 实测覆盖进度条 + 一键本板适配预检 -->
    <div class="bcg-env-row">
      <div class="bcg-env-left">
        <span class="env-board-chip" :class="{ online: envBadges.online }">
          <i class="dot" />{{ envBadges.bName }}
        </span>
        <span class="env-meta-chip">{{ envBadges.os }}</span>
        <span class="env-meta-chip" title="操作系统虚拟页粒度与地址空间随机化 (影响跨页步长的物理页帧连续性)">
          MMU {{ envBadges.mmu }}
        </span>
        <span class="env-meta-chip">{{ envBadges.llc }}</span>
        <span v-if="envBadges.ram && !compact" class="env-meta-chip">{{ envBadges.ram }}</span>

        <div class="verif-progress" title="已在当前选定开发板上真实编译并试跑通过的程序比例">
          <span>本板已跑</span>
          <strong class="mono">{{ verifiedCount }}/{{ totalCount }}</strong>
          <i class="vp-bar"><b :style="{ width: `${verifiedPct}%` }" /></i>
        </div>
      </div>

      <button
        type="button"
        class="btn-preflight"
        :disabled="preflighting || !boardId"
        title="SSH 连接当前开发板探测页大小/ASLR/内存锁限制，并在 /dev/shm 带 SIGSEGV/SIGBUS 信号保护实编译试跑全部程序 (~1.5s)"
        @click="emit('run-preflight')"
      >
        {{ preflighting ? '实板编译预检中...' : '⚡ 一键本板适配预检' }}
      </button>
    </div>

    <!-- 第 2 行：引导式智能选型胶囊（帮用户按实验目标与适配可靠度快速选，而非盲看整表） -->
    <div class="bcg-pills-row">
      <span class="bcg-guide-lbl">帮我选：</span>
      <button
        type="button"
        class="gp-pill"
        :class="{ active: activePreset === '' }"
        @click="emit('update:activePreset', '')"
      >
        全部·按适配度排序 ({{ totalCount }})
      </button>
      <button
        type="button"
        class="gp-pill rec"
        :class="{ active: activePreset === 'recommended' }"
        @click="choosePreset('recommended')"
      >
        ★ 本板首选·零隐患 ({{ recommendedCount }})
      </button>
      <button
        type="button"
        class="gp-pill ver"
        :class="{ active: activePreset === 'verified' }"
        @click="choosePreset('verified')"
      >
        ✓ 本板已跑过 ({{ verifiedCount }})
      </button>
      <button
        type="button"
        class="gp-pill"
        :class="{ active: activePreset === 'goal_llc' }"
        @click="choosePreset('goal_llc')"
      >
        ◈ 测 LLC 缓存 ({{ llcGoalCount }})
      </button>
      <button
        type="button"
        class="gp-pill"
        :class="{ active: activePreset === 'goal_dram_tlb' }"
        @click="choosePreset('goal_dram_tlb')"
      >
        ◈ 测 DRAM/TLB 跨页 ({{ dramTlbGoalCount }})
      </button>
      <button
        v-if="!compact"
        type="button"
        class="gp-pill"
        :class="{ active: activePreset === 'goal_bw' }"
        @click="choosePreset('goal_bw')"
      >
        ◈ 测主存带宽 ({{ bwGoalCount }})
      </button>
      <button
        type="button"
        class="gp-pill warn"
        :class="{ active: activePreset === 'has_caution' }"
        @click="choosePreset('has_caution')"
      >
        ⚠ 留意 malloc/地址映射 ({{ cautionCount }})
      </button>

      <button
        v-if="activePreset && activeMatchingKeys.length > 0"
        type="button"
        class="gp-apply-btn"
        @click="quickPickActivePreset"
      >
        ✓ 一键勾选这 {{ activeMatchingKeys.length }} 款
      </button>
    </div>

    <!-- 单行紧凑场景适配提示（仅在点选具体选型胶囊时按需浮现 1 行） -->
    <div v-if="presetGuideHint" class="bcg-hint-strip" :class="presetGuideHint.tone">
      <strong>{{ presetGuideHint.label }}：</strong>
      <span>{{ presetGuideHint.tip }}</span>
    </div>
  </div>
</template>

<style scoped>
.bcompat-guide {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px 11px;
  margin-bottom: 8px;
  background: #f8fafc;
  border-top: 1px solid #e2e8f0;
  border-bottom: 1px solid #e2e8f0;
}

.bcompat-guide.compact {
  padding: 6px 8px;
  gap: 5px;
}

.bcg-env-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.bcg-env-left {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.env-board-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 999px;
  background: #e2e8f0;
  color: #334155;
  font-size: 11.5px;
  font-weight: 700;
}

.env-board-chip.online {
  background: #dff7ee;
  color: #0f766e;
}

.env-board-chip .dot {
  width: 6.5px;
  height: 6.5px;
  border-radius: 50%;
  background: #94a3b8;
}

.env-board-chip.online .dot {
  background: #0d9488;
}

.env-meta-chip {
  padding: 2px 7px;
  border-radius: 4px;
  background: #ffffff;
  border: 1px solid #dbe3ec;
  font-size: 11px;
  color: #475569;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.verif-progress {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 4px;
  background: #ffffff;
  border: 1px solid #dbe3ec;
  font-size: 11px;
  color: #334155;
}

.vp-bar {
  display: inline-block;
  width: 44px;
  height: 5px;
  border-radius: 3px;
  background: #e2e8f0;
  overflow: hidden;
}

.vp-bar b {
  display: block;
  height: 100%;
  background: #0d9488;
  transition: width 0.25s ease;
}

.btn-preflight {
  border: 1px solid #0d9488;
  background: #0d9488;
  color: #ffffff;
  font-size: 11.5px;
  font-weight: 600;
  padding: 4px 10px;
  border-radius: 5px;
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.12s;
}

.btn-preflight:hover:not(:disabled) {
  background: #0f766e;
}

.btn-preflight:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.bcg-pills-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
}

.bcg-guide-lbl {
  font-size: 11.5px;
  font-weight: 700;
  color: #334155;
  margin-right: 2px;
}

.gp-pill {
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #475569;
  font-size: 11px;
  padding: 2.5px 8px;
  border-radius: 999px;
  cursor: pointer;
  transition: all 0.12s ease;
}

.gp-pill:hover {
  border-color: #64748b;
  color: #0f172a;
}

.gp-pill.rec {
  border-color: #99f6e4;
  color: #0f766e;
  background: #f0fdfa;
}

.gp-pill.ver {
  border-color: #bae6fd;
  color: #0369a1;
  background: #f0f9ff;
}

.gp-pill.warn {
  border-color: #fde68a;
  color: #b45309;
  background: #fffbeb;
}

.gp-pill.active {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
  font-weight: 600;
}

.gp-apply-btn {
  margin-left: auto;
  border: 1px solid var(--rvs-accent);
  background: #eaf1f6;
  color: #1e3a5f;
  font-size: 11px;
  font-weight: 700;
  padding: 2.5px 9px;
  border-radius: 4px;
  cursor: pointer;
}

.gp-apply-btn:hover {
  background: #dce8f0;
}

.bcg-hint-strip {
  font-size: 11px;
  padding: 4px 8px;
  border-radius: 4px;
  line-height: 1.4;
}

.bcg-hint-strip.clean {
  background: #ecfdf5;
  color: #065f46;
}

.bcg-hint-strip.llc {
  background: #eff6ff;
  color: #1e40af;
}

.bcg-hint-strip.caution {
  background: #fffbeb;
  color: #92400e;
}

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
</style>
