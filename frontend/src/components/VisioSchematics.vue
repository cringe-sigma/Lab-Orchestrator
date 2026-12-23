<script setup lang="ts">
import { computed } from 'vue'

export interface SavedCoreVisualItem {
  cid: number
  enabled: boolean
  short: string
  target: 'llc' | 'bus' | 'dram' | 'tlb' | string
}

const props = withDefaults(
  defineProps<{
    mode: 'scheme' | 'saved' | 'program' | 'probe' | 'dashboard'
    variant: string
    llcKb?: number
    worksetKb?: number
    savedCores?: SavedCoreVisualItem[]
    savedLabel?: string
    savedMeta?: string
  }>(),
  {
    llcKb: 1024,
    worksetKb: 1024,
    savedCores: () => [],
    savedLabel: '',
    savedMeta: '',
  },
)

// 生成实例级唯一 SVG defs ID，避免多卡片同屏时 marker / pattern 冲突
const uid = `vs_${Math.random().toString(36).slice(2, 9)}`

const viewBoxStr = computed(() => {
  if (props.mode === 'program' || props.mode === 'probe') return '0 0 264 112'
  if (props.mode === 'dashboard') return '0 0 256 108'
  return '0 0 280 136'
})

const sheetSize = computed(() => {
  if (props.mode === 'program' || props.mode === 'probe') return { w: 264, h: 112 }
  if (props.mode === 'dashboard') return { w: 256, h: 108 }
  return { w: 280, h: 136 }
})

const savedActiveTargets = computed(() => {
  const s = new Set<string>()
  for (const c of props.savedCores) {
    if (c.enabled) s.add(c.target)
  }
  return s
})

function savedCoreTargetY(target: string): number {
  if (target === 'llc') return 28
  if (target === 'bus') return 56
  if (target === 'dram') return 84
  return 112
}
</script>

