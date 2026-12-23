<script setup lang="ts">
import { computed, ref } from 'vue'
import type { GccOptSidePayload } from '../api/client'
import { parseAsmToCfg } from '../utils/asmCfgParser'
import {
  buildSourceToAsmAlignment,
  extractHotLoopPortrait,
  type HotLoopPortrait,
} from '../utils/asmHumanExplainer'

const props = defineProps<{
  sideA: GccOptSidePayload
  sideB: GccOptSidePayload
  sameSource?: boolean
}>()

const hoveredCLine = ref<number | null>(null)
const selectedCLine = ref<number | null>(null)
const abLayer = ref<'datapath' | 'ribbon'>('datapath')
const pinBothAbLayers = ref<boolean>(false)

const cfgA = computed(() => parseAsmToCfg(props.sideA.target_code))
const cfgB = computed(() => parseAsmToCfg(props.sideB.target_code))

const hotA = computed(() => extractHotLoopPortrait(props.sideA, cfgA.value))
const hotB = computed(() => extractHotLoopPortrait(props.sideB, cfgB.value))

const alignedRows = computed(() =>
  buildSourceToAsmAlignment(props.sideA, props.sideB, cfgA.value, cfgB.value),
)

// 1. 顶部极简架构变换徽章 (数字+符号为主，悬停看详情)
const visualDeltaBadges = computed(() => {
  const sa = props.sideA.stats
  const sb = props.sideB.stats
  const badges: Array<{ icon: string; label: string; val: string; tone: string; tip: string }> = []

  if (props.sameSource === false) {
    const la = (props.sideA.source_c || '').split('\n')
    const lb = (props.sideB.source_c || '').split('\n')
    let diff = 0
    for (let i = 0; i < Math.max(la.length, lb.length); i++) {
      if ((la[i] || '').trim() !== (lb[i] || '').trim()) diff++
    }
    badges.push({
      icon: 'ΔC',
      label: '源码差异',
      val: `${diff} 行`,
      tone: 'code',
      tip: `方案 A 与方案 B 存在 ${diff} 行 C 源码修改`,
    })
  }

  badges.push({
    icon: 'SP',
    label: 'Stack [sp]',
    val: `${sa.stack_spills} → ${sb.stack_spills}`,
    tone: sb.stack_spills < sa.stack_spills ? 'good' : sb.stack_spills > sa.stack_spills ? 'warn' : 'neutral',
    tip: `栈内存读写指令从 ${sa.stack_spills} 条变为 ${sb.stack_spills} 条（越少说明寄存器驻留率越高）`,
  })

  badges.push({
    icon: 'V128',
    label: 'NEON SIMD',
    val: `${sa.simd_insns} → ${sb.simd_insns}`,
    tone: sb.simd_insns > sa.simd_insns ? 'simd' : 'neutral',
    tip: `128-bit NEON 向量并行指令从 ${sa.simd_insns} 条变为 ${sb.simd_insns} 条`,
  })

  badges.push({
    icon: '↻',
    label: 'CFG 循环数',
    val: `${cfgA.value.stats.loopCount} → ${cfgB.value.stats.loopCount}`,
    tone: cfgA.value.stats.loopCount !== cfgB.value.stats.loopCount ? 'loop' : 'neutral',
    tip: `汇编级自然循环回边数 ${cfgA.value.stats.loopCount} → ${cfgB.value.stats.loopCount}（展开消除或主/尾循环分裂）`,
  })

  badges.push({
    icon: 'MEM',
    label: 'Load / Store',
    val: `${sa.mem_loads + sa.mem_stores} → ${sb.mem_loads + sb.mem_stores}`,
    tone: 'neutral',
    tip: `总访存指令由 ${sa.mem_loads}L/${sa.mem_stores}S 变为 ${sb.mem_loads}L/${sb.mem_stores}S`,
  })

  return badges
})

// 2. 五维指令结构镜像蝴蝶条形图 (A 向左延伸 vs B 向右延伸)
const butterflyRows = computed(() => {
  const ma = hotA.value.mix
  const mb = hotB.value.mix
  const dims = [
    { key: 'stack', label: 'Stack [sp]', a: ma.stack, b: mb.stack, color: '#d97706', tip: '热点循环内栈槽溢出读写指令数' },
    { key: 'simd', label: 'NEON SIMD', a: ma.simd, b: mb.simd, color: '#2e6b5e', tip: '热点循环内 128-bit 向量并行指令数' },
    { key: 'mem', label: 'Data Mem', a: ma.mem, b: mb.mem, color: '#2f5568', tip: '热点循环内标量/成对数据访存指令数' },
    { key: 'alu', label: 'ALU / Addr', a: ma.alu, b: mb.alu, color: '#64748b', tip: '热点循环内通用寄存器算术与指针寻址指令数' },
    { key: 'branch', label: 'Branch', a: ma.branch, b: mb.branch, color: '#7c5295', tip: '热点循环内比较与条件跳转指令数' },
  ]
  const maxVal = Math.max(4, ...dims.flatMap((d) => [d.a, d.b]))
  return dims.map((d) => ({
    ...d,
    aPct: Math.round((d.a / maxVal) * 100),
    bPct: Math.round((d.b / maxVal) * 100),
  }))
})

