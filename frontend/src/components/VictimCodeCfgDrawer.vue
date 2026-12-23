<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  analyzeCProgramCfg,
  synthesizePrimitiveCCode,
  toSubscript,
  type CfgAstNode,
  type CfgBasicBlock,
  type ParsedProgramCfg,
} from '../utils/cCfgAnalyzer'
import { highlightCodeToHtml } from '../utils/codeHighlighter'

const props = withDefaults(
  defineProps<{
    uidKey: string
    programTitle: string
    programDesc?: string
    isSynthetic?: boolean
    syntheticKind?: string
    cCode?: string
    workingSetKb?: number
    strideBytes?: number
    accessMode?: string
    dutyPct?: number
    iterations?: number
    llcKb?: number
    isSelected?: boolean
    tagValues?: Record<string, number | string> | null
  }>(),
  {
    programDesc: '',
    isSynthetic: false,
    syntheticKind: 'cache',
    cCode: '',
    workingSetKb: 1024,
    strideBytes: 64,
    accessMode: 'write',
    dutyPct: 100,
    iterations: 4,
    llcKb: 1024,
    isSelected: false,
    tagValues: null,
  },
)

const emit = defineEmits<{
  (e: 'select-program'): void
  (e: 'edit-code'): void
  (
    e: 'update-synthetic-param',
    payload: {
      field: 'working_set_kb' | 'stride_bytes' | 'access_mode' | 'duty_pct' | 'iterations'
      value: number | string
    },
  ): void
}>()

const svgUid = `vcfg-${Math.random().toString(36).slice(2, 8)}`
const hoveredOmega = ref<string | null>(null)
const selectedNodeKey = ref<string>('')
const kappa = ref<number>(16)

const effectiveCode = computed(() => {
  if (!props.isSynthetic && props.cCode?.trim()) {
    return props.cCode.trim()
  }
  return synthesizePrimitiveCCode(props.syntheticKind || 'cache', {
    workingSetKb: props.workingSetKb,
    strideBytes: props.strideBytes,
    accessMode: props.accessMode,
    dutyPct: props.dutyPct,
    iterations: props.iterations,
  })
})

const parsedCfg = computed<ParsedProgramCfg>(() =>
  analyzeCProgramCfg(effectiveCode.value, {
    taskSymbol: 'τ',
    title: props.programTitle,
    tagValues: props.tagValues,
    workingSetKb: props.workingSetKb,
    iterations: props.iterations,
    llcKb: props.llcKb,
    kappa: kappa.value,
  }),
)

// ==================== 论文 Fig. 1 递归平面几何排版引擎 ====================
interface PlacedBlock {
  key: string
  x: number
  y: number
  w: number
  h: number
  block: CfgBasicBlock
  singletonUrLabel?: string
}

interface PlacedUrBox {
  key: string
  urIndex: number
  urLabel: string
  deltaText: string
  tagParamName?: string
  headerCode: string
  lineNo: number
  depth: number
  x: number
  y: number
  w: number
  h: number
  backEdgePath: string
  backLabelX: number
  backLabelY: number
  uniqueOmegas: string[]
}

interface PlacedEdge {
  d: string
  dashed?: boolean
}

interface PlacedBranchLabel {
  x: number
  y: number
  text: string
}

const BLK_W = 156
const BLK_H = 36
const V_GAP = 12
const LOOP_PAD_L = 42
const LOOP_PAD_R = 30
const LOOP_PAD_T = 11
const LOOP_PAD_B = 11
const BRANCH_H_GAP = 18

interface MeasuredBox {
  w: number
  h: number
  anchorOffsetX: number
  node: CfgAstNode
  childrenMeasured?: MeasuredBox[]
  elseMeasured?: MeasuredBox[]
  leftSeqW?: number
}

function measureSeq(list: CfgAstNode[]): { items: MeasuredBox[]; w: number; h: number; spineX: number } {
  if (list.length === 0) {
    return { items: [], w: BLK_W, h: 20, spineX: BLK_W / 2 }
  }
  const items = list.map(measureNode)
  let maxLeft = 0
  let maxRight = 0
  let totalH = 0
  items.forEach((it, idx) => {
    maxLeft = Math.max(maxLeft, it.anchorOffsetX)
    maxRight = Math.max(maxRight, it.w - it.anchorOffsetX)
    totalH += it.h + (idx > 0 ? V_GAP : 0)
  })
  return { items, w: maxLeft + maxRight, h: totalH, spineX: maxLeft }
}

