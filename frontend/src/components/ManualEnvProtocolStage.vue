<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import type {
  BoardData,
  CoreInterfererSpec,
  VictimWorkloadSpec,
  CProgramLibraryItem,
} from '../api/client'
import { resolveProgramMeta } from '../utils/programLibraryFilter'

const props = defineProps<{
  activeStep: number
  frameworkProfile: string
  board: BoardData | null
  boardCores: number
  llcKb: number
  rounds: number
  collectPmu: boolean
  victim: VictimWorkloadSpec
  victimTitle: string
  interferers: CoreInterfererSpec[]
  cLibraryPrograms: CProgramLibraryItem[]
  probingBoard?: boolean
  launching?: boolean
}>()

const emit = defineEmits<{
  (e: 'select-step', step: number): void
  (e: 'apply-framework', fwKey: 'mucotest' | 'tim' | 'polyrhythm' | 'slow_steady' | 'real_corun'): void
  (e: 'jump-autotune', tuneMode: string): void
  (e: 'probe-board'): void
  (e: 'open-cli'): void
  (e: 'set-victim-core', coreId: number): void
  (e: 'toggle-core-enabled', coreId: number): void
  (e: 'set-core-source-mode', payload: { coreId: number; sourceMode: 'real' | 'synthetic' }): void
  (e: 'apply-role-template', tplKey: 'std_1v3i' | 'unsat_1v1i' | 'unsat_1v2i' | 'cpu2_victim' | 'swap_v_i'): void
  (e: 'pick-victim-real', progKey: string): void
  (e: 'pick-victim-synthetic', primKey: string): void
  (e: 'set-victim-opt', flag: string): void
  (e: 'inject-interferer-prim', payload: { primKey: string; scope: 'one' | 'all' }): void
  (e: 'inject-interferer-real', payload: { progKey: string; scope: 'one' | 'all' }): void
  (e: 'apply-hetero-triad'): void
  (e: 'apply-param-scale', payload: { param: 'ws' | 'stride' | 'duty' | 'mode'; value: number | string }): void
  (e: 'preview-full-c'): void
  (e: 'load-demo'): void
  (e: 'enqueue-batch'): void
  (e: 'launch-run'): void
}>()

const injectScope = ref<'one' | 'all'>('one')
const showAllCards = ref(false)

// Step 4 与 Step 5 内部层级菜单状态
const step4SourceTab = ref<'real' | 'synthetic'>('real')
const step5ChannelId = ref<string>('llc')

// 渐进披露状态：默认只展示名称；指向显示概括；点击 ▸ 或按 Alt+E 展开详情
const expandedDetails = ref<Record<string, boolean>>({})
const hoveredDetailKey = ref<string | null>(null)

function toggleItemDetail(key: string) {
  expandedDetails.value = {
    ...expandedDetails.value,
    [key]: !expandedDetails.value[key],
  }
}

function onKeydown(ev: KeyboardEvent) {
  const tag = (ev.target as HTMLElement | null)?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return
  if (ev.altKey && ev.code === 'KeyE') {
    if (hoveredDetailKey.value) {
      ev.preventDefault()
      toggleItemDetail(hoveredDetailKey.value)
    } else if (props.activeStep === 1) {
      ev.preventDefault()
      toggleItemDetail(`fw:${props.frameworkProfile}`)
    }
  }
}

onMounted(() => window.addEventListener('keydown', onKeydown))
onUnmounted(() => window.removeEventListener('keydown', onKeydown))

const victimCid = computed(() => Math.max(0, Number(props.victim.core_id ?? 0)))
const victimIsSynthetic = computed(() => props.victim.source_mode === 'synthetic')
const activeBgCores = computed(() =>
  props.interferers.filter((c) => c.enabled && c.core_id !== victimCid.value),
)

const halfLlc = computed(() => Math.max(64, Math.round(props.llcKb * 0.5)))
const twoLlc = computed(() => Math.max(256, Math.round(props.llcKb * 2)))
const fourLlc = computed(() => Math.max(512, Math.round(props.llcKb * 4)))

function isStepOpen(num: number): boolean {
  return showAllCards.value || props.activeStep === num
}

function handleHeaderToggle(num: number) {
  emit('select-step', num)
}

const PRIM_TILE_SHORT: Record<string, string> = {
  cache: '缓存写入',
  memory: '内存带宽',
  row_buffer: 'DRAM跨行',
  tlb: 'TLB跨页',
  ss_ptr_chase: '随机指针',
  bus_coherency: '原子锁争用',
  tim_duty_mixer: '占空比访存',
  asm_micro: '缓存行刷回',
  custom_c: '自定义程序',
}

const FRAMEWORKS = [
  {
    key: 'mucotest' as const,
    name: '多通道异构混合干扰',
    venue: '多通道防饱和组合',
    remark: '备注：参考 MuCoTest 跨通道异构防饱和测试思路',
    metric: 'ΔT = T_corun − O − T_solo',
    coresTag: '1 被测核 + 3 核不同资源干扰 (缓存 + DRAM跨行 + TLB)',
    tags: ['多通道组合干扰', '避免总线过早堵死', '6 轮全样本配对统计'],
    tuneMode: 'mucotest_suite',
  },
  {
    key: 'tim' as const,
    name: '单通道隔离与占空比测试',
    venue: '单资源解耦与占空比控制',
    remark: '备注：参考 TIM 单通道隔离与多通道耦合分析思路',
    metric: 'η = ΔT_comb / ΣΔT_single',
    coresTag: '单通道逐一测试 → 75% 占空比多核叠加',
    tags: ['单资源独立影响测试', '占空比控制带宽比例', '多通道叠加对比'],
    tuneMode: 'tim_channel_mixer',
  },
  {
    key: 'polyrhythm' as const,
    name: '全核同构满载极限压测',
    venue: '同构满载最坏耗时测试',
    remark: '备注：参考 PolyRhythm 多核同构峰值压力搜索思路',
    metric: 'IF_max = max(T_corun) / T_solo',
    coresTag: '1 被测核 + 3 核 100% 满载同构压力',
    tags: ['后台核满载施压', '观测实测最坏耗时上界', '100% 占空比'],
    tuneMode: 'polyrhythm_ga',
  },
  {
    key: 'slow_steady' as const,
    name: '随机指针与长尾延迟测试',
    venue: '反预取访存与分位数检验',
    remark: '备注：参考 Slow & Steady 反预取指针访存与分位数置信区间方法',
    metric: 'P95 减速比 · 95% 置信区间 ≤ 5%',
    coresTag: '随机链表指针访存 + 10 轮采样',
    tags: ['绕过硬件顺序预取', '检验 P95 尾延迟稳定性', '10 轮采样'],
    tuneMode: 'slow_steady_sa',
  },
  {
    key: 'real_corun' as const,
    name: '多核真实业务程序共跑',
    venue: '真实应用程序并发共运行',
    remark: '',
    metric: 'Slack = D_max − WCET',
    coresTag: '各核均运行真实 C 测试程序并发执行',
    tags: ['全核真实应用程序', '任意核可设为被测核', '评估真实共跑减速'],
    tuneMode: '',
  },
]

