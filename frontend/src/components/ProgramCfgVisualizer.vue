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

const props = withDefaults(
  defineProps<{
    cCode: string
    programTitle?: string
    tagValues?: Record<string, number | string> | null
    workingSetKb?: number
    iterations?: number
    llcKb?: number
    /** 若当前节点自身就是后台干扰核，可指定单核视图或仍与 CPU 0 对照 */
    role?: 'victim' | 'interferer'
    coRunnerPrimitive?: string
    coRunnerTitle?: string
    coRunnerCode?: string
    coRunnerWsKb?: number
    coRunnerStrideBytes?: number
    coRunnerAccessMode?: string
  }>(),
  {
    programTitle: '被测程序',
    tagValues: null,
    workingSetKb: 1024,
    iterations: 4,
    llcKb: 1024,
    role: 'victim',
    coRunnerPrimitive: 'row_buffer',
    coRunnerTitle: '',
    coRunnerCode: '',
    coRunnerWsKb: 2048,
    coRunnerStrideBytes: 8192,
    coRunnerAccessMode: 'random',
  },
)

const viewTab = ref<'single_cfg' | 'corun_cfg' | 'cr_timeline'>('single_cfg')
const pinCrTable = ref<boolean>(false)
const kappa = ref<number>(16)
const selectedCoPrim = ref<string>(props.coRunnerPrimitive || 'row_buffer')
const hoveredOmega = ref<string | null>(null)
const selectedItemKey = ref<string>('')

const coPrimOptions = [
  { key: 'cache', label: '并发干扰: 共享缓存写入干扰', ws: 1024, st: 64, mode: 'write' },
  { key: 'row_buffer', label: '并发干扰: DRAM 跨行访问冲突', ws: 2048, st: 8192, mode: 'random' },
  { key: 'tlb', label: '并发干扰: TLB 跨页表访问', ws: 2048, st: 4096, mode: 'read_write' },
  { key: 'ss_ptr_chase', label: '并发干扰: 随机链表指针访存', ws: 1024, st: 64, mode: 'random' },
  { key: 'bus_coherency', label: '并发干扰: 多核原子锁总线争用', ws: 512, st: 64, mode: 'read_write' },
]

const tauCfg = computed<ParsedProgramCfg>(() =>
  analyzeCProgramCfg(props.cCode, {
    taskSymbol: props.role === 'interferer' ? "τ'" : 'τ',
    title: props.programTitle,
    tagValues: props.tagValues,
    workingSetKb: props.workingSetKb,
    iterations: props.iterations,
    llcKb: props.llcKb,
    kappa: kappa.value,
  }),
)

const tauPrimeCfg = computed<ParsedProgramCfg>(() => {
  if (props.role === 'interferer') {
    const vCode = synthesizePrimitiveCCode('sliding_window_2d', {
      workingSetKb: props.llcKb,
      iterations: 4,
    })
    return analyzeCProgramCfg(vCode, {
      taskSymbol: 'τ',
      title: '对照程序 (二维滑窗图像规约)',
      workingSetKb: props.llcKb,
      llcKb: props.llcKb,
      kappa: kappa.value,
    })
  }
  const opt = coPrimOptions.find((o) => o.key === selectedCoPrim.value) || coPrimOptions[1]
  const pCode =
    props.coRunnerCode && selectedCoPrim.value === props.coRunnerPrimitive
      ? props.coRunnerCode
      : synthesizePrimitiveCCode(opt.key, {
          workingSetKb: opt.ws,
          strideBytes: opt.st,
          accessMode: opt.mode,
        })
  return analyzeCProgramCfg(pCode, {
    taskSymbol: "τ'",
    title: props.coRunnerTitle && selectedCoPrim.value === props.coRunnerPrimitive ? props.coRunnerTitle : opt.label,
    workingSetKb: opt.ws,
    llcKb: props.llcKb,
    kappa: kappa.value,
  })
})

// ==================== 递归平面几何排版引擎 (对齐论文 Fig. 1) ====================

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

interface CfgSvgScene {
  width: number
  height: number
  centerX: number
  taskSymbol: string
  title: string
  urBoxes: PlacedUrBox[]
  blocks: PlacedBlock[]
  edges: PlacedEdge[]
  branchLabels: PlacedBranchLabel[]
}

const BLK_W = 152
const BLK_H = 36
const V_GAP = 13
const LOOP_PAD_L = 34
const LOOP_PAD_R = 24
const LOOP_PAD_T = 12
const LOOP_PAD_B = 12
const BRANCH_H_GAP = 20

interface MeasuredBox {
  w: number
  h: number
  anchorOffsetX: number // spine X offset from left of bounding box
  node: CfgAstNode
  childrenMeasured?: MeasuredBox[]
  elseMeasured?: MeasuredBox[]
  leftSeqW?: number
  rightSeqW?: number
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
  return {
    items,
    w: maxLeft + maxRight,
    h: totalH,
    spineX: maxLeft,
  }
}