// 3. 单步 64B 缓存行与寄存器数据通路参数提取
function buildDatapathSpec(hot: HotLoopPortrait) {
  const has256 = hot.dataWidthMode.includes('256-bit')
  const has128Vec = hot.mix.simd > 0
  const has128Pair = hot.dataWidthMode.includes('成对')
  // 16 cells = 64 Bytes (4 Bytes / cell)
  const activeCells = has256 ? 8 : has128Vec || has128Pair ? 4 : 1
  const widthLabel = has256 ? '32 B / step' : has128Vec ? '16 B SIMD / step' : has128Pair ? '16 B Pair / step' : '1~4 B Scalar / step'
  const mshrArrows = has256 ? 4 : has128Vec ? 3 : has128Pair ? 2 : 1
  return {
    stackSpills: hot.mix.stack,
    simdOps: hot.mix.simd,
    memOps: hot.mix.mem,
    activeCells,
    widthLabel,
    mshrArrows,
    mshrTag: mshrArrows >= 3 ? 'MSHR High Burst' : mshrArrows === 2 ? 'MSHR Med Burst' : 'MSHR Low (Serial)',
  }
}

const dpA = computed(() => buildDatapathSpec(hotA.value))
const dpB = computed(() => buildDatapathSpec(hotB.value))

// 4. Godbolt 三栏 SVG 贝塞尔连线丝带几何布局 (C 源码行 <-> 方案 A 指令簇 <-> 方案 B 指令簇)
const ROW_H = 42
const ribbonScene = computed(() => {
  const rows = alignedRows.value.slice(0, 12)
  const H = Math.max(80, rows.length * ROW_H + 8)
  const items = rows.map((r, idx) => {
    const cy = idx * ROW_H + ROW_H / 2 + 4
    const wA = r.insnsA.length === 0 ? 1.2 : Math.min(7, 1.8 + r.insnsA.length * 0.45)
    const wB = r.insnsB.length === 0 ? 1.2 : Math.min(7, 1.8 + r.insnsB.length * 0.45)
    return {
      row: r,
      yTop: idx * ROW_H + 4,
      cy,
      wA,
      wB,
      opcodesA: summarizeOpcodesCompact(r.insnsA),
      opcodesB: summarizeOpcodesCompact(r.insnsB),
      tipA: r.insnsA.slice(0, 6).map((x) => `${x.code}  →  ${x.humanText}`).join('\n') || '0 条独立指令 (已合并/消除)',
      tipB: r.insnsB.slice(0, 6).map((x) => `${x.code}  →  ${x.humanText}`).join('\n') || '✓ 已由编译器外提或优化消除',
    }
  })
  return { H, items }
})

function summarizeOpcodesCompact(
  insns: HotLoopPortrait['explainedInsns'],
): Array<{ op: string; cat: string }> {
  if (!insns.length) return []
  const counts = new Map<string, { op: string; cat: string; n: number }>()
  for (const x of insns) {
    const op = x.code.trim().split(/\s+/)[0]
    const prev = counts.get(op)
    if (prev) {
      prev.n++
    } else {
      counts.set(op, { op, cat: x.category, n: 1 })
    }
  }
  return Array.from(counts.values())
    .slice(0, 5)
    .map((v) => ({
      op: v.n > 1 ? `${v.op}×${v.n}` : v.op,
      cat: v.cat,
    }))
}

const activeInspectedRow = computed(() => {
  const target = selectedCLine.value ?? hoveredCLine.value
  if (target === null) return null
  return alignedRows.value.find((r) => r.lineNo === target) || null
})
</script>