const readinessItems = computed(() => {
  const b = props.board
  const hw = (b?.hw_info || {}) as Record<string, any>
  const isOnline = b?.status === 'online' || b?.status === 'busy'
  const gov = String(hw.governor || 'ondemand')
  const freq = hw.freq_mhz ? `${hw.freq_mhz}MHz` : '自动'
  const temp = typeof hw.temp_c === 'number' ? hw.temp_c : null
  const load1 = hw.load_avg ? parseFloat(String(hw.load_avg).split(' ')[0]) : 0
  const shmMb = hw.shm_avail_mb || 512

  return [
    { id: 'ssh', k: '连接', v: b ? `${b.name} (${b.status})` : '未选板卡', state: isOnline ? 'ok' : 'warn' },
    { id: 'llc', k: '架构', v: `${props.boardCores}核 · LLC ${props.llcKb}K`, state: 'ok' },
    { id: 'gov', k: '调频', v: `${gov} · ${freq}`, state: gov === 'performance' ? 'ok' : 'info' },
    { id: 'tmp', k: '温度', v: temp !== null ? `${temp.toFixed(1)}°C` : '<65°C', state: temp !== null && temp >= 68 ? 'warn' : 'ok' },
    { id: 'ld', k: '负载', v: hw.load_avg ? `Load ${String(hw.load_avg).split(' ')[0]}` : '静默', state: load1 > 1.5 ? 'warn' : 'ok' },
    { id: 'mem', k: '内存盘', v: `/dev/shm ${shmMb}M`, state: 'ok' },
  ]
})

const allPhysicalCores = computed(() => {
  const n = Math.max(2, props.boardCores)
  const arr = []
  for (let cid = 0; cid < n; cid++) {
    const vcid = victimCid.value
    if (cid === vcid) {
      arr.push({
        coreId: cid,
        role: 'victim' as const,
        sourceMode: (props.victim.source_mode === 'synthetic' ? 'synthetic' : 'real') as 'real' | 'synthetic',
        shortLoad: props.victimTitle.slice(0, 16),
        hoverSummary: `★ 被测计时核 (CPU ${cid})\n当前负载: ${props.victimTitle} (${props.victim.working_set_kb}KiB)`,
      })
    } else {
      const ic = props.interferers.find((x) => x.core_id === cid)
      const en = Boolean(ic?.enabled)
      const sMode: 'real' | 'synthetic' =
        ic?.source_mode === 'real' || ic?.primitive === 'real_prog' || ic?.primitive === 'shell_cmd'
          ? 'real'
          : 'synthetic'
      const pr = ic?.primitive || 'cache'
      const wsk = ic?.working_set_kb || props.llcKb
      const shortLoad = !en
        ? '静默'
        : sMode === 'real'
          ? (ic?.real_prog_label || '真实程序').split(' ')[0]
          : PRIM_TILE_SHORT[pr] || pr
      arr.push({
        coreId: cid,
        role: (en ? 'interferer' : 'idle') as 'interferer' | 'idle',
        sourceMode: sMode,
        shortLoad,
        hoverSummary: !en
          ? `CPU ${cid}: 静默休眠（不产生共享存储争用）`
          : `CPU ${cid}: 并发干扰核 (${sMode === 'real' ? '真实程序' : '合成原语'})\n负载: ${shortLoad} · ${wsk}KiB / +${ic?.stride_bytes || 64}B`,
      })
    }
  }
  return arr
})

const topVerifiedPrograms = computed(() => {
  const list = [...props.cLibraryPrograms]
  list.sort((a, b) => {
    const av = a.compat?.run_status === 'verified' ? 1 : 0
    const bv = b.compat?.run_status === 'verified' ? 1 : 0
    if (av !== bv) return bv - av
    return Number(Boolean(b.is_favorite)) - Number(Boolean(a.is_favorite))
  })
  return list.slice(0, 10)
})

const SYNTHETIC_PROBES = [
  { key: 'ss_ptr_chase', name: '随机链表指针探针', target: '共享缓存缺失队列与访存延迟（抑制硬件预取）' },
  { key: 'cache', name: '共享缓存写入探针', target: '共享末级缓存组相联容量替换敏感度' },
  { key: 'tlb', name: 'TLB 跨页访问探针', target: 'TLB 页表缓存与硬件页表遍历延迟' },
  { key: 'row_buffer', name: 'DRAM 跨行延迟探针', target: 'DRAM 同存储体跨行激活与预充电延迟' },
  { key: 'memory', name: '主存连续带宽探针', target: '片上内存控制器读写队列吞吐' },
  { key: 'asm_micro', name: '缓存行强制刷回探针', target: 'ARM64 显式脏缓存行刷回主存延迟' },
]

