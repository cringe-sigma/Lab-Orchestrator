<script setup lang="ts">
import { ref, computed, nextTick, onMounted, onUnmounted } from 'vue'
import {
  bookingApi,
  boardApi,
  authApi,
  type BoardData,
  type ScheduleSlot,
  type PeerUser,
} from '../api/client'
import { useUserStore } from '../store'

const userStore = useUserStore()
const boards = ref<BoardData[]>([])
const slots = ref<ScheduleSlot[]>([])
const peers = ref<PeerUser[]>([])
const errorBanner = ref('')

// 扩展时间轴：前日 23:00 (-1h) + 当天 00:00..24:00 (24h) + 次日 00:00..01:00 (+1h) = 共 26 小时 / 52 个半小时格
// 默认视口精准对齐在「当天 00:00 – 24:00」，向左滑动 1 小时查看前日 23:00–24:00，向右滑动 1 小时查看次日 00:00–01:00
const PRE_ADJ_HOURS = 1
const POST_ADJ_HOURS = 1
const EXT_TOTAL_HOURS = 24 + PRE_ADJ_HOURS + POST_ADJ_HOURS // 26h
const TOTAL_EXT_HALF_SLOTS = EXT_TOTAL_HOURS * 2 // 52 half-hour cells
const BOARD_COL_WIDTH = 152

// hourOffset: -1 (前日23:00), 0..23 (当天00:00..23:00), 24 (次日00:00)
const EXT_HOUR_OFFSETS = Array.from({ length: EXT_TOTAL_HOURS }, (_, idx) => idx - PRE_ADJ_HOURS)
const WEEKDAY_NAMES = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']