<template>
  <div class="visual-ab-stage">
    <!-- 1. 单行紧凑数字/符号变换条 (无大段中文块，悬停查看说明) -->
    <div class="vab-delta-strip">
      <div
        v-for="(b, idx) in visualDeltaBadges"
        :key="idx"
        class="vab-chip"
        :class="b.tone"
        :title="b.tip"
      >
        <span class="vc-ic">{{ b.icon }}</span>
        <span class="vc-lbl">{{ b.label }}</span>
        <strong class="vc-val">{{ b.val }}</strong>
      </div>
      <div class="vab-layer-tabs">
        <button
          type="button"
          :class="{ active: abLayer === 'datapath' }"
          @click="abLayer = 'datapath'"
        >
          热点循环通路对比
        </button>
        <button
          v-if="ribbonScene.items.length"
          type="button"
          :class="{ active: abLayer === 'ribbon' }"
          @click="abLayer = 'ribbon'"
        >
          C↔汇编指令映射流
        </button>
        <button
          v-if="ribbonScene.items.length"
          type="button"
          class="vab-pin-btn"
          :class="{ on: pinBothAbLayers }"
          @click="pinBothAbLayers = !pinBothAbLayers"
        >
          {{ pinBothAbLayers ? '📌 已固定同屏对照' : '⊕ 固定同屏对照' }}
        </button>
      </div>
    </div>

    <!-- 2. 层级 A：热点循环数据通路与指令镜像对比 (默认单层级展示) -->
    <div v-if="abLayer === 'datapath' || pinBothAbLayers" class="vab-diagrams-grid">
      <!-- 方案 A 微架构通路 SVG -->
      <div class="vab-dp-col">
        <div class="vdp-head">
          <span class="ab-dot a">A</span>
          <code>{{ sideA.label || sideA.flags }}</code>
          <span class="vdp-sub">Hot Loop · {{ hotA.insnCount }} insns</span>
        </div>
        <svg viewBox="0 0 310 198" class="dp-svg">
          <!-- 寄存器层: GPR + NEON 16-lane -->
          <rect x="10" y="10" width="112" height="38" rx="3" fill="#f8fafc" stroke="#94a3b8" stroke-width="1.2" />
          <text x="66" y="25" text-anchor="middle" class="dp-title">GPR x0..x30</text>
          <text x="66" y="39" text-anchor="middle" class="dp-sub">64-bit Scalar</text>

          <rect
            x="132"
            y="10"
            width="168"
            height="38"
            rx="3"
            :fill="dpA.simdOps > 0 ? '#eef7f4' : '#f8fafc'"
            :stroke="dpA.simdOps > 0 ? '#2e6b5e' : '#cbd5e1'"
            :stroke-width="dpA.simdOps > 0 ? 1.5 : 1"
            :stroke-dasharray="dpA.simdOps > 0 ? undefined : '3 2'"
          />
          <text x="216" y="23" text-anchor="middle" class="dp-title" :class="{ teal: dpA.simdOps > 0 }">
            NEON v0..v31 {{ dpA.simdOps > 0 ? `(×${dpA.simdOps})` : '(OFF)' }}
          </text>
          <!-- 16 并行向量通道小格 -->
          <g transform="translate(140, 29)">
            <rect
              v-for="ln in 16"
              :key="'na-' + ln"
              :x="(ln - 1) * 9.5"
              y="0"
              width="7.8"
              height="11"
              rx="1"
              :fill="dpA.simdOps > 0 ? '#2e6b5e' : '#e2e8f0'"
            />
          </g>

          <!-- 中间层: Stack [sp] 溢出回路 vs Mem2Reg 直通 -->
          <rect
            x="14"
            y="72"
            width="126"
            height="36"
            rx="3"
            :fill="dpA.stackSpills >= 2 ? '#fef3c7' : '#f1f5f9'"
            :stroke="dpA.stackSpills >= 2 ? '#d97706' : '#cbd5e1'"
            :stroke-width="dpA.stackSpills >= 2 ? 1.5 : 1"
          />
          <text x="77" y="87" text-anchor="middle" class="dp-title" :class="{ warn: dpA.stackSpills >= 2 }">
            Stack [sp] {{ dpA.stackSpills > 0 ? `×${dpA.stackSpills}` : '0 Spill ✓' }}
          </text>
          <text x="77" y="100" text-anchor="middle" class="dp-sub">
            {{ dpA.stackSpills >= 2 ? 'L1D Stack Spill Traffic' : 'Mem2Reg Bypassed' }}
          </text>

          <!-- GPR <-> Stack 箭头 -->
          <path
            v-if="dpA.stackSpills >= 2"
            d="M 66 48 L 66 72"
            stroke="#d97706"
            stroke-width="2.4"
          />
          <path
            v-else
            d="M 66 48 L 66 72"
            stroke="#cbd5e1"
            stroke-width="1"
            stroke-dasharray="2 2"
          />

          <!-- 数据直通通路 (Regs <-> Cache Line) -->
          <g v-if="dpA.simdOps > 0">
            <line
              v-for="ar in dpA.mshrArrows"
              :key="'aa-' + ar"
              :x1="180 + ar * 18"
              y1="48"
              :x2="180 + ar * 18"
              y2="132"
              stroke="#2e6b5e"
              stroke-width="2"
            />
          </g>
          <line v-else x1="110" y1="48" x2="110" y2="132" stroke="#2f5568" stroke-width="1.8" />

          <rect x="154" y="75" width="142" height="30" rx="3" fill="#f3f7fa" stroke="#94a3b8" stroke-width="1" />
          <text x="225" y="88" text-anchor="middle" class="dp-title">{{ dpA.widthLabel }}</text>
          <text x="225" y="100" text-anchor="middle" class="dp-sub">{{ dpA.mshrTag }}</text>

          <!-- 底层: 64-Byte Shared LLC Cache Line (16 x 4B 网格) -->
          <rect x="10" y="132" width="290" height="54" rx="3" fill="#f8fafc" stroke="#64748b" stroke-width="1.2" />
          <text x="18" y="146" class="dp-title">64B Cache Line · Single-Step Footprint</text>
          <text x="292" y="146" text-anchor="end" class="dp-sub">Shared LLC / MSHR</text>
          <g transform="translate(18, 154)">
            <rect
              v-for="c in 16"
              :key="'ca-' + c"
              :x="(c - 1) * 17.2"
              y="0"
              width="15.2"
              height="22"
              rx="1.5"
              :fill="c <= dpA.activeCells ? (dpA.simdOps > 0 ? '#2e6b5e' : '#2f5568') : '#e2e8f0'"
            />
          </g>
        </svg>
      </div>

      <!-- 中栏：五维指令构成镜像蝴蝶对比图 (A vs B) -->
      <div class="vab-butterfly-col">
        <div class="vdp-head center">
          <strong>热点循环指令构成镜像图 (A ← | → B)</strong>
        </div>
        <div class="bf-chart">
          <div v-for="d in butterflyRows" :key="d.key" class="bf-row" :title="d.tip">
            <div class="bf-left">
              <span class="bf-num">{{ d.a }}</span>
              <div class="bf-track left">
                <i class="bf-bar" :style="{ width: d.aPct + '%', background: d.color }" />
              </div>
            </div>
            <div class="bf-axis-lbl">{{ d.label }}</div>
            <div class="bf-right">
              <div class="bf-track right">
                <i class="bf-bar" :style="{ width: d.bPct + '%', background: d.color }" />
              </div>
              <span class="bf-num">{{ d.b }}</span>
            </div>
          </div>
        </div>
        <div class="bf-foot">
          <span>← 方案 A 热点块 ({{ hotA.insnCount }}条)</span>
          <span>方案 B 热点块 ({{ hotB.insnCount }}条) →</span>
        </div>
      </div>

      <!-- 方案 B 微架构通路 SVG -->
      <div class="vab-dp-col">
        <div class="vdp-head">
          <span class="ab-dot b">B</span>
          <code>{{ sideB.label || sideB.flags }}</code>
          <span class="vdp-sub">Hot Loop · {{ hotB.insnCount }} insns</span>
        </div>
        <svg viewBox="0 0 310 198" class="dp-svg">
          <rect x="10" y="10" width="112" height="38" rx="3" fill="#f8fafc" stroke="#94a3b8" stroke-width="1.2" />
          <text x="66" y="25" text-anchor="middle" class="dp-title">GPR x0..x30</text>
          <text x="66" y="39" text-anchor="middle" class="dp-sub">64-bit Scalar</text>

          <rect
            x="132"
            y="10"
            width="168"
            height="38"
            rx="3"
            :fill="dpB.simdOps > 0 ? '#eef7f4' : '#f8fafc'"
            :stroke="dpB.simdOps > 0 ? '#2e6b5e' : '#cbd5e1'"
            :stroke-width="dpB.simdOps > 0 ? 1.5 : 1"
            :stroke-dasharray="dpB.simdOps > 0 ? undefined : '3 2'"
          />
          <text x="216" y="23" text-anchor="middle" class="dp-title" :class="{ teal: dpB.simdOps > 0 }">
            NEON v0..v31 {{ dpB.simdOps > 0 ? `(×${dpB.simdOps})` : '(OFF)' }}
          </text>
          <g transform="translate(140, 29)">
            <rect
              v-for="ln in 16"
              :key="'nb-' + ln"
              :x="(ln - 1) * 9.5"
              y="0"
              width="7.8"
              height="11"
              rx="1"
              :fill="dpB.simdOps > 0 ? '#2e6b5e' : '#e2e8f0'"
            />
          </g>

          <rect
            x="14"
            y="72"
            width="126"
            height="36"
            rx="3"
            :fill="dpB.stackSpills >= 2 ? '#fef3c7' : '#f1f5f9'"
            :stroke="dpB.stackSpills >= 2 ? '#d97706' : '#cbd5e1'"
            :stroke-width="dpB.stackSpills >= 2 ? 1.5 : 1"
          />
          <text x="77" y="87" text-anchor="middle" class="dp-title" :class="{ warn: dpB.stackSpills >= 2 }">
            Stack [sp] {{ dpB.stackSpills > 0 ? `×${dpB.stackSpills}` : '0 Spill ✓' }}
          </text>
          <text x="77" y="100" text-anchor="middle" class="dp-sub">
            {{ dpB.stackSpills >= 2 ? 'L1D Stack Spill Traffic' : 'Mem2Reg Bypassed' }}
          </text>

          <path
            v-if="dpB.stackSpills >= 2"
            d="M 66 48 L 66 72"
            stroke="#d97706"
            stroke-width="2.4"
          />
          <path
            v-else
            d="M 66 48 L 66 72"
            stroke="#cbd5e1"
            stroke-width="1"
            stroke-dasharray="2 2"
          />

          <g v-if="dpB.simdOps > 0">
            <line
              v-for="ar in dpB.mshrArrows"
              :key="'ab-' + ar"
              :x1="180 + ar * 18"
              y1="48"
              :x2="180 + ar * 18"
              y2="132"
              stroke="#2e6b5e"
              stroke-width="2"
            />
          </g>
          <line v-else x1="110" y1="48" x2="110" y2="132" stroke="#2f5568" stroke-width="1.8" />

          <rect x="154" y="75" width="142" height="30" rx="3" fill="#f3f7fa" stroke="#94a3b8" stroke-width="1" />
          <text x="225" y="88" text-anchor="middle" class="dp-title">{{ dpB.widthLabel }}</text>
          <text x="225" y="100" text-anchor="middle" class="dp-sub">{{ dpB.mshrTag }}</text>

          <rect x="10" y="132" width="290" height="54" rx="3" fill="#f8fafc" stroke="#64748b" stroke-width="1.2" />
          <text x="18" y="146" class="dp-title">64B Cache Line · Single-Step Footprint</text>
          <text x="292" y="146" text-anchor="end" class="dp-sub">Shared LLC / MSHR</text>
          <g transform="translate(18, 154)">
            <rect
              v-for="c in 16"
              :key="'cb-' + c"
              :x="(c - 1) * 17.2"
              y="0"
              width="15.2"
              height="22"
              rx="1.5"
              :fill="c <= dpB.activeCells ? (dpB.simdOps > 0 ? '#2e6b5e' : '#2f5568') : '#e2e8f0'"
            />
          </g>
        </svg>
      </div>
    </div>

    <!-- 3. 层级 B：C 源码 ↔ A 指令簇 ↔ B 指令簇 SVG 贝塞尔连线流图 (按需切换或固定对照) -->
    <div v-if="ribbonScene.items.length && (abLayer === 'ribbon' || pinBothAbLayers)" class="vab-ribbon-block">
      <div class="vrb-head">
        <strong>C 源码语句 ↔ 方案 A / 方案 B 编译指令映射流图 (DWARF .loc)</strong>
        <div class="vrb-legend">
          <span><i class="dot stack" />[sp]</span>
          <span><i class="dot simd" />SIMD</span>
          <span><i class="dot mem" />LD/ST</span>
          <span><i class="dot alu" />ALU</span>
          <span><i class="dot branch" />BR</span>
          <span class="muted">· 连线粗细 = 生成指令密度 · 点击行展开精确指令</span>
        </div>
      </div>

      <div class="vrb-canvas">
        <!-- 左栏: C 语句 -->
        <div class="vrb-col c-col">
          <div
            v-for="it in ribbonScene.items"
            :key="'c-' + it.row.lineNo"
            class="vrb-cell c-cell"
            :class="{
              active: (selectedCLine ?? hoveredCLine) === it.row.lineNo,
              diff: it.row.cChanged,
            }"
            :style="{ height: ROW_H + 'px', borderLeftColor: it.row.color }"
            :title="it.row.cChanged ? `A: ${it.row.cTextA.trim()}\nB: ${it.row.cTextB.trim()}` : it.row.cTextB.trim()"
            @mouseenter="hoveredCLine = it.row.lineNo"
            @mouseleave="hoveredCLine = null"
            @click="selectedCLine = selectedCLine === it.row.lineNo ? null : it.row.lineNo"
          >
            <span class="ln-tag">L{{ it.row.lineNo }}</span>
            <code class="c-snippet">{{ it.row.cTextB.trim() || it.row.cTextA.trim() }}</code>
            <span v-if="it.row.cChanged" class="diff-dot" title="A/B 源码改动行">Δ</span>
          </div>
        </div>

        <!-- SVG 丝带 1: C -> A -->
        <svg :viewBox="`0 0 54 ${ribbonScene.H}`" class="vrb-gutter-svg" preserveAspectRatio="none">
          <path
            v-for="it in ribbonScene.items"
            :key="'ga-' + it.row.lineNo"
            :d="`M 0 ${it.cy} C 24 ${it.cy}, 30 ${it.cy}, 54 ${it.cy}`"
            fill="none"
            :stroke="it.row.color"
            :stroke-width="(selectedCLine ?? hoveredCLine) === it.row.lineNo ? it.wA + 1.5 : it.wA"
            :stroke-opacity="
              (selectedCLine ?? hoveredCLine) && (selectedCLine ?? hoveredCLine) !== it.row.lineNo
                ? 0.2
                : it.row.insnsA.length === 0
                  ? 0.35
                  : 0.78
            "
            :stroke-dasharray="it.row.insnsA.length === 0 ? '3 3' : undefined"
          />
        </svg>

        <!-- 中栏: A 指令胶囊簇 -->
        <div class="vrb-col asm-col">
          <div
            v-for="it in ribbonScene.items"
            :key="'a-' + it.row.lineNo"
            class="vrb-cell asm-cell"
            :class="{ active: (selectedCLine ?? hoveredCLine) === it.row.lineNo }"
            :style="{ height: ROW_H + 'px' }"
            :title="it.tipA"
            @mouseenter="hoveredCLine = it.row.lineNo"
            @mouseleave="hoveredCLine = null"
            @click="selectedCLine = selectedCLine === it.row.lineNo ? null : it.row.lineNo"
          >
            <span class="cnt-badge" :class="{ zero: it.row.insnsA.length === 0 }">
              {{ it.row.insnsA.length }}
            </span>
            <div v-if="it.opcodesA.length" class="op-pills">
              <span v-for="(op, oi) in it.opcodesA" :key="oi" class="op-pill" :class="op.cat">
                {{ op.op }}
              </span>
            </div>
            <span v-else class="elim-tag">∅ 合并/外提</span>
          </div>
        </div>

        <!-- SVG 丝带 2: A -> B -->
        <svg :viewBox="`0 0 54 ${ribbonScene.H}`" class="vrb-gutter-svg" preserveAspectRatio="none">
          <path
            v-for="it in ribbonScene.items"
            :key="'gb-' + it.row.lineNo"
            :d="`M 0 ${it.cy} C 24 ${it.cy}, 30 ${it.cy}, 54 ${it.cy}`"
            fill="none"
            :stroke="it.row.color"
            :stroke-width="(selectedCLine ?? hoveredCLine) === it.row.lineNo ? it.wB + 1.5 : it.wB"
            :stroke-opacity="
              (selectedCLine ?? hoveredCLine) && (selectedCLine ?? hoveredCLine) !== it.row.lineNo
                ? 0.2
                : it.row.insnsB.length === 0
                  ? 0.35
                  : 0.78
            "
            :stroke-dasharray="it.row.insnsB.length === 0 ? '3 3' : undefined"
          />
        </svg>

        <!-- 右栏: B 指令胶囊簇 -->
        <div class="vrb-col asm-col">
          <div
            v-for="it in ribbonScene.items"
            :key="'b-' + it.row.lineNo"
            class="vrb-cell asm-cell"
            :class="{ active: (selectedCLine ?? hoveredCLine) === it.row.lineNo }"
            :style="{ height: ROW_H + 'px' }"
            :title="it.tipB"
            @mouseenter="hoveredCLine = it.row.lineNo"
            @mouseleave="hoveredCLine = null"
            @click="selectedCLine = selectedCLine === it.row.lineNo ? null : it.row.lineNo"
          >
            <span class="cnt-badge" :class="{ zero: it.row.insnsB.length === 0 }">
              {{ it.row.insnsB.length }}
            </span>
            <div v-if="it.opcodesB.length" class="op-pills">
              <span v-for="(op, oi) in it.opcodesB" :key="oi" class="op-pill" :class="op.cat">
                {{ op.op }}
              </span>
            </div>
            <span v-else class="elim-tag ok">✓ 优化消除</span>
          </div>
        </div>
      </div>

      <!-- 按需点击/悬停单行时才渐进展开双侧原始指令对照 -->
      <div v-if="activeInspectedRow" class="vrb-hover-drawer">
        <div class="vhd-col">
          <div class="vhd-title">
            <span class="ab-dot a">A</span>
            <code>L{{ activeInspectedRow.lineNo }}</code> ({{ activeInspectedRow.insnsA.length }} insns)
          </div>
          <div class="vhd-codes">
            <code
              v-for="(ia, idx) in activeInspectedRow.insnsA.slice(0, 8)"
              :key="'da-' + idx"
              :title="ia.humanText"
            >
              <i class="dot" :class="ia.category" />{{ ia.code }}
            </code>
            <span v-if="!activeInspectedRow.insnsA.length" class="muted">∅ 无独立机器指令</span>
          </div>
        </div>
        <div class="vhd-col">
          <div class="vhd-title">
            <span class="ab-dot b">B</span>
            <code>L{{ activeInspectedRow.lineNo }}</code> ({{ activeInspectedRow.insnsB.length }} insns)
          </div>
          <div class="vhd-codes">
            <code
              v-for="(ib, idx) in activeInspectedRow.insnsB.slice(0, 8)"
              :key="'db-' + idx"
              :title="ib.humanText"
            >
              <i class="dot" :class="ib.category" />{{ ib.code }}
            </code>
            <span v-if="!activeInspectedRow.insnsB.length" class="ok-txt">✓ 已外提或消除</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.visual-ab-stage {
  display: flex;
  flex-direction: column;
  gap: 12px;
  color: #1e293b;
}