const BOTTLENECK_CHANNELS = computed(() => [
  {
    id: 'llc',
    short: '共享末级缓存',
    hw: `共享末级缓存容量与脏行回写 (${props.llcKb}KiB)`,
    synthetics: [
      { key: 'cache', label: '共享缓存写入干扰', brief: `1×LLC (${props.llcKb}K) · 64B 步长连续写入` },
      { key: 'asm_micro', label: '缓存行强制刷回 (ARM64)', brief: '显式指令强制脏缓存行写回主存' },
    ],
    reals: [
      { key: 'builtin:disparity_sad', label: '双目视差滑窗计算', brief: '立体视觉窗口规约 · 高频共享缓存读写' },
      { key: 'builtin:stencil_conv2d', label: '二维图像卷积滤波', brief: '二维卷积模板 · 缓存行空间复用争用' },
    ],
  },
  {
    id: 'dram',
    short: 'DRAM 行缓冲',
    hw: 'DRAM 同存储体跨行冲突 (行预充电 + 重新激活)',
    synthetics: [
      { key: 'row_buffer', label: 'DRAM 跨行访问冲突', brief: `2×LLC (${twoLlc.value}K) · 8192B 跨行随机访存` },
      { key: 'ss_ptr_chase', label: '随机链表指针访存', brief: '随机单环指针依赖抑制预取，直击缺失延迟' },
    ],
    reals: [
      { key: 'builtin:bfs_csr_traverse', label: '稀疏图广度遍历', brief: '稀疏图间接指针遍历 · 非规则跨行访存' },
      { key: 'builtin:btree_cursor_scan', label: 'B树索引随机查找', brief: '多级索引树下探 · 随机行激活争用' },
    ],
  },
  {
    id: 'tlb',
    short: 'TLB 页表缓存',
    hw: 'TLB 页表缓存替换与硬件页表遍历',
    synthetics: [
      { key: 'tlb', label: 'TLB 跨页表访问', brief: '以 4KiB 步长跨越 512~1024 页持续触发页表遍历' },
    ],
    reals: [
      { key: 'builtin:hash_page_probe', label: '跨页哈希表随机探测', brief: '跨千页稀疏哈希探测 · 高频 TLB 缺失' },
      { key: 'builtin:wal_page_commit', label: '日志页批量内存拷贝', brief: '跨页日志批量拷贝 · 页表与脏页混合压力' },
    ],
  },
  {
    id: 'mc',
    short: '主存带宽队列',
    hw: '片上内存控制器读写队列',
    synthetics: [
      { key: 'memory', label: '主存连续带宽干扰', brief: `≥2×LLC (${twoLlc.value}K) 连续顺序读写流` },
      { key: 'tim_duty_mixer', label: '占空比可调混合访存', brief: '50%~100% 占空比可调带宽占用' },
    ],
    reals: [
      { key: 'builtin:packet_dma_stream', label: '传感器连续数据流合成', brief: '大工作集连续流合成 · 持续内存带宽压力' },
      { key: 'builtin:kalman_gemm', label: '状态估计矩阵乘法', brief: '密集矩阵乘累加 · 缓存与总线带宽占用' },
    ],
  },
  {
    id: 'coh',
    short: '一致性互连总线',
    hw: '多核缓存一致性监听与互连总线',
    synthetics: [
      { key: 'bus_coherency', label: '多核原子锁总线争用', brief: '跨核共享缓存行高频原子读改写失效广播' },
    ],
    reals: [
      { key: 'builtin:lz_ring_compress', label: '环形缓冲滑动压缩', brief: '环形滑动窗口压缩 · 频繁缓存行读写迁移' },
    ],
  },
])

const currentStep5Channel = computed(
  () => BOTTLENECK_CHANNELS.value.find((c) => c.id === step5ChannelId.value) || BOTTLENECK_CHANNELS.value[0],
)

const activeWsSummary = computed(() => (activeBgCores.value.length ? activeBgCores.value[0].working_set_kb : 0))
const activeStrideSummary = computed(() => (activeBgCores.value.length ? activeBgCores.value[0].stride_bytes : 64))
const activeDutySummary = computed(() => (activeBgCores.value.length ? activeBgCores.value[0].duty_pct ?? 100 : 100))
const activeModeSummary = computed(() => (activeBgCores.value.length ? activeBgCores.value[0].access_mode : 'write'))

// 各折叠步骤的一句话状态摘要
const stepSummaries = computed<Record<number, string>>(() => {
  const fw = FRAMEWORKS.find((f) => f.key === props.frameworkProfile)
  const bgSummary =
    activeBgCores.value.length === 0
      ? '无后台干扰 (独立基线)'
      : `${activeBgCores.value.length} 核激活 (${activeBgCores.value
          .map((c) =>
            c.source_mode === 'real'
              ? (c.real_prog_label || '真实程序').split(' ')[0]
              : PRIM_TILE_SHORT[c.primitive] || c.primitive,
          )
          .join(' + ')})`
  return {
    1: fw ? fw.name : props.frameworkProfile,
    2: props.board ? `${props.board.name} · ${props.boardCores}核 · LLC ${props.llcKb}KiB` : '待选择开发板',
    3: `★CPU ${victimCid.value} 被测 · ${activeBgCores.value.length} 核并发干扰`,
    4: `${props.victimTitle} (${props.victim.working_set_kb}K · ${props.victim.compile_flags || '-O2'})`,
    5: bgSummary,
    6: activeBgCores.value.length
      ? `${activeWsSummary.value}K / +${activeStrideSummary.value}B / ${activeModeSummary.value.toUpperCase()} / ${activeDutySummary.value}%`
      : '无激活干扰核',
    7: `${props.rounds} 轮三相同步配对${props.collectPmu ? ' + PMU 采集' : ''}`,
  }
})
</script>

