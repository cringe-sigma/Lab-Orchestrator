<script setup lang="ts">
import { ref, onMounted } from 'vue'
import {
  bookingApi,
  boardApi,
  authApi,
  type BookingData,
  type BoardData,
  type PeerUser,
} from '../api/client'
import { useUserStore } from '../store'

const userStore = useUserStore()
const bookings = ref<BookingData[]>([])
const boards = ref<BoardData[]>([])
const peers = ref<PeerUser[]>([])
const loading = ref(true)

function toLocalDatetimeInput(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

const showForm = ref(false)
const form = ref({
  board_id: 0,
  title: '',
  start_time: toLocalDatetimeInput(new Date()),
  end_time: toLocalDatetimeInput(new Date(Date.now() + 2 * 3600 * 1000)),
})

const shareTarget = ref<BookingData | null>(null)
const shareUserId = ref<number>(0)

const statusMap: Record<string, string> = {
  pending: '待开始',
  active: '进行中',
  completed: '已完成',
  cancelled: '已取消',
  expired: '已过期',
}

async function loadData() {
  loading.value = true
  try {
    const [bRes, brRes, pRes] = await Promise.all([
      bookingApi.list(),
      boardApi.list(),
      authApi.peers(),
    ])
    bookings.value = bRes.data
    boards.value = brRes.data
    peers.value = pRes.data
    if (boards.value.length > 0 && !form.value.board_id) {
      form.value.board_id = boards.value[0].id
    }
  } catch (err) {
    console.error('获取数据失败', err)
  } finally {
    loading.value = false
  }
}

onMounted(loadData)

function fillQuickNow(hours: number) {
  const now = new Date()
  form.value.start_time = toLocalDatetimeInput(now)
  form.value.end_time = toLocalDatetimeInput(new Date(now.getTime() + hours * 3600 * 1000))
}

async function createBooking() {
  try {
    const startIso = new Date(form.value.start_time).toISOString()
    const endIso = new Date(form.value.end_time).toISOString()
    const res = await bookingApi.create({
      board_id: form.value.board_id,
      title: form.value.title,
      start_time: startIso,
      end_time: endIso,
    })
    if (res.data.success) {
      await loadData()
      showForm.value = false
    }
  } catch (err: any) {
    alert(err.response?.data?.detail || '预约失败')
  }
}

async function cancelBooking(id: number) {
  if (!confirm('确定取消此预约？')) return
  try {
    await bookingApi.cancel(id)
    await loadData()
  } catch (err: any) {
    alert(err.response?.data?.detail || '取消失败')
  }
}

async function confirmShare() {
  if (!shareTarget.value || !shareUserId.value) return
  try {
    await bookingApi.share(shareTarget.value.id, [shareUserId.value])
    shareTarget.value = null
    shareUserId.value = 0
    await loadData()
  } catch (err: any) {
    alert(err.response?.data?.detail || '共享失败')
  }
}

function boardName(id: number): string {
  const b = boards.value.find((x) => x.id === id)
  return b ? `${b.name} (#${b.id})` : `板子 #${id}`
}

function peerName(id: number): string {
  const p = peers.value.find((x) => x.id === id)
  return p ? p.display_name : `用户#${id}`
}
</script>

<template>
  <div class="booking-page">
    <div class="page-header">
      <h2>预约记录管理</h2>
      <div class="header-btns">
        <button class="btn-sm" @click="loadData">刷新</button>
        <button class="btn-primary" @click="showForm = !showForm">
          {{ showForm ? '收起表单' : '+ 新建预约' }}
        </button>
      </div>
    </div>

    <!-- 新建预约 -->
    <div v-if="showForm" class="booking-form card">
      <div class="form-row">
        <div class="form-group">
          <label>板子 *</label>
          <select v-model.number="form.board_id">
            <option :value="0" disabled>选择板子</option>
            <option v-for="b in boards" :key="b.id" :value="b.id">
              {{ b.name }} ({{ b.status }})
            </option>
          </select>
        </div>
        <div class="form-group">
          <label>实验标题</label>
          <input v-model="form.title" placeholder="如: RPi4 争用套件实测" />
        </div>
      </div>

      <div class="quick-time-bar">
        <span>快捷时段：</span>
        <button type="button" class="btn-xs" @click="fillQuickNow(1)">立即开始 · 1 小时</button>
        <button type="button" class="btn-xs" @click="fillQuickNow(2)">立即开始 · 2 小时</button>
        <button type="button" class="btn-xs" @click="fillQuickNow(4)">立即开始 · 4 小时</button>
        <button type="button" class="btn-xs" @click="fillQuickNow(8)">立即开始 · 8 小时 (夜间批跑)</button>
        <button type="button" class="btn-xs" @click="fillQuickNow(24)">立即开始 · 24 小时 (全天)</button>
      </div>

      <div class="form-row">
        <div class="form-group">
          <label>开始时间 *</label>
          <input v-model="form.start_time" type="datetime-local" />
        </div>
        <div class="form-group">
          <label>结束时间 *</label>
          <input v-model="form.end_time" type="datetime-local" :min="form.start_time" />
        </div>
      </div>
      <div>
        <button
          class="btn-primary"
          @click="createBooking"
          :disabled="!form.board_id || !form.start_time || !form.end_time"
        >
          确认预约
        </button>
      </div>
    </div>

    <!-- 预约列表 -->
    <div v-if="loading" class="loading">加载中...</div>
    <div v-else-if="bookings.length === 0" class="empty">暂无预约记录</div>

    <div v-else class="booking-list">
      <div v-for="bk in bookings" :key="bk.id" class="booking-item card">
        <div class="booking-main">
          <div>
            <span class="booking-title">{{ bk.title || '实验预约' }}</span>
            <span v-if="bk.user_id !== userStore.userInfo?.id" class="shared-tag">
              来自 {{ peerName(bk.user_id) }} 的共享
            </span>
          </div>
          <span class="booking-status" :class="bk.status">
            {{ statusMap[bk.status] || bk.status }}
          </span>
        </div>
        <div class="booking-time">
          {{ new Date(bk.start_time).toLocaleString() }} — {{ new Date(bk.end_time).toLocaleString() }}
        </div>
        <div v-if="bk.shared_with?.length" class="shared-list">
          已共享给：{{ bk.shared_with.map(peerName).join('、') }}
        </div>
        <div class="booking-actions">
          <span class="board-ref">{{ boardName(bk.board_id) }}</span>
          <div class="action-btns" v-if="(bk.status === 'pending' || bk.status === 'active') && (bk.user_id === userStore.userInfo?.id || userStore.isAdmin)">
            <button class="btn-sm" @click="shareTarget = bk; shareUserId = 0">共享给队友</button>
            <button class="btn-sm btn-cancel" @click="cancelBooking(bk.id)">取消</button>
          </div>
        </div>
      </div>
    </div>

    <!-- 共享弹窗 -->
    <div v-if="shareTarget" class="modal-overlay" @click.self="shareTarget = null">
      <div class="modal">
        <h3>共享预约：{{ shareTarget.title }}</h3>
        <select v-model.number="shareUserId" class="share-select">
          <option :value="0" disabled>— 选择要共享的团队成员 —</option>
          <option
            v-for="p in peers.filter((u) => u.id !== shareTarget!.user_id)"
            :key="p.id"
            :value="p.id"
          >
            {{ p.display_name }} (@{{ p.username }})
          </option>
        </select>
        <div class="modal-btns">
          <button class="btn-sm" @click="shareTarget = null">取消</button>
          <button class="btn-primary" :disabled="!shareUserId" @click="confirmShare">确认共享</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }
