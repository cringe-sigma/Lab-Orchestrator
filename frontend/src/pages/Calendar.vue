<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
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
const weekOffset = ref(0)
const fullDay = ref(false) // false: 08:00–22:00 (常用 14h); true: 00:00–24:00 (全天 24h)
const errorBanner = ref('')

// 新建快捷预约弹窗
const showForm = ref(false)
const bookBoard = ref(0)
const bookDay = ref('')
const bookHour = ref(8)
const bookMin = ref(0)
const bookDurationMin = ref(60)
const bookTitle = ref('')

// 预约详情 / 共享 / 取消弹窗
const activeSlot = ref<ScheduleSlot | null>(null)
const selectedShareUserId = ref<number>(0)

const days = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']

const startHourBase = computed(() => (fullDay.value ? 0 : 8))
const totalHalfHourSlots = computed(() => (fullDay.value ? 48 : 28)) // 24h=48格, 08:00-22:00=28格

function slotIndexToHourMin(zeroBasedIdx: number): { hour: number; min: number; label: string } {
  const hour = startHourBase.value + Math.floor(zeroBasedIdx / 2)
  const min = (zeroBasedIdx % 2) * 30
  const label = `${String(hour).padStart(2, '0')}:${String(min).padStart(2, '0')}`
  return { hour, min, label }
}

function formatLocalDate(d: Date): string {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

const weekStart = computed(() => {
  const now = new Date()
  now.setDate(now.getDate() + weekOffset.value * 7)
  const day = now.getDay() || 7
  now.setDate(now.getDate() - day + 1)
  now.setHours(0, 0, 0, 0)
  return now
})

function findBookingAt(boardId: number, dayIdx: number, slotIdx: number): ScheduleSlot | undefined {
  const { hour, min } = slotIndexToHourMin(slotIdx)
  const start = new Date(weekStart.value)
  start.setDate(start.getDate() + dayIdx)
  start.setHours(hour, min, 0, 0)
  const end = new Date(start.getTime() + 30 * 60000)

  return slots.value.find(
    (s) =>
      s.board_id === boardId &&
      new Date(s.start) < end &&
      new Date(s.end) > start,
  )
}

function handleCellClick(boardId: number, dayIdx: number, slotIdx: number) {
  const existing = findBookingAt(boardId, dayIdx, slotIdx)
  if (existing) {
    activeSlot.value = existing
    selectedShareUserId.value = 0
    return
  }

  const { hour, min } = slotIndexToHourMin(slotIdx)
  const start = new Date(weekStart.value)
  start.setDate(start.getDate() + dayIdx)
  start.setHours(hour, min, 0, 0)

  bookBoard.value = boardId
  bookDay.value = formatLocalDate(start)
  bookHour.value = start.getHours()
  bookMin.value = start.getMinutes()
  bookDurationMin.value = 60
  bookTitle.value = ''
  showForm.value = true
}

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
    await loadSlots()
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
    await loadSlots()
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
    await loadSlots()
  } catch (e: any) {
    alert(e.response?.data?.detail || '取消失败')
  }
}

async function loadSlots() {
  errorBanner.value = ''
  try {
    const dateStr = formatLocalDate(weekStart.value)
    const res = await bookingApi.schedule(dateStr, 7)
    slots.value = res.data.slots
    // 若本周存在清晨 (<08:00) 或夜间 (>22:00) 预约，自动展开全天 24 小时视图避免漏显
    const hasNightSlot = slots.value.some((s) => {
      const st = new Date(s.start)
      const ed = new Date(s.end)
      return st.getHours() < 8 || ed.getHours() > 22 || (ed.getHours() === 22 && ed.getMinutes() > 0) || st.getDate() !== ed.getDate()
    })
    if (hasNightSlot) {
      fullDay.value = true
    }
  } catch (err: any) {
    errorBanner.value = `加载排期数据失败：${err.response?.data?.detail || err.message}`
  }
}

function slotTooltip(boardId: number, dayIdx: number, slotIdx: number): string {
  const { label } = slotIndexToHourMin(slotIdx)
  const bk = findBookingAt(boardId, dayIdx, slotIdx)
  if (bk) {
    return `${label} | ${bk.user_name}: ${bk.title} (${bk.status === 'active' ? '进行中' : '待开始'})`
  }
  return `${label} 空闲，点击新建预约`
}

const canManageActiveSlot = computed(() => {
  if (!activeSlot.value) return false
  return userStore.isAdmin || activeSlot.value.user_id === userStore.userInfo?.id
})

onMounted(async () => {
  try {
    const [bRes, pRes] = await Promise.all([boardApi.list(), authApi.peers()])
    boards.value = bRes.data
    peers.value = pRes.data
  } catch (err: any) {
    errorBanner.value = `获取板卡列表失败：${err.response?.data?.detail || err.message}`
  }
  await loadSlots()
})
</script>

