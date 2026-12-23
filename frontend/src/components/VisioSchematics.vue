<script setup lang="ts">
import { computed } from 'vue'

export interface SavedCoreVisualItem {
  cid: number
  enabled: boolean
  short: string
  target: string
}

const props = withDefaults(
  defineProps<{
    mode: 'scheme' | 'saved' | 'program' | 'probe' | 'dashboard' | 'rig'
    variant: string
    llcKb?: number
    worksetKb?: number
    savedCores?: SavedCoreVisualItem[]
    isSuite?: boolean
    suiteCount?: number
    rounds?: number
  }>(),
  {
    llcKb: 1024,
    worksetKb: 1024,
    savedCores: () => [],
    isSuite: false,
    suiteCount: 1,
    rounds: 6,
  },
)

const uid = `vf_${Math.random().toString(36).slice(2, 9)}`

const viewBoxStr = computed(() => {
  if (props.mode === 'program' || props.mode === 'probe' || props.mode === 'rig') return '0 0 260 96'
  if (props.mode === 'dashboard') return '0 0 256 96'
  return '0 0 280 112'
})

const sheetSize = computed(() => {
  if (props.mode === 'program' || props.mode === 'probe' || props.mode === 'rig') return { w: 260, h: 96 }
  if (props.mode === 'dashboard') return { w: 256, h: 96 }
  return { w: 280, h: 112 }
})

const activeSavedCoreCount = computed(() => props.savedCores.filter((c) => c.enabled).length)
</script>

