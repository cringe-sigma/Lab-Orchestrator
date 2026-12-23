<script setup lang="ts">
import { computed, ref } from 'vue'
import type { PmuResourceTopology, PmuResourceNode } from '../api/client'

type PmuViewKey = 'arch' | 'tx_tree' | 'pmu_bars'

const props = defineProps<{
  topology: PmuResourceTopology
  title?: string
  initialView?: PmuViewKey
  staticArchOnly?: boolean
}>()

const activePmuView = ref<PmuViewKey>(props.initialView || 'arch')
const pinnedPmuViews = ref<PmuViewKey[]>([])

const PMU_VIEW_TABS = computed<Array<{ key: PmuViewKey; label: string; tip: string }>>(() => {
  const base: Array<{ key: PmuViewKey; label: string; tip: string }> = [
    { key: 'arch', label: '主从总线架构图', tip: '多核 CPU (SI) 与外设 DMA (NSI) 经一致性互连、Shared LLC、内存控制器访问 DRAM 的架构框图' },
    { key: 'tx_tree', label: props.staticArchOnly ? '主从共享路径树' : '并发事务交集树', tip: '各主端口访存通路与共享硬件组件拓扑树' },
  ]
  if (!props.staticArchOnly) {
    base.push({ key: 'pmu_bars', label: 'PMU 计数器对比', tip: '各硬件性能事件在单核 Solo 与多核并发下的使用程度对比' })
  }
  return base
})

function isPmuPinned(k: PmuViewKey): boolean {
  return pinnedPmuViews.value.includes(k)
}

function togglePinPmu(k: PmuViewKey) {
  const idx = pinnedPmuViews.value.indexOf(k)
  if (idx >= 0) pinnedPmuViews.value.splice(idx, 1)
  else pinnedPmuViews.value.push(k)
}

const visiblePinnedPmuViews = computed(() =>
  pinnedPmuViews.value.filter((k) => k !== activePmuView.value),
)

function pmuViewLabel(k: PmuViewKey): string {
  return PMU_VIEW_TABS.value.find((t) => t.key === k)?.label || k
}

interface TierVisual {
  levelLabel: string
  barColor: string
  boxFill: string
  boxStroke: string
  strokeW: number
  arrowW: number
  textColor: string
}

// 五级资源使用程度视觉分级（低饱和度学术仪器色阶：浅灰虚线 -> 灰蓝 -> 钢蓝 -> 琥珀赭 -> 陶土红，避免高饱和霓虹撞色）
function tierOfUsage(pctRaw?: number, isBus = false): TierVisual {
  const pct = Number(pctRaw || 0)
  if (pct >= 80) {
    return {
      levelLabel: '重度饱和',
      barColor: '#a84a38',
      boxFill: '#faf1ef',
      boxStroke: '#a84a38',
      strokeW: 2.0,
      arrowW: 2.7,
      textColor: '#8c3727',
    }
  }
  if (pct >= 60) {
    return {
      levelLabel: '高度争用',
      barColor: '#b3823e',
      boxFill: '#faf5ec',
      boxStroke: '#b3823e',
      strokeW: 1.7,
      arrowW: 2.2,
      textColor: '#875d21',
    }
  }
  if (pct >= 35) {
    return {
      levelLabel: '中度使用',
      barColor: '#2f5568',
      boxFill: '#edf2f7',
      boxStroke: '#2f5568',
      strokeW: 1.45,
      arrowW: 1.8,
      textColor: '#244354',
    }
  }
  if (pct >= 15) {
    return {
      levelLabel: '轻度使用',
      barColor: '#6c8ca1',
      boxFill: '#f4f7fa',
      boxStroke: '#93aab9',
      strokeW: 1.2,
      arrowW: 1.35,
      textColor: '#476275',
    }
  }
  return {
    levelLabel: '微弱空闲',
    barColor: '#94a3b8',
    boxFill: isBus ? '#fbfcfd' : '#f8fafc',
    boxStroke: '#cbd5e1',
    strokeW: 1.0,
    arrowW: 1.0,
    textColor: '#64748b',
  }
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
      severity_label: '微弱负载',
      metric_summary: '',
    }
  )
}

function isVictimInitiator(sub?: string): boolean {
  const s = sub || ''
  return s.includes('★') || s.includes('被测') || s.includes('受测') || s.includes('Victim')
}

function hasPathEdge(initId: string, nodeKey: string): boolean {
  const tr = props.topology.transactions.find((t) => t.initiator === initId)
  return Boolean(tr && tr.nodes.includes(nodeKey))
}

