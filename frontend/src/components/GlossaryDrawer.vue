<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { useRoute } from 'vue-router'
import {
  CS_GLOSSARY,
  GLOSSARY_CATEGORIES,
  matchGlossaryEntry,
  scanCurrentPageGlossary,
  type GlossaryCategory,
  type GlossaryEntry,
  type PageGlossaryHit,
} from '../utils/csGlossary'
import { matchesSemanticSearch } from '../utils/semanticSearch'

const props = defineProps<{
  open: boolean
}>()

const emit = defineEmits<{
  (e: 'update:open', val: boolean): void
}>()

const route = useRoute()
const scopeMode = ref<'page' | 'all'>('page')
const searchQuery = ref('')
const activeCat = ref<'全部' | GlossaryCategory>('全部')
const highlightedId = ref<string>('')
const searchInputRef = ref<HTMLInputElement | null>(null)
const pageHits = ref<PageGlossaryHit[]>([])
const openedBySelection = ref(false)

// 页面划词/双击自动识别计算机术语并浮现小巧「查词典」胶囊
const selectionHit = ref<{
  entry: GlossaryEntry
  x: number
  y: number
} | null>(null)

const pageHitMap = computed(() => {
  const m = new Map<string, PageGlossaryHit>()
  for (const h of pageHits.value) {
    m.set(h.entry.id, h)
  }
  return m
})

function refreshPageScan() {
  pageHits.value = scanCurrentPageGlossary()
}

function glossaryMatchScore(item: GlossaryEntry, q: string): number {
  if (activeCat.value !== '全部' && item.category !== activeCat.value) return 0
  if (!q) return 1
  const headHay = [item.term, item.en, ...item.aliases].join(' ')
  if (matchesSemanticSearch(headHay, q)) return 2
  const bodyHay = `${item.plainDef} ${item.labNote}`.toLowerCase()
  const literalHit = q
    .split(/\s+/)
    .filter(Boolean)
    .every((tk) => bodyHay.includes(tk))
  return literalHit ? 1 : 0
}

function matchesSearchAndCat(item: GlossaryEntry, q: string): boolean {
  return glossaryMatchScore(item, q) > 0
}

const filteredEntries = computed<GlossaryEntry[]>(() => {
  const q = searchQuery.value.trim().toLowerCase()
  if (scopeMode.value === 'page') {
    const onPage = pageHits.value
      .map((h) => h.entry)
      .filter((item) => matchesSearchAndCat(item, q))
    if (!q) return onPage
    const seen = new Set(onPage.map((e) => e.id))
    const extraGlobal = CS_GLOSSARY.filter((item) => !seen.has(item.id) && glossaryMatchScore(item, q) >= 2)
    return [...onPage, ...extraGlobal].sort((a, b) => glossaryMatchScore(b, q) - glossaryMatchScore(a, q))
  }
  const matched = CS_GLOSSARY.filter((item) => matchesSearchAndCat(item, q))
  return q ? [...matched].sort((a, b) => glossaryMatchScore(b, q) - glossaryMatchScore(a, q)) : matched
})

const globalMatchCountWhenPageEmpty = computed(() => {
  if (scopeMode.value !== 'page' || filteredEntries.value.length > 0) return 0
  const q = searchQuery.value.trim().toLowerCase()
  return CS_GLOSSARY.filter((item) => matchesSearchAndCat(item, q)).length
})

watch(
  () => props.open,
  async (isOpen) => {
    if (isOpen) {
      stopActiveLocate()
      selectionHit.value = null
      refreshPageScan()
      if (!openedBySelection.value) {
        scopeMode.value = pageHits.value.length > 0 ? 'page' : 'all'
      }
      openedBySelection.value = false
      await nextTick()
      if (highlightedId.value) {
        const el = document.getElementById(`glossary-item-${highlightedId.value}`)
        el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
      }
    }
  },
)

watch(
  () => route.fullPath,
  async () => {
    stopActiveLocate()
    if (props.open) {
      await nextTick()
      window.setTimeout(() => refreshPageScan(), 150)
    }
  },
)

