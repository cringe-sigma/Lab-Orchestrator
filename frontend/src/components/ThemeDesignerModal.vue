<script setup lang="ts">
import { computed } from 'vue'
import {
  LAB_DENSITIES,
  LAB_THEMES,
  type LabDensityId,
  type LabThemeId,
} from '../utils/labThemes'

const props = defineProps<{
  open: boolean
  currentTheme: LabThemeId
  currentDensity: LabDensityId
}>()

const emit = defineEmits<{
  (e: 'update:open', val: boolean): void
  (e: 'select-theme', id: LabThemeId): void
  (e: 'select-density', id: LabDensityId): void
}>()

const activePreset = computed(
  () => LAB_THEMES.find((t) => t.id === props.currentTheme) || LAB_THEMES[0],
)
</script>

<template>
  <div v-if="open" class="tdm-mask" @click.self="emit('update:open', false)">
    <div class="tdm-modal">
      <header class="tdm-head">
        <div>
          <h3>实验室界面设计与配色方案中心（6 套工程配色 × 3 档排版密度 · 点击即刻全局生效）</h3>
          <p>
            当前已默认启用<strong>青松墨绿 · 长时护眼实验室</strong>（<code>#0f5c4d</code> → <code>#eaf7f4</code> 低蓝光护眼方案），你可随时一键切换其他科研或工控配色。
          </p>
        </div>
        <button type="button" class="tdm-close" @click="emit('update:open', false)">✕</button>
      </header>

      <!-- 排版留白与密度切换条 -->
      <section class="tdm-density-bar">
        <span class="tdb-label">界面留白与排版密度：</span>
        <div class="tdb-pills">
          <button
            v-for="d in LAB_DENSITIES"
            :key="d.id"
            type="button"
            class="tdb-pill"
            :class="{ active: currentDensity === d.id }"
            :title="d.desc"
            @click="emit('select-density', d.id)"
          >
            {{ d.name }}
          </button>
        </div>
      </section>

      <!-- 6 套配色与界面质感方案网格（每张卡片均展示与你上传色卡一致的五阶色块 + 微缩 UI 预览） -->
      <section class="tdm-grid">
        <div
          v-for="th in LAB_THEMES"
          :key="th.id"
          class="tdm-card"
          :class="{ active: currentTheme === th.id }"
          @click="emit('select-theme', th.id)"
        >
          <div class="tc-top">
            <div>
              <div class="tc-title-row">
                <strong>{{ th.name }}</strong>
                <span class="tc-badge">{{ th.badge }}</span>
              </div>
              <p class="tc-pos">{{ th.positioning }}</p>
            </div>
            <span v-if="currentTheme === th.id" class="tc-check">✓ 当前使用</span>
          </div>

          <!-- 五阶色卡展示（更暗 / 暗 / 基色 / 亮 / 更亮） -->
          <div class="tc-swatches">
            <div v-for="sw in th.swatches" :key="sw.role" class="tc-swatch">
              <div class="tcs-color" :style="{ background: sw.hex }"></div>
              <div class="tcs-meta">
                <code>{{ sw.hex }}</code>
                <span>{{ sw.role }}</span>
              </div>
            </div>
          </div>

          <!-- 微缩顶栏 + 卡片 + 基线/争用双轨对比条实时示意 -->
          <div
            class="tc-mini-ui"
            :style="{
              background: th.tokens['--rvs-bg-canvas'],
              borderColor: th.tokens['--rvs-border'],
            }"
          >
            <div
              class="tmu-topbar"
              :style="{
                background: th.tokens['--rvs-bg-topbar'],
                borderBottomColor: th.tokens['--rvs-topbar-border'],
                color: th.tokens['--rvs-topbar-text'],
              }"
            >
              <span class="tmu-logo" :style="{ background: th.tokens['--rvs-accent'] }">LO</span>
              <span class="tmu-ttl">Lab-Orchestrator</span>
              <span
                class="tmu-pill"
                :style="{
                  background: th.tokens['--rvs-topbar-btn-bg'],
                  borderColor: th.tokens['--rvs-topbar-btn-border'],
                  color: th.tokens['--rvs-topbar-btn-text'],
                }"
              >
                {{ th.topbarStyle === 'light' ? '清爽浅色顶栏' : '沉稳深色顶栏' }}
              </span>
            </div>

            <div class="tmu-body">
              <div
                class="tmu-nav"
                :style="{
                  background: th.tokens['--rvs-accent-soft'],
                  borderLeftColor: th.tokens['--rvs-accent'],
                  color: th.tokens['--rvs-accent'],
                }"
              >
                激活菜单
              </div>
              <div
                class="tmu-card"
                :style="{
                  background: th.tokens['--rvs-bg-panel'],
                  borderColor: th.tokens['--rvs-border'],
                  color: th.tokens['--rvs-text-main'],
                }"
              >
                <div class="tmu-bars">
                  <div class="tmu-bar-row">
                    <span>Solo 基线</span>
                    <i :style="{ background: th.tokens['--rvs-accent-bright'], width: '42%' }"></i>
                  </div>
                  <div class="tmu-bar-row">
                    <span>多核争用</span>
                    <i :style="{ background: th.tokens['--rvs-contention'], width: '88%' }"></i>
                  </div>
                </div>
              </div>
            </div>
          </div>

          <p class="tc-note">{{ th.designNote }}</p>
        </div>
      </section>

      <footer class="tdm-foot">
        <span>
          当前方案：<strong>{{ activePreset.name }}</strong>（选择后自动保存在浏览器，桌面端与手机端同步适用）
        </span>
        <button type="button" class="tdm-done-btn" @click="emit('update:open', false)">
          完成并查看效果
        </button>
      </footer>
    </div>
  </div>
