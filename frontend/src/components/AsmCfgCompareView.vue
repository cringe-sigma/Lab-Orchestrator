<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  compareAsmCfgPair,
  parseAsmToCfg,
  type AsmBasicBlock,
  type AsmCfgBridgeLink,
  type AsmCfgEdge,
  type AsmMacroStage,
  type ParsedAsmCfg,
} from '../utils/asmCfgParser'

const props = defineProps<{
  optAFlags: string
  optACode: string
  optBFlags: string
  optBCode: string
}>()

const viewMode = ref<'overview' | 'expanded'>('overview')
const selectedBlockA = ref<number | null>(0)
const selectedBlockB = ref<number | null>(0)
const hoveredStage = ref<AsmMacroStage | null>(null)

const cfgA = computed<ParsedAsmCfg>(() => parseAsmToCfg(props.optACode))
const cfgB = computed<ParsedAsmCfg>(() => parseAsmToCfg(props.optBCode))
const pairDiff = computed(() => compareAsmCfgPair(cfgA.value, cfgB.value))

watch(
  () => props.optACode,
  () => {
    const hot =
      cfgA.value.blocks.find((b) => b.simdOps > 0 || b.loopDepth === cfgA.value.stats.maxLoopDepth) ||
      cfgA.value.blocks[0]
    selectedBlockA.value = hot ? hot.id : null
  },
  { immediate: true },
)

watch(
  () => props.optBCode,
  () => {
    const hot =
      cfgB.value.blocks.find((b) => b.simdOps > 0 || b.loopDepth === cfgB.value.stats.maxLoopDepth) ||
      cfgB.value.blocks[0]
    selectedBlockB.value = hot ? hot.id : null
  },
  { immediate: true },
)

interface MixSegment {
  kind: 'simd' | 'stack' | 'mem' | 'br' | 'alu'
  xOffset: number
  width: number
  color: string
}

interface PlacedAsmBlock {
  block: AsmBasicBlock
  x: number
  y: number
  w: number
  h: number
  hexagonPoints: string
  mixSegments: MixSegment[]
  badge?: { text: string; tone: string }
}

interface PlacedLoopRegion {
  id: string
  label: string
  depth: number
  isSimdLoop: boolean
  isTailLoop: boolean
  x: number
  y: number
  w: number
  h: number
}

interface PlacedSvgEdge {
  edge: AsmCfgEdge
  d: string
  labelX: number
  labelY: number
  isBypass: boolean
  isCrossLane: boolean
}

interface AsmCfgScene {
  width: number
  height: number
  blocks: PlacedAsmBlock[]
  loops: PlacedLoopRegion[]
  edges: PlacedSvgEdge[]
  stageRatioY: Record<AsmMacroStage, number>
}

function computeMixSegments(blk: AsmBasicBlock, barW: number): MixSegment[] {
  const total = Math.max(
    1,
    blk.simdOps + blk.stackOps + blk.nonStackMemOps + blk.branchOps + blk.aluOps,
  )
  const parts: Array<{ kind: MixSegment['kind']; count: number; color: string }> = [
    { kind: 'simd', count: blk.simdOps, color: '#0d9488' },
    { kind: 'stack', count: blk.stackOps, color: '#d97706' },
    { kind: 'mem', count: blk.nonStackMemOps, color: '#0284c7' },
    { kind: 'br', count: blk.branchOps, color: '#7c3aed' },
    { kind: 'alu', count: blk.aluOps, color: '#94a3b8' },
  ]
  const segs: MixSegment[] = []
  let curX = 0
  for (const p of parts) {
    if (p.count <= 0) continue
    const w = (p.count / total) * barW
    segs.push({
      kind: p.kind,
      xOffset: curX,
      width: Math.max(1.5, w),
      color: p.color,
    })
    curX += w
  }
  return segs
}