function openForEntry(entry: GlossaryEntry) {
  refreshPageScan()
  openedBySelection.value = true
  activeCat.value = '全部'
  searchQuery.value = ''
  scopeMode.value = pageHitMap.value.has(entry.id) ? 'page' : 'all'
  highlightedId.value = entry.id
  selectionHit.value = null
  emit('update:open', true)
  nextTick(() => {
    const el = document.getElementById(`glossary-item-${entry.id}`)
    el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  })
}

function openCurrentPageGlossary() {
  // 若当前用户在页面上正好选中了某个专业词，优先高亮该词
  const selTxt = window.getSelection()?.toString().trim() || ''
  const selEntry = selTxt.length >= 2 && selTxt.length <= 28 ? matchGlossaryEntry(selTxt) : null

  refreshPageScan()
  activeCat.value = '全部'
  searchQuery.value = ''
  scopeMode.value = pageHits.value.length > 0 ? 'page' : 'all'
  highlightedId.value = selEntry ? selEntry.id : (pageHits.value[0]?.entry.id || '')
  openedBySelection.value = true
  selectionHit.value = null

  if (!props.open) {
    emit('update:open', true)
  } else {
    nextTick(() => {
      if (highlightedId.value) {
        const el = document.getElementById(`glossary-item-${highlightedId.value}`)
        el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
      }
    })
  }
}

function isEditableTarget(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el) return false
  const tag = el.tagName?.toLowerCase()
  if (tag === 'input' || tag === 'textarea' || tag === 'select') return true
  if (el.isContentEditable) return true
  if (el.closest('.xterm')) return true
  return false
}

function handleKeydown(ev: KeyboardEvent) {
  // Esc 关闭定位追光框或关闭抽屉
  if (ev.key === 'Escape') {
    if (locateSession.value) {
      ev.preventDefault()
      stopActiveLocate()
      return
    }
    if (props.open) {
      ev.preventDefault()
      emit('update:open', false)
      return
    }
  }

  // 全局组合快捷键：Alt + D (Dictionary) 或 Ctrl + /
  const isAltD = ev.altKey && !ev.ctrlKey && !ev.metaKey && (ev.code === 'KeyD' || ev.key.toLowerCase() === 'd')
  const isCtrlSlash = (ev.ctrlKey || ev.metaKey) && !ev.altKey && ev.key === '/'
  // 非输入态单键快捷键：? (Shift + /)
  const isPlainQuestion =
    !ev.ctrlKey && !ev.altKey && !ev.metaKey && ev.key === '?' && !isEditableTarget(ev.target)

  if (isAltD || isCtrlSlash || isPlainQuestion) {
    ev.preventDefault()
    if (props.open && scopeMode.value === 'page') {
      emit('update:open', false)
    } else {
      openCurrentPageGlossary()
    }
  }
}

function handleDocumentMouseUp(ev: MouseEvent) {
  if (props.open) return
  const target = ev.target as HTMLElement | null
  if (target?.closest('.glossary-sel-pill') || target?.closest('.glossary-drawer-wrap')) return

  const sel = window.getSelection()
  const txt = sel ? sel.toString().trim() : ''
  if (!txt || txt.length < 2 || txt.length > 26) {
    selectionHit.value = null
    return
  }
  const hit = matchGlossaryEntry(txt)
  if (!hit) {
    selectionHit.value = null
    return
  }
  const x = Math.min(window.innerWidth - 220, Math.max(12, ev.clientX - 40))
  const y = Math.max(12, ev.clientY - 40)
  selectionHit.value = { entry: hit, x, y }
}

interface LocateTargetHit {
  el: Element
  matchedToken: string
  viaAttr: boolean
}

const locateSession = ref<{
  entry: GlossaryEntry
  targets: LocateTargetHit[]
  currentIndex: number
} | null>(null)

const spotlightRect = ref<{
  top: number
  left: number
  width: number
  height: number
  tagAbove: boolean
  visible: boolean
} | null>(null)

const locatePulseKey = ref(0)
let trackRafId: number | null = null