.header-btns { display: flex; gap: 10px; }
.card { background: #fbfcfd; border: 1px solid #cfd6e0; border-radius: 4px; padding: 14px 16px; margin-bottom: 12px; }
.booking-form { display: flex; flex-direction: column; gap: 12px; }
.form-row { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.form-group { display: flex; flex-direction: column; gap: 4px; }
.form-group label { font-size: 13px; color: #666; }
.form-group input, .form-group select { padding: 8px 10px; border: 1px solid #ddd; border-radius: 6px; font-size: 14px; }

.quick-time-bar { display: flex; align-items: center; gap: 8px; font-size: 12px; color: #666; }
.btn-xs { background: #eef6ff; color: #1565c0; border: 1px solid #90caf9; padding: 3px 10px; border-radius: 4px; cursor: pointer; font-size: 12px; }

.booking-list { display: flex; flex-direction: column; gap: 12px; }
.booking-item { display: flex; flex-direction: column; gap: 8px; }
.booking-main { display: flex; justify-content: space-between; align-items: center; }
.booking-title { font-weight: 600; font-size: 15px; margin-right: 8px; }
.shared-tag { font-size: 11px; background: #e3f2fd; color: #1565c0; padding: 2px 8px; border-radius: 10px; }
.shared-list { font-size: 12px; color: #1565c0; }
.booking-status { font-size: 12px; padding: 2px 10px; border-radius: 10px; }
.booking-status.pending { background: #fff3cd; color: #856404; }
.booking-status.active { background: #d4edda; color: #155724; }
.booking-status.completed, .booking-status.expired { background: #e2e3e5; color: #383d41; }
.booking-status.cancelled { background: #f8d7da; color: #721c24; }

.booking-time { font-size: 13px; color: #666; }
.booking-actions { display: flex; justify-content: space-between; align-items: center; }
.action-btns { display: flex; gap: 8px; }
.board-ref { font-size: 12px; color: #888; }

.btn-primary { background: var(--rvs-accent); color: #fff; border: none; padding: 7px 14px; border-radius: 3px; cursor: pointer; font-size: 13px; font-weight: 600; }
.btn-primary:disabled { background: #aaa; cursor: not-allowed; }
.btn-sm { background: #f0f2f5; border: 1px solid #ddd; padding: 4px 12px; border-radius: 4px; font-size: 13px; cursor: pointer; }
.btn-cancel { background: #fff; border: 1px solid #e74c3c; color: #e74c3c; }
.btn-cancel:hover { background: #fde8e8; }

.modal-overlay { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.4); display: flex; justify-content: center; align-items: center; z-index: 300; }
.modal { background: #fff; padding: 22px; border-radius: 4px; border: 1px solid #94a3b8; width: 380px; }
.share-select { width: 100%; padding: 8px 10px; border: 1px solid #ddd; border-radius: 6px; margin: 14px 0; font-size: 14px; }
.modal-btns { display: flex; justify-content: flex-end; gap: 8px; }
.loading, .empty { text-align: center; padding: 40px; color: #888; }
</style>