function buildCfgScene(
  cfg: ParsedAsmCfg,
  mode: 'overview' | 'expanded',
  badges: Record<number, { text: string; tone: string }>,
): AsmCfgScene {
  const defaultRatios: Record<AsmMacroStage, number> = {
    entry_guard: 0.14,
    main_loop: 0.5,
    tail_loop: 0.68,
    exit: 0.88,
  }
  if (!cfg.blocks.length) {
    return {
      width: 400,
      height: 220,
      blocks: [],
      loops: [],
      edges: [],
      stageRatioY: defaultRatios,
    }
  }

  const twoLanes = cfg.hasTwoLanes
  const extraBackSpace = Math.max(0, Math.min(3, cfg.loops.length - 1)) * 11
  const blkW = twoLanes ? (mode === 'expanded' ? 212 : 182) : mode === 'expanded' ? 248 : 220
  const leftMargin = (twoLanes ? 46 : 62) + extraBackSpace
  const colGap = twoLanes ? 34 : 0
  const rightMargin = twoLanes ? 44 : 74

  const col0X = leftMargin
  const col1X = leftMargin + blkW + colGap
  const col05X = twoLanes ? Math.round((col0X + col1X) / 2) : col0X
  const vGap = mode === 'expanded' ? 20 : 16

  let yCol0 = 20
  let yCol1 = 20
  const placedBlocks: PlacedAsmBlock[] = []
  const byId = new Map<number, PlacedAsmBlock>()

  for (const blk of cfg.blocks) {
    const lineCount = Math.max(1, Math.min(4, blk.previewLines.length))
    const weightBonus = Math.min(12, Math.round(Math.sqrt(blk.insns.length) * 2.4))
    const h = mode === 'expanded' ? 46 + lineCount * 13 : 42 + weightBonus
    let x = col0X
    let y = yCol0

    if (!twoLanes || blk.laneCol === 0) {
      x = col0X
      // Check if any already-placed col-1 block merges into this col-0 block
      const col1Preds = cfg.edges
        .filter((e) => e.to === blk.id && e.from < blk.id && e.kind !== 'back')
        .map((e) => byId.get(e.from))
        .filter((p): p is PlacedAsmBlock => Boolean(p && p.block.laneCol === 1))
      if (col1Preds.length > 0) {
        const maxCol1Bot = Math.max(...col1Preds.map((p) => p.y + p.h))
        y = Math.max(yCol0, maxCol1Bot + vGap)
        yCol1 = Math.max(yCol1, y)
      } else {
        y = yCol0
      }
      yCol0 = y + h + vGap
    } else if (blk.laneCol === 0.5) {
      x = col05X
      y = Math.max(yCol0, yCol1)
      yCol0 = y + h + vGap
      yCol1 = y + h + vGap
    } else {
      // laneCol === 1 (Right branch / Tail Epilogue / Early-Exit lane)
      x = col1X
      const extPreds = cfg.edges
        .filter((e) => e.to === blk.id && e.from < blk.id && e.kind !== 'back')
        .map((e) => byId.get(e.from))
        .filter((p): p is PlacedAsmBlock => Boolean(p && p.block.laneCol !== 1))

      let desiredY = yCol1
      if (extPreds.length > 0) {
        const minPredBot = Math.min(...extPreds.map((p) => p.y + p.h))
        const maxPredTop = Math.max(...extPreds.map((p) => p.y))
        if (extPreds.length === 1) {
          desiredY = minPredBot + vGap
        } else {
          desiredY =
            minPredBot + vGap + Math.min(26, Math.max(10, Math.round((maxPredTop - minPredBot) * 0.2)))
        }
      }
      y = Math.max(yCol1, desiredY)
      yCol1 = y + h + vGap
    }

    const cham = 11
    const hexagonPoints = `${x + cham},${y} ${x + blkW - cham},${y} ${x + blkW},${y + h / 2} ${x + blkW - cham},${y + h} ${x + cham},${y + h} ${x},${y + h / 2}`
    const barW = blkW - 22

    const pb: PlacedAsmBlock = {
      block: blk,
      x,
      y,
      w: blkW,
      h,
      hexagonPoints,
      mixSegments: computeMixSegments(blk, barW),
      badge: badges[blk.id],
    }
    placedBlocks.push(pb)
    byId.set(blk.id, pb)
  }

  const totalHeight = Math.max(260, yCol0 + 10, yCol1 + 10)
  const totalWidth = twoLanes
    ? leftMargin + blkW * 2 + colGap + rightMargin
    : leftMargin + blkW + rightMargin

  // Build 2D Loop Bounding Halos
  const placedLoops: PlacedLoopRegion[] = cfg.loops.slice(0, 6).map((lp, idx) => {
    const memberBlocks: PlacedAsmBlock[] = []
    for (let bid = lp.minBlockId; bid <= lp.maxBlockId; bid++) {
      const pb = byId.get(bid)
      if (!pb) continue
      if (lp.isTailLoop && pb.block.laneCol !== 1) continue
      if (lp.isSimdLoop && pb.block.laneCol === 1) continue
      memberBlocks.push(pb)
    }
    if (!memberBlocks.length) {
      return {
        id: lp.id,
        label: `L${lp.depth}`,
        depth: lp.depth,
        isSimdLoop: lp.isSimdLoop,
        isTailLoop: lp.isTailLoop,
        x: 8,
        y: 8,
        w: 10,
        h: 10,
      }
    }
    const minX = Math.min(...memberBlocks.map((b) => b.x))
    const maxX = Math.max(...memberBlocks.map((b) => b.x + b.w))
    const minY = Math.min(...memberBlocks.map((b) => b.y))
    const maxY = Math.max(...memberBlocks.map((b) => b.y + b.h))
    const pad = 6 + Math.max(0, 2 - Math.min(2, idx)) * 4
    const tagPrefix = lp.isSimdLoop ? '★ SIMD ' : lp.isTailLoop ? 'Tail ' : ''
    return {
      id: lp.id,
      label: `${tagPrefix}L${lp.depth}`,
      depth: lp.depth,
      isSimdLoop: lp.isSimdLoop,
      isTailLoop: lp.isTailLoop,
      x: minX - pad,
      y: minY - 7,
      w: maxX - minX + pad * 2,
      h: maxY - minY + 14,
    }
  })

  // Build 2D Directed Control-Flow Edges
  const placedEdges: PlacedSvgEdge[] = []
  let leftBackTrack = 0
  let rightBackTrack = 0
  let rightSkipTrack = 0

  for (const e of cfg.edges) {
    const src = byId.get(e.from)
    const dst = byId.get(e.to)
    if (!src || !dst) continue

    if (e.kind === 'back') {
      const onRightSide = src.block.laneCol === 1 && dst.block.laneCol === 1
      if (onRightSide) {
        const laneX = Math.min(totalWidth - 8, Math.max(src.x + src.w, dst.x + dst.w) + 13 + (rightBackTrack % 3) * 11)
        rightBackTrack++
        const sx = src.x + src.w
        const sy = src.y + src.h - 10
        const tx = dst.x + dst.w
        const ty = dst.y + 12
        const d =
          e.from === e.to
            ? `M ${sx} ${sy} C ${laneX + 14} ${sy + 8}, ${laneX + 14} ${ty - 8}, ${tx} ${ty}`
            : `M ${sx} ${sy} L ${laneX - 5} ${sy} Q ${laneX} ${sy} ${laneX} ${sy - 5} L ${laneX} ${ty + 5} Q ${laneX} ${ty} ${laneX - 5} ${ty} L ${tx} ${ty}`
        placedEdges.push({
          edge: e,
          d,
          labelX: laneX - 2,
          labelY: (sy + ty) / 2,
          isBypass: false,
          isCrossLane: false,
        })
      } else {
        const laneX = Math.max(10, Math.min(src.x, dst.x) - 13 - (leftBackTrack % 4) * 12)
        leftBackTrack++
        const sx = src.x
        const sy = src.y + src.h - 10
        const tx = dst.x
        const ty = dst.y + 12
        const d =
          e.from === e.to
            ? `M ${sx} ${sy} C ${laneX - 14} ${sy + 8}, ${laneX - 14} ${ty - 8}, ${tx} ${ty}`
            : `M ${sx} ${sy} L ${laneX + 5} ${sy} Q ${laneX} ${sy} ${laneX} ${sy - 5} L ${laneX} ${ty + 5} Q ${laneX} ${ty} ${laneX + 5} ${ty} L ${tx} ${ty}`
        placedEdges.push({
          edge: e,
          d,
          labelX: laneX + 3,
          labelY: (sy + ty) / 2,
          isBypass: false,
          isCrossLane: false,
        })
      }
    } else if (Math.abs(src.x - dst.x) > 12) {
      // Cross-lane 2D Fork, Merge, or Remainder Handoff!
      const goingRight = dst.x > src.x
      const vSpan = dst.y - (src.y + src.h)
      if (goingRight && vSpan > 90) {
        // Long downward fork from centered Guard to lower Right-Lane block: route cleanly down the right lane without crossing Col 0!
        const sx = src.x + src.w
        const sy = src.y + src.h * 0.5
        const tx = dst.x + dst.w * 0.62
        const ty = dst.y
        const d = `M ${sx} ${sy} L ${tx - 8} ${sy} Q ${tx} ${sy} ${tx} ${sy + 8} L ${tx} ${ty}`
        placedEdges.push({
          edge: e,
          d,
          labelX: tx + 5,
          labelY: sy + Math.min(48, vSpan * 0.25),
          isBypass: src.block.isGuardFork && e.kind === 'taken',
          isCrossLane: true,
        })
      } else if (vSpan >= -4) {
        // Short downward fork or merge curve
        const sx = goingRight ? src.x + src.w * 0.68 : src.x + src.w * 0.32
        const sy = src.y + src.h
        const tx = dst.x + dst.w * 0.5
        const ty = dst.y
        const midY = (sy + ty) / 2
        const d = `M ${sx} ${sy} C ${sx} ${midY + 6}, ${tx} ${midY - 6}, ${tx} ${ty}`
        placedEdges.push({
          edge: e,
          d,
          labelX: (sx + tx) / 2 + (goingRight ? 6 : -10),
          labelY: midY - 2,
          isBypass: src.block.isGuardFork && e.kind === 'taken',
          isCrossLane: true,
        })
      } else {
        // Side-by-side inter-chamber handoff (e.g. Left SIMD Done -> Right Scalar Tail Epilogue)
        const sx = goingRight ? src.x + src.w : src.x
        const sy = src.y + src.h * 0.66
        const tx = goingRight ? dst.x : dst.x + dst.w
        const ty = dst.y + 16
        const midX = (sx + tx) / 2
        const d = `M ${sx} ${sy} C ${midX} ${sy}, ${midX} ${ty}, ${tx} ${ty}`
        placedEdges.push({
          edge: e,
          d,
          labelX: midX,
          labelY: (sy + ty) / 2 - 4,
          isBypass: false,
          isCrossLane: true,
        })
      }
    } else if (dst.y >= src.y + src.h - 2 && dst.y - (src.y + src.h) <= vGap + 18) {
      // Direct vertical neighbor in the same column
      const cx = e.kind === 'taken' ? src.x + src.w * 0.72 : src.x + src.w * 0.5
      const sy = src.y + src.h
      const ty = dst.y
      placedEdges.push({
        edge: e,
        d: `M ${cx} ${sy} L ${cx} ${ty}`,
        labelX: cx + 5,
        labelY: (sy + ty) / 2 + 3,
        isBypass: false,
        isCrossLane: false,
      })
    } else {
      // Same-column forward skip / Early-Exit Guard bypass arc along right side of column
      const laneX = Math.min(totalWidth - 10, src.x + src.w + 15 + (rightSkipTrack % 4) * 13)
      rightSkipTrack++
      const sx = src.x + src.w
      const sy = src.y + src.h * 0.65
      const tx = dst.x + dst.w
      const ty = dst.y + 13
      const dir = ty >= sy ? 1 : -1
      const d = `M ${sx} ${sy} L ${laneX - 5} ${sy} Q ${laneX} ${sy} ${laneX} ${sy + 5 * dir} L ${laneX} ${ty - 5 * dir} Q ${laneX} ${ty} ${laneX - 5} ${ty} L ${tx} ${ty}`
      const isGuardBypass = src.block.isGuardFork && dst.block.isExit
      placedEdges.push({
        edge: e,
        d,
        labelX: laneX + 3,
        labelY: (sy + ty) / 2,
        isBypass: isGuardBypass,
        isCrossLane: false,
      })
    }
  }

  // Compute normalized Y centers for Macro Stages (used by Center A => B Bridge SVG)
  const stageRatioY: Record<AsmMacroStage, number> = { ...defaultRatios }
  const stages: AsmMacroStage[] = ['entry_guard', 'main_loop', 'tail_loop', 'exit']
  for (const st of stages) {
    const matching = placedBlocks.filter((p) => p.block.macroStage === st)
    if (matching.length > 0) {
      const avgCenter =
        matching.reduce((acc, p) => acc + (p.y + p.h / 2), 0) / matching.length
      stageRatioY[st] = Math.min(0.92, Math.max(0.08, avgCenter / totalHeight))
    }
  }
  if (!placedBlocks.some((p) => p.block.macroStage === 'tail_loop')) {
    stageRatioY.tail_loop = stageRatioY.main_loop
  }

  return {
    width: totalWidth,
    height: totalHeight,
    blocks: placedBlocks,
    loops: placedLoops,
    edges: placedEdges,
    stageRatioY,
  }
}