<template>
  <svg :viewBox="viewBoxStr" class="visio-flow-svg" role="img" aria-hidden="true">
    <defs>
      <!-- 极简 Visio 单色流程箭头（严格跟随当前网页主题色） -->
      <marker
        :id="`${uid}-arr`"
        viewBox="0 0 8 6"
        refX="7"
        refY="3"
        markerWidth="5.5"
        markerHeight="4.5"
        orient="auto-start-reverse"
      >
        <path d="M 0.5 0.6 L 7.4 3 L 0.5 5.4 z" class="vf-arrow-fill" />
      </marker>
    </defs>

    <!-- 干净柔和单色底板（无杂乱网格线、无撞色） -->
    <rect
      x="0.75"
      y="0.75"
      :width="sheetSize.w - 1.5"
      :height="sheetSize.h - 1.5"
      rx="8"
      class="vf-canvas"
    />

    <!-- =====================================================================
         MODE 1: 7 类多核干扰测试方案 —— 简洁直观的「整体执行顺序框架」流程图
         ===================================================================== -->
    <template v-if="mode === 'scheme'">
      <!-- 1. 三阶段配对基准方案：单核基线 -> 同步校准 -> 多核并发 -> 净延时 -->
      <g v-if="variant === 'paired_3phase'">
        <!-- 步骤 1 -->
        <rect x="12" y="22" width="60" height="46" rx="5" class="vf-node" />
        <text x="42" y="41" text-anchor="middle" class="vf-title">单核基线</text>
        <g transform="translate(23, 51)">
          <circle cx="4" cy="4" r="3.2" class="vf-dot-on" />
          <circle cx="14" cy="4" r="3.2" class="vf-dot-off" />
          <circle cx="24" cy="4" r="3.2" class="vf-dot-off" />
          <circle cx="34" cy="4" r="3.2" class="vf-dot-off" />
        </g>

        <line x1="74" y1="45" x2="88" y2="45" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />

        <!-- 步骤 2 -->
        <rect x="91" y="22" width="60" height="46" rx="5" class="vf-node" />
        <text x="121" y="41" text-anchor="middle" class="vf-title">同步校准</text>
        <line x1="107" y1="55" x2="135" y2="55" class="vf-rule-dash" />
        <line x1="121" y1="49" x2="121" y2="61" class="vf-edge-thin" />

        <line x1="153" y1="45" x2="167" y2="45" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />

        <!-- 步骤 3 -->
        <rect x="170" y="22" width="98" height="46" rx="5" class="vf-node-solid" />
        <text x="219" y="41" text-anchor="middle" class="vf-title-inv">多核并发实测</text>
        <g transform="translate(200, 51)">
          <circle cx="4" cy="4" r="3.2" class="vf-dot-inv" />
          <circle cx="14" cy="4" r="3.2" class="vf-dot-inv" />
          <circle cx="24" cy="4" r="3.2" class="vf-dot-inv" />
          <circle cx="34" cy="4" r="3.2" class="vf-dot-inv" />
        </g>

        <!-- 底部差分计算括号线 -->
        <path d="M 42 74 V 84 H 219 V 74" fill="none" class="vf-bracket" />
        <text x="132" y="99" text-anchor="middle" class="vf-caption">第1步 → 第2步 → 第3步相减得出净干扰延时</text>
      </g>

      <!-- 2. 逐通道单独排查方案：测缓存 -> 测主存 -> 测页表 -> 定位主因 -->
      <g v-else-if="variant === 'channel_isolation'">
        <g
          v-for="(st, idx) in [
            { t: '仅开缓存', activeIdx: 0 },
            { t: '仅开主存', activeIdx: 1 },
            { t: '仅开页表', activeIdx: 2 },
          ]"
          :key="st.t"
          :transform="`translate(${11 + idx * 66}, 22)`"
        >
          <rect width="53" height="46" rx="5" class="vf-node-tint" />
          <text x="26.5" y="21" text-anchor="middle" class="vf-title-accent">{{ st.t }}</text>
          <g transform="translate(13.5, 30)">
            <circle cx="3" cy="4" r="3" :class="st.activeIdx === 0 ? 'vf-dot-on' : 'vf-dot-off'" />
            <circle cx="13" cy="4" r="3" :class="st.activeIdx === 1 ? 'vf-dot-on' : 'vf-dot-off'" />
            <circle cx="23" cy="4" r="3" :class="st.activeIdx === 2 ? 'vf-dot-on' : 'vf-dot-off'" />
          </g>
          <line x1="55" y1="23" x2="63" y2="23" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        </g>

        <rect x="209" y="22" width="60" height="46" rx="5" class="vf-node-solid" />
        <text x="239" y="42" text-anchor="middle" class="vf-title-inv">定位主因</text>
        <text x="239" y="57" text-anchor="middle" class="vf-sub-inv">敏感排序</text>

        <text x="140" y="94" text-anchor="middle" class="vf-caption">按序每次只开启一类干扰 · 逐项排查瓶颈</text>
      </g>

      <!-- 3. 干扰核数递增方案：0核 -> +1核 -> +2核 -> +3核满载 -->
      <g v-else-if="variant === 'core_scaling'">
        <g
          v-for="(lv, idx) in [
            { t: '0核基线', bars: 1, solid: false },
            { t: '+1核干扰', bars: 2, solid: false },
            { t: '+2核干扰', bars: 3, solid: false },
            { t: '+3核满载', bars: 4, solid: true },
          ]"
          :key="lv.t"
          :transform="`translate(${11 + idx * 66}, 20)`"
        >
          <rect width="54" height="50" rx="5" :class="lv.solid ? 'vf-node-solid' : idx === 0 ? 'vf-node' : 'vf-node-tint'" />
          <text x="27" y="19" text-anchor="middle" :class="lv.solid ? 'vf-title-inv' : 'vf-title'">{{ lv.t }}</text>
          <!-- 阶梯核数柱 -->
          <g transform="translate(13, 27)">
            <rect
              v-for="b in 4"
              :key="b"
              :x="(b - 1) * 7.5"
              :y="15 - b * 3"
              width="5.2"
              :height="b * 3"
              rx="1"
              :class="b <= lv.bars ? (lv.solid ? 'vf-dot-inv' : 'vf-dot-on') : 'vf-dot-off'"
            />
          </g>
          <line v-if="idx < 3" x1="56" y1="25" x2="63" y2="25" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        </g>

        <text x="140" y="94" text-anchor="middle" class="vf-caption">干扰核数由 0 递增至满核 · 观察减速拐点</text>
      </g>

      <!-- 4. 占空比梯度加压方案：25% -> 50% -> 75% -> 100% -->
      <g v-else-if="variant === 'duty_sweep'">
        <g
          v-for="(dt, idx) in [
            { t: '25%', w: 9, solid: false },
            { t: '50%', w: 18, solid: false },
            { t: '75%', w: 27, solid: false },
            { t: '100%', w: 36, solid: true },
          ]"
          :key="dt.t"
          :transform="`translate(${11 + idx * 66}, 22)`"
        >
          <rect width="54" height="46" rx="5" :class="dt.solid ? 'vf-node-solid' : 'vf-node-tint'" />
          <text x="27" y="21" text-anchor="middle" :class="dt.solid ? 'vf-title-inv' : 'vf-title-accent'">{{ dt.t }}</text>
          <rect x="9" y="30" width="36" height="7" rx="3.5" :class="dt.solid ? 'vf-track-inv' : 'vf-dot-off'" />
          <rect x="9" y="30" :width="dt.w" height="7" rx="3.5" :class="dt.solid ? 'vf-dot-inv' : 'vf-dot-on'" />
          <line v-if="idx < 3" x1="56" y1="23" x2="63" y2="23" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        </g>

        <text x="140" y="94" text-anchor="middle" class="vf-caption">带宽注入比例由轻到重步进 · 定位饱和阈值</text>
      </g>

      <!-- 5. 多通道异构并行方案：单核基线 -> 三核异构同步分叉施压 -> 综合汇合归因 -->
      <g v-else-if="variant === 'hetero_parallel'">
        <rect x="12" y="34" width="58" height="38" rx="5" class="vf-node" />
        <text x="41" y="57" text-anchor="middle" class="vf-title">单核基线</text>

        <!-- 正交分叉线 (Fork) -->
        <path d="M 70 53 H 84 M 84 23 V 83 M 84 23 H 98 M 84 53 H 98 M 84 83 H 98" fill="none" class="vf-edge" />

        <!-- 中间三路并行框 -->
        <rect x="98" y="13" width="76" height="20" rx="4" class="vf-node-tint" />
        <text x="136" y="26.5" text-anchor="middle" class="vf-sub-accent">核1 · 缓存干扰</text>

        <rect x="98" y="43" width="76" height="20" rx="4" class="vf-node-tint" />
        <text x="136" y="56.5" text-anchor="middle" class="vf-sub-accent">核2 · 主存干扰</text>

        <rect x="98" y="73" width="76" height="20" rx="4" class="vf-node-tint" />
        <text x="136" y="86.5" text-anchor="middle" class="vf-sub-accent">核3 · 页表干扰</text>

        <!-- 正交汇合线 (Join) -->
        <path d="M 174 23 H 188 M 174 53 H 188 M 174 83 H 188 M 188 23 V 83" fill="none" class="vf-edge" />
        <line x1="188" y1="53" x2="203" y2="53" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />

        <rect x="206" y="34" width="62" height="38" rx="5" class="vf-node-solid" />
        <text x="237" y="51" text-anchor="middle" class="vf-title-inv">综合耗时</text>
        <text x="237" y="64" text-anchor="middle" class="vf-sub-inv">+PMU归因</text>
      </g>

      <!-- 6. 多轮循环稳态统计方案：预热 -> 多轮交替回环 (×12轮) -> P95/最坏边界 -->
      <g v-else-if="variant === 'steady_loop'">
        <rect x="12" y="35" width="54" height="38" rx="5" class="vf-node" />
        <text x="39" y="58" text-anchor="middle" class="vf-title">预热轮</text>

        <line x1="68" y1="54" x2="85" y2="54" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />

        <!-- 中央循环框 + 顶部回环箭头 -->
        <path d="M 164 33 V 19 H 112 V 31" fill="none" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        <text x="138" y="15" text-anchor="middle" class="vf-loop-lbl">循环 ×12 轮</text>

        <rect x="88" y="33" width="98" height="42" rx="5" class="vf-node-tint" />
        <text x="137" y="52" text-anchor="middle" class="vf-title-accent">单核 ⇄ 并发</text>
        <text x="137" y="66" text-anchor="middle" class="vf-sub-muted">交替配对采样</text>

        <line x1="188" y1="54" x2="203" y2="54" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />

        <rect x="206" y="35" width="62" height="38" rx="5" class="vf-node-solid" />
        <text x="237" y="52" text-anchor="middle" class="vf-title-inv">最坏边界</text>
        <text x="237" y="65" text-anchor="middle" class="vf-sub-inv">P95 收敛</text>

        <text x="140" y="96" text-anchor="middle" class="vf-caption">剔除冷启动波动 · 统计长尾耗时稳定性</text>
      </g>

      <!-- 7. 真实多业务共跑验收方案：被测独跑 -> 真实业务混部 -> 时限达标判定 -->
      <g v-else>
        <rect x="12" y="24" width="66" height="44" rx="5" class="vf-node" />
        <text x="45" y="43" text-anchor="middle" class="vf-title">业务独跑</text>
        <text x="45" y="57" text-anchor="middle" class="vf-sub-muted">基准耗时</text>

        <line x1="80" y1="46" x2="96" y2="46" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />

        <rect x="99" y="24" width="84" height="44" rx="5" class="vf-node-tint" />
        <text x="141" y="43" text-anchor="middle" class="vf-title-accent">真实业务混部</text>
        <text x="141" y="57" text-anchor="middle" class="vf-sub-muted">4核应用共跑</text>

        <line x1="185" y1="46" x2="201" y2="46" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />

        <rect x="204" y="24" width="64" height="44" rx="5" class="vf-node-solid" />
        <text x="236" y="43" text-anchor="middle" class="vf-title-inv">时限判定</text>
        <text x="236" y="57" text-anchor="middle" class="vf-sub-inv">✓ 余量校验</text>

        <text x="140" y="94" text-anchor="middle" class="vf-caption">全核运行真实业务程序 · 验收实时截止期</text>
      </g>
    </template>

    <!-- =====================================================================
         MODE 2: 已保存方案（单次流程 vs 多步序列）简洁流程图
         ===================================================================== -->
    <template v-else-if="mode === 'saved'">
      <g v-if="isSuite">
        <g
          v-for="idx in 3"
          :key="idx"
          :transform="`translate(${14 + (idx - 1) * 64}, 24)`"
        >
          <rect width="50" height="42" rx="5" class="vf-node-tint" />
          <text x="25" y="25" text-anchor="middle" class="vf-title-accent">步骤 {{ idx }}</text>
          <line x1="52" y1="21" x2="61" y2="21" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        </g>
        <rect x="206" y="24" width="60" height="42" rx="5" class="vf-node-solid" />
        <text x="236" y="43" text-anchor="middle" class="vf-title-inv">共 {{ suiteCount }} 步</text>
        <text x="236" y="57" text-anchor="middle" class="vf-sub-inv">顺序批跑</text>
        <text x="140" y="93" text-anchor="middle" class="vf-caption">已保存多步测试序列 · 点击一键载入</text>
      </g>
      <g v-else>
        <rect x="16" y="24" width="66" height="42" rx="5" class="vf-node" />
        <text x="49" y="49" text-anchor="middle" class="vf-title">单核基线</text>
        <line x1="84" y1="45" x2="102" y2="45" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        <rect x="105" y="24" width="80" height="42" rx="5" class="vf-node-tint" />
        <text x="145" y="43" text-anchor="middle" class="vf-title-accent">{{ activeSavedCoreCount }}核并发</text>
        <text x="145" y="57" text-anchor="middle" class="vf-sub-muted">循环 {{ rounds }} 轮</text>
        <line x1="187" y1="45" x2="203" y2="45" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        <rect x="206" y="24" width="58" height="42" rx="5" class="vf-node-solid" />
        <text x="235" y="49" text-anchor="middle" class="vf-title-inv">净延时</text>
        <text x="140" y="93" text-anchor="middle" class="vf-caption">已保存单次对比方案 · 点击直接套用</text>
      </g>
    </template>

    <!-- =====================================================================
         MODE 3: 被测程序与探针 —— 极简清晰单色结构图（最多 2~3 个干净图形）
         ===================================================================== -->
    <template v-else-if="mode === 'program' || mode === 'probe'">
      <!-- 2D 滑窗 / 卷积 -->
      <g v-if="variant === 'sliding2d' || variant === 'stencil'">
        <g transform="translate(26, 18)">
          <rect width="60" height="60" rx="5" class="vf-node" />
          <rect x="14" y="14" width="32" height="32" rx="4" class="vf-node-tint" />
        </g>
        <line x1="92" y1="48" x2="132" y2="48" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        <rect x="136" y="26" width="98" height="44" rx="5" class="vf-node-solid" />
        <text x="185" y="46" text-anchor="middle" class="vf-title-inv">
          {{ variant === 'stencil' ? '十字邻域卷积' : '二维滑窗复用' }}
        </text>
        <text x="185" y="60" text-anchor="middle" class="vf-sub-inv">{{ worksetKb }} KiB</text>
      </g>

      <!-- 矩阵乘法 -->
      <g v-else-if="variant === 'matrix'">
        <rect x="22" y="26" width="44" height="44" rx="5" class="vf-node-tint" />
        <text x="44" y="52" text-anchor="middle" class="vf-title-accent">A</text>
        <text x="77" y="52" text-anchor="middle" class="vf-title">×</text>
        <rect x="88" y="26" width="44" height="44" rx="5" class="vf-node-tint" />
        <text x="110" y="52" text-anchor="middle" class="vf-title-accent">B</text>
        <line x1="138" y1="48" x2="162" y2="48" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        <rect x="166" y="26" width="72" height="44" rx="5" class="vf-node-solid" />
        <text x="202" y="52" text-anchor="middle" class="vf-title-inv">分块复用</text>
      </g>

      <!-- FFT 蝶形 -->
      <g v-else-if="variant === 'fft'">
        <circle cx="48" cy="30" r="6" class="vf-dot-on" />
        <circle cx="48" cy="66" r="6" class="vf-dot-on" />
        <line x1="54" y1="30" x2="124" y2="30" class="vf-edge-thin" />
        <line x1="54" y1="66" x2="124" y2="66" class="vf-edge-thin" />
        <line x1="54" y1="32" x2="124" y2="64" class="vf-edge" />
        <line x1="54" y1="64" x2="124" y2="32" class="vf-edge" />
        <circle cx="130" cy="30" r="6" class="vf-dot-on" />
        <circle cx="130" cy="66" r="6" class="vf-dot-on" />
        <line x1="140" y1="48" x2="162" y2="48" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        <rect x="166" y="26" width="74" height="44" rx="5" class="vf-node-solid" />
        <text x="203" y="52" text-anchor="middle" class="vf-title-inv">蝶形变换</text>
      </g>

      <!-- 图遍历 / B树 / 指针链 -->
      <g v-else-if="variant === 'graph' || variant === 'btree' || variant === 'ss_ptr_chase'">
        <rect x="24" y="34" width="46" height="28" rx="5" class="vf-node-solid" />
        <text x="47" y="52" text-anchor="middle" class="vf-title-inv">起点</text>
        <path d="M 70 48 H 92 V 26 H 112 M 92 48 V 70 H 112" fill="none" class="vf-edge" />
        <rect x="112" y="14" width="52" height="24" rx="5" class="vf-node-tint" />
        <text x="138" y="30" text-anchor="middle" class="vf-sub-accent">节点 A</text>
        <rect x="112" y="58" width="52" height="24" rx="5" class="vf-node-tint" />
        <text x="138" y="74" text-anchor="middle" class="vf-sub-accent">节点 B</text>
        <line x1="166" y1="26" x2="188" y2="44" class="vf-edge" />
        <line x1="166" y1="70" x2="188" y2="52" class="vf-edge" />
        <rect x="188" y="34" width="50" height="28" rx="5" class="vf-node" />
        <text x="213" y="52" text-anchor="middle" class="vf-title">跳转</text>
      </g>

      <!-- 跨页哈希 / TLB 跨页 -->
      <g v-else-if="variant === 'page_hash' || variant === 'tlb'">
        <g v-for="(p, idx) in ['页 1', '页 128', '页 512']" :key="p" :transform="`translate(${22 + idx * 76}, 30)`">
          <rect width="62" height="42" rx="5" :class="idx === 2 ? 'vf-node-solid' : 'vf-node-tint'" />
          <text x="31" y="25" text-anchor="middle" :class="idx === 2 ? 'vf-title-inv' : 'vf-title-accent'">{{ p }}</text>
        </g>
        <path d="M 53 30 V 17 H 127 V 28" fill="none" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        <path d="M 131 30 V 17 H 205 V 28" fill="none" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
      </g>

      <!-- 合成程序：DRAM 跨行乒乓冲突 -->
      <g v-else-if="variant === 'row_buffer'">
        <rect x="20" y="22" width="76" height="22" rx="4" class="vf-node-tint" />
        <text x="58" y="37" text-anchor="middle" class="vf-sub-accent">半区 A (Row 1)</text>
        <rect x="20" y="54" width="76" height="22" rx="4" class="vf-node-tint" />
        <text x="58" y="69" text-anchor="middle" class="vf-sub-accent">半区 B (Row 2)</text>
        <path d="M 98 33 H 136 M 98 65 H 136" fill="none" class="vf-edge" />
        <rect x="140" y="26" width="102" height="46" rx="5" class="vf-node-solid" />
        <text x="191" y="46" text-anchor="middle" class="vf-title-inv">DRAM 跨行乒乓</text>
        <text x="191" y="61" text-anchor="middle" class="vf-sub-inv">{{ worksetKb }} KiB</text>
      </g>

      <!-- 合成程序：共享缓存写入 / 强制刷回 / 原子锁一致性 -->
      <g v-else-if="variant === 'cache' || variant === 'asm_micro' || variant === 'bus_coherency'">
        <rect x="22" y="26" width="82" height="44" rx="5" class="vf-node-tint" />
        <text x="63" y="46" text-anchor="middle" class="vf-title-accent">
          {{ variant === 'bus_coherency' ? '原子读改写' : variant === 'asm_micro' ? 'dc civac' : '+64B 步进' }}
        </text>
        <text x="63" y="60" text-anchor="middle" class="vf-sub-muted">{{ worksetKb }} KiB</text>
        <line x1="108" y1="48" x2="142" y2="48" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        <rect x="146" y="26" width="96" height="44" rx="5" class="vf-node-solid" />
        <text x="194" y="46" text-anchor="middle" class="vf-title-inv">
          {{ variant === 'bus_coherency' ? '一致性仲裁' : variant === 'asm_micro' ? '缓存强制刷回' : '共享 LLC 扫描' }}
        </text>
        <text x="194" y="60" text-anchor="middle" class="vf-sub-inv">合成微基准</text>
      </g>

      <!-- 合成程序：占空比受控混合访存 -->
      <g v-else-if="variant === 'tim_duty_mixer'">
        <rect x="22" y="30" width="66" height="38" rx="5" class="vf-node-tint" />
        <text x="55" y="53" text-anchor="middle" class="vf-title-accent">访存突发</text>
        <line x1="90" y1="49" x2="108" y2="49" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        <rect x="111" y="30" width="54" height="38" rx="5" class="vf-node-dashed" />
        <text x="138" y="53" text-anchor="middle" class="vf-sub-muted">静默周期</text>
        <line x1="167" y1="49" x2="183" y2="49" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        <rect x="186" y="30" width="58" height="38" rx="5" class="vf-node-solid" />
        <text x="215" y="53" text-anchor="middle" class="vf-title-inv">占空比流</text>
      </g>

      <!-- 其余连续流 / 主存连续带宽 -->
      <g v-else>
        <rect x="24" y="26" width="84" height="44" rx="5" class="vf-node-tint" />
        <text x="66" y="52" text-anchor="middle" class="vf-title-accent">数据缓冲区</text>
        <line x1="112" y1="48" x2="148" y2="48" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        <rect x="152" y="26" width="84" height="44" rx="5" class="vf-node-solid" />
        <text x="194" y="52" text-anchor="middle" class="vf-title-inv">连续访存流</text>
      </g>
    </template>

    <!-- =====================================================================
         MODE 3.5: 实验台首屏三卡片实时动态示意图 (rig: live_cores / scheme_optional)
         ===================================================================== -->
    <template v-else-if="mode === 'rig'">
      <!-- 实时并发核状态图（0干扰单核基线 vs 多核并发施压） -->
      <g v-if="variant === 'live_cores'">
        <g v-if="activeSavedCoreCount === 0">
          <g v-for="idx in 3" :key="idx" :transform="`translate(${18 + (idx - 1) * 78}, 22)`">
            <rect width="68" height="34" rx="5" class="vf-node-dashed" />
            <text x="34" y="21" text-anchor="middle" class="vf-sub-muted">CPU {{ idx }} 静默</text>
          </g>
          <text x="130" y="77" text-anchor="middle" class="vf-caption">后台核全部静默 · 纯净测量单核无干扰基线</text>
        </g>
        <g v-else>
          <g
            v-for="(mc, idx) in savedCores.slice(0, 3)"
            :key="mc.cid"
            :transform="`translate(16, ${11 + idx * 26})`"
          >
            <rect width="88" height="21" rx="4" :class="mc.enabled ? 'vf-node-tint' : 'vf-node-dashed'" />
            <text x="44" y="14" text-anchor="middle" :class="mc.enabled ? 'vf-sub-accent' : 'vf-sub-muted'">
              C{{ mc.cid }} · {{ mc.enabled ? mc.short : '静默' }}
            </text>
            <line
              v-if="mc.enabled"
              x1="90"
              y1="10.5"
              x2="136"
              y2="37"
              class="vf-edge"
            />
          </g>
          <rect x="138" y="24" width="106" height="48" rx="5" class="vf-node-solid" />
          <text x="191" y="45" text-anchor="middle" class="vf-title-inv">{{ activeSavedCoreCount }} 核并发施压</text>
          <text x="191" y="60" text-anchor="middle" class="vf-sub-inv">共享存储争用</text>
        </g>
      </g>

      <!-- 可选方案模板未启用态示意图 -->
      <g v-else>
        <rect x="20" y="22" width="96" height="36" rx="5" class="vf-node-solid" />
        <text x="68" y="44" text-anchor="middle" class="vf-title-inv">当前：自由测试</text>
        <text x="130" y="44" text-anchor="middle" class="vf-sub-muted">或</text>
        <rect x="144" y="22" width="96" height="36" rx="5" class="vf-node-dashed" />
        <text x="192" y="44" text-anchor="middle" class="vf-sub-muted">套用方案模板</text>
        <text x="130" y="78" text-anchor="middle" class="vf-caption">不选方案可直接开测 · 也可选多步排查模板</text>
      </g>
    </template>

    <!-- =====================================================================
         MODE 4: Dashboard 首页四张简洁导览图
         ===================================================================== -->
    <template v-else>
      <g v-if="variant === 'schemes'">
        <rect x="18" y="28" width="60" height="40" rx="5" class="vf-node" />
        <text x="48" y="52" text-anchor="middle" class="vf-title">单核基线</text>
        <line x1="80" y1="48" x2="96" y2="48" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        <rect x="99" y="28" width="60" height="40" rx="5" class="vf-node-tint" />
        <text x="129" y="52" text-anchor="middle" class="vf-title-accent">并发施压</text>
        <line x1="161" y1="48" x2="177" y2="48" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        <rect x="180" y="28" width="58" height="40" rx="5" class="vf-node-solid" />
        <text x="209" y="52" text-anchor="middle" class="vf-title-inv">净延时</text>
      </g>

      <g v-else-if="variant === 'batch'">
        <g v-for="r in 2" :key="'r' + r">
          <g v-for="c in 3" :key="'c' + c" :transform="`translate(${30 + (c - 1) * 68}, ${20 + (r - 1) * 32})`">
            <rect width="58" height="24" rx="4" :class="r === 2 && c === 3 ? 'vf-node-solid' : 'vf-node-tint'" />
            <text x="29" y="16" text-anchor="middle" :class="r === 2 && c === 3 ? 'vf-sub-inv' : 'vf-sub-accent'">
              {{ r === 2 && c === 3 ? '对比完成' : `组合 ${(r - 1) * 3 + c}` }}
            </text>
          </g>
        </g>
      </g>

      <g v-else-if="variant === 'autotune'">
        <line x1="34" y1="76" x2="222" y2="76" class="vf-edge-thin" />
        <path d="M 42 66 H 84 V 52 H 128 V 36 H 176 V 24 H 206" fill="none" class="vf-edge" />
        <circle cx="84" cy="52" r="3.5" class="vf-dot-on" />
        <circle cx="128" cy="36" r="3.5" class="vf-dot-on" />
        <circle cx="206" cy="24" r="5" class="vf-dot-on" />
      </g>

      <g v-else-if="variant === 'pmu'">
        <!-- 4 核 -> 共享 LLC / 总线 PMU 硬件计数器仪表条 -->
        <g v-for="c in 4" :key="'pc' + c" :transform="`translate(${22 + (c - 1) * 34}, 15)`">
          <rect width="28" height="18" rx="3" :class="c === 1 ? 'vf-node-solid' : 'vf-node-tint'" />
          <text x="14" y="12.5" text-anchor="middle" :class="c === 1 ? 'vf-sub-inv' : 'vf-sub-accent'">C{{ c - 1 }}</text>
          <line x1="14" y1="18" x2="14" y2="30" class="vf-edge-thin" />
        </g>
        <rect x="22" y="30" width="130" height="20" rx="4" class="vf-node" />
        <text x="87" y="43.5" text-anchor="middle" class="vf-sub-accent">LLC / BUS / dTLB</text>
        <rect x="22" y="57" width="130" height="21" rx="4" class="vf-node-tint" />
        <text x="32" y="71" class="vf-sub-muted">PMU Miss</text>
        <rect x="82" y="64" width="60" height="7" rx="3.5" class="vf-dot-off" />
        <rect x="82" y="64" width="46" height="7" rx="3.5" class="vf-dot-inv" />
        <rect x="164" y="22" width="70" height="54" rx="5" class="vf-node-solid" />
        <text x="199" y="44" text-anchor="middle" class="vf-title-inv">PMU 计数</text>
        <text x="199" y="60" text-anchor="middle" class="vf-sub-inv">瓶颈归因</text>
      </g>

      <g v-else-if="variant === 'multiboard'">
        <!-- 三板流水线 S1 -> S2 -> S3 -> E2E 时限 -->
        <rect x="16" y="28" width="58" height="40" rx="5" class="vf-node" />
        <text x="45" y="46" text-anchor="middle" class="vf-title">节点 S1</text>
        <text x="45" y="60" text-anchor="middle" class="vf-sub-muted">感知滤波</text>
        <line x1="76" y1="48" x2="94" y2="48" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        <rect x="97" y="28" width="62" height="40" rx="5" class="vf-node-tint" />
        <text x="128" y="46" text-anchor="middle" class="vf-title-accent">节点 S2</text>
        <text x="128" y="60" text-anchor="middle" class="vf-sub-muted">配准定位</text>
        <line x1="161" y1="48" x2="179" y2="48" class="vf-edge" :marker-end="`url(#${uid}-arr)`" />
        <rect x="182" y="28" width="58" height="40" rx="5" class="vf-node-solid" />
        <text x="211" y="46" text-anchor="middle" class="vf-title-inv">节点 S3</text>
        <text x="211" y="60" text-anchor="middle" class="vf-sub-inv">规划控制</text>
      </g>

      <g v-else>
        <line x1="28" y1="76" x2="228" y2="76" class="vf-edge-thin" />
        <path d="M 42 76 Q 58 26, 74 76" class="vf-curve-tint" />
        <path d="M 112 76 Q 146 22, 188 76" class="vf-curve-solid" />
        <line x1="196" y1="20" x2="196" y2="76" class="vf-rule-dash" />
        <text x="196" y="16" text-anchor="middle" class="vf-loop-lbl">WCET</text>
      </g>
    </template>
  </svg>