function measureNode(nd: CfgAstNode): MeasuredBox {
  if (nd.kind === 'block') {
    const extraR = nd.urIndex ? 26 : 0
    return { w: BLK_W + extraR, h: BLK_H, anchorOffsetX: BLK_W / 2, node: nd }
  }
  if (nd.kind === 'loop') {
    const inner = measureSeq(nd.children)
    return {
      w: LOOP_PAD_L + inner.w + LOOP_PAD_R,
      h: LOOP_PAD_T + inner.h + LOOP_PAD_B,
      anchorOffsetX: LOOP_PAD_L + inner.spineX,
      node: nd,
      childrenMeasured: inner.items,
    }
  }
  const leftM = measureSeq(nd.thenNodes)
  const rightM = nd.elseNodes.length > 0 ? measureSeq(nd.elseNodes) : { items: [], w: 34, h: leftM.h, spineX: 17 }
  return {
    w: leftM.w + BRANCH_H_GAP + rightM.w,
    h: 20 + Math.max(leftM.h, rightM.h) + 12,
    anchorOffsetX: leftM.w + BRANCH_H_GAP / 2,
    node: nd,
    childrenMeasured: leftM.items,
    elseMeasured: rightM.items,
    leftSeqW: leftM.w,
  }
}

const cfgScene = computed(() => {
  const parsed = parsedCfg.value
  const urBoxes: PlacedUrBox[] = []
  const blocks: PlacedBlock[] = []
  const edges: PlacedEdge[] = []
  const branchLabels: PlacedBranchLabel[] = []

  const rootSeq = measureSeq(parsed.nodes)
  const outerPadX = 22
  const outerPadT = 14
  const outerPadB = 26
  const sceneW = Math.max(268, rootSeq.w + outerPadX * 2)
  const spineX = outerPadX + rootSeq.spineX

  function placeSeq(items: MeasuredBox[], targetSpineX: number, startY: number): { entryY: number; exitY: number } {
    let curY = startY
    let prevExitY: number | null = null
    let firstEntryY = startY

    items.forEach((m, idx) => {
      const boxLeft = targetSpineX - m.anchorOffsetX
      const res = placeSingle(m, boxLeft, curY, targetSpineX)
      if (idx === 0) firstEntryY = res.entryY
      if (prevExitY !== null) {
        edges.push({
          d: `M ${targetSpineX.toFixed(1)} ${prevExitY.toFixed(1)} L ${targetSpineX.toFixed(1)} ${res.entryY.toFixed(1)}`,
        })
      }
      prevExitY = res.exitY
      curY += m.h + V_GAP
    })

    return { entryY: firstEntryY, exitY: prevExitY ?? startY }
  }

  function placeSingle(
    m: MeasuredBox,
    leftX: number,
    topY: number,
    mySpineX: number,
  ): { entryY: number; exitY: number } {
    const nd = m.node
    if (nd.kind === 'block') {
      const bx = mySpineX - BLK_W / 2
      const singletonLbl = nd.urIndex ? `U${toSubscript(nd.urIndex)}` : undefined
      blocks.push({
        key: nd.block.id,
        x: bx,
        y: topY,
        w: BLK_W,
        h: BLK_H,
        block: nd.block,
        singletonUrLabel: singletonLbl,
      })
      return { entryY: topY, exitY: topY + BLK_H }
    }

    if (nd.kind === 'loop') {
      const rectX = leftX + 24
      const rectW = Math.max(BLK_W + 16, m.w - 48)
      const rectY = topY
      const rectH = m.h
      const innerRes = placeSeq(m.childrenMeasured || [], mySpineX, topY + LOOP_PAD_T)

      const backLaneX = rectX - 8.5
      const botTapY = Math.min(rectY + rectH - 5, innerRes.exitY + 6)
      const topTapY = Math.max(rectY + 5, innerRes.entryY - 5)
      const backPath = [
        `M ${mySpineX.toFixed(1)} ${innerRes.exitY.toFixed(1)}`,
        `L ${mySpineX.toFixed(1)} ${botTapY.toFixed(1)}`,
        `L ${backLaneX.toFixed(1)} ${botTapY.toFixed(1)}`,
        `L ${backLaneX.toFixed(1)} ${topTapY.toFixed(1)}`,
        `L ${(mySpineX - 3).toFixed(1)} ${topTapY.toFixed(1)}`,
      ].join(' ')

      urBoxes.push({
        key: nd.urLabel,
        urIndex: nd.urIndex,
        urLabel: nd.urLabel,
        deltaText: nd.deltaText,
        tagParamName: nd.tagParamName,
        headerCode: nd.headerCode,
        lineNo: nd.lineNo,
        depth: nd.depth,
        x: rectX,
        y: rectY,
        w: rectW,
        h: rectH,
        backEdgePath: backPath,
        backLabelX: backLaneX - 3,
        backLabelY: (topTapY + botTapY) / 2 + 3,
        uniqueOmegas: nd.uniqueOmegas,
      })

      return { entryY: innerRes.entryY, exitY: rectY + rectH }
    }

    const splitY = topY + 4
    const childStartY = topY + 18
    const leftW = m.leftSeqW || BLK_W
    const leftItems = m.childrenMeasured || []
    const rightItems = m.elseMeasured || []

    const leftInner = measureSeq(nd.thenNodes)
    const leftSpineX = leftX + leftInner.spineX
    const rightInner = nd.elseNodes.length ? measureSeq(nd.elseNodes) : { spineX: 17 }
    const rightSpineX = leftX + leftW + BRANCH_H_GAP + rightInner.spineX

    branchLabels.push({ x: mySpineX, y: splitY - 2, text: `if (${nd.condText})` })

    const lRes = placeSeq(leftItems, leftSpineX, childStartY)
    edges.push({
      d: `M ${mySpineX.toFixed(1)} ${splitY.toFixed(1)} L ${leftSpineX.toFixed(1)} ${splitY.toFixed(1)} L ${leftSpineX.toFixed(1)} ${lRes.entryY.toFixed(1)}`,
    })

    let maxExit = lRes.exitY
    let rExitY = childStartY + 22
    if (rightItems.length > 0) {
      const rRes = placeSeq(rightItems, rightSpineX, childStartY)
      rExitY = rRes.exitY
      maxExit = Math.max(maxExit, rExitY)
      edges.push({
        d: `M ${mySpineX.toFixed(1)} ${splitY.toFixed(1)} L ${rightSpineX.toFixed(1)} ${splitY.toFixed(1)} L ${rightSpineX.toFixed(1)} ${rRes.entryY.toFixed(1)}`,
      })
    } else {
      rExitY = maxExit
      edges.push({
        d: `M ${mySpineX.toFixed(1)} ${splitY.toFixed(1)} L ${rightSpineX.toFixed(1)} ${splitY.toFixed(1)} L ${rightSpineX.toFixed(1)} ${(maxExit + 7).toFixed(1)}`,
        dashed: true,
      })
    }

    const joinY = maxExit + 9
    edges.push({
      d: `M ${leftSpineX.toFixed(1)} ${lRes.exitY.toFixed(1)} L ${leftSpineX.toFixed(1)} ${joinY.toFixed(1)} L ${mySpineX.toFixed(1)} ${joinY.toFixed(1)}`,
    })
    edges.push({
      d: `M ${rightSpineX.toFixed(1)} ${rExitY.toFixed(1)} L ${rightSpineX.toFixed(1)} ${joinY.toFixed(1)} L ${mySpineX.toFixed(1)} ${joinY.toFixed(1)}`,
      dashed: rightItems.length === 0,
    })
    return { entryY: splitY, exitY: joinY }
  }

  placeSeq(rootSeq.items, spineX, outerPadT)
  urBoxes.sort((a, b) => a.depth - b.depth)

  return {
    width: sceneW,
    height: Math.max(168, outerPadT + rootSeq.h + outerPadB),
    centerX: spineX,
    urBoxes,
    blocks,
    edges,
    branchLabels,
  }
})