function isElementVisiblyRendered(el: Element): boolean {
  if (el.closest('.glossary-drawer-wrap') || el.closest('.glossary-locator-hud')) return false
  const rect = el.getBoundingClientRect()
  if (rect.width < 2 || rect.height < 2) return false
  const st = window.getComputedStyle(el)
  if (st.display === 'none' || st.visibility === 'hidden' || Number(st.opacity) === 0) return false
  return true
}

function syncSpotlightPosition() {
  const sess = locateSession.value
  if (!sess || !sess.targets.length) {
    spotlightRect.value = null
    return
  }
  const cur = sess.targets[sess.currentIndex]
  if (!cur || !document.body.contains(cur.el)) {
    spotlightRect.value = null
    return
  }
  const r = cur.el.getBoundingClientRect()
  const padX = 6
  const padY = 4
  const top = r.top - padY
  const left = r.left - padX
  const width = Math.max(24, r.width + padX * 2)
  const height = Math.max(20, r.height + padY * 2)
  const visible =
    r.bottom > 0 && r.top < window.innerHeight && r.right > 0 && r.left < window.innerWidth
  spotlightRect.value = {
    top,
    left,
    width,
    height,
    tagAbove: top > 38,
    visible,
  }
}

function scheduleSpotlightSync() {
  if (trackRafId !== null) cancelAnimationFrame(trackRafId)
  trackRafId = requestAnimationFrame(() => {
    trackRafId = null
    syncSpotlightPosition()
  })
}

function stopActiveLocate() {
  locateSession.value = null
  spotlightRect.value = null
  if (trackRafId !== null) {
    cancelAnimationFrame(trackRafId)
    trackRafId = null
  }
}

function tokenMatchesText(text: string, token: string): boolean {
  const tk = token.trim()
  if (!tk) return false
  if (/^[a-z0-9_]+$/i.test(tk) && tk.length <= 4) {
    const esc = tk.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    return new RegExp(`\\b${esc}\\b`, 'i').test(text)
  }
  return text.toLowerCase().includes(tk.toLowerCase())
}

