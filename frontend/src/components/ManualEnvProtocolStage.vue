<script setup lang="ts">
import { ref, computed } from 'vue'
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

const victimCid = computed(() => Math.max(0, Number(props.victim.core_id ?? 0)))
const victimIsSynthetic = computed(() => props.victim.source_mode === 'synthetic')
const activeBgCores = computed(() =>
  props.interferers.filter((c) => c.enabled && c.core_id !== victimCid.value),
)

const halfLlc = computed(() => Math.max(64, Math.round(props.llcKb * 0.5)))
const twoLlc = computed(() => Math.max(256, Math.round(props.llcKb * 2)))
const fourLlc = computed(() => Math.max(512, Math.round(props.llcKb * 4)))

const STEP_PILLS = [
  { num: 1, short: '① 框架范式' },
  { num: 2, short: '② 板卡标尺' },
  { num: 3, short: '③ 核心角色' },
  { num: 4, short: '④ 被测选型' },
  { num: 5, short: '⑤ 干扰选库' },
  { num: 6, short: '⑥ 参数范围' },
  { num: 7, short: '⑦ 配对实测' },
]

function isStepVisible(num: number): boolean {
  return showAllCards.value || props.activeStep === num
}

const FRAMEWORKS = [
  {
    key: 'mucotest' as const,
    name: 'MuCoTest 异构高覆盖',
    venue: 'ISSTA 范式',
    metric: 'ΔT = T_corun − O − T_solo',
    coresTag: '1被测核 + 3干扰核 (覆盖多干扰通道)',
    cells: [
      { role: 'V', txt: '被测', tone: 'vic' },
      { role: 'I', txt: 'LLC写', tone: 'llc' },
      { role: 'I', txt: '跨行', tone: 'dram' },
      { role: 'I', txt: 'TLB页', tone: 'tlb' },
    ],
    tags: ['跨通道异构防坍缩', '避开总线饱和掩蔽', '6~8轮去极值t检验'],
    tuneMode: 'mucotest_suite',
    tuneBtn: '自动合成 K=20 套件 →',
  },
  {
    key: 'tim' as const,
    name: 'TIM 单/多通道解耦',
    venue: 'RTAS / DASC 范式',
    metric: 'η = ΔT_comb / ΣΔT_single',
    coresTag: '单通道隔离 → 占空比耦合',
    cells: [
      { role: 'V', txt: '探针/任务', tone: 'vic' },
      { role: 'I', txt: '75%占空', tone: 'bus' },
      { role: 'I', txt: '原子锁', tone: 'llc' },
      { role: '-', txt: '静默留白', tone: 'idle' },
    ],
    tags: ['单通道成立性核验', '占空比调制防堵死', 'A(M)C 20-193 证据'],
    tuneMode: 'tim_channel_mixer',
    tuneBtn: '通道耦合矩阵调参 →',
  },
  {
    key: 'polyrhythm' as const,
    name: 'PolyRhythm 极限最坏压测',
    venue: 'RTSS 范式',
    metric: 'IF_max = max(T_corun) / T_solo',
    coresTag: '1被测 + 3核满压冲击',
    cells: [
      { role: 'V', txt: '被测', tone: 'vic' },
      { role: 'I', txt: '100%跨行', tone: 'dram' },
      { role: 'I', txt: '100%跨行', tone: 'dram' },
      { role: 'I', txt: '100%跨行', tone: 'dram' },
    ],
    tags: ['同构满载冲刺峰值', '探测经验 WCET 上界', '100% 占空比'],
    tuneMode: 'polyrhythm_ga',
    tuneBtn: 'GA 遗传寻优峰值 →',
  },
  {
    key: 'slow_steady' as const,
    name: 'Slow & Steady 反预取稳态',
    venue: 'RTAS 范式',
    metric: 'P95 IF · 95% CI 半宽 ≤ 5%',
    coresTag: 'Sattolo 随机指针环',
    cells: [
      { role: 'V', txt: '被测', tone: 'vic' },
      { role: 'I', txt: '指针环', tone: 'dram' },
      { role: 'I', txt: '指针环', tone: 'dram' },
      { role: 'I', txt: '一致性', tone: 'bus' },
    ],
    tags: ['MLP=1 击穿硬件预取', '分布无关分位数置信区间', '推荐 10 轮采样'],
    tuneMode: 'slow_steady_sa',
    tuneBtn: 'SA 模拟退火寻优 →',
  },
  {
    key: 'real_corun' as const,
    name: '真实多任务混部共运行',
    venue: '工业舱驾 / 多进程混部',
    metric: 'Deadline Slack = D_max − WCET',
    coresTag: '全核真实程序并发共跑',
    cells: [
      { role: 'V', txt: '真实被测', tone: 'vic' },
      { role: 'I', txt: '真实业务A', tone: 'real' },
      { role: 'I', txt: '真实业务B', tone: 'real' },
      { role: 'I', txt: '真实业务C', tone: 'real' },
    ],
    tags: ['全核运行真实基准/进程', '任意核可设为被测核', '评估真实混部退化'],
    tuneMode: '',
    tuneBtn: '',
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
  const ramMb = hw.mem_avail_mb || 2048

  return [
    { id: 'ssh', k: 'SSH 连通', v: b ? `${b.name} (${b.status})` : '未选板卡', state: isOnline ? 'ok' : 'warn' },
    { id: 'llc', k: '核心与 LLC', v: `${props.boardCores}核 · ${props.llcKb}KiB`, state: 'ok' },
    { id: 'gov', k: '定频策略', v: `${gov} · ${freq}`, state: gov === 'performance' ? 'ok' : 'info' },
    { id: 'tmp', k: 'SoC 结温', v: temp !== null ? `${temp.toFixed(1)}°C` : '<65°C', state: temp !== null && temp >= 68 ? 'warn' : 'ok' },
    { id: 'ld', k: '外部负载', v: hw.load_avg ? `Load ${String(hw.load_avg).split(' ')[0]}` : '静默', state: load1 > 1.5 ? 'warn' : 'ok' },
    { id: 'mem', k: '内存盘', v: `RAM ${ramMb}M / shm ${shmMb}M`, state: 'ok' },
  ]
})