// 代码行到 U_x / b_i 的双向映射（实现论文代码块与右侧控制流图一一对应）
const codeLineRows = computed(() => {
  const rawLines = effectiveCode.value.split('\n')
  const urByLine = new Map<number, PlacedUrBox>()
  cfgScene.value.urBoxes.forEach((u) => {
    if (!urByLine.has(u.lineNo)) urByLine.set(u.lineNo, u)
  })
  const blksByLine = new Map<number, CfgBasicBlock[]>()
  parsedCfg.value.blocks.forEach((b) => {
    const arr = blksByLine.get(b.lineNo) || []
    if (!arr.some((x) => x.id === b.id)) {
      arr.push(b)
      blksByLine.set(b.lineNo, arr)
    }
  })

  const highlightVals = [
    props.workingSetKb,
    (props.workingSetKb || 1024) * 1024,
    props.strideBytes,
    props.dutyPct,
    props.iterations,
    ...Object.values(props.tagValues || {}),
  ]

  return rawLines.map((text, idx) => {
    const ln = idx + 1
    const ur = urByLine.get(ln) || null
    const blks = blksByLine.get(ln) || []
    return {
      ln,
      text,
      html: highlightCodeToHtml(text, 'c', highlightVals),
      ur,
      blks,
    }
  })
})