function collectTermTargetsOnPage(entry: GlossaryEntry): LocateTargetHit[] {
  const hit = pageHitMap.value.get(entry.id)
  const rawTokens = hit?.matchedTokens?.length
    ? hit.matchedTokens
    : [entry.term.split('（')[0].trim(), ...entry.aliases]
  const tokens = Array.from(new Set(rawTokens.map((t) => t.trim()).filter((t) => t.length >= 2)))

  const ws = (document.querySelector('.rvs-workspace') as HTMLElement | null) || document.body
  const selector =
    'h1, h2, h3, h4, th, td, dt, dd, label, strong, b, em, code, button, a, small, span, p, li, summary, text, tspan, div'
  const nodes = Array.from(ws.querySelectorAll(selector))

  const rawMatches: Array<LocateTargetHit & { textLen: number }> = []

  for (const el of nodes) {
    if (!isElementVisiblyRendered(el)) continue
    const isSvgText = el.tagName.toLowerCase() === 'text' || el.tagName.toLowerCase() === 'tspan'
    if (isSvgText && el.tagName.toLowerCase() === 'text' && el.querySelector('tspan')) {
      // 若 SVG text 含子 tspan，由更精确的子节点或自身匹配
    }
    const rawTxt = isSvgText
      ? (el.textContent || '').trim()
      : ((el as HTMLElement).innerText || el.textContent || '').trim()
    if (!rawTxt || rawTxt.length > 180) continue
    // 跳过包含大量块级子元素的宽泛外层 div，确保框在紧凑词组本身
    if (el.tagName.toLowerCase() === 'div' && el.children.length > 3) continue

    for (const tok of tokens) {
      if (tokenMatchesText(rawTxt, tok)) {
        rawMatches.push({ el, matchedToken: tok, viaAttr: false, textLen: rawTxt.length })
        break
      }
    }
  }

  // 若正文与 SVG 均未命中（例如词条来自按钮 title 或悬停说明胶囊 data-hover-tip），回退匹配携带该属性的可见控件
  if (rawMatches.length === 0) {
    const attrNodes = Array.from(
      ws.querySelectorAll('[data-hover-tip], [title], input[placeholder], textarea[placeholder]'),
    )
    for (const el of attrNodes) {
      if (!isElementVisiblyRendered(el)) continue
      const combined = [
        el.getAttribute('data-hover-tip') || '',
        el.getAttribute('title') || '',
        el.getAttribute('placeholder') || '',
      ]
        .join(' ')
        .toLowerCase()
      for (const tok of tokens) {
        if (tokenMatchesText(combined, tok)) {
          rawMatches.push({ el, matchedToken: tok, viaAttr: true, textLen: combined.length })
          break
        }
      }
    }
  }

  // 过滤祖先/后代重复命中：若父元素与子元素同时命中，仅保留最紧凑的内层子元素
  const filtered = rawMatches.filter(
    (cand, i) =>
      !rawMatches.some(
        (other, j) =>
          i !== j &&
          cand.el !== other.el &&
          cand.el.contains(other.el),
      ),
  )

  // 按页面从上到下、从左到右阅读顺序排列，并去重相同坐标重叠节点
  filtered.sort((a, b) => {
    const ra = a.el.getBoundingClientRect()
    const rb = b.el.getBoundingClientRect()
    if (Math.abs(ra.top - rb.top) > 8) return ra.top - rb.top
    return ra.left - rb.left
  })

  const deduped: LocateTargetHit[] = []
  for (const item of filtered) {
    const r = item.el.getBoundingClientRect()
    const dup = deduped.some((prev) => {
      const pr = prev.el.getBoundingClientRect()
      return Math.abs(pr.top - r.top) < 4 && Math.abs(pr.left - r.left) < 6
    })
    if (!dup) {
      deduped.push({ el: item.el, matchedToken: item.matchedToken, viaAttr: item.viaAttr })
    }
  }
  return deduped
}

function focusLocateIndex(idx: number) {
  const sess = locateSession.value
  if (!sess || !sess.targets.length) return
  const total = sess.targets.length
  const nextIdx = ((idx % total) + total) % total
  sess.currentIndex = nextIdx
  locatePulseKey.value += 1
  const target = sess.targets[nextIdx]
  target.el.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' })
  syncSpotlightPosition()
  // 平滑滚动过程中连续同步多次追光框位置，确保滚动停稳后零偏移
  for (const delay of [80, 180, 320, 480]) {
    window.setTimeout(() => syncSpotlightPosition(), delay)
  }
}

/**
 * 在当前主界面中定位并叠加高对比脉冲追光框（自动收起右侧遮挡抽屉，支持多处切换与一键返回词典）
 */
function locateTermOnPage(entry: GlossaryEntry) {
  highlightedId.value = entry.id
  const targets = collectTermTargetsOnPage(entry)
  if (targets.length === 0) return

  // 先关闭右侧 445px 全高词典抽屉与灰色遮罩，避免遮挡右侧图表/表格中的目标词
  emit('update:open', false)

  nextTick(() => {
    locateSession.value = {
      entry,
      targets,
      currentIndex: 0,
    }
    focusLocateIndex(0)
  })
}

function reopenDrawerFromLocator() {
  const entry = locateSession.value?.entry
  stopActiveLocate()
  if (entry) {
    openForEntry(entry)
  } else {
    emit('update:open', true)
  }
}

onMounted(() => {
  document.addEventListener('mouseup', handleDocumentMouseUp)
  window.addEventListener('keydown', handleKeydown)
  window.addEventListener('scroll', scheduleSpotlightSync, true)
  window.addEventListener('resize', scheduleSpotlightSync)
})

onUnmounted(() => {
  document.removeEventListener('mouseup', handleDocumentMouseUp)
  window.removeEventListener('keydown', handleKeydown)
  window.removeEventListener('scroll', scheduleSpotlightSync, true)
  window.removeEventListener('resize', scheduleSpotlightSync)
  stopActiveLocate()
})