<template>
  <div class="cal-page">
    <div class="cal-header">
      <h2>📅 预约日历（{{ fullDay ? '00:00–24:00 全天' : '08:00–22:00 常用时段' }} · 30 分钟粒度）</h2>
      <div class="week-nav">
        <button class="mode-btn" @click="fullDay = !fullDay">
          {{ fullDay ? '🌅 切回常用时段 (08:00–22:00)' : '🌙 展开全天 24 小时 (含夜间)' }}
        </button>
        <button @click="weekOffset--; loadSlots()">◀ 上周</button>
        <span>
          {{ weekStart.toLocaleDateString('zh-CN') }} —
          {{ new Date(weekStart.getTime() + 6 * 86400000).toLocaleDateString('zh-CN') }}
        </span>
        <button @click="weekOffset++; loadSlots()">下周 ▶</button>
        <button @click="weekOffset = 0; loadSlots()">本周</button>
      </div>
    </div>

    <div v-if="errorBanner" class="err-banner">❌ {{ errorBanner }}</div>

    <div class="legend">
      <span><i class="dot mine"></i> 我的预约</span>
      <span><i class="dot peer"></i> 队友预约</span>
      <span>💡 点击空白格新建预约，点击已预约格可查看详情、共享给队友或取消（含夜间预约时自动展开 24h）</span>
    </div>

    <div class="cal-grid">
      <div class="cal-corners">
        <div class="corner">板子</div>
        <div class="time-corner">时段</div>
        <div v-for="d in 7" :key="d" class="day-header">
          {{ days[d - 1] }}<br />
          <small>
            {{
              new Date(weekStart.getTime() + (d - 1) * 86400000).toLocaleDateString('zh-CN', {
                month: 'short',
                day: 'numeric',
              })
            }}
          </small>
        </div>
      </div>

      <div v-for="board in boards" :key="board.id" class="cal-row">
        <div class="board-label">
          <strong>{{ board.name }}</strong>
          <small :class="board.status === 'online' ? 'online' : board.status === 'busy' ? 'busy' : 'offline'">
            {{ { online: '🟢 在线', busy: '🔒 独占中', offline: '🔴 离线' }[board.status] || board.status }}
          </small>
        </div>

        <!-- 左侧小时刻度尺 -->
        <div class="time-col">
          <div
            v-for="slotIdx in totalHalfHourSlots"
            :key="slotIdx"
            class="time-tick"
          >
            <span v-if="(slotIdx - 1) % 2 === 0">{{ slotIndexToHourMin(slotIdx - 1).label }}</span>
          </div>
        </div>

        <div v-for="dayIdx in 7" :key="dayIdx" class="day-col">
          <div
            v-for="slotIdx in totalHalfHourSlots"
            :key="slotIdx"
            class="slot"
            :class="{
              booked: !!findBookingAt(board.id, dayIdx - 1, slotIdx - 1),
              mine: findBookingAt(board.id, dayIdx - 1, slotIdx - 1)?.user_id === userStore.userInfo?.id,
            }"
            @click="handleCellClick(board.id, dayIdx - 1, slotIdx - 1)"
            :title="slotTooltip(board.id, dayIdx - 1, slotIdx - 1)"
          >
            <span v-if="findBookingAt(board.id, dayIdx - 1, slotIdx - 1)" class="booked-label">
              {{ findBookingAt(board.id, dayIdx - 1, slotIdx - 1)?.user_name }}
            </span>
          </div>
        </div>
      </div>
    </div>

    <!-- 快捷预约弹窗 -->
    <div v-if="showForm" class="modal-overlay" @click.self="showForm = false">
      <div class="modal">
        <h3>新建预约</h3>
        <p class="modal-sub">
          起始时间: {{ bookDay }} {{ String(bookHour).padStart(2, '0') }}:{{ String(bookMin).padStart(2, '0') }}
        </p>
        <label class="field-label">预约时长</label>
        <select v-model.number="bookDurationMin" class="inp">
          <option :value="30">30 分钟</option>
          <option :value="60">1 小时</option>
          <option :value="120">2 小时</option>
          <option :value="180">3 小时</option>
          <option :value="240">4 小时</option>
        </select>
        <label class="field-label">实验标题</label>
        <input v-model="bookTitle" placeholder="如: MuCoTest RPi4 8轮配对实验" class="inp" />
        <div class="btn-row">
          <button @click="showForm = false">取消</button>
          <button class="btn-ok" @click="submitBooking">确认预约</button>
        </div>
      </div>
    </div>

    <!-- 预约详情 / 共享 / 取消弹窗 -->
    <div v-if="activeSlot" class="modal-overlay" @click.self="activeSlot = null">
      <div class="modal">
        <h3>📅 {{ activeSlot.title }}</h3>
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
            <button class="btn-ok" :disabled="!selectedShareUserId" @click="shareBooking">共享</button>
          </div>
        </template>

        <div class="btn-row">
          <button v-if="canManageActiveSlot" class="btn-danger" @click="cancelSlotBooking">取消该预约</button>
          <button @click="activeSlot = null">关闭</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.cal-page { max-width: 100%; overflow-x: auto; }