function formatLocalDate(d: Date): string {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

function parseLocalDate(ymd: string): Date {
  const [y, m, d] = ymd.split('-').map(Number)
  return new Date(y || 2026, (m || 1) - 1, d || 1, 0, 0, 0, 0)
}

const todayStr = ref(formatLocalDate(new Date()))
const selectedDateStr = ref(formatLocalDate(new Date()))

const selectedDateObj = computed(() => parseLocalDate(selectedDateStr.value))
const isViewingToday = computed(() => selectedDateStr.value === todayStr.value)

const prevDayShort = computed(() => {
  const d = new Date(selectedDateObj.value.getTime() - 86400000)
  return `${d.getMonth() + 1}/${d.getDate()}`
})
const nextDayShort = computed(() => {
  const d = new Date(selectedDateObj.value.getTime() + 86400000)
  return `${d.getMonth() + 1}/${d.getDate()}`
})

const selectedDateDisplay = computed(() => {
  const d = selectedDateObj.value
  const wk = WEEKDAY_NAMES[d.getDay()]
  return `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日 ${wk}`
})

// 26h 扩展窗口起止毫秒时间戳：[前日 23:00, 次日 01:00]
const dayStartMs = computed(() => selectedDateObj.value.getTime())
const dayEndMs = computed(() => dayStartMs.value + 86400000)
const windowStartMs = computed(() => dayStartMs.value - PRE_ADJ_HOURS * 3600000)
const windowSpanMs = EXT_TOTAL_HOURS * 3600000 // 93,600,000 ms (26h)
const windowEndMs = computed(() => windowStartMs.value + windowSpanMs)

// 视口宽度与横向滑动状态
const timelineWrapRef = ref<HTMLElement | null>(null)
const wrapClientWidth = ref<number>(1200)
const currentScrollLeft = ref<number>(0)
let resizeObs: ResizeObserver | null = null

const visibleDayWidthPx = computed(() =>
  Math.max(840, wrapClientWidth.value - BOARD_COL_WIDTH),
)
const oneHourPx = computed(() => visibleDayWidthPx.value / 24)
const trackTotalPx = computed(() => Math.round(oneHourPx.value * EXT_TOTAL_HOURS))

const activeSlideZone = computed<'prev' | 'day' | 'next'>(() => {
  const hPx = oneHourPx.value
  if (hPx <= 1) return 'day'
  if (currentScrollLeft.value < hPx * 0.45) return 'prev'
  if (currentScrollLeft.value > hPx * 1.55) return 'next'
  return 'day'
})

function scrollToZone(zone: 'prev' | 'day' | 'next', smooth = true) {
  const el = timelineWrapRef.value
  if (!el) return
  const targetLeft =
    zone === 'prev' ? 0 : zone === 'next' ? Math.round(oneHourPx.value * 2) : Math.round(oneHourPx.value)
  el.scrollTo({ left: targetLeft, behavior: smooth ? 'smooth' : 'auto' })
  currentScrollLeft.value = targetLeft
}

function onTimelineScroll() {
  if (timelineWrapRef.value) {
    currentScrollLeft.value = timelineWrapRef.value.scrollLeft
  }
}

// 鼠标滚轮横向滑动支持：在刻度尺上滚轮、按住 Shift+滚轮或触控板横滑均可平滑查看前后相邻 1 小时
function onTimelineWheel(ev: WheelEvent) {
  const el = timelineWrapRef.value
  if (!el) return
  if (Math.abs(ev.deltaX) > 0) return // 原生触控板横滑直接放行
  if (ev.shiftKey || (ev.target as HTMLElement | null)?.closest('.ht-ruler-row')) {
    ev.preventDefault()
    el.scrollLeft += ev.deltaY * 0.65
    currentScrollLeft.value = el.scrollLeft
  }
}

// 统计跨前日午夜 (00:00) 与跨次日午夜 (24:00) 的预约数量
const prevCrossCount = computed(() => {
  const ds = dayStartMs.value
  const ws = windowStartMs.value
  return slots.value.filter((s) => {
    const st = new Date(s.start).getTime()
    const ed = new Date(s.end).getTime()
    return (st < ds && ed > ds) || (ed > ws && st < ds)
  }).length
})

const nextCrossCount = computed(() => {
  const de = dayEndMs.value
  const we = windowEndMs.value
  return slots.value.filter((s) => {
    const st = new Date(s.start).getTime()
    const ed = new Date(s.end).getTime()
    return (st < de && ed > de) || (st < we && ed > de)
  }).length
})

// 围绕当前选中日期的所属自然周 7 天快捷切换条
const weekQuickDays = computed(() => {
  const base = new Date(selectedDateObj.value)
  const dow = base.getDay() || 7
  base.setDate(base.getDate() - dow + 1)
  return Array.from({ length: 7 }, (_, i) => {
    const dt = new Date(base.getTime() + i * 86400000)
    const ymd = formatLocalDate(dt)
    return {
      ymd,
      wk: WEEKDAY_NAMES[dt.getDay()],
      md: `${dt.getMonth() + 1}/${dt.getDate()}`,
      isToday: ymd === todayStr.value,
      isSelected: ymd === selectedDateStr.value,
    }
  })
})

// 当前实时时刻指针（按真实时间戳在 26h 扩展窗口内定位）
const nowEpochMs = ref(Date.now())
let clockTimer: ReturnType<typeof setInterval> | null = null

const nowInWindow = computed(
  () => nowEpochMs.value >= windowStartMs.value && nowEpochMs.value <= windowEndMs.value,
)
const nowPct = computed(() =>
  Number((((nowEpochMs.value - windowStartMs.value) / windowSpanMs) * 100).toFixed(3)),
)
const nowClockLabel = computed(() => {
  const d = new Date(nowEpochMs.value)
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
})

// 横向拖拽或点击选时段支持（覆盖全部 52 个半小时格，可直接跨午夜拖选创建跨天预约！）
const dragBoardId = ref<number | null>(null)
const dragStartSlot = ref<number | null>(null)
const dragEndSlot = ref<number | null>(null)

// 新建快捷预约弹窗
const showForm = ref(false)
const bookBoard = ref(0)
const bookDay = ref('')
const bookHour = ref(0)
const bookMin = ref(0)
const bookDurationMin = ref(60)
const bookTitle = ref('')

// 预约详情 / 共享 / 取消弹窗
const activeSlot = ref<ScheduleSlot | null>(null)
const selectedShareUserId = ref<number>(0)

function formatHourRulerLabel(hourOffset: number): string {
  if (hourOffset === -1) return '前23–24'
  if (hourOffset === 24) return '次00–01'
  if (hourOffset % 6 === 0) return `${String(hourOffset).padStart(2, '0')}:00`
  return String(hourOffset).padStart(2, '0')
}

function extSlotIdxToMeta(extIdx: number): {
  startMs: number
  endMs: number
  isAdjPrev: boolean
  isAdjNext: boolean
  isMidnightLeft: boolean
  rangeLabel: string
} {
  const startMs = windowStartMs.value + extIdx * 30 * 60000
  const endMs = startMs + 30 * 60000
  const isAdjPrev = extIdx < PRE_ADJ_HOURS * 2
  const isAdjNext = extIdx >= (24 + PRE_ADJ_HOURS) * 2
  const isMidnightLeft = extIdx === PRE_ADJ_HOURS * 2 || extIdx === (24 + PRE_ADJ_HOURS) * 2

  const fmtPoint = (ms: number, isEnd = false) => {
    const d = new Date(ms)
    const hm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
    if (ms < dayStartMs.value) return `前日(${prevDayShort.value}) ${hm}`
    if (isEnd && ms === dayEndMs.value) return '24:00'
    if (ms > dayEndMs.value || (ms === dayEndMs.value && !isEnd)) {
      return `次日(${nextDayShort.value}) ${hm}`
    }
    return hm
  }

  return {
    startMs,
    endMs,
    isAdjPrev,
    isAdjNext,
    isMidnightLeft,
    rangeLabel: `${fmtPoint(startMs, false)}–${fmtPoint(endMs, true)}`,
  }
}

function shiftDay(deltaDays: number) {
  const d = new Date(selectedDateObj.value)
  d.setDate(d.getDate() + deltaDays)
  selectedDateStr.value = formatLocalDate(d)
  loadDaySlots()
  nextTick(() => scrollToZone('day', false))
}

function jumpToday() {
  todayStr.value = formatLocalDate(new Date())
  selectedDateStr.value = todayStr.value
  loadDaySlots()
  nextTick(() => scrollToZone('day', true))
}

function pickDate(ymd: string) {
  if (!ymd) return
  selectedDateStr.value = ymd
  loadDaySlots()
  nextTick(() => scrollToZone('day', false))
}

async function loadDaySlots() {
  errorBanner.value = ''
  try {
    // 拉取选中当天及前后各 1 天完整数据，精准渲染跨午夜预约与前后相邻 1 小时缓冲段
    const prev = new Date(selectedDateObj.value.getTime() - 86400000)
    const res = await bookingApi.schedule(formatLocalDate(prev), 3)
    slots.value = res.data.slots
  } catch (err: any) {
    errorBanner.value = `加载排期数据失败：${err.response?.data?.detail || err.message}`
  }
}

interface PlacedBookingBar {
  slot: ScheduleSlot
  leftPct: number
  widthPct: number
  isMine: boolean
  isCrossDay: boolean
  crossesPrev: boolean
  crossesNext: boolean
  timeText: string
}

// 计算某块开发板在「前日 23:00 ~ 当日 00:00..24:00 ~ 次日 01:00」(26h) 内的连续预约色带
function boardBookingBars(boardId: number): PlacedBookingBar[] {
  const ws = windowStartMs.value
  const we = windowEndMs.value
  const ds = dayStartMs.value
  const de = dayEndMs.value
  const out: PlacedBookingBar[] = []

  for (const s of slots.value) {
    if (s.board_id !== boardId) continue
    const st = new Date(s.start).getTime()
    const ed = new Date(s.end).getTime()
    if (ed <= ws || st >= we) continue

    const clampStart = Math.max(ws, st)
    const clampEnd = Math.min(we, ed)
    const leftPct = ((clampStart - ws) / windowSpanMs) * 100
    const widthPct = Math.max(1.1, ((clampEnd - clampStart) / windowSpanMs) * 100)

    const crossesPrev = st < ds && ed > ds
    const crossesNext = st < de && ed > de
    const isCrossDay = crossesPrev || crossesNext || st < ds || ed > de

    const fmtRealHm = (ms: number, isEnd = false) => {
      const d = new Date(ms)
      const hm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
      if (ms < ds) return `前日${hm}`
      if (isEnd && ms === de) return '24:00'
      if (ms > de) return `次日${hm}`
      return hm
    }

    out.push({
      slot: s,
      leftPct: Number(leftPct.toFixed(3)),
      widthPct: Number(widthPct.toFixed(3)),
      isMine: s.user_id === userStore.userInfo?.id,
      isCrossDay,
      crossesPrev,
      crossesNext,
      timeText: `${fmtRealHm(st, false)}–${fmtRealHm(ed, true)}`,
    })
  }
  return out
}

function findBookingAtHalfSlot(boardId: number, extIdx: number): ScheduleSlot | undefined {
  const cellStart = windowStartMs.value + extIdx * 30 * 60000
  const cellEnd = cellStart + 30 * 60000
  return slots.value.find(
    (s) =>
      s.board_id === boardId &&
      new Date(s.start).getTime() < cellEnd &&
      new Date(s.end).getTime() > cellStart,
  )
}

function isDragSelected(boardId: number, extIdx: number): boolean {
  if (dragBoardId.value !== boardId || dragStartSlot.value === null || dragEndSlot.value === null) {
    return false
  }
  const lo = Math.min(dragStartSlot.value, dragEndSlot.value)
  const hi = Math.max(dragStartSlot.value, dragEndSlot.value)
  return extIdx >= lo && extIdx <= hi
}

function onCellMouseDown(boardId: number, extIdx: number) {
  const existing = findBookingAtHalfSlot(boardId, extIdx)
  if (existing) {
    activeSlot.value = existing
    selectedShareUserId.value = 0
    return
  }
  dragBoardId.value = boardId
  dragStartSlot.value = extIdx
  dragEndSlot.value = extIdx
}

function onCellMouseEnter(boardId: number, extIdx: number, ev?: MouseEvent) {
  if (dragBoardId.value !== boardId || dragStartSlot.value === null) return
  if (findBookingAtHalfSlot(boardId, extIdx)) return
  dragEndSlot.value = extIdx

  // 拖选靠近视口左右边缘时自动平推滑动，方便一键跨午夜拖进前日 23:00 或次日 01:00
  const el = timelineWrapRef.value
  if (el && ev) {
    const rect = el.getBoundingClientRect()
    const relX = ev.clientX - rect.left
    if (relX > rect.width - 42) {
      el.scrollLeft += Math.round(oneHourPx.value * 0.5)
    } else if (relX < BOARD_COL_WIDTH + 36) {
      el.scrollLeft -= Math.round(oneHourPx.value * 0.5)
    }
  }
}

function finishDragSelection() {
  if (dragBoardId.value === null || dragStartSlot.value === null || dragEndSlot.value === null) return
  const bId = dragBoardId.value
  const lo = Math.min(dragStartSlot.value, dragEndSlot.value)
  const hi = Math.max(dragStartSlot.value, dragEndSlot.value)
  dragBoardId.value = null
  dragStartSlot.value = null
  dragEndSlot.value = null

  const startMs = windowStartMs.value + lo * 30 * 60000
  const startDt = new Date(startMs)
  const spanSlots = hi - lo + 1

  bookBoard.value = bId
  bookDay.value = formatLocalDate(startDt)
  bookHour.value = startDt.getHours()
  bookMin.value = startDt.getMinutes()
  bookDurationMin.value = spanSlots > 1 ? spanSlots * 30 : 60
  bookTitle.value = ''
  showForm.value = true
}

function openBarDetail(bar: PlacedBookingBar) {
  activeSlot.value = bar.slot
  selectedShareUserId.value = 0
}

function boardNameById(boardId: number): string {
  return boards.value.find((b) => b.id === boardId)?.name || `板卡 #${boardId}`
}

function formatSummarySpan(bk: ScheduleSlot): string {
  const st = new Date(bk.start).getTime()
  const ed = new Date(bk.end).getTime()
  const ds = dayStartMs.value
  const de = dayEndMs.value
  const fmt = (ms: number, isEnd = false) => {
    const d = new Date(ms)
    const hm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
    if (ms < ds) return `前日${hm}`
    if (isEnd && ms === de) return '24:00'
    if (ms > de) return `次日${hm}`
    return hm
  }
  return `${fmt(st, false)}–${fmt(ed, true)}`
}

const dayBookingsSummary = computed(() => {
  const ws = windowStartMs.value
  const we = windowEndMs.value
  return slots.value
    .filter((s) => new Date(s.end).getTime() > ws && new Date(s.start).getTime() < we)
    .sort((a, b) => new Date(a.start).getTime() - new Date(b.start).getTime())
})

async function submitBooking() {
  const localStr = `${bookDay.value}T${String(bookHour.value).padStart(2, '0')}:${String(bookMin.value).padStart(2, '0')}:00`
  const start = new Date(localStr)
  const end = new Date(start.getTime() + bookDurationMin.value * 60000)
  try {
    await bookingApi.create({
      board_id: bookBoard.value,
      title: bookTitle.value || '实验预约',
      start_time: start.toISOString(),
      end_time: end.toISOString(),
    })
    showForm.value = false
    await loadDaySlots()
    // 若新预约跨越午夜，自动提示或保持当前可见视野
    if (end.getTime() > dayEndMs.value) {
      scrollToZone('next', true)
    } else if (start.getTime() < dayStartMs.value) {
      scrollToZone('prev', true)
    }
  } catch (e: any) {
    alert(e.response?.data?.detail || '预约失败')
  }
}

async function shareBooking() {
  if (!activeSlot.value || !selectedShareUserId.value) return
  try {
    await bookingApi.share(activeSlot.value.id, [selectedShareUserId.value])
    alert('已将该预约共享给队友')
    activeSlot.value = null
    await loadDaySlots()
  } catch (e: any) {
    alert(e.response?.data?.detail || '共享失败')
  }
}

async function cancelSlotBooking() {
  if (!activeSlot.value) return
  if (!confirm('确定取消该时段的预约吗？')) return
  try {
    await bookingApi.cancel(activeSlot.value.id)
    activeSlot.value = null
    await loadDaySlots()
  } catch (e: any) {
    alert(e.response?.data?.detail || '取消失败')
  }
}

const canManageActiveSlot = computed(() => {
  if (!activeSlot.value) return false
  return userStore.isAdmin || activeSlot.value.user_id === userStore.userInfo?.id
})

function onGlobalMouseUp() {
  if (dragBoardId.value !== null) {
    finishDragSelection()
  }
}

function syncWrapWidthAndCenterDay() {
  const el = timelineWrapRef.value
  if (!el) return
  const prevZone = activeSlideZone.value
  wrapClientWidth.value = el.clientWidth || 1200
  nextTick(() => {
    scrollToZone(prevZone, false)
  })
}

onMounted(async () => {
  window.addEventListener('mouseup', onGlobalMouseUp)
  clockTimer = setInterval(() => {
    todayStr.value = formatLocalDate(new Date())
    nowEpochMs.value = Date.now()
  }, 30000)

  if (timelineWrapRef.value) {
    wrapClientWidth.value = timelineWrapRef.value.clientWidth || 1200
    if (typeof ResizeObserver !== 'undefined') {
      resizeObs = new ResizeObserver(() => {
        if (!timelineWrapRef.value) return
        const nextW = timelineWrapRef.value.clientWidth
        if (Math.abs(nextW - wrapClientWidth.value) > 4) {
          syncWrapWidthAndCenterDay()
        }
      })
      resizeObs.observe(timelineWrapRef.value)
    }
  }

  try {
    const [bRes, pRes] = await Promise.all([boardApi.list(), authApi.peers()])
    boards.value = bRes.data
    peers.value = pRes.data
  } catch (err: any) {
    errorBanner.value = `获取板卡列表失败：${err.response?.data?.detail || err.message}`
  }
  await loadDaySlots()
  await nextTick()
  scrollToZone('day', false)
})

onUnmounted(() => {
  window.removeEventListener('mouseup', onGlobalMouseUp)
  if (clockTimer) clearInterval(clockTimer)
  if (resizeObs) {
    resizeObs.disconnect()
    resizeObs = null
  }
})
</script>

<template>
  <div class="hcal-page">
    <!-- 1. 顶部单日日期控制条 -->
    <div class="hcal-header">
      <div class="hh-left">
        <h2 style="margin: 0">预约日历</h2>
        <span class="hh-date-title">{{ selectedDateDisplay }}</span>
        <span v-if="isViewingToday" class="today-pill">今天 · {{ nowClockLabel }}</span>
      </div>

      <div class="hh-nav">
        <button type="button" @click="shiftDay(-1)">◀ 前一天</button>
        <input
          type="date"
          :value="selectedDateStr"
          class="date-picker-inp"
          @change="pickDate(($event.target as HTMLInputElement).value)"
        />
        <button type="button" @click="shiftDay(1)">后一天 ▶</button>
        <button type="button" class="today-btn" :disabled="isViewingToday" @click="jumpToday">
          回到今天
        </button>
      </div>
    </div>

    <!-- 2. 本周单日快速点选 + 跨天 ±1 小时左右滑动快捷控制 + 图例 -->
    <div class="hcal-subbar">
      <div class="week-day-pills">
        <button
          v-for="wd in weekQuickDays"
          :key="wd.ymd"
          type="button"
          class="wd-pill"
          :class="{ active: wd.isSelected, today: wd.isToday }"
          @click="pickDate(wd.ymd)"
        >
          <span>{{ wd.wk }}</span>
          <small>{{ wd.md }}</small>
        </button>
      </div>

      <!-- 跨天相邻 1 小时滑动切换条（支持横向滚轮/触控板横滑/底部滚动条或一键滑至前后相邻 1 小时） -->
      <div class="adj-slide-bar" title="时间轴支持左右横向滑动 1 小时，方便查看或拖选跨午夜预约">
        <button
          type="button"
          class="asb-btn"
          :class="{ active: activeSlideZone === 'prev', 'has-cross': prevCrossCount > 0 }"
          @click="scrollToZone('prev', true)"
        >
          ‹ 前日 23:00
          <em v-if="prevCrossCount > 0" class="cross-badge">跨天 {{ prevCrossCount }}</em>
        </button>
        <button
          type="button"
          class="asb-btn"
          :class="{ active: activeSlideZone === 'day' }"
          @click="scrollToZone('day', true)"
        >
          当天 00:00–24:00
        </button>
        <button
          type="button"
          class="asb-btn"
          :class="{ active: activeSlideZone === 'next', 'has-cross': nextCrossCount > 0 }"
          @click="scrollToZone('next', true)"
        >
          次日 01:00 ›
          <em v-if="nextCrossCount > 0" class="cross-badge">跨天 {{ nextCrossCount }}</em>
        </button>
      </div>

      <div class="hcal-legend">
        <span><i class="dot mine" />我的预约</span>
        <span><i class="dot peer" />队友预约</span>
        <span><i class="dot adj" />相邻天 ±1h</span>
      </div>
    </div>

    <div v-if="errorBanner" class="err-banner">[ERR] {{ errorBanner }}</div>

    <!-- 3. 核心：横向可滑动甘特排期轴（默认对齐当天 00:00–24:00，左右可滑动至前日 23:00 与次日 01:00） -->
    <div
      ref="timelineWrapRef"
      class="htimeline-wrap"
      @scroll="onTimelineScroll"
      @wheel="onTimelineWheel"
    >
      <div class="htimeline">
        <!-- 顶部 26 小时横向刻度尺：[前23:00] | [00:00 .. 24:00] | [次00:00..01:00] -->
        <div class="ht-ruler-row" title="在此处滚动鼠标滚轮或横向拖动可滑入前日 23:00 / 次日 01:00">
          <div class="ht-board-col head">开发板</div>
          <div
            class="ht-hours-track head"
            :style="{ width: `${trackTotalPx}px`, minWidth: `${trackTotalPx}px` }"
          >
            <div
              v-for="hOff in EXT_HOUR_OFFSETS"
              :key="hOff"
              class="ht-hour-head"
              :class="{
                'adj-hour': hOff < 0 || hOff >= 24,
                'midnight-left': hOff === 0 || hOff === 24,
                major: hOff >= 0 && hOff < 24 && hOff % 6 === 0,
              }"
            >
              <span>{{ formatHourRulerLabel(hOff) }}</span>
            </div>
          </div>
        </div>

        <!-- 各开发板单行横向轨道 -->
        <div v-if="boards.length === 0" class="ht-empty">暂无已纳管开发板</div>
        <div v-for="board in boards" :key="board.id" class="ht-board-row">
          <div class="ht-board-col">
            <strong>{{ board.name }}</strong>
            <span
              class="b-state"
              :class="board.status === 'online' ? 'online' : board.status === 'busy' ? 'busy' : 'offline'"
            >
              {{ { online: '● 在线', busy: '● 独占中', offline: '○ 离线' }[board.status] || board.status }}
            </span>
          </div>

          <div
            class="ht-hours-track body"
            :style="{ width: `${trackTotalPx}px`, minWidth: `${trackTotalPx}px` }"
          >
            <!-- 底层 52 个 30 分钟交互网格：前日 23:00..24:00 (2格) + 当日 00:00..24:00 (48格) + 次日 00:00..01:00 (2格) -->
            <div
              v-for="sIdx in TOTAL_EXT_HALF_SLOTS"
              :key="sIdx"
              class="ht-half-cell"
              :class="{
                'adj-cell': extSlotIdxToMeta(sIdx - 1).isAdjPrev || extSlotIdxToMeta(sIdx - 1).isAdjNext,
                'hour-start': (sIdx - 1) % 2 === 0,
                'major-start': sIdx - 1 >= 2 && sIdx - 1 < 50 && (sIdx - 1 - 2) % 12 === 0,
                'midnight-border': extSlotIdxToMeta(sIdx - 1).isMidnightLeft,
                night:
                  !extSlotIdxToMeta(sIdx - 1).isAdjPrev &&
                  !extSlotIdxToMeta(sIdx - 1).isAdjNext &&
                  (sIdx - 1 - 2 < 16 || sIdx - 1 - 2 >= 44),
                dragging: isDragSelected(board.id, sIdx - 1),
              }"
              :title="`${board.name} | ${extSlotIdxToMeta(sIdx - 1).rangeLabel} 空闲 · 点击或跨午夜拖选预约`"
              @mousedown.prevent="onCellMouseDown(board.id, sIdx - 1)"
              @mouseenter="onCellMouseEnter(board.id, sIdx - 1, $event)"
            />

            <!-- 连续横向预约甘特色块（自动跨越 00:00 / 24:00 午夜分界线延伸至前后相邻 1 小时！） -->
            <div
              v-for="bar in boardBookingBars(board.id)"
              :key="bar.slot.id"
              class="ht-booking-bar"
              :class="{ mine: bar.isMine, 'cross-day': bar.isCrossDay }"
              :style="{ left: `${bar.leftPct}%`, width: `${bar.widthPct}%` }"
              :title="`${bar.timeText}${bar.isCrossDay ? ' [跨天预约]' : ''} | ${bar.slot.user_name}: ${bar.slot.title}（点击查看/共享/取消）`"
              @mousedown.stop
              @click.stop="openBarDetail(bar)"
            >
              <div class="hbb-top">
                <span v-if="bar.crossesPrev" class="hbb-cross-tag">◀跨前日</span>
                <strong>{{ bar.slot.title || '实验预约' }}</strong>
                <span v-if="bar.crossesNext" class="hbb-cross-tag">跨次日▶</span>
              </div>
              <span>{{ bar.slot.user_name }} · {{ bar.timeText }}</span>
            </div>

            <!-- 实时当前时刻竖线 -->
            <div
              v-if="nowInWindow"
              class="ht-now-cursor"
              :style="{ left: `${nowPct}%` }"
              :title="`当前时刻 ${nowClockLabel}`"
            >
              <i class="ht-now-dot" />
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 4. 当日（含跨天相邻时段）预约紧凑清单 -->
    <div class="hcal-day-list">
      <div class="hdl-head">
        <strong>当日及跨午夜预约明细 ({{ dayBookingsSummary.length }})</strong>
        <span class="hdl-tip">提示：左右滑动时间轴（或在刻度尺滚动滚轮）可展开前日 23:00–24:00 与次日 00:00–01:00 相邻时段</span>
      </div>
      <div v-if="dayBookingsSummary.length === 0" class="hdl-empty">
        当天全时段空闲，在上方时间轴点击或横向拖选任意时间格（支持跨 00:00 / 24:00 跨天拖选）即可创建预约。
      </div>
      <div v-else class="hdl-items">
        <div
          v-for="bk in dayBookingsSummary"
          :key="bk.id"
          class="hdl-pill"
          :class="{ mine: bk.user_id === userStore.userInfo?.id }"
          @click="activeSlot = bk; selectedShareUserId = 0"
        >
          <span class="hdl-board">{{ boardNameById(bk.board_id) }}</span>
          <code class="hdl-time">{{ formatSummarySpan(bk) }}</code>
          <strong>{{ bk.title }}</strong>
          <span class="hdl-user">{{ bk.user_name }}</span>
        </div>
      </div>
    </div>

    <!-- 快捷新建预约弹窗 -->
    <div v-if="showForm" class="modal-overlay" @click.self="showForm = false">
      <div class="modal">
        <h3>新建预约 · {{ boardNameById(bookBoard) }}</h3>
        <p class="modal-sub">
          起始时间: {{ bookDay }} {{ String(bookHour).padStart(2, '0') }}:{{ String(bookMin).padStart(2, '0') }}
        </p>
        <label class="field-label">预约时长</label>
        <select v-model.number="bookDurationMin" class="inp">
          <option
            v-if="![30, 60, 120, 180, 240, 360, 480, 720, 1440].includes(bookDurationMin)"
            :value="bookDurationMin"
          >
            {{ (bookDurationMin / 60).toFixed(1) }} 小时 (拖选时段)
          </option>
          <option :value="30">30 分钟</option>
          <option :value="60">1 小时</option>
          <option :value="120">2 小时</option>
          <option :value="180">3 小时</option>
          <option :value="240">4 小时</option>
          <option :value="360">6 小时</option>
          <option :value="480">8 小时 (夜间/跨天批跑)</option>
          <option :value="720">12 小时 (半天独占)</option>
          <option :value="1440">24 小时 (全天独占)</option>
        </select>
        <label class="field-label">实验标题</label>
        <input v-model="bookTitle" placeholder="如: RPi4 跨夜争用矩阵批跑" class="inp" />
        <div class="btn-row">
          <button type="button" @click="showForm = false">取消</button>
          <button type="button" class="btn-ok" @click="submitBooking">确认预约</button>
        </div>
      </div>
    </div>

    <!-- 预约详情 / 共享 / 取消弹窗 -->
    <div v-if="activeSlot" class="modal-overlay" @click.self="activeSlot = null">
      <div class="modal">
        <h3>{{ activeSlot.title }}</h3>
        <p class="modal-sub">开发板: <strong>{{ boardNameById(activeSlot.board_id) }}</strong></p>
        <p class="modal-sub">预约人: <strong>{{ activeSlot.user_name }}</strong></p>
        <p class="modal-sub">
          时段: {{ new Date(activeSlot.start).toLocaleString() }} — {{ new Date(activeSlot.end).toLocaleString() }}
        </p>

        <template v-if="canManageActiveSlot">
          <hr class="sep" />
          <label class="field-label">共享板卡访问权限给队友：</label>
          <div class="share-row">
            <select v-model.number="selectedShareUserId" class="inp">
              <option :value="0" disabled>— 选择团队成员 —</option>
              <option
                v-for="p in peers.filter((u) => u.id !== activeSlot!.user_id)"
                :key="p.id"
                :value="p.id"
              >
                {{ p.display_name }} (@{{ p.username }})
              </option>
            </select>
            <button type="button" class="btn-ok" :disabled="!selectedShareUserId" @click="shareBooking">共享</button>
          </div>
        </template>

        <div class="btn-row">
          <button v-if="canManageActiveSlot" type="button" class="btn-danger" @click="cancelSlotBooking">取消该预约</button>
          <button type="button" @click="activeSlot = null">关闭</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.hcal-page {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-width: 100%;
  user-select: none;
}