<template>
  <div class="mdw-stage">
    <div class="mdw-top-hint">
      <span>按步聚焦模式：仅展开当前配置步骤，其余步骤自动折叠为单行摘要（指向选项看概括 · 点 <code>▸</code> 或按 <kbd>Alt+E</kbd> 展开详情）</span>
      <button type="button" class="mns-mode-btn" @click="showAllCards = !showAllCards">
        {{ showAllCards ? '恢复按步自动收起' : '同时展开全部步骤' }}
      </button>
    </div>

    <!-- ==================== STEP 1: 测试框架范式 ==================== -->
    <section class="step-acc" :class="{ open: isStepOpen(1) }">
      <header class="sa-header" @click="handleHeaderToggle(1)">
        <span class="sa-num">1</span>
        <strong class="sa-title">测试方法选择</strong>
        <span class="sa-summary">{{ stepSummaries[1] }}</span>
        <span class="sa-chev">{{ isStepOpen(1) ? '▾' : '▸' }}</span>
      </header>

      <div v-if="isStepOpen(1)" class="sa-body">
        <div class="clean-pick-list">
          <div
            v-for="fw in FRAMEWORKS"
            :key="fw.key"
            class="cp-item"
            :class="{ active: frameworkProfile === fw.key, expanded: !!expandedDetails[`fw:${fw.key}`] }"
            @mouseenter="hoveredDetailKey = `fw:${fw.key}`"
            @mouseleave="hoveredDetailKey = hoveredDetailKey === `fw:${fw.key}` ? null : hoveredDetailKey"
          >
            <div
              class="cp-row"
              :data-hover-tip="
                expandedDetails[`fw:${fw.key}`]
                  ? undefined
                  : `${fw.venue} · ${fw.coresTag}\n${fw.tags.join(' · ')}\n点击即选用 · 点 ▸ 或按 Alt+E 展开公式与调参`
              "
              @click="emit('apply-framework', fw.key)"
            >
              <span class="cp-radio" :class="{ checked: frameworkProfile === fw.key }"></span>
              <span class="cp-name">{{ fw.name }}</span>
              <button
                type="button"
                class="cp-exp-btn"
                title="展开详情 (Alt+E)"
                @click.stop="toggleItemDetail(`fw:${fw.key}`)"
              >
                {{ expandedDetails[`fw:${fw.key}`] ? '▾' : '▸' }}
              </button>
            </div>

            <div v-if="expandedDetails[`fw:${fw.key}`]" class="cp-detail">
              <div class="cpd-line">
                <span>{{ fw.venue }} · {{ fw.coresTag }}</span>
                <code>{{ fw.metric }}</code>
              </div>
              <div class="cpd-line">
                <span>{{ fw.tags.join(' · ') }}</span>
                <button
                  v-if="fw.tuneMode"
                  type="button"
                  class="mc-link"
                  @click.stop="emit('jump-autotune', fw.tuneMode)"
                >
                  进入对应最坏干扰搜索 →
                </button>
              </div>
              <div v-if="fw.remark" style="font-size: 11px; color: #64748b; margin-top: 2px">
                {{ fw.remark }}
              </div>
            </div>
          </div>
        </div>

        <div class="sa-foot">
          <button type="button" class="mc-btn next" @click="emit('select-step', 2)">
            下一步：板卡状态与缓存容量 →
          </button>
        </div>
      </div>
    </section>

    <!-- ==================== STEP 2: 开发板环境与物理标尺 ==================== -->
    <section class="step-acc" :class="{ open: isStepOpen(2) }">
      <header class="sa-header" @click="handleHeaderToggle(2)">
        <span class="sa-num">2</span>
        <strong class="sa-title">板卡状态与缓存容量</strong>
        <span class="sa-summary">{{ stepSummaries[2] }}</span>
        <span class="sa-chev">{{ isStepOpen(2) ? '▾' : '▸' }}</span>
      </header>

      <div v-if="isStepOpen(2)" class="sa-body">
        <div class="rd-strip">
          <div v-for="it in readinessItems" :key="it.id" class="rds-chip" :class="it.state">
            <span>{{ it.k }}</span>
            <strong class="mono">{{ it.v }}</strong>
          </div>
        </div>

        <svg viewBox="0 0 860 82" class="hw-ruler-svg">
          <line x1="36" y1="38" x2="824" y2="38" stroke="#cfd8d5" stroke-width="2" />
          <rect x="36" y="35" width="260" height="6" rx="2" fill="#a8ccc3" />
          <rect x="296" y="35" width="250" height="6" rx="2" fill="#14846e" />
          <rect x="546" y="35" width="278" height="6" rx="2" fill="#c25e00" />
          <g
            v-for="mk in [
              { x: 46, top: '64 B', bot: '缓存行' },
              { x: 175, top: '4096 B', bot: '4K 页 (TLB)' },
              { x: 300, top: '32~64 K', bot: '私有 L1D' },
              { x: 425, top: `${halfLlc} K`, bot: '0.5×LLC 驻留' },
              { x: 548, top: `★ ${llcKb} K`, bot: '1×LLC 替换临界' },
              { x: 688, top: `★ ${twoLlc} K`, bot: '2×LLC 穿透DRAM' },
              { x: 812, top: `≥ ${fourLlc} K`, bot: '易饱和区' },
            ]"
            :key="mk.x"
            :transform="`translate(${mk.x}, 0)`"
          >
            <circle cx="0" cy="38" r="5" fill="#162925" stroke="#ffffff" stroke-width="1.5" />
            <text x="0" y="21" text-anchor="middle" class="hrs-top">{{ mk.top }}</text>
            <text x="0" y="62" text-anchor="middle" class="hrs-bot">{{ mk.bot }}</text>
          </g>
        </svg>

        <div class="sa-foot">
          <button type="button" class="mc-btn" :disabled="!board || probingBoard" @click="emit('probe-board')">
            {{ probingBoard ? '探测中...' : '↻ 刷新板卡遥测' }}
          </button>
          <button type="button" class="mc-btn" @click="emit('open-cli')">板端命令行</button>
          <button type="button" class="mc-btn next" @click="emit('select-step', 3)">
            下一步：逐核角色分配 →
          </button>
        </div>
      </div>
    </section>

    <!-- ==================== STEP 3: 逐核角色分配 ==================== -->
    <section class="step-acc" :class="{ open: isStepOpen(3) }">
      <header class="sa-header" @click="handleHeaderToggle(3)">
        <span class="sa-num">3</span>
        <strong class="sa-title">各核角色分配</strong>
        <span class="sa-summary">{{ stepSummaries[3] }}</span>
        <span class="sa-chev">{{ isStepOpen(3) ? '▾' : '▸' }}</span>
      </header>

      <div v-if="isStepOpen(3)" class="sa-body">
        <div class="role-tpl-bar">
          <span class="rtb-lbl">快捷拓扑：</span>
          <button type="button" class="mc-pill" @click="emit('apply-role-template', 'std_1v3i')">1被测 + 3干扰</button>
          <button type="button" class="mc-pill" @click="emit('apply-role-template', 'unsat_1v1i')">1 + 1 单通道隔离</button>
          <button type="button" class="mc-pill" @click="emit('apply-role-template', 'unsat_1v2i')">1 + 2 双核未饱和</button>
          <button type="button" class="mc-pill" @click="emit('apply-role-template', 'swap_v_i')">⇄ 角色互换</button>
        </div>

        <div class="core-compact-grid">
          <div
            v-for="c in allPhysicalCores"
            :key="c.coreId"
            class="cc-tile"
            :class="c.role"
            :data-hover-tip="c.hoverSummary"
          >
            <div class="cct-head">
              <strong>CPU {{ c.coreId }}</strong>
              <span class="cct-load">{{ c.shortLoad }}</span>
            </div>
            <div class="cmt-seg">
              <button
                type="button"
                :class="{ active: c.role === 'victim' }"
                @click="emit('set-victim-core', c.coreId)"
              >
                ★ 被测
              </button>
              <button
                type="button"
                :class="{ active: c.role === 'interferer' }"
                :disabled="c.role === 'victim'"
                @click="c.role === 'idle' && emit('toggle-core-enabled', c.coreId)"
              >
                干扰
              </button>
              <button
                type="button"
                :class="{ active: c.role === 'idle' }"
                :disabled="c.role === 'victim'"
                @click="c.role === 'interferer' && emit('toggle-core-enabled', c.coreId)"
              >
                静默
              </button>
            </div>
            <div v-if="c.role !== 'idle'" class="cmt-seg sub">
              <button
                type="button"
                :class="{ active: c.sourceMode === 'real' }"
                @click="emit('set-core-source-mode', { coreId: c.coreId, sourceMode: 'real' })"
              >
                真实程序
              </button>
              <button
                type="button"
                :class="{ active: c.sourceMode === 'synthetic' }"
                @click="emit('set-core-source-mode', { coreId: c.coreId, sourceMode: 'synthetic' })"
              >
                合成原语
              </button>
            </div>
          </div>
        </div>

        <div class="sa-foot">
          <button type="button" class="mc-btn next" @click="emit('select-step', 4)">
            下一步：选择被测程序 →
          </button>
        </div>
      </div>
    </section>

    <!-- ==================== STEP 4: 被测负载选型（仅展示程序名，悬停看概括，▸ / Alt+E 展开详情） ==================== -->
    <section class="step-acc" :class="{ open: isStepOpen(4) }">
      <header class="sa-header" @click="handleHeaderToggle(4)">
        <span class="sa-num">4</span>
        <strong class="sa-title">被测核 (★CPU {{ victimCid }}) 程序选择</strong>
        <span class="sa-summary">{{ stepSummaries[4] }}</span>
        <span class="sa-chev">{{ isStepOpen(4) ? '▾' : '▸' }}</span>
      </header>

      <div v-if="isStepOpen(4)" class="sa-body">
        <div class="sub-menu-bar">
          <div class="smb-tabs">
            <button
              type="button"
              :class="{ active: step4SourceTab === 'real' }"
              @click="step4SourceTab = 'real'"
            >
              真实基准程序 ({{ topVerifiedPrograms.length }})
            </button>
            <button
              type="button"
              :class="{ active: step4SourceTab === 'synthetic' }"
              @click="step4SourceTab = 'synthetic'"
            >
              合成微基准探针 ({{ SYNTHETIC_PROBES.length }})
            </button>
          </div>

          <div class="smb-opt">
            <span>编译等级:</span>
            <button
              v-for="flg in ['-O0', '-O2', '-O3']"
              :key="flg"
              type="button"
              class="mc-pill mono"
              :class="{ active: (victim.compile_flags || '-O2') === flg }"
              @click="emit('set-victim-opt', flg)"
            >
              {{ flg }}
            </button>
          </div>
        </div>

        <!-- A: 真实基准（默认仅程序名） -->
        <div v-if="step4SourceTab === 'real'" class="clean-pick-grid">
          <div
            v-for="lp in topVerifiedPrograms"
            :key="lp.key"
            class="cp-item"
            :class="{
              active: !victimIsSynthetic && victim.prog_key === lp.key,
              expanded: !!expandedDetails[`vp:${lp.key}`],
            }"
            @mouseenter="hoveredDetailKey = `vp:${lp.key}`"
            @mouseleave="hoveredDetailKey = hoveredDetailKey === `vp:${lp.key}` ? null : hoveredDetailKey"
          >
            <div
              class="cp-row"
              :data-hover-tip="
                expandedDetails[`vp:${lp.key}`]
                  ? undefined
                  : `${lp.name}\n工作集 ${lp.working_set_kb}KiB · 敏感资源: ${resolveProgramMeta(lp).sharedResources.join(' / ') || 'LLC'}${lp.compat?.run_status === 'verified' ? ' · 本板已验证' : ''}\n点击选用 · 点 ▸ 或按 Alt+E 展开详情`
              "
              @click="emit('pick-victim-real', lp.key)"
            >
              <span class="cp-radio" :class="{ checked: !victimIsSynthetic && victim.prog_key === lp.key }"></span>
              <span class="cp-name">{{ lp.name.split(' ')[0] }}</span>
              <button
                type="button"
                class="cp-exp-btn"
                title="展开程序详情 (Alt+E)"
                @click.stop="toggleItemDetail(`vp:${lp.key}`)"
              >
                {{ expandedDetails[`vp:${lp.key}`] ? '▾' : '▸' }}
              </button>
            </div>
            <div v-if="expandedDetails[`vp:${lp.key}`]" class="cp-detail">
              <div>{{ lp.description || lp.name }}</div>
              <div class="cpd-line">
                <span>工作集 {{ lp.working_set_kb }}KiB · 默认 {{ lp.default_iters }} 次迭代</span>
                <span>{{ resolveProgramMeta(lp).sharedResources.join(' · ') }}</span>
              </div>
            </div>
          </div>
        </div>

        <!-- B: 合成探针（默认仅探针名） -->
        <div v-else class="clean-pick-grid">
          <div
            v-for="pb in SYNTHETIC_PROBES"
            :key="pb.key"
            class="cp-item"
            :class="{
              active: victimIsSynthetic && victim.kind === pb.key,
              expanded: !!expandedDetails[`vs:${pb.key}`],
            }"
            @mouseenter="hoveredDetailKey = `vs:${pb.key}`"
            @mouseleave="hoveredDetailKey = hoveredDetailKey === `vs:${pb.key}` ? null : hoveredDetailKey"
          >
            <div
              class="cp-row"
              :data-hover-tip="`${pb.name}\n探测目标: ${pb.target}\n点击选用 · 点 ▸ 或按 Alt+E 展开`"
              @click="emit('pick-victim-synthetic', pb.key)"
            >
              <span class="cp-radio" :class="{ checked: victimIsSynthetic && victim.kind === pb.key }"></span>
              <span class="cp-name">{{ pb.name.split(' (')[0] }}</span>
              <button
                type="button"
                class="cp-exp-btn"
                @click.stop="toggleItemDetail(`vs:${pb.key}`)"
              >
                {{ expandedDetails[`vs:${pb.key}`] ? '▾' : '▸' }}
              </button>
            </div>
            <div v-if="expandedDetails[`vs:${pb.key}`]" class="cp-detail">
              <div>目标共享资源：{{ pb.target }}</div>
            </div>
          </div>
        </div>

        <div class="sa-foot">
          <button type="button" class="mc-btn next" @click="emit('select-step', 5)">
            下一步：选择后台干扰源 →
          </button>
        </div>
      </div>
    </section>

    <!-- ==================== STEP 5: 后台干扰选配（左通道层级菜单 + 右纯名称列表） ==================== -->
    <section class="step-acc" :class="{ open: isStepOpen(5) }">
      <header class="sa-header" @click="handleHeaderToggle(5)">
        <span class="sa-num">5</span>
        <strong class="sa-title">干扰核程序选择</strong>
        <span class="sa-summary">{{ stepSummaries[5] }}</span>
        <span class="sa-chev">{{ isStepOpen(5) ? '▾' : '▸' }}</span>
      </header>

      <div v-if="isStepOpen(5)" class="sa-body">
        <div class="sub-menu-bar">
          <div class="scope-switch">
            <span>注入范围：</span>
            <button type="button" :class="{ active: injectScope === 'one' }" @click="injectScope = 'one'">追加单核</button>
            <button type="button" :class="{ active: injectScope === 'all' }" @click="injectScope = 'all'">铺满干扰核</button>
          </div>
          <button type="button" class="mc-pill primary" @click="emit('apply-hetero-triad')">
            一键套用三核异构 (缓存+跨行+TLB)
          </button>
        </div>

        <div class="step5-hier-layout">
          <aside class="s5-ch-menu">
            <div class="s5-menu-ttl">按目标共享通道分级</div>
            <button
              v-for="ch in BOTTLENECK_CHANNELS"
              :key="ch.id"
              type="button"
              class="s5-ch-btn"
              :class="{ active: step5ChannelId === ch.id }"
              :title="ch.hw"
              @click="step5ChannelId = ch.id"
            >
              <span>{{ ch.short }}</span>
              <span>›</span>
            </button>
          </aside>

          <div class="s5-candidates">
            <div class="s5-cand-hd">{{ currentStep5Channel.hw }}</div>
            <div class="clean-pick-grid">
              <div
                v-for="sy in currentStep5Channel.synthetics"
                :key="sy.key"
                class="cp-item"
                :class="{ expanded: !!expandedDetails[`is:${sy.key}`] }"
                @mouseenter="hoveredDetailKey = `is:${sy.key}`"
                @mouseleave="hoveredDetailKey = hoveredDetailKey === `is:${sy.key}` ? null : hoveredDetailKey"
              >
                <div
                  class="cp-row"
                  :data-hover-tip="`合成干扰原语 · ${currentStep5Channel.short}\n${sy.brief}\n点击注入 · 点 ▸ 或按 Alt+E 展开详情`"
                  @click="emit('inject-interferer-prim', { primKey: sy.key, scope: injectScope })"
                >
                  <span class="cp-dot syn"></span>
                  <span class="cp-name">{{ sy.label }}</span>
                  <button
                    type="button"
                    class="cp-exp-btn"
                    @click.stop="toggleItemDetail(`is:${sy.key}`)"
                  >
                    {{ expandedDetails[`is:${sy.key}`] ? '▾' : '▸' }}
                  </button>
                </div>
                <div v-if="expandedDetails[`is:${sy.key}`]" class="cp-detail">
                  <div>合成访存原语：{{ sy.brief }}</div>
                </div>
              </div>

              <div
                v-for="rl in currentStep5Channel.reals"
                :key="rl.key"
                class="cp-item"
                :class="{ expanded: !!expandedDetails[`ir:${rl.key}`] }"
                @mouseenter="hoveredDetailKey = `ir:${rl.key}`"
                @mouseleave="hoveredDetailKey = hoveredDetailKey === `ir:${rl.key}` ? null : hoveredDetailKey"
              >
                <div
                  class="cp-row"
                  :data-hover-tip="`真实并发程序 · ${currentStep5Channel.short}\n${rl.brief}\n点击注入 · 点 ▸ 或按 Alt+E 展开详情`"
                  @click="emit('inject-interferer-real', { progKey: rl.key, scope: injectScope })"
                >
                  <span class="cp-dot real"></span>
                  <span class="cp-name">{{ rl.label }}</span>
                  <button
                    type="button"
                    class="cp-exp-btn"
                    @click.stop="toggleItemDetail(`ir:${rl.key}`)"
                  >
                    {{ expandedDetails[`ir:${rl.key}`] ? '▾' : '▸' }}
                  </button>
                </div>
                <div v-if="expandedDetails[`ir:${rl.key}`]" class="cp-detail">
                  <div>真实基准共跑：{{ rl.brief }}</div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div class="sa-foot">
          <button type="button" class="mc-btn next" @click="emit('select-step', 6)">
            下一步：参数区间标尺 →
          </button>
        </div>
      </div>
    </section>

    <!-- ==================== STEP 6: 参数区间标尺 ==================== -->
    <section class="step-acc" :class="{ open: isStepOpen(6) }">
      <header class="sa-header" @click="handleHeaderToggle(6)">
        <span class="sa-num">6</span>
        <strong class="sa-title">干扰强度与访存参数</strong>
        <span class="sa-summary">{{ stepSummaries[6] }}</span>
        <span class="sa-chev">{{ isStepOpen(6) ? '▾' : '▸' }}</span>
      </header>

      <div v-if="isStepOpen(6)" class="sa-body">
        <div class="param-rulers">
          <div class="pr-row">
            <span class="pr-lbl">工作集</span>
            <div class="pr-pills">
              <button
                type="button"
                class="mc-pill"
                :class="{ active: activeWsSummary > 0 && activeWsSummary <= halfLlc }"
                data-hover-tip="驻留 LLC 缓存内，制造轻度组冲突而不穿透 DRAM"
                @click="emit('apply-param-scale', { param: 'ws', value: halfLlc })"
              >
                0.5×LLC ({{ halfLlc }}K)
              </button>
              <button
                type="button"
                class="mc-pill"
                :class="{ active: activeWsSummary > halfLlc && activeWsSummary <= llcKb }"
                data-hover-tip="★ 推荐甜点：恰好铺满共享末级缓存触发持续替换"
                @click="emit('apply-param-scale', { param: 'ws', value: llcKb })"
              >
                ★ 1×LLC ({{ llcKb }}K)
              </button>
              <button
                type="button"
                class="mc-pill"
                :class="{ active: activeWsSummary > llcKb && activeWsSummary <= twoLlc }"
                data-hover-tip="★ 推荐甜点：穿透 LLC 直击 DRAM 内存控制器与行缓冲"
                @click="emit('apply-param-scale', { param: 'ws', value: twoLlc })"
              >
                ★ 2×LLC ({{ twoLlc }}K)
              </button>
              <button
                type="button"
                class="mc-pill"
                :class="{ active: activeWsSummary > twoLlc }"
                data-hover-tip="超大工作集：多核同时开启时易触发总线饱和掩蔽"
                @click="emit('apply-param-scale', { param: 'ws', value: fourLlc })"
              >
                4×LLC ({{ fourLlc }}K)
              </button>
            </div>
          </div>

          <div class="pr-row">
            <span class="pr-lbl">访问步长</span>
            <div class="pr-pills">
              <button
                v-for="st in [
                  { v: 64, t: '★ 64 B (缓存行)', tip: '逐缓存行突发访存，最大化缓存与带宽吞吐压力' },
                  { v: 256, t: '256 B (跨预取)', tip: '跨相邻缓存行预取窗口' },
                  { v: 4096, t: '★ 4096 B (跨页TLB)', tip: '每次访存跨 4KB 页面，高频触发 dTLB 缺失' },
                  { v: 8192, t: '★ 8192 B (跨DRAM行)', tip: '跨 DRAM Row 边界触发 Precharge/Activate 冲突' },
                ]"
                :key="st.v"
                type="button"
                class="mc-pill"
                :class="{ active: st.v === 8192 ? activeStrideSummary >= 8192 : activeStrideSummary === st.v }"
                :data-hover-tip="st.tip"
                @click="emit('apply-param-scale', { param: 'stride', value: st.v })"
              >
                {{ st.t }}
              </button>
            </div>
          </div>

          <div class="pr-row">
            <span class="pr-lbl">占空比/读写</span>
            <div class="pr-pills">
              <button
                v-for="dt in [50, 75, 100]"
                :key="dt"
                type="button"
                class="mc-pill"
                :class="{ active: activeDutySummary === dt }"
                @click="emit('apply-param-scale', { param: 'duty', value: dt })"
              >
                {{ dt }}%
              </button>
              <span class="pr-sep">|</span>
              <button
                v-for="md in [
                  { v: 'write', t: 'WRITE' },
                  { v: 'read_write', t: 'R/W' },
                  { v: 'random', t: 'RANDOM' },
                  { v: 'read', t: 'READ' },
                ]"
                :key="md.v"
                type="button"
                class="mc-pill mono"
                :class="{ active: activeModeSummary === md.v }"
                @click="emit('apply-param-scale', { param: 'mode', value: md.v })"
              >
                {{ md.t }}
              </button>
            </div>
          </div>
        </div>

        <div class="sa-foot">
          <button type="button" class="mc-btn next" @click="emit('select-step', 7)">
            下一步：确认并下发实测 →
          </button>
        </div>
      </div>
    </section>

    <!-- ==================== STEP 7: 配对协议与一键实测 ==================== -->
    <section class="step-acc" :class="{ open: isStepOpen(7) }">
      <header class="sa-header" @click="handleHeaderToggle(7)">
        <span class="sa-num">7</span>
        <strong class="sa-title">采样轮次与开始测试</strong>
        <span class="sa-summary">{{ stepSummaries[7] }}</span>
        <span class="sa-chev">{{ isStepOpen(7) ? '▾' : '▸' }}</span>
      </header>

      <div v-if="isStepOpen(7)" class="sa-body">
        <div class="step7-ready-box">
          <div class="s7-summary-rows">
            <div><span>目标开发板：</span><strong>{{ stepSummaries[2] }}</strong></div>
            <div><span>受测核心负载：</span><strong>★CPU {{ victimCid }} · {{ stepSummaries[4] }}</strong></div>
            <div><span>并发干扰配置：</span><strong>{{ stepSummaries[5] }}</strong></div>
            <div><span>采样协议：</span><strong>三相同步屏障配对（Solo → 空转扣除开销 O → 多核并发 Co-Run）· {{ rounds }} 轮</strong></div>
          </div>

          <div class="s7-cta-row">
            <button type="button" class="mc-btn" @click="emit('preview-full-c')">检视生成 C11 源码</button>
            <button type="button" class="mc-btn" @click="emit('enqueue-batch')">+ 加入批量测试队列</button>
            <button type="button" class="mc-btn" @click="emit('load-demo')">查看参考样本</button>
            <button
              type="button"
              class="mc-btn primary lg"
              :disabled="launching || !board"
              @click="emit('launch-run')"
            >
              {{ launching ? '正在开发板执行测试...' : `▶ 开始测试 (${rounds}轮)` }}
            </button>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.mdw-stage {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 12px 16px 24px 16px;
}