const inspectedNodeNote = computed(() => {
  const hitBlk = parsedCfg.value.blocks.find((b) => b.id === selectedNodeKey.value)
  if (hitBlk) {
    const vuln =
      hitBlk.cacClass === 'L1_HIT'
        ? 'L1 常命中 (不受跨核驱逐)'
        : hitBlk.cacClass === 'LLC_CR'
          ? `共享 LLC 敏感 (复用距离 age=${hitBlk.estAge} < ${kappa.value}路，并发核访问 ≥${Math.max(1, kappa.value - hitBlk.estAge)} 个异址块即触发驱逐)`
          : hitBlk.cacClass === 'CAP_MISS'
            ? `超缓存流式访问 (age=${hitBlk.estAge} ≥ ${kappa.value}路，直接竞争总线与 DRAM 行缓冲)`
            : '标量计算/同步基本块'
    return {
      tag: hitBlk.id,
      summary: `${hitBlk.accessExpr} (${hitBlk.rwMode}) · 第 ${hitBlk.lineNo} 行`,
      detail: hitBlk.omegaId ? `数据块组 ${hitBlk.omegaId} (${hitBlk.bufferName}) · ${vuln}` : vuln,
    }
  }
  const hitUr = cfgScene.value.urBoxes.find((u) => u.urLabel === selectedNodeKey.value)
  if (hitUr) {
    return {
      tag: hitUr.urLabel,
      summary: `循环区域执行次数 δ = ${hitUr.deltaText} · 嵌套第 ${hitUr.depth} 层 (第 ${hitUr.lineNo} 行)`,
      detail: `区域访问块集合 Ω = { ${hitUr.uniqueOmegas.join(', ') || '标量'} }`,
    }
  }
  return null
})

function urFillByDepth(depth: number): string {
  if (depth <= 1) return '#f1f5f9'
  if (depth === 2) return '#e6edf4'
  if (depth === 3) return '#dbe5ef'
  return '#d0dde9'
}

function isBlockDimmed(blk: CfgBasicBlock): boolean {
  if (!hoveredOmega.value) return false
  return blk.omegaId !== hoveredOmega.value
}

function onParamInput(
  field: 'working_set_kb' | 'stride_bytes' | 'access_mode' | 'duty_pct' | 'iterations',
  val: number | string,
) {
  if (!props.isSelected) {
    emit('select-program')
  }
  emit('update-synthetic-param', { field, value: val })
}
</script>