const sceneA = computed(() =>
  buildCfgScene(cfgA.value, viewMode.value, pairDiff.value.badgesA),
)
const sceneB = computed(() =>
  buildCfgScene(cfgB.value, viewMode.value, pairDiff.value.badgesB),
)

// Center A => B Bridge Ribbon Geometry (440px tall bridge canvas)
const BRIDGE_W = 192
const BRIDGE_H = 440

interface PlacedBridgeRibbon {
  link: AsmCfgBridgeLink
  y1: number
  y2: number
  pillY: number
  d: string
  stroke: string
  fillBg: string
  textColor: string
}

function bridgeTonePalette(tone: AsmCfgBridgeLink['tone']) {
  if (tone === 'simd') return { stroke: '#0d9488', fillBg: '#dff7ee', textColor: '#0f766e' }
  if (tone === 'guard') return { stroke: '#7c3aed', fillBg: '#f3e8ff', textColor: '#6d28d9' }
  if (tone === 'tail') return { stroke: '#0284c7', fillBg: '#e0f2fe', textColor: '#0369a1' }
  if (tone === 'stack_clean') return { stroke: '#2e6b5e', fillBg: '#ecfdf5', textColor: '#115e59' }
  if (tone === 'unroll') return { stroke: '#2f5568', fillBg: '#e8f0f6', textColor: '#1e3a5f' }
  return { stroke: '#64748b', fillBg: '#f1f5f9', textColor: '#475569' }
}

const bridgeRibbons = computed<PlacedBridgeRibbon[]>(() => {
  const links = pairDiff.value.bridges
  const raw = links.map((lnk, idx) => {
    const sameFrom = links.filter((x) => x.fromStage === lnk.fromStage)
    const sameTo = links.filter((x) => x.toStage === lnk.toStage)
    const fromOrd = sameFrom.indexOf(lnk) - (sameFrom.length - 1) / 2
    const toOrd = sameTo.indexOf(lnk) - (sameTo.length - 1) / 2
    const y1 = Math.min(
      BRIDGE_H - 24,
      Math.max(24, Math.round(sceneA.value.stageRatioY[lnk.fromStage] * BRIDGE_H + fromOrd * 18)),
    )
    const y2 = Math.min(
      BRIDGE_H - 24,
      Math.max(24, Math.round(sceneB.value.stageRatioY[lnk.toStage] * BRIDGE_H + toOrd * 22)),
    )
    return { lnk, idx, y1, y2, pillY: Math.round((y1 + y2) / 2) }
  })

  // Prevent pill overlap in center column (minimum 64px vertical spacing between cards)
  raw.sort((a, b) => a.pillY - b.pillY)
  for (let i = 1; i < raw.length; i++) {
    if (raw[i].pillY - raw[i - 1].pillY < 66) {
      raw[i].pillY = Math.min(BRIDGE_H - 36, raw[i - 1].pillY + 66)
    }
  }
  for (let i = raw.length - 2; i >= 0; i--) {
    if (raw[i + 1].pillY - raw[i].pillY < 62) {
      raw[i].pillY = Math.max(36, raw[i + 1].pillY - 62)
    }
  }

  return raw.map((item) => {
    const pal = bridgeTonePalette(item.lnk.tone)
    const d = `M 6 ${item.y1} C 64 ${item.y1}, 56 ${item.pillY}, 96 ${item.pillY} C 136 ${item.pillY}, 128 ${item.y2}, ${BRIDGE_W - 10} ${item.y2}`
    return {
      link: item.lnk,
      y1: item.y1,
      y2: item.y2,
      pillY: item.pillY,
      d,
      ...pal,
    }
  })
})