.mdw-top-hint {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 11.5px;
  color: var(--rvs-text-muted);
  padding: 2px 2px 4px 2px;
}
.mdw-top-hint kbd,
.mdw-top-hint code {
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  padding: 0 5px;
  border-radius: 3px;
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border-strong);
  color: var(--rvs-accent);
}
.mns-mode-btn {
  border: 1px solid var(--rvs-border-strong);
  background: var(--rvs-bg-panel);
  color: var(--rvs-text-main);
  font-size: 11px;
  font-weight: 600;
  padding: 2px 9px;
  border-radius: 4px;
  cursor: pointer;
}
.mns-mode-btn:hover {
  border-color: var(--rvs-accent);
  color: var(--rvs-accent);
}

/* 垂直手风琴步骤卡：未展开步骤仅占 36px 单行摘要 */
.step-acc {
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border);
  border-radius: var(--rvs-radius, 5px);
  transition: border-color 0.12s;
}
.step-acc.open {
  border-color: var(--rvs-accent);
  box-shadow: var(--rvs-card-shadow, none);
}

.sa-header {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 38px;
  padding: 6px 13px;
  cursor: pointer;
  user-select: none;
}
.step-acc.open .sa-header {
  background: var(--rvs-accent-soft);
  border-bottom: 1px solid var(--rvs-border);
}
.sa-header:hover {
  background: var(--rvs-bg-sub);
}
.step-acc.open .sa-header:hover {
  background: var(--rvs-accent-soft);
}