.cal-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; flex-wrap: wrap; gap: 12px; }
.week-nav { display: flex; align-items: center; gap: 8px; font-size: 13px; flex-wrap: wrap; }
.week-nav button { padding: 6px 12px; border: 1px solid #ddd; background: #fff; border-radius: 5px; cursor: pointer; }
.mode-btn { background: #eef6ff !important; color: #1565c0; border-color: #90caf9 !important; font-weight: 600; }

.err-banner { background: #fdecea; color: #b71c1c; border: 1px solid #f5c6cb; padding: 8px 14px; border-radius: 6px; font-size: 13px; margin-bottom: 10px; }

.legend { display: flex; gap: 18px; align-items: center; font-size: 12px; color: #666; margin-bottom: 12px; flex-wrap: wrap; }
.dot { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 4px; vertical-align: middle; }
.dot.mine { background: #c8e6c9; border: 1px solid #2e7d32; }
.dot.peer { background: #ffe0b2; border: 1px solid #ef6c00; }

.cal-grid { display: flex; flex-direction: column; background: #fff; border-radius: 10px; overflow: hidden; box-shadow: 0 1px 6px rgba(0, 0, 0, 0.08); }
.cal-corners { display: flex; }
.corner { width: 135px; min-width: 135px; padding: 8px; font-weight: 600; font-size: 13px; background: #f8f9fa; border-bottom: 1px solid #eee; }
.time-corner { width: 52px; min-width: 52px; padding: 8px 4px; text-align: center; font-weight: 600; font-size: 12px; color: #666; background: #f8f9fa; border-bottom: 1px solid #eee; border-left: 1px solid #eee; }
.day-header { flex: 1; min-width: 80px; padding: 8px 4px; text-align: center; font-size: 12px; background: #f8f9fa; border-bottom: 1px solid #eee; border-left: 1px solid #eee; }

.cal-row { display: flex; border-bottom: 1px solid #e5e7eb; }
.board-label { width: 135px; min-width: 135px; padding: 10px 8px; font-size: 12px; display: flex; flex-direction: column; gap: 4px; background: #fcfcfd; }
.board-label .online { color: #27ae60; font-weight: 600; }
.board-label .busy { color: #e67e22; font-weight: 600; }
.board-label .offline { color: #e74c3c; }

.time-col { width: 52px; min-width: 52px; display: flex; flex-direction: column; border-left: 1px solid #eee; background: #fafbfc; }
.time-tick { height: 18px; font-size: 10px; color: #718096; font-family: 'Consolas', monospace; display: flex; align-items: center; justify-content: center; border-bottom: 1px solid #fafafa; }
.time-tick:nth-child(even) { border-bottom: 1px solid #eceff4; }

.day-col { flex: 1; min-width: 80px; display: flex; flex-direction: column; border-left: 1px solid #f0f0f0; }

.slot { height: 18px; border-bottom: 1px solid #fafafa; cursor: pointer; transition: background 0.1s; display: flex; align-items: center; justify-content: center; overflow: hidden; }
.slot:hover { background: #e3f2fd; }
.slot.booked { background: #ffe0b2; color: #e65100; }
.slot.booked.mine { background: #c8e6c9; color: #1b5e20; }
.slot:nth-child(even) { border-bottom: 1px solid #eceff4; }
.booked-label { font-size: 10px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; padding: 0 3px; }

.modal-overlay { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.4); display: flex; justify-content: center; align-items: center; z-index: 300; }
.modal { background: #fff; padding: 24px; border-radius: 12px; width: 400px; max-width: 92vw; }
.modal h3 { margin-bottom: 8px; }
.modal-sub { font-size: 13px; color: #666; margin-bottom: 6px; }
.field-label { display: block; font-size: 12px; color: #666; margin-top: 8px; }
.inp { width: 100%; padding: 8px 10px; border: 1px solid #ddd; border-radius: 6px; font-size: 14px; margin: 6px 0; }
.share-row { display: flex; gap: 8px; align-items: center; }
.sep { border: none; border-top: 1px solid #eee; margin: 12px 0; }
.btn-row { display: flex; gap: 8px; justify-content: flex-end; margin-top: 14px; }
.btn-row button { padding: 8px 14px; border-radius: 6px; border: 1px solid #ddd; cursor: pointer; background: #fff; }
.btn-ok { background: #1a1a2e !important; color: #fff !important; border: none !important; padding: 8px 14px; border-radius: 6px; cursor: pointer; }
.btn-ok:disabled { background: #aaa !important; cursor: not-allowed; }
.btn-danger { background: #e74c3c !important; color: #fff !important; border: none !important; margin-right: auto; }
</style>