const activeBlockObjA = computed(() =>
  selectedBlockA.value !== null
    ? cfgA.value.blocks.find((b) => b.id === selectedBlockA.value) || null
    : null,
)
const activeBlockObjB = computed(() =>
  selectedBlockB.value !== null
    ? cfgB.value.blocks.find((b) => b.id === selectedBlockB.value) || null
    : null,
)

function nodeFill(blk: AsmBasicBlock, isSelected: boolean): string {
  if (blk.dominantTone === 'simd') return isSelected ? '#c6f1e2' : '#dff7ee'
  if (blk.dominantTone === 'guard') return isSelected ? '#eadcff' : '#f5f0ff'
  if (blk.dominantTone === 'tail') return isSelected ? '#cdeafe' : '#e6f4fe'
  if (blk.dominantTone === 'stack') return isSelected ? '#fde68a' : '#fef3c7'
  if (blk.dominantTone === 'loop') return isSelected ? '#dce7f2' : '#eef3f8'
  if (blk.dominantTone === 'exit') return isSelected ? '#e2e8f0' : '#f1f5f9'
  return isSelected ? '#e8eef5' : '#f8fafc'
}

function nodeStroke(blk: AsmBasicBlock, isSelected: boolean): string {
  if (isSelected) return '#0f172a'
  if (blk.dominantTone === 'simd') return '#0d9488'
  if (blk.dominantTone === 'guard') return '#7c3aed'
  if (blk.dominantTone === 'tail') return '#0284c7'
  if (blk.dominantTone === 'stack') return '#d97706'
  if (blk.dominantTone === 'loop') return '#3b6078'
  return '#94a3b8'
}

function badgePalette(tone: string) {
  if (tone === 'simd') return { bg: '#0d9488', fg: '#ffffff' }
  if (tone === 'guard') return { bg: '#7c3aed', fg: '#ffffff' }
  if (tone === 'tail') return { bg: '#0284c7', fg: '#ffffff' }
  if (tone === 'stack') return { bg: '#d97706', fg: '#ffffff' }
  if (tone === 'stack_clean') return { bg: '#2e6b5e', fg: '#ffffff' }
  return { bg: '#475569', fg: '#ffffff' }
}

function edgeStroke(pe: PlacedSvgEdge): string {
  if (pe.edge.kind === 'back') return '#0d9488'
  if (pe.isBypass) return '#7c3aed'
  if (pe.isCrossLane) return '#0284c7'
  if (pe.edge.kind === 'taken') return '#4f46e5'
  return '#64748b'
}

function edgeMarkerId(prefix: 'a' | 'b', pe: PlacedSvgEdge): string {
  if (pe.edge.kind === 'back') return `url(#arr-bk-${prefix})`
  if (pe.isBypass) return `url(#arr-gd-${prefix})`
  if (pe.isCrossLane) return `url(#arr-xl-${prefix})`
  return `url(#arr-ft-${prefix})`
}

function truncateInsn(txt: string, maxLen = 28): string {
  return txt.length > maxLen ? txt.slice(0, maxLen - 1) + '…' : txt
}
</script>