.vab-delta-strip {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding-bottom: 6px;
  border-bottom: 1px solid #e2e8f0;
}

.vab-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border-radius: 4px;
  background: #f1f5f9;
  font-size: 11.5px;
  cursor: help;
}

.vab-chip.good {
  background: #eaf5f1;
  color: #1f5447;
}

.vab-chip.simd {
  background: #e6eff3;
  color: #1e3a4c;
}

.vab-chip.loop {
  background: #fef6e8;
  color: #92400e;
}

.vab-chip.code {
  background: #f3eef8;
  color: #5b3277;
}

.vab-chip.warn {
  background: #fef3c7;
  color: #92400e;
}

.vc-ic {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10.5px;
  font-weight: 800;
  opacity: 0.78;
}

.vc-lbl {
  color: #64748b;
}

.vc-val {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-weight: 700;
}

.vab-layer-tabs {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.vab-layer-tabs button {
  background: #f8fafc;
  border: 1px solid #cbd5e1;
  color: #334155;
  padding: 3px 9px;
  border-radius: 3px;
  font-size: 11.2px;
  font-weight: 700;
  cursor: pointer;
}
.vab-layer-tabs button.active {
  background: var(--rvs-accent, #2f5568);
  border-color: var(--rvs-accent, #2f5568);
  color: #ffffff;
}
.vab-pin-btn.on {
  background: #eaf3f0 !important;
  border-color: var(--rvs-accent, #2f5568) !important;
  color: var(--rvs-accent, #2f5568) !important;
}
.vab-hint {
  margin-left: auto;
  font-size: 11px;
  color: #94a3b8;
}

.vab-diagrams-grid {
  display: grid;
  grid-template-columns: 1.15fr 0.9fr 1.15fr;
  gap: 14px;
  align-items: stretch;
  padding-bottom: 8px;
  border-bottom: 1px solid #e2e8f0;
}

.vab-dp-col,
.vab-butterfly-col {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.vdp-head {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11.8px;
}

.vdp-head.center {
  justify-content: center;
  color: #334155;
}

.vdp-sub {
  margin-left: auto;
  font-size: 11px;
  color: #64748b;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.ab-dot {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 17px;
  height: 17px;
  border-radius: 3px;
  font-size: 10.5px;
  font-weight: 700;
}

.ab-dot.a {
  background: #e2e8f0;
  color: #334155;
}

.ab-dot.b {
  background: var(--rvs-accent);
  color: #ffffff;
}

.dp-svg {
  width: 100%;
  height: auto;
  background: #fbfdff;
  border-radius: 4px;
}

.dp-title {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 9.8px;
  font-weight: 700;
  fill: #1e293b;
}

.dp-title.teal {
  fill: #1f5447;
}

.dp-title.warn {
  fill: #92400e;
}

.dp-sub {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 8.6px;
  fill: #64748b;
}

.bf-chart {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 10px;
  flex: 1;
  padding: 10px 6px;
  background: #fbfdff;
  border-radius: 4px;
}

.bf-row {
  display: grid;
  grid-template-columns: 1fr 74px 1fr;
  align-items: center;
  gap: 6px;
  cursor: help;
}

.bf-left,
.bf-right {
  display: flex;
  align-items: center;
  gap: 5px;
}

.bf-left {
  justify-content: flex-end;
}

.bf-axis-lbl {
  text-align: center;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10.5px;
  font-weight: 700;
  color: #334155;
}

.bf-track {
  flex: 1;
  height: 9px;
  background: #edf2f7;
  border-radius: 2px;
  overflow: hidden;
  display: flex;
}

.bf-track.left {
  justify-content: flex-end;
}

.bf-bar {
  display: block;
  height: 100%;
  border-radius: 2px;
}

.bf-num {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10.8px;
  font-weight: 700;
  color: #334155;
  min-width: 18px;
  text-align: center;
}

.bf-foot {
  display: flex;
  justify-content: space-between;
  font-size: 10.8px;
  color: #64748b;
}

.vab-ribbon-block {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.vrb-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 12px;
}

.vrb-legend {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 11px;
  color: #475569;
}

.dot {
  display: inline-block;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  margin-right: 4px;
}

.dot.stack {
  background: #d97706;
}

.dot.simd {
  background: #2e6b5e;
}

.dot.mem {
  background: var(--rvs-accent);
}

.dot.alu {
  background: #94a3b8;
}

.dot.branch {
  background: #7c5295;
}

.muted {
  color: #94a3b8;
}

.vrb-canvas {
  display: grid;
  grid-template-columns: 1.15fr 54px 1fr 54px 1fr;
  align-items: stretch;
  border-top: 1.5px solid #334155;
  border-bottom: 1.5px solid #334155;
  padding: 4px 0;
}

.vrb-col {
  display: flex;
  flex-direction: column;
}

.vrb-gutter-svg {
  width: 54px;
  height: 100%;
}

.vrb-cell {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 0 8px;
  box-sizing: border-box;
  border-bottom: 1px solid #f1f5f9;
  cursor: pointer;
  min-width: 0;
}

.vrb-cell:last-child {
  border-bottom: none;
}

.vrb-cell.active {
  background: #f1f6f9;
}

.c-cell {
  border-left: 3.5px solid var(--rvs-accent);
}

.ln-tag {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10.5px;
  color: #64748b;
  flex-shrink: 0;
}

.c-snippet {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.2px;
  color: #0f172a;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.diff-dot {
  margin-left: auto;
  font-size: 10px;
  font-weight: 800;
  color: #7c5295;
  background: #f3eef8;
  padding: 0 5px;
  border-radius: 3px;
}

.cnt-badge {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10.5px;
  font-weight: 700;
  min-width: 20px;
  height: 18px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 3px;
  background: #e2e8f0;
  color: #1e293b;
  flex-shrink: 0;
}

.cnt-badge.zero {
  background: #f1f5f9;
  color: #94a3b8;
}

.op-pills {
  display: flex;
  align-items: center;
  gap: 4px;
  overflow: hidden;
  flex-wrap: nowrap;
}

.op-pill {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10.4px;
  font-weight: 600;
  padding: 1px 5px;
  border-radius: 3px;
  white-space: nowrap;
  background: #f1f5f9;
  color: #475569;
}

.op-pill.stack {
  background: #fef3c7;
  color: #92400e;
}

.op-pill.simd {
  background: #dcebe6;
  color: #1f5447;
}

.op-pill.mem {
  background: #e6eff3;
  color: #244454;
}

.op-pill.branch {
  background: #ede9fe;
  color: #5b21b6;
}

.elim-tag {
  font-size: 10.8px;
  color: #94a3b8;
}

.elim-tag.ok,
.ok-txt {
  color: #2e6b5e;
  font-weight: 600;
}

.vrb-hover-drawer {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
  padding: 7px 10px;
  background: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
}

.vhd-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11.2px;
  font-weight: 700;
  margin-bottom: 4px;
}

.vhd-codes {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.vhd-codes code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10.8px;
  background: #ffffff;
  padding: 2px 6px;
  border-radius: 3px;
  border: 1px solid #e2e8f0;
  cursor: help;
}

@media (max-width: 1100px) {
  .vab-diagrams-grid {
    grid-template-columns: 1fr;
  }
  .vrb-canvas {
    grid-template-columns: 1fr;
  }
  .vrb-gutter-svg {
    display: none;
  }
}
</style>
