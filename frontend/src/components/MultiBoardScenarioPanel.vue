<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  contentionApi,
  type BoardData,
  type CProgramLibraryItem,
  type MultiBoardLinkSpec,
  type MultiBoardRunResponse,
  type MultiBoardScenarioTemplate,
  type MultiBoardStageResult,
  type MultiBoardStageSpec,
  type PublicDatasetMeta,
} from '../api/client'

const props = defineProps<{
  boards: BoardData[]
  defaultBoardId?: number
  programs?: CProgramLibraryItem[]
}>()

const scenarios = ref<MultiBoardScenarioTemplate[]>([])
const publicDatasets = ref<PublicDatasetMeta[]>([])
const activeScenarioKey = ref<string>('autoware_slam_pipeline')

const editableDeadlineMs = ref<number>(50)
const editableRounds = ref<number>(3)
const stages = ref<MultiBoardStageSpec[]>([])
const links = ref<MultiBoardLinkSpec[]>([])
const selectedStageId = ref<string>('')

const running = ref(false)
const errorMsg = ref('')
const runResult = ref<MultiBoardRunResponse | null>(null)
const showDatasetsDrawer = ref(false)
type MbViewLayer = 'topology' | 'gantt' | 'table'
const mbViewLayer = ref<MbViewLayer>('topology')
const pinnedMbLayers = ref<MbViewLayer[]>([])

function isMbLayerPinned(k: MbViewLayer): boolean {
  return pinnedMbLayers.value.includes(k)
}

function togglePinMbLayer(k: MbViewLayer) {
  const idx = pinnedMbLayers.value.indexOf(k)
  if (idx >= 0) pinnedMbLayers.value.splice(idx, 1)
  else pinnedMbLayers.value.push(k)
}

const onlineBoards = computed(() =>
  (props.boards || []).filter((b) => b.status === 'online' || b.status === 'busy'),
)

const PROG_SHORT_CN: Record<string, string> = {
  'builtin:disparity_sad': '双目视差滑窗计算',
  'builtin:stencil_conv2d': '二维图像卷积滤波',
  'builtin:kalman_gemm': '状态估计矩阵乘法',
  'builtin:fft_butterfly': 'FFT频谱蝶形变换',
  'builtin:bfs_csr_traverse': '稀疏图广度遍历',
  'builtin:btree_cursor_scan': 'B树索引随机查找',
  'builtin:hash_page_probe': '跨页哈希表随机探测',
  'builtin:wal_page_commit': '日志页批量内存拷贝',
  'builtin:lz_ring_compress': '环形缓冲滑动压缩',
  'builtin:packet_dma_stream': '传感器连续数据流合成',
}

function progShortTitle(progKey: string): string {
  const found = (props.programs || []).find((p) => p.key === progKey)
  if (found) return found.name.split(' ')[0]
  return PROG_SHORT_CN[progKey] || progKey.replace('builtin:', '')
}

const builtinProgOptions = computed(() => {
  const list = (props.programs || []).filter((p) => p.key.startsWith('builtin:'))
  if (list.length) return list
  return [
    { key: 'builtin:disparity_sad', name: '双目视差滑窗计算' },
    { key: 'builtin:stencil_conv2d', name: '二维图像卷积滤波' },
    { key: 'builtin:kalman_gemm', name: '状态估计矩阵乘法' },
    { key: 'builtin:bfs_csr_traverse', name: '稀疏图广度遍历' },
    { key: 'builtin:hash_page_probe', name: '跨页哈希表随机探测' },
    { key: 'builtin:btree_cursor_scan', name: 'B树索引随机查找' },
  ]
})

const currentScenarioTpl = computed(
  () => scenarios.value.find((s) => s.key === activeScenarioKey.value) || scenarios.value[0] || null,
)

function loadScenarioTemplate(tpl: MultiBoardScenarioTemplate, autoBindOnline = true) {
  activeScenarioKey.value = tpl.key
  editableDeadlineMs.value = tpl.e2e_deadline_ms
  const online = onlineBoards.value
  stages.value = tpl.stages.map((st, idx) => ({
    ...st,
    board_id:
      autoBindOnline && online.length > 0
        ? online[idx % online.length].id
        : null,
  }))
  links.value = tpl.links.map((lk) => ({ ...lk }))
  selectedStageId.value = stages.value[0]?.stage_id || ''
  // 立即进行一次轻量公开基准数字孪生即时推演，确保打开即有完整甘特与拓扑图，无需空白等待
  triggerRun(false)
}

function bindAllStagesToOnlineBoards() {
  const online = onlineBoards.value
  if (!online.length) {
    errorMsg.value = '当前无在线物理开发板，已保持公开数据集孪生模式。'
    return
  }
  stages.value = stages.value.map((st, idx) => ({
    ...st,
    board_id: online[idx % online.length].id,
  }))
}

function setAllStagesDatasetTwin() {
  stages.value = stages.value.map((st) => ({ ...st, board_id: null }))
  triggerRun(false)
}