<template>
  <div class="vcd-drawer" @click.stop>
    <p v-if="programDesc" class="vcd-desc-note">{{ programDesc }}</p>

    <!-- 合成程序专属：内联单行参数速调条 -->
    <div v-if="isSynthetic" class="vcd-synth-bar">
      <span class="vsb-tag">参数调节</span>
      <div class="vsb-fields">
        <label>
          <span>工作集(KiB)</span>
          <input
            :value="workingSetKb"
            type="number"
            min="4"
            max="65536"
            step="1"
            @change="onParamInput('working_set_kb', Math.max(4, Number(($event.target as HTMLInputElement).value) || 1024))"
          />
        </label>
        <label>
          <span>步长(B)</span>
          <input
            :value="strideBytes"
            type="number"
            min="1"
            max="65536"
            step="1"
            title="支持元素级 <64B (1/2/4/8/16/32 B)、缓存行 64B、跨页 4096B、跨行 8192B 等任意步长"
            @change="onParamInput('stride_bytes', Math.max(1, Number(($event.target as HTMLInputElement).value) || 64))"
          />
        </label>
        <label>
          <span>访存模式</span>
          <select
            :value="accessMode"
            @change="onParamInput('access_mode', ($event.target as HTMLSelectElement).value)"
          >
            <option value="write">写入</option>
            <option value="read_write">读改写</option>
            <option value="read">只读</option>
            <option value="random">随机</option>
          </select>
        </label>
        <label v-if="syntheticKind === 'tim_duty_mixer'">
          <span>占空比(%)</span>
          <input
            :value="dutyPct"
            type="number"
            min="10"
            max="100"
            step="5"
            @change="onParamInput('duty_pct', Number(($event.target as HTMLInputElement).value) || 75)"
          />
        </label>
        <label>
          <span>单轮迭代</span>
          <input
            :value="iterations"
            type="number"
            min="1"
            max="200"
            step="1"
            @change="onParamInput('iterations', Number(($event.target as HTMLInputElement).value) || 4)"
          />
        </label>
      </div>
    </div>

    <!-- 左右并列主体：左 = 论文级带 U_x / b_i 标注的 C 代码块；右 = 论文 Fig. 1 控制流与块地址复用结构图 -->
    <div class="vcd-split">
      <!-- 左栏：C 代码块（每行左侧标注对应的循环区域 U_x 或访存基本块 b_i · ω_i） -->
      <div class="vcd-code-pane">
        <div class="vcd-pane-hd">
          <div class="vph-left">
            <span class="vph-badge">C 代码块</span>
            <strong>核心访存循环与基本块映射</strong>
          </div>
          <button type="button" class="vph-edit-link" @click="emit('edit-code')">
            编辑源码 →
          </button>
        </div>

        <div class="vcd-code-scroll">
          <div
            v-for="row in codeLineRows"
            :key="row.ln"
            class="vcd-code-line"
            :class="{
              active:
                row.blks.some(
                  (b) => selectedNodeKey === b.id || Boolean(hoveredOmega && b.omegaId === hoveredOmega),
                ) || Boolean(row.ur && selectedNodeKey === row.ur.urLabel),
            }"
            @mouseenter="row.blks[0]?.omegaId && (hoveredOmega = row.blks[0].omegaId)"
            @mouseleave="hoveredOmega = null"
            @click="
              row.blks[0]
                ? (selectedNodeKey = selectedNodeKey === row.blks[0].id ? '' : row.blks[0].id)
                : row.ur
                  ? (selectedNodeKey = selectedNodeKey === row.ur.urLabel ? '' : row.ur.urLabel)
                  : null
            "
          >
            <span class="vcl-ln">{{ row.ln }}</span>
            <span class="vcl-gutter">
              <template v-if="row.blks.length > 0">
                <span
                  v-for="bk in row.blks"
                  :key="bk.id"
                  class="vcl-blk-tag"
                  :style="{ background: bk.fill, borderColor: bk.stroke }"
                  :title="`对应右侧基本块 ${bk.id}${bk.omegaId ? ' · 块地址组 ' + bk.omegaId : ''}`"
                  @click.stop="selectedNodeKey = selectedNodeKey === bk.id ? '' : bk.id"
                >
                  {{ bk.id }}<template v-if="bk.omegaId && row.blks.length === 1">·{{ bk.omegaId }}</template>
                </span>
              </template>
              <span
                v-else-if="row.ur"
                class="vcl-ur-tag"
                :title="`对应右侧循环区域 ${row.ur.urLabel} (执行 ${row.ur.deltaText})`"
              >
                {{ row.ur.urLabel }}·{{ row.ur.deltaText }}
              </span>
            </span>
            <code class="vcl-src" v-html="row.html || '&nbsp;'" />
          </div>
        </div>
      </div>

      <!-- 右栏：论文 Fig. 1 风格控制流与缓存块地址复用结构图 -->
      <div class="vcd-cfg-pane">
        <div class="vcd-pane-hd">
          <div class="vph-left">
            <span class="vph-badge">代码结构图</span>
            <strong>循环区域 U<sub>x</sub> 与缓存块复用流图</strong>
          </div>
          <span class="vph-stats">
            区域 <b>{{ parsedCfg.totalUrs }}</b> · 嵌套 <b>{{ parsedCfg.summaryStats.maxNestDepth }}层</b> · 易受跨核驱逐
            <b>{{ parsedCfg.summaryStats.crVulnerableRefs }}项</b>
          </span>
        </div>

        <!-- 访存数据块基址颜色图例（同色 = 访问同一缓存数据块组 ω_i） -->
        <div v-if="parsedCfg.addressGroups.length > 0" class="vcd-omega-strip">
          <span class="vos-lbl">数据块组：</span>
          <span
            v-for="ag in parsedCfg.addressGroups"
            :key="ag.omegaId"
            class="vos-chip"
            :style="{ background: ag.fill, borderColor: ag.stroke, color: ag.textFill }"
            @mouseenter="hoveredOmega = ag.omegaId"
            @mouseleave="hoveredOmega = null"
          >
            <b>{{ ag.omegaId }}</b> {{ ag.bufferName }} ({{ ag.accessCount }}处)
          </span>
        </div>

        <div class="vcd-svg-stage">
          <svg
            :viewBox="`0 0 ${cfgScene.width} ${cfgScene.height}`"
            class="vcd-svg"
            :style="{ maxWidth: `${Math.max(300, cfgScene.width)}px` }"
          >
            <defs>
              <marker
                :id="`${svgUid}-arr`"
                viewBox="0 0 10 10"
                refX="8.5"
                refY="5"
                markerWidth="5.5"
                markerHeight="5.5"
                orient="auto-start-reverse"
              >
                <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="#334155" />
              </marker>
              <marker
                :id="`${svgUid}-back`"
                viewBox="0 0 10 10"
                refX="8"
                refY="5"
                markerWidth="5.2"
                markerHeight="5.2"
                orient="auto"
              >
                <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="var(--rvs-ramp-darker, var(--rvs-accent))" />
              </marker>
            </defs>

            <!-- 循环无序区域 U_x 底框 + 左侧回边 δ_x× -->
            <g
              v-for="ur in cfgScene.urBoxes"
              :key="ur.key"
              class="vcd-ur-node"
              @click.stop="selectedNodeKey = selectedNodeKey === ur.urLabel ? '' : ur.urLabel"
            >
              <rect
                :x="ur.x"
                :y="ur.y"
                :width="ur.w"
                :height="ur.h"
                rx="3"
                :fill="urFillByDepth(ur.depth)"
                :stroke="selectedNodeKey === ur.urLabel ? 'var(--rvs-accent)' : '#94a3b8'"
                :stroke-width="selectedNodeKey === ur.urLabel ? 1.8 : 1.1"
              />
              <path
                :d="ur.backEdgePath"
                fill="none"
                stroke="var(--rvs-ramp-darker, var(--rvs-accent))"
                stroke-width="1.2"
                :marker-end="`url(#${svgUid}-back)`"
              />
              <text
                :x="ur.backLabelX"
                :y="ur.backLabelY"
                text-anchor="end"
                font-size="10"
                font-weight="700"
                fill="var(--rvs-ramp-darker, var(--rvs-accent))"
                font-family="Consolas, 'Times New Roman', serif"
              >
                {{ ur.deltaText }}
              </text>
              <text
                :x="ur.x + ur.w + 5"
                :y="ur.y + ur.h / 2 + 4"
                text-anchor="start"
                font-size="12"
                font-style="italic"
                font-weight="700"
                fill="#1e293b"
                font-family="'Times New Roman', Georgia, serif"
              >
                {{ ur.urLabel }}
              </text>
            </g>

            <!-- 顺序/分支控制流边 -->
            <path
              v-for="(ed, ei) in cfgScene.edges"
              :key="'ed-' + ei"
              :d="ed.d"
              fill="none"
              stroke="#334155"
              stroke-width="1.2"
              :stroke-dasharray="ed.dashed ? '3 2' : 'none'"
              :marker-end="`url(#${svgUid}-arr)`"
            />

            <text
              v-for="(bl, bi) in cfgScene.branchLabels"
              :key="'bl-' + bi"
              :x="bl.x"
              :y="bl.y"
              text-anchor="middle"
              font-size="9"
              fill="#475569"
              font-family="Consolas, monospace"
            >
              {{ bl.text }}
            </text>

            <!-- 访存基本块 b_i -->
            <g
              v-for="pb in cfgScene.blocks"
              :key="pb.key"
              class="vcd-blk-node"
              :opacity="isBlockDimmed(pb.block) ? 0.32 : 1"
              @mouseenter="hoveredOmega = pb.block.omegaId"
              @mouseleave="hoveredOmega = null"
              @click.stop="selectedNodeKey = selectedNodeKey === pb.block.id ? '' : pb.block.id"
            >
              <rect
                :x="pb.x"
                :y="pb.y"
                :width="pb.w"
                :height="pb.h"
                rx="3"
                :fill="pb.block.fill"
                :stroke="selectedNodeKey === pb.block.id ? 'var(--rvs-accent)' : pb.block.stroke"
                :stroke-width="selectedNodeKey === pb.block.id ? 2.1 : 1.25"
              />
              <text
                :x="pb.x + 9"
                :y="pb.y + 22"
                font-size="12.4"
                font-style="italic"
                font-weight="700"
                fill="#0f172a"
                font-family="'Times New Roman', Georgia, serif"
              >
                {{ pb.block.id }}
              </text>
              <text
                :x="pb.x + 33"
                :y="pb.y + 15"
                font-size="9.4"
                font-weight="700"
                fill="#1e293b"
                font-family="Consolas, monospace"
              >
                {{ pb.block.accessExpr }}
              </text>
              <text
                :x="pb.x + 33"
                :y="pb.y + 27"
                font-size="8.6"
                fill="#475569"
                font-family="Consolas, 'Microsoft YaHei', sans-serif"
              >
                {{ pb.block.omegaId ? `${pb.block.omegaId} · ${pb.block.rwMode} · age=${pb.block.estAge}` : pb.block.rwMode }}
              </text>
              <text
                v-if="pb.singletonUrLabel"
                :x="pb.x + pb.w + 5"
                :y="pb.y + pb.h / 2 + 4"
                font-size="12"
                font-style="italic"
                font-weight="700"
                fill="#1e293b"
                font-family="'Times New Roman', Georgia, serif"
              >
                {{ pb.singletonUrLabel }}
              </text>
            </g>

            <text
              :x="cfgScene.centerX"
              :y="cfgScene.height - 7"
              text-anchor="middle"
              font-size="11"
              font-weight="700"
              fill="#475569"
              font-family="'Times New Roman', 'Microsoft YaHei', sans-serif"
            >
              τ · {{ programTitle }}
            </text>
          </svg>
        </div>

        <!-- 点击任意 b_i 或 U_x 后的单行解析说明 -->
        <div v-if="inspectedNodeNote" class="vcd-inspect-bar">
          <span class="vib-tag">{{ inspectedNodeNote.tag }}</span>
          <strong>{{ inspectedNodeNote.summary }}</strong>
          <span>{{ inspectedNodeNote.detail }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.vcd-drawer {
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px dashed var(--rvs-border-strong);
  display: flex;
  flex-direction: column;
  gap: 8px;
  cursor: default;
}
.vcd-desc-note {
  margin: 0;
  font-size: 12px;
  color: var(--rvs-text-muted);
  line-height: 1.45;
}

.vcd-synth-bar {
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  border-radius: 8px;
  padding: 7px 12px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.vsb-tag {
  font-size: 11.5px;
  font-weight: 700;
  color: var(--rvs-ramp-darker, var(--rvs-accent));
}
.vsb-fields {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.vsb-fields label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11.3px;
  font-weight: 600;
  color: var(--rvs-text-muted);
}
.vsb-fields input,
.vsb-fields select {
  padding: 3px 6px;
  border-radius: 6px;
  border: 1px solid var(--rvs-border-strong);
  background: var(--rvs-bg-panel);
  color: var(--rvs-text-main);
  font-size: 11.8px;
  font-weight: 700;
  font-family: Consolas, monospace;
}
.vsb-fields input {
  width: 68px;
}

.vcd-split {
  display: grid;
  grid-template-columns: 1.15fr 1fr;
  gap: 12px;
  align-items: stretch;
}
@media (max-width: 960px) {
  .vcd-split {
    grid-template-columns: 1fr;
  }
}

.vcd-code-pane,
.vcd-cfg-pane {
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border);
  border-radius: 8px;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.vcd-pane-hd {
  background: var(--rvs-bg-sub);
  border-bottom: 1px solid var(--rvs-border);
  padding: 6px 11px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.vph-left {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 12px;
  color: var(--rvs-text-main);
}
.vph-badge {
  font-size: 10.5px;
  font-weight: 700;
  padding: 1.5px 7px;
  border-radius: 4px;
  background: var(--rvs-accent-soft);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
}
.vph-edit-link {
  border: none;
  background: transparent;
  color: var(--rvs-ramp-darker, var(--rvs-accent));
  font-size: 11.5px;
  font-weight: 700;
  cursor: pointer;
  padding: 0;
}
.vph-edit-link:hover {
  text-decoration: underline;
}
.vph-stats {
  font-size: 11.2px;
  color: var(--rvs-text-muted);
}
.vph-stats b {
  color: var(--rvs-text-main);
}

.vcd-code-scroll {
  padding: 6px 0;
  max-height: 310px;
  overflow: auto;
  background: #fafbfc;
  font-family: Consolas, 'JetBrains Mono', monospace;
  font-size: 11.8px;
  line-height: 1.55;
}
.vcd-code-line {
  display: grid;
  grid-template-columns: 26px 82px minmax(0, 1fr);
  align-items: baseline;
  gap: 6px;
  padding: 1px 10px 1px 6px;
  cursor: pointer;
}
.vcd-code-line:hover,
.vcd-code-line.active {
  background: var(--rvs-accent-soft);
}
.vcl-ln {
  text-align: right;
  color: #94a3b8;
  font-size: 10.8px;
  user-select: none;
}
.vcl-gutter {
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  gap: 3px;
}
.vcl-blk-tag {
  font-size: 10px;
  font-weight: 700;
  padding: 0 5px;
  border-radius: 3px;
  border: 1px solid;
  color: #1e293b;
  line-height: 1.35;
  white-space: nowrap;
}
.vcl-ur-tag {
  font-size: 10px;
  font-weight: 700;
  padding: 0 5px;
  border-radius: 3px;
  background: #e2e8f0;
  color: #334155;
  line-height: 1.35;
  white-space: nowrap;
}
.vcl-src {
  white-space: pre;
  color: #1e293b;
}

/* 学术浅色代码块语法着色 */
.vcl-src :deep(.hl-kw) {
  color: #0f4c81;
  font-weight: 700;
}
.vcl-src :deep(.hl-type) {
  color: #2b6cb0;
}
.vcl-src :deep(.hl-num) {
  color: #9c4221;
}
.vcl-src :deep(.hl-param) {
  background: var(--rvs-accent-soft);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
  font-weight: 700;
  padding: 0 3px;
  border-radius: 3px;
}
.vcl-src :deep(.hl-cmt) {
  color: #64748b;
  font-style: italic;
}
.vcl-src :deep(.hl-prep) {
  color: #6b46c1;
  font-weight: 600;
}

.vcd-omega-strip {
  padding: 5px 10px;
  border-bottom: 1px solid var(--rvs-border);
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
  font-size: 10.8px;
}
.vos-lbl {
  color: var(--rvs-text-muted);
  font-weight: 600;
}
.vos-chip {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 1px 6px;
  border: 1px solid;
  border-radius: 3px;
  font-family: Consolas, 'Microsoft YaHei', sans-serif;
  cursor: pointer;
}

.vcd-svg-stage {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 8px 10px;
  overflow: auto;
  max-height: 310px;
}
.vcd-svg {
  width: 100%;
  height: auto;
  display: block;
}
.vcd-ur-node,
.vcd-blk-node {
  cursor: pointer;
}

.vcd-inspect-bar {
  border-top: 1px solid var(--rvs-border);
  background: var(--rvs-bg-sub);
  padding: 5px 10px;
  font-size: 11.2px;
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  color: var(--rvs-text-muted);
}
.vcd-inspect-bar strong {
  color: var(--rvs-text-main);
  font-family: Consolas, 'Microsoft YaHei', sans-serif;
}
.vib-tag {
  font-family: 'Times New Roman', Georgia, serif;
  font-style: italic;
  font-weight: 700;
  background: var(--rvs-accent-soft);
  color: var(--rvs-ramp-darker, var(--rvs-accent));
  padding: 1px 6px;
  border-radius: 4px;
}
</style>