</template>

<style scoped>
.visio-flow-svg {
  width: 100%;
  height: auto;
  display: block;
  user-select: none;
}

/* 轻盈克制的五阶配色映射：无深色沉重实心砖块，纯白节点 + 柔和浅底目标节点 */
.vf-canvas {
  fill: var(--rvs-bg-sub);
  fill-opacity: 0.55;
  stroke: var(--rvs-border);
  stroke-width: 1;
}

.vf-node {
  fill: var(--rvs-bg-panel);
  stroke: var(--rvs-border-strong);
  stroke-width: 1.25;
}
.vf-node-dashed {
  fill: var(--rvs-bg-panel);
  stroke: var(--rvs-border-strong);
  stroke-width: 1.2;
  stroke-dasharray: 4 3;
}
.vf-node-tint {
  fill: var(--rvs-bg-panel);
  stroke: var(--rvs-ramp-light, var(--rvs-accent-border));
  stroke-width: 1.35;
}
.vf-node-solid {
  fill: var(--rvs-ramp-lighter, var(--rvs-accent-soft));
  stroke: var(--rvs-ramp-dark, var(--rvs-accent-bright));
  stroke-width: 1.5;
}

.vf-edge {
  stroke: var(--rvs-ramp-base, var(--rvs-accent-mid));
  stroke-width: 1.65;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.vf-edge-thin {
  stroke: var(--rvs-border-strong);
  stroke-width: 1.25;
}
.vf-rule-dash {
  stroke: var(--rvs-ramp-base, var(--rvs-accent-mid));
  stroke-width: 1.3;
  stroke-dasharray: 3 2.5;
}
.vf-bracket {
  stroke: var(--rvs-border-strong);
  stroke-width: 1.2;
}
.vf-arrow-fill {
  fill: var(--rvs-ramp-base, var(--rvs-accent-mid));
}

.vf-dot-on {
  fill: var(--rvs-ramp-base, var(--rvs-accent-mid));
}
.vf-dot-off {
  fill: var(--rvs-border-strong);
  opacity: 0.48;
}
.vf-dot-inv {
  fill: var(--rvs-ramp-dark, var(--rvs-accent));
}
.vf-track-inv {
  fill: var(--rvs-ramp-light, var(--rvs-accent-border));
  opacity: 0.55;
}

.vf-curve-tint {
  fill: var(--rvs-bg-panel);
  stroke: var(--rvs-border-strong);
  stroke-width: 1.6;
}
.vf-curve-solid {
  fill: var(--rvs-ramp-lighter, var(--rvs-accent-soft));
  stroke: var(--rvs-ramp-dark, var(--rvs-accent));
  stroke-width: 1.85;
}

/* 大字号清爽排版（目标节点采用深主色高对比字，彻底告别沉重黑绿/深蓝实心块） */
.vf-title {
  fill: var(--rvs-text-main);
  font-size: 10.5px;
  font-weight: 700;
  font-family: -apple-system, 'Segoe UI', 'Microsoft YaHei', sans-serif;
}
.vf-title-accent {
  fill: var(--rvs-text-main);
  font-size: 10.5px;
  font-weight: 700;
  font-family: -apple-system, 'Segoe UI', 'Microsoft YaHei', sans-serif;
}
.vf-title-inv {
  fill: var(--rvs-ramp-darker, var(--rvs-accent));
  font-size: 10.5px;
  font-weight: 800;
  font-family: -apple-system, 'Segoe UI', 'Microsoft YaHei', sans-serif;
}
.vf-sub-accent {
  fill: var(--rvs-text-main);
  font-size: 9.4px;
  font-weight: 600;
  font-family: -apple-system, 'Segoe UI', 'Microsoft YaHei', sans-serif;
}
.vf-sub-muted {
  fill: var(--rvs-text-muted);
  font-size: 8.8px;
  font-weight: 500;
  font-family: -apple-system, 'Segoe UI', 'Microsoft YaHei', sans-serif;
}
.vf-sub-inv {
  fill: var(--rvs-ramp-dark, var(--rvs-accent));
  font-size: 8.8px;
  font-weight: 700;
  font-family: -apple-system, 'Segoe UI', 'Microsoft YaHei', sans-serif;
}
.vf-loop-lbl {
  fill: var(--rvs-ramp-darker, var(--rvs-accent));
  font-size: 8.8px;
  font-weight: 700;
  font-family: -apple-system, 'Segoe UI', 'Microsoft YaHei', sans-serif;
}
.vf-caption {
  fill: var(--rvs-text-muted);
  font-size: 8.8px;
  font-weight: 500;
  font-family: -apple-system, 'Segoe UI', 'Microsoft YaHei', sans-serif;
}
</style>