async function triggerRun(usePhysicalBoards: boolean) {
  if (!stages.value.length) return
  errorMsg.value = ''
  running.value = true
  try {
    const payloadStages = stages.value.map((st) => ({
      ...st,
      board_id: usePhysicalBoards ? st.board_id || null : null,
    }))
    const { data } = await contentionApi.runMultiBoardScenario({
      scenario_key: activeScenarioKey.value,
      scenario_name: currentScenarioTpl.value?.name || '',
      topology_kind: currentScenarioTpl.value?.topology_kind || 'pipeline',
      e2e_deadline_ms: editableDeadlineMs.value,
      rounds: editableRounds.value,
      stages: payloadStages,
      links: links.value,
    })
    runResult.value = data
  } catch (err: any) {
    errorMsg.value = err?.response?.data?.detail || err?.message || '多板场景调度执行失败'
  } finally {
    running.value = false
  }
}

const activeStageEdit = computed(
  () => stages.value.find((s) => s.stage_id === selectedStageId.value) || stages.value[0] || null,
)

const stageResultMap = computed(() => {
  const m = new Map<string, MultiBoardStageResult>()
  for (const r of runResult.value?.stages || []) {
    m.set(r.stage_id, r)
  }
  return m
})

// ==================== 1. SVG 多板硬件与因果链 DAG 几何布局 ====================
interface DagNodeBox {
  st: MultiBoardStageSpec
  res: MultiBoardStageResult | null
  x: number
  y: number
  w: number
  h: number
  boardLabel: string
  isLive: boolean
  isBottleneck: boolean
  soloPct: number
  netPct: number
}

interface DagEdgeArrow {
  lk: MultiBoardLinkSpec
  d: string
  mx: number
  my: number
}

const dagScene = computed(() => {
  const list = stages.value
  const isForkJoin = currentScenarioTpl.value?.topology_kind === 'fork_join' && list.length >= 3
  const W = 1040
  const H = isForkJoin ? 258 : 196
  const nodeW = isForkJoin ? 260 : 252
  const nodeH = isForkJoin ? 104 : 138

  const coords: Array<{ x: number; y: number }> = isForkJoin
    ? [
        { x: 48, y: 16 },
        { x: 48, y: 138 },
        { x: 600, y: 76 },
      ]
    : [
        { x: 12, y: 30 },
        { x: 394, y: 30 },
        { x: 776, y: 30 },
      ]

  const nodes: DagNodeBox[] = list.slice(0, 3).map((st, idx) => {
    const pos = coords[idx] || { x: 24 + idx * 320, y: 30 }
    const res = stageResultMap.value.get(st.stage_id) || null
    const bFound = st.board_id ? props.boards.find((b) => b.id === st.board_id) : null
    const solo = res ? res.solo_ms : st.ref_solo_ms
    const net = res ? res.net_delay_ms : Math.max(0, st.ref_corun_ms - st.ref_solo_ms)
    const denom = Math.max(st.stage_budget_ms * 1.15, solo + net, 1)
    return {
      st,
      res,
      x: pos.x,
      y: pos.y,
      w: nodeW,
      h: nodeH,
      boardLabel: bFound ? bFound.name : '基准孪生节点',
      isLive: Boolean(bFound),
      isBottleneck: runResult.value?.bottleneck_stage_id === st.stage_id,
      soloPct: Math.min(100, Math.round((solo / denom) * 100)),
      netPct: Math.min(100 - Math.min(95, Math.round((solo / denom) * 100)), Math.round((net / denom) * 100)),
    }
  })

  const byId = new Map(nodes.map((n) => [n.st.stage_id, n]))
  const edges: DagEdgeArrow[] = []
  for (const lk of links.value) {
    const a = byId.get(lk.from_stage)
    const b = byId.get(lk.to_stage)
    if (!a || !b) continue
    const sx = a.x + a.w
    const sy = a.y + a.h / 2
    const tx = b.x
    const ty = b.y + b.h / 2
    const c1x = sx + (tx - sx) * 0.48
    const c2x = sx + (tx - sx) * 0.52
    edges.push({
      lk,
      d: `M ${sx} ${sy} C ${c1x} ${sy}, ${c2x} ${ty}, ${tx} ${ty}`,
      mx: (sx + tx) / 2,
      my: (sy + ty) / 2 - 8,
    })
  }

  return { W, H, nodes, edges }
})

// ==================== 2. SVG 端到端因果链双轨时序甘特瀑布图 ====================
const ganttScene = computed(() => {
  const res = runResult.value
  if (!res || !res.stages.length) return null
  const W = 960
  const padL = 136
  const padR = 36
  const innerW = W - padL - padR
  const maxMs = Math.max(res.e2e_deadline_ms, res.e2e_hwm_ms, res.e2e_corun_ms, 10) * 1.14
  const xOf = (ms: number) => padL + (Math.max(0, ms) / maxMs) * innerW

  const isForkJoin = res.topology_kind === 'fork_join' && res.stages.length >= 3
  const H = isForkJoin ? 168 : 132

  const ticks = [0, 0.25, 0.5, 0.75, 1].map((r) => {
    const v = maxMs * r
    return { x: xOf(v), label: `${v.toFixed(1)} ms` }
  })

  const bars = res.stages.map((st, idx) => {
    const laneOffset = isForkJoin && idx === 1 ? 24 : 0
    return {
      st,
      laneOffset,
      // Track 1: Solo
      sX: xOf(st.start_solo_ms),
      sW: Math.max(3, xOf(st.end_solo_ms) - xOf(st.start_solo_ms)),
      // Track 2: Contended (Base Solo + Contention Delta + HWM Tail)
      cBaseX: xOf(st.start_corun_ms),
      cBaseW: Math.max(3, xOf(st.start_corun_ms + st.solo_ms) - xOf(st.start_corun_ms)),
      cNetX: xOf(st.start_corun_ms + st.solo_ms),
      cNetW: Math.max(0, xOf(st.end_corun_ms) - xOf(st.start_corun_ms + st.solo_ms)),
      hwmEndX: xOf(st.end_hwm_ms),
    }
  })

  return {
    W,
    H,
    padL,
    padR,
    isForkJoin,
    ticks,
    bars,
    deadlineX: xOf(res.e2e_deadline_ms),
    soloEndX: xOf(res.e2e_solo_ms),
    corunEndX: xOf(res.e2e_corun_ms),
    hwmEndX: xOf(res.e2e_hwm_ms),
  }
})