.sa-num {
  width: 20px;
  height: 20px;
  border-radius: 4px;
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border-strong);
  color: var(--rvs-text-muted);
  font-family: 'Consolas', monospace;
  font-size: 11.5px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.step-acc.open .sa-num {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}

.sa-title {
  font-size: 13.2px;
  color: var(--rvs-text-main);
  white-space: nowrap;
}
.step-acc.open .sa-title {
  color: var(--rvs-accent);
}

.sa-summary {
  margin-left: auto;
  font-size: 12px;
  color: var(--rvs-text-muted);
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 55%;
}

.sa-chev {
  font-size: 12px;
  color: var(--rvs-text-muted);
  flex-shrink: 0;
}

.sa-body {
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.sa-foot {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 8px;
  padding-top: 6px;
  border-top: 1px dashed var(--rvs-border);
}

/* 纯名称选择列表/网格（默认仅名称 + ▸ 展开键） */
.clean-pick-list {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.clean-pick-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(230px, 1fr));
  gap: 6px;
  align-items: start;
}

.cp-item {
  border: 1px solid var(--rvs-border);
  border-radius: 4px;
  background: var(--rvs-bg-panel);
}
.cp-item:hover {
  border-color: var(--rvs-accent-bright);
}
.cp-item.active {
  border-color: var(--rvs-accent);
  background: var(--rvs-accent-soft);
}
.cp-item.expanded {
  grid-column: 1 / -1;
}