defineExpose({
  openForEntry,
  openCurrentPageGlossary,
})
</script>

<template>
  <div>
    <!-- 页面划词/双击命中专有名词时的轻量快捷查词气泡 -->
    <button
      v-if="selectionHit && !open"
      type="button"
      class="glossary-sel-pill"
      :style="{ left: `${selectionHit.x}px`, top: `${selectionHit.y}px` }"
      @mousedown.prevent
      @click="openForEntry(selectionHit.entry)"
    >
      查词典：{{ selectionHit.entry.term.split('（')[0] }}
    </button>

    <!-- 右侧非阻塞滑出式「当前界面识别 + 全库计算机术语词典」速查面板 -->
    <div v-if="open" class="glossary-backdrop" @click.self="emit('update:open', false)">
      <aside class="glossary-drawer-wrap">
        <div class="gd-head">
          <div>
            <h3>实时系统与体系结构词典</h3>
            <p class="gd-shortcut-tip">
              快捷键 <kbd>Alt+D</kbd> / <kbd>Ctrl+/</kbd> / <kbd>?</kbd> 一键弹出当前界面词条 · <kbd>Esc</kbd> 关闭
            </p>
          </div>
          <button type="button" class="gd-close" @click="emit('update:open', false)">✕</button>
        </div>

        <div class="gd-controls">
          <!-- 顶部一级切换：当前界面已出现词条 vs 全库全部词条 -->
          <div class="gd-scope-bar">
            <button
              type="button"
              class="gds-btn"
              :class="{ active: scopeMode === 'page' }"
              @click="refreshPageScan(); scopeMode = 'page'"
            >
              当前界面词条 ({{ pageHits.length }})
            </button>
            <button
              type="button"
              class="gds-btn"
              :class="{ active: scopeMode === 'all' }"
              @click="scopeMode = 'all'"
            >
              全库完整词典 ({{ CS_GLOSSARY.length }})
            </button>
            <button
              v-if="scopeMode === 'page'"
              type="button"
              class="gds-rescan"
              title="展开页面折叠面板或切换子标签后，重新扫描当前屏幕上的术语"
              @click="refreshPageScan()"
            >
              重扫本页
            </button>
          </div>

          <div class="gd-search-row">
            <input
              ref="searchInputRef"
              v-model="searchQuery"
              type="text"
              :placeholder="
                scopeMode === 'page'
                  ? '在当前界面词条中过滤，或输入任意词检索...'
                  : '检索全部术语，如：WCET、截止时限、LLC、MSHR、行缓冲、TLB...'
              "
            />
            <button
              v-if="searchQuery"
              type="button"
              class="gd-clear"
              @click="searchQuery = ''; highlightedId = ''"
            >
              清空
            </button>
          </div>

          <div class="gd-cats">
            <button
              v-for="cat in GLOSSARY_CATEGORIES"
              :key="cat"
              type="button"
              :class="{ active: activeCat === cat }"
              @click="activeCat = cat"
            >
              {{ cat }}
            </button>
          </div>
        </div>

        <div class="gd-list">
          <div v-if="filteredEntries.length === 0" class="gd-empty">
            <template v-if="scopeMode === 'page' && globalMatchCountWhenPageEmpty > 0">
              <p>当前界面词条中未找到对应项，全库词典中共有 <strong>{{ globalMatchCountWhenPageEmpty }}</strong> 条匹配：</p>
              <button type="button" class="btn-switch-all" @click="scopeMode = 'all'">
                切换至全库查看匹配词条
              </button>
            </template>
            <template v-else>
              未找到匹配「{{ searchQuery }}」的词条，请尝试缩短关键字（如 LLC、TLB、步长、WCET）。
            </template>
          </div>

          <div
            v-for="item in filteredEntries"
            :id="`glossary-item-${item.id}`"
            :key="item.id"
            class="gd-item"
            :class="{
              highlighted: highlightedId === item.id,
              'on-page': pageHitMap.has(item.id),
            }"
            @click="highlightedId = highlightedId === item.id ? '' : item.id"
          >
            <div class="gdi-top">
              <strong>{{ item.term }}</strong>
              <span class="gdi-cat">{{ item.category }}</span>
            </div>
            <div class="gdi-en">{{ item.en }}</div>

            <!-- 若该词条出现在当前页面上，展示本页命中词与一键定位按钮 -->
            <div v-if="pageHitMap.has(item.id)" class="gdi-hit-bar">
              <span class="ghb-tags">
                本页出现：<code>{{ pageHitMap.get(item.id)?.matchedTokens.join(' / ') }}</code>
              </span>
              <button
                type="button"
                class="btn-locate"
                title="滚动并高亮当前界面中出现该词的位置"
                @click.stop="locateTermOnPage(item)"
              >
                定位本页
              </button>
            </div>

            <p class="gdi-def">{{ item.plainDef }}</p>
            <div class="gdi-note">
              <span>工程提示：</span>{{ item.labNote }}
            </div>
          </div>
        </div>
      </aside>
    </div>

    <!-- 点击「定位本页」后的非遮挡高对比脉冲追光框 + 指示标签 + 底部浮动切换条 -->
    <template v-if="locateSession && !open">
      <div
        v-if="spotlightRect && spotlightRect.visible"
        :key="'sp-' + locatePulseKey"
        class="glossary-spotlight-ring"
        :style="{
          top: `${spotlightRect.top}px`,
          left: `${spotlightRect.left}px`,
          width: `${spotlightRect.width}px`,
          height: `${spotlightRect.height}px`,
        }"
      >
        <span
          class="gsr-callout-tag"
          :class="spotlightRect.tagAbove ? 'above' : 'below'"
        >
          📍 {{ locateSession.targets[locateSession.currentIndex]?.matchedToken }}
          <template v-if="locateSession.targets[locateSession.currentIndex]?.viaAttr">
            (悬停说明)
          </template>
          · {{ locateSession.currentIndex + 1 }}/{{ locateSession.targets.length }}
        </span>
      </div>

      <div class="glossary-locator-hud">
        <div class="glh-info">
          <span class="glh-badge">词条定位</span>
          <strong>{{ locateSession.entry.term.split('（')[0] }}</strong>
          <span class="glh-count">
            第 {{ locateSession.currentIndex + 1 }} / {{ locateSession.targets.length }} 处
          </span>
        </div>
        <div class="glh-actions">
          <template v-if="locateSession.targets.length > 1">
            <button
              type="button"
              class="glh-btn"
              title="跳转到页面上一处出现位置"
              @click="focusLocateIndex(locateSession.currentIndex - 1)"
            >
              ◀ 上一处
            </button>
            <button
              type="button"
              class="glh-btn primary"
              title="跳转到页面下一处出现位置"
              @click="focusLocateIndex(locateSession.currentIndex + 1)"
            >
              下一处 ▶
            </button>
          </template>
          <button
            type="button"
            class="glh-btn"
            title="重新展开术语词典抽屉"
            @click="reopenDrawerFromLocator"
          >
            返回词典
          </button>
          <button
            type="button"
            class="glh-close"
            title="关闭定位高亮 (Esc)"
            @click="stopActiveLocate"
          >
            ✕
          </button>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.glossary-sel-pill {
  position: fixed;
  z-index: 3200;
  background: var(--rvs-accent);
  color: #ffffff;
  border: 1px solid #213e4d;
  border-radius: 3px;
  padding: 4px 10px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  box-shadow: 0 3px 10px rgba(15, 23, 42, 0.22);
}