function critColor(c: string): string {
  if (c === 'ASIL-D') return '#8b3a3a'
  if (c === 'ASIL-B') return '#2f5568'
  return '#64748b'
}

onMounted(async () => {
  try {
    const { data } = await contentionApi.getMultiBoardCatalog()
    scenarios.value = data.scenarios || []
    publicDatasets.value = data.public_datasets || []
    if (scenarios.value.length > 0) {
      loadScenarioTemplate(scenarios.value[0], true)
    }
  } catch (err: any) {
    errorMsg.value = err?.response?.data?.detail || err?.message || '加载多板场景目录失败'
  }
})

watch(
  () => props.boards.length,
  () => {
    if (stages.value.length && stages.value.every((s) => !s.board_id) && onlineBoards.value.length > 0) {
      bindAllStagesToOnlineBoards()
    }
  },
)
</script>

<template>
  <div class="mb-orchestrator">
    <!-- 1. 顶部无框场景切换与一键调度控制栏 -->
    <div class="mb-topbar">
      <div class="mbt-scenarios">
        <button
          v-for="sc in scenarios"
          :key="sc.key"
          type="button"
          class="mb-sc-tab"
          :class="{ active: activeScenarioKey === sc.key }"
          @click="loadScenarioTemplate(sc, true)"
        >
          {{ sc.name }}
        </button>
      </div>

      <div class="mbt-controls">
        <button
          type="button"
          class="mb-btn ghost"
          title="查看公开场景数据集与备注"
          @click="showDatasetsDrawer = !showDatasetsDrawer"
        >
          {{ showDatasetsDrawer ? '▾ 收起备注' : '▸ 数据集备注' }}
        </button>
        <button
          type="button"
          class="mb-btn ghost"
          title="将各阶段自动分配至当前在线物理开发板（单板自动启用分时 HIL，多板启用并发 SSH 实测）"
          @click="bindAllStagesToOnlineBoards"
        >
          绑定在线板 ({{ onlineBoards.length }})
        </button>
        <button
          type="button"
          class="mb-btn ghost"
          @click="setAllStagesDatasetTwin"
        >
          纯公开基准推演
        </button>
        <label class="mb-dl-inp" title="端到端因果链截止期 D_E2E (ms)">
          <span>D<sub>E2E</sub></span>
          <input v-model.number="editableDeadlineMs" type="number" min="10" max="500" step="5" />
          <small>ms</small>
        </label>
        <button
          type="button"
          class="mb-btn primary"
          :disabled="running"
          @click="triggerRun(true)"
        >
          {{ running ? '多节点调度实测中...' : '▶ 执行多板协同实测' }}
        </button>
      </div>
    </div>

    <div v-if="errorMsg" class="mb-err">
      <strong>提示：</strong>{{ errorMsg }}
    </div>

    <!-- 可选展开：真实公开数据集名录三线表 (默认折叠，不占视觉面积) -->
    <div v-if="showDatasetsDrawer" class="mb-datasets-drawer">
      <table class="mb-clean-table">
        <thead>
          <tr>
            <th>公开基准 / 数据集</th>
            <th>发布机构</th>
            <th>覆盖场景</th>
            <th>核心实时与争用指标</th>
            <th>开源地址</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="ds in publicDatasets" :key="ds.id">
            <td><strong>{{ ds.name }}</strong></td>
            <td>{{ ds.org }}</td>
            <td>{{ ds.domain }}</td>
            <td>{{ ds.metrics }}</td>
            <td><a :href="ds.url" target="_blank" rel="noopener">{{ ds.url }}</a></td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 2. 无框单行数字指标带 -->
    <div v-if="runResult" class="mb-kpi-band">
      <div class="mbk-item">
        <span>任务拓扑</span>
        <strong :title="currentScenarioTpl?.dataset_source">
          {{ currentScenarioTpl?.topology_kind === 'fork_join' ? '跨域分支汇聚' : '三级串行流水线' }}
        </strong>
      </div>
      <div class="mbk-item">
        <span>运行方式</span>
        <strong class="teal">{{ runResult.exec_mode_label }}</strong>
      </div>
      <div class="mbk-item">
        <span>单核端到端基线</span>
        <strong class="mono">{{ runResult.e2e_solo_ms.toFixed(2) }} ms</strong>
      </div>
      <div class="mbk-item">
        <span>并发端到端均值</span>
        <strong class="mono">
          {{ runResult.e2e_corun_ms.toFixed(2) }} ms
          <em>({{ runResult.e2e_if_ratio }}×)</em>
        </strong>
      </div>
      <div class="mbk-item">
        <span>最坏端到端耗时</span>
        <strong class="mono">{{ runResult.e2e_hwm_ms.toFixed(2) }} ms</strong>
      </div>
      <div class="mbk-item">
        <span>时限余量 ({{ editableDeadlineMs }} ms)</span>
        <strong class="mono" :class="runResult.deadline_met ? 'ok' : 'danger'">
          {{ runResult.e2e_slack_ms >= 0 ? '+' : '' }}{{ runResult.e2e_slack_ms.toFixed(2) }} ms
          {{ runResult.deadline_met ? '✓ 达标' : '✗ 超时' }}
        </strong>
      </div>
      <div class="mbk-item">
        <span>主要瓶颈节点</span>
        <strong class="warn">{{ runResult.bottleneck_stage_id }} (+{{
          stageResultMap.get(runResult.bottleneck_stage_id)?.net_delay_ms.toFixed(2) || '0'
        }} ms)</strong>
      </div>
    </div>

    <!-- 多板协同分层视图切换条（默认仅聚焦因果链节点拓扑单图，按需切换或固定时序甘特图与阶段汇总表） -->
    <div class="mb-layer-bar">
      <span class="mbl-lbl">视图层级：</span>
      <div
        v-for="tb in [
          { key: 'topology' as MbViewLayer, label: '节点拓扑与配板', show: true },
          { key: 'gantt' as MbViewLayer, label: '端到端时序甘特图', show: Boolean(ganttScene && runResult) },
          { key: 'table' as MbViewLayer, label: '阶段时限汇总表', show: Boolean(runResult?.stages?.length) },
        ].filter((x) => x.show)"
        :key="tb.key"
        class="mbl-chip"
        :class="{ active: mbViewLayer === tb.key, pinned: isMbLayerPinned(tb.key) }"
      >
        <button
          type="button"
          class="mbl-btn"
          :class="{ active: mbViewLayer === tb.key }"
          @click="mbViewLayer = tb.key"
        >
          {{ tb.label }}
        </button>
        <button
          type="button"
          class="mbl-pin"
          :class="{ on: isMbLayerPinned(tb.key) }"
          :title="isMbLayerPinned(tb.key) ? '取消固定对照' : '固定到下方同屏对照'"
          @click.stop="togglePinMbLayer(tb.key)"
        >
          {{ isMbLayerPinned(tb.key) ? '📌' : '⊕' }}
        </button>
      </div>
      <button
        v-if="pinnedMbLayers.length > 0"
        type="button"
        class="mbl-clr"
        @click="pinnedMbLayers = []"
      >
        清空固定 ({{ pinnedMbLayers.length }})
      </button>
    </div>

    <!-- 3. 图示一：交互式多板架构与跨域因果链 DAG 拓扑图 (点击任意节点即可在下方单行调参) -->
    <div v-if="mbViewLayer === 'topology' || isMbLayerPinned('topology')" class="mb-diagram-zone">
      <div class="mbd-head">
        <strong>{{ mbViewLayer !== 'topology' ? '📌 ' : '' }}多板节点映射与因果链拓扑图（点击节点可切换绑定开发板与干扰程序）</strong>
        <button
          v-if="mbViewLayer !== 'topology'"
          type="button"
          class="mbl-clr"
          @click="togglePinMbLayer('topology')"
        >
          ✕ 取消固定
        </button>
      </div>

      <svg :viewBox="`0 0 ${dagScene.W} ${dagScene.H}`" class="mb-dag-svg">
        <defs>
          <marker id="mb-arrow" markerWidth="8" markerHeight="8" refX="6.5" refY="4" orient="auto">
            <path d="M0,1 L7,4 L0,7 Z" fill="#2f5568" />
          </marker>
        </defs>

        <!-- 板间通信链路 (DDS / TSN / VirtIO) -->
        <g v-for="(ed, ei) in dagScene.edges" :key="ei">
          <path
            :d="ed.d"
            fill="none"
            stroke="#2f5568"
            stroke-width="2"
            marker-end="url(#mb-arrow)"
          />
          <rect
            :x="ed.mx - 58"
            :y="ed.my - 10"
            width="116"
            height="17"
            rx="3"
            fill="#f1f5f9"
            stroke="#cbd5e1"
            stroke-width="0.9"
          />
          <text :x="ed.mx" :y="ed.my + 2" text-anchor="middle" class="svg-ipc-txt">
            {{ ed.lk.protocol.split(' ')[0] }} · {{ ed.lk.ipc_ms }}ms
          </text>
        </g>

        <!-- 分布式板卡 / 域控制器节点 -->
        <g
          v-for="nd in dagScene.nodes"
          :key="nd.st.stage_id"
          class="svg-stage-node"
          @click="selectedStageId = nd.st.stage_id"
        >
          <rect
            :x="nd.x"
            :y="nd.y"
            :width="nd.w"
            :height="nd.h"
            rx="4"
            :fill="selectedStageId === nd.st.stage_id ? '#f3f8fb' : '#ffffff'"
            :stroke="selectedStageId === nd.st.stage_id ? '#2f5568' : nd.isBottleneck ? '#c46d56' : '#cbd5e1'"
            :stroke-width="selectedStageId === nd.st.stage_id ? 2 : 1.3"
          />
          <!-- 关键级左色带 -->
          <rect
            :x="nd.x"
            :y="nd.y"
            width="4.5"
            :height="nd.h"
            rx="2"
            :fill="critColor(nd.st.criticality)"
          />

          <!-- 节点头: ID + 角色 + 安全等级 + 频率 -->
          <text :x="nd.x + 12" :y="nd.y + 18" class="svg-nd-title">
            {{ nd.st.stage_id }} · {{ nd.st.role_code }}
          </text>
          <rect
            :x="nd.x + nd.w - 86"
            :y="nd.y + 7"
            width="44"
            height="15"
            rx="2.5"
            :fill="critColor(nd.st.criticality)"
          />
          <text :x="nd.x + nd.w - 64" :y="nd.y + 17.5" text-anchor="middle" class="svg-crit-txt">
            {{ nd.st.criticality }}
          </text>
          <text :x="nd.x + nd.w - 10" :y="nd.y + 18" text-anchor="end" class="svg-hz-txt">
            {{ nd.st.rate_hz }}Hz
          </text>

          <!-- 物理板卡绑定指示 + C0 受测内核 -->
          <circle
            :cx="nd.x + 15"
            :cy="nd.y + 34"
            r="3.8"
            :fill="nd.isLive ? '#2e6b5e' : '#94a3b8'"
          />
          <text :x="nd.x + 24" :y="nd.y + 37.5" class="svg-board-txt" :class="{ live: nd.isLive }">
            {{ nd.boardLabel }}
          </text>
          <text :x="nd.x + nd.w - 10" :y="nd.y + 37.5" text-anchor="end" class="svg-prog-txt">
            {{ progShortTitle(nd.st.prog_key) }} ({{ nd.st.compile_flags }})
          </text>

          <!-- 4 核微缩负载示意格 (C0 受测 + C1..C3 并发背景负载) -->
          <g :transform="`translate(${nd.x + 12}, ${nd.y + 47})`">
            <rect x="0" y="0" width="54" height="15" rx="2" fill="#2f5568" />
            <text x="27" y="10.5" text-anchor="middle" class="svg-core-pill">C0 被测</text>
            <g v-for="ci in 3" :key="ci" :transform="`translate(${58 + (ci - 1) * 60}, 0)`">
              <rect x="0" y="0" width="56" height="15" rx="2" fill="#edf2f7" />
              <rect
                x="0"
                y="0"
                :width="Math.round((56 * nd.st.bg_intensity_pct) / 100)"
                height="15"
                rx="2"
                fill="#d8b4a6"
              />
              <text x="28" y="10.5" text-anchor="middle" class="svg-core-bg">
                C{{ ci }} {{ nd.st.bg_intensity_pct }}%
              </text>
            </g>
          </g>

          <!-- 阶段预算水位条 (Solo + ΔT Contention vs Budget) -->
          <g :transform="`translate(${nd.x + 12}, ${nd.y + 72})`">
            <rect x="0" y="0" :width="nd.w - 24" height="10" rx="2" fill="#edf2f7" />
            <rect
              x="0"
              y="0"
              :width="((nd.w - 24) * nd.soloPct) / 100"
              height="10"
              rx="2"
              fill="#2f5568"
            />
            <rect
              :x="((nd.w - 24) * nd.soloPct) / 100"
              y="0"
              :width="((nd.w - 24) * nd.netPct) / 100"
              height="10"
              fill="#c46d56"
            />
            <text x="0" y="23" class="svg-lat-txt">
              单核 {{ (nd.res?.solo_ms ?? nd.st.ref_solo_ms).toFixed(1) }}ms →
              并发 {{ (nd.res?.corun_ms ?? nd.st.ref_corun_ms).toFixed(1) }}ms
            </text>
            <text :x="nd.w - 24" y="23" text-anchor="end" class="svg-lat-txt" :class="{ warn: nd.res && !nd.res.budget_met }">
              预算 {{ nd.st.stage_budget_ms }}ms
            </text>
          </g>
        </g>
      </svg>

      <!-- 选中节点的单行无框参数编辑条 -->
      <div v-if="activeStageEdit" class="mb-node-editor">
        <span class="mne-badge">{{ activeStageEdit.stage_id }} · {{ activeStageEdit.title }}</span>
        <label>
          <span>执行节点</span>
          <select v-model="activeStageEdit.board_id" class="mb-sel">
            <option :value="null">公开数据集孪生基线</option>
            <option v-for="b in boards" :key="b.id" :value="b.id">
              {{ b.name }} ({{ b.status }})
            </option>
          </select>
        </label>
        <label>
          <span>C0 受测核程序</span>
          <select v-model="activeStageEdit.prog_key" class="mb-sel">
            <option v-for="p in builtinProgOptions" :key="p.key" :value="p.key">
              {{ p.name.split(' ')[0] }}
            </option>
          </select>
        </label>
        <label>
          <span>GCC</span>
          <select v-model="activeStageEdit.compile_flags" class="mb-sel mono">
            <option value="-O0">-O0</option>
            <option value="-O1">-O1</option>
            <option value="-O2">-O2</option>
            <option value="-O3">-O3</option>
            <option value="-Os">-Os</option>
          </select>
        </label>
        <label>
          <span>背景干扰程序</span>
          <select v-model="activeStageEdit.bg_profile" class="mb-sel">
            <option value="dma_stream">主存连续带宽 + 共享缓存写入</option>
            <option value="map_tlb_row">TLB 跨页表访问 + DRAM 跨行冲突</option>
            <option value="cockpit_heavy">主存带宽 + TLB跨页 + DRAM跨行</option>
            <option value="coherency_lock">多核原子锁总线争用</option>
            <option value="light_cache">单核轻量共享缓存写入</option>
          </select>
        </label>
        <label>
          <span>干扰强度 {{ activeStageEdit.bg_intensity_pct }}%</span>
          <input
            v-model.number="activeStageEdit.bg_intensity_pct"
            type="range"
            min="0"
            max="100"
            step="5"
            class="mb-range"
          />
        </label>
      </div>
    </div>

    <!-- 4. 图示二：端到端因果链双轨时序甘特瀑布图与截止期红线（按需切换或固定对照） -->
    <div
      v-if="ganttScene && runResult && (mbViewLayer === 'gantt' || isMbLayerPinned('gantt'))"
      class="mb-diagram-zone"
    >
      <div class="mbd-head">
        <strong>{{ mbViewLayer !== 'gantt' ? '📌 ' : '' }}端到端因果链时序甘特图（单核理想链路 vs 多核争用链路）</strong>
        <div class="mb-gantt-legend">
          <span><i class="g-sw solo" />单核计算耗时</span>
          <span><i class="g-sw net" />多核共享存储争用延时 (+ΔT)</span>
          <span><i class="g-sw hwm" />最坏抖动上界</span>
          <span><i class="g-sw dl" />端到端截止期 D<sub>E2E</sub></span>
          <button
            v-if="mbViewLayer !== 'gantt'"
            type="button"
            class="mbl-clr"
            @click="togglePinMbLayer('gantt')"
          >
            ✕ 取消固定
          </button>
        </div>
      </div>

      <svg :viewBox="`0 0 ${ganttScene.W} ${ganttScene.H}`" class="mb-gantt-svg">
        <defs>
          <pattern id="mb-hatch" width="6" height="6" patternTransform="rotate(45 0 0)" patternUnits="userSpaceOnUse">
            <rect width="6" height="6" fill="#c46d56" />
            <line x1="0" y1="0" x2="0" y2="6" stroke="#d98a74" stroke-width="3" />
          </pattern>
        </defs>

        <!-- 时间刻度网格 -->
        <g v-for="(tk, ti) in ganttScene.ticks" :key="ti">
          <line :x1="tk.x" y1="14" :x2="tk.x" :y2="ganttScene.H - 22" stroke="#edf2f7" stroke-width="1" />
          <text :x="tk.x" :y="ganttScene.H - 6" text-anchor="middle" class="svg-axis-txt">
            {{ tk.label }}
          </text>
        </g>

        <!-- 轨道标签 -->
        <text x="10" y="39" class="svg-track-lbl">单核理想链路</text>
        <text x="10" :y="ganttScene.isForkJoin ? 94 : 84" class="svg-track-lbl">多核争用链路</text>

        <!-- Track 1: Solo 理想无争用链 -->
        <g v-for="b in ganttScene.bars" :key="'gs-' + b.st.stage_id">
          <rect
            :x="b.sX"
            :y="24 + (b.laneOffset ? 13 : 0)"
            :width="b.sW"
            :height="b.laneOffset ? 12 : 20"
            rx="2"
            fill="#3d6b66"
            fill-opacity="0.86"
          />
          <text
            v-if="b.sW > 30"
            :x="b.sX + b.sW / 2"
            :y="37 + (b.laneOffset ? 11 : 0)"
            text-anchor="middle"
            class="svg-bar-lbl"
          >
            {{ b.st.stage_id }} {{ b.st.solo_ms.toFixed(1) }}ms
          </text>
        </g>

        <!-- Track 2: 多核/跨域争用实测链 -->
        <g v-for="b in ganttScene.bars" :key="'gc-' + b.st.stage_id">
          <rect
            :x="b.cBaseX"
            :y="68 + b.laneOffset"
            :width="b.cBaseW"
            height="20"
            rx="2"
            fill="#2f5568"
          />
          <rect
            v-if="b.cNetW > 0.5"
            :x="b.cNetX"
            :y="68 + b.laneOffset"
            :width="b.cNetW"
            height="20"
            fill="url(#mb-hatch)"
          />
          <!-- HWM 尾部触须 -->
          <line
            :x1="b.cNetX + b.cNetW"
            :y1="78 + b.laneOffset"
            :x2="b.hwmEndX"
            :y2="78 + b.laneOffset"
            stroke="#8b3a3a"
            stroke-width="1.8"
          />
          <line
            :x1="b.hwmEndX"
            :y1="72 + b.laneOffset"
            :x2="b.hwmEndX"
            :y2="84 + b.laneOffset"
            stroke="#8b3a3a"
            stroke-width="2"
          />
          <text
            v-if="b.cBaseW + b.cNetW > 42"
            :x="b.cBaseX + (b.cBaseW + b.cNetW) / 2"
            :y="81.5 + b.laneOffset"
            text-anchor="middle"
            class="svg-bar-lbl"
          >
            {{ b.st.stage_id }} {{ b.st.corun_ms.toFixed(1) }}ms (+{{ b.st.net_delay_ms.toFixed(1) }})
          </text>
        </g>

        <!-- 端到端截止时限红线 D_E2E -->
        <line
          :x1="ganttScene.deadlineX"
          y1="12"
          :x2="ganttScene.deadlineX"
          :y2="ganttScene.H - 22"
          stroke="#991b1b"
          stroke-width="2"
          stroke-dasharray="5 3"
        />
        <rect
          :x="ganttScene.deadlineX - 46"
          y="4"
          width="92"
          height="15"
          rx="2.5"
          fill="#991b1b"
        />
        <text :x="ganttScene.deadlineX" y="14.5" text-anchor="middle" class="svg-dl-tag">
          截止期 {{ editableDeadlineMs }}ms
        </text>
      </svg>
    </div>

    <!-- 5. 紧凑三线表：各节点实板/孪生指标汇总（按需切换或固定对照） -->
    <div
      v-if="runResult?.stages?.length && (mbViewLayer === 'table' || isMbLayerPinned('table'))"
      class="mb-table-zone"
    >
      <div
        v-if="mbViewLayer !== 'table'"
        style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; font-size: 12px; color: #1e293b"
      >
        <strong>📌 阶段时限与争用延时汇总表</strong>
        <button type="button" class="mbl-clr" @click="togglePinMbLayer('table')">✕ 取消固定</button>
      </div>
      <table class="mb-clean-table">
        <thead>
          <tr>
            <th>节点</th>
            <th>关键级 / 频率</th>
            <th>绑定节点来源</th>
            <th>被测程序 (GCC)</th>
            <th>单核基线</th>
            <th>并发耗时</th>
            <th>争用延时 +ΔT</th>
            <th>最坏耗时</th>
            <th>阶段预算</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="st in runResult.stages"
            :key="st.stage_id"
            :class="{ selected: selectedStageId === st.stage_id }"
            @click="selectedStageId = st.stage_id"
          >
            <td class="mono"><strong>{{ st.stage_id }}</strong> · {{ st.role_code }}</td>
            <td class="mono">{{ st.criticality }} · {{ st.rate_hz }}Hz</td>
            <td>
              <span :class="st.exec_source === 'live_board' ? 'ok' : 'muted'">
                {{ st.exec_source === 'live_board' ? `● ${st.board_name}` : '○ 公开基准孪生' }}
              </span>
            </td>
            <td>{{ progShortTitle(st.prog_key) }} <code class="mono">{{ st.compile_flags }}</code></td>
            <td class="mono">{{ st.solo_ms.toFixed(2) }} ms</td>
            <td class="mono">{{ st.corun_ms.toFixed(2) }} ms ({{ st.if_ratio }}×)</td>
            <td class="mono warn">+{{ st.net_delay_ms.toFixed(2) }} ms</td>
            <td class="mono"><strong>{{ st.hwm_ms.toFixed(2) }} ms</strong></td>
            <td class="mono" :class="st.budget_met ? 'ok' : 'danger'">
              {{ st.stage_budget_ms }} ms {{ st.budget_met ? '✓' : '✗ 超限' }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.mb-orchestrator {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 14px 22px 24px;
  background: #ffffff;
  color: #1e293b;
}

.mb-layer-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  padding: 6px 10px;
  background: #f8fafc;
  border: 1px solid #dce4ec;
  border-radius: 3px;
}
.mbl-lbl {
  font-size: 11.5px;
  font-weight: 700;
  color: #475569;
}
.mbl-chip {
  display: inline-flex;
  align-items: stretch;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  background: #ffffff;
  overflow: hidden;
}
.mbl-chip.active { border-color: var(--rvs-accent, #2f5568); }
.mbl-btn {
  background: transparent;
  border: none;
  padding: 4px 10px;
  font-size: 12px;
  font-weight: 700;
  color: #1e293b;
  cursor: pointer;
}
.mbl-btn:hover { background: #f1f5f9; }
.mbl-btn.active { background: var(--rvs-accent, #2f5568); color: #ffffff; }
.mbl-pin {
  background: #f8fafc;
  border: none;
  border-left: 1px solid #e2e8f0;
  padding: 2px 6px;
  font-size: 10px;
  color: #64748b;
  cursor: pointer;
}
.mbl-pin:hover { color: var(--rvs-accent, #2f5568); background: #ffffff; }
.mbl-pin.on { background: #eaf3f0; color: var(--rvs-accent, #2f5568); font-weight: 700; }
.mbl-clr {
  margin-left: auto;
  background: #ffffff;
  border: 1px solid #cbd5e1;
  color: #475569;
  padding: 3px 8px;
  border-radius: 2px;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}

.mb-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  border-bottom: 1px solid #e2e8f0;
  padding-bottom: 8px;
}

.mbt-scenarios {
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
}

.mb-sc-tab {
  border: none;
  background: transparent;
  border-bottom: 2px solid transparent;
  padding: 5px 2px 8px;
  font-size: 13px;
  font-weight: 600;
  color: #64748b;
  cursor: pointer;
}

.mb-sc-tab:hover {
  color: #0f172a;
}

.mb-sc-tab.active {
  color: #0f172a;
  font-weight: 700;
  border-bottom-color: var(--rvs-accent);
}

.mbt-controls {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
}

.mb-btn {
  border: none;
  border-radius: 4px;
  font-size: 12px;
  font-weight: 600;
  padding: 5px 11px;
  cursor: pointer;
}

.mb-btn.ghost {
  background: #edf2f7;
  color: #334155;
}

.mb-btn.ghost:hover {
  background: #e2e8f0;
}

.mb-btn.primary {
  background: var(--rvs-accent);
  color: #ffffff;
}

.mb-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.mb-dl-inp {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  background: #edf2f7;
  padding: 3px 8px;
  border-radius: 4px;
  font-size: 11.8px;
  font-weight: 600;
}

.mb-dl-inp input {
  width: 48px;
  border: none;
  background: transparent;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-weight: 700;
  color: #0f172a;
  text-align: right;
  outline: none;
}

.mb-err {
  padding: 6px 10px;
  background: #fef2f2;
  border-left: 3px solid #b91c1c;
  color: #991b1b;
  font-size: 12px;
}

.mb-kpi-band {
  display: flex;
  flex-wrap: wrap;
  gap: 0;
  padding: 4px 0 8px;
  border-bottom: 1px solid #e2e8f0;
}

.mbk-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-right: 16px;
  margin-right: 16px;
  border-right: 1px solid #e2e8f0;
}

.mbk-item:last-child {
  border-right: none;
  margin-right: 0;
}

.mbk-item span {
  font-size: 10.8px;
  color: #64748b;
}

.mbk-item strong {
  font-size: 13px;
  color: #0f172a;
}

.mbk-item em {
  font-style: normal;
  font-size: 11.5px;
  color: #64748b;
}

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.teal,
.ok {
  color: #2e6b5e !important;
}

.warn {
  color: #b45309 !important;
}

.danger {
  color: #b91c1c !important;
}

.muted {
  color: #64748b;
}

.mb-diagram-zone {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-bottom: 10px;
  border-bottom: 1px solid #e2e8f0;
}

.mbd-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 12.5px;
}

.mbd-src {
  font-size: 11.2px;
  color: #64748b;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.mb-dag-svg,
.mb-gantt-svg {
  width: 100%;
  height: auto;
  background: #fbfdff;
  border-radius: 4px;
}

.svg-stage-node {
  cursor: pointer;
}

.svg-nd-title {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.2px;
  font-weight: 700;
  fill: #0f172a;
}

.svg-crit-txt {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 9.2px;
  font-weight: 700;
  fill: #ffffff;
}

.svg-hz-txt {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 9.8px;
  fill: #64748b;
}

.svg-board-txt {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10px;
  fill: #64748b;
}

.svg-board-txt.live {
  fill: #1f5447;
  font-weight: 700;
}

.svg-prog-txt {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 9.6px;
  fill: #334155;
}

.svg-core-pill {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 8.8px;
  font-weight: 700;
  fill: #ffffff;
}

.svg-core-bg {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 8.8px;
  font-weight: 600;
  fill: #334155;
}

.svg-lat-txt {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 9.5px;
  fill: #334155;
}

.svg-lat-txt.warn {
  fill: #b91c1c;
  font-weight: 700;
}

.svg-ipc-txt {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 9.4px;
  font-weight: 700;
  fill: var(--rvs-accent);
}

.mb-node-editor {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding: 6px 10px;
  background: #f8fafc;
  border-left: 3px solid var(--rvs-accent);
  font-size: 11.8px;
}

.mne-badge {
  font-weight: 700;
  color: #1e3a4c;
  margin-right: 4px;
}

.mb-node-editor label {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: #475569;
}

.mb-sel {
  border: none;
  background: #edf2f7;
  color: #0f172a;
  font-size: 11.6px;
  font-weight: 600;
  padding: 3px 7px;
  border-radius: 3px;
}

.mb-range {
  width: 84px;
  accent-color: var(--rvs-accent);
}

.mb-gantt-legend {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 11.2px;
  color: #475569;
}

.g-sw {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 2px;
  margin-right: 4px;
  vertical-align: middle;
}

.g-sw.solo {
  background: var(--rvs-accent);
}

.g-sw.net {
  background: #c46d56;
}

.g-sw.hwm {
  width: 3px;
  background: #8b3a3a;
}

.g-sw.dl {
  width: 2px;
  border-left: 2px dashed #991b1b;
}

.svg-track-lbl {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10.2px;
  font-weight: 700;
  fill: #334155;
}

.svg-bar-lbl {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 9.6px;
  font-weight: 700;
  fill: #ffffff;
}

.svg-axis-txt {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 9.5px;
  fill: #64748b;
}

.svg-dl-tag {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 9.4px;
  font-weight: 700;
  fill: #ffffff;
}

.mb-clean-table {
  width: 100%;
  border-collapse: collapse;
  border-top: 1.5px solid #334155;
  border-bottom: 1.5px solid #334155;
  font-size: 11.8px;
}

.mb-clean-table thead th {
  text-align: left;
  padding: 6px 8px;
  font-weight: 700;
  color: #334155;
  border-bottom: 1px solid #94a3b8;
  white-space: nowrap;
}

.mb-clean-table tbody td {
  padding: 6px 8px;
  border-bottom: 1px solid #eef2f6;
}

.mb-clean-table tbody tr {
  cursor: pointer;
}

.mb-clean-table tbody tr.selected {
  background: #f1f6f9;
}

.mb-clean-table a {
  color: var(--rvs-accent);
  font-size: 11px;
}
</style>