.cp-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  cursor: pointer;
}
.cp-radio {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  border: 1.5px solid var(--rvs-border-strong);
  flex-shrink: 0;
  position: relative;
}
.cp-radio.checked {
  border-color: var(--rvs-accent);
  background: var(--rvs-accent);
  box-shadow: inset 0 0 0 2.5px #ffffff;
}
.cp-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--rvs-accent);
  flex-shrink: 0;
}
.cp-dot.syn {
  background: var(--rvs-contention);
}
.cp-name {
  flex: 1;
  font-size: 12.8px;
  font-weight: 600;
  color: var(--rvs-text-main);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.cp-exp-btn {
  border: none;
  background: transparent;
  color: var(--rvs-text-muted);
  font-size: 11.5px;
  padding: 2px 6px;
  border-radius: 3px;
  cursor: pointer;
}
.cp-exp-btn:hover {
  background: var(--rvs-bg-sub);
  color: var(--rvs-accent);
}

.cp-detail {
  border-top: 1px dashed var(--rvs-border);
  background: var(--rvs-bg-sub);
  padding: 8px 11px;
  font-size: 11.8px;
  color: var(--rvs-text-muted);
  display: flex;
  flex-direction: column;
  gap: 5px;
  line-height: 1.45;
}
.cpd-line {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.cpd-line code {
  font-family: 'Consolas', monospace;
  color: var(--rvs-accent);
  background: var(--rvs-bg-panel);
  padding: 1px 6px;
  border-radius: 3px;
  border: 1px solid var(--rvs-border);
}

/* Step 2 体检与标尺 */
.rd-strip {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(135px, 1fr));
  gap: 6px;
}
.rds-chip {
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  border-radius: 4px;
  padding: 5px 8px;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.rds-chip span {
  font-size: 10.5px;
  color: var(--rvs-text-muted);
}
.rds-chip strong {
  font-size: 12px;
  color: var(--rvs-text-main);
}
.rds-chip.ok strong {
  color: var(--rvs-ok);
}
.rds-chip.warn strong {
  color: var(--rvs-warn);
}
.hw-ruler-svg {
  width: 100%;
  height: auto;
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  border-radius: 4px;
}
.hrs-top {
  font-family: 'Consolas', monospace;
  font-size: 11px;
  font-weight: 700;
  fill: var(--rvs-text-main);
}
.hrs-bot {
  font-size: 10.5px;
  fill: var(--rvs-text-muted);
}

/* Step 3 核心角色 */
.role-tpl-bar,
.sub-menu-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.role-tpl-bar {
  justify-content: flex-start;
}
.rtb-lbl {
  font-size: 12px;
  font-weight: 600;
  color: var(--rvs-text-muted);
}
.core-compact-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
  gap: 8px;
}
.cc-tile {
  border: 1px solid var(--rvs-border);
  border-radius: 5px;
  padding: 8px 10px;
  background: var(--rvs-bg-panel);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.cc-tile.victim {
  border-color: var(--rvs-accent);
  background: var(--rvs-accent-soft);
}
.cc-tile.idle {
  opacity: 0.72;
}
.cct-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12.5px;
}
.cct-load {
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 11px;
  color: var(--rvs-text-muted);
}
.cmt-seg {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 3px;
  background: var(--rvs-bg-sub);
  padding: 2px;
  border-radius: 4px;
}
.cmt-seg.sub {
  grid-template-columns: 1fr 1fr;
}
.cmt-seg button {
  border: none;
  background: transparent;
  color: var(--rvs-text-muted);
  font-size: 11.2px;
  font-weight: 600;
  padding: 3px 4px;
  border-radius: 3px;
  cursor: pointer;
}
.cmt-seg button.active {
  background: var(--rvs-accent);
  color: #ffffff;
}
.cmt-seg button:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

/* Step 4 & Step 5 子菜单层级 */
.smb-tabs,
.scope-switch {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  background: var(--rvs-bg-sub);
  padding: 3px;
  border-radius: 4px;
  font-size: 11.5px;
}
.scope-switch span,
.smb-opt span {
  font-size: 11.5px;
  color: var(--rvs-text-muted);
  padding: 0 4px;
}
.smb-tabs button,
.scope-switch button {
  border: none;
  background: transparent;
  color: var(--rvs-text-muted);
  font-size: 11.8px;
  font-weight: 600;
  padding: 4px 10px;
  border-radius: 3px;
  cursor: pointer;
}
.smb-tabs button.active,
.scope-switch button.active {
  background: var(--rvs-accent);
  color: #ffffff;
}
.smb-opt {
  display: flex;
  align-items: center;
  gap: 4px;
}

.step5-hier-layout {
  display: grid;
  grid-template-columns: 165px 1fr;
  gap: 12px;
  align-items: start;
}
@media (max-width: 720px) {
  .step5-hier-layout {
    grid-template-columns: 1fr;
  }
}
.s5-ch-menu {
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  border-radius: 5px;
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.s5-menu-ttl {
  font-size: 10.5px;
  font-weight: 700;
  color: var(--rvs-text-muted);
  padding: 2px 6px 4px 6px;
}
.s5-ch-btn {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 6px 8px;
  border: none;
  border-radius: 4px;
  background: transparent;
  color: var(--rvs-text-main);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  text-align: left;
}
.s5-ch-btn:hover {
  background: var(--rvs-bg-panel);
}
.s5-ch-btn.active {
  background: var(--rvs-accent);
  color: #ffffff;
}
.s5-candidates {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.s5-cand-hd {
  font-size: 12px;
  font-weight: 700;
  color: var(--rvs-text-muted);
}

/* Step 6 紧凑标尺 */
.param-rulers {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.pr-row {
  display: grid;
  grid-template-columns: 82px 1fr;
  align-items: center;
  gap: 8px;
}
.pr-lbl {
  font-size: 12px;
  font-weight: 700;
  color: var(--rvs-text-main);
}
.pr-pills {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.pr-sep {
  color: var(--rvs-border-strong);
}

/* Step 7 确认卡 */
.step7-ready-box {
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  border-radius: 5px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.s7-summary-rows {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 6px 16px;
  font-size: 12.2px;
}
.s7-summary-rows span {
  color: var(--rvs-text-muted);
}
.s7-summary-rows strong {
  color: var(--rvs-text-main);
}
.s7-cta-row {
  display: flex;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 8px;
}

/* 通用小按钮 */
.mc-pill,
.mc-btn {
  border: 1px solid var(--rvs-border-strong);
  background: var(--rvs-bg-panel);
  color: var(--rvs-text-main);
  padding: 4px 10px;
  border-radius: 4px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.mc-pill:hover,
.mc-btn:hover:not(:disabled) {
  border-color: var(--rvs-accent);
  color: var(--rvs-accent);
}
.mc-pill.active,
.mc-pill.primary,
.mc-btn.primary {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}
.mc-btn.next {
  background: var(--rvs-accent-soft);
  border-color: var(--rvs-accent);
  color: var(--rvs-accent);
}
.mc-btn.lg {
  padding: 6px 16px;
  font-size: 13px;
}
.mc-link {
  border: none;
  background: transparent;
  color: var(--rvs-accent);
  font-size: 11.8px;
  font-weight: 700;
  cursor: pointer;
}
.mono {
  font-family: 'Consolas', monospace;
}
</style>