.glossary-sel-pill:hover {
  background: var(--rvs-accent-hover);
}

.glossary-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.18);
  z-index: 3100;
  display: flex;
  justify-content: flex-end;
}

.glossary-drawer-wrap {
  width: 445px;
  max-width: 94vw;
  height: 100vh;
  background: #f7f9fb;
  border-left: 1px solid #b8c3d1;
  box-shadow: -4px 0 18px rgba(15, 23, 42, 0.14);
  display: flex;
  flex-direction: column;
}

.gd-head {
  background: #232e3a;
  color: #f1f5f9;
  padding: 11px 15px;
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
}

.gd-head h3 {
  margin: 0;
  font-size: 14.5px;
  font-weight: 700;
  color: #ffffff;
}

.gd-shortcut-tip {
  margin: 4px 0 0 0;
  font-size: 11px;
  color: #cbd5e1;
  line-height: 1.45;
}

.gd-shortcut-tip kbd {
  background: rgba(255, 255, 255, 0.14);
  border: 1px solid rgba(255, 255, 255, 0.28);
  border-radius: 2px;
  padding: 0 4px;
  font-family: 'Consolas', monospace;
  font-size: 10.5px;
  color: #f8fafc;
}

.gd-close {
  background: none;
  border: none;
  color: #cbd5e1;
  font-size: 16px;
  cursor: pointer;
  padding: 2px 4px;
}