function measureNode(nd: CfgAstNode): MeasuredBox {
  if (nd.kind === 'block') {
    const extraR = nd.urIndex ? 26 : 0
    return {
      w: BLK_W + extraR,
      h: BLK_H,
      anchorOffsetX: BLK_W / 2,
      node: nd,
    }
  }
  if (nd.kind === 'loop') {
    const inner = measureSeq(nd.children)
    const w = LOOP_PAD_L + inner.w + LOOP_PAD_R
    const h = LOOP_PAD_T + inner.h + LOOP_PAD_B
    return {
      w,
      h,
      anchorOffsetX: LOOP_PAD_L + inner.spineX,
      node: nd,
      childrenMeasured: inner.items,
    }
  }
  // branch
  const leftM = measureSeq(nd.thenNodes)
  const rightM = nd.elseNodes.length > 0 ? measureSeq(nd.elseNodes) : { items: [], w: 36, h: leftM.h, spineX: 18 }
  const w = leftM.w + BRANCH_H_GAP + rightM.w
  const h = 22 + Math.max(leftM.h, rightM.h) + 14
  return {
    w,
    h,
    anchorOffsetX: leftM.w + BRANCH_H_GAP / 2,
    node: nd,
    childrenMeasured: leftM.items,
    elseMeasured: rightM.items,
    leftSeqW: leftM.w,
    rightSeqW: rightM.w,
  }
}

function buildCfgScene(parsed: ParsedProgramCfg): CfgSvgScene {
  const urBoxes: PlacedUrBox[] = []
  const blocks: PlacedBlock[] = []
  const edges: PlacedEdge[] = []
  const branchLabels: PlacedBranchLabel[] = []
  const isPrime = parsed.taskSymbol === "τ'"

  const rootSeq = measureSeq(parsed.nodes)
  const outerPadX = 24
  const outerPadT = 18
  const outerPadB = 34
  const sceneW = Math.max(270, rootSeq.w + outerPadX * 2)
  const spineX = outerPadX + rootSeq.spineX

  function placeSeq(
    items: MeasuredBox[],
    targetSpineX: number,
    startY: number,
  ): { entryY: number; exitY: number } {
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

    return {
      entryY: firstEntryY,
      exitY: prevExitY ?? startY,
    }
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
      const singletonLbl = nd.urIndex ? `${isPrime ? "U'" : 'U'}${toSubscript(nd.urIndex)}` : undefined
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
      // Shaded UR rectangle excludes outer label gutter so back-edge sits cleanly on the left like Fig. 1
      const rectX = leftX + 20
      const rectW = Math.max(BLK_W + 16, m.w - 38)
      const rectY = topY
      const rectH = m.h

      const innerRes = placeSeq(m.childrenMeasured || [], mySpineX, topY + LOOP_PAD_T)

      // Orthogonal loop back-edge along left side of UR box (Fig. 1 style)
      const backLaneX = rectX - 9
      const botTapY = Math.min(rectY + rectH - 5, innerRes.exitY + 7)
      const topTapY = Math.max(rectY + 5, innerRes.entryY - 6)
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

    // Branch (if / else split & merge like Fig. 1 b1 -> U2 / U3 -> U4)
    const splitY = topY + 4
    const childStartY = topY + 20
    const leftW = m.leftSeqW || BLK_W
    const leftItems = m.childrenMeasured || []
    const rightItems = m.elseMeasured || []

    const leftInner = measureSeq(nd.thenNodes)
    const leftSpineX = leftX + leftInner.spineX
    const rightInner = nd.elseNodes.length ? measureSeq(nd.elseNodes) : { spineX: 18 }
    const rightSpineX = leftX + leftW + BRANCH_H_GAP + rightInner.spineX

    branchLabels.push({
      x: mySpineX,
      y: splitY - 2,
      text: `if (${nd.condText})`,
    })

    const lRes = placeSeq(leftItems, leftSpineX, childStartY)
    edges.push({
      d: `M ${mySpineX.toFixed(1)} ${splitY.toFixed(1)} L ${leftSpineX.toFixed(1)} ${splitY.toFixed(1)} L ${leftSpineX.toFixed(1)} ${lRes.entryY.toFixed(1)}`,
    })

    let maxExit = lRes.exitY
    let rExitY = childStartY + 24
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
        d: `M ${mySpineX.toFixed(1)} ${splitY.toFixed(1)} L ${rightSpineX.toFixed(1)} ${splitY.toFixed(1)} L ${rightSpineX.toFixed(1)} ${(maxExit + 8).toFixed(1)}`,
        dashed: true,
      })
    }

    const joinY = maxExit + 10
    edges.push({
      d: `M ${leftSpineX.toFixed(1)} ${lRes.exitY.toFixed(1)} L ${leftSpineX.toFixed(1)} ${joinY.toFixed(1)} L ${mySpineX.toFixed(1)} ${joinY.toFixed(1)}`,
    })
    edges.push({
      d: `M ${rightSpineX.toFixed(1)} ${rExitY.toFixed(1)} L ${rightSpineX.toFixed(1)} ${joinY.toFixed(1)} L ${mySpineX.toFixed(1)} ${joinY.toFixed(1)}`,
      dashed: rightItems.length === 0,
    })

    return { entryY: splitY, exitY: joinY }
  }

  // Sort urBoxes outer-first so nested inner URs paint cleanly on top
  placeSeq(rootSeq.items, spineX, outerPadT)
  urBoxes.sort((a, b) => a.depth - b.depth)

  const sceneH = Math.max(195, outerPadT + rootSeq.h + outerPadB)
  return {
    width: sceneW,
    height: sceneH,
    centerX: spineX,
    taskSymbol: parsed.taskSymbol,
    title: parsed.title,
    urBoxes,
    blocks,
    edges,
    branchLabels,
  }
}