// 根据该核工作负载类型推导其对特定资源连线的施压粗细 (1.0px 微弱访问 ~ 2.9px 主力冲击)
function initiatorEdgeWeight(workload: string, targetNode: string): number {
  const wl = (workload || '').toLowerCase()
  if (targetNode === 'tlb') {
    if (wl.includes('tlb') || wl.includes('page_table')) return 2.8
    if (wl.includes('duty') || wl.includes('row')) return 1.8
    return 1.1
  }
  if (targetNode === 'bus1') {
    if (wl.includes('coherency') || wl.includes('asm') || wl.includes('cache')) return 2.7
    if (wl.includes('memory') || wl.includes('real') || wl.includes('ptr')) return 2.1
    return 1.3
  }
  return 1.6
}

// 发起端 X 中心坐标 (5 列: cpu0, cpu1, cpu2, cpu3, dma0)
const initBoxes = computed(() => {
  const xs = [18, 126, 234, 342, 452]
  return props.topology.initiators.slice(0, 5).map((item, idx) => ({
    ...item,
    isVictim: isVictimInitiator(item.sub),
    x: xs[idx] ?? 18 + idx * 108,
    y: 54,
    w: 98,
    h: 54,
    cx: (xs[idx] ?? 18 + idx * 108) + 49,
  }))
})

const victimInitIds = computed(() =>
  new Set(initBoxes.value.filter((x) => x.isVictim).map((x) => x.id)),
)

// 事务路径交集树节点坐标 (线宽与节点颜色随各组件实际使用程度动态分级)
const treeLayout = computed(() => {
  const activeTx = props.topology.transactions
  const cols = activeTx.length || 1
  const W = 500
  const span = Math.min(115, (W - 60) / Math.max(1, cols))
  const startX = W / 2 - ((cols - 1) * span) / 2

  const initNodes = activeTx.map((tr, idx) => ({
    ...tr,
    isVictim: victimInitIds.value.has(tr.initiator),
    x: startX + idx * span,
    y: 26,
  }))

  const sharedPos: Record<string, { x: number; y: number; label: string }> = {
    tlb: { x: 116, y: 92, label: 'tlb (页表)' },
    bus1: { x: 258, y: 92, label: 'bus₁ (一致性)' },
    llc: { x: 258, y: 148, label: 'llc (共享缓存)' },
    bus2: { x: 258, y: 204, label: 'bus₂ (MC队列)' },
    mem1: { x: 162, y: 262, label: 'mem₁ (主存储体)' },
    mem2: { x: 342, y: 262, label: 'mem₂ (次区/页表)' },
    io_periph: { x: 442, y: 262, label: 'io (外设)' },
  }

  const edges: Array<{ x1: number; y1: number; x2: number; y2: number; color: string; width: number; dashed: boolean }> = []
  for (const it of initNodes) {
    let prevX = it.x
    let prevY = it.y + 14
    for (const nd of it.nodes) {
      const target = sharedPos[nd]
      if (!target) continue
      const rNode = resOf(nd)
      const tier = tierOfUsage(rNode.usage_pct, rNode.role === 'O')
      edges.push({
        x1: prevX,
        y1: prevY,
        x2: target.x,
        y2: target.y - 15,
        color: it.isVictim ? '#0f766e' : tier.barColor,
        width: Math.max(1.0, tier.arrowW * 0.85),
        dashed: rNode.usage_pct < 35,
      })
      prevX = target.x
      prevY = target.y + 15
    }
  }

  const allKeys = ['tlb', 'bus1', 'llc', 'bus2', 'mem1', 'mem2']
  const compBoxes = allKeys.map((k) => {
    const r = resOf(k)
    return {
      key: k,
      ...sharedPos[k],
      res: r,
      tier: tierOfUsage(r.usage_pct, r.role === 'O'),
    }
  })

  return { W, H: 294, initNodes, compBoxes, edges }
})
</script>