</template>

<style scoped>
.tdm-mask {
  position: fixed;
  inset: 0;
  z-index: 990;
  background: rgba(15, 23, 42, 0.48);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 14px;
}

.tdm-modal {
  width: min(1080px, 96vw);
  max-height: 90vh;
  overflow-y: auto;
  background: var(--rvs-bg-panel, #ffffff);
  color: var(--rvs-text-main, #0f1d33);
  border: 1px solid var(--rvs-border-strong, #b8cae2);
  border-top: 3px solid var(--rvs-accent, #0154d0);
  border-radius: 8px;
  padding: 18px 22px;
  box-shadow: 0 16px 40px rgba(15, 23, 42, 0.22);
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.tdm-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 14px;
}
.tdm-head h3 {
  font-size: 16.5px;
  font-weight: 700;
  color: var(--rvs-text-main);
  margin-bottom: 4px;
}
.tdm-head p {
  font-size: 12.5px;
  color: var(--rvs-text-muted);
  line-height: 1.5;
}
.tdm-head code {
  font-family: 'Consolas', monospace;
  background: var(--rvs-accent-soft);
  color: var(--rvs-accent);
  padding: 1px 5px;
  border-radius: 3px;
  font-weight: 700;
}
.tdm-close {
  border: none;
  background: transparent;
  color: var(--rvs-text-muted);
  font-size: 18px;
  cursor: pointer;
}

.tdm-density-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding: 9px 12px;
  background: var(--rvs-bg-sub);
  border: 1px solid var(--rvs-border);
  border-radius: 6px;
}
.tdb-label {
  font-size: 12.5px;
  font-weight: 700;
  color: var(--rvs-text-main);
}
.tdb-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.tdb-pill {
  padding: 5px 12px;
  border-radius: 5px;
  border: 1px solid var(--rvs-border-strong);
  background: var(--rvs-bg-panel);
  color: var(--rvs-text-main);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.tdb-pill.active {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}

.tdm-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 13px;
}
@media (max-width: 820px) {
  .tdm-grid {
    grid-template-columns: 1fr;
  }
}

.tdm-card {
  background: var(--rvs-bg-panel);
  border: 1px solid var(--rvs-border);
  border-radius: 7px;
  padding: 13px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  cursor: pointer;
  transition: border-color 0.15s, box-shadow 0.15s;
}
.tdm-card:hover {
  border-color: var(--rvs-accent-bright, #2079fe);
}
.tdm-card.active {
  border: 2px solid var(--rvs-accent);
  box-shadow: 0 4px 14px rgba(1, 84, 208, 0.1);
}

.tc-top {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 8px;
}
.tc-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
}
.tc-title-row strong {
  font-size: 14.5px;
  color: var(--rvs-text-main);
}
.tc-badge {
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 7px;
  border-radius: 4px;
  background: var(--rvs-accent-soft);
  color: var(--rvs-accent);
  border: 1px solid var(--rvs-accent-border);
}
.tc-pos {
  font-size: 11.8px;
  color: var(--rvs-text-muted);
  margin-top: 2px;
}
.tc-check {
  font-size: 11.5px;
  font-weight: 800;
  color: var(--rvs-ok);
  background: var(--rvs-ok-bg);
  padding: 2px 8px;
  border-radius: 4px;
  white-space: nowrap;
}

/* 五阶色卡（复刻上传图片样式：上半色块 + 下半十六进制与明度角色） */
.tc-swatches {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 6px;
}
.tc-swatch {
  border-radius: 6px;
  overflow: hidden;
  border: 1px solid var(--rvs-border);
  background: var(--rvs-bg-sub);
}
.tcs-color {
  height: 36px;
}
.tcs-meta {
  padding: 4px 5px;
  display: flex;
  flex-direction: column;
  line-height: 1.25;
}
.tcs-meta code {
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  font-weight: 700;
  color: var(--rvs-text-main);
}
.tcs-meta span {
  font-size: 10px;
  color: var(--rvs-text-muted);
}

.tc-mini-ui {
  border: 1px solid;
  border-radius: 5px;
  overflow: hidden;
}
.tmu-topbar {
  height: 24px;
  padding: 0 8px;
  border-bottom: 1px solid;
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 10.5px;
  font-weight: 700;
}
.tmu-logo {
  color: #ffffff;
  font-size: 9px;
  padding: 1px 4px;
  border-radius: 2px;
}
.tmu-pill {
  margin-left: auto;
  font-size: 9.5px;
  padding: 1px 6px;
  border-radius: 3px;
  border: 1px solid;
}
.tmu-body {
  padding: 7px 8px;
  display: grid;
  grid-template-columns: 76px 1fr;
  gap: 8px;
  align-items: center;
}
.tmu-nav {
  font-size: 10.5px;
  font-weight: 700;
  padding: 4px 6px;
  border-left: 3px solid;
  border-radius: 3px;
}
.tmu-card {
  border: 1px solid;
  border-radius: 4px;
  padding: 5px 8px;
}
.tmu-bars {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.tmu-bar-row {
  display: grid;
  grid-template-columns: 52px 1fr;
  align-items: center;
  gap: 6px;
  font-size: 10px;
}
.tmu-bar-row i {
  display: block;
  height: 6px;
  border-radius: 3px;
}

.tc-note {
  font-size: 11.5px;
  color: var(--rvs-text-muted);
  line-height: 1.48;
}

.tdm-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding-top: 10px;
  border-top: 1px solid var(--rvs-border);
  font-size: 12.5px;
  color: var(--rvs-text-muted);
}
.tdm-foot strong {
  color: var(--rvs-text-main);
}
.tdm-done-btn {
  background: var(--rvs-accent);
  color: #ffffff;
  border: none;
  padding: 7px 18px;
  border-radius: 5px;
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
}
.tdm-done-btn:hover {
  background: var(--rvs-accent-hover);
}
</style>