const leftScene = computed(() =>
  buildCfgScene(props.role === 'interferer' ? tauPrimeCfg.value : tauCfg.value),
)
const rightScene = computed(() =>
  buildCfgScene(props.role === 'interferer' ? tauCfg.value : tauPrimeCfg.value),
)

const inspectedDetail = computed(() => {
  const allBlocks = [...tauCfg.value.blocks, ...tauPrimeCfg.value.blocks]
  const hitBlk = allBlocks.find((b) => b.id === selectedItemKey.value)
  if (hitBlk) {
    const sameOmega = hitBlk.omegaId
      ? allBlocks.filter((x) => x.omegaId === hitBlk.omegaId).map((x) => x.id)
      : [hitBlk.id]
    const cacText =
      hitBlk.cacClass === 'L1_HIT'
        ? 'L1 私有缓存常命中 (age ≤ 1，不受远端核心干扰)'
        : hitBlk.cacClass === 'LLC_CR'
          ? `Shared LLC 跨核争用敏感 (age=${hitBlk.estAge} < κ=${kappa.value}，远端访问 ≥ ${Math.max(1, kappa.value - hitBlk.estAge)} 个异址块即可驱逐)`
          : hitBlk.cacClass === 'CAP_MISS'
            ? `超容量流式缺失 (age=${hitBlk.estAge} ≥ κ=${kappa.value}，直接竞争总线与 DRAM 行缓冲)`
            : '标量初始化或同步屏障基本块'
    return {
      badge: `基本块 ${hitBlk.id}`,
      title: `${hitBlk.accessExpr} (${hitBlk.rwMode}) · 源码第 ${hitBlk.lineNo} 行`,
      code: hitBlk.codeSnippet,
      reuseNote: hitBlk.omegaId
        ? `块基址组 ${hitBlk.omegaId} (${hitBlk.bufferName}) · 同色复用程序点: ${sameOmega.join(', ')}`
        : '无数组访存引用',
      cacNote: cacText,
    }
  }

  const allUrs = [...leftScene.value.urBoxes, ...rightScene.value.urBoxes]
  const hitUr = allUrs.find((u) => u.urLabel === selectedItemKey.value)
  if (hitUr) {
    return {
      badge: `无序程序区域 ${hitUr.urLabel}`,
      title: `循环执行次数 δ = ${hitUr.deltaText}${hitUr.tagParamName ? ` (绑定 @param 标签 ${hitUr.tagParamName})` : ''} · 嵌套深度 ${hitUr.depth}`,
      code: hitUr.headerCode,
      reuseNote: `区域唯一块地址集 Ω = { ${hitUr.uniqueOmegas.join(', ') || '标量'} }`,
      cacNote: '按无序区域 (UR) 聚合循环内重复访存，避免路径展开爆炸并保留跨区域偏序时序约束。',
    }
  }
  return null
})

function urFillByDepth(depth: number): string {
  if (depth <= 1) return '#eef2f6'
  if (depth === 2) return '#e3e9f0'
  if (depth === 3) return '#d7e0ea'
  return '#cbd6e3'
}

function isBlockDimmed(blk: CfgBasicBlock): boolean {
  if (!hoveredOmega.value) return false
  return blk.omegaId !== hoveredOmega.value
}
</script>