<template>
  <div class="asm-cfg-compare">
    <!-- 1. 顶部紧凑视觉图例 + 结构指标差值胶囊 + 视图切换 -->
    <div class="acfg-topbar">
      <div class="acfg-deltas">
        <span class="delta-pill">
          <em>拓扑形态</em>
          <strong>{{ cfgA.hasTwoLanes ? '双路分流' : '单路顺序' }} → {{ cfgB.hasTwoLanes ? '双路分流' : '单路顺序' }}</strong>
        </span>
        <span class="delta-pill" :class="{ accent: cfgB.stats.guardBlocks !== cfgA.stats.guardBlocks }">
          <em>◇ 守卫分流</em>
          <strong class="mono">{{ cfgA.stats.guardBlocks }} → {{ cfgB.stats.guardBlocks }}</strong>
        </span>
        <span class="delta-pill" :class="{ teal: cfgB.stats.simdBlocks > cfgA.stats.simdBlocks }">
          <em>★ SIMD 块</em>
          <strong class="mono">{{ cfgA.stats.simdBlocks }} → {{ cfgB.stats.simdBlocks }}</strong>
        </span>
        <span class="delta-pill" :class="{ amber: cfgA.stats.stackBlocks !== cfgB.stats.stackBlocks }">
          <em>[sp] 栈溢出块</em>
          <strong class="mono">{{ cfgA.stats.stackBlocks }} → {{ cfgB.stats.stackBlocks }}</strong>
        </span>
        <span class="delta-pill">
          <em>自然循环</em>
          <strong class="mono">{{ cfgA.stats.loopCount }} → {{ cfgB.stats.loopCount }} 环</strong>
        </span>
      </div>

      <div class="acfg-controls">
        <div class="shape-legend">
          <span class="sl-item"><i class="sl-hex" />◇ 守卫分流</span>
          <span class="sl-item"><i class="sl-box simd" />NEON 向量</span>
          <span class="sl-item"><i class="sl-box tail" />余数/分支</span>
          <span class="sl-item"><i class="sl-box stack" />[sp] 栈访存</span>
          <span class="sl-item"><i class="sl-box loop" />标量寄存器</span>
        </div>
        <div class="mode-toggle">
          <button
            type="button"
            :class="{ active: viewMode === 'overview' }"
            @click="viewMode = 'overview'"
          >
            全景 2D 拓扑
          </button>
          <button
            type="button"
            :class="{ active: viewMode === 'expanded' }"
            @click="viewMode = 'expanded'"
          >
            块内汇编展开
          </button>
        </div>
      </div>
    </div>

    <!-- 2. 三栏可视化主体：[ 方案 A 2D CFG ]  |  [ A ⇒ B 拓扑演化映射桥 ]  |  [ 方案 B 2D CFG ] -->
    <div class="acfg-stage-grid" :class="{ expanded: viewMode === 'expanded' }">
      <!-- 左栏：方案 A 2D 控制流图 -->
      <div class="acfg-pane">
        <div class="pane-head">
          <div class="ph-left">
            <span class="pane-badge a">A</span>
            <code>{{ optAFlags }}</code>
          </div>
          <div class="ph-stats mono">
            {{ cfgA.stats.blockCount }} BB · {{ cfgA.stats.totalInsns }} insn · L{{ cfgA.stats.maxLoopDepth }}
          </div>
        </div>

        <div class="acfg-canvas" :class="viewMode">
          <svg
            :viewBox="`0 0 ${sceneA.width} ${sceneA.height}`"
            :width="viewMode === 'expanded' ? sceneA.width : '100%'"
            :height="viewMode === 'expanded' ? sceneA.height : '100%'"
            preserveAspectRatio="xMidYMid meet"
            class="acfg-svg"
          >
            <defs>
              <marker id="arr-ft-a" markerWidth="6.5" markerHeight="6.5" refX="5.2" refY="3.2" orient="auto">
                <path d="M0,0.7 L5.8,3.2 L0,5.7 Z" fill="#64748b" />
              </marker>
              <marker id="arr-bk-a" markerWidth="6.5" markerHeight="6.5" refX="5.2" refY="3.2" orient="auto">
                <path d="M0,0.7 L5.8,3.2 L0,5.7 Z" fill="#0d9488" />
              </marker>
              <marker id="arr-gd-a" markerWidth="6.5" markerHeight="6.5" refX="5.2" refY="3.2" orient="auto">
                <path d="M0,0.7 L5.8,3.2 L0,5.7 Z" fill="#7c3aed" />
              </marker>
              <marker id="arr-xl-a" markerWidth="6.5" markerHeight="6.5" refX="5.2" refY="3.2" orient="auto">
                <path d="M0,0.7 L5.8,3.2 L0,5.7 Z" fill="#0284c7" />
              </marker>
            </defs>

            <!-- 2D 循环包裹域 -->
            <g v-for="lp in sceneA.loops" :key="lp.id">
              <rect
                :x="lp.x"
                :y="lp.y"
                :width="lp.w"
                :height="lp.h"
                rx="6"
                :fill="
                  lp.isSimdLoop
                    ? 'rgba(13, 148, 136, 0.055)'
                    : lp.isTailLoop
                      ? 'rgba(2, 132, 199, 0.05)'
                      : 'rgba(100, 116, 139, 0.035)'
                "
                :stroke="lp.isSimdLoop ? '#0d9488' : lp.isTailLoop ? '#0284c7' : '#94a3b8'"
                stroke-width="1.1"
                stroke-dasharray="4 3"
              />
              <text
                :x="lp.x + lp.w - 5"
                :y="lp.y + 10"
                text-anchor="end"
                class="svg-loop-tag"
                :class="{ simd: lp.isSimdLoop, tail: lp.isTailLoop }"
              >
                {{ lp.label }}
              </text>
            </g>

            <!-- 有向控制流边 -->
            <g v-for="pe in sceneA.edges" :key="pe.edge.id">
              <path
                :d="pe.d"
                fill="none"
                :stroke="edgeStroke(pe)"
                :stroke-width="
                  selectedBlockA === pe.edge.from || selectedBlockA === pe.edge.to
                    ? 2.2
                    : pe.edge.kind === 'back' || pe.isCrossLane
                      ? 1.75
                      : 1.3
                "
                :stroke-dasharray="pe.isBypass || pe.edge.kind === 'taken' ? '4 2.5' : undefined"
                :marker-end="edgeMarkerId('a', pe)"
              />
              <text
                v-if="pe.edge.label"
                :x="pe.labelX"
                :y="pe.labelY"
                class="svg-edge-lbl"
                :class="[pe.edge.kind, { bypass: pe.isBypass, xlane: pe.isCrossLane }]"
              >
                {{ pe.isBypass ? 'T·跳出' : pe.edge.label }}
              </text>
            </g>

            <!-- 2D 语义形状基本块节点 -->
            <g
              v-for="pb in sceneA.blocks"
              :key="'ba-' + pb.block.id"
              class="svg-bb-node"
              :class="{ dimmed: hoveredStage && hoveredStage !== pb.block.macroStage }"
              @click="selectedBlockA = pb.block.id"
              @mouseenter="hoveredStage = pb.block.macroStage"
              @mouseleave="hoveredStage = null"
            >
              <!-- 菱角分流六边形 (Guard Fork) vs 胶囊形 (Entry/Exit) vs 圆角卡片 -->
              <polygon
                v-if="pb.block.nodeKind === 'guard'"
                :points="pb.hexagonPoints"
                :fill="nodeFill(pb.block, selectedBlockA === pb.block.id)"
                :stroke="nodeStroke(pb.block, selectedBlockA === pb.block.id)"
                :stroke-width="selectedBlockA === pb.block.id ? 2.1 : 1.45"
              />
              <rect
                v-else
                :x="pb.x"
                :y="pb.y"
                :width="pb.w"
                :height="pb.h"
                :rx="pb.block.isEntry || pb.block.isExit ? 16 : 6"
                :fill="nodeFill(pb.block, selectedBlockA === pb.block.id)"
                :stroke="nodeStroke(pb.block, selectedBlockA === pb.block.id)"
                :stroke-width="selectedBlockA === pb.block.id ? 2.1 : 1.35"
              />

              <!-- 左侧高亮色标 (非菱形/胶囊块) -->
              <rect
                v-if="pb.block.nodeKind !== 'guard' && !pb.block.isEntry && !pb.block.isExit"
                :x="pb.x"
                :y="pb.y + 3"
                width="4"
                :height="pb.h - 6"
                rx="2"
                :fill="nodeStroke(pb.block, false)"
              />

              <!-- 标题行：BB# · 简短角色 -->
              <text :x="pb.x + 11" :y="pb.y + 15" class="svg-bb-title">
                {{ pb.block.label }} · {{ pb.block.shortRole }}
              </text>

              <!-- 右上角结构差异胶囊 或 指令条数 -->
              <g v-if="pb.badge">
                <rect
                  :x="pb.x + pb.w - (pb.badge.text.length * 6.2 + 12)"
                  :y="pb.y + 4"
                  :width="pb.badge.text.length * 6.2 + 6"
                  height="14"
                  rx="7"
                  :fill="badgePalette(pb.badge.tone).bg"
                />
                <text
                  :x="pb.x + pb.w - (pb.badge.text.length * 3.1 + 9)"
                  :y="pb.y + 13.5"
                  text-anchor="middle"
                  class="svg-diff-badge"
                >
                  {{ pb.badge.text }}
                </text>
              </g>
              <text v-else :x="pb.x + pb.w - 10" :y="pb.y + 15" text-anchor="end" class="svg-bb-cnt">
                {{ pb.block.insns.length }}条
              </text>

              <!-- 块内微架构指令构成比例条 (SIMD绿 / [sp]琥珀 / 访存蓝 / 分支紫 / ALU灰) -->
              <g :transform="`translate(${pb.x + 11}, ${pb.y + 21})`">
                <rect x="0" y="0" :width="pb.w - 22" height="5.5" rx="2.5" fill="rgba(15,23,42,0.07)" />
                <rect
                  v-for="(seg, si) in pb.mixSegments"
                  :key="si"
                  :x="seg.xOffset"
                  y="0"
                  :width="seg.width"
                  height="5.5"
                  rx="1.5"
                  :fill="seg.color"
                />
              </g>

              <!-- 代表性指令助记符摘要 -->
              <text :x="pb.x + 11" :y="pb.y + 38" class="svg-bb-op">
                {{ pb.block.keyOpHint }} ({{ pb.block.summaryTag }})
              </text>

              <!-- 展开模式下的块内汇编指令行 -->
              <template v-if="viewMode === 'expanded'">
                <text
                  v-for="(pln, li) in pb.block.previewLines"
                  :key="li"
                  :x="pb.x + 11"
                  :y="pb.y + 52 + li * 12.5"
                  class="svg-bb-insn"
                >
                  {{ truncateInsn(pln, pb.w > 200 ? 31 : 25) }}
                </text>
              </template>
            </g>
          </svg>
        </div>
      </div>

      <!-- 中栏：A ⇒ B 跨图结构演化映射桥 (纯 SVG 贝塞尔分裂/归并流带) -->
      <div class="acfg-bridge-pane">
        <div class="bridge-head">A ⇒ B 拓扑演化</div>
        <svg
          :viewBox="`0 0 ${BRIDGE_W} ${BRIDGE_H}`"
          width="100%"
          height="100%"
          preserveAspectRatio="none"
          class="bridge-svg"
        >
          <defs>
            <marker id="br-arr-simd" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
              <path d="M0,0.6 L5.5,3 L0,5.4 Z" fill="#0d9488" />
            </marker>
            <marker id="br-arr-guard" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
              <path d="M0,0.6 L5.5,3 L0,5.4 Z" fill="#7c3aed" />
            </marker>
            <marker id="br-arr-tail" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
              <path d="M0,0.6 L5.5,3 L0,5.4 Z" fill="#0284c7" />
            </marker>
            <marker id="br-arr-clean" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
              <path d="M0,0.6 L5.5,3 L0,5.4 Z" fill="#2e6b5e" />
            </marker>
            <marker id="br-arr-neutral" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
              <path d="M0,0.6 L5.5,3 L0,5.4 Z" fill="#475569" />
            </marker>
          </defs>

          <!-- 中轴参考虚线 -->
          <line
            :x1="BRIDGE_W / 2"
            y1="14"
            :x2="BRIDGE_W / 2"
            :y2="BRIDGE_H - 14"
            stroke="#e2e8f0"
            stroke-width="1"
            stroke-dasharray="3 3"
          />

          <g
            v-for="rb in bridgeRibbons"
            :key="rb.link.id"
            class="bridge-item"
            @mouseenter="hoveredStage = rb.link.toStage"
            @mouseleave="hoveredStage = null"
          >
            <!-- 左锚点圆点 -->
            <circle cx="6" :cy="rb.y1" r="3.5" :fill="rb.stroke" />
            <!-- 演化映射曲线 -->
            <path
              :d="rb.d"
              fill="none"
              :stroke="rb.stroke"
              stroke-width="2.2"
              stroke-opacity="0.78"
              :stroke-dasharray="rb.link.tone === 'tail' ? '4 2.5' : undefined"
              :marker-end="
                rb.link.tone === 'simd'
                  ? 'url(#br-arr-simd)'
                  : rb.link.tone === 'guard'
                    ? 'url(#br-arr-guard)'
                    : rb.link.tone === 'tail'
                      ? 'url(#br-arr-tail)'
                      : rb.link.tone === 'stack_clean'
                        ? 'url(#br-arr-clean)'
                        : 'url(#br-arr-neutral)'
              "
            />
            <!-- 中间结构变换徽章卡 -->
            <rect
              x="16"
              :y="rb.pillY - 21"
              :width="BRIDGE_W - 32"
              height="42"
              rx="8"
              :fill="rb.fillBg"
              :stroke="rb.stroke"
              stroke-width="1.2"
            />
            <text
              :x="BRIDGE_W / 2"
              :y="rb.pillY - 4"
              text-anchor="middle"
              class="br-pill-title"
              :fill="rb.textColor"
            >
              {{ rb.link.title }}
            </text>
            <text
              :x="BRIDGE_W / 2"
              :y="rb.pillY + 12"
              text-anchor="middle"
              class="br-pill-metric"
            >
              {{ rb.link.metric }}
            </text>
          </g>
        </svg>
      </div>

      <!-- 右栏：方案 B 2D 控制流图 -->
      <div class="acfg-pane">
        <div class="pane-head">
          <div class="ph-left">
            <span class="pane-badge b">B</span>
            <code>{{ optBFlags }}</code>
          </div>
          <div class="ph-stats mono">
            {{ cfgB.stats.blockCount }} BB · {{ cfgB.stats.totalInsns }} insn · L{{ cfgB.stats.maxLoopDepth }}
          </div>
        </div>

        <div class="acfg-canvas" :class="viewMode">
          <svg
            :viewBox="`0 0 ${sceneB.width} ${sceneB.height}`"
            :width="viewMode === 'expanded' ? sceneB.width : '100%'"
            :height="viewMode === 'expanded' ? sceneB.height : '100%'"
            preserveAspectRatio="xMidYMid meet"
            class="acfg-svg"
          >
            <defs>
              <marker id="arr-ft-b" markerWidth="6.5" markerHeight="6.5" refX="5.2" refY="3.2" orient="auto">
                <path d="M0,0.7 L5.8,3.2 L0,5.7 Z" fill="#64748b" />
              </marker>
              <marker id="arr-bk-b" markerWidth="6.5" markerHeight="6.5" refX="5.2" refY="3.2" orient="auto">
                <path d="M0,0.7 L5.8,3.2 L0,5.7 Z" fill="#0d9488" />
              </marker>
              <marker id="arr-gd-b" markerWidth="6.5" markerHeight="6.5" refX="5.2" refY="3.2" orient="auto">
                <path d="M0,0.7 L5.8,3.2 L0,5.7 Z" fill="#7c3aed" />
              </marker>
              <marker id="arr-xl-b" markerWidth="6.5" markerHeight="6.5" refX="5.2" refY="3.2" orient="auto">
                <path d="M0,0.7 L5.8,3.2 L0,5.7 Z" fill="#0284c7" />
              </marker>
            </defs>

            <!-- 2D 循环包裹域 -->
            <g v-for="lp in sceneB.loops" :key="lp.id">
              <rect
                :x="lp.x"
                :y="lp.y"
                :width="lp.w"
                :height="lp.h"
                rx="6"
                :fill="
                  lp.isSimdLoop
                    ? 'rgba(13, 148, 136, 0.065)'
                    : lp.isTailLoop
                      ? 'rgba(2, 132, 199, 0.055)'
                      : 'rgba(100, 116, 139, 0.035)'
                "
                :stroke="lp.isSimdLoop ? '#0d9488' : lp.isTailLoop ? '#0284c7' : '#94a3b8'"
                stroke-width="1.15"
                stroke-dasharray="4 3"
              />
              <text
                :x="lp.x + lp.w - 5"
                :y="lp.y + 10"
                text-anchor="end"
                class="svg-loop-tag"
                :class="{ simd: lp.isSimdLoop, tail: lp.isTailLoop }"
              >
                {{ lp.label }}
              </text>
            </g>

            <!-- 有向控制流边 -->
            <g v-for="pe in sceneB.edges" :key="pe.edge.id">
              <path
                :d="pe.d"
                fill="none"
                :stroke="edgeStroke(pe)"
                :stroke-width="
                  selectedBlockB === pe.edge.from || selectedBlockB === pe.edge.to
                    ? 2.2
                    : pe.edge.kind === 'back' || pe.isCrossLane
                      ? 1.8
                      : 1.3
                "
                :stroke-dasharray="pe.isBypass || pe.edge.kind === 'taken' ? '4 2.5' : undefined"
                :marker-end="edgeMarkerId('b', pe)"
              />
              <text
                v-if="pe.edge.label"
                :x="pe.labelX"
                :y="pe.labelY"
                class="svg-edge-lbl"
                :class="[pe.edge.kind, { bypass: pe.isBypass, xlane: pe.isCrossLane }]"
              >
                {{ pe.isBypass ? 'T·分流' : pe.edge.label }}
              </text>
            </g>

            <!-- 2D 语义形状基本块节点 -->
            <g
              v-for="pb in sceneB.blocks"
              :key="'bb-' + pb.block.id"
              class="svg-bb-node"
              :class="{ dimmed: hoveredStage && hoveredStage !== pb.block.macroStage }"
              @click="selectedBlockB = pb.block.id"
              @mouseenter="hoveredStage = pb.block.macroStage"
              @mouseleave="hoveredStage = null"
            >
              <polygon
                v-if="pb.block.nodeKind === 'guard'"
                :points="pb.hexagonPoints"
                :fill="nodeFill(pb.block, selectedBlockB === pb.block.id)"
                :stroke="nodeStroke(pb.block, selectedBlockB === pb.block.id)"
                :stroke-width="selectedBlockB === pb.block.id ? 2.1 : 1.5"
              />
              <rect
                v-else
                :x="pb.x"
                :y="pb.y"
                :width="pb.w"
                :height="pb.h"
                :rx="pb.block.isEntry || pb.block.isExit ? 16 : 6"
                :fill="nodeFill(pb.block, selectedBlockB === pb.block.id)"
                :stroke="nodeStroke(pb.block, selectedBlockB === pb.block.id)"
                :stroke-width="selectedBlockB === pb.block.id ? 2.1 : 1.4"
              />

              <rect
                v-if="pb.block.nodeKind !== 'guard' && !pb.block.isEntry && !pb.block.isExit"
                :x="pb.x"
                :y="pb.y + 3"
                width="4"
                :height="pb.h - 6"
                rx="2"
                :fill="nodeStroke(pb.block, false)"
              />

              <text :x="pb.x + 11" :y="pb.y + 15" class="svg-bb-title">
                {{ pb.block.label }} · {{ pb.block.shortRole }}
              </text>

              <g v-if="pb.badge">
                <rect
                  :x="pb.x + pb.w - (pb.badge.text.length * 6.2 + 12)"
                  :y="pb.y + 4"
                  :width="pb.badge.text.length * 6.2 + 6"
                  height="14"
                  rx="7"
                  :fill="badgePalette(pb.badge.tone).bg"
                />
                <text
                  :x="pb.x + pb.w - (pb.badge.text.length * 3.1 + 9)"
                  :y="pb.y + 13.5"
                  text-anchor="middle"
                  class="svg-diff-badge"
                >
                  {{ pb.badge.text }}
                </text>
              </g>
              <text v-else :x="pb.x + pb.w - 10" :y="pb.y + 15" text-anchor="end" class="svg-bb-cnt">
                {{ pb.block.insns.length }}条
              </text>

              <g :transform="`translate(${pb.x + 11}, ${pb.y + 21})`">
                <rect x="0" y="0" :width="pb.w - 22" height="5.5" rx="2.5" fill="rgba(15,23,42,0.07)" />
                <rect
                  v-for="(seg, si) in pb.mixSegments"
                  :key="si"
                  :x="seg.xOffset"
                  y="0"
                  :width="seg.width"
                  height="5.5"
                  rx="1.5"
                  :fill="seg.color"
                />
              </g>

              <text :x="pb.x + 11" :y="pb.y + 38" class="svg-bb-op">
                {{ pb.block.keyOpHint }} ({{ pb.block.summaryTag }})
              </text>

              <template v-if="viewMode === 'expanded'">
                <text
                  v-for="(pln, li) in pb.block.previewLines"
                  :key="li"
                  :x="pb.x + 11"
                  :y="pb.y + 52 + li * 12.5"
                  class="svg-bb-insn"
                >
                  {{ truncateInsn(pln, pb.w > 200 ? 31 : 25) }}
                </text>
              </template>
            </g>
          </svg>
        </div>
      </div>
    </div>

    <!-- 3. 底部点击联动：选中基本块 A vs B 汇编指令序列紧凑对照抽屉 -->
    <div class="acfg-inspect-drawer">
      <div v-if="activeBlockObjA" class="inspect-box">
        <div class="ib-head">
          <span>
            <b class="tag-a">A</b>
            {{ activeBlockObjA.label }} · {{ activeBlockObjA.shortRole }}
          </span>
          <span class="mono ib-meta">{{ activeBlockObjA.summaryTag }} ({{ activeBlockObjA.insns.length }} insn)</span>
        </div>
        <div class="ib-code-list">
          <div v-for="ins in activeBlockObjA.insns" :key="ins.idx" class="ib-line">
            <span class="ib-addr">{{ ins.addrDisplay }}</span>
            <code>{{ ins.cleanText }}</code>
            <i v-if="ins.isSimd" class="ib-chip simd">SIMD</i>
            <i v-else-if="ins.isStack" class="ib-chip stack">[sp]</i>
            <i v-else-if="ins.isLoad || ins.isStore" class="ib-chip mem">{{ ins.isLoad ? 'LD' : 'ST' }}</i>
          </div>
        </div>
      </div>

      <div v-if="activeBlockObjB" class="inspect-box">
        <div class="ib-head">
          <span>
            <b class="tag-b">B</b>
            {{ activeBlockObjB.label }} · {{ activeBlockObjB.shortRole }}
          </span>
          <span class="mono ib-meta">{{ activeBlockObjB.summaryTag }} ({{ activeBlockObjB.insns.length }} insn)</span>
        </div>
        <div class="ib-code-list">
          <div v-for="ins in activeBlockObjB.insns" :key="ins.idx" class="ib-line">
            <span class="ib-addr">{{ ins.addrDisplay }}</span>
            <code>{{ ins.cleanText }}</code>
            <i v-if="ins.isSimd" class="ib-chip simd">SIMD</i>
            <i v-else-if="ins.isStack" class="ib-chip stack">[sp]</i>
            <i v-else-if="ins.isLoad || ins.isStore" class="ib-chip mem">{{ ins.isLoad ? 'LD' : 'ST' }}</i>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.asm-cfg-compare {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.acfg-topbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 6px 10px;
  background: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
  border-radius: 6px;
}

