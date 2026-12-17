<script setup lang="ts">
import { computed, ref } from 'vue'
import type { PmuResourceTopology, PmuResourceNode } from '../api/client'

const props = defineProps<{
  topology: PmuResourceTopology
  title?: string
}>()

const rightView = ref<'pmu_bars' | 'tx_tree'>('tx_tree')

function sevColor(sev?: string): string {
  if (sev === 'unacceptable') return '#dc2626'
  if (sev === 'tolerable') return '#d97706'
  return '#16a34a'
}

function resOf(key: string): PmuResourceNode {
  return (
    props.topology.resources?.[key] || {
      id: key,
      name: key,
      role: 'T',
      usage_pct: 0,
      visitors: [],
      is_contended: false,
      is_first_bottleneck: false,
      severity: 'acceptable',
      severity_label: '低争用',
      metric_summary: '',
    }
  )
}

function hasPathEdge(initId: string, nodeKey: string): boolean {
  const tr = props.topology.transactions.find((t) => t.initiator === initId)
  return Boolean(tr && tr.nodes.includes(nodeKey))
}

// 发起端 X 中心坐标 (5 列: cpu0, cpu1, cpu2, cpu3, dma0)
const initBoxes = computed(() => {
  const xs = [18, 126, 234, 342, 452]
  return props.topology.initiators.slice(0, 5).map((item, idx) => ({
    ...item,
    x: xs[idx] ?? 18 + idx * 108,
    y: 52,
    w: 98,
    h: 54,
    cx: (xs[idx] ?? 18 + idx * 108) + 49,
  }))
})

// 事务路径交集树节点坐标 (仿分支事务图结构)
const treeLayout = computed(() => {
  const activeTx = props.topology.transactions
  const cols = activeTx.length || 1
  const W = 500
  const span = Math.min(115, (W - 60) / Math.max(1, cols))
  const startX = W / 2 - ((cols - 1) * span) / 2

  const initNodes = activeTx.map((tr, idx) => ({
    ...tr,
    x: startX + idx * span,
    y: 28,
  }))

  const sharedPos: Record<string, { x: number; y: number; label: string }> = {
    tlb: { x: 118, y: 92, label: 'tlb (页表)' },
    bus1: { x: 250, y: 92, label: 'bus₁ (一致性总线)' },
    llc: { x: 250, y: 148, label: 'llc (共享缓存)' },
    bus2: { x: 250, y: 204, label: 'bus₂ (主存总线)' },
    mem1: { x: 165, y: 260, label: 'mem₁ (存储体1)' },
    mem2: { x: 335, y: 260, label: 'mem₂ (存储体2)' },
    io_periph: { x: 438, y: 260, label: 'io (外设)' },
  }

  const edges: Array<{ x1: number; y1: number; x2: number; y2: number; color: string }> = []
  for (const it of initNodes) {
    const stroke = it.kind === 'NSI' ? '#2563eb' : it.initiator === 'cpu0' ? '#991b1b' : '#dc2626'
    let prevX = it.x
    let prevY = it.y + 15
    for (const nd of it.nodes) {
      const target = sharedPos[nd]
      if (!target) continue
      edges.push({
        x1: prevX,
        y1: prevY,
        x2: target.x,
        y2: target.y - 14,
        color: stroke,
      })
      prevX = target.x
      prevY = target.y + 14
    }
  }

  const activeNodeKeys = Array.from(new Set(activeTx.flatMap((t) => t.nodes))).filter((k) => sharedPos[k])
  const compBoxes = activeNodeKeys.map((k) => ({
    key: k,
    ...sharedPos[k],
    res: resOf(k),
  }))

  return { W, H: 292, initNodes, compBoxes, edges }
})
</script>