const allPhysicalCores = computed(() => {
  const n = Math.max(2, props.boardCores)
  const arr = []
  for (let cid = 0; cid < n; cid++) {
    const vcid = victimCid.value
    if (cid === vcid) {
      const vk = props.victim.kind
      const vws = props.victim.working_set_kb || props.llcKb
      const chs =
        vk === 'page_table_walk' || vk === 'tlb' || vk === 'tim_duty_mixer'
          ? ['dTLB', 'LLC', '总线/MC', 'DRAM行']
          : vk === 'row_buffer' || vk === 'pointer_chase_lat' || vk === 'ss_ptr_chase' || vws > props.llcKb
            ? ['LLC', '总线/MC', 'DRAM行']
            : ['LLC', '一致性总线']
      arr.push({
        coreId: cid,
        role: 'victim' as const,
        enabled: true,
        sourceMode: (props.victim.source_mode === 'synthetic' ? 'synthetic' : 'real') as 'real' | 'synthetic',
        summary: `${props.victimTitle.slice(0, 14)} · ${props.victim.working_set_kb}K`,
        channels: chs,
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
      const rk = ic?.real_prog_key || ''
      const chs = !en
        ? []
        : sMode === 'real'
          ? rk.includes('hash_page') || rk.includes('wal_page')
            ? ['dTLB', 'LLC', 'DRAM行']
            : wsk > props.llcKb || rk.includes('bfs') || rk.includes('btree') || rk.includes('packet')
              ? ['LLC', 'MC队列', 'DRAM行']
              : ['LLC', '一致性总线']
          : pr === 'tlb' || pr === 'tim_duty_mixer'
            ? ['dTLB', 'LLC', 'DRAM行']
            : pr === 'row_buffer' || pr === 'ss_ptr_chase'
              ? ['LLC', 'MC队列', 'DRAM行']
              : pr === 'memory'
                ? ['LLC', 'MC带宽队列', 'DRAM']
                : pr === 'bus_coherency'
                  ? ['LLC', 'MOESI总线']
                  : wsk > props.llcKb
                    ? ['LLC', 'MC队列', 'DRAM']
                    : ['LLC', '写回总线']
      const label = !en
        ? 'IDLE 静默休眠'
        : sMode === 'real'
          ? `${ic?.real_prog_label || ic?.shell_command || '真实程序'} · ${wsk}K`
          : `${pr} · ${wsk}K / +${ic?.stride_bytes || 64}B`
      arr.push({
        coreId: cid,
        role: (en ? 'interferer' : 'idle') as 'interferer' | 'idle',
        enabled: en,
        sourceMode: sMode,
        summary: label,
        channels: chs,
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
  return list.slice(0, 8)
})

const SYNTHETIC_PROBES = [
  { key: 'ss_ptr_chase', name: 'ss_ptr_chase 指针环探针', target: 'LLC MSHR & 访存延迟 (反预取)' },
  { key: 'cache', name: 'cache 缓存容量探针', target: 'Shared LLC 组相联替换敏感度' },
  { key: 'tlb', name: 'tlb 跨页地址转换探针', target: 'L1/L2 dTLB & Page Walk 延迟' },
  { key: 'row_buffer', name: 'row_buffer 行冲突探针', target: 'DRAM 同 Bank 行激活延迟' },
  { key: 'memory', name: 'memory 连续带宽探针', target: '内存控制器读写队列吞吐' },
  { key: 'asm_micro', name: 'asm_micro dc-civac 探针', target: 'ARM64 PoC 显式脏行刷回延迟' },
]

const BOTTLENECK_MATRIX = computed(() => [
  {
    id: 'llc',
    hw: `Shared LLC 容量与脏回写 (${props.llcKb}K)`,
    tone: 'llc',
    synthetics: [
      { key: 'cache', label: 'Cache 连续脏写' },
      { key: 'asm_micro', label: 'ASM dc civac 刷回' },
    ],
    reals: [
      { key: 'builtin:disparity_sad', label: 'disparity_sad' },
      { key: 'builtin:stencil_conv2d', label: 'stencil_conv2d' },
    ],
  },
  {
    id: 'mc',
    hw: '内存控制器带宽队列 (MC FIFO)',
    tone: 'bus',
    synthetics: [
      { key: 'memory', label: 'Memory 超LLC大流' },
      { key: 'tim_duty_mixer', label: 'Duty 占空比混合流' },
    ],
    reals: [
      { key: 'builtin:packet_dma_stream', label: 'packet_dma_stream' },
      { key: 'builtin:kalman_gemm', label: 'kalman_gemm' },
    ],
  },
  {
    id: 'dram',
    hw: 'DRAM 同 Bank 行缓冲冲突 (t_RP+t_RCD)',
    tone: 'dram',
    synthetics: [
      { key: 'row_buffer', label: 'RowBuffer 双数组跨行' },
      { key: 'ss_ptr_chase', label: 'PtrChase 反预取单环' },
    ],
    reals: [
      { key: 'builtin:bfs_csr_traverse', label: 'bfs_csr_traverse' },
      { key: 'builtin:btree_cursor_scan', label: 'btree_cursor_scan' },
    ],
  },
  {
    id: 'tlb',
    hw: 'MMU / dTLB 页表缓存 & Page Walk',
    tone: 'tlb',
    synthetics: [
      { key: 'tlb', label: 'TLB 4KB 跨页步进' },
    ],
    reals: [
      { key: 'builtin:hash_page_probe', label: 'hash_page_probe' },
      { key: 'builtin:wal_page_commit', label: 'wal_page_commit' },
    ],
  },
  {
    id: 'coh',
    hw: 'MOESI 一致性窥探互连总线',
    tone: 'coh',
    synthetics: [
      { key: 'bus_coherency', label: 'Atomic LL/SC 共享行争用' },
    ],
    reals: [
      { key: 'builtin:lz_ring_compress', label: 'lz_ring_compress' },
    ],
  },
])

const activeWsSummary = computed(() => {
  if (!activeBgCores.value.length) return 0
  return activeBgCores.value[0].working_set_kb
})
const activeStrideSummary = computed(() => {
  if (!activeBgCores.value.length) return 64
  return activeBgCores.value[0].stride_bytes
})
const activeDutySummary = computed(() => {
  if (!activeBgCores.value.length) return 100
  return activeBgCores.value[0].duty_pct ?? 100
})
const activeModeSummary = computed(() => {
  if (!activeBgCores.value.length) return 'write'
  return activeBgCores.value[0].access_mode
})
</script>

<template>
  <div class="mdw-stage">
    <!-- ==================== STEP 1: 多核干扰测试框架范式选择 ==================== -->
    <div v-if="isStepVisible(1)" class="mdw-card">
      <div class="mc-head">
        <div class="mch-left">
          <span class="mch-badge">STEP 1</span>
          <strong>多核干扰测试框架范式</strong>
        </div>
        <div class="mch-right">
          <button type="button" class="mns-mode-btn" @click="showAllCards = !showAllCards">
            {{ showAllCards ? '单步聚焦 ▴' : '展开全部 7 步 ▾' }}
          </button>
          <button type="button" class="mc-btn next" @click="emit('select-step', 2)">
            下一步：板卡标尺 →
          </button>
        </div>
      </div>

      <div class="fw-grid">
        <div
          v-for="fw in FRAMEWORKS"
          :key="fw.key"
          class="fw-card"
          :class="{ active: frameworkProfile === fw.key }"
          @click="emit('apply-framework', fw.key)"
        >
          <div class="fwc-top">
            <strong>{{ fw.name }}</strong>
            <span class="fwc-venue">{{ fw.venue }}</span>
          </div>

          <div class="fwc-role-line">{{ fw.coresTag }}</div>
          <code class="fwc-formula">{{ fw.metric }}</code>
          <p class="fwc-desc">{{ fw.tags.join(' · ') }}</p>

          <div class="fwc-actions" @click.stop>
            <button
              type="button"
              class="mc-btn"
              :class="{ primary: frameworkProfile === fw.key }"
              @click="emit('apply-framework', fw.key)"
            >
              {{ frameworkProfile === fw.key ? '✓ 当前采用' : '套用框架' }}
            </button>
            <button
              v-if="fw.tuneMode"
              type="button"
              class="mc-link"
              @click="emit('jump-autotune', fw.tuneMode)"
            >
              自动调参 →
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- ==================== STEP 2: 开发板环境与物理尺度标尺 ==================== -->
    <div v-if="isStepVisible(2)" class="mdw-card">
      <div class="mc-head">
        <div class="mch-left">
          <span class="mch-badge">STEP 2</span>
          <strong>板卡环境体检与存储层次物理标尺 (C_LLC = {{ llcKb }} KiB)</strong>
        </div>
        <div class="mch-right">
          <button type="button" class="mc-btn" :disabled="!board || probingBoard" @click="emit('probe-board')">
            {{ probingBoard ? '探测中...' : '↻ 刷新遥测' }}
          </button>
          <button type="button" class="mc-btn" @click="emit('open-cli')">板端 CLI</button>
          <button type="button" class="mc-btn next" @click="emit('select-step', 3)">
            下一步：分配逐核角色 →
          </button>
        </div>
      </div>

      <div class="rd-strip">
        <div v-for="it in readinessItems" :key="it.id" class="rds-chip" :class="it.state">
          <span>{{ it.k }}</span>
          <strong class="mono">{{ it.v }}</strong>
        </div>
      </div>

      <!-- 存储层次物理尺度 SVG 标尺 (冷静学术灰蓝渐变) -->
      <svg viewBox="0 0 860 92" class="hw-ruler-svg">
        <line x1="36" y1="44" x2="824" y2="44" stroke="#d5dfe9" stroke-width="2" />
        <rect x="36" y="41" width="260" height="6" rx="2" fill="#b8ccd9" />
        <rect x="296" y="41" width="250" height="6" rx="2" fill="#5e7f96" />
        <rect x="546" y="41" width="278" height="6" rx="2" fill="#b88444" />

        <g
          v-for="mk in [
            { x: 46, top: '64 B', bot: 'Cache Line' },
            { x: 165, top: '4096 B', bot: '1×OS Page (TLB)' },
            { x: 296, top: '32~64 KiB', bot: '私有 L1D 边界' },
            { x: 425, top: `${halfLlc} KiB`, bot: '0.5×LLC 缓存内' },
            { x: 546, top: `★ ${llcKb} KiB`, bot: '1×C_LLC 满载容量' },
            { x: 688, top: `★ ${twoLlc} KiB`, bot: '2×C_LLC 穿透打DRAM' },
            { x: 814, top: `≥ ${fourLlc} KiB`, bot: '总线易饱和区' },
          ]"
          :key="mk.x"
          :transform="`translate(${mk.x}, 0)`"
        >
          <circle cx="0" cy="44" r="5.5" fill="#0f172a" stroke="#ffffff" stroke-width="1.5" />
          <text x="0" y="25" text-anchor="middle" class="hrs-top">{{ mk.top }}</text>
          <text x="0" y="70" text-anchor="middle" class="hrs-bot">{{ mk.bot }}</text>
        </g>
      </svg>
    </div>

    <!-- ==================== STEP 3: 逐核角色自由分配与真实/合成切换 ==================== -->
    <div v-if="isStepVisible(3)" class="mdw-card">
      <div class="mc-head">
        <div class="mch-left">
          <span class="mch-badge">STEP 3</span>
          <strong>逐核角色与核上负载部署 · 核上应用 ≠ 干扰通道（多核访问共享硬件才形成干扰通道特性）</strong>
        </div>
        <div class="mch-right">
          <button type="button" class="mc-pill" @click="emit('apply-role-template', 'std_1v3i')">CPU0被测+3核干扰</button>
          <button type="button" class="mc-pill" @click="emit('apply-role-template', 'unsat_1v1i')">1+1 单通道隔离</button>
          <button type="button" class="mc-pill" @click="emit('apply-role-template', 'unsat_1v2i')">1+2 双核未饱和</button>
          <button type="button" class="mc-pill" @click="emit('apply-role-template', 'cpu2_victim')">迁至 CPU2 被测</button>
          <button type="button" class="mc-pill" @click="emit('apply-role-template', 'swap_v_i')">⇄ 被测与干扰互换</button>
          <button type="button" class="mc-btn next" @click="emit('select-step', 4)">
            下一步：被测负载选型 →
          </button>
        </div>
      </div>

      <div class="core-matrix-grid">
        <div
          v-for="c in allPhysicalCores"
          :key="c.coreId"
          class="cm-tile"
          :class="[c.role]"
        >
          <div class="cmt-head">
            <strong class="mono">CPU {{ c.coreId }}</strong>
            <span class="cmt-role-tag" :class="c.role">
              {{ c.role === 'victim' ? '★ 被测计时核' : c.role === 'interferer' ? '⚡ 干扰注入核' : '○ 静默空闲' }}
            </span>
          </div>

          <!-- 角色三态自由切换 -->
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
              :title="c.role === 'victim' ? '请先将其他核设为被测核' : '设为并发干扰注入核'"
              @click="c.role === 'idle' && emit('toggle-core-enabled', c.coreId)"
            >
              ⚡ 干扰
            </button>
            <button
              type="button"
              :class="{ active: c.role === 'idle' }"
              :disabled="c.role === 'victim'"
              :title="c.role === 'victim' ? '被测核不可静默，可将其他核设为被测核' : '静默关闭该核'"
              @click="c.role === 'interferer' && emit('toggle-core-enabled', c.coreId)"
            >
              ○ 静默
            </button>
          </div>

          <!-- 真实程序 vs 合成原语切换（每个 CPU 均支持！） -->
          <div v-if="c.role !== 'idle'" class="cmt-seg src">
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

          <div class="cmt-summary mono">{{ c.summary }}</div>
          <div v-if="c.channels.length > 0" class="cmt-ch-row">
            <span class="cmt-ch-lbl">触及干扰通道:</span>
            <em v-for="ch in c.channels" :key="ch" class="cmt-ch-tag">{{ ch }}</em>
          </div>
        </div>
      </div>

      <div class="shared-bus-bar">
        <span>⇅ 全部活跃核心共享：MMU/dTLB 页表缓存 · Shared LLC ({{ llcKb }} KiB) · MOESI 互连总线 · DRAM Bank 行缓冲</span>
      </div>
    </div>

    <!-- ==================== STEP 4: 被测核负载选型 (真实程序 vs 合成探针) ==================== -->
    <div v-if="isStepVisible(4)" class="mdw-card">
      <div class="mc-head">
        <div class="mch-left">
          <span class="mch-badge">STEP 4</span>
          <strong>被测计时核 (★ CPU {{ victimCid }}) 选型 · 可选真实业务程序或合成通道探针</strong>
        </div>
        <div class="mch-right">
          <span class="mch-opt-lbl">被测 GCC:</span>
          <button
            v-for="flg in ['-O0', '-O1', '-O2', '-O3', '-Ofast']"
            :key="flg"
            type="button"
            class="mc-pill mono"
            :class="{ active: (victim.compile_flags || '-O2') === flg }"
            @click="emit('set-victim-opt', flg)"
          >
            {{ flg }}
          </button>
          <button type="button" class="mc-btn next" @click="emit('select-step', 5)">
            下一步：干扰库选哪个 →
          </button>
        </div>
      </div>

      <div class="vic-dual-lanes">
        <!-- 左道：真实基准程序 -->
        <div class="vdl-col" :class="{ active: !victimIsSynthetic }">
          <div class="vdl-hd">
            <strong>A. 真实基准程序库 (测业务在争用下的退化)</strong>
            <span>点击即载入 ★ CPU {{ victimCid }}</span>
          </div>
          <div class="vdl-chips">
            <button
              v-for="lp in topVerifiedPrograms"
              :key="lp.key"
              type="button"
              class="prog-pick-chip"
              :class="{ selected: !victimIsSynthetic && victim.prog_key === lp.key }"
              @click="emit('pick-victim-real', lp.key)"
            >
              <span class="ppc-top">
                <strong>{{ lp.name.split(' ')[0] }}</strong>
                <em v-if="lp.compat?.run_status === 'verified'" class="v-ok">✓已跑</em>
              </span>
              <span class="ppc-sub">{{ lp.working_set_kb }}K · {{ resolveProgramMeta(lp).sharedResources[0] || 'LLC' }}</span>
            </button>
          </div>
        </div>

        <!-- 右道：合成微基准探针 -->
        <div class="vdl-col" :class="{ active: victimIsSynthetic }">
          <div class="vdl-hd">
            <strong>B. 合成微基准探针 (反向标定硬件通道受扰度)</strong>
            <span>常用于 TIM / 通道摸底实验</span>
          </div>
          <div class="vdl-chips">
            <button
              v-for="pb in SYNTHETIC_PROBES"
              :key="pb.key"
              type="button"
              class="prog-pick-chip syn"
              :class="{ selected: victimIsSynthetic && victim.kind === pb.key }"
              @click="emit('pick-victim-synthetic', pb.key)"
            >
              <span class="ppc-top">
                <strong>{{ pb.name.split(' ')[0] }}</strong>
                <em class="v-syn">{{ pb.name.split(' ').slice(1).join('') }}</em>
              </span>
              <span class="ppc-sub">{{ pb.target }}</span>
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- ==================== STEP 5: 干扰库选哪个 (按共享硬件瓶颈映射合成与真实干扰源) ==================== -->
    <div v-if="isStepVisible(5)" class="mdw-card">
      <div class="mc-head">
        <div class="mch-left">
          <span class="mch-badge">STEP 5</span>
          <strong>干扰库选哪个？ · 按目标「干扰通道 (共享硬件争用特性)」反查应部署到核上的合成原语或真实应用</strong>
        </div>
        <div class="mch-right">
          <div class="scope-switch">
            <span>点击注入方式:</span>
            <button type="button" :class="{ active: injectScope === 'one' }" @click="injectScope = 'one'">追加单核</button>
            <button type="button" :class="{ active: injectScope === 'all' }" @click="injectScope = 'all'">铺满干扰核</button>
          </div>
          <button type="button" class="mc-pill primary" @click="emit('apply-hetero-triad')">
            ★ 三核正交异构组合 (LLC+Row+TLB)
          </button>
          <button type="button" class="mc-btn next" @click="emit('select-step', 6)">
            下一步：参数范围选多大 →
          </button>
        </div>
      </div>

      <div class="bn-matrix">
        <div class="bnm-header">
          <span>目标干扰通道 (共享硬件争用特性)</span>
          <span>可部署合成原语 (核上参数化负载)</span>
          <span>可部署真实应用 (核上共运行程序)</span>
        </div>
        <div v-for="row in BOTTLENECK_MATRIX" :key="row.id" class="bnm-row">
          <div class="bnm-hw">
            <i class="bnm-dot" :class="row.tone" />
            <strong>{{ row.hw }}</strong>
          </div>
          <div class="bnm-cell">
            <button
              v-for="sy in row.synthetics"
              :key="sy.key"
              type="button"
              class="inj-pill syn"
              @click="emit('inject-interferer-prim', { primKey: sy.key, scope: injectScope })"
            >
              ⚡ {{ sy.label }}
            </button>
          </div>
          <div class="bnm-cell">
            <button
              v-for="rl in row.reals"
              :key="rl.key"
              type="button"
              class="inj-pill real"
              @click="emit('inject-interferer-real', { progKey: rl.key, scope: injectScope })"
            >
              📦 {{ rl.label }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- ==================== STEP 6: 参数范围选多大 (C_LLC 归一化交互标尺) ==================== -->
    <div v-if="isStepVisible(6)" class="mdw-card">
      <div class="mc-head">
        <div class="mch-left">
          <span class="mch-badge">STEP 6</span>
          <strong>参数范围选多大？ · 基于本板 C_LLC = {{ llcKb }} KiB 的甜点区与饱和掩蔽标尺</strong>
        </div>
        <div class="mch-right">
          <span class="mono mch-cur">
            当前首干扰核: {{ activeWsSummary }}K / +{{ activeStrideSummary }}B / {{ activeModeSummary.toUpperCase() }} / {{ activeDutySummary }}%
          </span>
          <button type="button" class="mc-btn next" @click="emit('select-step', 7)">
            下一步：配对实测下发 →
          </button>
        </div>
      </div>

      <div class="param-rulers">
        <!-- 1. 工作集标尺 -->
        <div class="pr-row">
          <div class="pr-label">
            <strong>1. 工作集大小</strong>
            <span class="mono">Working Set (KiB)</span>
          </div>
          <div class="pr-segments">
            <button
              type="button"
              class="prs-seg safe"
              :class="{ active: activeWsSummary > 0 && activeWsSummary <= halfLlc }"
              @click="emit('apply-param-scale', { param: 'ws', value: halfLlc })"
            >
              <b>≤ 0.5×LLC ({{ halfLlc }}K)</b>
              <span>驻留缓存内 · 轻度组冲突</span>
            </button>
            <button
              type="button"
              class="prs-seg sweet"
              :class="{ active: activeWsSummary > halfLlc && activeWsSummary <= llcKb }"
              @click="emit('apply-param-scale', { param: 'ws', value: llcKb })"
            >
              <b>★ 1×LLC ({{ llcKb }}K)</b>
              <span>LLC 满载替换甜点区</span>
            </button>
            <button
              type="button"
              class="prs-seg sweet2"
              :class="{ active: activeWsSummary > llcKb && activeWsSummary <= twoLlc }"
              @click="emit('apply-param-scale', { param: 'ws', value: twoLlc })"
            >
              <b>★ 2×LLC ({{ twoLlc }}K)</b>
              <span>穿透 LLC 直击 DRAM 控制器</span>
            </button>
            <button
              type="button"
              class="prs-seg mask-warn"
              :class="{ active: activeWsSummary > twoLlc }"
              @click="emit('apply-param-scale', { param: 'ws', value: fourLlc })"
            >
              <b>⚠ ≥ 4×LLC ({{ fourLlc }}K)</b>
              <span>多核同开易致总线饱和掩蔽</span>
            </button>
          </div>
        </div>

        <!-- 2. 访问步长标尺 -->
        <div class="pr-row">
          <div class="pr-label">
            <strong>2. 访问步长</strong>
            <span class="mono">Stride (Bytes)</span>
          </div>
          <div class="pr-segments">
            <button
              type="button"
              class="prs-seg sweet"
              :class="{ active: activeStrideSummary === 64 }"
              @click="emit('apply-param-scale', { param: 'stride', value: 64 })"
            >
              <b>★ 64 B</b>
              <span>逐缓存行满突发带宽</span>
            </button>
            <button
              type="button"
              class="prs-seg safe"
              :class="{ active: activeStrideSummary === 256 }"
              @click="emit('apply-param-scale', { param: 'stride', value: 256 })"
            >
              <b>256 B</b>
              <span>跨相邻行预取窗口</span>
            </button>
            <button
              type="button"
              class="prs-seg sweet2"
              :class="{ active: activeStrideSummary === 4096 }"
              @click="emit('apply-param-scale', { param: 'stride', value: 4096 })"
            >
              <b>★ 4096 B</b>
              <span>每 4KB 页触碰 1 次 (打 TLB)</span>
            </button>
            <button
              type="button"
              class="prs-seg sweet2"
              :class="{ active: activeStrideSummary >= 8192 }"
              @click="emit('apply-param-scale', { param: 'stride', value: 8192 })"
            >
              <b>★ 8192 B (备选 16K)</b>
              <span>跨 DRAM 行边界 (打 RowBuf)</span>
            </button>
          </div>
        </div>

        <!-- 3. 占空比与读写模式标尺 -->
        <div class="pr-row">
          <div class="pr-label">
            <strong>3. 占空比 &amp; 读写</strong>
            <span class="mono">Duty % / Mode</span>
          </div>
          <div class="pr-dual-bar">
            <div class="pdb-group">
              <button
                v-for="dt in [
                  { v: 50, t: '50% 线性区' },
                  { v: 75, t: '★75% 高区分度' },
                  { v: 100, t: '★100% 极限WCET' },
                ]"
                :key="dt.v"
                type="button"
                class="mc-pill"
                :class="{ active: activeDutySummary === dt.v }"
                @click="emit('apply-param-scale', { param: 'duty', value: dt.v })"
              >
                {{ dt.t }}
              </button>
            </div>
            <div class="pdb-group">
              <button
                v-for="md in [
                  { v: 'write', t: 'WRITE 脏回写(强)' },
                  { v: 'read_write', t: 'READ_WRITE 读改写' },
                  { v: 'random', t: 'RANDOM 随机防预取' },
                  { v: 'read', t: 'READ 纯读无回写' },
                ]"
                :key="md.v"
                type="button"
                class="mc-pill"
                :class="{ active: activeModeSummary === md.v }"
                @click="emit('apply-param-scale', { param: 'mode', value: md.v })"
              >
                {{ md.t }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- ==================== STEP 7: 三相屏障同步配对实测下发 ==================== -->
    <div v-if="isStepVisible(7)" class="mdw-card">
      <div class="mc-head">
        <div class="mch-left">
          <span class="mch-badge">STEP 7</span>
          <strong>三相屏障同步配对测量协议（免 PMU 剥离净多核争用延迟 ΔT）</strong>
        </div>
        <div class="mch-right">
          <button type="button" class="mc-btn" @click="emit('preview-full-c')">检视 C11 源码</button>
          <button type="button" class="mc-btn" @click="emit('enqueue-batch')">+加入批量扫描</button>
          <button type="button" class="mc-btn" @click="emit('load-demo')">实板样本预览</button>
          <button
            type="button"
            class="mc-btn primary"
            :disabled="launching || !board"
            @click="emit('launch-run')"
          >
            {{ launching ? '实板测量中...' : `▶ 下发实板配对测量 (${rounds}轮)` }}
          </button>
        </div>
      </div>

      <div class="proto-svg-wrap">
        <svg viewBox="0 0 860 162" class="proto-svg">
          <defs>
            <marker id="pt-arr7" markerWidth="6.5" markerHeight="6.5" refX="5.5" refY="3.2" orient="auto">
              <path d="M0,0.6 L5.8,3.2 L0,5.8 Z" fill="#475569" />
            </marker>
          </defs>

          <g transform="translate(10, 10)">
            <rect x="0" y="0" width="196" height="138" rx="7" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.3" />
            <text x="12" y="20" class="ps-hd">① Solo 单核隔离基线</text>
            <rect x="12" y="30" width="172" height="28" rx="4" fill="#dff7ee" stroke="#0d9488" />
            <text x="20" y="48" class="ps-on">★ CPU {{ victimCid }}: {{ victimTitle.slice(0, 13) }}</text>
            <rect x="12" y="66" width="172" height="42" rx="4" fill="#f1f5f9" stroke="#cbd5e1" stroke-dasharray="3 2" />
            <text x="98" y="91" text-anchor="middle" class="ps-off">其余核心: 完全静默休眠</text>
            <text x="98" y="126" text-anchor="middle" class="ps-out teal">测得 T_solo</text>
          </g>

          <line x1="210" y1="80" x2="232" y2="80" stroke="#475569" stroke-width="1.5" marker-end="url(#pt-arr7)" />

          <g transform="translate(238, 10)">
            <rect x="0" y="0" width="196" height="138" rx="7" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.3" />
            <text x="12" y="20" class="ps-hd">② Idle-BG 空转基线</text>
            <rect x="12" y="30" width="172" height="28" rx="4" fill="#dff7ee" stroke="#0d9488" />
            <text x="20" y="48" class="ps-on">★ CPU {{ victimCid }}: 同步计时</text>
            <rect x="12" y="66" width="172" height="42" rx="4" fill="#eef3f8" stroke="#94a3b8" />
            <text x="98" y="85" text-anchor="middle" class="ps-mid">其余核心线程存活</text>
            <text x="98" y="100" text-anchor="middle" class="ps-off">不执行访存循环</text>
            <text x="98" y="126" text-anchor="middle" class="ps-out slate">扣除固定开销 O</text>
          </g>

          <line x1="438" y1="80" x2="460" y2="80" stroke="#475569" stroke-width="1.5" marker-end="url(#pt-arr7)" />

          <g transform="translate(466, 10)">
            <rect x="0" y="0" width="206" height="138" rx="7" fill="#fffbeb" stroke="#d97706" stroke-width="1.4" />
            <text x="12" y="20" class="ps-hd warn">③ Co-Run 多核屏障并发</text>
            <rect x="12" y="30" width="182" height="28" rx="4" fill="#dff7ee" stroke="#0d9488" />
            <text x="20" y="48" class="ps-on">
              ★ CPU {{ victimCid }} ({{ victimIsSynthetic ? '合成探针' : '真实被测' }} · {{ victim.working_set_kb }}K)
            </text>
            <rect x="12" y="66" width="182" height="42" rx="4" fill="#fef3c7" stroke="#d97706" />
            <text x="103" y="85" text-anchor="middle" class="ps-stress">
              {{ activeBgCores.length }} 个干扰核并发争用共享存储
            </text>
            <text x="103" y="100" text-anchor="middle" class="ps-sub">
              {{
                activeBgCores
                  .map((c) => `C${c.core_id}:${c.source_mode === 'real' ? c.real_prog_label || 'Real' : c.primitive}`)
                  .join('+')
                  .slice(0, 28) || '0核启用'
              }}
            </text>
            <text x="103" y="126" text-anchor="middle" class="ps-out amber">测得 T_corun</text>
          </g>

          <line x1="676" y1="80" x2="698" y2="80" stroke="#475569" stroke-width="1.5" marker-end="url(#pt-arr7)" />

          <g transform="translate(704, 10)">
            <rect x="0" y="0" width="146" height="138" rx="7" fill="#f0fdfa" stroke="#0d9488" stroke-width="1.5" />
            <text x="73" y="22" text-anchor="middle" class="ps-hd teal">净争用统计预言机</text>
            <text x="73" y="50" text-anchor="middle" class="ps-formula">ΔT = T_corun</text>
            <text x="73" y="66" text-anchor="middle" class="ps-formula">− O − T_solo</text>
            <line x1="16" y1="78" x2="130" y2="78" stroke="#99f6e4" />
            <text x="73" y="97" text-anchor="middle" class="ps-sub">配对 {{ rounds }} 轮去极值</text>
            <text x="73" y="113" text-anchor="middle" class="ps-sub">
              {{ collectPmu ? '+ perf stat PMU' : '免 PMU 端到端时基' }}
            </text>
            <text x="73" y="129" text-anchor="middle" class="ps-out teal">p &lt; 0.05 &amp; ≥ 3%</text>
          </g>
        </svg>
      </div>
    </div>

    <!-- ==================== 底部常驻重心：当前四核实验编排与干扰通道总览表 ==================== -->
    <div v-if="!showAllCards" class="mdw-summary-dock">
      <div class="msd-head">
        <strong>当前多核编排与共享干扰通道总览</strong>
        <div class="msd-acts">
          <button type="button" class="mns-mode-btn" @click="showAllCards = true">展开全部 7 步 ▾</button>
          <button type="button" class="mc-btn" @click="emit('load-demo')">加载实板样本</button>
          <button
            type="button"
            class="mc-btn primary"
            :disabled="launching || !board"
            @click="emit('launch-run')"
          >
            {{ launching ? '测量中...' : `▶ 下发实板配对测量 (${rounds}轮)` }}
          </button>
        </div>
      </div>

      <table class="msd-table">
        <thead>
          <tr>
            <th style="width: 84px">物理核心</th>
            <th style="width: 112px">角色定位</th>
            <th style="width: 96px">负载模式</th>
            <th>当前部署程序 / 访存原语与参数规格</th>
            <th style="width: 210px">涉及共享干扰通道</th>
            <th style="width: 96px; text-align: right">快捷调整</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="c in allPhysicalCores" :key="'sum-' + c.coreId" :class="c.role">
            <td class="mono"><strong>CPU {{ c.coreId }}</strong></td>
            <td>
              <span class="msd-role" :class="c.role">
                {{ c.role === 'victim' ? '★ 被测计时核' : c.role === 'interferer' ? '并发干扰核' : '静默空闲' }}
              </span>
            </td>
            <td>
              <span v-if="c.role !== 'idle'" class="msd-src">
                {{ c.sourceMode === 'real' ? '真实程序' : '合成原语' }}
              </span>
              <span v-else class="msd-muted">—</span>
            </td>
            <td class="mono">{{ c.summary }}</td>
            <td class="mono msd-chs">{{ c.channels.length ? c.channels.join(' · ') : '—' }}</td>
            <td style="text-align: right">
              <button
                type="button"
                class="mc-link"
                @click="emit('select-step', c.role === 'victim' ? 4 : 5)"
              >
                {{ c.role === 'victim' ? '换被测 →' : '换干扰 →' }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.mdw-stage {
  max-width: 1120px;
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding: 16px 24px 28px;
}

.mns-mode-btn {
  border: none;
  background: transparent;
  color: #526071;
  font-size: 11.5px;
  font-weight: 600;
  padding: 2px 6px;
  cursor: pointer;
}
.mns-mode-btn:hover {
  color: #1e293b;
  text-decoration: underline;
}

.mdw-card {
  background: #ffffff;
  border: none;
  border-bottom: 1px solid #edf2f7;
  border-radius: 0;
  padding: 2px 0 18px;
}
.mdw-card:last-child {
  border-bottom: none;
}

.mc-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding-bottom: 9px;
  margin-bottom: 12px;
  border-bottom: 1px solid #e8eef4;
}

.mch-left {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: #1e293b;
}

.mch-badge {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10px;
  font-weight: 700;
  padding: 2px 6px;
  border-radius: 2px;
  background: #edf2f7;
  color: var(--rvs-accent);
}

.mch-right {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.mch-opt-lbl,
.mch-cur {
  font-size: 11px;
  color: #64748b;
}

.mc-btn {
  border: 1px solid #cfd9e3;
  background: #ffffff;
  color: #334155;
  font-size: 11.2px;
  font-weight: 600;
  padding: 4px 10px;
  border-radius: 3px;
  cursor: pointer;
}

.mc-btn:hover:not(:disabled) {
  background: #f3f7fa;
  color: #0f172a;
}

.mc-btn.next {
  background: #f0f5f9;
  border-color: var(--rvs-accent);
  color: var(--rvs-accent);
}

.mc-btn.primary {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}

.mc-pill {
  border: 1px solid #d5dfe9;
  background: #ffffff;
  color: #334155;
  font-size: 11px;
  font-weight: 600;
  padding: 3px 8px;
  border-radius: 3px;
  cursor: pointer;
}
.mc-pill:hover {
  background: #f3f7fa;
  border-color: #94a3b8;
}

.mc-pill.active,
.mc-pill.primary {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}

.mc-link {
  border: none;
  background: transparent;
  color: var(--rvs-accent);
  font-size: 10.8px;
  font-weight: 600;
  cursor: pointer;
  padding: 2px 4px;
}

.mc-link:hover {
  text-decoration: underline;
}

/* STEP 1: 框架卡片网格 (宽屏对称 5 列单行排布，无孤行断列) */
.fw-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 10px;
}
@media (max-width: 1420px) {
  .fw-grid {
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  }
}

.fw-card {
  border: 1px solid #dfe7ef;
  border-radius: 3px;
  padding: 12px 13px;
  background: #ffffff;
  display: flex;
  flex-direction: column;
  gap: 7px;
  cursor: pointer;
  transition: border-color 0.14s ease, background-color 0.14s ease;
}
.fw-card:hover {
  border-color: #94a3b8;
}
.fw-card.active {
  border-color: var(--rvs-accent);
  background: #f8fafc;
  box-shadow: inset 0 2px 0 var(--rvs-accent);
}

.fwc-top {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.fwc-top strong {
  font-size: 12.6px;
  color: #0f172a;
  line-height: 1.3;
}
.fwc-venue {
  font-size: 10.5px;
  color: #64748b;
}
.fwc-role-line {
  font-size: 11px;
  font-weight: 600;
  color: #334155;
}
.fwc-formula {
  font-size: 10.8px;
  color: #244354;
  background: #f1f5f9;
  padding: 4px 7px;
  border-radius: 2px;
  font-family: 'Consolas', monospace;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.fwc-desc {
  margin: 0;
  font-size: 11px;
  line-height: 1.45;
  color: #64748b;
}
.fwc-actions {
  margin-top: auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding-top: 6px;
  border-top: 1px solid #f1f5f9;
  white-space: nowrap;
}

/* STEP 2: 体检带 + 存储物理标尺 */
.rd-strip {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 6px;
  margin-bottom: 8px;
}

.rds-chip {
  padding: 6px 8px;
  border-radius: 5px;
  background: #f8fafc;
  border-left: 3px solid #0d9488;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.rds-chip.warn { background: #fffbeb; border-left-color: #d97706; }
.rds-chip.info { background: #f4f8fb; border-left-color: var(--rvs-accent); }
.rds-chip span { font-size: 10px; color: #64748b; }
.rds-chip strong { font-size: 11.2px; color: #0f172a; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

.hw-ruler-svg {
  width: 100%;
  height: auto;
  background: #f8fafc;
  border-radius: 6px;
  border: 1px solid #e2e8f0;
}

.hrs-top {
  font-size: 10.2px;
  font-weight: 700;
  fill: #0f172a;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.hrs-bot {
  font-size: 9.8px;
  fill: #475569;
}

/* STEP 3: 逐核角色矩阵 */
.core-matrix-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
  gap: 8px;
}

.cm-tile {
  border: 1px solid #d5dfe9;
  border-radius: 3px;
  padding: 10px 12px;
  background: #ffffff;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.cm-tile.victim {
  background: #f8fbfa;
  border-color: #386b5e;
  box-shadow: inset 0 2px 0 #386b5e;
}

.cm-tile.interferer {
  background: #ffffff;
  border-color: #b8c7d4;
}

.cm-tile.idle {
  opacity: 0.72;
  background: #fafbfc;
  border-style: dashed;
}

.cmt-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.cmt-head strong {
  font-size: 12.8px;
  color: #0f172a;
}

.cmt-role-tag {
  font-size: 10px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 2px;
}

.cmt-role-tag.victim { background: #e7f0ee; color: #386b5e; }
.cmt-role-tag.interferer { background: #edf2f7; color: var(--rvs-accent); }
.cmt-role-tag.idle { background: #f1f5f9; color: #64748b; }

.cmt-seg {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  background: #e2e8f0;
  padding: 2px;
  border-radius: 4px;
  gap: 2px;
}

.cmt-seg.src {
  grid-template-columns: repeat(2, 1fr);
}

.cmt-seg button {
  border: none;
  background: transparent;
  font-size: 10.5px;
  font-weight: 600;
  color: #475569;
  padding: 3px 4px;
  border-radius: 3px;
  cursor: pointer;
}

.cmt-seg button.active {
  background: #ffffff;
  color: #0f172a;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}

.cmt-seg button:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.cmt-summary {
  font-size: 10.3px;
  color: #334155;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.cmt-ch-row {
  display: flex;
  align-items: center;
  gap: 3px;
  flex-wrap: wrap;
  padding-top: 2px;
  border-top: 1px dashed #e2e8f0;
}

.cmt-ch-lbl {
  font-size: 9.6px;
  color: #64748b;
}

.cmt-ch-tag {
  font-style: normal;
  font-size: 9.5px;
  font-weight: 600;
  color: #386b5e;
  background: #eef4f3;
  padding: 0.5px 4px;
  border-radius: 2px;
}

.shared-bus-bar {
  margin-top: 8px;
  padding: 6px 10px;
  border-radius: 3px;
  background: #f4f7fa;
  border: 1px solid #e2e8f0;
  color: #334155;
  font-size: 11px;
  font-weight: 600;
  text-align: center;
}

/* STEP 4: 被测核双模负载选型 (真实程序 vs 合成探针) */
.vic-dual-lanes {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.vdl-col {
  border: 1px solid #e2e8f0;
  border-radius: 3px;
  padding: 10px 12px;
  background: #fafbfc;
}

.vdl-col.active {
  border-color: var(--rvs-accent);
  background: #ffffff;
}

.vdl-hd {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 7px;
  font-size: 11.2px;
}

.vdl-hd span {
  font-size: 10px;
  color: #64748b;
}

.vdl-chips {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 5px;
}

.prog-pick-chip {
  border: 1px solid #dbe3ec;
  background: #ffffff;
  border-radius: 5px;
  padding: 5px 7px;
  text-align: left;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.prog-pick-chip:hover {
  border-color: var(--rvs-accent);
}

.prog-pick-chip.selected {
  border-color: var(--rvs-accent);
  background: #eef4f8;
}

.ppc-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 11px;
  color: #0f172a;
}

.ppc-top em {
  font-style: normal;
  font-size: 9.5px;
  font-weight: 700;
}

.v-ok { color: #0f766e; }
.v-syn { color: #1e3a5f; }

.ppc-sub {
  font-size: 9.8px;
  color: #64748b;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* STEP 5: 干扰选库矩阵 */
.scope-switch {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  background: #eef2f6;
  padding: 2px 6px;
  border-radius: 5px;
  font-size: 10.5px;
  color: #475569;
}

.scope-switch button {
  border: none;
  background: transparent;
  font-size: 10.5px;
  font-weight: 600;
  padding: 2px 6px;
  border-radius: 3px;
  cursor: pointer;
  color: #475569;
}

.scope-switch button.active {
  background: #ffffff;
  color: #0f172a;
}

.bn-matrix {
  display: flex;
  flex-direction: column;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  overflow: hidden;
}

.bnm-header,
.bnm-row {
  display: grid;
  grid-template-columns: 230px 1fr 1fr;
  gap: 8px;
  align-items: center;
  padding: 6px 10px;
}

.bnm-header {
  background: #f1f5f9;
  font-size: 10.5px;
  font-weight: 700;
  color: #475569;
}

.bnm-row {
  border-top: 1px solid #eef2f6;
  font-size: 11.2px;
}

.bnm-hw {
  display: flex;
  align-items: center;
  gap: 6px;
  color: #0f172a;
}

.bnm-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}

.bnm-dot.llc { background: #0284c7; }
.bnm-dot.bus { background: var(--rvs-accent); }
.bnm-dot.dram { background: #d97706; }
.bnm-dot.tlb { background: #7c3aed; }
.bnm-dot.coh { background: #0d9488; }

.bnm-cell {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.inj-pill {
  border: 1px solid #cfd9e3;
  background: #ffffff;
  font-size: 10.8px;
  font-weight: 600;
  padding: 3px 8px;
  border-radius: 3px;
  cursor: pointer;
}

.inj-pill.syn {
  background: #f5f8fb;
  color: var(--rvs-accent);
}

.inj-pill.real {
  background: #f4f7f6;
  border-color: #c7d8d3;
  color: #386b5e;
}

.inj-pill:hover {
  border-color: #0f172a;
}

/* STEP 6: 参数范围标尺 */
.param-rulers {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.pr-row {
  display: grid;
  grid-template-columns: 145px 1fr;
  gap: 10px;
  align-items: center;
}

.pr-label {
  display: flex;
  flex-direction: column;
}

.pr-label strong {
  font-size: 11.8px;
  color: #0f172a;
}

.pr-label span {
  font-size: 10px;
  color: #64748b;
}

.pr-segments {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 5px;
}

.prs-seg {
  border: 1px solid #dbe3ec;
  border-radius: 5px;
  padding: 6px 8px;
  text-align: left;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 2px;
  background: #f8fafc;
}

.prs-seg b {
  font-size: 11px;
  color: #0f172a;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.prs-seg span {
  font-size: 10px;
  color: #475569;
}

.prs-seg.sweet { background: #f0fdfa; border-color: #99f6e4; }
.prs-seg.sweet2 { background: #eff6ff; border-color: #bfdbfe; }
.prs-seg.mask-warn { background: #fffbeb; border-color: #fde68a; }
.prs-seg.active {
  border-color: #0f766e;
  box-shadow: inset 0 0 0 1.5px #0f766e;
}

.pr-dual-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.pdb-group {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
}

/* STEP 7: 三相配对协议图 */
.proto-svg-wrap {
  width: 100%;
  overflow-x: auto;
}

.proto-svg {
  width: 100%;
  min-width: 720px;
  height: auto;
  display: block;
}

.ps-hd { font-size: 11px; font-weight: 700; fill: #1e293b; }
.ps-hd.warn { fill: #b45309; }
.ps-hd.teal { fill: #0f766e; }
.ps-on { font-size: 10.2px; font-weight: 700; fill: #0f766e; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.ps-mid { font-size: 10px; font-weight: 600; fill: #334155; }
.ps-off { font-size: 9.8px; fill: #64748b; }
.ps-stress { font-size: 10.2px; font-weight: 700; fill: #92400e; }
.ps-sub { font-size: 9.6px; fill: #475569; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.ps-formula { font-size: 11.2px; font-weight: 700; fill: #0f172a; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.ps-out { font-size: 10.2px; font-weight: 700; }
.ps-out.teal { fill: #0f766e; }
.ps-out.slate { fill: #475569; }
.ps-out.amber { fill: #b45309; }

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

/* 底部常驻总览三线表：锚定视觉重心，消除空白发散感 */
.mdw-summary-dock {
  padding-top: 4px;
}
.msd-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 8px;
  border-bottom: 1.5px solid #cbd5e1;
}
.msd-head strong {
  font-size: 12.8px;
  color: #1e293b;
}
.msd-acts {
  display: flex;
  align-items: center;
  gap: 8px;
}
.msd-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.msd-table th {
  text-align: left;
  padding: 8px 10px;
  font-size: 11px;
  font-weight: 600;
  color: #64748b;
  background: #fafbfc;
  border-bottom: 1px solid #dfe6ee;
}
.msd-table td {
  padding: 9px 10px;
  border-bottom: 1px solid #eef2f7;
  color: #1e293b;
}
.msd-table tr.victim td {
  background: #f7fbfa;
}
.msd-table tr.idle td {
  color: #94a3b8;
}
.msd-role.victim {
  color: #386b5e;
  font-weight: 700;
}
.msd-role.interferer {
  color: var(--rvs-accent);
  font-weight: 600;
}
.msd-role.idle,
.msd-muted {
  color: #94a3b8;
}
.msd-src {
  color: #475569;
  font-size: 11.2px;
}
.msd-chs {
  font-size: 11px;
  color: #526071;
}

@media (max-width: 960px) {
  .rd-strip,
  .vic-dual-lanes,
  .pr-segments,
  .bnm-header,
  .bnm-row,
  .pr-row {
    grid-template-columns: 1fr;
  }
}
</style>