.acfg-deltas {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.delta-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 8px;
  border-radius: 999px;
  background: #ffffff;
  border: 1px solid #dbe3ec;
  font-size: 11.5px;
  color: #334155;
}

.delta-pill em {
  font-style: normal;
  color: #64748b;
  font-size: 11px;
}

.delta-pill.teal {
  background: #ecfdf5;
  border-color: #99f6e4;
  color: #0f766e;
}

.delta-pill.accent {
  background: #f5f3ff;
  border-color: #ddd6fe;
  color: #6d28d9;
}

.delta-pill.amber {
  background: #fffbeb;
  border-color: #fde68a;
  color: #b45309;
}

.acfg-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.shape-legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  font-size: 11px;
  color: #475569;
}

.sl-item {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.sl-hex {
  display: inline-block;
  width: 11px;
  height: 11px;
  background: #f3e8ff;
  border: 1.5px solid #7c3aed;
  transform: rotate(45deg);
  border-radius: 2px;
}

.sl-box {
  display: inline-block;
  width: 11px;
  height: 11px;
  border-radius: 3px;
}

.sl-box.simd {
  background: #dff7ee;
  border: 1.5px solid #0d9488;
}

.sl-box.tail {
  background: #e6f4fe;
  border: 1.5px solid #0284c7;
}

.sl-box.stack {
  background: #fef3c7;
  border: 1.5px solid #d97706;
}

.sl-box.loop {
  background: #eef3f8;
  border: 1.5px solid #3b6078;
}

.mode-toggle {
  display: inline-flex;
  border: 1px solid #cbd5e1;
  border-radius: 5px;
  overflow: hidden;
  background: #ffffff;
}

.mode-toggle button {
  border: none;
  background: transparent;
  padding: 3px 9px;
  font-size: 11px;
  color: #475569;
  cursor: pointer;
}

.mode-toggle button.active {
  background: var(--rvs-accent);
  color: #ffffff;
  font-weight: 600;
}

.acfg-stage-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 192px minmax(0, 1fr);
  gap: 0;
  align-items: stretch;
  background: #ffffff;
  border-top: 1px solid #e5edf3;
  border-bottom: 1px solid #e5edf3;
}