.gd-close:hover {
  color: #ffffff;
}

.gd-controls {
  padding: 10px 14px;
  background: #edf1f6;
  border-bottom: 1px solid #cfd7e3;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.gd-scope-bar {
  display: flex;
  gap: 6px;
  align-items: center;
}

.gds-btn {
  flex: 1;
  background: #ffffff;
  border: 1px solid #c2cdd9;
  color: #334155;
  padding: 5px 8px;
  border-radius: 2px;
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}

.gds-btn.active {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}

.gds-rescan {
  background: #f8fafc;
  border: 1px solid #bcc7d4;
  color: var(--rvs-accent);
  padding: 5px 8px;
  border-radius: 2px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}

.gds-rescan:hover {
  background: #e2ebf1;
}

.gd-search-row {
  display: flex;
  gap: 6px;
}

.gd-search-row input {
  flex: 1;
  padding: 6px 10px;
  border: 1px solid #bcc6d4;
  border-radius: 2px;
  font-size: 12.5px;
  background: #ffffff;
  color: #0f172a;
}

.gd-clear {
  background: #ffffff;
  border: 1px solid #bcc6d4;
  color: #475569;
  padding: 0 9px;
  border-radius: 2px;
  font-size: 11.5px;
  cursor: pointer;
}

.gd-cats {
  display: flex;
  gap: 5px;
  flex-wrap: wrap;
}

.gd-cats button {
  background: #ffffff;
  border: 1px solid #c4cdd9;
  color: #364152;
  padding: 3px 7px;
  border-radius: 2px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}

.gd-cats button.active {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
}

.gd-list {
  flex: 1;
  overflow-y: auto;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.gd-empty {
  padding: 20px 12px;
  text-align: center;
  font-size: 12.2px;
  color: #566473;
  background: #ffffff;
  border: 1px dashed #cbd5e1;
  border-radius: 2px;
}

.btn-switch-all {
  margin-top: 8px;
  background: var(--rvs-accent);
  border: 1px solid var(--rvs-accent);
  color: #ffffff;
  padding: 5px 12px;
  border-radius: 2px;
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
}

.gd-item {
  background: #ffffff;
  border: 1px solid #cfd7e3;
  border-left: 3px solid #4d6b7d;
  border-radius: 2px;
  padding: 9px 11px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  cursor: pointer;
}

.gd-item.on-page {
  border-left-color: #386b5e;
}

.gd-item.highlighted {
  border-color: var(--rvs-accent);
  border-left: 4px solid var(--rvs-accent);
  background: #f2f7fa;
}

.gdi-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}

.gdi-top strong {
  font-size: 12.8px;
  color: #0f172a;
}

.gdi-cat {
  font-size: 10.5px;
  color: #526071;
  background: #edf1f6;
  padding: 1px 6px;
  border-radius: 2px;
  white-space: nowrap;
}

.gdi-en {
  font-family: 'Consolas', monospace;
  font-size: 11px;
  color: #64748b;
}

.gdi-hit-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
  background: #eef6f3;
  border: 1px solid #cbe0d9;
  padding: 2px 7px;
  border-radius: 2px;
  margin: 2px 0;
}