<template>
  <div class="pmu-topo-card card">
    <div class="pt-head">
      <div>
        <h4>{{ title || 'HEM / PMU 共享存储资源占用与主从争用路径图' }}</h4>
        <p class="pt-sub">
          <span class="mode-tag" :class="topology.pmu_mode">{{ topology.pmu_mode_label }}</span>
          <span class="ch-tag">{{ topology.channel_classification }}</span>
          <span v-if="topology.first_bottleneck && topology.first_bottleneck !== 'none'" class="bn-tag">
            首交争用瓶颈：<code>{{ topology.first_bottleneck }}</code>
          </span>
        </p>
      </div>

      <div class="legend-inline">
        <span><i class="swatch si"></i>主动核心 (SI)</span>
        <span><i class="swatch nsi"></i>外设 DMA (NSI)</span>
        <span><i class="swatch bus"></i>互连总线</span>
        <span><i class="swatch tgt"></i>目标资源 (T)</span>
      </div>
    </div>

    <div class="pt-grid">
      <!-- ===== 左图：主从总线架构与各资源 PMU 实时使用率框图 ===== -->
      <div class="arch-box">
        <div class="sub-bar">
          <strong>片上主从总线架构与各组件资源使用率</strong>
          <small>框内进度条为并发期资源争用饱和度</small>
        </div>

        <svg viewBox="0 0 568 356" class="arch-svg">
          <defs>
            <marker id="arrDark" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5.5" markerHeight="5.5" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#334155" />
            </marker>
            <marker id="arrHot" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5.5" markerHeight="5.5" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#dc2626" />
            </marker>
          </defs>

          <!-- 顶层可选 MMU/TLB 共享目标 -->
          <g transform="translate(18, 6)">
            <rect
              width="256"
              height="32"
              rx="2"
              :fill="resOf('tlb').is_contended ? '#e2e8f0' : '#f1f5f9'"
              :stroke="resOf('tlb').is_contended ? '#b91c1c' : '#475569'"
              :stroke-width="resOf('tlb').is_contended ? 2 : 1.4"
            />
            <text x="10" y="14" font-size="10.5" font-weight="700" fill="#0f172a">
              MMU / TLB 页表目标 · {{ resOf('tlb').usage_pct }}%
            </text>
            <text x="10" y="26" font-size="9.2" fill="#475569">{{ resOf('tlb').metric_summary }}</text>
            <rect x="182" y="9" width="64" height="7" rx="1.5" fill="#cbd5e1" />
            <rect
              x="182"
              y="9"
              :width="Math.min(64, (resOf('tlb').usage_pct / 100) * 64)"
              height="7"
              rx="1.5"
              :fill="sevColor(resOf('tlb').severity)"
            />
          </g>

          <!-- 发起端行：4 个红框 Smart Initiator (cpu0..cpu3) + 1 个蓝框 Non-Smart Initiator (dma0) -->
          <g v-for="ib in initBoxes" :key="ib.id">
            <!-- 若访问 TLB 则向上连线 -->
            <line
              v-if="ib.active && hasPathEdge(ib.id, 'tlb')"
              :x1="ib.cx"
              :y1="ib.y"
              :x2="Math.min(250, ib.cx)"
              y2="38"
              stroke="#b91c1c"
              stroke-width="1.6"
              marker-end="url(#arrHot)"
            />

            <rect
              :x="ib.x"
              :y="ib.y"
              :width="ib.w"
              :height="ib.h"
              rx="2"
              :fill="!ib.active ? '#f8fafc' : ib.kind === 'NSI' ? '#dbeafe' : '#fee2e2'"
              :stroke="!ib.active ? '#94a3b8' : ib.kind === 'NSI' ? '#1d4ed8' : '#b91c1c'"
              :stroke-width="ib.active ? 1.8 : 1.2"
              :stroke-dasharray="ib.active ? 'none' : '4 2'"
            />
            <text :x="ib.cx" :y="ib.y + 17" text-anchor="middle" font-size="11.5" font-weight="700" fill="#0f172a">
              {{ ib.label }}
            </text>
            <text :x="ib.cx" :y="ib.y + 32" text-anchor="middle" font-size="9.3" fill="#334155">
              {{ ib.kind === 'NSI' ? 'non-smart init.' : 'smart initiator' }}
            </text>
            <text :x="ib.cx" :y="ib.y + 46" text-anchor="middle" font-size="8.6" font-weight="600" :fill="ib.active ? '#1e293b' : '#94a3b8'">
              {{ ib.sub.replace(/\s*\(Smart Initiator\)/, '').replace(/\s*\(NSI\)/, '') }}
            </text>

            <!-- 发起端向下连接 bus1 (SI) 或直连 bus2 (NSI DMA) -->
            <line
              v-if="ib.active && ib.kind === 'SI'"
              :x1="ib.cx"
              :y1="ib.y + ib.h"
              :x2="ib.cx"
              y2="132"
              :stroke="ib.id === 'cpu0' ? '#991b1b' : '#dc2626'"
              stroke-width="2"
              marker-end="url(#arrHot)"
            />
            <line
              v-if="ib.active && ib.kind === 'NSI'"
              :x1="ib.cx"
              :y1="ib.y + ib.h"
              :x2="ib.cx"
              y2="236"
              stroke="#1d4ed8"
              stroke-width="2"
              marker-end="url(#arrDark)"
            />
          </g>

          <!-- 第一层白框互连总线 bus1 (一致性与缓存互连总线) -->
          <g transform="translate(18, 134)">
            <rect
              width="422"
              height="34"
              rx="2"
              fill="#ffffff"
              :stroke="resOf('bus1').is_contended ? '#b91c1c' : '#1e293b'"
              :stroke-width="resOf('bus1').is_first_bottleneck ? 2.6 : 1.7"
            />
            <text x="12" y="15" font-size="11" font-weight="700" fill="#0f172a">
              {{ resOf('bus1').name }}
              <tspan v-if="resOf('bus1').is_first_bottleneck" fill="#b91c1c"> [★ 首交争用点]</tspan>
            </text>
            <text x="12" y="28" font-size="9.5" fill="#475569">
              {{ resOf('bus1').metric_summary }} · 并发访问源: {{ resOf('bus1').visitors.join(', ') || '无' }}
            </text>
            <rect x="316" y="10" width="94" height="10" rx="2" fill="#e2e8f0" />
            <rect
              x="316"
              y="10"
              :width="Math.min(94, (resOf('bus1').usage_pct / 100) * 94)"
              height="10"
              rx="2"
              :fill="sevColor(resOf('bus1').severity)"
            />
            <text x="363" y="29" text-anchor="middle" font-size="9.2" font-weight="700" :fill="sevColor(resOf('bus1').severity)">
              负载 {{ resOf('bus1').usage_pct }}%
            </text>
          </g>

          <!-- bus1 -> 共享末级缓存 LLC Target (灰框) -->
          <line x1="228" y1="168" x2="228" y2="184" stroke="#334155" stroke-width="2" marker-end="url(#arrDark)" />
          <g transform="translate(88, 186)">
            <rect
              width="280"
              height="36"
              rx="2"
              fill="#e2e8f0"
              :stroke="resOf('llc').is_contended ? '#b91c1c' : '#334155'"
              :stroke-width="resOf('llc').is_contended ? 2.2 : 1.6"
            />
            <text x="12" y="15" font-size="11" font-weight="700" fill="#0f172a">
              {{ resOf('llc').name }} (target)
            </text>
            <text x="12" y="29" font-size="9.5" fill="#334155">{{ resOf('llc').metric_summary }}</text>
            <rect x="192" y="9" width="76" height="9" rx="2" fill="#cbd5e1" />
            <rect
              x="192"
              y="9"
              :width="Math.min(76, (resOf('llc').usage_pct / 100) * 76)"
              height="9"
              rx="2"
              :fill="sevColor(resOf('llc').severity)"
            />
            <text x="230" y="29" text-anchor="middle" font-size="9.2" font-weight="700" :fill="sevColor(resOf('llc').severity)">
              争用度 {{ resOf('llc').usage_pct }}%
            </text>
          </g>

          <!-- LLC -> 第二层白框总线 bus2 (主存控制器队列总线) -->
          <line x1="228" y1="222" x2="228" y2="236" stroke="#334155" stroke-width="2" marker-end="url(#arrDark)" />
          <g transform="translate(18, 238)">
            <rect
              width="532"
              height="34"
              rx="2"
              fill="#ffffff"
              :stroke="resOf('bus2').is_contended ? '#b91c1c' : '#1e293b'"
              :stroke-width="resOf('bus2').is_contended ? 2.1 : 1.6"
            />
            <text x="12" y="15" font-size="11" font-weight="700" fill="#0f172a">
              {{ resOf('bus2').name }}
            </text>
            <text x="12" y="28" font-size="9.5" fill="#475569">
              {{ resOf('bus2').metric_summary }} · 穿越事务源: {{ resOf('bus2').visitors.join(', ') || '无' }}
            </text>
            <rect x="422" y="10" width="96" height="10" rx="2" fill="#e2e8f0" />
            <rect
              x="422"
              y="10"
              :width="Math.min(96, (resOf('bus2').usage_pct / 100) * 96)"
              height="10"
              rx="2"
              :fill="sevColor(resOf('bus2').severity)"
            />
            <text x="470" y="29" text-anchor="middle" font-size="9.2" font-weight="700" :fill="sevColor(resOf('bus2').severity)">
              队列 {{ resOf('bus2').usage_pct }}%
            </text>
          </g>

          <!-- 底层灰框 Target 组件：mem1, mem2, io/pcie -->
          <line x1="138" y1="272" x2="138" y2="292" stroke="#334155" stroke-width="1.8" marker-end="url(#arrDark)" />
          <line x1="398" y1="272" x2="398" y2="292" stroke="#334155" stroke-width="1.8" marker-end="url(#arrDark)" />

          <g transform="translate(18, 294)">
            <rect
              width="246"
              height="52"
              rx="2"
              fill="#e2e8f0"
              :stroke="resOf('mem1').is_contended ? '#b91c1c' : '#475569'"
              :stroke-width="resOf('mem1').is_contended ? 2 : 1.5"
            />
            <text x="10" y="16" font-size="10.8" font-weight="700" fill="#0f172a">
              mem₁: DRAM 存储体与行缓冲 (target)
            </text>
            <text x="10" y="30" font-size="9.4" fill="#334155">{{ resOf('mem1').metric_summary }}</text>
            <rect x="10" y="37" width="155" height="7" rx="1.5" fill="#cbd5e1" />
            <rect
              x="10"
              y="37"
              :width="Math.min(155, (resOf('mem1').usage_pct / 100) * 155)"
              height="7"
              rx="1.5"
              :fill="sevColor(resOf('mem1').severity)"
            />
            <text x="174" y="44" font-size="9.5" font-weight="700" :fill="sevColor(resOf('mem1').severity)">
              {{ resOf('mem1').usage_pct }}%
            </text>
          </g>

          <g transform="translate(284, 294)">
            <rect
              width="266"
              height="52"
              rx="2"
              fill="#e2e8f0"
              :stroke="resOf('mem2').is_contended ? '#b91c1c' : '#475569'"
              :stroke-width="resOf('mem2').is_contended ? 2 : 1.5"
            />
            <text x="10" y="16" font-size="10.8" font-weight="700" fill="#0f172a">
              mem₂ / pcie: 存储体 2 与外设目标 (target)
            </text>
            <text x="10" y="30" font-size="9.4" fill="#334155">{{ resOf('mem2').metric_summary }}</text>
            <rect x="10" y="37" width="165" height="7" rx="1.5" fill="#cbd5e1" />
            <rect
              x="10"
              y="37"
              :width="Math.min(165, (resOf('mem2').usage_pct / 100) * 165)"
              height="7"
              rx="1.5"
              :fill="sevColor(resOf('mem2').severity)"
            />
            <text x="184" y="44" font-size="9.5" font-weight="700" :fill="sevColor(resOf('mem2').severity)">
              {{ resOf('mem2').usage_pct }}%
            </text>
          </g>
        </svg>
      </div>

      <!-- ===== 右侧：并发事务截断交集树 + PMU 硬件计数器 Solo vs Co-Run 对比 ===== -->
      <div class="right-col">
        <div class="sub-tabs">
          <button :class="{ active: rightView === 'tx_tree' }" @click="rightView = 'tx_tree'">
            并发事务路径与共享交集树
          </button>
          <button :class="{ active: rightView === 'pmu_bars' }" @click="rightView = 'pmu_bars'">
            PMU 计数器 Solo vs 并发对比
          </button>
        </div>

        <!-- 视图 1：分支事务图 & shared(tc) 交集 -->
        <div v-if="rightView === 'tx_tree'" class="tx-panel">
          <svg :viewBox="`0 0 ${treeLayout.W} ${treeLayout.H}`" class="tree-svg">
            <line
              v-for="(ed, ei) in treeLayout.edges"
              :key="ei"
              :x1="ed.x1"
              :y1="ed.y1"
              :x2="ed.x2"
              :y2="ed.y2"
              :stroke="ed.color"
              stroke-width="1.6"
              stroke-dasharray="3 2"
              marker-end="url(#arrDark)"
            />

            <!-- 顶部并发发起端节点 i_k -->
            <g v-for="nd in treeLayout.initNodes" :key="nd.initiator">
              <rect
                :x="nd.x - 36"
                :y="nd.y - 14"
                width="72"
                height="28"
                rx="2"
                :fill="nd.kind === 'NSI' ? '#dbeafe' : '#fee2e2'"
                :stroke="nd.kind === 'NSI' ? '#1d4ed8' : '#b91c1c'"
                stroke-width="1.6"
              />
              <text :x="nd.x" :y="nd.y + 4" text-anchor="middle" font-size="11" font-weight="700" fill="#0f172a">
                {{ nd.initiator }}
              </text>
            </g>

            <!-- 路径组件节点 a_1 .. b_m -->
            <g v-for="cb in treeLayout.compBoxes" :key="cb.key">
              <rect
                :x="cb.x - 66"
                :y="cb.y - 14"
                width="132"
                height="28"
                rx="2"
                :fill="cb.res.role === 'O' ? '#ffffff' : '#e2e8f0'"
                :stroke="cb.res.is_contended ? '#b91c1c' : '#334155'"
                :stroke-width="cb.res.is_first_bottleneck ? 2.6 : 1.5"
              />
              <text :x="cb.x" :y="cb.y + 4" text-anchor="middle" font-size="10.2" font-weight="700" fill="#0f172a">
                {{ cb.label }} · {{ cb.res.usage_pct }}%
              </text>
            </g>
          </svg>

          <div class="tx-expr-box">
            <div class="te-row">
              <strong>活跃事务集：</strong>
              <code>{{ topology.transactions.map((t) => t.expr).join('  ∥  ') }}</code>
            </div>
            <div class="te-row">
              <strong>共享争用组件交集 shared(tc)：</strong>
              <code>&#123; {{ topology.contended_components.join(', ') || '∅ (无冲突)' }} &#125;</code>
            </div>
          </div>
        </div>

        <!-- 视图 2：PMU 各硬件事件 Solo vs Co-Run 双柱对比 -->
        <div v-else class="pmu-bars-list">
          <div v-for="row in topology.pmu_table" :key="row.event" class="pmu-row">
            <div class="pr-top">
              <div>
                <strong>{{ row.event }}</strong>
                <small>{{ row.target_component }}</small>
              </div>
              <span class="pr-delta" :class="{ high: row.delta_pct >= 50 }">
                Solo {{ row.solo }} → 并发 {{ row.corun }} ({{ row.delta_pct >= 0 ? '+' : '' }}{{ row.delta_pct }}%)
              </span>
            </div>
            <div class="pr-track">
              <div
                class="pr-fill"
                :style="{
                  width: `${Math.min(100, row.usage_pct)}%`,
                  background: row.usage_pct >= 55 ? '#dc2626' : row.usage_pct >= 25 ? '#d97706' : '#16a34a',
                }"
              ></div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.pmu-topo-card { background: #ffffff; border-radius: 4px; padding: 14px 16px; border: 1px solid #cfd7e3; border-top: 3px solid #1e3a5f; margin-bottom: 14px; box-shadow: none; }
.pt-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; }
.pt-head h4 { font-size: 14.5px; color: #0f172a; margin-bottom: 4px; font-weight: 700; }
.pt-sub { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; font-size: 11px; }
.mode-tag { background: #f1f5f9; border: 1px solid #cbd5e1; color: #334155; padding: 1px 7px; border-radius: 2px; font-weight: 600; font-family: 'Consolas', 'Microsoft YaHei', sans-serif; }
.mode-tag.hardware_perf { background: #dcfce7; border-color: #86efac; color: #166534; }
.ch-tag { background: #eff6ff; border: 1px solid #bfdbfe; color: #1e3a8a; padding: 1px 7px; border-radius: 2px; font-weight: 600; }
.bn-tag { color: #991b1b; background: #fef2f2; border: 1px solid #fca5a5; padding: 1px 7px; border-radius: 2px; font-weight: 600; }
.bn-tag code { font-family: 'Consolas', monospace; font-weight: 700; }

.legend-inline { display: flex; gap: 10px; flex-wrap: wrap; font-size: 11px; color: #475569; align-items: center; }
.swatch { display: inline-block; width: 12px; height: 10px; border-radius: 1px; margin-right: 4px; vertical-align: middle; }
.swatch.si { background: #fee2e2; border: 1.5px solid #b91c1c; }
.swatch.nsi { background: #dbeafe; border: 1.5px solid #1d4ed8; }
.swatch.bus { background: #ffffff; border: 1.5px solid #1e293b; }
.swatch.tgt { background: #e2e8f0; border: 1.5px solid #475569; }

.pt-grid { display: grid; grid-template-columns: 1.12fr 1fr; gap: 14px; align-items: start; }
.arch-box, .right-col { border: 1px solid #cfd7e3; border-radius: 3px; padding: 10px 12px; background: #fcfdff; }
.sub-bar { display: flex; justify-content: space-between; align-items: center; font-size: 12px; color: #1e293b; margin-bottom: 6px; }
.sub-bar small { color: #64748b; font-size: 11px; }
.arch-svg, .tree-svg { width: 100%; height: auto; display: block; }

.sub-tabs { display: flex; gap: 4px; margin-bottom: 8px; }
.sub-tabs button { flex: 1; padding: 5px 10px; font-size: 11.5px; font-weight: 700; border: 1px solid #cbd5e1; background: #f1f5f9; color: #334155; border-radius: 2px; cursor: pointer; }
.sub-tabs button.active { background: #1e3a5f; color: #fff; border-color: #1e3a5f; }

.tx-expr-box { margin-top: 6px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 8px 10px; font-size: 11.5px; color: #334155; display: flex; flex-direction: column; gap: 4px; }
.te-row code { font-family: 'Consolas', monospace; color: #0f172a; background: #fff; padding: 1px 5px; border-radius: 3px; border: 1px solid #e2e8f0; word-break: break-all; }

.pmu-bars-list { display: flex; flex-direction: column; gap: 10px; padding: 4px 2px; }
.pmu-row { border: 1px solid #edf2f7; border-radius: 6px; padding: 8px 10px; background: #fff; }
.pr-top { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap; margin-bottom: 5px; font-size: 12px; }
.pr-top small { display: block; font-size: 10.5px; color: #64748b; }
.pr-delta { font-family: 'Consolas', monospace; font-size: 11.5px; font-weight: 700; color: #334155; }
.pr-delta.high { color: #dc2626; }
.pr-track { height: 9px; background: #e2e8f0; border-radius: 3px; overflow: hidden; }
.pr-fill { height: 100%; border-radius: 3px; transition: width 0.25s ease; }

@media (max-width: 1120px) {
  .pt-grid { grid-template-columns: 1fr; }
}
</style>