.acfg-pane {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.pane-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 10px;
  background: #f8fafc;
  border-bottom: 1px solid #eef2f6;
}

.ph-left {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.pane-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 19px;
  height: 19px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 700;
  color: #ffffff;
  flex-shrink: 0;
}

.pane-badge.a {
  background: #475569;
}

.pane-badge.b {
  background: #0d9488;
}

.ph-left code {
  font-size: 11.5px;
  color: #1e293b;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.ph-stats {
  font-size: 11px;
  color: #64748b;
  white-space: nowrap;
}

.acfg-canvas.overview {
  height: 452px;
  padding: 4px 6px;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
}

.acfg-canvas.expanded {
  max-height: 540px;
  padding: 6px;
  overflow: auto;
  display: flex;
  justify-content: center;
}

.acfg-svg {
  display: block;
}

.acfg-bridge-pane {
  display: flex;
  flex-direction: column;
  border-left: 1px dashed #dbe3ec;
  border-right: 1px dashed #dbe3ec;
  background: linear-gradient(180deg, #fafcfe 0%, #f5f9fc 100%);
}

.bridge-head {
  padding: 6px 4px;
  text-align: center;
  font-size: 11px;
  font-weight: 700;
  color: #475569;
  border-bottom: 1px solid #eef2f6;
  background: #f8fafc;
}

.bridge-svg {
  flex: 1;
  min-height: 440px;
  display: block;
}

.br-pill-title {
  font-size: 11px;
  font-weight: 700;
}

.br-pill-metric {
  font-size: 10px;
  fill: #475569;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.svg-loop-tag {
  font-size: 9.5px;
  font-weight: 700;
  fill: #64748b;
}

.svg-loop-tag.simd {
  fill: #0f766e;
}

.svg-loop-tag.tail {
  fill: #0369a1;
}

.svg-edge-lbl {
  font-size: 9.5px;
  font-weight: 700;
  fill: #64748b;
}

.svg-edge-lbl.back {
  fill: #0f766e;
}

.svg-edge-lbl.bypass {
  fill: #6d28d9;
}

.svg-edge-lbl.xlane {
  fill: #0369a1;
}

.svg-bb-node {
  cursor: pointer;
  transition: opacity 0.14s ease;
}

.svg-bb-node.dimmed {
  opacity: 0.35;
}

.svg-bb-title {
  font-size: 10.6px;
  font-weight: 700;
  fill: #0f172a;
}

.svg-bb-cnt {
  font-size: 9.5px;
  fill: #64748b;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.svg-diff-badge {
  font-size: 8.8px;
  font-weight: 700;
  fill: #ffffff;
}

.svg-bb-op {
  font-size: 9.2px;
  fill: #334155;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.svg-bb-insn {
  font-size: 9.5px;
  fill: #1e293b;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.acfg-inspect-drawer {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.inspect-box {
  border-top: 2px solid #cbd5e1;
  background: #f8fafc;
  padding: 6px 10px;
  border-radius: 4px;
}

.ib-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 11.5px;
  font-weight: 600;
  color: #1e293b;
  margin-bottom: 5px;
}