<template>
  <svg :viewBox="viewBoxStr" class="visio-svg" role="img" aria-hidden="true">
    <defs>
      <!-- Visio 工程制图微细方格底纹（自动跟随网页 --rvs-border 配色） -->
      <pattern :id="`${uid}-grid`" width="10" height="10" patternUnits="userSpaceOnUse">
        <path d="M 10 0 L 0 0 0 10" fill="none" class="vs-grid-stroke" stroke-width="0.45" />
      </pattern>

      <!-- Visio 总线斜纹填充 -->
      <pattern :id="`${uid}-hatch`" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <line x1="0" y1="0" x2="0" y2="5" class="vs-hatch-stroke" stroke-width="1" />
      </pattern>

      <!-- 标准 Visio 锐角实心工程箭头（主色 / 亮辅色 / 争用高亮 / 中性） -->
      <marker :id="`${uid}-arr-p`" viewBox="0 0 8 6" refX="7.2" refY="3" markerWidth="5.6" markerHeight="4.4" orient="auto-start-reverse">
        <path d="M 0 0.4 L 7.6 3 L 0 5.6 z" class="vs-fill-accent" />
      </marker>
      <marker :id="`${uid}-arr-b`" viewBox="0 0 8 6" refX="7.2" refY="3" markerWidth="5.6" markerHeight="4.4" orient="auto-start-reverse">
        <path d="M 0 0.4 L 7.6 3 L 0 5.6 z" class="vs-fill-bright" />
      </marker>
      <marker :id="`${uid}-arr-c`" viewBox="0 0 8 6" refX="7.2" refY="3" markerWidth="5.6" markerHeight="4.4" orient="auto-start-reverse">
        <path d="M 0 0.4 L 7.6 3 L 0 5.6 z" class="vs-fill-cont" />
      </marker>
      <marker :id="`${uid}-arr-m`" viewBox="0 0 8 6" refX="7.2" refY="3" markerWidth="5.2" markerHeight="4.0" orient="auto-start-reverse">
        <path d="M 0 0.5 L 7.4 3 L 0 5.5 z" class="vs-fill-muted" />
      </marker>
    </defs>

    <!-- Visio 标准图纸画框与坐标网格层 -->
    <rect x="0.75" y="0.75" :width="sheetSize.w - 1.5" :height="sheetSize.h - 1.5" rx="3" class="vs-sheet-bg" />
    <rect x="1.5" y="1.5" :width="sheetSize.w - 3" :height="sheetSize.h - 3" rx="2.5" :fill="`url(#${uid}-grid)`" />
    <rect x="0.75" y="0.75" :width="sheetSize.w - 1.5" :height="sheetSize.h - 1.5" rx="3" fill="none" class="vs-sheet-frame" />

    <!-- =========================================================================
         MODE 1: 7 类核心多核干扰方案 Visio 微架构框图 (280 x 136)
         ========================================================================= -->
    <template v-if="mode === 'scheme'">
      <!-- 1. 多通道异构混合干扰：左4核分栏模块 -> 中央正交交叉互连矩阵 -> 右3层共享存储模块 -->
      <g v-if="variant === 'hetero_triad'">
        <!-- 左侧 4 颗物理核心 Visio 双栏框 -->
        <g transform="translate(9, 10)">
          <rect width="74" height="25" rx="2" class="vs-box-primary" />
          <rect width="74" height="12" rx="1.5" class="vs-hdr-primary" />
          <text x="37" y="9" text-anchor="middle" class="vs-txt-inv">★CPU 0 [被测]</text>
          <text x="37" y="21.5" text-anchor="middle" class="vs-txt-mono">L1D → 共享通路</text>
          <rect x="72.5" y="10.5" width="3" height="4" class="vs-port-primary" />
        </g>

        <g transform="translate(9, 40)">
          <rect width="74" height="25" rx="2" class="vs-box-active" />
          <rect width="74" height="11.5" rx="1.5" class="vs-hdr-soft" />
          <line x1="0" y1="11.5" x2="74" y2="11.5" class="vs-line-bright" />
          <text x="37" y="8.8" text-anchor="middle" class="vs-txt-accent">CPU 1 [干扰]</text>
          <text x="37" y="21" text-anchor="middle" class="vs-txt-mono">缓存写 {{ llcKb }}K</text>
          <rect x="72.5" y="10.5" width="3" height="4" class="vs-port-bright" />
        </g>

        <g transform="translate(9, 70)">
          <rect width="74" height="25" rx="2" class="vs-box-active" />
          <rect width="74" height="11.5" rx="1.5" class="vs-hdr-soft" />
          <line x1="0" y1="11.5" x2="74" y2="11.5" class="vs-line-bright" />
          <text x="37" y="8.8" text-anchor="middle" class="vs-txt-accent">CPU 2 [干扰]</text>
          <text x="37" y="21" text-anchor="middle" class="vs-txt-mono">跨行 +8KiB</text>
          <rect x="72.5" y="10.5" width="3" height="4" class="vs-port-bright" />
        </g>

        <g transform="translate(9, 100)">
          <rect width="74" height="25" rx="2" class="vs-box-active" />
          <rect width="74" height="11.5" rx="1.5" class="vs-hdr-soft" />
          <line x1="0" y1="11.5" x2="74" y2="11.5" class="vs-line-bright" />
          <text x="37" y="8.8" text-anchor="middle" class="vs-txt-accent">CPU 3 [干扰]</text>
          <text x="37" y="21" text-anchor="middle" class="vs-txt-mono">跨页 +4KiB</text>
          <rect x="72.5" y="10.5" width="3" height="4" class="vs-port-bright" />
        </g>

        <!-- 中央 Visio 双线交叉互连背板总线 (Crossbar Spine) -->
        <rect x="105" y="11" width="15" height="113" rx="1.5" :fill="`url(#${uid}-hatch)`" class="vs-bus-bar" />
        <text x="112.5" y="68" text-anchor="middle" transform="rotate(-90 112.5 68)" class="vs-bus-lbl">AXI 互连矩阵</text>

        <!-- 正交直角接入线 + 焊点圆点 -->
        <path d="M 85 22.5 H 105" class="vs-wire-primary" />
        <circle cx="105" cy="22.5" r="2" class="vs-fill-accent" />
        <path d="M 85 52.5 H 105" class="vs-wire-bright" />
        <circle cx="105" cy="52.5" r="2" class="vs-fill-bright" />
        <path d="M 85 82.5 H 105" class="vs-wire-bright" />
        <circle cx="105" cy="82.5" r="2" class="vs-fill-bright" />
        <path d="M 85 112.5 H 105" class="vs-wire-bright" />
        <circle cx="105" cy="112.5" r="2" class="vs-fill-bright" />

        <!-- 正交分流输出至三大共享硬件模块 -->
        <path d="M 120 23 H 145" class="vs-wire-primary" :marker-end="`url(#${uid}-arr-p)`" />
        <path d="M 120 31 H 133 V 27 H 145" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />
        <path d="M 120 68 H 145" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />
        <path d="M 120 109 H 145" class="vs-wire-bright" :marker-end="`url(#${uid}-arr-b)`" />

        <!-- 右侧三大共享存储层次 Visio 组件 -->
        <g transform="translate(147, 10)">
          <rect width="123" height="33" rx="2" class="vs-box-active" />
          <rect width="123" height="12.5" rx="1.5" class="vs-hdr-soft" />
          <line x1="0" y1="12.5" x2="123" y2="12.5" class="vs-line-bright" />
          <text x="61.5" y="9.4" text-anchor="middle" class="vs-txt-accent">共享缓存 LLC ({{ llcKb }}K)</text>
          <g transform="translate(8, 16)">
            <rect v-for="w in 6" :key="w" :x="(w - 1) * 18" y="0" width="15" height="12" rx="1" :class="w <= 2 ? 'vs-cell-primary' : w <= 5 ? 'vs-cell-cont' : 'vs-cell-sub'" />
          </g>
        </g>

        <g transform="translate(147, 51)">
          <rect width="123" height="33" rx="2" class="vs-box-cont" />
          <rect width="123" height="12.5" rx="1.5" class="vs-hdr-cont" />
          <line x1="0" y1="12.5" x2="123" y2="12.5" class="vs-line-cont" />
          <text x="61.5" y="9.4" text-anchor="middle" class="vs-txt-cont">DRAM 存储体行缓冲</text>
          <rect x="8" y="16.5" width="46" height="12" rx="1" class="vs-cell-sub" />
          <text x="31" y="25" text-anchor="middle" class="vs-txt-mono-xs">Row A</text>
          <text x="61.5" y="25.5" text-anchor="middle" class="vs-txt-cont-b">⇄</text>
          <rect x="69" y="16.5" width="46" height="12" rx="1" class="vs-cell-cont" />
          <text x="92" y="25" text-anchor="middle" class="vs-txt-mono-xs">Row B</text>
        </g>

        <g transform="translate(147, 92)">
          <rect width="123" height="33" rx="2" class="vs-box-active" />
          <rect width="123" height="12.5" rx="1.5" class="vs-hdr-soft" />
          <line x1="0" y1="12.5" x2="123" y2="12.5" class="vs-line-bright" />
          <text x="61.5" y="9.4" text-anchor="middle" class="vs-txt-accent">MMU / dTLB 页表遍历</text>
          <rect x="8" y="16.5" width="44" height="12" rx="1" class="vs-cell-sub" />
          <text x="30" y="25" text-anchor="middle" class="vs-txt-mono-xs">dTLB</text>
          <path d="M 54 22.5 H 67" class="vs-wire-bright" :marker-end="`url(#${uid}-arr-b)`" />
          <rect x="69" y="16.5" width="46" height="12" rx="1" class="vs-cell-mid" />
          <text x="92" y="25" text-anchor="middle" class="vs-txt-mono-xs">PTW 4级</text>
        </g>
      </g>

      <!-- 2. 单核共享缓存写入：独核通道隔离 + 16-Way Set-Associative Cache 组相联阵列图 -->
      <g v-else-if="variant === 'single_llc'">
        <g transform="translate(9, 12)">
          <rect width="74" height="28" rx="2" class="vs-box-primary" />
          <rect width="74" height="12.5" rx="1.5" class="vs-hdr-primary" />
          <text x="37" y="9.4" text-anchor="middle" class="vs-txt-inv">★CPU 0 [被测]</text>
          <text x="37" y="23" text-anchor="middle" class="vs-txt-mono">窗口复用访存</text>
          <rect x="72.5" y="12" width="3" height="4" class="vs-port-primary" />
        </g>

        <g transform="translate(9, 48)">
          <rect width="74" height="28" rx="2" class="vs-box-active" />
          <rect width="74" height="12.5" rx="1.5" class="vs-hdr-soft" />
          <line x1="0" y1="12.5" x2="74" y2="12.5" class="vs-line-bright" />
          <text x="37" y="9.4" text-anchor="middle" class="vs-txt-accent">CPU 1 [连续写]</text>
          <text x="37" y="23" text-anchor="middle" class="vs-txt-mono">+64B · {{ llcKb }}K</text>
          <rect x="72.5" y="12" width="3" height="4" class="vs-port-bright" />
        </g>

        <!-- 静默核 + Visio 断开隔离刀闸符号 -->
        <g transform="translate(9, 86)">
          <rect width="74" height="36" rx="2" class="vs-box-idle" />
          <text x="37" y="16" text-anchor="middle" class="vs-txt-muted">CPU 2 / CPU 3</text>
          <text x="37" y="28.5" text-anchor="middle" class="vs-txt-mono-muted">IDLE · 静默隔离</text>
        </g>
        <line x1="83" y1="104" x2="94" y2="104" class="vs-wire-idle" />
        <circle cx="95.5" cy="104" r="1.6" fill="none" class="vs-stroke-muted" />
        <line x1="97" y1="103" x2="106" y2="97" class="vs-stroke-muted" stroke-width="1.1" />
        <circle cx="108" cy="104" r="1.6" fill="none" class="vs-stroke-muted" />

        <!-- 正交直角总线汇入 LLC -->
        <path d="M 85 26 H 104 V 38 H 124" class="vs-wire-primary" :marker-end="`url(#${uid}-arr-p)`" />
        <path d="M 85 62 H 124" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />

        <!-- 右侧 Visio 组相联缓存阵列框图 -->
        <g transform="translate(126, 10)">
          <rect width="144" height="115" rx="2" class="vs-box-active" />
          <rect width="144" height="14" rx="1.5" class="vs-hdr-soft" />
          <line x1="0" y1="14" x2="144" y2="14" class="vs-line-bright" />
          <text x="72" y="10.4" text-anchor="middle" class="vs-txt-accent">16-Way 共享 LLC ({{ llcKb }}KiB)</text>

          <!-- 列头 -->
          <text x="20" y="25" text-anchor="middle" class="vs-txt-mono-xs">Set</text>
          <text x="52" y="25" text-anchor="middle" class="vs-txt-mono-xs">W0</text>
          <text x="79" y="25" text-anchor="middle" class="vs-txt-mono-xs">W1</text>
          <text x="106" y="25" text-anchor="middle" class="vs-txt-mono-xs">W2</text>
          <text x="130" y="25" text-anchor="middle" class="vs-txt-mono-xs">W3</text>

          <g v-for="(sLbl, r) in ['S0', 'S1', 'S2']" :key="sLbl" :transform="`translate(8, ${29 + r * 19})`">
            <rect x="0" y="0" width="24" height="15" rx="1" class="vs-cell-sub" />
            <text x="12" y="10.5" text-anchor="middle" class="vs-txt-mono-xs">{{ sLbl }}</text>
            <rect x="29" y="0" width="24" height="15" rx="1" :class="r === 1 ? 'vs-cell-cont' : 'vs-cell-primary'" />
            <text x="41" y="10.5" text-anchor="middle" class="vs-txt-mono-xs">{{ r === 1 ? 'D·C1' : 'C0' }}</text>
            <rect x="56" y="0" width="24" height="15" rx="1" class="vs-cell-cont" />
            <text x="68" y="10.5" text-anchor="middle" class="vs-txt-mono-xs">D·C1</text>
            <rect x="83" y="0" width="24" height="15" rx="1" :class="r === 0 ? 'vs-cell-cont' : 'vs-cell-mid'" />
            <text x="95" y="10.5" text-anchor="middle" class="vs-txt-mono-xs">{{ r === 0 ? 'D·C1' : 'C1' }}</text>
            <rect x="110" y="0" width="20" height="15" rx="1" class="vs-cell-primary" />
            <text x="120" y="10.5" text-anchor="middle" class="vs-txt-mono-xs">C0</text>
          </g>

          <!-- 底部脏行写回队列标注 -->
          <line x1="8" y1="90" x2="136" y2="90" class="vs-line-subtle" />
          <rect x="8" y="95" width="128" height="14" rx="1.5" class="vs-cell-cont" />
          <text x="72" y="105" text-anchor="middle" class="vs-txt-cont">脏缓存行驱逐替换 → 写回队列</text>
        </g>
      </g>

      <!-- 3. DRAM 跨行访问冲突：同存储体 Row Decoder + Row A / Row B + Sense Amp 行缓冲器乒乓冲突图 -->
      <g v-else-if="variant === 'dram_row_storm'">
        <g transform="translate(9, 11)">
          <rect width="72" height="26" rx="2" class="vs-box-primary" />
          <rect width="72" height="12" rx="1.5" class="vs-hdr-primary" />
          <text x="36" y="9" text-anchor="middle" class="vs-txt-inv">★CPU 0 [被测]</text>
          <text x="36" y="21.5" text-anchor="middle" class="vs-txt-mono">主存读请求</text>
        </g>

        <g transform="translate(9, 43)">
          <rect width="72" height="82" rx="2" class="vs-box-active" />
          <rect width="72" height="13" rx="1.5" class="vs-hdr-soft" />
          <line x1="0" y1="13" x2="72" y2="13" class="vs-line-bright" />
          <text x="36" y="9.6" text-anchor="middle" class="vs-txt-accent">CPU 1 ~ CPU 3</text>
          <rect x="6" y="18" width="60" height="16" rx="1.5" class="vs-cell-mid" />
          <text x="36" y="29" text-anchor="middle" class="vs-txt-mono-xs">C1: +8KiB 跨行</text>
          <rect x="6" y="38" width="60" height="16" rx="1.5" class="vs-cell-mid" />
          <text x="36" y="49" text-anchor="middle" class="vs-txt-mono-xs">C2: +8KiB 跨行</text>
          <rect x="6" y="58" width="60" height="16" rx="1.5" class="vs-cell-mid" />
          <text x="36" y="69" text-anchor="middle" class="vs-txt-mono-xs">C3: +8KiB 跨行</text>
        </g>

        <!-- 正交汇流进入内存控制器与同 Bank -->
        <path d="M 81 24 H 98 V 42 H 116" class="vs-wire-primary" :marker-end="`url(#${uid}-arr-p)`" />
        <path d="M 81 84 H 98 V 74 H 116" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />
        <circle cx="98" cy="58" r="2.2" class="vs-fill-cont" />

        <!-- 右侧 DRAM Bank 0 微架构剖面图 -->
        <g transform="translate(118, 10)">
          <rect width="152" height="115" rx="2" class="vs-box-active" />
          <rect width="152" height="14" rx="1.5" class="vs-hdr-soft" />
          <line x1="0" y1="14" x2="152" y2="14" class="vs-line-bright" />
          <text x="76" y="10.4" text-anchor="middle" class="vs-txt-accent">DRAM Bank 0 · 存储体剖面</text>

          <!-- 左侧行译码器竖条 -->
          <rect x="7" y="20" width="18" height="88" rx="1.5" class="vs-cell-sub" />
          <text x="16" y="64" text-anchor="middle" transform="rotate(-90 16 64)" class="vs-txt-mono-xs">Row Decoder</text>

          <!-- 物理行 Row A 与 Row B -->
          <rect x="31" y="19" width="113" height="18" rx="1.5" class="vs-cell-mid" />
          <text x="87.5" y="31" text-anchor="middle" class="vs-txt-main-sm">物理行 Row A (0x0000)</text>

          <rect x="31" y="42" width="113" height="18" rx="1.5" class="vs-cell-cont" />
          <text x="87.5" y="54" text-anchor="middle" class="vs-txt-cont">物理行 Row B (0x2000)</text>

          <!-- 双向预充电/激活冲突正交箭头（位于开放区间，零遮挡文字） -->
          <path d="M 46 61 V 84" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />
          <path d="M 129 86 V 62" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />
          <text x="87.5" y="76" text-anchor="middle" class="vs-txt-cont-b">ACT / PRE 冲突</text>

          <!-- 底部 Sense Amp 行缓冲器 -->
          <rect x="31" y="87" width="113" height="21" rx="1.5" class="vs-box-primary" />
          <text x="87.5" y="100.5" text-anchor="middle" class="vs-txt-accent">Sense Amp 行缓冲器</text>
        </g>
      </g>

      <!-- 4. TLB 跨页表访问干扰：VA 虚址寄存器位域 -> dTLB Miss -> 4级硬件页表遍历器 (PTW) 阶梯图 -->
      <g v-else-if="variant === 'tlb_page_walk'">
        <!-- 左上：虚拟地址位域拆分框 (Visio Register Diagram) -->
        <g transform="translate(10, 11)">
          <rect width="116" height="28" rx="2" class="vs-box-primary" />
          <rect width="116" height="11.5" rx="1.5" class="vs-hdr-primary" />
          <text x="58" y="8.6" text-anchor="middle" class="vs-txt-inv">虚拟地址 VA (+4096B 步长)</text>
          <line x1="76" y1="11.5" x2="76" y2="28" class="vs-line-bright" />
          <text x="38" y="22.8" text-anchor="middle" class="vs-txt-mono">VPN 页号跳变</text>
          <text x="96" y="22.8" text-anchor="middle" class="vs-txt-mono-muted">12b 偏移</text>
        </g>

        <!-- 垂直正交查表线 -> dTLB -->
        <path d="M 48 39 V 53" class="vs-wire-primary" :marker-end="`url(#${uid}-arr-p)`" />

        <!-- 左下：L1/L2 dTLB 页表缓存表 -->
        <g transform="translate(10, 55)">
          <rect width="116" height="69" rx="2" class="vs-box-cont" />
          <rect width="116" height="13" rx="1.5" class="vs-hdr-cont" />
          <line x1="0" y1="13" x2="116" y2="13" class="vs-line-cont" />
          <text x="58" y="9.6" text-anchor="middle" class="vs-txt-cont">L1/L2 dTLB (512+页溢出)</text>

          <g v-for="(pg, i) in ['VPN #000', 'VPN #128', 'VPN #256']" :key="pg" :transform="`translate(7, ${17 + i * 15})`">
            <rect width="68" height="12" rx="1" class="vs-cell-sub" />
            <text x="34" y="9" text-anchor="middle" class="vs-txt-mono-xs">{{ pg }}</text>
            <rect x="72" y="0" width="30" height="12" rx="1" class="vs-cell-cont" />
            <text x="87" y="9" text-anchor="middle" class="vs-txt-cont-xs">MISS</text>
          </g>
        </g>

        <!-- 正交直角跳转至右侧 MMU 多级页表遍历阶梯 -->
        <path d="M 126 89 H 142 V 27 H 154" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />

        <!-- 右侧：MMU 硬件页表遍历器 (Page-Table Walker) 四级正交阶梯 -->
        <g transform="translate(156, 11)">
          <rect width="114" height="113" rx="2" class="vs-box-active" />
          <rect width="114" height="13.5" rx="1.5" class="vs-hdr-soft" />
          <line x1="0" y1="13.5" x2="114" y2="13.5" class="vs-line-bright" />
          <text x="57" y="10" text-anchor="middle" class="vs-txt-accent">MMU 硬件页表遍历器</text>

          <rect x="10" y="19" width="72" height="16" rx="1.5" class="vs-cell-mid" />
          <text x="46" y="30" text-anchor="middle" class="vs-txt-mono-xs">L1 PGD 页目录</text>
          <path d="M 82 27 H 96 V 47 H 88" class="vs-wire-bright" :marker-end="`url(#${uid}-arr-b)`" />

          <rect x="14" y="40" width="72" height="16" rx="1.5" class="vs-cell-mid" />
          <text x="50" y="51" text-anchor="middle" class="vs-txt-mono-xs">L2 PMD 中间表</text>
          <path d="M 86 48 H 100 V 68 H 92" class="vs-wire-bright" :marker-end="`url(#${uid}-arr-b)`" />

          <rect x="18" y="61" width="72" height="16" rx="1.5" class="vs-cell-mid" />
          <text x="54" y="72" text-anchor="middle" class="vs-txt-mono-xs">L3 PTE 页表项</text>
          <path d="M 54 77 V 88" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />

          <rect x="10" y="90" width="94" height="17" rx="1.5" class="vs-cell-cont" />
          <text x="57" y="101.5" text-anchor="middle" class="vs-txt-cont">4× 主存查表访存争用</text>
        </g>
      </g>

      <!-- 5. 75% 占空比与原子锁干扰：上半 Visio 数字逻辑时序标尺 + 下半 MOESI 一致性监听总线 -->
      <g v-else-if="variant === 'duty_coherency'">
        <!-- 上半：精密数字 PWM 占空比波形仪 -->
        <g transform="translate(10, 9)">
          <rect width="260" height="52" rx="2" class="vs-box-active" />
          <rect width="260" height="13" rx="1.5" class="vs-hdr-soft" />
          <line x1="0" y1="13" x2="260" y2="13" class="vs-line-bright" />
          <text x="10" y="9.8" class="vs-txt-accent">CPU 1 访存脉冲时序</text>
          <text x="250" y="9.8" text-anchor="end" class="vs-txt-mono-xs">Duty = 75% (T_on : T_idle = 3:1)</text>

          <!-- 周期标尺刻度虚线 -->
          <line v-for="t in [16, 70, 88, 142, 160, 214, 232]" :key="t" :x1="t" y1="16" :x2="t" y2="48" class="vs-line-subtle" stroke-dasharray="2 2" />

          <!-- 高电平脉冲阴影填充 -->
          <rect x="16" y="24" width="54" height="21" class="vs-pulse-fill" />
          <rect x="88" y="24" width="54" height="21" class="vs-pulse-fill" />
          <rect x="160" y="24" width="54" height="21" class="vs-pulse-fill" />

          <!-- 方波轨迹 -->
          <path
            d="M 12 45 H 16 V 24 H 70 V 45 H 88 V 24 H 142 V 45 H 160 V 24 H 214 V 45 H 246"
            fill="none"
            class="vs-wire-primary-thick"
          />
          <text x="43" y="37.5" text-anchor="middle" class="vs-txt-mono-xs">75% 突发</text>
          <text x="79" y="42" text-anchor="middle" class="vs-txt-mono-muted">静</text>
          <text x="115" y="37.5" text-anchor="middle" class="vs-txt-mono-xs">75% 突发</text>
          <text x="187" y="37.5" text-anchor="middle" class="vs-txt-mono-xs">75% 突发</text>
        </g>

        <!-- 中央水平 MOESI 一致性监听双线总线 -->
        <rect x="10" y="66" width="260" height="12.5" rx="1.5" class="vs-hdr-soft" />
        <rect x="10" y="66" width="260" height="12.5" rx="1.5" fill="none" class="vs-bus-bar" />
        <text x="140" y="75" text-anchor="middle" class="vs-bus-lbl-h">MOESI 缓存一致性监听互连总线 (Snoop Broadcast)</text>

        <!-- 下方三块正交挂接节点 -->
        <path d="M 48 78.5 V 89" class="vs-wire-primary" :marker-end="`url(#${uid}-arr-p)`" />
        <g transform="translate(10, 90)">
          <rect width="76" height="35" rx="2" class="vs-box-primary" />
          <rect width="76" height="12.5" rx="1.5" class="vs-hdr-primary" />
          <text x="38" y="9.2" text-anchor="middle" class="vs-txt-inv">★CPU 0 [被测]</text>
          <text x="38" y="27" text-anchor="middle" class="vs-txt-mono-xs">一致性监听延迟</text>
        </g>

        <path d="M 140 89 V 78" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />
        <g transform="translate(97, 90)">
          <rect width="86" height="35" rx="2" class="vs-box-cont" />
          <rect width="86" height="12.5" rx="1.5" class="vs-hdr-cont" />
          <line x1="0" y1="12.5" x2="86" y2="12.5" class="vs-line-cont" />
          <text x="43" y="9.2" text-anchor="middle" class="vs-txt-cont">CPU 2 [原子锁]</text>
          <text x="43" y="27" text-anchor="middle" class="vs-txt-mono-xs">CAS 失效广播 M→I</text>
        </g>

        <g transform="translate(194, 90)">
          <rect width="76" height="35" rx="2" class="vs-box-idle" />
          <text x="38" y="16" text-anchor="middle" class="vs-txt-muted">CPU 3 [静默]</text>
          <text x="38" y="27.5" text-anchor="middle" class="vs-txt-mono-muted">留白防总线死锁</text>
        </g>
      </g>

      <!-- 6. 随机链表指针长尾压测：连续物理缓存行槽位 + 正交直角跨槽随机指针跳转 + 串行依赖流水线 -->
      <g v-else-if="variant === 'ptr_chase_tail'">
        <text x="12" y="15" class="vs-txt-accent">随机单环指针链物理布局 (p = *p · 硬件步长预取失效)</text>

        <!-- 上部正交跨槽指针线: CL0 -> CL5, CL5 -> CL2, CL2 -> CL7 -->
        <path d="M 27 42 V 25 H 167 V 40" fill="none" class="vs-wire-primary" :marker-end="`url(#${uid}-arr-p)`" />
        <path d="M 173 42 V 31 H 87 V 40" fill="none" class="vs-wire-bright" :marker-end="`url(#${uid}-arr-b)`" />
        <path d="M 93 42 V 22 H 225 V 40" fill="none" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />

        <!-- 中央 8 个连续 64B 物理缓存行框 -->
        <g v-for="idx in 8" :key="idx" :transform="`translate(${13 + (idx - 1) * 32}, 42)`">
          <rect
            width="28"
            height="30"
            rx="1.8"
            :class="[1, 3, 6, 8].includes(idx) ? 'vs-box-active' : 'vs-box-sub'"
          />
          <rect
            width="28"
            height="11"
            rx="1.2"
            :class="idx === 1 ? 'vs-hdr-primary' : [3, 6, 8].includes(idx) ? 'vs-hdr-soft' : 'vs-cell-sub'"
          />
          <text
            x="14"
            y="8.4"
            text-anchor="middle"
            :class="idx === 1 ? 'vs-txt-inv-xs' : 'vs-txt-mono-xs'"
          >
            CL{{ idx - 1 }}
          </text>
          <text x="14" y="23.5" text-anchor="middle" class="vs-txt-mono-muted">*nxt</text>
        </g>

        <!-- 下部正交回跳指针线: CL7 -> CL3 -> CL6 -> CL0 -->
        <path d="M 225 72 V 84 H 119 V 74" fill="none" class="vs-wire-bright" :marker-end="`url(#${uid}-arr-b)`" />
        <path d="M 113 72 V 90 H 199 V 74" fill="none" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />

        <!-- 底部：MSHR 缺失队列与 10 轮 P95 稳态检验框 -->
        <g transform="translate(13, 98)">
          <rect width="118" height="26" rx="2" class="vs-box-primary" />
          <text x="59" y="16.5" text-anchor="middle" class="vs-txt-accent">串行地址依赖 · MSHR 阻塞</text>
        </g>
        <path d="M 131 111 H 151" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />
        <g transform="translate(153, 98)">
          <rect width="114" height="26" rx="2" class="vs-box-cont" />
          <text x="57" y="16.5" text-anchor="middle" class="vs-txt-cont">10轮采样 · P95 长尾边界</text>
        </g>
      </g>

      <!-- 7. 多核真实业务程序共跑：4 核真实应用模块 -> 共享缓存分区 + 内存控制器四队列仲裁器 -->
      <g v-else>
        <g
          v-for="(tk, idx) in [
            { cid: '★C0', name: '双目视差滑窗', primary: true },
            { cid: 'C1', name: '稀疏图广度遍历', primary: false },
            { cid: 'C2', name: '日志页批量提交', primary: false },
            { cid: 'C3', name: '网络包连续流', primary: false },
          ]"
          :key="tk.cid"
          :transform="`translate(9, ${10 + idx * 29.5})`"
        >
          <rect width="104" height="24" rx="2" :class="tk.primary ? 'vs-box-primary' : 'vs-box-active'" />
          <rect width="30" height="24" rx="1.5" :class="tk.primary ? 'vs-hdr-primary' : 'vs-hdr-soft'" />
          <line v-if="!tk.primary" x1="30" y1="0" x2="30" y2="24" class="vs-line-bright" />
          <text x="15" y="15.2" text-anchor="middle" :class="tk.primary ? 'vs-txt-inv' : 'vs-txt-accent'">{{ tk.cid }}</text>
          <text x="67" y="15.2" text-anchor="middle" class="vs-txt-main-sm">{{ tk.name }}</text>
          <path :d="`M 113 12 H 138`" :class="tk.primary ? 'vs-wire-primary' : 'vs-wire-bright'" :marker-end="`url(#${uid}-${tk.primary ? 'arr-p' : 'arr-b'})`" />
        </g>

        <!-- 右侧共享存储与控制器队列仲裁框 -->
        <g transform="translate(140, 10)">
          <rect width="130" height="115" rx="2" class="vs-box-active" />
          <rect width="130" height="14" rx="1.5" class="vs-hdr-soft" />
          <line x1="0" y1="14" x2="130" y2="14" class="vs-line-bright" />
          <text x="65" y="10.4" text-anchor="middle" class="vs-txt-accent">多任务共享存储仲裁</text>

          <!-- LLC 工作集驻留比例条 -->
          <text x="9" y="27" class="vs-txt-mono-xs">Shared LLC ({{ llcKb }}K) 驻留争用</text>
          <rect x="9" y="31" width="32" height="14" rx="1" class="vs-hdr-primary" />
          <text x="25" y="41" text-anchor="middle" class="vs-txt-inv-xs">C0</text>
          <rect x="43" y="31" width="28" height="14" rx="1" class="vs-cell-mid" />
          <text x="57" y="41" text-anchor="middle" class="vs-txt-mono-xs">C1</text>
          <rect x="73" y="31" width="24" height="14" rx="1" class="vs-cell-cont" />
          <text x="85" y="41" text-anchor="middle" class="vs-txt-mono-xs">C2</text>
          <rect x="99" y="31" width="22" height="14" rx="1" class="vs-cell-sub" />
          <text x="110" y="41" text-anchor="middle" class="vs-txt-mono-xs">C3</text>

          <line x1="9" y1="53" x2="121" y2="53" class="vs-line-subtle" />

          <!-- MC 请求仲裁队列 -->
          <text x="9" y="65" class="vs-txt-mono-xs">MC 内存请求仲裁队列</text>
          <g v-for="q in 4" :key="q" :transform="`translate(${9 + (q - 1) * 29}, 70)`">
            <rect width="25" height="16" rx="1.2" :class="q === 1 ? 'vs-cell-primary' : 'vs-cell-sub'" />
            <text x="12.5" y="11" text-anchor="middle" class="vs-txt-mono-xs">Q{{ q - 1 }}</text>
          </g>
          <rect x="9" y="93" width="112" height="15" rx="1.5" class="vs-cell-cont" />
          <text x="65" y="103.5" text-anchor="middle" class="vs-txt-cont">实测真实混部 WCET 余量</text>
        </g>
      </g>
    </template>

    <!-- =========================================================================
         MODE 2: 平台已保存方案动态 Visio 四核拓扑图 (280 x 136)
         ========================================================================= -->
    <template v-else-if="mode === 'saved'">
      <!-- 左：★CPU 0 + CPU 1..3 -->
      <g transform="translate(9, 10)">
        <rect width="76" height="24" rx="2" class="vs-box-primary" />
        <rect width="76" height="11.5" rx="1.5" class="vs-hdr-primary" />
        <text x="38" y="8.6" text-anchor="middle" class="vs-txt-inv">★CPU 0 [被测]</text>
        <text x="38" y="20.5" text-anchor="middle" class="vs-txt-mono-xs">配对计时基准</text>
      </g>
      <path d="M 85 22 H 112" class="vs-wire-primary" />
      <circle cx="112" cy="22" r="2" class="vs-fill-accent" />

      <g
        v-for="(mc, idx) in savedCores"
        :key="mc.cid"
        :transform="`translate(9, ${40 + idx * 30})`"
      >
        <rect width="76" height="24" rx="2" :class="mc.enabled ? 'vs-box-active' : 'vs-box-idle'" />
        <template v-if="mc.enabled">
          <rect width="26" height="24" rx="1.5" class="vs-hdr-soft" />
          <line x1="26" y1="0" x2="26" y2="24" class="vs-line-bright" />
          <text x="13" y="15" text-anchor="middle" class="vs-txt-accent">C{{ mc.cid }}</text>
          <text x="51" y="15" text-anchor="middle" class="vs-txt-mono-xs">{{ mc.short }}</text>
        </template>
        <template v-else>
          <text x="38" y="15" text-anchor="middle" class="vs-txt-mono-muted">C{{ mc.cid }} 静默</text>
        </template>
      </g>

      <template v-for="(mc, idx) in savedCores" :key="'w' + mc.cid">
        <template v-if="mc.enabled">
          <path :d="`M 85 ${52 + idx * 30} H 112`" class="vs-wire-bright" />
          <circle cx="112" :cy="52 + idx * 30" r="2" class="vs-fill-bright" />
          <path
            :d="`M 121 ${52 + idx * 30} H 134 V ${savedCoreTargetY(mc.target)} H 148`"
            class="vs-wire-bright"
            fill="none"
            :marker-end="`url(#${uid}-arr-b)`"
          />
        </template>
      </template>

      <!-- 中央互连竖条 -->
      <rect x="112" y="11" width="9" height="114" rx="1.5" :fill="`url(#${uid}-hatch)`" class="vs-bus-bar" />
      <path d="M 121 22 H 148" class="vs-wire-primary" :marker-end="`url(#${uid}-arr-p)`" />

      <!-- 右侧四层目标硬件块 -->
      <g
        v-for="(ly, i) in [
          { key: 'llc', label: '共享缓存 LLC' },
          { key: 'bus', label: '一致性互连总线' },
          { key: 'dram', label: 'DRAM 存储体行缓冲' },
          { key: 'tlb', label: 'MMU / TLB 页表' },
        ]"
        :key="ly.key"
        :transform="`translate(150, ${14 + i * 28})`"
      >
        <rect
          width="120"
          height="22"
          rx="2"
          :class="savedActiveTargets.has(ly.key) || ly.key === 'llc' ? 'vs-box-active' : 'vs-box-sub'"
        />
        <text
          x="60"
          y="14.2"
          text-anchor="middle"
          :class="savedActiveTargets.has(ly.key) || ly.key === 'llc' ? 'vs-txt-accent' : 'vs-txt-mono-muted'"
        >
          {{ ly.label }}
        </text>
      </g>
    </template>

    <!-- =========================================================================
         MODE 3: 10 类被测程序 & 6 类合成探针专属 Visio 结构图 (264 x 112)
         ========================================================================= -->
    <template v-else-if="mode === 'program' || mode === 'probe'">
      <!-- P1: 双目视差 2D 滑窗 (sliding2d) -->
      <g v-if="variant === 'sliding2d'">
        <g transform="translate(14, 15)">
          <rect v-for="i in 24" :key="i" :x="((i - 1) % 6) * 16" :y="Math.floor((i - 1) / 6) * 16" width="14" height="14" rx="1" class="vs-cell-sub" />
          <rect x="16" y="16" width="46" height="46" rx="1.5" class="vs-window-focus" />
          <path d="M 65 39 H 104" class="vs-wire-primary" :marker-end="`url(#${uid}-arr-p)`" />
        </g>
        <g transform="translate(132, 16)">
          <rect width="118" height="34" rx="2" class="vs-box-primary" />
          <rect width="118" height="12" rx="1.5" class="vs-hdr-primary" />
          <text x="59" y="8.8" text-anchor="middle" class="vs-txt-inv">3×3 SAD 视差滑窗</text>
          <text x="59" y="26.5" text-anchor="middle" class="vs-txt-mono-xs">行缓冲空间局部复用</text>
        </g>
        <path d="M 191 50 V 62" class="vs-wire-bright" :marker-end="`url(#${uid}-arr-b)`" />
        <g transform="translate(132, 64)">
          <rect width="118" height="31" rx="2" class="vs-box-active" />
          <text x="59" y="19" text-anchor="middle" class="vs-txt-accent">L1D / LLC ({{ worksetKb }}K) 驻留</text>
        </g>
      </g>

      <!-- P2: 二维五点十字卷积核 (stencil) -->
      <g v-else-if="variant === 'stencil'">
        <g transform="translate(16, 14)">
          <rect v-for="i in 25" :key="i" :x="((i - 1) % 5) * 17" :y="Math.floor((i - 1) / 5) * 17" width="15" height="15" rx="1" :class="[7, 11, 12, 13, 17].includes(i - 1) ? 'vs-cell-primary' : 'vs-cell-sub'" />
          <text x="41.5" y="45.5" text-anchor="middle" class="vs-txt-accent">×w</text>
        </g>
        <path d="M 105 56 H 134" class="vs-wire-primary" :marker-end="`url(#${uid}-arr-p)`" />
        <g transform="translate(136, 18)">
          <rect width="114" height="76" rx="2" class="vs-box-active" />
          <rect width="114" height="13" rx="1.5" class="vs-hdr-soft" />
          <line x1="0" y1="13" x2="114" y2="13" class="vs-line-bright" />
          <text x="57" y="9.6" text-anchor="middle" class="vs-txt-accent">2D 十字邻域卷积流水</text>
          <rect x="10" y="21" width="94" height="20" rx="1.5" class="vs-cell-mid" />
          <text x="57" y="34" text-anchor="middle" class="vs-txt-mono-xs">5路邻域读取 → MAC累加</text>
          <rect x="10" y="48" width="94" height="20" rx="1.5" class="vs-cell-sub" />
          <text x="57" y="61" text-anchor="middle" class="vs-txt-mono-xs">输出特征块 ({{ worksetKb }}K)</text>
        </g>
      </g>

      <!-- P3: 分块矩阵乘法 A[i,k] × B[k,j] -> C[i,j] (matrix) -->
      <g v-else-if="variant === 'matrix'">
        <g transform="translate(14, 20)">
          <rect width="54" height="54" rx="2" class="vs-box-active" />
          <rect x="2" y="18" width="50" height="14" class="vs-cell-primary" />
          <text x="27" y="13" text-anchor="middle" class="vs-txt-mono-xs">A [i, k]</text>
          <text x="27" y="68" text-anchor="middle" class="vs-txt-mono-muted">行分块</text>
        </g>
        <text x="78" y="51" text-anchor="middle" class="vs-txt-accent">×</text>
        <g transform="translate(88, 20)">
          <rect width="54" height="54" rx="2" class="vs-box-active" />
          <rect x="20" y="2" width="14" height="50" class="vs-cell-mid" />
          <text x="27" y="13" text-anchor="middle" class="vs-txt-mono-xs">B [k, j]</text>
          <text x="27" y="68" text-anchor="middle" class="vs-txt-mono-muted">列分块</text>
        </g>
        <path d="M 146 47 H 174" class="vs-wire-primary" :marker-end="`url(#${uid}-arr-p)`" />
        <g transform="translate(176, 20)">
          <rect width="74" height="54" rx="2" class="vs-box-primary" />
          <rect width="74" height="13" rx="1.5" class="vs-hdr-primary" />
          <text x="37" y="9.5" text-anchor="middle" class="vs-txt-inv">C [i, j] 累加块</text>
          <rect x="24" y="22" width="22" height="22" rx="1.5" class="vs-cell-primary" />
          <text x="37" y="68" text-anchor="middle" class="vs-txt-mono-muted">LLC 块复用</text>
        </g>
      </g>

      <!-- P4: Radix-2 FFT 频谱蝶形运算网络 (fft) —— 真正的信号流蝶形图 -->
      <g v-else-if="variant === 'fft'">
        <text x="14" y="15" class="vs-txt-accent">Radix-2 蝶形级联访存网络 (跨步旋转因子 W_N^k)</text>
        <g v-for="(y, i) in [28, 48, 68, 88]" :key="i">
          <rect x="14" :y="y - 7" width="32" height="14" rx="1.5" class="vs-box-active" />
          <text x="30" :y="y + 3" text-anchor="middle" class="vs-txt-mono-xs">x[{{ i }}]</text>
          <line x1="46" :y1="y" x2="112" :y2="y" class="vs-line-bright" />
          <line x1="112" :y1="y" x2="196" :y2="y" class="vs-line-bright" />
          <circle cx="112" :cy="y" r="3" class="vs-fill-accent" />
          <circle cx="196" :cy="y" r="3" class="vs-fill-bright" />
          <rect x="208" :y="y - 7" width="40" height="14" rx="1.5" class="vs-box-primary" />
          <text x="228" :y="y + 3" text-anchor="middle" class="vs-txt-mono-xs">X[{{ i }}]</text>
        </g>
        <!-- Stage 1 & Stage 2 蝶形交叉线 -->
        <line x1="56" y1="28" x2="108" y2="48" class="vs-wire-primary" />
        <line x1="56" y1="48" x2="108" y2="28" class="vs-wire-primary" />
        <line x1="56" y1="68" x2="108" y2="88" class="vs-wire-primary" />
        <line x1="56" y1="88" x2="108" y2="68" class="vs-wire-primary" />
        <line x1="124" y1="28" x2="192" y2="68" class="vs-wire-cont" />
        <line x1="124" y1="68" x2="192" y2="28" class="vs-wire-cont" />
        <line x1="124" y1="48" x2="192" y2="88" class="vs-wire-bright" />
        <line x1="124" y1="88" x2="192" y2="48" class="vs-wire-bright" />
      </g>

      <!-- P5: 稀疏图 CSR 间接索引广度遍历 (graph) -->
      <g v-else-if="variant === 'graph'">
        <g transform="translate(12, 14)">
          <rect width="84" height="36" rx="2" class="vs-box-primary" />
          <rect width="84" height="12" rx="1.5" class="vs-hdr-primary" />
          <text x="42" y="8.8" text-anchor="middle" class="vs-txt-inv">CSR row_ptr[]</text>
          <g v-for="k in 4" :key="k" :transform="`translate(${6 + (k - 1) * 18}, 16)`">
            <rect width="16" height="14" rx="1" class="vs-cell-sub" />
            <text x="8" y="10" text-anchor="middle" class="vs-txt-mono-xs">{{ (k - 1) * 3 }}</text>
          </g>
        </g>
        <path d="M 54 50 V 62" class="vs-wire-primary" :marker-end="`url(#${uid}-arr-p)`" />
        <g transform="translate(12, 64)">
          <rect width="84" height="34" rx="2" class="vs-box-active" />
          <text x="42" y="14" text-anchor="middle" class="vs-txt-accent">col_idx[] 邻接表</text>
          <text x="42" y="27" text-anchor="middle" class="vs-txt-mono-muted">间接随机跳转</text>
        </g>

        <path d="M 96 81 H 126" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />

        <!-- 右侧分层图顶点前沿 (BFS Frontier) -->
        <g transform="translate(128, 14)">
          <rect width="124" height="84" rx="2" class="vs-box-active" />
          <rect width="124" height="12.5" rx="1.5" class="vs-hdr-soft" />
          <line x1="0" y1="12.5" x2="124" y2="12.5" class="vs-line-bright" />
          <text x="62" y="9.2" text-anchor="middle" class="vs-txt-accent">BFS 稀疏图顶点队列</text>
          <rect x="10" y="38" width="24" height="18" rx="2" class="vs-hdr-primary" />
          <text x="22" y="50" text-anchor="middle" class="vs-txt-inv-xs">V0</text>
          <rect x="52" y="22" width="24" height="16" rx="2" class="vs-cell-mid" />
          <text x="64" y="33" text-anchor="middle" class="vs-txt-mono-xs">V4</text>
          <rect x="52" y="56" width="24" height="16" rx="2" class="vs-cell-mid" />
          <text x="64" y="67" text-anchor="middle" class="vs-txt-mono-xs">V9</text>
          <rect x="92" y="22" width="24" height="16" rx="2" class="vs-cell-cont" />
          <text x="104" y="33" text-anchor="middle" class="vs-txt-mono-xs">V17</text>
          <rect x="92" y="56" width="24" height="16" rx="2" class="vs-cell-cont" />
          <text x="104" y="67" text-anchor="middle" class="vs-txt-mono-xs">V31</text>
          <path d="M 34 44 H 43 V 30 H 52 M 34 50 H 43 V 64 H 52 M 76 30 H 92 M 76 64 H 92" fill="none" class="vs-wire-bright" />
        </g>
      </g>

      <!-- P6: 多阶 B-Tree 索引节点跨缓存行查找 (btree) -->
      <g v-else-if="variant === 'btree'">
        <!-- Root 节点 -->
        <g transform="translate(86, 10)">
          <rect width="92" height="22" rx="2" class="vs-box-primary" />
          <line x1="31" y1="0" x2="31" y2="22" class="vs-line-bright" />
          <line x1="61" y1="0" x2="61" y2="22" class="vs-line-bright" />
          <text x="15.5" y="14.2" text-anchor="middle" class="vs-txt-mono-xs">K17</text>
          <text x="46" y="14.2" text-anchor="middle" class="vs-txt-accent">Root</text>
          <text x="76.5" y="14.2" text-anchor="middle" class="vs-txt-mono-xs">K64</text>
        </g>

        <!-- 正交分叉线 -->
        <path d="M 102 32 V 40 H 58 V 47" fill="none" class="vs-wire-primary" :marker-end="`url(#${uid}-arr-p)`" />
        <path d="M 162 32 V 40 H 206 V 47" fill="none" class="vs-wire-bright" :marker-end="`url(#${uid}-arr-b)`" />

        <!-- 中间层内部节点 -->
        <g transform="translate(16, 48)">
          <rect width="84" height="20" rx="2" class="vs-box-active" />
          <line x1="42" y1="0" x2="42" y2="20" class="vs-line-bright" />
          <text x="21" y="13.5" text-anchor="middle" class="vs-txt-mono-xs">K05 | K12</text>
          <text x="63" y="13.5" text-anchor="middle" class="vs-txt-accent">内节点</text>
        </g>
        <g transform="translate(164, 48)">
          <rect width="84" height="20" rx="2" class="vs-box-active" />
          <line x1="42" y1="0" x2="42" y2="20" class="vs-line-bright" />
          <text x="21" y="13.5" text-anchor="middle" class="vs-txt-mono-xs">K71 | K89</text>
          <text x="63" y="13.5" text-anchor="middle" class="vs-txt-accent">内节点</text>
        </g>

        <!-- 叶子页层 -->
        <path d="M 58 68 V 79" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />
        <path d="M 206 68 V 79" class="vs-wire-bright" :marker-end="`url(#${uid}-arr-b)`" />
        <g v-for="(lf, idx) in ['Leaf #04', 'Leaf #19 (命中)', 'Leaf #52']" :key="lf" :transform="`translate(${16 + idx * 80}, 80)`">
          <rect width="72" height="21" rx="2" :class="idx === 1 ? 'vs-box-cont' : 'vs-box-sub'" />
          <text x="36" y="14" text-anchor="middle" :class="idx === 1 ? 'vs-txt-cont' : 'vs-txt-mono-muted'">{{ lf }}</text>
        </g>
      </g>

      <!-- P7: 跨 4KiB 物理页稀疏哈希探测 / TLB 探针 (page_hash / tlb) -->
      <g v-else-if="variant === 'page_hash' || variant === 'tlb'">
        <g transform="translate(14, 12)">
          <rect width="236" height="22" rx="2" class="vs-box-primary" />
          <text x="118" y="14.5" text-anchor="middle" class="vs-txt-accent">哈希桶散列寻址 (跨 4096B 页面边界随机探测)</text>
        </g>
        <path d="M 42 34 V 54" class="vs-wire-primary" :marker-end="`url(#${uid}-arr-p)`" />
        <path d="M 42 43 H 160 V 54" fill="none" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />
        <path d="M 160 43 H 219 V 54" fill="none" class="vs-wire-bright" :marker-end="`url(#${uid}-arr-b)`" />

        <g v-for="(pg, i) in ['4K 页 #0', '4K 页 #128', '4K 页 #384', '4K 页 #640']" :key="pg" :transform="`translate(${14 + i * 60}, 56)`">
          <rect width="54" height="44" rx="2" :class="i === 2 ? 'vs-box-cont' : 'vs-box-active'" />
          <rect width="54" height="13" rx="1.5" :class="i === 2 ? 'vs-hdr-cont' : 'vs-hdr-soft'" />
          <text x="27" y="9.6" text-anchor="middle" :class="i === 2 ? 'vs-txt-cont' : 'vs-txt-accent'">{{ pg }}</text>
          <text x="27" y="31" text-anchor="middle" class="vs-txt-mono-xs">{{ i === 2 ? 'TLB 替换' : 'PTE 映射' }}</text>
        </g>
      </g>

      <!-- P8: WAL 事务日志页批量拷贝校验 (wal_copy) -->
      <g v-else-if="variant === 'wal_copy'">
        <g transform="translate(12, 18)">
          <rect width="70" height="76" rx="2" class="vs-box-active" />
          <rect width="70" height="13" rx="1.5" class="vs-hdr-soft" />
          <line x1="0" y1="13" x2="70" y2="13" class="vs-line-bright" />
          <text x="35" y="9.5" text-anchor="middle" class="vs-txt-accent">脏数据页池</text>
          <rect v-for="p in 3" :key="p" x="8" :y="18 + (p - 1) * 18" width="54" height="14" rx="1" class="vs-cell-mid" />
        </g>
        <path d="M 82 56 H 106" class="vs-wire-primary" :marker-end="`url(#${uid}-arr-p)`" />
        <g transform="translate(108, 30)">
          <rect width="56" height="52" rx="2" class="vs-box-primary" />
          <text x="28" y="23" text-anchor="middle" class="vs-txt-accent">CRC32</text>
          <text x="28" y="38" text-anchor="middle" class="vs-txt-mono-xs">+64B 拷贝</text>
        </g>
        <path d="M 164 56 H 186" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />
        <g transform="translate(188, 18)">
          <rect width="64" height="76" rx="2" class="vs-box-cont" />
          <rect width="64" height="13" rx="1.5" class="vs-hdr-cont" />
          <text x="32" y="9.5" text-anchor="middle" class="vs-txt-cont">WAL 顺序写</text>
          <rect x="8" y="22" width="48" height="44" rx="1.5" class="vs-cell-cont" />
          <text x="32" y="47" text-anchor="middle" class="vs-txt-mono-xs">写带宽流</text>
        </g>
      </g>

      <!-- P9: 滑动字典环形缓冲压缩 (ring) -->
      <g v-else-if="variant === 'ring'">
        <g transform="translate(14, 24)">
          <rect width="236" height="32" rx="2" class="vs-box-active" />
          <rect x="4" y="4" width="128" height="24" rx="1.5" class="vs-cell-mid" />
          <text x="68" y="19.5" text-anchor="middle" class="vs-txt-accent">4KiB 历史滑动字典窗口</text>
          <rect x="136" y="4" width="52" height="24" rx="1.5" class="vs-hdr-primary" />
          <text x="162" y="19.5" text-anchor="middle" class="vs-txt-inv-xs">前向匹配</text>
          <text x="212" y="19.5" text-anchor="middle" class="vs-txt-mono-muted">输入流</text>
        </g>
        <!-- 正交回溯匹配指针 (dist, len) -->
        <path d="M 162 24 V 12 H 74 V 22" fill="none" class="vs-wire-primary" :marker-end="`url(#${uid}-arr-p)`" />
        <rect x="14" y="68" width="236" height="26" rx="2" class="vs-box-sub" />
        <text x="132" y="84.5" text-anchor="middle" class="vs-txt-mono">回溯距离 (dist, len) 查找 → 紧凑字节流输出</text>
      </g>

      <!-- P10: 合成探针专属图 —— 随机链表 / 缓存组 / 行缓冲 / 强制刷回 -->
      <g v-else-if="variant === 'ss_ptr_chase'">
        <g v-for="k in 6" :key="k" :transform="`translate(${14 + (k - 1) * 40}, 40)`">
          <rect width="32" height="28" rx="1.8" :class="[1, 3, 5].includes(k) ? 'vs-box-primary' : 'vs-box-active'" />
          <text x="16" y="18" text-anchor="middle" class="vs-txt-mono-xs">N{{ k - 1 }}</text>
        </g>
        <path d="M 30 40 V 22 H 150 V 38" fill="none" class="vs-wire-primary" :marker-end="`url(#${uid}-arr-p)`" />
        <path d="M 156 68 V 86 H 70 V 70" fill="none" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />
        <path d="M 76 40 V 28 H 230 V 38" fill="none" class="vs-wire-bright" :marker-end="`url(#${uid}-arr-b)`" />
      </g>

      <g v-else-if="variant === 'cache'">
        <g transform="translate(16, 18)">
          <rect width="232" height="76" rx="2" class="vs-box-active" />
          <rect width="232" height="14" rx="1.5" class="vs-hdr-soft" />
          <text x="116" y="10.4" text-anchor="middle" class="vs-txt-accent">共享 LLC 64B 步长循环写探针</text>
          <g v-for="c in 8" :key="c" :transform="`translate(${10 + (c - 1) * 27}, 24)`">
            <rect width="23" height="38" rx="1.5" :class="c % 2 === 1 ? 'vs-cell-primary' : 'vs-cell-mid'" />
            <text x="11.5" y="23" text-anchor="middle" class="vs-txt-mono-xs">W{{ c - 1 }}</text>
          </g>
        </g>
      </g>

      <g v-else-if="variant === 'row_buffer'">
        <g transform="translate(18, 16)">
          <rect width="228" height="80" rx="2" class="vs-box-active" />
          <rect x="12" y="12" width="204" height="19" rx="1.5" class="vs-cell-mid" />
          <text x="114" y="25" text-anchor="middle" class="vs-txt-main-sm">DRAM Row A (+0KiB)</text>
          <text x="114" y="45" text-anchor="middle" class="vs-txt-cont-b">⇅ +8KiB 同体跨行切换</text>
          <rect x="12" y="51" width="204" height="19" rx="1.5" class="vs-cell-cont" />
          <text x="114" y="64" text-anchor="middle" class="vs-txt-cont">DRAM Row B (+8KiB)</text>
        </g>
      </g>

      <g v-else-if="variant === 'asm_micro'">
        <g transform="translate(16, 20)">
          <rect width="98" height="72" rx="2" class="vs-box-primary" />
          <rect width="98" height="14" rx="1.5" class="vs-hdr-primary" />
          <text x="49" y="10.4" text-anchor="middle" class="vs-txt-inv">ARM64 指令流</text>
          <text x="49" y="36" text-anchor="middle" class="vs-txt-mono-xs">dc civac, x0</text>
          <text x="49" y="54" text-anchor="middle" class="vs-txt-mono-xs">dsb ish</text>
        </g>
        <path d="M 114 56 H 146" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />
        <g transform="translate(148, 20)">
          <rect width="100" height="72" rx="2" class="vs-box-cont" />
          <rect width="100" height="14" rx="1.5" class="vs-hdr-cont" />
          <text x="50" y="10.4" text-anchor="middle" class="vs-txt-cont">强制刷回通路</text>
          <text x="50" y="42" text-anchor="middle" class="vs-txt-mono-xs">PoC 全局清理失效</text>
          <text x="50" y="58" text-anchor="middle" class="vs-txt-mono-muted">写回总线阻塞</text>
        </g>
      </g>

      <!-- P11: 双通道 DMA / 连续带宽流 (stream / memory / custom) -->
      <g v-else>
        <g transform="translate(14, 16)">
          <rect width="236" height="34" rx="2" class="vs-box-primary" />
          <rect width="68" height="34" rx="1.5" class="vs-hdr-primary" />
          <text x="34" y="20.5" text-anchor="middle" class="vs-txt-inv">读通道 A/B</text>
          <path d="M 80 17 H 222" class="vs-wire-primary-thick" :marker-end="`url(#${uid}-arr-p)`" />
          <text x="150" y="12" text-anchor="middle" class="vs-txt-mono-xs">顺序预取连续突发流 (64B Burst)</text>
        </g>
        <g transform="translate(14, 60)">
          <rect width="236" height="34" rx="2" class="vs-box-active" />
          <rect width="68" height="34" rx="1.5" class="vs-hdr-soft" />
          <line x1="68" y1="0" x2="68" y2="34" class="vs-line-bright" />
          <text x="34" y="20.5" text-anchor="middle" class="vs-txt-accent">写通道 C</text>
          <path d="M 80 17 H 222" class="vs-wire-bright" :marker-end="`url(#${uid}-arr-b)`" />
          <text x="150" y="12" text-anchor="middle" class="vs-txt-mono-xs">主存控制器带宽队列 ({{ worksetKb }}K)</text>
        </g>
      </g>
    </template>

    <!-- =========================================================================
         MODE 4: Dashboard 首页四入口 Visio 工程导览图 (256 x 108)
         ========================================================================= -->
    <template v-else>
      <!-- D1: 干扰方案中心 -->
      <g v-if="variant === 'schemes'">
        <g v-for="(lbl, i) in ['★C0 被测', 'C1 缓存', 'C2 跨行', 'C3 TLB']" :key="lbl" :transform="`translate(${12 + i * 59}, 12)`">
          <rect width="53" height="24" rx="2" :class="i === 0 ? 'vs-box-primary' : 'vs-box-active'" />
          <rect v-if="i === 0" width="53" height="24" rx="2" class="vs-hdr-primary" />
          <text x="26.5" y="15.2" text-anchor="middle" :class="i === 0 ? 'vs-txt-inv' : 'vs-txt-accent'">{{ lbl }}</text>
          <path :d="`M 26.5 36 V 52`" :class="i === 0 ? 'vs-wire-primary' : 'vs-wire-bright'" />
          <circle cx="26.5" cy="52" r="2" :class="i === 0 ? 'vs-fill-accent' : 'vs-fill-bright'" />
        </g>
        <rect x="12" y="50" width="232" height="6" rx="1" :fill="`url(#${uid}-hatch)`" class="vs-bus-bar" />
        <path d="M 68 56 V 68" class="vs-wire-primary" :marker-end="`url(#${uid}-arr-p)`" />
        <path d="M 188 56 V 68" class="vs-wire-cont" :marker-end="`url(#${uid}-arr-c)`" />
        <rect x="12" y="70" width="110" height="25" rx="2" class="vs-box-active" />
        <text x="67" y="86" text-anchor="middle" class="vs-txt-accent">共享缓存 LLC</text>
        <rect x="134" y="70" width="110" height="25" rx="2" class="vs-box-cont" />
        <text x="189" y="86" text-anchor="middle" class="vs-txt-cont">总线 / DRAM 行缓冲</text>
      </g>

      <!-- D2: 批量干扰测试 (Visio 交叉测试矩阵表) -->
      <g v-else-if="variant === 'batch'">
        <rect x="18" y="12" width="220" height="84" rx="2" class="vs-box-active" />
        <rect x="18" y="12" width="220" height="16" rx="1.5" class="vs-hdr-soft" />
        <line x1="18" y1="28" x2="238" y2="28" class="vs-line-bright" />
        <text x="128" y="23" text-anchor="middle" class="vs-txt-accent">M 款被测程序 × N 组干扰方案矩阵</text>
        <g v-for="r in 3" :key="'r' + r">
          <g v-for="c in 4" :key="'c' + c" :transform="`translate(${28 + (c - 1) * 51}, ${34 + (r - 1) * 19})`">
            <rect width="45" height="15" rx="1.2" :class="r === 2 && c === 3 ? 'vs-cell-cont' : (r + c) % 2 === 0 ? 'vs-cell-primary' : 'vs-cell-sub'" />
            <text x="22.5" y="10.8" text-anchor="middle" class="vs-txt-mono-xs">
              {{ r === 2 && c === 3 ? '2.41×' : r === 1 && c === 1 ? '1.18×' : '✓' }}
            </text>
          </g>
        </g>
      </g>

      <!-- D3: 最坏干扰搜索 (Visio 寻优收敛坐标图) -->
      <g v-else-if="variant === 'autotune'">
        <line x1="28" y1="88" x2="232" y2="88" class="vs-line-bright" :marker-end="`url(#${uid}-arr-b)`" />
        <line x1="28" y1="88" x2="28" y2="16" class="vs-line-bright" :marker-end="`url(#${uid}-arr-b)`" />
        <line x1="28" y1="28" x2="226" y2="28" class="vs-line-cont" stroke-dasharray="3 2" />
        <!-- 正交阶梯爬坡寻优轨迹 -->
        <path d="M 38 78 H 68 V 62 H 104 V 46 H 146 V 33 H 192 V 28" fill="none" class="vs-wire-primary-thick" />
        <circle v-for="(pt, i) in [[38,78],[68,62],[104,46],[146,33]]" :key="i" :cx="pt[0]" :cy="pt[1]" r="3" class="vs-fill-bright" />
        <rect x="187" y="23" width="10" height="10" rx="1.5" class="vs-box-cont" />
        <text x="188" y="19" text-anchor="end" class="vs-txt-cont">★最坏干扰极值点</text>
      </g>

      <!-- D4: 耗时分布与 WCET (Solo vs Co-run 双峰包络与时限标尺) -->
      <g v-else>
        <line x1="22" y1="88" x2="236" y2="88" class="vs-line-bright" :marker-end="`url(#${uid}-arr-b)`" />
        <line x1="22" y1="88" x2="22" y2="16" class="vs-line-bright" />
        <!-- Solo 窄峰 -->
        <path d="M 34 88 L 46 34 L 58 88 Z" class="vs-pulse-fill" />
        <path d="M 34 88 L 46 34 L 58 88" fill="none" class="vs-wire-primary-thick" />
        <text x="46" y="28" text-anchor="middle" class="vs-txt-accent">T_solo</text>
        <!-- Co-run 偏移分布 -->
        <path d="M 96 88 L 122 52 L 146 28 L 176 70 L 190 88 Z" class="vs-cont-area" />
        <path d="M 96 88 L 122 52 L 146 28 L 176 70 L 190 88" fill="none" class="vs-wire-cont" />
        <!-- WCET 垂直界碑线 -->
        <line x1="194" y1="18" x2="194" y2="88" class="vs-wire-cont" stroke-dasharray="3 2" />
        <text x="194" y="15" text-anchor="middle" class="vs-txt-cont">WCET</text>
      </g>
    </template>
  </svg>