.hcal-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.hh-left {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.hh-date-title {
  font-size: 14px;
  font-weight: 700;
  color: #1e293b;
}

.today-pill {
  font-size: 11px;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 999px;
  background: #dff7ee;
  color: #0f766e;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}

.hh-nav {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.hh-nav button {
  padding: 5px 10px;
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #334155;
  border-radius: 5px;
  cursor: pointer;
  font-size: 12px;
}

.hh-nav button:hover:not(:disabled) {
  background: #f1f5f9;
}

.hh-nav button:disabled {
  opacity: 0.45;
  cursor: default;
}

.today-btn {
  background: #eaf1f6 !important;
  border-color: var(--rvs-accent) !important;
  color: #1e3a5f !important;
  font-weight: 600;
}

.date-picker-inp {
  padding: 4px 8px;
  border: 1px solid #cbd5e1;
  border-radius: 5px;
  font-size: 12.5px;
  color: #0f172a;
  font-family: 'Consolas', monospace;
}

.hcal-subbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.week-day-pills {
  display: inline-flex;
  gap: 4px;
  flex-wrap: wrap;
}

.wd-pill {
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
  padding: 4px 9px;
  border-radius: 5px;
  border: 1px solid #dbe3ec;
  background: #ffffff;
  color: #475569;
  font-size: 12px;
  cursor: pointer;
}

.wd-pill small {
  font-size: 11px;
  color: #64748b;
  font-family: 'Consolas', monospace;
}

.wd-pill.today {
  border-color: #7dd3fc;
  background: #f0f9ff;
}

.wd-pill.active {
  background: var(--rvs-accent);
  border-color: var(--rvs-accent);
  color: #ffffff;
  font-weight: 600;
}

.wd-pill.active small {
  color: #e2e8f0;
}

/* 跨天相邻 ±1h 滑动快捷组 */
.adj-slide-bar {
  display: inline-flex;
  align-items: center;
  background: #eef2f6;
  padding: 2px;
  border-radius: 6px;
  border: 1px solid #dbe3ec;
  gap: 2px;
}

.asb-btn {
  border: none;
  background: transparent;
  color: #475569;
  font-size: 11.2px;
  font-weight: 600;
  padding: 3px 9px;
  border-radius: 4px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}

.asb-btn:hover {
  color: #0f172a;
  background: rgba(255, 255, 255, 0.65);
}

.asb-btn.active {
  background: #ffffff;
  color: #1e3a5f;
  font-weight: 700;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}

.asb-btn.has-cross {
  color: #0f766e;
}

.cross-badge {
  font-style: normal;
  font-size: 9.8px;
  font-weight: 700;
  background: #dff7ee;
  color: #0f766e;
  border: 1px solid #99f6e4;
  padding: 0 5px;
  border-radius: 999px;
}

.hcal-legend {
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 11.5px;
  color: #475569;
  flex-wrap: wrap;
}

.dot {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 2px;
  margin-right: 4px;
  vertical-align: middle;
}

.dot.mine {
  background: #c6f1e2;
  border: 1px solid #0d9488;
}

.dot.peer {
  background: #fde68a;
  border: 1px solid #d97706;
}

.dot.adj {
  background: repeating-linear-gradient(
    -45deg,
    #eef2f7,
    #eef2f7 3px,
    #e2e8f0 3px,
    #e2e8f0 6px
  );
  border: 1px solid #94a3b8;
}

.err-banner {
  background: #fef2f2;
  color: #b91c1c;
  border: 1px solid #fecaca;
  padding: 8px 12px;
  border-radius: 5px;
  font-size: 12.5px;
}

/* 横向 26h (-1h .. 24h .. +1h) 可滑动时间轴主体 */
.htimeline-wrap {
  width: 100%;
  overflow-x: auto;
  background: #ffffff;
  border-top: 1.5px solid #334155;
  border-bottom: 1.5px solid #334155;
  border-left: 1px solid #e2e8f0;
  border-right: 1px solid #e2e8f0;
  scrollbar-width: thin;
}

.htimeline {
  width: max-content;
  display: flex;
  flex-direction: column;
}

.ht-ruler-row {
  display: flex;
  background: #f8fafc;
  border-bottom: 1px solid #cbd5e1;
}

.ht-board-col {
  width: 152px;
  min-width: 152px;
  flex-shrink: 0;
  padding: 8px 12px;
  border-right: 1.5px solid #94a3b8;
  background: #fafcfe;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 3px;
  position: sticky;
  left: 0;
  z-index: 5;
}

.ht-board-col.head {
  font-size: 12px;
  font-weight: 700;
  color: #334155;
  background: #f8fafc;
}

.ht-board-col strong {
  font-size: 12.5px;
  color: #0f172a;
}

.b-state {
  font-size: 11px;
  font-weight: 600;
}

.b-state.online {
  color: #0f766e;
}

.b-state.busy {
  color: #b45309;
}

.b-state.offline {
  color: #94a3b8;
}

.ht-hours-track {
  position: relative;
  display: grid;
  flex-shrink: 0;
}

.ht-hours-track.head {
  grid-template-columns: repeat(26, minmax(0, 1fr));
  height: 30px;
}

.ht-hour-head {
  border-left: 1px solid #e2e8f0;
  font-size: 10px;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  color: #64748b;
  display: flex;
  align-items: center;
  padding-left: 3px;
  white-space: nowrap;
  overflow: hidden;
}

.ht-hour-head:first-child {
  border-left: none;
}

.ht-hour-head.adj-hour {
  background: #f1f5f9;
  color: #475569;
  font-weight: 600;
  font-size: 9.4px;
}

.ht-hour-head.midnight-left {
  border-left: 2px solid var(--rvs-accent) !important;
}

.ht-hour-head.major {
  color: #0f172a;
  font-weight: 700;
  border-left-color: #cbd5e1;
}

.ht-end-adj {
  position: absolute;
  right: 3px;
  top: 8px;
  font-size: 9.2px;
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  color: #475569;
  pointer-events: none;
}

.ht-board-row {
  display: flex;
  border-bottom: 1px solid #e2e8f0;
  min-height: 58px;
}

.ht-board-row:last-child {
  border-bottom: none;
}

.ht-hours-track.body {
  grid-template-columns: repeat(52, minmax(0, 1fr));
  align-items: stretch;
}

.ht-half-cell {
  border-left: 1px dashed #f1f5f9;
  cursor: pointer;
  transition: background 0.08s;
}

.ht-half-cell.hour-start {
  border-left: 1px solid #e5edf3;
}

.ht-half-cell.major-start {
  border-left: 1px solid #cbd5e1;
}

.ht-half-cell.midnight-border {
  border-left: 2px solid var(--rvs-accent) !important;
}

.ht-half-cell:first-child {
  border-left: none;
}

.ht-half-cell.adj-cell {
  background: repeating-linear-gradient(
    -45deg,
    rgba(241, 245, 249, 0.72),
    rgba(241, 245, 249, 0.72) 4px,
    rgba(226, 232, 240, 0.52) 4px,
    rgba(226, 232, 240, 0.52) 8px
  );
}

.ht-half-cell.night {
  background: rgba(241, 245, 249, 0.42);
}

.ht-half-cell:hover {
  background: #e0f2fe;
}

.ht-half-cell.dragging {
  background: #bae6fd !important;
}

.ht-booking-bar {
  position: absolute;
  top: 7px;
  bottom: 7px;
  border-radius: 5px;
  padding: 3px 7px;
  background: #fef3c7;
  border: 1px solid #d97706;
  color: #92400e;
  display: flex;
  flex-direction: column;
  justify-content: center;
  overflow: hidden;
  cursor: pointer;
  z-index: 2;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.06);
}

.ht-booking-bar.mine {
  background: #dff7ee;
  border-color: #0d9488;
  color: #0f766e;
}

.ht-booking-bar.cross-day {
  border-width: 1.5px;
  box-shadow: 0 1px 4px rgba(13, 148, 136, 0.16);
}

.hbb-top {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
}

.hbb-cross-tag {
  font-size: 9.2px;
  font-weight: 700;
  padding: 0 4px;
  border-radius: 3px;
  background: rgba(15, 118, 110, 0.14);
  white-space: nowrap;
  flex-shrink: 0;
}

.ht-booking-bar:not(.mine) .hbb-cross-tag {
  background: rgba(180, 83, 9, 0.15);
}

.ht-booking-bar strong {
  font-size: 11px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  line-height: 1.2;
}

.ht-booking-bar > span {
  font-size: 10px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  opacity: 0.9;
  font-family: 'Consolas', 'Microsoft YaHei', sans-serif;
}

.ht-now-cursor {
  position: absolute;
  top: 0;
  bottom: 0;
  width: 2px;
  background: #0284c7;
  z-index: 4;
  pointer-events: none;
}

.ht-now-dot {
  position: absolute;
  top: -3px;
  left: -3px;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #0284c7;
}

.ht-empty {
  padding: 20px;
  text-align: center;
  color: #64748b;
  font-size: 13px;
}

.hcal-day-list {
  padding: 10px 12px;
  background: #f8fafc;
  border-radius: 6px;
  border: 1px solid #e2e8f0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.hdl-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 12px;
  color: #334155;
}

.hdl-tip {
  font-size: 11px;
  color: #64748b;
}

.hdl-empty {
  font-size: 12px;
  color: #64748b;
}

.hdl-items {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.hdl-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 4px 10px;
  border-radius: 5px;
  background: #fffbeb;
  border: 1px solid #fde68a;
  font-size: 11.8px;
  color: #92400e;
  cursor: pointer;
}

.hdl-pill.mine {
  background: #ecfdf5;
  border-color: #99f6e4;
  color: #0f766e;
}

.hdl-board {
  font-weight: 700;
}

.hdl-time {
  font-family: 'Consolas', 'Microsoft YaHei', monospace;
  font-size: 11px;
}

.hdl-user {
  opacity: 0.85;
  font-size: 11px;
}

.modal-overlay {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.45);
  display: flex;
  justify-content: center;
  align-items: center;
  z-index: 300;
}

.modal {
  background: #ffffff;
  border-top: 3px solid var(--rvs-accent);
  padding: 20px 22px;
  border-radius: 6px;
  width: 400px;
  max-width: 92vw;
  box-shadow: 0 16px 36px rgba(15, 23, 42, 0.18);
}

.modal h3 {
  margin: 0 0 8px 0;
  font-size: 15px;
  color: #0f172a;
}

.modal-sub {
  font-size: 12.5px;
  color: #475569;
  margin-bottom: 6px;
}

.field-label {
  display: block;
  font-size: 12px;
  color: #475569;
  margin-top: 8px;
  font-weight: 600;
}

.inp {
  width: 100%;
  padding: 7px 10px;
  border: 1px solid #cbd5e1;
  border-radius: 5px;
  font-size: 13px;
  margin: 5px 0;
}

.share-row {
  display: flex;
  gap: 8px;
  align-items: center;
}

.sep {
  border: none;
  border-top: 1px solid #e2e8f0;
  margin: 12px 0;
}

.btn-row {
  display: flex;
  gap: 8px;
  justify-content: flex-end;
  margin-top: 14px;
}

.btn-row button {
  padding: 6px 13px;
  border-radius: 5px;
  border: 1px solid #cbd5e1;
  cursor: pointer;
  background: #ffffff;
  font-size: 12.5px;
}

.btn-ok {
  background: var(--rvs-accent) !important;
  color: #ffffff !important;
  border: none !important;
  padding: 6px 14px;
  border-radius: 5px;
  cursor: pointer;
  font-weight: 600;
}

.btn-ok:disabled {
  background: #94a3b8 !important;
  cursor: not-allowed;
}

.btn-danger {
  background: #dc2626 !important;
  color: #ffffff !important;
  border: none !important;
  margin-right: auto;
}
</style>