<template>
  <div class="pmu-topo-card">
    <div class="pt-head">
      <div class="pth-left">
        <h4>{{ title || 'PMU 主从硬件组件资源使用度与事务争用树' }}</h4>
        <span class="ch-tag">{{ topology.channel_classification }}</span>
        <span v-if="!staticArchOnly && topology.first_bottleneck && topology.first_bottleneck !== 'none'" class="bn-tag">
          首交瓶颈：<code>{{ topology.first_bottleneck }}</code>
        </span>
        <span class="rvs-info-dot" :data-hover-tip="topology.pmu_mode_label">{{ staticArchOnly ? '数据来源' : '标定来源' }}</span>
      </div>

      <div class="sub-tabs">
        <div
          v-for="tb in PMU_VIEW_TABS"
          :key="tb.key"
          class="pt-tab-chip"
          :class="{ active: activePmuView === tb.key, pinned: isPmuPinned(tb.key) }"
        >
          <button
            type="button"
            class="pt-tab-btn"
            :class="{ active: activePmuView === tb.key }"
            :title="tb.tip"
            @click="activePmuView = tb.key"
          >
            {{ tb.label }}
          </button>
          <button
            type="button"
            class="pt-pin-btn"
            :class="{ on: isPmuPinned(tb.key) }"
            :title="isPmuPinned(tb.key) ? `取消固定「${tb.label}」` : `固定「${tb.label}」并排对照`"
            @click.stop="togglePinPmu(tb.key)"
          >
            {{ isPmuPinned(tb.key) ? '📌' : '⊕' }}
          </button>
        </div>
        <button
          v-if="pinnedPmuViews.length > 0"
          type="button"
          class="pt-clr-btn"
          @click="pinnedPmuViews = []"
        >
          清空固定
        </button>
      </div>
    </div>

    <div class="pt-grid" :class="{ single: visiblePinnedPmuViews.length === 0 }">
      <!-- 主视图与已固定对照视图按需渲染（默认仅显示 1 张清晰架构图） -->
      <div
        v-for="vk in [activePmuView, ...visiblePinnedPmuViews]"
        :key="'pmu-pane-' + vk"
        class="pt-view-pane"
        :class="{ 'is-pinned': vk !== activePmuView }"
      >
        <div v-if="vk !== activePmuView" class="pt-pin-head">
          <strong>📌 {{ pmuViewLabel(vk) }}</strong>
          <div style="display: inline-flex; gap: 6px">
            <button type="button" class="pt-clr-btn" @click="activePmuView = vk">设为主图</button>
            <button type="button" class="pt-clr-btn" @click="togglePinPmu(vk)">✕ 取消</button>
          </div>
        </div>

        <!-- 视图 A：主从总线架构与各组件差异化 PMU 使用程度框图 -->
        <div v-if="vk === 'arch'" class="arch-box">
          <svg viewBox="0 0 568 362" class="arch-svg" :style="visiblePinnedPmuViews.length === 0 ? 'max-width: 780px; margin: 0 auto' : ''">
          <defs>
            <marker id="arrSlate" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#475569" />
            </marker>
            <marker id="arrVic" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#0f766e" />
            </marker>
          </defs>

          <!-- 顶层 MMU/TLB 共享目标 -->
          <g transform="translate(18, 6)">
            <rect
              width="310"
              height="34"
              rx="3"
              :fill="tierOfUsage(resOf('tlb').usage_pct).boxFill"
              :stroke="tierOfUsage(resOf('tlb').usage_pct).boxStroke"
              :stroke-width="tierOfUsage(resOf('tlb').usage_pct).strokeW"
              :stroke-dasharray="!staticArchOnly && resOf('tlb').usage_pct < 15 ? '4 2' : 'none'"
            />
            <text x="10" y="14" font-size="10.4" font-weight="700" fill="#0f172a">
              {{ staticArchOnly ? resOf('tlb').name : `MMU / dTLB 页表缓存 · ${resOf('tlb').usage_pct}% (${tierOfUsage(resOf('tlb').usage_pct).levelLabel})` }}
            </text>
            <text x="10" y="27" font-size="9" fill="#475569">{{ resOf('tlb').metric_summary }}</text>
            <template v-if="!staticArchOnly">
              <rect x="228" y="10" width="72" height="8" rx="2" fill="#e2e8f0" />
              <rect
                x="228"
                y="10"
                :width="Math.max(2, Math.min(72, (resOf('tlb').usage_pct / 100) * 72))"
                height="8"
                rx="2"
                :fill="tierOfUsage(resOf('tlb').usage_pct).barColor"
              />
            </template>
          </g>

          <!-- 发起端行：4 个 CPU 核心 + 1 个外设 DMA -->
          <g v-for="ib in initBoxes" :key="ib.id">
            <!-- 访问 TLB 的上行流量线（线宽随该核对 TLB 冲击程度变化） -->
            <line
              v-if="ib.active && hasPathEdge(ib.id, 'tlb')"
              :x1="ib.cx"
              :y1="ib.y"
              :x2="Math.min(285, ib.cx)"
              y2="40"
              :stroke="ib.isVictim ? '#0f766e' : tierOfUsage(resOf('tlb').usage_pct).barColor"
              :stroke-width="initiatorEdgeWeight(ib.workload, 'tlb')"
              marker-end="url(#arrSlate)"
            />

            <rect
              :x="ib.x"
              :y="ib.y"
              :width="ib.w"
              :height="ib.h"
              rx="3"
              :fill="!ib.active ? '#f8fafc' : ib.isVictim ? '#eff5f4' : '#f4f7fa'"
              :stroke="!ib.active ? '#cbd5e1' : ib.isVictim ? '#386b5e' : '#2f5568'"
              :stroke-width="ib.isVictim ? 1.8 : ib.active ? 1.35 : 1.0"
              :stroke-dasharray="ib.active ? 'none' : '4 2'"
            />
            <text :x="ib.cx" :y="ib.y + 17" text-anchor="middle" font-size="11.0" font-weight="700" :fill="ib.isVictim ? '#2d574c' : '#1e293b'">
              {{ ib.isVictim ? `★${ib.label}` : ib.label }}
            </text>
            <text :x="ib.cx" :y="ib.y + 31" text-anchor="middle" font-size="9" fill="#475569">
              {{
                staticArchOnly
                  ? (ib.kind === 'NSI' ? '外设主端口 (NSI)' : '对称核心主端口 (SI)')
                  : ib.isVictim
                    ? '被测主核 (Victim)'
                    : ib.kind === 'NSI'
                      ? 'DMA (NSI)'
                      : ib.active
                        ? '并发干扰核'
                        : '静默空闲'
              }}
            </text>
            <text :x="ib.cx" :y="ib.y + 45" text-anchor="middle" font-size="8.1" font-weight="600" :fill="ib.active ? '#1e293b' : '#94a3b8'">
              {{ ib.sub.replace(/^★\s*/, '').replace(/\s*\(Victim SI\)/, '').slice(0, 18) }}
            </text>

            <!-- 发起端向下连接 bus1 (线宽按该核对 bus1 的请求压力缩放) -->
            <line
              v-if="ib.active && ib.kind === 'SI'"
              :x1="ib.cx"
              :y1="ib.y + ib.h"
              :x2="ib.cx"
              y2="134"
              :stroke="ib.isVictim ? '#0f766e' : '#2f5568'"
              :stroke-width="initiatorEdgeWeight(ib.workload, 'bus1')"
              :marker-end="ib.isVictim ? 'url(#arrVic)' : 'url(#arrSlate)'"
            />
            <line
              v-if="ib.active && ib.kind === 'NSI'"
              :x1="ib.cx"
              :y1="ib.y + ib.h"
              :x2="ib.cx"
              y2="238"
              stroke="#0284c7"
              stroke-width="2.2"
              marker-end="url(#arrSlate)"
            />
          </g>

          <!-- 第一层互连总线 bus1 (一致性与缓存互连总线) -->
          <g transform="translate(18, 136)">
            <rect
              width="422"
              height="35"
              rx="3"
              :fill="tierOfUsage(resOf('bus1').usage_pct, true).boxFill"
              :stroke="tierOfUsage(resOf('bus1').usage_pct, true).boxStroke"
              :stroke-width="tierOfUsage(resOf('bus1').usage_pct, true).strokeW"
            />
            <text x="12" y="15" font-size="10.8" font-weight="700" fill="#0f172a">
              {{ resOf('bus1').name }}
              <tspan v-if="!staticArchOnly && resOf('bus1').is_first_bottleneck" fill="#b45309"> [★首交点]</tspan>
            </text>
            <text x="12" y="28" font-size="9.2" fill="#475569">
              {{ staticArchOnly ? resOf('bus1').metric_summary : `${resOf('bus1').metric_summary} · ${tierOfUsage(resOf('bus1').usage_pct).levelLabel}` }}
            </text>
            <template v-if="!staticArchOnly">
              <rect x="314" y="8" width="96" height="9" rx="2" fill="#e2e8f0" />
              <rect
                x="314"
                y="8"
                :width="Math.max(2, Math.min(96, (resOf('bus1').usage_pct / 100) * 96))"
                height="9"
                rx="2"
                :fill="tierOfUsage(resOf('bus1').usage_pct).barColor"
              />
              <text x="362" y="29" text-anchor="middle" font-size="9.3" font-weight="700" :fill="tierOfUsage(resOf('bus1').usage_pct).textColor">
                {{ resOf('bus1').usage_pct }}% ({{ tierOfUsage(resOf('bus1').usage_pct).levelLabel }})
              </text>
            </template>
          </g>

          <!-- bus1 -> 共享末级缓存 LLC Target (线宽随 LLC 压力缩放) -->
          <line
            x1="228"
            y1="171"
            x2="228"
            y2="187"
            :stroke="tierOfUsage(resOf('llc').usage_pct).barColor"
            :stroke-width="tierOfUsage(resOf('llc').usage_pct).arrowW"
            marker-end="url(#arrSlate)"
          />
          <g transform="translate(76, 189)">
            <rect
              width="304"
              height="36"
              rx="3"
              :fill="tierOfUsage(resOf('llc').usage_pct).boxFill"
              :stroke="tierOfUsage(resOf('llc').usage_pct).boxStroke"
              :stroke-width="tierOfUsage(resOf('llc').usage_pct).strokeW"
            />
            <text x="12" y="15" font-size="10.8" font-weight="700" fill="#0f172a">
              {{ resOf('llc').name }}
            </text>
            <text x="12" y="29" font-size="9.2" fill="#334155">{{ resOf('llc').metric_summary }}</text>
            <template v-if="!staticArchOnly">
              <rect x="202" y="8" width="90" height="9" rx="2" fill="#e2e8f0" />
              <rect
                x="202"
                y="8"
                :width="Math.max(2, Math.min(90, (resOf('llc').usage_pct / 100) * 90))"
                height="9"
                rx="2"
                :fill="tierOfUsage(resOf('llc').usage_pct).barColor"
              />
              <text x="247" y="29" text-anchor="middle" font-size="9.3" font-weight="700" :fill="tierOfUsage(resOf('llc').usage_pct).textColor">
                {{ resOf('llc').usage_pct }}% ({{ tierOfUsage(resOf('llc').usage_pct).levelLabel }})
              </text>
            </template>
          </g>

          <!-- LLC -> 主存控制器队列总线 bus2 (缓存内命中时此连线自动变细变淡！) -->
          <line
            x1="228"
            y1="225"
            x2="228"
            y2="240"
            :stroke="tierOfUsage(resOf('bus2').usage_pct).barColor"
            :stroke-width="tierOfUsage(resOf('bus2').usage_pct).arrowW"
            :stroke-dasharray="resOf('bus2').usage_pct < 20 ? '3 2' : 'none'"
            marker-end="url(#arrSlate)"
          />
          <g transform="translate(18, 242)">
            <rect
              width="532"
              height="35"
              rx="3"
              :fill="tierOfUsage(resOf('bus2').usage_pct, true).boxFill"
              :stroke="tierOfUsage(resOf('bus2').usage_pct, true).boxStroke"
              :stroke-width="tierOfUsage(resOf('bus2').usage_pct, true).strokeW"
              :stroke-dasharray="resOf('bus2').usage_pct < 15 ? '4 2' : 'none'"
            />
            <text x="12" y="15" font-size="10.8" font-weight="700" fill="#0f172a">
              {{ resOf('bus2').name }}
            </text>
            <text x="12" y="28" font-size="9.2" fill="#475569">
              {{ resOf('bus2').metric_summary }} · 共享访问源: {{ resOf('bus2').visitors.join(', ') || '无' }}
            </text>
            <template v-if="!staticArchOnly">
              <rect x="414" y="8" width="104" height="9" rx="2" fill="#e2e8f0" />
              <rect
                x="414"
                y="8"
                :width="Math.max(2, Math.min(104, (resOf('bus2').usage_pct / 100) * 104))"
                height="9"
                rx="2"
                :fill="tierOfUsage(resOf('bus2').usage_pct).barColor"
              />
              <text x="466" y="29" text-anchor="middle" font-size="9.3" font-weight="700" :fill="tierOfUsage(resOf('bus2').usage_pct).textColor">
                {{ resOf('bus2').usage_pct }}% ({{ tierOfUsage(resOf('bus2').usage_pct).levelLabel }})
              </text>
            </template>
          </g>

          <!-- bus2 -> mem1 & mem2 (各自线宽按对应 DRAM 存储体实际负载独立缩放！) -->
          <line
            x1="140"
            y1="277"
            x2="140"
            y2="297"
            :stroke="tierOfUsage(resOf('mem1').usage_pct).barColor"
            :stroke-width="tierOfUsage(resOf('mem1').usage_pct).arrowW"
            :stroke-dasharray="resOf('mem1').usage_pct < 20 ? '3 2' : 'none'"
            marker-end="url(#arrSlate)"
          />
          <line
            x1="406"
            y1="277"
            x2="406"
            y2="297"
            :stroke="tierOfUsage(resOf('mem2').usage_pct).barColor"
            :stroke-width="tierOfUsage(resOf('mem2').usage_pct).arrowW"
            :stroke-dasharray="resOf('mem2').usage_pct < 20 ? '3 2' : 'none'"
            marker-end="url(#arrSlate)"
          />

          <g transform="translate(18, 299)">
            <rect
              width="246"
              height="54"
              rx="3"
              :fill="tierOfUsage(resOf('mem1').usage_pct).boxFill"
              :stroke="tierOfUsage(resOf('mem1').usage_pct).boxStroke"
              :stroke-width="tierOfUsage(resOf('mem1').usage_pct).strokeW"
              :stroke-dasharray="resOf('mem1').usage_pct < 15 ? '4 2' : 'none'"
            />
            <text x="10" y="16" font-size="10.6" font-weight="700" fill="#0f172a">
              {{ staticArchOnly ? resOf('mem1').name : 'mem₁: 主数据 DRAM Bank 与行缓冲' }}
            </text>
            <text x="10" y="30" font-size="9.1" fill="#334155">{{ resOf('mem1').metric_summary }}</text>
            <template v-if="!staticArchOnly">
              <rect x="10" y="38" width="142" height="8" rx="2" fill="#e2e8f0" />
              <rect
                x="10"
                y="38"
                :width="Math.max(2, Math.min(142, (resOf('mem1').usage_pct / 100) * 142))"
                height="8"
                rx="2"
                :fill="tierOfUsage(resOf('mem1').usage_pct).barColor"
              />
              <text x="158" y="45" font-size="9.3" font-weight="700" :fill="tierOfUsage(resOf('mem1').usage_pct).textColor">
                {{ resOf('mem1').usage_pct }}% {{ tierOfUsage(resOf('mem1').usage_pct).levelLabel }}
              </text>
            </template>
          </g>

          <g transform="translate(284, 299)">
            <rect
              width="266"
              height="54"
              rx="3"
              :fill="tierOfUsage(resOf('mem2').usage_pct).boxFill"
              :stroke="tierOfUsage(resOf('mem2').usage_pct).boxStroke"
              :stroke-width="tierOfUsage(resOf('mem2').usage_pct).strokeW"
              :stroke-dasharray="!staticArchOnly && resOf('mem2').usage_pct < 15 ? '4 2' : 'none'"
            />
            <text x="10" y="16" font-size="10.6" font-weight="700" fill="#0f172a">
              {{ staticArchOnly ? resOf('mem2').name : 'mem₂: 次存储体 / 页表回填与外设区' }}
            </text>
            <text x="10" y="30" font-size="9.1" fill="#334155">{{ resOf('mem2').metric_summary }}</text>
            <template v-if="!staticArchOnly">
              <rect x="10" y="38" width="154" height="8" rx="2" fill="#e2e8f0" />
              <rect
                x="10"
                y="38"
                :width="Math.max(2, Math.min(154, (resOf('mem2').usage_pct / 100) * 154))"
                height="8"
                rx="2"
                :fill="tierOfUsage(resOf('mem2').usage_pct).barColor"
              />
              <text x="170" y="45" font-size="9.3" font-weight="700" :fill="tierOfUsage(resOf('mem2').usage_pct).textColor">
                {{ resOf('mem2').usage_pct }}% {{ tierOfUsage(resOf('mem2').usage_pct).levelLabel }}
              </text>
            </template>
          </g>
        </svg>
        </div>

        <!-- 视图 B：并发事务截断交集树 -->
        <div v-else-if="vk === 'tx_tree'" class="tx-panel">
          <svg :viewBox="`0 0 ${treeLayout.W} ${treeLayout.H}`" class="tree-svg" :style="visiblePinnedPmuViews.length === 0 ? 'max-width: 700px; margin: 0 auto' : ''">
            <line
              v-for="(ed, ei) in treeLayout.edges"
              :key="ei"
              :x1="ed.x1"
              :y1="ed.y1"
              :x2="ed.x2"
              :y2="ed.y2"
              :stroke="ed.color"
              :stroke-width="ed.width"
              :stroke-dasharray="ed.dashed ? '3 2' : 'none'"
              marker-end="url(#arrSlate)"
            />

            <!-- 顶部并发发起端节点 -->
            <g v-for="nd in treeLayout.initNodes" :key="nd.initiator">
              <rect
                :x="nd.x - 38"
                :y="nd.y - 13"
                width="76"
                height="26"
                rx="3"
                :fill="nd.isVictim ? '#edf4f2' : nd.kind === 'NSI' ? '#f3f7fa' : '#f1f5f9'"
                :stroke="nd.isVictim ? '#386b5e' : '#2f5568'"
                :stroke-width="nd.isVictim ? 1.7 : 1.3"
              />
              <text :x="nd.x" :y="nd.y + 4" text-anchor="middle" font-size="10.4" font-weight="700" :fill="nd.isVictim ? '#2d574c' : '#1e293b'">
                {{ nd.isVictim ? `★${nd.initiator}` : nd.initiator }}
              </text>
            </g>

            <!-- 全部 6 类硬件资源节点（含低负载节点虚线淡显，对比鲜明） -->
            <g v-for="cb in treeLayout.compBoxes" :key="cb.key">
              <rect
                :x="cb.x - 72"
                :y="cb.y - 15"
                width="144"
                height="30"
                rx="3"
                :fill="cb.tier.boxFill"
                :stroke="cb.tier.boxStroke"
                :stroke-width="cb.tier.strokeW"
                :stroke-dasharray="cb.res.usage_pct < 15 ? '4 2' : 'none'"
              />
              <!-- 节点底部内嵌细比例条 -->
              <rect :x="cb.x - 66" :y="cb.y + 9" width="132" height="3.5" rx="1.5" fill="#e2e8f0" />
              <rect
                :x="cb.x - 66"
                :y="cb.y + 9"
                :width="Math.max(2, Math.min(132, (cb.res.usage_pct / 100) * 132))"
                height="3.5"
                rx="1.5"
                :fill="cb.tier.barColor"
              />
              <text :x="cb.x" :y="cb.y + 2" text-anchor="middle" font-size="10" font-weight="700" :fill="cb.tier.textColor">
                {{ cb.label }} · {{ cb.res.usage_pct }}%
              </text>
            </g>
          </svg>

          <details class="rvs-fold" style="margin-top: 8px">
            <summary>
              <span class="rvs-fold-title">查看并发事务代数表达式与共享交集</span>
              <span class="rvs-fold-meta">交集 {{ topology.contended_components.length }} 项</span>
            </summary>
            <div class="rvs-fold-body tx-expr-box" style="margin-top: 0; border: none">
              <div class="te-row">
                <strong>活跃事务集：</strong>
                <code>{{ topology.transactions.map((t) => t.expr).join('  ∥  ') }}</code>
              </div>
              <div class="te-row">
                <strong>共享争用组件交集 shared(tc)：</strong>
                <code>&#123; {{ topology.contended_components.join(', ') || '∅ (无冲突)' }} &#125;</code>
              </div>
            </div>
          </details>
        </div>

        <!-- 视图 2：PMU 各硬件事件 Solo vs Co-Run 双轨程度对比 -->
        <div v-else class="pmu-bars-list">
          <div v-for="row in topology.pmu_table" :key="row.event" class="pmu-row">
            <div class="pr-top">
              <div>
                <strong>{{ row.event }}</strong>
                <small>{{ row.target_component }} · {{ tierOfUsage(row.usage_pct).levelLabel }} ({{ row.usage_pct }}%)</small>
              </div>
              <span class="pr-delta" :class="{ high: row.usage_pct >= 60, mid: row.usage_pct >= 35 && row.usage_pct < 60 }">
                Solo {{ row.solo }} → 并发 {{ row.corun }} ({{ row.delta_pct >= 0 ? '+' : '' }}{{ row.delta_pct }}%)
              </span>
            </div>
            <div class="pr-track">
              <div
                class="pr-fill"
                :style="{
                  width: `${Math.max(2, Math.min(100, row.usage_pct))}%`,
                  background: tierOfUsage(row.usage_pct).barColor,
                }"
              ></div>
              <div
                class="pr-solo-tick"
                :style="{
                  left: `${Math.min(96, Math.max(2, row.usage_pct / Math.max(1, 1 + Math.max(0, row.delta_pct) / 100)))}%`,
                }"
                title="单核 Solo 基线水位"
              ></div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.pmu-topo-card { background: transparent; border: none; padding: 0; margin-bottom: 4px; box-shadow: none; }