.tag-a,
.tag-b {
  display: inline-block;
  padding: 0 5px;
  border-radius: 3px;
  color: #ffffff;
  font-size: 10.5px;
  margin-right: 5px;
}

.tag-a {
  background: #475569;
}

.tag-b {
  background: #0d9488;
}

.ib-meta {
  font-size: 10.5px;
  color: #64748b;
  font-weight: 400;
}

.ib-code-list {
  max-height: 128px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.ib-line {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 11px;
  padding: 1px 4px;
  border-radius: 3px;
}

.ib-line:hover {
  background: #eef2f6;
}

.ib-addr {
  color: #94a3b8;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10px;
  min-width: 34px;
}

.ib-line code {
  flex: 1;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  color: #0f172a;
  white-space: pre;
  overflow: hidden;
  text-overflow: ellipsis;
}

.ib-chip {
  font-style: normal;
  font-size: 9.5px;
  font-weight: 700;
  padding: 0 5px;
  border-radius: 3px;
}

.ib-chip.simd {
  background: #dff7ee;
  color: #0f766e;
}

.ib-chip.stack {
  background: #fef3c7;
  color: #b45309;
}

.ib-chip.mem {
  background: #e0f2fe;
  color: #0369a1;
}

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

@media (max-width: 1100px) {
  .acfg-stage-grid {
    grid-template-columns: 1fr;
  }
  .acfg-bridge-pane {
    display: none;
  }
  .acfg-inspect-drawer {
    grid-template-columns: 1fr;
  }
}
</style>