.ghb-tags {
  font-size: 10.8px;
  color: #28564a;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ghb-tags code {
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-weight: 700;
}

.btn-locate {
  background: #ffffff;
  border: 1px solid #9fc3b7;
  color: #255447;
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 2px;
  cursor: pointer;
  flex-shrink: 0;
}

.btn-locate:hover {
  background: #386b5e;
  border-color: #386b5e;
  color: #ffffff;
}

.gdi-def {
  margin: 2px 0 0 0;
  font-size: 12px;
  color: #1f2937;
  line-height: 1.52;
}

.gdi-note {
  margin-top: 2px;
  padding-top: 5px;
  border-top: 1px dashed #e2e8f0;
  font-size: 11.5px;
  color: #475569;
  line-height: 1.48;
}

.gdi-note span {
  font-weight: 700;
  color: var(--rvs-accent);
}

/* ===== 定位本页：高对比琥珀金脉冲追光框 + 指示标签 + 底部轻量导航条 ===== */
@keyframes glossarySpotlightPulse {
  0% {
    transform: scale(1.08);
    box-shadow:
      0 0 0 0 rgba(217, 119, 6, 0.58),
      0 0 0 5px rgba(251, 191, 36, 0.28);
  }
  55% {
    transform: scale(1);
    box-shadow:
      0 0 0 8px rgba(217, 119, 6, 0),
      0 0 0 4px rgba(251, 191, 36, 0.34);
  }
  100% {
    transform: scale(1);
    box-shadow:
      0 0 0 0 rgba(217, 119, 6, 0),
      0 0 0 4px rgba(251, 191, 36, 0.28);
  }
}

.glossary-spotlight-ring {
  position: fixed;
  z-index: 3300;
  pointer-events: none;
  border: 2.5px solid #d97706;
  border-radius: 5px;
  background: rgba(254, 243, 199, 0.26);
  box-shadow: 0 0 0 4px rgba(251, 191, 36, 0.28);
  animation: glossarySpotlightPulse 0.95s ease-out 2;
}

.gsr-callout-tag {
  position: absolute;
  left: -2px;
  white-space: nowrap;
  background: #b45309;
  color: #ffffff;
  font-size: 11px;
  font-weight: 700;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
  padding: 2px 8px;
  border-radius: 3px;
  box-shadow: 0 3px 10px rgba(15, 23, 42, 0.22);
}

.gsr-callout-tag.above {
  bottom: calc(100% + 5px);
}

.gsr-callout-tag.below {
  top: calc(100% + 5px);
}

.glossary-locator-hud {
  position: fixed;
  right: 20px;
  bottom: 18px;
  z-index: 3350;
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  background: #1e293b;
  color: #f8fafc;
  border: 1px solid #475569;
  border-left: 4px solid #f59e0b;
  border-radius: 6px;
  padding: 8px 12px;
  box-shadow: 0 8px 24px rgba(15, 23, 42, 0.28);
}

.glh-info {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 12px;
}

.glh-badge {
  background: rgba(245, 158, 11, 0.2);
  color: #fbbf24;
  border: 1px solid rgba(245, 158, 11, 0.45);
  padding: 1px 6px;
  border-radius: 3px;
  font-size: 10.5px;
  font-weight: 700;
}

.glh-info strong {
  color: #ffffff;
  font-size: 12.5px;
}

.glh-count {
  color: #cbd5e1;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-size: 11.5px;
}

.glh-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}

.glh-btn {
  background: #334155;
  color: #f1f5f9;
  border: 1px solid #475569;
  border-radius: 4px;
  padding: 3.5px 9px;
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
}

.glh-btn:hover {
  background: #475569;
}

.glh-btn.primary {
  background: #d97706;
  border-color: #f59e0b;
  color: #ffffff;
}

.glh-btn.primary:hover {
  background: #b45309;
}

.glh-close {
  background: transparent;
  border: none;
  color: #94a3b8;
  font-size: 14px;
  cursor: pointer;
  padding: 2px 5px;
}

.glh-close:hover {
  color: #ffffff;
}
</style>
