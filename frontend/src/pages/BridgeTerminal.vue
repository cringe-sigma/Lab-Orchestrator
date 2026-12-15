<script setup lang="ts">
import { ref, nextTick, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { boardApi, type BoardData } from '../api/client'

const route = useRoute()
const router = useRouter()
const boardId = Number(route.params.boardId)
const board = ref<BoardData | null>(null)
const input = ref('')
const sending = ref(false)
const history = ref<string[]>([])
const el = ref<HTMLDivElement | null>(null)

onMounted(async () => {
  try {
    const r = await boardApi.get(boardId)
    board.value = r.data
    history.value.push(
      `[远程桥接终端] 目标板卡: ${r.data.name} (#${boardId}) · 当前状态: ${r.data.status}`,
    )
  } catch (e: any) {
    history.value.push(`❌ 获取板卡信息失败: ${e.response?.data?.detail || e.message}`)
  }
})

async function send() {
  const cmd = input.value.trim()
  if (!cmd || sending.value) return
  history.value.push('$ ' + cmd)
  input.value = ''
  sending.value = true
  try {
    const r = await boardApi.exec(boardId, cmd)
    history.value.push(r.data.output || '(无输出)')
  } catch (e: any) {
    history.value.push('❌ ' + (e.response?.data?.detail || e.message || '执行失败'))
  } finally {
    sending.value = false
  }
  await nextTick()
  el.value?.scrollTo(0, el.value.scrollHeight)
}
</script>

<template>
  <div class="term-page">
    <div class="bar">
      <button @click="router.push('/boards')">← 返回</button>
      <span class="title">
        🌐 远程桥接终端 — {{ board ? `${board.name} (#${boardId})` : `#${boardId}` }}
      </span>
      <span v-if="board" class="st" :class="board.status">{{ board.status }}</span>
    </div>
    <div class="out" ref="el">
      <pre>{{ history.join('\n') }}</pre>
    </div>
    <div class="inp">
      <span>$</span>
      <input
        v-model="input"
        :disabled="sending"
        @keyup.enter="send"
        placeholder="输入远程命令回车执行（单次请求失败将直接报错，不自动重试）..."
        autofocus
      />
      <button :disabled="sending || !input.trim()" @click="send">
        {{ sending ? '执行中...' : '执行' }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.term-page { display: flex; flex-direction: column; height: calc(100vh - 100px); background: #1a1a2e; border-radius: 10px; overflow: hidden; }
.bar { display: flex; align-items: center; gap: 12px; padding: 10px 16px; background: #0d0d1a; border-bottom: 1px solid #333; color: #ddd; font-size: 13px; flex-shrink: 0; }
.bar button { padding: 4px 12px; border-radius: 4px; border: 1px solid #444; background: transparent; color: #aaa; cursor: pointer; }
.title { flex: 1; font-weight: 600; }
.st { font-size: 12px; padding: 2px 8px; border-radius: 10px; background: #333; }
.st.online { background: #1b5e20; color: #c8e6c9; }
.out { flex: 1; overflow-y: auto; padding: 10px 14px; }
.out pre { margin: 0; color: #a8d8ff; font: 12px/1.6 'Consolas', monospace; white-space: pre-wrap; word-break: break-all; }
.inp { display: flex; align-items: center; gap: 8px; padding: 8px 14px; background: #0d0d1a; border-top: 1px solid #333; flex-shrink: 0; }
.inp span { color: #0f0; font: bold 14px 'Consolas', monospace; }
.inp input { flex: 1; background: transparent; border: none; color: #fff; font: 13px 'Consolas', monospace; outline: none; padding: 4px 0; }
.inp button { background: #27ae60; color: #fff; border: none; padding: 5px 14px; border-radius: 4px; cursor: pointer; font-size: 12px; font-weight: 600; }
.inp button:disabled { background: #555; cursor: not-allowed; }
</style>