.pt-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; padding-bottom: 10px; margin-bottom: 14px; border-bottom: 1px solid #e6ecf2; }
.pth-left { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.pt-head h4 { font-size: 13px; color: #1e293b; margin: 0 4px 0 0; font-weight: 700; }
.ch-tag { background: #f1f5f9; color: var(--rvs-accent); padding: 1.5px 7px; border-radius: 2px; font-size: 10.5px; font-weight: 600; }
.bn-tag { color: #8c3727; background: #faf1ef; padding: 1.5px 7px; border-radius: 2px; font-size: 10.5px; font-weight: 600; }
.bn-tag code { font-family: 'Consolas', monospace; font-weight: 700; }

.pt-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 22px; align-items: start; }
.pt-grid.single { grid-template-columns: 1fr; }
.pt-view-pane.is-pinned {
  border-left: 1px solid #e6ecf2;
  padding-left: 18px;
}
.pt-pin-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
  padding-bottom: 6px;
  border-bottom: 1px dashed #dce4ec;
  font-size: 12px;
  color: #1e293b;
}
.arch-box { border: none; padding: 0; background: transparent; }
.arch-svg, .tree-svg { width: 100%; height: auto; display: block; }

.sub-tabs { display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.pt-tab-chip {
  display: inline-flex;
  align-items: stretch;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  background: #f8fafc;
  overflow: hidden;
}
.pt-tab-chip.active { border-color: var(--rvs-accent); }
.pt-tab-btn {
  background: transparent;
  border: none;
  padding: 4px 10px;
  font-size: 11.5px;
  font-weight: 700;
  color: #334155;
  cursor: pointer;
}
.pt-tab-btn:hover { background: #ffffff; color: #0f172a; }
.pt-tab-btn.active { background: var(--rvs-accent); color: #ffffff; }
.pt-pin-btn {
  background: rgba(255, 255, 255, 0.65);
  border: none;
  border-left: 1px solid #dbe3ec;
  padding: 2px 6px;
  font-size: 10px;
  color: #64748b;
  cursor: pointer;
}
.pt-pin-btn:hover { color: var(--rvs-accent); background: #ffffff; }
.pt-pin-btn.on { background: #eaf3f0; color: var(--rvs-accent); font-weight: 700; }
.pt-clr-btn {
  background: #f8fafc;
  border: 1px solid #cbd5e1;
  color: #475569;
  padding: 3px 8px;
  border-radius: 2px;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}
.pt-clr-btn:hover { background: #eef2f6; color: #0f172a; }

.tx-expr-box { margin-top: 6px; background: #f8fafc; border-radius: 3px; padding: 8px 10px; font-size: 11.2px; color: #334155; display: flex; flex-direction: column; gap: 4px; }
.te-row code { font-family: 'Consolas', monospace; color: #1e293b; background: #fff; padding: 1px 5px; border-radius: 2px; border: 1px solid #e5ebf1; word-break: break-all; }

.pmu-bars-list { display: flex; flex-direction: column; gap: 2px; padding: 0; }
.pmu-row { border: none; border-bottom: 1px solid #f0f4f8; padding: 9px 0; background: transparent; }
.pmu-row:last-child { border-bottom: none; }
.pr-top { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap; margin-bottom: 5px; font-size: 12px; color: #1e293b; }
.pr-top small { display: block; font-size: 10.5px; color: #64748b; margin-top: 1px; }
.pr-delta { font-family: 'Consolas', monospace; font-size: 11.2px; font-weight: 600; color: #475569; }
.pr-delta.mid { color: var(--rvs-accent); }
.pr-delta.high { color: #8c3727; }
.pr-track { position: relative; height: 5px; background: #e6ecf2; border-radius: 2px; overflow: hidden; }
.pr-fill { height: 100%; border-radius: 2px; transition: width 0.22s ease, background-color 0.22s ease; }
.pr-solo-tick { position: absolute; top: 0; bottom: 0; width: 2px; background: #1e293b; opacity: 0.65; }

@media (max-width: 1120px) {
  .pt-grid { grid-template-columns: 1fr; }
  .right-col { border-left: none; border-top: 1px solid #edf2f7; padding: 16px 0 0; }
}
</style>