</template>

<style scoped>
.visio-svg {
  width: 100%;
  height: auto;
  display: block;
  user-select: none;
}

/* ===== 图纸与网格层（100% 绑定当前网页配色方案 --rvs-* 变量） ===== */
.vs-sheet-bg {
  fill: var(--rvs-bg-panel, #fcfefd);
}
.vs-sheet-frame {
  stroke: var(--rvs-border, #cfddd8);
  stroke-width: 1;
}
.vs-grid-stroke {
  stroke: var(--rvs-border, #cfddd8);
  stroke-opacity: 0.48;
}
.vs-hatch-stroke {
  stroke: var(--rvs-accent-mid, #4fb39e);
  stroke-opacity: 0.35;
}

/* ===== Visio 标准组件框体与标题栏 ===== */
.vs-box-primary {
  fill: var(--rvs-accent-soft, #eaf7f4);
  stroke: var(--rvs-accent, #0f5c4d);
  stroke-width: 1.25;
}
.vs-hdr-primary {
  fill: var(--rvs-accent, #0f5c4d);
}
.vs-box-active {
  fill: var(--rvs-bg-panel, #ffffff);
  stroke: var(--rvs-accent-bright, #14846e);
  stroke-width: 1.15;
}
.vs-hdr-soft {
  fill: var(--rvs-accent-soft, #eaf7f4);
}
.vs-box-cont {
  fill: var(--rvs-bg-panel, #ffffff);
  stroke: var(--rvs-contention, #c25e00);
  stroke-width: 1.2;
}
.vs-hdr-cont {
  fill: var(--rvs-contention-soft, #fdf3e7);
}
.vs-box-sub {
  fill: var(--rvs-bg-sub, #ebf1ef);
  stroke: var(--rvs-border-strong, #b0c5be);
  stroke-width: 1;
}
.vs-box-idle {
  fill: var(--rvs-bg-sub, #ebf1ef);
  stroke: var(--rvs-border-strong, #b0c5be);
  stroke-width: 1;
  stroke-dasharray: 3 2;
}
.vs-bus-bar {
  stroke: var(--rvs-accent, #0f5c4d);
  stroke-width: 1.15;
}
.vs-window-focus {
  fill: var(--rvs-accent-soft, #eaf7f4);
  fill-opacity: 0.62;
  stroke: var(--rvs-accent, #0f5c4d);
  stroke-width: 1.75;
}

/* ===== 内部子单元填充色阶（同一主色五阶梯度 + 主题争用强调色） ===== */
.vs-cell-primary {
  fill: var(--rvs-accent-soft, #eaf7f4);
  stroke: var(--rvs-accent, #0f5c4d);
  stroke-width: 1;
}
.vs-cell-mid {
  fill: var(--rvs-accent-soft, #eaf7f4);
  stroke: var(--rvs-accent-border, #b5e4d9);
  stroke-width: 1;
}
.vs-cell-sub {
  fill: var(--rvs-bg-sub, #ebf1ef);
  stroke: var(--rvs-border, #cfddd8);
  stroke-width: 0.9;
}
.vs-cell-cont {
  fill: var(--rvs-contention-soft, #fdf3e7);
  stroke: var(--rvs-contention, #c25e00);
  stroke-width: 1;
}
.vs-pulse-fill {
  fill: var(--rvs-accent-soft, #eaf7f4);
}
.vs-cont-area {
  fill: var(--rvs-contention-soft, #fdf3e7);
}

/* ===== 端口引脚与正交连线 ===== */
.vs-port-primary,
.vs-fill-accent {
  fill: var(--rvs-accent, #0f5c4d);
}
.vs-port-bright,
.vs-fill-bright {
  fill: var(--rvs-accent-bright, #14846e);
}
.vs-fill-cont {
  fill: var(--rvs-contention, #c25e00);
}
.vs-fill-muted {
  fill: var(--rvs-text-muted, #4f645f);
}

.vs-wire-primary {
  stroke: var(--rvs-accent, #0f5c4d);
  stroke-width: 1.35;
  fill: none;
}
.vs-wire-primary-thick {
  stroke: var(--rvs-accent, #0f5c4d);
  stroke-width: 1.75;
  fill: none;
}
.vs-wire-bright {
  stroke: var(--rvs-accent-bright, #14846e);
  stroke-width: 1.25;
  fill: none;
}
.vs-wire-cont {
  stroke: var(--rvs-contention, #c25e00);
  stroke-width: 1.35;
  fill: none;
}
.vs-wire-idle,
.vs-stroke-muted {
  stroke: var(--rvs-text-muted, #4f645f);
  stroke-width: 1;
}
.vs-line-bright {
  stroke: var(--rvs-accent-border, #b5e4d9);
  stroke-width: 1;
}
.vs-line-cont {
  stroke: var(--rvs-contention, #c25e00);
  stroke-width: 1;
}
.vs-line-subtle {
  stroke: var(--rvs-border, #cfddd8);
  stroke-width: 0.9;
}

/* ===== Visio 工程字体排版 ===== */
.vs-txt-inv {
  fill: #ffffff;
  font-size: 8.6px;
  font-weight: 700;
  font-family: 'Segoe UI', 'Microsoft YaHei', sans-serif;
}
.vs-txt-inv-xs {
  fill: #ffffff;
  font-size: 7.8px;
  font-weight: 700;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
}
.vs-txt-accent {
  fill: var(--rvs-accent, #0f5c4d);
  font-size: 8.8px;
  font-weight: 700;
  font-family: 'Segoe UI', 'Microsoft YaHei', sans-serif;
}
.vs-txt-main-sm {
  fill: var(--rvs-text-main, #162925);
  font-size: 8.5px;
  font-weight: 700;
  font-family: 'Segoe UI', 'Microsoft YaHei', sans-serif;
}
.vs-txt-cont {
  fill: var(--rvs-contention, #c25e00);
  font-size: 8.6px;
  font-weight: 700;
  font-family: 'Segoe UI', 'Microsoft YaHei', sans-serif;
}
.vs-txt-cont-b {
  fill: var(--rvs-contention, #c25e00);
  font-size: 8.6px;
  font-weight: 800;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}
.vs-txt-cont-xs {
  fill: var(--rvs-contention, #c25e00);
  font-size: 7.4px;
  font-weight: 800;
  font-family: 'Consolas', monospace;
}
.vs-txt-muted {
  fill: var(--rvs-text-muted, #4f645f);
  font-size: 8.4px;
  font-weight: 600;
  font-family: 'Segoe UI', 'Microsoft YaHei', sans-serif;
}
.vs-txt-mono {
  fill: var(--rvs-text-main, #162925);
  font-size: 8px;
  font-weight: 600;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
}
.vs-txt-mono-xs {
  fill: var(--rvs-text-main, #162925);
  font-size: 7.6px;
  font-weight: 600;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
}
.vs-txt-mono-muted {
  fill: var(--rvs-text-muted, #4f645f);
  font-size: 7.6px;
  font-weight: 600;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
}
.vs-bus-lbl {
  fill: var(--rvs-accent, #0f5c4d);
  font-size: 7.2px;
  font-weight: 700;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  letter-spacing: 0.3px;
}
.vs-bus-lbl-h {
  fill: var(--rvs-accent, #0f5c4d);
  font-size: 7.2px;
  font-weight: 700;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
}
</style>