<template>
  <div class="pcfg-card">
    <!-- 顶部紧凑控制条 -->
    <div class="pcfg-topbar">
      <div class="pcfg-title-group">
        <span class="pcfg-tag">控制流图</span>
        <strong>循环控制流与共享缓存数据复用关系图（同色块代表访问同一缓存数据组）</strong>
      </div>

      <div class="pcfg-controls">
        <div class="pcfg-kappa" title="共享末级缓存组相联路数 κ：决定 age < κ 的复用块是否落入跨核争用域 C_s">
          <span>LLC 相联度 κ:</span>
          <button
            v-for="kOpt in [4, 8, 16]"
            :key="kOpt"
            type="button"
            :class="{ active: kappa === kOpt }"
            @click="kappa = kOpt"
          >
            {{ kOpt }}路
          </button>
        </div>

        <select
          v-if="role === 'victim' && viewTab === 'corun_cfg'"
          v-model="selectedCoPrim"
          class="pcfg-corun-sel"
          title="切换右侧并排对照的参考访存程序结构"
        >
          <option v-for="op in coPrimOptions" :key="op.key" :value="op.key">
            {{ op.label }}
          </option>
        </select>

        <div class="pcfg-mode-tabs">
          <button
            type="button"
            :class="{ active: viewTab === 'single_cfg' }"
            @click="viewTab = 'single_cfg'"
          >
            程序控制流图 (CFG)
          </button>
          <button
            type="button"
            :class="{ active: viewTab === 'corun_cfg' }"
            @click="viewTab = 'corun_cfg'"
          >
            双程序结构对照
          </button>
          <button
            type="button"
            :class="{ active: viewTab === 'cr_timeline' }"
            @click="viewTab = 'cr_timeline'"
          >
            访存块与复用距离表
          </button>
          <button
            v-if="viewTab !== 'cr_timeline'"
            type="button"
            class="pcfg-pin-btn"
            :class="{ on: pinCrTable }"
            title="在下方固定或收起缓存冲突位置与复用龄引用表"
            @click="pinCrTable = !pinCrTable"
          >
            {{ pinCrTable ? '📌 已固定引用表' : '⊕ 固定引用表' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 访存块基址颜色图例条（悬停任意 ω_i 高亮所有同地址复用程序点） -->
    <div class="pcfg-legend-strip">
      <span class="pls-lbl">访存块地址组 Ω (悬停高亮复用点)：</span>
      <span
        v-for="ag in tauCfg.addressGroups"
        :key="ag.omegaId"
        class="omega-chip"
        :style="{ background: ag.fill, borderColor: ag.stroke, color: ag.textFill }"
        @mouseenter="hoveredOmega = ag.omegaId"
        @mouseleave="hoveredOmega = null"
      >
        <b>{{ ag.omegaId }}</b> {{ ag.bufferName }} ({{ ag.accessCount }}处)
      </span>
      <span class="pls-metrics">
        区域数: <b>{{ tauCfg.totalUrs }}</b> · 最大嵌套: <b>{{ tauCfg.summaryStats.maxNestDepth }}层</b> ·
        跨核易驱逐引用 (age&lt;{{ kappa }}): <b class="cr-cnt">{{ tauCfg.summaryStats.crVulnerableRefs }}项</b>
      </span>
    </div>

    <!-- 视图一：默认单图聚焦程序自身 CFG，按需切换「双程序结构对照」 -->
    <div v-if="viewTab === 'single_cfg' || viewTab === 'corun_cfg'" class="pcfg-dual-stage" :class="{ single: viewTab === 'single_cfg' }">
      <!-- 左栏: 主检视程序 CFG -->
      <div class="pcfg-pane">
        <div class="pcfg-pane-hd">
          <span class="math-sym">CFG</span>
          <strong>{{ leftScene.title }}</strong>
          <small>点击基本块或循环回边查看对应源码行与局部复用距离</small>
        </div>
        <div class="pcfg-svg-scroll">
          <svg
            :viewBox="`0 0 ${leftScene.width} ${leftScene.height}`"
            class="pcfg-svg"
            :style="{ maxWidth: `${Math.max(330, leftScene.width)}px` }"
          >
            <defs>
              <marker id="cfg-arrow-tau" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="5.5" markerHeight="5.5" orient="auto-start-reverse">
                <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="#2d3b4a" />
              </marker>
              <marker id="cfg-back-tau" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5.2" markerHeight="5.2" orient="auto">
                <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="#2f5568" />
              </marker>
            </defs>

            <!-- 无序程序区域 U_x 嵌套底框与左侧循环回边 δ_x× -->
            <g
              v-for="ur in leftScene.urBoxes"
              :key="ur.key"
              class="ur-group"
              :class="{ selected: selectedItemKey === ur.urLabel }"
              @click.stop="selectedItemKey = selectedItemKey === ur.urLabel ? '' : ur.urLabel"
            >
              <rect
                :x="ur.x"
                :y="ur.y"
                :width="ur.w"
                :height="ur.h"
                rx="2"
                :fill="urFillByDepth(ur.depth)"
                :stroke="selectedItemKey === ur.urLabel ? '#2f5568' : '#7b8a9b'"
                :stroke-width="selectedItemKey === ur.urLabel ? 1.8 : 1.05"
              />
              <!-- 左侧正交循环回边 + 执行次数 δ_x× (Fig. 1 核心视觉元素) -->
              <path
                :d="ur.backEdgePath"
                fill="none"
                :stroke="ur.tagParamName ? '#b85f49' : '#2f5568'"
                stroke-width="1.2"
                marker-end="url(#cfg-back-tau)"
              />
              <text
                :x="ur.backLabelX"
                :y="ur.backLabelY"
                text-anchor="end"
                font-size="10.2"
                font-weight="700"
                :fill="ur.tagParamName ? '#9e4834' : '#243748'"
                font-family="Consolas, 'Times New Roman', serif"
              >
                {{ ur.deltaText }}
              </text>
              <!-- 右侧区域符号 U_x -->
              <text
                :x="ur.x + ur.w + 5"
                :y="ur.y + ur.h / 2 + 4"
                text-anchor="start"
                font-size="12"
                font-style="italic"
                font-weight="700"
                fill="#1f2d3d"
                font-family="'Times New Roman', Georgia, serif"
              >
                {{ ur.urLabel }}
              </text>
            </g>

            <!-- 顺序/分支控制流连线 -->
            <path
              v-for="(ed, ei) in leftScene.edges"
              :key="'le-' + ei"
              :d="ed.d"
              fill="none"
              stroke="#2d3b4a"
              stroke-width="1.2"
              :stroke-dasharray="ed.dashed ? '3 2' : 'none'"
              marker-end="url(#cfg-arrow-tau)"
            />

            <text
              v-for="(bl, bi) in leftScene.branchLabels"
              :key="'lbl-' + bi"
              :x="bl.x"
              :y="bl.y"
              text-anchor="middle"
              font-size="9.2"
              fill="#475569"
              font-family="Consolas, monospace"
            >
              {{ bl.text }}
            </text>

            <!-- 基本块节点 b_i（同色 = 同一块基址 ω_i） -->
            <g
              v-for="pb in leftScene.blocks"
              :key="pb.key"
              class="blk-node"
              :opacity="isBlockDimmed(pb.block) ? 0.32 : 1"
              @mouseenter="hoveredOmega = pb.block.omegaId"
              @mouseleave="hoveredOmega = null"
              @click.stop="selectedItemKey = selectedItemKey === pb.block.id ? '' : pb.block.id"
            >
              <rect
                :x="pb.x"
                :y="pb.y"
                :width="pb.w"
                :height="pb.h"
                rx="2"
                :fill="pb.block.fill"
                :stroke="selectedItemKey === pb.block.id ? '#b85f49' : pb.block.stroke"
                :stroke-width="selectedItemKey === pb.block.id ? 2.1 : 1.25"
              />
              <text
                :x="pb.x + 10"
                :y="pb.y + 21"
                font-size="12.5"
                font-style="italic"
                font-weight="700"
                fill="#182430"
                font-family="'Times New Roman', Georgia, serif"
              >
                {{ pb.block.id }}
              </text>
              <text
                :x="pb.x + 34"
                :y="pb.y + 15"
                font-size="9.5"
                font-weight="700"
                fill="#1f2d3d"
                font-family="Consolas, monospace"
              >
                {{ pb.block.accessExpr }}
              </text>
              <text
                :x="pb.x + 34"
                :y="pb.y + 27"
                font-size="8.6"
                fill="#4a5a6a"
                font-family="Consolas, 'Microsoft YaHei', sans-serif"
              >
                {{ pb.block.omegaId ? `${pb.block.omegaId} · ${pb.block.rwMode} · age=${pb.block.estAge}` : pb.block.rwMode }}
              </text>
              <!-- 顶层单例无循环区域标签 U_1 -->
              <text
                v-if="pb.singletonUrLabel"
                :x="pb.x + pb.w + 6"
                :y="pb.y + pb.h / 2 + 4"
                font-size="12"
                font-style="italic"
                font-weight="700"
                fill="#1f2d3d"
                font-family="'Times New Roman', Georgia, serif"
              >
                {{ pb.singletonUrLabel }}
              </text>
            </g>

            <!-- 底部程序循环控制流标注 -->
            <text
              :x="leftScene.centerX"
              :y="leftScene.height - 9"
              text-anchor="middle"
              font-size="12"
              font-weight="700"
              fill="#1e293b"
              font-family="Consolas, 'Microsoft YaHei', sans-serif"
            >
              程序循环控制流 (CFG)
            </text>
          </svg>
        </div>
      </div>

      <!-- 中间共享 LLC 容量与复用距离对照指示桥 (仅双图对照层级展开) -->
      <div v-if="viewTab === 'corun_cfg'" class="pcfg-bridge">
        <div class="bridge-box">
          <span class="bb-tag">共享末级缓存 ({{ llcKb }}K)</span>
          <strong>{{ kappa }}路组相联替换</strong>
          <div class="bb-arrow">⇄</div>
          <p>
            当共存访存程序占用的缓存路数超过剩余可用路数（<code>{{ kappa }} − 复用距离</code>）时，会将当前程序的复用缓存行挤出至主存。
          </p>
        </div>
      </div>

      <!-- 右栏: 对照程序 CFG (仅双图对照层级展开) -->
      <div v-if="viewTab === 'corun_cfg'" class="pcfg-pane prime">
        <div class="pcfg-pane-hd">
          <span class="math-sym prime">对照</span>
          <strong>{{ rightScene.title }}</strong>
          <small>共存程序循环访存结构</small>
        </div>
        <div class="pcfg-svg-scroll">
          <svg
            :viewBox="`0 0 ${rightScene.width} ${rightScene.height}`"
            class="pcfg-svg"
            :style="{ maxWidth: `${Math.max(300, rightScene.width)}px` }"
          >
            <defs>
              <marker id="cfg-arrow-prime" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="5.5" markerHeight="5.5" orient="auto-start-reverse">
                <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="#475569" />
              </marker>
            </defs>

            <g
              v-for="ur in rightScene.urBoxes"
              :key="ur.key"
              class="ur-group"
              @click.stop="selectedItemKey = selectedItemKey === ur.urLabel ? '' : ur.urLabel"
            >
              <rect
                :x="ur.x"
                :y="ur.y"
                :width="ur.w"
                :height="ur.h"
                rx="2"
                :fill="urFillByDepth(ur.depth)"
                stroke="#8593a2"
                stroke-width="1.05"
              />
              <path
                :d="ur.backEdgePath"
                fill="none"
                stroke="#8f4f3f"
                stroke-width="1.2"
                marker-end="url(#cfg-arrow-prime)"
              />
              <text
                :x="ur.backLabelX"
                :y="ur.backLabelY"
                text-anchor="end"
                font-size="10"
                font-weight="700"
                fill="#7d4335"
                font-family="Consolas, serif"
              >
                {{ ur.deltaText }}
              </text>
              <text
                :x="ur.x + ur.w + 5"
                :y="ur.y + ur.h / 2 + 4"
                font-size="12"
                font-style="italic"
                font-weight="700"
                fill="#334155"
                font-family="'Times New Roman', Georgia, serif"
              >
                {{ ur.urLabel }}
              </text>
            </g>

            <path
              v-for="(ed, ei) in rightScene.edges"
              :key="'re-' + ei"
              :d="ed.d"
              fill="none"
              stroke="#475569"
              stroke-width="1.15"
              :stroke-dasharray="ed.dashed ? '3 2' : 'none'"
              marker-end="url(#cfg-arrow-prime)"
            />

            <g
              v-for="pb in rightScene.blocks"
              :key="pb.key"
              class="blk-node"
              @click.stop="selectedItemKey = selectedItemKey === pb.block.id ? '' : pb.block.id"
            >
              <rect
                :x="pb.x"
                :y="pb.y"
                :width="pb.w"
                :height="pb.h"
                rx="2"
                :fill="pb.block.fill"
                :stroke="selectedItemKey === pb.block.id ? '#b85f49' : pb.block.stroke"
                :stroke-width="selectedItemKey === pb.block.id ? 2 : 1.2"
              />
              <text
                :x="pb.x + 9"
                :y="pb.y + 21"
                font-size="12"
                font-style="italic"
                font-weight="700"
                fill="#1f2937"
                font-family="'Times New Roman', Georgia, serif"
              >
                {{ pb.block.id }}
              </text>
              <text
                :x="pb.x + 35"
                :y="pb.y + 15"
                font-size="9.4"
                font-weight="700"
                fill="#1f2937"
                font-family="Consolas, monospace"
              >
                {{ pb.block.accessExpr }}
              </text>
              <text
                :x="pb.x + 35"
                :y="pb.y + 27"
                font-size="8.5"
                fill="#526071"
                font-family="Consolas, sans-serif"
              >
                {{ pb.block.omegaId ? `${pb.block.omegaId} · 远端冲击流` : pb.block.rwMode }}
              </text>
              <text
                v-if="pb.singletonUrLabel"
                :x="pb.x + pb.w + 6"
                :y="pb.y + pb.h / 2 + 4"
                font-size="12"
                font-style="italic"
                font-weight="700"
                fill="#334155"
                font-family="'Times New Roman', Georgia, serif"
              >
                {{ pb.singletonUrLabel }}
              </text>
            </g>

            <text
              :x="rightScene.centerX"
              :y="rightScene.height - 9"
              text-anchor="middle"
              font-size="12"
              font-weight="700"
              fill="#334155"
              font-family="Consolas, 'Microsoft YaHei', sans-serif"
            >
              并发干扰程序
            </text>
          </svg>
        </div>
      </div>
    </div>

    <!-- 视图二：争用域序列 C_s 与访存引用 r^k = (ω^k, δ^k, age^k) 构造表（支持独立查看或固定在下方对照） -->
    <div v-if="viewTab === 'cr_timeline' || pinCrTable" class="pcfg-cr-panel" :style="pinCrTable && viewTab !== 'cr_timeline' ? 'margin-top: 10px; border-top: 2px solid var(--rvs-accent)' : ''">
      <div v-if="pinCrTable && viewTab !== 'cr_timeline'" style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; font-size: 11.5px; color: #1e293b">
        <strong>📌 缓存冲突引用与驱逐阈值对照表</strong>
        <button type="button" class="pcfg-pin-btn" @click="pinCrTable = false">✕ 取消固定</button>
      </div>
      <div class="cr-seq-row">
        <div
          v-for="(u, idx) in tauCfg.outmostUrs"
          :key="u.urLabel"
          class="cr-col-card"
        >
          <div class="crc-top">
            <span class="crc-ur">{{ u.urLabel }}</span>
            <span class="crc-delta">{{ u.deltaText }}</span>
          </div>
          <div class="crc-blocks">
            基本块: <code>{{ u.blockIds.join(', ') || '—' }}</code>
          </div>
          <div class="crc-cr" :class="{ empty: u.crRefs.length === 0 }">
            <b>C{{ toSubscript(idx + 1) }}</b> =
            {{ u.crRefs.length ? `{ ${u.crRefs.join(', ')} }` : '∅' }}
          </div>
        </div>
      </div>

      <table v-if="tauCfg.references.length > 0" class="cr-ref-table">
        <thead>
          <tr>
            <th>引用 r<sup>k</sup></th>
            <th>所属块 / 区域</th>
            <th>块地址组 ω<sup>k</sup></th>
            <th>重复访问数 δ<sup>k</sup></th>
            <th>复用龄 age<sup>k</sup></th>
            <th>影响区间 [α<sup>k</sup>, β<sup>k</sup>]</th>
            <th>驱逐阈值 ρ<sup>k</sup> = κ − age<sup>k</sup></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="rf in tauCfg.references"
            :key="rf.refId"
            :class="{ muted: !rf.vulnerable }"
          >
            <td class="mono"><strong>{{ rf.refId }}</strong></td>
            <td class="mono">{{ rf.blockId }} ∈ {{ rf.urLabel }}</td>
            <td>
              <span class="ref-om-pill" :style="{ background: rf.fill }">
                {{ rf.omegaId }} ({{ rf.bufferName }})
              </span>
            </td>
            <td class="mono">{{ rf.deltaK }}</td>
            <td class="mono">{{ rf.ageK }}</td>
            <td class="mono">[U{{ toSubscript(rf.alphaUr) }}, U{{ toSubscript(rf.betaUr) }}]</td>
            <td>
              <span v-if="rf.vulnerable" class="vuln-tag">
                需远端 ≥ {{ rf.rhoK }} 个异址块即可驱逐 (纳入 C_s)
              </span>
              <span v-else class="safe-tag">
                age ≥ κ (自身容量缺失，不计入跨核额外驱逐)
              </span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 交互点击选中节点详情条 -->
    <div v-if="inspectedDetail" class="pcfg-inspector">
      <div class="pi-left">
        <span class="pi-badge">{{ inspectedDetail.badge }}</span>
        <strong>{{ inspectedDetail.title }}</strong>
        <code>{{ inspectedDetail.code }}</code>
      </div>
      <div class="pi-right">
        <div>{{ inspectedDetail.reuseNote }}</div>
        <div class="pi-cac">{{ inspectedDetail.cacNote }}</div>
      </div>
    </div>

    <!-- 默认折叠的图例符号与分析方法备注 -->
    <details class="pcfg-remark-fold">
      <summary>图例符号与分析方法备注</summary>
      <div class="prf-body">
        同色基本块代表访问同一缓存数据组（<code>ω<sub>i</sub></code>）；外框 <code>U<sub>x</sub></code> 表示循环嵌套区域及迭代次数；当<code>复用距离 &lt; 缓存相联路数 κ</code> 时，该缓存块易受并发核心替换干扰。（备注：参考多核 WCET 紧致共享缓存争用分析图式）
      </div>
    </details>
  </div>
</template>

<style scoped>
.pcfg-card {
  background: transparent;
  border: none;
  border-radius: 0;
  padding: 4px 0 8px;
  margin-top: 4px;
}
.pcfg-remark-fold {
  margin-top: 8px;
  font-size: 11.5px;
  color: #64748b;
}
.pcfg-remark-fold summary {
  cursor: pointer;
  user-select: none;
  font-weight: 600;
  color: #526071;
}
.prf-body {
  margin-top: 4px;
  padding: 6px 10px;
  background: #f8faf9;
  border-left: 2px solid #9ab5ae;
  line-height: 1.55;
}
.pcfg-topbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-bottom: 8px;
  border-bottom: 1px solid #edf2f7;
}
.pcfg-title-group {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 12.5px;
  color: #1f2a36;
}
.pcfg-tag {
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  font-weight: 700;
  color: var(--rvs-accent);
  background: #eaf1f6;
  padding: 2px 6px;
  border-radius: 3px;
}
.pcfg-controls {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.pcfg-kappa {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  color: #4b5a6a;
  background: transparent;
  border: none;
  padding: 0;
}
.pcfg-kappa button {
  background: transparent;
  border: none;
  color: #64748b;
  font-size: 11px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  padding: 2px 6px;
  border-radius: 3px;
  cursor: pointer;
}
.pcfg-kappa button.active {
  background: #eaf1f6;
  color: var(--rvs-accent);
  font-weight: 700;
}
.pcfg-corun-sel {
  padding: 3px 8px;
  border: 1px solid transparent;
  border-radius: 4px;
  font-size: 11.2px;
  background: #edf2f7;
  color: #243240;
}
.pcfg-mode-tabs {
  display: inline-flex;
  gap: 12px;
  border: none;
}
.pcfg-mode-tabs button {
  background: none;
  border: none;
  border-bottom: 2px solid transparent;
  padding: 3px 0;
  font-size: 11.5px;
  font-weight: 600;
  color: #64748b;
  cursor: pointer;
}
.pcfg-mode-tabs button.active {
  background: none;
  color: #1e293b;
  border-bottom-color: var(--rvs-accent);
}

.pcfg-legend-strip {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  padding: 7px 0;
  font-size: 11px;
  color: #4b5a6a;
}
.pls-lbl {
  font-weight: 600;
  color: #334155;
}
.omega-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 7px;
  border: 1px solid;
  border-radius: 2px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  font-size: 10.8px;
  cursor: pointer;
}
.pls-metrics {
  margin-left: auto;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  color: #475569;
}
.pls-metrics .cr-cnt {
  color: #a8503a;
}

.pcfg-dual-stage {
  display: grid;
  grid-template-columns: 1.25fr 116px 0.92fr;
  gap: 8px;
  align-items: stretch;
}
.pcfg-dual-stage.single {
  grid-template-columns: 1fr;
}
.pcfg-pin-btn {
  border: 1px solid #cbd5e1 !important;
  background: #f8fafc !important;
  border-radius: 3px;
  padding: 2px 8px !important;
  font-size: 11px !important;
  color: #475569 !important;
}
.pcfg-pin-btn.on {
  background: #eaf3f0 !important;
  border-color: var(--rvs-accent) !important;
  color: var(--rvs-accent) !important;
  font-weight: 700;
}
@media (max-width: 1024px) {
  .pcfg-dual-stage {
    grid-template-columns: 1fr;
  }
}
.pcfg-pane {
  background: #ffffff;
  border: 1px solid #d7dfe8;
  border-radius: 2px;
  display: flex;
  flex-direction: column;
}
.pcfg-pane-hd {
  background: #f3f6f9;
  border-bottom: 1px solid #dce3ec;
  padding: 5px 10px;
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 11.5px;
  color: #1f2a36;
}
.pcfg-pane-hd small {
  margin-left: auto;
  font-size: 10.5px;
  color: #64748b;
}
.math-sym {
  font-family: 'Microsoft YaHei', sans-serif;
  font-style: normal;
  font-weight: 700;
  font-size: 11px;
  background: var(--rvs-accent);
  color: #ffffff;
  padding: 2px 7px;
  border-radius: 2px;
  white-space: nowrap;
  flex-shrink: 0;
}
.math-sym.prime {
  background: #9e5642;
}
.pcfg-svg-scroll {
  padding: 8px;
  display: flex;
  justify-content: center;
  align-items: flex-start;
  overflow-x: auto;
}
.pcfg-svg {
  width: 100%;
  height: auto;
  display: block;
}
.ur-group,
.blk-node {
  cursor: pointer;
}
.blk-node:hover rect {
  filter: brightness(0.97);
}

.pcfg-bridge {
  display: flex;
  align-items: center;
  justify-content: center;
}
.bridge-box {
  background: #f6f8fa;
  border: 1px dashed #9fb0c2;
  border-radius: 3px;
  padding: 10px 9px;
  text-align: center;
  font-size: 11px;
  color: #334155;
  line-height: 1.5;
}
.bb-tag {
  display: inline-block;
  font-family: 'Consolas', monospace;
  font-size: 10px;
  font-weight: 700;
  color: var(--rvs-accent);
  background: #e4eef3;
  padding: 1px 5px;
  border-radius: 2px;
  margin-bottom: 3px;
}
.bridge-box strong {
  display: block;
  font-family: 'Consolas', monospace;
  color: #1f2a36;
  font-size: 11.5px;
}
.bb-arrow {
  margin: 5px 0;
  font-family: 'Times New Roman', serif;
  font-size: 14px;
  font-weight: 700;
  color: #a8503a;
}
.bridge-box code {
  font-family: 'Consolas', monospace;
  font-size: 10px;
  background: #ffffff;
  border: 1px solid #d5dde6;
  padding: 0 3px;
  border-radius: 2px;
}

/* 视图二：Fig. 3 争用域序列 C_s */
.pcfg-cr-panel {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.cr-seq-row {
  display: flex;
  gap: 7px;
  flex-wrap: wrap;
}
.cr-col-card {
  flex: 1;
  min-width: 125px;
  background: #ffffff;
  border: 1px solid #d3dce6;
  border-radius: 2px;
  padding: 6px 8px;
  font-size: 11px;
}
.crc-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 3px;
}
.crc-ur {
  font-family: 'Times New Roman', Georgia, serif;
  font-style: italic;
  font-weight: 700;
  font-size: 13px;
  color: #1f2a36;
}
.crc-delta {
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  font-weight: 700;
  color: var(--rvs-accent);
  background: #e6eef3;
  padding: 0 5px;
  border-radius: 2px;
}
.crc-blocks {
  color: #526071;
  margin-bottom: 4px;
}
.crc-cr {
  font-family: 'Consolas', 'Times New Roman', monospace;
  font-size: 11px;
  padding: 2px 5px;
  background: #f9eee9;
  border: 1px solid #e3bfb3;
  color: #8c4430;
  border-radius: 2px;
}
.crc-cr.empty {
  background: #f4f6f8;
  border-color: #d8e0e8;
  color: #64748b;
}

.cr-ref-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 11px;
  background: #ffffff;
}
.cr-ref-table th,
.cr-ref-table td {
  border: 1px solid #dbe2ea;
  padding: 4px 7px;
  text-align: left;
}
.cr-ref-table th {
  background: #f2f5f8;
  color: #243240;
  font-weight: 700;
}
.cr-ref-table tr.muted {
  opacity: 0.65;
}
.cr-ref-table td.mono {
  font-family: 'Consolas', 'Times New Roman', monospace;
}
.ref-om-pill {
  display: inline-block;
  padding: 1px 6px;
  border-radius: 2px;
  font-family: 'Consolas', monospace;
  font-weight: 600;
  color: #1e293b;
}
.vuln-tag {
  color: #964632;
  font-weight: 600;
}
.safe-tag {
  color: #526071;
}

.pcfg-inspector {
  margin-top: 8px;
  padding: 7px 10px;
  background: #f3f6f9;
  border: 1px solid #c9d5e2;
  border-left: 3px solid var(--rvs-accent);
  border-radius: 2px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 11.5px;
}
.pi-left {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.pi-badge {
  background: var(--rvs-accent);
  color: #ffffff;
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 2px;
}
.pi-left code {
  font-family: 'Consolas', monospace;
  background: #ffffff;
  border: 1px solid #cfd8e2;
  padding: 1px 6px;
  border-radius: 2px;
  color: #1f2a36;
}
.pi-right {
  font-size: 11px;
  color: #3b4a59;
  text-align: right;
}
.pi-cac {
  color: #8f4733;
  font-weight: 600;
}
</style>
